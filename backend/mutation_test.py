"""Hand-rolled mutation testing, tracked with the code.

Standard mutation testing, in the mutmut / cosmic-ray sense, written by hand
because the mutants worth trying here are semantic rather than syntactic. Each
case first runs its selection UNMUTATED and requires it to pass (a broken
environment — a test database migrated past this tree's Alembic head — otherwise
reads as a wall of kills), then introduces one deliberate fault, runs the tests
that should detect it, and restores the file. A **kill** is a test FAILURE:
pytest exit 1, "failed" in the summary, no errors — a mutant that stops the file
importing "fails" every test without any assertion running, which proves a
syntax accident, not coverage. A mutant that **survives** (tests stay green) is
the finding; SICK, NONE and ERROR verdicts are harness findings, not kills.

    uv run python mutation_test.py           # every case
    uv run python mutation_test.py -k auth-3 # cases whose label contains "auth-3"

A surviving mutant means one of two things, and both are worth knowing:

* the condition is **dead** — some other condition already decides the outcome,
  so it can never change behaviour and no test could ever have covered it;
* the condition is live but **untested** — the case that would exercise it is
  missing from the suite.

**Adding cases is the point.** The starter template carries the harness with no
cases (#2). A PR that implements a rule appends that rule's cases to `CASES`:
`(label, file, exact source to replace, replacement, pytest -k expression that
must fail)`. An anchor matching zero or two places is reported as a failure
rather than skipped quietly — a mutant that never got applied is not a mutant
that was killed. `tests/test_mutation_anchors.py` counts every anchor on every
run of the suite, so a change that moves an anchored line fails in its own PR.

Restores from a backup in a `finally`, and refuses to start unless the tree is
clean, so an interrupted run is obvious in `git status`.
"""

import argparse
import pathlib
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Iterable

ROOT = pathlib.Path(__file__).resolve().parent
#: Paths outside `app/`, `tests/` and `alembic/` that a case may mutate. Each one
#: joins the clean-tree check, so a failed restore there is visible too.
EXTRA_TARGETS: list[pathlib.Path] = [
    ROOT.parent / "frontend/src/lib/__fixtures__/api-error-codes.json",
    ROOT.parent / "frontend/src/lib/__fixtures__/login-names.json",
    ROOT.parent / "frontend/nginx/default.conf.template",
    ROOT.parent / "frontend/nginx/15-serialbox-server-names.envsh",
    ROOT / "Dockerfile",
    ROOT / "ingress_matrix.py",
    ROOT / "ci_changes.py",
]

#: The cases: `(label, file, exact source to replace, replacement, -k expression)`.
#: Each rule's PR adds its own.
CASES: list[tuple[str, pathlib.Path, str, str, str]] = []

# --- #5: the CI classifier (ci_changes.py), held by tests/test_ci_changes.py. ---
# Every rule twice: its verdict changed (narrowed where it runs several jobs, since
# too few is the direction that skips a suite unseen; flipped where it runs one or
# none), and the rule deleted, which hands its paths to whatever matches next.
_CI = ROOT / "ci_changes.py"
_CI_RULES = [
    # (label, pattern, jobs as written, a different verdict)
    ("ci-workflow", ".github/workflows/ci.yml", "ALL", "BACKEND | FRONTEND"),
    ("ci-classifier", "backend/ci_changes.py", "ALL", "BACKEND"),
    ("ci-gitattributes", ".gitattributes", "ALL", "NONE"),
    ("ci-release-workflows", ".github/workflows/release-*.yml", "BACKEND", "NONE"),
    ("ci-deployment-gate", ".agents/deployment-gate/*", "BACKEND", "NONE"),
    ("ci-deploy", "deploy/*", "BACKEND", "NONE"),
    ("ci-release-env", "release.env.example", "BACKEND", "INTEGRATION"),
    ("ci-compose", "docker-compose.yml", "BACKEND | INTEGRATION", "BACKEND"),
    ("ci-compose-build", "docker-compose.build.yml", "BACKEND | INTEGRATION", "BACKEND"),
    ("ci-compose-dev", "docker-compose.dev.yml", "INTEGRATION", "NONE"),
    ("ci-env-example", ".env.example", "INTEGRATION", "NONE"),
    ("ci-nginx", "frontend/nginx/*", "BACKEND | INTEGRATION", "INTEGRATION"),
    ("ci-fixtures", "frontend/src/lib/__fixtures__/*", "BACKEND | FRONTEND", "FRONTEND"),
    ("ci-i18n-manifest", "frontend/src/i18n/manifest.json", "ALL", "FRONTEND | INTEGRATION"),
    ("ci-markdown", "*.md", "NONE", "ALL"),
    ("ci-backend-tests", "backend/tests/*", "BACKEND", "NONE"),
    ("ci-deployment-gate-py", "backend/deployment_gate.py", "BACKEND", "NONE"),
    ("ci-promote-release", "backend/promote_release.py", "BACKEND", "NONE"),
    ("ci-mutation-harness", "backend/mutation_test.py", "BACKEND", "NONE"),
    ("ci-backend", "backend/*", "BACKEND | INTEGRATION", "BACKEND"),
    ("ci-vitest-ts", "frontend/src/*.test.ts", "FRONTEND", "NONE"),
    ("ci-vitest-tsx", "frontend/src/*.test.tsx", "FRONTEND", "NONE"),
    ("ci-frontend-scripts", "frontend/scripts/*", "FRONTEND", "NONE"),
    ("ci-frontend", "frontend/*", "FRONTEND | INTEGRATION", "FRONTEND"),
    ("ci-license", "LICENSE", "NONE", "ALL"),
    ("ci-agents", ".agents/*", "NONE", "ALL"),
    ("ci-docs", "docs/*", "NONE", "ALL"),
    ("ci-claude", ".claude/*", "NONE", "ALL"),
    ("ci-gitignore", ".gitignore", "NONE", "ALL"),
]
for _label, _pattern, _jobs, _other in _CI_RULES:
    _rule = f'    ("{_pattern}", {_jobs}, '
    CASES.append((f"{_label}-verdict", _CI, _rule, f'    ("{_pattern}", {_other}, ', "ci_changes"))
    # Deleting the rule: the pattern stops matching anything, so its paths fall through.
    CASES.append((f"{_label}-deleted", _CI, _rule, '    ("/nothing/", NONE, ', "ci_changes"))
CASES += [
    (
        "ci-no-renames",
        _CI,
        '"--name-only", "--no-renames", "-z"',
        '"--name-only", "-z"',
        "ci_changes",
    ),
    ("ci-nul-split", _CI, 'out.decode().split("\\0")', 'out.decode().split("\\n")', "ci_changes"),
    ("ci-union", _CI, "jobs |= jobs_for(path)", "jobs = jobs_for(path)", "ci_changes"),
    ("ci-first-match", _CI, "for rule in RULES:", "for rule in reversed(RULES):", "ci_changes"),
    (
        "ci-unmatched-runs-all",
        _CI,
        "return ALL if rule is None else rule[1]",
        "return NONE if rule is None else rule[1]",
        "ci_changes",
    ),
    ("ci-scope-switch-off", _CI, 'if args.scope == "full" and jobs:', "if False:", "ci_changes"),
    (
        "ci-scope-full-runs-docs",
        _CI,
        'if args.scope == "full" and jobs:',
        'if args.scope == "full":',
        "ci_changes",
    ),
    ("ci-scope-default", _CI, 'default="diff",', 'default="full",', "ci_changes"),
    ("ci-all-flag", _CI, "if args.all or not args.base:", "if not args.base:", "ci_changes"),
    ("ci-no-base", _CI, "if args.all or not args.base:", "if args.all:", "ci_changes"),
    (
        "ci-diff-fails",
        _CI,
        'jobs, reason = ALL, f"could not diff',
        'jobs, reason = NONE, f"could not diff',
        "ci_changes",
    ),
    (
        "ci-output-false",
        _CI,
        "'true' if job in jobs else 'false'",
        "'true' if job in jobs else ''",
        "ci_changes",
    ),
    ("ci-output-written", _CI, "    if target:\n", "    if not target:\n", "ci_changes"),
]

# --- #10: the sign-in name rule, held by tests/test_login_name_fixture.py against the
# fixture the frontend's src/lib/loginName.test.ts reads too. The service side only:
# the browser's mutants are vitest's, which this harness does not run.
_TENANCY = ROOT / "app/services/tenancy.py"
_LOGIN_NAMES = ROOT.parent / "frontend/src/lib/__fixtures__/login-names.json"
_LOGIN_CANON = "value = raw.strip().lower()"
_LOGIN_RE = 'LOGIN_NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")'
CASES += [
    # The browser's old rule: punctuation may lead.
    (
        "login-leading-punctuation",
        _TENANCY,
        _LOGIN_RE,
        'LOGIN_NAME_RE = re.compile(r"[a-z0-9._-]{1,64}")',
        "login_name_fixture",
    ),
    (
        "login-length",
        _TENANCY,
        _LOGIN_RE,
        'LOGIN_NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,64}")',
        "login_name_fixture",
    ),
    ("login-no-strip", _TENANCY, _LOGIN_CANON, "value = raw.lower()", "login_name_fixture"),
    ("login-no-lower", _TENANCY, _LOGIN_CANON, "value = raw.strip()", "login_name_fixture"),
    # JavaScript's trim() set in place of Python's: the rows the languages disagree on.
    (
        "login-js-whitespace",
        _TENANCY,
        _LOGIN_CANON,
        'value = raw.strip(" \\t\\n\\r\\x0b\\x0c\\xa0\\u3000\\ufeff").lower()',
        "login_name_fixture",
    ),
    # The fixture itself: a verdict flipped on one row.
    (
        "login-fixture-row",
        _LOGIN_NAMES,
        '"name": "_admin",\n      "canonical": null,',
        '"name": "_admin",\n      "canonical": "_admin",',
        "login_name_fixture",
    ),
]

#: The suites a case's `-k` expression selects from. The whole `tests/` tree, so
#: a case never needs a file list kept beside it.
TEST_FILES = ["tests"]


def anchor_problems(cases: Iterable[tuple[str, pathlib.Path, str, str, str]]) -> list[str]:
    """Every case whose anchor does not match exactly one place in its file,
    as `label — path: anchor matched N times`. Shared by the harness, which
    refuses to run such a case, and by `tests/test_mutation_anchors.py`, which
    fails the suite on one."""
    texts: dict[pathlib.Path, str] = {}
    stale = []
    for label, path, anchor, _replacement, _expr in cases:
        if path not in texts:
            texts[path] = path.read_text() if path.exists() else ""
        count = texts[path].count(anchor)
        if count != 1:
            where = path.resolve().relative_to(ROOT.parent)
            stale.append(f"{label} — {where}: anchor matched {count} times")
    return stale


#: pytest's exit status when collection found tests but `-k` deselected them all.
#: Non-zero, and not a failure — a harness that reads "anything but 0" as a kill
#: reports a mutant nothing ran against as killed. Same trap as an empty
#: parametrize being a skip, one layer further out.
NO_TESTS_SELECTED = 5


def run(expr: str) -> tuple[int, str]:
    targets = list(TEST_FILES)
    proc = subprocess.run(
        [
            "uv",
            "run",
            "pytest",
            *targets,
            "-q",
            "-k",
            expr,
            "-x",
            "--no-header",
        ],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return proc.returncode, proc.stdout.strip().splitlines()[-1] if proc.stdout else ""


def tree_is_clean() -> bool:
    proc = subprocess.run(
        ["git", "status", "--porcelain", "app", "tests", "alembic", *map(str, EXTRA_TARGETS)],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    return not proc.stdout.strip()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("-k", dest="filter", default="", help="substring of the case label")
    args = parser.parse_args()

    if not tree_is_clean():
        print("app/, tests/, alembic/ or one of EXTRA_TARGETS has uncommitted changes —")
        print("commit first, so that a restore that doesn't happen is visible rather")
        print("than mixed in with your edits.")
        return 2

    failures = []
    if not CASES:
        print("no mutation cases yet: each rule's PR adds its own (see the docstring)")
        return 0
    selected = [case for case in CASES if args.filter in case[0]]
    if not selected:
        print(f"no case label contains {args.filter!r}")
        return 2

    for label, path, old, new, expr in selected:
        original = path.read_text()
        if original.count(old) != 1:
            print(f"SKIP  {label}: anchor matched {original.count(old)} times")
            failures.append(label)
            continue
        # The unmutated selection has to PASS before the mutant means anything:
        # a broken environment — a test DB migrated past
        # this tree's alembic head, a stale fixture — fails every selection
        # before the named assertion runs, and "any non-zero exit is a kill"
        # counted exactly that as 63 kills once. This also subsumes the NONE
        # check: exit 5 on a clean tree means the expression selects nothing.
        base_code, base_summary = run(expr)
        if base_code == NO_TESTS_SELECTED:
            print(
                f"NONE  {label}\n        -> -k {expr!r} selected no test in {', '.join(TEST_FILES)}"
            )
            failures.append(label)
            continue
        if base_code != 0:
            print(f"SICK  {label}\n        -> unmutated selection did not pass: {base_summary}")
            failures.append(label)
            continue
        backup = tempfile.mktemp()
        shutil.copy(path, backup)
        try:
            path.write_text(original.replace(old, new))
            code, summary = run(expr)
        finally:
            shutil.copy(backup, path)
        if code == 0:
            print(f"GREEN {label}\n        -> {summary}")
            failures.append(label)
            continue
        # A kill is a test FAILURE on the named assertion — pytest exit 1 with a
        # summary saying "failed" and no errors. A mutant that stops the file
        # importing, or breaks collection, produces errors, not failures, and an
        # error proves the mutant is a syntax accident rather than a semantic
        # fault the suite caught.
        killed = code == 1 and "failed" in summary and "error" not in summary
        if killed:
            print(f"RED   {label}\n        -> {summary}")
        else:
            print(f"ERROR {label}\n        -> exit {code}: {summary}")
            failures.append(label)
    if not tree_is_clean():
        print("\nWARNING: the tree is dirty after the run — a restore failed. `git diff`.")
        return 2
    if failures:
        print("\nFAILURES (surviving, sick, none, or error — each one a finding):")
        print(*(f"  - {label}" for label in failures), sep="\n")
        return 1
    print(f"\nall {len(selected)} mutants were killed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
