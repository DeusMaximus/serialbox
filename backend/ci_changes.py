"""Decide which CI jobs a change runs: the first job of `.github/workflows/ci.yml`.

Python uses only the standard library, so the job needs a checkout and the runner's
own `python3`, nothing installed. Each changed path takes the jobs of the first rule
it matches (`RULES`, in order), and a change runs the union of its paths' jobs. A
path that no rule matches runs every job: an unclassified file is never a reason to
skip a suite. `.agents/testing-and-review.md` → CI is the policy in prose, and
`tests/test_ci_changes.py` holds the rules to what the suites actually read.

Patterns are `fnmatch` patterns over repository-relative paths, where `*` also
matches `/`: `frontend/nginx/*` is everything under that directory.
"""

import argparse
import fnmatch
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
JOBS = ("backend", "frontend", "integration")

ALL = frozenset(JOBS)
BACKEND = frozenset({"backend"})
FRONTEND = frozenset({"frontend"})
INTEGRATION = frozenset({"integration"})
NONE: frozenset[str] = frozenset()

# (pattern, jobs, why). First match wins, so the narrow exceptions come before the
# directory they sit in.
RULES: tuple[tuple[str, frozenset[str], str], ...] = (
    # The policy itself, and what every job's checkout is read through.
    (".github/workflows/ci.yml", ALL, "the CI workflow"),
    ("backend/ci_changes.py", ALL, "this classifier"),
    (".gitattributes", ALL, "line endings of every file"),
    # Files outside backend/ that the backend suite or its helpers read.
    (".github/workflows/release-*.yml", BACKEND, "named by the release helpers' tests"),
    (".agents/deployment-gate/*", BACKEND, "read by test_deployment_hygiene"),
    ("deploy/*", BACKEND, "read by the deployment gate and its tests"),
    ("release.env.example", BACKEND, "read by test_release_artifacts"),
    ("docs/schema.md", BACKEND, "the schema spec; the schema tests read its lists"),
    (".claude/launch.json", BACKEND, "the API's starter; read by test_uvicorn_environment"),
    ("docker-compose.yml", BACKEND | INTEGRATION, "the packaged stack; release tests"),
    ("docker-compose.build.yml", BACKEND | INTEGRATION, "the packaged stack; release tests"),
    ("docker-compose.dev.yml", INTEGRATION, "the e2e database"),
    (".env.example", BACKEND | INTEGRATION, "the packaged stack's configuration; release tests"),
    ("frontend/nginx/*", BACKEND | INTEGRATION, "the ingress; generated from the registry"),
    ("frontend/src/lib/__fixtures__/*", BACKEND | FRONTEND, "the fixtures both suites read"),
    ("frontend/src/i18n/manifest.json", ALL, "the language manifest; read by test_settings"),
    # Documentation: no suite reads a Markdown file but the two above.
    ("*.md", NONE, "documentation"),
    # Backend: tests and offline helpers run in Backend only; the app runs in both.
    ("backend/tests/*", BACKEND, "the backend suite"),
    ("backend/deployment_gate.py", BACKEND, "the release gate's harness"),
    ("backend/promote_release.py", BACKEND, "the release workflow's helper"),
    ("backend/mutation_test.py", BACKEND, "the mutation harness"),
    ("backend/*", BACKEND | INTEGRATION, "the API, its image and its migrations"),
    # Frontend: unit tests and the lint scripts run in Frontend only.
    ("frontend/src/*.test.ts", FRONTEND, "a vitest file"),
    ("frontend/src/*.test.tsx", FRONTEND, "a vitest file"),
    ("frontend/scripts/*", FRONTEND, "the lint and report scripts"),
    ("frontend/*", FRONTEND | INTEGRATION, "the web app, its image and the e2e suite"),
    # The rest of the documentation and agent material: no suite reads it.
    ("LICENSE", NONE, "documentation"),
    (".agents/*", NONE, "process material"),
    ("docs/*", NONE, "documentation"),
    (".claude/*", NONE, "the cloud-session hook; CI never runs it"),
    (".gitignore", NONE, "untracked files only"),
)


def rule_for(path: str) -> tuple[str, frozenset[str], str] | None:
    for rule in RULES:
        if fnmatch.fnmatchcase(path, rule[0]):
            return rule
    return None


def jobs_for(path: str) -> frozenset[str]:
    rule = rule_for(path)
    return ALL if rule is None else rule[1]


def classify(paths: list[str]) -> frozenset[str]:
    jobs: frozenset[str] = NONE
    for path in paths:
        jobs |= jobs_for(path)
    return jobs


def changed_paths(base: str, head: str, root: Path = ROOT) -> list[str]:
    # --no-renames: a file moved out of backend/ must still count as a backend change.
    out = subprocess.check_output(
        ["git", "-C", str(root), "diff", "--name-only", "--no-renames", "-z", base, head]
    )
    return [p for p in out.decode().split("\0") if p]


def _write(name: str, text: str) -> None:
    target = os.environ.get(name)
    if target:
        with open(target, "a", encoding="utf-8") as out:
            out.write(text)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", help="the commit the change is measured from")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--all", metavar="REASON", help="run every job, for this reason")
    parser.add_argument(
        "--scope",
        choices=("diff", "full"),
        default="diff",
        help="full: any change that runs a job runs all three (the public-repository switch)",
    )
    args = parser.parse_args(argv)

    rows: list[str] = []
    if args.all or not args.base:
        jobs, reason = ALL, args.all or "no base commit to compare with"
    else:
        try:
            paths = changed_paths(args.base, args.head)
        except subprocess.CalledProcessError:
            paths = None
        if paths is None:
            jobs, reason = ALL, f"could not diff {args.base}..{args.head}"
        else:
            jobs = classify(paths)
            reason = f"{len(paths)} changed path(s) since {args.base[:12]}"
            for path in paths:
                rule = rule_for(path)
                matched = "no rule: every job" if rule is None else f"`{rule[0]}` ({rule[2]})"
                names = ", ".join(sorted(jobs_for(path))) or "none"
                rows.append(f"| `{path}` | {matched} | {names} |")
            if args.scope == "full" and jobs:
                jobs, reason = ALL, reason + "; scope is full"

    outputs = "".join(f"{job}={'true' if job in jobs else 'false'}\n" for job in JOBS)
    _write("GITHUB_OUTPUT", outputs)
    summary = [f"### CI scope: {', '.join(j for j in JOBS if j in jobs) or 'no suite'}", ""]
    summary += [reason, ""]
    if rows:
        summary += ["| Path | Rule | Jobs |", "| --- | --- | --- |", *rows, ""]
    _write("GITHUB_STEP_SUMMARY", "\n".join(summary) + "\n")
    sys.stdout.write(outputs + "\n".join(summary) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
