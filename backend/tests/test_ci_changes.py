"""The CI classifier (`ci_changes.py`) against the files the suites really read.

A rule that sends a file to too few jobs skips a suite that would have failed, so the
risky direction is a file outside `backend/` that backend code reads, routed away
from Backend. The guard below finds every such read it can see in the backend's own
Python (a string constant, or a chain of `/` joins of them, naming a tracked path
outside `backend/`) and requires its files to run Backend. It sees literals only: a
path assembled at run time from variables is the classifier's rules to get right.
"""

import ast
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))

import ci_changes  # noqa: E402

TRACKED = subprocess.check_output(["git", "-C", str(ROOT), "ls-files"], text=True).split()
# The backend code the guard reads: tracked, and new files not yet committed, so a test
# that reads a file outside backend/ fails before its first commit, not only in CI.
SOURCES = subprocess.check_output(
    ["git", "-C", str(ROOT), "ls-files", "--cached", "--others", "--exclude-standard", "backend"],
    text=True,
).split()


EVERY = {"backend", "frontend", "integration"}
BACK, FRONT, INTEG = {"backend"}, {"frontend"}, {"integration"}

# One path per rule, and the jobs it must run: the policy, written down a second time
# on purpose, so that changing a rule's verdict fails here. Each path's first match is
# the rule it stands for (`test_every_rule_has_a_pinned_path`). Where a verdict rests
# on a read, the read is named.
PINNED = {
    ".github/workflows/ci.yml": EVERY,
    "backend/ci_changes.py": EVERY,
    ".gitattributes": EVERY,  # every file's line endings; test_line_endings reads it
    ".github/workflows/release-candidate.yml": BACK,  # named by test_release_artifacts
    ".agents/deployment-gate/README.md": BACK,  # read by test_deployment_hygiene
    "deploy/caddy/Caddyfile": BACK,  # read by deployment_gate.py
    "release.env.example": BACK,  # read by test_release_artifacts
    "docs/schema.md": BACK,  # read by tests/schema_doc.py, the schema tests' literal lists
    "docker-compose.yml": BACK | INTEG,  # the packaged stack; read by test_release_artifacts
    "docker-compose.build.yml": BACK | INTEG,  # COMPOSE_FILE in the Integration leg
    "docker-compose.dev.yml": INTEG,  # the leg's "Start Postgres" step
    ".env.example": BACK | INTEG,  # test_release_artifacts; "Prepare CI configuration"
    "frontend/nginx/default.conf.template": BACK | INTEG,  # test_ingress_generation; the web image
    "frontend/src/lib/__fixtures__/api-error-codes.json": BACK | FRONT,  # both catalogue suites
    "frontend/src/lib/__fixtures__/login-names.json": BACK | FRONT,  # both sign-in name suites
    "frontend/src/lib/__fixtures__/passwords.json": BACK | FRONT,  # both password suites
    "frontend/src/lib/__fixtures__/token-names.json": BACK | FRONT,  # both token name suites
    "frontend/src/i18n/manifest.json": EVERY,  # the app, and test_settings
    "HANDOFF.md": set(),
    "backend/tests/test_health.py": BACK,
    "backend/deployment_gate.py": BACK,
    "backend/promote_release.py": BACK,
    "backend/mutation_test.py": BACK,
    "backend/app/main.py": BACK | INTEG,
    "frontend/src/lib/format.test.ts": FRONT,
    "frontend/src/App.test.tsx": FRONT,
    "frontend/scripts/check-palette.mjs": FRONT,  # `npm run lint`
    "frontend/src/main.tsx": FRONT | INTEG,
    "LICENSE": set(),
    ".agents/handoff/notes.txt": set(),
    "docs/diagram.svg": set(),
    ".claude/launch.json": BACK,  # read by test_uvicorn_environment
    ".claude/hooks/session-start.sh": set(),
    ".gitignore": set(),
}


@pytest.mark.parametrize(("path", "jobs"), sorted(PINNED.items()))
def test_pinned_path_runs_its_jobs(path, jobs):
    assert ci_changes.jobs_for(path) == jobs


def test_every_rule_has_a_pinned_path():
    """A new rule, or a pinned path that stopped reaching its rule, fails here."""
    reached = {ci_changes.rule_for(path)[0] for path in PINNED}
    assert [rule[0] for rule in ci_changes.RULES if rule[0] not in reached] == []


@pytest.mark.parametrize(
    ("paths", "jobs"),
    [
        # Docs-only: the hand-off commits, a spec edit, agent material.
        (["HANDOFF.md", ".agents/handoff/2026-11.md"], set()),
        (["docs/brief.md", "AGENTS.md", "frontend/README.md"], set()),
        # The schema spec is the one doc a suite reads: its lists are the tests' literals.
        (["docs/schema.md", "AGENTS.md"], BACK),
        # A change runs the union of its paths' jobs, whatever order they come in.
        (["backend/alembic/versions/x.py", "docs/schema.md"], BACK | INTEG),
        (["docs/schema.md", "frontend/src/lib/format.test.ts", "backend/tests/x.py"], BACK | FRONT),
        # A path no rule knows runs everything.
        (["renovate.json"], EVERY),
        # Nothing changed (an empty merge): no suite.
        ([], set()),
    ],
)
def test_classification(paths, jobs):
    assert ci_changes.classify(paths) == jobs


def _git(root: Path, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-C", str(root), "-c", "user.name=ci", "-c", "user.email=ci@example.com", *args],
        text=True,
    ).strip()


def test_a_file_moved_out_of_backend_counts_as_a_backend_change(tmp_path):
    _git(tmp_path, "init", "-q")
    (tmp_path / "backend").mkdir()
    # Enough identical content that git would call the move a rename.
    (tmp_path / "backend" / "notes.py").write_text("# unchanged\n" * 20)
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "base")
    (tmp_path / "docs").mkdir()
    _git(tmp_path, "mv", "backend/notes.py", "docs/notes.md")
    _git(tmp_path, "commit", "-qm", "move")
    paths = ci_changes.changed_paths("HEAD^", "HEAD", root=tmp_path)
    assert sorted(paths) == ["backend/notes.py", "docs/notes.md"]
    assert "backend" in ci_changes.classify(paths)


def _main(monkeypatch, tmp_path, argv, paths=None, fails=False):
    """Run main() as the workflow does; return its outputs as a dict."""
    out = tmp_path / "output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "summary"))

    def changed(base, head, root=ci_changes.ROOT):
        if fails:
            raise subprocess.CalledProcessError(128, ["git", "diff"])
        return paths

    monkeypatch.setattr(ci_changes, "changed_paths", changed)
    assert ci_changes.main(argv) == 0
    return dict(line.split("=") for line in out.read_text().split())


def _ran(outputs):
    assert set(outputs) == EVERY and set(outputs.values()) <= {"true", "false"}
    return {job for job, value in outputs.items() if value == "true"}


@pytest.mark.parametrize(
    ("scope", "paths", "jobs"),
    [
        ("diff", ["backend/tests/x.py"], BACK),
        ("diff", ["frontend/src/main.tsx"], FRONT | INTEG),
        ("diff", ["HANDOFF.md"], set()),
        # No --scope given is diff.
        (None, ["frontend/src/main.tsx"], FRONT | INTEG),
        # The public-repository switch: a change that runs one job runs all three...
        ("full", ["backend/tests/x.py"], EVERY),
        ("full", ["frontend/src/main.tsx"], EVERY),
        # ...and a docs-only change still runs none.
        ("full", ["HANDOFF.md"], set()),
    ],
)
def test_main_writes_the_jobs_for_its_scope(monkeypatch, tmp_path, scope, paths, jobs):
    argv = ["--base", "b" * 40] + ([] if scope is None else ["--scope", scope])
    assert _ran(_main(monkeypatch, tmp_path, argv, paths)) == jobs


@pytest.mark.parametrize(
    "argv",
    [
        ["--all", "workflow_dispatch"],  # dispatch, and the release gate
        ["--all", "workflow_dispatch", "--base", "b" * 40],  # --all wins over a base
        [],  # no base to compare with
    ],
)
def test_main_runs_everything_without_a_diff(monkeypatch, tmp_path, argv):
    assert _ran(_main(monkeypatch, tmp_path, argv, paths=["HANDOFF.md"])) == EVERY


def test_main_runs_everything_when_the_diff_fails(monkeypatch, tmp_path):
    outputs = _main(monkeypatch, tmp_path, ["--base", "b" * 40], fails=True)
    assert _ran(outputs) == EVERY


def test_every_tracked_file_matches_a_declared_rule():
    """The fallback is for files that don't exist yet; a tracked file is classified."""
    assert TRACKED, "git ls-files returned nothing"
    unmatched = [path for path in TRACKED if ci_changes.rule_for(path) is None]
    assert unmatched == []


def _literal_paths(tree: ast.AST) -> set[str]:
    """String constants, and `/` chains of them, that aren't docstrings."""
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
    }
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in docstrings:
                found.add(node.value)
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            parts: list[str] = []
            while isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
                if not (isinstance(node.right, ast.Constant) and isinstance(node.right.value, str)):
                    break
                parts.insert(0, node.right.value)
                node = node.left
            if len(parts) > 1:
                found.add("/".join(parts))
    return found


# A bare top-level directory name is a join's first segment (`ROOT / "frontend" /
# "nginx"`, whose whole chain is checked too) or a `cwd=`, not a read of every file.
NOT_READS = {"frontend"}


def _backend_reads() -> dict[str, set[str]]:
    """Tracked paths outside backend/ named by backend code, with the files naming them."""
    reads: dict[str, set[str]] = {}
    # The classifier and this file name paths as data; so do mutation_test.py's cases,
    # whose anchors all sit in ci_changes.py, and CI never runs the harness itself.
    own = {"ci_changes.py", "test_ci_changes.py", "mutation_test.py"}
    for source in SOURCES:
        if not source.startswith("backend/") or not source.endswith(".py"):
            continue
        # An unstaged deletion is still in the index; it reads nothing any more.
        if Path(source).name in own or not (ROOT / source).exists():
            continue
        tree = ast.parse((ROOT / source).read_text(encoding="utf-8"))
        for literal in _literal_paths(tree):
            name = literal.removeprefix("./").rstrip("/")
            if not name or name in NOT_READS or name.startswith("backend"):
                continue
            if any(c.isspace() for c in name):
                continue
            for path in TRACKED:
                if path == name or path.startswith(name + "/"):
                    reads.setdefault(path, set()).add(source)
    return reads


def test_files_backend_code_names_run_backend():
    reads = _backend_reads()
    # The guard has to see the reads it exists for, or it proves nothing: one from a
    # plain literal, one from a `/` chain, one Markdown file.
    assert {
        "release.env.example",
        "frontend/nginx/15-serialbox-server-names.envsh",
        ".agents/deployment-gate/README.md",
    } <= set(reads)
    missed = {
        path: sorted(sources)
        for path, sources in reads.items()
        if "backend" not in ci_changes.jobs_for(path)
    }
    assert missed == {}
