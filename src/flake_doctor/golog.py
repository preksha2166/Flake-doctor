"""Extract `go test` results from a GitHub Actions job log.

Understands, in any mix within one log:
  go test / go test -v   "--- FAIL: TestX (0.01s)" lines, closed by the package's "FAIL<TAB>pkg<TAB>0.2s"
  go test -json          {"Action":"fail","Package":"pkg","Test":"TestX"} events (packages interleave)
  gotestsum              its "=== FAIL: pkg TestX (0.01s)" summary and "DONE 3 runs, ..." line, which also
                         tell which tests --rerun-fails retried until they passed

Test ids read "<package>::<TestName>[/<subtest>...]", so they group like pytest node ids: where the test
lives, then the test. Only the innermost failing subtest is kept: Go also fails every parent of a failed
subtest, and the parents add nothing.
"""

import json
import re

# "--- FAIL: TestX/sub_case (0.01s)", indented four spaces per subtest level
_RESULT = re.compile(r"^--- (FAIL|PASS|SKIP): (\S+) \((?:[\d.]+s|unknown)\)$")
# "FAIL	example.com/shop/cart	0.214s", "FAIL	pkg [build failed]", "ok  	pkg	0.1s	coverage: ..."
_PACKAGE = re.compile(r"^(FAIL|ok)\s+(\S+)\s+(?:[\d.]+s|\(cached\)|\[[^\]]*\])")
# "=== RUN   TestX", "=== CONT  TestX", "=== NAME  TestX": the output that follows is TestX's
_RUNNING = re.compile(r"^=== (RUN|CONT|NAME)\s+(\S+)$")
# t.Errorf / t.Fatalf output: "    cart_test.go:42: total = 9, want 10"
_MESSAGE = re.compile(r"^\s+([\w.\-]+\.go:\d+):(?: (.*))?$")
# testify puts the reason on an "Error:" line under an otherwise empty "cart_test.go:35:" line
_TESTIFY = re.compile(r"^\s+Error:\s+(.+?)\s*$")
_PANIC = re.compile(r"^panic: (.+?)(?: \[recovered\])?$")
_TIMEOUT = re.compile(r"^panic: (test timed out after \S+)$")
# after a timeout panic, go 1.20+ lists the tests still running: "		TestSlow (10m0s)"
_STILL_RUNNING = re.compile(r"^((?:Test|Example|Fuzz)\S*) \([^)]*\)$")
_RACE = "WARNING: DATA RACE"
# gotestsum's summary: "=== FAIL: cart TestTable/usd_case (re-run 1) (0.00s)"
_GOTESTSUM_FAIL = re.compile(r"^=== FAIL: (\S+) (\S+?)(?: \(re-run \d+\))? \((?:[\d.]+s|unknown)\)$")
# "DONE 3 runs, 5 tests, 4 failures in 6.4s" or, without reruns, "DONE 11 tests, 7 failures in 1.7s"
_GOTESTSUM_DONE = re.compile(r"^DONE (?:(\d+) runs?, )?\d+ tests?\b")

# Cheap substring checks: the Go parser only runs on logs that can contain go test output.
MARKERS = ("--- FAIL:", "=== RUN", '"Action":', "ok  \t", "FAIL\t", "DONE ", "panic: test timed out")

_GO_TEST_NAME = re.compile(r"^(Test|Example|Fuzz)\w*")


def looks_like_go(text):
    return any(m in text for m in MARKERS)


def is_go_test(nodeid):
    """True for ids this module produces ("pkg::TestX/sub"), false for pytest node ids."""
    path, sep, name = nodeid.rpartition("::")
    return bool(sep) and not path.endswith(".py") and bool(_GO_TEST_NAME.match(name))


def run_pattern(name):
    """The `go test -run` pattern matching exactly this test: '^TestTable$/^usd_case$'."""
    return "/".join("^%s$" % re.sub(r"([\\.+*?()|\[\]{}^$])", r"\\\1", part) for part in name.split("/"))


def reproduce_command(nodeid, count=100):
    """A go test command that reruns one test many times, shuffled, under the race detector."""
    package, _, name = nodeid.rpartition("::")
    return "go test -race -shuffle=on -count=%d -run '%s' %s" % (count, run_pattern(name), package or "./...")


class _Plain:
    """go test text output, plain or -v. Within one package's block, output is never interleaved with
    another package's, so failures are held until the package's result line names the package."""

    def __init__(self):
        self.failed = {}       # (package, name) -> message; package None until its "FAIL<TAB>pkg" line
        self.early = {}        # (package, name) -> first message seen before we knew the test failed (-v)
        self.owner = None      # (package, name) the next message line belongs to
        self.timeout = None    # "test timed out after 10m0s", while reading the list of running tests
        self.testify = False   # an empty "x_test.go:12:" line: the message is on testify's "Error:" line
        self.ran_tests = False

    def fail(self, package, name):
        key = (package, name)
        if key not in self.failed:
            self.failed[key] = self.early.pop(key, None) or ""
        return key

    def note(self, text):
        """Remember a message for the owner. t.Log lines come before the t.Fatal that ends a test, so a
        later message replaces an earlier one, except that a panic, timeout or race is kept."""
        if self.owner is None or not text:
            return
        store = self.failed if self.owner in self.failed else self.early
        if not _sticky(store.get(self.owner)):
            store[self.owner] = text.strip()[:300]

    def line(self, line, package=None):
        """One cleaned log line. `package` is known for -json output events; else it comes later."""
        stripped = line.strip()
        if self.timeout:
            m = _STILL_RUNNING.match(stripped)
            if m:
                self.failed[self.fail(package, m.group(1))] = self.timeout
                return
            if stripped not in ("running tests:", ""):
                self.timeout = None
        if not stripped:
            return
        m = _RUNNING.match(stripped)
        if m:
            self.ran_tests = True
            self.owner, self.testify = (package, m.group(2)), False
            return
        m = _RESULT.match(stripped)
        if m:
            self.ran_tests = True
            if m.group(1) == "FAIL":
                self.owner, self.testify = self.fail(package, m.group(2)), False
            return
        if package is None:
            m = _PACKAGE.match(stripped)
            if m:
                self.ran_tests = True
                self.close_package(m.group(2) if m.group(1) == "FAIL" else None)
                return
        m = _TIMEOUT.match(stripped)
        if m:
            self.ran_tests = True
            self.timeout = m.group(1)
            return
        m = _PANIC.match(stripped)
        if m:
            self.note("panic: " + m.group(1))
            return
        if stripped == _RACE:
            self.note("data race detected")
            return
        m = _MESSAGE.match(line)
        if m:
            if m.group(2) and m.group(2).strip():
                self.note("%s: %s" % (m.group(1), m.group(2).strip()))
            else:
                self.testify = True
            return
        if self.testify:
            m = _TESTIFY.match(line)
            if m:
                self.testify = False
                self.note(m.group(1))

    def close_package(self, package):
        """A package's result line ends its block: the failures held so far are that package's."""
        for key in [k for k in self.failed if k[0] is None]:
            message = self.failed.pop(key)
            if package is not None:
                self.failed.setdefault((package, key[1]), message)
            else:
                self.failed.setdefault(key, message)   # "ok" can't follow a failure; keep it unattributed
        self.early.clear()
        self.owner = None

    def event(self, ev):
        """One go test -json event. Packages run in parallel, so events of different packages interleave."""
        self.ran_tests = True
        package, test, action = ev.get("Package") or "", ev.get("Test"), ev.get("Action")
        if action == "output":
            text = (ev.get("Output") or "").rstrip("\n")
            if test:
                self.owner = (package, test)
            # The "fail" event says what a "--- FAIL" line says, with the package; summary lines repeat it.
            if not _RESULT.match(text.strip()) and not _PACKAGE.match(text.strip()):
                self.line(text, package=package)
        elif action == "fail" and test:
            self.fail(package, test)

    def results(self):
        return {("%s::%s" % (pkg, name) if pkg else "::%s" % name): msg for (pkg, name), msg in self.failed.items()}


class _Gotestsum:
    """gotestsum's "=== Failed" summary: one entry per failed attempt, so it also shows retries."""

    def __init__(self):
        self.entries = {}      # (package, name) -> [failed attempts, first message]
        self.runs = None
        self.current = None
        self.testify = False

    def line(self, line, in_summary):
        stripped = line.strip()
        m = _GOTESTSUM_FAIL.match(stripped)
        if m:
            self.current = (m.group(1), m.group(2))
            self.entries.setdefault(self.current, [0, ""])[0] += 1
            self.testify = False
            return True
        m = _GOTESTSUM_DONE.match(stripped)
        if m:
            # in rerun mode a DONE line follows every run; the last counts them all
            self.runs = max(self.runs or 0, int(m.group(1) or 1))
            self.current = None
            return True
        if not (in_summary and self.current):
            return False
        entry = self.entries[self.current]
        text = ""
        m = _MESSAGE.match(line)
        if m:
            text = "%s: %s" % (m.group(1), m.group(2).strip()) if m.group(2) and m.group(2).strip() else ""
            self.testify = not text
        elif self.testify and _TESTIFY.match(line):
            text, self.testify = _TESTIFY.match(line).group(1), False
        elif _PANIC.match(stripped):
            text = "panic: " + _PANIC.match(stripped).group(1)
        if text and not _sticky(entry[1]):
            entry[1] = text[:300]
        return True

    def results(self):
        """(failing, reruns): a test that failed in fewer attempts than there were runs passed on a retry."""
        failing, reruns = {}, {}
        for (package, name), (count, message) in self.entries.items():
            nodeid = "%s::%s" % (package, name)
            if count >= (self.runs or 1):
                failing[nodeid] = message
            else:
                reruns[nodeid] = count
        return failing, reruns


def _sticky(message):
    """Messages that say why a test died outright: nothing printed afterwards explains it better."""
    return bool(message) and message.startswith(("panic: ", "test timed out", "data race"))


def _leaves(found):
    """Drop tests whose subtests are also listed: TestX fails because TestX/case failed."""
    return {nodeid: value for nodeid, value in found.items()
            if not any(other.startswith(nodeid + "/") for other in found)}


def parse_go(lines, result):
    """Add the go test results in `lines` (cleaned of timestamps and colour) to a logs.LogResult."""
    plain, summary = _Plain(), _Gotestsum()
    in_summary = False
    for line in lines:
        stripped = line.strip()
        if stripped.startswith("{") and '"Action"' in stripped:
            try:
                ev = json.loads(stripped)
            except ValueError:
                ev = None
            if isinstance(ev, dict) and "Action" in ev:
                plain.event(ev)
                continue
        if stripped in ("=== Failed", "=== Errors"):
            in_summary = stripped == "=== Failed"
            continue
        if summary.line(line, in_summary):
            if stripped.startswith("DONE "):
                in_summary = False
            continue
        if not in_summary:
            plain.line(line)

    if summary.runs is not None and summary.entries:
        # gotestsum's summary names every attempt, so it wins over the plain output it also printed.
        failing, reruns = summary.results()
    else:
        failing, reruns = plain.results(), {}
    for nodeid, message in _leaves(failing).items():
        result.failed[nodeid] = message
    for nodeid, count in _leaves(reruns).items():
        result.reruns[nodeid] = count
    result.ran_tests = result.ran_tests or plain.ran_tests or summary.runs is not None
    return result
