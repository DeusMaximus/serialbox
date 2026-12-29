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
the finding; SICK, NONE and ERROR verdicts are harness findings, not kills, and a
WRONG one (below) is a finding about the case.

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

A kill's line names the test that went red: the first FAILED line of pytest's
short test summary (`-rf`), cut to its node id. The run stops at that failure
(`-x`), so a test the mutant would also have failed later is not named. That
node id is what a PR's mutation table puts in its "goes red" column (#74).

A case may name the tests it was written for, as a sixth element: a tuple of
node ids, each a test file, a test in it, or one parametrization of a test
(`tests/test_a.py`, `tests/test_a.py::test_x`, `tests/test_a.py::test_x[3]`).
A kill whose first failure is the one it names reads RED. A kill stopped first by
another test runs the named test alone against the same mutant, still under the
case's `-k`: RED if it goes red, and **WRONG** if it passes, because the case's
own test does not see its mutant (#78).

A case naming several tests owes a kill by each of them (#106). Its kill runs the
named tests alone against the same mutant, under its `-k` and without `-x`, and
reads every FAILED line: RED when each named entry has a failure that is it or
under it, **BLIND** when some have none, naming those, and WRONG when none has.
A case that means "any one of these" says so with `AnyOf(tests, why)`, and is
judged as a case naming one test was before.

Every run has a time limit, `DEFAULT_LIMIT` unless the case sets its own as a
seventh element, a `Limit`, after the tests it names. A run that reaches it is
stopped whole, with everything it started, and says nothing of a test. An
unmutated selection stopped that way is SICK, never a kill. A mutant stopped that
way is a kill only for a case whose `Limit` says it `hangs`, and **HANG**, a
finding, for any other. A case that expects a hang runs the tests it names alone,
unmutated and mutated, since a stopped run cannot say which test hung (#87).

Restores from a backup in a `finally`, and refuses to start unless the tree is
clean, so an interrupted run is obvious in `git status`. A `finally` runs only when
Python unwinds, so neither the restore nor a run's stop rests on one alone (#229):
SIGINT, SIGTERM and SIGHUP raise `Stopped` where they land, so that each `finally`
runs before the harness ends by the same signal; and whatever ends the harness without
unwinding it (SIGKILL, or a second signal mid-restore) closes two pipes only the
harness holds. One is the standard input of `RUN_KEEPER`, which stops the run in
progress, and the other that of `MUTANT_GUARD`, which writes the mutated file's
backup back.
"""

import argparse
import contextlib
import dataclasses
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from collections import defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from typing import NamedTuple

ROOT = pathlib.Path(__file__).resolve().parent
#: Paths outside `app/`, `tests/` and `alembic/` that a case may mutate. Each one
#: joins the clean-tree check, so a failed restore there is visible too.
EXTRA_TARGETS: list[pathlib.Path] = [
    ROOT.parent / "frontend/src/lib/__fixtures__/api-error-codes.json",
    ROOT.parent / "frontend/src/lib/__fixtures__/login-names.json",
    ROOT.parent / "frontend/src/lib/__fixtures__/passwords.json",
    ROOT.parent / "frontend/src/lib/__fixtures__/token-names.json",
    ROOT.parent / "frontend/src/lib/__fixtures__/reference-currencies.json",
    ROOT.parent / "frontend/nginx/default.conf.template",
    ROOT.parent / "frontend/nginx/15-serialbox-server-names.envsh",
    ROOT / "Dockerfile",
    ROOT / "ingress_matrix.py",
    ROOT / "ci_changes.py",
    ROOT.parent / "docs/schema.md",
    ROOT.parent / ".env.example",
    ROOT.parent / "release.env.example",
    ROOT.parent / "docker-compose.yml",
    ROOT / "mutation_test.py",
    ROOT / "scripts/first_claim_database.py",
    ROOT.parent / ".claude/launch.json",
]


@dataclasses.dataclass(frozen=True)
class Limit:
    """How long each of a case's runs may take before it is stopped, and whether the
    case expects its mutant never to end (#87)."""

    #: Wall-clock seconds for one run: `uv run`, collection, migrations and the tests.
    seconds: float
    #: The mutant is expected never to end, so a mutant run stopped at the limit is a
    #: kill. Such a case runs only the tests it names, unmutated and mutated: a run the
    #: limit stops names no test, so its own tests are the whole run.
    hangs: bool = False


#: The limit of every run whose case sets none: about fifteen times the slowest run any
#: case made when #87 measured them (`-k 'refusal_redaction or refusal_provenance'`, 41
#: seconds, the whole suite's 3,544 tests taking ten minutes), and short of for ever.
DEFAULT_LIMIT = Limit(600)


@dataclasses.dataclass(frozen=True)
class AnyOf:
    """A case's named tests when any one of them going red is its kill (#106). A case
    that names several tests in a plain tuple owes a kill by each; this one owes a kill
    by one, as a case naming one test does, and says why that is what it means."""

    #: Two or more node ids, as a plain tuple of them would be.
    tests: tuple[str, ...]
    #: Why one is enough: the sentence a reader of the case needs, never empty.
    why: str


#: A case: `(label, file, exact source to replace, replacement, -k expression)`,
#: optionally a sixth element, the node ids of the tests it expects to go red (#78),
#: a tuple when it expects each to (#106) and an `AnyOf` when one is enough, and after
#: those, optionally, a seventh: its own `Limit` (#87).
Named = tuple[str, ...] | AnyOf
Case = (
    tuple[str, pathlib.Path, str, str, str]
    | tuple[str, pathlib.Path, str, str, str, Named]
    | tuple[str, pathlib.Path, str, str, str, Named, Limit]
)

#: The cases. Each rule's PR adds its own.
CASES: list[Case] = []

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
    ("ci-schema-doc", "docs/schema.md", "BACKEND", "NONE"),
    ("ci-claude-launch", ".claude/launch.json", "BACKEND", "NONE"),
    ("ci-compose", "docker-compose.yml", "BACKEND | INTEGRATION", "BACKEND"),
    ("ci-compose-build", "docker-compose.build.yml", "BACKEND | INTEGRATION", "BACKEND"),
    ("ci-compose-dev", "docker-compose.dev.yml", "INTEGRATION", "NONE"),
    ("ci-env-example", ".env.example", "BACKEND | INTEGRATION", "INTEGRATION"),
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

# --- #21: the password and token-name rules, held by tests/test_password_fixture.py and
# tests/test_token_name_fixture.py against the fixtures the frontend's
# src/lib/password.test.ts and src/lib/tokenName.test.ts read too. The service side
# only, as for #10: the browser's mutants are vitest's, run by hand.
_CREDENTIALS = ROOT / "app/auth/credentials.py"
_AUTH = ROOT / "app/services/auth.py"
_TOKENS = ROOT / "app/services/tokens.py"
_PASSWORDS = ROOT.parent / "frontend/src/lib/__fixtures__/passwords.json"
_TOKEN_NAMES = ROOT.parent / "frontend/src/lib/__fixtures__/token-names.json"
_UTF16 = 'len(password.encode("utf-16-le")) // 2'
CASES += [
    (
        "pw-floor",
        _CREDENTIALS,
        "MIN_PASSWORD_LENGTH = 12",
        "MIN_PASSWORD_LENGTH = 11",
        "password_fixture",
    ),
    (
        "pw-ceiling",
        _CREDENTIALS,
        "MAX_PASSWORD_LENGTH = 1024",
        "MAX_PASSWORD_LENGTH = 1025",
        "password_fixture",
    ),
    # The browser's old count, UTF-16 units, at each limit on its own.
    (
        "pw-floor-utf16",
        _AUTH,
        "if len(password) < credentials.MIN_PASSWORD_LENGTH:",
        f"if {_UTF16} < credentials.MIN_PASSWORD_LENGTH:",
        "password_fixture",
    ),
    (
        "pw-ceiling-utf16",
        _AUTH,
        "if len(password) > credentials.MAX_PASSWORD_LENGTH:",
        f"if {_UTF16} > credentials.MAX_PASSWORD_LENGTH:",
        "password_fixture",
    ),
    # A password trimmed before it is counted.
    (
        "pw-strip",
        _AUTH,
        "if len(password) < credentials.MIN_PASSWORD_LENGTH:",
        "if len(password.strip()) < credentials.MIN_PASSWORD_LENGTH:",
        "password_fixture",
    ),
    (
        "pw-fixture-row",
        _PASSWORDS,
        '"code": "auth.password_too_short",\n      "why": "6 emoji',
        '"code": null,\n      "why": "6 emoji',
        "password_fixture",
    ),
    (
        "tokname-limit",
        _TOKENS,
        "MAX_NAME_LENGTH = 100",
        "MAX_NAME_LENGTH = 101",
        "token_name_fixture",
    ),
    (
        "tokname-no-strip",
        _TOKENS,
        "stripped = name.strip()",
        "stripped = name",
        "token_name_fixture",
    ),
    # JavaScript's trim() set in place of Python's: the rows the languages disagree on.
    (
        "tokname-js-whitespace",
        _TOKENS,
        "stripped = name.strip()",
        'stripped = name.strip(" \\t\\n\\r\\x0b\\x0c\\xa0\\u3000\\ufeff")',
        "token_name_fixture",
    ),
    # The limit on the name as sent, the old `maxLength`'s reading.
    (
        "tokname-unstripped-length",
        _TOKENS,
        "if len(stripped) > MAX_NAME_LENGTH:",
        "if len(name) > MAX_NAME_LENGTH:",
        "token_name_fixture",
    ),
    (
        "tokname-utf16",
        _TOKENS,
        "if len(stripped) > MAX_NAME_LENGTH:",
        'if len(stripped.encode("utf-16-le")) // 2 > MAX_NAME_LENGTH:',
        "token_name_fixture",
    ),
    (
        "tokname-fixture-row",
        _TOKEN_NAMES,
        '"stored": null,\n      "code": "value.out_of_range",\n      "why": "101 characters:',
        '"stored": "n",\n      "code": null,\n      "why": "101 characters:',
        "token_name_fixture",
    ),
]

# --- #8: an MCP grant's ending is audited with its tenant (rules 15 and 17), held by
# tests/test_mcp_oauth_tenancy.py. One case per grant-ending path, each broken on its
# own; one per place the grant record's tenant is written or carried; and one that
# puts the tenant in an issued token, which the payload test must see.
_MCP_OAUTH = ROOT / "app/auth/mcp_oauth.py"
_OIDC = ROOT / "app/services/oidc.py"
_GRANT_TENANCY = "mcp_oauth_tenancy"
_GRANT_TESTS = "tests/test_mcp_oauth_tenancy.py::"
#: Each grant-ending path, as issued and after a refresh, rebind purge included (#78).
_EVERY_ENDING = (
    f"{_GRANT_TESTS}test_every_grant_ending_records_the_principal_and_tenant_it_was_issued_to",
)
CASES += [
    # The paths that end a grant: a client's revocation, either half…
    (
        "grant-revoke-no-tenant",
        _MCP_OAUTH,
        "principal=_binding_principal(handle[1], tenant_id),",
        "principal=_binding_principal(handle[1], None),",
        _GRANT_TENANCY,
        _EVERY_ENDING,
    ),
    # …a refresh whose response names another identity (exchange or request)…
    (
        "grant-upstream-no-tenant",
        _MCP_OAUTH,
        "principal=_binding_principal(transition.binding, transition.tenant_id),",
        "principal=_binding_principal(transition.binding, None),",
        _GRANT_TENANCY,
        _EVERY_ENDING,
    ),
    # …and the host-side rebind purge. Since #124 a grant's row stores its tenant beside
    # the record, and names the same one, so only a row that stores none (a grant from
    # before #124) shows the record's own tenant missing.
    (
        "grant-purge-no-tenant",
        _OIDC,
        'tenant_id = tenant_uuid(record.get("tenant_id")) if record is not None else None',
        "tenant_id = None",
        "a_grant_from_before_124",
        (
            f"{_GRANT_TESTS}test_a_grant_from_before_124_is_attributed_from_its_record_when_it_is_read",
        ),
    ),
    # Where the record's tenant comes from: the issuing principal at issuance…
    (
        "grant-issued-no-tenant",
        _MCP_OAUTH,
        "transition.tenant_id = verdict.caller.tenant_id",
        "transition.tenant_id = None",
        _GRANT_TENANCY,
        _EVERY_ENDING,
    ),
    # …the record itself at a refresh, read before anything can refuse…
    (
        "grant-refresh-drops-tenant",
        _MCP_OAUTH,
        "transition.tenant_id = current.tenant_id",
        "transition.tenant_id = None",
        _GRANT_TENANCY,
        _EVERY_ENDING,
    ),
    # …and the write that keeps it in the record.
    (
        "grant-record-no-tenant",
        _MCP_OAUTH,
        "record.tenant_id = transition.tenant_id",
        "record.tenant_id = None",
        _GRANT_TENANCY,
        _EVERY_ENDING,
    ),
    # The tenant in an issued token's payload, under a key that does not say so.
    (
        "grant-token-carries-tenant",
        _MCP_OAUTH,
        "return transition.binding.as_claims()",
        'return {**transition.binding.as_claims(), "t": str(transition.tenant_id)}',
        _GRANT_TENANCY,
        (f"{_GRANT_TESTS}test_no_issued_token_carries_a_tenant_id",),
    ),
]

# --- #32: a refused token is described from the row it matched (rule 17), held by
# tests/test_auth_tokens.py's use-after-revoke tests. One case per field of the row,
# each broken on its own, the kind both ways, the tenant both ways (dropped, and
# filled in from the default tenant), and the description put back through the
# authorisation resolver, which is the defect #32 found.
_TOKENS = ROOT / "app/services/tokens.py"
_USE_AFTER_REVOKE = "use_after_revoke"
#: The test #32 wrote for the row's description: each field, two tenants, a membership
#: kept and deleted. The audit tests before it see some fields too (#78).
_DESCRIBED = ("tests/test_auth_tokens.py::test_use_after_revoke_describes_the_token_from_its_row",)
CASES += [
    (
        "token-refused-no-principal",
        _TOKENS,
        "        principal_id=row.principal_id,\n",
        "        principal_id=None,\n",
        _USE_AFTER_REVOKE,
        _DESCRIBED,
    ),
    (
        "token-refused-no-subject",
        _TOKENS,
        "principal_id=row.principal_id,\n        subject=str(row.id),",
        "principal_id=row.principal_id,\n        subject=None,",
        _USE_AFTER_REVOKE,
        _DESCRIBED,
    ),
    (
        "token-refused-kind-never-write",
        _TOKENS,
        "scopes=token_format.decode_scopes(row.scopes),",
        "scopes=frozenset(),",
        _USE_AFTER_REVOKE,
        _DESCRIBED,
    ),
    (
        "token-refused-kind-always-write",
        _TOKENS,
        "scopes=token_format.decode_scopes(row.scopes),",
        "scopes=frozenset({Scope.READ, Scope.WRITE}),",
        _USE_AFTER_REVOKE,
        _DESCRIBED,
    ),
    (
        "token-refused-no-tenant",
        _TOKENS,
        "tenant_id=membership.tenant_id if membership is not None else None,",
        "tenant_id=None,",
        _USE_AFTER_REVOKE,
        _DESCRIBED,
    ),
    (
        "token-refused-default-tenant",
        _TOKENS,
        "tenant_id=membership.tenant_id if membership is not None else None,",
        "tenant_id=(await tenancy.default_tenant(session)).id,",
        _USE_AFTER_REVOKE,
        _DESCRIBED,
    ),
    (
        "token-refused-through-the-resolver",
        _TOKENS,
        "principal=_refused_token(row),",
        "principal=await principal_for(session, row),",
        _USE_AFTER_REVOKE,
        (
            *_DESCRIBED,
            "tests/test_auth_tokens.py::"
            "test_use_after_revoke_names_the_grant_not_what_the_role_narrows_it_to",
        ),
    ),
]

# --- #19 and #58: the reference currency. #19 held the templates' setting and its
# read-once warning; #58 removed the setting, so what is held now is that no template
# names a currency, that every other setting of `.env.example` is still in the release
# template or named as left out, and that a bundle's `.env` reaches the migrate service:
# tests/test_release_artifacts.py. No revision seeds a currency and no later revision
# rewrites a stored one, whichever rows it would pick: tests/test_schema_seeds.py, which
# runs every revision from empty and every later revision down and up. Revision 003
# drops the `NOT NULL` an earlier revision 001 created, and stops on its way down on a
# `host` audit row: the same file, and tests/test_schema_revision_stops.py.
_SOURCE_ENV = ROOT.parent / ".env.example"
_RELEASE_ENV = ROOT.parent / "release.env.example"
_NO_CURRENCY = "no_template_names_a_currency"
_SWEEP = "released_or_left_out"
_REACHES = "reaches_the_first_migration"
_KEPT = "no_later_revision_rewrites"
_FROM_EMPTY = "migrated_from_empty_holds_no_reference_currency"
_EARLIER_001 = "an_earlier_001_built"
_REV1 = ROOT / "alembic/versions/20261122_001_every_table_in_docs_schema.py"
_REV2 = ROOT / "alembic/versions/20261130_002_forms_link_ends_and_tag_settings.py"
_REV3 = ROOT / "alembic/versions/20261202_003_reference_currency_chosen_at_claim.py"
_RELEASE_ARTIFACTS = "tests/test_release_artifacts.py"
_SEEDS = "tests/test_schema_seeds.py"
_T_NO_CURRENCY = (f"{_RELEASE_ARTIFACTS}::test_no_template_names_a_currency_or_a_setting_for_one",)
_T_KEPT = (f"{_SEEDS}::test_no_later_revision_rewrites_a_stored_reference_currency",)
#: The sweep #19 wrote: every setting `.env.example` documents is in the release
#: template or named as left out, and the release template has none of its own (#82).
_T_SWEEP = (
    f"{_RELEASE_ARTIFACTS}::"
    "test_every_setting_the_source_template_documents_is_released_or_left_out_for_a_reason",
)
_T_FROM_EMPTY = (
    f"{_SEEDS}::test_a_database_migrated_from_empty_holds_no_reference_currency_at_any_revision",
)
_T_EARLIER_001 = (
    f"{_SEEDS}::test_revision_003_on_a_database_an_earlier_001_built_leaves_the_stored_currency",
)
#: A statement that writes a currency nobody chose, as a revision might: its `WHERE`
#: follows.
_WRITES = "    op.execute(\"UPDATE tenant_settings SET reference_currency = 'USD'"
_SEED_001 = "        \"SELECT id, 'en-AU', 'UTC' FROM tenant WHERE is_default\"\n    )\n"
_NOT_NULL_003 = (
    '    op.alter_column("tenant_settings", "reference_currency", existing_type=sa.Text(), '
    "nullable=True)\n"
)
CASES += [
    (
        "env58-release-names-a-currency",
        _RELEASE_ENV,
        "# MCP_OAUTH_SIGNING_KEY=\n",
        "# MCP_OAUTH_SIGNING_KEY=\n\n# REFERENCE_CURRENCY=AUD\n",
        _NO_CURRENCY,
        _T_NO_CURRENCY,
    ),
    (
        "env58-source-names-a-currency",
        _SOURCE_ENV,
        "# AUDIT_RETENTION_DAYS=180\n",
        "# AUDIT_RETENTION_DAYS=180\n\n# REFERENCE_CURRENCY=AUD\n",
        _NO_CURRENCY,
        _T_NO_CURRENCY,
    ),
    (
        "env19-source-gains-a-setting",
        _SOURCE_ENV,
        "# DATABASE_URL=postgresql",
        "# BACKUP_TARGET=\n# DATABASE_URL=postgresql",
        _SWEEP,
        _T_SWEEP,
    ),
    (
        "env19-release-gains-a-left-out-setting",
        _RELEASE_ENV,
        "# MCP_OAUTH_SIGNING_KEY=\n",
        "# MCP_OAUTH_SIGNING_KEY=\n# AUDIT_RETENTION_DAYS=180\n",
        _SWEEP,
        _T_SWEEP,
    ),
    (
        "env19-release-gains-its-own-setting",
        _RELEASE_ENV,
        "# MCP_OAUTH_SIGNING_KEY=\n",
        "# MCP_OAUTH_SIGNING_KEY=\n# RELEASE_ONLY=1\n",
        _SWEEP,
        _T_SWEEP,
    ),
    (
        "env19-migrate-reads-no-env-file",
        ROOT.parent / "docker-compose.yml",
        '    restart: "no"\n    env_file: .env\n',
        '    restart: "no"\n',
        _REACHES,
        (f"{_RELEASE_ARTIFACTS}::test_a_bundles_env_file_reaches_the_first_migration",),
    ),
    # Revision 001 as it was before #58: a currency nobody chose, or the environment's.
    (
        "env58-001-seeds-a-currency",
        _REV1,
        _SEED_001,
        _SEED_001 + _WRITES + '")\n',
        f"{_FROM_EMPTY} or default_tenant_has_its_settings_row",
        _T_FROM_EMPTY,
    ),
    (
        "env58-001-seeds-the-environments-currency",
        _REV1,
        _SEED_001,
        _SEED_001 + '    op.execute(sa.text("UPDATE tenant_settings SET reference_currency = :c")'
        '.bindparams(c=(__import__("os").environ.get("REFERENCE_CURRENCY") or "").upper() '
        "or None))\n",
        _FROM_EMPTY,
        _T_FROM_EMPTY,
    ),
    (
        "env58-003-seeds-where-there-is-none",
        _REV3,
        _NOT_NULL_003,
        _NOT_NULL_003 + _WRITES + ' WHERE reference_currency IS NULL")\n',
        f"{_FROM_EMPTY} or {_KEPT}",
        _T_FROM_EMPTY,
    ),
    (
        # The design the owner's second answer ruled out: an unclaimed tenant's stored
        # currency cleared by a migration.
        "env58-003-clears-an-unclaimed-tenants-currency",
        _REV3,
        _NOT_NULL_003,
        _NOT_NULL_003
        + '    op.execute("UPDATE tenant_settings SET reference_currency = NULL WHERE '
        "tenant_id NOT IN (SELECT tenant_id FROM membership WHERE role = 'administrator')\")\n",
        f"{_KEPT} or {_EARLIER_001}",
        _T_KEPT,
    ),
    (
        "env58-003-keeps-the-not-null",
        _REV3,
        _NOT_NULL_003,
        "",
        _EARLIER_001,
        _T_EARLIER_001,
    ),
    (
        "env19-upgrade-rewrites-every-row",
        _REV2,
        "def upgrade() -> None:\n",
        "def upgrade() -> None:\n" + _WRITES + '")\n',
        _KEPT,
        _T_KEPT,
    ),
    (
        "env19-upgrade-rewrites-rows-holding-the-default",
        _REV2,
        "def upgrade() -> None:\n",
        "def upgrade() -> None:\n" + _WRITES + " WHERE reference_currency = 'AUD'\")\n",
        _KEPT,
        _T_KEPT,
    ),
    (
        "env19-upgrade-rewrites-the-default-tenant",
        _REV2,
        "def upgrade() -> None:\n",
        "def upgrade() -> None:\n"
        + _WRITES
        + ' WHERE tenant_id IN (SELECT id FROM tenant WHERE is_default)")\n',
        _KEPT,
        _T_KEPT,
    ),
    (
        "env19-upgrade-rewrites-other-tenants",
        _REV2,
        "def upgrade() -> None:\n",
        "def upgrade() -> None:\n"
        + _WRITES
        + ' WHERE tenant_id NOT IN (SELECT id FROM tenant WHERE is_default)")\n',
        _KEPT,
        _T_KEPT,
    ),
    (
        "env19-downgrade-rewrites-every-row",
        _REV2,
        "def downgrade() -> None:\n",
        "def downgrade() -> None:\n" + _WRITES + '")\n',
        _KEPT,
        _T_KEPT,
    ),
    (
        "env58-003-downgrade-rewrites-every-row",
        _REV3,
        "def downgrade() -> None:\n",
        "def downgrade() -> None:\n" + _WRITES + '")\n',
        _KEPT,
        _T_KEPT,
    ),
]

# --- #58: the reference currency a first claim chooses. Each of the three paths that
# create a first administrator (the setup form, the first provider sign-in, the recovery
# command) broken on its own, at each thing it owes: the predicate, the write to the
# claimed tenant's row and no other, the audit row and who it names. Then what must not
# write: a rebind, an ordinary start, a recovery reset on a claimed instance. Then
# invariant S17 where it is checked, the session read's `first_claim`, and the predicate
# itself against the fixture the browser's suite reads too (the browser's mutants are
# vitest's, which this harness does not run). Held by
# tests/test_reference_currency_claim.py and tests/test_reference_currency_fixture.py.
_AUTH58 = ROOT / "app/services/auth.py"
_OIDC58 = ROOT / "app/services/oidc.py"
_TENANCY58 = ROOT / "app/services/tenancy.py"
_SETTINGS58 = ROOT / "app/services/tenant_settings.py"
_ROUTER58 = ROOT / "app/routers/auth.py"
_CURRENCIES = ROOT.parent / "frontend/src/lib/__fixtures__/reference-currencies.json"
_CLAIM = "tests/test_reference_currency_claim.py"
_CUR_FIXTURE = "tests/test_reference_currency_fixture.py"
_CLAIM_K = "reference_currency_claim"
_FIXTURE_K = "reference_currency_fixture"
_T_FORM = (f"{_CLAIM}::test_the_setup_form_claims_with_the_chosen_currency",)
_T_RECOVERY = (f"{_CLAIM}::test_recovery_claims_with_the_chosen_currency_as_the_host",)
_T_PROVIDER = (f"{_CLAIM}::test_the_first_provider_sign_in_claims_with_the_chosen_currency",)
_T_REBIND = (f"{_CLAIM}::test_a_rebind_and_a_sign_in_carry_and_write_no_currency",)
_T_S17 = (f"{_CLAIM}::test_a_tenant_is_given_no_administrator_while_it_has_no_reference_currency",)
#: The three claims, each of which reads back both tenants' rows and the settings row's
#: audit images (#82).
_T_CLAIMS = _T_FORM + _T_RECOVERY + _T_PROVIDER
_T_FIXTURE_REFUSED = (f"{_CUR_FIXTURE}::test_the_service_refuses_the_code_and_names_the_field",)
_T_FIXTURE_STORED = (f"{_CUR_FIXTURE}::test_the_service_stores_the_canonical_form",)
_PREDICATE_CALL = "currency = tenant_settings.canonical_reference_currency(reference_currency)"
_FORM_AUDIT = "    claim_actor = audit_log.browser_session(principal.id, row.id)\n"
_FORM_RECORD = (
    "    await audit_log.record(session, claim_actor, chosen, created.membership, created.person)\n"
)
_PROVIDER_AUDIT = "        claim_actor = audit_log.browser_session(principal.id, session_row.id)\n"
_PROVIDER_RECORD = "        await audit_log.record(session, claim_actor, *claimed)\n"
_RECOVERY_RECORD = "        await audit_log.record(session, audit_log.HOST, *claimed)\n"
_CURRENCY_RE = 'REFERENCE_CURRENCY_RE = re.compile(r"[A-Za-z]{3}")'
CASES += [
    # --- the setup form
    (
        "cur58-form-skips-the-predicate",
        _AUTH58,
        "    validate_password(password)\n    " + _PREDICATE_CALL,
        "    validate_password(password)\n    currency = reference_currency",
        f"{_CLAIM_K} or {_FIXTURE_K}",
        _T_FORM,
    ),
    (
        # One layer speaks for a claim that names no currency: the request schema
        # holds no presence rule of its own, so an empty code is the service's.
        "cur58-form-schema-refuses-the-empty-code-itself",
        ROOT / "app/schemas/auth.py",
        "    password: str = Field(min_length=1, max_length=4096)\n"
        "    reference_currency: str | None = Field(default=None, max_length=64)\n",
        "    password: str = Field(min_length=1, max_length=4096)\n"
        "    reference_currency: str | None = Field(default=None, min_length=1, max_length=64)\n",
        f"{_CLAIM_K} or {_FIXTURE_K}",
        (f"{_CLAIM}::test_the_setup_form_refuses_a_claim_with_no_currency_and_keeps_nothing",),
    ),
    ("cur58-form-audit-row-dropped", _AUTH58, _FORM_RECORD, "", _CLAIM_K, _T_FORM),
    (
        "cur58-form-audit-row-is-the-hosts",
        _AUTH58,
        _FORM_AUDIT,
        "    claim_actor = audit_log.HOST\n",
        _CLAIM_K,
        _T_FORM,
    ),
    # --- the recovery command
    (
        "cur58-recovery-skips-the-predicate",
        _AUTH58,
        "        name = tenancy.canonical_login_name(login_name)\n        " + _PREDICATE_CALL,
        "        name = tenancy.canonical_login_name(login_name)\n"
        "        currency = reference_currency",
        _CLAIM_K,
        _T_RECOVERY,
    ),
    (
        "cur58-recovery-audit-row-dropped",
        _AUTH58,
        _RECOVERY_RECORD,
        "        pass\n",
        _CLAIM_K,
        _T_RECOVERY,
    ),
    (
        # The command says which flag carries the field the service refused.
        "cur58-recovery-command-names-no-flag",
        ROOT / "app/auth/recovery.py",
        '    return f"{refusal} Pass it with {flag}." if flag else str(refusal)\n',
        "    return str(refusal)\n",
        _CLAIM_K,
        (f"{_CLAIM}::test_the_recovery_command_line_takes_the_currency",),
    ),
    (
        "cur58-recovery-takes-a-currency-on-a-claimed-instance",
        _AUTH58,
        "    elif reference_currency is not None:\n",
        "    elif False:\n",
        _CLAIM_K,
        (f"{_CLAIM}::test_recovery_on_a_claimed_instance_never_writes_the_currency",),
    ),
    # --- the first provider sign-in
    (
        "cur58-provider-skips-the-predicate",
        _OIDC58,
        "        " + _PREDICATE_CALL,
        "        currency = reference_currency",
        _CLAIM_K,
        _T_PROVIDER,
    ),
    (
        "cur58-provider-audit-row-dropped",
        _OIDC58,
        _PROVIDER_RECORD,
        "        pass\n",
        _CLAIM_K,
        _T_PROVIDER,
    ),
    (
        "cur58-provider-audit-row-is-the-hosts",
        _OIDC58,
        _PROVIDER_AUDIT,
        "        claim_actor = audit_log.HOST\n",
        _CLAIM_K,
        _T_PROVIDER,
    ),
    (
        "cur58-provider-carries-a-currency-on-a-rebind",
        _OIDC58,
        "    if claiming and not await tenancy.is_claimed(session):\n",
        "    if claiming:\n",
        _CLAIM_K,
        _T_REBIND,
    ),
    (
        "cur58-provider-carries-a-currency-on-any-start",
        _OIDC58,
        "    if claiming and not await tenancy.is_claimed(session):\n",
        "    if reference_currency is not None:\n",
        _CLAIM_K,
        _T_REBIND,
    ),
    (
        "cur58-provider-claims-from-a-row-with-no-currency",
        _OIDC58,
        "        if currency is None:\n",
        "        if False:\n",
        _CLAIM_K,
        (f"{_CLAIM}::test_a_first_claim_whose_row_carries_no_currency_is_refused_at_the_callback",),
    ),
    # --- the write, and its images
    (
        "cur58-choice-reaches-every-tenants-row",
        _SETTINGS58,
        "    row.reference_currency = code\n",
        "    row.reference_currency = code\n"
        '    await session.execute(__import__("sqlalchemy").update(TenantSettings)'
        ".values(reference_currency=code))\n",
        _CLAIM_K,
        _T_CLAIMS,
    ),
    (
        "cur58-audit-after-image-is-the-before",
        _SETTINGS58,
        "        after=audit_log.image(row),\n",
        "        after=before,\n",
        _CLAIM_K,
        _T_CLAIMS,
    ),
    # --- invariant S17, where a membership is written
    (
        "cur58-s17-not-checked",
        _TENANCY58,
        "    if role == Role.ADMINISTRATOR and not await has_reference_currency(session, "
        "tenant.id):\n",
        "    if False:\n",
        _CLAIM_K,
        _T_S17,
    ),
    (
        "cur58-s17-reads-any-tenants-currency",
        _TENANCY58,
        "                    TenantSettings.tenant_id == tenant_id,\n",
        "",
        _CLAIM_K,
        _T_S17,
    ),
    (
        "cur58-s17-holds-users-too",
        _TENANCY58,
        "    if role == Role.ADMINISTRATOR and not await has_reference_currency(",
        "    if not await has_reference_currency(",
        _CLAIM_K,
        _T_S17,
    ),
    # --- the session read
    (
        "cur58-first-claim-on-every-unclaimed-read",
        _ROUTER58,
        "            state is auth_service.InstanceState.UNCLAIMED\n"
        "            and not await auth_service.is_claimed(session)\n",
        "            state is auth_service.InstanceState.UNCLAIMED\n",
        _CLAIM_K,
        (f"{_CLAIM}::test_in_oidc_mode_a_rebind_is_unclaimed_and_not_a_first_claim",),
    ),
    (
        "cur58-first-claim-never",
        _ROUTER58,
        "            state is auth_service.InstanceState.UNCLAIMED\n"
        "            and not await auth_service.is_claimed(session)\n",
        "            False\n",
        _CLAIM_K,
        (
            f"{_CLAIM}::"
            "test_the_session_read_says_a_first_claim_is_owed_only_while_nobody_has_claimed",
        ),
    ),
    # --- the predicate, against the fixture both suites read
    (
        "cur58-predicate-no-strip",
        _SETTINGS58,
        "    code = raw.strip()\n    if not REFERENCE_CURRENCY_RE",
        "    code = raw\n    if not REFERENCE_CURRENCY_RE",
        _FIXTURE_K,
        _T_FIXTURE_STORED,
    ),
    (
        "cur58-predicate-no-upper",
        _SETTINGS58,
        "    return code.upper()\n",
        "    return code\n",
        _FIXTURE_K,
        _T_FIXTURE_STORED,
    ),
    (
        # The hole the first draft had: a dotless i and a long s upper-case into A to Z.
        "cur58-predicate-matches-after-the-upper-casing",
        _SETTINGS58,
        "    if not REFERENCE_CURRENCY_RE.fullmatch(code):\n",
        "    if not REFERENCE_CURRENCY_RE.fullmatch(code.upper()):\n",
        _FIXTURE_K,
        _T_FIXTURE_REFUSED,
    ),
    (
        "cur58-predicate-four-letters",
        _SETTINGS58,
        _CURRENCY_RE,
        'REFERENCE_CURRENCY_RE = re.compile(r"[A-Za-z]{3,4}")',
        _FIXTURE_K,
        _T_FIXTURE_REFUSED,
    ),
    (
        "cur58-predicate-any-three-characters",
        _SETTINGS58,
        _CURRENCY_RE,
        'REFERENCE_CURRENCY_RE = re.compile(r"\\S{3}")',
        _FIXTURE_K,
        _T_FIXTURE_REFUSED,
    ),
    (
        "cur58-predicate-blank-is-not-required",
        _SETTINGS58,
        "    if raw is None or not raw.strip():\n",
        "    if raw is None:\n",
        _FIXTURE_K,
        _T_FIXTURE_REFUSED,
    ),
    (
        # A fixture row flipped: the suite, not the service, is what changed.
        "cur58-fixture-row-flipped",
        _CURRENCIES,
        '      "code": "eur",\n      "canonical": "EUR",',
        '      "code": "eur",\n      "canonical": null,',
        _FIXTURE_K,
        _T_FIXTURE_REFUSED,
    ),
]

# --- #57: what each template says a setting costs. The Postgres settings say they are
# read once, in both templates; the release template carries `.env.example`'s warnings for
# WEB_BIND, ALLOWED_HOSTS, PUBLIC_BASE_URL and MCP_OAUTH_SIGNING_KEY, in the comment
# directly above each; every setting both carry is warned or exempt for a reason. Held by
# tests/test_release_artifacts.py.
_WARNED = "warning_directly_above_it"
_SWEEP57 = "warned_in_both_or_exempt"
#: The tests #57 wrote: each template's warning in the comment directly above its
#: setting, and every setting both carry warned in both or exempt for a reason (#82).
_T_WARNED = (
    f"{_RELEASE_ARTIFACTS}::test_each_template_gives_the_settings_warning_directly_above_it",
)
_T_SWEEP57 = (
    f"{_RELEASE_ARTIFACTS}::"
    "test_every_setting_both_templates_carry_is_warned_in_both_or_exempt_for_a_reason",
)
_PG_NOTE = (
    "# Read once, when the db service first initialises its empty volume: the\n"
    "# postgres image creates this user, password and database then, and never reads\n"
    "# them again. Changing one here afterwards does not change the database: the\n"
    "# migrate service and the API connect with the new value and are refused. A new\n"
    "# password has to be set in the database as well; the configuration reference,\n"
    "# which arrives with the docs site, will say how.\n"
)
CASES += [
    (
        "env57-release-postgres-note-dropped",
        _RELEASE_ENV,
        _PG_NOTE,
        "",
        f"{_WARNED} and POSTGRES_PASSWORD and bundle",
        _T_WARNED,
    ),
    (
        "env57-source-postgres-note-dropped",
        _SOURCE_ENV,
        _PG_NOTE,
        "",
        f"{_WARNED} and POSTGRES_DB and source",
        _T_WARNED,
    ),
    (
        "env57-source-postgres-note-parted-from-the-settings",
        _SOURCE_ENV,
        "will say how.\nPOSTGRES_USER=",
        "will say how.\n\nPOSTGRES_USER=",
        f"{_WARNED} and POSTGRES_USER and source",
        _T_WARNED,
    ),
    (
        "env57-release-postgres-note-parted-from-the-settings",
        _RELEASE_ENV,
        "will say how.\nPOSTGRES_USER=",
        "will say how.\n\nPOSTGRES_USER=",
        f"{_WARNED} and POSTGRES_USER and bundle",
        _T_WARNED,
    ),
    (
        "env57-release-postgres-consequence-dropped",
        _RELEASE_ENV,
        " Changing one here afterwards does not change the database: the\n"
        "# migrate service and the API connect with the new value and are refused.",
        "",
        f"{_WARNED} and POSTGRES_USER and bundle",
        _T_WARNED,
    ),
    (
        "env57-release-firewall-dropped",
        _RELEASE_ENV,
        " On Linux, a host firewall does NOT block\n# a published Docker port: "
        "choose this value as if nothing else stood in front\n# of it.",
        "",
        f"{_WARNED} and WEB_BIND and bundle",
        _T_WARNED,
    ),
    (
        "env57-source-firewall-softened",
        _SOURCE_ENV,
        "a host firewall does NOT block",
        "a host firewall may not block",
        f"{_WARNED} and WEB_BIND and source",
        _T_WARNED,
    ),
    (
        "env57-release-lockout-dropped",
        _RELEASE_ENV,
        ",\n# so a wrong value can lock you out of your own install.",
        ".",
        f"{_WARNED} and ALLOWED_HOSTS and bundle",
        _T_WARNED,
    ),
    (
        "env57-release-lockout-recovery-dropped",
        _RELEASE_ENV,
        " Nothing is written or\n# lost while it is wrong: fix the line, then "
        "`docker compose up -d`.",
        "",
        f"{_WARNED} and ALLOWED_HOSTS and bundle",
        _T_WARNED,
    ),
    (
        "env57-release-public-url-identity-dropped",
        _RELEASE_ENV,
        ": change it later\n# and every linked MCP client re-authorises.",
        ".",
        f"{_WARNED} and PUBLIC_BASE_URL and bundle",
        _T_WARNED,
    ),
    (
        "env57-release-signing-key-warning-joins-the-oidc-lines",
        _RELEASE_ENV,
        "#\n# Signs the tokens MCP clients get in oidc mode: generate it with\n"
        "# `openssl rand -hex 32`. Installation identity like PUBLIC_BASE_URL: change it\n"
        "# and every linked MCP client re-authorises (nothing else is lost).\n",
        "",
        f"{_WARNED} and MCP_OAUTH_SIGNING_KEY and bundle",
        _T_WARNED,
    ),
    (
        "env57-release-drops-a-shared-setting",
        _RELEASE_ENV,
        "# TRUSTED_PROXIES=127.0.0.1\n",
        "",
        _SWEEP57,
        _T_SWEEP57,
    ),
]

# --- #60: what changing AUTH_MODE or OIDC_ISSUER does to the bound administrator, said in
# both templates in the comment above the sign-in settings. Held by
# tests/test_release_artifacts.py; what each sentence says, by tests/test_sign_in_changes.py.
# #101 re-anchored three on what a change now ends.
CASES += [
    (
        "env60-release-switch-sign-out-dropped",
        _RELEASE_ENV,
        "# Switching AUTH_MODE signs out every browser session the other mode opened;\n"
        "# personal access tokens keep working.",
        "# Switching AUTH_MODE:",
        f"{_WARNED} and AUTH_MODE and bundle",
    ),
    (
        "env60-release-to-local-recovery-dropped",
        _RELEASE_ENV,
        "; set\n# one with `reset-password --principal <id> --login-name <name>` (the id from\n"
        "# `list-principals`).",
        ".",
        f"{_WARNED} and AUTH_MODE and bundle",
    ),
    (
        "env60-source-to-local-recovery-dropped",
        _SOURCE_ENV,
        ": `list-principals` shows its id,\n"
        "#   then `reset-password --principal <id> --login-name <name>`.",
        ".",
        f"{_WARNED} and AUTH_MODE and source",
    ),
    (
        "env60-source-mcp-refusal-dropped",
        _SOURCE_ENV,
        " A start in local\n#   mode unlinks every MCP client, since local mode links none;",
        "",
        f"{_WARNED} and AUTH_MODE and source",
    ),
    (
        "env60-release-issuer-warning-dropped",
        _RELEASE_ENV,
        ", and the start\n"
        "# signs out every browser session and unlinks every MCP client the old issuer\n"
        "# opened;",
        ";",
        f"{_WARNED} and OIDC_ISSUER and bundle",
    ),
    (
        "env60-source-issuer-refusal-softened",
        _SOURCE_ENV,
        "next sign-in is refused",
        "next sign-in may be refused",
        f"{_WARNED} and OIDC_ISSUER and source",
    ),
    (
        "env60-release-issuer-recovery-dropped",
        _RELEASE_ENV,
        " Run `rebind-oidc`\n"
        "# first, then change the line and sign in at the new provider with the setup\n"
        "# token the API prints.",
        "",
        f"{_WARNED} and OIDC_ISSUER and bundle",
    ),
    (
        "env60-source-sign-in-block-parted-from-the-settings",
        _SOURCE_ENV,
        "# the API prints.\n# AUTH_MODE=local",
        "# the API prints.\n\n# AUTH_MODE=local",
        f"{_WARNED} and OIDC_ISSUER and source",
    ),
]

# --- #4 and #38: the revisions, held by the schema tests against the database itself. ---
# One case per rule the database holds: each check, each unique key or index, and each
# foreign key between tenant-owned tables, removed from the revision that creates it,
# must turn its test red. The names come from `docs/schema.md` (tests/schema_doc.py),
# never from a migration, so a constraint missing from the revisions is an anchor
# problem, not a mutant quietly dropped. The anchor is the constraint's own call, found
# by parsing the revisions. Where a later revision creates a name again (002 widens two
# vocabularies and gives five keys a third column), the later call is the anchor: it is
# the one whose removal leaves the database without the rule.
_REVISIONS = [
    ROOT / "alembic/versions/20261122_001_every_table_in_docs_schema.py",
    ROOT / "alembic/versions/20261130_002_forms_link_ends_and_tag_settings.py",
    ROOT / "alembic/versions/20261202_003_reference_currency_chosen_at_claim.py",
    ROOT / "alembic/versions/20261227_004_reference_records.py",
]
_PROBE = "test_the_database_refuses_the_violation_by_name"
_VOCABULARY = "test_each_value_is_accepted_and_one_outside_is_refused"
_SHAPE = "test_each_broken_shape_is_refused_by_the_facts_own_check"
_CROSSING = "test_a_key_that_crosses_tenants_is_refused"
_CATALOG = "test_every_key_check_and_index_is_named_as_the_document_names_it"
_THREE_COLUMN = "test_a_three_column_key_holds_the_row_to_its_own_parent"
#: Removed, these leave every row's outcome as it was, because another constraint
#: refuses the same rows first; only the catalog test sees them go. A dated fact's
#: precision is held to its three values by the fact's shape check as well, which sorts
#: first; an interval row's item key is implied by its opening event's three-column key.
#: Three interval tables are not here: `installations`, `links` and `role_periods` name
#: their items with the form as a third column (#38), and a form that disagrees is
#: refused by nothing else.
_SHADOWED = {
    "ck_products_end_of_life_precision",
    "ck_items_original_purchase_precision",
    "ck_items_manufactured_precision",
    "ck_events_occurred_precision",
    "ck_acquisitions_acquired_precision",
    "ck_coverages_starts_precision",
    "ck_coverages_ends_precision",
    "ck_cases_first_symptoms_precision",
    "ck_cases_resolved_precision",
    "ck_case_entries_occurred_precision",
    "ck_case_costs_incurred_precision",
    "fk_placements_item_id_items",
    "fk_ownerships_item_id_items",
    "fk_assignments_item_id_items",
    "fk_support_periods_item_id_items",
    "fk_disposals_item_id_items",
}
#: The unique keys that contain the primary key, each a composite key's target: no row
#: can break one, and removing it stops revision 001 applying (tests/test_schema_constraints).
_KEY_TARGET_SUFFIX = "_id_id"
_KEY_TARGETS = {
    "uq_items_tenant_id_id_form",
    "uq_categories_tenant_id_section_id_id",
    "uq_fields_tenant_id_id_data_type",
    "uq_item_slots_tenant_id_item_id_id",
    "uq_events_tenant_id_item_id_id",
    "uq_installations_tenant_id_item_id_id",
    "uq_claims_tenant_id_case_id_id",
    "uq_changesets_tenant_id_id_status",
}
#: The keys that repeat an item's form as their third column (#38). Across tenants two of
#: them are shadowed by the event key, so the test that kills each is the one that gives
#: the row a form its item does not have.
_FORM_KEYS = {
    "fk_installations_item_id_items",
    "fk_installations_parent_item_id_items",
    "fk_links_from_item_id_items",
    "fk_links_to_item_id_items",
    "fk_role_periods_item_id_items",
}


def _revision_calls() -> dict[str, tuple[pathlib.Path, str]]:
    """name -> the revision that last creates it and the exact source of that call, with
    the comma that follows a constraint inside `op.create_table`. A revision's
    `downgrade` writes raw statements, so it puts no call here."""
    import ast

    out: dict[str, tuple[pathlib.Path, str]] = {}
    kinds = {
        "CheckConstraint",
        "UniqueConstraint",
        "create_index",
        "create_foreign_key",
        "create_check_constraint",
        "create_unique_constraint",
    }
    for revision in _REVISIONS:
        source = revision.read_text()
        for node in ast.walk(ast.parse(source)):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            if node.func.attr not in kinds:
                continue
            for inner in ast.walk(node):
                if (
                    isinstance(inner, ast.Call)
                    and isinstance(inner.func, ast.Attribute)
                    and inner.func.attr == "f"
                    and inner.args
                    and isinstance(inner.args[0], ast.Constant)
                ):
                    segment = ast.get_source_segment(source, node)
                    in_table = node.func.attr in ("CheckConstraint", "UniqueConstraint")
                    out[inner.args[0].value] = (revision, segment + ("," if in_table else ""))
                    break
    return out


def _database_cases() -> list[tuple[str, pathlib.Path, str, str, str]]:
    sys.path.insert(0, str(ROOT))
    from tests import schema_doc as doc

    calls = _revision_calls()
    vocabulary = {f"ck_{t}_{c}": f"{t}.{c}" for t, c in doc.vocabulary_columns()}
    vocabulary["ck_audit_log_entity_type"] = "audit_log.entity_type"
    vocabulary["ck_corrections_entity_type"] = "corrections.entity_type"
    shapes = {f.check: f"{f.table}.{f.base}" for f in doc.dated_facts()}
    tenant_keys = {k.name for k in doc.tenant_foreign_keys()}
    named = set().union(*doc.named_objects().values()) | set(vocabulary) | set(shapes)
    rules = {
        x
        for x in named
        if x.startswith(("ck_", "uq_"))
        or (x.startswith("ix_") and "unique=True" in calls.get(x, (None, ""))[1])
    } | tenant_keys
    rules -= _KEY_TARGETS
    rules -= {f"uq_{t}_tenant_id_id" for t in doc.tenant_owned_tables()}
    cases = []
    for name in sorted(rules):
        if name in _SHADOWED:
            expr = f"{_CATALOG}"
        elif name == "ck_personal_access_token_scopes":
            expr = "test_token_scopes_hold_the_stored_list_to_the_vocabulary"
        elif name in vocabulary:
            expr = f"{_VOCABULARY} and {vocabulary[name]}"
        elif name in shapes:
            expr = f"{_SHAPE} and {shapes[name]}"
        elif name in _FORM_KEYS:
            expr = f"{_THREE_COLUMN} and {name}"
        elif name in tenant_keys:
            expr = f"{_CROSSING} and {name}"
        else:
            expr = f"{_PROBE} and {name}"
        revision, anchor = calls.get(name, (_REVISIONS[0], f"<{name} is not in any revision>"))
        replacement = "" if anchor.endswith(",") else "None"
        cases.append((f"db-{name}", revision, anchor, replacement, expr))
    return cases


CASES += _database_cases()
CASES.append(
    (
        # The five form keys stop following an update: a corrected form is then refused
        # by the keys wherever a row repeats it, which is how revision 002 was first built.
        "db-form-keys-follow-a-correction",
        _REVISIONS[1],
        '_FOLLOWS = {"ondelete": "RESTRICT", "onupdate": "CASCADE"}',
        '_FOLLOWS = {"ondelete": "RESTRICT"}',
        "test_a_corrected_form_is_followed_by_every_row_that_repeats_it",
    )
)
# --- #41: where revision 002 stops rather than guess, held by
# tests/test_schema_revision_stops.py. One case per stop. The first is the finding:
# the downgrade let a category with a null `asset_tags_in_use` through, and revision
# 001's `tags_by_default` then gave it a value no exception in rule 17 names.
_STOPS = "test_schema_revision_stops"
CASES += [
    (
        "db-stop-downgrade-on-any-category",
        _REVISIONS[1],
        '"SELECT 1 FROM categories",\n        "a category exists',
        '"SELECT 1 FROM categories WHERE asset_tags_in_use IS NOT NULL",\n'
        '        "a category exists',
        _STOPS,
    ),
    (
        "db-stop-downgrade-on-a-section",
        _REVISIONS[1],
        '"SELECT 1 FROM sections WHERE asset_tags_in_use IS NOT NULL",',
        '"SELECT 1 FROM sections WHERE asset_tags_in_use IS NOT NULL LIMIT 0",',
        _STOPS,
    ),
    (
        "db-stop-downgrade-on-tag-settings",
        _REVISIONS[1],
        '"OR asset_tags_accessories OR asset_tags_expansions",',
        '"OR asset_tags_accessories OR asset_tags_expansions LIMIT 0",',
        _STOPS,
    ),
    (
        "db-stop-upgrade-on-a-category",
        _REVISIONS[1],
        '"SELECT 1 FROM categories",\n        "categories holds rows',
        '"SELECT 1 FROM categories LIMIT 0",\n        "categories holds rows',
        _STOPS,
    ),
    (
        # #58: revision 003's one stop, on an audit row revision 002 cannot hold.
        "db-stop-003-downgrade-on-a-host-audit-row",
        _REVISIONS[2],
        "\"SELECT 1 FROM audit_log WHERE source = 'host'\",",
        "\"SELECT 1 FROM audit_log WHERE source = 'host' LIMIT 0\",",
        _STOPS,
        (
            "tests/test_schema_revision_stops.py::"
            "test_revision_003s_downgrade_stops_on_a_host_audit_row",
        ),
    ),
]
CASES.append(
    (
        "db-json-none-is-sql-null",
        ROOT / "app/models/base.py",
        "JSON_DOCUMENT = JSONB(none_as_null=True)",
        "JSON_DOCUMENT = JSONB()",
        "test_none_through_the_orm_is_sql_null",
    )
)

# --- #20: the schema tests compare the whole document with the catalog, held by
# tests/test_schema_catalog.py, tests/test_schema_vocabularies.py and
# tests/test_schema_nulls.py. Three groups. `doc20-*` changes the document and leaves the
# database alone: one fault for each comparison to catch on its own, the briefed
# review's two controls on PR #18 (`people.notes`, `products`) among them. `read20-*`
# breaks a reader (tests/schema_doc.py, and the vocabulary checks' own) or the null
# matrix's table, each with the test that would go blind with it.
# `db20-*` changes revision 001 and leaves the document alone: a value, a default, a
# nullability, a type or a column the document does not give, and a null case of each
# kind turned into another.
_DOC = ROOT.parent / "docs/schema.md"
_DOC_READER = ROOT / "tests/schema_doc.py"
_REV1 = _REVISIONS[0]
_COLUMNS_SET = "test_the_columns_are_exactly_the_documents_column_rows"
_TYPES = "test_each_column_has_the_documented_type"
_NULLABILITY = "test_each_column_has_the_documented_nullability"
_DEFAULTS = "test_each_column_has_the_documented_default_and_no_other_column_has_one"
_HELD_TO = "test_each_text_column_names_the_vocabulary_appendix_a_gives_it"
_WHOLE_SET = "test_the_check_accepts_exactly_the_documents_list"
_NULL_CASE = "test_the_null_case_has_the_outcome_the_documents_expression_gives"
_NULL_COVERED = "test_every_check_that_compares_a_nullable_column_has_probes"
CASES += [
    (
        "doc20-people-notes-row-deleted",
        _DOC,
        "| `notes` | text | yes | Null: none. |\n| `archived_at` | timestamptz | yes | Set "
        "when the person is retired",
        "| `archived_at` | timestamptz | yes | Set when the person is retired",
        _COLUMNS_SET,
    ),
    (
        "doc20-type-changed",
        _DOC,
        "| `detail` | varchar(500) |",
        "| `detail` | varchar(400) |",
        _TYPES,
    ),
    (
        "doc20-nullability-changed",
        _DOC,
        "| `display_name` | text | yes |",
        "| `display_name` | text | no |",
        _NULLABILITY,
    ),
    (
        "doc20-default-changed",
        _DOC,
        "| `backup_keep` | integer, default `14` |",
        "| `backup_keep` | integer, default `15` |",
        _DEFAULTS,
    ),
    (
        "doc20-default-removed",
        _DOC,
        "| `backup_keep` | integer, default `14` |",
        "| `backup_keep` | integer |",
        _DEFAULTS,
    ),
    (
        "doc20-default-added",
        _DOC,
        "| `claiming` | boolean | no |",
        "| `claiming` | boolean, default `false` | no |",
        _DEFAULTS,
    ),
    (
        "doc20-vocabulary-named-wrong",
        _DOC,
        "| `role` | text, `membership_role` | no |",
        "| `role` | text, `auth_mode` | no |",
        _HELD_TO,
    ),
    (
        "doc20-standard-column-default-removed",
        _DOC,
        "| `updated_at` | timestamptz, default `now()` | no |",
        "| `updated_at` | timestamptz | no |",
        _DEFAULTS,
    ),
    (
        "doc20-dated-fact-row-nullability",
        _DOC,
        "`manufactured_precision` | dated fact | yes |",
        "`manufactured_precision` | dated fact | no |",
        _NULLABILITY,
    ),
    (
        "doc20-dated-fact-date-type",
        _DOC,
        "| `<fact>_on_latest` | date | yes |",
        "| `<fact>_on_latest` | timestamptz | yes |",
        _TYPES,
    ),
    (
        "doc20-correctable-products-removed",
        _DOC,
        "`places`, `parties`, `products`, `categories`, `product_slots`.",
        "`places`, `parties`, `categories`, `product_slots`.",
        f"{_WHOLE_SET} and corrections.entity_type",
    ),
    (
        "doc20-vocabulary-value-removed",
        _DOC,
        "`shelf`, `box`, `other` |",
        "`shelf`, `other` |",
        f"{_WHOLE_SET} and places.kind",
    ),
    (
        "doc20-vocabulary-value-substituted",
        _DOC,
        "`shelf`, `box`, `other` |",
        "`shelf`, `bin`, `other` |",
        f"{_WHOLE_SET} and places.kind",
    ),
    (
        "doc20-vocabulary-value-added",
        _DOC,
        "| `case_status` | `open`, `resolved` |",
        "| `case_status` | `open`, `resolved`, `closed` |",
        f"{_WHOLE_SET} and cases.status",
    ),
    (
        "doc20-form-column-removed",
        _DOC,
        "`to_form`, and `role_periods.item_form`. Each repeats",
        "`to_form`. Each repeats",
        "test_the_form_columns_are_exactly_the_keys_that_repeat_an_items_form",
    ),
    (
        "doc20-open-vocabulary-substituted",
        _DOC,
        "no value list: `security_event.event_type`.",
        "no value list: `security_event.target`.",
        "test_the_open_vocabularies_have_a_format_check_and_no_value_list",
    ),
    (
        # The document's expression says a run with no size must have succeeded: its
        # null case is then refused, and the database's is accepted.
        "doc20-null-case-of-a-check",
        _DOC,
        "`size_bytes IS NULL OR status = 'succeeded'`",
        "`status = 'succeeded'`",
        f"{_NULL_CASE} and ck_backup_runs_size_when_succeeded",
    ),
    (
        "read20-columns-reads-nothing",
        _DOC_READER,
        "    return out\n\n\n@functools.cache\ndef template_tables",
        "    return {}\n\n\n@functools.cache\ndef template_tables",
        _COLUMNS_SET,
    ),
    (
        "read20-standard-columns-skipped",
        _DOC_READER,
        "for name in sorted(standard_columns()[table]):",
        "for name in sorted(standard_columns()[table])[:0]:",
        _COLUMNS_SET,
    ),
    (
        "read20-type-ignored",
        _DOC_READER,
        'return match["type"], match["vocabulary"] or match["list"], match["default"]',
        'return "text", match["vocabulary"] or match["list"], match["default"]',
        _TYPES,
    ),
    (
        "read20-vocabulary-ignored",
        _DOC_READER,
        'return match["type"], match["vocabulary"] or match["list"], match["default"]',
        'return match["type"], match["list"], match["default"]',
        _HELD_TO,
    ),
    (
        "read20-default-ignored",
        _DOC_READER,
        'return match["type"], match["vocabulary"] or match["list"], match["default"]',
        'return match["type"], match["vocabulary"] or match["list"], None',
        _DEFAULTS,
    ),
    (
        "read20-null-cell-ignored",
        _DOC_READER,
        '_NULL_CELL = {"yes": True, "no": False}',
        '_NULL_CELL = {"yes": True, "no": True}',
        _NULLABILITY,
    ),
    (
        "read20-checks-reads-nothing",
        _DOC_READER,
        "            out[name] = (table, expression)\n",
        "            pass\n",
        _NULL_COVERED,
    ),
    (
        "read20-form-columns-reads-nothing",
        _DOC_READER,
        "        out.add((table, tick))\n",
        "        pass\n",
        "test_the_form_columns_are_exactly_the_keys_that_repeat_an_items_form",
    ),
    (
        "read20-accepted-values-short",
        ROOT / "tests/test_schema_vocabularies.py",
        "    return values\n",
        "    return values[1:]\n",
        _WHOLE_SET,
    ),
    (
        # A check with no null probe: the matrix has to name every one.
        "read20-null-probe-missing",
        ROOT / "tests/test_schema_nulls.py",
        '    "ck_backup_runs_size_non_negative": [SUCCEEDED],\n',
        "",
        _NULL_COVERED,
    ),
    (
        # A base that never gives the check's column a value: its null case is then
        # never driven, and the run says so rather than passing on the default row.
        "read20-null-probe-vacuous",
        ROOT / "tests/test_schema_nulls.py",
        '"ck_fields_unit_for_number": [{"data_type": "number", "unit": "TB"}],',
        '"ck_fields_unit_for_number": [{"data_type": "number"}],',
        f"{_NULL_CASE} and ck_fields_unit_for_number",
    ),
    (
        # The reviewer's gap: a value the database accepts and the document does not list.
        "db20-vocabulary-extra-value",
        _REV1,
        "\"kind IN ('site', 'room', 'rack', 'shelf', 'box', 'other')\"",
        "\"kind IN ('site', 'room', 'rack', 'shelf', 'box', 'other', 'crate')\"",
        f"{_WHOLE_SET} and places.kind",
    ),
    (
        "db20-default-changed",
        _REV1,
        'sa.Column("backup_keep", sa.Integer(), server_default=sa.text("14"), nullable=False)',
        'sa.Column("backup_keep", sa.Integer(), server_default=sa.text("15"), nullable=False)',
        _DEFAULTS,
    ),
    (
        "db20-default-added",
        _REV1,
        'sa.Column("display_name", sa.String(), nullable=True)',
        'sa.Column("display_name", sa.String(), server_default=sa.text("\'\'"), nullable=True)',
        _DEFAULTS,
    ),
    (
        "db20-nullability-changed",
        _REV1,
        'sa.Column("serial", sa.Text(), nullable=True)',
        'sa.Column("serial", sa.Text(), nullable=False)',
        _NULLABILITY,
    ),
    (
        # `varchar` is the starter template's spelling of text, and only its tables may use it.
        "db20-varchar-outside-the-template",
        _REV1,
        'sa.Column("serial", sa.Text(), nullable=True)',
        'sa.Column("serial", sa.String(), nullable=True)',
        _TYPES,
    ),
    (
        "db20-column-added",
        _REV1,
        'sa.Column("display_name", sa.String(), nullable=True)',
        'sa.Column("display_name", sa.String(), nullable=True),\n'
        '        sa.Column("nickname", sa.String(), nullable=True)',
        _COLUMNS_SET,
    ),
    (
        # Unknown on purpose made total: a run with no recorded size is refused.
        "db20-null-case-made-total",
        _REV1,
        'sa.CheckConstraint("size_bytes >= 0", name=op.f("ck_backup_runs_size_non_negative"))',
        'sa.CheckConstraint("COALESCE(size_bytes >= 0, false)", '
        'name=op.f("ck_backup_runs_size_non_negative"))',
        f"{_NULL_CASE} and ck_backup_runs_size_non_negative",
    ),
    (
        # Made total turned unknown on purpose: a calculated end with no term goes through.
        "db20-null-case-made-unknown",
        _REV1,
        '"duration_months))::date, false)"',
        '"duration_months))::date, NULL)"',
        f"{_NULL_CASE} and ck_coverages_calculated_matches_inputs",
    ),
    (
        # Cannot be unknown turned unknown: an issuer with no subject goes through.
        "db20-null-case-cannot-be-unknown",
        _REV1,
        '"(oidc_issuer IS NULL) = (oidc_subject IS NULL)"',
        '"oidc_issuer = oidc_subject OR (oidc_issuer IS NULL AND oidc_subject IS NULL)"',
        f"{_NULL_CASE} and ck_principal_oidc_identity_whole",
    ),
]

# --- #9: the refusal-redaction policy (app/refusals.py) and each place that calls it,
# held by tests/test_refusal_redaction.py with the shared credential-shape fixture. One
# case per part of the policy, and one per caller, so a fix that reaches one place and
# not another shows as a survivor.
_REFUSALS = ROOT / "app/refusals.py"
_REDACT = "refusal_redaction"
#: #34's file, which holds the provenance rule, the transport and the kept records.
_PROVENANCE = "refusal_provenance"
#: The two files' tests, for the cases that name theirs (#82).
_REDACTION_TESTS = "tests/test_refusal_redaction.py::"
_PROV = "tests/test_refusal_provenance.py::"
_T_REST_BODIES = (
    f"{_REDACTION_TESTS}test_the_review_s_four_bodies_echo_nothing",
    f"{_REDACTION_TESTS}test_no_shape_in_any_field_is_echoed",
)
_T_PARSER = (f"{_REDACTION_TESTS}test_a_parser_s_reading_of_the_input_is_withheld",)
_T_CUSTOM_TYPE = (f"{_PROV}test_a_custom_type_shows_no_parameter_and_no_words_of_its_own",)
_T_MAPPING_KEYS = (f"{_PROV}test_a_literal_built_from_a_mapping_s_keys_echoes_nothing",)
_T_TOOL_ARGUMENTS = (f"{_REDACTION_TESTS}test_no_shape_in_any_tool_argument_is_echoed",)
_T_SERVICE = (
    f"{_REDACTION_TESTS}test_a_service_refusal_names_its_field_and_rule_and_not_the_value",
)
_T_READS = (
    f"{_REDACTION_TESTS}test_no_route_reads_a_body_it_does_not_declare",
    f"{_REDACTION_TESTS}test_no_route_reads_a_body_it_does_not_declare_in_oidc_mode",
)
_T_INVENTORY = (
    f"{_REDACTION_TESTS}test_the_inventory_is_the_route_table",
    f"{_REDACTION_TESTS}test_the_inventory_is_the_route_table_in_oidc_mode",
)
CASES += [
    # The finding keeps the caller's value.
    (
        "redact-input",
        _REFUSALS,
        'FINDING_KEYS = ("loc",)',
        'FINDING_KEYS = ("loc", "input")',
        _REDACT,
        _T_REST_BODIES,
    ),
    # A custom error type's parameters pass by name, as if pydantic had chosen them.
    (
        "redact-context-custom-type",
        _REFUSALS,
        "    else:\n        return {}\n    shown = {}",
        "    else:\n        declared_here = {(key, _spelled(item)): item for"
        " key, item in ctx.items()}\n    shown = {}",
        _PROVENANCE,
        _T_CUSTOM_TYPE,
    ),
    # The words an error arrived with stand, for a type that is neither pydantic's nor
    # registered (#34: a custom type's words are never shown).
    (
        "redact-message-custom-words",
        _REFUSALS,
        '    out["msg"] = message(error_type, params)',
        '    out["msg"] = (\n'
        "        message(error_type, params)\n"
        "        if error_type in _TEMPLATES or error_type in RULES\n"
        '        else str(raw.get("msg", ""))\n'
        "    )",
        _PROVENANCE,
        _T_CUSTOM_TYPE,
    ),
    # Pydantic's own sentence is passed on instead of rendered from the kept parameters.
    (
        "redact-message-own-sentence",
        _REFUSALS,
        '    out["msg"] = message(error_type, params)',
        '    out["msg"] = str(raw.get("msg", ""))',
        _REDACT,
        _T_PARSER,
    ),
    # REST's 422 handler bypasses the policy.
    (
        "redact-rest-handler",
        ROOT / "app/main.py",
        "findings = jsonable_encoder(refusal_findings(exc.errors(), stated=stated))",
        "findings = jsonable_encoder(exc.errors())",
        _REDACT,
        _T_REST_BODIES,
    ),
    # FastMCP's own refusal of a tool's arguments goes out as pydantic wrote it.
    (
        "redact-mcp-arguments",
        ROOT / "app/mcp.py",
        "            raise ArgumentsRefused(refusal, log_level=logging.WARNING) from None",
        "            raise",
        _REDACT,
        _T_TOOL_ARGUMENTS
        + (f"{_REDACTION_TESTS}test_a_tool_s_refusal_names_the_argument_and_the_rule",),
    ),
    # A schema built in a tool body is refused with pydantic's own text.
    (
        "redact-mcp-build",
        ROOT / "app/mcp.py",
        "raise ToolError(sentence(exc, argument, stated=stated)) from None",
        "raise ToolError(str(exc)) from None",
        _REDACT,
        (f"{_REDACTION_TESTS}test_a_schema_built_in_a_tool_body_echoes_nothing",),
    ),
    # The log line FastMCP writes beside a refused call keeps its arguments.
    (
        "redact-log-args",
        ROOT / "app/log_hygiene.py",
        "record.args = tuple(policy(arg) for policy, arg in zip(policies, args, strict=True))",
        "record.args = args",
        _REDACT,
        _T_TOOL_ARGUMENTS,
    ),
    # ...or keeps the findings as pydantic made them.
    (
        "redact-log-findings",
        ROOT / "app/log_hygiene.py",
        "        for entry in findings(value, stated=declared_tool_parameters())",
        "        for entry in value",
        _REDACT,
        _T_TOOL_ARGUMENTS,
    ),
    # The settings service formats the refused value into its sentence again: the
    # starter template's over-long echo, and its two siblings.
    (
        "redact-service-locale-tag",
        ROOT / "app/services/instance_settings.py",
        '            "not a locale tag — use',
        "            f\"'{raw}' is not a locale tag — use",
        _REDACT,
        _T_SERVICE
        + (f"{_REDACTION_TESTS}test_a_service_s_refusal_converted_to_a_tool_error_echoes_nothing",),
    ),
    (
        "redact-service-variant",
        ROOT / "app/services/instance_settings.py",
        'raise ValueError("the tag repeats a variant subtag',
        "raise ValueError(f\"'{raw}' repeats a variant subtag",
        _REDACT,
        _T_SERVICE,
    ),
    (
        "redact-service-language",
        ROOT / "app/services/instance_settings.py",
        'f"not an interface language this build ships',
        "f\"'{raw}' is not an interface language this build ships",
        _REDACT,
        _T_SERVICE,
    ),
]

# --- #35: the route walk's inventory and its valid-request placements, held by the same
# file. A service sentence that only a field placed in an otherwise valid request reaches,
# and the route table moving away from the hand-written inventory in each way the walk
# has to see: a body read with no model, a body with no fields to name, an input nobody
# listed, and a listed route gone.
CASES += [
    # The token service formats the refused name into its too-long sentence: a name sent
    # alone is refused for its missing scopes first, so only the valid request meets it.
    (
        "redact-service-token-name",
        ROOT / "app/services/tokens.py",
        'f"The token name can\'t be longer than {MAX_NAME_LENGTH} characters."',
        'f"The token name {stripped!r} can\'t be longer than {MAX_NAME_LENGTH} characters."',
        _REDACT,
        (
            f"{_REDACTION_TESTS}test_no_shape_in_an_otherwise_valid_request_is_echoed",
            f"{_REDACTION_TESTS}test_the_token_name_at_the_schema_s_bound_is_the_service_s_refusal",
        ),
    ),
    # A route listed as taking no body reads one itself.
    (
        "redact-walk-raw-body",
        ROOT / "app/routers/auth.py",
        "    secure = cookie_is_secure(get_settings())\n"
        "    raw_token = getattr(request.state, RAW_SESSION_TOKEN_ATTR, None)\n",
        "    await request.body()\n"
        "    secure = cookie_is_secure(get_settings())\n"
        "    raw_token = getattr(request.state, RAW_SESSION_TOKEN_ATTR, None)\n",
        _REDACT,
        _T_READS,
    ),
    # ...as a form, which `form()` reads only on a form's content type (the orchestrator's
    # finding on PR #52).
    (
        "redact-walk-form-body",
        ROOT / "app/routers/auth.py",
        "    secure = cookie_is_secure(get_settings())\n"
        "    raw_token = getattr(request.state, RAW_SESSION_TOKEN_ATTR, None)\n",
        "    await request.form()\n"
        "    secure = cookie_is_secure(get_settings())\n"
        "    raw_token = getattr(request.state, RAW_SESSION_TOKEN_ATTR, None)\n",
        _REDACT,
        _T_READS,
    ),
    # ...through the ASGI receive, never touching `Request.stream`.
    (
        "redact-walk-receive",
        ROOT / "app/routers/auth.py",
        "    secure = cookie_is_secure(get_settings())\n"
        "    raw_token = getattr(request.state, RAW_SESSION_TOKEN_ATTR, None)\n",
        "    await request.receive()\n"
        "    secure = cookie_is_secure(get_settings())\n"
        "    raw_token = getattr(request.state, RAW_SESSION_TOKEN_ATTR, None)\n",
        _REDACT,
        _T_READS,
    ),
    # A route takes a body that is a mapping, not a model: FastAPI reads `dict` as a body.
    (
        "redact-walk-untyped-body",
        ROOT / "app/routers/tokens.py",
        "token_id: uuid.UUID) -> Response:",
        "token_id: uuid.UUID, note: dict | None = None) -> Response:",
        _REDACT,
        _T_INVENTORY,
    ),
    # A route reads an input the inventory doesn't list.
    (
        "redact-walk-unlisted-input",
        ROOT / "app/routers/settings.py",
        "async def read_settings(session: SessionDep):",
        "async def read_settings(session: SessionDep, verbose: bool = False):",
        _REDACT,
        _T_INVENTORY,
    ),
    # A route the inventory lists is no longer registered.
    (
        "redact-walk-route-gone",
        ROOT / "app/main.py",
        '    app.add_api_route("/healthz", healthz, methods=["GET"], include_in_schema=False)\n',
        "",
        _REDACT,
        _T_INVENTORY,
    ),
]

# --- #34: the provenance and output contract, held by tests/test_refusal_provenance.py
# (and the unstorable-text rule's own file for the registered rule). One case per place
# the contract is enforced: the backstop and what feeds it from each writer, the registry,
# the transport's wrapper and each of its parts, the scope check, the libraries' records,
# and each writer of `security_event.target`.
_TRANSPORT = ROOT / "app/mcp_transport.py"
_HYGIENE = ROOT / "app/log_hygiene.py"
#: The tests #79 wrote for what the process writes outside the logging module.
_OUTSIDE = "tests/test_outside_logging.py::"
#: The tests #83 wrote for what a kept record holds of an exception group and a chain.
_KEPT = "tests/test_kept_exceptions.py::"
_AUDIT = ROOT / "app/services/audit.py"
#: The tests #34 wrote, each for one place the contract is enforced (#82).
_T_FROM_ANOTHER_FIELD = (f"{_PROV}test_a_literal_built_from_another_field_echoes_nothing",)
_T_REGISTERED = (f"{_PROV}test_a_registered_rule_shows_its_words_and_its_parameters",)
_T_MALFORMED = (
    f"{_PROV}test_a_malformed_envelope_is_refused_with_its_code_and_without_the_secret",
)
_T_IDENTIFIER = (f"{_PROV}test_an_identifier_the_server_does_not_hold_is_refused_without_it",)
_T_VERSION = (f"{_PROV}test_a_protocol_version_the_server_does_not_hold_is_refused_without_it",)
_T_NAMES_FIELDS = (f"{_PROV}test_an_envelope_refusal_still_names_its_fields",)
_T_REFUSED_TOKEN_ROW = (f"{_PROV}test_a_refused_token_s_row_names_the_route_template",)
_T_NO_TARGET = (f"{_PROV}test_an_event_recorded_with_no_target_names_the_request_s_template",)
CASES += [
    # A registered rule's words are not shown.
    (
        "prov34-registered-words",
        _REFUSALS,
        "        return _format(rule.message, params)",
        "        return UNREGISTERED",
        f"{_PROVENANCE} or unstorable",
        _T_REGISTERED,
    ),
    # A registered rule's parameters are not shown.
    (
        "prov34-registered-params",
        _REFUSALS,
        "        declared_here: Declared = {\n"
        "            (name, _spelled(value)): value for name, value in rule.params.items()\n"
        "        }\n",
        "        declared_here: Declared = {}\n",
        _PROVENANCE,
        _T_REGISTERED,
    ),
    # The base class's validator is no longer registered.
    (
        "prov34-validators",
        _REFUSALS,
        '    "app.schemas.base.RequestModel._text_is_storable": (TEXT_UNSTORABLE,),\n',
        "",
        _PROVENANCE,
        (f"{_PROV}test_every_validator_a_request_runs_is_registered",),
    ),
    # The base class's validator raises an unregistered error again.
    (
        "prov34-rule-raised",
        ROOT / "app/schemas/base.py",
        "            raise TEXT_UNSTORABLE.error()",
        '            raise ValueError("unstorable")',
        f"{_PROVENANCE} or unstorable",
        (
            "tests/test_unstorable_text.py::test_the_settings_refuse_it",
            "tests/test_unstorable_text.py::test_a_token_name_refuses_it",
            f"{_PROV}test_a_registered_rule_s_words_reach_an_mcp_refusal",
        ),
    ),
    # The transport is not wrapped.
    (
        "prov34-transport-wrap",
        ROOT / "app/main.py",
        "            route.app = JsonRpcRefusals(route.app)  # type: ignore[attr-defined]",
        "            pass",
        _PROVENANCE,
        _T_MALFORMED + _T_IDENTIFIER + _T_VERSION,
    ),
    # An error's `data` leaves as the library wrote it.
    (
        "prov34-transport-data",
        _TRANSPORT,
        '    data = jsonrpc_data(code, error.get("data"))',
        '    data = error.get("data")',
        _PROVENANCE,
        _T_MALFORMED,
    ),
    # A JSON response's body leaves unread.
    (
        "prov34-transport-json",
        _TRANSPORT,
        "                body = rewrite(bytes(buffered), request)\n",
        "                body = None\n",
        _PROVENANCE,
        _T_MALFORMED,
    ),
    # An event stream's chunks leave unread.
    (
        "prov34-transport-sse",
        _TRANSPORT,
        '            await send({**message, "body": _rewrite_events(complete, request)})',
        '            await send({**message, "body": complete})',
        _PROVENANCE,
        _T_MALFORMED + _T_IDENTIFIER,
    ),
    # An event stream is held back until it ends: a held call's keepalives never arrive.
    (
        "prov34-transport-buffered",
        _TRANSPORT,
        "                complete, carry = pending[:end], pending[end:]",
        '                complete, carry = b"", pending',
        "modern_hold and pings_and_cancels",
        (
            "tests/test_mcp_modern_hold.py::"
            "test_a_modern_call_held_past_the_window_streams_pings_and_cancels",
        ),
    ),
    # Any library message stands, not only a fixed one.
    (
        "prov34-transport-message",
        _REFUSALS,
        "        if library in JSONRPC_FIXED:",
        "        if True:",
        _PROVENANCE,
        _T_MALFORMED + _T_IDENTIFIER,
    ),
    # The envelope refusal is the SDK's text again.
    (
        "prov34-transport-envelope",
        _REFUSALS,
        "            return ENVELOPE_REFUSAL + sentence(envelope, stated=stated)",
        "            return library",
        _PROVENANCE,
        _T_MALFORMED + _T_NAMES_FIELDS,
    ),
    # The envelope refusal is replaced, not rendered: it names no field.
    (
        "prov34-transport-envelope-blank",
        _TRANSPORT,
        "        envelope = request.envelope()",
        "        envelope = None",
        _PROVENANCE,
        _T_NAMES_FIELDS,
    ),
    # The requested protocol version is named back whatever it is.
    (
        "prov34-transport-version",
        _REFUSALS,
        "            if requested in KNOWN_PROTOCOL_VERSIONS\n"
        "            else UNRECOGNISED_VERSION,",
        "            if True\n            else UNRECOGNISED_VERSION,",
        _PROVENANCE,
        _T_VERSION,
    ),
    # The scope check names an undeclared tool.
    (
        "prov34-unknown-tool",
        ROOT / "app/auth/mcp_auth.py",
        "            raise ToolError(UNKNOWN_TOOL)",
        '            raise ToolError(f"tool {name!r} has no declared scope")',
        _PROVENANCE,
        _T_IDENTIFIER,
    ),
    # A tool body's exception text reaches the caller.
    (
        "prov34-mask",
        ROOT / "app/mcp.py",
        "    mask_error_details=True,",
        "    mask_error_details=False,",
        _PROVENANCE,
        (f"{_PROV}test_a_tool_body_s_exception_is_masked",),
    ),
    # An unregistered library record keeps its words.
    (
        "prov34-log-withheld",
        _HYGIENE,
        "        record.msg = withheld\n",
        "        pass\n",
        _PROVENANCE,
        (
            f"{_PROV}test_an_unregistered_library_record_keeps_its_place_and_not_its_words",
            f"{_PROV}test_a_session_id_the_server_does_not_hold_is_refused_without_it",
        ),
    ),
    # A library record's exception keeps its message.
    (
        "prov34-log-exception",
        _HYGIENE,
        "            _registered(record, LIBRARY_RECORDS, WITHHELD)\n"
        "            _keep_frames(record)",
        "            _registered(record, LIBRARY_RECORDS, WITHHELD)",
        _PROVENANCE,
        (f"{_PROV}test_a_library_record_s_exception_keeps_its_frames_and_types_only",),
    ),
    # A kept finding spells the caller's key.
    (
        "prov34-log-location",
        _HYGIENE,
        '        {**entry, "loc": recorded_location(entry.get("loc", ()), recognised)}',
        "        entry",
        _PROVENANCE,
        (f"{_PROV}test_a_tool_argument_s_key_is_named_to_the_caller_and_kept_as_a_marker",),
    ),
    # A kept record names a tool the server does not declare.
    (
        "prov34-log-tool-name",
        _HYGIENE,
        "    return value if isinstance(value, str) and value in MCP_TOOL_SCOPES "
        "else UNRECOGNISED_KEY",
        "    return value",
        _PROVENANCE,
        (f"{_PROV}test_a_registered_library_record_keeps_its_words_and_withholds_its_arguments",),
    ),
    # The event-stream library's chunk log is not one of the transport's.
    (
        "prov34-log-sse",
        _HYGIENE,
        '"mcp_types", "sse_starlette")',
        '"mcp_types")',
        _PROVENANCE,
        _T_MALFORMED + _T_IDENTIFIER,
    ),
    # `record_event`'s default is the path as sent again.
    (
        "prov34-target-default",
        _AUDIT,
        "else (route_target(request.scope) if request else None),",
        "else (request.url.path if request else None),",
        _PROVENANCE,
        _T_NO_TARGET,
    ),
    # An ingress refusal's row keeps the path as sent.
    (
        "prov34-target-ingress",
        _AUDIT,
        "            target=route_target(scope),",
        '            target=scope.get("path"),',
        _PROVENANCE,
        (f"{_PROV}test_an_ingress_refusal_s_row_names_the_route_template",),
    ),
    # A refused token's row keeps the path as sent.
    (
        "prov34-target-bearer",
        ROOT / "app/services/tokens.py",
        'target=audit.route_target(request.scope) if request is not None else "/mcp/",',
        'target=request.url.path if request is not None else "/mcp/",',
        _PROVENANCE,
        _T_REFUSED_TOKEN_ROW,
    ),
    # A matched route is named by the path that matched it, not by its template.
    (
        "prov34-target-template",
        _AUDIT,
        "            target = path\n",
        "            target = route_path\n",
        _PROVENANCE,
        _T_REFUSED_TOKEN_ROW + _T_NO_TARGET,
    ),
]

# --- #64: a bound the declared schema states, what a kept record keeps, the type, the
# walk's reach, the backstop's cost, and the transport's shapes, held by
# tests/test_refusal_provenance.py (the discriminator by test_refusal_redaction.py). One case
# per place: the trust, each writer that hands the policy its declared schema, each part of
# reading a schema, the kept record's declared-only rule, the type's label, each reading of
# the validator walk (the test file's own: the walk is the check), and each shape the
# transport rebuilds. #67 retired the backstop's cases and its two costs' with the backstop.
_PROVENANCE_TESTS = ROOT / "tests/test_refusal_provenance.py"
#: The tests #64 wrote, each for one place the declared schema reaches (#82).
_T_SHORT_VALUE = (f"{_PROV}test_a_short_valid_value_does_not_hide_a_declared_bound",)
_T_BESIDE = (f"{_PROV}test_a_value_beside_a_declared_bound_does_not_hide_it",)
_T_TOOL_BOUND = (f"{_PROV}test_a_tool_argument_s_declared_bound_is_shown_and_kept",)
_T_ENVELOPE = (f"{_PROV}test_an_envelope_refusal_shows_what_the_envelope_declares",)
_T_ROUTE_WALK = (f"{_PROV}test_the_check_fails_for_a_route_s_unregistered_validator",)
_T_COST = (f"{_PROV}test_a_refusal_s_cost_follows_the_request_not_the_request_times_its_findings",)
_T_SPREAD = (f"{_PROV}test_an_error_spread_over_an_event_s_lines_is_rebuilt",)
CASES += [
    # A parameter the declared schema states is no longer trusted: nothing is shown.
    (
        "prov64-declared-trust",
        _REFUSALS,
        "        if spelled is not None and (key, spelled) in declared_here:\n",
        "        if False:\n",
        "short_valid_value or beside_a_declared_bound or declared_bound_is_shown",
        _T_SHORT_VALUE + _T_BESIDE + _T_TOOL_BOUND,
    ),
    # REST's handler hands the policy no declared schema.
    (
        "prov64-rest-stated",
        ROOT / "app/main.py",
        "    stated = _declared_by_route(request)",
        "    stated = NOTHING",
        "short_valid_value or beside_a_declared_bound",
        _T_SHORT_VALUE + _T_BESIDE,
    ),
    # A route's body is not read for what it declares.
    (
        "prov64-route-body",
        ROOT / "app/main.py",
        "            *current.cookie_params,\n            *current.body_params,\n",
        "            *current.cookie_params,\n",
        "short_valid_value or beside_a_declared_bound",
        _T_SHORT_VALUE + _T_BESIDE,
    ),
    # A route's dependencies are not read for what they declare.
    (
        "prov64-route-dependencies",
        ROOT / "app/main.py",
        "        pending.extend(current.dependencies)\n",
        "",
        "dependency_s_query",
        (f"{_PROV}test_a_bound_declared_on_a_dependency_s_query_parameter_is_shown",),
    ),
    # MCP's argument refusal hands the policy no declared schema.
    (
        "prov64-mcp-stated",
        ROOT / "app/mcp.py",
        "            stated = held.stated if held is not None else NOTHING",
        "            stated = NOTHING",
        "tool_argument_s_declared_bound",
        _T_TOOL_BOUND,
    ),
    # A schema built in a tool body hands the policy no declared schema.
    (
        "prov64-build-stated",
        ROOT / "app/mcp.py",
        "raise ToolError(sentence(exc, argument, stated=stated)) from None",
        "raise ToolError(sentence(exc, argument, stated=NOTHING)) from None",
        "tool_body_shows_its_declared_bound",
        (f"{_PROV}test_a_schema_built_in_a_tool_body_shows_its_declared_bound",),
    ),
    # The envelope refusal is rendered with nothing the envelope declares.
    (
        "prov64-envelope-stated",
        _TRANSPORT,
        '"message": jsonrpc_message(code, library, envelope, ENVELOPE_STATED),',
        '"message": jsonrpc_message(code, library, envelope),',
        "envelope_refusal_shows_what",
        _T_ENVELOPE,
    ),
    # A kept record keeps no parameter a declared tool states.
    (
        "prov64-log-stated",
        _HYGIENE,
        "        for entry in findings(value, stated=declared_tool_parameters())",
        "        for entry in findings(value, stated={})",
        "tool_argument_s_declared_bound",
        _T_TOOL_BOUND,
    ),
    # A schema's own bounds are not read.
    (
        "prov64-declared-bounds",
        _REFUSALS,
        "                    state(key, node[key])",
        "                    pass",
        "short_valid_value or beside_a_declared_bound",
        _T_SHORT_VALUE + _T_BESIDE,
    ),
    # The kind of container a length bound is on is not read.
    (
        "prov64-declared-field-type",
        _REFUSALS,
        '                state("field_type", _FIELD_TYPES[kind])',
        "                pass",
        "short_valid_value",
        _T_SHORT_VALUE,
    ),
    # A literal's or an enum's members are not read.
    (
        "prov64-declared-expected",
        _REFUSALS,
        '                    state("expected", expected)',
        "                    pass",
        "envelope_refusal_shows_what",
        _T_ENVELOPE,
    ),
    # A tagged union's discriminator is not read.
    (
        "prov64-declared-tags",
        _REFUSALS,
        "                for key, value in _tags(node):\n                    state(key, value)",
        "                pass",
        "discriminator_s_tag",
        (f"{_REDACTION_TESTS}test_a_discriminator_s_tag_is_the_caller_s_value",),
    ),
    # A type nobody registered is kept as it came (finding 2, second half).
    (
        "prov64-type-label",
        _REFUSALS,
        '    out = {"type": error_type if known else UNREGISTERED_TYPE}',
        '    out = {"type": error_type}',
        "type_built_from_the_input or custom_type or custom_error_type",
        (
            f"{_PROV}test_a_type_built_from_the_input_reaches_no_422",
            f"{_PROV}test_a_type_built_from_the_input_reaches_no_kept_record",
        ),
    ),
    # The walk reads a tool's arguments through the models in its type hints again: a
    # primitive's and an item's validators go unseen (finding 2).
    (
        "prov64-walk-tool-arguments",
        _PROVENANCE_TESTS,
        "        get_cached_typeadapter(without_injected_parameters(tool.fn)).core_schema"
        " for tool in tools\n",
        "        model.__pydantic_core_schema__\n"
        "        for tool in tools\n"
        '        for hint in __import__("typing").get_type_hints(tool.fn).values()\n'
        '        for model in __import__("tests.test_unstorable_text", fromlist=["x"])'
        "._models_in(hint)\n",
        "check_fails_for_a_tool_s_unregistered_validator and (primitive or item)",
        (f"{_PROV}test_the_check_fails_for_a_tool_s_unregistered_validator",),
    ),
    # The walk reads a REST parameter's bare annotation again, dropping its metadata.
    (
        "prov64-walk-rest-annotation",
        _PROVENANCE_TESTS,
        "        param._type_adapter.core_schema\n        for dependant in _route_dependants",
        "        TypeAdapter(param.field_info.annotation).core_schema\n"
        "        for dependant in _route_dependants",
        "check_fails_for_a_route_s_unregistered_validator and (query or path or body)",
        _T_ROUTE_WALK,
    ),
    # The walk skips a route's body parameters.
    (
        "prov64-walk-rest-body",
        _PROVENANCE_TESTS,
        "            *dependant.cookie_params,\n            *dependant.body_params,\n",
        "            *dependant.cookie_params,\n",
        "check_fails_for_a_route_s_unregistered_validator and body",
        _T_ROUTE_WALK,
    ),
    # Only a body labelled JSON is read whole: an error under another type passes.
    (
        "prov64-transport-content-type",
        _TRANSPORT,
        '                if _header(message, b"content-type").startswith("text/event-stream"):',
        '                if not _header(message, b"content-type").startswith("application/json"):',
        "under_any_content_type",
        (f"{_PROV}test_an_error_under_any_content_type_is_rebuilt",),
    ),
    # An event's data lines are read one at a time, not joined.
    (
        "prov64-transport-multiline",
        _TRANSPORT,
        '    rewritten = rewrite(b"\\n".join(_field(lines[index])[1] for index in data), request)',
        "    rewritten = rewrite(_field(lines[data[0]])[1], request)",
        "spread_over_an_event",
        _T_SPREAD,
    ),
    # A chunk is cut at a line, not at an event: an event split across chunks goes out
    # in pieces.
    (
        "prov64-transport-event-boundary",
        _TRANSPORT,
        "                end = _events_end(pending)",
        '                end = max(pending.rfind(b"\\n"), pending.rfind(b"\\r")) + 1',
        "spread_over_an_event",
        _T_SPREAD,
    ),
    # #68: the framings the transport reads, as a client reads them.
    # A byte-order mark at the stream's start is not read past.
    (
        "prov68-transport-bom",
        _TRANSPORT,
        "                pending = pending.removeprefix(BOM)",
        "                pending = pending",
        "opens_with_a_byte_order_mark",
        (f"{_PROV}test_a_stream_that_opens_with_a_byte_order_mark_is_read_past_it",),
    ),
    # A chunk that ends inside the mark is not held for the rest of it.
    (
        "prov68-transport-bom-carry",
        _TRANSPORT,
        "                if more and len(pending) < len(BOM) and BOM.startswith(pending):",
        "                if False:",
        "opens_with_a_byte_order_mark",
        (f"{_PROV}test_a_stream_that_opens_with_a_byte_order_mark_is_read_past_it",),
    ),
    # A mark at the start of every chunk is read past, not only the stream's.
    (
        "prov68-transport-bom-once",
        _TRANSPORT,
        "                fresh = False\n                pending = pending.removeprefix(BOM)",
        "                pending = pending.removeprefix(BOM)",
        "later_line_is_not_read_past",
        (f"{_PROV}test_a_byte_order_mark_before_a_later_line_is_not_read_past",),
    ),
    # A line whose field the format does not define is sent on.
    (
        "prov68-transport-undefined-field",
        _TRANSPORT,
        "    lines = [line for line in lines if _blank(line) or _field(line)[0] in SSE_FIELDS]",
        "    lines = list(lines)",
        "later_line_is_not_read_past or format_does_not_define",
        (f"{_PROV}test_a_line_whose_field_the_format_does_not_define_is_not_sent_on",),
    ),
    # A field the format defines is dropped with the undefined ones.
    (
        "prov68-transport-defined-field",
        _TRANSPORT,
        'SSE_FIELDS = frozenset({b"", b"data", b"event", b"id", b"retry"})',
        'SSE_FIELDS = frozenset({b"", b"data", b"event"})',
        "format_defines_leave",
        (f"{_PROV}test_the_fields_the_format_defines_leave_as_they_came",),
    ),
    # An event stream's start keeps its length.
    (
        "prov68-transport-sse-length",
        _TRANSPORT,
        "                    await send(_without_body_headers(message))",
        "                    await send(message)",
        "rewrite_would_make_stale or agree_on_the_wire",
        (
            f"{_PROV}test_an_event_stream_leaves_without_headers_its_rewrite_would_make_stale",
            f"{_PROV}test_a_finite_event_stream_s_body_and_headers_agree_on_the_wire",
        ),
    ),
    # Only the length describes a body: a digest of the body replaced stays.
    (
        "prov68-transport-digest",
        _TRANSPORT,
        '    {b"content-length", b"content-md5", b"digest", b"content-digest", b"repr-digest"}',
        '    {b"content-length"}',
        "rewrite_would_make_stale or digest_of_the_body",
        (
            f"{_PROV}test_an_event_stream_leaves_without_headers_its_rewrite_would_make_stale",
            f"{_PROV}test_a_rebuilt_body_leaves_without_a_digest_of_the_body_it_replaced",
        ),
    ),
    # A compressed body is read as any other, and passes unread.
    (
        "prov68-transport-encoded",
        _TRANSPORT,
        "                if _encoded(message):",
        "                if False:",
        "compressed_body_is_refused",
        (f"{_PROV}test_a_compressed_body_is_refused_unread",),
    ),
    # Identity is taken for an encoding, and a plain body refused.
    (
        "prov68-transport-identity",
        _TRANSPORT,
        '        coding.strip() not in (b"", b"identity")',
        '        coding.strip() != b""',
        "identity_encoding",
        (f"{_PROV}test_an_identity_encoding_is_read_as_any_body",),
    ),
    # Only the first encoding named is checked.
    (
        "prov68-transport-codings",
        _TRANSPORT,
        '        for coding in value.lower().split(b",")',
        '        for coding in value.lower().split(b",")[:1]',
        "compressed_body_is_refused",
        (f"{_PROV}test_a_compressed_body_is_refused_unread",),
    ),
    # The refusal answers no request's id.
    (
        "prov68-transport-refused-id",
        _TRANSPORT,
        '            "id": request.request_id(),',
        '            "id": None,',
        "request_s_id",
        (f"{_PROV}test_a_refusal_answers_the_request_s_id_only_when_it_held_one",),
    ),
    # The refusal answers whatever the request's id was.
    (
        "prov68-transport-refused-id-shape",
        _TRANSPORT,
        "isinstance(sent, str | int) and not isinstance(sent, bool) else None",
        "True else None",
        "request_s_id",
        (f"{_PROV}test_a_refusal_answers_the_request_s_id_only_when_it_held_one",),
    ),
]

# --- #67: a refusal trusts only what the server declared before its first request, held
# by tests/test_declared_only.py (the shared provenance tests where they already hold the
# part). One case per part of the snapshot (the tools, the models, the routes, the rules'
# values, the constant shown, its read-only form, freezing once and at build) and per
# refusal of `_build` (a class it does not hold, by identity, from the snapshot), each
# reader that could read live again (the argument refusal, the kept record's parameters
# and names, REST's handler), the cost, and the call-site check's own reach.
_MCP = ROOT / "app/mcp.py"
_MAIN = ROOT / "app/main.py"
#: The kept record's parameters and names: what the tool the call in flight runs states,
#: when the snapshot holds it (#144).
_KEPT144 = "    held = _CALLED.get()\n    return held.stated if held is not None else NOTHING\n"
_NAMES144 = "    held = _CALLED.get()\n    return held.names if held is not None else frozenset()\n"
_DECLARED_TESTS = ROOT / "tests/test_declared_only.py"
_DECL = "tests/test_declared_only.py::"
_DECLARED = "declared_only"
_T_BUILT = (f"{_DECL}test_a_model_a_tool_body_builds_from_an_argument_is_refused",)
_T_LATE_TOOL = (f"{_DECL}test_a_tool_registered_after_startup_gets_no_declared_trust",)
_T_LATE_ROUTE = (f"{_DECL}test_a_route_added_after_startup_gets_no_declared_trust",)
_T_FIXED_ONCE = (f"{_DECL}test_the_snapshot_is_read_only_and_fixed_once",)
_T_REGISTERED_VALUE = (f"{_DECL}test_a_registered_rule_shows_only_the_value_it_registered",)
_T_DECLARED_BOUND = (f"{_DECL}test_build_still_names_a_declared_model_s_bound",)
_T_CHECK_REACH = (f"{_DECL}test_the_call_site_check_reaches_each_way_to_hand_build_another_class",)
_T_CHECK_RE_EXPORT = (
    f"{_DECL}test_the_call_site_check_reaches_build_re_exported_under_another_name",
)
_T_CHECK_PASSES_REACHED = (
    f"{_DECL}test_the_call_site_check_passes_a_declared_model_however_build_is_reached",
)
CASES += [
    # A parameter no declaration states is shown again, whatever it holds: the trust the
    # backstop used to give a parameter it could not find in the request.
    (
        "decl67-undeclared-shown",
        _REFUSALS,
        "            shown[key] = declared_here[(key, spelled)]\n",
        "            shown[key] = declared_here[(key, spelled)]\n"
        "        else:\n"
        "            shown[key] = item\n",
        f"{_PROVENANCE} or {_DECLARED}",
        (
            *_T_FROM_ANOTHER_FIELD,
            *_T_MAPPING_KEYS,
            f"{_DECL}test_a_422_is_the_same_whatever_the_value",
        ),
    ),
    # The object the error carried is shown, not the constant the snapshot holds.
    (
        "decl67-constant",
        _REFUSALS,
        "            shown[key] = declared_here[(key, spelled)]\n",
        "            shown[key] = item\n",
        _DECLARED,
        (
            f"{_DECL}test_a_parameter_shown_is_the_declared_object_not_the_one_the_error_carried",
            f"{_DECL}test_every_parameter_emitted_is_a_declared_constant_whatever_the_value",
        ),
    ),
    # A registered rule shows whatever travels under a name it registered.
    (
        "decl67-rule-name-only",
        _REFUSALS,
        "            (name, _spelled(value)): value for name, value in rule.params.items()\n",
        "            (name, _spelled(item)): item for name, item in ctx.items()\n",
        _DECLARED,
        _T_REGISTERED_VALUE,
    ),
    # A rule's error carries no registered value.
    (
        "decl67-rule-error-values",
        _REFUSALS,
        "        return PydanticCustomError(self.type, self.message, dict(self.params) or None)",
        "        return PydanticCustomError(self.type, self.message, None)",
        f"{_PROVENANCE} or {_DECLARED}",
        (f"{_PROV}test_a_registered_rule_s_error_carries_its_registered_values_only",),
    ),
    # A rule registers a value that is not a constant.
    (
        "decl67-rule-value-type",
        _REFUSALS,
        "            if type(value) not in _CONSTANT_TYPES:\n",
        "            if False:\n",
        _PROVENANCE,
        (f"{_PROV}test_a_registered_rule_s_error_carries_its_registered_values_only",),
    ),
    # The rules can be changed at run time.
    (
        "decl67-rules-writable",
        _REFUSALS,
        "RULES: Mapping[str, Rule] = MappingProxyType({rule.type: rule for"
        " rule in (TEXT_UNSTORABLE,)})",
        "RULES: Mapping[str, Rule] = {rule.type: rule for rule in (TEXT_UNSTORABLE,)}",
        _DECLARED,
        _T_FIXED_ONCE,
    ),
    # What a declaration states can be changed after it is read.
    (
        "decl67-declared-writable",
        _REFUSALS,
        "    return MappingProxyType(stated)\n",
        "    return stated\n",
        _DECLARED,
        _T_FIXED_ONCE,
    ),
    # `_build` builds a class it does not hold, rendering it against what it states.
    (
        "decl67-build-unheld",
        _MCP,
        "    if stated is None:\n        raise ToolError(UNDECLARED_MODEL)\n",
        "    if stated is None:\n        stated = declared(schema.__pydantic_core_schema__)\n",
        _DECLARED,
        _T_BUILT,
    ),
    # `_build` reads the class's schema now, not the snapshot.
    (
        "decl67-build-live",
        _MCP,
        "    stated = declarations().model(schema)\n",
        "    stated = declarations().model(schema) and declared(schema.__pydantic_core_schema__)\n",
        _DECLARED,
        (
            f"{_DECL}test_a_model_rebuilt_after_startup_gets_no_declared_trust",
            f"{_DECL}test_a_core_schema_changed_after_startup_changes_nothing",
        ),
    ),
    # A model is held by its name, not by its identity.
    (
        "decl67-model-by-name",
        _MCP,
        "        entry = self.models.get(id(schema))\n"
        "        return entry[1] if entry is not None and entry[0] is schema else None",
        "        name = getattr(schema, '__name__', None)\n"
        "        entry = next((e for e in self.models.values() if e[0].__name__ == name), None)\n"
        "        return entry[1] if entry is not None else None",
        _DECLARED,
        (f"{_DECL}test_build_refuses_a_class_named_as_a_declared_one",),
    ),
    # No request model is held.
    (
        "decl67-no-models",
        _MCP,
        "    chosen = request_models() if models is None else list(models)\n",
        "    chosen = [] if models is None else list(models)\n",
        _DECLARED,
        _T_DECLARED_BOUND,
    ),
    # The models can be changed at run time.
    (
        "decl67-models-writable",
        _MCP,
        "        models=MappingProxyType(\n"
        "            {id(model): (model,"
        " declared(model.__pydantic_core_schema__)) for model in chosen}\n"
        "        ),",
        "        models={id(model): (model,"
        " declared(model.__pydantic_core_schema__)) for model in chosen},",
        _DECLARED,
        _T_FIXED_ONCE,
    ),
    # Freezing again reads the tools and models again.
    (
        "decl67-freeze-again",
        _MCP,
        "    if _declarations is NONE_DECLARED:\n        _declarations = read_declarations()\n",
        "    _declarations = read_declarations()\n",
        _DECLARED,
        _T_FIXED_ONCE,
    ),
    # Building the app fixes no declarations: nothing is ever trusted.
    (
        "decl67-never-frozen",
        _MAIN,
        "    freeze_declarations()\n",
        "",
        _DECLARED,
        _T_DECLARED_BOUND,
    ),
    # A tool's argument refusal reads the tools FastMCP holds now.
    (
        "decl67-arguments-live",
        _MCP,
        "    return declarations().tool(message.name, await mcp.get_tool(message.name))\n",
        "    return read_declarations().tool(message.name, await mcp.get_tool(message.name))\n",
        _DECLARED,
        _T_LATE_TOOL,
    ),
    # The record kept beside a refused call shows what the tools FastMCP holds now state.
    (
        "decl67-kept-live",
        _MCP,
        _KEPT144,
        "    every = read_declarations().tools.values()\n"
        "    return {k: v for h in every for k, v in h.stated.items()}\n",
        _DECLARED,
        _T_LATE_TOOL,
    ),
    # ...or spells a location with the names they declare.
    (
        "decl67-names-live",
        _MCP,
        _NAMES144,
        "    return frozenset().union(*(h.names for h in read_declarations().tools.values()))\n",
        _DECLARED,
        _T_LATE_TOOL,
    ),
    # REST's handler reads the matched route's schema now.
    (
        "decl67-route-live",
        _MAIN,
        "    stated = _declared_by_route(request)",
        '    stated = declared(*route_schemas(request.scope.get("route")))',
        _DECLARED,
        _T_LATE_ROUTE,
    ),
    # A route is looked up by its path, not by its identity.
    (
        "decl67-route-by-path",
        _MAIN,
        "    entry = snapshot.get(id(route))\n"
        "    return entry[1] if entry is not None and entry[0] is route else NOTHING",
        '    path = getattr(route, "path", None)\n'
        "    entry = next((e for e in snapshot.values() if e[0].path == path), None)\n"
        "    return entry[1] if entry is not None else NOTHING",
        _DECLARED,
        (f"{_DECL}test_a_route_added_after_startup_at_a_declared_path_gets_no_declared_trust",),
    ),
    # Building the app keeps no snapshot of its routes: no route's bound is shown.
    (
        "decl67-routes-unkept",
        _MAIN,
        "    setattr(app.state, ROUTE_DECLARATIONS_ATTR, route_declarations(app))\n",
        "",
        "short_valid_value",
        _T_SHORT_VALUE,
    ),
    # The routes' snapshot can be changed at run time.
    (
        "decl67-routes-writable",
        _MAIN,
        "    return MappingProxyType(\n"
        "        {id(route): (route, declared(*route_schemas(route))) for"
        " route in _api_routes(app_.routes)}\n"
        "    )",
        "    return {id(route): (route, declared(*route_schemas(route))) for"
        " route in _api_routes(app_.routes)}",
        _DECLARED,
        _T_FIXED_ONCE,
    ),
    # An included router's routes are not read: their bounds are not shown.
    (
        "decl67-included-routes",
        _MAIN,
        "            yield from _api_routes(route.original_router.routes)  #"
        " type: ignore[attr-defined]\n",
        "            continue\n",
        "short_valid_value",
        _T_SHORT_VALUE,
    ),
    # A refusal checks each parameter against every finding's input again: the backstop's
    # cost, brought back over the findings.
    (
        "decl67-cost-search-inputs",
        _REFUSALS,
        "    return [finding(entry, stated) for entry in raw]",
        "    entries = list(raw)\n"
        "    return [\n"
        "        finding(entry, stated)\n"
        "        for entry in entries\n"
        '        if not any(str(other.get("input")) in str(entry.get("ctx"))'
        " for other in entries)\n"
        "        or True\n"
        "    ]",
        "cost_follows",
        _T_COST,
    ),
    # The call-site check misses a declared model's name shadowed in the body.
    (
        "decl67-check-shadowed",
        _DECLARED_TESTS,
        "        if isinstance(node, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):\n",
        "        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):\n",
        "call_site_check_reaches and shadowed",
        _T_CHECK_REACH,
    ),
    # ...misses `_build` taken as a value.
    (
        "decl67-check-alias",
        _DECLARED_TESTS,
        '            found.append(f"line {node.lineno}: _build taken as a value")\n',
        "            pass\n",
        "call_site_check_reaches and value",
        _T_CHECK_REACH,
    ),
    # ...trusts any module-level name.
    (
        "decl67-check-held",
        _DECLARED_TESTS,
        "            if id(namespace.get(first.id)) not in held:\n",
        "            if namespace.get(first.id) is None:\n",
        "call_site_check_reaches and module",
        _T_CHECK_REACH,
    ),
    # ...misses `_build` imported under another name inside a body (#67's review, round 1:
    # the check matched only the spelling `_build`).
    (
        "decl67-check-import-alias",
        _DECLARED_TESTS,
        "            or node.id in aliases\n",
        "",
        "call_site_check_reaches and imported",
        _T_CHECK_REACH,
    ),
    # ...misses a name another module bound to `_build`, read from the namespace.
    (
        "decl67-check-name-resolved",
        _DECLARED_TESTS,
        "            or (target is not None and _resolved(node, namespace) is target)\n",
        "",
        "re_exported",
        _T_CHECK_RE_EXPORT,
    ),
    # ...misses `_build` as the attribute of a module it cannot resolve.
    (
        "decl67-check-attribute-name",
        _DECLARED_TESTS,
        '        return node.attr == "_build" or (\n',
        "        return False or (\n",
        "call_site_check_reaches and attribute",
        _T_CHECK_REACH,
    ),
    # ...misses an attribute that names `_build` under another name.
    (
        "decl67-check-attribute-resolved",
        _DECLARED_TESTS,
        '        return node.attr == "_build" or (\n'
        "            target is not None and _resolved(node, namespace) is target\n"
        "        )\n",
        '        return node.attr == "_build"\n',
        "re_exported",
        _T_CHECK_RE_EXPORT,
    ),
    # ...reads a call through an attribute as `_build` taken as a value.
    (
        "decl67-check-called-attribute",
        _DECLARED_TESTS,
        "    called = {id(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}\n",
        "    called = {\n"
        "        id(node.func)\n"
        "        for node in ast.walk(tree)\n"
        "        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)\n"
        "    }\n",
        "passes_a_declared_model_however",
        _T_CHECK_PASSES_REACHED,
    ),
]

# --- #65: a kept record names a request's method only when the server declares it, held
# by tests/test_request_methods.py, the real-server case in tests/test_access_logging.py
# and the template's in tests/test_ingress_generation.py. One case per writer (the
# ingress refusal's row, uvicorn's access record, nginx's access line), then each part
# they share: the list of verbs, the comparison, and the template's generated map.
_REGISTRY = ROOT / "app/auth/registry.py"
_TEMPLATE = ROOT.parent / "frontend/nginx/default.conf.template"
#: The tests #65 wrote for each writer and for what they share (#82).
_METHODS = "tests/test_request_methods.py::"
_T_REFUSAL_ROW = (f"{_METHODS}test_the_ingress_refusal_row_names_only_a_declared_method",)
_T_ACCESS_RECORD = (f"{_METHODS}test_the_access_record_names_only_a_declared_method",)
_T_ACCESS_LINE = (
    "tests/test_ingress_generation.py::test_the_access_line_names_only_a_declared_method",
)
_T_METHOD_REGION = (
    "tests/test_ingress_generation.py::test_the_request_method_region_equals_the_registry_render",
)
_T_EVERY_VERB = (f"{_METHODS}test_the_declared_methods_are_every_verb_the_server_declares",)
CASES += [
    # The ingress refusal's row keeps the method as sent.
    (
        "method65-audit-detail",
        _AUDIT,
        "            detail=f\"method={kept_method(scope.get('method'))} setting={setting}\",",
        "            detail=f\"method={scope.get('method', '')} setting={setting}\",",
        "ingress_refusal_row_names_only_a_declared_method",
        _T_REFUSAL_ROW,
    ),
    # uvicorn's access record keeps the method as sent.
    (
        "method65-access-record",
        _HYGIENE,
        "                record.args = (peer, kept_method(method), target, version, status)",
        "                record.args = (peer, method, target, version, status)",
        "access_record_names_only_a_declared_method or access_records_name_only",
        _T_ACCESS_RECORD
        + ("tests/test_access_logging.py::test_access_records_name_only_a_declared_method",),
    ),
    # nginx's access line logs `$request_method` again.
    (
        "method65-nginx-log-format",
        _TEMPLATE,
        '"$serialbox_log_method $serialbox_log_path $server_protocol"',
        '"$request_method $serialbox_log_path $server_protocol"',
        "access_line_names_only_a_declared_method",
        _T_ACCESS_LINE,
    ),
    # nginx's map passes an undeclared method through.
    (
        "method65-nginx-map-default",
        _TEMPLATE,
        "    default undeclared;\n",
        "    default $request_method;\n",
        "request_method_region_equals or access_line_names_only_a_declared_method",
        _T_METHOD_REGION,
    ),
    # The render matches a map's plain string, which nginx compares ignoring case.
    (
        "method65-render-case",
        _REGISTRY,
        '    lines.extend(f"{indent}~^{method}$ {method};" for method in DECLARED_METHODS)',
        '    lines.extend(f"{indent}{method} {method};" for method in DECLARED_METHODS)',
        "request_method_region_equals",
        _T_METHOD_REGION,
    ),
    # The comparison ignores case: `get` is kept as `GET`.
    (
        "method65-kept-case",
        _REGISTRY,
        "    return _KEPT_METHODS.get(method, UNDECLARED_METHOD)",
        "    return _KEPT_METHODS.get(method.upper(), UNDECLARED_METHOD)",
        "names_only_a_declared_method",
        _T_REFUSAL_ROW + _T_ACCESS_RECORD,
    ),
    # A value that is not text is kept as it came.
    (
        "method65-kept-not-text",
        _REGISTRY,
        "    if not isinstance(method, str):\n        return UNDECLARED_METHOD",
        "    if not isinstance(method, str):\n        return method",
        "method_that_is_not_text",
        (f"{_METHODS}test_an_access_record_method_that_is_not_text_is_undeclared",),
    ),
    # A short upper-case token is kept as sent: `PUT`, `TRACE`, `BREW` (the orchestrator's
    # mutant on PR #73).
    (
        "method65-kept-short-token",
        _REGISTRY,
        "    return _KEPT_METHODS.get(method, UNDECLARED_METHOD)",
        "    if method.isalpha() and method.isupper() and len(method) <= 7:\n"
        "        return method\n"
        "    return _KEPT_METHODS.get(method, UNDECLARED_METHOD)",
        "names_only_a_declared_method",
        _T_REFUSAL_ROW + _T_ACCESS_RECORD,
    ),
    # A verb the server serves is missing from the list, and is logged as undeclared.
    (
        "method65-list-drops",
        _REGISTRY,
        'DECLARED_METHODS: tuple[str, ...] = ("GET", "HEAD", "POST", "PATCH", "DELETE", "OPTIONS")',
        'DECLARED_METHODS: tuple[str, ...] = ("GET", "HEAD", "POST", "DELETE", "OPTIONS")',
        "declared_methods_are_every_verb",
        _T_EVERY_VERB,
    ),
    # The list keeps a verb nothing serves.
    (
        "method65-list-adds",
        _REGISTRY,
        'DECLARED_METHODS: tuple[str, ...] = ("GET", "HEAD", "POST", "PATCH", "DELETE", "OPTIONS")',
        'DECLARED_METHODS: tuple[str, ...] = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", '
        '"OPTIONS")',
        "declared_methods_are_every_verb",
        _T_EVERY_VERB,
    ),
]

# --- #69: what the process's other loggers keep, held by tests/test_library_records.py,
# and an expiry UTC can't hold, held by tests/test_auth_tokens.py. The HTTP clients'
# record (each part of it, the branch, and the provider that names its URLs), each
# logger whose exception keeps frames and type only, asyncio's and concurrent.futures'
# sentences, the engine's backstop, and the expiry's bound.
_DB = ROOT / "app/db.py"
#: The tests #69 wrote, each for one part of what a library's record keeps (#82).
_LIBRARY = "tests/test_library_records.py::"
_T_URL_NAMED = (f"{_LIBRARY}test_a_request_record_names_only_a_url_the_server_named",)
_T_SERVER_WORDS = (
    f"{_LIBRARY}test_a_request_record_keeps_the_server_s_words_for_what_the_other_end_sent",
)
_T_OTHER_RECORD = (
    f"{_LIBRARY}test_any_other_http_client_record_keeps_its_place_and_not_its_words",
)
_T_CIMD = (f"{_LIBRARY}test_the_cimd_fetch_keeps_no_url_the_caller_chose",)
_T_FRAMES = (f"{_LIBRARY}test_an_exception_keeps_its_frames_and_types_only",)
_T_ASYNCIO = (f"{_LIBRARY}test_asyncio_keeps_its_sentence_and_not_the_context_it_appends",)
_T_FUTURES = (f"{_LIBRARY}test_concurrent_futures_keeps_its_sentence_and_withholds_the_future",)
_T_DATABASE_ERROR = (f"{_LIBRARY}test_a_database_error_keeps_no_parameter_in_its_record",)
CASES += [
    # The HTTP clients' record names any URL it fetched.
    (
        "log69-http-url-any",
        _HYGIENE,
        "    return text if text is not None and text in _NAMED_URLS else OMITTED",
        "    return text if text is not None else OMITTED",
        "url_the_caller_chose or names_only_a_url_the_server_named",
        _T_URL_NAMED,
    ),
    # The issue's first remedy: a URL kept for its origin. The CIMD client ID may sit on
    # the issuer's own host.
    (
        "log69-http-url-origin",
        _HYGIENE,
        "    return text if text is not None and text in _NAMED_URLS else OMITTED",
        "    named = {httpx.URL(url).netloc for url in _NAMED_URLS}\n"
        "    return text if text is not None and httpx.URL(text).netloc in named else OMITTED",
        "names_only_a_url_the_server_named",
        _T_URL_NAMED,
    ),
    # The HTTP clients' records are left as the libraries wrote them.
    (
        "log69-http-branch",
        _HYGIENE,
        "        elif _under(record.name, HTTP_CLIENT_LOGGERS):",
        "        elif _under(record.name, ()):",
        "url_the_caller_chose or request_record or http_client_record",
        _T_URL_NAMED + _T_SERVER_WORDS,
    ),
    # The method is kept as the client sent it.
    (
        "log69-http-method",
        _HYGIENE,
        "            kept_method(method),\n            _kept_url(url),",
        "            method,\n            _kept_url(url),",
        "server_s_words_for_what_the_other_end_sent",
        _T_SERVER_WORDS,
    ),
    # The protocol version is kept as the other end wrote it.
    (
        "log69-http-version",
        _HYGIENE,
        "        kept_version = version if isinstance(version, str) and version in HTTP_VERSIONS "
        "else OMITTED",
        "        kept_version = version",
        "server_s_words_for_what_the_other_end_sent",
        _T_SERVER_WORDS,
    ),
    # The reason phrase is kept as the other end wrote it.
    (
        "log69-http-phrase",
        _HYGIENE,
        "            _standard_phrase(status),",
        "            _phrase,",
        "server_s_words_for_what_the_other_end_sent",
        _T_SERVER_WORDS,
    ),
    # Any other record of the HTTP clients keeps its words.
    (
        "log69-http-other",
        _HYGIENE,
        "        )\n    else:\n        record.msg = DIAGNOSTIC_WITHHELD\n"
        "        record.args = (_location(record),)\n\n\n# --- asyncio",
        "        )\n    else:\n        pass\n\n\n# --- asyncio",
        "any_other_http_client_record",
        _T_OTHER_RECORD,
    ),
    # The transports' records keep their words.
    (
        "log69-http-transport",
        _HYGIENE,
        "        elif _under(record.name, HTTP_TRANSPORT_LOGGERS):",
        "        elif _under(record.name, ()):",
        "any_other_http_client_record",
        _T_OTHER_RECORD,
    ),
    # The provider no longer names its discovery document's URL.
    (
        "log69-provider-discovery",
        _OIDC,
        "        name_outgoing_url(self.discovery_url)\n",
        "",
        "cimd_fetch_keeps_no_url or kept_url_list_is_the_server_s",
        _T_CIMD + (f"{_LIBRARY}test_the_kept_url_list_is_the_server_s",),
    ),
    # The provider no longer names the endpoints its discovery document names.
    (
        "log69-provider-endpoints",
        _OIDC,
        "                if endpoint is not None:\n                    name_outgoing_url(endpoint)",
        "                if endpoint is not None:\n                    pass",
        "cimd_fetch_keeps_no_url",
        _T_CIMD,
    ),
    # `uvicorn.error` keeps an exception's message.
    (
        "log69-frames-uvicorn",
        _HYGIENE,
        'FRAMED_LOGGERS = ("uvicorn.error", "serialbox")',
        'FRAMED_LOGGERS = ("serialbox",)',
        "exception_keeps_its_frames_and_types_only or route_s_unexpected_exception "
        "or database_error_keeps",
        _T_FRAMES
        + (f"{_LIBRARY}test_a_route_s_unexpected_exception_keeps_its_frames_and_type",)
        + _T_DATABASE_ERROR,
    ),
    # The app's own loggers keep an exception's message.
    (
        "log69-frames-app",
        _HYGIENE,
        'FRAMED_LOGGERS = ("uvicorn.error", "serialbox")',
        'FRAMED_LOGGERS = ("uvicorn.error",)',
        "exception_keeps_its_frames_and_types_only or app_s_own_records",
        _T_FRAMES + (f"{_LIBRARY}test_the_app_s_own_records_keep_their_sentences",),
    ),
    # asyncio keeps an exception's message.
    (
        "log69-frames-asyncio",
        _HYGIENE,
        "            _asyncio(record)\n            _keep_frames(record)",
        "            _asyncio(record)",
        "asyncio_keeps_its_sentence or exception_keeps_its_frames_and_types_only",
        _T_FRAMES + _T_ASYNCIO,
    ),
    # concurrent.futures keeps an exception's message.
    (
        "log69-frames-futures",
        _HYGIENE,
        "            _registered(record, FUTURES_RECORDS, DIAGNOSTIC_WITHHELD)\n"
        "            _keep_frames(record)",
        "            _registered(record, FUTURES_RECORDS, DIAGNOSTIC_WITHHELD)",
        "concurrent_futures_keeps or exception_keeps_its_frames_and_types_only",
        _T_FRAMES + _T_FUTURES,
    ),
    # The HTTP clients keep an exception's message (the orchestrator's mutant on PR #77).
    (
        "log69-frames-http-client",
        _HYGIENE,
        "            _outgoing_request(record)\n            _keep_frames(record)",
        "            _outgoing_request(record)",
        "exception_keeps_its_frames_and_types_only",
        _T_FRAMES,
    ),
    # Their transports keep an exception's message.
    (
        "log69-frames-http-transport",
        _HYGIENE,
        "            record.args = (_location(record),)\n            _keep_frames(record)\n"
        '        elif _under(record.name, ("asyncio",)):',
        "            record.args = (_location(record),)\n"
        '        elif _under(record.name, ("asyncio",)):',
        "exception_keeps_its_frames_and_types_only",
        _T_FRAMES,
    ),
    # Every logger the policy names keeps an exception's message.
    (
        "log69-frames-helper",
        _HYGIENE,
        "        record.exc_text = _frames(record.exc_info)\n        record.exc_info = None",
        "        pass",
        "exception_keeps_its_frames_and_types_only",
        _T_FRAMES + (f"{_PROV}test_a_library_record_s_exception_keeps_its_frames_and_types_only",),
    ),
    # asyncio keeps the context it appends to its sentence.
    (
        "log69-asyncio-context",
        _HYGIENE,
        "        record.msg = head\n",
        "        record.msg = message\n",
        "asyncio_keeps_its_sentence",
        _T_ASYNCIO,
    ),
    # An unregistered asyncio record keeps its words.
    (
        "log69-asyncio-other",
        _HYGIENE,
        "        record.args = ()\n    else:\n        record.msg = DIAGNOSTIC_WITHHELD\n"
        "        record.args = (_location(record),)",
        "        record.args = ()\n    else:\n        pass",
        "asyncio_keeps_its_sentence",
        _T_ASYNCIO,
    ),
    # concurrent.futures keeps the future it describes.
    (
        "log69-futures-argument",
        _HYGIENE,
        '    "exception calling callback for %r": (_omitted,),',
        '    "exception calling callback for %r": (str,),',
        "concurrent_futures_keeps",
        _T_FUTURES,
    ),
    # The engine puts a statement's parameters in its errors again.
    (
        "log69-hide-parameters",
        _DB,
        "            hide_parameters=True,",
        "            hide_parameters=False,",
        "sqlalchemy_writes_no_statement or database_error_keeps",
        (f"{_LIBRARY}test_sqlalchemy_writes_no_statement_and_hides_parameters",)
        + _T_DATABASE_ERROR,
    ),
    # An expiry UTC can't hold reaches the database.
    (
        "log69-expiry-bound",
        _TOKENS,
        "        expires_at.astimezone(UTC)\n    except OverflowError:",
        "        pass\n    except OverflowError:",
        "expiry",
        (
            "tests/test_auth_tokens.py::test_an_expiry_utc_cannot_hold_is_a_422_naming_the_field",
            "tests/test_auth_tokens.py::test_the_expiry_bound_is_the_services",
        ),
    ),
    # What the api process writes outside the logging module (#79), held by
    # `tests/test_outside_logging.py`. Each hook left uninstalled.
    (
        "log79-hook-excepthook",
        _HYGIENE,
        "    sys.excepthook = _uncaught\n",
        "",
        "channel_keeps_frames or installed_by_the_app",
        (_OUTSIDE + "test_a_channel_keeps_frames_and_type_and_never_the_message[main thread]",),
    ),
    (
        "log79-hook-threading",
        _HYGIENE,
        "    threading.excepthook = _thread_died\n",
        "",
        "channel_keeps_frames or installed_by_the_app or real_server",
        (_OUTSIDE + "test_a_channel_keeps_frames_and_type_and_never_the_message[thread]",),
    ),
    (
        "log79-hook-unraisable",
        _HYGIENE,
        "    sys.unraisablehook = _unraisable\n",
        "",
        "channel_keeps_frames or installed_by_the_app or real_server",
        (_OUTSIDE + "test_a_channel_keeps_frames_and_type_and_never_the_message",),
    ),
    (
        "log79-hook-warnings",
        _HYGIENE,
        "    warnings.showwarning = _show_warning\n",
        "",
        "channel_keeps_frames or installed_by_the_app or real_server",
        (_OUTSIDE + "test_a_channel_keeps_frames_and_type_and_never_the_message[warning]",),
    ),
    (
        "log79-hook-handle-error",
        _HYGIENE,
        "    logging.Handler.handleError = _handle_error\n",
        "",
        "channel_keeps_frames or installed_by_the_app",
        (_OUTSIDE + "test_a_channel_keeps_frames_and_type_and_never_the_message[handler failure]",),
    ),
    # The app installs none of them.
    (
        "log79-install",
        _HYGIENE,
        "        logging.setLogRecordFactory(PrivateLogRecords(previous))\n"
        "    _install_process_hooks()",
        "        logging.setLogRecordFactory(PrivateLogRecords(previous))",
        "channel_keeps_frames or installed_by_the_app or real_server",
        (_OUTSIDE + "test_the_hooks_are_installed_by_the_app_alone",),
    ),
    # The channels write through a logger the factory does not frame.
    (
        "log79-process-logger",
        _HYGIENE,
        'PROCESS_LOGGER = "serialbox.process"',
        'PROCESS_LOGGER = "process"',
        "channel_keeps_frames or real_server",
        (_OUTSIDE + "test_a_channel_keeps_frames_and_type_and_never_the_message",),
    ),
    # An unraisable exception keeps a sentence CPython's source does not write.
    (
        "log79-unraisable-sentence",
        _HYGIENE,
        "hook_args.err_msg if hook_args.err_msg in UNRAISABLE_SENTENCES else None",
        "hook_args.err_msg",
        "unregistered_sentence",
        (_OUTSIDE + "test_an_unregistered_sentence_and_an_object_s_repr_are_not_kept",),
    ),
    # An unraisable exception names its object by its repr.
    (
        "log79-unraisable-repr",
        _HYGIENE,
        '    return f"{kind} {name}" if isinstance(name, str) else kind',
        "    return repr(obj)",
        "unregistered_sentence or channel_keeps_frames",
        (
            _OUTSIDE
            + "test_a_channel_keeps_frames_and_type_and_never_the_message[weak reference callback]",
            _OUTSIDE + "test_an_unregistered_sentence_and_an_object_s_repr_are_not_kept",
        ),
    ),
    # A thread that exits writes a record.
    (
        "log79-thread-exit",
        _HYGIENE,
        "        if hook_args.exc_type is SystemExit:\n            return\n",
        "",
        "thread_that_exits",
        (_OUTSIDE + "test_a_thread_that_exits_writes_nothing",),
    ),
    # A hook handed no exception object says nothing of its type.
    (
        "log79-no-exception",
        _HYGIENE,
        '        msg, args = f"{msg} (%s: {OMITTED})", (*args, _type_name(kind))',
        "        pass",
        "handed_no_exception",
        (_OUTSIDE + "test_a_hook_handed_no_exception_names_its_type",),
    ),
    # A hook whose record fails writes nothing.
    (
        "log79-fallback",
        _HYGIENE,
        "            _sys.stderr.write(_sentence)",
        "            pass",
        "record_fails_writes_a_fixed_sentence",
        (_OUTSIDE + "test_a_hook_whose_record_fails_writes_a_fixed_sentence",),
    ),
    # A warning's record keeps its words.
    (
        "log79-warning-words",
        _HYGIENE,
        "            WARNING_RECORD, str(filename), lineno, _type_name(kind)",
        '            "%s", str(message)',
        "channel_keeps_frames or real_server",
        (_OUTSIDE + "test_a_channel_keeps_frames_and_type_and_never_the_message[warning]",),
    ),
    # `py.warnings` is left as written.
    (
        "log79-warning-policy",
        _HYGIENE,
        '        elif record.name == "py.warnings":\n            _warning_record(record)\n',
        "",
        "channel_keeps_frames or other_warning_record",
        (
            _OUTSIDE
            + "test_a_channel_keeps_frames_and_type_and_never_the_message[captured warning]",
            _OUTSIDE + "test_any_other_warning_record_keeps_its_place_and_not_its_words",
        ),
    ),
    # The server's warning template is kept with a line that is not a number.
    (
        "log79-warning-line",
        _HYGIENE,
        "        and type(args[1]) is int\n",
        "",
        "other_warning_record",
        (_OUTSIDE + "test_any_other_warning_record_keeps_its_place_and_not_its_words",),
    ),
    # The server's warning template is kept with a category that is not text.
    (
        "log79-warning-category",
        _HYGIENE,
        "        and all(isinstance(arg, str) for arg in (args[0], args[2]))\n",
        "",
        "other_warning_record",
        (_OUTSIDE + "test_any_other_warning_record_keeps_its_place_and_not_its_words",),
    ),
    # A handler's failure names the record's arguments.
    (
        "log79-handle-error-args",
        _HYGIENE,
        "LOGGING_ERROR % _location(record)",
        "LOGGING_ERROR % repr(record.args)",
        "channel_keeps_frames",
        (_OUTSIDE + "test_a_channel_keeps_frames_and_type_and_never_the_message[handler failure]",),
    ),
    # A handler's failure keeps its exception's message.
    (
        "log79-handle-error-frames",
        _HYGIENE,
        "_frames(sys.exc_info()) + ",
        '"".join(traceback.format_exception(*sys.exc_info())) + ',
        "channel_keeps_frames",
        (_OUTSIDE + "test_a_channel_keeps_frames_and_type_and_never_the_message[handler failure]",),
    ),
    # Any `py.warnings` record with the server's argument shape is kept, whatever its
    # template (the orchestrator's mutant on PR #81).
    (
        "log79-warning-template",
        _HYGIENE,
        "        record.msg == WARNING_RECORD\n        and ",
        "        ",
        "other_warning_record",
        (_OUTSIDE + "test_any_other_warning_record_keeps_its_place_and_not_its_words",),
    ),
    # The hooks go in on every call, over one installed later (the orchestrator's mutant
    # on PR #81).
    (
        "log79-hooks-once",
        _HYGIENE,
        "        return\n    _process_hooks_installed = True\n",
        "        pass\n",
        "later_stays_in_charge",
        (_OUTSIDE + "test_a_hook_installed_later_stays_in_charge",),
    ),
    # A kept exception names a group's members and says whether a link is a cause or a
    # context (#83), held by `tests/test_kept_exceptions.py`. A group's members not
    # walked: the old `builtins.ExceptionGroup: <omitted>` and nothing after it.
    (
        "log83-members",
        _HYGIENE,
        "                self.exception(members[i])\n",
        "                pass\n",
        "group_names_every_member",
        (_KEPT + "test_a_group_names_every_member_with_its_frames_and_its_own_chain",),
    ),
    # A member written without its own chain.
    (
        "log83-member-chain",
        _HYGIENE,
        "                self.exception(members[i])\n",
        "                self.link(members[i], walk=True)\n",
        "group_names_every_member",
        (_KEPT + "test_a_group_names_every_member_with_its_frames_and_its_own_chain",),
    ),
    # A group inside a group written as its frames and type alone.
    (
        "log83-nested",
        _HYGIENE,
        "        if not (walk and isinstance(exc, BaseExceptionGroup)):\n",
        "        if not (walk and isinstance(exc, BaseExceptionGroup) and self.depth == 0):\n",
        "nested_group_names",
        (_KEPT + "test_a_nested_group_names_the_members_at_every_depth",),
    ),
    # A group's own message kept.
    (
        "log83-group-message",
        _HYGIENE,
        "        self.emit(kept_type)\n        # The group's own tuple",
        '        self.emit(f"{_type_name(type(exc))}: {exc}\\n")\n        # The group\'s own tuple',
        "group_names_every_member",
        (_KEPT + "test_a_group_names_every_member_with_its_frames_and_its_own_chain",),
    ),
    # The cause's sentence and the context's swapped.
    (
        "log83-sentences",
        _HYGIENE,
        'CAUSE_SENTENCE = "\\nThe above exception was the direct cause of the following '
        'exception:\\n\\n"\nCONTEXT_SENTENCE = "\\nDuring handling of the above exception, '
        'another exception occurred:\\n\\n"',
        'CAUSE_SENTENCE = "\\nDuring handling of the above exception, another exception '
        'occurred:\\n\\n"\nCONTEXT_SENTENCE = "\\nThe above exception was the direct cause '
        'of the following exception:\\n\\n"',
        "cause_and_a_context",
        (_KEPT + "test_a_cause_and_a_context_each_get_python_s_sentence_in_their_place",),
    ),
    # A suppressed context written (`raise … from None`).
    (
        "log83-suppressed",
        _HYGIENE,
        "                and not exc.__suppress_context__\n",
        "",
        "suppressed_context",
        (_KEPT + "test_a_suppressed_context_is_not_written",),
    ),
    # A member already written walked again: a group shared at every level multiplies.
    (
        "log83-shared",
        _HYGIENE,
        "        if id(exc) in self.seen:\n"
        "            self.link(exc, walk=False)\n            return\n",
        "",
        "walked_once",
        (_KEPT + "test_a_member_a_group_holds_more_than_once_is_walked_once",),
    ),
    # Python's bounds on a group's width and depth moved by one.
    (
        "log83-width",
        _HYGIENE,
        "GROUP_WIDTH = 15\n",
        "GROUP_WIDTH = 16\n",
        "python_s_traceback",
        (_KEPT + "test_a_kept_exception_is_python_s_traceback_with_the_server_s_type_lines",),
    ),
    (
        "log83-depth",
        _HYGIENE,
        "GROUP_DEPTH = 10\n",
        "GROUP_DEPTH = 11\n",
        "python_s_traceback",
        (_KEPT + "test_a_kept_exception_is_python_s_traceback_with_the_server_s_type_lines",),
    ),
    # A group's members read through `exc.exceptions`, which a subclass can replace, not
    # from the group's own tuple (#88; the orchestrator's mutant on PR #85).
    (
        "log83-own-members",
        _HYGIENE,
        "        members = BaseExceptionGroup.exceptions.__get__(exc)\n",
        "        members = exc.exceptions\n",
        "replaces_its_members",
        (_KEPT + "test_a_group_that_replaces_its_members_is_written_from_its_own",),
    ),
]

# --- #78: the harness's own verdict, held by tests/test_mutation_verdict.py against a
# probe pytest really runs, and the check that a named test exists, by
# tests/test_mutation_anchors.py. Each case names its test. Every anchor here spans a
# line break: one that didn't would also match the string that spells it below, in
# this file, and count twice. Under `-k mutation_anchors` the anchor count goes red
# first, since each mutant moves its own anchor; that is the rerun at work.
_HARNESS = ROOT / "mutation_test.py"
_VERDICT = "mutation_verdict"
_VERDICT_TESTS = "tests/test_mutation_verdict.py::"
_NAMED_CHECK = "tests/test_mutation_anchors.py::test_a_named_test_that_is_not_one_is_reported"
_RERUN_IF = "            and not is_named(outcome.first_failed, expected)\n        ):"
_RERUN = "        ):\n            rerun = runner(expr, expected,"
_BOUNDARY = (
    '    under one."""\n    return any(node_id == e or node_id.startswith((f"{e}::", f"{e}["))'
)
CASES += [
    # A kill by a test the case does not name is never checked: the old RED.
    (
        "mut78-no-rerun",
        _HARNESS,
        _RERUN_IF,
        "            and False\n        ):",
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_kill_by_another_test_whose_named_test_passes_reads_wrong",),
    ),
    # A named test that went red first runs again, for nothing.
    (
        "mut78-rerun-on-a-match",
        _HARNESS,
        _RERUN_IF,
        "            and True\n        ):",
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_named_test_that_goes_red_first_reads_red_and_is_not_run_again",),
    ),
    # The rerun is the whole selection again, which `-x` stops where it stopped.
    (
        "mut78-rerun-the-selection",
        _HARNESS,
        _RERUN,
        "        ):\n            rerun = runner(expr, TEST_FILES,",
        _VERDICT,
        (
            f"{_VERDICT_TESTS}"
            "test_a_named_test_that_runs_after_the_first_failure_reads_red_and_is_named",
        ),
    ),
    # The rerun leaves the case's `-k` behind, so it runs tests the case never selects.
    (
        "mut78-rerun-without-k",
        _HARNESS,
        _RERUN,
        '        ):\n            rerun = runner("", expected,',
        _VERDICT,
        (
            f"{_VERDICT_TESTS}"
            "test_named_tests_the_selection_does_not_run_are_an_error_not_a_verdict",
        ),
    ),
    # Named tests that pass against the mutant read as a kill.
    (
        "mut78-wrong-reads-red",
        _HARNESS,
        '    if rerun.code == 0:\n        return Verdict(\n            "WRONG",',
        '    if rerun.code == 0:\n        return Verdict(\n            "RED",',
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_kill_by_another_test_whose_named_test_passes_reads_wrong",),
    ),
    # A name read as a plain prefix: `test_b` names `test_bc`.
    (
        "mut78-plain-prefix",
        _HARNESS,
        _BOUNDARY,
        '    under one."""\n    return any(node_id == e or node_id.startswith(e)',
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_test_whose_name_only_starts_with_the_named_one_is_not_it",),
    ),
    # A named test's parametrization is not the named test.
    (
        "mut78-no-parametrization",
        _HARNESS,
        _BOUNDARY,
        '    under one."""\n    return any(node_id == e or node_id.startswith(f"{e}::")',
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_named_parametrization_counts_as_the_named_test",),
    ),
    # A kill the summary names no test for is counted, unnamed (PR #76's survivor).
    (
        "mut78-unnamed-kill",
        _HARNESS,
        "    if not red:\n        # A failure the short summary",
        "    if False:\n        # A failure the short summary",
        _VERDICT,
        (
            f"{_VERDICT_TESTS}test_a_kill_whose_summary_names_no_test_is_an_error",
            f"{_VERDICT_TESTS}test_an_unnamed_kill_fails_the_run",
        ),
    ),
    # A WRONG case does not fail the run.
    (
        "mut78-wrong-passes-the-run",
        _HARNESS,
        '        if verdict.name != "RED":\n            failures.append(case[0])',
        '        if verdict.name not in ("RED", "WRONG"):\n            failures.append(case[0])',
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_wrong_case_fails_the_run_and_is_listed",),
    ),
    # The check that a named test exists: the test's name not looked for…
    (
        "mut78-named-test-not-looked-for",
        _HARNESS,
        '    for name in match["names"].split("::")[1:]:\n        if not re.search(',
        '    for name in match["names"].split("::")[1:]:\n        if False and re.search(',
        "mutation_anchors",
        (_NAMED_CHECK,),
    ),
    # …a file outside the suites taken…
    (
        "mut78-named-outside-the-suites",
        _HARNESS,
        '    path = match["path"]\n    if not any(path.startswith(f"{suite}/")',
        '    path = match["path"]\n    if False and any(path.startswith(f"{suite}/")',
        "mutation_anchors",
        (_NAMED_CHECK,),
    ),
    # …and parameters with no test before them taken.
    (
        "mut78-named-parameters-alone",
        _HARNESS,
        '    if not match or (match["params"] and not match["names"]):\n',
        "    if not match:\n",
        "mutation_anchors",
        (_NAMED_CHECK,),
    ),
]

# --- #106: a case naming several tests owes a kill by each, unless its names are an
# `AnyOf`. Each new branch of `judge()`, `_verdict()` and what they read, broken on its
# own, held by tests/test_mutation_verdict.py against the probe; the marker's shape by
# tests/test_mutation_anchors.py. As above, every anchor spans a line break.
_EACH_RERUN = (
    "        if each and is_kill(outcome) and outcome.first_failed:\n"
    "            rerun = runner(expr, expected, limit=limit.seconds, every=True)"
)
_EACH_RED = (
    f"{_VERDICT_TESTS}test_a_case_naming_several_tests_reads_red_when_each_goes_red"
    "[a-named-test-first]"
)
_BLIND = f"{_VERDICT_TESTS}test_a_named_test_blind_to_the_mutant_reads_blind_and_is_named"
_SEEN = (
    "    summary, red = outcome.summary, outcome.first_failed\n"
    "    blind = [entry for entry in expected if not any(is_named(f, (entry,)) for f in"
    " rerun.failed)]"
)
_ANY_OF_CHECK = "tests/test_mutation_anchors.py::test_an_any_of_that_is_not_one_is_reported"
CASES += [
    # A case naming several tests never runs them after a kill: one named test's kill
    # is the old RED, and the blind one beside it goes unseen.
    (
        "mut78-each-never-run",
        _HARNESS,
        _EACH_RERUN,
        _EACH_RERUN.replace("if each and", "if False and"),
        _VERDICT,
        (_BLIND,),
    ),
    # The named tests run alone, but stopping at the first failure.
    (
        "mut78-each-stops-at-first",
        _HARNESS,
        _EACH_RERUN,
        _EACH_RERUN.replace("every=True", "every=False"),
        _VERDICT,
        (_EACH_RED,),
    ),
    (
        "mut78-run-keeps-x",
        _HARNESS,
        '    options = [option for option in PYTEST_OPTIONS if not (every and option == "-x")]\n'
        "    with tempfile",
        "    options = list(PYTEST_OPTIONS)\n    with tempfile",
        _VERDICT,
        (_EACH_RED,),
    ),
    # Only the summary's first FAILED line read.
    (
        "mut78-every-failure-unread",
        _HARNESS,
        '        elif line.startswith("FAILED "):\n            failed.append(failed_node_id(line))',
        '        elif line.startswith("FAILED "):\n            return (failed_node_id(line),)',
        "mutation_verdict or mutation_report",
        (
            _EACH_RED,
            "tests/test_mutation_report.py::"
            "test_only_the_short_summary_is_read_and_its_first_failed_line_wins",
        ),
    ),
    # A case naming one test owes the run of each too: a match costs a third run.
    (
        "mut78-each-from-one",
        _HARNESS,
        '    and not as `AnyOf` (#106)."""\n    return len(expected_tests(case)) > 1',
        '    and not as `AnyOf` (#106)."""\n    return len(expected_tests(case)) > 0',
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_named_test_that_goes_red_first_reads_red_and_is_not_run_again",),
    ),
    # `AnyOf` read as a plain tuple.
    (
        "mut78-any-of-ignored",
        _HARNESS,
        '    and not as `AnyOf` (#106)."""\n'
        "    return len(expected_tests(case)) > 1 and not isinstance(case[5], AnyOf)",
        '    and not as `AnyOf` (#106)."""\n    return len(expected_tests(case)) > 1',
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_case_marked_any_of_reads_red_when_one_goes_red",),
    ),
    # A named entry seen only through the first failure, or only by its own node id.
    (
        "mut78-seen-by-the-first-only",
        _HARNESS,
        _SEEN,
        _SEEN.replace("for f in rerun.failed)", "for f in rerun.failed[:1])"),
        _VERDICT,
        (_EACH_RED,),
    ),
    (
        "mut78-seen-by-its-own-id-only",
        _HARNESS,
        _SEEN,
        _SEEN.replace("is_named(f, (entry,))", "f == entry"),
        _VERDICT,
        (
            f"{_VERDICT_TESTS}"
            "test_a_named_file_and_a_named_test_are_each_seen_through_a_failure_under_it",
        ),
    ),
    # A blind entry read as a kill, or as one that does not fail the run.
    (
        "mut78-blind-reads-red",
        _HARNESS,
        '        return Verdict(\n            "BLIND",',
        '        return Verdict(\n            "RED",',
        _VERDICT,
        (_BLIND,),
    ),
    (
        "mut78-blind-passes-the-run",
        _HARNESS,
        '        if verdict.name != "RED":\n            failures.append(case[0])',
        '        if verdict.name not in ("RED", "BLIND"):\n            failures.append(case[0])',
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_blind_case_fails_the_run_and_is_listed",),
    ),
    # A run of each whose summary names no test, read as every entry blind.
    (
        "mut78-each-unnamed-rerun",
        _HARNESS,
        "    if each and is_kill(rerun) and rerun.failed:\n        return _each_verdict(",
        "    if each and is_kill(rerun):\n        return _each_verdict(",
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_run_of_each_whose_summary_names_no_test_is_an_error",),
    ),
    # The kill credited to the test that stopped the mutant's run, named or not.
    (
        "mut78-each-credits-the-stopper",
        _HARNESS,
        "    if is_named(red, expected):\n        killed = ",
        "    if True:\n        killed = ",
        _VERDICT,
        (
            f"{_VERDICT_TESTS}test_a_case_naming_several_tests_reads_red_when_each_goes_red"
            "[another-test-first]",
        ),
    ),
    # The line naming the test that stopped the run says it is named, or never does.
    (
        "mut78-killed-always-named",
        _HARNESS,
        '    names it."""\n    return f"killed by {red}" + (',
        '    names it."""\n    return f"killed by {red}" or (',
        _VERDICT,
        (f"{_VERDICT_TESTS}test_a_kill_by_another_test_whose_named_test_passes_reads_wrong",),
    ),
    (
        "mut78-killed-never-named",
        _HARNESS,
        '    names it."""\n    return f"killed by {red}" + (',
        '    names it."""\n    return f"killed by {red}, which it does not name" or (',
        _VERDICT,
        (_BLIND,),
    ),
    # The marker's shape not checked: its tests, its reason, and a hang naming several.
    (
        "mut78-any-of-tests-unchecked",
        _HARNESS,
        '    (any one of one is that one) or gives no reason (#106)."""\n'
        "    if not isinstance(marker.tests, tuple) or len(marker.tests) < 2:\n",
        '    (any one of one is that one) or gives no reason (#106)."""\n    if False:\n',
        "mutation_anchors",
        (_ANY_OF_CHECK,),
    ),
    (
        "mut78-any-of-reason-unchecked",
        _HARNESS,
        '        return f"AnyOf {marker.tests!r}: not a tuple of two or more node ids"\n'
        "    if not (isinstance(marker.why, str) and marker.why.strip()):\n",
        '        return f"AnyOf {marker.tests!r}: not a tuple of two or more node ids"\n'
        "    if False:\n",
        "mutation_anchors",
        (_ANY_OF_CHECK,),
    ),
    (
        "mut78-hang-naming-several-unchecked",
        _HARNESS,
        "            expected = expected.tests\n"
        "        elif len(case) > 6 and isinstance(case[6], Limit) and case[6].hangs",
        "            expected = expected.tests\n        elif False",
        "mutation_anchors",
        (_ANY_OF_CHECK,),
    ),
]

# --- #115: a named test the case's `-k` does not select. The harness tells it apart from
# one that ran and passed, from what the run of each lists (held by
# tests/test_mutation_verdict.py against the probe), and the suite checks every case's
# `-k` against one collection (held by tests/test_mutation_anchors.py against a probe
# collection). As above, every anchor spans a line break.
_UNSELECTED = f"{_VERDICT_TESTS}test_a_named_test_the_k_does_not_select_reads_error_and_is_named"
_RAN_AS = (
    f"{_VERDICT_TESTS}test_a_named_test_that_ran_and_did_not_fail_reads_blind_whatever_its_outcome"
)
_RAN_AS_ANY = tuple(f"{_RAN_AS}[{row}]" for row in ("passed", "skipped", "xfailed", "xpassed"))
_UNSELECTED_K = "mutation_verdict and (the_k_does_not_select or ran_and_did_not_fail)"
_EVERY = (
    "node id, which pytest otherwise folds into a count by file and line.\n"
    'EVERY_OPTIONS = ["-rfsxXp", "--no-fold-skipped"]'
)
_SELECTION_CHECK = (
    "tests/test_mutation_anchors.py::test_a_named_test_the_k_does_not_select_is_reported"
)
_SELECTION_K = "mutation_anchors and the_k_does_not_select"
CASES += [
    # A named entry the run of each never ran read as one that ran and passed: the
    # BLIND #115 found.
    (
        "mut78-unselected-reads-blind",
        _HARNESS,
        '    if unselected:\n        return Verdict(\n            "ERROR",',
        '    if False:\n        return Verdict(\n            "ERROR",',
        _UNSELECTED_K,
        (_UNSELECTED,),
    ),
    # The ERROR names every entry, not the ones never run.
    (
        "mut78-unselected-names-all",
        _HARNESS,
        ' selects none of the tests it names:"\n            f" {\', \'.join(unselected)}",',
        ' selects none of the tests it names:"\n            f" {\', \'.join(expected)}",',
        _UNSELECTED_K,
        (_UNSELECTED,),
    ),
    # An entry seen as run only through its own node id: a file, or a test named without
    # its parameters, reads as never run.
    (
        "mut78-ran-by-its-own-id-only",
        _HARNESS,
        "    unselected = [e for e in expected if not any(is_named(t, (e,)) for t in rerun.ran)]\n"
        "    if unselected:",
        "    unselected = [e for e in expected if not any(t == e for t in rerun.ran)]\n"
        "    if unselected:",
        "mutation_verdict and seen_through_a_failure_under_it",
        (
            f"{_VERDICT_TESTS}"
            "test_a_named_file_and_a_named_test_are_each_seen_through_a_failure_under_it",
        ),
    ),
    # The run of each lists failures alone, so every named test that ran and did not fail
    # reads as never run…
    (
        "mut78-each-lists-failures-only",
        _HARNESS,
        _EVERY,
        _EVERY.replace('"-rfsxXp"', '"-rf"'),
        _UNSELECTED_K,
        _RAN_AS_ANY,
    ),
    (
        "mut78-each-options-unused",
        _HARNESS,
        "*options, *(EVERY_OPTIONS if every else ())),\n            ],",
        "*options),\n            ],",
        _UNSELECTED_K,
        _RAN_AS_ANY,
    ),
    # …or one outcome of the four left out…
    (
        "mut78-each-no-passes",
        _HARNESS,
        _EVERY,
        _EVERY.replace('"-rfsxXp"', '"-rfsxX"'),
        _UNSELECTED_K,
        (f"{_RAN_AS}[passed]",),
    ),
    (
        "mut78-each-no-skips",
        _HARNESS,
        _EVERY,
        _EVERY.replace('"-rfsxXp"', '"-rfxXp"'),
        _UNSELECTED_K,
        (f"{_RAN_AS}[skipped]",),
    ),
    (
        "mut78-each-no-xfails",
        _HARNESS,
        _EVERY,
        _EVERY.replace('"-rfsxXp"', '"-rfsXp"'),
        _UNSELECTED_K,
        (f"{_RAN_AS}[xfailed]",),
    ),
    (
        "mut78-each-no-xpasses",
        _HARNESS,
        _EVERY,
        _EVERY.replace('"-rfsxXp"', '"-rfsxp"'),
        _UNSELECTED_K,
        (f"{_RAN_AS}[xpassed]",),
    ),
    # …or skips folded into a count by file and line, which names no test.
    (
        "mut78-each-skips-folded",
        _HARNESS,
        _EVERY,
        _EVERY.replace(', "--no-fold-skipped"', ""),
        _UNSELECTED_K,
        (f"{_RAN_AS}[skipped]",),
    ),
    # What the run of each lists read as its failures alone, or never kept.
    (
        "mut78-ran-words-failed-only",
        _HARNESS,
        "        if space and word in RAN_WORDS:\n            ran.append(_node_id(rest))",
        '        if space and word == "FAILED":\n            ran.append(_node_id(rest))',
        _UNSELECTED_K,
        _RAN_AS_ANY,
    ),
    (
        "mut78-ran-not-kept",
        _HARNESS,
        "False, failed, ran_tests(lines)\n    )",
        "False, failed, failed\n    )",
        _UNSELECTED_K,
        _RAN_AS_ANY,
    ),
    # A line above the summary, a test's own output, read as a test that ran.
    (
        "mut78-ran-above-the-summary",
        _HARNESS,
        "        if not in_summary:\n"
        '            in_summary = line.startswith("=") and SHORT_SUMMARY in line\n'
        "            continue",
        "        if False:\n            continue",
        "mutation_verdict and every_test_its_summary_lists",
        (
            f"{_VERDICT_TESTS}"
            "test_the_run_of_each_reads_every_test_its_summary_lists_and_none_above_it",
        ),
    ),
    # The suite's check of each case's `-k`: the `-k` never judged…
    (
        "mut78-selection-unjudged",
        _HARNESS,
        "            elif not any(selects(names) for names in under):\n",
        "            elif False:\n",
        _SELECTION_K,
        (_SELECTION_CHECK,),
    ),
    # …judged by the test's own name alone, not its class's, file's, directory's or
    # markers'…
    (
        "mut78-selection-own-name-only",
        _HARNESS,
        "        for item in session.items:\n"
        "            self.items[item.nodeid] = sorted(KeywordMatcher.from_item(item)._names)",
        "        for item in session.items:\n            self.items[item.nodeid] = [item.name]",
        _SELECTION_K,
        (_SELECTION_CHECK,),
    ),
    # …a named entry found only by its own node id…
    (
        "mut78-selection-by-own-id",
        _HARNESS,
        " if is_named(node, (entry,))]\n            if not under:",
        " if node == entry]\n            if not under:",
        _SELECTION_K,
        (_SELECTION_CHECK,),
    ),
    # …an entry nothing collected reported as one the `-k` leaves out…
    (
        "mut78-selection-nothing-collected-unread",
        _HARNESS,
        "            if not under:\n                problems.append(",
        "            if False:\n                problems.append(",
        _SELECTION_K,
        (_SELECTION_CHECK,),
    ),
    # …a blank `-k` read as selecting nothing, as pytest never reads it…
    (
        "mut78-selection-blank-unread",
        _HARNESS,
        "    if not text:\n        return lambda names: True",
        "    if False:\n        return lambda names: True",
        _SELECTION_K,
        (_SELECTION_CHECK,),
    ),
    # …and a `-k` pytest cannot read stopping the check instead of being reported.
    (
        "mut78-selection-unreadable-unread",
        _HARNESS,
        "            selects = _selects(expr)\n        except SyntaxError:",
        "            selects = _selects(expr)\n        except ValueError:",
        _SELECTION_K,
        (_SELECTION_CHECK,),
    ),
]

# --- #87: the guards that end a cycle of exceptions in a kept record, and the harness's
# limit. Each mutant of a guard never ends, so its case expects a hang, names the row of
# `tests/test_kept_exceptions.py` that loops, and runs that row alone under a limit a
# few times the row's own run (about 4 seconds). The loop also grows a list, about 270 MB
# a second, so the limit is kept short. A group's members are fixed when it is built, so
# a cycle always passes through a cause or a context: the check at the top of
# `_KeptTraceback.exception`, which keeps a shared member from being walked twice, ends
# no cycle on its own, and its case is `log83-shared`.
_CYCLE_ROW = _KEPT + "test_a_kept_exception_is_python_s_traceback_with_the_server_s_type_lines"
_CYCLE = Limit(10, hangs=True)
CASES += [
    # Each other's cause, followed for ever.
    (
        "log87-cycle-cause",
        _HYGIENE,
        "            if exc.__cause__ is not None and id(exc.__cause__) not in self.seen:\n",
        "            if exc.__cause__ is not None:\n",
        "python_s_traceback",
        (f"{_CYCLE_ROW}[causes that loop]",),
        _CYCLE,
    ),
    # Each other's context, followed for ever.
    (
        "log87-cycle-context",
        _HYGIENE,
        "                and id(exc.__context__) not in self.seen\n",
        "",
        "python_s_traceback",
        (f"{_CYCLE_ROW}[chain that loops]",),
        _CYCLE,
    ),
    # A link followed but not marked as written: a loop that does not come back to the
    # newest link goes round for ever.
    (
        "log87-cycle-followed",
        _HYGIENE,
        "            self.seen.add(id(earlier))\n",
        "",
        "python_s_traceback",
        (f"{_CYCLE_ROW}[chain that loops further down]",),
        _CYCLE,
    ),
]

# --- #98: `uvicorn.error`'s records made from an exception's text rather than handed the
# exception (`_uvicorn_error` in app/log_hygiene.py), held by tests/test_kept_exceptions.py:
# a lifespan's failure, whose text is a traceback, and a record whose message is an
# exception object. Each line the fix adds, broken on its own.
_T_LIFE_SERVER = (_KEPT + "test_under_a_real_server_a_lifespan_failure_keeps_frames_and_types",)
_T_LIFE_HANDLED = (_KEPT + "test_a_lifespan_failure_is_written_from_the_exception_being_handled",)
_T_LIFE_OTHER = (_KEPT + "test_a_lifespan_s_other_text_is_withheld_whole",)
_T_UVICORN_WORDS = (_KEPT + "test_uvicorn_s_other_records_keep_their_words",)
_T_AS_MESSAGE = (
    _KEPT + "test_under_a_real_server_an_exception_written_as_a_message_keeps_frames_and_type",
    _KEPT + "test_an_exception_written_as_a_message_keeps_frames_and_type",
)
_T_HANDED = (_KEPT + "test_an_exception_handed_beside_one_written_as_a_message_is_the_record_s",)
_T_NOTHING_HANDED = (
    _KEPT
    + "test_an_exception_written_as_a_message_with_exc_info_and_nothing_handled_keeps_its_frames",
)
_T_HANDED_FALSE = (
    _KEPT + "test_an_exception_written_as_a_message_with_exc_info_false_keeps_its_frames",
)
_T_HANDED_BASE = (_KEPT + "test_a_handed_exception_that_is_no_exception_subclass_is_the_record_s",)
CASES += [
    # The records of `uvicorn.error` not looked at.
    (
        "life98-logger",
        _HYGIENE,
        '            if record.name == "uvicorn.error":\n                _uvicorn_error(record)\n',
        '            if record.name == "serialbox":\n                _uvicorn_error(record)\n',
        "lifespan_failure_is_written",
        _T_LIFE_HANDLED,
    ),
    # A message that is an exception object written as its own text.
    (
        "life98-as-message",
        _HYGIENE,
        "    if isinstance(record.msg, BaseException):\n",
        "    if False:\n",
        "as_a_message_keeps",
        _T_AS_MESSAGE,
    ),
    # Its sentence without the record's code location.
    (
        "life98-as-message-location",
        _HYGIENE,
        "        record.msg = EXCEPTION_AS_MESSAGE\n        record.args = (_location(record),)\n",
        "        record.msg = EXCEPTION_AS_MESSAGE\n",
        "as_a_message_keeps",
        _T_AS_MESSAGE,
    ),
    # The exception written as the message not made the record's: no frames, no type.
    (
        "life98-as-message-frames",
        _HYGIENE,
        "        if not isinstance(handed, BaseException):\n"
        "            record.exc_info = (type(exc), exc, exc.__traceback__)\n",
        "",
        "as_a_message_keeps",
        _T_AS_MESSAGE,
    ),
    # The exception the record was handed replaced by the one written as the message,
    # always, or because what was handed is read as the tuple rather than its exception.
    (
        "life98-as-message-handed",
        _HYGIENE,
        "        if not isinstance(handed, BaseException):\n",
        "        if True:\n",
        "handed_beside",
        _T_HANDED,
    ),
    (
        "life98-as-message-handed-tuple",
        _HYGIENE,
        "        handed = record.exc_info[1] if isinstance(record.exc_info, tuple) else None\n",
        "        handed = record.exc_info\n",
        "handed_beside",
        _T_HANDED,
    ),
    # `exc_info=True` with nothing handled, `(None, None, None)`, taken for an exception
    # handed: the one written as the message loses its frames and type (the briefed
    # round's P3 on PR #108).
    (
        "life98-as-message-nothing-handed",
        _HYGIENE,
        "        if not isinstance(handed, BaseException):\n",
        "        if not record.exc_info:\n",
        "nothing_handled_keeps",
        _T_NOTHING_HANDED,
    ),
    # `exc_info=False`, which logging leaves on the record, read as a tuple; and a handed
    # exception that is no `Exception` subclass (`SystemExit`) taken for nothing handed
    # (the briefed round's second pass on PR #108).
    (
        "life98-as-message-handed-false",
        _HYGIENE,
        "        handed = record.exc_info[1] if isinstance(record.exc_info, tuple) else None\n",
        "        handed = record.exc_info[1] if record.exc_info is not None else None\n",
        "exc_info_false",
        _T_HANDED_FALSE,
    ),
    (
        "life98-as-message-handed-base",
        _HYGIENE,
        "        if not isinstance(handed, BaseException):\n",
        "        if not isinstance(handed, Exception):\n",
        "no_exception_subclass",
        _T_HANDED_BASE,
    ),
    # The lifespan's failure message written as it was sent.
    (
        "life98-lifespan",
        _HYGIENE,
        "    elif _from_lifespan(record):\n",
        "    elif False:\n",
        "lifespan_failure_is_written",
        _T_LIFE_HANDLED,
    ),
    # The lifespan's record told by the name of the function that wrote it alone, or by
    # its file alone: a record from another file's `send`, or from the lifespan's
    # `startup`, loses its words.
    (
        "life98-any-file",
        _HYGIENE,
        "        record.pathname == _LIFESPAN_SEND.co_filename and record.funcName == "
        "_LIFESPAN_SEND.co_name\n",
        "        record.funcName == _LIFESPAN_SEND.co_name\n",
        "uvicorn_s_other_records",
        (f"{_T_UVICORN_WORDS[0]}[another-file]",),
    ),
    (
        "life98-any-function",
        _HYGIENE,
        "        record.pathname == _LIFESPAN_SEND.co_filename and record.funcName == "
        "_LIFESPAN_SEND.co_name\n",
        "        record.pathname == _LIFESPAN_SEND.co_filename\n",
        "uvicorn_s_other_records",
        (f"{_T_UVICORN_WORDS[0]}[another-function]",),
    ),
    # The lifespan's record looked for at another of its functions.
    (
        "life98-send",
        _HYGIENE,
        "_LIFESPAN_SEND = LifespanOn.send.__code__\n",
        "_LIFESPAN_SEND = LifespanOn.startup.__code__\n",
        "lifespan_failure_is_written",
        _T_LIFE_HANDLED,
    ),
    # Any text written while an exception is handled given that exception's frames.
    (
        "life98-its-traceback",
        _HYGIENE,
        '        if exc is not None and record.msg == "".join(traceback.format_exception(exc)):\n',
        "        if exc is not None:\n",
        "other_text_is_withheld",
        _T_LIFE_OTHER,
    ),
    # Python's text for no exception taken for a traceback when nothing is handled.
    (
        "life98-nothing-handled",
        _HYGIENE,
        '        if exc is not None and record.msg == "".join(traceback.format_exception(exc)):\n',
        '        if record.msg == "".join(traceback.format_exception(exc)):\n',
        "other_text_is_withheld",
        _T_LIFE_OTHER,
    ),
    # The lifespan's traceback kept as its text, under a real server.
    (
        "life98-sentence",
        _HYGIENE,
        "            record.msg = LIFESPAN_FAILED\n",
        "",
        "a_lifespan_failure_keeps_frames",
        _T_LIFE_SERVER,
    ),
    # The sentence written without the exception's frames and type.
    (
        "life98-frames",
        _HYGIENE,
        "            record.msg = LIFESPAN_FAILED\n"
        "            record.exc_info = (type(exc), exc, exc.__traceback__)\n",
        "            record.msg = LIFESPAN_FAILED\n",
        "lifespan_failure_is_written",
        _T_LIFE_HANDLED,
    ),
    # Other text kept, or withheld without its code location.
    (
        "life98-withheld",
        _HYGIENE,
        "        else:\n            record.msg = DIAGNOSTIC_WITHHELD\n",
        "        else:\n            record.msg = record.msg\n",
        "other_text_is_withheld",
        _T_LIFE_OTHER,
    ),
    (
        "life98-withheld-location",
        _HYGIENE,
        "            record.args = (_location(record),)\n\n\ndef _type_name",
        "\n\ndef _type_name",
        "other_text_is_withheld",
        _T_LIFE_OTHER,
    ),
]

# The harness's limit, held by tests/test_mutation_verdict.py, and a case's own limit by
# tests/test_mutation_anchors.py. Every anchor spans a line break, as #78's do. A mutant
# that takes the limit away makes the probe's test wait for ever, so those cases expect a
# hang; the probe's own test then ends once the run of these tests is stopped.
_LIMIT_TESTS = "tests/test_mutation_verdict.py::"
_STOPPED_WHOLE = (
    f"{_LIMIT_TESTS}test_a_mutant_that_never_ends_is_stopped_whole_and_is_a_kill_for_a_case"
    "_expecting_it",
)
#: The named test alone takes about 8 seconds, its own wait for the probe included.
_HARNESS_HANG = Limit(30, hangs=True)
_LIMIT_CHECK = "tests/test_mutation_anchors.py::test_a_limit_that_is_not_one_is_reported"
CASES += [
    # A run with no limit.
    (
        "mut87-no-limit",
        _HARNESS,
        "            proc.wait(timeout=limit)\n        except subprocess.TimeoutExpired:",
        "            proc.wait()\n        except subprocess.TimeoutExpired:",
        _VERDICT,
        _STOPPED_WHOLE,
        _HARNESS_HANG,
    ),
    # The unmutated run, or the mutant's, given the default limit rather than the case's.
    (
        "mut87-baseline-default-limit",
        _HARNESS,
        "    base = runner(expr, paths, limit=limit.seconds)\n    if base.code",
        "    base = runner(expr, paths, limit=DEFAULT_LIMIT.seconds)\n    if base.code",
        _VERDICT,
        (f"{_LIMIT_TESTS}test_an_unmutated_selection_that_never_ends_is_never_a_kill",),
        _HARNESS_HANG,
    ),
    (
        "mut87-mutant-default-limit",
        _HARNESS,
        "original.replace(old, new))\n        outcome = runner(expr, paths, limit=limit.seconds)",
        "original.replace(old, new))\n"
        "        outcome = runner(expr, paths, limit=DEFAULT_LIMIT.seconds)",
        _VERDICT,
        _STOPPED_WHOLE,
        _HARNESS_HANG,
    ),
    # The run not a group of its own: the stop finds no group, and the wait for the run
    # that never ends goes on. Re-anchored by #229 on the keeper, which starts the run.
    (
        "mut87-no-session",
        _HARNESS,
        'stdin=subprocess.DEVNULL, process_group=0)\\n"\n',
        'stdin=subprocess.DEVNULL)\\n"\n',
        _VERDICT,
        _STOPPED_WHOLE,
        _HARNESS_HANG,
    ),
    # Only the run's first process stopped: what it started lives on. Re-anchored by #229
    # on the keeper's stop.
    (
        "mut87-first-process-only",
        _HARNESS,
        '    "        os.killpg(run.pid, signal.SIGKILL)\\n"\n',
        '    "        run.kill()\\n"\n',
        _VERDICT,
        _STOPPED_WHOLE,
    ),
    # A stopped run read as one that ended.
    (
        "mut87-stop-unflagged",
        _HARNESS,
        "        if stopped:\n            return Outcome(proc.returncode, "
        'f"stopped at the limit of {limit:g}s", None, True)',
        "        if stopped:\n            return Outcome(proc.returncode, "
        'f"stopped at the limit of {limit:g}s", None, False)',
        _VERDICT,
        _STOPPED_WHOLE,
    ),
    # A hang read as a kill for every case, and for none.
    (
        "mut87-hang-always-a-kill",
        _HARNESS,
        "    if outcome.stopped:\n        if limit.hangs:",
        "    if outcome.stopped:\n        if True:",
        _VERDICT,
        (f"{_LIMIT_TESTS}test_a_mutant_that_never_ends_in_a_case_expecting_no_hang_is_a_finding",),
    ),
    (
        "mut87-hang-never-a-kill",
        _HARNESS,
        "    if outcome.stopped:\n        if limit.hangs:",
        "    if outcome.stopped:\n        if False:",
        _VERDICT,
        _STOPPED_WHOLE,
    ),
    # A case expecting a hang runs the whole selection, so another test's hang is its kill.
    (
        "mut87-hang-runs-the-selection",
        _HARNESS,
        "    limit = limit_of(case)\n    paths = expected if limit.hangs else TEST_FILES",
        "    limit = limit_of(case)\n    paths = TEST_FILES",
        _VERDICT,
        (f"{_LIMIT_TESTS}test_a_case_expecting_a_hang_runs_only_the_tests_it_names",),
    ),
    # The named tests stopped alone, after another test's kill, read as something else.
    (
        "mut87-rerun-hang-unread",
        _HARNESS,
        "    if rerun.stopped:\n        return Verdict(",
        "    if False:\n        return Verdict(",
        _VERDICT,
        (
            f"{_LIMIT_TESTS}"
            "test_named_tests_that_never_end_alone_after_another_test_s_kill_are_a_finding",
            f"{_LIMIT_TESTS}test_named_tests_that_never_end_in_the_run_of_each_are_a_finding",
        ),
    ),
    # A case's limit not checked: anything after the named tests, and any seconds.
    (
        "mut87-limit-shape-unchecked",
        _HARNESS,
        "    if len(rest) > 1 or not isinstance(rest[0], Limit):\n        return",
        "    if False:\n        return",
        "mutation_anchors",
        (_LIMIT_CHECK,),
    ),
    (
        "mut87-limit-seconds-unchecked",
        _HARNESS,
        "    if not (isinstance(rest[0].seconds, int | float) and rest[0].seconds > 0):\n",
        "    if False:\n",
        "mutation_anchors",
        (_LIMIT_CHECK,),
    ),
]

# What #87 left held by no test (#93). Each named test drives `run()` against the probe
# and looks at the processes as it returns, or reads a verdict's words. None of these
# mutants is expected to hang: the SIGTERM case's test waits for `run()` on a thread of
# its own and goes red, and its `-k` selects it alone, since the file's other tests that
# stop a run would wait for ever on its mutant.
CASES += [
    # The group killed only after a stopped run: a child a passing test left behind lives
    # on. Re-anchored by #229 on the keeper's stop once the run has ended.
    (
        "mut87-kill-only-when-stopped",
        _HARNESS,
        '    "code = run.wait()\\n"\n    "stop()\\n"\n',
        '    "code = run.wait()\\n"\n',
        _VERDICT,
        (f"{_LIMIT_TESTS}test_a_child_a_passing_test_leaves_behind_is_gone_when_the_run_returns",),
    ),
    # The named tests, run alone after another test's kill, given the default limit.
    (
        "mut87-rerun-default-limit",
        _HARNESS,
        "            rerun = runner(expr, expected, limit=limit.seconds)\n    finally:",
        "            rerun = runner(expr, expected, limit=DEFAULT_LIMIT.seconds)\n    finally:",
        _VERDICT,
        (f"{_LIMIT_TESTS}test_the_named_tests_run_alone_with_the_case_s_limit",),
    ),
    # A stopped run not waited for after the kill.
    (
        "mut87-no-wait-after-the-kill",
        _HARNESS,
        "            proc.stdin.close()\n            proc.wait()\n        if stopped:",
        "            proc.stdin.close()\n        if stopped:",
        _VERDICT,
        (f"{_LIMIT_TESTS}test_a_stopped_run_has_been_waited_for_when_run_returns",),
    ),
    # SIGTERM, which a test that hangs can ignore.
    (
        "mut87-sigterm",
        _HARNESS,
        '    "        os.killpg(run.pid, signal.SIGKILL)\\n"\n',
        '    "        os.killpg(run.pid, signal.SIGTERM)\\n"\n',
        "ignores_sigterm",
        (f"{_LIMIT_TESTS}test_a_hung_test_that_ignores_sigterm_is_stopped_all_the_same",),
    ),
    # A stopped unmutated run read through the generic branch, as one that did not pass.
    (
        "mut87-stopped-baseline-unread",
        _HARNESS,
        "    if base.stopped:\n        # Never a kill",
        "    if False:\n        # Never a kill",
        _VERDICT,
        (f"{_LIMIT_TESTS}test_an_unmutated_selection_that_never_ends_is_never_a_kill",),
    ),
]

# --- #229: the harness ended by a signal, or by SIGKILL, while a mutant is applied. Held
# by the drives in tests/test_mutation_verdict.py, each a real harness, the module's own
# entry point, over a probe case whose mutant's run stalls, ended by SIGTERM, SIGINT,
# SIGHUP and SIGKILL; by the run's report of its group and session; by the guard driven
# alone and under `judge`; and by the handlers' own test. Each anchor spans a line break,
# as #78's do.
_STOP229 = (
    f"{_VERDICT_TESTS}test_a_harness_however_it_is_stopped_restores_its_mutant_and_stops_its_run"
)
_K229 = "however_it_is_stopped"
_UNWOUND229 = (f"{_STOP229}[SIGTERM]", f"{_STOP229}[SIGINT]", f"{_STOP229}[SIGHUP]")
_GUARD229 = (
    f"{_VERDICT_TESTS}test_a_guard_holds_until_it_is_released_and_then_writes_the_backup_back"
)
_JUDGE229 = (
    f"{_VERDICT_TESTS}test_judge_holds_a_guard_from_before_its_mutant_until_after_its_restore"
)
_HANDLERS229 = (
    f"{_VERDICT_TESTS}"
    "test_the_harness_s_handlers_hold_while_it_runs_and_leave_an_ignored_signal_ignored"
)
_STOPPING229 = "STOPPING = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)\n"
CASES += [
    # #229's defect, on each side: the entry point that never handles a signal…
    (
        "term229-entry-unwrapped",
        _HARNESS,
        'if __name__ == "__main__":\n    sys.exit(stoppable(main))',
        'if __name__ == "__main__":\n    sys.exit(main())',
        _K229,
        _UNWOUND229,
    ),
    (
        "term229-unhandled",
        _HARNESS,
        "        with stopping_on_signals():\n            return entry()",
        "        with contextlib.nullcontext():\n            return entry()",
        _K229,
        _UNWOUND229,
    ),
    # …each signal it stops by left to its default…
    (
        "term229-sigint-unhandled",
        _HARNESS,
        _STOPPING229,
        "STOPPING = (signal.SIGTERM, signal.SIGHUP)\n",
        f"{_K229} or handlers_hold",
        (f"{_STOP229}[SIGINT]", _HANDLERS229),
    ),
    (
        "term229-sigterm-unhandled",
        _HARNESS,
        _STOPPING229,
        "STOPPING = (signal.SIGINT, signal.SIGHUP)\n",
        f"{_K229} or handlers_hold",
        (f"{_STOP229}[SIGTERM]", _HANDLERS229),
    ),
    (
        "term229-sighup-unhandled",
        _HARNESS,
        _STOPPING229,
        "STOPPING = (signal.SIGINT, signal.SIGTERM)\n",
        _K229,
        (f"{_STOP229}[SIGHUP]",),
    ),
    # …a signal the harness was started ignoring handled, and the handlers left behind…
    (
        "term229-ignored-overridden",
        _HARNESS,
        "        if handler is not signal.SIG_IGN:\n            signal.signal(each, _stop)",
        "        if True:\n            signal.signal(each, _stop)",
        "handlers_hold",
        (_HANDLERS229,),
    ),
    (
        "term229-handlers-left",
        _HARNESS,
        "    finally:\n        for each, handler in before.items():\n"
        "            signal.signal(each, handler)\n",
        "    finally:\n        pass\n",
        "handlers_hold",
        (_HANDLERS229,),
    ),
    # …the harness's end not the signal's, and SIGINT's default left as Python's handler,
    # which raises again as the harness ends.
    (
        "term229-no-redelivery",
        _HARNESS,
        "        os.kill(os.getpid(), stop.signum)\n        return 128 + stop.signum",
        "        return 128 + stop.signum",
        _K229,
        _UNWOUND229,
    ),
    (
        "term229-default-kept",
        _HARNESS,
        "        signal.signal(stop.signum, signal.SIG_DFL)\n        os.kill(",
        "        os.kill(",
        _K229,
        (f"{_STOP229}[SIGINT]",),
    ),
    # The guard: restoring nothing, ending before the harness does, in the harness's
    # session, keeping the backup, not waited for, and never released by `judge`.
    (
        "term229-guard-restores-nothing",
        _HARNESS,
        '    "    file.write(original)\\n"\n',
        '    "    pass\\n"\n',
        f"{_K229} or guard_holds",
        (f"{_STOP229}[SIGKILL]", _GUARD229),
    ),
    (
        "term229-guard-ends-at-once",
        _HARNESS,
        '    "while os.read(0, 512):\\n"\n    "    pass\\n"\n    "with open(backup',
        '    "with open(backup',
        f"{_K229} or guard_holds",
        (f"{_STOP229}[SIGKILL]", _GUARD229),
    ),
    (
        "term229-guard-in-harness-session",
        _HARNESS,
        "        start_new_session=True,\n    )\n\n\ndef release",
        "    )\n\n\ndef release",
        "guard_holds",
        (_GUARD229,),
    ),
    (
        "term229-backup-kept",
        _HARNESS,
        '    "os.remove(backup)\\n"\n',
        "",
        "guard_holds or holds_a_guard",
        (_GUARD229, _JUDGE229),
    ),
    (
        "term229-guard-unawaited",
        _HARNESS,
        "    guard.stdin.close()\n    guard.wait()\n",
        "    guard.stdin.close()\n",
        "guard_holds or holds_a_guard",
        (_GUARD229, _JUDGE229),
    ),
    (
        "term229-judge-unreleased",
        _HARNESS,
        "        finally:\n            release(guard)\n",
        "        finally:\n            pass\n",
        "holds_a_guard",
        (_JUDGE229,),
    ),
    # The run's keeper: no lifeline, so neither a harness that goes nor its own stop ends
    # the run; in the harness's session; its status not the run's when a signal ended the
    # run, or never the run's.
    (
        "term229-no-lifeline",
        _HARNESS,
        '    "threading.Thread(target=lifeline, daemon=True).start()\\n"\n',
        "",
        _K229,
        (f"{_STOP229}[SIGTERM]", f"{_STOP229}[SIGKILL]"),
    ),
    (
        "term229-keeper-in-harness-session",
        _HARNESS,
        "            text=True,\n            start_new_session=True,\n",
        "            text=True,\n",
        "session_its_keeper",
        (f"{_VERDICT_TESTS}test_a_run_is_a_group_of_its_own_in_a_session_its_keeper_leads",),
    ),
    (
        "term229-keeper-status-unmirrored",
        _HARNESS,
        '    "    os.kill(os.getpid(), -code)\\n"\n',
        "",
        "waited_for_when_run_returns",
        (f"{_LIMIT_TESTS}test_a_stopped_run_has_been_waited_for_when_run_returns",),
    ),
    (
        "term229-keeper-exit-zero",
        _HARNESS,
        '    "sys.exit(code if code >= 0 else 128 - code)\\n"\n',
        '    "sys.exit(0)\\n"\n',
        "goes_red_first",
        (f"{_VERDICT_TESTS}test_a_named_test_that_goes_red_first_reads_red_and_is_not_run_again",),
    ),
]

# --- #70:a membership's write has its audit-log row. Each of the three claims that
# create one (the setup form, the recovery command, the first provider sign-in) broken
# on its own: the membership's row left out of the claim's record, recorded as an
# operation of its own, and (the form's) under another actor. Then the writer giving
# each row its own operation or recording the first write only, and the membership's
# row: the principal's image, or the principal's id, named for the membership's. Then
# the summary the user's sentence (#97's briefed round), and the writer committing
# the claim's rows before the claim does. Held by tests/test_membership_audit.py.
_AUDIT70 = ROOT / "app/services/audit_log.py"
_MEMBERS = "tests/test_membership_audit.py"
_MEMBERS_K = "membership_audit"
_T70_FORM = (f"{_MEMBERS}::test_the_setup_form_records_the_membership_it_creates",)
_T70_RECOVERY = (f"{_MEMBERS}::test_recovery_records_the_membership_it_creates_as_the_host",)
_T70_PROVIDER = (f"{_MEMBERS}::test_the_first_provider_sign_in_records_the_membership_it_creates",)
_CLAIMED70 = "        claimed = (chosen, created.membership, created.person)\n"
_T70_ROLLBACK = tuple(
    f"{_MEMBERS}::test_a_{path}_claim_that_fails_after_its_rows_keeps_none"
    for path in ("setup", "recovery", "provider")
)
CASES += [
    # --- the setup form
    (
        "mem70-form-membership-not-recorded",
        _AUTH58,
        _FORM_RECORD,
        "    await audit_log.record(session, claim_actor, chosen, created.person)\n",
        _MEMBERS_K,
        _T70_FORM,
    ),
    (
        "mem70-form-membership-own-operation",
        _AUTH58,
        _FORM_RECORD,
        "    await audit_log.record(session, claim_actor, chosen, created.person)\n"
        "    await audit_log.record(session, claim_actor, created.membership)\n",
        _MEMBERS_K,
        _T70_FORM,
    ),
    (
        "mem70-form-membership-is-the-hosts",
        _AUTH58,
        _FORM_RECORD,
        "    await audit_log.record(session, claim_actor, chosen, created.person)\n"
        "    await audit_log.record(session, audit_log.HOST, created.membership)\n",
        _MEMBERS_K,
        _T70_FORM,
    ),
    # --- the recovery command
    (
        "mem70-recovery-membership-not-recorded",
        _AUTH58,
        _CLAIMED70,
        "        claimed = (chosen, created.person)\n",
        _MEMBERS_K,
        _T70_RECOVERY,
    ),
    (
        "mem70-recovery-membership-own-operation",
        _AUTH58,
        _RECOVERY_RECORD,
        "        for write in claimed:\n"
        "            await audit_log.record(session, audit_log.HOST, write)\n",
        _MEMBERS_K,
        _T70_RECOVERY,
    ),
    # --- the first provider sign-in
    (
        "mem70-provider-membership-not-recorded",
        _OIDC58,
        _CLAIMED70,
        "        claimed = (chosen, created.person)\n",
        _MEMBERS_K,
        _T70_PROVIDER,
    ),
    (
        "mem70-provider-membership-own-operation",
        _OIDC58,
        _PROVIDER_RECORD,
        "        for write in claimed:\n"
        "            await audit_log.record(session, claim_actor, write)\n",
        _MEMBERS_K,
        _T70_PROVIDER,
    ),
    # --- the writer
    (
        "mem70-writer-an-operation-per-row",
        _AUDIT70,
        "            operation_id=operation_id,\n",
        "            operation_id=uuid.uuid4(),\n",
        _MEMBERS_K,
        _T70_FORM,
    ),
    (
        "mem70-writer-records-the-first-write-only",
        _AUDIT70,
        "        for write in writes\n",
        "        for write in writes[:1]\n",
        _MEMBERS_K,
        _T70_FORM,
    ),
    # --- the membership's image
    (
        "mem70-image-is-the-principals",
        _TENANCY58,
        "            after=audit_log.image(membership),\n",
        "            after=audit_log.image(principal),\n",
        _MEMBERS_K,
        _T70_FORM,
    ),
    (
        "mem70-image-names-the-principal",
        _TENANCY58,
        "            entity_id=membership.id,\n",
        "            entity_id=principal.id,\n",
        _MEMBERS_K,
        _T70_FORM,
    ),
    # --- the summary, and the claim's one transaction
    (
        "mem70-summary-is-the-users",
        _TENANCY58,
        '    Role.ADMINISTRATOR: "Administrator membership created",\n',
        '    Role.ADMINISTRATOR: "User membership created",\n',
        _MEMBERS_K,
        _T70_FORM,
    ),
    (
        "mem70-writer-commits",
        _AUDIT70,
        "    session.add_all(rows)\n    await session.flush()\n",
        "    session.add_all(rows)\n    await session.commit()\n",
        _MEMBERS_K,
        _T70_ROLLBACK,
    ),
]

# --- #26: claiming creates the administrator's person. Each of the three claims (the
# setup form, the recovery command, the first provider sign-in) broken on its own: the
# person's audit row left out of the claim's record, recorded as an operation of its
# own, and (the form's) under another actor. Then the one path that writes a membership,
# `tenancy.create_principal`: no person, a person linked to no membership, the person's
# image or id the membership's, its summary, its name, and the person committed before
# the claim is. Then invariant S12 where it is checked: not checked, an archived person
# counted as current, and every tenant's memberships counted as the one being given one.
# Held by tests/test_claim_person.py.
_PEOPLE = "tests/test_claim_person.py"
_PERSON_K = "claim_person"
_T26_FORM = (f"{_PEOPLE}::test_the_setup_form_creates_the_administrators_person",)
_T26_RECOVERY = (f"{_PEOPLE}::test_recovery_creates_the_administrators_person_as_the_host",)
_T26_PROVIDER = (f"{_PEOPLE}::test_the_first_provider_sign_in_creates_the_administrators_person",)
_T26_CLAIMS = _T26_FORM + _T26_RECOVERY + _T26_PROVIDER
_T26_ROLLBACK = tuple(
    f"{_PEOPLE}::test_a_{path}_claim_that_fails_after_its_rows_keeps_no_person"
    for path in ("setup", "recovery", "provider")
)
_T26_S12 = (f"{_PEOPLE}::test_a_tenant_with_a_membership_and_no_current_person_is_given_no_other",)
_PERSON_FLUSHED = (
    "    session.add(person)\n"
    "    # The flush reads back what the database fills in (`id`, the timestamps), so each\n"
    "    # image is the row as stored.\n"
    "    await session.flush()\n"
)
_S12_CHECK = (
    "    if await memberships_without_a_person(session, tenant.id):\n"
    "        raise InvariantBroken(_S12)\n"
)
CASES += [
    # --- the setup form
    (
        "person26-form-person-not-recorded",
        _AUTH58,
        _FORM_RECORD,
        "    await audit_log.record(session, claim_actor, chosen, created.membership)\n",
        _PERSON_K,
        _T26_FORM,
    ),
    (
        "person26-form-person-own-operation",
        _AUTH58,
        _FORM_RECORD,
        "    await audit_log.record(session, claim_actor, chosen, created.membership)\n"
        "    await audit_log.record(session, claim_actor, created.person)\n",
        _PERSON_K,
        _T26_FORM,
    ),
    (
        "person26-form-person-is-the-hosts",
        _AUTH58,
        _FORM_RECORD,
        "    await audit_log.record(session, claim_actor, chosen, created.membership)\n"
        "    await audit_log.record(session, audit_log.HOST, created.person)\n",
        _PERSON_K,
        _T26_FORM,
    ),
    # --- the recovery command
    (
        "person26-recovery-person-not-recorded",
        _AUTH58,
        _CLAIMED70,
        "        claimed = (chosen, created.membership)\n",
        _PERSON_K,
        _T26_RECOVERY,
    ),
    (
        "person26-recovery-person-own-operation",
        _AUTH58,
        _RECOVERY_RECORD,
        "        await audit_log.record(session, audit_log.HOST, *claimed[:2])\n"
        "        await audit_log.record(session, audit_log.HOST, *claimed[2:])\n",
        _PERSON_K,
        _T26_RECOVERY,
    ),
    # --- the first provider sign-in
    (
        "person26-provider-person-not-recorded",
        _OIDC58,
        _CLAIMED70,
        "        claimed = (chosen, created.membership)\n",
        _PERSON_K,
        _T26_PROVIDER,
    ),
    (
        "person26-provider-person-own-operation",
        _OIDC58,
        _PROVIDER_RECORD,
        "        await audit_log.record(session, claim_actor, *claimed[:2])\n"
        "        await audit_log.record(session, claim_actor, *claimed[2:])\n",
        _PERSON_K,
        _T26_PROVIDER,
    ),
    # --- the one path that writes a membership
    (
        # No person, and no S12 check either: what the claims did before #26.
        "person26-no-person",
        _TENANCY58,
        _PERSON_FLUSHED + _S12_CHECK,
        "    await session.flush()\n",
        _PERSON_K,
        _T26_CLAIMS,
    ),
    (
        "person26-person-of-no-membership",
        _TENANCY58,
        "        membership_id=membership.id,\n",
        "        membership_id=None,\n",
        _PERSON_K,
        _T26_CLAIMS,
    ),
    (
        "person26-image-is-the-memberships",
        _TENANCY58,
        "            after=audit_log.image(person),\n",
        "            after=audit_log.image(membership),\n",
        _PERSON_K,
        _T26_FORM,
    ),
    (
        "person26-image-names-the-membership",
        _TENANCY58,
        "            entity_id=person.id,\n",
        "            entity_id=membership.id,\n",
        _PERSON_K,
        _T26_FORM,
    ),
    (
        "person26-summary-quotes-the-name",
        _TENANCY58,
        "            summary=_PERSON_CREATED,\n",
        "            summary=person.name,\n",
        _PERSON_K,
        _T26_FORM,
    ),
    (
        "person26-name-is-the-sign-in-name-only",
        _TENANCY58,
        "    return display_name or login_name or UNNAMED_PERSON[role]\n",
        "    return login_name or UNNAMED_PERSON[role]\n",
        _PERSON_K,
        _T26_PROVIDER,
    ),
    (
        "person26-name-is-the-fixed-word",
        _TENANCY58,
        "    return display_name or login_name or UNNAMED_PERSON[role]\n",
        "    return UNNAMED_PERSON[role]\n",
        _PERSON_K,
        _T26_CLAIMS,
    ),
    (
        "person26-person-committed-before-the-claim",
        _TENANCY58,
        _PERSON_FLUSHED,
        "    session.add(person)\n    await session.commit()\n",
        _PERSON_K,
        _T26_ROLLBACK,
    ),
    # --- invariant S12
    ("person26-s12-not-checked", _TENANCY58, _S12_CHECK, "", _PERSON_K, _T26_S12),
    (
        "person26-s12-counts-an-archived-person",
        _TENANCY58,
        "        Person.archived_at.is_(None),\n",
        "",
        _PERSON_K,
        _T26_S12,
    ),
    (
        "person26-s12-counts-every-tenant",
        _TENANCY58,
        "Membership.tenant_id == tenant_id, ~linked",
        "~linked",
        _PERSON_K,
        _T26_S12,
    ),
]

# --- #75: the setup token's log line names the address the stack is published on. ---
# Held by tests/test_setup_url.py (the URL from settings, WEB_PORT's values, the two
# defaults), the lifespan's own line in tests/test_auth_local.py, and Compose handing
# the api what `web` publishes in tests/test_release_artifacts.py. One mutant for each
# place the fix lives: the property's three branches and its normalising, the port's
# validator, the default, the caller, and the two Compose lines.
_CONFIG = ROOT / "app/config.py"
_COMPOSE = ROOT.parent / "docker-compose.yml"
_URL75 = "test_setup_url or published_on or api_sees_the_address"
_URL_TESTS = "tests/test_setup_url.py::"
_URL_LINE = (
    "tests/test_auth_local.py::test_the_setup_line_names_the_address_the_stack_is_published_on"
)
_URL_COMPOSE = "tests/test_release_artifacts.py::test_the_api_sees_the_address_web_publishes"
CASES += [
    (
        "url75-public-base-url-ignored",
        _CONFIG,
        "        if self.public_base_url:\n            return self.public_base_url\n",
        "",
        _URL75,
        (_URL_LINE, f"{_URL_TESTS}test_with_public_base_url_set_the_line_names_it"),
    ),
    (
        "url75-port-hard-coded",
        _CONFIG,
        'return f"http://{host}:{self.web_port}"',
        'return f"http://{host}:8080"',
        _URL75,
        (_URL_LINE, _URL_COMPOSE),
    ),
    (
        "url75-bind-ignored",
        _CONFIG,
        "        if is_unspecified_host(bind) or bind in LOOPBACK_HOSTS:\n",
        "        if True:\n",
        _URL75,
        (_URL_LINE, _URL_COMPOSE),
    ),
    (
        "url75-unspecified-bind-named",
        _CONFIG,
        "        if is_unspecified_host(bind) or bind in LOOPBACK_HOSTS:\n",
        "        if bind in LOOPBACK_HOSTS:\n",
        _URL75,
        (f"{_URL_TESTS}test_the_line_names_the_bind_address_localhost_cannot_reach",),
    ),
    (
        "url75-any-loopback-is-localhost",
        _CONFIG,
        "        if is_unspecified_host(bind) or bind in LOOPBACK_HOSTS:\n",
        "        if is_unspecified_host(bind) or is_loopback_host(bind):\n",
        _URL75,
        (f"{_URL_TESTS}test_the_line_names_the_bind_address_localhost_cannot_reach",),
    ),
    (
        "url75-ipv6-unbracketed",
        _CONFIG,
        '        elif ":" in bind:\n            host = f"[{bind}]"\n',
        '        elif False:\n            host = f"[{bind}]"\n',
        _URL75,
        (f"{_URL_TESTS}test_the_line_names_the_bind_address_localhost_cannot_reach",),
    ),
    (
        "url75-bind-not-normalised",
        _CONFIG,
        "        bind = normalize_host(self.web_bind)\n",
        "        bind = self.web_bind\n",
        _URL75,
        (f"{_URL_TESTS}test_the_line_names_the_bind_address_localhost_cannot_reach",),
    ),
    # Not `_URL_COMPOSE` (#106): Compose hands the api `${WEB_PORT:-8080}`, never a
    # blank or missing WEB_PORT, so that test never reaches the blank branch or the
    # default. It holds the Compose lines, which have cases of their own.
    (
        "url75-blank-port-refused",
        _CONFIG,
        "        if not text:\n            return DEFAULT_WEB_PORT\n",
        "",
        _URL75,
        (f"{_URL_TESTS}test_a_blank_web_port_is_compose_s_default",),
    ),
    # #127 moved WEB_PORT's checks into `_port_number` and the predicate every port
    # setting shares (`hostnames.is_port`): the range is the predicate's, and skipping the
    # predicate skips the digits and the range alike.
    (
        "url75-port-range-unchecked",
        ROOT / "app/hostnames.py",
        "    return 0 < int(text) <= 65535\n",
        "    return 0 < int(text)\n",
        _URL75,
        (f"{_URL_TESTS}test_a_web_port_that_is_not_a_port_is_refused_naming_it",),
    ),
    (
        "url75-port-digits-unchecked",
        _CONFIG,
        "    if not is_port(text):\n        raise ValueError(rule)\n",
        "",
        _URL75,
        (f"{_URL_TESTS}test_a_web_port_that_is_not_a_port_is_refused_naming_it",),
    ),
    # Not `_URL_COMPOSE` (#106): Compose hands the api `${WEB_PORT:-8080}`, never a
    # blank or missing WEB_PORT, so that test never reaches the default. It holds the
    # Compose lines, which have cases of their own.
    (
        "url75-default-port",
        _CONFIG,
        "DEFAULT_WEB_PORT = 8080\n",
        "DEFAULT_WEB_PORT = 8000\n",
        _URL75,
        (_URL_LINE, f"{_URL_TESTS}test_the_defaults_are_compose_s"),
    ),
    (
        "url75-caller-hard-codes-the-port",
        ROOT / "app/main.py",
        'return f"{config.published_base_url}/setup"',
        "return f\"{config.public_base_url or 'http://localhost:8080'}/setup\"",
        _URL75,
        (_URL_LINE, _URL_COMPOSE),
    ),
    (
        "url75-compose-api-port",
        _COMPOSE,
        "      WEB_PORT: ${WEB_PORT:-8080}\n    depends_on:",
        "    depends_on:",
        _URL75,
        (_URL_COMPOSE,),
    ),
    (
        "url75-compose-api-bind",
        _COMPOSE,
        "      WEB_BIND: ${WEB_BIND:-127.0.0.1}\n      WEB_PORT: ${WEB_PORT:-8080}\n",
        "      WEB_PORT: ${WEB_PORT:-8080}\n",
        _URL75,
        (_URL_COMPOSE,),
    ),
]

# --- #61: what a startup refusal points at, and that it quotes nothing. ---
# Held by tests/test_settings_errors.py. Each refusal that named `.env.example` given it
# back; each refusal made to quote what it refused; each native parser message let
# through in place of the server's sentence; each check that let a credential through
# (`parsed.username`, "" for a password alone) put back; each list refusal losing its
# entry's position; the issuer's two halves (an `@` in its path kept, a malformed
# authority refused) broken in turn; DATABASE_URL left to the engine; and the list of
# refusals the file check drives losing a row. Left out: AUDIT_RETENTION_DAYS (an
# integer, whose floor's refusal has no text of the operator's to quote; its bound, whose
# native refusal quotes the number, is #154's below), the missing-settings
# refusal (it names settings that are blank), and `from None` on each translation (a
# pydantic `ValidationError` prints no cause of the error inside it, so a mutant there
# is equivalent).
_CONFIG61 = ROOT / "app/config.py"
_HOSTS61 = ROOT / "app/hostnames.py"
_K61 = "test_settings_errors"
_T61 = "tests/test_settings_errors.py::"
_FILES61 = f"{_T61}test_a_startup_refusal_names_only_a_file_a_bundle_operator_has"
_QUOTES61 = f"{_T61}test_a_startup_refusal_never_quotes_a_credential"
_NOTHING61 = f"{_T61}test_a_startup_refusal_quotes_nothing_of_the_value"
_REFUSED61 = f"{_T61}test_a_url_setting_with_credentials_is_refused"
_SAYS61 = f"{_T61}test_the_oidc_refusals_say_where_the_setting_goes"
_MALFORMED61 = f"{_T61}test_an_issuer_with_a_malformed_password_is_refused_by_a_rule_of_its_own"
_POSITION61 = f"{_T61}test_a_list_setting_names_the_entry_by_its_position"
_PROCESS61 = f"{_T61}test_no_process_that_reads_settings_prints_the_key"
_BOUNDARY61 = f"{_T61}test_a_number_past_the_parser_limit_is_refused_by_the_rule"
_RAISED61 = f"{_T61}test_every_refusal_is_raised_by_a_raise_of_ours"
_TRANSL61 = f"{_T61}test_a_translation_carries_nothing_of_the_native_refusal"
_ECHO_SITES61 = [
    # (label, file, the refusal's text as written, the same text quoting the value,
    #  the tests that see it)
    (
        "url-unreadable",
        _CONFIG61,
        'f"{where} is not a URL that can be read")',
        'f"{where} is not a URL that can be read: {value}")',
        (f"{_NOTHING61}[url-unreadable]",),
    ),
    (
        "postgres-host",
        _CONFIG61,
        '"port is POSTGRES_PORT"\n',
        'f"port is POSTGRES_PORT, not {value}"\n',
        (f"{_NOTHING61}[postgres-host-port]", f"{_QUOTES61}[postgres-host-encoded-dsn]"),
    ),
    (
        "public-base-url-not-a-url",
        _CONFIG61,
        '"PUBLIC_BASE_URL must be an absolute http:// or https:// URL with a host"',
        'f"PUBLIC_BASE_URL must be an absolute http:// or https:// URL, not {value}"',
        (f"{_NOTHING61}[public-base-url-not-a-url]",),
    ),
    (
        "public-base-url-bare",
        _CONFIG61,
        '"fragment or credentials"\n',
        'f"fragment or credentials, not {value}"\n',
        (f"{_NOTHING61}[public-base-url-path]",),
    ),
    (
        "public-base-url-port",
        _CONFIG61,
        '"PUBLIC_BASE_URL has an invalid port")',
        'f"PUBLIC_BASE_URL has an invalid port: {value}")',
        (f"{_NOTHING61}[public-base-url-port]", f"{_QUOTES61}[public-base-url-encoded-at]"),
    ),
    (
        "web-port",
        _CONFIG61,
        "        raise ValueError(rule)\n    return int(text)",
        '        raise ValueError(f"{rule}, not {text}")\n    return int(text)',
        (f"{_NOTHING61}[web-port]", f"{_QUOTES61}[web-port-key]"),
    ),
    (
        "auth-mode",
        _CONFIG61,
        "f\"AUTH_MODE must be one of {', '.join(AUTH_MODES)}\")",
        "f\"AUTH_MODE must be one of {', '.join(AUTH_MODES)}, not {mode}\")",
        (f"{_QUOTES61}[auth-mode-key]",),
    ),
    (
        "oidc-issuer-not-a-url",
        _CONFIG61,
        'refusal = "OIDC_ISSUER must be an absolute http:// or https:// URL"\n',
        'refusal = f"OIDC_ISSUER must be an absolute http:// or https:// URL, not {value}"\n',
        (f"{_NOTHING61}[oidc-issuer-not-a-url]",),
    ),
    (
        "oidc-issuer-credentials",
        _CONFIG61,
        '"OIDC_ISSUER carries no credentials")',
        'f"OIDC_ISSUER carries no credentials: {value}")',
        (f"{_NOTHING61}[oidc-issuer-credentials]", f"{_QUOTES61}[oidc-issuer-userinfo]"),
    ),
    (
        "oidc-issuer-port",
        _CONFIG61,
        '"OIDC_ISSUER has an invalid port")',
        'f"OIDC_ISSUER has an invalid port: {value}")',
        (f"{_NOTHING61}[oidc-issuer-port]", f"{_MALFORMED61}[slash]"),
    ),
    (
        "oidc-issuer-query",
        _CONFIG61,
        '"OIDC_ISSUER carries no query or fragment")',
        'f"OIDC_ISSUER carries no query or fragment: {value}")',
        (f"{_NOTHING61}[oidc-issuer-query]", f"{_QUOTES61}[oidc-issuer-query]"),
    ),
    (
        "oidc-issuer-plain-http",
        _CONFIG61,
        '"OIDC_ISSUER must be https unless the provider is on loopback")',
        'f"OIDC_ISSUER must be https unless the provider is on loopback: {value}")',
        (f"{_NOTHING61}[oidc-issuer-plain-http]",),
    ),
    (
        "signing-key",
        _CONFIG61,
        '"(`openssl rand -hex 32`)"\n',
        'f"(`openssl rand -hex 32`), not {value}"\n',
        (f"{_NOTHING61}[signing-key]",),
    ),
    (
        "redirect-uris",
        _CONFIG61,
        'refusal = f"{where} is not an http(s) URI pattern"\n',
        'refusal = f"{where} is not an http(s) URI pattern: {entry}"\n',
        (f"{_NOTHING61}[redirect-uris]", f"{_QUOTES61}[redirect-uris-userinfo]"),
    ),
    (
        "origins-not-an-origin",
        _CONFIG61,
        'refusal = f"{where} is not an origin — scheme://host[:port]"\n',
        'refusal = f"{where} is not an origin — scheme://host[:port], not {entry}"\n',
        (f"{_NOTHING61}[allowed-origins-not-an-origin]",),
    ),
    (
        "origins-bare",
        _CONFIG61,
        'f"{where} is not a bare origin — no path, query, fragment or credentials"',
        'f"{where} is not a bare origin — no path, query, fragment or credentials: {entry}"',
        (f"{_NOTHING61}[allowed-origins-path]", f"{_QUOTES61}[allowed-origins-userinfo]"),
    ),
    (
        "database-url",
        _CONFIG61,
        '"driver://user:password@host:port/database"\n',
        'f"driver://user:password@host:port/database, not {value}"\n',
        (f"{_NOTHING61}[database-url]", f"{_QUOTES61}[database-url-port-key]"),
    ),
    (
        "trusted-proxies",
        _CONFIG61,
        'f"TRUSTED_PROXIES entry {n} is not an IP address or a CIDR range"',
        'f"TRUSTED_PROXIES entry {n} is not an IP address or a CIDR range: {entry}"',
        (f"{_NOTHING61}[trusted-proxies]", f"{_QUOTES61}[trusted-proxies-second-entry-key]"),
    ),
    (
        "https",
        _CONFIG61,
        '"must be https (RFC 8414). Put TLS in front, or set AUTH_MODE=local in .env."',
        'f"must be https (RFC 8414), not {self.public_base_url}. Put TLS in front, or set '
        'AUTH_MODE=local in .env."',
        (
            f"{_NOTHING61}[oidc-plain-http]",
            f"{_T61}test_the_https_refusal_names_the_setting_and_quotes_nothing",
        ),
    ),
    (
        "host-names-nothing",
        _HOSTS61,
        'f"{where} names no host")',
        'f"{where} names no host: {entry}")',
        # #110 refuses the bracketed credential rows before this sentence; no entry with a
        # credential reaches it now (its host is empty and its port is digits).
        (f"{_NOTHING61}[host-names-nothing]",),
    ),
    (
        "host-unspecified",
        _HOSTS61,
        'f"{where} is an unspecified address, not a name")',
        'f"{where} is an unspecified address, not a name: {entry}")',
        (f"{_NOTHING61}[host-unspecified]",),
    ),
    (
        "host-not-a-name",
        _HOSTS61,
        'f"{where} is not a host name, an IP address or a "',
        'f"{where} is not a host name ({entry}), an IP address or a "',
        (f"{_QUOTES61}[allowed-hosts-not-a-name]",),
    ),
    (
        "host-wildcard",
        _HOSTS61,
        'f"{where} may not be a wildcard")',
        'f"{where} may not be a wildcard: {entry}")',
        (f"{_NOTHING61}[host-wildcard]", f"{_QUOTES61}[web-bind-wildcard]"),
    ),
]
CASES += [
    (
        "file61-oidc-missing-names-the-source-template",
        _CONFIG61,
        "MCP_OAUTH_SIGNING_KEY. Set what is missing in .env.",
        "MCP_OAUTH_SIGNING_KEY (see .env.example)",
        _K61,
        (f"{_FILES61}[oidc-missing]", _SAYS61),
    ),
    (
        "file61-https-names-the-source-template",
        _CONFIG61,
        'Put TLS in front, or set AUTH_MODE=local in .env."',
        'Put TLS in front, or use AUTH_MODE=local (see .env.example)."',
        _K61,
        (f"{_FILES61}[oidc-plain-http]", _SAYS61),
    ),
    # Native parser messages: each translation undone, so the library's own text, which
    # quotes what it could not read, is the refusal (the briefed round at da6b10b).
    (
        "file61-urlsplit-native",
        _CONFIG61,
        '        raise ValueError(f"{where} is not a URL that can be read") from None\n',
        "        raise\n",
        _K61,
        (
            f"{_QUOTES61}[oidc-issuer-bracketed-key]",
            f"{_QUOTES61}[public-base-url-bracketed-key]",
            f"{_PROCESS61}[oidc-issuer-bracketed-key-migrate]",
            f"{_PROCESS61}[oidc-issuer-bracketed-key-recovery]",
        ),
    ),
    (
        "file61-public-base-url-port-native",
        _CONFIG61,
        "        if not _port_is_valid(parsed):\n"
        '            raise ValueError("PUBLIC_BASE_URL has an invalid port")\n',
        "        _ = parsed.port\n",
        _K61,
        (
            f"{_QUOTES61}[public-base-url-encoded-at]",
            f"{_PROCESS61}[public-base-url-encoded-at-migrate]",
        ),
    ),
    (
        "file61-oidc-issuer-port-native",
        _CONFIG61,
        "        if not _port_is_valid(parsed):\n"
        '            raise ValueError("OIDC_ISSUER has an invalid port")\n',
        "        _ = parsed.port\n",
        _K61,
        (f"{_QUOTES61}[oidc_issuer-slash]", f"{_MALFORMED61}[slash]"),
    ),
    (
        "file61-ip-network-native",
        _CONFIG61,
        "            except ValueError:\n                raise ValueError(refusal) from None\n",
        "            except ValueError as native:\n"
        "                raise ValueError(str(native) or refusal) from None\n",
        _K61,
        (
            f"{_QUOTES61}[trusted-proxies-second-entry-key]",
            f"{_PROCESS61}[trusted-proxies-second-entry-key-migrate]",
        ),
    ),
    (
        "file61-ipv6-address-native",
        _CONFIG61,
        "        except ValueError:\n            raise ValueError(\n"
        '                "POSTGRES_HOST is a',
        "        except ValueError as native:\n            raise ValueError(\n"
        '                str(native) or "POSTGRES_HOST is a',
        _K61,
        (
            f"{_QUOTES61}[postgres-host-encoded-dsn]",
            f"{_PROCESS61}[postgres-host-encoded-dsn-migrate]",
        ),
    ),
    (
        "file61-database-url-left-to-the-engine",
        _CONFIG61,
        "            url = make_url(value)\n        except (ArgumentError, ValueError):\n",
        # #110 reads the driver from the parsed URL: one that parses is the engine's.
        '            url = make_url("postgresql+asyncpg://")\n'
        "        except (ArgumentError, ValueError):\n",
        _K61,
        # #127: a port `make_url` cannot read is refused by the port rule as well, so
        # the rows that show the engine reading what `make_url` refused are unreadable
        # for another reason.
        (
            f"{_QUOTES61}[database-url-unreadable-key]",
            f"{_PROCESS61}[database-url-unreadable-key-migrate]",
            f"{_PROCESS61}[database-url-unreadable-key-recovery]",
        ),
    ),
    # A password alone: `parsed.username` is "".
    (
        "file61-public-base-url-password-alone",
        _CONFIG61,
        'if parsed.path or parsed.query or parsed.fragment or "@" in parsed.netloc:',
        "if parsed.path or parsed.query or parsed.fragment or parsed.username:",
        _K61,
        # Since #110 the host grammar also refuses the `@`, quoting nothing, so only the
        # test that asks which rule spoke can see this check go.
        (f"{_REFUSED61}[PUBLIC_BASE_URL-https://:pw@app.example]",),
    ),
    (
        "file61-oidc-issuer-password-alone",
        _CONFIG61,
        '        if "@" in parsed.netloc:\n            raise ValueError("OIDC_ISSUER carries',
        '        if parsed.username:\n            raise ValueError("OIDC_ISSUER carries',
        _K61,
        # Since #128 the host grammar also refuses the `@`, quoting nothing, so only the
        # test that asks which rule spoke can see this check go.
        (f"{_REFUSED61}[OIDC_ISSUER-https://:pw@id.example.com]",),
    ),
    (
        "file61-allowed-origins-password-alone",
        _CONFIG61,
        'or parsed.fragment or "@" in parsed.netloc:\n                raise',
        "or parsed.fragment or parsed.username:\n                raise",
        _K61,
        # Since #110 the host grammar also refuses the `@`, quoting nothing, so only the
        # test that asks which rule spoke can see this check go.
        (f"{_REFUSED61}[ALLOWED_ORIGINS-https://:pw@app.example]",),
    ),
    # The issuer's two halves (the briefed round's P3 at da6b10b).
    (
        "file61-oidc-issuer-any-at",
        _CONFIG61,
        '        if "@" in parsed.netloc:\n            raise ValueError("OIDC_ISSUER carries',
        '        if "@" in value:\n            raise ValueError("OIDC_ISSUER carries',
        _K61,
        (f"{_T61}test_an_issuer_may_hold_an_at_in_its_path",),
    ),
    (
        "file61-oidc-issuer-port-unchecked",
        _CONFIG61,
        "        if not _port_is_valid(parsed):\n"
        '            raise ValueError("OIDC_ISSUER has an invalid port")\n',
        "",
        _K61,
        # Since #128 the host grammar also refuses the port, in its own sentence, naming no
        # file, so only the tests that ask which rule spoke can see this check go.
        (
            f"{_MALFORMED61}[slash]",
            f"{_MALFORMED61}[question-mark]",
            f"{_MALFORMED61}[hash]",
        ),
    ),
    # A list refusal without the entry's position.
    (
        "file61-trusted-proxies-no-position",
        _CONFIG61,
        'f"TRUSTED_PROXIES entry {n} is not',
        'f"TRUSTED_PROXIES entry is not',
        _K61,
        (
            f"{_POSITION61}[trusted-proxies]",
            f"{_PROCESS61}[trusted-proxies-second-entry-key-migrate]",
        ),
    ),
    (
        "file61-allowed-hosts-no-position",
        _CONFIG61,
        'where=f"ALLOWED_HOSTS entry {n}"',
        'where="ALLOWED_HOSTS entry"',
        _K61,
        (f"{_POSITION61}[allowed-hosts]",),
    ),
    (
        "file61-allowed-origins-no-position",
        _CONFIG61,
        'where = f"ALLOWED_ORIGINS entry {n}"',
        'where = "ALLOWED_ORIGINS entry"',
        _K61,
        (f"{_POSITION61}[allowed-origins]", f"{_POSITION61}[origin-host]"),
    ),
    (
        "file61-redirect-uris-no-position",
        _CONFIG61,
        'where = f"MCP_OAUTH_ALLOWED_REDIRECT_URIS entry {n}"',
        'where = "MCP_OAUTH_ALLOWED_REDIRECT_URIS entry"',
        _K61,
        (f"{_POSITION61}[redirect-uris]",),
    ),
    # Round 2 at 7328865: `int()` past its own limit, a file check that read a prefix,
    # and `from None` held where a traceback of the translation would print the native.
    # `file61-web-port-int-native` was retired by #127: WEB_PORT's length is judged before
    # `int()` reads the digits, so no translation of its refusal is left to undo, and
    # `port127-int-before-bound` holds the order instead.
    (
        "file61-a-pointer-past-the-named-file",
        _CONFIG61,
        "MCP_OAUTH_SIGNING_KEY. Set what is missing in .env.",
        "MCP_OAUTH_SIGNING_KEY. Set what is missing in .env.nonexistent.",
        _K61,
        (f"{_FILES61}[oidc-missing]", _SAYS61),
    ),
    (
        "file61-a-refusal-not-driven",
        ROOT / "tests/test_settings_errors.py",
        '    "trusted-proxies": {"TRUSTED_PROXIES": "proxy"},\n',
        "",
        _K61,
        (f"{_T61}test_every_startup_refusal_is_driven",),
    ),
]
CASES += [
    (f"file61-echo-{label}", path, anchor, echo, _K61, tests)
    for label, path, anchor, echo, tests in _ECHO_SITES61
]
_CHAINED61 = [
    # (label, the translation's end as written)
    ("url", 'f"{where} is not a URL that can be read") from None\n'),
    ("postgres-host", '"port is POSTGRES_PORT"\n            ) from None\n'),
    ("trusted-proxies", "raise ValueError(refusal) from None\n"),
    ("database-url", '"driver://user:password@host:port/database"\n            ) from None\n'),
]
# `file61-chained-web-port` was retired by #127 with the translation it held.
CASES += [
    (
        f"file61-chained-{label}",
        _CONFIG61,
        anchor,
        anchor.replace(" from None", ""),
        _K61,
        (f"{_TRANSL61}[{label}]",),
    )
    for label, anchor in _CHAINED61
]
# --- #103: the setup token's banner says which setup the token is for. ---
# Held by the banner tests in tests/test_sign_in_changes.py: three states in oidc mode
# (nobody has claimed, unbound after `rebind-oidc`, an administrator from a local
# claim) and local mode. One mutant for each place the case is decided or said: the
# service's two answers, the lifespan that passes it on, the banner's branch, and the
# banner's refusal of a binding with no issuer.
_SETUP_TOKEN = ROOT / "app/auth/setup_token.py"
_BIND103 = "test_sign_in_changes and banner"
_BANNER = "tests/test_sign_in_changes.py::"
_B_NOBODY = (
    f"{_BANNER}test_the_banner_of_an_instance_nobody_has_claimed_says_it_has_no_administrator"
)
_B_REBIND = (
    f"{_BANNER}test_after_rebind_oidc_the_banner_says_the_administrator_is_waiting_to_be_bound"
)
_B_LOCAL_CLAIM = (
    f"{_BANNER}test_to_oidc_after_a_local_claim_the_banner_says_the_administrator_is_waiting"
)
CASES += [
    (
        "bind103-lifespan-says-first-claim",
        ROOT / "app/main.py",
        "                    case = await oidc_service.setup_case(session)\n",
        "                    case = (\n"
        "                        setup_token.SetupCase.FIRST_CLAIM\n"
        "                        if await oidc_service.needs_binding(session)\n"
        "                        else None\n"
        "                    )\n",
        _BIND103,
        (_B_REBIND, _B_LOCAL_CLAIM),
    ),
    (
        "bind103-service-unbound-is-first-claim",
        ROOT / "app/services/oidc.py",
        "        return SetupCase.BINDING\n",
        "        return SetupCase.FIRST_CLAIM\n",
        _BIND103,
        (_B_REBIND, _B_LOCAL_CLAIM),
    ),
    (
        "bind103-service-unclaimed-is-binding",
        ROOT / "app/services/oidc.py",
        "        return SetupCase.FIRST_CLAIM\n    if await unbound_administrators(session):\n",
        "        return SetupCase.BINDING\n    if await unbound_administrators(session):\n",
        _BIND103,
        (_B_NOBODY,),
    ),
    (
        "bind103-banner-ignores-the-case",
        _SETUP_TOKEN,
        "    elif case is SetupCase.BINDING:\n",
        "    elif False:\n",
        _BIND103,
        (_B_REBIND, _B_LOCAL_CLAIM),
    ),
    (
        "bind103-banner-always-binding",
        _SETUP_TOKEN,
        "    elif case is SetupCase.BINDING:\n",
        "    elif True:\n",
        _BIND103,
        (_B_NOBODY,),
    ),
    (
        "bind103-local-binding-printed",
        _SETUP_TOKEN,
        '        raise ValueError("binding is an OIDC-mode setup: name the issuer")\n',
        "        pass\n",
        _BIND103,
        (f"{_BANNER}test_the_banner_refuses_to_print_a_binding_in_local_mode",),
    ),
]

# --- #111: the web image's startup script judges each TRUSTED_PROXIES entry as the API
# does, and names a refused one by its position alone. Held by the corpus in
# tests/test_ingress.py, which runs the script under `sh` and builds `Settings` over the
# same rows with literal verdicts: one mutant for each part of the grammar on each side
# (an octet, a group, an IPv4 group in an IPv6 address, the group counts, each prefix,
# the limited broadcast address, the split and the trim), the refusal quoting its entry
# or losing its position, and a refused entry rendered anyway.
_ENVSH = ROOT.parent / "frontend/nginx/15-serialbox-server-names.envsh"
_JUDGE111 = "judge_every_entry_alike"
_ROW111 = "tests/test_ingress.py::test_the_script_and_the_api_judge_every_entry_alike"
_OCTET = "            [0-9]|[1-9][0-9]|1[0-9][0-9]|"
_GROUP = "            [0-9A-Fa-f]|[0-9A-Fa-f][0-9A-Fa-f]|"
_V4_TAIL = '[ -z "$serialbox_run" ] && [ "$2" = 1 ] || return 1'
_V4_PREFIX = "[0-9]|[12][0-9]|3[0-2]) ;;"
_V6_PREFIX = "[0-9]|[1-9][0-9]|1[01][0-9]|12[0-8]) ;;"
_SHAPE = 'r"[0-9A-Fa-f.:]+(?:/(?:0|[1-9][0-9]*))?"'
_PROXY_CASES111 = [
    # (label, file, anchor, replacement, the corpus row that must go red)
    ("octet-over-255", _ENVSH, "2[0-4][0-9]|25[0-5]) ;;", "2[0-4][0-9]|25[0-9]) ;;", "octet-256"),
    (
        "octet-leading-zero",
        _ENVSH,
        _OCTET,
        "            [0-9]|[0-9][0-9]|[01][0-9][0-9]|",
        "v4-leading-zero",
    ),
    (
        "octet-empty",
        _ENVSH,
        _OCTET,
        "            ''|[0-9]|[1-9][0-9]|1[0-9][0-9]|",
        "v4-empty-octet",
    ),
    (
        "octet-count",
        _ENVSH,
        '[ "$serialbox_octets" -eq 4 ]',
        '[ "$serialbox_octets" -ge 4 ]',
        "v4-five-octets",
    ),
    (
        "group-five-digits",
        _ENVSH,
        "|[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f])\n",
        "|[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]|[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]"
        "[0-9A-Fa-f])\n",
        "v6-five-hex-digits",
    ),
    (
        "group-empty",
        _ENVSH,
        _GROUP,
        "            ''|[0-9A-Fa-f]|[0-9A-Fa-f][0-9A-Fa-f]|",
        "v6-leading-colon",
    ),
    ("v4-group-not-last", _ENVSH, _V4_TAIL, '[ "$2" = 1 ] || return 1', "v4-tail-not-last"),
    (
        "v4-group-before-gap",
        _ENVSH,
        _V4_TAIL,
        '[ -z "$serialbox_run" ] || return 1',
        "v4-tail-before-gap",
    ),
    (
        "v4-group-counts-one",
        _ENVSH,
        "serialbox_groups=$((serialbox_groups + 2))",
        "serialbox_groups=$((serialbox_groups + 1))",
        "v4-tail-six-groups",
    ),
    (
        "v4-group-unchecked",
        _ENVSH,
        '                serialbox_is_ipv4 "$serialbox_group" || return 1\n',
        "",
        "v4-tail-leading-zero",
    ),
    (
        "gap-allows-eight",
        _ENVSH,
        '[ "$serialbox_groups" -le 7 ]',
        '[ "$serialbox_groups" -le 8 ]',
        "v6-eight-groups-and-gap",
    ),
    (
        "no-gap-allows-fewer",
        _ENVSH,
        '[ "$serialbox_groups" -eq 8 ]',
        '[ "$serialbox_groups" -le 8 ]',
        "v6-seven-groups-no-gap",
    ),
    ("v4-prefix-33", _ENVSH, _V4_PREFIX, "[0-9]|[12][0-9]|3[0-3]) ;;", "v4-prefix-33"),
    (
        "v4-prefix-leading-zero",
        _ENVSH,
        _V4_PREFIX,
        "[0-9]|0[0-9]|[12][0-9]|3[0-2]) ;;",
        "v4-prefix-leading-zero",
    ),
    (
        "v4-prefix-empty",
        _ENVSH,
        _V4_PREFIX,
        "''|[0-9]|[12][0-9]|3[0-2]) ;;",
        "v4-empty-prefix",
    ),
    (
        "v4-prefix-netmask",
        _ENVSH,
        _V4_PREFIX,
        "*.*.*.*|[0-9]|[12][0-9]|3[0-2]) ;;",
        "netmask-prefix",
    ),
    ("v6-prefix-129", _ENVSH, "12[0-8]) ;;", "12[0-9]) ;;", "v6-prefix-129"),
    # A word standing in for an absent prefix again, which an entry can spell after its
    # own slash (the Codex connector's P1 at `43ba17c`).
    ("v4-prefix-accepts-none", _ENVSH, _V4_PREFIX, "none|" + _V4_PREFIX, "v4-prefix-word"),
    ("v6-prefix-accepts-none", _ENVSH, _V6_PREFIX, "none|" + _V6_PREFIX, "v6-prefix-word"),
    (
        "prefix-families-swapped",
        _ENVSH,
        '[ "$serialbox_family" -eq 6 ]',
        '[ "$serialbox_family" -eq 4 ]',
        "v4-prefix-33",
    ),
    (
        "no-slash-judged-as-a-prefix",
        _ENVSH,
        "        *) return 0 ;;\n",
        '        *) serialbox_prefix="" ;;\n',
        "v4",
    ),
    (
        "v6-prefix-leading-zero",
        _ENVSH,
        _V6_PREFIX,
        "[0-9]|0[0-9]|[1-9][0-9]|1[01][0-9]|12[0-8]) ;;",
        "v6-prefix-leading-zero",
    ),
    ("broadcast", _ENVSH, "        *255.255.255.255) return 1 ;;\n", "", "broadcast-prefix"),
    (
        "prefix-after-the-last-slash",
        _ENVSH,
        '*/*) serialbox_prefix="${1#*/}" ;;',
        '*/*) serialbox_prefix="${1##*/}" ;;',
        "v4-two-prefixes",
    ),
    (
        "whitespace-a-space-alone",
        _ENVSH,
        "serialbox_space=$(printf ' \\t\\n\\r\\v\\f.')",
        "serialbox_space=$(printf ' .')",
        "ascii-space-around",
    ),
    (
        "leading-whitespace-kept",
        _ENVSH,
        '        entry="${entry#"${entry%%[!$serialbox_space]*}"}"\n',
        "",
        "ascii-space-around",
    ),
    (
        "trailing-whitespace-kept",
        _ENVSH,
        '        entry="${entry%"${entry##*[!$serialbox_space]}"}"\n',
        "",
        "ascii-space-around",
    ),
    (
        "split-at-a-space",
        _ENVSH,
        '    serialbox_rest="${TRUSTED_PROXIES},"\n',
        "    serialbox_rest=\"$(printf '%s' \"${TRUSTED_PROXIES}\" | tr ' ' ','),\"\n",
        "space-inside",
    ),
    (
        "empty-counted",
        _ENVSH,
        '        [ -n "$entry" ] || continue\n'
        "        serialbox_position=$((serialbox_position + 1))\n",
        "        serialbox_position=$((serialbox_position + 1))\n"
        '        [ -n "$entry" ] || continue\n',
        "empty-not-counted",
    ),
    ("empty-judged", _ENVSH, '        [ -n "$entry" ] || continue\n', "", "empty-between-commas"),
    (
        "script-skips-the-check",
        _ENVSH,
        '        if ! serialbox_is_trusted_proxy "$entry"; then\n',
        "        if false; then\n",
        "credential-second",
    ),
    (
        "api-shape-unchecked",
        _CONFIG61,
        "            if not _TRUSTED_PROXY_SHAPE.fullmatch(entry):\n",
        "            if False:\n",
        "netmask-prefix",
    ),
    (
        "api-prefix-leading-zero",
        _CONFIG61,
        _SHAPE,
        'r"[0-9A-Fa-f.:]+(?:/[0-9]+)?"',
        "v4-prefix-leading-zero",
    ),
    ("api-zone", _CONFIG61, _SHAPE, 'r"[^/]+(?:/(?:0|[1-9][0-9]*))?"', "v6-zone"),
    (
        "api-broadcast-unchecked",
        _CONFIG61,
        '            if entry.partition("/")[0].endswith(_LIMITED_BROADCAST):\n',
        "            if False:\n",
        "broadcast",
    ),
    (
        "api-broadcast-on-the-whole-entry",
        _CONFIG61,
        '            if entry.partition("/")[0].endswith(_LIMITED_BROADCAST):\n',
        "            if entry.endswith(_LIMITED_BROADCAST):\n",
        "broadcast-prefix",
    ),
    (
        "api-any-whitespace-trimmed",
        _CONFIG61,
        'entry.strip(_ASCII_SPACE) for entry in value.split(",")',
        'entry.strip() for entry in value.split(",")',
        "no-break-space",
    ),
    (
        "api-empty-judged",
        _CONFIG61,
        "    return [entry for entry in trimmed if entry]\n",
        # An empty entry between commas is judged; an empty setting is still nothing,
        # or every `Settings()` fails and pytest cannot load its conftest.
        '    return [entry for entry in trimmed if entry or "," in value]\n',
        "empty-between-commas",
    ),
]
CASES += [
    (f"proxy111-{label}", path, anchor, mutant, _JUDGE111, (f"{_ROW111}[{row}]",))
    for label, path, anchor, mutant, row in _PROXY_CASES111
]
_REFUSED111 = (
    "tests/test_ingress.py::test_a_refused_entry_is_named_by_its_position_and_never_quoted"
)
CASES += [
    (
        "proxy111-refusal-quotes-the-entry",
        _ENVSH,
        'is not an IP address or a CIDR range" >&2',
        'is not an IP address or a CIDR range: $entry" >&2',
        "refused_entry_is_named_by_its_position",
        (_REFUSED111,),
    ),
    (
        "proxy111-refusal-without-position",
        _ENVSH,
        "TRUSTED_PROXIES entry $serialbox_position is not",
        "TRUSTED_PROXIES entry is not",
        "refused_entry_is_named_by_its_position",
        (_REFUSED111,),
    ),
    (
        "proxy111-refused-entry-rendered",
        _ENVSH,
        "            return 1\n        fi\n        SERIALBOX_TRUSTED_PROXY_DIRECTIVES=",
        "        fi\n        SERIALBOX_TRUSTED_PROXY_DIRECTIVES=",
        "hex_only_key_never_reaches",
        ("tests/test_ingress.py::test_a_hex_only_key_never_reaches_a_rendered_directive",),
    ),
]

# --- #117: nginx and the API read an IPv4-mapped peer or hop alike. Held by the rows in
# tests/test_ingress.py whose expected clients are nginx's, measured in the built web
# image: each place the mapped reading is applied (the trust test the peer and every hop
# go through, and the `internal` peer), each place the client is spelled as nginx spells
# it (a hop and the bundled header, the untrusted raw peer, the trusted raw peer with no
# hop to read), and each layer's refusal of a network inside `::ffff:0:0/96`: the API's,
# and each part of the script's (its place before the grammar's refusal, the grammar
# first, the prefix, an entry with none, the `::` written out, the zero groups, `ffff`
# in either case, the sentence's position and words, and nothing rendered after it).
_INGRESS117 = ROOT / "app/ingress.py"
_T117 = "tests/test_ingress.py::"
_RESOLVES117 = _T117 + "test_a_hop_resolves_to_the_client_nginx_resolves_it_to"
_SPELLINGS117 = _T117 + "test_a_mapped_hop_resolves_alike_in_every_spelling"
_SPELLED117 = _T117 + "test_the_client_is_spelled_as_nginx_spells_it"
_BUNDLED117 = _T117 + "test_the_bundled_header_keeps_nginxs_spelling"
_JUDGED117 = _T117 + "test_the_script_and_the_api_refuse_a_mapped_network_alike"
_K117_RESOLVE = (
    "nginx_resolves_it_to or resolves_alike_in_every_spelling or spelled_as_nginx "
    "or keeps_nginxs_spelling or audit_and_rate_limit_address"
)
_K117_JUDGE = "refuse_a_mapped_network_alike or agree_on_generated_mapped"
_MAPPED_SCRIPT117 = '        if serialbox_is_mapped_network "$entry"; then\n'
CASES += [
    # The trust test reads a mapped address as IPv6 again, as `main` did: the issue's rows
    # disagree with nginx, as a raw peer and as a hop.
    (
        "map117-trust-reads-mapped-as-ipv6",
        _INGRESS117,
        "        tested = tested_address(ip)\n",
        "        tested = ip\n",
        _K117_RESOLVE,
        (
            f"{_RESOLVES117}[raw-peer-ipv4-network]",
            f"{_RESOLVES117}[chain-of-two-ipv6-everything]",
            f"{_RESOLVES117}[chain-of-three-ipv4-everything]",
            f"{_SPELLINGS117}[chain-of-two-ipv4-network-hex-every-digit]",
        ),
    ),
    # The `internal` peer left to the interpreter's reading of a mapped address.
    (
        "map117-internal-left-to-the-interpreter",
        _INGRESS117,
        "        return tested_address(ip_address(client[0])).is_loopback\n",
        "        return ip_address(client[0]).is_loopback\n",
        "mapped_loopback_peer_is_internal",
        (_T117 + "test_a_mapped_loopback_peer_is_internal_whatever_the_interpreter_reads",),
    ),
    # A mapped address read as an IPv4-compatible one too: the controls move.
    (
        "map117-compatible-read-as-ipv4",
        _INGRESS117,
        "    if isinstance(ip, IPv6Address) and ip.ipv4_mapped is not None:\n"
        "        return ip.ipv4_mapped\n",
        "    if isinstance(ip, IPv6Address) and ip.ipv4_mapped is not None:\n"
        "        return ip.ipv4_mapped\n"
        "    if isinstance(ip, IPv6Address) and int(ip) >> 32 == 0 and int(ip) > 1:\n"
        "        return IPv4Address(int(ip))\n",
        _K117_RESOLVE,
        (
            f"{_RESOLVES117}[raw-peer-compatible-under-ipv4]",
            f"{_RESOLVES117}[chain-of-two-compatible-under-ipv6]",
        ),
    ),
    # A hop spelled as Python spells it. The bundled header's and the raw peer's spelling
    # is `map150-bundled-spelled-by-python`, since #150 parts a hop from them.
    (
        "map117-hop-spelled-by-python",
        _INGRESS117,
        "            resolved = spell_address(ip)\n",
        "            resolved = str(ip)\n",
        _K117_RESOLVE,
        (f"{_RESOLVES117}[chain-of-three-compatible-under-ipv4]", f"{_SPELLED117}[spelling-03]"),
    ),
    # Each rule of nginx's dotted tail, and its first-longest run of zeros.
    (
        "map117-spelling-no-compatible-tail",
        _INGRESS117,
        "            or longest == 6\n",
        "            or False\n",
        _K117_RESOLVE,
        (f"{_RESOLVES117}[chain-of-two-compatible-under-ipv4]", f"{_SPELLED117}[spelling-11]"),
    ),
    (
        "map117-spelling-no-short-tail",
        _INGRESS117,
        "            or (longest == 7 and p[14] != 0 and p[15] != 1)\n",
        "            or False\n",
        _K117_RESOLVE,
        (f"{_SPELLED117}[spelling-04]", f"{_BUNDLED117}[spelling-03]"),
    ),
    (
        "map117-spelling-no-mapped-tail",
        _INGRESS117,
        "            (longest == 5 and p[10] == 0xFF and p[11] == 0xFF)\n",
        "            False\n",
        _K117_RESOLVE,
        (f"{_SPELLED117}[spelling-16]",),
    ),
    (
        "map117-spelling-last-longest-run",
        _INGRESS117,
        "            if longest < run:\n                zero, longest = start, run\n"
        "            run = 0\n",
        "            if longest <= run:\n                zero, longest = start, run\n"
        "            run = 0\n",
        _K117_RESOLVE,
        (f"{_SPELLED117}[spelling-18]",),
    ),
    # The raw peer kept as given: untrusted, and trusted with no hop to read.
    (
        "map117-untrusted-peer-as-given",
        _INGRESS117,
        "        if not self.is_trusted_proxy(peer):\n            return _spelled_peer(peer)\n",
        "        if not self.is_trusted_proxy(peer):\n            return peer\n",
        _K117_RESOLVE,
        (f"{_SPELLED117}[spelling-03]", f"{_SPELLINGS117}[raw-peer-ipv6-everything-hex]"),
    ),
    (
        "map117-trusted-peer-as-given",
        _INGRESS117,
        "        resolved = _spelled_peer(peer)\n",
        "        resolved = peer\n",
        _K117_RESOLVE,
        (f"{_SPELLED117}[spelling-05]",),
    ),
    # The API's refusal: gone, or widened to a network that holds mapped space.
    (
        "map117-api-accepts-mapped",
        _CONFIG61,
        "            if network.version == 6 and network.subnet_of(IPV4_MAPPED_SPACE):\n",
        "            if False:\n",
        _K117_JUDGE,
        (f"{_JUDGED117}[hex-96]", f"{_JUDGED117}[dotted-alone]"),
    ),
    (
        "map117-api-refuses-overlap",
        _CONFIG61,
        "            if network.version == 6 and network.subnet_of(IPV4_MAPPED_SPACE):\n",
        "            if network.version == 6 and network.overlaps(IPV4_MAPPED_SPACE):\n",
        _K117_JUDGE,
        (f"{_JUDGED117}[ipv6-everything]", f"{_JUDGED117}[prefix-95]"),
    ),
    (
        "map117-api-refusal-quotes-the-entry",
        _CONFIG61,
        "                raise ValueError(_MAPPED_REFUSAL.format(n=n))\n",
        '                raise ValueError(_MAPPED_REFUSAL.format(n=n) + ": " + entry)\n',
        _K117_JUDGE + " or quotes_nothing_of_the_value",
        (
            f"{_JUDGED117}[hex-96]",
            "tests/test_settings_errors.py::test_a_startup_refusal_quotes_nothing_of_the_value"
            "[trusted-proxies-mapped]",
        ),
    ),
    # The script's refusal and each part of its check.
    (
        "map117-script-skips-the-check",
        _ENVSH,
        _MAPPED_SCRIPT117,
        "        if false; then\n",
        _K117_JUDGE,
        (f"{_JUDGED117}[dotted-128]", f"{_JUDGED117}[issue-row]"),
    ),
    (
        "map117-script-grammar-not-first",
        _ENVSH,
        '    serialbox_is_trusted_proxy "$1" || return 1\n    serialbox_mapped_address=',
        "    serialbox_mapped_address=",
        _JUDGE111,
        (f"{_ROW111}[broadcast-v4-tail]",),
    ),
    (
        "map117-script-prefix-95",
        _ENVSH,
        '[ "$serialbox_mapped_prefix" -ge 96 ] || return 1',
        '[ "$serialbox_mapped_prefix" -ge 95 ] || return 1',
        _K117_JUDGE,
        (f"{_JUDGED117}[prefix-95]",),
    ),
    (
        "map117-script-prefix-97",
        _ENVSH,
        '[ "$serialbox_mapped_prefix" -ge 96 ] || return 1',
        '[ "$serialbox_mapped_prefix" -ge 97 ] || return 1',
        _K117_JUDGE,
        (f"{_JUDGED117}[hex-96]", f"{_JUDGED117}[gap-after-ffff]"),
    ),
    (
        "map117-script-no-prefix-is-zero",
        _ENVSH,
        "    serialbox_mapped_prefix=128\n",
        "    serialbox_mapped_prefix=0\n",
        _K117_JUDGE,
        (f"{_JUDGED117}[hex-alone]",),
    ),
    (
        "map117-script-gap-one-short",
        _ENVSH,
        "serialbox_mapped_zeros=$((8 - serialbox_groups))",
        "serialbox_mapped_zeros=$((7 - serialbox_groups))",
        _K117_JUDGE,
        (f"{_JUDGED117}[dotted-alone]",),
    ),
    (
        "map117-script-head-dropped",
        _ENVSH,
        '                serialbox_append_groups "$serialbox_mapped_head"\n',
        "",
        _K117_JUDGE,
        (f"{_JUDGED117}[gap-after-ffff]",),
    ),
    (
        "map117-script-tail-dropped",
        _ENVSH,
        '                serialbox_append_groups "$serialbox_mapped_tail"\n',
        "",
        _K117_JUDGE,
        (f"{_JUDGED117}[gap-before-a-zero]",),
    ),
    (
        "map117-script-zeros-unchecked",
        _ENVSH,
        "            *[!0]*) return 1 ;;\n",
        "            *[!0]*) ;;\n",
        _K117_JUDGE,
        (f"{_JUDGED117}[group-one-not-zero]",),
    ),
    (
        "map117-script-ffff-lower-case-only",
        _ENVSH,
        "        [Ff][Ff][Ff][Ff]) return 0 ;;\n",
        "        ffff) return 0 ;;\n",
        _K117_JUDGE,
        (f"{_JUDGED117}[upper-case]",),
    ),
    (
        "map117-script-refusal-quotes-the-entry",
        _ENVSH,
        'write the IPv4 network it maps" >&2',
        'write the IPv4 network it maps: $entry" >&2',
        _K117_JUDGE,
        (f"{_JUDGED117}[hex-96]",),
    ),
    (
        "map117-script-refusal-without-position",
        _ENVSH,
        "TRUSTED_PROXIES entry $serialbox_position is an IPv4-mapped",
        "TRUSTED_PROXIES entry is an IPv4-mapped",
        _K117_JUDGE,
        (f"{_JUDGED117}[third-entry]",),
    ),
    (
        "map117-script-refused-entry-rendered",
        _ENVSH,
        'write the IPv4 network it maps" >&2\n            return 1\n',
        'write the IPv4 network it maps" >&2\n',
        _K117_JUDGE,
        (f"{_JUDGED117}[dotted-120]",),
    ),
]

# --- #84: the log hygiene goes in before `app.main` imports anything else, held by
# `tests/test_outside_logging.py`. Each case puts something that can fail in an import
# ahead of the install.
_LOG84 = (
    "import_that_fails_inside_app_main or pulls_in_no_other_app_module "
    "or install_is_app_main_s_first_statement"
)
_T_IMPORT_FAILS = _OUTSIDE + "test_an_import_that_fails_inside_app_main_keeps_frames_and_type"
CASES += [
    # The install is left to `create_app`, after every import `app.main` makes.
    (
        "log84-install-late",
        ROOT / "app/main.py",
        "\ninstall_log_hygiene()\n\nimport asyncio\n",
        "\nimport asyncio\n",
        _LOG84,
        (_T_IMPORT_FAILS + "[app module]",),
    ),
    # A library is imported above the install: its settings' refusal is not held.
    (
        "log84-library-above-install",
        ROOT / "app/main.py",
        "from app.log_hygiene import install_log_hygiene\n",
        "import fastmcp\nfrom app.log_hygiene import install_log_hygiene\n",
        _LOG84,
        (_T_IMPORT_FAILS + "[library settings]",),
    ),
    # One of the app's own modules is imported above the install.
    (
        "log84-app-module-above-install",
        ROOT / "app/main.py",
        "from app.log_hygiene import install_log_hygiene\n",
        "from app import config\nfrom app.log_hygiene import install_log_hygiene\n",
        _LOG84,
        (_OUTSIDE + "test_the_install_is_app_main_s_first_statement",),
    ),
    # The module that installs the hygiene imports another of the app's at its top.
    (
        "log84-hygiene-imports-the-app",
        _HYGIENE,
        "from uvicorn.lifespan.on import LifespanOn\n",
        "from uvicorn.lifespan.on import LifespanOn\n\nfrom app.auth import registry\n",
        _LOG84,
        (_OUTSIDE + "test_importing_the_hygiene_pulls_in_no_other_app_module",),
    ),
]

# --- #102: `recovery reset-password` never reports success for a principal that a
# password would not let sign in. Held by the reset-password tests in
# tests/test_sign_in_changes.py: the check refusing a principal with no sign-in name gone,
# or a write made before it; each check on the name `--login-name` gives gone; the name not
# given; `--login-name` alone naming a principal chosen as the only administrator; and
# each refusal quoting what was typed (rule 20).
_K102 = "sign_in_changes and (reset_password or quotes_nothing)"
_SIC = "tests/test_sign_in_changes.py::"
_T102_NAMELESS = _SIC + "test_to_local_reset_password_without_a_name_refuses_and_writes_nothing"
_T102_ROWS = _SIC + "test_reset_password_acts_only_where_the_password_can_be_signed_in_with"
_NAMELESS_CHECK = (
    "    elif principal.login_name is None:\n        raise RecoveryError(NO_SIGN_IN_NAME)\n"
)
_NAME_HELD_CHECK = (
    "    if await tenancy.principal_by_login_name(session, name) is not None:\n"
    "        raise RecoveryError(LOGIN_NAME_HELD)\n"
)
CASES += [
    # --- the check
    (
        "reset102-nameless-check-gone",
        _AUTH58,
        _NAMELESS_CHECK,
        "",
        _K102,
        (_T102_NAMELESS + "[asyncio-neither-local]",),
    ),
    # The password, then the sessions, written and committed before the refusal.
    (
        "reset102-password-written-before-the-check",
        _AUTH58,
        _NAMELESS_CHECK,
        "    elif principal.login_name is None:\n"
        "        await _replace_credential(session, principal, password)\n"
        "        await session.commit()\n"
        "        raise RecoveryError(NO_SIGN_IN_NAME)\n",
        _K102,
        (_T102_NAMELESS + "[asyncio-neither-local]",),
    ),
    (
        "reset102-sessions-revoked-before-the-check",
        _AUTH58,
        _NAMELESS_CHECK,
        "    elif principal.login_name is None:\n"
        "        await revoke_all_sessions(session, target='recovery reset-password')\n"
        "        await session.commit()\n"
        "        raise RecoveryError(NO_SIGN_IN_NAME)\n",
        _K102,
        (_T102_NAMELESS + "[asyncio-neither-local]",),
    ),
    # --- the name --login-name gives
    (
        "reset102-name-not-given",
        _AUTH58,
        "        raise RecoveryError(LOGIN_NAME_HELD)\n    principal.login_name = name\n",
        "        raise RecoveryError(LOGIN_NAME_HELD)\n",
        _K102,
        (_T102_ROWS + "[asyncio-nameless-1admin-principal+login=steward]",),
    ),
    # The name another principal holds reaches the database's unique key.
    (
        "reset102-held-name-check-gone",
        _AUTH58,
        _NAME_HELD_CHECK,
        "",
        _K102,
        (_T102_ROWS + "[asyncio-nameless-1admin-principal+login=lodger]",),
    ),
    # A principal that has a name is given another silently, or kept and the flag ignored.
    (
        "reset102-other-name-ignored",
        _AUTH58,
        "        if principal.login_name != name:\n"
        "            raise RecoveryError(LOGIN_NAME_DIFFERS)\n",
        "",
        _K102,
        (_T102_ROWS + "[asyncio-warden-1admin-principal+login=steward]",),
    ),
    # --login-name alone gives its name to the only administrator, which has none.
    (
        "reset102-login-name-alone-names-the-only-administrator",
        _AUTH58,
        "    if login_name is not None:\n        raise RecoveryError(NO_SUCH_LOGIN_NAME)\n",
        "",
        _K102,
        (_T102_ROWS + "[asyncio-nameless-1admin-login=warden]",),
    ),
    # --- a refusal quotes what was typed
    (
        "reset102-held-name-quoted",
        _AUTH58,
        "        raise RecoveryError(LOGIN_NAME_HELD)\n",
        '        raise RecoveryError(f"{LOGIN_NAME_HELD}: {login_name!r}")\n',
        _K102,
        (_T102_ROWS + "[asyncio-nameless-1admin-principal+login=lodger]",),
    ),
    (
        "reset102-unknown-name-quoted",
        _AUTH58,
        "        raise RecoveryError(NO_SUCH_LOGIN_NAME)\n",
        '        raise RecoveryError(f"no principal signs in as {login_name!r}")\n',
        _K102,
        (_T102_ROWS + "[asyncio-nameless-1admin-login=warden]",),
    ),
    (
        "reset102-unknown-id-quoted",
        _AUTH58,
        "            raise RecoveryError(NO_SUCH_PRINCIPAL)\n",
        '            raise RecoveryError(f"no principal has the id {principal_id}")\n',
        _K102,
        (_SIC + "test_reset_password_names_no_principal_id_it_was_given",),
    ),
    (
        "reset102-rebind-unknown-id-quoted",
        _OIDC58,
        "            raise auth_service.RecoveryError(auth_service.NO_SUCH_PRINCIPAL)\n",
        '            raise auth_service.RecoveryError(f"no principal has the id {principal_id}")\n',
        _K102,
        (_SIC + "test_reset_password_names_no_principal_id_it_was_given",),
    ),
    # argparse's own refusal of a type, which quotes the value typed.
    (
        "reset102-principal-flag-quoted",
        ROOT / "app/auth/recovery.py",
        "        type=_principal_id,\n",
        "        type=uuid.UUID,\n",
        _K102,
        (_SIC + "test_the_command_quotes_nothing_typed_into_a_flag",),
    ),
]

# --- #101: a change of issuer or of sign-in mode ends what the old binding opened. Held
# by tests/test_sign_in_changes.py and, for the audit row each ended grant writes in its
# tenant, tests/test_mcp_oauth_tenancy.py: the predicate on each path (the session, the
# grant's use, the grant's refresh) gone, and each path's ending; each thing the start's
# sweep ends left alone, or ended whatever its binding; its audit rows; the purge in local
# mode; the write gate taken after the read; the lifespan's call; and the templates'
# sentences about what is left at the old provider.
_MAIN101 = ROOT / "app/main.py"
_RESOLVER101 = ROOT / "app/auth/resolver.py"
_T101_ISSUER = _SIC + "test_a_new_issuer_ends_what_the_old_one_opened_at_the_start_that_sees_it"
_T101_PENDING = _SIC + "test_a_new_issuer_ends_the_codes_and_the_consent_transactions_in_flight"
_T101_UNSWEPT = (
    _SIC + "test_without_the_sweep_a_new_issuer_still_refuses_the_session_and_ends_the_grant"
)
_T101_REFRESH = _SIC + "test_a_grant_is_never_refreshed_under_a_new_issuer"
_T101_LOCAL = _SIC + "test_a_start_in_local_mode_unlinks_every_mcp_client_for_good"
_T101_UNCHANGED = _SIC + "test_a_start_with_nothing_changed_ends_nothing_and_writes_nothing"
_T101_TWO = _SIC + "test_only_what_another_issuer_opened_is_ended_across_principals_and_tenants"
_T101_GATE = _SIC + "test_the_sweep_takes_the_write_gate_before_it_reads"
# The OIDC-mode sweep's three choices: which grant records, codes and mappings end.
_SWEPT_GRANT = (
    "            if grant_id not in records or _grant_issuer(records[grant_id]) != keep_issuer\n"
)
_SWEPT_CODE = "            if code not in pending or _code_issuer(pending[code]) != keep_issuer\n"
_SWEPT_MAPPING = (
    '            if jti not in mappings or mappings[jti].get("upstream_token_id") in ending\n'
)
# #122 round 1's: the restored key, a code alone, an expired row, a principal bound nowhere.
_T101_REKEYED = _SIC + "test_what_a_new_issuer_cannot_read_under_a_new_key_never_comes_back"
_T101_CODE_ALONE = (
    _SIC + "test_a_code_alone_of_the_old_issuer_takes_the_consent_transactions_with_it"
)
_T101_UNBOUND = _SIC + "test_a_session_whose_principal_is_bound_nowhere_is_ended_in_oidc_mode"
_T101_TENANT = (
    "tests/test_mcp_oauth_tenancy.py::"
    "test_every_grant_ending_records_the_principal_and_tenant_it_was_issued_to"
)
_SESSION_PREDICATE = (
    "    if auth_mode == AuthMode.OIDC and await _bound_issuer(session, row.principal_id) "
    "!= oidc_issuer:\n        return None\n"
)
_USE_ENDING = (
    "            await self._end_for_another_binding(\n"
    '                payload["jti"],\n'
    "                binding,\n"
)
_REFRESH_ENDING = (
    "            await self._end_for_another_binding(\n"
    '                payload["jti"],\n'
    "                carried,\n"
)
_LOCAL_PURGE = (
    "        purged = await _purge_mcp_grants(\n"
    '            session, settings, target="startup", ended_by=ENDED_BY_BINDING_CHANGE\n'
    "        )\n"
)
CASES += [
    # --- the predicate on each path, and each path's ending
    (
        "bind101-session-predicate-gone",
        _AUTH,
        _SESSION_PREDICATE,
        "",
        "without_the_sweep",
        (_T101_UNSWEPT,),
    ),
    (
        "bind101-session-callers-name-no-issuer",
        _RESOLVER101,
        "        oidc_issuer=configured_issuer(request.app),\n",
        "        oidc_issuer=None,\n",
        "nothing_changed_ends_nothing or across_principals",
        AnyOf(
            (_T101_UNCHANGED, _T101_TWO),
            "every OIDC-mode session is refused, so the first test that keeps one sees it",
        ),
    ),
    (
        "bind101-grant-use-predicate-gone",
        _MCP_OAUTH,
        "        if not self._of_the_configured_issuer(binding):\n",
        "        if False:\n",
        "without_the_sweep or (every_grant_ending and another_issuer_on_use)",
        (_T101_UNSWEPT, _T101_TENANT + "[asyncio-another_issuer_on_use-as_issued]"),
    ),
    (
        "bind101-grant-use-not-ended",
        _MCP_OAUTH,
        _USE_ENDING,
        "            await self._end_for_another_binding(\n"
        '                "",\n'
        "                binding,\n",
        "without_the_sweep or (every_grant_ending and another_issuer_on_use)",
        (_T101_UNSWEPT, _T101_TENANT + "[asyncio-another_issuer_on_use-as_issued]"),
    ),
    (
        "bind101-grant-refresh-predicate-gone",
        _MCP_OAUTH,
        "        if not self._of_the_configured_issuer(carried):\n",
        "        if False:\n",
        "never_refreshed or (every_grant_ending and another_issuer_on_refresh)",
        (
            _T101_REFRESH + "[asyncio-explicit-omitted-left_out]",
            _T101_TENANT + "[asyncio-another_issuer_on_refresh-as_issued]",
        ),
    ),
    (
        "bind101-grant-refresh-not-ended",
        _MCP_OAUTH,
        _REFRESH_ENDING,
        "            await self._end_for_another_binding(\n"
        '                "",\n'
        "                carried,\n",
        "never_refreshed or (every_grant_ending and another_issuer_on_refresh)",
        (
            _T101_REFRESH + "[asyncio-explicit-omitted-left_out]",
            _T101_TENANT + "[asyncio-another_issuer_on_refresh-as_issued]",
        ),
    ),
    (
        "bind101-grant-predicate-always-holds",
        _MCP_OAUTH,
        "        return binding.issuer == self._provider().issuer\n",
        "        return True\n",
        "without_the_sweep or never_refreshed",
        AnyOf(
            (_T101_UNSWEPT, _T101_REFRESH),
            "both paths read the one predicate, so whichever runs first sees it",
        ),
    ),
    # --- what the start's sweep ends: the sessions…
    (
        "bind101-sweep-sessions-left",
        _OIDC,
        "        revoked = await auth_service.revoke_sessions_of_another_issuer(\n"
        "            session, oidc_issuer=oidc_issuer\n"
        "        )\n",
        "        revoked = 0\n",
        "ends_what_the_old_one_opened or across_principals",
        (_T101_ISSUER, _T101_TWO),
    ),
    (
        "bind101-sweep-sessions-of-every-bound-principal",
        _AUTH,
        "PrincipalRecord.oidc_issuer.is_distinct_from(oidc_issuer)",
        "PrincipalRecord.oidc_issuer.is_not(None)",
        "nothing_changed_ends_nothing or across_principals",
        (_T101_UNCHANGED, _T101_TWO),
    ),
    # …the grants…
    (
        "bind101-sweep-grants-left",
        _OIDC,
        _SWEPT_GRANT,
        "            if False\n",
        "ends_what_the_old_one_opened or across_principals "
        "or (every_grant_ending and start_at_another_issuer)",
        (_T101_ISSUER, _T101_TWO, _T101_TENANT + "[asyncio-start_at_another_issuer-as_issued]"),
    ),
    (
        "bind101-sweep-grants-of-every-issuer",
        _OIDC,
        _SWEPT_GRANT,
        "            if True\n",
        "nothing_changed_ends_nothing or across_principals",
        (_T101_UNCHANGED, _T101_TWO),
    ),
    (
        "bind101-sweep-grant-issuer-unread",
        _OIDC,
        '    issuer = identity.get("issuer") if isinstance(identity, dict) else None\n',
        "    issuer = None\n",
        "nothing_changed_ends_nothing or across_principals",
        (_T101_UNCHANGED, _T101_TWO),
    ),
    (
        "bind101-sweep-token-mappings-left",
        _OIDC,
        _SWEPT_MAPPING,
        "            if False\n",
        "ends_what_the_old_one_opened",
        (_T101_ISSUER,),
    ),
    # …the codes…
    (
        "bind101-sweep-codes-left",
        _OIDC,
        _SWEPT_CODE,
        "            if False\n",
        "codes_and_the_consent",
        (_T101_PENDING,),
    ),
    (
        "bind101-sweep-codes-of-every-issuer",
        _OIDC,
        _SWEPT_CODE,
        "            if True\n",
        "nothing_changed_ends_nothing",
        (_T101_UNCHANGED,),
    ),
    # …and the consent transactions.
    (
        "bind101-sweep-transactions-left",
        _OIDC,
        "        if revoked or purged.grants or purged.codes:\n",
        "        if False:\n",
        "codes_and_the_consent",
        (_T101_PENDING,),
    ),
    (
        "bind101-sweep-transactions-at-every-start",
        _OIDC,
        "        if revoked or purged.grants or purged.codes:\n",
        "        if True:\n",
        "nothing_changed_ends_nothing",
        (_T101_UNCHANGED,),
    ),
    # --- #122 round 1: what this instance cannot read goes too (under another signing
    # key, its binding cannot be told, and the key may come back)…
    (
        "bind101-sweep-unread-grant-kept",
        _OIDC,
        _SWEPT_GRANT,
        "            if grant_id in records and _grant_issuer(records[grant_id]) != keep_issuer\n",
        "never_comes_back and access",
        (_T101_REKEYED + "[asyncio-access]",),
    ),
    (
        "bind101-sweep-unread-mapping-kept",
        _OIDC,
        _SWEPT_MAPPING,
        '            if jti in mappings and mappings[jti].get("upstream_token_id") in ending\n',
        "never_comes_back and access",
        (_T101_REKEYED + "[asyncio-access]",),
    ),
    (
        "bind101-sweep-unread-code-kept",
        _OIDC,
        _SWEPT_CODE,
        "            if code in pending and _code_issuer(pending[code]) != keep_issuer\n",
        "never_comes_back and code",
        (_T101_REKEYED + "[asyncio-code]",),
    ),
    (
        "bind101-sweep-unread-grant-row-gone",
        _OIDC,
        "        record = records.get(grant_id)\n",
        "        record = records.get(grant_id)\n"
        "        if record is None:\n            continue\n",
        "never_comes_back and refresh",
        (_T101_REKEYED + "[asyncio-refresh]",),
    ),
    (
        "bind101-sweep-mappings-not-listed",
        _OIDC,
        "    jti_keys = await _keys(session, JTI_COLLECTION) if selective else []\n",
        "    jti_keys = []\n",
        "ends_what_the_old_one_opened",
        (_T101_ISSUER,),
    ),
    # …but an expired row is neither readable nor a credential, and stays for the cull.
    # #125 moved that decision from the listings into the read (`sweep125-expired-read-
    # as-live`), so the four cases that listed expired rows here have no anchor left.
    # …and the gaps round 1's mutants found: a code alone takes the transactions, a code
    # naming no issuer goes, a principal bound nowhere is not bound at the issuer, and an
    # ending on refresh or on use takes the presented token's own entry.
    (
        "bind101-sweep-transactions-not-for-a-code",
        _OIDC,
        "        if revoked or purged.grants or purged.codes:\n",
        "        if revoked or purged.grants:\n",
        "code_alone_of_the_old_issuer",
        (_T101_CODE_ALONE,),
    ),
    (
        "bind101-sweep-code-naming-no-issuer-kept",
        _OIDC,
        "_code_issuer(pending[code]) != keep_issuer\n",
        "_code_issuer(pending[code]) not in (None, keep_issuer)\n",
        "codes_and_the_consent and absent",
        (_T101_PENDING + "[asyncio-absent]",),
    ),
    (
        "bind101-sweep-sessions-of-a-principal-bound-nowhere-kept",
        _AUTH,
        "PrincipalRecord.oidc_issuer.is_distinct_from(oidc_issuer)",
        "PrincipalRecord.oidc_issuer != oidc_issuer",
        "principal_is_bound_nowhere",
        (_T101_UNBOUND,),
    ),
    (
        "bind101-grant-refresh-entry-left",
        _MCP_OAUTH,
        "        if refresh_hash is not None:\n"
        "            await self._refresh_token_store.delete(key=refresh_hash)\n",
        "",
        "never_refreshed and explicit",
        (_T101_REFRESH + "[asyncio-explicit-omitted-run]",),
    ),
    (
        "bind101-grant-use-mapping-left",
        _MCP_OAUTH,
        "                await self._upstream_token_store.delete(key=mapping.upstream_token_id)\n"
        "                await self._jti_mapping_store.delete(key=jti)\n",
        "                await self._upstream_token_store.delete(key=mapping.upstream_token_id)\n",
        "without_the_sweep",
        (_T101_UNSWEPT,),
    ),
    # --- the purge in local mode: the grants and codes, and the transactions.
    (
        "bind101-local-purge-gone",
        _OIDC,
        _LOCAL_PURGE,
        "        purged = _Purged(grants=0, codes=0, upstream=[])\n",
        "local_mode_unlinks or (every_grant_ending and start_in_local_mode)",
        (_T101_LOCAL, _T101_TENANT + "[asyncio-start_in_local_mode-as_issued]"),
    ),
    (
        "bind101-local-transactions-left",
        _OIDC,
        _LOCAL_PURGE + "        transactions = await _purge_transactions(session)\n",
        _LOCAL_PURGE + "        transactions = 0\n",
        "local_mode_unlinks",
        (_T101_LOCAL,),
    ),
    # --- the audit rows: the one with the counts, a count, the sessions' row, and each
    # ended grant's, by what ended it.
    (
        "bind101-audit-row-gone",
        _OIDC,
        "            audit.SIGN_IN_BINDING_CHANGED,\n",
        "            audit.AUTH_MODE_CHANGED,\n",
        "ends_what_the_old_one_opened or local_mode_unlinks",
        (_T101_ISSUER, _T101_LOCAL),
    ),
    (
        "bind101-audit-row-miscounts-grants",
        _OIDC,
        'f"auth_mode={mode} sessions_revoked={revoked} grants_purged={purged.grants} "',
        'f"auth_mode={mode} sessions_revoked={revoked} grants_purged=0 "',
        "ends_what_the_old_one_opened or local_mode_unlinks",
        (_T101_ISSUER, _T101_LOCAL),
    ),
    (
        "bind101-audit-row-claims-the-provider-was-asked",
        _OIDC,
        '                "provider_tokens=not_revoked"\n',
        '                "provider_tokens=revoked"\n',
        "ends_what_the_old_one_opened",
        (_T101_ISSUER,),
    ),
    (
        "bind101-audit-sessions-row-gone",
        _OIDC,
        "        if revoked:\n            await audit.record_event(\n",
        "        if False:\n            await audit.record_event(\n",
        "ends_what_the_old_one_opened",
        (_T101_ISSUER,),
    ),
    (
        "bind101-audit-local-grant-row-says-rebind",
        _OIDC,
        '            session, settings, target="startup", ended_by=ENDED_BY_BINDING_CHANGE\n',
        '            session, settings, target="startup", ended_by=ENDED_BY_REBIND\n',
        "local_mode_unlinks",
        (_T101_LOCAL,),
    ),
    (
        "bind101-audit-oidc-grant-row-says-rebind",
        _OIDC,
        "            ended_by=ENDED_BY_BINDING_CHANGE,\n            keep_issuer=oidc_issuer,\n",
        "            ended_by=ENDED_BY_REBIND,\n            keep_issuer=oidc_issuer,\n",
        "ends_what_the_old_one_opened",
        (_T101_ISSUER,),
    ),
    (
        "bind101-audit-ending-row-says-upstream",
        _MCP_OAUTH,
        'client_id)} ended_by={ENDED_BY_BINDING_CHANGE}"',
        'client_id)} ended_by={ENDED_BY_UPSTREAM}"',
        "without_the_sweep",
        (_T101_UNSWEPT,),
    ),
    # --- the write gate, taken after the read it decides from (rule 18)…
    (
        "bind101-gate-after-the-read",
        _OIDC,
        "    await acquire_write_gate(session)\n    if oidc_issuer is None:\n",
        "    if oidc_issuer is None:\n",
        "write_gate_before_it_reads",
        (_T101_GATE,),
    ),
    # …and the lifespan that never sweeps.
    (
        "bind101-lifespan-never-sweeps",
        _MAIN101,
        "                await oidc_service.end_what_another_binding_opened(\n"
        "                    session, settings=config, oidc_issuer=configured_issuer(app_)\n"
        "                )\n",
        "",
        "ends_what_the_old_one_opened or local_mode_unlinks",
        (_T101_ISSUER, _T101_LOCAL),
    ),
    # --- the templates: what is left at the old provider, in each.
    (
        "env101-source-to-local-provider-tokens-dropped",
        _SOURCE_ENV,
        " The\n#   tokens the provider issued behind those clients are not revoked at the\n"
        "#   provider: revoke them there if they matter.",
        "",
        f"{_WARNED} and AUTH_MODE and source",
    ),
    (
        "env101-release-to-local-provider-tokens-dropped",
        _RELEASE_ENV,
        "; the tokens\n# the provider issued behind them are not revoked at the provider.",
        ".",
        f"{_WARNED} and AUTH_MODE and bundle",
    ),
    (
        "env101-source-issuer-provider-tokens-dropped",
        _SOURCE_ENV,
        " Their tokens are not revoked at the old provider, which this\n"
        "# instance no longer asks anything: revoke them there if they matter.",
        "",
        f"{_WARNED} and OIDC_ISSUER and source",
    ),
    (
        "env101-release-issuer-provider-tokens-dropped",
        _RELEASE_ENV,
        "; their tokens are not revoked at the old provider.",
        ".",
        f"{_WARNED} and OIDC_ISSUER and bundle",
    ),
    (
        "env101-source-issuer-spelling-dropped",
        _SOURCE_ENV,
        ": write it exactly as the provider's discovery\n"
        "# document spells it, since another spelling (a trailing slash, a capital letter)\n"
        "# is another issuer.",
        ".",
        f"{_WARNED} and OIDC_ISSUER and source",
    ),
    (
        "env101-release-issuer-spelling-dropped",
        _RELEASE_ENV,
        "# OIDC_ISSUER is written exactly as the provider's discovery document spells it:\n"
        "# another spelling is another issuer.\n",
        "",
        f"{_WARNED} and OIDC_ISSUER and bundle",
    ),
]

# --- #125: the read a start's sweep decides a deletion from tells three answers apart, a
# record read, a live row this instance cannot read, and a row that is gone (expired, or
# deleted since the listing), by one clock, the database's, in the sweep's own
# transaction. Held by tests/test_sign_in_changes.py: each answer merged back into another
# (gone read as unreadable, per collection and in the helper; unreadable read as gone; a
# record read as unreadable, and as gone; an expired row read as live), and the read
# judged by the process's clock. A mapping gone read as unreadable is seen only for an
# expired mapping, which is still stored (briefed round 1): one already culled is absent,
# and deleting it again deletes nothing. An expired row read as live stands for #101's four
# cases that listed one: the read, not the listing, now says which rows are live.
_T125_GONE = _SIC + "test_a_row_gone_between_the_listing_and_the_read_is_not_one_it_cannot_read"
_T125_CLOCK = _SIC + "test_the_process_clock_never_decides_which_rows_are_live"
_T125_EXPIRED = _SIC + "test_an_expired_row_is_gone_at_a_start_that_changes_the_binding"
_READ125_LIVE = (
    '            "WHERE collection = :collection AND (expires_at IS NULL OR expires_at > now()) "\n'
)
_READ125_LOOP = (
    "    for key, stored in rows:\n"
    "        live.add(key)\n"
    "        record = open_value(stored) if open_value is not None else None\n"
    "        if record is not None:\n"
    "            records[key] = record\n"
)
CASES += [
    (
        "sweep125-gone-grant-ended-as-unreadable",
        _OIDC,
        "        grant_ids = [grant_id for grant_id in grant_ids "
        "if grant_id in grants_read.live]\n",
        "",
        "gone_between and upstream and culled",
        (_T125_GONE + "[asyncio-mcp-upstream-tokens-is_culled]",),
    ),
    (
        "sweep125-gone-code-ended-as-unreadable",
        _OIDC,
        "        code_keys = [code for code in code_keys if code in codes_read.live]\n",
        "",
        "gone_between and codes and culled",
        (_T125_GONE + "[asyncio-mcp-authorization-codes-is_culled]",),
    ),
    (
        "sweep125-gone-mapping-ended-as-unreadable",
        _OIDC,
        "        jti_keys = [jti for jti in jti_keys if jti in mappings_read.live]\n",
        "",
        "expired_row_is_gone",
        (_T125_EXPIRED,),
    ),
    (
        "sweep125-gone-read-as-live",
        _OIDC,
        "    return _Read(live=frozenset(live), records=records)\n",
        "    return _Read(live=frozenset(keys), records=records)\n",
        "gone_between and culled",
        (
            _T125_GONE + "[asyncio-mcp-upstream-tokens-is_culled]",
            _T125_GONE + "[asyncio-mcp-authorization-codes-is_culled]",
        ),
    ),
    (
        "sweep125-expired-read-as-live",
        _OIDC,
        _READ125_LIVE,
        '            "WHERE collection = :collection "\n',
        "expired_row_is_gone",
        (_T125_EXPIRED,),
    ),
    (
        "sweep125-unreadable-read-as-gone",
        _OIDC,
        _READ125_LOOP,
        "    for key, stored in rows:\n"
        "        record = open_value(stored) if open_value is not None else None\n"
        "        if record is not None:\n"
        "            live.add(key)\n"
        "            records[key] = record\n",
        "never_comes_back",
        (_T101_REKEYED,),
    ),
    (
        "sweep125-readable-read-as-unreadable",
        _OIDC,
        _READ125_LOOP,
        "    for key, stored in rows:\n"
        "        live.add(key)\n"
        "        record = open_value(stored) if open_value is not None else None\n",
        "nothing_changed_ends_nothing",
        (_T101_UNCHANGED,),
    ),
    (
        "sweep125-readable-read-as-gone",
        _OIDC,
        _READ125_LOOP,
        "    for key, stored in rows:\n"
        "        record = open_value(stored) if open_value is not None else None\n"
        "        if record is None:\n"
        "            live.add(key)\n",
        "ends_what_the_old_one_opened",
        (_T101_ISSUER,),
    ),
    (
        "sweep125-read-by-the-process-clock",
        _OIDC,
        _READ125_LIVE
        + "            \"AND encode(sha256(convert_to(key, 'UTF8')), 'hex') IN :digests\"\n"
        '        ).bindparams(bindparam("digests", expanding=True)),\n'
        '        {"collection": collection, "digests": _digests(keys)},\n',
        '            "WHERE collection = :collection "\n'
        '            "AND (expires_at IS NULL OR expires_at > :clock) "\n'
        "            \"AND encode(sha256(convert_to(key, 'UTF8')), 'hex') IN :digests\"\n"
        '        ).bindparams(bindparam("digests", expanding=True)),\n'
        '        {"collection": collection, "digests": _digests(keys), "clock": _now()},\n',
        "process_clock and new",
        (_T125_CLOCK + "[asyncio-new]",),
    ),
]

# --- #124: a grant's row keeps its attribution beside its encrypted record, the tenant it
# was issued in and its client's fingerprint, so a purge that cannot open the record (the
# rebind under another key, a start in local mode with no key, a start under another key)
# still records its ending against them; a grant with none ends with `tenant=unknown`.
# Held by tests/test_mcp_oauth_tenancy.py. The write (dropped; the raw client id written
# in its place), the read (dropped; each of its shape checks loosened), the fixed word
# (dropped; the tenant guessed from the other grant), and the removal. The attribution is
# part of its grant's row, so it cannot outlive the row: each removal case keeps a grant's
# row past the ending or the expiry that should take it (the rebind's and a local start's
# delete, a start's selective delete, a client's revocation, the cull), and the test sees
# the attribution left in the clear before it sees the record.
_STATE124 = ROOT / "app/auth/mcp_oauth_state.py"
_T124 = "tests/test_mcp_oauth_tenancy.py::"
_T124_UNREAD = _T124 + "test_a_purge_that_cannot_read_a_grant_attributes_its_ending_from_its_row"
_T124_NONE = _T124 + "test_a_grant_with_no_attribution_is_ended_with_no_tenant_and_says_so"
_T124_EXPIRED = _T124 + "test_an_expired_grant_takes_its_attribution_with_it"
_T124_CLEAR = _T124 + "test_nothing_a_grant_stores_in_the_clear_is_a_credential"
CASES += [
    (
        "attr124-write-none",
        _STATE124,
        "                envelope[ATTRIBUTION_KEY] = attribution.stored()\n",
        "                pass\n",
        "purge_that_cannot_read",
        (_T124_UNREAD,),
    ),
    (
        "attr124-write-raw-client-id",
        _STATE124,
        'external_reference(str(record.get("client_id") or ""))',
        'str(record.get("client_id") or "")',
        "nothing_a_grant_stores",
        (_T124_CLEAR,),
    ),
    (
        "attr124-read-none",
        _OIDC,
        "            found[key] = attribution\n",
        "            pass\n",
        "purge_that_cannot_read",
        (_T124_UNREAD,),
    ),
    (
        "attr124-read-any-client-text",
        _STATE124,
        "    if not isinstance(client, str) or not _CLIENT_REFERENCE.fullmatch(client):\n",
        "    if not isinstance(client, str):\n",
        "no_attribution and raw_client_id",
        (_T124_NONE,),
    ),
    (
        "attr124-read-any-tenant-spelling",
        _STATE124,
        '    if tenant_id is None or stored["tenant_id"] != str(tenant_id):\n',
        "    if tenant_id is None:\n",
        "no_attribution and spelled_otherwise",
        (_T124_NONE,),
    ),
    (
        "attr124-read-another-field",
        _STATE124,
        '    if not isinstance(stored, dict) or set(stored) != {"tenant_id", "client"}:\n',
        '    if not isinstance(stored, dict) or not {"tenant_id", "client"} <= set(stored):\n',
        "no_attribution and another_field",
        (_T124_NONE,),
    ),
    (
        "attr124-unknown-unsaid",
        _OIDC,
        '            detail = f"{UNATTRIBUTED} {detail}"\n',
        "            pass\n",
        "no_attribution and none",
        (_T124_NONE,),
    ),
    (
        "attr124-unknown-guessed",
        _OIDC,
        "        if tenant_id is None and stored is not None:\n"
        "            tenant_id = stored.tenant_id\n",
        "        if tenant_id is None:\n"
        "            tenant_id = (stored or next(iter(found.values()))).tenant_id\n",
        "no_attribution and none",
        (_T124_NONE,),
    ),
    (
        "attr124-removal-purge-keeps-grants",
        _OIDC,
        'f"DELETE FROM {MCP_OAUTH_STATE_TABLE} WHERE collection IN :collections"',
        'f"DELETE FROM {MCP_OAUTH_STATE_TABLE} WHERE collection IN :collections "'
        "\"AND collection <> 'mcp-upstream-tokens'\"",
        "purge_that_cannot_read and rebind",
        (_T124_UNREAD,),
    ),
    (
        "attr124-removal-start-keeps-grants",
        _OIDC,
        "        await _delete_rows(session, GRANT_COLLECTION, ended_grants)\n",
        "",
        "purge_that_cannot_read and start_under",
        (_T124_UNREAD,),
    ),
    (
        "attr124-removal-revocation-keeps-the-row",
        _MCP_OAUTH,
        "        return await self._inner.delete(key=key, collection=collection)\n",
        "        return True\n",
        "every_grant_ending and revoke_access_token",
        _EVERY_ENDING,
    ),
    (
        "attr124-removal-cull-keeps-grants",
        _STATE124,
        '"WHERE expires_at IS NOT NULL AND expires_at < now()"',
        '"WHERE expires_at IS NOT NULL AND expires_at < now() "\n'
        "                \"AND collection <> 'mcp-upstream-tokens'\"",
        "expired_grant_takes",
        (_T124_EXPIRED,),
    ),
]

# --- #110: a host setting is judged whole before it is reduced, by the API and by the web
# image's startup script alike. Held by the corpus in tests/test_ingress.py, which builds
# `Settings` and runs the script under `sh` over the same rows with literal verdicts, and by
# tests/test_settings_errors.py, which holds each refusal to its setting, its position
# and nothing of the value. One mutant for each new check on each side, for each setting
# that could skip it (judging `urlsplit`'s host, or trimming any whitespace), and for each
# new refusal quoting its entry. The script prints no refusal of its own for a host, so
# its quoting mutant is a line written for a refused entry.
_HOSTS110 = ROOT / "app/hostnames.py"
_K110 = "judge_every_host_alike"
_ROW110 = "tests/test_ingress.py::test_the_script_and_the_api_judge_every_host_alike"
_WHOLE110 = f"{_T61}test_a_host_setting_is_refused_whole_and_quotes_nothing"
_HOST_CASES110 = [
    # (label, file, anchor, replacement, the corpus row that must go red)
    # -- the API's grammar
    (
        "api-alphabet-unchecked",
        _HOSTS110,
        "    if not _HOST_ENTRY_ALPHABET.fullmatch(entry):\n",
        "    if False:\n",
        "hosts-kelvin-sign",
    ),
    (
        "api-bracket-tail-ignored",
        _HOSTS110,
        '                literal = ""  # brackets around more than an address, or never closed\n',
        "                pass\n",
        "hosts-brackets-then-text",
    ),
    (
        "api-bracket-unclosed",
        _HOSTS110,
        "            elif rest or not closed:\n",
        "            elif rest:\n",
        "hosts-brackets-unclosed",
    ),
    (
        "api-port-unchecked",
        _HOSTS110,
        "    if port is not None and not is_port(port):\n",
        "    if False:\n",
        "hosts-port-word",
    ),
    (
        "api-port-65536",
        _HOSTS110,
        "int(text) <= 65535",
        "int(text) <= 65536",
        "hosts-port-65536",
    ),
    (
        "api-port-zero",
        _HOSTS110,
        "return 0 < int(text)",
        "return 0 <= int(text)",
        "hosts-port-zero",
    ),
    ("api-label-64", _HOSTS110, "MAX_LABEL = 63", "MAX_LABEL = 64", "hosts-label-64"),
    ("api-name-254", _HOSTS110, "MAX_NAME = 253", "MAX_NAME = 254", "hosts-name-254"),
    (
        "api-length-unchecked",
        _HOSTS110,
        "    if len(normalized) > MAX_NAME or any(len(label) > MAX_LABEL for label in "
        'normalized.split(".")):\n',
        "    if False:\n",
        "hosts-digits-5000",
    ),
    (
        "api-unspecified-unchecked",
        _HOSTS110,
        "        if address.is_unspecified:\n",
        "        if False:\n",
        "hosts-unspecified-v6-long",
    ),
    # -- a setting that skips it
    (
        "api-base-judges-urlsplits-host",
        _CONFIG61,
        '            authority, where="PUBLIC_BASE_URL\'s host"',
        '            parsed.hostname, where="PUBLIC_BASE_URL\'s host"',
        "base-tab-in-host",
    ),
    (
        "api-base-scheme-after-controls",
        _CONFIG61,
        "    if not separator or not scheme.isascii() or "
        'scheme.lower() not in ("http", "https"):\n',
        "    if not separator:\n",
        "base-c0-before-scheme",
    ),
    (
        "api-base-any-whitespace-trimmed",
        _CONFIG61,
        '        value = value.strip(_ASCII_SPACE).rstrip("/")\n',
        '        value = value.strip().rstrip("/")\n',
        "base-no-break-space",
    ),
    (
        "api-bind-any-whitespace-trimmed",
        _CONFIG61,
        "        value = value.strip(_ASCII_SPACE)\n        if value in (",
        "        value = value.strip()\n        if value in (",
        "bind-no-break-space",
    ),
    (
        "api-hosts-any-whitespace-trimmed",
        _CONFIG61,
        "    return trusted_proxy_entries(value)\n",
        # `str.strip()`'s set, as `split_csv` trimmed before #227 made it ASCII's six.
        '    return [e.strip() for e in value.split(",") if e.strip()]\n',
        "hosts-no-break-space",
    ),
    # -- the script's grammar
    (
        "script-alphabet-unchecked",
        _ENVSH,
        "        *[!]abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._*:[-]*)\n"
        "            return 1\n",
        "        *[!]abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._*:[-]*)\n"
        "            :\n",
        "hosts-lf-before-port",
    ),
    (
        "script-bracket-tail-ignored",
        _ENVSH,
        "                            serialbox_has_port=1\n                            ;;\n"
        "                        *) return 1 ;;\n",
        "                            serialbox_has_port=1\n                            ;;\n"
        "                        *) ;;\n",
        "hosts-brackets-then-text",
    ),
    (
        "script-url-bare-ipv6",
        _ENVSH,
        '                    [ "$3" != 1 ] || return 1\n',
        "",
        "base-bare-v6",
    ),
    (
        "script-bracketed-port-unchecked",
        _ENVSH,
        '                serialbox_is_port "$serialbox_port" || return 1\n            fi\n',
        "            fi\n",
        "hosts-v6-port-word",
    ),
    (
        "script-port-unchecked",
        _ENVSH,
        '            serialbox_is_port "$serialbox_port" || return 1\n            ;;\n',
        "            ;;\n",
        "hosts-port-word",
    ),
    (
        "script-port-65536",
        _ENVSH,
        '[ "$serialbox_digits" -le 65535 ]',
        '[ "$serialbox_digits" -le 65536 ]',
        "hosts-port-65536",
    ),
    (
        "script-port-zero",
        _ENVSH,
        '    serialbox_digits="${1#"${1%%[!0]*}"}"\n',
        '    serialbox_digits="$1"\n',
        "hosts-port-zero",
    ),
    (
        "script-port-to-test-whole",
        _ENVSH,
        '    [ "${#1}" -le 5 ] || return 1\n',
        "",
        "hosts-port-5000-digits",
    ),
    (
        "script-label-64",
        _ENVSH,
        '[ "${#serialbox_label}" -le 63 ]',
        '[ "${#serialbox_label}" -le 64 ]',
        "hosts-label-64",
    ),
    ("script-name-254", _ENVSH, '[ "${#1}" -le 253 ]', '[ "${#1}" -le 254 ]', "hosts-name-254"),
    (
        "script-label-characters",
        _ENVSH,
        '""|-*|*-|*[!abcdefghijklmnopqrstuvwxyz0123456789_-]*) return 1 ;;',
        '""|-*|*-) return 1 ;;',
        "hosts-star-inside",
    ),
    (
        "script-label-hyphens",
        _ENVSH,
        '""|-*|*-|*[!abcdefghijklmnopqrstuvwxyz0123456789_-]*) return 1 ;;',
        '""|*[!abcdefghijklmnopqrstuvwxyz0123456789_-]*) return 1 ;;',
        "hosts-leading-hyphen",
    ),
    (
        "script-wildcard-anywhere",
        _ENVSH,
        '            [ "$2" = 1 ] || return 1\n',
        "",
        "bind-wildcard",
    ),
    (
        "script-unspecified-v6",
        _ENVSH,
        "                *[123456789abcdefABCDEF]*) ;;\n                *) return 1 ;;\n",
        "                *) ;;\n",
        "hosts-unspecified-v6-long",
    ),
    (
        "script-unspecified-v4",
        _ENVSH,
        '        [ "$serialbox_host" != 0.0.0.0 ] || return 1\n',
        "",
        "hosts-unspecified-v4",
    ),
    # -- the script's three inputs
    (
        "script-hosts-split-at-a-space",
        _ENVSH,
        'serialbox_hosts="${ALLOWED_HOSTS:-},"',
        "serialbox_hosts=\"$(printf '%s' \"${ALLOWED_HOSTS:-}\" | tr ' ' ','),\"",
        "hosts-space-inside",
    ),
    (
        "script-untrimmed",
        _ENVSH,
        '    serialbox_trimmed="${1#"${1%%[!$serialbox_space]*}"}"\n',
        '    serialbox_trimmed="$1"\n',
        "hosts-ascii-space-and-empties",
    ),
    (
        "script-base-any-scheme",
        _ENVSH,
        "    [Hh][Tt][Tt][Pp]://*|[Hh][Tt][Tt][Pp][Ss]://*)\n",
        "    *://*)\n",
        "base-ftp",
    ),
    (
        "script-base-one-slash-off",
        _ENVSH,
        '        */) serialbox_base="${serialbox_base%/}" ;;\n',
        '        */) serialbox_base="${serialbox_base%/}"; break ;;\n',
        "base-upper-case",
    ),
    (
        "script-base-wildcard",
        _ENVSH,
        'if serialbox_host_name "${serialbox_base#*://}" 0 1; then',
        'if serialbox_host_name "${serialbox_base#*://}" 1 1; then',
        "base-wildcard",
    ),
    (
        "script-base-not-a-url",
        _ENVSH,
        'if serialbox_host_name "${serialbox_base#*://}" 0 1; then',
        'if serialbox_host_name "${serialbox_base#*://}" 0 0; then',
        "base-bare-v6",
    ),
    (
        "script-bind-wildcard",
        _ENVSH,
        'if serialbox_host_name "$serialbox_trimmed" 0 0; then',
        'if serialbox_host_name "$serialbox_trimmed" 1 0; then',
        "bind-wildcard",
    ),
    (
        "script-hosts-unjudged",
        _ENVSH,
        'if serialbox_host_name "$serialbox_trimmed" 1 0; then',
        'if serialbox_host_name "$serialbox_trimmed" 1 0 || true; then',
        "hosts-user-password",
    ),
    (
        "script-refusal-quotes-the-entry",
        _ENVSH,
        '    if serialbox_host_name "$serialbox_trimmed" 1 0; then\n'
        '        serialbox_add_name "$serialbox_name"\n    fi\n',
        '    if serialbox_host_name "$serialbox_trimmed" 1 0; then\n'
        '        serialbox_add_name "$serialbox_name"\n'
        '    else\n        echo "serialbox: ALLOWED_HOSTS entry $serialbox_trimmed" >&2\n    fi\n',
        "hosts-user-password",
    ),
]
CASES += [
    (f"host110-{label}", path, anchor, mutant, _K110, (f"{_ROW110}[{row}]",))
    for label, path, anchor, mutant, row in _HOST_CASES110
]
CASES += [
    # The settings the script does not read, and the checks outside the host grammar.
    (
        "host110-api-url-bare-ipv6",
        _HOSTS110,
        "            if in_url:\n",
        "            if False:\n",
        _K61,
        (f"{_FILES61}[host-bare-ipv6-in-url]",),
    ),
    (
        "host110-api-origins-judge-urlsplits-host",
        _CONFIG61,
        '                authority, where=f"{where}\'s host"',
        '                parsed.hostname, where=f"{where}\'s host"',
        _K61,
        (f"{_WHOLE110}[allowed_origins-port-zero]", f"{_FILES61}[host-bare-ipv6-in-url]"),
    ),
    (
        "host110-api-port-digits-unchecked",
        _HOSTS110,
        '    if not re.fullmatch(r"[0-9]+", text) or len(text) > MAX_PORT_DIGITS:\n',
        "    if not text or len(text) > MAX_PORT_DIGITS:\n",
        _K61,
        (f"{_WHOLE110}[allowed_hosts-port-short-word]",),
    ),
    (
        "host110-api-port-length-unchecked",
        _HOSTS110,
        " or len(text) > MAX_PORT_DIGITS:\n",
        ":\n",
        _K61,
        (f"{_WHOLE110}[allowed_hosts-port-digits]",),
    ),
    (
        "host110-api-redirect-credentials-unchecked",
        _CONFIG61,
        '            if "@" in parsed.netloc:\n'
        '                raise ValueError(f"{where} carries no',
        '            if False:\n                raise ValueError(f"{where} carries no',
        "redirect_pattern_with_userinfo",
        (f"{_T61}test_a_redirect_pattern_with_userinfo_is_refused[password-alone]",),
    ),
    (
        "host110-api-driver-unchecked",
        _CONFIG61,
        "        if url.drivername != DATABASE_DRIVER:\n",
        "        if False:\n",
        _K61,
        (
            f"{_PROCESS61}[database-url-driver-key-migrate]",
            f"{_FILES61}[database-url-driver]",
        ),
    ),
    (
        "host110-api-postgres-brackets-unchecked",
        _CONFIG61,
        '    if bracketed or "[" in host or "]" in host:\n',
        "    if False:\n",
        _K61,
        # Since #129 `database_host_error` also refuses `[999]` (pointing at `.env`), so
        # only the test asserting the bracket-specific sentence sees this check go.
        (f"{_T61}test_postgres_host_brackets_hold_an_ipv6_address_alone[digits]",),
    ),
    (
        "host110-api-postgres-stray-bracket",
        _CONFIG61,
        '    if bracketed or "[" in host or "]" in host:\n',
        "    if bracketed:\n",
        _K61,
        (f"{_T61}test_postgres_host_brackets_hold_an_ipv6_address_alone[stray-close]",),
    ),
]
_ECHO_SITES110 = [
    # (label, file, the refusal's text as written, the same text quoting the value,
    #  the tests that see it)
    (
        "host-character",
        _HOSTS110,
        'f"{where} holds a character no host does: a host is a name or an IP address "',
        'f"{where} holds a character no host does ({entry}): a host is a name or an IP address "',
        (f"{_NOTHING61}[host-character]", f"{_QUOTES61}[allowed-hosts-userinfo]"),
    ),
    (
        "host-colons",
        _HOSTS110,
        'f"{where} has more than one colon: a URL holds an IPv6 address only in brackets"',
        'f"{where} has more than one colon ({entry}): a URL holds an IPv6 address only in "\n'
        '                    "brackets"',
        (f"{_QUOTES61}[allowed-origins-colons]",),
    ),
    (
        "host-not-ipv6",
        _HOSTS110,
        'f"{where} is not an IPv6 address, the one host written in brackets or with "',
        'f"{where} is not an IPv6 address ({entry}), the one host written in brackets or with "',
        (f"{_NOTHING61}[host-not-ipv6]", f"{_QUOTES61}[allowed-hosts-brackets]"),
    ),
    (
        "host-port",
        _HOSTS110,
        'f"{where} has a port that is not a {PORT_RULE}")',
        'f"{where} has a port that is not a {PORT_RULE}: {entry}")',
        (
            f"{_NOTHING61}[host-port]",
            f"{_QUOTES61}[allowed-hosts-port]",
            f"{_QUOTES61}[allowed-origins-port-zero]",
        ),
    ),
    (
        "host-length",
        _HOSTS110,
        'f"{where} is longer than a DNS name may be: a label of at most "',
        'f"{where} is longer than a DNS name may be ({entry}): a label of at most "',
        (f"{_NOTHING61}[host-length]", f"{_QUOTES61}[allowed-hosts-length]"),
    ),
    (
        "postgres-host-brackets",
        _CONFIG61,
        '"POSTGRES_HOST holds brackets around something other than an IPv6 address"\n',
        'f"POSTGRES_HOST holds brackets around something other than an IPv6 address: {value}"\n',
        (f"{_NOTHING61}[postgres-host-brackets]", f"{_QUOTES61}[postgres-host-brackets]"),
    ),
    (
        "redirect-uris-credentials",
        _CONFIG61,
        'raise ValueError(f"{where} carries no credentials")',
        'raise ValueError(f"{where} carries no credentials: {entry}")',
        (f"{_NOTHING61}[redirect-uris-credentials]", f"{_QUOTES61}[redirect-uris-credentials]"),
    ),
    (
        "database-url-driver",
        _CONFIG61,
        'f"DATABASE_URL names a driver this image does not ship — "',
        'f"DATABASE_URL names a driver this image does not ship ({url.drivername}) — "',
        (
            f"{_QUOTES61}[database-url-driver-key]",
            f"{_PROCESS61}[database-url-driver-key-migrate]",
        ),
    ),
]
CASES += [
    (f"host110-echo-{label}", path, anchor, echo, _K61, tests)
    for label, path, anchor, echo, tests in _ECHO_SITES110
]
CASES += [
    # `ipaddress`'s own refusal, which quotes the text it could not read.
    (
        "host110-postgres-brackets-native",
        _CONFIG61,
        "        except ValueError:\n            raise ValueError(\n"
        '                "POSTGRES_HOST holds brackets',
        "        except ValueError as native:\n            raise ValueError(\n"
        '                str(native) or "POSTGRES_HOST holds brackets',
        _K61,
        (f"{_QUOTES61}[postgres-host-brackets]",),
    ),
]

# --- #120: `recovery reset-password --password-stdin` takes the first line of standard
# input with exactly one line ending, CRLF or LF, removed, and refuses one that still ends
# in a carriage return. Held by tests/test_recovery_stdin.py, through a real process, in
# both states (a claimed instance and an unclaimed one the command claims): each branch of
# the framing gone or widened, whitespace stripped, the refusal quoting what was read, and
# the lines after the first read into the password.
_RECOVERY120 = ROOT / "app/auth/recovery.py"
_K120 = "recovery_stdin"
_T120 = (
    "tests/test_recovery_stdin.py::"
    "test_a_piped_password_is_its_first_line_with_one_line_ending_removed"
)


def _rows120(row: str) -> tuple[str, str]:
    """A row of #120's matrix in both states: each owes the case a kill (#106)."""
    return (f"{_T120}[asyncio-{row}-claimed]", f"{_T120}[asyncio-{row}-unclaimed]")


_ENDINGS120 = (
    '    if line.endswith("\\r\\n"):\n'
    "        line = line[:-2]\n"
    '    elif line.endswith("\\n"):\n'
    "        line = line[:-1]\n"
)
_CR_CHECK120 = '    if line.endswith("\\r"):\n        raise SystemExit(STDIN_PASSWORD_ENDS_IN_CR)\n'
CASES += [
    # --- the line ending removed
    # CRLF is not a line ending: the issue's row is refused instead of signing in.
    (
        "stdin120-crlf-not-removed",
        _RECOVERY120,
        _ENDINGS120,
        '    if line.endswith("\\n"):\n        line = line[:-1]\n',
        _K120,
        _rows120("crlf"),
    ),
    (
        "stdin120-lf-not-removed",
        _RECOVERY120,
        '    elif line.endswith("\\n"):\n        line = line[:-1]\n',
        "",
        _K120,
        _rows120("lf"),
    ),
    # Every trailing CR and LF removed, as `rstrip` does: `\r\r\n` sets a password.
    (
        "stdin120-every-line-ending-removed",
        _RECOVERY120,
        _ENDINGS120,
        '    line = line.rstrip("\\r\\n")\n',
        _K120,
        _rows120("cr-crlf"),
    ),
    # --- a carriage return left at the end
    # `main`'s behaviour: the carriage return is stored in the password.
    (
        "stdin120-cr-check-gone",
        _RECOVERY120,
        _CR_CHECK120,
        "",
        _K120,
        _rows120("cr-crlf"),
    ),
    # The check judges the line before its ending is removed, so it never sees the CR.
    (
        "stdin120-cr-checked-before-the-ending",
        _RECOVERY120,
        _ENDINGS120 + _CR_CHECK120,
        _CR_CHECK120 + _ENDINGS120,
        _K120,
        _rows120("cr-crlf"),
    ),
    # A carriage return anywhere refused: one inside the password is part of it.
    (
        "stdin120-any-cr-refused",
        _RECOVERY120,
        '    if line.endswith("\\r"):\n',
        '    if "\\r" in line:\n',
        _K120,
        _rows120("interior-cr"),
    ),
    # The refusal quotes the line it read (rule 20).
    (
        "stdin120-refusal-quotes-the-line",
        _RECOVERY120,
        "        raise SystemExit(STDIN_PASSWORD_ENDS_IN_CR)\n",
        '        raise SystemExit(f"{STDIN_PASSWORD_ENDS_IN_CR}: {line!r}")\n',
        _K120,
        _rows120("cr-crlf"),
    ),
    # --- nothing else removed
    (
        "stdin120-leading-whitespace-stripped",
        _RECOVERY120,
        "    return line\n",
        "    return line.lstrip()\n",
        _K120,
        _rows120("whitespace-lf"),
    ),
    (
        "stdin120-trailing-whitespace-stripped",
        _RECOVERY120,
        "    return line\n",
        "    return line.rstrip()\n",
        _K120,
        _rows120("whitespace-lf"),
    ),
    # --- the first line only
    (
        "stdin120-every-line-read",
        _RECOVERY120,
        "        return _password_from_stdin(sys.stdin.buffer.readline())\n",
        "        return _password_from_stdin(sys.stdin.buffer.read())\n",
        _K120,
        _rows120("second-line"),
    ),
]

# --- #118: `recovery reset-password --login-name` reads the name in its stored form
# wherever it uses it: in the helper that gives, keeps or refuses the name, in the lookup
# that finds the principal signing in with it, and in a claim. Held by the rows of
# tests/test_sign_in_changes.py that type the name otherwise. A row typing it in capitals
# is not named where the mutant would store it: the database's lowercase check refuses
# that write before the test's assertions run, so the rows named type it between spaces.
_K118 = "sign_in_changes and stored_form"
_T118 = _SIC + "test_reset_password_reads_a_name_typed_otherwise_in_its_stored_form"
_GIVEN118 = (
    "    name = tenancy.canonical_login_name(login_name)\n"
    "    if principal.login_name is not None:\n"
)


def _given118(form: str) -> str:
    return _GIVEN118.replace("tenancy.canonical_login_name(login_name)", form)


CASES += [
    # The issue's mutant: the helper compares, checks and stores the name as typed.
    (
        "canon118-given-name-as-typed",
        _AUTH58,
        _GIVEN118,
        _given118("login_name"),
        _K118,
        (
            _T118 + "[asyncio-own-name-and-principal-whitespace-local]",
            _T118 + "[asyncio-new-name-whitespace-local]",
            _T118 + "[asyncio-new-name-whitespace-oidc]",
            _T118 + "[asyncio-held-name-whitespace-local]",
        ),
    ),
    # Half the stored form: the surrounding whitespace removed, or the case folded.
    (
        "canon118-given-name-only-stripped",
        _AUTH58,
        _GIVEN118,
        _given118("login_name.strip()"),
        _K118,
        (
            _T118 + "[asyncio-own-name-and-principal-capitals-local]",
            _T118 + "[asyncio-own-name-and-principal-kelvin-local]",
        ),
    ),
    (
        "canon118-given-name-only-lowered",
        _AUTH58,
        _GIVEN118,
        _given118("login_name.lower()"),
        _K118,
        (
            _T118 + "[asyncio-own-name-and-principal-whitespace-local]",
            _T118 + "[asyncio-new-name-whitespace-local]",
        ),
    ),
    # `--login-name` alone looks the principal up by the name as typed, finds none, and
    # refuses as if nobody signed in with it.
    (
        "canon118-lookup-as-typed",
        _AUTH58,
        "            session, tenancy.canonical_login_name(login_name)\n        )\n",
        "            session, login_name\n        )\n",
        _K118,
        (
            _T118 + "[asyncio-own-name-whitespace-local]",
            _T118 + "[asyncio-own-name-kelvin-local]",
        ),
    ),
    # A claim names its first administrator as typed.
    (
        "canon118-claim-as-typed",
        _AUTH58,
        "        name = tenancy.canonical_login_name(login_name)\n        currency = ",
        "        name = login_name\n        currency = ",
        _K118,
        (
            _T118 + "[asyncio-first-claim-whitespace-local]",
            _T118 + "[asyncio-first-claim-whitespace-oidc]",
        ),
    ),
]


# --- #144: a tool is held by the function it was made from, not only by its name. The
# argument middleware resolves the tool a call runs, as FastMCP resolves it, and the
# refusal and the record kept beside it show only what the snapshot holds for that very
# tool. Held by tests/test_declared_only.py: a tool registered later under a declared
# tool's name, the declared tool's own refusal in memory and over HTTP in two apps, a tool
# registered later under a new name, a call that names a version, and a record kept
# outside a dispatched call.
_T144_REPLACED = (
    f"{_DECL}test_a_tool_registered_later_under_a_declared_tool_s_name_shows_neither_bound",
)
_T144_CONTROL = (f"{_DECL}test_the_declared_tool_s_own_refusal_still_shows_its_bound",)
_T144_TWO_APPS = (f"{_DECL}test_two_apps_built_in_one_process_hold_the_same_tool",)
_T144_NEW_NAME = (
    f"{_DECL}test_a_tool_registered_later_under_a_new_name_keeps_no_other_tool_s_constant",
)
_T144_VERSION = (f"{_DECL}test_a_call_that_names_a_version_is_held_by_nothing",)
_T144_OUTSIDE = (f"{_DECL}test_a_record_kept_outside_a_dispatched_call_trusts_nothing",)
_HELD144 = "    return declarations().tool(message.name, await mcp.get_tool(message.name))\n"
CASES += [
    # The issue's mutant: the snapshot holds a tool by its name alone, so a tool made from
    # another function under that name is rendered against the declared one's constants.
    (
        "decl144-tool-by-name",
        _MCP,
        "        return entry if entry is not None and _identity(component) is entry.fn else None",
        "        return entry",
        _DECLARED,
        (*_T144_REPLACED, *_T144_TWO_APPS),
    ),
    # The same tool is the component FastMCP wraps the function in: a tool registered
    # again from the same function, as a factory that builds its components anew would,
    # is no longer held.
    (
        "decl144-held-by-component",
        _MCP,
        '    return getattr(component, "fn", None)\n',
        "    return component\n",
        _DECLARED,
        _T144_TWO_APPS,
    ),
    # The lookup falls back to the name when the tool the call runs is not the one held.
    (
        "decl144-held-falls-back-to-name",
        _MCP,
        _HELD144,
        "    snapshot = declarations()\n"
        "    called = await mcp.get_tool(message.name)\n"
        "    return snapshot.tool(message.name, called) or snapshot.tools.get(message.name)\n",
        _DECLARED,
        (*_T144_REPLACED, *_T144_TWO_APPS),
    ),
    # The refusal looks the tool up by its name again, as before #144.
    (
        "decl144-response-by-name",
        _MCP,
        "            stated = held.stated if held is not None else NOTHING",
        "            entry = declarations().tools.get(context.message.name)\n"
        "            stated = entry.stated if entry is not None else NOTHING",
        _DECLARED,
        _T144_REPLACED,
    ),
    # A call that names a version is held by the tool its name resolves to without one.
    (
        "decl144-version-held",
        _MCP,
        "    if message.meta:\n        return None\n",
        "",
        _DECLARED,
        _T144_VERSION,
    ),
    # The call's tool is never said: the kept record trusts nothing, the held tool's
    # constant included.
    (
        "decl144-call-unsaid",
        _MCP,
        "        reset = _CALLED.set(held)\n",
        "        reset = _CALLED.set(None)\n",
        _DECLARED,
        (*_T144_CONTROL, *_T144_TWO_APPS),
    ),
    # The kept record shows what every declared tool states, as before #144.
    (
        "decl144-kept-every-tool",
        _MCP,
        _KEPT144,
        "    return {k: v for h in declarations().tools.values() for k, v in h.stated.items()}\n",
        _DECLARED,
        (*_T144_REPLACED, *_T144_NEW_NAME),
    ),
    # ...or spells a location with every name they declare.
    (
        "decl144-names-every-tool",
        _MCP,
        _NAMES144,
        "    return frozenset().union(*(h.names for h in declarations().tools.values()))\n",
        _DECLARED,
        (*_T144_REPLACED, *_T144_NEW_NAME),
    ),
    # A record kept outside a dispatched call shows what every declared tool states.
    (
        "decl144-kept-outside-a-call",
        _MCP,
        "    return held.stated if held is not None else NOTHING\n",
        "    return held.stated if held is not None else {\n"
        "        k: v for h in declarations().tools.values() for k, v in h.stated.items()\n"
        "    }\n",
        _DECLARED,
        _T144_OUTSIDE,
    ),
]


# --- #119: the recovery command's parser, and each of its commands', refuses in the
# server's sentences and quotes nothing typed. Held by the rows of
# tests/test_sign_in_changes.py that run the command as a real process (each of the five
# shapes #119 names on every command it occurs on, written out to the byte), and by the
# test that hands the parser's `error` every refusal argparse can build with a
# placeholder in it: argparse's own `error` back, each shape's sentence quoting what was
# typed or read as another's, each `type=` conversion's own refusal reached, the
# fallbacks quoting, abbreviations back on, and the commands' parsers left as argparse's.
_RECOVERY119 = ROOT / "app/auth/recovery.py"
#: The predicate `prune-audit --older-than-days` and AUDIT_RETENTION_DAYS share (#201):
#: its floor and its calendar's check, which #119's and #154's cases anchor on.
_FLOOR201 = "    if days < 1:\n        return False\n"
_CHECK201 = (
    "    try:\n"
    "        datetime.now(UTC) - timedelta(days=days)\n"
    "    except OverflowError:\n"
    "        return False\n"
)
_T119 = _SIC + "test_the_parser_refuses_in_the_servers_sentences"
_W119 = _SIC + "test_the_parser_writes_nothing_of_any_message_argparse_hands_it"


def _rows119(*rows: str) -> tuple[str, ...]:
    """Rows of #119's matrix: each owes the case a kill (#106)."""
    return tuple(f"{_T119}[{row}]" for row in rows)


_LOOKS119 = '            looks_like_option = any(e.startswith("-") and e != "--" for e in extras)\n'
CASES += [
    # argparse's own `error`: what it was handed is written as it was built.
    (
        "parse119-error-restored",
        _RECOVERY119,
        "    def error(self, message: str):\n"
        "        self.print_usage(sys.stderr)\n"
        '        self.exit(2, f"{self.prog}: error: {self._sentence(message)}\\n")\n\n',
        "",
        "sign_in_changes and parser and (unknown-command or flag-value or writes_nothing)",
        (*_rows119("unknown-command", "reset-password-flag-value"), _W119),
    ),
    # The commands' parsers are argparse's own: each refusal they make is argparse's.
    (
        "parse119-commands-plain-argparse",
        _RECOVERY119,
        '    sub = parser.add_subparsers(dest="command", required=True)\n',
        "    sub = parser.add_subparsers(\n"
        '        dest="command", required=True, parser_class=argparse.ArgumentParser\n'
        "    )\n",
        "sign_in_changes and parser and value",
        _rows119("reset-password-flag-value", "rebind-oidc-help-value"),
    ),
    # --- the five shapes
    # An unknown command: argparse's sentence, which quotes it.
    (
        "parse119-unknown-command-quoted",
        _RECOVERY119,
        "                return UNKNOWN_COMMAND\n",
        "                return message\n",
        "sign_in_changes and parser and unknown-command",
        _rows119("unknown-command", "unknown-command-before-a-command"),
    ),
    # An unknown option read as an extra argument.
    (
        "parse119-unknown-option-read-as-extra",
        _RECOVERY119,
        _LOOKS119,
        "            looks_like_option = False\n",
        "sign_in_changes and parser and unknown-option",
        _rows119(
            "top-unknown-option",
            "list-principals-unknown-option",
            "reset-password-unknown-option-value",
        ),
    ),
    # An extra argument read as an unknown option.
    (
        "parse119-extra-read-as-option",
        _RECOVERY119,
        _LOOKS119,
        "            looks_like_option = True\n",
        "sign_in_changes and parser and extra",
        _rows119("list-principals-extra-argument", "rebind-oidc-extra-after-dashes"),
    ),
    # `--` read as an option, so what follows it is an unknown option too.
    (
        "parse119-dashes-read-as-option",
        _RECOVERY119,
        _LOOKS119,
        '            looks_like_option = any(e.startswith("-") for e in extras)\n',
        "sign_in_changes and parser and extra-after-dashes",
        _rows119("reset-password-extra-after-dashes", "prune-audit-extra-after-dashes"),
    ),
    # argparse's own `parse_args`: what it could not place, joined into its refusal.
    (
        "parse119-argparse-parse-args",
        _RECOVERY119,
        "    def parse_args(self, args=None, namespace=None):\n",
        "    def _parse_args_unused(self, args=None, namespace=None):\n",
        "sign_in_changes and parser and (unknown-option or extra-argument)",
        _rows119("top-unknown-option", "revoke-sessions-extra-argument"),
    ),
    # A value on a flag that takes none: argparse's sentence, which quotes the value.
    (
        "parse119-explicit-value-quoted",
        _RECOVERY119,
        "                said = TAKES_NO_VALUE\n",
        "                said = rest\n",
        "sign_in_changes and parser and value",
        _rows119("reset-password-flag-value", "top-help-value", "prune-audit-help-dash-value"),
    ),
    # A value `--older-than-days` cannot read: `int`'s refusal, which argparse quotes.
    (
        "parse119-days-type-int",
        _RECOVERY119,
        "        type=_days,\n",
        "        type=int,\n",
        "sign_in_changes and parser and days",
        _rows119("prune-audit-days-not-a-number", "prune-audit-days-joined"),
    ),
    # --- the conversions
    # #211 re-anchored it on the raise `days_written` leaves, with no `int()` to chain;
    # past `int()`'s digits is now the range's, so a spelling `int()` read is the second.
    (
        "parse119-days-sentence-quoted",
        _RECOVERY119,
        "        raise argparse.ArgumentTypeError(NOT_DAYS)\n",
        '        raise argparse.ArgumentTypeError(f"{NOT_DAYS}: {raw!r}")\n',
        "sign_in_changes and parser and days",
        _rows119("prune-audit-days-not-a-number", "prune-audit-days-plus"),
    ),
    # `main`'s floor gone: the command prunes everything up to now. The floor is the
    # predicate `_days` shares with AUDIT_RETENTION_DAYS (#201). A negative count is no
    # spelling since #211, so zero written with leading zeros is the second row.
    (
        "parse119-days-floor-gone",
        _CONFIG61,
        _FLOOR201,
        "",
        "sign_in_changes and parser and days",
        _rows119("prune-audit-days-zero", "prune-audit-days-zeros"),
    ),
    # Past what the clock can count back: `timedelta`'s refusal, which quotes the number.
    # The calendar's check is the predicate's (#201).
    (
        "parse119-days-calendar-gone",
        _CONFIG61,
        _CHECK201,
        "",
        "sign_in_changes and parser and days",
        _rows119("prune-audit-days-past-the-calendar", "prune-audit-days-past-timedelta"),
    ),
    # A conversion's own sentence not read as one.
    (
        "parse119-type-refusal-unread",
        _RECOVERY119,
        "                said = _TYPE_REFUSALS[rest]\n",
        "                said = NOT_A_VALUE\n",
        "sign_in_changes and parser and (days or principal)",
        _rows119("prune-audit-days-not-a-number", "reset-password-principal-not-an-id"),
    ),
    # --- the parser's own sentences and its fallbacks
    (
        "parse119-own-refusal-unread",
        _RECOVERY119,
        "        if message in _OWN_REFUSALS:\n            return _OWN_REFUSALS[message]\n",
        "",
        "sign_in_changes and parser and (unknown-option or extra-argument)",
        _rows119("top-unknown-option", "list-principals-extra-argument"),
    ),
    (
        "parse119-no-command-as-argparse",
        _RECOVERY119,
        "            return NO_COMMAND\n",
        "            return message\n",
        "sign_in_changes and parser and (no-command or unknown-option-alone)",
        _rows119("no-command", "top-unknown-option-alone"),
    ),
    # An argument named otherwise than argparse names it, so its refusals go unread.
    (
        "parse119-name-not-declared",
        _RECOVERY119,
        '            "/".join(action.option_strings) if action.option_strings else action.dest\n',
        "            action.option_strings[-1] if action.option_strings else action.dest\n",
        "sign_in_changes and parser and help",
        _rows119("top-help-value", "revoke-sessions-help-dash-value"),
    ),
    # A refusal no row reaches written as argparse built it.
    (
        "parse119-value-fallback-quoted",
        _RECOVERY119,
        "                said = NOT_A_VALUE\n",
        "                said = rest\n",
        "sign_in_changes and writes_nothing",
        (_W119,),
    ),
    (
        "parse119-unreadable-quoted",
        _RECOVERY119,
        "        return UNREADABLE\n",
        "        return message\n",
        "sign_in_changes and writes_nothing",
        (_W119,),
    ),
    # Abbreviations back on: a prefix of an option is guessed at.
    (
        "parse119-abbreviations-on",
        _RECOVERY119,
        '        kwargs["allow_abbrev"] = False\n',
        "",
        "sign_in_changes and parser and abbreviated",
        _rows119(
            "prune-audit-days-abbreviated",
            "reset-password-flag-abbreviated",
            "list-principals-help-abbreviated",
        ),
    ),
]

# --- #121: no recovery command reports success for a principal it leaves unable to sign
# in. Held by tests/test_sign_in_changes.py: each refusal gone or let past (a principal
# with no membership named by id and by name; a user and a principal with no membership
# rebound; another administrator left unbound, counted in local mode, counting the
# subject, counting one tenant's or counting users), each check placed after a write it
# must precede (the password, the sessions, the binding, the MCP grants), each refusal
# quoting the principal's id, and each report saying the next step of the wrong mode.
_SIC121 = _SIC + "test_recovery_refuses_a_principal_it_would_leave_unable_to_sign_in"
_SWEEP121 = _SIC + "test_every_reported_success_leaves_a_way_in"
_OTHERS121 = _SIC + "test_a_rebind_counts_only_the_other_administrators_left_unbound"
_K121_RESET = "sign_in_changes and refuses_a_principal and reset"
_K121_REBIND = "sign_in_changes and refuses_a_principal and rebind"
_K121_OTHERS = "sign_in_changes and counts_only"
_K121_SWEEP = "sign_in_changes and every_reported"
_MEMBERSHIP_CHECK = (
    "    if await tenancy.membership_of(session, principal.id) is None:\n"
    "        raise RecoveryError(NO_MEMBERSHIP)\n"
)
_ROLE_CHECK = (
    "        if caller is None or caller.role != Role.ADMINISTRATOR:\n"
    "            raise auth_service.RecoveryError(NOT_AN_ADMINISTRATOR)\n"
)
_OTHERS_COUNTED = (
    "            other.id != target.id for other in await unbound_administrators(session)\n"
)
_PURGED_AND_COMMITTED = (
    "            await _purge_mcp_grants(\n"
    "                session, settings, target='recovery rebind-oidc', ended_by=ENDED_BY_REBIND\n"
    "            )\n"
    "            await session.commit()\n"
)
CASES += [
    # --- reset-password and a principal with no membership
    (
        "way121-membership-check-gone",
        _AUTH58,
        _MEMBERSHIP_CHECK,
        "",
        _K121_RESET,
        (_SIC121 + "[asyncio-reset-none-principal-local-default]",),
    ),
    (
        "way121-membership-unread-by-id",
        _AUTH58,
        "        return await _with_a_membership(session, row)\n    if login_name is not None:\n",
        "        return row\n    if login_name is not None:\n",
        _K121_RESET,
        (_SIC121 + "[asyncio-reset-none-principal-local-default]",),
    ),
    (
        "way121-membership-unread-by-name",
        _AUTH58,
        "            return await _with_a_membership(session, row)\n",
        "            return row\n",
        _K121_RESET,
        (_SIC121 + "[asyncio-reset-none-own-name-local-default]",),
    ),
    (
        "way121-membership-password-written-before-the-check",
        _AUTH58,
        _MEMBERSHIP_CHECK,
        "    if await tenancy.membership_of(session, principal.id) is None:\n"
        "        await _replace_credential(session, principal, 'placeholder-password-1')\n"
        "        await session.commit()\n"
        "        raise RecoveryError(NO_MEMBERSHIP)\n",
        _K121_RESET,
        (_SIC121 + "[asyncio-reset-none-principal-local-default]",),
    ),
    (
        "way121-membership-sessions-revoked-before-the-check",
        _AUTH58,
        _MEMBERSHIP_CHECK,
        "    if await tenancy.membership_of(session, principal.id) is None:\n"
        "        await revoke_all_sessions(\n"
        "            session, target='recovery reset-password', of_principal=principal.id\n"
        "        )\n"
        "        await session.commit()\n"
        "        raise RecoveryError(NO_MEMBERSHIP)\n",
        _K121_RESET,
        (_SIC121 + "[asyncio-reset-none-principal-local-default]",),
    ),
    (
        "way121-no-membership-quoted",
        _AUTH58,
        "        raise RecoveryError(NO_MEMBERSHIP)\n",
        '        raise RecoveryError(f"{NO_MEMBERSHIP}: {principal.id}")\n',
        _K121_RESET,
        (_SIC121 + "[asyncio-reset-none-principal-local-default]",),
    ),
    # --- rebind-oidc and a principal that is not an administrator
    (
        "way121-role-check-gone",
        _OIDC58,
        _ROLE_CHECK,
        "",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-user-bound-local-default]",),
    ),
    (
        "way121-role-check-lets-a-user-past",
        _OIDC58,
        "        if caller is None or caller.role != Role.ADMINISTRATOR:\n",
        "        if caller is None:\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-user-bound-local-default]",),
    ),
    (
        "way121-role-check-lets-no-membership-past",
        _OIDC58,
        "        if caller is None or caller.role != Role.ADMINISTRATOR:\n",
        "        if caller is not None and caller.role != Role.ADMINISTRATOR:\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-none-bound-local-default]",),
    ),
    (
        "way121-role-binding-cleared-before-the-check",
        _OIDC58,
        _ROLE_CHECK,
        "        if caller is None or caller.role != Role.ADMINISTRATOR:\n"
        "            target.oidc_issuer = None\n"
        "            target.oidc_subject = None\n"
        "            await session.commit()\n"
        "            raise auth_service.RecoveryError(NOT_AN_ADMINISTRATOR)\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-user-bound-local-default]",),
    ),
    (
        "way121-role-sessions-revoked-before-the-check",
        _OIDC58,
        _ROLE_CHECK,
        "        if caller is None or caller.role != Role.ADMINISTRATOR:\n"
        "            await auth_service.revoke_all_sessions(\n"
        "                session, target='recovery rebind-oidc', of_principal=target.id\n"
        "            )\n"
        "            await session.commit()\n"
        "            raise auth_service.RecoveryError(NOT_AN_ADMINISTRATOR)\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-user-bound-local-default]",),
    ),
    (
        "way121-role-grants-purged-before-the-check",
        _OIDC58,
        _ROLE_CHECK,
        "        if caller is None or caller.role != Role.ADMINISTRATOR:\n"
        + _PURGED_AND_COMMITTED
        + "            raise auth_service.RecoveryError(NOT_AN_ADMINISTRATOR)\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-user-bound-oidc-default]",),
    ),
    (
        "way121-not-an-administrator-quoted",
        _OIDC58,
        "            raise auth_service.RecoveryError(NOT_AN_ADMINISTRATOR)\n",
        '            raise auth_service.RecoveryError(f"{NOT_AN_ADMINISTRATOR}: {target.id}")\n',
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-user-bound-local-default]",),
    ),
    # --- rebind-oidc while another administrator already holds no binding
    (
        "way121-another-check-gone",
        _OIDC58,
        "        if settings.auth_mode == AuthMode.OIDC and any(\n"
        + _OTHERS_COUNTED
        + "        ):\n"
        "            raise auth_service.RecoveryError(ANOTHER_ADMINISTRATOR_UNBOUND)\n",
        "",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-another-unbound-same-tenant-oidc-default]",),
    ),
    (
        "way121-another-counted-in-local-mode",
        _OIDC58,
        "        if settings.auth_mode == AuthMode.OIDC and any(\n",
        "        if any(\n",
        _K121_OTHERS,
        (_OTHERS121 + "[asyncio-bound]",),
    ),
    (
        "way121-another-counts-the-subject",
        _OIDC58,
        _OTHERS_COUNTED,
        "            True for other in await unbound_administrators(session)\n",
        _K121_SWEEP,
        (_SWEEP121 + "[asyncio-rebind-oidc-administrator-unbound-named-oidc]",),
    ),
    (
        "way121-another-counts-one-tenant",
        _OIDC58,
        _OTHERS_COUNTED,
        "            other.id != target.id\n"
        "            for other in await tenancy.administrators(\n"
        "                session, tenant_id=caller.tenant_id\n"
        "            )\n"
        "            if other.oidc_subject is None\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-another-unbound-other-tenant-oidc-default]",),
    ),
    (
        "way121-another-counts-users",
        _OIDC58,
        _OTHERS_COUNTED,
        "            other.id != target.id\n"
        "            for other in (\n"
        "                await session.execute(\n"
        "                    select(PrincipalRecord).where(\n"
        "                        PrincipalRecord.oidc_subject.is_(None)\n"
        "                    )\n"
        "                )\n"
        "            ).scalars()\n",
        _K121_OTHERS,
        (_OTHERS121 + "[asyncio-bound]",),
    ),
    # The rebind reads the other administrators with no write gate held.
    (
        "way121-another-read-outside-the-gate",
        _OIDC58,
        "    settings = settings if settings is not None else get_settings()\n"
        "    await acquire_write_gate(session)\n",
        "    settings = settings if settings is not None else get_settings()\n",
        "sign_in_changes and takes_the_write_gate_before_it_counts",
        (_SIC + "test_a_rebind_takes_the_write_gate_before_it_counts_the_unbound",),
    ),
    (
        "way121-another-grants-purged-before-the-check",
        _OIDC58,
        "            raise auth_service.RecoveryError(ANOTHER_ADMINISTRATOR_UNBOUND)\n",
        _PURGED_AND_COMMITTED
        + "            raise auth_service.RecoveryError(ANOTHER_ADMINISTRATOR_UNBOUND)\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-another-unbound-same-tenant-oidc-default]",),
    ),
    (
        "way121-another-quoted",
        _OIDC58,
        "            raise auth_service.RecoveryError(ANOTHER_ADMINISTRATOR_UNBOUND)\n",
        "            raise auth_service.RecoveryError(\n"
        '                f"{ANOTHER_ADMINISTRATOR_UNBOUND}: {target.id}"\n'
        "            )\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-another-unbound-same-tenant-oidc-default]",),
    ),
    # --- what a success says to do next
    (
        "way121-reset-report-of-local-mode-always",
        _RECOVERY119,
        "{RESET_NEXT[_mode()]}",
        "{RESET_NEXT['local']}",
        _K121_SWEEP,
        (_SWEEP121 + "[asyncio-reset-password-administrator-bound-named-oidc]",),
    ),
    (
        "way121-rebind-report-of-oidc-mode-always",
        _RECOVERY119,
        "{REBIND_NEXT[_mode()]}",
        "{REBIND_NEXT['oidc']}",
        _K121_SWEEP,
        (_SWEEP121 + "[asyncio-rebind-oidc-administrator-bound-named-local]",),
    ),
]

# --- #159: a refused recovery command leaves every row of the ten tables
# `RECOVERY_TABLES` names as it was, whole. Held by
# tests/test_sign_in_changes.py::test_recovery_refuses_a_principal_it_would_leave_unable_to_sign_in,
# whose snapshot before #159 left out personal access tokens, tenant settings and OIDC
# login transactions, and read only some columns of the tables it did compare. One
# mutant writes each table it left out, committed before a refusal: every token revoked
# (the briefed reviewer's mutant on PR #156), the other tenant's settings changed, the
# login transactions culled as a sign-in culls them. Two change a column it did not
# read in a table it did: every session's expiry, and every security event's detail.
_SQL159 = "        from sqlalchemy import text as sql159\n\n"
CASES += [
    (
        "snap159-tokens-revoked-before-the-no-membership-refusal",
        _AUTH58,
        _MEMBERSHIP_CHECK,
        "    if await tenancy.membership_of(session, principal.id) is None:\n"
        + _SQL159
        + "        await session.execute(\n"
        '            sql159("UPDATE personal_access_token SET revoked_at = now()")\n'
        "        )\n"
        "        await session.commit()\n"
        "        raise RecoveryError(NO_MEMBERSHIP)\n",
        _K121_RESET,
        (_SIC121 + "[asyncio-reset-none-principal-local-default]",),
    ),
    (
        "snap159-their-settings-changed-before-the-role-refusal",
        _OIDC58,
        _ROLE_CHECK,
        "        if caller is None or caller.role != Role.ADMINISTRATOR:\n"
        "            from sqlalchemy import text as sql159\n\n"
        "            await session.execute(\n"
        "                sql159(\n"
        "                    \"UPDATE tenant_settings SET asset_tag_prefix = 'X' \"\n"
        '                    "WHERE tenant_id IN (SELECT id FROM tenant WHERE NOT is_default)"\n'
        "                )\n"
        "            )\n"
        "            await session.commit()\n"
        "            raise auth_service.RecoveryError(NOT_AN_ADMINISTRATOR)\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-user-bound-local-default]",),
    ),
    (
        "snap159-logins-culled-before-the-another-refusal",
        _OIDC58,
        "            raise auth_service.RecoveryError(ANOTHER_ADMINISTRATOR_UNBOUND)\n",
        "            await session.execute(delete(OidcLogin))\n"
        "            await session.commit()\n"
        "            raise auth_service.RecoveryError(ANOTHER_ADMINISTRATOR_UNBOUND)\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-another-unbound-same-tenant-oidc-default]",),
    ),
    (
        "snap159-sessions-shortened-before-the-no-membership-refusal",
        _AUTH58,
        _MEMBERSHIP_CHECK,
        "    if await tenancy.membership_of(session, principal.id) is None:\n"
        "        await session.execute(update(SessionRow).values(expires_at=datetime.now(UTC)))\n"
        "        await session.commit()\n"
        "        raise RecoveryError(NO_MEMBERSHIP)\n",
        _K121_RESET,
        (_SIC121 + "[asyncio-reset-none-own-name-oidc-second]",),
    ),
    (
        "snap159-events-rewritten-before-the-role-refusal",
        _OIDC58,
        _ROLE_CHECK,
        "        if caller is None or caller.role != Role.ADMINISTRATOR:\n"
        "            from sqlalchemy import text as sql159\n\n"
        '            await session.execute(sql159("UPDATE security_event SET detail = NULL"))\n'
        "            await session.commit()\n"
        "            raise auth_service.RecoveryError(NOT_AN_ADMINISTRATOR)\n",
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-none-unbound-local-second]",),
    ),
]

# --- #127: a port is at most five digits as written, to every reader of every setting
# that holds one. Held by the host corpus in tests/test_ingress.py (the API and the web
# image's startup script over the same rows, `base-port-padded-80` the issue's first
# reproduction), by the origin tests beside it (the issue's second, and every accepted
# origin read alike by both guards' normalisers), and by the rows in
# tests/test_settings_errors.py that drive each setting at five digits and past them. One
# mutant for the bound on each side (its value, and measuring it after the zeros come
# off, which is the defect), for each setting that could skip it, for each reader a
# helper spells out, and for each new refusal quoting the port. PUBLIC_BASE_URL is judged
# twice, by `_port_is_valid` and by the grammar; the first speaks, so dropping the second
# alone is an equivalent mutant for a port, and only the first has a case.
_ROW127 = "tests/test_ingress.py::test_the_script_and_the_api_judge_every_host_alike"
_PAST127 = f"{_T61}test_a_port_past_five_digits_is_refused_by_the_port_rule"
_FIVE127 = f"{_T61}test_a_port_of_five_digits_is_accepted_and_read_alike"
_K_PAST127 = "port_past_five_digits"
_STRIP127 = 're.sub(r":0+(?=[0-9])", ":", {})'
CASES += [
    # -- the bound, on each side
    (
        "port127-api-max-digits",
        _HOSTS110,
        "MAX_PORT_DIGITS = 5",
        "MAX_PORT_DIGITS = 6",
        _K110,
        (f"{_ROW127}[hosts-port-000080]",),
    ),
    (
        "port127-api-zeros-stripped-first",
        _HOSTS110,
        " or len(text) > MAX_PORT_DIGITS:\n        return False\n"
        "    return 0 < int(text) <= 65535\n",
        ":\n        return False\n"
        '    digits = text.lstrip("0")\n'
        "    return 0 < len(digits) <= 5 and int(digits) <= 65535\n",
        _K110,
        (f"{_ROW127}[hosts-port-padded-80]",),
    ),
    (
        "port127-script-max-digits",
        _ENVSH,
        '[ "${#1}" -le 5 ]',
        '[ "${#1}" -le 6 ]',
        _K110,
        (f"{_ROW127}[bind-port-000080]",),
    ),
    (
        "port127-script-zeros-stripped-first",
        _ENVSH,
        '    [ "${#1}" -le 5 ] || return 1\n'
        '    serialbox_digits="${1#"${1%%[!0]*}"}"\n'
        '    [ -n "$serialbox_digits" ] && [ "$serialbox_digits" -le 65535 ]\n',
        '    serialbox_digits="${1#"${1%%[!0]*}"}"\n'
        '    [ -n "$serialbox_digits" ] && [ "${#serialbox_digits}" -le 5 ] && '
        '[ "$serialbox_digits" -le 65535 ]\n',
        _K110,
        (f"{_ROW127}[base-port-padded-80]",),
    ),
    # -- each setting that could skip it
    (
        "port127-hosts-zeros-stripped",
        _CONFIG61,
        'validate_host_pattern(entry, where=f"ALLOWED_HOSTS entry {n}"',
        "validate_host_pattern(" + _STRIP127.format("entry") + ', where=f"ALLOWED_HOSTS entry {n}"',
        _K110,
        (f"{_ROW127}[hosts-port-000080]",),
    ),
    (
        "port127-bind-zeros-stripped",
        _CONFIG61,
        'validate_host_pattern(value, where="WEB_BIND"',
        "validate_host_pattern(" + _STRIP127.format("value") + ', where="WEB_BIND"',
        _K110,
        (f"{_ROW127}[bind-port-000080]",),
    ),
    (
        "port127-base-url-port-unchecked",
        _CONFIG61,
        "        if not _port_is_valid(parsed):\n"
        '            raise ValueError("PUBLIC_BASE_URL has an invalid port")\n',
        "",
        _K_PAST127,
        (f"{_PAST127}[public_base_url-name-000080]",),
    ),
    (
        "port127-origins-zeros-stripped",
        _CONFIG61,
        '                authority, where=f"{where}\'s host", allow_wildcard=False, in_url=True\n',
        "                "
        + _STRIP127.format("authority")
        + ', where=f"{where}\'s host", allow_wildcard=False, in_url=True\n',
        "padded_port_in_allowed_origins or generated_origin_that_settings",
        (
            "tests/test_ingress.py::test_a_padded_port_in_allowed_origins_is_refused",
            "tests/test_ingress.py::test_every_generated_origin_that_settings_accepts_is_matched",
        ),
    ),
    (
        "port127-url-zeros-stripped",
        _CONFIG61,
        "    return not port or is_port(port)\n",
        '    return not port or is_port(port.lstrip("0") or "0")\n',
        _K_PAST127,
        (f"{_PAST127}[oidc_issuer-name-000080]",),
    ),
    (
        "port127-redirect-unchecked",
        _CONFIG61,
        '            if port and port != "*" and not is_port(port):\n',
        "            if False:\n",
        _K_PAST127,
        (f"{_PAST127}[mcp_oauth_allowed_redirect_uris-name-000080]",),
    ),
    (
        "port127-database-url-unchecked",
        _CONFIG61,
        "        if port and not is_port(port):\n",
        "        if False:\n",
        _K_PAST127,
        (f"{_PAST127}[database_url-name-000080]",),
    ),
    (
        "port127-postgres-port-unchecked",
        _CONFIG61,
        "        return _port_number(text, _POSTGRES_PORT_RULE)\n",
        "        return value\n",
        _K_PAST127,
        (f"{_PAST127}[postgres_port-name-000080]",),
    ),
    (
        "port127-web-port-unchecked",
        _CONFIG61,
        "        return _port_number(text, _WEB_PORT_RULE)\n",
        "        return int(text)\n",
        _K_PAST127,
        (f"{_PAST127}[web_port-name-000080]",),
    ),
    # `int()` reading the digits before the bound is judged: past 4,300 of them it
    # refuses in its own words, the count included.
    (
        "port127-int-before-bound",
        _CONFIG61,
        "    if not is_port(text):\n        raise ValueError(rule)\n    return int(text)\n",
        "    port = int(text)\n    if not is_port(text):\n        raise ValueError(rule)\n"
        "    return port\n",
        "parser_limit",
        (f"{_BOUNDARY61}[web-port-4301-digits]", f"{_BOUNDARY61}[postgres-port-4301-digits]"),
    ),
    # -- each reader a helper spells out, read otherwise
    (
        "port127-url-port-bracket-ignored",
        _CONFIG61,
        '(bracketed.partition("]")[2] if bracket else hostinfo).partition(":")',
        'hostinfo.partition(":")',
        "five_digits_is_accepted or the_url_port_is_the_text",
        (
            f"{_FIVE127}[oidc_issuer-v6-00080]",
            f"{_T61}test_the_url_port_is_the_text_urlsplit_converts",
        ),
    ),
    (
        "port127-redirect-bracket-port-dropped",
        _CONFIG61,
        '        return rest[1:] if rest.startswith(":") else None\n',
        "        return None\n",
        "port_past_five_digits or the_redirect_pattern_port_is_the_text",
        (
            f"{_PAST127}[mcp_oauth_allowed_redirect_uris-v6-000080]",
            f"{_T61}test_the_redirect_pattern_port_is_the_text_fastmcp_compares",
        ),
    ),
    # Read without its brackets, `[fd00::10]:000080` has `10]:000080` for a port, refused
    # either way: the five-digit row is the one the misreading breaks.
    (
        "port127-database-url-brackets-misread",
        _CONFIG61,
        "            (?P<host>\\[[^/\\?]+\\]|[^/:\\?]+)?\n",
        "            (?P<host>[^/:\\?]+)?\n",
        "five_digits_is_accepted or the_database_url_port_is_the_text",
        (
            f"{_FIVE127}[database_url-v6-00080]",
            f"{_T61}test_the_database_url_port_is_the_text_sqlalchemy_converts",
        ),
    ),
    # -- each new refusal quoting the port it refused
    (
        "port127-echo-redirect-port",
        _CONFIG61,
        'f"{where} has a port that is not * or a {PORT_RULE}")',
        'f"{where} has a port that is not * or a {PORT_RULE}: {port}")',
        _K_PAST127,
        (f"{_PAST127}[mcp_oauth_allowed_redirect_uris-name-000080]",),
    ),
    (
        "port127-echo-database-url-port",
        _CONFIG61,
        'f"DATABASE_URL has a port that is not a {PORT_RULE}")',
        'f"DATABASE_URL has a port that is not a {PORT_RULE}: {port}")',
        _K_PAST127,
        (f"{_PAST127}[database_url-name-000080]",),
    ),
]

# --- #142: a stored value Python cannot parse never stops a purge. Stored state is parsed
# in one place, `parse_stored`, by the three readers in the purge's own transaction: the
# attribution beside a grant's record (`oidc._attributions`), the whole stored value, when a
# purge holding a key opens a record (`state_value_opener`), and the payload of a pending
# code's id_token, which a start's sweep reads for its issuer (`oidc._code_issuer`). Each
# part of the catch is broken on its own, and each reader is made to read past it; every case
# names the run of each purge it reaches, so each purge is shown reading through the catch.
# A start in local mode with no key opens no record, so the record's reader names the two
# purges under another key and a start with nothing changed, which reads every grant. Only a
# start in OIDC mode reads a code's issuer, at the same issuer or at another.
_T142 = _T124 + "test_a_grant_whose_attribution_cannot_be_parsed_is_ended_with_no_tenant"
_T142_START = _T124 + "test_a_start_with_nothing_changed_ends_only_the_grant_it_cannot_parse"
_T142_CODE = _T124 + "test_a_code_whose_id_token_cannot_be_parsed_never_stops_the_start"
_UNREAD142 = (
    "rebind_under_another_key",
    "start_in_local_mode_without_a_key",
    "start_under_another_key",
)
_NUMBER142 = "a_number_past_the_digit_limit"
_NESTING142 = "a_nesting_past_the_parser_depth"
CASES += [
    (
        "unparse142-catch-without-value-error",
        _STATE124,
        "    except (ValueError, RecursionError):\n        return None\n",
        "    except RecursionError:\n        return None\n",
        "attribution_cannot_be_parsed and past_the_digit_limit",
        tuple(f"{_T142}[asyncio-{purge}-{_NUMBER142}]" for purge in _UNREAD142),
    ),
    (
        "unparse142-catch-without-recursion-error",
        _STATE124,
        "    except (ValueError, RecursionError):\n        return None\n",
        "    except ValueError:\n        return None\n",
        "attribution_cannot_be_parsed and nesting",
        tuple(f"{_T142}[asyncio-{purge}-{_NESTING142}]" for purge in _UNREAD142),
    ),
    (
        "unparse142-attribution-read-past-the-catch",
        _OIDC,
        "stored_attribution(parse_stored(stored))",
        'stored_attribution(__import__("json").loads(stored))',
        "attribution_cannot_be_parsed and past_the_digit_limit",
        tuple(f"{_T142}[asyncio-{purge}-{_NUMBER142}]" for purge in _UNREAD142),
    ),
    (
        "unparse142-record-read-past-the-catch",
        _STATE124,
        "        value = parse_stored(stored)\n",
        "        try:\n"
        "            value = json.loads(stored)\n"
        "        except ValueError:\n"
        "            return None\n",
        "nesting and (attribution_cannot_be_parsed or nothing_changed)",
        (
            f"{_T142}[asyncio-rebind_under_another_key-{_NESTING142}]",
            f"{_T142}[asyncio-start_under_another_key-{_NESTING142}]",
            f"{_T142_START}[asyncio-{_NESTING142}]",
        ),
    ),
    (
        "unparse142-code-issuer-read-past-the-catch",
        _OIDC,
        "    claims = parse_stored(decoded)\n",
        "    try:\n"
        '        claims = __import__("json").loads(decoded)\n'
        "    except ValueError:\n"
        "        return None\n",
        "id_token_cannot_be_parsed and nesting",
        (
            f"{_T142_CODE}[asyncio-nothing_changed-{_NESTING142}]",
            f"{_T142_CODE}[asyncio-at_another_issuer-{_NESTING142}]",
        ),
    ),
]

# --- #170: the suite migrates and empties the database `tests/conftest.py` chose, and no
# other. The guard at the session's start refuses a query option on either URL, compares
# the chosen name with the configured one as Postgres reads a name, and the engine's URL,
# the sessions' bind and Alembic's with the chosen URL; the cleanup's guard compares the
# engine and the bind again, in a sentence of its own; the test database is created from
# the chosen URL, never the environment. Then each connection is asked which database it
# reached, before migrating and before the cleanup's first delete: a URL can name the
# chosen database while `connect_args` sends its connections elsewhere. Each part is
# broken on its own.
# The tests run sessions of their own on a throwaway stand-in for the configured database,
# so a mutant that gets past the guard changes only that.
_CONFTEST170 = ROOT / "tests/conftest.py"
_T170 = "tests/test_suite_database.py::"
_CACHED170 = _T170 + "test_a_session_whose_settings_were_cached_first_changes_no_database"
_NAMED170 = _T170 + "test_a_test_database_url_naming_the_configured_database_changes_nothing"
_CUT170 = _T170 + "test_a_name_postgres_cuts_to_the_configured_database_changes_nothing"
_ENGINE170 = _T170 + "test_an_engine_on_another_database_is_refused"
_OPTION170 = _T170 + "test_a_test_database_url_with_a_query_option_changes_nothing"
_REBUILT170 = (
    _T170 + "test_an_engine_rebuilt_during_a_test_is_refused_before_the_tables_are_cleaned"
)
CASES += [
    (
        "guard170-migrations-unguarded",
        _CONFTEST170,
        "    refuse_another_database()\n",
        "",
        "suite_database and (cached_first or naming_the_configured)",
        (
            f"{_CACHED170}[tests.oidc_fake-test_database_url]",
            f"{_CACHED170}[app.main-no_test_database_url]",
            f"{_NAMED170}[as_configured]",
        ),
    ),
    (
        "guard170-configured-name-unchecked",
        _CONFTEST170,
        "    if as_postgres_reads(_CHOSEN_URL.database) == as_postgres_reads("
        "_configured_url.database):\n",
        "    if False:\n",
        "suite_database and naming_the_configured",
        (f"{_NAMED170}[as_configured]", f"{_NAMED170}[host_spelled_otherwise]"),
    ),
    (
        "guard170-name-compared-as-text",
        _CONFTEST170,
        '    return name.encode()[:_NAME_BYTES].decode(errors="ignore")\n',
        "    return name\n",
        "suite_database and postgres_cuts",
        (
            f"{_CUT170}[no_test_database_url-63_byte_name]",
            f"{_CUT170}[test_database_url_past_63_bytes-63_byte_name]",
        ),
    ),
    (
        "guard170-engine-taken-on-trust",
        _CONFTEST170,
        "    resolved = _engine_urls()\n",
        "    resolved = {_CHOSEN_URL}\n",
        "suite_database and engine_on_another",
        (_ENGINE170,),
    ),
    (
        "guard170-bind-unchecked",
        _CONFTEST170,
        '    return {get_engine().url, get_sessionmaker().kw["bind"].url}\n',
        "    return {get_engine().url}\n",
        "suite_database and sessions_bound",
        (_T170 + "test_sessions_bound_to_another_database_are_refused",),
    ),
    (
        "guard170-alembic-unchecked",
        _CONFTEST170,
        "    resolved.add(_alembic_url())\n",
        "",
        "suite_database and alembic_resolving",
        (_T170 + "test_alembic_resolving_another_database_is_refused",),
    ),
    (
        "guard170-cleanup-unguarded",
        _CONFTEST170,
        "    refuse_a_moved_engine()\n",
        "",
        "suite_database and rebuilt_during",
        (_REBUILT170,),
    ),
    (
        "guard170-cleanup-says-before-migrating",
        _CONFTEST170,
        "        pytest.exit(ENGINE_MOVED_SINCE, returncode=REFUSED)\n",
        "        pytest.exit(SETTINGS_CACHED_FIRST, returncode=REFUSED)\n",
        "suite_database and rebuilt_during",
        (_REBUILT170,),
    ),
    (
        "guard170-lookup-reads-the-environment",
        _CONFTEST170,
        "    url = _CHOSEN_URL\n",
        '    url = make_url(os.environ["DATABASE_URL"])\n',
        "suite_database and whatever_the_environment",
        (_T170 + "test_the_test_database_is_the_one_chosen_whatever_the_environment_says_later",),
    ),
    (
        "guard170-chosen-option-unchecked",
        _CONFTEST170,
        "    if _CHOSEN_URL.query or _configured_url.query:\n",
        "    if _configured_url.query:\n",
        "suite_database and test_database_url_with_a_query",
        tuple(f"{_OPTION170}[{option}]" for option in ("ssl", "target_session_attrs")),
    ),
    (
        "guard170-configured-option-unchecked",
        _CONFTEST170,
        "    if _CHOSEN_URL.query or _configured_url.query:\n",
        "    if _CHOSEN_URL.query:\n",
        "suite_database and configured_url_with_a_query",
        (_T170 + "test_a_configured_url_with_a_query_option_changes_nothing",),
    ),
    # The connection itself is asked where it is, at each place the guard asks it: the
    # engine's and a session's before migrating, each connection Alembic opens, and the
    # cleanup's session before its first delete. Each row steers one of them with
    # `connect_args` under the chosen URL (briefed round 2's construction). The function is
    # asked by its `pg_catalog` name: a shadow ahead of it on a `search_path` a connection
    # argument sets answers otherwise (briefed round 3's construction).
    (
        "guard170-engine-connection-unchecked",
        _CONFTEST170,
        "    if not _reaches_the_chosen(engine_reaches):\n",
        "    if False:\n",
        "suite_database and engine_steered",
        (_T170 + "test_an_engine_steered_by_connection_arguments_is_refused",),
    ),
    (
        "guard170-session-connection-unchecked",
        _CONFTEST170,
        "    if not _reaches_the_chosen(session_reaches):\n",
        "    if False:\n",
        "suite_database and sessions_steered_by",
        (_T170 + "test_sessions_steered_by_connection_arguments_are_refused",),
    ),
    (
        "guard170-alembic-connection-unchecked",
        _CONFTEST170,
        "    if not _reaches_the_chosen(name):\n",
        "    if False:\n",
        "suite_database and alembic_steered",
        (_T170 + "test_alembic_steered_by_connection_arguments_is_refused",),
    ),
    (
        "guard170-identity-unqualified",
        _CONFTEST170,
        '_CONNECTED_TO = "SELECT pg_catalog.current_database()"\n',
        '_CONNECTED_TO = "SELECT current_database()"\n',
        "suite_database and shadows_the_identity_function",
        (
            _T170
            + "test_sessions_steered_to_a_database_that_shadows_the_identity_function_are_refused",
        ),
    ),
    (
        "guard170-cleanup-connection-unchecked",
        _CONFTEST170,
        "        if not _reaches_the_chosen(await session.scalar(text(_CONNECTED_TO))):\n",
        "        if False:\n",
        "suite_database and steered_during",
        (_T170 + "test_sessions_steered_during_a_test_are_refused_before_the_tables_are_cleaned",),
    ),
]

# --- #178: a process a test starts with an environment it assembled reaches the suite's
# own database, never the configured one. The settings-refusal rows that blank
# DATABASE_URL have their child assemble a URL from POSTGRES_*, so each child is given the
# chosen database's name (the control: given none, the `migrate` row is stopped before it
# runs, by the assertion made of its environment). And the helper that reads an
# environment as a process does, each way a process finds its database broken on its own.
_ROWS178 = ROOT / "tests/test_settings_errors.py"
_CHILD178 = ROOT / "tests/child_database.py"
_T178 = "tests/test_settings_errors.py::"
_HANDED178 = _T178 + "test_a_child_is_handed_a_database_of_the_suites_own"
_REACH178 = "tests/test_child_database.py::test_what_a_process_may_reach"
_K178 = "what_a_process_may_reach or read_as_postgres_reads or reaches_nothing"
CASES += [
    (
        "child178-postgres-db-not-given",
        _ROWS178,
        '    env |= {"POSTGRES_DB": CHOSEN} | overrides\n',
        "    env |= overrides\n",
        "handed_a_database_of_the_suites_own or (prints_the_key and postgres)",
        (
            f"{_HANDED178}[process-postgres-host-encoded-dsn]",
            f"{_HANDED178}[start-refusal-postgres-host-port]",
            f"{_HANDED178}[start-refusal-postgres-host-brackets]",
            f"{_HANDED178}[start-credential-postgres-host-userinfo]",
            _T178 + "test_no_process_that_reads_settings_prints_the_key"
            "[postgres-host-encoded-dsn-migrate]",
        ),
    ),
    (
        "child178-left-out-read-as-chosen",
        _CHILD178,
        '    if "DATABASE_URL" not in env:\n'
        "        return as_postgres_reads(_configured_url.database)\n",
        '    if "DATABASE_URL" not in env:\n        return as_postgres_reads(CHOSEN)\n',
        _K178,
        (f"{_REACH178}[no-database-url]", f"{_REACH178}[no-database-url-postgres-db-given]"),
    ),
    (
        "child178-blank-read-as-chosen",
        _CHILD178,
        "            return as_postgres_reads(_CONFIGURED_SETTINGS.postgres_db)\n",
        "            return as_postgres_reads(CHOSEN)\n",
        _K178,
        (f"{_REACH178}[blank-no-postgres-db]",),
    ),
    (
        "child178-postgres-db-ignored",
        _CHILD178,
        '        return _named(env["POSTGRES_DB"], user, env)\n',
        "        return _named(CHOSEN, user, env)\n",
        _K178,
        (f"{_REACH178}[blank-configured-postgres-db]",),
    ),
    (
        "child178-unreadable-taken-as-configured",
        _CHILD178,
        "    except (ArgumentError, ValueError):\n        return None\n",
        "    except (ArgumentError, ValueError):\n"
        "        return as_postgres_reads(_configured_url.database)\n",
        _K178,
        (f"{_REACH178}[unreadable]", f"{_REACH178}[unreadable-port]"),
    ),
    (
        "child178-query-ignored",
        _CHILD178,
        "    if url.query:\n",
        "    if False:\n",
        _K178,
        (f"{_REACH178}[query-option]", f"{_REACH178}[query-option-harmless-looking]"),
    ),
    (
        "child178-default-database-ignored",
        _CHILD178,
        '    name = database or env.get("PGDATABASE") or user or env.get("PGUSER")\n',
        "    name = database\n",
        _K178,
        (
            f"{_REACH178}[blank-empty-postgres-db-other-user]",
            f"{_REACH178}[url-no-database-other-user]",
        ),
    ),
    (
        "child178-pgdatabase-ignored",
        _CHILD178,
        '    name = database or env.get("PGDATABASE") or user or env.get("PGUSER")\n',
        '    name = database or user or env.get("PGUSER")\n',
        _K178,
        (
            f"{_REACH178}[blank-empty-postgres-db-pgdatabase]",
            f"{_REACH178}[url-no-database-pgdatabase]",
        ),
    ),
    (
        "child178-name-compared-as-text",
        _CHILD178,
        "    return as_postgres_reads(name) if name else",
        "    return name if name else",
        _K178,
        ("tests/test_child_database.py::test_a_name_is_read_as_postgres_reads_it",),
    ),
]

# --- #143: what a grant's attribution is believed for. An attribution of the shape written
# naming a tenant that does not exist is none, so its ending says `tenant=unknown` and the
# purge completes (the check dropped: the event's foreign key fails and every purge that
# cannot read the record rolls back). And a record the purge reads is believed over what
# its row stores beside it, tenant and client each (the control: either taken from the
# attribution instead, which the rows rewritten to name the other grant's tenant or client
# show). The shared existence check also owes a kill by every proxy ending
# with a missing stored tenant (#177).
_PROXY177 = "tests/test_mcp_oauth_unreadable.py::test_proxy_holds_the_ending_tenant_through_insert"
_ACTIONS177 = ("use", "refresh", "revoke_access_token", "revoke_refresh_token")
_T143_CONTROL = _T124 + "test_a_record_the_purge_reads_is_believed_over_its_rows_attribution"
_READ143 = ("rebind_purge", "start_in_local_mode", "start_at_another_issuer")
CASES += [
    (
        "claim143-tenant-unchecked",
        _OIDC,
        "tenant_id = candidate if candidate in existing else None",
        "tenant_id = candidate",
        "(no_attribution and does_not_exist) or (proxy_holds_the_ending and gone)",
        tuple(f"{_T124_NONE}[asyncio-{purge}-a_tenant_that_does_not_exist]" for purge in _UNREAD142)
        + tuple(f"{_PROXY177}[asyncio-{action}-gone]" for action in _ACTIONS177),
    ),
    (
        "claim143-attribution-tenant-over-record",
        _OIDC,
        "        if tenant_id is None and stored is not None:\n",
        "        if stored is not None:\n",
        "believed_over and (tenants_id or both)",
        tuple(
            f"{_T143_CONTROL}[asyncio-{purge}-{rewritten}]"
            for purge in _READ143
            for rewritten in ("another_tenants_id", "both")
        ),
    ),
    (
        "claim143-attribution-client-over-record",
        _OIDC,
        '            client = audit.external_reference(str(record.get("client_id") or ""))\n',
        "            client = stored.client if stored else "
        'audit.external_reference(str(record.get("client_id") or ""))\n',
        "believed_over and (clients_fingerprint or both)",
        tuple(
            f"{_T143_CONTROL}[asyncio-{purge}-{rewritten}]"
            for purge in _READ143
            for rewritten in ("another_clients_fingerprint", "both")
        ),
    ),
]

# --- #160: `rebind-oidc` naming no principal, on an instance where nobody holds a
# binding, refuses under the write gate and before anything is written. Held by
# tests/test_sign_in_changes.py: the matrix of instance states in both modes, compared
# whole before and after (`RECOVERY_TABLES`), the command as its own process, and the
# rule-18 test of the read under the gate. One case drops the refusal (the command then
# signs every browser out and purges every grant, as before #160). Three write one thing
# and commit it before refusing: every session revoked, every grant purged, a rebind's
# security event for an ending that did not happen. One quotes the instance's issuer in
# the sentence. One reads who is bound before taking the gate, which it then takes.
_T160 = _SIC + "test_a_rebind_naming_no_principal_refuses_where_nobody_is_bound"
_K160 = "sign_in_changes and naming_no_principal"
_NOBODY_REFUSAL = (
    "        if not bound:\n            raise auth_service.RecoveryError(NOBODY_BOUND)\n"
)
_WHO_IS_BOUND = (
    "    if principal_id is not None:\n"
    "        target = await session.get(PrincipalRecord, principal_id, with_for_update=True)\n"
    "        if target is None:\n"
    "            raise auth_service.RecoveryError(auth_service.NO_SUCH_PRINCIPAL)\n"
    "    else:\n"
    "        bound = list(\n"
    "            (\n"
    "                await session.execute(\n"
    "                    select(PrincipalRecord)\n"
    "                    .where(PrincipalRecord.oidc_subject.is_not(None))\n"
    "                    .with_for_update()\n"
    "                )\n"
    "            ).scalars()\n"
    "        )\n"
    "        if len(bound) > 1:\n"
    "            raise auth_service.RecoveryError(\n"
    '                "more than one principal holds an OIDC binding; name the one to rebind "\n'
    '                "with --principal (`list-principals` shows them)"\n'
    "            )\n"
)
CASES += [
    (
        "nobody160-refusal-gone",
        _OIDC,
        _NOBODY_REFUSAL,
        "",
        _K160,
        (f"{_T160}[asyncio-empty-local]", f"{_T160}[asyncio-populated-oidc]"),
    ),
    (
        "nobody160-sessions-revoked-before-the-refusal",
        _OIDC,
        _NOBODY_REFUSAL,
        "        if not bound:\n"
        "            await auth_service.revoke_all_sessions(\n"
        "                session, target='recovery rebind-oidc', of_principal=None\n"
        "            )\n"
        "            await session.commit()\n"
        "            raise auth_service.RecoveryError(NOBODY_BOUND)\n",
        _K160,
        (f"{_T160}[asyncio-users-only-local]",),
    ),
    (
        "nobody160-grants-purged-before-the-refusal",
        _OIDC,
        _NOBODY_REFUSAL,
        "        if not bound:\n"
        + _PURGED_AND_COMMITTED
        + "            raise auth_service.RecoveryError(NOBODY_BOUND)\n",
        _K160,
        (f"{_T160}[asyncio-populated-oidc]",),
    ),
    (
        "nobody160-rebind-event-before-the-refusal",
        _OIDC,
        _NOBODY_REFUSAL,
        "        if not bound:\n"
        "            await audit.record_event(\n"
        "                session, audit.OIDC_REBIND, principal=internal(),\n"
        "                target='recovery rebind-oidc', detail='principal=none',\n"
        "                client_address='host',\n"
        "            )\n"
        "            await session.commit()\n"
        "            raise auth_service.RecoveryError(NOBODY_BOUND)\n",
        _K160,
        (f"{_T160}[asyncio-empty-local]",),
    ),
    (
        "nobody160-refusal-quotes-the-issuer",
        _OIDC,
        "            raise auth_service.RecoveryError(NOBODY_BOUND)\n",
        '            raise auth_service.RecoveryError(f"{NOBODY_BOUND}: {settings.oidc_issuer}")\n',
        _K160,
        (_SIC + "test_a_rebind_naming_no_principal_refuses_as_its_own_process[asyncio-oidc]",),
    ),
    (
        "nobody160-who-is-bound-read-before-the-gate",
        _OIDC,
        "    await acquire_write_gate(session)\n" + _WHO_IS_BOUND + _NOBODY_REFUSAL,
        _WHO_IS_BOUND + "        await acquire_write_gate(session)\n" + _NOBODY_REFUSAL,
        _K160,
        (_SIC + "test_a_rebind_naming_no_principal_reads_who_is_bound_under_the_write_gate",),
    ),
]

# --- #187: `rebind-oidc --principal` naming a principal that holds no binding refuses in
# the server's sentence, before anything is written, under the write gate, and after
# #121's two refusals. Held by tests/test_sign_in_changes.py: #187's matrix, its caller
# that catches the refusal and commits, its rule-18 test of the read under the gate, and
# #121's refusal rows that pin which sentence speaks first. One case drops the refusal
# (the command then ends the named administrator's sessions and every grant, as before
# #187). Three write one thing and commit it before refusing: its sessions revoked, every
# grant purged, a rebind's security event for an ending that did not happen. One revokes
# the sessions and refuses without committing, which only a caller that commits after
# the refusal sees. One quotes the principal's id. Two move the refusal ahead of #121's
# role check and of its other-administrator check. One reads the named principal before
# taking the gate, which it then takes, and never reads it again.
_T187 = _SIC + "test_a_rebind_naming_an_administrator_with_no_binding_refuses"
_T187_CALLER = _SIC + "test_a_rebind_refused_for_no_binding_leaves_its_caller_nothing_to_commit"
_T187_GATE = _SIC + "test_a_rebind_naming_a_principal_reads_its_binding_under_the_write_gate"
_K187 = "sign_in_changes and (no_binding or reads_its_binding)"
_NOT_BOUND_REFUSAL = (
    "        if target.oidc_subject is None:\n"
    "            raise auth_service.RecoveryError(NOT_BOUND)\n"
)
_ANOTHER_CHECK = (
    "        if settings.auth_mode == AuthMode.OIDC and any(\n" + _OTHERS_COUNTED + "        ):\n"
    "            raise auth_service.RecoveryError(ANOTHER_ADMINISTRATOR_UNBOUND)\n"
)
_NAMED_READ = (
    "    await acquire_write_gate(session)\n"
    "    if principal_id is not None:\n"
    "        target = await session.get(PrincipalRecord, principal_id, with_for_update=True)\n"
)
CASES += [
    (
        "unbound187-refusal-gone",
        _OIDC,
        _NOT_BOUND_REFUSAL,
        "",
        _K187,
        (f"{_T187}[asyncio-alone-local]", f"{_T187}[asyncio-populated-their-administrator-oidc]"),
    ),
    (
        "unbound187-sessions-revoked-before-the-refusal",
        _OIDC,
        _NOT_BOUND_REFUSAL,
        "        if target.oidc_subject is None:\n"
        "            await auth_service.revoke_all_sessions(\n"
        "                session, target='recovery rebind-oidc', of_principal=target.id\n"
        "            )\n"
        "            await session.commit()\n"
        "            raise auth_service.RecoveryError(NOT_BOUND)\n",
        _K187,
        (f"{_T187}[asyncio-alone-local]",),
    ),
    (
        "unbound187-grants-purged-before-the-refusal",
        _OIDC,
        _NOT_BOUND_REFUSAL,
        "        if target.oidc_subject is None:\n"
        + _PURGED_AND_COMMITTED
        + "            raise auth_service.RecoveryError(NOT_BOUND)\n",
        _K187,
        (f"{_T187}[asyncio-populated-their-administrator-oidc]",),
    ),
    (
        "unbound187-rebind-event-before-the-refusal",
        _OIDC,
        _NOT_BOUND_REFUSAL,
        "        if target.oidc_subject is None:\n"
        "            await audit.record_event(\n"
        "                session, audit.OIDC_REBIND, principal=internal(),\n"
        "                target='recovery rebind-oidc', detail=f'principal={target.id}',\n"
        "                client_address='host',\n"
        "            )\n"
        "            await session.commit()\n"
        "            raise auth_service.RecoveryError(NOT_BOUND)\n",
        _K187,
        (f"{_T187}[asyncio-alone-oidc]",),
    ),
    (
        "unbound187-sessions-revoked-uncommitted-before-the-refusal",
        _OIDC,
        _NOT_BOUND_REFUSAL,
        "        if target.oidc_subject is None:\n"
        "            await auth_service.revoke_all_sessions(\n"
        "                session, target='recovery rebind-oidc', of_principal=target.id\n"
        "            )\n"
        "            raise auth_service.RecoveryError(NOT_BOUND)\n",
        _K187,
        (f"{_T187_CALLER}[asyncio-local]",),
    ),
    (
        "unbound187-refusal-quotes-the-principal",
        _OIDC,
        "            raise auth_service.RecoveryError(NOT_BOUND)\n",
        '            raise auth_service.RecoveryError(f"{NOT_BOUND}: {target.id}")\n',
        _K187,
        (f"{_T187}[asyncio-beside-a-bound-one-local]",),
    ),
    # Which sentence speaks: #187's ahead of #121's role check, and of its
    # other-administrator check.
    (
        "unbound187-refusal-before-the-role-check",
        _OIDC,
        _ROLE_CHECK + _ANOTHER_CHECK + _NOT_BOUND_REFUSAL,
        _NOT_BOUND_REFUSAL + _ROLE_CHECK + _ANOTHER_CHECK,
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-user-unbound-local-default]",),
    ),
    (
        "unbound187-refusal-before-the-another-check",
        _OIDC,
        _ROLE_CHECK + _ANOTHER_CHECK + _NOT_BOUND_REFUSAL,
        _ROLE_CHECK + _NOT_BOUND_REFUSAL + _ANOTHER_CHECK,
        _K121_REBIND,
        (_SIC121 + "[asyncio-rebind-unbound-another-unbound-oidc-default]",),
    ),
    # The named principal read before the gate, with no lock, and not read again after.
    (
        "unbound187-binding-read-before-the-gate",
        _OIDC,
        _NAMED_READ,
        "    if principal_id is not None:\n"
        "        target = await session.get(PrincipalRecord, principal_id)\n"
        "    await acquire_write_gate(session)\n"
        "    if principal_id is not None:\n",
        _K187,
        (f"{_T187_GATE}[asyncio-binds-oidc]", f"{_T187_GATE}[asyncio-unbinds-oidc]"),
    ),
]

# --- #149: the api's own start writes a refusal of its settings as its text, held by
# `tests/test_settings_errors.py` (the shipped command over every refusal row) and
# `tests/test_outside_logging.py` (the hook in process, and the controls: a
# `ValidationError` the start did not raise, an import that fails before it). Each case
# breaks one part: the hand-over at the start, the hook's recognition of the object, its
# rendering, and the one record.
_T149 = _T61 + "test_the_api_start_"
_K149 = (
    "api_start or held_refusal or same_text or only_a_validation_error_is_held "
    "or start_did_not_raise or import_that_fails_inside or handed_no_exception"
)
_ISSUE149 = ("not-a-cidr", "mapped")
CASES += [
    # The start never hands its refusal over: the hook masks it, as before #149.
    (
        "start149-not-held",
        ROOT / "app/main.py",
        "    hold_settings_refusal(refused)\n    raise\n",
        "    raise\n",
        _K149,
        tuple(f"{_T149}names_the_entry_and_its_rule[{row}]" for row in _ISSUE149),
    ),
    # The settings are built inside `create_app`, after nothing holds them: the same.
    (
        "start149-built-in-the-app",
        ROOT / "app/main.py",
        "try:\n    get_settings()\nexcept ValidationError as refused:\n"
        "    hold_settings_refusal(refused)\n    raise\n",
        "",
        _K149,
        tuple(f"{_T149}writes_the_refusal_migrate_prints[issue-{row}]" for row in _ISSUE149),
    ),
    # Recognition by type: any `ValidationError` nothing caught is shown, a library's or a
    # model's whose refusal quotes the caller's text.
    (
        "start149-any-validation-error",
        _HYGIENE,
        "        if exc_value is not None and exc_value is _settings_refusal:\n",
        "        if isinstance(exc_value, ValidationError):\n",
        _K149,
        (
            _OUTSIDE + "test_a_validation_error_the_start_did_not_raise_keeps_no_message"
            "[another model]",
            _OUTSIDE + "test_an_import_that_fails_inside_app_main_keeps_frames_and_type"
            "[library settings]",
        ),
    ),
    # Recognition by model: any refusal of `Settings`, wherever it was raised.
    (
        "start149-any-settings-refusal",
        _HYGIENE,
        "        if exc_value is not None and exc_value is _settings_refusal:\n",
        "        if isinstance(exc_value, ValidationError) and exc_value.title == 'Settings':\n",
        _K149,
        (
            _OUTSIDE + "test_a_validation_error_the_start_did_not_raise_keeps_no_message"
            "[settings refused elsewhere]",
            _OUTSIDE + "test_a_refusal_with_the_same_text_is_not_the_held_one",
        ),
    ),
    # Recognition by text: a refusal that reads like the held one is shown.
    (
        "start149-same-text",
        _HYGIENE,
        "        if exc_value is not None and exc_value is _settings_refusal:\n",
        "        if exc_value is not None and str(exc_value) == str(_settings_refusal):\n",
        _K149,
        (_OUTSIDE + "test_a_refusal_with_the_same_text_is_not_the_held_one",),
    ),
    # The control: every exception nothing caught is written as its text.
    (
        "start149-any-exception",
        _HYGIENE,
        "        if exc_value is not None and exc_value is _settings_refusal:\n",
        "        if exc_value is not None:\n",
        _K149,
        (
            _OUTSIDE + "test_an_import_that_fails_inside_app_main_keeps_frames_and_type"
            "[app module]",
            _OUTSIDE + "test_a_validation_error_the_start_did_not_raise_keeps_no_message"
            "[another model]",
        ),
    ),
    # A hook handed no exception reads as the held refusal while none is held.
    (
        "start149-none-is-held",
        _HYGIENE,
        "        if exc_value is not None and exc_value is _settings_refusal:\n",
        "        if exc_value is _settings_refusal:\n",
        _K149,
        (_OUTSIDE + "test_a_hook_handed_no_exception_names_its_type",),
    ),
    # Anything handed over is held, not only a `ValidationError`.
    (
        "start149-hold-anything",
        _HYGIENE,
        "    if isinstance(refused, ValidationError):\n        _settings_refusal = refused\n",
        "    _settings_refusal = refused\n",
        _K149,
        (_OUTSIDE + "test_only_a_validation_error_is_held",),
    ),
    # The rendering: pydantic's errors with their input, in place of the refusal's text.
    (
        "start149-render-errors-with-input",
        _HYGIENE,
        "            _process_log.error(SETTINGS_REFUSED, str(exc_value))\n",
        "            _process_log.error(SETTINGS_REFUSED, str(exc_value.errors()))\n",
        _K149,
        tuple(
            f"{_T149}names_the_setting_and_quotes_nothing[credential-{row}]"
            for row in ("public-base-url-user-password", "trusted-proxies-zone")
        ),
    ),
    # The rendering: the sentence alone, without the refusal's text.
    (
        "start149-render-sentence-alone",
        _HYGIENE,
        "            _process_log.error(SETTINGS_REFUSED, str(exc_value))\n",
        "            _process_log.error(SETTINGS_REFUSED, '')\n",
        _K149,
        tuple(f"{_T149}names_the_entry_and_its_rule[{row}]" for row in _ISSUE149),
    ),
    # The rendering: the refusal's frames and type with its message withheld.
    (
        "start149-render-withheld",
        _HYGIENE,
        "            _process_log.error(SETTINGS_REFUSED, str(exc_value))\n",
        "            _process_log.error(SETTINGS_REFUSED, '', exc_info=exc_value)\n",
        _K149,
        (_OUTSIDE + "test_the_held_refusal_is_its_own_text_in_one_record",),
    ),
    # Two records: the uncaught-exception record as well as the refusal's.
    (
        "start149-two-records",
        _HYGIENE,
        "            _process_log.error(SETTINGS_REFUSED, str(exc_value))\n",
        "            _process_log.error(SETTINGS_REFUSED, str(exc_value))\n"
        "            _report(UNCAUGHT, (), exc_type, exc_value, tb)\n",
        _K149,
        (
            f"{_T149}writes_the_refusal_migrate_prints[issue-mapped]",
            _OUTSIDE + "test_the_held_refusal_is_its_own_text_in_one_record",
        ),
    ),
]

# --- #174: the api's start shows a refusal pydantic raises itself, held by the
# `native-` rows of `START_ROWS` in `tests/test_settings_errors.py`: a setting of the
# wrong type alone, and beside a validator's refusal in either order. Each case shows the
# refusal only when its errors are the validators' (`value_error`), in each of the three
# places that decide it: the hook's recognition, the hand-over at the start, and the hold.
# Before #174 every row was a validator's, and each of these passed the whole file. #211
# made AUDIT_RETENTION_DAYS's three rows the retention rules' and gave the cases a count
# and a fraction written as SERIALBOX_BUNDLED_INGRESS in their place.
_N174 = _T149 + "names_the_setting_and_quotes_nothing"
_W174 = _T149 + "writes_the_refusal_migrate_prints"
_K174 = "api_start"
_RECOGNISED174 = "        if exc_value is not None and exc_value is _settings_refusal:\n"
CASES += [
    # Every error a validator's: a mistyped number, alone or beside a rule, is masked.
    (
        "start174-only-value-errors",
        _HYGIENE,
        _RECOGNISED174,
        "        if exc_value is not None and exc_value is _settings_refusal"
        " and all(e['type'] == 'value_error' for e in exc_value.errors()):\n",
        _K174,
        (
            f"{_N174}[native-bundled-ingress-a-count]",
            f"{_N174}[native-bundled-ingress-fractional]",
            f"{_N174}[native-bundled-ingress-not-a-boolean]",
            f"{_N174}[native-mixed-validator-first]",
            f"{_W174}[native-mixed-validator-first]",
        ),
    ),
    # The first error a validator's: the row with pydantic's first is masked, and the one
    # with a validator's first is not, so only `native-mixed-native-first` of the mixed.
    (
        "start174-first-a-value-error",
        _HYGIENE,
        _RECOGNISED174,
        "        if exc_value is not None and exc_value is _settings_refusal"
        " and exc_value.errors()[0]['type'] == 'value_error':\n",
        _K174,
        (
            f"{_N174}[native-mixed-native-first]",
            f"{_W174}[native-mixed-native-first]",
            f"{_N174}[native-bundled-ingress-fractional]",
        ),
    ),
    # Any error a validator's: both mixed rows are shown, the rows of pydantic's alone
    # are masked.
    (
        "start174-any-a-value-error",
        _HYGIENE,
        _RECOGNISED174,
        "        if exc_value is not None and exc_value is _settings_refusal"
        " and any(e['type'] == 'value_error' for e in exc_value.errors()):\n",
        _K174,
        (
            f"{_N174}[native-bundled-ingress-a-count]",
            f"{_W174}[native-bundled-ingress-not-a-boolean]",
        ),
    ),
    # The start hands over only a refusal that is every error a validator's.
    (
        "start174-handed-only-value-errors",
        ROOT / "app/main.py",
        "    hold_settings_refusal(refused)\n    raise\n",
        "    if all(e['type'] == 'value_error' for e in refused.errors()):\n"
        "        hold_settings_refusal(refused)\n    raise\n",
        _K174,
        (f"{_N174}[native-mixed-validator-first]", f"{_W174}[native-bundled-ingress-fractional]"),
    ),
    # The hold keeps only such a refusal.
    (
        "start174-held-only-value-errors",
        _HYGIENE,
        "    if isinstance(refused, ValidationError):\n        _settings_refusal = refused\n",
        "    if isinstance(refused, ValidationError) and all(\n"
        "        e['type'] == 'value_error' for e in refused.errors()\n"
        "    ):\n        _settings_refusal = refused\n",
        _K174,
        (f"{_N174}[native-mixed-validator-first]", f"{_N174}[native-mixed-native-first]"),
    ),
]


# --- #150: a dotted 255.255.255.255 is no hop to nginx, and so none to the API. Held by the
# rows in tests/test_ingress.py whose expected clients are nginx's, measured in the built
# web image, and by the refused request's stored address and refusal-budget key. Each
# case breaks one part: the refusal, what it reads (a dot in the hop, the last 32 bits,
# whatever the address above them), the parsed hop carried into the membership test, and
# the grammar kept to X-Forwarded-For's hops (the raw peer and the bundled header are
# read whole and spelled as nginx spells them, which #150 parted from a hop's spelling).
_RESOLVES150 = _T117 + "test_a_broadcast_hop_resolves_to_the_client_nginx_resolves_it_to"
_PEER150 = _T117 + "test_a_raw_peer_is_read_whole_whatever_its_last_32_bits"
_BUNDLED150 = _T117 + "test_the_bundled_header_keeps_a_broadcast_client_nginx_wrote"
_STORED150 = _T117 + "test_a_refused_requests_audit_row_and_budget_key_are_nginxs_client"
_KEYED150 = _T117 + "test_the_rate_limit_address_for_a_broadcast_hop_is_nginxs_client"
_K150 = (
    "broadcast or last_32_bits or budget_key or nginx_resolves_it_to or spelled_as_nginx "
    "or keeps_nginxs_spelling"
)
_REFUSAL150 = '    if "." in value and int(ip) & _DOTTED_ALL_ONES == _DOTTED_ALL_ONES:\n'
CASES += [
    # The refusal gone: the API reads a dotted 255.255.255.255 as an address, as `main` did.
    (
        "map150-dotted-broadcast-read",
        _INGRESS117,
        _REFUSAL150,
        "    if False:\n",
        _K150,
        (
            f"{_RESOLVES150}[chain-of-two-loopback-dotted-mapped]",
            f"{_RESOLVES150}[chain-of-three-ipv4-everything-dotted]",
            f"{_STORED150}[dotted-compatible]",
            f"{_KEYED150}[dotted]",
        ),
    ),
    # Refused only as a bare IPv4 address: a dotted tail is read.
    (
        "map150-refused-as-ipv4-only",
        _INGRESS117,
        _REFUSAL150,
        "    if isinstance(ip, IPv4Address) and int(ip) == _DOTTED_ALL_ONES:\n",
        _K150,
        (
            f"{_RESOLVES150}[chain-of-two-loopback-dotted-mapped]",
            f"{_RESOLVES150}[chain-of-three-loopback-dotted-compatible-no-gap]",
        ),
    ),
    # Refused only where the bits above the last 32 are zero or map them: the tail of any
    # other IPv6 address is read.
    (
        "map150-refused-under-a-zero-prefix-only",
        _INGRESS117,
        _REFUSAL150,
        '    if "." in value and int(tested_address(ip)) == _DOTTED_ALL_ONES:\n',
        _K150,
        (
            f"{_RESOLVES150}[chain-of-two-loopback-dotted-tail-after-a-gap]",
            f"{_RESOLVES150}[chain-of-three-ipv4-everything-dotted-tail-no-gap]",
        ),
    ),
    # Refused whatever the spelling: the hex hops both sides read are refused too.
    (
        "map150-hex-refused-too",
        _INGRESS117,
        _REFUSAL150,
        "    if int(ip) & _DOTTED_ALL_ONES == _DOTTED_ALL_ONES:\n",
        _K150,
        (
            f"{_RESOLVES150}[chain-of-two-loopback-hex-mapped]",
            f"{_RESOLVES150}[chain-of-three-ipv4-everything-hex-compatible]",
            f"{_STORED150}[hex-mapped]",
        ),
    ),
    # The walk reads its own spelling again, through a hop's grammar (the issue's obvious
    # remedy alone): under an IPv4 `/0` the hex hop stops the walk at itself.
    (
        "map150-spelling-read-again",
        _INGRESS117,
        "            resolved = spell_address(ip)\n            if not self.trusts(ip):\n",
        "            resolved = spell_address(ip)\n"
        "            try:\n"
        "                ip = _parse_hop(resolved)\n"
        "            except ValueError:\n"
        "                break\n"
        "            if not self.trusts(ip):\n",
        _K150,
        (
            f"{_RESOLVES150}[chain-of-two-ipv4-everything-hex-mapped]",
            f"{_RESOLVES150}[chain-of-three-ipv4-everything-hex-mapped-with-a-port]",
        ),
    ),
    # The raw peer read by a hop's grammar: a mapped broadcast peer is trusted no more.
    (
        "map150-peer-read-as-a-hop",
        _INGRESS117,
        "            ip = _parse_ip(address)\n",
        "            ip = _parse_hop(address)\n",
        _K150,
        (f"{_PEER150}[mapped-trusted-by-ipv4-everything]",),
    ),
    # The bundled header, and the raw peer's spelling, read by a hop's grammar.
    (
        "map150-bundled-read-as-a-hop",
        _INGRESS117,
        "    return spell_address(_parse_ip(value))\n",
        "    return spell_address(_parse_hop(value))\n",
        _K150,
        (f"{_BUNDLED150}[mapped]", f"{_PEER150}[mapped-untrusted-spelled]"),
    ),
    # The bundled header and the raw peer spelled as Python spells them (#117's case for
    # them, parted from a hop's by #150).
    (
        "map150-bundled-spelled-by-python",
        _INGRESS117,
        "    return spell_address(_parse_ip(value))\n",
        "    return str(_parse_ip(value))\n",
        _K150,
        (
            _T117 + "test_the_bundled_header_keeps_nginxs_spelling[spelling-08]",
            f"{_PEER150}[compatible-untrusted-spelled]",
        ),
    ),
]

# --- #185: a chain is cut into hops as nginx cuts it. Held by the rows in
# tests/test_ingress.py whose expected clients are nginx's, measured in the built web image,
# by the refused request's stored address and refusal-budget key, and by the shared rows in
# tests/test_audit_privacy.py. Each case breaks one decision of the cut: what separates two
# hops, the separators dropped at a line's end after every cut, the line's first character
# never one, an empty line one piece, and each line cut on its own, the last first, as the
# middleware hands them over.
_SPLIT185 = _T117 + "test_a_chain_is_cut_as_nginx_cuts_it"
_KEYED185 = _T117 + "test_the_rate_limit_address_for_a_cut_chain_is_nginxs_client"
_STORED185 = _T117 + "test_a_cut_chains_audit_row_and_budget_key_are_nginxs_client"
_PRIVACY185 = "tests/test_audit_privacy.py::test_forwarded_audit_address_is_the_last_validated_ip"
_K185 = "cut or forwarded_audit_address"
_WALK185 = "        chain = (hop for line in reversed(forwarded_for) for hop in _hops(line))\n"
_SCOPE185 = "    return policy.resolve_client_address(peer, *lines)\n"
CASES += [
    # A comma alone separates two hops, as `main` had it: a space is part of a hop.
    (
        "map185-comma-only",
        _INGRESS117,
        '_HOP_SEPARATORS = frozenset(" ,")\n',
        '_HOP_SEPARATORS = frozenset(",")\n',
        _K185,
        (
            f"{_SPLIT185}[loopback-issue-space-between]",
            f"{_KEYED185}[ipv4-everything-spaces-in-a-chain-of-three]",
            f"{_STORED185}[issue-space-before-the-last]",
        ),
    ),
    # The separators at a line's end kept: the piece behind them is empty.
    (
        "map185-trailing-separators-kept",
        _INGRESS117,
        "        while end > 1 and line[end - 1] in _HOP_SEPARATORS:\n",
        "        while False:\n",
        _K185,
        (
            f"{_SPLIT185}[loopback-issue-trailing-comma-space]",
            f"{_SPLIT185}[ipv4-everything-trailing-spaces]",
            f"{_PRIVACY185}[203.0.113.8,-203.0.113.8]",
        ),
    ),
    # The separators dropped at the line's end alone, never after a cut: a run of them
    # between two addresses leaves an empty piece.
    (
        "map185-run-of-separators-a-piece",
        _INGRESS117,
        "    while True:\n        while end > 1 and line[end - 1] in _HOP_SEPARATORS:\n"
        "            end -= 1\n",
        "    while end > 1 and line[end - 1] in _HOP_SEPARATORS:\n        end -= 1\n"
        "    while True:\n",
        _K185,
        (
            f"{_SPLIT185}[loopback-issue-repeated-comma]",
            f"{_STORED185}[issue-repeated-comma]",
            f"{_PRIVACY185}[203.0.113.8, , 198.51.100.9-203.0.113.8]",
        ),
    ),
    # Separators at the start dropped too (the issue's "skip every empty piece"): a leading
    # comma no longer spoils the leftmost piece.
    (
        "map185-leading-separators-dropped",
        _INGRESS117,
        "            yield line[:end]\n",
        '            yield line[:end].lstrip(" ,")\n',
        _K185,
        (
            f"{_SPLIT185}[loopback-issue-leading-comma]",
            f"{_SPLIT185}[ipv4-everything-leading-comma-behind-two]",
            f"{_STORED185}[issue-leading-comma]",
        ),
    ),
    # An empty line no piece at all: the walk goes on to the line before it.
    (
        "map185-empty-line-skipped",
        _INGRESS117,
        "    if end == 0:\n        yield line\n        return\n",
        "    if end == 0:\n        return\n",
        _K185,
        (
            f"{_SPLIT185}[loopback-lines-empty-last]",
            f"{_SPLIT185}[ipv4-everything-lines-empty-between]",
            f"{_STORED185}[lines-empty-last]",
        ),
    ),
    # The lines joined into one before the cut, as `main` joined them.
    (
        "map185-lines-joined",
        _INGRESS117,
        _WALK185,
        '        chain = _hops(", ".join(forwarded_for))\n',
        _K185,
        (f"{_SPLIT185}[loopback-lines-empty-last]", f"{_SPLIT185}[loopback-lines-comma-last]"),
    ),
    # The lines walked first to last.
    (
        "map185-lines-in-order",
        _INGRESS117,
        _WALK185,
        "        chain = (hop for line in iter(forwarded_for) for hop in _hops(line))\n",
        _K185,
        (
            f"{_SPLIT185}[loopback-lines-empty-first]",
            f"{_SPLIT185}[ipv4-everything-lines-two-reversed]",
        ),
    ),
    # The middleware joins the scope's lines into one, as `main` did.
    (
        "map185-scope-lines-joined",
        _INGRESS117,
        _SCOPE185,
        '    return policy.resolve_client_address(peer, ", ".join(lines))\n',
        _K185,
        (f"{_KEYED185}[loopback-lines-empty-last]", f"{_STORED185}[lines-empty-last]"),
    ),
    # The middleware hands over the last line alone.
    (
        "map185-scope-last-line-only",
        _INGRESS117,
        _SCOPE185,
        "    return policy.resolve_client_address(peer, *lines[-1:])\n",
        _K185,
        (f"{_KEYED185}[loopback-lines-two]", f"{_KEYED185}[ipv4-everything-lines-three]"),
    ),
]

# --- #181, #182, #183: a hop is read as nginx reads it. Held by the rows in
# tests/test_ingress.py whose expected clients are nginx's, measured in the web image built
# from the PR's head, through the policy, the middleware and the app's stored address, and by
# the leading-tab limit's test. Each case undoes one check of the hop grammar: the edge that
# nginx never trims, a port's lower bound, its leading zeros and its upper bound, and the
# trailing `::` nginx's IPv6 reader refuses, bracketed and not.
_READ181 = _T117 + "test_a_hop_is_read_as_nginx_reads_it"
_KEYED181 = _T117 + "test_the_rate_limit_address_for_a_hop_is_nginxs_client"
_STORED181 = _T117 + "test_a_hops_audit_row_and_budget_key_are_nginxs_client"
_LIMIT181 = _T117 + "test_a_leading_tab_never_reaches_the_api"
_K181 = "hop_is_read or hop_is_nginx or hops_audit or leading_tab"
_EDGE181 = '    if value != value.strip():\n        raise ValueError("nginx trims no hop")\n'
_PORT182 = "    return 0 < len(digits) <= 5 and int(digits) <= 65535\n"
_ZEROS182 = '    digits = port.lstrip("0")\n'
_GAP183 = '    if address.endswith("::") and address.count(":") == _SEVEN_GROUPS_AND_A_GAP:\n'
CASES += [
    # A hop trimmed as `main` trimmed it: whatever `str.strip()` removes.
    (
        "map181-hop-trimmed",
        _INGRESS117,
        _EDGE181,
        "",
        _K181,
        (
            f"{_READ181}[loopback-181-09-trail-rightmost]",
            f"{_READ181}[everything-181-85-both-middle]",
            f"{_KEYED181}[documentation-181-a0-lead-rightmost]",
            f"{_STORED181}[181-09-trail-rightmost]",
            f"{_LIMIT181}[line-last-httptools]",
        ),
    ),
    # Only the space nginx cuts at refused at an edge: a tab, a no-break space and the rest
    # trimmed away.
    (
        "map181-only-spaces-refused",
        _INGRESS117,
        "    if value != value.strip():\n",
        '    if value != value.strip(" "):\n',
        _K181,
        (
            f"{_READ181}[documentation-181-1f-lead-alone]",
            f"{_STORED181}[181-a0-lead-rightmost]",
            f"{_STORED181}[round-1-space-tab]",
        ),
    ),
    # A port of 0 read, as `main` read it.
    (
        "map182-port-zero-read",
        _INGRESS117,
        _PORT182,
        '    return len(digits) <= 5 and int(digits or "0") <= 65535\n',
        _K181,
        (
            f"{_READ181}[loopback-182-v4-0-rightmost]",
            f"{_KEYED181}[everything-182-v6-00000-alone]",
            f"{_STORED181}[182-v4-0-rightmost]",
            f"{_STORED181}[round-1-port-0]",
        ),
    ),
    # Leading zeros counted, as a setting's five digits are (`hostnames.is_port`): nginx reads
    # a port of any length.
    (
        "map182-zeros-counted",
        _INGRESS117,
        _ZEROS182,
        '    digits = port.lstrip("0") if len(port) <= 5 else port\n',
        _K181,
        (
            f"{_READ181}[documentation-182-v4-000080-rightmost]",
            f"{_KEYED181}[everything-182-v6-4301-zeros-80-middle]",
            f"{_STORED181}[182-v4-000080-rightmost]",
        ),
    ),
    # The upper bound one past 65535.
    (
        "map182-upper-bound",
        _INGRESS117,
        _PORT182,
        "    return 0 < len(digits) <= 5 and int(digits) <= 65536\n",
        _K181,
        (
            f"{_READ181}[everything-182-v4-65536-alone]",
            f"{_KEYED181}[documentation-182-v6-0065536-rightmost]",
        ),
    ),
    # Seven groups and a trailing `::` read, as Python reads them.
    (
        "map183-trailing-gap-read",
        _INGRESS117,
        _GAP183,
        "    if False:\n",
        _K181,
        (
            f"{_READ181}[loopback-183-bare-1:2:3:4:5:6:7::-rightmost]",
            f"{_KEYED181}[everything-183-port-2001:db8:1:2:3:4:5::-alone]",
            f"{_STORED181}[183-bare-1:2:3:4:5:6:7::-rightmost]",
        ),
    ),
    # The address read with its brackets and port: a bracketed trailing `::` read.
    (
        "map183-brackets-kept",
        _INGRESS117,
        '    address = value.partition("]")[0]\n',
        "    address = value\n",
        _K181,
        (
            f"{_READ181}[loopback-183-port-1:2:3:4:5:6:7::-rightmost]",
            f"{_KEYED181}[documentation-both-trailing-gap-port-commas-right]",
        ),
    ),
    # A `::` for one group refused at the start too, where it also leaves eight colons:
    # nginx reads it there.
    (
        "map183-leading-gap-refused",
        _INGRESS117,
        _GAP183,
        '    if "::" in address and address.count(":") == _SEVEN_GROUPS_AND_A_GAP:\n',
        _K181,
        (
            f"{_READ181}[loopback-183-bare-::2:3:4:5:6:7:8-alone]",
            f"{_KEYED181}[everything-183-bracketed-::2:3:4:5:6:7:8-middle]",
        ),
    ),
]

# --- #169: a row of the MCP OAuth proxy's state store this instance cannot read reads as
# absent, so every route answers what the protocol answers for a record it does not hold,
# never a 500; and a revocation, or a use or a refresh under another issuer, that meets a
# grant whose record cannot be read ends it with its one attributed event. Held by
# `tests/test_mcp_oauth_unreadable.py`. Each place the fix reaches is broken on its own: the
# store's own read (its parse and its object check), each adapter's refusal read as absent
# while it goes on raising (so the library writes no record of the value), the guard over
# the adapters, the ending of an unreadable grant on each path, its liveness by the
# database's clock, its tenant from the purges' reader and the detail that says when there
# is none, the two revocation lookups that locate a token whose own row cannot be read, and
# the one record a damaged read writes, from the store and from an adapter.
_PROXY169 = ROOT / "app/auth/mcp_oauth.py"
_T169 = "tests/test_mcp_oauth_unreadable.py::"
_GRANT169 = _T169 + "test_a_grant_whose_record_cannot_be_read"
_MAPPING169 = _T169 + "test_a_token_whose_mapping_cannot_be_read"
_METADATA169 = _T169 + "test_a_refresh_token_whose_metadata_cannot_be_read"
_CLIENT169 = _T169 + "test_a_client_whose_record_cannot_be_read"
_LINK169 = _T169 + "test_a_link_whose_row_cannot_be_read_stops_with_the_protocols_answer"
_BINDING169 = _T169 + "test_a_grant_met_under_another_binding_is_ended_unread"
_LIVE169 = _T169 + "test_only_a_live_unreadable_grant_is_ended"
_ADAPTERS169 = (
    _T169 + "test_every_collection_the_proxy_reads_reads_a_record_of_another_shape_as_absent"
)
_LOGGED169 = _T169 + "test_a_damaged_row_is_logged_by_its_collection_and_nothing_of_its_value"
_EVERY_READ169 = (
    _T169 + "test_every_read_an_adapter_makes_reads_a_record_of_another_shape_as_absent"
)
_K169 = "mcp_oauth_unreadable"
CASES += [
    # The library's own read: its parse raises for a number past the digit limit, for
    # nesting past the parser's depth and for a value that is no object.
    (
        "unread169-store-reads-as-the-library",
        _STATE124,
        "        return await self._read_entry(key=key, collection=collection)\n",
        "        return await super()._get_managed_entry(key=key, collection=collection)\n",
        _K169 + " and (refresh or exchange)",
        (
            f"{_GRANT169}[asyncio-refresh-a_number_past_the_digit_limit]",
            f"{_MAPPING169}[asyncio-refresh-a_nesting_past_the_parser_depth]",
            f"{_CLIENT169}[asyncio-refresh-a_scalar]",
            f"{_LINK169}[asyncio-code_at_its_exchange-a_number_past_the_digit_limit]",
        ),
    ),
    # The row's value parsed by `json.loads` itself, which raises where `parse_stored`
    # answers None.
    (
        "unread169-store-parses-with-json",
        _STATE124,
        '        value = parse_stored(row["value"])\n',
        '        value = json.loads(row["value"])\n',
        _K169 + " and refresh",
        (
            f"{_GRANT169}[asyncio-refresh-a_number_past_the_digit_limit]",
            f"{_METADATA169}[asyncio-refresh-a_nesting_past_the_parser_depth]",
        ),
    ),
    # A value that parses to no object handed on as the entry's value.
    (
        "unread169-store-keeps-a-scalar",
        _STATE124,
        "        if not isinstance(value, dict):\n            read_as_absent(collection)\n",
        "        if value is None:\n            read_as_absent(collection)\n",
        _K169 + " and a_scalar",
        (
            f"{_GRANT169}[asyncio-revoke_access_token-a_scalar]",
            f"{_MAPPING169}[asyncio-refresh-a_scalar]",
            f"{_LINK169}[asyncio-transaction_at_the_consent_page-a_scalar]",
        ),
    ),
    # The adapters left as built, raising on a record of another shape, which no route
    # catches.
    (
        "unread169-adapters-left-as-built",
        _PROXY169,
        "        self._read_unreadable_as_absent()\n",
        "",
        _K169 + " and (another_shape or every_collection)",
        (
            f"{_MAPPING169}[asyncio-refresh-an_object_of_another_shape]",
            f"{_METADATA169}[asyncio-refresh-an_object_of_another_shape]",
            f"{_LINK169}[asyncio-code_at_its_exchange-an_object_of_another_shape]",
            f"{_LINK169}[asyncio-csrf_token_at_the_consent_form-an_object_of_another_shape]",
            _ADAPTERS169 + "[asyncio]",
        ),
    ),
    # Every adapter told not to raise, as #169's first fix did: the library then writes its
    # own record of the refusal, the decrypted value in pydantic's error (#169's second
    # review).
    (
        "unread169-adapters-told-not-to-raise",
        _PROXY169,
        "            adapter._raise_on_validation_error = True  # noqa: SLF001\n",
        "            adapter._raise_on_validation_error = False  # noqa: SLF001\n",
        _K169 + " and (sealed or every_collection or every_read or damaged_row_is_logged)",
        (
            f"{_GRANT169}[asyncio-refresh-a_sealed_record_with_a_field_of_another_type]",
            f"{_CLIENT169}[asyncio-authorize-a_sealed_object_of_another_shape]",
            f"{_LINK169}[asyncio-transaction_at_the_callback-a_sealed_scalar]",
            _ADAPTERS169 + "[asyncio]",
            _EVERY_READ169 + "[asyncio]",
            _LOGGED169 + "[asyncio-a_sealed_record_with_a_field_of_another_type]",
        ),
    ),
    # Each adapter's refusal left to the route, which does not catch it.
    (
        "unread169-refusal-not-read",
        _PROXY169,
        "            adapter._validate_model = _absent_when_refused(  # noqa: SLF001\n"
        "                validate.__get__(adapter), collection\n"
        "            )\n",
        "",
        _K169 + " and (another_shape or sealed or every_collection or every_read)",
        (
            f"{_GRANT169}[asyncio-revoke_refresh_token-an_object_of_another_shape]",
            f"{_MAPPING169}[asyncio-refresh-a_sealed_record_with_a_field_of_another_type]",
            f"{_LINK169}[asyncio-csrf_token_at_the_consent_form-a_sealed_scalar]",
            _ADAPTERS169 + "[asyncio]",
            _EVERY_READ169 + "[asyncio]",
        ),
    ),
    # An adapter's refusal read as absent and recorded nowhere.
    (
        "unread169-refusal-unrecorded",
        _PROXY169,
        "        except DeserializationError:\n            read_as_absent(collection)\n",
        "        except DeserializationError:\n            pass\n",
        "every_read or damaged_row_is_logged",
        (
            _EVERY_READ169 + "[asyncio]",
            _LOGGED169 + "[asyncio-a_sealed_record_with_a_field_of_another_type]",
        ),
    ),
    # …or recorded with the value it refused.
    (
        "unread169-refusal-logs-the-value",
        _PROXY169,
        "        except DeserializationError:\n            read_as_absent(collection)\n",
        '        except DeserializationError:\n            log.warning("%s", value)\n',
        _K169 + " and (sealed or every_read)",
        (
            f"{_GRANT169}[asyncio-refresh-a_sealed_object_of_another_shape]",
            f"{_METADATA169}[asyncio-refresh-a_sealed_scalar]",
            _EVERY_READ169 + "[asyncio]",
        ),
    ),
    # An adapter whose switch moved is set all the same, and reads as it was built.
    (
        "unread169-switch-unchecked",
        _PROXY169,
        "            if not isinstance(switch, bool) or not callable(validate):\n",
        "            if not callable(validate):\n",
        "every_collection",
        (_ADAPTERS169 + "[asyncio]",),
    ),
    # …and one whose validation moved.
    (
        "unread169-validation-unchecked",
        _PROXY169,
        "            if not isinstance(switch, bool) or not callable(validate):\n",
        "            if not isinstance(switch, bool):\n",
        "every_collection",
        (_ADAPTERS169 + "[asyncio]",),
    ),
    # A collection FastMCP adds, or moves, left unheld.
    (
        "unread169-collections-unchecked",
        _PROXY169,
        "        if held != STATE_COLLECTIONS:\n",
        "        if False:\n",
        "every_collection",
        (_ADAPTERS169 + "[asyncio]",),
    ),
    # A revocation that meets a grant it cannot read deletes it and records nothing.
    (
        "unread169-revocation-ends-unread-silently",
        _PROXY169,
        "                    if grant is None:\n"
        "                        unread = await self._record_unread_ending(\n",
        "                    if False:\n"
        "                        unread = await self._record_unread_ending(\n",
        _K169 + " and (record_cannot_be_read or only_a_live)",
        (
            f"{_GRANT169}[asyncio-revoke_access_token-a_number_past_the_digit_limit]",
            f"{_GRANT169}[asyncio-revoke_refresh_token-the_attribution_past_the_digit_limit]",
            f"{_LIVE169}[asyncio-access_token-live]",
        ),
    ),
    # …and so does a use or a refresh under another issuer.
    (
        "unread169-another-binding-ends-unread-silently",
        _PROXY169,
        "                if grant is None:\n"
        "                    await self._record_unread_ending(\n",
        "                if False:\n                    await self._record_unread_ending(\n",
        _K169 + " and another_binding",
        (
            f"{_BINDING169}[asyncio-another_issuer_on_use-a_scalar-unreadable_first]",
            f"{_BINDING169}[asyncio-another_issuer_on_refresh-the_record_past_the_digit_limit-readable_first]",
        ),
    ),
    # No grant row taken for one: every unreadable grant left unended.
    (
        "unread169-unread-never-found",
        _PROXY169,
        "        if not await self._state_store.holds_live(GRANT_COLLECTION, grant_id):\n",
        "        if True:\n",
        _K169 + " and (record_cannot_be_read or another_binding or only_a_live)",
        (
            f"{_GRANT169}[asyncio-revoke_access_token-a_nesting_past_the_parser_depth]",
            f"{_BINDING169}[asyncio-another_issuer_on_use-a_number_past_the_digit_limit-unreadable_first]",
            f"{_LIVE169}[asyncio-refresh_token-live]",
        ),
    ),
    # An expired row taken for a live one: an ending recorded for a grant that was none.
    (
        "unread169-expired-taken-for-live",
        _STATE124,
        '                "AND (expires_at IS NULL OR expires_at > now()))",\n',
        '                ")",\n',
        _K169 + " and only_a_live",
        (f"{_LIVE169}[asyncio-access_token-expired]", f"{_LIVE169}[asyncio-refresh_token-expired]"),
    ),
    # The attribution beside the record never read: its tenant is never named.
    (
        "unread169-attribution-unread",
        _PROXY169,
        "        tenant_id = attribution.tenant_id\n",
        "        tenant_id = None\n",
        _K169 + " and the_record_past_the_digit_limit",
        (
            f"{_GRANT169}[asyncio-revoke_access_token-the_record_past_the_digit_limit]",
            f"{_BINDING169}[asyncio-another_issuer_on_refresh-the_record_past_the_digit_limit-readable_first]",
        ),
    ),
    # A tenant from neither source, and the detail silent about it.
    (
        "unread169-unknown-unsaid",
        _PROXY169,
        '        unknown = "" if tenant_id is not None else f"{UNATTRIBUTED} "\n',
        '        unknown = ""\n',
        _K169 + " and (record_cannot_be_read or another_binding)",
        (
            f"{_GRANT169}[asyncio-revoke_refresh_token-a_scalar]",
            f"{_BINDING169}[asyncio-another_issuer_on_use-the_attribution_past_the_digit_limit-readable_first]",
        ),
    ),
    # An access token whose mapping cannot be read is not located: its row stays.
    (
        "unread169-mapping-not-located",
        _PROXY169,
        "        ) is None and not await self._state_store.holds_live(JTI_COLLECTION, jti):\n",
        "        ) is None:\n",
        _K169 + " and mapping_cannot_be_read and revoke_access",
        (
            f"{_MAPPING169}[asyncio-revoke_access_token-a_number_past_the_digit_limit]",
            f"{_MAPPING169}[asyncio-revoke_access_token-an_object_of_another_shape]",
        ),
    ),
    # A refresh token whose metadata cannot be read is not located: its grant lives on.
    (
        "unread169-refresh-not-located",
        _PROXY169,
        "        return await self._proxy.locate_refresh_token(refresh_token)\n",
        "        return None\n",
        _K169 + " and metadata_cannot_be_read and revoke_refresh",
        (
            f"{_METADATA169}[asyncio-revoke_refresh_token-a_scalar]",
            f"{_METADATA169}[asyncio-revoke_refresh_token-a_nesting_past_the_parser_depth]",
        ),
    ),
    # The damaged read's record names what the row held, not its collection.
    (
        "unread169-log-keeps-the-value",
        _STATE124,
        "            read_as_absent(collection)\n            return None\n",
        '            log.warning(UNREADABLE_VALUE, row["value"][:80])\n            return None\n',
        "damaged_row_is_logged",
        (_LOGGED169 + "[asyncio-a_number_past_the_digit_limit]",),
    ),
]

# --- #184: hops nginx reads and the API refuses, a limit rule 22 declares. The owner decided
# neither reader changes, so each case reads one of the shapes as nginx does: a padded octet,
# an empty one, an IPv4 address in brackets, a stray colon before the first group and after
# the last. Held by the #184 rows of `tests/test_ingress.py`, which pin the API's answer, the
# trusted address the walk stopped at, through the policy, the middleware and the app.
_ONLY184 = _T117 + "test_a_hop_only_nginx_reads_resolves_to_the_trusted_address"
_KEYED184 = (
    _T117 + "test_the_walks_rate_limit_address_for_a_hop_only_nginx_reads_is_the_trusted_address"
)
_STORED184 = _T117 + "test_a_hop_only_nginx_reads_is_kept_as_the_walks_trusted_address"
_K184 = "only_nginx or nginx_only or limit_ends"
_BUNDLED184 = _T117 + "test_the_bundled_api_keys_a_hop_only_nginx_reads_on_nginxs_address"
_BUNDLEKEPT184 = _T117 + "test_a_hop_only_nginx_reads_is_kept_as_nginxs_address_in_the_bundle"
_FALLTHROUGH184 = (
    _T117 + "test_the_bundled_api_walks_the_chain_only_when_the_header_is_absent_or_empty"
)
_READ184 = "    ip = _parse_ip(value)\n"
CASES += [
    # An octet's leading zeros dropped, as nginx's `ngx_inet_addr` reads them.
    (
        "map184-padded-octet-read",
        _INGRESS117,
        _READ184,
        '    ip = _parse_ip(__import__("re").sub(r"(?<![0-9a-fA-F])0+(?=[0-9])", "", value))\n',
        _K184,
        (
            f"{_ONLY184}[loopback-184-padded-octet-rightmost]",
            f"{_KEYED184}[everything-184-tail-padded-mapped-alone]",
            f"{_STORED184}[184-padded-octet-rightmost]",
        ),
    ),
    # An empty last octet read as 0.
    (
        "map184-empty-octet-read",
        _INGRESS117,
        _READ184,
        '    ip = _parse_ip(value + "0" if value.endswith(".") else value)\n',
        _K184,
        (
            f"{_ONLY184}[loopback-184-empty-last-octet-rightmost]",
            f"{_KEYED184}[documentation-184-tail-empty-alone]",
            f"{_STORED184}[184-empty-last-octet-rightmost]",
        ),
    ),
    # Brackets read around an IPv4 address.
    (
        "map184-bracketed-v4-read",
        _INGRESS117,
        '        if not closed or ":" not in value or (tail and not tail.startswith(":")):\n',
        '        if not closed or (tail and not tail.startswith(":")):\n',
        _K184,
        (
            f"{_ONLY184}[loopback-184-bracketed-v4-port-rightmost]",
            f"{_KEYED184}[everything-184-bracketed-v4-middle]",
            f"{_STORED184}[184-bracketed-v4-port-rightmost]",
        ),
    ),
    # A colon before the first group dropped, as `ngx_inet6_addr` drops it.
    (
        "map184-colon-before-dropped",
        _INGRESS117,
        _READ184,
        '    ip = _parse_ip(value[1:] if value[:1] == ":" and value[1:2] != ":" else value)\n',
        _K184,
        (
            f"{_ONLY184}[loopback-184-colon-before-rightmost]",
            f"{_KEYED184}[documentation-184-tail-colon-before-middle]",
            f"{_STORED184}[184-colon-before-rightmost]",
        ),
    ),
    # A colon after the last group read as a zero group.
    (
        "map184-colon-after-read",
        _INGRESS117,
        _READ184,
        '    ip = _parse_ip(value + "0" if value[-1:] == ":" != value[-2:-1] else value)\n',
        _K184,
        (
            f"{_ONLY184}[loopback-184-colon-after-rightmost]",
            f"{_KEYED184}[everything-184-colon-after-gap-alone]",
            f"{_STORED184}[184-colon-after-rightmost]",
        ),
    ),
    # The bundled header ignored: the bundled API falls back to its own resolver, whose answer
    # (the untrusted web container's socket peer in the named rows) is not the address nginx
    # read, which rule 22 says it keeps.
    (
        "map184-bundled-header-ignored",
        _INGRESS117,
        "    if policy.bundled_ingress:\n",
        "    if False:\n",
        _K184,
        (
            f"{_BUNDLED184}[loopback-184-padded-octet-rightmost]",
            f"{_BUNDLEKEPT184}[184-colon-after-rightmost]",
        ),
    ),
    # A bundled header that is no address walked past, to the API's own walk: rule 22 says it
    # keeps the raw peer.
    (
        "map184-unreadable-header-walked",
        _INGRESS117,
        "                return peer\n",
        "                pass\n",
        "walks_the_chain_only_when",
        (f"{_FALLTHROUGH184}[unreadable-trusted-peer]",),
    ),
    # An empty bundled header believed, so it never falls through to the walk.
    (
        "map184-empty-header-believed",
        _INGRESS117,
        "        if bundled:\n",
        "        if bundled is not None:\n",
        "walks_the_chain_only_when",
        (f"{_FALLTHROUGH184}[empty-trusted-peer]",),
    ),
]

# --- #176: the first-claim e2e spec's own database is never the configured one. The
# helper the spec runs (`scripts/first_claim_database.py`) names it with `_first_claim`
# after the configured name when that fits in the 63 bytes Postgres reads of a name, and
# otherwise cuts the configured name to leave room for `_first_claim_` and a digest of it
# as Postgres reads it; every action refuses, before it connects, a configured URL that
# names no database or carries a query option, and a name that reads as the configured
# database's. Held by `tests/test_first_claim_database.py`: the name's rows, Postgres asked
# how it reads each, the helper run as the spec runs it against a throwaway stand-in for
# the configured database, and the refusal in process with a derivation that collides.
_FCDB176 = ROOT / "scripts/first_claim_database.py"
_T176 = "tests/test_first_claim_database.py::"
_LONG176 = _T176 + "test_a_configured_name_of_63_bytes_keeps_its_database_and_the_spec_gets_its_own"
_CUT176 = _T176 + "test_a_name_too_long_for_first_claim_is_cut_and_ends_with_a_digest"
_READ176 = _T176 + "test_postgres_keeps_every_name_whole_and_reads_it_apart_from_the_configured"
_STEER176 = _T176 + "test_a_configured_url_that_could_steer_elsewhere_is_refused_before_anything"
_REFUSED176 = (
    _T176 + "test_a_spec_database_that_reads_as_the_configured_is_refused_before_connecting"
)
_K176 = "first_claim_database"
CASES += [
    # The derivation before #176: `_first_claim` after any name. The refusal still holds,
    # so the spec is refused where it was given the configured database.
    (
        "fcdb176-name-unbounded",
        _FCDB176,
        "    if len(appended.encode()) <= NAME_BYTES:\n",
        "    if True:\n",
        _K176,
        (f"{_CUT176}[63_bytes]", _READ176, f"{_LONG176}[63_bytes]"),
    ),
    # The configured name left whole before the digest: Postgres cuts the digest away.
    (
        "fcdb176-head-uncut",
        _FCDB176,
        '    head = read.encode()[: NAME_BYTES - len(tail)].decode(errors="ignore")\n',
        "    head = read\n",
        _K176,
        (f"{_CUT176}[52_bytes]", _READ176, f"{_LONG176}[past_63_bytes]"),
    ),
    # A character the cut splits kept as a replacement character, three bytes long.
    (
        "fcdb176-cut-splits-a-character",
        _FCDB176,
        '    head = read.encode()[: NAME_BYTES - len(tail)].decode(errors="ignore")\n',
        '    head = read.encode()[: NAME_BYTES - len(tail)].decode(errors="replace")\n',
        _K176,
        (_READ176,),
    ),
    # The digest of the name as spelled: one database, two names for the spec's.
    (
        "fcdb176-digest-of-the-spelling",
        _FCDB176,
        "hashlib.sha256(read.encode())",
        "hashlib.sha256(configured.encode())",
        _K176,
        (f"{_CUT176}[70_bytes]",),
    ),
    # No refusal of a name that reads as the configured database's.
    (
        "fcdb176-refusal-gone",
        _FCDB176,
        "    if as_postgres_reads(own.database) == as_postgres_reads(configured.database):\n",
        "    if False:\n",
        _K176,
        (f"{_REFUSED176}[appended_past_63_bytes-create]", f"{_REFUSED176}[the_same_name-read]"),
    ),
    # The names compared as spelled, not as Postgres reads them.
    (
        "fcdb176-refusal-compares-text",
        _FCDB176,
        '    return name.encode()[:NAME_BYTES].decode(errors="ignore")\n',
        "    return name\n",
        _K176,
        (f"{_REFUSED176}[appended_past_63_bytes-drop]", _READ176),
    ),
    # No refusal of a URL that names no database or carries a query option.
    (
        "fcdb176-url-unchecked",
        _FCDB176,
        "    if configured.query or not configured.database:\n",
        "    if False:\n",
        _K176,
        (f"{_STEER176}[query_option-create]", f"{_STEER176}[no_database-drop]"),
    ),
    # A query option let through: the spec's database is made on its path, migrated and
    # claimed through its query.
    (
        "fcdb176-query-unchecked",
        _FCDB176,
        "    if configured.query or not configured.database:\n",
        "    if not configured.database:\n",
        _K176,
        (f"{_STEER176}[query_option-create]", f"{_STEER176}[query_option-read]"),
    ),
]

# --- #158: the argparse-template check holds every 3.12 release it was read against.
# A template the running argparse builds and no row holds is refused on any release; a
# row it cannot build passes only on a release older than the one `SINCE` names as first
# building it. Held by the check run on the running interpreter, and by the rows that hand
# it each release's measured set, on whichever interpreter runs the suite. Reading the
# running interpreter's release has no case: on 3.12.7 and later argparse builds every
# row, so any release read there passes, and the harness's cases hold on every release.
_SIC158 = ROOT / "tests/test_sign_in_changes.py"
_RUNNING158 = _SIC + "test_every_refusal_argparse_can_raise_the_parser_has_looked_at"
_HOLDS158 = _SIC + "test_the_table_holds_each_release_it_was_read_against"
_REFUSED158 = _SIC + "test_a_row_a_release_cannot_build_is_refused_unless_a_later_one_added_it"
_K158 = "argparse or read_against or later_one_added"
_EXCUSE158 = "        if not (template in SINCE and release < SINCE[template])\n"
CASES += [
    # A template argparse adds, which no row holds: the running check refuses it.
    (
        "arg158-template-added",
        _SIC158,
        "    source = inspect.getsource(argparse)\n",
        "    source = inspect.getsource(argparse) + \"_('a refusal nobody has looked at: %r')\"\n",
        _K158,
        (_RUNNING158,),
    ),
    # A row gone that argparse builds: the same template, now one no row holds.
    (
        "arg158-row-removed",
        _SIC158,
        '    "conflicting subparser: %s": _BUILT,\n',
        "",
        _K158,
        (_RUNNING158,),
    ),
    # A template no row holds left unsaid.
    (
        "arg158-unheld-unchecked",
        _SIC158,
        "        for template in sorted(built - set(ARGPARSE_TEMPLATES))\n",
        "        for template in sorted(set[str]())\n",
        _K158,
        (f"{_HOLDS158}[3.12.0]", f"{_HOLDS158}[3.12.16]"),
    ),
    # The check before #158: every row argparse cannot build refused, whatever the release.
    (
        "arg158-every-lack-refused",
        _SIC158,
        _EXCUSE158,
        "        if True\n",
        _K158,
        (f"{_HOLDS158}[3.12.0]", f"{_HOLDS158}[3.12.3]", f"{_HOLDS158}[3.12.6]"),
    ),
    # Every row argparse cannot build ignored, whatever it is and whatever the release.
    (
        "arg158-every-lack-ignored",
        _SIC158,
        _EXCUSE158,
        "        if False\n",
        _K158,
        (f"{_REFUSED158}[refusal-on-3.12.16]", f"{_REFUSED158}[3.12.6-as-3.12.7]"),
    ),
    # A row `SINCE` names excused on any release.
    (
        "arg158-release-unread",
        _SIC158,
        _EXCUSE158,
        "        if not (template in SINCE)\n",
        _K158,
        (f"{_REFUSED158}[3.12.2-as-3.12.3]", f"{_REFUSED158}[dropped-by-3.13.0]"),
    ),
    # The release `SINCE` names excused too.
    (
        "arg158-since-inclusive",
        _SIC158,
        _EXCUSE158,
        "        if not (template in SINCE and release <= SINCE[template])\n",
        _K158,
        (f"{_REFUSED158}[3.12.2-as-3.12.3]", f"{_REFUSED158}[3.12.6-as-3.12.7]"),
    ),
    # `SINCE` naming a release after the one that first builds the row, and one before.
    (
        "arg158-since-late",
        _SIC158,
        '    "subcommands": (3, 12, 7),\n',
        '    "subcommands": (3, 12, 8),\n',
        _K158,
        (f"{_REFUSED158}[3.12.6-as-3.12.7]",),
    ),
    (
        "arg158-since-early",
        _SIC158,
        '    "subcommands": (3, 12, 7),\n',
        '    "subcommands": (3, 12, 6),\n',
        _K158,
        (f"{_HOLDS158}[3.12.6]",),
    ),
]

# --- #190: beside another administrator left unbound, rebind-oidc's refusal names no step
# that refuses. One case: #121's sentence back, which sent the operator to the setup
# token's claim, the step that refuses with two administrators unbound. Held by #190's
# states, where the claim is then driven, and by #121's refusal rows. #121's and #187's
# cases anchor on the refusal's `raise`, which #190 leaves as it was.
_T190 = _SIC + "test_a_rebind_beside_an_unbound_administrator_names_no_step_that_refuses"
CASES += [
    (
        "step190-121s-sentence-back",
        _OIDC,
        '    "another administrator already holds no OIDC binding, so rebind-oidc changed "\n'
        '    "nothing: a claim binds an administrator only while exactly one holds no binding, "\n'
        '    "and rebind-oidc cannot choose between two that hold none (`list-principals` shows "\n'
        '    "which administrators are bound)"\n',
        '    "another administrator already holds no OIDC binding, and the one setup token "\n'
        '    "cannot say which of two it is for: finish that claim first (sign in at the "\n'
        '    "provider with the setup token the API prints at its start), then run this again "\n'
        '    "(`list-principals` shows which administrators are bound)"\n',
        "sign_in_changes and (names_no_step_that_refuses or refuses_a_principal)",
        (f"{_T190}[asyncio-two-waiting-named]", f"{_T190}[asyncio-both-unbound-named]"),
    ),
]

# --- #154: AUDIT_RETENTION_DAYS is a count the clock can count back from the day of the
# start, as `prune-audit --older-than-days` is (#119). Held by the bound and the next day
# on a pinned clock, in three states of it, by today's bound being a pass that runs, by
# the rows of the startup-refusal matrix (`STARTUP_REFUSALS`, `WHOLE_PROCESS`) and by the
# translation's own row: the calendar's check gone, the bound fixed at one day's, the
# check left uncaught, `timedelta`'s refusal chained, the sentence quoting the number, and
# the floor gone. The api's start is held by the same rows (#149's tests) and is left out
# of the `-k`, whose module fixture starts every row. #201 moved the floor and the
# calendar's check into the predicate `_days` shares, and re-anchored these on it.
_T154 = "tests/test_settings_errors.py::"
_DAY154 = f"{_T154}test_the_retention_bound_is_the_calendars_on_the_day"
_PASS154 = f"{_T154}test_the_bound_is_where_the_retention_pass_stops_running"
_NOTHING154 = f"{_T154}test_a_startup_refusal_quotes_nothing_of_the_value"
_TRANSL154 = f"{_T154}test_a_translation_carries_nothing_of_the_native_refusal"
_PROCESS154 = f"{_T154}test_no_process_that_reads_settings_prints_the_key"
_K154 = (
    "test_settings_errors and (calendars_on_the_day or stops_running"
    " or quotes_nothing_of_the_value or translation)"
)
_KPROCESS154 = f"{_K154[:-1]} or (no_process and audit))"
CASES += [
    # #154's defect: no count past the floor refused, so every pass fails on it.
    (
        "ret154-calendar-gone",
        _CONFIG61,
        _CHECK201,
        "",
        _K154,
        (
            f"{_DAY154}[midnight]",
            f"{_PASS154}",
            f"{_NOTHING154}[audit-retention-past-the-calendar]",
            f"{_NOTHING154}[audit-retention-past-timedelta]",
        ),
    ),
    # A fixed number of days, the calendar's bound on one day: a year on it refuses a
    # count the clock can count back.
    (
        "ret154-bound-fixed",
        _CONFIG61,
        "        datetime.now(UTC) - timedelta(days=days)\n",
        "        datetime(2026, 12, 13, tzinfo=UTC) - timedelta(days=days)\n",
        _K154,
        (f"{_DAY154}[a-year-on]",),
    ),
    # The check left uncaught: `Settings` raises `timedelta`'s or `datetime`'s own
    # refusal, which `migrate` and the recovery command print whole.
    (
        "ret154-overflow-uncaught",
        _CONFIG61,
        _CHECK201,
        "    datetime.now(UTC) - timedelta(days=days)\n",
        _KPROCESS154,
        (
            f"{_DAY154}[midnight]",
            f"{_PROCESS154}[audit-retention-past-timedelta-migrate]",
            f"{_PROCESS154}[audit-retention-past-the-calendar-recovery]",
        ),
    ),
    # The refusal no longer suppressing a context: where it is raised inside an `except`,
    # a traceback prints the native refusal it was raised from. Through `Settings` it is
    # equivalent: a `ValidationError` prints no cause (#61).
    (
        "ret154-translation-chained",
        _CONFIG61,
        "            raise ValueError(_RETENTION_REFUSAL) from None\n",
        "            raise ValueError(_RETENTION_REFUSAL)\n",
        _K154,
        (
            f"{_TRANSL154}[audit-retention-past-timedelta]",
            f"{_TRANSL154}[audit-retention-past-the-calendar]",
        ),
    ),
    # The sentence quoting the count it refused.
    (
        "ret154-sentence-quotes",
        _CONFIG61,
        "            raise ValueError(_RETENTION_REFUSAL) from None\n",
        '            raise ValueError(f"{_RETENTION_REFUSAL}: {value}") from None\n',
        _K154,
        (
            f"{_DAY154}[a-year-on]",
            f"{_NOTHING154}[audit-retention-past-the-calendar]",
            f"{_NOTHING154}[audit-retention-past-timedelta]",
        ),
    ),
    # The floor gone: `0` prunes everything up to now, and a negative count reaches ahead.
    (
        "ret154-floor-gone",
        _CONFIG61,
        _FLOOR201,
        "",
        _K154,
        (f"{_NOTHING154}[audit-retention]",),
    ),
]

# --- #197: a row an adapter of the MCP OAuth proxy reads as no record has no lifetime on
# any read, the batch read of records and their lifetimes included, as its single read has
# none. Held by the lifetime matrix in `tests/test_mcp_oauth_unreadable.py` (a record of
# another shape and a value another signing key sealed, with no lifetime and a live one,
# on every adapter, beside a client record that reads) and by the guard over the adapters:
# the batch read left as the library built it, every lifetime cleared, a readable record's
# included, and an adapter whose batch read moved left unheld.
_LIFETIME197 = _T169 + "test_a_row_read_as_no_record_has_no_lifetime_on_any_read"
_K197 = _K169 + " and (no_lifetime or every_collection)"
CASES += [
    # #197's defect: `ttl_many` keeps the row's lifetime beside the record it read as absent.
    (
        "ttl197-batch-left-as-built",
        _PROXY169,
        "            adapter.ttl_many = _no_lifetime_without_a_record(batch.__get__(adapter))"
        "  # type: ignore[method-assign]\n",
        "",
        _K197,
        (f"{_LIFETIME197}[asyncio-a_live_lifetime]", _ADAPTERS169 + "[asyncio]"),
    ),
    # Every lifetime cleared, so a record that reads loses its own.
    (
        "ttl197-every-lifetime-cleared",
        _PROXY169,
        "            (record, lifetime if record is not None else None)\n",
        "            (record, None)\n",
        _K197,
        (f"{_LIFETIME197}[asyncio-no_lifetime]", f"{_LIFETIME197}[asyncio-a_live_lifetime]"),
    ),
    # An adapter whose batch read moved is held all the same.
    (
        "ttl197-batch-unchecked",
        _PROXY169,
        "            if not callable(batch):\n",
        "            if False:\n",
        "every_collection",
        (_ADAPTERS169 + "[asyncio]",),
    ),
]

# --- #175: an exception that ends a process `multiprocessing` started, as uvicorn's
# `--reload` and `--workers N` import the app in one. Held by the spawned-child rows in
# `tests/test_outside_logging.py` (both shapes as real subprocesses, with a library's
# settings refusal and the api's own) and by the install probe and the other-caller test:
# the hold uninstalled, the bootstrap's call handed to the interpreter's own, every caller
# held, and the hold writing past the settings hook.
_SPAWN175 = _OUTSIDE + "test_a_spawned_child_s_uncaught_exception_keeps_frames_and_type"
_REFUSAL175 = _OUTSIDE + "test_a_spawned_child_s_settings_refusal_is_its_own_text_in_one_record"
_K175 = "spawned or print_exc or installed_by_the_app"
CASES += [
    # #175's defect: the bootstrap prints the exception that ended the child, message and all.
    (
        "spawn175-hold-uninstalled",
        _HYGIENE,
        "    traceback.print_exc = _child_ended\n",
        "",
        _K175,
        (
            f"{_SPAWN175}[workers]",
            f"{_SPAWN175}[reload]",
            _OUTSIDE + "test_the_hooks_are_installed_by_the_app_alone",
        ),
    ),
    # Installed, and the bootstrap's own call handed to the interpreter's `print_exc`.
    (
        "spawn175-bootstrap-unheld",
        _HYGIENE,
        "    if sys._getframe(1).f_code is not _BOOTSTRAP:\n",
        "    if True:\n",
        _K175,
        (
            f"{_SPAWN175}[workers]",
            f"{_SPAWN175}[reload]",
            _OUTSIDE + "test_a_spawned_child_is_held_once_it_imports_the_app[app]",
        ),
    ),
    # Every caller held: a library printing the exception it handles is told the process stops.
    (
        "spawn175-every-caller-held",
        _HYGIENE,
        "    if sys._getframe(1).f_code is not _BOOTSTRAP:\n",
        "    if False:\n",
        _K175,
        (_OUTSIDE + "test_any_other_caller_of_print_exc_gets_the_interpreter_s_own",),
    ),
    # Held past the settings hook: the child's refusal of the api's settings keeps no words.
    (
        "spawn175-past-the-settings-hook",
        _HYGIENE,
        "    _uncaught(type(exc), exc, exc.__traceback__ if exc is not None else None)\n",
        "    _report(UNCAUGHT, (), type(exc), exc,"
        " exc.__traceback__ if exc is not None else None)\n",
        _K175,
        (f"{_REFUSAL175}[workers]", f"{_REFUSAL175}[reload]"),
    ),
]

# --- #215: an exit that ends the one process or a child `multiprocessing` started, whose
# text, when its code is neither an integer nor None, is a known limit of rule 20's. Held by
# the pins in `tests/test_outside_logging.py` (uvicorn under `--workers 2` and `--reload`,
# with each initial worker's own word that it reached the exit, and both shapes' exit
# status and output for each code `EXITS` lists) and by the scan of the app's own exits.
# Each mutant changes what the pins say is printed, or breaks the scan's premise: a child's
# text exit held, every child exit rewritten, the one process's held at the import the rows
# exit in, the hooks that hold the two codes the readers part at undone, an initial worker
# that never reaches the exit, a text exit in a module the api imports, one with two
# arguments, the scan reading only the first argument, and the recovery command, the one
# module whose exits carry text, imported by the api.
_OUTSIDE_FILE = ROOT / "tests/test_outside_logging.py"
_TEXT215 = _OUTSIDE + "test_a_spawned_child_s_text_exit_is_printed_as_its_text"
_STATUS215 = _OUTSIDE + "test_an_exit_s_status_and_what_each_shape_writes"
_SCAN215 = _OUTSIDE + "test_no_module_the_api_imports_exits_with_text"
_K215 = "text_exit or an_exit_s_status or exits_with_text or exit_scan"


def _child_exit_held(held_when: str) -> str:
    """A hold of a child's exit: the bootstrap's `finally` calls `_exit_function` with the
    exit in hand, and a code rewritten there is the one its `except SystemExit` reads."""
    return (
        "    traceback.print_exc = _child_ended\n"
        "    import multiprocessing.util as _util\n"
        "    _exit_function = _util._exit_function\n"
        "    def _held(*args, **kwargs):\n"
        "        exc = sys.exception()\n"
        f"        if isinstance(exc, SystemExit) and {held_when}:\n"
        "            exc.code = 1\n"
        "        return _exit_function(*args, **kwargs)\n"
        "    _util._exit_function = _held\n"
    )


CASES += [
    # A child's text exit held: the bootstrap writes nothing of it, as the pins say it does.
    (
        "exit215-child-held",
        _HYGIENE,
        "    traceback.print_exc = _child_ended\n",
        _child_exit_held("not (exc.code is None or isinstance(exc.code, int))"),
        _K215,
        (f"{_TEXT215}[workers]", f"{_TEXT215}[reload]", f"{_STATUS215}[child-text]"),
    ),
    # Every child exit rewritten: an integer's status and None's are lost.
    (
        "exit215-every-child-exit",
        _HYGIENE,
        "    traceback.print_exc = _child_ended\n",
        _child_exit_held("True"),
        _K215,
        (f"{_STATUS215}[child-integer]", f"{_STATUS215}[child-None]"),
    ),
    # The one process's text exit held where the rows exit, at `app.main`'s import of
    # `app.mcp`: the interpreter writes nothing of it.
    (
        "exit215-one-process-held",
        _MAIN,
        "from app.mcp import freeze_declarations, mcp\n",
        "try:\n"
        "    from app.mcp import freeze_declarations, mcp\n"
        "except SystemExit as exc:\n"
        "    if exc.code is None or isinstance(exc.code, int):\n"
        "        raise\n"
        "    raise SystemExit(1) from None\n",
        _K215,
        (f"{_STATUS215}[one process-text]", f"{_STATUS215}[child-text]"),
    ),
    # A module the api imports ends a process with text: the known limit's premise is gone.
    (
        "exit215-app-exits-with-text",
        _MAIN,
        "install_log_hygiene()\n\nimport asyncio\n",
        "install_log_hygiene()\n\nif __name__ == '__never__':\n"
        "    raise SystemExit('stopped: ' + __name__)\n\nimport asyncio\n",
        _K215,
        (_SCAN215,),
    ),
    # The api imports the recovery command, whose exits carry text.
    (
        "exit215-api-imports-recovery",
        _MAIN,
        "from app.log_hygiene import hold_settings_refusal\n",
        "from app.log_hygiene import hold_settings_refusal\nimport app.auth.recovery\n",
        _K215,
        (_SCAN215,),
    ),
    # An exit with two arguments, whose code is a tuple both readers write as text.
    (
        "exit215-app-exits-with-two-arguments",
        _MAIN,
        "install_log_hygiene()\n\nimport asyncio\n",
        "install_log_hygiene()\n\nif __name__ == '__never__':\n"
        "    raise SystemExit(1, 'stopped: ' + __name__)\n\nimport asyncio\n",
        _K215,
        (_SCAN215,),
    ),
    # The scan reading the first argument alone, so `SystemExit(1, "…")` passes it.
    (
        "exit215-scan-first-argument",
        _OUTSIDE_FILE,
        "            len(given) == 1\n            and isinstance(only, ast.Constant)\n",
        "            isinstance(only, ast.Constant)\n",
        _K215,
        (_OUTSIDE + "test_the_exit_scan_sees_a_text_exit",),
    ),
    # The scan reading a keyword's value as an argument, so `SystemExit(code=1)` passes it.
    (
        "exit215-scan-keyword-read",
        _OUTSIDE_FILE,
        "        if node.keywords:\n            lines.append(node.lineno)\n            continue\n",
        "",
        _K215,
        (_OUTSIDE + "test_the_exit_scan_sees_a_text_exit",),
    ),
    # The child's exception Python ignores, as `2**100` leaves one,
    # written by the interpreter's own hook, message and all.
    (
        "exit215-large-integer-unheld",
        _HYGIENE,
        "    sys.unraisablehook = _unraisable\n",
        "",
        _K215,
        (f"{_STATUS215}[child-too large]",),
    ),
    # The child's exception nothing caught, as a code whose `str()` raises leaves one,
    # written by the interpreter's own hook, message and all.
    (
        "exit215-unprintable-unheld",
        _HYGIENE,
        "            _report(UNCAUGHT, (), exc_type, exc_value, tb)\n",
        "            sys.__excepthook__(exc_type, exc_value, tb)\n",
        _K215,
        (f"{_STATUS215}[child-unprintable]",),
    ),
    # The second initial worker never reaches the exit, while the first and its restarts
    # write the text: a count of text lines alone cannot tell.
    (
        "exit215-initial-worker-parked",
        _OUTSIDE_FILE,
        '    "        (REACHED / multiprocessing.current_process().name)'
        '.write_text(str(held))\\n"\n',
        "    \"        if multiprocessing.current_process().name == 'SpawnProcess-2':\\n\"\n"
        "    \"            __import__('time').sleep(3600)\\n\"\n"
        '    "        (REACHED / multiprocessing.current_process().name)'
        '.write_text(str(held))\\n"\n',
        _K215,
        (f"{_TEXT215}[workers]",),
    ),
]

# --- #222: a supervisor the spawned-child rows start outlives a runner that ends without
# unwinding Python. Held by the drives in `tests/test_outside_logging.py`, each a real
# pytest over a probe that starts a supervisor of each shape and stalls their children,
# ended by SIGTERM, by SIGINT while `_at_once`'s threads wait, and by this harness's own
# limit, and by the stop test: no lifeline, the lifeline's kill reaching the supervisor
# alone and not its children, the keeper ending at the stop's SIGTERM before the
# supervisor has stopped, threads a ^C waits for, and a supervisor in the runner's session.
# The keeper is `tests/keeper.py`'s since #230, which moved it there.
_KEEPER_FILE = ROOT / "tests/keeper.py"
_ENDS222 = _OUTSIDE + "test_a_runner_s_supervisors_go_with_it_however_it_ends"
_EACH222 = (f"{_ENDS222}[SIGTERM]", f"{_ENDS222}[SIGINT]", f"{_ENDS222}[limit]")
_K222 = "go_with_it or stop_ends"
CASES += [
    # #222's defect: nothing ends the supervisor when the runner goes without a `finally`.
    (
        "orphan222-no-lifeline",
        _KEEPER_FILE,
        '    "threading.Thread(target=lifeline, daemon=True).start()\\n"\n',
        "",
        _K222,
        _EACH222,
    ),
    # The lifeline kills the supervisor alone: its children live on in the group.
    (
        "orphan222-supervisor-alone",
        _KEEPER_FILE,
        '    "    os.killpg(os.getpid(), signal.SIGKILL)\\n"\n',
        '    "    server.kill()\\n"\n',
        _K222,
        _EACH222,
    ),
    # The keeper ends at the stop's SIGTERM, so the runner's wait ends with the supervisor
    # still stopping.
    (
        "orphan222-keeper-ends-at-sigterm",
        _KEEPER_FILE,
        '    "signal.signal(signal.SIGTERM, lambda *_: None)\\n"\n',
        "",
        _K222,
        (_OUTSIDE + "test_the_runner_s_stop_ends_once_the_supervisor_has_stopped",),
    ),
    # Threads a ^C's exit waits for, as a thread pool's are, for as long as a row waits.
    (
        "orphan222-threads-joined",
        _OUTSIDE_FILE,
        "    threads = [threading.Thread(target=call, args=item, daemon=True) for item in",
        "    threads = [threading.Thread(target=call, args=item, daemon=False) for item in",
        _K222,
        (f"{_ENDS222}[SIGINT]",),
    ),
    # The supervisor in the runner's own session: no group of its own to end it by.
    (
        "orphan222-runner-s-session",
        _KEEPER_FILE,
        "        start_new_session=True,\n",
        "",
        _K222,
        _EACH222,
    ),
]

# --- #230: a process a test starts that does not end on its own outlives a runner sent
# SIGTERM alone, unless the keeper leads it. Held by #222's drive, whose runner also holds
# up a server `serving` started and a command `without_a_terminal` started, and which
# reads every process descending from the runner: each started bare, the base's way (a
# server in the runner's group, a command in a session of its own), and the keeper's two
# new arguments dropped, held by a real server's test and by the prompt's.
_TYPED230 = "tests/test_recovery_stdin.py::test_a_typed_password_that_cannot_be_read_is_refused"
CASES += [
    # A real server in the runner's own group, stopped by nothing a SIGTERM leaves.
    (
        "orphan230-served-bare",
        _KEEPER_FILE,
        """        supervised(
            command,
            {**os.environ, "AUTH_MODE": "local", **(env or {})},
            output,
            output,
            pass_fds=[listener.fileno()],
        ) as process,
""",
        """        contextlib.nullcontext(
            subprocess.Popen(
                command,
                env={**os.environ, "AUTH_MODE": "local", **(env or {})},
                stdout=output,
                stderr=output,
                cwd=BACKEND,
                pass_fds=[listener.fileno()],
            )
        ) as process,
""",
        "go_with_it",
        _EACH222,
    ),
    # A command with no terminal in a session of its own, which no kill of the runner's
    # group reaches and nothing else stops.
    (
        "orphan230-no-terminal-bare",
        _KEEPER_FILE,
        "        with supervised(command, env, out, err, cwd, stdin=source.fileno()) as process:\n",
        "        with contextlib.nullcontext(subprocess.Popen(command, env=env, cwd=cwd, "
        "stdin=source, stdout=out, stderr=err, start_new_session=True)) as process:\n",
        "go_with_it",
        _EACH222,
    ),
    # The keeper hands its command none of the descriptors it was given to keep: the
    # socket the test bound is closed in the server.
    (
        "orphan230-keeper-keeps-no-socket",
        _KEEPER_FILE,
        "    \"    pass_fds=[int(fd) for fd in kept.split(',') if fd],\\n\"\n",
        "",
        "access_logs_keep_requests",
        (
            "tests/test_access_logging.py::"
            "test_access_logs_keep_requests_without_oauth_query_credentials[h11]",
        ),
    ),
    # The keeper's command reads `/dev/null`, not what the test gave it: the password
    # typed is never read.
    (
        "orphan230-keeper-gives-no-stdin",
        _KEEPER_FILE,
        '    "    stdin=int(given) if given else subprocess.DEVNULL,\\n"\n',
        '    "    stdin=subprocess.DEVNULL,\\n"\n',
        "typed_password_that_cannot_be_read",
        (f"{_TYPED230}[asyncio-non-ascii-strict]",),
    ),
]


# --- #153: what an accepted `prune-audit --older-than-days` becomes. Held by the
# accepted values on `recovery`'s pinned clock, each parsed and each carried through
# `_prune_audit` to the database, and by the calendar's bound on each state of the clock:
# `_days` returning a constant (the mutant #151's review made), the default changed, the
# cutoff counted from another count than the one parsed, and the report naming another.
_T153 = _SIC + "test_an_accepted_older_than_days_is_the_count_written"
_DB153 = _SIC + "test_an_accepted_older_than_days_prunes_only_what_is_before_its_cutoff"
_BOUND153 = _SIC + "test_older_than_days_at_the_calendars_bound_prunes_and_the_next_day_is_refused"
_K153 = "sign_in_changes and older_than_days"
CASES += [
    # Every accepted count prunes by 180 days, whatever the operator asked for.
    (
        "prune153-days-constant",
        _RECOVERY119,
        "    return days\n",
        "    return 180\n",
        _K153,
        (
            f"{_T153}[one-midnight]",
            f"{_DB153}[asyncio-one-midnight]",
            f"{_BOUND153}[asyncio-midnight]",
        ),
    ),
    # The flag left off prunes by another period than the 180 days its help names.
    (
        "prune153-default-changed",
        _RECOVERY119,
        "        default=180,\n",
        "        default=90,\n",
        _K153,
        (f"{_T153}[omitted-midnight]", f"{_DB153}[asyncio-omitted-midnight]"),
    ),
    # The count parsed, and not carried: the prune counts back the default from now.
    (
        "prune153-cutoff-not-carried",
        _RECOVERY119,
        "    before = datetime.now(UTC) - timedelta(days=older_than_days)\n",
        "    before = datetime.now(UTC) - timedelta(days=180)\n",
        _K153,
        (f"{_DB153}[asyncio-one-midnight]", f"{_BOUND153}[asyncio-a-year-on]"),
    ),
    # The report names another count than the one the prune counted back.
    (
        "prune153-report-names-the-default",
        _RECOVERY119,
        '    print(f"Deleted {deleted} audit event(s) older than {args.older_than_days} days.")\n',
        '    print(f"Deleted {deleted} audit event(s) older than 180 days.")\n',
        _K153,
        (f"{_DB153}[asyncio-one-midnight]", f"{_BOUND153}[asyncio-last-microsecond]"),
    ),
]

# --- #201: AUDIT_RETENTION_DAYS and `prune-audit --older-than-days` judge a count by one
# predicate, `counts_back_from_now`. Held by one table of counts on a clock pinned in three
# states, with a local zone whose date is not UTC's, which drives both entry points, and by
# each entry point's own tests: the setting's validator, and `_days`, each going back to a
# check of its own (the floor alone), and the predicate reading the local wall time.
_SAME201 = f"{_T154}test_both_entry_points_accept_and_refuse_the_same_counts"
_K201 = "test_settings_errors and same_counts"
CASES += [
    (
        "one201-setting-own-check",
        _CONFIG61,
        "        if not counts_back_from_now(value):\n",
        "        if value < 1:\n",
        "test_settings_errors and (same_counts or calendars_on_the_day)",
        (
            f"{_SAME201}[midnight-west-a-day-past]",
            f"{_SAME201}[a-year-on-past-timedelta]",
            f"{_DAY154}[a-year-on]",
        ),
    ),
    (
        "one201-flag-own-check",
        _RECOVERY119,
        "    if not counts_back_from_now(days):\n",
        "    if days < 1:\n",
        f"({_K201}) or ({_K153}) or (sign_in_changes and parser and days)",
        (
            f"{_SAME201}[midnight-west-a-day-past]",
            f"{_SAME201}[a-year-on-past-timedelta]",
            f"{_BOUND153}[asyncio-midnight]",
            *_rows119("prune-audit-days-past-the-calendar"),
        ),
    ),
    # The naive read: the local wall time, whose date can be a day either side of UTC's,
    # the clock every prune counts back on. #154's and #153's pins return one instant for
    # any zone, so only #201's local zone sees it.
    (
        "one201-naive-clock",
        _CONFIG61,
        "        datetime.now(UTC) - timedelta(days=days)\n",
        "        datetime.now() - timedelta(days=days)\n",
        _K201,
        (
            f"{_SAME201}[midnight-west-the-bound]",
            f"{_SAME201}[last-microsecond-east-a-day-past]",
        ),
    ),
]

# --- #211: a count of days is ASCII digits, in AUDIT_RETENTION_DAYS and `prune-audit
# --older-than-days` alike, read by `config.days_written`. Held by one table of spellings
# that drives both entry points (and the rows of #119's matrix the operator runs), and by
# the test of a count handed over as a number: each place the grammar is asked going back
# to a reader of its own (pydantic's conversion, `int()`), and the grammar's own parts
# (the whitespace it trims, the digits it reads, the whole text matched, leading zeros
# counted, a count past what `timedelta` holds read without `int()`), and a bool read as
# a count.
_SPELL211 = f"{_T154}test_both_entry_points_read_a_count_in_one_grammar"
_HANDED211 = f"{_T154}test_a_count_handed_over_as_a_number_is_judged_by_the_range"
_K211 = "test_settings_errors and (one_grammar or handed_over)"
_READ211 = "        days = days_written(value) if isinstance(value, str) else None\n"
CASES += [
    # The setting's validator asks no grammar: pydantic converts the text itself.
    (
        "gram211-setting-not-asked",
        _CONFIG61,
        '    @field_validator("audit_retention_days", mode="before")\n',
        "",
        _K211,
        (f"{_SPELL211}[plus]", f"{_SPELL211}[point-zero]", f"{_SPELL211}[past-int-digits]"),
    ),
    # The setting's validator reads with `int()`, the flag's reader before #211.
    (
        "gram211-setting-asks-int",
        _CONFIG61,
        _READ211,
        "        days = int(value) if isinstance(value, str) else None\n",
        _K211,
        (f"{_SPELL211}[fullwidth]", f"{_SPELL211}[underscore]"),
    ),
    # `_days` reads with `int()`, as it did before #211.
    (
        "gram211-flag-asks-int",
        _RECOVERY119,
        "    days = days_written(raw)\n",
        "    days = int(raw)\n",
        f"{_K211} or (sign_in_changes and parser and days)",
        (
            f"{_SPELL211}[fullwidth]",
            f"{_SPELL211}[zeros-past-int-digits]",
            *_rows119("prune-audit-days-plus"),
        ),
    ),
    # Unicode's whitespace trimmed, as `str.strip()` and `int()` trim it.
    (
        "gram211-unicode-whitespace",
        _CONFIG61,
        "    digits = text.strip(_ASCII_SPACE)\n",
        "    digits = text.strip()\n",
        f"{_K211} or (sign_in_changes and parser and days)",
        (
            f"{_SPELL211}[no-break-space-before]",
            f"{_SPELL211}[ideographic-space]",
            *_rows119("prune-audit-days-no-break-space"),
        ),
    ),
    # Any script's decimal digits read, as `int()` reads them.
    (
        "gram211-any-digits",
        _CONFIG61,
        '_DAY_DIGITS = re.compile(r"[0-9]+")\n',
        '_DAY_DIGITS = re.compile(r"\\d+")\n',
        f"{_K211} or (sign_in_changes and parser and days)",
        (
            f"{_SPELL211}[fullwidth]",
            f"{_SPELL211}[arabic-indic]",
            *_rows119("prune-audit-days-fullwidth"),
        ),
    ),
    # The digits matched at the start of the text only: what follows them is read too.
    (
        "gram211-prefix-matched",
        _CONFIG61,
        "    if not _DAY_DIGITS.fullmatch(digits):\n",
        "    if not _DAY_DIGITS.match(digits):\n",
        _K211,
        (f"{_SPELL211}[point-zero]", f"{_SPELL211}[a-unit]"),
    ),
    # Leading zeros counted as significant: zeros past `timedelta`'s digits are read as a
    # count past what it holds.
    (
        "gram211-zeros-significant",
        _CONFIG61,
        '    significant = digits.lstrip("0") or "0"\n',
        "    significant = digits\n",
        _K211,
        (f"{_SPELL211}[zeros-past-int-digits]",),
    ),
    # A count past what `timedelta` holds converted by `int()`, which refuses one past
    # its own limit in its own words.
    (
        "gram211-long-count-to-int",
        _CONFIG61,
        "    if len(significant) > _MOST_DAY_DIGITS:\n",
        "    if False:\n",
        _K211,
        (f"{_SPELL211}[past-int-digits]",),
    ),
    # A bool read as the count it is to Python.
    (
        "gram211-bool-a-count",
        _CONFIG61,
        "    if value is None or (isinstance(value, int) and not isinstance(value, bool)):\n",
        "    if value is None or isinstance(value, int):\n",
        _K211,
        (f"{_HANDED211}[a-bool]",),
    ),
]

# --- #212: both prune cutoffs count back on the UTC clock. Held by a clock pinned with a
# local zone whose date is a day behind UTC's and one a day ahead, in each cutoff's own
# module, with rows either side of the UTC cutoff and the prune's own row: each cutoff
# reading the local wall time. #153's and #154's pins return one instant for any zone, so
# no earlier test sees either; asyncpg reads the naive cutoff in the host's zone, so the
# rows move by the pinned zone's offset less the host's, and the prune's own row records a
# cutoff with no offset on any host.
_PASS212 = f"{_T154}test_the_retention_pass_counts_back_on_the_utc_clock"
_CMD212 = f"{_SIC}test_prune_audit_counts_back_on_the_utc_clock"
CASES += [
    (
        "naive212-retention-cutoff",
        _AUDIT,
        "before=datetime.now(UTC) - timedelta(days=days))\n",
        "before=datetime.now() - timedelta(days=days))\n",
        "test_settings_errors and utc_clock",
        (f"{_PASS212}[1-midnight-west]", f"{_PASS212}[1-last-microsecond-east]"),
    ),
    (
        "naive212-prune-audit-cutoff",
        _RECOVERY119,
        "    before = datetime.now(UTC) - timedelta(days=older_than_days)\n",
        "    before = datetime.now() - timedelta(days=older_than_days)\n",
        "sign_in_changes and utc_clock",
        (f"{_CMD212}[asyncio-one-midnight-west]", f"{_CMD212}[asyncio-one-last-microsecond-east]"),
    ),
]

# --- #221: WEB_PORT and POSTGRES_PORT trim ASCII's six whitespace characters, the set
# `config._ASCII_SPACE` names, and nothing else. Held by one table of spellings driven
# through both settings: each validator trimming `str.strip()`'s set again, and WEB_PORT
# reading Unicode space alone as blank.
_PORT221 = f"{_T61}test_a_port_setting_trims_ascii_whitespace_alone"
_K221 = "test_settings_errors and port_setting"
CASES += [
    (
        "ascii221-web-port-unicode-trim",
        _CONFIG61,
        "        # it there as a port, so the API refuses it too, in the port's sentence.\n"
        '        text = str(value).strip(_ASCII_SPACE) if value is not None else ""\n',
        "        # it there as a port, so the API refuses it too, in the port's sentence.\n"
        '        text = str(value).strip() if value is not None else ""\n',
        _K221,
        (
            f"{_PORT221}[no-break-space-before-web_port]",
            f"{_PORT221}[ideographic-space-after-web_port]",
            f"{_PORT221}[file-separator-before-web_port]",
        ),
    ),
    (
        "ascii221-postgres-port-unicode-trim",
        _CONFIG61,
        "        # whitespace alone, as every setting is (#221).\n"
        '        text = str(value).strip(_ASCII_SPACE) if value is not None else ""\n',
        "        # whitespace alone, as every setting is (#221).\n"
        '        text = str(value).strip() if value is not None else ""\n',
        _K221,
        (
            f"{_PORT221}[no-break-space-before-postgres_port]",
            f"{_PORT221}[ideographic-space-after-postgres_port]",
            f"{_PORT221}[file-separator-before-postgres_port]",
        ),
    ),
    # Unicode space alone read as WEB_PORT's blank, Compose's default.
    (
        "ascii221-web-port-unicode-blank",
        _CONFIG61,
        "        if not text:\n            return DEFAULT_WEB_PORT\n",
        "        if not text.strip():\n            return DEFAULT_WEB_PORT\n",
        _K221,
        (
            f"{_PORT221}[no-break-space-alone-web_port]",
            f"{_PORT221}[next-line-alone-web_port]",
        ),
    ),
]

# --- #217: the API's command takes no uvicorn option from the environment. Held by
# tests/test_uvicorn_environment.py: the image's command put back to uvicorn's own, the
# refusal skipped, each half of what it refuses (the declared names, the other names with
# the prefix) and of what it reads (click's two sources of a name), a value or a name's
# case read, the refusal's status and sentences, uvicorn run without its arguments
# or its name, and (round 1) the process's own arguments dropped, proxy headers turned on
# in the image's command, and the launch configuration's starter put back to uvicorn's own
# or without `--no-proxy-headers`.
_LAUNCH217 = ROOT / "app/launch.py"
_LAUNCH_CONFIG217 = ROOT.parent / ".claude/launch.json"
_UE217 = "tests/test_uvicorn_environment.py::"
_NAMES217 = _UE217 + "test_refusal_names_each_declared_variable"
_OTHERS217 = _UE217 + "test_refusal_counts_a_variable_uvicorn_does_not_declare"
_RUNS217 = _UE217 + "test_without_a_uvicorn_variable_the_launcher_runs_uvicorn"
_K217 = "test_uvicorn_environment and not reads_each_variable and not unlaunched"
CASES += [
    (
        "env217-image-command",
        ROOT / "Dockerfile",
        'CMD ["python", "-m", "app.launch", "app.main:app",',
        'CMD ["uvicorn", "app.main:app",',
        "test_uvicorn_environment and image_s_command",
        tuple(
            f"{_UE217}test_the_image_s_command_refuses_before_uvicorn_reads[{row}]"
            for row in ("factory", "http", "reload", "lifespan", "env-file", "version")
        ),
    ),
    (
        "env217-no-refusal",
        _LAUNCH217,
        "    if named or others:\n",
        "    if False:\n",
        _K217,
        (f"{_NAMES217}[UVICORN_RELOAD]", f"{_OTHERS217}[undeclared]"),
    ),
    (
        "env217-others-pass",
        _LAUNCH217,
        "    if named or others:\n",
        "    if named:\n",
        _K217,
        (f"{_OTHERS217}[undeclared]", f"{_OTHERS217}[flag-spelling]"),
    ),
    (
        "env217-reads-value",
        _LAUNCH217,
        "    named = tuple(sorted(name for name in DECLARED if name in environ))\n",
        "    named = tuple(sorted(name for name in DECLARED if environ.get(name)))\n",
        _K217,
        (_UE217 + "test_refusal_reads_no_value[UVICORN_RELOAD-empty]",),
    ),
    (
        "env217-names-the-operator-s",
        _LAUNCH217,
        "    named = tuple(sorted(name for name in DECLARED if name in environ))\n",
        "    named = tuple(sorted(name for name in environ if name.startswith(PREFIX)))\n",
        _K217,
        (f"{_OTHERS217}[undeclared]", f"{_OTHERS217}[control]"),
    ),
    (
        "env217-prefix-anywhere",
        _LAUNCH217,
        "if name.startswith(PREFIX) and name not in DECLARED)",
        "if PREFIX in name and name not in DECLARED)",
        _K217,
        (f"{_RUNS217}[inner-prefix]",),
    ),
    (
        "env217-case-folded",
        _LAUNCH217,
        "if name.startswith(PREFIX) and name not in DECLARED)",
        "if name.upper().startswith(PREFIX) and name not in DECLARED)",
        _K217,
        (f"{_RUNS217}[lower-case]",),
    ),
    (
        "env217-no-auto-names",
        _LAUNCH217,
        "        if prefix and isinstance(param, click.Option)",
        "        if False and isinstance(param, click.Option)",
        _K217,
        (_UE217 + "test_the_launcher_refuses_by_name_every_variable_the_sweep_found",),
    ),
    (
        "env217-no-own-envvar",
        _LAUNCH217,
        "        if isinstance(param.envvar, str):\n            names.add(param.envvar)\n",
        "        if isinstance(param.envvar, str):\n            pass\n",
        _K217,
        (
            _UE217 + "test_the_launcher_refuses_by_name_every_variable_the_sweep_found",
            f"{_NAMES217}[UVICORN_APP]",
        ),
    ),
    (
        "env217-status",
        _LAUNCH217,
        "    raise SystemExit(1)\n",
        "    raise SystemExit(0)\n",
        _K217,
        (f"{_NAMES217}[UVICORN_FACTORY]",),
    ),
    (
        "env217-no-remedy",
        _LAUNCH217,
        "    lines.append(REMEDY)\n",
        "",
        _K217,
        (f"{_NAMES217}[UVICORN_HTTP]",),
    ),
    (
        "env217-plural",
        _LAUNCH217,
        's="" if others == 1 else "s"',
        's="s"',
        _K217,
        (f"{_OTHERS217}[bare-prefix]",),
    ),
    (
        "env217-no-arguments",
        _LAUNCH217,
        '    uvicorn_main(args=argv, prog_name="uvicorn")\n',
        '    uvicorn_main(prog_name="uvicorn")\n',
        _K217,
        (f"{_RUNS217}[none]",),
    ),
    (
        "env217-no-name",
        _LAUNCH217,
        '    uvicorn_main(args=argv, prog_name="uvicorn")\n',
        "    uvicorn_main(args=argv)\n",
        _K217,
        (f"{_RUNS217}[web-concurrency]",),
    ),
    # Round 1's two survivors (Sol's probes) and the launch configuration's starter.
    (
        "env217-argv-empty",
        _LAUNCH217,
        '    uvicorn_main(args=argv, prog_name="uvicorn")\n',
        '    uvicorn_main(args=argv or [], prog_name="uvicorn")\n',
        "test_uvicorn_environment and own_command_line",
        (f"{_UE217}test_the_launcher_hands_uvicorn_its_own_command_line",),
    ),
    (
        "env217-proxy-headers",
        ROOT / "Dockerfile",
        '"--no-proxy-headers", "--workers", "1"]',
        '"--proxy-headers", "--workers", "1"]',
        "test_uvicorn_environment and no_proxy_headers",
        (f"{_UE217}test_the_commands_take_no_proxy_headers_and_no_root_path[image-1]",),
    ),
    (
        "env217-launch-config",
        _LAUNCH_CONFIG217,
        '"run", "--project", "backend", "python", "-m", "app.launch",',
        '"run", "--project", "backend", "uvicorn",',
        "test_uvicorn_environment and launch_configuration",
        tuple(
            f"{_UE217}test_the_launch_configuration_s_starter_refuses_before_uvicorn_reads[{row}]"
            for row in ("factory", "http", "reload", "lifespan", "env-file", "version")
        ),
    ),
    (
        "env217-launch-config-proxy",
        _LAUNCH_CONFIG217,
        '"--app-dir", "backend", "--no-proxy-headers"',
        '"--app-dir", "backend"',
        "test_uvicorn_environment and no_proxy_headers",
        (f"{_UE217}test_the_commands_take_no_proxy_headers_and_no_root_path[launch-config-4]",),
    ),
]

# --- #216: the API's command runs one worker. Held by tests/test_uvicorn_environment.py:
# the launcher's `Config` never installed or left installed, the count refused at three,
# a count under `--reload` refused, the source named the other way round, the remedy for
# one source given for both, a `WEB_CONCURRENCY` `int()` cannot read left to uvicorn's
# `ValueError`, and the image's command without its `--workers 1`.
_UE216 = "tests/test_uvicorn_environment.py::"
_JUDGES216 = _UE216 + "test_one_worker_judges_the_count_uvicorn_resolves"
_STARTERS216 = _UE216 + "test_more_than_one_worker_is_refused_once_and_the_parent_ends"
_K216 = "test_uvicorn_environment and (one_worker or more_than_one_worker)"
CASES += [
    (
        "one216-not-installed",
        _LAUNCH217,
        "    COMMAND_MODULE.Config = one_worker(built)\n",
        "    COMMAND_MODULE.Config = built\n",
        _K216,
        (
            _UE216 + "test_the_launcher_runs_uvicorn_with_the_one_worker_config",
            f"{_STARTERS216}[image-workers-2]",
            f"{_STARTERS216}[dev-web-concurrency-2]",
        ),
    ),
    (
        "one216-not-restored",
        _LAUNCH217,
        "    finally:\n        COMMAND_MODULE.Config = built\n",
        "    finally:\n        pass\n",
        _K216,
        (_UE216 + "test_the_launcher_runs_uvicorn_with_the_one_worker_config",),
    ),
    (
        "one216-counts-from-three",
        _LAUNCH217,
        "        if built.workers > 1 and not built.should_reload:\n",
        "        if built.workers > 2 and not built.should_reload:\n",
        _K216,
        (
            f"{_JUDGES216}[workers-2]",
            f"{_JUDGES216}[env-2]",
            f"{_STARTERS216}[image-workers-2]",
        ),
    ),
    (
        "one216-refuses-under-reload",
        _LAUNCH217,
        "        if built.workers > 1 and not built.should_reload:\n",
        "        if built.workers > 1:\n",
        _K216,
        (f"{_JUDGES216}[workers-2-reload]", f"{_JUDGES216}[env-2-reload]"),
    ),
    (
        "one216-source-swapped",
        _LAUNCH217,
        'source = "WEB_CONCURRENCY" if kwargs.get("workers") is None else "--workers"',
        'source = "--workers" if kwargs.get("workers") is None else "WEB_CONCURRENCY"',
        _K216,
        (f"{_JUDGES216}[workers-2]", f"{_STARTERS216}[dev-web-concurrency-2]"),
    ),
    (
        "one216-one-remedy",
        _LAUNCH217,
        "(WORKERS_HEADING, what, WORKERS_REMEDY[source])",
        '(WORKERS_HEADING, what, WORKERS_REMEDY["--workers"])',
        _K216,
        (f"{_JUDGES216}[env-2]", f"{_JUDGES216}[env-placeholder]"),
    ),
    (
        "one216-unread-left-to-uvicorn",
        _LAUNCH217,
        "    except ValueError:\n        return True\n",
        "    except ValueError:\n        return False\n",
        _K216,
        (
            f"{_JUDGES216}[env-placeholder]",
            f"{_JUDGES216}[env-past-digit-limit]",
            _UE216 + "test_one_worker_reads_an_env_file_s_count_as_uvicorn_does[file-unreadable]",
        ),
    ),
    (
        "one216-image-without-one-worker",
        ROOT / "Dockerfile",
        '"--no-proxy-headers", "--workers", "1"]',
        '"--no-proxy-headers"]',
        "test_uvicorn_environment and web_concurrency",
        (_UE216 + "test_the_image_s_command_with_web_concurrency_starts_one_server",),
    ),
    # CI's part 4 at the PR's first head: the hygiene test built uvicorn's `Config` with
    # its default logging, which left handlers on a stream `capsys` had closed.
    (
        "one216-hygiene-logging",
        ROOT / "tests/test_deployment_hygiene.py",
        'Config(app, workers=kwargs["workers"], log_config=None)',
        'Config(app, workers=kwargs["workers"])',
        "test_deployment_hygiene and packaged_worker",
        (
            "tests/test_deployment_hygiene.py::"
            "test_packaged_worker_count_ignores_environment[None-None-workers0]",
        ),
    ),
]

# --- #244: the launcher's `Config` leaves a `ValueError` other than the count's alone.
# Held by tests/test_uvicorn_environment.py's rows over a real invalid logging
# configuration: the translation made to refuse on every `ValueError`, without asking
# where the count came from, and without asking whether the count is unreadable.
_OTHER244 = _UE216 + "test_one_worker_leaves_another_startup_error_alone"
_TRANSLATED244 = (
    '            if source == "WEB_CONCURRENCY"'
    ' and _unreadable(os.environ.get("WEB_CONCURRENCY")):\n'
)
_K244 = "test_uvicorn_environment and one_worker"
CASES += [
    (
        "one244-every-valueerror-refused",
        _LAUNCH217,
        _TRANSLATED244,
        "            if True:\n",
        _K244,
        (
            f"{_OTHER244}[web-concurrency-absent]",
            f"{_OTHER244}[web-concurrency-1]",
            f"{_OTHER244}[workers-1-beside-unreadable]",
        ),
    ),
    (
        "one244-source-unchecked",
        _LAUNCH217,
        _TRANSLATED244,
        '            if _unreadable(os.environ.get("WEB_CONCURRENCY")):\n',
        _K244,
        (f"{_OTHER244}[workers-1-beside-unreadable]",),
    ),
    (
        "one244-unreadable-unchecked",
        _LAUNCH217,
        _TRANSLATED244,
        '            if source == "WEB_CONCURRENCY":\n',
        _K244,
        (f"{_OTHER244}[web-concurrency-absent]", f"{_OTHER244}[web-concurrency-2]"),
    ),
]

# #227: AUTH_MODE, OIDC_ISSUER, MCP_OAUTH_SIGNING_KEY and `split_csv` (ALLOWED_ORIGINS and
# MCP_OAUTH_ALLOWED_REDIRECT_URIS, judged and read through it) trim ASCII's six, and the
# three URL settings refuse any other space at an edge in their own sentence. A case for
# each trim put back to `str.strip()`'s set, and for each edge check removed.
_TRIM227 = f"{_T61}test_five_settings_trim_ascii_whitespace_alone"
_K227 = "test_settings_errors and (five_settings or trimmed_setting or accepted_list_entry)"
CASES += [
    (
        "ascii227-split-csv-unicode-trim",
        _CONFIG61,
        '    texts = (text.strip(_ASCII_SPACE) for text in value.split(","))\n',
        '    texts = (text.strip() for text in value.split(","))\n',
        _K227,
        (
            f"{_TRIM227}[no-break-space-after-origin]",
            f"{_TRIM227}[ideographic-space-before-origin-second]",
            f"{_TRIM227}[no-break-space-after-pattern]",
            f"{_TRIM227}[file-separator-after-pattern-second]",
        ),
    ),
    (
        "ascii227-auth-mode-unicode-trim",
        _CONFIG61,
        "        mode = value.strip(_ASCII_SPACE).lower()\n",
        "        mode = value.strip().lower()\n",
        _K227,
        (
            f"{_TRIM227}[no-break-space-before-mode-local]",
            f"{_TRIM227}[next-line-after-mode-oidc]",
        ),
    ),
    (
        "ascii227-oidc-issuer-unicode-trim",
        _CONFIG61,
        "        value = value.strip(_ASCII_SPACE)\n"
        "        if not value:\n            return value\n",
        "        value = value.strip()\n        if not value:\n            return value\n",
        _K227,
        (
            f"{_TRIM227}[no-break-space-before-issuer]",
            f"{_TRIM227}[em-space-after-issuer-path]",
        ),
    ),
    (
        "ascii227-signing-key-unicode-trim",
        _CONFIG61,
        "        value = value.strip(_ASCII_SPACE).lower()\n",
        "        value = value.strip().lower()\n",
        _K227,
        (
            f"{_TRIM227}[no-break-space-before-key]",
            f"{_TRIM227}[unit-separator-after-key-upper]",
        ),
    ),
    (
        "ascii227-oidc-issuer-edge-unchecked",
        _CONFIG61,
        "        if _space_at_an_edge(value):\n            raise ValueError(refusal)\n",
        "",
        _K227,
        (
            f"{_TRIM227}[no-break-space-after-issuer]",
            f"{_TRIM227}[line-separator-after-issuer-path]",
        ),
    ),
    (
        "ascii227-redirect-edge-unchecked",
        _CONFIG61,
        "            # Any space but ASCII's at an edge is refused, not dropped (#227).\n"
        "            if _space_at_an_edge(entry):\n"
        "                raise ValueError(refusal)\n"
        "            parsed = _url(entry, where)\n"
        '            if parsed.scheme not in ("http", "https") or not parsed.netloc:\n',
        "            parsed = _url(entry, where)\n"
        '            if parsed.scheme not in ("http", "https") or not parsed.netloc:\n',
        _K227,
        (
            f"{_TRIM227}[no-break-space-after-pattern]",
            f"{_TRIM227}[ideographic-space-after-pattern-second]",
        ),
    ),
    (
        "ascii227-origins-edge-unchecked",
        _CONFIG61,
        "            # Any space but ASCII's at an edge is refused, not dropped (#227).\n"
        "            if _space_at_an_edge(entry):\n"
        "                raise ValueError(refusal)\n"
        "            parsed = _url(entry, where)\n"
        "            authority = _origin_authority(entry)\n",
        "            parsed = _url(entry, where)\n"
        "            authority = _origin_authority(entry)\n",
        _K227,
        (
            f"{_TRIM227}[no-break-space-after-origin]",
            f"{_TRIM227}[em-space-after-origin-second]",
        ),
    ),
]

# #177: choose the record's tenant before checking existence. Only an absent
# tenant can borrow the stored pair's. #143's cases above hold the opposite
# direction (a stored pair taken over a record) and the pair's existence check.
_MISSING177 = _T124 + "test_a_missing_record_tenant_never_stops_a_purge"
_MATRIX177 = _T124 + "test_attribution_by_source_and_usability"
_HELD177 = _T124 + "test_purge_holds_the_ending_tenant_through_insert"
_EACH_PROXY177 = tuple(f"{_PROXY177}[asyncio-{action}-held]" for action in _ACTIONS177)
_EACH_PURGE177 = tuple(f"{_MISSING177}[asyncio-{purge}]" for purge in _READ143)
_CHOSEN177 = "        tenant_id = candidate if candidate in existing else None\n"
_CLIENT177 = '            client = audit.external_reference(str(record.get("client_id") or ""))\n'
CASES += [
    (
        "ending177-record-unchecked",
        _OIDC,
        _CHOSEN177,
        "        tenant_id = candidate if key in records or candidate in existing else None\n",
        "missing_record_tenant",
        _EACH_PURGE177,
    ),
    (
        "ending177-missing-switches-tenant",
        _OIDC,
        _CHOSEN177,
        _CHOSEN177 + "        if tenant_id is None and key in found:\n"
        "            tenant_id = found[key].tenant_id\n",
        "missing_record_tenant",
        _EACH_PURGE177,
    ),
    (
        "ending177-missing-drops-client",
        _OIDC,
        _CLIENT177,
        _CLIENT177 + "            if tenant_id is None:\n                client = None\n",
        "missing_record_tenant",
        _EACH_PURGE177,
    ),
    (
        "ending177-no-tenant-no-fallback",
        _OIDC,
        "        if tenant_id is None and stored is not None:\n",
        "        if record is None and stored is not None:\n",
        "attribution_by_source_and_usability",
        (_MATRIX177,),
    ),
    (
        "ending177-empty-client-borrowed",
        _OIDC,
        _CLIENT177,
        _CLIENT177 + '            if not record.get("client_id") and stored:\n'
        "                client = stored.client\n",
        "attribution_by_source_and_usability",
        (_MATRIX177,),
    ),
    (
        "ending177-invalid-pair-keeps-client",
        _OIDC,
        "        elif tenant_id is not None and stored is not None:\n",
        "        elif stored is not None:\n",
        "attribution_by_source_and_usability",
        (_MATRIX177,),
    ),
    (
        "ending177-tenant-not-held",
        _OIDC,
        "            .with_for_update(read=True, key_share=True)\n",
        "",
        "holds_the_ending_tenant_through_insert and not gone",
        (f"{_HELD177}[asyncio-record]", f"{_HELD177}[asyncio-stored]", *_EACH_PROXY177),
    ),
    (
        "ending177-tenant-held-against-edits",
        _OIDC,
        "            .with_for_update(read=True, key_share=True)\n",
        "            .with_for_update(read=True)\n",
        "holds_the_ending_tenant_through_insert and not gone",
        (f"{_HELD177}[asyncio-record]", f"{_HELD177}[asyncio-stored]", *_EACH_PROXY177),
    ),
    (
        "ending177-proxy-releases-before-insert",
        _PROXY169,
        "        attribution = await stored_attribution_of(session, grant_id)\n",
        "        async with session_scope() as other:\n"
        "            attribution = await stored_attribution_of(other, grant_id)\n",
        "proxy_holds_the_ending and held",
        _EACH_PROXY177,
    ),
    (
        "ending177-proxy-borrows-client",
        _PROXY169,
        'detail=f"client={audit.external_reference(client_id)} {unknown}{reason}",',
        'detail=f"client={attribution.client} {unknown}{reason}",',
        "proxy_holds_the_ending and held",
        _EACH_PROXY177,
    ),
    (
        "ending177-recovery-driver-message",
        _RECOVERY119,
        'return f"Could not complete {action}. Check the stored {state}."',
        "return str(error)",
        "rebind_refuses_a_failed_purge",
        (_SIC + "test_rebind_refuses_a_failed_purge_in_its_own_words",),
    ),
]

# #235: the same quoted row can accompany any failure. Only data and
# constraint errors warrant the stored-state advice that #177 still holds.
_SENTENCE235 = _SIC + "test_rebind_failure_sentence"
_CASE235 = "rebind_failure_sentence"
_UNEXPECTED235 = 'return sentence + "\\n" + log_hygiene._frames(error)'
_CONNECT235 = "except (OSError, asyncpg.PostgresError, asyncpg.ClientConfigurationError):"
_PROVIDER235 = "    except Exception:\n        # The rebind committed."
_LOST235 = _SIC + "test_rebind_lost_commit_reply"
_GROUP235 = _SIC + "test_rebind_unexpected_group_as_a_process"
_INTERRUPT235 = "rebind_interrupted_as_a_process"
_STOP235 = _SIC + "test_" + _INTERRUPT235
_GUARD237 = """    try:
        try:
            return _dispatch(args)
        except auth_service.RecoveryError as exc:
            raise SystemExit(str(exc)) from exc
        except InvalidInputError as exc:
            raise SystemExit(_with_its_flag(exc)) from exc
    except BaseException as stop:
        raise stop from None"""
CASES += [
    (
        "rebind235-unreachable-as-state",
        _RECOVERY119,
        "raise auth_service.RecoveryError(_UNREACHABLE.format(action=action)) from None",
        'raise auth_service.RecoveryError("Could not complete the OIDC rebind. '
        'Check the stored sign-in state.") from None',
        "rebind_unreachable_database",
        (_SIC + "test_rebind_unreachable_database",),
    ),
    (
        "rebind235-connect-message",
        _RECOVERY119,
        "raise auth_service.RecoveryError(_UNREACHABLE.format(action=action)) from None",
        "raise auth_service.RecoveryError(str(sys.exception())) from None",
        _CASE235,
        (_SENTENCE235 + "[refused]",),
    ),
    (
        "rebind235-ignore-driver",
        _RECOVERY119,
        'driver = getattr(error.orig, "__cause__", None)',
        "driver = error.orig",
        _CASE235,
        (_SENTENCE235 + "[disconnect]", _SENTENCE235 + "[data]"),
    ),
    (
        "rebind235-ignore-disconnect",
        _RECOVERY119,
        "if invalidated or isinstance(driver,",
        "if isinstance(driver,",
        _CASE235,
        (_SENTENCE235 + "[invalidated]",),
    ),
    (
        "rebind235-bug-as-state",
        _RECOVERY119,
        _UNEXPECTED235,
        'return "Could not complete the OIDC rebind. Check the stored sign-in state."',
        _CASE235,
        (_SENTENCE235 + "[service-bug]",),
    ),
    (
        "rebind235-bug-message",
        _RECOVERY119,
        _UNEXPECTED235,
        "return str(error)",
        _CASE235,
        (_SENTENCE235 + "[syntax]",),
    ),
    (
        "rebind235-provider-message",
        _RECOVERY119,
        "revoked_upstream = None",
        "raise auth_service.RecoveryError(str(sys.exception())) from None",
        "rebind_provider_failure_after_commit",
        (_SIC + "test_rebind_provider_failure_after_commit",),
    ),
    (
        "rebind235-server-refusal-as-bug",
        _RECOVERY119,
        _CONNECT235,
        "except (OSError, asyncpg.CannotConnectNowError, asyncpg.ClientConfigurationError):",
        "rebind_server_refuses_connection",
        tuple(
            _SIC + f"test_rebind_server_refuses_connection[{missing}]"
            for missing in ("database", "role")
        ),
    ),
    (
        "rebind235-all-checkout-errors-unreachable",
        _RECOVERY119,
        _CONNECT235,
        "except Exception:",
        _CASE235,
        (_SENTENCE235 + "[connect-bug]", _SENTENCE235 + "[checkout-constraint]"),
    ),
    (
        "rebind235-provider-oserror-only",
        _RECOVERY119,
        _PROVIDER235,
        _PROVIDER235.replace("Exception", "OSError"),
        "rebind_provider_failure_after_commit",
        (_SIC + "test_rebind_provider_failure_after_commit[asyncio-TypeError-oidc]",),
    ),
    (
        "rebind235-provider-unknown-as-zero",
        _RECOVERY119,
        "revoked_upstream = None",
        "revoked_upstream = 0",
        "rebind_provider_failure_after_commit",
        (_SIC + "test_rebind_provider_failure_after_commit[asyncio-ConnectionError-local]",),
    ),
    (
        "rebind235-provider-omits-report",
        _RECOVERY119,
        "        provider = (\n",
        "        if revoked_upstream is None:\n"
        '            raise SystemExit("OIDC binding cleared. Provider revocation unknown.")\n'
        "        provider = (\n",
        "rebind_provider_failure_after_commit",
        (_SIC + "test_rebind_provider_failure_after_commit[asyncio-ConnectionError-oidc]",),
    ),
    (
        "rebind235-no-frames",
        _RECOVERY119,
        _UNEXPECTED235,
        "return sentence",
        "rebind_unexpected_group_as_a_process",
        (_GROUP235,),
    ),
    (
        "rebind235-unfiltered-frames",
        _RECOVERY119,
        _UNEXPECTED235,
        'return sentence + "\\n" + "".join(__import__("traceback").format_exception(error))',
        "rebind_unexpected_group_as_a_process",
        (_GROUP235,),
    ),
    (
        "rebind235-renderer-failure",
        _RECOVERY119,
        "    except Exception:\n        return sentence",
        "    except Exception:\n        return str(sys.exception())",
        "rebind_renderer_failure",
        (_SIC + "test_rebind_renderer_failure",),
    ),
    (
        "rebind235-checkout-disconnect",
        _RECOVERY119,
        "if checkout:",
        "if False:",
        _CASE235,
        (_SENTENCE235 + "[checkout-disconnect]", _SENTENCE235 + "[checkout-invalidated]"),
    ),
    (
        "rebind235-configuration-as-bug",
        _RECOVERY119,
        _CONNECT235,
        "except (OSError, asyncpg.PostgresError):",
        _CASE235,
        (_SENTENCE235 + "[configuration]",),
    ),
    (
        "rebind235-retry-bound",
        _RECOVERY119,
        "retry `rebind-oidc` ",
        "do not retry `rebind-oidc` ",
        "rebind_lost_commit_reply",
        (_LOST235 + "[asyncio-False-local]",),
    ),
    (
        "rebind235-retry-clear",
        _RECOVERY119,
        "If the binding is clear, do not retry.",
        "If the binding is clear, retry.",
        "rebind_lost_commit_reply",
        (_LOST235 + "[asyncio-True-oidc]",),
    ),
    (
        "rebind235-lost-provider",
        _RECOVERY119,
        "not ask the provider to revoke any purged grants.",
        "ask the provider to revoke any purged grants.",
        "rebind_lost_commit_reply",
        (_LOST235 + "[asyncio-True-local]",),
    ),
    (
        "rebind235-lost-next",
        _RECOVERY119,
        "return _DISCONNECTED + REBIND_NEXT[mode]",
        "return _DISCONNECTED",
        "rebind_lost_commit_reply",
        (_LOST235 + "[asyncio-True-oidc]",),
    ),
    (
        "rebind235-stop-scope",
        _RECOVERY119,
        _GUARD237,
        """    try:
        return _dispatch(args)
    except BaseException as stop:
        try:
            raise stop from None
        except auth_service.RecoveryError as exc:
            raise SystemExit(str(exc)) from exc""",
        _INTERRUPT235 + " and refusal",
        (_STOP235 + "[refusal]",),
    ),
    (
        "rebind235-stop-kind",
        _RECOVERY119,
        "except BaseException as stop:",
        "except KeyboardInterrupt as stop:",
        _INTERRUPT235 + " and base-exception",
        (_STOP235 + "[base-exception]",),
    ),
    (
        "rebind235-stop-context",
        _RECOVERY119,
        "raise stop from None",
        "raise",
        _INTERRUPT235 + " and (renderer or checkout or classify or double-interrupt)",
        tuple(
            _STOP235 + f"[{point}]"
            for point in ("renderer", "checkout", "classify", "double-interrupt")
        ),
    ),
    (
        "rebind235-stop-cause",
        _RECOVERY119,
        "raise stop from None",
        "stop.__suppress_context__ = True\n        raise",
        _INTERRUPT235 + " and explicit-cause",
        (_STOP235 + "[explicit-cause]",),
    ),
]

# #237. Require a kill by each command sharing the changed branch.
_FOUR237 = ("list-principals", "reset-password", "revoke-sessions", "prune-audit")
_WRITERS237 = _FOUR237[1:]
_FAILURE237 = _SIC + "test_recovery_failure"
_COMMIT237 = _SIC + "test_recovery_commit"
_CLOSE237 = _SIC + "test_recovery_interrupted_during_close"
CASES += [
    (
        "recovery237-handler-only",
        _RECOVERY119,
        _GUARD237,
        """    try:
        return _dispatch(args)
    except auth_service.RecoveryError as exc:
        try:
            raise SystemExit(str(exc)) from exc
        except BaseException as stop:
            raise stop from None""",
        "recovery_interrupted_during_close",
        tuple(f"{_CLOSE237}[{cmd}]" for cmd in (*_FOUR237, "rebind-oidc")),
    ),
    (
        "recovery237-swallow-refusal",
        _RECOVERY119,
        "except (auth_service.RecoveryError, InvalidInputError):",
        "except InvalidInputError:",
        "recovery_failure and refusal",
        tuple(f"{_FAILURE237}[refusal-{cmd}]" for cmd in _FOUR237),
    ),
    (
        "recovery237-server-message",
        _RECOVERY119,
        'return f"Could not complete {action}. Check the stored {state}."',
        "return str(error)",
        "recovery_failure and data",
        tuple(f"{_FAILURE237}[data-{cmd}]" for cmd in _FOUR237),
    ),
    (
        "recovery237-read-as-write",
        _RECOVERY119,
        'advice = "Retry once the database is reachable."',
        'advice = "The change may have committed."',
        "recovery_failure and disconnect and list-principals",
        (_FAILURE237 + "[disconnect-list-principals]",),
    ),
    (
        "recovery237-assume-rollback",
        _RECOVERY119,
        'advice = "The change may have committed. " + _CHECK_WRITE[command]',
        'advice = "Nothing changed. Retry."',
        "recovery_commit and (before or after)",
        tuple(
            f"{_COMMIT237}[asyncio-{point}-{cmd}]"
            for point in ("before", "after")
            for cmd in _WRITERS237
        ),
    ),
    (
        "recovery237-commit-unseen",
        _RECOVERY119,
        "committed = True",
        "committed = False",
        "(recovery_commit and (report or close)) or recovery_rebind_after_commit",
        tuple(
            f"{_COMMIT237}[asyncio-{point}-{cmd}]"
            for point in ("report", "close")
            for cmd in _WRITERS237
        )
        + (_SIC + "test_recovery_rebind_after_commit",),
    ),
    (
        "recovery237-bug-message",
        _RECOVERY119,
        _UNEXPECTED235,
        "return str(error)",
        "recovery_failure and bug",
        tuple(f"{_FAILURE237}[bug-{cmd}]" for cmd in _FOUR237),
    ),
]

# #240. Input the command cannot decode and output it cannot encode, the savepoint a
# commit is not (N2), and the stored-state sentence after a commit (N3).
_PIPED240 = (
    "tests/test_recovery_stdin.py::test_a_piped_password_is_read_as_utf8_whatever_the_stream"
)
_TYPED240 = "tests/test_recovery_stdin.py::test_a_typed_password_that_cannot_be_read_is_refused"
_ASCII240 = _SIC + "test_a_rebind_reports_its_commit_on_an_ascii_stdout"
_SAVEPOINT240 = _SIC + "test_a_released_savepoint_is_no_commit"
_ONCE240 = _SIC + "test_a_stored_state_failure_after_the_commit_says_it_once"
_STREAMS240 = ("strict", "surrogateescape", "ascii")


def _piped240(row: str, *streams: str) -> tuple[str, ...]:
    """A row of #240's piped matrix on each stream named, in both states."""
    return tuple(
        f"{_PIPED240}[asyncio-{row}-{stream}-{state}]"
        for stream in streams
        for state in ("claimed", "unclaimed")
    )


CASES += [
    (
        "recovery240-stdin-as-text",
        _RECOVERY119,
        "        return _password_from_stdin(sys.stdin.buffer.readline())\n",
        "        return _password_from_line(sys.stdin.readline())\n",
        "utf8_whatever_the_stream",
        _piped240("invalid-start-byte", *_STREAMS240)
        + _piped240("non-ascii", "ascii")
        + _piped240("undecodable-second-line", "strict", "ascii"),
    ),
    (
        "recovery240-stdin-decoded-leniently",
        _RECOVERY119,
        'text = line.decode("utf-8")',
        'text = line.decode("utf-8", "surrogateescape")',
        "utf8_whatever_the_stream",
        _piped240("invalid-start-byte", *_STREAMS240) + _piped240("latin-1", *_STREAMS240),
    ),
    (
        "recovery240-prompt-surrogate-kept",
        _RECOVERY119,
        '        typed.encode("utf-8")\n',
        "",
        "typed_password_that_cannot_be_read",
        tuple(
            f"{_TYPED240}[asyncio-{row}-surrogateescape]"
            for row in ("invalid-start-byte", "latin-1")
        ),
    ),
    (
        "recovery240-prompt-decode-uncaught",
        _RECOVERY119,
        "    except UnicodeError:\n        raise SystemExit(TYPED_PASSWORD_UNREADABLE)",
        "    except UnicodeEncodeError:\n        raise SystemExit(TYPED_PASSWORD_UNREADABLE)",
        "typed_password_that_cannot_be_read",
        tuple(f"{_TYPED240}[asyncio-{row}-strict]" for row in ("invalid-start-byte", "latin-1")),
    ),
    (
        "recovery240-confirmation-surrogate-kept",
        _RECOVERY119,
        '        typed.encode("utf-8")\n',
        '        if prompt != "Confirm password: ":\n            typed.encode("utf-8")\n',
        "typed_password_that_cannot_be_read",
        (f"{_TYPED240}[asyncio-unreadable-confirmation-surrogateescape]",),
    ),
    (
        "recovery240-stdout-forced-ascii",
        _RECOVERY119,
        'reconfigure(errors="backslashreplace")',
        'reconfigure(encoding="ascii", errors="backslashreplace")',
        "list_principals_prints_a_stored_name",
        (_SIC + "test_list_principals_prints_a_stored_name_on_an_ascii_stdout[asyncio]",),
    ),
    (
        "recovery240-stdout-strict",
        _RECOVERY119,
        "    _escape_what_stdout_cannot_encode()\n    args = build_parser().parse_args(argv)\n",
        "    args = build_parser().parse_args(argv)\n",
        "ascii_stdout",
        (_SIC + "test_list_principals_prints_a_stored_name_on_an_ascii_stdout[asyncio]",),
    ),
    (
        "recovery240-next-step-not-ascii",
        _RECOVERY119,
        '"it; that identity is bound to the administrator left unbound."',
        '"it — that identity is bound to the administrator left unbound."',
        "rebind_reports_its_commit_on_an_ascii_stdout",
        (f"{_ASCII240}[asyncio-oidc]", f"{_ASCII240}[asyncio-oidc-provider-fails]"),
    ),
    (
        "recovery240-savepoint-is-a-commit",
        _RECOVERY119,
        "        if not session.in_nested_transaction():\n            committed = True\n",
        "        committed = True\n",
        "released_savepoint_is_no_commit",
        tuple(f"{_SAVEPOINT240}[asyncio-{cmd}]" for cmd in (*_FOUR237, "rebind-oidc")),
    ),
    (
        "recovery240-said-twice",
        _RECOVERY119,
        'f"{action[0].upper()}{action[1:]} committed, then failed. Check the stored {state}."',
        'f"Could not complete {action}. Check the stored {state}. The change committed."',
        "says_it_once",
        tuple(f"{_ONCE240}[asyncio-{cmd}]" for cmd in (*_WRITERS237, "rebind-oidc")),
    ),
    (
        "recovery240-commit-assumed",
        _RECOVERY119,
        '        if not committed:\n            return f"Could not complete',
        '        if False:\n            return f"Could not complete',
        "recovery_failure and data",
        tuple(f"{_FAILURE237}[data-{cmd}]" for cmd in _FOUR237),
    ),
    (
        "recovery240-commit-unsaid",
        _RECOVERY119,
        '        after = " The change committed." + after\n',
        "        pass\n",
        "recovery_commit and (report or close)",
        tuple(
            f"{_COMMIT237}[asyncio-{point}-{cmd}]"
            for point in ("report", "close")
            for cmd in _WRITERS237
        ),
    ),
]

# #129: an unbracketed POSTGRES_HOST and DATABASE_URL's host are judged by the shared
# database host grammar (`hostnames.database_host_error`), each refusing in words naming
# the rule broken, quoting nothing and pointing at `.env`. One mutant for every check, for
# reading SQLAlchemy's unbracketed `url.host`, for query-directly-after-authority and
# port-before-host ordering, for targeted rule sentences, for each refusal quoting its
# value, and for each refusal pointing at `.env.example`.
_PG129 = f"{_T61}test_postgres_host_refuses_invalid_database_hosts"
_URL129 = f"{_T61}test_database_url_refuses_invalid_database_hosts"
_TRAIL129 = f"{_T61}test_database_url_refuses_trailing_text_after_bracketed_host"
_QUERY129 = f"{_T61}test_database_url_accepts_query_directly_after_authority"
_ORDER129 = f"{_T61}test_database_url_port_rule_precedes_host_rule"
_HELPER129 = f"{_T61}test_database_host_error_refuses_bare_ipv6_when_disallowed_and_stray_brackets"
_MIG129 = f"{_T61}test_migrate_refuses_bad_database_host_and_prints_nothing_of_it"
_K129 = (
    "test_settings_errors and (invalid_database_hosts or trailing_text_after_bracketed_host "
    "or query_directly_after_authority or port_rule_precedes_host_rule "
    "or database_host_error_refuses_bare_ipv6 or migrate_refuses_bad_database_host "
    "or quotes_nothing_of_the_value or never_quotes_a_credential or names_only_a_file)"
)
CASES += [
    (
        "dbhost129-postgres-host-unchecked",
        _CONFIG61,
        "    if error := database_host_error(value):\n",
        "    if False:\n",
        _K129,
        (f"{_PG129}[5000-chars]", f"{_MIG129}[5000-chars-POSTGRES_HOST]"),
    ),
    (
        "dbhost129-database-url-host-unchecked",
        _CONFIG61,
        '        if error := database_host_error(host or "", allow_bare_ipv6=False):\n',
        "        if False:\n",
        _K129,
        (
            f"{_URL129}[with-creds-and-port-5000-chars]",
            f"{_MIG129}[5000-chars-DATABASE_URL]",
        ),
    ),
    (
        "dbhost129-database-url-trailing-unchecked",
        _CONFIG61,
        '        if rest and not rest.startswith(("/", "?")):\n',
        "        if False:\n",
        _K129,
        (f"{_TRAIL129}[trailing-text]", f"{_TRAIL129}[trailing-fragment]"),
    ),
    (
        "dbhost129-database-url-query-after-authority-refused",
        _CONFIG61,
        '        if rest and not rest.startswith(("/", "?")):\n',
        '        if rest and not rest.startswith("/"):\n',
        _K129,
        (f"{_QUERY129}[bare-host-query]", f"{_QUERY129}[bracketed-v6-query]"),
    ),
    (
        "dbhost129-database-url-host-before-port",
        _CONFIG61,
        '        port = matched["port"] if matched else None\n'
        "        if port and not is_port(port):\n"
        '            raise ValueError(f"DATABASE_URL has a port that is not a {PORT_RULE}")\n'
        '        host = matched["host"] if matched else None\n'
        '        rest = value[matched.end() :] if matched else ""\n'
        '        if rest and not rest.startswith(("/", "?")):\n'
        "            raise ValueError(\n"
        "                \"DATABASE_URL's host has unexpected text after a bracketed IPv6 "
        'address. "\n'
        '                "Fix DATABASE_URL in .env."\n'
        "            )\n"
        '        if error := database_host_error(host or "", allow_bare_ipv6=False):\n'
        "            raise ValueError(f\"DATABASE_URL's host {error}. "
        'Fix DATABASE_URL in .env.")\n',
        '        host = matched["host"] if matched else None\n'
        '        rest = value[matched.end() :] if matched else ""\n'
        '        if rest and not rest.startswith(("/", "?")):\n'
        "            raise ValueError(\n"
        "                \"DATABASE_URL's host has unexpected text after a bracketed IPv6 "
        'address. "\n'
        '                "Fix DATABASE_URL in .env."\n'
        "            )\n"
        '        if error := database_host_error(host or "", allow_bare_ipv6=False):\n'
        "            raise ValueError(f\"DATABASE_URL's host {error}. "
        'Fix DATABASE_URL in .env.")\n'
        '        port = matched["port"] if matched else None\n'
        "        if port and not is_port(port):\n"
        '            raise ValueError(f"DATABASE_URL has a port that is not a {PORT_RULE}")\n',
        _K129,
        (
            f"{_ORDER129}[bad-host-and-padded-port]",
            f"{_ORDER129}[unspecified-host-and-port-65536]",
        ),
    ),
    (
        "dbhost129-database-url-reads-unbracketed-host",
        _CONFIG61,
        '        host = matched["host"] if matched else None\n',
        "        host = url.host\n",
        _K129,
        (
            f"{_URL129}[with-creds-and-port-url-bracketed-name]",
            f"{_URL129}[bare-host-url-bracketed-ipv4]",
        ),
    ),
    (
        "dbhost129-empty-sentence-wrong",
        _HOSTS110,
        "    if not host:\n"
        '        return "is empty — set a DNS name, an IPv4 address or an IPv6 address"\n',
        "    if False:\n"
        '        return "is empty — set a DNS name, an IPv4 address or an IPv6 address"\n',
        _K129,
        (f"{_PG129}[empty]",),
    ),
    (
        "dbhost129-unclosed-bracket-allowed",
        _HOSTS110,
        "        if not bracketed:\n"
        '            return "holds brackets around something other than an IPv6 address"\n',
        "        if False:\n"
        '            return "holds brackets around something other than an IPv6 address"\n',
        _K129,
        (_HELPER129,),
    ),
    (
        "dbhost129-bare-ipv6-in-url-allowed",
        _HOSTS110,
        "        if not allow_bare_ipv6:\n"
        '            return "must put an IPv6 address in brackets"\n',
        '        if False:\n            return "must put an IPv6 address in brackets"\n',
        _K129,
        (_HELPER129,),
    ),
    (
        "dbhost129-ipv6-error-non-ipv6-sentence",
        _HOSTS110,
        '            "holds brackets around something other than an IPv6 address"\n'
        "            if bracketed\n",
        '            "is not a valid IPv6 address"\n            if bracketed\n',
        _K129,
        (f"{_URL129}[with-creds-and-port-url-bracketed-name]",),
    ),
    (
        "dbhost129-ipv6-unspecified-unchecked",
        _HOSTS110,
        "    if address.is_unspecified:\n"
        '        return "is an unspecified IP address, which is not accepted as a database host"\n',
        "    if False:\n"
        '        return "is an unspecified IP address, which is not accepted as a database host"\n',
        _K129,
        (
            f"{_PG129}[ipv6-bare-unspecified]",
            f"{_PG129}[ipv6-bracketed-unspecified]",
            f"{_URL129}[with-creds-and-port-ipv6-bracketed-unspecified]",
        ),
    ),
    (
        "dbhost129-ipv6-zone-length-unchecked",
        _HOSTS110,
        "        len(address.scope_id) > MAX_LABEL or not _ZONE_ID_RE.fullmatch("
        "address.scope_id)\n",
        "        not _ZONE_ID_RE.fullmatch(address.scope_id)\n",
        _K129,
        (
            f"{_PG129}[ipv6-bracketed-zone-64]",
            f"{_URL129}[with-creds-and-port-ipv6-bracketed-zone-64]",
        ),
    ),
    (
        "dbhost129-ipv6-zone-alphabet-unchecked",
        _HOSTS110,
        "        len(address.scope_id) > MAX_LABEL or not _ZONE_ID_RE.fullmatch("
        "address.scope_id)\n",
        "        len(address.scope_id) > MAX_LABEL\n",
        _K129,
        (
            f"{_PG129}[ipv6-bracketed-zone-space]",
            f"{_URL129}[with-creds-and-port-ipv6-bracketed-zone-bang]",
        ),
    ),
    (
        "dbhost129-zone-error-wrong-sentence",
        _HOSTS110,
        '            "has an invalid IPv6 zone identifier: a zone must be 1 to 63 ASCII '
        'letters, "\n',
        '            "holds brackets around something other than an IPv6 address "\n',
        _K129,
        (
            f"{_PG129}[ipv6-bracketed-zone-space]",
            f"{_URL129}[with-creds-and-port-ipv6-bracketed-zone-bang]",
        ),
    ),
    (
        "dbhost129-alphabet-unchecked",
        _HOSTS110,
        "    if not _PEER_NAME_ALPHABET.fullmatch(host):\n        return (\n",
        "    if False:\n        return (\n",
        _K129,
        (
            f"{_PG129}[kelvin-sign]",
            f"{_URL129}[with-creds-and-port-kelvin-sign]",
        ),
    ),
    (
        "dbhost129-ipv4-unspecified-unchecked",
        _HOSTS110,
        "        if ipv4.is_unspecified:\n"
        '            return "is an unspecified IP address, which is not accepted as a '
        'database host"\n',
        "        if False:\n"
        '            return "is an unspecified IP address, which is not accepted as a '
        'database host"\n',
        _K129,
        (
            f"{_PG129}[ipv4-unspecified]",
            f"{_URL129}[with-creds-and-port-ipv4-unspecified]",
        ),
    ),
    (
        "dbhost129-ipv4-trailing-dot-unchecked",
        _HOSTS110,
        '        if host.endswith("."):\n            return (\n',
        "        if False:\n            return (\n",
        _K129,
        (
            f"{_PG129}[ipv4-trailing-dot]",
            f"{_URL129}[with-creds-and-port-ipv4-trailing-dot]",
        ),
    ),
    (
        "dbhost129-max-name-unchecked",
        _HOSTS110,
        "    if len(normalized) > MAX_NAME:\n        return (\n",
        "    if False:\n        return (\n",
        _K129,
        (
            f"{_PG129}[name-254]",
            f"{_URL129}[with-creds-and-port-name-254]",
            f"{_MIG129}[name-254-POSTGRES_HOST]",
            f"{_MIG129}[name-254-DATABASE_URL]",
        ),
    ),
    (
        "dbhost129-max-label-unchecked",
        _HOSTS110,
        '    if any(len(label) > MAX_LABEL for label in normalized.split(".")):\n'
        "        return (\n",
        "    if False:\n        return (\n",
        _K129,
        (
            f"{_PG129}[label-64]",
            f"{_URL129}[with-creds-and-port-label-64]",
            f"{_MIG129}[label-64-POSTGRES_HOST]",
            f"{_MIG129}[label-64-DATABASE_URL]",
        ),
    ),
    (
        "dbhost129-hostname-shape-unchecked",
        _HOSTS110,
        "    if _PLAIN_HOSTNAME_RE.fullmatch(normalized) is None:\n",
        "    if False:\n",
        _K129,
        (
            f"{_PG129}[leading-hyphen]",
            f"{_URL129}[with-creds-and-port-double-trailing-dot]",
        ),
    ),
    (
        "dbhost129-echo-postgres-host",
        _CONFIG61,
        '        raise ValueError(f"POSTGRES_HOST {error}. Fix POSTGRES_HOST in .env.")\n',
        "        raise ValueError(\n"
        '            f"POSTGRES_HOST {error} ({value}). Fix POSTGRES_HOST in .env."\n'
        "        )\n",
        _K129,
        (
            f"{_PG129}[bang]",
            f"{_MIG129}[outside-alphabet-POSTGRES_HOST]",
            f"{_NOTHING61}[postgres-host-grammar]",
        ),
    ),
    (
        "dbhost129-echo-database-url-host",
        _CONFIG61,
        "            raise ValueError(f\"DATABASE_URL's host {error}. "
        'Fix DATABASE_URL in .env.")\n',
        "            raise ValueError(\n"
        '                f"DATABASE_URL\'s host {error} ({host}). Fix DATABASE_URL in .env."\n'
        "            )\n",
        _K129,
        (
            f"{_URL129}[with-creds-and-port-bang]",
            f"{_MIG129}[outside-alphabet-DATABASE_URL]",
            f"{_QUOTES61}[database-url-host-character-key]",
        ),
    ),
    (
        "dbhost129-echo-database-url-trailing",
        _CONFIG61,
        "                \"DATABASE_URL's host has unexpected text after a bracketed IPv6 "
        'address. "\n',
        "                f\"DATABASE_URL's host has unexpected text ({rest}) after a "
        'bracketed IPv6 address. "\n',
        _K129,
        (f"{_TRAIL129}[trailing-text]",),
    ),
    (
        "dbhost129-postgres-host-points-at-template",
        _CONFIG61,
        '        raise ValueError(f"POSTGRES_HOST {error}. Fix POSTGRES_HOST in .env.")\n',
        '        raise ValueError(f"POSTGRES_HOST {error}. Fix POSTGRES_HOST in .env.example.")\n',
        _K129,
        (
            f"{_PG129}[bang]",
            f"{_FILES61}[postgres-host-grammar]",
        ),
    ),
    (
        "dbhost129-database-url-host-points-at-template",
        _CONFIG61,
        "            raise ValueError(f\"DATABASE_URL's host {error}. "
        'Fix DATABASE_URL in .env.")\n',
        "            raise ValueError(\n"
        '                f"DATABASE_URL\'s host {error}. Fix DATABASE_URL in .env.example."\n'
        "            )\n",
        _K129,
        (
            f"{_URL129}[with-creds-and-port-bang]",
            f"{_FILES61}[database-url-host-grammar]",
        ),
    ),
    (
        "dbhost129-database-url-trailing-points-at-template",
        _CONFIG61,
        "                \"DATABASE_URL's host has unexpected text after a bracketed IPv6 "
        'address. "\n'
        '                "Fix DATABASE_URL in .env."\n',
        "                \"DATABASE_URL's host has unexpected text after a bracketed IPv6 "
        'address. "\n'
        '                "Fix DATABASE_URL in .env.example."\n',
        _K129,
        (
            f"{_TRAIL129}[trailing-text]",
            f"{_FILES61}[database-url-host-trailing]",
        ),
    ),
]

# #132: DATABASE_URL query allowlist, required authority host, default port 5432,
# POSTGRES_DB `?` refusal, and engine/state-store parity (`asyncpg_dsn` `ssl` -> `sslmode`
# and `OAuthStateStore._create_pool` passing `port=`). One mutant for the allowlist, each
# parameter's rule, malformed and repeated checks, each refusal quoting its value or name,
# `.env.example`, required host, default port, POSTGRES_DB `?`, and each state-store bridge.
_STATE132 = ROOT / "app/auth/mcp_oauth_state.py"
_QACC132 = f"{_T61}test_database_url_query_accepts_listed_parameters_and_defaults_port"
_QREF132 = f"{_T61}test_database_url_query_refuses_disallowed_parameters_and_values"
_NOHOST132 = f"{_T61}test_database_url_with_no_authority_host_is_refused"
_PGDB132 = f"{_T61}test_postgres_db_refuses_question_mark_when_assembling_url"
_CRED132 = f"{_T61}test_a_startup_refusal_never_quotes_a_credential"
_LIVE132 = (
    f"{_T61}test_live_engine_and_oauth_state_store_connect_with_admitted_query_and_bad_pgport"
)
_GUARD132 = f"{_T61}test_child_reaches_configured_catches_steering_queries"
_URL132 = "tests/test_database_url.py::"
_K132 = (
    "(test_settings_errors and (database_url_query or no_authority_host "
    "or postgres_db_refuses_question_mark or quotes_nothing_of_the_value "
    "or never_quotes_a_credential or names_only_a_file "
    "or live_engine_and_oauth_state_store or child_reaches_configured_catches_steering_queries)) "
    "or (test_database_url and (agree_on_every or combined_query "
    "or special_database_names or falls_back_to_pghost_or_pgport "
    "or create_pool_passes_explicit_port))"
)
CASES += [
    (
        "dbquery132-query-unchecked",
        _CONFIG61,
        "        _validate_database_url_query(rest)\n",
        "        pass\n",
        _K132,
        (f"{_QREF132}[port-key]", f"{_QREF132}[ssl-key]"),
    ),
    (
        "dbquery132-raw-query-skipped",
        _CONFIG61,
        "    if not has_query:\n        return\n",
        "    if True:\n        return\n",
        _K132,
        (f"{_QREF132}[port-key]", f"{_QREF132}[trailing-qmark]"),
    ),
    (
        "dbquery132-malformed-unchecked",
        _CONFIG61,
        "        if not has_eq or not name:\n",
        "        if False:\n",
        _K132,
        (f"{_QREF132}[bare-key]", f"{_QREF132}[empty-name]"),
    ),
    (
        "dbquery132-empty-name-allowed",
        _CONFIG61,
        "        if not has_eq or not name:\n",
        "        if not has_eq:\n",
        _K132,
        (f"{_QREF132}[empty-name]", f"{_QREF132}[second-position-empty-name]"),
    ),
    (
        "dbquery132-missing-eq-allowed",
        _CONFIG61,
        "        if not has_eq or not name:\n",
        "        if not name:\n",
        _K132,
        (f"{_QREF132}[bare-ssl]", f"{_QREF132}[bare-key]"),
    ),
    (
        "dbquery132-allowlist-unchecked",
        _CONFIG61,
        "        if allowed_values is None:\n"
        '            allowed_names = ", ".join(DATABASE_URL_QUERY_PARAMS)\n'
        "            raise ValueError(\n"
        '                f"DATABASE_URL query parameter {position} is not supported — "\n'
        '                f"allowed query parameters are {allowed_names}. '
        'Fix DATABASE_URL in .env."\n'
        "            )\n",
        "        if allowed_values is None:\n            continue\n",
        _K132,
        (f"{_QREF132}[port-key]", f"{_QREF132}[key-as-name]"),
    ),
    (
        "dbquery132-allowlist-adds-port",
        _CONFIG61,
        '    "ssl": ("disable", "allow", "prefer", "require", "verify-ca", "verify-full"),\n',
        '    "port": ("000080", "5432"),\n'
        '    "ssl": ("disable", "allow", "prefer", "require", "verify-ca", "verify-full"),\n',
        _K132,
        (f"{_QREF132}[port-padded]", f"{_QREF132}[second-position-port]"),
    ),
    (
        "dbquery132-allowlist-adds-host",
        _CONFIG61,
        '    "ssl": ("disable", "allow", "prefer", "require", "verify-ca", "verify-full"),\n',
        '    "host": ("x:000080",),\n'
        '    "ssl": ("disable", "allow", "prefer", "require", "verify-ca", "verify-full"),\n',
        _K132,
        (f"{_QREF132}[host-padded]",),
    ),
    (
        "dbquery132-repeated-unchecked",
        _CONFIG61,
        "        if name in seen:\n",
        "        if False:\n",
        _K132,
        (f"{_QREF132}[repeated-ssl]", f"{_QREF132}[repeated-tsa]"),
    ),
    (
        "dbquery132-value-rule-unchecked",
        _CONFIG61,
        "        if param_value not in allowed_values:\n",
        "        if False:\n",
        _K132,
        (f"{_QREF132}[ssl-key]", f"{_QREF132}[tsa-key]"),
    ),
    (
        "dbquery132-ssl-admits-underscore",
        _CONFIG61,
        '    "ssl": ("disable", "allow", "prefer", "require", "verify-ca", "verify-full"),\n',
        '    "ssl": (\n'
        '        "disable", "allow", "prefer", "require", "verify-ca", "verify-full", '
        '"verify_full",\n'
        "    ),\n",
        _K132,
        (f"{_QREF132}[ssl-underscore-full]",),
    ),
    (
        "dbquery132-ssl-drops-require",
        _CONFIG61,
        '    "ssl": ("disable", "allow", "prefer", "require", "verify-ca", "verify-full"),\n',
        '    "ssl": ("disable", "allow", "prefer", "verify-ca", "verify-full"),\n',
        _K132,
        (
            f"{_QACC132}[ssl-require]",
            f"{_URL132}test_engine_and_state_store_agree_on_every_ssl_mode[require-3]",
        ),
    ),
    (
        "dbquery132-tsa-admits-underscore",
        _CONFIG61,
        '        "read-write",\n        "read-only",\n',
        '        "read-write",\n        "read_write",\n        "read-only",\n',
        _K132,
        (f"{_QREF132}[tsa-underscore]",),
    ),
    (
        "dbquery132-tsa-drops-read-write",
        _CONFIG61,
        '        "read-write",\n        "read-only",\n',
        '        "read-only",\n',
        _K132,
        (
            f"{_QACC132}[tsa-read-write]",
            f"{_URL132}test_engine_and_state_store_agree_on_every_target_session_attrs"
            "[read-write-read-write]",
        ),
    ),
    (
        "dbquery132-malformed-quotes-part",
        _CONFIG61,
        '                f"DATABASE_URL query parameter {position} is not a name=value pair. "\n',
        '                f"DATABASE_URL query parameter {position} ({part}) "\n'
        '                "is not a name=value pair. "\n',
        _K132,
        (f"{_QREF132}[bare-key]", f"{_CRED132}[database-url-query-bare-key]"),
    ),
    (
        "dbquery132-unsupported-quotes-name",
        _CONFIG61,
        '                f"DATABASE_URL query parameter {position} is not supported — "\n',
        '                f"DATABASE_URL query parameter {position} ({name}) is not supported — "\n',
        _K132,
        (f"{_QREF132}[key-as-name]", f"{_CRED132}[database-url-query-name-key]"),
    ),
    (
        "dbquery132-repeated-quotes-value",
        _CONFIG61,
        '                f"DATABASE_URL query parameter {name} may only appear once. "\n',
        '                f"DATABASE_URL query parameter {name} ({param_value}) "\n'
        '                "may only appear once. "\n',
        _K132,
        (f"{_QREF132}[repeated-ssl-key]", f"{_CRED132}[database-url-query-repeated-key]"),
    ),
    (
        "dbquery132-value-quotes-value",
        _CONFIG61,
        '                f"DATABASE_URL query parameter {name} must be one of {choices}. "\n',
        '                f"DATABASE_URL query parameter {name} ({param_value}) "\n'
        '                f"must be one of {choices}. "\n',
        _K132,
        (f"{_QREF132}[ssl-key]", f"{_QREF132}[tsa-key]"),
    ),
    (
        "dbquery132-postgres-db-quotes-value",
        _CONFIG61,
        "            \"POSTGRES_DB may not contain '?' — query options belong in "
        'DATABASE_URL, "\n',
        "            f\"POSTGRES_DB ({value}) may not contain '?' — query options belong in "
        'DATABASE_URL, "\n',
        _K132,
        (f"{_PGDB132}[port-word]", f"{_CRED132}[postgres-db-query-key]"),
    ),
    (
        "dbquery132-query-points-at-template",
        _CONFIG61,
        '                f"allowed query parameters are {allowed_names}. '
        'Fix DATABASE_URL in .env."\n',
        '                f"allowed query parameters are {allowed_names}. "\n'
        '                "Fix DATABASE_URL in .env.example."\n',
        _K132,
        (f"{_QREF132}[port-key]", f"{_FILES61}[database-url-query-unsupported]"),
    ),
    (
        "dbquery132-empty-host-allowed",
        _CONFIG61,
        '        if error := database_host_error(host or "", allow_bare_ipv6=False):\n',
        "        if host is not None and (error := database_host_error("
        "host, allow_bare_ipv6=False)):\n",
        _K132,
        (f"{_NOHOST132}[empty-authority]", f"{_NOHOST132}[port-no-host]"),
    ),
    (
        "dbquery132-omitted-port-not-defaulted",
        _CONFIG61,
        "        if not port and matched is not None:\n",
        "        if False:\n",
        _K132,
        (
            f"{_QACC132}[omitted-port-no-query]",
            f"{_URL132}test_neither_reader_falls_back_to_pghost_or_pgport"
            "[omitted-port-PGPORT-000080]",
        ),
    ),
    (
        "dbquery132-postgres-db-qmark-unchecked",
        _CONFIG61,
        '    if "?" in value:\n',
        "    if False:\n",
        _K132,
        (f"{_PGDB132}[port-placeholder]", f"{_PGDB132}[host-padded-port]"),
    ),
    (
        "dbquery132-asyncpg-dsn-ssl-unmapped",
        _STATE132,
        '    if "ssl" in url.query:\n',
        "    if False:\n",
        _K132,
        (
            f"{_URL132}test_engine_and_state_store_agree_on_every_ssl_mode[require-3]",
            _LIVE132,
        ),
    ),
    (
        "dbquery132-asyncpg-dsn-database-unquoted",
        _STATE132,
        '    if url.database:\n        url = url.set(database=quote(url.database, safe=""))\n',
        "    if False:\n        pass\n",
        _K132,
        (
            f"{_URL132}test_engine_and_state_store_agree_on_special_database_names_in_database_url"
            "[ssl-require-and-primary-hash]",
            f"{_URL132}test_engine_and_state_store_agree_on_special_database_names_in_database_url"
            "[ssl-require-and-primary-percent-20]",
            f"{_URL132}test_engine_and_state_store_agree_on_special_database_names_in_postgres_db"
            "[newline]",
        ),
    ),
    (
        "dbquery132-asyncpg-dsn-empty-database-kept",
        _STATE132,
        '    elif url.database == "":\n        url = url._replace(database=None)\n',
        "    elif False:\n        pass\n",
        _K132,
        (
            f"{_URL132}test_engine_and_state_store_agree_on_special_database_names_in_database_url"
            "[ssl-require-and-primary-empty]",
            f"{_URL132}test_engine_and_state_store_agree_on_special_database_names_in_postgres_db"
            "[empty]",
        ),
    ),
    (
        "dbquery132-store-pool-omits-port",
        _STATE132,
        "            port=port,\n",
        "            port=None,\n",
        _K132,
        (
            f"{_URL132}test_oauth_state_store_create_pool_passes_explicit_port",
            _LIVE132,
        ),
    ),
    # Round-1 P3: every branch of `_child_reaches_configured` in `tests/test_settings_errors.py`.
    (
        "dbquery132-child-guard-conservative-keys-unchecked",
        _ROWS178,
        '        if any(key in query for key in ("service", "servicefile", "dsn")):\n',
        "        if False:\n",
        _K132,
        (
            f"{_GUARD132}[url-service-query]",
            f"{_GUARD132}[url-servicefile-query]",
            f"{_GUARD132}[url-dsn-query]",
            f"{_GUARD132}[pgdb-service-query]",
        ),
    ),
    (
        "dbquery132-child-guard-steering-names-unchecked",
        _ROWS178,
        "            if any(as_postgres_reads(v) in CONFIGURED for v in values):\n",
        "            if False:\n",
        _K132,
        (
            f"{_GUARD132}[url-configured-database-query]",
            f"{_GUARD132}[url-repeated-database-configured-second]",
            f"{_GUARD132}[url-encoded-database-value]",
            f"{_GUARD132}[pgdb-configured-database-query]",
        ),
    ),
    (
        "dbquery132-child-guard-url-path-unchecked",
        _ROWS178,
        '            if reaches_the_configured({**env, "DATABASE_URL": stripped}):\n',
        "            if False:\n",
        _K132,
        (f"{_GUARD132}[url-configured-path-harmless-query]",),
    ),
    (
        "dbquery132-child-guard-url-query-unchecked",
        _ROWS178,
        "            return _query_steers(dict(url.query))\n",
        "            return False\n",
        _K132,
        (
            f"{_GUARD132}[url-configured-database-query]",
            f"{_GUARD132}[url-service-query]",
        ),
    ),
    (
        "dbquery132-child-guard-postgres-db-head-unchecked",
        _ROWS178,
        '        if reaches_the_configured({**env, "POSTGRES_DB": head}):\n',
        "        if False:\n",
        _K132,
        (
            f"{_GUARD132}[pgdb-configured-head-harmless-query]",
            f"{_GUARD132}[pgdb-empty-head-configured-user]",
        ),
    ),
    (
        "dbquery132-child-guard-postgres-db-query-unchecked",
        _ROWS178,
        "        return _query_steers(dict(probe.query))\n",
        "        return False\n",
        _K132,
        (
            f"{_GUARD132}[pgdb-configured-database-query]",
            f"{_GUARD132}[pgdb-service-query]",
        ),
    ),
]

# --- #128: OIDC_ISSUER is judged as written: its scheme as written, its authority by the
# host grammar (`in_url`), its path for the controls httpx refuses, and no `?` or `#`, not
# even an empty one, after #61's refusals. Held by tests/test_settings_errors.py: the
# refused rows, the ordinary issuers kept as written, the discovery URL the provider
# fetches, and the quote-nothing checks over the new refusals; and the templates' sentence
# by tests/test_release_artifacts.py. One mutant for each place the issuer is judged or
# kept, and one for each new refusal quoting its value.
_JUDGED128 = f"{_T61}test_an_issuer_is_judged_as_written"
_KEPT128 = f"{_T61}test_an_ordinary_issuer_is_accepted_and_kept_as_written"
_FETCHED128 = f"{_T61}test_the_discovery_url_fetched_is_the_issuer_as_judged"
_K128 = (
    "test_settings_errors and (judged_as_written or kept_as_written "
    "or discovery_url_fetched or quotes_nothing_of_the_value or never_quotes_a_credential)"
)
_HOST_CALL128 = (
    "        validate_host_pattern(\n"
    '            authority, where="OIDC_ISSUER\'s host", allow_wildcard=False, in_url=True\n'
    "        )\n"
)
_SCHEME128 = (
    "        authority = _url_authority(value)\n"
    "        if authority is None:\n"
    "            raise ValueError(refusal)\n"
)
_PATH_RAISE128 = '                "them), which no URL carries"\n            )\n'
CASES += [
    (
        "issuer128-host-unjudged",
        _CONFIG61,
        _HOST_CALL128,
        "",
        _K128,
        (f"{_JUDGED128}[tab-in-host]", f"{_JUDGED128}[wildcard]"),
    ),
    (
        "issuer128-judges-urlsplits-host",
        _CONFIG61,
        _HOST_CALL128,
        _HOST_CALL128.replace("authority, where", "parsed.hostname, where"),
        _K128,
        (f"{_JUDGED128}[tab-in-host]", f"{_JUDGED128}[empty-port]"),
    ),
    (
        "issuer128-host-wildcard-admitted",
        _CONFIG61,
        _HOST_CALL128,
        _HOST_CALL128.replace("allow_wildcard=False", "allow_wildcard=True"),
        _K128,
        (f"{_JUDGED128}[wildcard]",),
    ),
    (
        "issuer128-authority-takes-the-path",
        _CONFIG61,
        '    return None if rest is None else re.split(r"[/?#]", rest, maxsplit=1)[0]\n',
        "    return rest\n",
        _K128,
        (f"{_KEPT128}[realm]", f"{_FETCHED128}[realm]"),
    ),
    (
        "issuer128-scheme-as-urlsplit-reads-it",
        _CONFIG61,
        _SCHEME128,
        "        authority = _url_authority(value) or parsed.netloc\n",
        _K128,
        (f"{_JUDGED128}[c0-before-scheme]", f"{_JUDGED128}[tab-in-scheme]"),
    ),
    (
        "issuer128-path-unjudged",
        _CONFIG61,
        "        if _URL_CONTROL.search(value):\n",
        "        if False:\n",
        _K128,
        (f"{_JUDGED128}[tab-in-path]", f"{_JUDGED128}[c0-in-path]"),
    ),
    (
        "issuer128-path-dropped-characters-only",
        _CONFIG61,
        '_URL_CONTROL = re.compile(r"[\\x00-\\x1f\\x7f]")\n',
        '_URL_CONTROL = re.compile(r"[\\t\\r\\n]")\n',
        _K128,
        (f"{_JUDGED128}[c0-in-path]", f"{_JUDGED128}[del-in-path]"),
    ),
    (
        "issuer128-empty-query-admitted",
        _CONFIG61,
        '        if "?" in value or "#" in value:\n',
        "        if parsed.query or parsed.fragment:\n",
        _K128,
        (f"{_JUDGED128}[empty-query]", f"{_JUDGED128}[empty-fragment]"),
    ),
    (
        "issuer128-kept-as-urlsplit-reads-it",
        _CONFIG61,
        _PATH_RAISE128 + "        return value\n",
        _PATH_RAISE128 + "        return parsed.geturl()\n",
        _K128,
        (f"{_KEPT128}[upper-case]", f"{_FETCHED128}[upper-case]"),
    ),
    (
        "issuer128-discovery-url-normalised",
        ROOT / "app/services/oidc.py",
        '        return self.issuer.rstrip("/") + _DISCOVERY\n',
        '        return self.issuer.rstrip("/").lower() + _DISCOVERY\n',
        _K128,
        (f"{_FETCHED128}[upper-case]",),
    ),
    # Each new refusal quoting its value.
    (
        "issuer128-echo-scheme",
        _CONFIG61,
        _SCHEME128,
        _SCHEME128.replace("ValueError(refusal)", 'ValueError(f"{refusal}, not {value}")'),
        _K128,
        (
            f"{_NOTHING61}[oidc-issuer-scheme-as-written]",
            f"{_QUOTES61}[oidc-issuer-c0-before-scheme]",
        ),
    ),
    (
        "issuer128-echo-host",
        _CONFIG61,
        _HOST_CALL128,
        _HOST_CALL128.replace(
            'where="OIDC_ISSUER\'s host"', 'where=f"OIDC_ISSUER\'s host {value}"'
        ),
        _K128,
        (
            f"{_NOTHING61}[oidc-issuer-host-grammar]",
            f"{_QUOTES61}[oidc-issuer-tab-in-host]",
            f"{_JUDGED128}[wildcard]",
        ),
    ),
    (
        "issuer128-echo-path",
        _CONFIG61,
        '                "them), which no URL carries"\n',
        '                f"them), which no URL carries: {value}"\n',
        _K128,
        (
            f"{_NOTHING61}[oidc-issuer-path-control]",
            f"{_QUOTES61}[oidc-issuer-tab-in-path]",
        ),
    ),
    # The templates' sentence on an issuer an earlier version accepted.
    (
        "env128-source-earlier-version-dropped",
        _SOURCE_ENV,
        " A value an earlier version accepted and this one refuses (a\n"
        "# control character, a wildcard or non-ASCII host, an IPv6 zone) cannot be kept:\n"
        "# written as the provider spells it, a changed text is a new issuer, as below.",
        "",
        f"{_WARNED} and OIDC_ISSUER and source",
    ),
    (
        "env128-release-earlier-version-dropped",
        _RELEASE_ENV,
        "# A value an earlier version accepted and this one refuses (a control character, a\n"
        "# wildcard or non-ASCII host, an IPv6 zone) cannot be kept: written as the provider\n"
        "# spells it, a changed text is a new issuer.\n",
        "",
        f"{_WARNED} and OIDC_ISSUER and bundle",
    ),
]

# Briefed round 1 of #250, finding 3: the order of the issuer's checks, the issuer
# compared by string with the provider's document, and every C0 control and DEL in the
# path, each of which a mutant changed without a test failing. Held by
# tests/test_settings_errors.py's two-fault rows, its 33 path controls and its near
# issuers.
_FIRST128 = f"{_T61}test_an_issuer_with_two_faults_is_refused_by_the_first_check"
_C0128 = f"{_T61}test_every_c0_control_and_del_in_the_path_is_refused"
_NEAR128 = f"{_T61}test_a_discovery_document_naming_a_near_issuer_is_refused"
_K128F3 = (
    "test_settings_errors and (two_faults or c0_control_and_del or near_issuer "
    "or judged_as_written or discovery_url_fetched or dot_segment_is_fetched)"
)
_CREDENTIALS128 = (
    '        if "@" in parsed.netloc:\n'
    '            raise ValueError("OIDC_ISSUER carries no credentials")\n'
)
_PORT128 = (
    "        if not _port_is_valid(parsed):\n"
    '            raise ValueError("OIDC_ISSUER has an invalid port")\n'
)
_QUERY_CHECK128 = (
    '        if "?" in value or "#" in value:\n'
    '            raise ValueError("OIDC_ISSUER carries no query or fragment")\n'
)
_LOOPBACK128 = (
    '        if parsed.scheme == "http" and not is_loopback_host(parsed.hostname):\n'
    '            raise ValueError("OIDC_ISSUER must be https unless the provider is on loopback")\n'
)
_PATH_CHECK128 = (
    "        # What is left of a control is in the path, which is otherwise free (#128).\n"
    "        if _URL_CONTROL.search(value):\n"
    "            raise ValueError(\n"
    '                "OIDC_ISSUER\'s path holds a control character (a tab or a line break "'
    '"among "\n'
    '                "them), which no URL carries"\n'
    "            )\n"
)
_QUERY_COMMENT128 = (
    "        # An empty one too (#128): `https://id.example.com?` has no query to `urlsplit`,\n"
    "        # and the discovery URL built from it (`…?/.well-known/…`) puts the document's\n"
    "        # path in a query.\n"
)
_HOST_COMMENT128 = (
    "        # The value as written is what is kept, compared by string with every stored\n"
    "        # binding and the provider's own document (#101), and fetched: so the scheme, the\n"
    "        # host and the path are judged as written, after #61's refusals, whose sentences\n"
    "        # and order are unchanged (#128). `urlsplit` drops a tab, a carriage return and a\n"
    "        # newline anywhere and the controls in front of the scheme before it reads, so\n"
    "        # the host it reports, and the scheme, are not always the text that was written.\n"
)
_TO_HOST128 = _HOST_COMMENT128 + _SCHEME128 + _HOST_CALL128
CASES += [
    (
        "issuer128-port-before-credentials",
        _CONFIG61,
        _CREDENTIALS128 + _PORT128,
        _PORT128 + _CREDENTIALS128,
        _K128F3,
        (f"{_FIRST128}[credentials-before-port]",),
    ),
    (
        "issuer128-query-before-port",
        _CONFIG61,
        _PORT128 + _QUERY_COMMENT128 + _QUERY_CHECK128,
        _QUERY_COMMENT128 + _QUERY_CHECK128 + _PORT128,
        _K128F3,
        (f"{_FIRST128}[port-before-query]",),
    ),
    (
        "issuer128-loopback-before-query",
        _CONFIG61,
        _QUERY_CHECK128 + _LOOPBACK128,
        _LOOPBACK128 + _QUERY_CHECK128,
        _K128F3,
        (f"{_FIRST128}[query-before-loopback]",),
    ),
    (
        "issuer128-host-before-loopback",
        _CONFIG61,
        _LOOPBACK128 + _TO_HOST128,
        _TO_HOST128 + _LOOPBACK128,
        _K128F3,
        (f"{_FIRST128}[loopback-before-host]",),
    ),
    (
        "issuer128-path-before-host",
        _CONFIG61,
        _SCHEME128,
        _PATH_CHECK128 + _SCHEME128,
        _K128F3,
        (f"{_FIRST128}[host-before-path]", f"{_FIRST128}[wildcard-before-path]"),
    ),
    (
        "issuer128-path-control-misses-unit-separator",
        _CONFIG61,
        '_URL_CONTROL = re.compile(r"[\\x00-\\x1f\\x7f]")\n',
        '_URL_CONTROL = re.compile(r"[\\x00-\\x1e\\x7f]")\n',
        _K128F3,
        (f"{_C0128}[x1f]",),
    ),
    (
        "issuer128-path-control-misses-nul",
        _CONFIG61,
        '_URL_CONTROL = re.compile(r"[\\x00-\\x1f\\x7f]")\n',
        '_URL_CONTROL = re.compile(r"[\\x01-\\x1f\\x7f]")\n',
        _K128F3,
        (f"{_C0128}[x00]",),
    ),
    (
        "issuer128-path-control-unit-separator-dropped",
        _CONFIG61,
        "        if _URL_CONTROL.search(value):\n",
        '        if _URL_CONTROL.search(value.replace("\\x1f", "")):\n',
        _K128F3,
        (f"{_C0128}[x1f]",),
    ),
    (
        "issuer128-document-issuer-slash-forgiven",
        _OIDC,
        "            if issuer != self.issuer:\n",
        '            if str(issuer).rstrip("/") != self.issuer.rstrip("/"):\n',
        _K128F3,
        (f"{_NEAR128}[gains-a-slash]", f"{_NEAR128}[loses-a-slash]"),
    ),
    (
        "issuer128-document-issuer-case-forgiven",
        _OIDC,
        "            if issuer != self.issuer:\n",
        "            if str(issuer).lower() != self.issuer.lower():\n",
        _K128F3,
        (f"{_NEAR128}[case]",),
    ),
    (
        "issuer128-document-issuer-compared-as-fetched",
        _OIDC,
        "            if issuer != self.issuer:\n",
        "            if issuer != str(httpx.URL(self.issuer)):\n",
        _K128F3,
        (f"{_NEAR128}[dot-segments-resolved]",),
    ),
]

# Reference records (#258). Keep each failure tied to the contract it protects.
_RECORDS258 = ROOT / "app/services/records.py"
_AUDIT258 = ROOT / "app/services/audit_log.py"
_WALK258 = "test_every_registered_inventory_read_is_scoped_and_writes_take_the_gate_first"
CASES += [
    ("ref258-" + label, source, anchor, replacement, test, (f"tests/test_records.py::{test}",))
    for label, source, anchor, replacement, test in (
        (
            "no-write-gate",
            _RECORDS258,
            "    await acquire_write_gate(session, tenant_id=principal.tenant_id)",
            "",
            _WALK258,
        ),
        (
            "unscoped-list",
            _RECORDS258,
            "    query = visibility.visible(principal, model)\n",
            '    query = __import__("sqlalchemy").select(model)\n',
            _WALK258,
        ),
        (
            "all-tenants",
            ROOT / "app/services/visibility.py",
            "return select(model).where(model.tenant_id == principal.tenant_id)",
            "return select(model)",
            "test_two_tenants",
        ),
        (
            "no-s12",
            _RECORDS258,
            "if model is Person and",
            "if False and",
            "test_membership_archive_and_unlink",
        ),
        (
            "direct-parent-only",
            _RECORDS258,
            "parent_id = parent.parent_id",
            "parent_id = None",
            "test_place_loop",
        ),
        (
            "unchecked-option",
            _RECORDS258,
            'and spec["value_text"] not in field.options',
            "and False",
            "test_select_and_atomic_rollback",
        ),
        (
            "round1-first-entry-corrected",
            _RECORDS258,
            "getattr(row, field) is not None and getattr(row, field) != values[field]",
            "getattr(row, field) != values[field]",
            "test_identity_fields_and_preferences",
        ),
        (
            "round1-tag-filter",
            ROOT / "tests/test_records.py",
            "if index.policy_for(route.endpoint).family in (4, 5)",
            'if "references" in route.tags and index.policy_for(route.endpoint).family in (4, 5)',
            "test_walk_includes_another_collection_tag",
        ),
        (
            "round1-item-id-omitted",
            _AUDIT258,
            "        item_id = write.entity_id\n",
            "",
            "test_item_amendment_names_the_item_itself",
        ),
        (
            "round1-item-id-overwritten",
            _AUDIT258,
            "if item_id is not None and item_id != write.entity_id:",
            "if False:",
            "test_item_amendment_names_the_item_itself",
        ),
        (
            "model-number-is-a-preference",
            _RECORDS258,
            '"kind", "model_number", "manufacturer_party_id"',
            '"kind", "manufacturer_party_id"',
            "test_identity_fields_and_preferences",
        ),
        (
            "archive-visible",
            _RECORDS258,
            "if not include_archived:",
            "if False:",
            "test_paging_and_archived_names",
        ),
        (
            "specifications-unaudited",
            _RECORDS258,
            "writes.extend(await _specifications(session, principal, row, specs))",
            "await _specifications(session, principal, row, specs)",
            "test_specification_types",
        ),
        (
            "wrong-before",
            _AUDIT258,
            "        before=write.before,\n        after=write.after,",
            "        before=write.after,\n        after=write.after,",
            "test_lifecycle_and_images",
        ),
        (
            "split-operation",
            _AUDIT258,
            "operation_id = operation_id or uuid.uuid4()",
            "operation_id = uuid.uuid4()",
            "test_lifecycle_and_images",
        ),
        (
            "pat-is-ui",
            _AUDIT258,
            'return Actor("api",',
            'return Actor("ui",',
            "test_lifecycle_and_images",
        ),
    )
]
CASES += [
    (
        "ref258-restart-with-committed-rows",
        _CONFTEST170,
        "        asyncio.run(_clean_tables())\n",
        "",
        "test_restart_after_committed_reference_write",
        tuple(
            _T170 + f"test_restart_after_committed_reference_write[{case}]"
            for case in ("category", "archived_slot", "categories", "product_slots")
        ),
    ),
    (
        "ref258-downgrade-loses-archive",
        ROOT / "alembic/versions/20261227_004_reference_records.py",
        "WHERE archived_at IS NOT NULL",
        "WHERE false",
        "test_revision_004_refuses_to_lose_reference_history",
        (
            "tests/test_schema_revision_stops.py::test_revision_004_refuses_to_lose_reference_history",
        ),
    ),
]

# Direct entry (#259). Keep the two clocks and the independent invariants separate.
_ITEMS259 = ROOT / "app/services/items.py"
_TAGS259 = ROOT / "app/services/asset_tags.py"
_OP259 = ROOT / "app/services/operations.py"
CASES += [
    ("item259-" + label, source, anchor, replacement, test, (f"tests/test_items.py::{test}",))
    for label, source, anchor, replacement, test in (
        (
            "gate",
            _OP259,
            "await acquire_write_gate(session, tenant_id=principal.tenant_id)",
            "pass",
            "test_concurrent_tags",
        ),
        (
            "counter",
            _TAGS259,
            "asset_tag_next=number + 1",
            "asset_tag_next=number + 2",
            "test_concurrent_tags",
        ),
        (
            "retired",
            _TAGS259,
            'if tag.state == "reserved":',
            'if tag.state != "assigned":',
            "test_ledger",
        ),
        (
            "category",
            _TAGS259,
            "return category.asset_tags_in_use",
            "return section.asset_tags_in_use",
            "test_tag_policy",
        ),
        (
            "ownership",
            _ITEMS259,
            "await op.insert(Ownership, item_id=item.id, person_id=owner, "
            "opened_event_id=event.id)",
            "pass",
            "test_item_forms",
        ),
        (
            "s11",
            _ITEMS259,
            'and host.stage != "disposed" and primary is None:',
            "and False:",
            "test_s11_on_stage_change",
        ),
        (
            "occurred",
            _OP259,
            "occurred_at=when.earliest,",
            "occurred_at=date(2019, 1, 1),",
            "test_event_dates",
        ),
        (
            "recorded",
            _OP259,
            "occurred_precision=when.precision,",
            'occurred_precision=when.precision, recorded_at=__import__("datetime").datetime('
            '2000, 1, 1, tzinfo=__import__("datetime").UTC),',
            "test_event_dates",
        ),
        (
            "s2",
            _ITEMS259,
            "if (await root(op.session, op.principal, item)).id != item.id:",
            "if False:",
            "test_installed_place",
        ),
        (
            "s14",
            _ITEMS259,
            'await op.check_interval_dates([event.id], "occurred_at")',
            "pass",
            "test_placement_intervals",
        ),
        (
            "rename",
            _ITEMS259,
            "_check_rename(payload)",
            "pass",
            "test_rename_needs_a_new_name",
        ),
        (
            "uuid",
            _TAGS259,
            'if _ID.fullmatch(first.ljust(36, "0")):',
            "if False:",
            "test_tag_sequence_avoids_uuids",
        ),
        (
            "uuid-growth",
            _TAGS259,
            'if _ID.fullmatch(first.ljust(36, "0")):',
            "if _ID.fullmatch(first):",
            "test_tag_sequence_avoids_uuids",
        ),
        (
            "verification-clear",
            _ITEMS259,
            "(day is None and stored is not None) or (stored",
            "(stored",
            "test_verification_cannot_go_back",
        ),
        (
            "verification-earlier",
            _ITEMS259,
            " or (stored and day and day < stored)",
            "",
            "test_verification_cannot_go_back",
        ),
        (
            "condition-unknown",
            _ITEMS259,
            'if field == "condition" and old is None and new == "unknown":',
            "if False:",
            "test_initial_unknown_is_not_an_observation",
        ),
        (
            "condition-known",
            _ITEMS259,
            'if field == "condition" and old is None and new == "unknown":',
            'if field == "condition" and old is None:',
            "test_event_dates",
        ),
        (
            "own-case",
            _TAGS259,
            "match and old and match.id == old.id",
            "match and old and tag == old.tag",
            "test_own_tag_case",
        ),
        (
            "ascii-alphabet",
            _TAGS259,
            "not value.isascii() or not value.isprintable()",
            "not value.isprintable()",
            "test_printable_ascii",
        ),
        (
            "ascii-label",
            _TAGS259,
            '_segment(payload.asset_tag, "asset_tag")',
            "payload.asset_tag",
            "test_printable_ascii",
        ),
        (
            "ascii-prefix",
            _TAGS259,
            '_segment(values["asset_tag_prefix"], "asset_tag_prefix")',
            'values["asset_tag_prefix"]',
            "test_printable_ascii",
        ),
        (
            "ascii-resolve",
            _TAGS259,
            "if not reference.isascii():",
            "if False:",
            "test_non_ascii_reference_is_missing",
        ),
        (
            "ascii-composed",
            _TAGS259,
            'tag = _segment(tag, "asset_tag")',
            "pass",
            "test_composed_tag_is_checked",
        ),
        (
            "ascii-label-strip",
            ROOT / "app/schemas/items.py",
            "strip_whitespace=False, max_length=200",
            "strip_whitespace=True, max_length=200",
            "test_printable_ascii",
        ),
        (
            "ascii-prefix-strip",
            ROOT / "app/schemas/items.py",
            "strip_whitespace=False, max_length=180",
            "strip_whitespace=True, max_length=180",
            "test_printable_ascii",
        ),
        (
            "first-entry",
            _ITEMS259,
            "key in values and getattr(item, key) is not None "
            "and getattr(item, key) != values[key]",
            "key in values and getattr(item, key) != values[key]",
            "test_item_corrections",
        ),
    )
]

# Containment (#260). Break each invariant independently, including the two
# directions of a walk, the two ends of a link and shared event dates.
_TREE260 = ROOT / "app/services/tree.py"
_STAYS260 = ROOT / "app/services/containment.py"
CASES += [
    (
        "contain260-" + label,
        source,
        anchor,
        replacement,
        "test_containment and " + test,
        (f"tests/test_containment.py::{test}",),
    )
    for label, source, anchor, replacement, test in (
        (
            "gate",
            _OP259,
            "await acquire_write_gate(session, tenant_id=principal.tenant_id)",
            "pass",
            "test_race",
        ),
        ("part", _STAYS260, 'if part.form != "part":', "if False:", "test_forms"),
        ("parent", _STAYS260, 'if parent.form == "accessory":', "if False:", "test_forms"),
        ("s1", _TREE260, "if installing and any(", "if False and any(", "test_tree"),
        (
            "cycle-up",
            _TREE260,
            "if any(cycle for _, cycle in rows):",
            "if False:",
            "test_corrupt_loop",
        ),
        (
            "cycle-down",
            _TREE260,
            "if any(row.is_cycle for row in rows):",
            "if False:",
            "test_corrupt_loop",
        ),
        ("s2", _STAYS260, '(Placement, "placement"),', "", "test_broken_root"),
        ("s3", _STAYS260, '(Assignment, "assignment"),', "", "test_broken_root"),
        (
            "place",
            _STAYS260,
            "for model in (Placement, Assignment):",
            "for model in (Assignment,):",
            "test_lifecycle",
        ),
        (
            "assignee",
            _STAYS260,
            "for model in (Placement, Assignment):",
            "for model in (Placement,):",
            "test_lifecycle",
        ),
        ("s6", _STAYS260, "await op.session.scalar(occupied) or ", "", "test_slots"),
        ("s6-from", _STAYS260, "Link.from_slot_id == key,", "False,", "test_link_slots"),
        ("s6-to", _STAYS260, "Link.to_slot_id == key", "False", "test_link_slots"),
        ("s7-item", _STAYS260, "a.item_id == b.item_id", "False", "test_overlap"),
        ("s7-slot", _STAYS260, "a.slot_id == b.slot_id", "False", "test_overlap"),
        (
            "s7-touch",
            _STAYS260,
            "a.starts_by < b.ends_from",
            "a.starts_by <= b.ends_from",
            "test_overlap",
        ),
        ("s7-shared", _STAYS260, "a.closed_event_id.in_(event_ids)", "False", "test_shared_move"),
        (
            "s14",
            _OP259,
            "if await self.session.scalar(reversed_dates):",
            "if False:",
            "test_interval_order",
        ),
        ("s18", _OP259, "if await self.session.scalar(orphan):", "if False:", "test_orphan"),
        ("s19", _STAYS260, "if slot.removed_at is not None:", "if False:", "test_slots"),
        ("parent-slot", _STAYS260, "if slot.item_id != parent.id:", "if False:", "test_slots"),
        ("copy", _TREE260, "ProductSlot.archived_at.is_(None),", "", "test_slot_snapshots"),
        ("accessory", _TREE260, ' or item.form == "accessory"', "", "test_slot_snapshots"),
        ("correct", _STAYS260, "if change:", "if False:", "test_amend_slots_and_dates"),
        (
            "recording-root",
            _OP259,
            "system_item_id=system_item_id,",
            "system_item_id=None,",
            "test_backdated_recording",
        ),
        (
            "retain-root",
            _STAYS260,
            "await _correct(op, event, payload.reason, **fields)",
            "await _correct(op, event, payload.reason, system_item_id=None, **fields)",
            "test_backdated_recording",
        ),
        (
            "atomic",
            _STAYS260,
            "await op.update(old, closed_event_id=event.id)\n    else:",
            "await op.update(old, closed_event_id=event.id)\n"
            "        await op.session.commit()\n    else:",
            "test_rollback",
        ),
    )
]

# PR #276. Certain spans must overlap. Uncertainty alone cannot prohibit a stay.
CASES += [
    (
        "contain260-history-" + label,
        source,
        anchor,
        replacement,
        "test_containment and " + test,
        (f"tests/test_containment.py::{test}",),
    )
    for label, source, anchor, replacement, test in (
        (
            "proposal",
            _STAYS260,
            "await tree.check_dated_loop(op, part, changes=changed, field=field)",
            "pass",
            "test_dated_loop",
        ),
        (
            "open",
            _STAYS260,
            "await tree.check_dated_loop(op, part, parent=parent, start=when.latest)",
            "pass",
            "test_dated_loop",
        ),
        (
            "shared",
            _TREE260,
            "e.closed_event_id.in_(changes)",
            "False",
            "test_shared_loop",
        ),
        (
            "touch",
            _TREE260,
            "hi.is_(None), lo < hi",
            "hi.is_(None), lo <= hi",
            "test_dated_intersection",
        ),
        (
            "approximate",
            _STAYS260,
            "if when.latest is not None:",
            'if when.precision == "exact":',
            "test_approximate_loop",
        ),
        (
            "latest-start",
            _STAYS260,
            "parent=parent, start=when.latest",
            "parent=parent, start=when.earliest",
            "test_approximate_loop",
        ),
        (
            "unknown-end",
            _TREE260,
            " & (e.closed_event_id.is_(None) | e.end_min.is_not(None))",
            "",
            "test_approximate_loop",
        ),
        (
            "union",
            _TREE260,
            "hi = func.least(path.c.hi, e.end_min)",
            "hi = func.greatest(path.c.hi, e.end_min)",
            "test_disjoint_stays",
        ),
        (
            "seed-end",
            _TREE260,
            'bound(Event.occurred_at, "earliest")',
            'bound(Event.occurred_at, "latest")',
            "test_tighten_loop",
        ),
        (
            "ancestor-end",
            _TREE260,
            'closing.c.lo.label("end_min")',
            'closing.c.hi.label("end_min")',
            "test_ancestor_end",
        ),
        (
            "visible-event",
            _TREE260,
            "op.visible(Event)",
            "select(Event)",
            "test_dated_loop_scope",
        ),
        (
            "visible-stay",
            _TREE260,
            "op.visible(Installation)",
            "select(Installation)",
            "test_dated_loop_scope",
        ),
    )
]

# Last verified (#273): the future bound and the null no-op, broken separately.
CASES += [
    ("item273-" + label, source, anchor, replacement, test, (f"tests/test_items.py::{test}",))
    for label, source, anchor, replacement, test in (
        (
            "future-unchecked",
            _ITEMS259,
            "and day > latest_event_day():",
            "and False:",
            "test_verification_cannot_be_in_the_future",
        ),
        (
            "no-allowance",
            _OP259,
            "+ timedelta(days=1)",
            "+ timedelta(days=0)",
            "test_verification_cannot_be_in_the_future",
        ),
        (
            "two-days",
            _OP259,
            "+ timedelta(days=1)",
            "+ timedelta(days=2)",
            "test_verification_cannot_be_in_the_future",
        ),
        (
            "local-date",
            _OP259,
            "_now().astimezone(UTC).date()",
            "_now().date()",
            "test_verification_cannot_be_in_the_future",
        ),
        (
            "post-unchecked",
            _ITEMS259,
            "if day is not None and day != stored and",
            "if item is not None and day is not None and day != stored and",
            "test_verification_cannot_be_in_the_future",
        ),
        (
            "patch-unchecked",
            _ITEMS259,
            "if day is not None and day != stored and",
            "if item is None and day is not None and day != stored and",
            "test_verification_cannot_be_in_the_future",
        ),
        (
            "repeat-refused",
            _ITEMS259,
            "if day is not None and day != stored and",
            "if day is not None and",
            "test_verification_cannot_be_in_the_future",
        ),
        (
            "null-refused",
            _ITEMS259,
            "(day is None and stored is not None)",
            "(day is None)",
            "test_null_verification_on_an_item_never_verified",
        ),
    )
]

# Event dates (#277). Let an exact day through, then check only a range's first day.
CASES += [
    (
        "event277-" + label,
        _OP259,
        "if end > limit:",
        replacement,
        "test_future_event_dates",
        ("tests/test_items.py::test_future_event_dates",),
    )
    for label, replacement in (
        ("exact", "if start != end and end > limit:"),
        ("range", "if start > limit:"),
    )
]

# Receipt invariants and the distinct unknowns in the read path (#261).
_RECEIPTS = ROOT / "app/services/acquisitions.py"
_COSTS = ROOT / "app/services/costs.py"
CASES += [
    ("acq261-" + label, source, anchor, replacement, test, (f"tests/test_acquisitions.py::{test}",))
    for label, source, anchor, replacement, test in (
        (
            "fill",
            _RECEIPTS,
            "if old is None or old == new:",
            "if old == new:",
            "test_first_entry",
        ),
        (
            "change",
            _RECEIPTS,
            "if old is None or old == new:",
            "if old is None or old == new or new is not None:",
            "test_recorded_share",
        ),
        (
            "clear",
            _RECEIPTS,
            "if old is None or old == new:",
            "if old is None or old == new or new is None:",
            "test_recorded_share",
        ),
        (
            "range-patch",
            _RECEIPTS,
            'if row is not None and row.acquired_precision == "approximate":',
            "if False:",
            "test_receipt_range_patch",
        ),
        (
            "range-order",
            _RECEIPTS,
            "Acquisition.acquired_on_latest.desc().nulls_last(),",
            "",
            "test_receipt_range_order",
        ),
        ("s8-limit", _RECEIPTS, "sum(explicit) > amount", "False", "test_share_limits"),
        (
            "s8-unknown",
            _RECEIPTS,
            "amount is None or sum(explicit) > amount",
            "amount is not None and sum(explicit) > amount",
            "test_share_limits",
        ),
        (
            "s8-edit",
            _RECEIPTS,
            "_check_shares(values, allocations)\n        for share in shares:",
            "for share in shares:",
            "test_concurrent_allocations",
        ),
        ("s10-assembly", _RECEIPTS, 'if item.form == "assembly":', "if False:", "test_funding"),
        (
            "s10-kind",
            _RECEIPTS,
            'if (values["kind"] == "item") != bool(allocations):',
            "if False:",
            "test_funding",
        ),
        (
            "s16",
            _RECEIPTS,
            "if ref == currencies.code:",
            "if False:",
            "test_same_currency_snapshot",
        ),
        (
            "s17",
            _RECEIPTS,
            "settings is None or not settings.reference_currency",
            "settings is None",
            "test_reference_required",
        ),
        (
            "no-receipt",
            _COSTS,
            'Cost(reason="no_acquisition")',
            'Cost(reason="no_acquisition", amount_minor=0)',
            "test_unknown_costs",
        ),
        (
            "no-line-amount",
            _COSTS,
            'Cost(**origin, reason="unknown_line")',
            'Cost(**origin, reason="unknown_line", amount_minor=0)',
            "test_unknown_costs",
        ),
        (
            "no-share",
            _COSTS,
            "minor = share.allocated_minor",
            "minor = share.allocated_minor or 0",
            "test_unknown_costs",
        ),
        ("snapshot", _RECEIPTS, "or amount != old:", ":", "test_snapshot"),
        (
            "currency-image",
            _OP259,
            "if before_extra == after_extra and all(",
            "if all(",
            "test_currency_correction",
        ),
        (
            "mask",
            _COSTS,
            "if not visibility.can_read_costs(principal):",
            "if False:",
            "test_item_cost_mask",
        ),
    )
]

# Repairing a recorded receipt (#278). Break stored and proposed duplicates separately.
CASES += [
    (
        "acq278-" + label,
        _RECEIPTS,
        anchor,
        replacement,
        test,
        (f"tests/test_acquisitions.py::{test}",),
    )
    for label, anchor, replacement, test in (
        (
            "reason",
            'for key in values.keys() | {"currency"}',
            'for key in (values.keys() | {"currency"}) - {"item_id"}',
            "test_repoint_reason",
        ),
        (
            "funded",
            "or await op.session.scalar(op.visible(Share).where(Share.item_id == item.id))",
            "or False",
            "test_repoint_funding",
        ),
        (
            "proposed",
            "item.id in claimed",
            "False",
            "test_repoint_funding",
        ),
        (
            "append-sum",
            "_check_shares(values, allocations)\n        line = await op.insert(",
            "if not last_position:\n            _check_shares(values, allocations)\n"
            "        line = await op.insert(",
            "test_append_limits",
        ),
    )
]

# Item lists (#262). Break the menu, filters, projections and paging independently.
CASES += [
    (
        "list262-" + label,
        ROOT / "app/services/item_lists.py",
        anchor,
        replacement,
        test,
        (f"tests/test_item_lists.py::{test}",),
    )
    for label, anchor, replacement, test in (
        (
            "old-roles",
            "RolePeriod.closed_event_id.is_(None)",
            "True",
            "test_menu_and_current_roles",
        ),
        (
            "phones",
            '("smartphone", "tablet")',
            '("smartphone",)',
            "test_menu_and_current_roles",
        ),
        (
            "role-filter",
            "current_role == role",
            "True",
            "test_menu_and_current_roles",
        ),
        (
            "closed-installations",
            "Installation.closed_event_id.is_(None)",
            "True",
            "test_current_installations_only",
        ),
        (
            "archive",
            "if not include_archived:",
            "if False:",
            "test_sections_tenants_and_archive",
        ),
        (
            "section",
            "Item.section_id == section",
            "True",
            "test_sections_tenants_and_archive",
        ),
        (
            "serial",
            "contains(Item.serial)",
            "False",
            "test_search_is_literal_and_returns_each_match_once",
        ),
        (
            "tag-case",
            "contains(AssetTag.tag)",
            "func.strpos(AssetTag.tag, q) > 0",
            "test_search_is_literal_and_returns_each_match_once",
        ),
        (
            "retired-label",
            "AssetTag.item_id == Item.id, contains",
            'AssetTag.item_id == Item.id, AssetTag.state == "assigned", contains',
            "test_search_is_literal_and_returns_each_match_once",
        ),
        (
            "product-mask",
            'products.c.id.label("product_id")',
            'Item.product_id.label("product_id")',
            "test_visible_product_and_placement",
        ),
        (
            "place-mask",
            ".join(places,",
            ".outerjoin(places,",
            "test_visible_product_and_placement",
        ),
        (
            "load-all",
            ".limit(limit + 1)",
            ".limit(None)",
            "test_two_thousand_items_are_paged_in_sql",
        ),
        (
            "last-page",
            "has_more=len(found) > limit",
            "has_more=len(found) >= limit",
            "test_two_thousand_items_are_paged_in_sql",
        ),
    )
]

# Page-specific paths and the shared cost mask.
CASES += [
    ("list262-" + label, source, anchor, replacement, test, (f"tests/test_item_lists.py::{test}",))
    for label, source, anchor, replacement, test in (
        (
            "path-order",
            _TREE260,
            ".order_by(path.c.depth)\n    )\n    for row",
            ".order_by(path.c.depth.desc())\n    )\n    for row",
            "test_path_and_inherited_place",
        ),
        (
            "path-cycle",
            _TREE260,
            "if row.is_cycle:",
            "if False:",
            "test_path_cycle",
        ),
        (
            "path-mask",
            _TREE260,
            "paths[row.start_id] = None",
            "continue",
            "test_path_and_inherited_place",
        ),
        (
            "slot-mask",
            _TREE260,
            'slots.c.id.label("slot_id")',
            'Installation.slot_id.label("slot_id")',
            "test_path_and_inherited_place",
        ),
        (
            "root-place",
            ROOT / "app/services/item_lists.py",
            "placements.get(root_id)",
            "placements.get(item.id)",
            "test_path_and_inherited_place",
        ),
        (
            "cost-mask",
            _COSTS,
            "if not visibility.can_read_costs(principal):",
            "if False:",
            "test_list_cost_parity",
        ),
    )
]

# #266: Each inventory read has its own scope and its own call into the service.
CASES += [
    (
        f"mcp266-scope-{tool}",
        _REGISTRY,
        f'"{tool}": Scope.READ,',
        f'"{tool}": Scope.WRITE,',
        "test_every_read_tool_serves_a_read_grant",
        ("tests/test_auth_tokens.py::test_every_read_tool_serves_a_read_grant",),
    )
    for tool in ("get_item", "search", "get_system", "get_acquisition")
]

CASES += [
    ("mcp266-" + label, _MCP, anchor, replacement, test, (f"tests/test_mcp.py::{test}",))
    for label, anchor, replacement, test in (
        (
            "item-mask",
            'item.model_dump(mode="json", exclude_unset=True)',
            'item.model_dump(mode="json")',
            "test_masked_cost",
        ),
        (
            "search-mask",
            'page.model_dump(mode="json", exclude_unset=True)',
            'page.model_dump(mode="json")',
            "test_masked_cost",
        ),
        (
            "search-tags",
            "q=q,",
            "q=None,",
            "test_tenant_resolution",
        ),
        (
            "search-parts",
            "parts=parts,",
            "parts=None,",
            "test_search_filters",
        ),
        (
            "tree-depth",
            "for node in nodes]",
            "for node in nodes if node.depth < 2]",
            "test_inventory_parity",
        ),
        (
            "acquisition-lines",
            'receipt.model_dump(mode="json")',
            'receipt.model_dump(mode="json", exclude={"lines"})',
            "test_inventory_parity",
        ),
        (
            "argument-bound",
            "q: Name | None = None,",
            "q: str | None = None,",
            "test_argument_refusals",
        ),
    )
]

#: The suites a case's `-k` expression selects from. The whole `tests/` tree, so
#: a case never needs a file list kept beside it.
TEST_FILES = ["tests"]


def expected_tests(case: Case) -> tuple[str, ...]:
    """The node ids a case names as the tests it expects to go red, or () (#78)."""
    named = case[5] if len(case) > 5 else ()
    return named.tests if isinstance(named, AnyOf) else named


def owes_each(case: Case) -> bool:
    """Whether the case owes a kill by each test it names: it names more than one,
    and not as `AnyOf` (#106)."""
    return len(expected_tests(case)) > 1 and not isinstance(case[5], AnyOf)


def limit_of(case: Case) -> Limit:
    """The case's own limit, or the default (#87)."""
    return case[6] if len(case) > 6 else DEFAULT_LIMIT


def anchor_problems(cases: Iterable[Case]) -> list[str]:
    """Every case whose anchor does not match exactly one place in its file,
    as `label — path: anchor matched N times`. Shared by the harness, which
    refuses to run such a case, and by `tests/test_mutation_anchors.py`, which
    fails the suite on one."""
    texts: dict[pathlib.Path, str] = {}
    stale = []
    for label, path, anchor, *_ in cases:
        if path not in texts:
            texts[path] = path.read_text() if path.exists() else ""
        count = texts[path].count(anchor)
        if count != 1:
            where = path.resolve().relative_to(ROOT.parent)
            stale.append(f"{label} — {where}: anchor matched {count} times")
    return stale


#: A named test, as pytest takes one on its command line: a test file under one of
#: `TEST_FILES`, then the names of a class and a test or of a test alone, then at
#: most one parametrization. A prefix cut anywhere else (`::test_a` for `test_ab`)
#: is not one: it could not be run on its own, and it would name tests it doesn't.
NAMED_TEST = re.compile(r"(?P<path>[^:\[\]]+\.py)(?P<names>(?:::\w+)*)(?P<params>\[.*\])?")


def expectation_problems(cases: Iterable[Case], root: pathlib.Path = ROOT) -> list[str]:
    """Every case whose named tests are not tests that exist, as
    `label — names <entry>: <why>`. Shared with `tests/test_mutation_anchors.py`,
    which fails the suite on one, so a renamed test fails in the PR that renames
    it rather than as an ERROR in a harness run (#78)."""
    problems = []
    for case in cases:
        if len(case) <= 5:
            continue
        label, expected = case[0], case[5]
        if isinstance(expected, AnyOf):
            why = _any_of_problem(expected)
            if why:
                problems.append(f"{label} — {why}")
                continue
            expected = expected.tests
        elif len(case) > 6 and isinstance(case[6], Limit) and case[6].hangs and len(expected) > 1:
            problems.append(
                f"{label} — expects a hang and names {len(expected)} tests: a stopped run"
                " cannot say which hung, so it names one, or AnyOf"
            )
        if not isinstance(expected, tuple) or not expected:
            problems.append(f"{label} — names {expected!r}: not a tuple of node ids")
            continue
        for entry in expected:
            why = _named_test_problem(entry, root)
            if why:
                problems.append(f"{label} — names {entry!r}: {why}")
        why = _limit_problem(case[6:])
        if why:
            problems.append(f"{label} — {why}")
    return problems


def _any_of_problem(marker: AnyOf) -> str | None:
    """What is wrong with an `AnyOf`: nothing, or that it names fewer than two tests
    (any one of one is that one) or gives no reason (#106)."""
    if not isinstance(marker.tests, tuple) or len(marker.tests) < 2:
        return f"AnyOf {marker.tests!r}: not a tuple of two or more node ids"
    if not (isinstance(marker.why, str) and marker.why.strip()):
        return "AnyOf gives no reason why one test going red is enough"
    return None


def _limit_problem(rest: tuple) -> str | None:
    """What is wrong with what follows a case's named tests: nothing, or one `Limit` of
    some seconds (#87)."""
    if not rest:
        return None
    if len(rest) > 1 or not isinstance(rest[0], Limit):
        return f"ends {rest!r}: after the named tests, only a Limit"
    if not (isinstance(rest[0].seconds, int | float) and rest[0].seconds > 0):
        return f"limit {rest[0].seconds!r}: not a positive number of seconds"
    return None


def _named_test_problem(entry: object, root: pathlib.Path) -> str | None:
    match = NAMED_TEST.fullmatch(entry) if isinstance(entry, str) else None
    if not match or (match["params"] and not match["names"]):
        return "not a node id"
    path = match["path"]
    if not any(path.startswith(f"{suite}/") for suite in TEST_FILES):
        return f"not under {', '.join(TEST_FILES)}"
    if not (root / path).is_file():
        return "no such file"
    text = (root / path).read_text()
    for name in match["names"].split("::")[1:]:
        if not re.search(rf"^\s*(?:async\s+def|def|class)\s+{name}\b", text, re.MULTILINE):
            return f"{path} defines no {name}"
    return None


#: Collects the tests under the paths it is given, from the working directory, as each of
#: the harness's runs does, and writes each test's node id with the names pytest's `-k`
#: matches it by (its own, its parents', its markers' and its extra keywords: what
#: `KeywordMatcher.from_item` reads) to the JSON file its first argument names (#115).
_COLLECT_KEYWORDS = """
import json
import sys

import pytest
from _pytest.mark import KeywordMatcher


class Keywords:
    def __init__(self):
        self.items = {}

    def pytest_collection_finish(self, session):
        for item in session.items:
            self.items[item.nodeid] = sorted(KeywordMatcher.from_item(item)._names)


keywords = Keywords()
code = pytest.main(["--collect-only", "-q", *sys.argv[2:]], plugins=[keywords])
with open(sys.argv[1], "w") as out:
    json.dump(keywords.items, out)
sys.exit(code)
"""


def collected_keywords(
    paths: Sequence[str] = TEST_FILES, *, cwd: pathlib.Path = ROOT, options: Sequence[str] = ()
) -> dict[str, frozenset[str]]:
    """Every test pytest collects under `paths`, by node id, with the names its `-k`
    matches the test by (#115). One collection, in a process of its own, as the
    harness's runs are: `selection_problems` then judges every case's `-k` against it
    without a run per case. `cwd` and `options` are for the harness's own tests, which
    collect a probe."""
    with tempfile.TemporaryDirectory() as tmp:
        out = pathlib.Path(tmp) / "keywords.json"
        proc = subprocess.run(
            [sys.executable, "-c", _COLLECT_KEYWORDS, str(out), *paths, *options],
            cwd=cwd,
            capture_output=True,
            text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"collecting {', '.join(paths)} exited {proc.returncode}:\n{proc.stdout[-4000:]}"
            )
        return {node: frozenset(names) for node, names in json.loads(out.read_text()).items()}


def _selects(expr: str) -> Callable[[frozenset[str]], bool]:
    """Whether pytest's `-k expr` selects a test it matches by these names, judged by
    pytest's own parser and matcher, as its deselection judges it: an expression that is
    blank once its leading space is gone selects every test (#115)."""
    from _pytest.mark import KeywordMatcher
    from _pytest.mark.expression import Expression

    text = expr.lstrip()
    if not text:
        return lambda names: True
    compiled = Expression.compile(text)
    return lambda names: compiled.evaluate(KeywordMatcher(names))


def selection_problems(cases: Iterable[Case], collected: Mapping[str, frozenset[str]]) -> list[str]:
    """Every test a case names that its own `-k` does not select, over the tests
    `collected_keywords` read, as `label — -k <expr> selects none of <entry>` (#115). A
    test named without its parameters is selected when the `-k` selects one of its
    parametrizations, a named parametrization when it selects that one, and a file when
    it selects a test in it. A named entry nothing collected is under is reported too.

    Shared with `tests/test_mutation_anchors.py`, which fails the suite on one, so the
    mistake fails in the PR that makes it rather than in a harness run, where a named
    test that never runs would otherwise read as one that ran and passed. The harness
    tells the two apart as well, from the run of each (`_each_verdict`), since this
    check does not run when a case is driven alone."""
    by_file: dict[str, list[tuple[str, frozenset[str]]]] = defaultdict(list)
    for node, names in collected.items():
        by_file[node.split("::", 1)[0]].append((node, names))
    problems = []
    for case in cases:
        expected = expected_tests(case)
        if not isinstance(expected, tuple) or not expected:
            continue
        label, expr = case[0], case[4]
        try:
            selects = _selects(expr)
        except SyntaxError:  # pytest's own refusal of an expression it cannot read
            problems.append(f"{label} — -k {expr!r} is not an expression pytest reads")
            continue
        for entry in expected:
            if not isinstance(entry, str):
                continue
            under = [n for node, n in by_file[entry.split("::", 1)[0]] if is_named(node, (entry,))]
            if not under:
                problems.append(f"{label} — names {entry!r}: no test is collected under it")
            elif not any(selects(names) for names in under):
                problems.append(f"{label} — -k {expr!r} selects none of {entry}")
    return problems


def is_named(node_id: str, expected: Sequence[str]) -> bool:
    """Whether `node_id` is one of the named tests, or a test or a parametrization
    under one."""
    return any(node_id == e or node_id.startswith((f"{e}::", f"{e}[")) for e in expected)


#: pytest's exit status when collection found tests but `-k` deselected them all.
#: Non-zero, and not a failure — a harness that reads "anything but 0" as a kill
#: reports a mutant nothing ran against as killed. Same trap as an empty
#: parametrize being a skip, one layer further out.
NO_TESTS_SELECTED = 5


#: How each selection runs: quiet, stopping at the first failure, with the short
#: test summary listing what failed (`-rf`), and with no colour codes, which would
#: otherwise reach the captured output under `FORCE_COLOR` and wrap the node id. The
#: named tests of a case that owes a kill by each run without `-x` (#106).
PYTEST_OPTIONS = ["-q", "-x", "--no-header", "-rf", "--color=no"]

#: What the run of each adds, after `PYTEST_OPTIONS` (#115): every outcome in the short
#: summary, by node id (a later `-r` replaces an earlier one), so that the run says which
#: of the named tests it ran, not only which failed. `--no-fold-skipped` keeps a skip's
#: node id, which pytest otherwise folds into a count by file and line.
EVERY_OPTIONS = ["-rfsxXp", "--no-fold-skipped"]

#: The word a line of the short summary starts with, for each outcome of a test that ran.
RAN_WORDS = ("FAILED", "PASSED", "SKIPPED", "XFAIL", "XPASS", "ERROR")

#: The command each selection runs under, from `ROOT`.
PYTEST = ["uv", "run", "pytest"]

#: What each run is started under (#229): the leader of a session of its own, which
#: starts the run in a process group of its own inside it and ends with the run's status.
#: Its standard input is the read end of a pipe whose write end the harness alone holds,
#: so the kernel closes it when the harness closes it or goes, however it goes: an exit,
#: a `Stopped`, or SIGKILL, which runs no `finally`. Then the keeper sends the run's group
#: SIGKILL, which a test cannot catch or ignore as it can SIGTERM. It sends it again once
#: the run has ended, in case a test left a process behind (#93), and reaps the run
#: itself, so the run's own process is gone when the keeper's status is read. The keeper
#: is outside the group it kills, which is what lets it reap. Its own session keeps a
#: terminal's ^C and hangup, which reach the foreground group, from ending it before it
#: has stopped the run. A process a test started in a session or group of its own still
#: outlives the run (#93).
RUN_KEEPER = (
    "import contextlib, os, signal, subprocess, sys, threading\n"
    "run = subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL, process_group=0)\n"
    "def stop():\n"
    "    with contextlib.suppress(ProcessLookupError):\n"
    "        os.killpg(run.pid, signal.SIGKILL)\n"
    "def lifeline():\n"
    "    while os.read(0, 512):\n"
    "        pass\n"
    "    stop()\n"
    "threading.Thread(target=lifeline, daemon=True).start()\n"
    "code = run.wait()\n"
    "stop()\n"
    "if code < 0:\n"
    "    with contextlib.suppress(OSError):\n"
    "        signal.signal(-code, signal.SIG_DFL)\n"
    "    os.kill(os.getpid(), -code)\n"
    "sys.exit(code if code >= 0 else 128 - code)\n"
)

#: What holds a mutated file while its mutant is applied (#229): a process in a session of
#: its own, so that no signal sent to the harness's group reaches it, whose standard input
#: is the read end of a pipe whose write end the harness alone holds. When the harness
#: closes it, after its own restore, or goes, however it goes, the guard writes the file's
#: backup back, byte for byte, and removes the backup. A guard ended with the harness, by a
#: signal sent to it or by the machine going down, restores nothing: the next start finds
#: the tree dirty and refuses (`main`).
MUTANT_GUARD = (
    "import os, sys\n"
    "path, backup = sys.argv[1:]\n"
    "while os.read(0, 512):\n"
    "    pass\n"
    "with open(backup, 'rb') as file:\n"
    "    original = file.read()\n"
    "with open(path, 'wb') as file:\n"
    "    file.write(original)\n"
    "os.remove(backup)\n"
)

#: The signals that stop the harness by unwinding it (#229): ^C, a `kill` or a CI
#: cancellation's SIGTERM, and the hangup of a terminal or a session that closes. Each is
#: raised as `Stopped` where it lands, so the run's stop and the file's restore run as for
#: any other end of a case; the harness then ends by the same signal. One the harness was
#: started ignoring (`nohup`, a shell's background job) stays ignored.
STOPPING = (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)


class Stopped(BaseException):
    """One of `STOPPING`, raised where it landed (#229). A `BaseException`, as
    `KeyboardInterrupt` is, so that no `except Exception` keeps the harness going."""

    def __init__(self, signum: int):
        super().__init__(signum)
        self.signum = signum


def _stop(signum: int, _frame: object) -> None:
    raise Stopped(signum)


@contextlib.contextmanager
def stopping_on_signals() -> Iterator[None]:
    """Each of `STOPPING` the process does not ignore raised as `Stopped` until the block
    ends, and then handled as it was before."""
    before = {each: signal.getsignal(each) for each in STOPPING}
    for each, handler in before.items():
        if handler is not signal.SIG_IGN:
            signal.signal(each, _stop)
    try:
        yield
    finally:
        for each, handler in before.items():
            signal.signal(each, handler)


def start_guard(path: pathlib.Path, backup: str) -> subprocess.Popen:
    """`MUTANT_GUARD` over `path`, holding `backup`, until `release` is given it or the
    harness goes."""
    return subprocess.Popen(
        [sys.executable, "-I", "-c", MUTANT_GUARD, os.fspath(path.absolute()), backup],
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def release(guard: subprocess.Popen) -> None:
    """The guard's pipe closed, and the guard waited for: the file is its backup's bytes
    and the backup is gone when this returns."""
    guard.stdin.close()
    guard.wait()


#: The separator pytest writes above the short test summary.
SHORT_SUMMARY = "short test summary info"


class Outcome(NamedTuple):
    #: pytest's exit status.
    code: int
    #: pytest's last line: `1 failed, 40 passed in 2.10s`.
    summary: str
    #: The node id of the first test the short summary lists as FAILED, or None.
    first_failed: str | None
    #: The run reached its limit and was stopped, so it says nothing of a test (#87).
    stopped: bool = False
    #: The node id of every test the short summary lists as FAILED, in its order (#106).
    failed: tuple[str, ...] = ()
    #: The node id of every test the short summary lists with an outcome, in its order:
    #: in the run of each, every test it ran, which is what its `-k` selected (#115).
    ran: tuple[str, ...] = ()


def failed_node_id(line: str) -> str:
    """The node id in one `FAILED <node id>[ - <message>]` line of the short summary.

    pytest appends the failure's message after ` - ` (trimmed to the terminal's
    width, or whole on CI), and a parametrized id may hold spaces and brackets of
    its own (`[203.0.113.8, [2001:db8::9]:4321, …]`). So a node id with parameters
    ends at the first `] - `, or with the line, and one without ends at the first
    ` - `. A parameter id holding `] - ` would be cut short; none does."""
    return _node_id(line.removeprefix("FAILED "))


def _node_id(rest: str) -> str:
    """The node id at the start of what follows a summary line's first word."""
    head, bracket, _ = rest.partition("[")
    if not bracket or " " in head:
        return rest.split(" - ", 1)[0]
    end = rest.find("] - ", len(head))
    return rest if end == -1 else rest[: end + 1]


def failed_tests(lines: Sequence[str]) -> tuple[str, ...]:
    """Every FAILED node id in the short test summary, in its order, read only below
    its separator: a test's captured output above it can print a line that starts
    with `FAILED ` too (#106)."""
    in_summary = False
    failed = []
    for line in lines:
        if not in_summary:
            in_summary = line.startswith("=") and SHORT_SUMMARY in line
        elif line.startswith("FAILED "):
            failed.append(failed_node_id(line))
    return tuple(failed)


def ran_tests(lines: Sequence[str]) -> tuple[str, ...]:
    """Every node id the short test summary lists with an outcome (`RAN_WORDS`), in its
    order, read only below its separator, as `failed_tests` reads (#115)."""
    in_summary = False
    ran = []
    for line in lines:
        if not in_summary:
            in_summary = line.startswith("=") and SHORT_SUMMARY in line
            continue
        word, space, rest = line.partition(" ")
        if space and word in RAN_WORDS:
            ran.append(_node_id(rest))
    return tuple(ran)


def first_failed(lines: Sequence[str]) -> str | None:
    """The first FAILED node id in the short test summary, or None."""
    failed = failed_tests(lines)
    return failed[0] if failed else None


def run(
    expr: str,
    paths: Sequence[str] = TEST_FILES,
    *,
    limit: float = DEFAULT_LIMIT.seconds,
    every: bool = False,
    cwd: pathlib.Path = ROOT,
    pytest: Sequence[str] = PYTEST,
) -> Outcome:
    """The tests under `paths` that `expr` selects, run once, for at most `limit`
    seconds, stopping at the first failure unless `every` asks for each (#106).
    `cwd` and `pytest` are for the harness's own tests, which run it against a
    probe.

    The run is a process group of its own under `RUN_KEEPER`, so a run that reaches
    its limit is stopped whole: `uv`, the pytest it starts, and whatever a test
    started, none of which may go on using the test database once the next run has
    begun (#87). The keeper is the process started and waited for here. Its output
    goes to a file, not a pipe, which a process left holding it could keep open."""
    options = [option for option in PYTEST_OPTIONS if not (every and option == "-x")]
    with tempfile.TemporaryFile("w+") as out:
        proc = subprocess.Popen(
            [
                *(sys.executable, "-I", "-c", RUN_KEEPER),
                *(*pytest, *paths, "-k", expr, *options, *(EVERY_OPTIONS if every else ())),
            ],
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=out,
            stderr=subprocess.DEVNULL,
            text=True,
            start_new_session=True,
        )
        stopped = False
        try:
            proc.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            stopped = True
        finally:
            # The whole group goes before the harness moves on: on the limit, on
            # anything else that ends the wait (a `Stopped`), and after a run that
            # ended, in case a test left a process behind. The keeper sends it when
            # its standard input closes, and reaps the run before it ends.
            proc.stdin.close()
            proc.wait()
        if stopped:
            return Outcome(proc.returncode, f"stopped at the limit of {limit:g}s", None, True)
        out.seek(0)
        lines = out.read().strip().splitlines()
    failed = failed_tests(lines)
    summary = lines[-1] if lines else ""
    return Outcome(
        proc.returncode, summary, failed[0] if failed else None, False, failed, ran_tests(lines)
    )


def is_kill(outcome: Outcome) -> bool:
    """A kill is a test FAILURE on the named assertion — pytest exit 1 with a
    summary saying "failed" and no errors. A mutant that stops the file
    importing, or breaks collection, produces errors, not failures, and an
    error proves the mutant is a syntax accident rather than a semantic
    fault the suite caught."""
    return outcome.code == 1 and "failed" in outcome.summary and "error" not in outcome.summary


class Verdict(NamedTuple):
    #: RED (killed, by a named test when the case names any, by each when it owes a
    #: kill by each, or stopped at the limit when the case expects a hang), or a
    #: finding: GREEN, WRONG, BLIND, HANG, SICK, NONE, SKIP or ERROR.
    name: str
    #: What the harness prints for the case, the verdict's name first.
    report: str


def judge(case: Case, runner: Callable[..., Outcome] | None = None) -> Verdict:
    """Run one case: its selection unmutated, then against its mutant, and, when
    the case names its tests and another test stopped that run, the named tests
    alone against the same mutant. A case that owes a kill by each test it names
    runs them alone after any kill, without `-x` (#106). The file is restored
    before this returns. `runner` is `run` unless a test gives its own.

    Every run has the case's limit. A case that expects a hang runs the tests it
    names alone, both times, since a run the limit stops names no test (#87)."""
    runner = runner or run
    label, path, old, new, expr = case[:5]
    expected = expected_tests(case)
    each = owes_each(case)
    limit = limit_of(case)
    paths = expected if limit.hangs else TEST_FILES
    original = path.read_text()
    if original.count(old) != 1:
        return Verdict("SKIP", f"SKIP  {label}: anchor matched {original.count(old)} times")
    # The unmutated selection has to PASS before the mutant means anything:
    # a broken environment — a test DB migrated past
    # this tree's alembic head, a stale fixture — fails every selection
    # before the named assertion runs, and "any non-zero exit is a kill"
    # counted exactly that as 63 kills once. This also subsumes the NONE
    # check: exit 5 on a clean tree means the expression selects nothing.
    base = runner(expr, paths, limit=limit.seconds)
    if base.code == NO_TESTS_SELECTED:
        return Verdict(
            "NONE",
            f"NONE  {label}\n        -> -k {expr!r} selected no test in {', '.join(paths)}",
        )
    if base.stopped:
        # Never a kill, whatever the case expects: the mutant's run would be stopped
        # whether it hangs or not.
        return Verdict(
            "SICK",
            f"SICK  {label}\n        -> unmutated selection did not finish: {base.summary}",
        )
    if base.code != 0:
        return Verdict(
            "SICK", f"SICK  {label}\n        -> unmutated selection did not pass: {base.summary}"
        )
    handle, backup = tempfile.mkstemp(prefix="mutation-backup-")
    os.close(handle)
    shutil.copy(path, backup)
    rerun = None
    # The guard is up before the mutant is written and goes after the restore: a harness
    # that goes in between, however it goes, leaves the file to the guard (#229).
    guard = start_guard(path, backup)
    try:
        path.write_text(original.replace(old, new))
        outcome = runner(expr, paths, limit=limit.seconds)
        # `-x` stopped the run at its first failure. When that is not a test the
        # case names, the named ones may never have run, so they run alone against
        # the same mutant, under the same `-k`: a mismatch costs one more run, and a
        # match costs nothing. A case that owes a kill by each test it names runs
        # them alone after any kill, without `-x`, so each one's failure is seen.
        if each and is_kill(outcome) and outcome.first_failed:
            rerun = runner(expr, expected, limit=limit.seconds, every=True)
        elif (
            expected
            and is_kill(outcome)
            and outcome.first_failed
            and not is_named(outcome.first_failed, expected)
        ):
            rerun = runner(expr, expected, limit=limit.seconds)
    finally:
        try:
            shutil.copy(backup, path)
        finally:
            release(guard)
    return _verdict(label, expr, expected, outcome, rerun, limit, each)


def _verdict(
    label: str,
    expr: str,
    expected: tuple[str, ...],
    outcome: Outcome,
    rerun: Outcome | None,
    limit: Limit,
    each: bool = False,
) -> Verdict:
    code, summary, red = outcome[:3]
    if outcome.stopped:
        if limit.hangs:
            return Verdict(
                "RED",
                f"RED   {label}\n        -> {summary}\n        -> killed by a hang in the"
                f" tests it names: {', '.join(expected)}",
            )
        # A mutant that never ends, in a case that does not say it expects one: the
        # limit, not a test, ended it.
        return Verdict("HANG", f"HANG  {label}\n        -> {summary}, and the case expects no hang")
    if code == 0:
        return Verdict("GREEN", f"GREEN {label}\n        -> {summary}")
    if not is_kill(outcome):
        return Verdict("ERROR", f"ERROR {label}\n        -> exit {code}: {summary}")
    if not red:
        # A failure the short summary names no test for is a harness fault (a
        # pytest whose summary reads differently), not a kill to count unnamed.
        return Verdict(
            "ERROR",
            f"ERROR {label}\n        -> killed, but no FAILED line named a test: {summary}",
        )
    if rerun is None:
        return Verdict("RED", f"RED   {label}\n        -> {summary}\n        -> killed by {red}")
    named = ", ".join(expected)
    killed = _killed_by(red, expected)
    if rerun.stopped:
        return Verdict(
            "HANG",
            f"HANG  {label}\n        -> {summary}\n        -> {killed}"
            f"\n        -> the tests it names, run alone: {rerun.summary}",
        )
    if rerun.code == 0:
        return Verdict(
            "WRONG",
            f"WRONG {label}\n        -> {summary}\n        -> {killed}"
            f"\n        -> the tests it names pass against the mutant: {named}"
            f" ({rerun.summary})",
        )
    if rerun.code == NO_TESTS_SELECTED:
        return Verdict(
            "ERROR",
            f"ERROR {label}\n        -> -k {expr!r} selects none of the tests it names: {named}",
        )
    if each and is_kill(rerun) and rerun.failed:
        return _each_verdict(label, expr, expected, outcome, rerun)
    if is_kill(rerun) and rerun.first_failed and is_named(rerun.first_failed, expected):
        return Verdict(
            "RED",
            f"RED   {label}\n        -> {summary}\n        -> killed by {rerun.first_failed}"
            f"\n        -> first to fail was {red}, which it does not name",
        )
    return Verdict(
        "ERROR",
        f"ERROR {label}\n        -> the tests it names, run alone: exit {rerun.code}:"
        f" {rerun.summary} (first FAILED: {rerun.first_failed})",
    )


def _killed_by(red: str, expected: Sequence[str]) -> str:
    """The line naming the test that stopped the mutant's run, and whether the case
    names it."""
    return f"killed by {red}" + ("" if is_named(red, expected) else ", which it does not name")


def _each_verdict(
    label: str, expr: str, expected: tuple[str, ...], outcome: Outcome, rerun: Outcome
) -> Verdict:
    """The verdict of a case that owes a kill by each test it names, from the run of
    those tests alone against its mutant (#106): RED when each named entry has a
    failure that is it or under it, and BLIND, naming the ones that have none,
    otherwise. A named entry the run ran nothing under was never selected by the case's
    `-k`, and passed nothing: the case reads ERROR, naming each one, as a case naming
    one test does when its `-k` selects none (#115)."""
    unselected = [e for e in expected if not any(is_named(t, (e,)) for t in rerun.ran)]
    if unselected:
        return Verdict(
            "ERROR",
            f"ERROR {label}\n        -> -k {expr!r} selects none of the tests it names:"
            f" {', '.join(unselected)}",
        )
    summary, red = outcome.summary, outcome.first_failed
    blind = [entry for entry in expected if not any(is_named(f, (entry,)) for f in rerun.failed)]
    if blind:
        return Verdict(
            "BLIND",
            f"BLIND {label}\n        -> {summary}\n        -> {_killed_by(red, expected)}"
            f"\n        -> the tests it names, run alone: {rerun.summary}"
            f"\n        -> these pass against the mutant: {', '.join(blind)}",
        )
    if is_named(red, expected):
        killed = f"killed by {red}"
    else:
        killed = f"killed by {rerun.first_failed}\n        -> first to fail was {red}, which it"
        killed += " does not name"
    return Verdict(
        "RED",
        f"RED   {label}\n        -> {summary}\n        -> {killed}"
        f"\n        -> each test it names went red, run alone: {rerun.summary}",
    )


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
        print("than mixed in with your edits. A run ended with its guard, as by a machine")
        print("going down, leaves its mutant there: `git diff` before anything else.")
        return 2

    failures = []
    if not CASES:
        print("no mutation cases yet: each rule's PR adds its own (see the docstring)")
        return 0
    selected = [case for case in CASES if args.filter in case[0]]
    if not selected:
        print(f"no case label contains {args.filter!r}")
        return 2

    for case in selected:
        verdict = judge(case)
        print(verdict.report)
        if verdict.name != "RED":
            failures.append(case[0])
    if not tree_is_clean():
        print("\nWARNING: the tree is dirty after the run — a restore failed. `git diff`.")
        return 2
    if failures:
        print(
            "\nFAILURES (surviving, wrong, blind, hung, sick, none, skipped or error — each one"
            " a finding):"
        )
        print(*(f"  - {label}" for label in failures), sep="\n")
        return 1
    print(f"\nall {len(selected)} mutants were killed")
    return 0


def stoppable(entry: Callable[[], int]) -> int:
    """`entry()`'s status, with each of `STOPPING` raised as `Stopped` while it runs.
    One that stops it has run each `finally` on its way here: the run in progress is
    stopped and its file restored. Then the harness ends by that signal, as it would
    have unhandled, and its parent reads the signal in its status (#229)."""
    try:
        with stopping_on_signals():
            return entry()
    except Stopped as stop:
        name = signal.Signals(stop.signum).name
        print(f"\nstopped by {name}: the run in progress stopped, its file restored", flush=True)
        signal.signal(stop.signum, signal.SIG_DFL)
        os.kill(os.getpid(), stop.signum)
        return 128 + stop.signum


if __name__ == "__main__":
    sys.exit(stoppable(main))
