"""Code patterns that commonly make Go tests flaky, for `flake-doctor hints` on *_test.go files.

Same idea as the Python patterns in hints.py: a line-by-line scan that points at where to look. Go needs
its own list: the race detector catches unsynchronised memory access, but not sleeps that race real work,
fixed ports, unseeded randomness, map iteration order, select's random choice or leaked env changes.
"""

import re

# (category, regex, why)
GO_PATTERNS = [
    ("timing", r"\btime\.Sleep\(",
     "fixed sleeps race against real work; wait on a channel, sync.WaitGroup or a condition instead"),
    ("timing", r"\btime\.After\(|\btime\.NewTimer\(|\bcontext\.WithTimeout\(|\bcontext\.WithDeadline\(",
     "short deadlines fail on slow or busy CI machines; make them generous or inject a clock"),
    ("timing", r"^\s*go\s+(func\b|\w+[\w.]*\()",
     "a goroutine finishes at an unpredictable time; make the test wait for it (WaitGroup, channel)"),
    ("timing", r"\bruntime\.Gosched\(\)",
     "yielding the scheduler doesn't guarantee another goroutine has run"),
    ("timing", r"\btime\.Since\(|\.Sub\(.*\)\s*[<>]",
     "asserting on how long something took depends on machine speed"),
    ("clock", r"\btime\.Now\b",          # a call, or the clock kept as a func value
     "real clock: results change across second/day/month boundaries, DST and timezones; inject a clock"),
    ("clock", r"\btime\.Local\b|\btime\.LoadLocation\(",
     "timezone-dependent: CI often runs in UTC, laptops do not"),
    ("randomness", r"\brand\.(Intn|Int63n?|Int31n?|Int|Float64|Float32|Perm|Shuffle|Uint32|Uint64|N)\(",
     "random values differ every run (math/rand is randomly seeded since Go 1.20); seed a local rand.New"),
    ("randomness", r"\buuid\.(New|NewString|NewRandom)\(",
     "generated ids differ every run"),
    ("ordering", r"\brange\s+\w*([mM]ap|[sS]et|[iI]ndex|[bB]y\w+)\b\s*\{",
     "map iteration order is random in Go; sort the keys before comparing or printing"),
    ("ordering", r"^\s*select\s*\{",
     "when several cases are ready, select picks one at random"),
    ("network", r"\bnet\.Listen\(\s*\"tcp\d?\",\s*\"[^\"]*:[1-9]\d*\"",
     "a fixed port collides with other tests and parallel packages; listen on :0 or use httptest"),
    ("network", r"\bhttp\.(Get|Post|Head|PostForm)\(|\bhttp\.DefaultClient\b",
     "real network calls are slow and sometimes fail; use httptest.NewServer"),
    ("network", r"\"https?://(?!localhost|127\.0\.0\.1|example\.(com|org))",
     "talks to an external host"),
    ("shared-state", r"\bos\.(Setenv|Unsetenv|Clearenv)\(",
     "environment changes leak into later and parallel tests; use t.Setenv"),
    ("shared-state", r"\bos\.Chdir\(",
     "the working directory is process-wide; use t.Chdir (Go 1.24) or absolute paths"),
    ("shared-state", r"^var\s+\w+\s*(=|map\[|\[\]|\*)",
     "a package-level variable that tests change is shared by every test in the package"),
    ("shared-state", r"\bt\.Parallel\(\)",
     "parallel tests share package globals, env and files; check what this one touches"),
    ("filesystem", r"\"/tmp/|\bos\.TempDir\(\)|\bos\.(Create|WriteFile|Mkdir|MkdirAll)\(\s*\"",
     "fixed paths are shared between tests and parallel runs; use t.TempDir()"),
]
GO_COMPILED = [(c, re.compile(p), why) for c, p, why in GO_PATTERNS]

_FUNC = re.compile(r"^func\s+(?:\([^)]*\)\s*)?(\w+)\s*\(")
# "x := map[...]", "x = make(map[...", "var x map[...", "x map[...]" (a struct field or parameter)
_MAP_DECL = re.compile(r"\b(\w+)\s*(?::=|=)\s*(?:make\(\s*)?map\[|\bvar\s+(\w+)\s+map\[|^\s*(\w+)\s+map\[")
_RANGE = re.compile(r"\brange\s+(?:\w+\.)?(\w+)\s*\{")
_MAP_ORDER = ("ordering", "ranges over a map, whose iteration order is random in Go; sort the keys first")


def is_go_test_path(path):
    return path.name.endswith("_test.go")


def package_sources(test_path):
    """The non-test .go files beside a test file: the package code its tests call, which is where
    the clock, randomness or goroutine usually is."""
    return sorted(p for p in test_path.parent.glob("*.go") if not is_go_test_path(p))


def function_span(lines, name):
    """(first, last) line of `func name(...)`: from its declaration to the next top-level closing brace."""
    for i, line in enumerate(lines, 1):
        m = _FUNC.match(line)
        if m and m.group(1) == name:
            for j in range(i, len(lines) + 1):
                if lines[j - 1].startswith("}"):
                    return i, j
            return i, len(lines)
    return None


def scan_go_file(path, func=None):
    """Hints for one Go file, in the same shape as hints.scan_file returns."""
    lines = path.read_text(errors="replace").splitlines()
    span = function_span(lines, func) if func else None
    maps = {name for line in lines for m in _MAP_DECL.finditer(line) for name in m.groups() if name}
    out = []
    in_block_comment = False
    for i, line in enumerate(lines, 1):
        stripped = line.strip()
        if in_block_comment:
            in_block_comment = "*/" not in stripped
            continue
        if stripped.startswith("/*"):
            in_block_comment = "*/" not in stripped
            continue
        if stripped.startswith("//"):
            continue
        code = line.split(" //", 1)[0]
        found = next(((c, why) for c, rx, why in GO_COMPILED if rx.search(code)), None)
        ranged = _RANGE.search(code)
        if found is None and ranged and ranged.group(1) in maps:
            found = _MAP_ORDER
        if found:
            out.append({
                "line": i,
                "category": found[0],
                "code": stripped[:120],
                "why": found[1],
                "in_target": bool(span and span[0] <= i <= span[1]),
            })
    return out
