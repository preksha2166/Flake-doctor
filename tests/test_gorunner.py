import json
import shutil
import subprocess
import sys

import pytest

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


ZOO = """package zoo

import "testing"

var discount = 0

func TestSetsDiscount(t *testing.T) { discount = 50 }

func TestPrice(t *testing.T) {
\tif discount != 0 {
\t\tt.Errorf("price = %d, want 100", 100-discount)
\t}
}

func TestA(t *testing.T) {}
func TestB(t *testing.T) {}
"""


@pytest.mark.skipif(not shutil.which("go"), reason="needs a Go toolchain")
def test_order_dependent_go_test_end_to_end(tmp_path):
    (tmp_path / "go.mod").write_text("module example.com/shop\n\ngo 1.21\n")
    (tmp_path / "zoo").mkdir()
    (tmp_path / "zoo" / "zoo_test.go").write_text(ZOO)
    out = tmp_path / "result.json"
    proc = subprocess.run([sys.executable, "-m", "flake_doctor", "run", "./zoo::TestPrice", "--root", str(tmp_path),
                           "--runs", "3", "--shuffle-runs", "16", "--json", str(out)],
                          capture_output=True, text=True, timeout=600)
    assert proc.returncode == 0, proc.stderr + proc.stdout
    result = json.loads(out.read_text())
    assert result["isolated"]["failed"] == 0
    if result["shuffle"]["failed"]:     # 16 random orders put TestSetsDiscount first with near certainty
        assert result["verdict"] == "ORDER-DEPENDENT"
        assert result["shuffle"]["suspects"][0]["test"] == "example.com/shop/zoo::TestSetsDiscount"
