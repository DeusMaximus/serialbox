"""The mutation harness's verdict, the tests a case names (#78, #106), and its limit (#87).

`mutation_test.judge` runs one case: its selection unmutated, then against its
mutant, and, when the case names the tests it was written for and another test
stopped that run (`-x`), the named tests alone against the same mutant. These
drive it against a real pytest run over a probe, the way the harness runs the
suite, so each verdict is read from what pytest wrote rather than from an
outcome made up to fit. `main()` is driven too: the verdict it counts as a
finding decides whether a run fails.

A case that names several tests owes a kill by each (#106): after any kill, its named
tests run alone against the mutant without `-x`, and each must have a failure that is
it or under it. One that has none reads BLIND. A case whose named tests are an
`AnyOf` owes a kill by one, as a case naming one test does. A named entry the run of
each ran nothing under was never selected by the case's `-k`: it passed nothing, and
the case reads ERROR, as a case naming one test its `-k` does not select does (#115).
The run of each lists every outcome in its summary, so a named test that ran and was
skipped, xfailed or xpassed is told apart from one that never ran, and reads BLIND.

Every run has a limit, and a run that reaches it is stopped whole, its child
processes with it (#87). A case may set its own limit, and say that it expects its
mutant never to end: only then is a run the limit stopped a kill.

However the harness ends while a mutant is applied, the file ends as it was and nothing
of the run in progress is left (#229): a signal it stops by is handled, so each `finally`
runs before it ends by that signal, and a kill no handler sees leaves the run to its
keeper and the file to its guard, each holding a pipe only the harness held. A real
harness, the module's own entry point, is driven over a probe case and ended each way.

The probe's tests, in the order pytest runs them, and the mutant that turns each
red (the target file holds `original` unmutated):

- `test_a`, red on every mutant, so a run that selects it stops there;
- `test_b`, red on a mutant holding `named`;
- `test_bc`, red on a mutant holding `prefix` (its name starts with `test_b`);
- `test_c[1]`, `test_c[2]`, red on a mutant holding `param`;
- `test_d`, never red;
- `test_hangs`, which never ends on a mutant holding `hang`: it ignores SIGTERM, as a
  test that hangs can, starts a child of its own, as a test that starts a server does
  (the child inherits the ignored SIGTERM), writes both process ids to `pids`, and
  waits for as long as the process that started it lives, and a minute at most. A
  harness that never stops it leaves nothing behind once the run of these tests is
  itself stopped, and the child ends on its own after a minute too. The minute is for
  a mutant of the run's keeper (#229), which stays the test's parent: one that never
  kills the run would otherwise leave the two waiting on each other for ever;
- `test_leaves`, which passes, and on a mutant holding `leave` first starts a child that
  outlives it, writing both process ids to `pids` (#93);
- `test_skips`, always skipped, `test_xfails`, always an expected failure, and
  `test_xpasses`, expected to fail and always passing (#115);
- `test_stalls`, which on a mutant holding `stall` starts a child, writes the id of the
  process that started pytest to `run` and both process ids to `pids`, and then waits a
  minute, whatever becomes of the harness or of the run's keeper (#229);
- `test_reports`, which passes, and on a mutant holding `report` writes its own process
  id, its parent's, its group's and its session's to `report` (#229).

The probe's pytest is the run's own process, so the first id in `pids` is the process
`run()` starts and waits for. Whatever `pids` names is killed when a probe test ends, so
a harness that leaves a process running fails its test and leaves nothing behind.
"""

import contextlib
import errno
import functools
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import NamedTuple

import pytest

import mutation_test
from mutation_test import AnyOf, Outcome

PROBE = """
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

TARGET = Path(__file__).parent.parent / "target.txt"
LEFT = []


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


def test_hangs():
    if "hang" not in mutant():
        return
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    (TARGET.parent / "pids").write_text(f"{os.getpid()} {child.pid}")
    started_by, deadline = os.getppid(), time.monotonic() + 60
    while os.getppid() == started_by and time.monotonic() < deadline:
        time.sleep(0.01)


def test_leaves():
    if "leave" not in mutant():
        return
    LEFT.append(subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"]))
    (TARGET.parent / "pids").write_text(f"{os.getpid()} {LEFT[0].pid}")


def test_skips():
    pytest.skip("the probe's skip")


@pytest.mark.xfail(reason="the probe's expected failure")
def test_xfails():
    assert False


@pytest.mark.xfail(reason="the probe's expected failure, which passes")
def test_xpasses():
    pass


def test_stalls():
    if "stall" not in mutant():
        return
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    (TARGET.parent / "run").write_text(str(os.getppid()))
    (TARGET.parent / "pids").write_text(f"{os.getpid()} {child.pid}")
    time.sleep(60)


def test_reports():
    if "report" not in mutant():
        return
    ids = (os.getpid(), os.getppid(), os.getpgrp(), os.getsid(0))
    (TARGET.parent / "report").write_text(" ".join(map(str, ids)))
"""

A = "tests/test_probe.py::test_a"
B = "tests/test_probe.py::test_b"
BC = "tests/test_probe.py::test_bc"
C = "tests/test_probe.py::test_c"
D = "tests/test_probe.py::test_d"
HANGS = "tests/test_probe.py::test_hangs"
LEAVES = "tests/test_probe.py::test_leaves"
SKIPS = "tests/test_probe.py::test_skips"
XFAILS = "tests/test_probe.py::test_xfails"
XPASSES = "tests/test_probe.py::test_xpasses"
STALLS = "tests/test_probe.py::test_stalls"
REPORTS = "tests/test_probe.py::test_reports"

#: The limit a probe case sets: far above a probe run that ends, which takes well
#: under a second, and short enough to wait for.
LIMIT = 3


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

    def __call__(self, expr, paths=mutation_test.TEST_FILES, **limit):
        self.runs.append((expr, tuple(paths)))
        return self._run(expr, paths, **limit)

    def pids(self):
        """The ids `pids` names: the probe test's own process, then its child's."""
        return [int(pid) for pid in (self.root / "pids").read_text().split()]

    def judge(self, mutant, *, expr="probe", named=None, anchor="original", limit=None):
        case = ("probe-case", self.target, anchor, mutant, expr)
        if named is not None:
            case = (*case, named)
        if limit is not None:
            case = (*case, limit)
        before = self.target.read_text()
        verdict = mutation_test.judge(case, self)
        assert self.target.read_text() == before, "the target was not restored"
        return verdict


@pytest.fixture
def probe(tmp_path, monkeypatch):
    # Whatever the suite's own run set, the probe's runs read as the harness's do.
    for name in ("PYTEST_ADDOPTS", "FORCE_COLOR", "PY_COLORS"):
        monkeypatch.delenv(name, raising=False)
    probe = Probe(tmp_path)
    yield probe
    # Whatever a probe test started goes with the test that ran it, even when the
    # harness under test left it running.
    if (tmp_path / "pids").exists():
        for pid in probe.pids():
            with contextlib.suppress(ProcessLookupError):
                os.kill(pid, signal.SIGKILL)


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


@pytest.mark.parametrize(
    ("mutant", "expr", "stopped_by"),
    [("named param", "probe and not test_a", None), ("mutant named param", "probe", A)],
    ids=["a-named-test-first", "another-test-first"],
)
def test_a_case_naming_several_tests_reads_red_when_each_goes_red(probe, mutant, expr, stopped_by):
    # `-x` stops the mutant's run at its first failure, so `test_c` never runs in it.
    # The named tests then run alone, without `-x`: a run that stopped at `test_b`
    # would leave `test_c` unseen.
    verdict = probe.judge(mutant, expr=expr, named=(B, C))
    assert verdict.name == "RED", verdict.report
    assert f"-> killed by {B}" in lines(verdict)
    if stopped_by:
        assert f"-> first to fail was {stopped_by}, which it does not name" in lines(verdict)
    assert lines(verdict)[-1].startswith("-> each test it names went red, run alone: 3 failed")
    assert probe.runs[-1] == (expr, (B, C))
    assert len(probe.runs) == 3


def test_a_named_test_blind_to_the_mutant_reads_blind_and_is_named(probe):
    # `test_b` goes red first, and is named; `test_d`, named beside it, never does.
    verdict = probe.judge("named", expr="probe and not test_a", named=(B, D))
    assert verdict.name == "BLIND", verdict.report
    assert lines(verdict)[2] == f"-> killed by {B}"
    assert lines(verdict)[3].startswith("-> the tests it names, run alone: 1 failed, 1 passed")
    assert lines(verdict)[-1] == f"-> these pass against the mutant: {D}"
    assert probe.runs[-1] == ("probe and not test_a", (B, D))


@pytest.mark.parametrize(
    ("named", "outcome"),
    [(D, "1 passed"), (SKIPS, "1 skipped"), (XFAILS, "1 xfailed"), (XPASSES, "1 xpassed")],
    ids=["passed", "skipped", "xfailed", "xpassed"],
)
def test_a_named_test_that_ran_and_did_not_fail_reads_blind_whatever_its_outcome(
    probe, named, outcome
):
    # Each ran in the run of each, beside `test_b`'s failure, and none went red: each is
    # blind to the mutant, not unselected (#115).
    verdict = probe.judge("named", expr="probe and not test_a", named=(B, named))
    assert verdict.name == "BLIND", verdict.report
    assert lines(verdict)[3].startswith(f"-> the tests it names, run alone: 1 failed, {outcome}")
    assert lines(verdict)[-1] == f"-> these pass against the mutant: {named}"


def test_a_named_test_the_k_does_not_select_reads_error_and_is_named(probe):
    # `test_b` goes red, and is named; `test_d`, named beside it, is one the case's `-k`
    # leaves out, so the run of each never runs it. It passed nothing (#115).
    expr = "probe and not test_a and not test_d"
    verdict = probe.judge("named", expr=expr, named=(B, D))
    assert verdict.name == "ERROR", verdict.report
    assert lines(verdict)[1:] == [f"-> -k {expr!r} selects none of the tests it names: {D}"]
    assert probe.runs[-1] == (expr, (B, D))
    assert len(probe.runs) == 3
    # Beside an entry that ran and passed, only the unselected one is named.
    verdict = probe.judge("named", expr=expr, named=(B, XPASSES, D))
    assert verdict.name == "ERROR", verdict.report
    assert lines(verdict)[-1] == f"-> -k {expr!r} selects none of the tests it names: {D}"


def test_the_run_of_each_reads_every_test_its_summary_lists_and_none_above_it():
    lines = [
        "=== FAILURES ===",
        "----- Captured stdout call -----",
        "PASSED tests/decoy.py::test_printed_by_a_test",
        "=========== short test summary info ===========",
        "FAILED tests/test_a.py::test_x[a - b] - assert 0",
        "PASSED tests/test_a.py::test_y",
        "SKIPPED tests/test_a.py::test_z - the reason",
        "XFAIL tests/test_a.py::test_w - why",
        "XPASS tests/test_a.py::test_v",
        "1 failed, 1 passed, 1 skipped, 1 xfailed, 1 xpassed in 0.10s",
    ]
    assert mutation_test.ran_tests(lines) == (
        "tests/test_a.py::test_x[a - b]",
        "tests/test_a.py::test_y",
        "tests/test_a.py::test_z",
        "tests/test_a.py::test_w",
        "tests/test_a.py::test_v",
    )


def test_a_case_naming_several_none_of_which_sees_the_mutant_reads_wrong(probe):
    verdict = probe.judge("mutant", named=(B, D))
    assert verdict.name == "WRONG", verdict.report
    assert f"-> killed by {A}, which it does not name" in lines(verdict)
    assert lines(verdict)[-1].startswith(f"-> the tests it names pass against the mutant: {B}, {D}")


def test_a_case_marked_any_of_reads_red_when_one_goes_red(probe):
    # The same blind `test_d` as above, in a case that says one is enough: read as a
    # case naming one test is, with no run of the named tests after a named kill.
    any_of = AnyOf((B, D), "the probe's own reason")
    verdict = probe.judge("named", expr="probe and not test_a", named=any_of)
    assert verdict.name == "RED", verdict.report
    assert lines(verdict)[-1] == f"-> killed by {B}"
    assert len(probe.runs) == 2
    # And after another test's kill, the named tests alone, stopping at the first.
    verdict = probe.judge("mutant named", named=AnyOf((C, B), "the probe's own reason"))
    assert verdict.name == "RED", verdict.report
    assert f"-> killed by {B}" in lines(verdict)
    assert probe.runs[-1] == ("probe", (C, B))


MORE = """
from pathlib import Path

TARGET = Path(__file__).parent.parent / "target.txt"


def test_e():
    assert "more" not in TARGET.read_text()
"""


def test_a_named_file_and_a_named_test_are_each_seen_through_a_failure_under_it(probe):
    # A file is seen through a test in it, and a test named without its parameters
    # through one of its parametrizations: neither failure is the entry itself.
    (probe.root / "tests" / "test_probe_more.py").write_text(MORE)
    named = ("tests/test_probe_more.py", C)
    verdict = probe.judge("param more", expr="probe and not test_a", named=named)
    assert verdict.name == "RED", verdict.report
    assert lines(verdict)[2] == f"-> killed by {C}[1]"
    assert lines(verdict)[-1].startswith("-> each test it names went red, run alone: 3 failed")


def test_named_tests_that_never_end_in_the_run_of_each_are_a_finding(probe):
    # `test_b` stops the mutant's run before `test_hangs` starts. Run alone without
    # `-x`, the named tests reach `test_hangs`, which never ends.
    verdict = probe.judge(
        "named hang",
        expr="probe and not test_a",
        named=(B, HANGS),
        limit=mutation_test.Limit(LIMIT),
    )
    assert verdict.name == "HANG", verdict.report
    assert lines(verdict)[2] == f"-> killed by {B}"
    assert (
        lines(verdict)[-1] == f"-> the tests it names, run alone: stopped at the limit of {LIMIT}s"
    )
    assert probe.runs[-1] == ("probe and not test_a", (B, HANGS))
    pids = probe.pids()
    assert all(gone(pid) for pid in pids), pids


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
    return lambda expr, paths=mutation_test.TEST_FILES, **limit: queue.pop(0)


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


def test_a_run_of_each_whose_summary_names_no_test_is_an_error(tmp_path):
    target = tmp_path / "target.txt"
    target.write_text("original")
    case = ("probe-case", target, "original", "mutant", "probe", (B, C))
    killed = Outcome(1, "1 failed in 0.10s", B, False, (B,))
    verdict = mutation_test.judge(case, fake(PASS, killed, Outcome(1, "3 failed in 0.10s", None)))
    assert verdict.name == "ERROR", verdict.report
    # A harness fault, said as one: the summary listed no test, so nothing can be said
    # of what the `-k` selected (#115).
    assert lines(verdict)[-1] == (
        "-> the tests it names, run alone: exit 1: 3 failed in 0.10s (first FAILED: None)"
    )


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


def test_a_blind_case_fails_the_run_and_is_listed(harness):
    code, out = harness(
        ("each-case", "named param", "probe and not test_a", (B, C)),
        ("blind-case", "named", "probe and not test_a", (B, D)),
    )
    assert code == 1, out
    assert "\nBLIND blind-case\n" in out
    assert out.split("FAILURES")[1].splitlines()[1:] == ["  - blind-case"]


def test_a_run_whose_named_tests_all_go_red_passes(harness):
    code, out = harness(
        ("red-case", "mutant", "probe", (A,)),
        ("after-case", "mutant named", "probe", (B,)),
        ("plain-case", "mutant", "probe"),
        ("each-case", "named param", "probe and not test_a", (B, C)),
        ("any-case", "named", "probe and not test_a", AnyOf((B, D), "the probe's own reason")),
    )
    assert code == 0, out
    assert out.rstrip().endswith("all 5 mutants were killed")


def test_an_unnamed_kill_fails_the_run(harness, monkeypatch):
    monkeypatch.setattr(mutation_test, "run", fake(PASS, Outcome(1, "1 failed in 0.10s", None)))
    code, out = harness(("unnamed-kill", "mutant", "probe"))
    assert code == 1, out
    assert "  - unnamed-kill" in out


def ended(pid):
    """Whether the process has ended: it is gone, or it is a zombie, which has ended and
    is only waiting to be reaped. Under a PID 1 that never reaps an orphan (a container's
    shell, say) a stopped run's processes stay zombies, and `kill(pid, 0)` still finds
    them.

    The process can go between the two looks, and the file says so in one of two ways:
    reaped before it is opened, it is not there; reaped after it is opened and before it
    is read, Linux answers the read with ESRCH, which Python raises as
    `ProcessLookupError` (#213)."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    try:
        # Linux: the state is the field after the command's closing parenthesis.
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] == "Z"
    except ProcessLookupError:
        return True  # reaped while its file was read
    except FileNotFoundError:
        if Path("/proc/self/stat").exists():
            return True  # gone between the two looks
    state = subprocess.run(
        ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
    ).stdout.strip()
    return not state or state.startswith("Z")


def gone(pid, wait=5.0):
    """Whether the process has ended, given a moment to be stopped."""
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        if ended(pid):
            return True
        time.sleep(0.05)
    return False


#: Linux's process files, which `ended` reads where they exist and the kernel-driven test
#: below is about. macOS has none, and `ended` asks `ps` there.
PROCFS = Path("/proc/self/stat").exists()


@pytest.mark.skipif(not PROCFS, reason="what Linux's /proc answers: no /proc/<pid>/stat here")
@pytest.mark.parametrize("state", ["running", "zombie"])
@pytest.mark.parametrize("reaped", [True, False], ids=["reaped-mid-read", "not-reaped"])
def test_a_process_reaped_while_its_stat_file_is_read_has_ended(monkeypatch, state, reaped):
    # `ended` reads the stat file with pathlib, which opens it and then reads it. Here
    # the test reaps the process between the two, as whatever adopted a stopped run's
    # orphan can while `gone` looks (#213), and the kernel answers the read. The process
    # is running or a zombie when the file is opened, and one left unreaped is the
    # control.
    script = "pass" if state == "zombie" else "import time; time.sleep(60)"
    child = subprocess.Popen([sys.executable, "-c", script])
    try:
        if state == "zombie":
            # Waited for until it exits, and left unreaped.
            os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
        stat = Path(f"/proc/{child.pid}/stat")
        read_text, answers = Path.read_text, []

        def read_while_reaped(self, *args, **kwargs):
            if self != stat:
                return read_text(self, *args, **kwargs)
            with self.open() as file:
                if reaped:
                    child.kill()
                    child.wait()
                try:
                    answers.append(file.read())
                except OSError as error:
                    answers.append(type(error))
                    raise
                return answers[-1]

        monkeypatch.setattr(Path, "read_text", read_while_reaped)
        assert ended(child.pid) is (reaped or state == "zombie")
        if reaped:
            # The read was the kernel's, and it said the process was gone.
            assert answers == [ProcessLookupError]
        else:
            assert len(answers) == 1 and isinstance(answers[0], str), answers
    finally:
        child.kill()
        child.wait()


def test_a_read_that_answers_esrch_is_a_process_that_has_ended(monkeypatch):
    # A stand-in, run on every platform: the read of the stat file raises what the test
    # above has Linux raise, ESRCH, for a process `kill(pid, 0)` still finds. It holds
    # `ended`'s answer to that error where there is no /proc to make the kernel say it.
    # That the kernel does say it is the test above's to show, on Linux.
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        stat, read_text, reads = Path(f"/proc/{child.pid}/stat"), Path.read_text, []

        def esrch(self, *args, **kwargs):
            if self != stat:
                return read_text(self, *args, **kwargs)
            reads.append(self)
            raise ProcessLookupError(errno.ESRCH, os.strerror(errno.ESRCH))

        monkeypatch.setattr(Path, "read_text", esrch)
        assert ended(child.pid) is True
        assert reads == [stat]
    finally:
        child.kill()
        child.wait()


def test_a_mutant_that_never_ends_is_stopped_whole_and_is_a_kill_for_a_case_expecting_it(probe):
    started = time.monotonic()
    verdict = probe.judge(
        "hang", expr="hangs", named=(HANGS,), limit=mutation_test.Limit(LIMIT, hangs=True)
    )
    took = time.monotonic() - started
    assert verdict.name == "RED", verdict.report
    assert lines(verdict)[1:] == [
        f"-> stopped at the limit of {LIMIT}s",
        f"-> killed by a hang in the tests it names: {HANGS}",
    ]
    # The limit ended it, and nothing after the limit kept the harness waiting.
    assert LIMIT <= took < LIMIT + 10, took
    # The test that hung, and the child it started, are both gone.
    pids = probe.pids()
    assert len(pids) == 2
    assert all(gone(pid) for pid in pids), pids
    # Both runs are the named test alone.
    assert probe.runs == [("hangs", (HANGS,)), ("hangs", (HANGS,))]


def test_a_mutant_that_never_ends_in_a_case_expecting_no_hang_is_a_finding(probe):
    verdict = probe.judge(
        "hang", expr="probe and not test_a", named=(B,), limit=mutation_test.Limit(LIMIT)
    )
    assert verdict.name == "HANG", verdict.report
    assert (
        lines(verdict)[-1] == f"-> stopped at the limit of {LIMIT}s, and the case expects no hang"
    )
    pids = probe.pids()
    assert all(gone(pid) for pid in pids), pids


@pytest.mark.parametrize("hangs", [False, True], ids=["expecting-none", "expecting-a-hang"])
def test_an_unmutated_selection_that_never_ends_is_never_a_kill(probe, hangs):
    probe.target.write_text("original hang")
    verdict = probe.judge(
        "x", expr="hangs", named=(HANGS,), anchor="hang", limit=mutation_test.Limit(LIMIT, hangs)
    )
    probe.target.write_text("original")
    assert verdict.name == "SICK", verdict.report
    assert lines(verdict)[-1] == (
        f"-> unmutated selection did not finish: stopped at the limit of {LIMIT}s"
    )
    # The mutant never ran.
    assert len(probe.runs) == 1


def test_a_case_expecting_a_hang_runs_only_the_tests_it_names(probe):
    # `test_hangs` would never end on this mutant, but the case names `test_b`, which
    # passes: a hang somewhere else in the selection is not its kill.
    verdict = probe.judge(
        "hang",
        expr="probe and not test_a",
        named=(B,),
        limit=mutation_test.Limit(LIMIT, hangs=True),
    )
    assert verdict.name == "GREEN", verdict.report
    assert probe.runs == [("probe and not test_a", (B,))] * 2


def test_named_tests_that_never_end_alone_after_another_test_s_kill_are_a_finding(tmp_path):
    target = tmp_path / "target.txt"
    target.write_text("original")
    case = ("probe-case", target, "original", "mutant", "probe", (B,))
    stopped = Outcome(-9, f"stopped at the limit of {LIMIT}s", None, True)
    verdict = mutation_test.judge(case, fake(PASS, Outcome(1, "1 failed in 0.10s", A), stopped))
    assert verdict.name == "HANG", verdict.report
    assert (
        lines(verdict)[-1] == f"-> the tests it names, run alone: stopped at the limit of {LIMIT}s"
    )


def test_a_hang_no_case_expects_fails_the_run_and_one_expected_does_not(harness):
    code, out = harness(
        ("unexpected-hang", "hang", "hangs", (HANGS,), mutation_test.Limit(LIMIT)),
        ("expected-hang", "hang", "hangs", (HANGS,), mutation_test.Limit(LIMIT, hangs=True)),
    )
    assert code == 1, out
    assert out.startswith("HANG  unexpected-hang\n")
    assert "\nRED   expected-hang\n" in out
    assert out.split("FAILURES")[1].splitlines()[1:] == ["  - unexpected-hang"]


# What `run()` owes every run, whatever its verdict (#93). Each test here drives `run()`
# itself and looks at the processes as it returns.


def test_a_child_a_passing_test_leaves_behind_is_gone_when_the_run_returns(probe):
    # A run that ends is no reason to leave its session: what a test left running could
    # go on using the test database while the next run starts.
    probe.target.write_text("leave")
    outcome = probe._run("leaves", (LEAVES,), limit=LIMIT)
    assert (outcome.code, outcome.stopped) == (0, False), outcome
    assert outcome.summary.startswith("1 passed"), outcome
    test, child = probe.pids()
    # pytest has exited, and `run()` reaped it before the kill. The child was sent
    # SIGKILL as `run()` returned, which the kernel acts on a moment later: the grace
    # here is that moment, and a child nothing kills lives for a minute.
    with pytest.raises(ProcessLookupError):
        os.kill(test, 0)
    assert gone(child), child


def test_a_stopped_run_has_been_waited_for_when_run_returns(probe):
    probe.target.write_text("hang")
    outcome = probe._run("hangs", (HANGS,), limit=LIMIT)
    # Read as `run()` returns, with no grace: the run's own process has been reaped, so
    # its status is the kill's and no process of that id is left, not even a zombie.
    assert outcome.stopped, outcome
    assert outcome.code == -signal.SIGKILL, outcome
    test, child = probe.pids()
    with pytest.raises(ProcessLookupError):
        os.kill(test, 0)
    # The child is not the harness's to reap: it was killed with the rest of the session.
    assert gone(child), child


#: The limit of the run that checks, during it, that the probe's test ignores SIGTERM:
#: room for pytest to start and for the check, before the limit stops it.
STUBBORN_LIMIT = 8


def test_a_hung_test_that_ignores_sigterm_is_stopped_all_the_same(probe):
    probe.target.write_text("hang")
    outcomes = []
    started = time.monotonic()
    harness = threading.Thread(
        target=lambda: outcomes.append(probe._run("hangs", (HANGS,), limit=STUBBORN_LIMIT)),
        daemon=True,
    )
    harness.start()
    pids = probe.root / "pids"
    while not pids.exists() and time.monotonic() - started < STUBBORN_LIMIT:
        time.sleep(0.05)
    test, child = probe.pids()
    # The control: the probe's test, and the child it started, do ignore SIGTERM. Sent
    # here, well before the limit, it stops neither.
    for pid in (test, child):
        os.kill(pid, signal.SIGTERM)
    time.sleep(0.5)
    assert time.monotonic() - started < STUBBORN_LIMIT - 1, "the probe started too late to check"
    assert not ended(test) and not ended(child), "the probe's test does not ignore SIGTERM"
    # The harness's own stop is not one a test can ignore. A `run()` that never returns
    # is waiting for a test that ignored it; the fixture's kill then lets it return.
    harness.join(STUBBORN_LIMIT + 10)
    assert not harness.is_alive(), "run() did not return: the stop left the test running"
    assert outcomes[0].stopped and outcomes[0].code == -signal.SIGKILL, outcomes
    assert gone(test) and gone(child), (test, child)


def test_the_named_tests_run_alone_with_the_case_s_limit(tmp_path):
    # Each of the case's three runs has the case's limit: the unmutated selection, the
    # mutant's, and the named tests alone after another test's kill.
    target = tmp_path / "target.txt"
    target.write_text("original")
    case = ("probe-case", target, "original", "mutant", "probe", (B,), mutation_test.Limit(LIMIT))
    limits = []
    answers = [PASS, Outcome(1, "1 failed in 0.10s", A), Outcome(1, "1 failed in 0.10s", B)]

    def runner(expr, paths=mutation_test.TEST_FILES, *, limit):
        limits.append(limit)
        return answers.pop(0)

    verdict = mutation_test.judge(case, runner)
    assert verdict.name == "RED", verdict.report
    assert limits == [LIMIT, LIMIT, LIMIT]


# --- #229: the harness however it is stopped ------------------------------------------
# A `finally` runs only when Python unwinds. SIGTERM and SIGHUP, unhandled, end a process
# without unwinding it, and SIGKILL always does, so the harness's own restore and its stop
# of the run in progress never ran for them: the mutant stayed in the file and the run
# went on. These drive a real harness, the module's own entry point, over a probe case
# whose mutant's run stalls, and end it each way while the mutant is applied.

BACKEND = Path(__file__).resolve().parents[1]

#: The harness, as `uv run python mutation_test.py` starts it, over one case against a
#: probe: the lines under the module's `if __name__ == "__main__":`, run in its namespace
#: with `run` pointed at the probe and the tree taken as clean. The case's mutant stalls
#: its run (`test_stalls`), and the case names the test given. Each signal the harness
#: stops by is given the disposition a harness started from a terminal has, whatever
#: this suite was started with.
DRIVER = """
import functools, signal, sys, textwrap
from pathlib import Path

import mutation_test

root, named = Path(sys.argv[1]), sys.argv[2]
signal.signal(signal.SIGINT, signal.default_int_handler)
signal.signal(signal.SIGTERM, signal.SIG_DFL)
signal.signal(signal.SIGHUP, signal.SIG_DFL)
mutation_test.run = functools.partial(
    mutation_test.run,
    cwd=root,
    pytest=[sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--rootdir={root}"],
)
mutation_test.tree_is_clean = lambda: True
limit = mutation_test.Limit(120)
mutation_test.CASES = [
    ("stall-case", root / "target.txt", "original", "stall", "stalls", (named,), limit)
]
sys.argv = ["mutation_test.py"]
entry = Path(mutation_test.__file__).read_text().rsplit('if __name__ == "__main__":\\n', 1)[1]
exec(textwrap.dedent(entry), vars(mutation_test))
"""

#: How the harness is ended while its mutant's run stalls: each signal it stops by
#: unwinding (^C, a `kill`, a hangup), and SIGKILL, which no handler sees.
HARNESS_ENDINGS = ["SIGTERM", "SIGINT", "SIGHUP", "SIGKILL"]


class HarnessEnd(NamedTuple):
    #: The target as the signal was sent: the mutant, or the drive proves nothing.
    mutated: bytes
    #: The harness's status, as its parent reads it, or that it had not ended.
    status: int | str
    #: The target as the harness ended, read with no grace.
    at_exit: bytes
    #: The target once it reads as the original, or 10 seconds on.
    after: bytes
    #: The run's processes (its keeper, pytest and the child the test started) that had
    #: not ended 10 seconds on.
    left: list[int]
    #: What the harness wrote to its standard output and its standard error.
    out: str
    err: str


def _stop_the_harness(probe, ending: str) -> HarnessEnd:
    """A harness over the probe's stalling case, ended by `ending` once its mutant's run
    is up. The harness is in this test's own group, never a session of its own, so a
    kill of this run reaches it (#93). It goes when this ends, if nothing else ended it;
    what the probe's test started goes with the probe."""
    root = probe.root
    out, err = root / "harness.out", root / "harness.err"
    with out.open("w") as stdout, err.open("w") as stderr:
        harness = subprocess.Popen(
            [sys.executable, "-c", DRIVER, str(root), STALLS],
            cwd=BACKEND,
            stdout=stdout,
            stderr=stderr,
        )
    try:
        pids, deadline = root / "pids", time.monotonic() + 60
        while not (pids.exists() and len(pids.read_text().split()) == 2):
            assert harness.poll() is None, (out.read_text(), err.read_text())
            assert time.monotonic() < deadline, "the mutant's run never stalled"
            time.sleep(0.05)
        run = [int((root / "run").read_text()), *probe.pids()]
        mutated = probe.target.read_bytes()
        harness.send_signal(getattr(signal, ending))
        try:
            status = harness.wait(timeout=20)
        except subprocess.TimeoutExpired:
            status = "still running 20 seconds later"
        at_exit = probe.target.read_bytes()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and (
            probe.target.read_bytes() != b"original" or not all(map(ended, run))
        ):
            time.sleep(0.05)
        left = [pid for pid in run if not ended(pid)]
        return HarnessEnd(
            mutated, status, at_exit, probe.target.read_bytes(), left, *map(_read, (out, err))
        )
    finally:
        if harness.poll() is None:
            harness.kill()
            harness.wait()


def _read(path: Path) -> str:
    return path.read_text()


@pytest.mark.parametrize("ending", HARNESS_ENDINGS)
def test_a_harness_however_it_is_stopped_restores_its_mutant_and_stops_its_run(probe, ending):
    """However the harness ends while a mutant is applied, the file ends byte for byte as
    it was and no process of the run in progress is left (#229). A signal it stops by
    unwinding is handled before it ends: the run is stopped and the file restored as for
    any other end of a case, it says so, and it ends by that signal. SIGKILL runs nothing
    of the harness's: the run's keeper and the file's guard, each holding a pipe the
    harness alone held, see it go."""
    end = _stop_the_harness(probe, ending)
    assert end.mutated == b"stall", end
    assert end.after == b"original", end
    assert end.left == [], end
    assert end.status == -getattr(signal, ending), end
    if ending != "SIGKILL":
        assert end.at_exit == b"original", end
        assert end.out == f"\nstopped by {ending}: the run in progress stopped, its file restored\n"
        assert end.err == "", end


def test_a_run_is_a_group_of_its_own_in_a_session_its_keeper_leads(probe):
    """The process `run()` starts is the run's keeper, the leader of a session of its own,
    outside the group it kills; the run is pytest, a group of its own in that session
    (#229). The keeper's session keeps a terminal's ^C and hangup, which reach the
    harness's group, from it."""
    probe.target.write_text("report")
    outcome = probe._run("reports", (REPORTS,), limit=LIMIT)
    assert (outcome.code, outcome.stopped) == (0, False), outcome
    test, parent, group, session = map(int, (probe.root / "report").read_text().split())
    assert parent != os.getpid(), "pytest is run()'s own child: there is no keeper"
    assert group == test, "pytest is not a group of its own"
    assert session == parent, "the keeper does not lead pytest's session"


def test_a_guard_holds_until_it_is_released_and_then_writes_the_backup_back(tmp_path):
    """The guard leaves the mutant alone while the harness holds its pipe, and once the
    pipe is closed writes the backup back, byte for byte, removes it, and has ended when
    `release` returns (#229). It is in a session of its own, so that no signal sent to
    the harness's group reaches it."""
    original = b"original\r\nbytes \x00\xff"
    target, backup = tmp_path / "target.txt", tmp_path / "backup"
    target.write_bytes(original)
    backup.write_bytes(original)
    guard = mutation_test.start_guard(target, str(backup))
    try:
        assert os.getsid(guard.pid) == guard.pid
        target.write_text("mutant")
        time.sleep(0.2)
        assert guard.poll() is None
        assert target.read_text() == "mutant"
    finally:
        mutation_test.release(guard)
    assert guard.returncode == 0
    assert target.read_bytes() == original
    assert not backup.exists()


def test_judge_holds_a_guard_from_before_its_mutant_until_after_its_restore(tmp_path, monkeypatch):
    """The unmutated selection runs with no guard; the mutant's run with one up; and once
    `judge` returns the guard has ended, the file is the original and its backup is gone
    (#229)."""
    target = tmp_path / "target.txt"
    target.write_text("original")
    temp = tmp_path / "temp"
    temp.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp))
    guards, seen = [], []
    start = mutation_test.start_guard

    def recorded(path, backup):
        guards.append(start(path, backup))
        return guards[-1]

    monkeypatch.setattr(mutation_test, "start_guard", recorded)
    answers = [PASS, Outcome(1, "1 failed in 0.10s", A)]

    def runner(expr, paths=mutation_test.TEST_FILES, *, limit):
        seen.append((target.read_text(), [guard.poll() for guard in guards]))
        return answers.pop(0)

    verdict = mutation_test.judge(("probe-case", target, "original", "mutant", "probe"), runner)
    assert verdict.name == "RED", verdict.report
    assert seen == [("original", []), ("mutant", [None])]
    assert [guard.returncode for guard in guards] == [0]
    assert target.read_text() == "original"
    assert list(temp.iterdir()) == []


def test_the_harness_s_handlers_hold_while_it_runs_and_leave_an_ignored_signal_ignored():
    """While the harness runs, SIGINT, SIGTERM and SIGHUP raise `Stopped`, unless the
    harness was started ignoring one (`nohup`, a background job), which stays ignored;
    once it has run, each is handled as before (#229). Each handler is called here, never
    sent: a signal this process does not handle would end the run."""
    signals = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)
    before = {each: signal.getsignal(each) for each in signals}
    try:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        given = {each: signal.getsignal(each) for each in signals}
        with mutation_test.stopping_on_signals():
            assert signal.getsignal(signal.SIGHUP) is signal.SIG_IGN
            for each in (signal.SIGINT, signal.SIGTERM):
                handler = signal.getsignal(each)
                assert handler is not given[each], signal.Signals(each).name
                with pytest.raises(mutation_test.Stopped) as stop:
                    handler(each, None)
                assert stop.value.signum == each
        assert {each: signal.getsignal(each) for each in signals} == given
    finally:
        for each, handler in before.items():
            signal.signal(each, handler)
