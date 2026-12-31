import json

from flake_doctor.gohints import function_span, scan_go_file
from flake_doctor.hints import main as hints_main

SERVER_TEST = """\
package svc

import (
\t"math/rand"
\t"net"
\t"os"
\t"testing"
\t"time"
)

var registry = map[string]int{}

// time.Sleep in a comment is not a hint
func TestServer(t *testing.T) {
\tt.Parallel()
\tln, _ := net.Listen("tcp", "127.0.0.1:8080")
\tdefer ln.Close()
\tgo func() { registry["a"] = 1 }()
\ttime.Sleep(50 * time.Millisecond)
\tos.Setenv("MODE", "test")
\tfor k := range registry {
\t\t_ = k
\t}
}

/*
time.Sleep(1) inside a block comment
*/
func TestFine(t *testing.T) {
\tln, _ := net.Listen("tcp", "127.0.0.1:0")
\tt.Setenv("MODE", "test")
\tdir := t.TempDir()
\t_, _ = ln, dir
\tn := rand.Intn(10)
\t_ = n
}
"""


def hints_by_line(path, func=None):
    return {h["line"]: h for h in scan_go_file(path, func)}


def test_go_patterns(tmp_path):
    path = tmp_path / "server_test.go"
    path.write_text(SERVER_TEST)
    found = hints_by_line(path, "TestServer")
    assert {line: h["category"] for line, h in found.items()} == {
        11: "shared-state",     # package-level map
        15: "shared-state",     # t.Parallel
        16: "network",          # fixed port 8080
        18: "timing",           # goroutine
        19: "timing",           # time.Sleep
        20: "shared-state",     # os.Setenv
        21: "ordering",         # range over a map declared in the file
        34: "randomness",       # rand.Intn
    }
    assert "t.Setenv" in found[20]["why"]
    # comments, port 0, t.Setenv and t.TempDir are not hints
    assert not {13, 27, 30, 31, 32} & set(found)
    assert [line for line, h in found.items() if h["in_target"]] == [15, 16, 18, 19, 20, 21]


def test_function_span():
    lines = SERVER_TEST.splitlines()
    assert function_span(lines, "TestServer") == (14, 24)
    assert function_span(lines, "TestMissing") is None


def test_hints_command_scans_go_test_files_in_a_folder(tmp_path, capsys):
    (tmp_path / "svc").mkdir()
    (tmp_path / "svc" / "server_test.go").write_text(SERVER_TEST)
    (tmp_path / "svc" / "server.go").write_text("package svc\n\nfunc Wait() { time.Sleep(1) }\n")
    (tmp_path / "vendor" / "lib").mkdir(parents=True)
    (tmp_path / "vendor" / "lib" / "lib_test.go").write_text("package lib\nfunc TestX() { time.Sleep(1) }\n")
    code = hints_main([".", "--root", str(tmp_path), "--json", "--only", "network", "--fail"])
    report = json.loads(capsys.readouterr().out)
    assert code == 1
    assert list(report) == ["svc/server_test.go", "svc/server.go"]     # vendor/ skipped; package code followed
    assert report["svc/server.go"] == []                                # its sleep is filtered out by --only
    assert [h["line"] for h in report["svc/server_test.go"]] == [16]


def test_go_test_file_brings_in_its_package_sources(tmp_path, capsys):
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "report.go").write_text("package shop\n\nimport \"time\"\n\nvar now = time.Now\n")
    (tmp_path / "shop" / "report_test.go").write_text("package shop\n\nimport \"testing\"\n\nfunc TestR(t *testing.T) {}\n")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "other.go").write_text("package other\n\nimport \"time\"\n\nvar t0 = time.Now()\n")
    hints_main(["shop/report_test.go", "--root", str(tmp_path), "--json"])
    report = json.loads(capsys.readouterr().out)
    assert report == {"shop/report_test.go": [], "shop/report.go": [
        {"line": 5, "category": "clock", "code": "var now = time.Now", "in_target": False,
         "why": report["shop/report.go"][0]["why"]}]}
    hints_main(["shop/report_test.go", "--root", str(tmp_path), "--json", "--no-follow"])
    assert list(json.loads(capsys.readouterr().out)) == ["shop/report_test.go"]
