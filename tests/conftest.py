from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from time import monotonic, sleep

import pytest
from sqlalchemy import event, text
from sqlalchemy.orm import Session


@pytest.fixture
def without_write_locks(session_factory):
    engine = session_factory.kw["bind"]

    @contextmanager
    def check():
        def reject_lock(conn, cursor, statement, parameters, context, executemany):
            sql = statement.upper()
            assert all(lock not in sql for lock in ("FOR UPDATE", "FOR NO KEY UPDATE", "LOCK TABLE"))

        event.listen(engine, "before_cursor_execute", reject_lock)
        try:
            yield
        finally:
            event.remove(engine, "before_cursor_execute", reject_lock)

    return check


@pytest.fixture
def overlapping_writes(session_factory):
    """Commit the first service write only once PostgreSQL blocks the second."""

    def run(first, second):
        waiter_pid = Future()

        def wait_for_first():
            with session_factory() as session:
                waiter_pid.set_result(session.scalar(text("select pg_backend_pid()")))
                session.execute(text("set local lock_timeout = '8s'"))
                return second(session)

        engine = session_factory.kw["bind"]
        with ThreadPoolExecutor(max_workers=1) as pool, engine.begin() as connection:
            with Session(
                bind=connection, join_transaction_mode="create_savepoint"
            ) as writer:
                first(writer)
            writing_pid = connection.scalar(text("select pg_backend_pid()"))
            result = pool.submit(wait_for_first)
            waiting_pid = waiter_pid.result(timeout=5)
            deadline = monotonic() + 5
            while not connection.scalar(
                text("select :writer = any(pg_blocking_pids(:waiter))"),
                {"writer": writing_pid, "waiter": waiting_pid},
            ):
                if result.done():
                    pytest.fail(f"second write finished before first committed: {result.exception()}")
                assert monotonic() < deadline, "second write never waited for first"
                sleep(0.01)
            connection.commit()
            return result.result(timeout=5)

    return run
