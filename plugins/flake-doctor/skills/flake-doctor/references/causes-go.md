# Flaky test causes and fixes (Go)

The Go counterpart of `causes.md`. Same idea: recognise the cause, confirm it with
`flake-doctor run ./pkg::TestX`, fix the cause, and verify with clean reruns. Always also run
the test under the race detector (`--go-args=-race`), which finds data races that no amount of
rerunning will show reliably.

Contents
1. Timing and goroutines
2. Real clock
3. Randomness
4. Map and select ordering
5. Shared state between tests (order dependence, t.Parallel)
6. Network, ports and files
7. Fixes that hide the problem

---

## 1. Timing and goroutines

**Recognise:** `time.Sleep` in a test, a goroutine started by the code under test and no way
for the test to wait for it, short `time.After`/`context.WithTimeout` deadlines, assertions on
elapsed time. Fails more under `--stress` and on CI.

**Fix:** make the test wait for the event, not for a duration.

- Have the code under test signal completion: return a channel, take a `sync.WaitGroup`, or
  accept a callback. Then `<-done` in the test.
- If only the state is observable, poll it with a generous overall deadline (seconds, not
  milliseconds) and a short interval, and fail with what you last saw.
- For timeouts the test isn't about, make them long; for timeouts the test *is* about, inject a
  clock or a timer function so the test fires it deliberately.
- Go 1.25+ (experimental in 1.24): `testing/synctest` runs a test in a bubble with a fake clock and lets the test wait
  until every goroutine in it is blocked (`synctest.Wait()`), which removes sleeps entirely.

## 2. Real clock

**Recognise:** `time.Now()` in the code under test or the test, failures near second, minute or
day boundaries, `time.Local`/`LoadLocation` with CI running in UTC.

**Fix:** inject the clock. A package-level `var now = time.Now` that tests replace is the
simplest seam (restore it with `t.Cleanup`); a `Clock` interface or a `now func() time.Time`
field is cleaner for code that's shared. Compare times with `Equal`, not `==`, and build
expected values from the same fixed instant.

## 3. Randomness

**Recognise:** `math/rand` top-level functions (randomly seeded since Go 1.20), `uuid.New`,
generated test data. The failure rate is stable across `--stress`.

**Fix:** pass a `*rand.Rand` (or `rand.Source`) into the code, seeded in tests
(`rand.New(rand.NewPCG(1, 2))` in `math/rand/v2`). When randomness exposes a real bug (a
collision, an edge value), fix the code and add a deterministic test that forces that value;
don't just seed the test into passing.

## 4. Map and select ordering

**Recognise:** ranging over a map and comparing the result to a slice, building output (JSON
keys are sorted by `encoding/json`, but your own loops aren't) or picking "the first" element
from a map. A `select` with several ready cases picks one at random.

**Fix:** sort the keys (`slices.Sorted(maps.Keys(m))`) before ranging when order matters, or
keep a slice alongside the map to preserve insertion order. Compare unordered results as sets
(`slices.Sort` both sides, or `ElementsMatch` in testify). Don't rely on `select` priority;
check the high-priority channel first in its own non-blocking `select`.

## 5. Shared state between tests

**Recognise:** `flake-doctor run` says ORDER-DEPENDENT or NEEDS-OTHER-TESTS, or the test fails
only with `-shuffle=on`, or only with other tests in the package. Suspects with lift +1.00 are
tests that change a package global, env var, working directory or a file.

**Fix:**
- Restore what you change: `t.Setenv` instead of `os.Setenv`, `t.Chdir` (Go 1.24) instead of
  `os.Chdir`, and `t.Cleanup(func() { pkg.Var = old })` for globals.
- Better, remove the global: pass configuration in, so each test builds its own.
- `t.Parallel()` tests run at the same time as each other: they must not share globals, env
  (`t.Setenv` panics in parallel tests, on purpose) or files.
- Replay a failing order with `go test -v -count=1 -shuffle=<seed> ./pkg` to see who ran first.

## 6. Network, ports and files

**Recognise:** `http.Get` to real hosts, `net.Listen` on a fixed port, fixed paths under `/tmp`
or the repo. Fails when packages run in parallel (`go test ./...` runs packages concurrently).

**Fix:** `httptest.NewServer` for HTTP, `net.Listen("tcp", "127.0.0.1:0")` and read the port
back, `t.TempDir()` for files. Mock or record external services.

## 7. Fixes that hide the problem

These make the symptom rarer without removing the cause. Don't use them as the fix; if one is
truly the only option, say so and explain why.

- Retries: `gotestsum --rerun-fails`, loops around assertions, `-count` until green
- Longer sleeps or timeouts
- `t.Skip`, deleting the test, or weakening the assertion
- Removing `t.Parallel()` or `-shuffle` to make an order dependence go away
- Turning off `-race` because it "makes the test flaky"
