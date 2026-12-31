"""go test output parsing. The logs below are real go 1.23 / gotestsum 1.12 output, stack traces trimmed."""

from flake_doctor.golog import is_go_test, looks_like_go, parse_go, reproduce_command, run_pattern
from flake_doctor.logs import LogResult, clean_line


def go(text):
    return parse_go([clean_line(line) for line in text.splitlines()], LogResult())


PLAIN = """\
--- FAIL: TestTotal (0.00s)
    cart_test.go:9: total = 9, want 10
--- FAIL: TestTable (0.00s)
    --- FAIL: TestTable/usd_case (0.00s)
        cart_test.go:18: rate missing for usd case
--- FAIL: TestTestifyStyle (0.00s)
    cart_test.go:35:
        \tError Trace:\tcart_test.go:38
        \tError:      \tNot equal:
        \t            \texpected: 1
        \tTest:       \tTestTestifyStyle
--- FAIL: TestParallelA (0.00s)
    cart_test.go:26: some log line
    cart_test.go:27: parallel broke
FAIL
FAIL\texample.com/shop/cart\t0.370s
--- FAIL: TestPanics (0.00s)
panic: assignment to entry in nil map [recovered]
\tpanic: assignment to entry in nil map

goroutine 6 [running]:
testing.tRunner.func1.2({0x35eec0, 0x3b95b0})
\t/opt/go/src/testing/testing.go:1632 +0x225
FAIL\texample.com/shop/util\t0.364s
ok  \texample.com/shop/tax\t0.120s
FAIL
"""

EXPECTED = {
    "example.com/shop/cart::TestTotal": "cart_test.go:9: total = 9, want 10",
    "example.com/shop/cart::TestTable/usd_case": "cart_test.go:18: rate missing for usd case",
    "example.com/shop/cart::TestTestifyStyle": "Not equal:",
    "example.com/shop/cart::TestParallelA": "cart_test.go:27: parallel broke",
    "example.com/shop/util::TestPanics": "panic: assignment to entry in nil map",
}


def test_plain_output_names_package_and_innermost_subtest():
    result = go(PLAIN)
    assert result.failed == EXPECTED
    assert result.ran_tests
    assert not result.reruns


VERBOSE = """\
=== RUN   TestTotal
    cart_test.go:9: total = 9, want 10
--- FAIL: TestTotal (0.00s)
=== RUN   TestOK
--- PASS: TestOK (0.00s)
=== RUN   TestTable
=== RUN   TestTable/eur
=== RUN   TestTable/usd_case
    cart_test.go:18: rate missing for usd case
--- FAIL: TestTable (0.00s)
    --- PASS: TestTable/eur (0.00s)
    --- FAIL: TestTable/usd_case (0.00s)
=== RUN   TestParallelA
=== PAUSE TestParallelA
=== RUN   TestParallelB
=== PAUSE TestParallelB
=== RUN   TestTestifyStyle
    cart_test.go:35:
        \tError Trace:\tcart_test.go:38
        \tError:      \tNot equal:
        \t            \texpected: 1
        \tTest:       \tTestTestifyStyle
--- FAIL: TestTestifyStyle (0.00s)
=== CONT  TestParallelA
    cart_test.go:26: some log line
    cart_test.go:27: parallel broke
--- FAIL: TestParallelA (0.00s)
=== CONT  TestParallelB
--- PASS: TestParallelB (0.00s)
FAIL
FAIL\texample.com/shop/cart\t0.369s
=== RUN   TestPanics
--- FAIL: TestPanics (0.00s)
panic: assignment to entry in nil map [recovered]
\tpanic: assignment to entry in nil map
FAIL\texample.com/shop/util\t0.371s
FAIL
"""


def test_verbose_output_keeps_messages_printed_before_the_fail_line():
    assert go(VERBOSE).failed == EXPECTED


def test_github_timestamps_and_colour_are_ignored():
    stamped = "\n".join("2026-12-30T10:00:00.1234567Z \x1b[31m%s\x1b[0m" % line for line in PLAIN.splitlines())
    assert go(stamped).failed == EXPECTED


JSON = r"""{"Action":"start","Package":"example.com/shop/cart"}
{"Action":"start","Package":"example.com/shop/util"}
{"Action":"run","Package":"example.com/shop/util","Test":"TestPanics"}
{"Action":"run","Package":"example.com/shop/cart","Test":"TestTotal"}
{"Action":"output","Package":"example.com/shop/util","Test":"TestPanics","Output":"=== RUN   TestPanics\n"}
{"Action":"output","Package":"example.com/shop/cart","Test":"TestTotal","Output":"=== RUN   TestTotal\n"}
{"Action":"output","Package":"example.com/shop/util","Test":"TestPanics","Output":"--- FAIL: TestPanics (0.00s)\n"}
{"Action":"output","Package":"example.com/shop/cart","Test":"TestTotal","Output":"    cart_test.go:9: total = 9, want 10\n"}
{"Action":"output","Package":"example.com/shop/cart","Test":"TestTotal","Output":"--- FAIL: TestTotal (0.00s)\n"}
{"Action":"fail","Package":"example.com/shop/cart","Test":"TestTotal","Elapsed":0}
{"Action":"run","Package":"example.com/shop/cart","Test":"TestTable/usd_case"}
{"Action":"output","Package":"example.com/shop/cart","Test":"TestTable/usd_case","Output":"    cart_test.go:18: rate missing for usd case\n"}
{"Action":"fail","Package":"example.com/shop/cart","Test":"TestTable/usd_case","Elapsed":0}
{"Action":"fail","Package":"example.com/shop/cart","Test":"TestTable","Elapsed":0}
{"Action":"pass","Package":"example.com/shop/cart","Test":"TestOK","Elapsed":0}
{"Action":"output","Package":"example.com/shop/cart","Output":"FAIL\texample.com/shop/cart\t0.347s\n"}
{"Action":"fail","Package":"example.com/shop/cart","Elapsed":0.347}
{"Action":"output","Package":"example.com/shop/util","Test":"TestPanics","Output":"panic: assignment to entry in nil map [recovered]\n"}
{"Action":"fail","Package":"example.com/shop/util","Test":"TestPanics","Elapsed":0}
"""


def test_json_events_from_interleaved_packages():
    assert go(JSON).failed == {
        "example.com/shop/cart::TestTotal": "cart_test.go:9: total = 9, want 10",
        "example.com/shop/cart::TestTable/usd_case": "cart_test.go:18: rate missing for usd case",
        "example.com/shop/util::TestPanics": "panic: assignment to entry in nil map",
    }


def test_timeout_blames_the_tests_still_running():
    log = """\
=== RUN   TestSlow
panic: test timed out after 2s
\trunning tests:
\t\tTestSlow (2s)

goroutine 18 [running]:
testing.(*M).startAlarm.func1()
FAIL\texample.com/shop/util\t2.371s
"""
    assert go(log).failed == {"example.com/shop/util::TestSlow": "test timed out after 2s"}


def test_data_race_is_the_message():
    log = """\
=== RUN   TestCounter
==================
WARNING: DATA RACE
Write at 0x00c0000a0010 by goroutine 8:
==================
    testing.go:1399: race detected during execution of test
--- FAIL: TestCounter (0.01s)
FAIL\texample.com/shop/stats\t0.051s
"""
    assert go(log).failed == {"example.com/shop/stats::TestCounter": "data race detected"}


GOTESTSUM = """\
✖  util (327ms)
✖  cart (333ms)

=== Failed
=== FAIL: cart TestTotal (0.00s)
    cart_test.go:9: total = 9, want 10

=== FAIL: cart TestTable/usd_case (0.00s)
    cart_test.go:18: rate missing for usd case

=== FAIL: cart TestTable (0.00s)

=== FAIL: cart TestTestifyStyle (0.00s)
    cart_test.go:35:
        \tError Trace:\tcart_test.go:38
        \tError:      \tNot equal:
        \t            \texpected: 1

=== FAIL: util TestPanics (0.00s)
panic: assignment to entry in nil map [recovered]
\tpanic: assignment to entry in nil map

DONE 11 tests, 5 failures in 1.718s
"""


def test_gotestsum_summary():
    assert go(GOTESTSUM).failed == {
        "cart::TestTotal": "cart_test.go:9: total = 9, want 10",
        "cart::TestTable/usd_case": "cart_test.go:18: rate missing for usd case",
        "cart::TestTestifyStyle": "Not equal:",
        "util::TestPanics": "panic: assignment to entry in nil map",
    }


def test_gotestsum_summary_wins_over_the_verbose_output_it_also_prints():
    log = VERBOSE.split("FAIL\texample.com/shop/cart")[0] + "FAIL\texample.com/shop/cart\t0.3s\n" + GOTESTSUM
    assert set(go(log).failed) == {"cart::TestTotal", "cart::TestTable/usd_case", "cart::TestTestifyStyle",
                                   "util::TestPanics"}


GOTESTSUM_RERUN = """\
✖  flaky (312ms)

DONE 2 tests, 2 failures in 1.714s

✓  flaky (343ms)
✖  flaky (329ms)

DONE 2 runs, 4 tests, 3 failures in 4.875s

✖  flaky (315ms)

=== Failed
=== FAIL: flaky TestSometimes (0.00s)
    flaky_test.go:13: first attempt fails

=== FAIL: flaky TestAlways (0.00s)
    flaky_test.go:18: always fails

=== FAIL: flaky TestAlways (re-run 1) (0.00s)
    flaky_test.go:18: always fails

=== FAIL: flaky TestAlways (re-run 2) (0.00s)
    flaky_test.go:18: always fails

DONE 3 runs, 5 tests, 4 failures in 6.426s
"""


def test_gotestsum_rerun_fails_shows_which_tests_passed_on_a_retry():
    result = go(GOTESTSUM_RERUN)
    assert result.failed == {"flaky::TestAlways": "flaky_test.go:18: always fails"}   # failed every run
    assert result.reruns == {"flaky::TestSometimes": 1}                                # failed, then passed


def test_passing_log_ran_tests_without_failures():
    result = go("ok  \texample.com/shop/cart\t0.214s\nok  \texample.com/shop/tax\t(cached)\n")
    assert result.ran_tests and not result.failed


def test_pytest_and_build_logs_are_not_go_tests():
    pytest_log = "FAILED tests/test_a.py::test_b - assert 1 == 2\n=== 1 failed, 3 passed in 0.12s ===\n"
    assert not go(pytest_log).failed
    assert not looks_like_go("npm ERR! code ELIFECYCLE\n")
    # a package that didn't compile has no failing test to blame
    assert not go("# example.com/shop/cart\ncart.go:3:2: undefined: x\nFAIL\texample.com/shop/cart [build failed]\n").failed


def test_go_test_ids_and_reproduce_command():
    assert is_go_test("example.com/shop/cart::TestTable/usd_case")
    assert not is_go_test("tests/test_cart.py::TestCart::test_total")
    assert not is_go_test("tests/test_cart.py::test_x")
    assert run_pattern("TestTable/usd_case") == "^TestTable$/^usd_case$"
    assert run_pattern("TestX/a+b(1)") == r"^TestX$/^a\+b\(1\)$"
    assert reproduce_command("example.com/shop/cart::TestTotal", count=50) == \
        "go test -race -shuffle=on -count=50 -run '^TestTotal$' example.com/shop/cart"


# grpc-go's CI, trimmed: without -v a subtest's output sits one level deeper than its "--- FAIL" line, and the
# parent's output (here grpc's logger, routed through t.Log) follows the subtest's block.
GRPC = """\
--- FAIL: Test (3.21s)
    --- FAIL: Test/UnaryMetrics (0.04s)
        --- FAIL: Test/UnaryMetrics/normal_mode (0.02s)
            stubserver.go:298: Started test service backend at "127.0.0.1:39523"
            logging.go:30: open watch 4 for type.googleapis.com/envoy.config.endpoint.v3.ClusterLoadAssignment
            ext_proc_ext_test.go:4480: Got metric grpc.client_ext_proc.client_half_close_duration, want grpc.client_ext_proc.server_trailers_duration
        tlogger.go:133: INFO server.go:745 [core] [Server #3123] Server created  (t=+20.579317ms)
        tlogger.go:133: INFO server.go:887 [core] [Server #3123 ListenSocket #3124] ListenSocket deleted  (t=+37.376509ms)
    --- PASS: Test/Other (0.01s)
        tlogger.go:133: INFO clientconn.go:524 [core] [Channel #9] Channel created  (t=+1ms)
    --- FAIL: Test/MethodAttributeFilter (0.06s)
        tlogger.go:133: INFO server.go:745 [core] [Server #266] Server created  (t=+1.2ms)
        testutils.go:818: Data point not within five seconds for metric grpc.server.call.duration
        tlogger.go:133: INFO server.go:887 [core] [Server #266 ListenSocket #268] ListenSocket deleted  (t=+8.4ms)
    --- FAIL: Test/UnaryRPC_ServerCallSendMsgTwice (0.01s)
        testing.go:1867: race detected during execution of test
FAIL
FAIL\tgoogle.golang.org/grpc/test\t4.912s
"""


def test_output_is_attributed_by_indentation_and_log_lines_rank_last():
    assert go(GRPC).failed == {
        "google.golang.org/grpc/test::Test/UnaryMetrics/normal_mode":
            "ext_proc_ext_test.go:4480: Got metric grpc.client_ext_proc.client_half_close_duration, "
            "want grpc.client_ext_proc.server_trailers_duration",
        "google.golang.org/grpc/test::Test/MethodAttributeFilter":
            "testutils.go:818: Data point not within five seconds for metric grpc.server.call.duration",
        "google.golang.org/grpc/test::Test/UnaryRPC_ServerCallSendMsgTwice": "data race detected",
    }


def test_a_log_line_is_still_better_than_no_message():
    log = "--- FAIL: TestX (0.01s)\n    x.go:9: INFO server stopped\nFAIL\texample.com/x\t0.1s\n"
    assert go(log).failed == {"example.com/x::TestX": "x.go:9: INFO server stopped"}
