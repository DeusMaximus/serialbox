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
pass.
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
