"""The mutation harness's verdict, and the tests a case names (#78).

`mutation_test.judge` runs one case: its selection unmutated, then against its
mutant, and, when the case names the tests it was written for and another test
stopped that run (`-x`), the named tests alone against the same mutant. These
drive it against a real pytest run over a probe, the way the harness runs the
suite, so each verdict is read from what pytest wrote rather than from an
outcome made up to fit. `main()` is driven too: the verdict it counts as a
finding decides whether a run fails.

The probe's tests, in the order pytest runs them, and the mutant that turns each
red (the target file holds `original` unmutated):

- `test_a`, red on every mutant, so a run that selects it stops there;
- `test_b`, red on a mutant holding `named`;
- `test_bc`, red on a mutant holding `prefix` (its name starts with `test_b`);
- `test_c[1]`, `test_c[2]`, red on a mutant holding `param`;
- `test_d`, never red.
"""

import functools
import sys
from pathlib import Path

import pytest

import mutation_test
from mutation_test import Outcome

PROBE = """
from pathlib import Path

import pytest

TARGET = Path(__file__).parent.parent / "target.txt"


def mutant():
    return TARGET.read_text()


def test_a():
    assert mutant() == "original"


def test_b():
    assert "named" not in mutant()


def test_bc():
    assert "prefix" not in mutant()


@pytest.mark.parametrize("n", [1, 2])
def test_c(n):
    assert "param" not in mutant()


def test_d():
    pass
"""

A = "tests/test_probe.py::test_a"
B = "tests/test_probe.py::test_b"
BC = "tests/test_probe.py::test_bc"
C = "tests/test_probe.py::test_c"


class Probe:
    """A probe tree in `tmp_path`, and a runner over it that counts its runs."""

    def __init__(self, root: Path):
        self.root = root
        (root / "tests").mkdir()
        (root / "tests" / "test_probe.py").write_text(PROBE)
        self.target = root / "target.txt"
        self.target.write_text("original")
        self.runs: list[tuple[str, tuple[str, ...]]] = []
        self._run = functools.partial(
            mutation_test.run,
            cwd=root,
            pytest=[sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--rootdir={root}"],
        )

    def __call__(self, expr, paths=mutation_test.TEST_FILES):
        self.runs.append((expr, tuple(paths)))
        return self._run(expr, paths)

    def judge(self, mutant, *, expr="probe", named=None, anchor="original"):
        case = ("probe-case", self.target, anchor, mutant, expr)
        if named is not None:
            case = (*case, named)
        before = self.target.read_text()
        verdict = mutation_test.judge(case, self)
        assert self.target.read_text() == before, "the target was not restored"
        return verdict


@pytest.fixture
def probe(tmp_path, monkeypatch):
    # Whatever the suite's own run set, the probe's runs read as the harness's do.
    for name in ("PYTEST_ADDOPTS", "FORCE_COLOR", "PY_COLORS"):
        monkeypatch.delenv(name, raising=False)
    return Probe(tmp_path)


def lines(verdict):
    return [line.strip() for line in verdict.report.splitlines()]


def test_a_named_test_that_goes_red_first_reads_red_and_is_not_run_again(probe):
    verdict = probe.judge("mutant", named=(A,))
    assert verdict.name == "RED", verdict.report
    assert lines(verdict)[-1] == f"-> killed by {A}"
    # The baseline and the mutant: a match costs no third run.
    assert len(probe.runs) == 2


def test_a_named_parametrization_counts_as_the_named_test(probe):
    verdict = probe.judge("param", expr="probe and not test_a", named=(C,))
    assert verdict.name == "RED", verdict.report
    assert lines(verdict)[-1] == f"-> killed by {C}[1]"
    assert len(probe.runs) == 2


def test_a_named_test_that_runs_after_the_first_failure_reads_red_and_is_named(probe):
    # `test_a` stops the whole selection; `test_b` never runs in it, but goes red
    # alone against the same mutant.
    verdict = probe.judge("mutant named", named=(B,))
    assert verdict.name == "RED", verdict.report
    assert f"-> killed by {B}" in lines(verdict)
    assert f"-> first to fail was {A}, which it does not name" in lines(verdict)
    # The rerun is the named tests alone, under the case's own `-k`.
    assert probe.runs[-1] == ("probe", (B,))
    assert len(probe.runs) == 3


def test_a_kill_by_another_test_whose_named_test_passes_reads_wrong(probe):
    verdict = probe.judge("mutant", named=(B,))
    assert verdict.name == "WRONG", verdict.report
    assert f"-> killed by {A}, which it does not name" in lines(verdict)
    assert lines(verdict)[-1].startswith(f"-> the tests it names pass against the mutant: {B} (")
    assert len(probe.runs) == 3


def test_a_test_whose_name_only_starts_with_the_named_one_is_not_it(probe):
    # `test_bc` goes red first; `test_b`, the named one, stays green.
    verdict = probe.judge("prefix", expr="probe and not test_a", named=(B,))
    assert verdict.name == "WRONG", verdict.report
    assert f"-> killed by {BC}, which it does not name" in lines(verdict)


def test_one_named_test_going_red_is_enough(probe):
    verdict = probe.judge("mutant named", named=(C, B))
    assert verdict.name == "RED", verdict.report
    assert f"-> killed by {B}" in lines(verdict)


def test_named_tests_the_selection_does_not_run_are_an_error_not_a_verdict(probe):
    verdict = probe.judge("mutant named", expr="probe and not test_b", named=(B,))
    assert verdict.name == "ERROR", verdict.report
    assert (
        lines(verdict)[-1]
        == f"-> -k 'probe and not test_b' selects none of the tests it names: {B}"
    )


def test_a_case_naming_no_test_reads_red_on_any_kill_as_after_74(probe):
    verdict = probe.judge("mutant named")
    assert verdict.name == "RED", verdict.report
    assert len(lines(verdict)) == 3
    assert lines(verdict)[1].startswith("-> 1 failed")
    assert lines(verdict)[2] == f"-> killed by {A}"
    assert len(probe.runs) == 2


@pytest.mark.parametrize("named", [None, (B,)], ids=["naming-none", "naming-a-test"])
def test_the_other_verdicts_read_as_after_74(probe, named):
    assert probe.judge("original", named=named).name == "GREEN"
    assert probe.judge("x", named=named, anchor="absent").report == (
        "SKIP  probe-case: anchor matched 0 times"
    )
    none = probe.judge("x", named=named, expr="nothing_here")
    assert none.name == "NONE"
    assert lines(none)[-1] == "-> -k 'nothing_here' selected no test in tests"
    probe.target.write_text("original sick")
    sick = probe.judge("x", named=named, anchor="sick")
    probe.target.write_text("original")
    assert sick.name == "SICK"
    assert lines(sick)[-1].startswith("-> unmutated selection did not pass: 1 failed")


def fake(*outcomes):
    """A runner that answers each run with the next outcome in turn."""
    queue = list(outcomes)
    return lambda expr, paths=mutation_test.TEST_FILES: queue.pop(0)


PASS = Outcome(0, "6 passed in 0.10s", None)


@pytest.mark.parametrize("named", [None, (B,)], ids=["naming-none", "naming-a-test"])
def test_a_kill_whose_summary_names_no_test_is_an_error(tmp_path, named):
    # pytest's summary cannot be relied on to read this way, so a real run can't
    # produce it: a summary that names no failed test is a harness fault.
    target = tmp_path / "target.txt"
    target.write_text("original")
    case = ("probe-case", target, "original", "mutant", "probe")
    if named:
        case = (*case, named)
    verdict = mutation_test.judge(case, fake(PASS, Outcome(1, "1 failed in 0.10s", None)))
    assert verdict.name == "ERROR", verdict.report
    assert "no FAILED line named a test" in verdict.report


def test_a_rerun_stopped_by_a_test_it_does_not_name_is_an_error(tmp_path):
    target = tmp_path / "target.txt"
    target.write_text("original")
    case = ("probe-case", target, "original", "mutant", "probe", (B,))
    stopped = Outcome(1, "1 failed in 0.10s", A)
    verdict = mutation_test.judge(case, fake(PASS, stopped, stopped))
    assert verdict.name == "ERROR", verdict.report


@pytest.fixture
def harness(probe, monkeypatch, capsys):
    """`main()` over the given cases, against the probe; its exit status and output."""
    monkeypatch.setattr(mutation_test, "run", probe)
    monkeypatch.setattr(mutation_test, "tree_is_clean", lambda: True)
    monkeypatch.setattr(sys, "argv", ["mutation_test.py"])

    def go(*cases):
        monkeypatch.setattr(
            mutation_test,
            "CASES",
            [(label, probe.target, "original", *rest) for label, *rest in cases],
        )
        code = mutation_test.main()
        return code, capsys.readouterr().out

    return go


def test_a_wrong_case_fails_the_run_and_is_listed(harness):
    code, out = harness(
        ("red-case", "mutant", "probe", (A,)),
        ("wrong-case", "mutant", "probe", (B,)),
        ("after-case", "mutant named", "probe", (B,)),
    )
    assert code == 1, out
    assert "\nWRONG wrong-case\n" in out
    assert out.split("FAILURES")[1].splitlines()[1:] == ["  - wrong-case"]


def test_a_run_whose_named_tests_all_go_red_passes(harness):
    code, out = harness(
        ("red-case", "mutant", "probe", (A,)),
        ("after-case", "mutant named", "probe", (B,)),
        ("plain-case", "mutant", "probe"),
    )
    assert code == 0, out
    assert out.rstrip().endswith("all 3 mutants were killed")


def test_an_unnamed_kill_fails_the_run(harness, monkeypatch):
    monkeypatch.setattr(mutation_test, "run", fake(PASS, Outcome(1, "1 failed in 0.10s", None)))
    code, out = harness(("unnamed-kill", "mutant", "probe"))
    assert code == 1, out
    assert "  - unnamed-kill" in out
