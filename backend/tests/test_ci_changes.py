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


@pytest.mark.parametrize(
    ("paths", "jobs"),
    [
        # Docs-only: the hand-off commits, a spec edit, agent material.
        (["HANDOFF.md", ".agents/handoff/2026-11.md"], set()),
        (["docs/schema.md", "docs/brief.md", "AGENTS.md"], set()),
        ([".agents/testing-and-review.md", "LICENSE", "frontend/README.md"], set()),
        # Backend-only.
        (["backend/tests/test_health.py"], {"backend"}),
        (["backend/app/main.py"], {"backend", "integration"}),
        (["backend/alembic/versions/x.py", "docs/schema.md"], {"backend", "integration"}),
        # Frontend-only.
        (["frontend/src/lib/format.test.ts"], {"frontend"}),
        (["frontend/src/App.tsx"], {"frontend", "integration"}),
        (["frontend/e2e/auth.spec.ts"], {"frontend", "integration"}),
        # Frontend files the backend suite reads.
        (["frontend/nginx/default.conf.template"], {"backend", "integration"}),
        (["frontend/src/lib/__fixtures__/api-error-codes.json"], {"backend", "frontend"}),
        (["frontend/src/i18n/manifest.json"], {"backend", "frontend", "integration"}),
        # A Markdown file a backend test reads.
        ([".agents/deployment-gate/README.md"], {"backend"}),
        # The policy itself, and a file no rule knows: everything.
        ([".github/workflows/ci.yml"], {"backend", "frontend", "integration"}),
        (["backend/ci_changes.py"], {"backend", "frontend", "integration"}),
        (["renovate.json"], {"backend", "frontend", "integration"}),
        # Nothing changed (an empty merge): no suite.
        ([], set()),
    ],
)
def test_classification(paths, jobs):
    assert ci_changes.classify(paths) == jobs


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
    own = {"ci_changes.py", "test_ci_changes.py"}
    for source in TRACKED:
        if not source.startswith("backend/") or not source.endswith(".py"):
            continue
        if Path(source).name in own:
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
