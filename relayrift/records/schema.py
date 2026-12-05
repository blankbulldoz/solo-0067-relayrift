from pathlib import Path
import sqlite3
from contextlib import closing, contextmanager

SCHEMA = """
CREATE TABLE IF NOT EXISTS folios (id TEXT PRIMARY KEY, title TEXT NOT NULL, head INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS revisions (
    folio TEXT NOT NULL REFERENCES folios(id), number INTEGER NOT NULL, snapshot TEXT NOT NULL,
    PRIMARY KEY (folio, number)
);
CREATE TABLE IF NOT EXISTS handoffs (
    id TEXT PRIMARY KEY, folio TEXT NOT NULL, revision INTEGER NOT NULL, packet TEXT NOT NULL,
    FOREIGN KEY (folio, revision) REFERENCES revisions(folio, number)
);
CREATE TABLE IF NOT EXISTS cross_reviews (
    id TEXT PRIMARY KEY, document TEXT NOT NULL, cursors TEXT NOT NULL DEFAULT '{}'
);
"""


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    @contextmanager
    def writer(self):
        with self.connection() as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db
