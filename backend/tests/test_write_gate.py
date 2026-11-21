"""The write gate and the read snapshot — the primitives, with no callers yet (#2).

Rule 18: a read-decide-write operation takes the gate before it reads the state
it decides from; plain reads never take it; an export reads one consistent
snapshot. The template carries both primitives and the instance-level writes
that already use the gate (sign-in, tokens, settings); the operations they exist
for arrive with M1.

Coordination is on Postgres state, never on sleep (`.agents/testing-and-review.md`
→ "Concurrency tests"): a waiter is proved parked by `pg_blocking_pids`, naming
the holder's own backend.
"""

import asyncio
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db import session_scope
from app.services.read_snapshot import begin_read_snapshot
from app.services.write_gate import acquire_write_gate, write_gate_key

pytestmark = pytest.mark.anyio


async def _backend_pid(session) -> int:
    return await session.scalar(text("SELECT pg_backend_pid()"))


async def _parked_behind(holder_pid: int, waiter_pid: int) -> bool:
    async with session_scope() as probe:
        return bool(
            await probe.scalar(
                text("SELECT :holder = ANY(pg_blocking_pids(:waiter))"),
                {"holder": holder_pid, "waiter": waiter_pid},
            )
        )


async def _assert_second_writer_waits(first_tenant, second_tenant) -> None:
    """Hold the gate as a writer for `first_tenant`; a writer for
    `second_tenant` must park behind it until the holder's transaction ends."""
    loop = asyncio.get_running_loop()
    waiter_pid: asyncio.Future[int] = loop.create_future()
    order: list[str] = []
    async with session_scope() as holder:
        await acquire_write_gate(holder, tenant_id=first_tenant)
        holder_pid = await _backend_pid(holder)

        async def waiter() -> None:
            async with session_scope() as session:
                waiter_pid.set_result(await _backend_pid(session))
                await acquire_write_gate(session, tenant_id=second_tenant)
                order.append("waiter acquired")

        task = asyncio.create_task(waiter())
        await asyncio.wait_for(asyncio.shield(waiter_pid), timeout=5)
        for _ in range(400):
            if task.done() or await _parked_behind(holder_pid, waiter_pid.result()):
                break
            await asyncio.sleep(0.01)
        assert not task.done(), "the second writer acquired the gate while it was held"
        assert await _parked_behind(holder_pid, waiter_pid.result())
        order.append("holder releasing")
    # session_scope commits on exit; Postgres drops the advisory lock there.
    await asyncio.wait_for(task, timeout=5)
    assert order == ["holder releasing", "waiter acquired"]


async def test_the_gate_blocks_a_second_writer_until_the_first_commits():
    await _assert_second_writer_waits(None, None)


async def test_one_gate_for_the_instance_whatever_tenant_a_caller_names():
    """The answer to #2's question, pinned: callers name the tenant their write
    decides from, and today every tenant — and every instance-level write —
    takes the one instance-wide gate. A per-tenant gate later changes
    `write_gate_key` and this test, not the callers."""
    first, second = uuid.uuid4(), uuid.uuid4()
    assert write_gate_key(first) == write_gate_key(second) == write_gate_key(None)
    await _assert_second_writer_waits(first, second)
    await _assert_second_writer_waits(first, None)


async def test_the_gate_is_reentrant_within_one_transaction():
    async with session_scope() as session:
        await acquire_write_gate(session)
        await asyncio.wait_for(acquire_write_gate(session, tenant_id=uuid.uuid4()), timeout=5)


async def test_reads_do_not_wait_behind_the_gate(client):
    """The gate must not turn a read into a queue: every read stays concurrent
    with a writer holding it. The gate is held explicitly for the duration of
    the read, because a real service call would have committed — and released —
    long before the read was measured."""
    async with session_scope() as holder:
        await acquire_write_gate(holder)
        meta = await asyncio.wait_for(client.get("/meta"), timeout=5)
        settings = await asyncio.wait_for(client.get("/settings"), timeout=5)
    assert meta.status_code == settings.status_code == 200


async def test_the_read_snapshot_refuses_a_write():
    """`READ ONLY` is the half that keeps the snapshot honest as code changes: a
    write inside it fails loudly instead of writing from under a snapshot."""
    async with session_scope() as session:
        await begin_read_snapshot(session)
        with pytest.raises(DBAPIError, match="read-only transaction"):
            await session.execute(text("UPDATE instance_settings SET date_style = 'short'"))
        await session.rollback()


async def test_the_read_snapshot_is_fixed_at_its_first_statement():
    """A write that commits after the snapshot's first read is not in it:
    every statement of the transaction reads the one snapshot."""
    async with session_scope() as reader:
        await begin_read_snapshot(reader)
        before = await reader.scalar(text("SELECT date_style FROM instance_settings"))
        async with session_scope() as writer:
            await writer.execute(text("UPDATE instance_settings SET date_style = 'full'"))
        after = await reader.scalar(text("SELECT date_style FROM instance_settings"))
        assert before == after == "locale"
    async with session_scope() as fresh:
        assert await fresh.scalar(text("SELECT date_style FROM instance_settings")) == "full"
