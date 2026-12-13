"""The backend suite's parts (`ci_parts.py`): every test file in exactly one (#205).

CI runs `check` in every part job before it installs anything; these tests hold the
check itself to what it refuses, on a tree of their own, and the declaration to the
real tree, so a file assigned nowhere fails here too, before its first push.
"""

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import ci_parts  # noqa: E402


def test_the_declaration_puts_every_test_file_in_one_part():
    assert ci_parts.suite_files(), "the check found no test files"
    assert ci_parts.problems() == []


def test_the_check_sees_this_file():
    """The check's idea of the suite has to include the files it exists for."""
    assert "tests/test_ci_parts.py" in ci_parts.suite_files()
    assert "tests/test_ci_changes.py" in ci_parts.suite_files()


def _tree(tmp_path: Path, names: list[str]) -> Path:
    for name in names:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("")
    return tmp_path


TREE = [
    "tests/__init__.py",
    "tests/conftest.py",
    "tests/helpers.py",
    "tests/test_a.py",
    "tests/test_b.py",
    "tests/sub/test_c.py",
    "tests/sub/d_test.py",
    "tests/.hidden/test_e.py",
]


def test_suite_files_are_what_pytest_collects(tmp_path):
    backend = _tree(tmp_path, TREE)
    assert ci_parts.suite_files(backend) == [
        "tests/sub/d_test.py",
        "tests/sub/test_c.py",
        "tests/test_a.py",
        "tests/test_b.py",
    ]


GOOD = (("tests/test_a.py", "tests/sub/test_c.py"), ("tests/test_b.py", "tests/sub/d_test.py"))


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (GOOD, []),
        (
            (("tests/test_a.py", "tests/sub/test_c.py"), ("tests/test_b.py",)),
            ["tests/sub/d_test.py is in no part: add it to one in ci_parts.py"],
        ),
        (
            (GOOD[0], GOOD[1] + ("tests/test_a.py",)),
            ["tests/test_a.py is in more than one part (1, 2)"],
        ),
        (
            (GOOD[0], GOOD[1] + ("tests/test_gone.py",)),
            ["tests/test_gone.py is in part 2 but is no test file pytest collects"],
        ),
        (
            (GOOD[0], GOOD[1] + ("tests/helpers.py",)),
            ["tests/helpers.py is in part 2 but is no test file pytest collects"],
        ),
        ((GOOD[0], GOOD[1], ()), ["part 3 has no files"]),
    ],
)
def test_the_check_refuses_a_file_in_none_or_two(tmp_path, parts, expected):
    assert ci_parts.problems(parts, _tree(tmp_path, TREE)) == expected


def test_files_are_one_part_in_name_order():
    assert ci_parts.files(1, GOOD) == ["tests/sub/test_c.py", "tests/test_a.py"]


@pytest.mark.parametrize("number", [0, 3, -1])
def test_files_refuses_a_part_not_declared(number):
    with pytest.raises(SystemExit):
        ci_parts.files(number, GOOD)


@pytest.mark.parametrize(
    ("argv", "code"),
    [
        (["check"], 0),
        (["check", "--total", str(len(ci_parts.PARTS))], 0),
        (["check", "--total", str(len(ci_parts.PARTS) + 1)], 1),
        (["check", "--total", str(len(ci_parts.PARTS)), "--part", "1", "--index", "0"], 0),
        # A matrix whose entries are out of order, or repeat one, runs some part twice
        # and another never: the entry's number has to be its position.
        (["check", "--total", str(len(ci_parts.PARTS)), "--part", "1", "--index", "1"], 1),
    ],
)
def test_check_holds_the_matrix_to_the_declaration(monkeypatch, tmp_path, argv, code):
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))
    assert ci_parts.main(argv) == code


REPORT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="pytest">
<testcase classname="tests.test_a" name="test_one" time="3.5"/>
<testcase classname="tests.test_a.TestGroup" name="test_two" time="1.5"/>
<testcase classname="tests.test_b" name="test_three" time="4"/>
<testcase classname="tests.test_c" name="test_four" time="2"/>
<testcase classname="tests.test_d" name="test_five"/>
</testsuite></testsuites>
"""


def test_times_add_up_by_file_and_propose_balances(tmp_path):
    report = tmp_path / "part.xml"
    report.write_text(REPORT)
    times = ci_parts.file_times([str(report)])
    assert times == {
        "tests/test_a.py": 5.0,
        "tests/test_b.py": 4.0,
        "tests/test_c.py": 2.0,
        "tests/test_d.py": 0.0,
    }
    parts = ci_parts.propose(times, 2)
    assert parts == [["tests/test_a.py", "tests/test_d.py"], ["tests/test_b.py", "tests/test_c.py"]]
    assert sorted(name for part in parts for name in part) == sorted(times)
