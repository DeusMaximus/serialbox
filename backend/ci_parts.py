"""Which test files each Backend part runs: the split of CI's backend suite (#205).

`.github/workflows/ci.yml` runs the backend suite as parallel **Backend part** jobs, one
per entry of `PARTS`, each against a Postgres service of its own (the suite migrates
and truncates the one database it is given, so two parts never share one). The
required **Backend** check is a job after them that passes only when every part
succeeded. A part is a list of whole test files, so a file whose tests start child
processes or read the whole tree runs whole, wherever it is.

Every file pytest collects from `tests/` is in exactly one part, written out below. A
new test file is assigned on purpose: until it is, `check` fails, and every part fails
with it, so CI is red. Each part job runs `check` against the matrix it belongs to
before anything is installed, then pytest over `files N`.

    python3 ci_parts.py check                   # the declaration against the tree
    python3 ci_parts.py files 2                 # part 2's files, for pytest
    python3 ci_parts.py times a.xml b.xml ...   # per-file seconds from JUnit XML
    python3 ci_parts.py times --propose 4 *.xml # a balanced assignment from them

Each part job writes its JUnit XML and uploads it (`backend-part-N-junit`); `times
--propose` over one run's reports is where a rebalance starts. Python here uses only
the standard library, like `ci_changes.py`: the check needs a checkout and the
runner's own `python3`, nothing installed.
"""

import argparse
import fnmatch
import os
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

BACKEND = Path(__file__).resolve().parent

# The parts, in matrix order: `Backend part (1)` runs the first. Paths are relative
# to backend/; within a part pytest runs the files in name order, as the whole suite
# does. Balanced by `times --propose 5` on CI's own times from a four-part run on
# 2026-12-13 (1628 seconds of tests in all); each part's comment is its share of them.
PARTS: tuple[tuple[str, ...], ...] = (
    # 326s
    (
        "tests/test_access_logging.py",
        "tests/test_acquisitions.py",
        "tests/test_auth_local.py",
        "tests/test_body_limits.py",
        "tests/test_containment.py",
        "tests/test_error_envelope.py",
        "tests/test_login_name_fixture.py",
        "tests/test_mcp_oauth_unreadable.py",
        "tests/test_refusal_redaction.py",
        "tests/test_request_methods.py",
        "tests/test_schema_constraints.py",
        "tests/test_schema_drift.py",
        "tests/test_schema_forms.py",
        "tests/test_schema_history.py",
        "tests/test_schema_tenancy.py",
    ),
    # 326s
    (
        "tests/test_auth_tables.py",
        "tests/test_ingress_generation.py",
        "tests/test_items.py",
        "tests/test_mcp_modern_hold.py",
        "tests/test_mutation_report.py",
        "tests/test_recovery_stdin.py",
        "tests/test_reference_currency_claim.py",
        "tests/test_reference_currency_fixture.py",
        "tests/test_refusal_provenance.py",
        "tests/test_release_artifacts.py",
        "tests/test_route_policy.py",
        "tests/test_schema_dated_facts.py",
        "tests/test_sign_in_changes.py",
        "tests/test_write_gate.py",
    ),
    # 326s
    (
        "tests/test_audit_privacy.py",
        "tests/test_auth_unrouted.py",
        "tests/test_ci_changes.py",
        "tests/test_ci_parts.py",
        "tests/test_ingress.py",
        "tests/test_item_lists.py",
        "tests/test_history.py",
        "tests/test_library_records.py",
        "tests/test_mcp_oauth.py",
        "tests/test_mcp_oauth_registrations.py",
        "tests/test_outside_logging.py",
        "tests/test_refusal_budget.py",
        "tests/test_schema_orm.py",
        "tests/test_records.py",
        "tests/test_tenancy.py",
        "tests/test_token_name_fixture.py",
        "tests/test_unstorable_text.py",
    ),
    # 326s
    (
        "tests/test_authorization.py",
        "tests/test_child_database.py",
        "tests/test_database_url.py",
        "tests/test_declared_only.py",
        "tests/test_deployment_hygiene.py",
        "tests/test_uvicorn_environment.py",
        "tests/test_first_claim_database.py",
        "tests/test_kept_exceptions.py",
        "tests/test_mcp.py",
        "tests/test_mcp_oauth_clients.py",
        "tests/test_mcp_oauth_tenancy.py",
        "tests/test_mutation_anchors.py",
        "tests/test_password_fixture.py",
        "tests/test_schema_catalog.py",
        "tests/test_schema_revision_stops.py",
    ),
    # 326s
    (
        "tests/test_audit.py",
        "tests/test_auth_oidc.py",
        "tests/test_auth_tokens.py",
        "tests/test_hold_observer.py",
        "tests/test_line_endings.py",
        "tests/test_membership_audit.py",
        "tests/test_claim_person.py",
        "tests/test_mutation_verdict.py",
        "tests/test_schema_nulls.py",
        "tests/test_schema_seeds.py",
        "tests/test_schema_vocabularies.py",
        "tests/test_settings.py",
        "tests/test_settings_errors.py",
        "tests/test_setup_url.py",
        "tests/test_suite_database.py",
    ),
)

# pytest's own default for `python_files`; pyproject.toml sets none.
PYTHON_FILES = ("test_*.py", "*_test.py")


def suite_files(backend: Path = BACKEND) -> list[str]:
    """The files pytest collects under `tests/` (`testpaths`), relative to backend/."""
    found = []
    for path in (backend / "tests").rglob("*.py"):
        relative = path.relative_to(backend)
        # pytest's default `norecursedirs` skips hidden directories; nothing else here
        # would match it.
        if any(part.startswith(".") for part in relative.parts[:-1]):
            continue
        if any(fnmatch.fnmatchcase(path.name, pattern) for pattern in PYTHON_FILES):
            found.append(relative.as_posix())
    return sorted(found)


def problems(parts=PARTS, backend: Path = BACKEND) -> list[str]:
    """Everything wrong with `parts` against the tree: empty when each file is in one."""
    found: list[str] = []
    seen: dict[str, list[int]] = defaultdict(list)
    for number, files in enumerate(parts, start=1):
        if not files:
            found.append(f"part {number} has no files")
        for name in files:
            seen[name].append(number)
    suite = suite_files(backend)
    for name in suite:
        if name not in seen:
            found.append(f"{name} is in no part: add it to one in ci_parts.py")
    for name, numbers in sorted(seen.items()):
        if len(numbers) > 1:
            listed = ", ".join(str(n) for n in numbers)
            found.append(f"{name} is in more than one part ({listed})")
        if name not in suite:
            found.append(f"{name} is in part {numbers[0]} but is no test file pytest collects")
    return found


def files(number: int, parts=PARTS) -> list[str]:
    if not 1 <= number <= len(parts) or not parts[number - 1]:
        raise SystemExit(f"there is no part {number}: ci_parts.py declares {len(parts)}")
    return sorted(parts[number - 1])


def file_times(reports: list[str]) -> dict[str, float]:
    """Seconds per test file, from pytest's JUnit XML (setup, call and teardown)."""
    times: dict[str, float] = defaultdict(float)
    # The reports are pytest's own output from this repository's runs; nothing else is
    # parsed here, so the standard library's parser is enough.
    for report in reports:
        for case in ET.parse(report).iter("testcase"):
            # classname is the module's dotted path, then any class: tests.test_x.Class
            module = case.get("classname", "").split(".")
            if len(module) < 2:
                continue
            times["/".join(module[:2]) + ".py"] += float(case.get("time") or 0)
    return dict(times)


def propose(times: dict[str, float], count: int) -> list[list[str]]:
    """The longest file first, each into the part with the least time so far."""
    parts: list[list[str]] = [[] for _ in range(count)]
    totals = [0.0] * count
    for name in sorted(times, key=lambda n: (-times[n], n)):
        emptiest = totals.index(min(totals))
        parts[emptiest].append(name)
        totals[emptiest] += times[name]
    return [sorted(part) for part in parts]


def _write_summary(text: str) -> None:
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as out:
            out.write(text)


def _check(args: argparse.Namespace) -> int:
    found = problems()
    if args.total is not None and args.total != len(PARTS):
        found.append(
            f"the matrix has {args.total} part job(s) and ci_parts.py declares {len(PARTS)}"
        )
    if args.part is not None and args.index is not None and args.part != args.index + 1:
        found.append(f"matrix entry {args.index + 1} is named part {args.part}")
    if found:
        text = "### The backend suite's parts are wrong\n\n" + "".join(
            f"- {line}\n" for line in found
        )
        _write_summary(text + "\n")
        sys.stdout.write(text)
        return 1
    count = len(suite_files())
    sys.stdout.write(f"{count} test files, each in one of {len(PARTS)} parts\n")
    if args.part is not None:
        names = files(args.part)
        _write_summary(
            f"### Backend part {args.part} of {len(PARTS)}: {len(names)} of {count} files\n\n"
            + "".join(f"- `{name}`\n" for name in names)
            + "\n"
        )
    return 0


def _times(args: argparse.Namespace) -> int:
    times = file_times(args.reports)
    lines = ["| File | Seconds |", "| --- | ---: |"]
    lines += [f"| `{n}` | {times[n]:.0f} |" for n in sorted(times, key=lambda n: -times[n])]
    lines.append(f"| total | {sum(times.values()):.0f} |")
    if args.propose:
        lines += ["", "Proposed parts:", ""]
        for number, part in enumerate(propose(times, args.propose), start=1):
            seconds = sum(times[n] for n in part)
            lines.append(f"- part {number}, {seconds:.0f}s: " + ", ".join(part))
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="every test file in exactly one part")
    check.add_argument("--total", type=int, help="the matrix's job count (strategy.job-total)")
    check.add_argument("--part", type=int, help="this job's part (matrix.part)")
    check.add_argument("--index", type=int, help="this job's matrix index (strategy.job-index)")
    show = commands.add_parser("files", help="one part's files, one a line")
    show.add_argument("number", type=int)
    times = commands.add_parser("times", help="per-file seconds from JUnit XML reports")
    times.add_argument("reports", nargs="+")
    times.add_argument("--propose", type=int, metavar="N", help="and a balanced N-part split")
    args = parser.parse_args(argv)

    if args.command == "check":
        return _check(args)
    if args.command == "files":
        sys.stdout.write("\n".join(files(args.number)) + "\n")
        return 0
    return _times(args)


if __name__ == "__main__":
    raise SystemExit(main())
