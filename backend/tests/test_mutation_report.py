"""The mutation harness names the test that killed each mutant (#74).

`mutation_test.py` reads the node id of the first failed test out of pytest's
short test summary. These hold the reading two ways: over the lines pytest can
write, and against a real pytest run with the harness's own options, under each
environment that changes how the summary reads (a terminal's width, CI's whole
message, forced colour, a `PYTEST_ADDOPTS` that turns the summary off). The
second is what would notice a pytest whose summary no longer reads as the first
assumes.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import mutation_test

# A parametrized id with spaces, an inner `]` and `::`, as real ones here have
# (`test_audit_privacy.py`'s forwarded addresses), and a ` - ` of its own.
PARAM = "a - b, [2001:db8::9]:4321, c"


@pytest.mark.parametrize(
    ("line", "node_id"),
    [
        ("FAILED tests/test_a.py::test_x", "tests/test_a.py::test_x"),
        ("FAILED tests/test_a.py::test_x - assert 1 == 2", "tests/test_a.py::test_x"),
        ("FAILED tests/test_a.py::Test::test_x - E", "tests/test_a.py::Test::test_x"),
        # The message holds a bracket of its own; the node id has none.
        ("FAILED tests/test_a.py::test_x - assert [1] == []", "tests/test_a.py::test_x"),
        (f"FAILED tests/test_a.py::test_x[{PARAM}]", f"tests/test_a.py::test_x[{PARAM}]"),
        (
            f"FAILED tests/test_a.py::test_x[{PARAM}] - assert ['] - x'] == []",
            f"tests/test_a.py::test_x[{PARAM}]",
        ),
        ("FAILED tests/test_a.py::test_x[] - E", "tests/test_a.py::test_x[]"),
    ],
)
def test_the_node_id_is_read_out_of_a_failed_line(line, node_id):
    assert mutation_test.failed_node_id(line) == node_id


def test_only_the_short_summary_is_read_and_its_first_failed_line_wins():
    lines = [
        "F",
        "=== FAILURES ===",
        "----- Captured stdout call -----",
        "FAILED tests/decoy.py::test_printed_by_a_test",
        "=========== short test summary info ===========",
        "FAILED tests/test_a.py::test_first - assert 0",
        "FAILED tests/test_a.py::test_second - assert 0",
        "1 failed, 3 passed in 0.10s",
    ]
    assert mutation_test.first_failed(lines) == "tests/test_a.py::test_first"
    # Every FAILED line of the summary, in its order, and none above it (#106).
    assert mutation_test.failed_tests(lines) == (
        "tests/test_a.py::test_first",
        "tests/test_a.py::test_second",
    )


@pytest.mark.parametrize(
    "lines",
    [
        [],
        ["1 failed in 0.10s"],
        # A FAILED line with no summary below it is a test's own output.
        ["FAILED tests/decoy.py::test_printed", "1 failed in 0.10s"],
        ["=========== short test summary info ===========", "1 failed in 0.10s"],
    ],
)
def test_no_failed_line_in_the_short_summary_names_nothing(lines):
    assert mutation_test.first_failed(lines) is None


PROBE = f"""
import pytest

def test_passes():
    pass

@pytest.mark.parametrize("value", [{PARAM!r}], ids=[{PARAM!r}])
def test_goes_red(value):
    print("FAILED decoy.py::test_printed_by_a_test")
    assert value == "] - not this"

def test_never_runs_after_the_first_failure():
    assert False
"""


#: What pytest reads from the environment that changes the short summary. Each
#: run starts without them, so CI's own `CI=true` doesn't decide every case.
SUMMARY_ENV = {
    "CI",
    "BUILD_NUMBER",
    "FORCE_COLOR",
    "PY_COLORS",
    "NO_COLOR",
    "COLUMNS",
    "PYTEST_ADDOPTS",
}


@pytest.mark.parametrize(
    "env",
    [
        pytest.param({"COLUMNS": "80"}, id="trimmed-message"),
        pytest.param({"COLUMNS": "20"}, id="no-room-for-a-message"),
        pytest.param({"COLUMNS": "80", "CI": "true"}, id="whole-message-on-ci"),
        pytest.param({"COLUMNS": "80", "FORCE_COLOR": "1"}, id="colour-forced"),
        pytest.param({"COLUMNS": "80", "PYTEST_ADDOPTS": "-rN"}, id="summary-off-by-default"),
    ],
)
def test_a_real_pytest_run_names_the_test_that_went_red(tmp_path: Path, env):
    (tmp_path / "test_probe.py").write_text(PROBE)
    base = {k: v for k, v in os.environ.items() if k not in SUMMARY_ENV}
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "test_probe.py",
            "-k",
            "probe",
            *mutation_test.PYTEST_OPTIONS,
            "-p",
            "no:cacheprovider",
            f"--rootdir={tmp_path}",
        ],
        cwd=tmp_path,
        env={**base, **env},
        capture_output=True,
        text=True,
    )
    lines = proc.stdout.strip().splitlines()
    assert proc.returncode == 1, proc.stdout
    # The harness's verdict reads the last line; `-rf` must not move it.
    assert lines[-1].startswith("1 failed, 1 passed"), proc.stdout
    assert mutation_test.first_failed(lines) == f"test_probe.py::test_goes_red[{PARAM}]"
