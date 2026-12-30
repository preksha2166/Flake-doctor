"""Minimal GitHub REST client (stdlib only) with an on-disk cache for immutable data."""

import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

API = "https://api.github.com"
USER_AGENT = "flake-doctor (+https://github.com/ChiragPatankar/flake-doctor)"


class GitHubError(RuntimeError):
    pass


MAX_LOG_BYTES = 64 * 1024 * 1024


def read_tail(resp, limit=MAX_LOG_BYTES, chunk=1024 * 1024):
    """Read a response but keep only its last `limit` bytes. A job that hangs can log gigabytes; pytest's
    failure summary is at the end, and holding (and regex-scanning) the whole thing helps nobody."""
    buf, size, truncated = [], 0, False
    while True:
        data = resp.read(chunk)
        if not data:
            break
        buf.append(data)
        size += len(data)
        while size - len(buf[0]) >= limit:
            size -= len(buf.pop(0))
            truncated = True
    raw = b"".join(buf)
    if len(raw) > limit:
        raw, truncated = raw[-limit:], True
    if truncated:
        raw = raw[raw.find(b"\n") + 1:]   # don't start mid-line
    return raw, truncated


def decode_log(raw):
    """UTF-8, but Windows runners sometimes emit cp1252 lines (e.g. pytest's "±"): decode those per line."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        lines = []
        for line in raw.split(b"\n"):
            try:
                lines.append(line.decode("utf-8"))
            except UnicodeDecodeError:
                lines.append(line.decode("cp1252", errors="replace"))
        return "\n".join(lines)


def gh_cli_token():
    """The gh CLI's current token, or None. gh rotates short-lived OAuth tokens, so ask again on a 401."""
    if not shutil.which("gh"):
        return None
    proc = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True)
    return proc.stdout.strip() if proc.returncode == 0 and proc.stdout.strip() else None


def find_token():
    """GITHUB_TOKEN / GH_TOKEN, then `gh auth token`, then ~/.config/flake-doctor/token."""
    for var in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(var):
            return os.environ[var].strip()
    if shutil.which("gh"):
        token = gh_cli_token()
        if token:
            return token
    path = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "flake-doctor" / "token"
    if path.is_file():
        return path.read_text().strip()
    return None


def default_cache_dir():
    base = os.environ.get("XDG_CACHE_HOME") or str(Path.home() / ".cache")
    return Path(base) / "flake-doctor"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class GitHub:
    def __init__(self, token=None, cache_dir=None, api=API, verbose=False, refresh_token=None):
        self.token = token
        self.refresh_token = refresh_token   # callable returning a fresh token after a 401, or None
        self.api = api.rstrip("/")
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.verbose = verbose
        self.requests = 0
        self._no_redirect = urllib.request.build_opener(_NoRedirect)

    # -- low level ---------------------------------------------------------------------------

    def _headers(self, auth=True):
        headers = {"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT,
                   "X-GitHub-Api-Version": "2022-11-28"}
        if auth and self.token:
            headers["Authorization"] = "Bearer " + self.token
        return headers

    def _cache_path(self, key):
        if not self.cache_dir:
            return None
        digest = hashlib.sha256(key.encode()).hexdigest()
        return self.cache_dir / digest[:2] / digest

    def _open(self, request, opener=None, retry_5xx=True):
        """Open a request, waiting out short rate-limit resets."""
        for attempt in range(5):
            self.requests += 1
            try:
                return (opener or urllib.request.build_opener()).open(request, timeout=60)
            except urllib.error.HTTPError as err:
                if err.code in (301, 302, 303, 307, 308):
                    return err
                if err.code == 401 and self.refresh_token and request.has_header("Authorization"):
                    fresh = self.refresh_token()
                    if fresh and fresh != self.token:
                        # A long scan can outlive the token it started with (gh rotates them).
                        self.token = fresh
                        request.add_header("Authorization", "Bearer " + fresh)
                        continue
                remaining = err.headers.get("x-ratelimit-remaining")
                if err.code in (403, 429) and (remaining == "0" or err.headers.get("retry-after")):
                    reset = int(err.headers.get("x-ratelimit-reset") or 0)
                    wait = int(err.headers.get("retry-after") or max(reset - time.time(), 1)) + 1
                    if wait > 900:
                        raise GitHubError(
                            "GitHub API rate limit reached; it resets in %d minutes.%s"
                            % (wait // 60, "" if self.token else " Set GITHUB_TOKEN to get 5,000 requests/hour."))
                    print("rate limited; waiting %ds" % wait, file=sys.stderr)
                    time.sleep(wait)
                    continue
                if err.code >= 500 and attempt < 4 and retry_5xx:
                    time.sleep(2 ** attempt)
                    continue
                body = err.read().decode(errors="replace")[:300]
                raise GitHubError("GitHub API %s for %s: %s" % (err.code, request.full_url, body)) from None
            except urllib.error.URLError as err:
                if attempt < 4:
                    time.sleep(2 ** attempt)
                    continue
                raise GitHubError("network error for %s: %s" % (request.full_url, err.reason)) from None
        raise GitHubError("giving up on %s" % request.full_url)

    def _url(self, path, params=None):
        url = path if path.startswith("http") else self.api + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        return url

    # -- public ------------------------------------------------------------------------------

    def get_json(self, path, params=None, cache=False, retry_5xx=True):
        url = self._url(path, params)
        cached = self._cache_path("json:" + url) if cache else None
        if cached and cached.exists():
            return json.loads(cached.read_text(encoding="utf-8"))
        for attempt in range(3):
            try:
                with self._open(urllib.request.Request(url, headers=self._headers()), retry_5xx=retry_5xx) as resp:
                    data = json.loads(resp.read())
                break
            except (http.client.HTTPException, OSError) as err:
                # The connection dropped mid-response (IncompleteRead, reset): ask again.
                if attempt == 2:
                    raise GitHubError("network error for %s: %r" % (url, err)) from None
                time.sleep(2 ** attempt)
        if cached:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(json.dumps(data), encoding="utf-8")
        return data

    def get_text(self, path, cache=False):
        """Fetch text, following redirects without forwarding the token to other hosts (job logs)."""
        url = self._url(path)
        cached = self._cache_path("text:" + url) if cache else None
        if cached and cached.exists():
            return cached.read_text(encoding="utf-8", errors="replace")
        for attempt in range(3):
            resp = self._open(urllib.request.Request(url, headers=self._headers()), opener=self._no_redirect)
            status = getattr(resp, "code", None) or getattr(resp, "status", 200)
            if status in (301, 302, 303, 307, 308):
                location = resp.headers["Location"]
                same_host = urllib.parse.urlparse(location).netloc == urllib.parse.urlparse(self.api).netloc
                resp = self._open(urllib.request.Request(location, headers=self._headers(auth=same_host)))
            try:
                with resp:
                    raw, truncated = read_tail(resp)
                text = decode_log(raw)
                if truncated:
                    text = "[flake-doctor: log truncated to its last %d MB]\n" % (MAX_LOG_BYTES >> 20) + text
                break
            except (http.client.HTTPException, OSError) as err:
                # The connection dropped mid-download (IncompleteRead, reset): fetch the log again.
                if attempt == 2:
                    raise GitHubError("network error for %s: %r" % (url, err)) from None
                time.sleep(2 ** attempt)
        if cached:
            cached.parent.mkdir(parents=True, exist_ok=True)
            cached.write_text(text, encoding="utf-8")
        return text

    def paginate(self, path, key, params=None, limit=None, cache=False, per_page=100, retry_5xx=True):
        params = dict(params or {}, per_page=per_page)
        page = 1
        items = []
        while True:
            data = self.get_json(path, dict(params, page=page), cache=cache, retry_5xx=retry_5xx)
            batch = data[key] if key else data
            items.extend(batch)
            if len(batch) < per_page or (limit and len(items) >= limit):
                return items[:limit] if limit else items
            page += 1

    def request(self, method, path, payload):
        req = urllib.request.Request(self._url(path), method=method, data=json.dumps(payload).encode(),
                                     headers=dict(self._headers(), **{"Content-Type": "application/json"}))
        with self._open(req) as resp:
            return json.load(resp)
