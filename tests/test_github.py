import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

import pytest

from flake_doctor.github import GitHub, GitHubError, find_token


class Recorder:
    def __init__(self):
        self.seen = []


def serve(handler_factory):
    server = HTTPServer(("127.0.0.1", 0), handler_factory)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, "http://127.0.0.1:%d" % server.server_address[1]


@pytest.fixture
def servers():
    storage_log = Recorder()

    class Storage(BaseHTTPRequestHandler):
        def do_GET(self):
            storage_log.seen.append(self.headers.get("Authorization"))
            body = b"FAILED tests/a.py::t - boom\n"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    storage, storage_url = serve(Storage)
    api_log = Recorder()

    class Api(BaseHTTPRequestHandler):
        def do_GET(self):
            api_log.seen.append((self.path, self.headers.get("Authorization")))
            if self.path.endswith("/logs"):
                self.send_response(302)
                self.send_header("Location", storage_url + "/blob?sig=abc")
                self.end_headers()
                return
            if self.path.startswith("/limited"):
                self.send_response(403)
                self.send_header("x-ratelimit-remaining", "0")
                self.send_header("x-ratelimit-reset", "9999999999")
                self.end_headers()
                return
            query = parse_qs(urlparse(self.path).query)
            page = int(query.get("page", ["1"])[0])
            items = [{"n": i} for i in range(100)] if page == 1 else [{"n": 100}]
            body = json.dumps({"things": items}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    api, api_url = serve(Api)
    yield api_url, api_log, storage_log
    api.shutdown()
    storage.shutdown()


def test_log_redirect_does_not_leak_token(servers, tmp_path):
    api_url, api_log, storage_log = servers
    gh = GitHub(token="secret-token", cache_dir=tmp_path, api=api_url)
    assert gh.get_text("/repos/o/r/actions/jobs/1/logs", cache=True).startswith("FAILED tests/a.py::t")
    assert api_log.seen[0][1] == "Bearer secret-token"
    assert storage_log.seen == [None]          # the token was not sent to the storage host
    # cached: a second read makes no requests
    before = gh.requests
    gh.get_text("/repos/o/r/actions/jobs/1/logs", cache=True)
    assert gh.requests == before


def test_paginate(servers):
    api_url, _, _ = servers
    gh = GitHub(api=api_url)
    assert len(gh.paginate("/things", "things")) == 101
    assert len(gh.paginate("/things", "things", limit=50)) == 50


def test_long_rate_limit_is_a_clear_error(servers):
    api_url, _, _ = servers
    with pytest.raises(GitHubError, match="rate limit"):
        GitHub(api=api_url).get_json("/limited")


def test_find_token_prefers_env(monkeypatch, tmp_path):
    monkeypatch.setenv("GITHUB_TOKEN", " abc \n")
    assert find_token() == "abc"
    monkeypatch.delenv("GITHUB_TOKEN")
    monkeypatch.delenv("GH_TOKEN", raising=False)
    monkeypatch.setenv("PATH", "")                     # no `gh`
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "flake-doctor").mkdir()
    (tmp_path / "flake-doctor" / "token").write_text("from-file\n")
    assert find_token() == "from-file"


def test_decode_log_handles_cp1252_lines_in_utf8_logs():
    from flake_doctor.github import decode_log
    raw = "│ table ┃\n".encode("utf-8") + b"assert 0.015 == 0 \xb1 0.001\n"
    assert decode_log(raw) == "│ table ┃\nassert 0.015 == 0 ± 0.001\n"


def test_cache_round_trips_non_ascii_logs(tmp_path):
    # Cached logs must be read and written as UTF-8: Windows' default cp1252 can't encode a BOM or most
    # non-Latin text, which used to crash the scan there.
    gh = GitHub(token="t", cache_dir=tmp_path)
    text = "\ufeffFAILED tests/a.py::t - assert '\u2713' == '\u2717' \u2014 \u65e5\u672c\u8a9e\n"
    path = gh._cache_path("text:" + gh._url("/x"))
    path.parent.mkdir(parents=True)
    path.write_bytes(text.encode("utf-8"))
    assert gh.get_text("/x", cache=True) == text


def test_a_response_cut_off_mid_read_is_fetched_again(tmp_path):
    calls = []

    class Flaky(BaseHTTPRequestHandler):
        def do_GET(self):
            calls.append(self.path)
            body = json.dumps({"things": [], "ok": True}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body) + (50 if len(calls) == 1 else 0)))
            self.end_headers()
            self.wfile.write(body)   # first time: promise more bytes than we send, then hang up

        def log_message(self, *a):
            pass

    server, url = serve(Flaky)
    try:
        assert GitHub(token="t", api=url).get_json("/x") == {"things": [], "ok": True}
        assert len(calls) == 2
    finally:
        server.shutdown()


def test_huge_logs_keep_only_their_tail():
    import io
    from flake_doctor.github import read_tail
    body = b"".join(b"noise line %d\n" % i for i in range(20000)) + b"FAILED tests/a.py::t - boom\n"
    raw, truncated = read_tail(io.BytesIO(body), limit=1000, chunk=64)
    assert truncated and raw.endswith(b"FAILED tests/a.py::t - boom\n") and len(raw) <= 1000
    assert raw.startswith(b"noise line")               # cut at a line boundary
    raw, truncated = read_tail(io.BytesIO(b"short\n"), limit=1000)
    assert raw == b"short\n" and not truncated


def test_a_rotated_token_is_fetched_again_after_a_401():
    seen = []

    class Api(BaseHTTPRequestHandler):
        def do_GET(self):
            auth = self.headers.get("Authorization")
            seen.append(auth)
            body = b'{"ok": true}' if auth == "Bearer new" else b'{"message": "Bad credentials"}'
            self.send_response(200 if auth == "Bearer new" else 401)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    server, url = serve(Api)
    try:
        gh = GitHub(token="old", api=url, refresh_token=lambda: "new")
        assert gh.get_json("/x") == {"ok": True}
        assert seen == ["Bearer old", "Bearer new"] and gh.token == "new"
        with pytest.raises(GitHubError, match="401"):
            GitHub(token="old", api=url).get_json("/x")   # no refresher: the 401 is reported
    finally:
        server.shutdown()
