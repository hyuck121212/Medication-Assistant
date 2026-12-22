"""SQLite 저장소. 요청마다 연결을 열고, 끝나면 닫는다."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL UNIQUE, pin_hash TEXT NOT NULL, created_at TEXT NOT NULL,
  failed INTEGER NOT NULL DEFAULT 0, locked_until TEXT,
  morning TEXT NOT NULL DEFAULT '08:00', lunch TEXT NOT NULL DEFAULT '12:30', evening TEXT NOT NULL DEFAULT '18:30', bedtime TEXT NOT NULL DEFAULT '22:00',
  reminder INTEGER NOT NULL DEFAULT 0,
  guardian_phone TEXT, guardian_on INTEGER NOT NULL DEFAULT 0, guardian_consent_at TEXT, guardian_delay INTEGER NOT NULL DEFAULT 60,
  guardian_real INTEGER NOT NULL DEFAULT 0, guardian_real_consent_at TEXT);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, expires TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS medications(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, name TEXT NOT NULL, amount REAL, unit TEXT,
  times INTEGER NOT NULL, days INTEGER NOT NULL, slots TEXT NOT NULL, start_date TEXT NOT NULL, start_slot TEXT NOT NULL, meal TEXT, memo TEXT,
  item_code TEXT, source TEXT NOT NULL, confirmed_at TEXT NOT NULL, stopped_at TEXT);
CREATE TABLE IF NOT EXISTS doses(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, med_id INTEGER NOT NULL REFERENCES medications(id) ON DELETE CASCADE,
  date TEXT NOT NULL, slot TEXT NOT NULL, name TEXT NOT NULL, amount REAL, unit TEXT, taken_at TEXT, UNIQUE(med_id, date, slot));
CREATE INDEX IF NOT EXISTS doses_user_date ON doses(user_id, date);
CREATE TABLE IF NOT EXISTS guardian_messages(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, date TEXT NOT NULL, slot TEXT NOT NULL,
  to_masked TEXT NOT NULL, body TEXT NOT NULL, mode TEXT NOT NULL, status TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(user_id, date, slot));
"""


def init(path: Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)


@contextmanager
def connect(path: Path):
    """블록이 정상으로 끝나면 저장하고, 예외가 나면 되돌린다."""
    c = sqlite3.connect(path, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        yield c
        c.commit()
    except BaseException:
        c.rollback()
        raise
    finally:
        c.close()
