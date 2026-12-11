import fcntl
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from threading import Lock

from sqlalchemy import create_engine, event
from sqlalchemy.pool import StaticPool

from .migrations import MIGRATIONS


class Database:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.guard = open(directory / "worker.lock", "a")
        try:
            fcntl.flock(self.guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            self.guard.close()
            raise RuntimeError("数据卷已由另一个实例使用") from None
        self.path = directory / "console.sqlite3"
        self.engine = create_engine(
            "sqlite://",
            creator=lambda: sqlite3.connect(self.path, check_same_thread=False),
            poolclass=StaticPool,
        )

        @event.listens_for(self.engine, "connect")
        def setup(db, record):
            db.row_factory = sqlite3.Row
            for pragma in (
                "journal_mode=WAL",
                "synchronous=NORMAL",
                "temp_store=MEMORY",
                "cache_size=-8192",
                "busy_timeout=5000",
                "wal_autocheckpoint=512",
                "foreign_keys=ON",
            ):
                db.execute("PRAGMA " + pragma)

        self.conn = self.engine.raw_connection()
        self.lock = Lock()
        self.writes = 0
        version = self.conn.execute("PRAGMA user_version").fetchone()[0]
        if version > len(MIGRATIONS):
            raise RuntimeError("数据库版本高于当前软件")
        for number, script in enumerate(MIGRATIONS[version:], version + 1):
            self.conn.executescript(
                f"BEGIN IMMEDIATE;\n{script}\nPRAGMA user_version={number};\nCOMMIT;"
            )

    @contextmanager
    def transaction(self):
        with self.lock:
            try:
                yield self.conn
                self.conn.commit()
                self.writes += 1
            except BaseException:
                self.conn.rollback()
                raise

    def rows(self, sql, args=()):
        return [dict(row) for row in self.conn.execute(sql, args)]

    def close(self):
        self.conn.close()
        self.engine.dispose()
        self.guard.close()


def pack(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
