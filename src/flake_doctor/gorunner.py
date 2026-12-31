"""Run Go tests under flake-doctor's control, for `flake-doctor run` on a Go test.

Same interface as runner.PytestRunner.run: each call is one `go test -json` process, and returns the
order the tests started in plus the target's outcome, so rerun.py's isolated and shuffled modes, verdicts
and order-dependence suspects work unchanged.

Test ids read "<package>::<TestName>[/<subtest>]", as in scan reports: the package is an import path
("example.com/shop/cart") or a directory relative to --root ("./cart").
"""

import json
import os
import re
import shutil
import subprocess

from .golog import run_pattern

_MESSAGE = re.compile(r"^\s+([\w.\-]+\.go:\d+): ?(.*)$")


def split_id(nodeid):
    package, _, name = nodeid.rpartition("::")
    return package or ".", name


class GoRunner:
    """Runs `go test -json -count=1` (never cached), with the test's package as the working unit."""

    kind = "go"

    def __init__(self, project_root=".", go=None, extra_args=None):
        self.root = os.path.abspath(project_root)
        self.go = go or shutil.which("go")
        if not self.go:
            raise SystemExit("flake-doctor: `go` is not on PATH. Install Go or pass --go with its path.")
        self.extra_args = list(extra_args or [])
        self.executable = self.go

    def command(self, args, targets=(), seed=None):
        """Isolated (no seed): just the target, via -run. Shuffled: every test in the packages in `args`."""
        cmd = [self.go, "test", "-json", "-count=1"] + self.extra_args
        if seed is None:
            package, name = split_id(targets[0])
            return cmd + ["-run", run_pattern(name), package]
        return cmd + ["-shuffle=%d" % seed] + list(args)

    def run(self, args, targets=(), seed=None, order=None, timeout=600):
        cmd = self.command(args, targets, seed)
        try:
            proc = subprocess.run(cmd, cwd=self.root, capture_output=True, text=True, timeout=timeout,
                                  encoding="utf-8", errors="replace")
        except subprocess.TimeoutExpired as exc:
            partial = exc.stdout if isinstance(exc.stdout, str) else (exc.stdout or b"").decode(errors="replace")
            message = "timed out after %ss" % timeout
            results = {t: {"outcome": "failed", "phase": "timeout", "message": message, "duration": timeout}
                       for t in targets}
            return {"order": [], "results": results, "exitstatus": -1, "output": "TIMEOUT\n" + partial[-2000:]}
        report = parse_events(proc.stdout, targets, packages=[split_id(t)[0] for t in targets])
        report["exitstatus"] = proc.returncode
        report["output"] = (proc.stdout + proc.stderr)[-3000:]
        return report


def parse_events(stdout, targets, packages=()):
    """Order of tests and the targets' results from `go test -json` output.

    Targets may name their package by directory ("./cart") while events use the import path
    ("example.com/shop/cart"), so a target matches an event by test name, preferring the same package.
    """
    order, outcome, output, elapsed = [], {}, {}, {}
    for line in stdout.splitlines():
        if not line.startswith("{"):
            continue
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        test = ev.get("Test")
        if not test:
            continue
        key = "%s::%s" % (ev.get("Package", ""), test)
        action = ev.get("Action")
        if action == "run":
            order.append(key)
        elif action == "output":
            output.setdefault(key, []).append(ev.get("Output") or "")
        elif action in ("pass", "fail", "skip"):
            outcome[key] = {"pass": "passed", "fail": "failed", "skip": "skipped"}[action]
            elapsed[key] = ev.get("Elapsed") or 0.0
    results = {}
    for target in targets:
        key = _match(target, outcome)
        if key is None:
            continue
        lines = output.get(key, [])
        results[target] = {
            "outcome": outcome[key],
            "phase": "call",
            "message": _message(lines) if outcome[key] == "failed" else None,
            "traceback": "".join(lines)[-3000:] if outcome[key] == "failed" else None,
            "duration": elapsed[key],
        }
    # Report the order in the targets' own spelling, so rerun.py can find the target in it.
    aliases = {_match(t, dict.fromkeys(order)): t for t in targets}
    return {"order": [aliases.get(k, k) for k in order], "results": results}


def _match(target, keys):
    package, name = split_id(target)
    if "%s::%s" % (package, name) in keys:
        return "%s::%s" % (package, name)
    tail = package.lstrip("./").rstrip("/")
    candidates = [k for k in keys if k.rpartition("::")[2] == name]
    for k in candidates:
        if not tail or k.rpartition("::")[0].endswith("/" + tail) or k.rpartition("::")[0] == tail:
            return k
    return candidates[0] if len(candidates) == 1 else None


def _message(lines):
    """The last t.Errorf/t.Fatalf line, or a panic: what rerun.py groups failures by."""
    message = None
    for line in lines:
        text = line.rstrip("\n")
        if text.startswith("panic: "):
            return text.replace(" [recovered]", "")
        m = _MESSAGE.match(text)
        if m and m.group(2).strip():
            message = "%s: %s" % (m.group(1), m.group(2).strip())
    return message
