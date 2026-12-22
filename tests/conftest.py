import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend import clock, guardian  # noqa: E402
from backend.app import create_app  # noqa: E402
from backend.config import Config  # noqa: E402


class FakeDrugs:
    def search(self, q, limit=5, min_score=0.5):
        return [{"name": "가나다정500밀리그램", "company": "시험제약", "effect": "", "score": 1.0}][:limit] if "가나다" in q else []


class FakeOcr:
    drugs = FakeDrugs()

    def read(self, data):
        from backend.ocr_service import decode
        decode(data)
        return {"medications": [], "common": {}, "warnings": [], "found": False}


@pytest.fixture
def at(monkeypatch):
    """시험용 현재 시각을 바꾼다."""
    def set_time(s: str):
        t = datetime.fromisoformat(s).replace(tzinfo=clock.KST)
        monkeypatch.setattr(clock, "now", lambda: t)
        return t
    set_time("2026-03-10T10:00:00")
    return set_time


@pytest.fixture
def cfg(tmp_path):
    return Config(db_path=tmp_path / "t.sqlite3", guardian_worker=False, sms_mode="mock", solapi_key="", solapi_secret="", sms_sender="")


@pytest.fixture
def app(cfg, at):
    return create_app(cfg, FakeOcr())


@pytest.fixture
def anon(app):
    return app.test_client()


def signup(app, phone="010-0000-1111", **k):
    c = app.test_client()
    r = c.post("/api/auth/signup", json={"name": "김가상", "phone": phone, "pin": "482915", "agree": True, **k})
    assert r.status_code == 201, r.json
    return c


@pytest.fixture
def user(app):
    return signup(app)


MED = {"name": "가나다정500밀리그램", "amount": 1, "unit": "정", "times": 3, "days": 3, "slots": ["morning", "lunch", "evening"], "start_date": "2026-03-10",
       "start_slot": "morning", "confirmed": True}


def med(**k):
    return {**MED, **k}


__all__ = ["guardian", "med", "signup"]
