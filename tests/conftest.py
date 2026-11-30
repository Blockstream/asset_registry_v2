from contextlib import contextmanager

import pytest
from sqlalchemy import event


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
