"""Every mutation case's anchor still names one place in its file.

`mutation_test.py` applies each mutant by replacing an exact source string, and a
string that matches zero places, or two, is a mutant that never ran. The harness
reports one as a failure, but only for the cases a run selects, and a full run is
not part of CI. This counts each anchor on every run of the suite, so the change
that moves an anchored line fails here, in the PR that caused it. It applies no
mutant and runs none of the named tests.

The first test counts every case's anchor (#5 added the first cases, the CI
classifier's); the second is the control that the counting itself works, so the
table's contents are not the only thing standing between this file and a vacuous
pass. The third and fourth do the same for the tests a case names as the ones it
expects to go red (#78): each must be a test that exists, so a renamed test fails
the PR that renames it rather than reading ERROR in a later harness run. The last
does it for a case's limit (#87) and for the `AnyOf` that says one named test going
red is enough (#106). The two after them do it for a case's `-k` (#115): it must select
each test the case names, or a named test never runs under the mutant and passes
nothing, which a harness run would otherwise read as a test that ran and passed. They
judge the `-k` as pytest does, over one collection of the suite, so no case's tests run.
"""

from pathlib import Path

import mutation_test


def test_every_mutation_anchor_matches_exactly_once():
    stale = mutation_test.anchor_problems(mutation_test.CASES)
    assert not stale, (
        "these mutation cases no longer apply; re-anchor each on the code its rule "
        "moved to, or retire it if the rule is gone (.agents/testing-and-review.md → "
        "Mutation testing):\n" + "\n".join(stale)
    )


def test_an_anchor_matching_zero_or_two_places_is_reported(tmp_path: Path):
    # Under the backend tree, so `relative_to` in the report resolves.
    target = Path(mutation_test.__file__).resolve().parent / "tests" / "_anchor_probe.txt"
    target.write_text("alpha\nbeta\nbeta\n")
    try:
        cases = [
            ("once", target, "alpha", "x", "k"),
            ("never", target, "gamma", "x", "k"),
            ("twice", target, "beta", "x", "k"),
        ]
        problems = mutation_test.anchor_problems(cases)
    finally:
        target.unlink()
    assert [p.split(" — ")[0] for p in problems] == ["never", "twice"]
    assert "matched 0 times" in problems[0]
    assert "matched 2 times" in problems[1]


def test_every_test_a_case_names_exists():
    problems = mutation_test.expectation_problems(mutation_test.CASES)
    assert not problems, (
        "these mutation cases name tests that do not exist; name the test each one "
        "was written for as it is now (.agents/testing-and-review.md → Mutation "
        "testing):\n" + "\n".join(problems)
    )


def test_a_named_test_that_is_not_one_is_reported(tmp_path: Path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_probe.py").write_text(
        "class TestGroup:\n    def test_inner(self): ...\n\n\n"
        "async def test_async(): ...\n\n\ndef test_plain(): ...\n"
    )
    target = tmp_path / "target.txt"
    good = (
        "tests/test_probe.py",
        "tests/test_probe.py::test_plain",
        "tests/test_probe.py::test_plain[asyncio-1]",
        "tests/test_probe.py::test_async",
        "tests/test_probe.py::TestGroup::test_inner",
    )
    # Each wrong naming, and the reason it is reported for.
    bad = {
        "a bare string": ("tests/test_probe.py::test_plain", "not a tuple of node ids"),
        "no tests": ((), "not a tuple of node ids"),
        "a prefix": (("tests/test_probe.py::test_pl",), "defines no test_pl"),
        "no such test": (("tests/test_probe.py::test_missing",), "defines no test_missing"),
        "no such class": (("tests/test_probe.py::TestNone::test_inner",), "defines no TestNone"),
        "no such file": (("tests/test_missing.py",), "no such file"),
        "outside the suites": (("test_probe.py",), "not under tests"),
        "parameters with no test": (("tests/test_probe.py[1]",), "not a node id"),
        "a directory": (("tests",), "not a node id"),
    }
    (tmp_path / "test_probe.py").write_text("def test_plain(): ...\n")
    cases = [("good", target, "a", "b", "k", good)]
    cases += [(label, target, "a", "b", "k", named) for label, (named, _) in bad.items()]
    cases.append(("naming-none", target, "a", "b", "k"))
    problems = mutation_test.expectation_problems(cases, root=tmp_path)
    assert [p.split(" — ")[0] for p in problems] == list(bad)
    for problem, (_, why) in zip(problems, bad.values(), strict=True):
        assert problem.endswith(why), problem


def test_a_limit_that_is_not_one_is_reported(tmp_path: Path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_probe.py").write_text("def test_plain(): ...\n")
    target = tmp_path / "target.txt"
    named = ("tests/test_probe.py::test_plain",)
    good = [
        ("a limit", target, "a", "b", "k", named, mutation_test.Limit(60)),
        ("a hang", target, "a", "b", "k", named, mutation_test.Limit(2.5, hangs=True)),
    ]
    limit = mutation_test.Limit
    # Each wrong ending after the `-k` expression, and the reason it is reported for (#87).
    bad = {
        "seconds alone": ((named, 60), "only a Limit"),
        "a limit with no names": ((limit(60),), "not a tuple of node ids"),
        "two limits": ((named, limit(60), limit(60)), "only a Limit"),
        "no time": ((named, limit(0)), "not a positive number of seconds"),
        "less than none": ((named, limit(-1)), "not a positive number of seconds"),
        "not a number": ((named, limit("60")), "not a positive number of seconds"),
    }
    cases = good + [(label, target, "a", "b", "k", *rest) for label, (rest, _) in bad.items()]
    problems = mutation_test.expectation_problems(cases, root=tmp_path)
    assert [p.split(" — ")[0] for p in problems] == list(bad)
    for problem, (_, why) in zip(problems, bad.values(), strict=True):
        assert why in problem, problem


def test_an_any_of_that_is_not_one_is_reported(tmp_path: Path):
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_probe.py").write_text("def test_a(): ...\n\n\ndef test_b(): ...\n")
    target = tmp_path / "target.txt"
    a, b = "tests/test_probe.py::test_a", "tests/test_probe.py::test_b"
    any_of, limit = mutation_test.AnyOf, mutation_test.Limit
    good = [
        ("any of two", target, "a", "b", "k", any_of((a, b), "either is the rule")),
        ("a hang, any of two", target, "a", "b", "k", any_of((a, b), "why"), limit(5, True)),
        ("a hang, one", target, "a", "b", "k", (a,), limit(5, hangs=True)),
        ("two, no hang", target, "a", "b", "k", (a, b), limit(5)),
    ]
    # Each malformed marker, and the reason it is reported for (#106).
    bad = {
        "any of one": ((any_of((a,), "why"),), "not a tuple of two or more node ids"),
        "any of none": ((any_of((), "why"),), "not a tuple of two or more node ids"),
        "any of a string": ((any_of(a, "why"),), "not a tuple of two or more node ids"),
        "no reason": ((any_of((a, b), ""),), "gives no reason"),
        "a blank reason": ((any_of((a, b), "  "),), "gives no reason"),
        "a reason that is not text": ((any_of((a, b), None),), "gives no reason"),
        "any of a missing test": (
            (any_of((a, "tests/test_probe.py::test_c"), "why"),),
            "defines no test_c",
        ),
        "a hang naming two": (((a, b), limit(5, hangs=True)), "cannot say which hung"),
    }
    cases = good + [(label, target, "a", "b", "k", *rest) for label, (rest, _) in bad.items()]
    problems = mutation_test.expectation_problems(cases, root=tmp_path)
    assert [p.split(" — ")[0] for p in problems] == list(bad)
    for problem, (_, why) in zip(problems, bad.values(), strict=True):
        assert why in problem, problem


def test_every_case_s_k_selects_each_test_it_names():
    problems = mutation_test.selection_problems(
        mutation_test.CASES, mutation_test.collected_keywords()
    )
    assert not problems, (
        "these mutation cases name tests their own -k does not select, so the harness "
        "would never run them against the mutant; widen the -k or name the tests it "
        "selects (.agents/testing-and-review.md → Mutation testing):\n" + "\n".join(problems)
    )


KEYWORD_PROBE = """
import pytest


class TestGroup:
    def test_inner(self): ...


@pytest.mark.parametrize("n", [1, 2])
def test_param(n): ...


@pytest.mark.slow_probe
def test_marked(): ...


def test_plain(): ...
"""


def test_a_named_test_the_k_does_not_select_is_reported(tmp_path: Path):
    # A real collection of a probe, so each name pytest's `-k` matches a test by is the
    # one it reads: the test's own, its class's, its file's, its directory's, a marker's.
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "test_probe.py").write_text(KEYWORD_PROBE)
    (tests / "test_more_probe.py").write_text("def test_more(): ...\n")
    collected = mutation_test.collected_keywords(
        cwd=tmp_path, options=[f"--rootdir={tmp_path}", "-p", "no:cacheprovider"]
    )
    probe, more = "tests/test_probe.py::", "tests/test_more_probe.py"
    inner, param = f"{probe}TestGroup::test_inner", f"{probe}test_param"
    marked, plain = f"{probe}test_marked", f"{probe}test_plain"
    target = tmp_path / "target.txt"
    # Each `-k` that selects the tests named beside it.
    good = {
        "by its own name": ("plain", (plain,)),
        "without regard to case": ("PLAIN", (plain,)),
        "by its class": ("TestGroup", (inner,)),
        "by its file": ("more_probe", (more,)),
        "by its directory": ("tests and plain", (plain,)),
        "by its marker": ("slow_probe", (marked,)),
        "by what it is not": ("not plain", (inner, marked, more)),
        "a test by one of its parametrizations": ("param and 1", (param,)),
        "the parametrization named": ("param and 2", (f"{param}[2]",)),
        "a file by one test in it": ("plain", ("tests/test_probe.py",)),
        "anything, by a blank -k": ("  ", (plain, more)),
    }
    # Each that does not, and the reason it is reported for.
    bad = {
        "one of two unselected": (("plain", (plain, inner)), f"-k 'plain' selects none of {inner}"),
        "a parametrization other than the one selected": (
            ("param and 1", (f"{param}[2]",)),
            f"-k 'param and 1' selects none of {param}[2]",
        ),
        "a file with no test selected": (("plain", (more,)), f"-k 'plain' selects none of {more}"),
        "a marker the test lacks": (
            ("slow_probe", (plain,)),
            f"-k 'slow_probe' selects none of {plain}",
        ),
        "a test nothing collected": (
            ("plain", (f"{probe}test_absent",)),
            f"names '{probe}test_absent': no test is collected under it",
        ),
        "a parametrization that is not one": (
            ("param", (f"{param}[3]",)),
            f"names '{param}[3]': no test is collected under it",
        ),
        "not an expression": (
            ("plain and (", (plain,)),
            "-k 'plain and (' is not an expression pytest reads",
        ),
    }
    cases = [(label, target, "a", "b", expr, named) for label, (expr, named) in good.items()]
    cases.append(("naming none", target, "a", "b", "nothing"))
    cases += [(label, target, "a", "b", *case) for label, (case, _) in bad.items()]
    problems = mutation_test.selection_problems(cases, collected)
    assert [p.split(" — ")[0] for p in problems] == list(bad), problems
    for problem, (_, why) in zip(problems, bad.values(), strict=True):
        assert problem.endswith(why), problem
