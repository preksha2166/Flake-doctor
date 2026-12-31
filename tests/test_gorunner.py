import json

from flake_doctor.gorunner import GoRunner, parse_events, split_id

EVENTS = "\n".join(json.dumps(e) for e in [
    {"Action": "start", "Package": "example.com/shop/zoo"},
    {"Action": "run", "Package": "example.com/shop/zoo", "Test": "TestSetsDiscount"},
    {"Action": "pass", "Package": "example.com/shop/zoo", "Test": "TestSetsDiscount", "Elapsed": 0},
    {"Action": "run", "Package": "example.com/shop/zoo", "Test": "TestPrice"},
    {"Action": "output", "Package": "example.com/shop/zoo", "Test": "TestPrice", "Output": "=== RUN   TestPrice\n"},
    {"Action": "output", "Package": "example.com/shop/zoo", "Test": "TestPrice",
     "Output": "    zoo_test.go:20: price = 50, want 100\n"},
    {"Action": "fail", "Package": "example.com/shop/zoo", "Test": "TestPrice", "Elapsed": 0.01},
    {"Action": "run", "Package": "example.com/shop/zoo", "Test": "TestA"},
    {"Action": "pass", "Package": "example.com/shop/zoo", "Test": "TestA", "Elapsed": 0},
    {"Action": "fail", "Package": "example.com/shop/zoo", "Elapsed": 0.3},
]) + "\nFAIL\n"


def test_parse_events_matches_a_directory_target_to_the_import_path():
    report = parse_events(EVENTS, ["./zoo::TestPrice"])
    assert report["order"] == ["example.com/shop/zoo::TestSetsDiscount", "./zoo::TestPrice",
                               "example.com/shop/zoo::TestA"]
    result = report["results"]["./zoo::TestPrice"]
    assert result["outcome"] == "failed"
    assert result["message"] == "zoo_test.go:20: price = 50, want 100"
    assert parse_events(EVENTS, ["example.com/shop/zoo::TestA"])["results"]["example.com/shop/zoo::TestA"] == {
        "outcome": "passed", "phase": "call", "message": None, "traceback": None, "duration": 0}


def test_a_test_that_did_not_run_has_no_result():
    assert parse_events(EVENTS, ["./zoo::TestMissing"])["results"] == {}
    assert parse_events("# example.com/shop/zoo\nzoo_test.go:3:2: undefined: x\n", ["./zoo::TestPrice"])["results"] == {}


def test_commands():
    runner = GoRunner.__new__(GoRunner)
    runner.go, runner.extra_args = "go", ["-race"]
    assert split_id("./zoo::TestTable/usd_case") == ("./zoo", "TestTable/usd_case")
    assert runner.command(["./zoo"], ["./zoo::TestTable/usd_case"]) == \
        ["go", "test", "-json", "-count=1", "-race", "-run", "^TestTable$/^usd_case$", "./zoo"]
    assert runner.command(["./zoo"], ["./zoo::TestPrice"], seed=7) == \
        ["go", "test", "-json", "-count=1", "-race", "-shuffle=7", "./zoo"]

