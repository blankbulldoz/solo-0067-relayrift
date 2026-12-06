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
CREATE TABLE IF NOT EXISTS boundary (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    era TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('sealed', 'active')),
    folio TEXT NOT NULL,
    sealed_revision INTEGER NOT NULL,
    digest TEXT NOT NULL,
    title TEXT NOT NULL,
    memo TEXT NOT NULL,
    pairs TEXT NOT NULL,
    sealed_at TEXT NOT NULL,
    frontier INTEGER NOT NULL,
    adopted_at TEXT,
    transfer TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS handover_log (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    era TEXT,
    action TEXT NOT NULL,
    detail TEXT NOT NULL,
    special TEXT
);
"""


class Database:
    def __init__(self, path, faults=None):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.faults = faults
        self.hold = sqlite3.connect(self.path, check_same_thread=False)
        self.hold.execute("PRAGMA journal_mode=WAL").fetchone()
        self.hold.executescript(SCHEMA)
        self.hold.execute("SELECT 1").fetchone()

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    @contextmanager
    def writer(self):
        with self.connection() as db:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.rollback()
                raise
            else:
                db.commit()
