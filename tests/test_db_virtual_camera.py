"""
Test Task 0 - bang du lieu camera ao (recordings, schedules, playback_log) trong db_manager.
Moi test dung 1 file DB tam rieng, KHONG dung toi storage/cctv_warehouse.db.

Chay:  .venv\\Scripts\\python.exe -m pytest tests/test_db_virtual_camera.py -v
"""

import os
import sqlite3
import sys
import threading
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)  # init_db doc config/*.json theo duong dan tuong doi
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.database.db_manager import DatabaseManager  # noqa: E402


@pytest.fixture
def db(tmp_path):
    return DatabaseManager(db_path=str(tmp_path / "test.db"))


def _rec(db, cam="CAM-02", kind="incident", path="data/videos/a.mp4", **kw):
    return db.insert_recording({"camera_id": cam, "file_path": path, "kind": kind,
                                "duration_seconds": 60, **kw})


def test_init_tao_bang_moi_va_wal(db):
    with sqlite3.connect(db.db_path) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        assert {"recordings", "schedules", "playback_log", "events"} <= tables
        cols = {r[1] for r in conn.execute("PRAGMA table_info(events)")}
        assert {"recording_id", "lifecycle_status"} <= cols
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"


def test_init_chay_lai_khong_loi(db):
    db.init_db()  # lan 2: ALTER TABLE da co cot -> bo qua, khong loi
    DatabaseManager(db_path=db.db_path)


def test_insert_recording_sinh_ma_tang_dan(db):
    assert _rec(db) == "REC-0001"
    assert _rec(db, path="data/videos/b.mp4") == "REC-0002"
    r = db.get_recording("REC-0002")
    assert r["file_path"] == "data/videos/b.mp4" and r["status"] == "ready"


def test_insert_recording_sai_kind(db):
    with pytest.raises(ValueError):
        _rec(db, kind="abc")


def test_get_recordings_loc_theo_camera_va_kind(db):
    _rec(db, cam="CAM-01", kind="idle")
    _rec(db, cam="CAM-02", kind="idle")
    _rec(db, cam="CAM-02", kind="incident")
    assert len(db.get_recordings(camera_id="CAM-02")) == 2
    assert [r["camera_id"] for r in db.get_recordings(kind="idle")] == ["CAM-01", "CAM-02"]


def test_get_idle_recording_chi_lay_video_ready_moi_nhat(db):
    assert db.get_idle_recording("CAM-02") is None
    old = _rec(db, kind="idle", path="data/videos/idle_old.mp4")
    new = _rec(db, kind="idle", path="data/videos/idle_new.mp4")
    _rec(db, kind="idle", path="data/videos/idle_dang_xu_ly.mp4", status="processing")
    _rec(db, kind="incident")
    assert db.get_idle_recording("CAM-02")["recording_id"] == new
    db.update_recording(new, status="error")
    assert db.get_idle_recording("CAM-02")["recording_id"] == old


def test_due_schedules_thu_tu_va_chi_video_ready(db):
    a = _rec(db)
    b = _rec(db, path="data/videos/b.mp4")
    c = _rec(db, path="data/videos/c.mp4", status="processing")
    s_late = db.insert_schedule("CAM-02", a, "2026-11-21T10:05:00")
    s_early = db.insert_schedule("CAM-02", b, "2026-11-21T10:00:00")
    s_same = db.insert_schedule("CAM-02", a, "2026-11-21T10:00:00")   # cung gio, tao sau
    db.insert_schedule("CAM-02", c, "2026-11-21T09:00:00")             # video chua ready
    db.insert_schedule("CAM-02", a, "2026-11-21T11:00:00")             # chua toi gio
    due = db.get_due_schedules("2026-11-21T10:30:00")
    assert [d["schedule_id"] for d in due] == [s_early, s_same, s_late]
    assert due[0]["file_path"] == "data/videos/b.mp4"
    assert db.get_due_schedules("2026-11-21T10:30:00", camera_id="CAM-01") == []


def test_update_schedule_status(db):
    sid = db.insert_schedule("CAM-02", _rec(db), "2026-11-21T10:00:00")
    db.update_schedule_status(sid, "PLAYING", started_at="2026-11-21T10:00:01")
    assert db.get_due_schedules("2026-11-21T12:00:00") == []          # khong con PENDING
    db.update_schedule_status(sid, "interrupted", ended_at="2026-11-21T10:01:00")
    s = db.get_schedule(sid)
    assert (s["status"], s["started_at"], s["ended_at"]) == ("INTERRUPTED", "2026-11-21T10:00:01", "2026-11-21T10:01:00")
    with pytest.raises(ValueError):
        db.update_schedule_status(sid, "LAM_BUA")


def test_insert_schedule_mac_dinh_bay_gio(db):
    sid = db.insert_schedule("CAM-02", _rec(db))
    assert db.get_due_schedules()[0]["schedule_id"] == sid


def test_playback_log_va_find_playback_at(db):
    idle = _rec(db, kind="idle", path="data/videos/idle.mp4")
    inc = _rec(db)
    p1 = db.start_playback("CAM-02", idle, started_at="2026-11-21T10:00:00")
    db.end_playback(p1, ended_at="2026-11-21T10:05:00")
    p2 = db.start_playback("CAM-02", inc, schedule_id="SCH-0001", started_at="2026-11-21T10:05:00")
    hit = db.find_playback_at("CAM-02", "2026-11-21T10:02:00")
    assert hit["recording_id"] == idle and hit["kind"] == "idle"
    hit = db.find_playback_at("CAM-02", "2026-11-21T10:30:00")          # dang phat, chua ket thuc
    assert hit["id"] == p2 and hit["schedule_id"] == "SCH-0001"
    assert db.find_playback_at("CAM-02", "2026-11-21T09:00:00") is None
    assert len(db.get_playbacks("CAM-02", "2026-11-21")) == 2
    assert db.close_open_playbacks("2026-11-21T11:00:00") == 1
    assert db.find_playback_at("CAM-02", "2026-11-21T12:00:00") is None
    assert db.end_playback(p1) is False                                 # da dong roi thi khong ghi de


def test_insert_event_luu_recording_id(db):
    ev = {"event_id": "EVT-20261121-001", "camera_id": "CAM-02", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION",
          "start_second": 5, "end_second": 9, "start_timestamp": "10:00:05", "end_timestamp": "10:00:09",
          "recording_id": "REC-0005", "lifecycle_status": "ONGOING"}
    db.insert_event(ev)
    assert db.get_event_by_id("EVT-20261121-001")["recording_id"] == "REC-0005"
    db.insert_event({k: v for k, v in ev.items() if k != "recording_id"})   # code cu khong truyen -> NULL
    assert db.get_event_by_id("EVT-20261121-001")["recording_id"] is None


def test_nhieu_thread_khong_sinh_trung_ma(db):
    ids, errors = [], []

    def worker(i):
        try:
            ids.append(_rec(db, path=f"data/videos/t{i}.mp4"))
        except Exception as e:  # pragma: no cover
            errors.append(e)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors and len(set(ids)) == 20
