# Changelog

## Unreleased

### Go support

- `flake-doctor scan` finds flaky **Go** tests: it reads `go test` output (plain and `-v`), `go test -json`
  events and gotestsum's summary in job logs. Tests are named `package::TestName/subtest`; only the innermost
  failing subtest is kept, and panics, data races and `-timeout` show up as the message. A test that
  `gotestsum --rerun-fails` retried into a pass counts as a rerun, like pytest-rerunfailures.
- Scan reports give each Go flake a `go test -race -shuffle=on -count=100 -run ...` command to reproduce it.
- `flake-doctor run ./pkg::TestX` reruns a Go test in isolation and in shuffled package order, and names the
  test whose position flips the outcome. `--go` and `--go-args` (e.g. `--go-args=-race`).
- `flake-doctor hints` checks `*_test.go` files and their package code for sleeps, unawaited goroutines,
  `time.Now`, unseeded `math/rand`, map iteration order, `select`, fixed ports, `os.Setenv` and more.
- `examples/go-flaky-zoo`: a Go module with one test per common cause of flakiness.

### Fixes

- Scans survive Windows (UTF-8 log cache), GitHub 502s on big runs' job lists, dropped connections, multi-GB
  logs (only the last 64 MB is kept), and gh rotating its token during scans longer than an hour.
- Test names are found in summary lines with a plugin prefix (`FAILED | MEM ... | tests/...`), and the
  failure-section fallback names the test's file, not the deepest traceback frame.
- `flake-doctor hints` reports paths with `/` on Windows too.

## 0.2.0 (2026-10-21)

- `flake-doctor hints` finds **collection-time** values: clocks, randomness and process/environment reads
  evaluated when pytest collects tests (in `parametrize`, fixture `params`, default arguments, module and
  class level), plus **import-time** values in the project modules tests import. This is the pattern behind
  pydantic#14030 (`date.today()` in `parametrize`, failing when CI crosses midnight), and it needs no CI
  history, so it finds flaky tests before they fail. Suggested by a reader of the launch post on dev.to.
- `flake-doctor hints <folder>` audits every test file in a folder; `--only CATEGORY` filters, and `--fail`
  exits 1 when anything is found, for CI or pre-commit.
- `flake-doctor run` passes `--no-cov` when pytest-cov is installed: coverage slowed every rerun, and parallel
  reruns corrupted each other's coverage files, which looked like failures.
- Tied "suspects" (tests that match the failures equally well) are flagged as tied instead of ranked arbitrarily.
- A "Scan a repo" workflow runs scans and reruns on GitHub's machines.

## 0.1.0 (2026-10-19)

First release.

- `flake-doctor scan`: find flaky pytest tests in a repo's GitHub Actions history (same-commit
  failures that later passed, and pytest-rerunfailures retries), ranked with CI minutes lost.
  Text, Markdown and JSON output; can create/update a "Flaky test report" issue.
- `flake-doctor run`: rerun a test alone and in shuffled suite order, optionally under CPU load,
  and get a verdict (intrinsic, order-dependent, needs-other-tests, always-fails, not reproduced).
- `flake-doctor polluter`: bisect a failing order down to the test that breaks the victim.
- `flake-doctor hints`: flag sleeps, real clocks, randomness, set ordering, shared state and
  network calls in a test and the project code it imports.
- GitHub Action (`uses: ChiragPatankar/flake-doctor@v0`) for scheduled reports.
- Claude Code plugin with a diagnose-fix-verify skill.
