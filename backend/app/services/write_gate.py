"""The write gate (rule 18).

Serialbox has several concurrent writers by design — the browser, REST clients,
MCP agents, and later the CSV importer and changeset confirm — and the operations
it exists for decide from the current state of several rows: install, remove,
move, move contents, replace, harvest, split, attach, confirming a changeset,
allocating or reserving a tag. Individual row locks (`with_for_update`) serialize
writers that touch *the same row*. What they cannot express is a decision
invalidated by a concurrent write to a row the decision never named: two writers
that each saw one open installation and each opened another.

Enumerating those dependencies one path at a time does not converge — each fix
covers the path in front of it and leaves the next one open. This gate is the
invariant instead:

    every read-decide-write operation takes the gate before it reads the state
    it will decide from.

A writer holding it runs to completion — read, decide, write, commit — with no
other writer interleaving. A second writer waits, then works from what the first
one committed.

**Reads never take it.** Every list and detail path and every MCP read tool run
unlocked and stay concurrent with anything.

**One gate for the instance, reached through a function that takes a tenant.**
`acquire_write_gate(session, tenant_id=...)` is the only way in. Today every call
— whatever tenant it names, or none for an instance-level write such as a
sign-in, a token or an instance setting — takes the same instance-wide key. With
one tenant that costs nothing anybody will notice: the realistic concurrency is
one person's browser racing their own agent. Making the gate per tenant later is
a change inside this function (the two-key `pg_advisory_xact_lock(int, int)` form,
keyed by tenant), not a change at its callers, which is why callers that decide
from a tenant's state pass that tenant now. Whether instance-level writes should
then also take every tenant's gate, or a gate of their own, is a question for the
day tenancy is built (brief → *Tenancy readiness*), not one to answer by guessing.

Transaction-scoped (`pg_advisory_xact_lock`), so Postgres releases it at COMMIT
or ROLLBACK — including a rollback from an unhandled error. There is no release
call to forget, and no way for a crashed request to strand the gate.
"""

import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

#: Arbitrary but stable. Any int64 works as long as nothing else in this
#: database claims the same one; this spells "srlbox" in hex so it is
#: recognisable in `pg_locks` when someone is working out what is waiting.
_INSTANCE_WRITE_LOCK = 0x73726C626F78


def write_gate_key(tenant_id: uuid.UUID | None = None) -> int:
    """The advisory-lock key a write for `tenant_id` takes. One instance-wide key
    for every tenant today (see the module docstring); this is the one place a
    per-tenant gate would change."""
    del tenant_id  # deliberately unused: one gate for the instance, for now
    return _INSTANCE_WRITE_LOCK


async def acquire_write_gate(session: AsyncSession, *, tenant_id: uuid.UUID | None = None) -> None:
    """Serialize this transaction against every other writer.

    `tenant_id` names the tenant whose state the write decides from, or None for
    an instance-level write (principals, sessions, tokens, instance settings).

    Call it **before reading the state the write depends on**, not just before
    the write itself — a decision made from an unlocked read is already stale by
    the time the gate is taken, which is the whole failure this exists to stop.

    Blocks until the gate is free. It is released automatically when the
    transaction ends, so callers never release it and an error path cannot leak
    it. Re-entrant within one transaction: Postgres counts advisory locks per
    session, so a gated service calling another gated service is fine.
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:key)"), {"key": write_gate_key(tenant_id)}
    )
