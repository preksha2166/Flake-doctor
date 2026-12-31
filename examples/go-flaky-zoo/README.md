# Go flaky zoo

The [flaky zoo](../flaky-zoo) in Go: a tiny shop package whose tests are flaky in the ways real Go suites
are. It's the demo and test bed for flake-doctor's Go support. **Spoilers below.**

| Test | Fails | Root cause |
|------|-------|------------|
| `TestReportTimestamp` | ~15% | Real clock: building the report crosses a second boundary between header and footer |
| `TestExportFinishes` | ~55% | Timing: a fixed `time.Sleep` races the export goroutine |
| `TestUniqueTagsKeepsOrder` | ~18% | Map order: `UniqueTags` ranges over a map, and Go randomises map iteration |
| `TestCodesAreUnique` | ~20% | Randomness exposing a real bug: 1,000 possible codes, no collision check |
| `TestDefaultCurrency` | only shuffled | Order-dependent: `TestSwitchStoreToEuro` changes the `Currency` global and never restores it |
| `TestCartTotal` | never | Stable control test (for "it flaked once on CI" reports) |

Rates measured over 40 isolated runs each with Go 1.23 on Windows; timing-based rates vary by machine. Go runs tests in file and source order unless told to
shuffle, so `TestDefaultCurrency` passes in a plain `go test` (its file sorts before `store_admin_test.go`)
and fails in about 40% of `go test -shuffle=on` runs.

Run everything (from this folder):

```sh
go test ./...
go test -count=20 -shuffle=on ./...     # see them flake
```

Ask flake-doctor:

```sh
# where to look: sleeps, the clock, map ranging, rand and the shared global, in the tests and the package code
flake-doctor hints shop/

# is it flaky, and how? (isolated reruns, then shuffled-package reruns)
flake-doctor run ./shop::TestExportFinishes --root .        # FLAKY-INTRINSIC
flake-doctor run ./shop::TestDefaultCurrency --root .       # ORDER-DEPENDENT, suspect: TestSwitchStoreToEuro
```

And on CI, `flake-doctor scan` reads `go test`, `go test -json` and gotestsum output in job logs, so a test
that failed and then passed on the same commit, or that `gotestsum --rerun-fails` had to retry, shows up as
flaky with the failing jobs and a command to reproduce it.
