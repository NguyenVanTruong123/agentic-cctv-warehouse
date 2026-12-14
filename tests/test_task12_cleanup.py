"""
Test Task 12 - don code cu & quan ly luu tru.
  - Khong con gan cung ten file video / ma su kien trong src/, khong con print( trong src/cv_engine/.
  - Mount tinh chi phuc vu dung loai file (khong lo file DB, events.json).
  - Video cua su kien lay theo recording_id (API events, chatbot), su kien mau gan duoc video.
  - events.json chi nap su kien chua co (khong ghi de trang thai / recording_id).
  - Quet offline dung chung detector + tracker (ma su kien khong trung).
  - Log camera ghi ra file.

Chay:  .venv\\Scripts\\python.exe -m pytest tests/test_task12_cleanup.py -v
"""

import logging
import os
import re
import sys
import warnings
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.database.db_manager import DatabaseManager  # noqa: E402


@pytest.fixture
def db(tmp_path):
    return DatabaseManager(db_path=str(tmp_path / "t.db"))


# ------------------------------------------------------------------ khong con gan cung
def test_khong_con_gan_cung_video_va_ma_su_kien_trong_src():
    bad = []
    for p in (PROJECT_ROOT / "src").rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        for i, line in enumerate(text.splitlines(), 1):
            code = line.split("#")[0]
            if re.search(r"[\"'][^\"']*(preview|vat_can|YTSave|vatcan|dock_boc)[^\"']*\.mp4", code):
                bad.append(f"{p.name}:{i}: {line.strip()}")
            if re.search(r"[\"']EVT-2026\d{4}-\d{3}[\"']", code) and "VD:" not in line and p.name != "tools.py":
                bad.append(f"{p.name}:{i}: {line.strip()}")
    assert bad == []


def test_khong_con_print_trong_cv_engine():
    hits = [f"{p.name}:{i}" for p in (PROJECT_ROOT / "src" / "cv_engine").glob("*.py")
            for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1) if "print(" in line]
    assert hits == []


# ------------------------------------------------------------------ mount tinh
@pytest.fixture(scope="module")
def client():
    from src.api.main import app
    return TestClient(app)


def test_mount_khong_lo_file_db_va_file_khac(client):
    assert client.get("/storage/cctv_warehouse.db").status_code == 404
    assert client.get("/storage/events/events.json").status_code == 404
    assert client.get("/data/videos/.gitkeep").status_code == 404
    assert client.get("/storage/evidence/../cctv_warehouse.db").status_code == 404
    if (PROJECT_ROOT / "data/videos/cam02_idle.mp4").exists():
        r = client.get("/data/videos/cam02_idle.mp4", headers={"Range": "bytes=0-99"})
        assert r.status_code == 206                                          # video van tua duoc
    ev = next((PROJECT_ROOT / "storage/evidence").glob("*.jpg"), None)
    if ev:
        assert client.get(f"/storage/evidence/{ev.name}").status_code == 200
    assert client.get("/").status_code == 200 and client.get("/admin.html").status_code == 200


# ------------------------------------------------------------------ video theo recording_id
def _seed(db):
    db.upsert_camera({"camera_id": "CAM-02", "name": "Hanh lang", "location": "", "video_path": "data/videos/cu.mp4",
                      "virtual_start_time": "00:00:00", "fps_sample_rate": 1, "polygon_json": "[]"})
    idle = db.insert_recording({"camera_id": "CAM-02", "file_path": "data/videos/nen.mp4", "kind": "idle"})
    inc = db.insert_recording({"camera_id": "CAM-02", "file_path": "data/videos/su_co.mp4", "kind": "incident"})
    db.insert_event({"event_id": "EVT-20991231-001", "camera_id": "CAM-02", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION",
                     "date": "2099-12-31", "start_second": 25, "end_second": 60, "start_timestamp": "10:00:25",
                     "end_timestamp": "10:01:00", "recording_id": inc})
    return idle, inc


def test_api_cameras_va_events_dung_video_theo_thu_vien(db, monkeypatch, client):
    from src.api import main
    idle, inc = _seed(db)
    monkeypatch.setattr(main, "db_manager", db)
    cams = {c["id"]: c for c in client.get("/api/v1/cameras").json()}
    assert cams["CAM-02"]["videoUrl"] == "/data/videos/nen.mp4"                # video nen dang dung
    ev = next(e for e in client.get("/api/v1/events?camera_id=CAM-02").json() if e["id"] == "EVT-20991231-001")
    assert (ev["videoUrl"], ev["seek_second"]) == ("/data/videos/su_co.mp4", 25.0)
    legacy = next(e for e in client.get("/api/v1/events").json() if e["id"] == "EVT-20261019-001")
    assert legacy["videoUrl"] == ""                                            # chua gan video -> khong doan bua


def test_chatbot_tra_dung_video_cua_su_kien_moi(db, monkeypatch, client):
    from src.api import main
    idle, inc = _seed(db)
    monkeypatch.setattr(main, "db_manager", db)
    monkeypatch.setattr(main, "chat_with_agent",                               # LLM gia
                        lambda user_message, history, active_camera: ("Sự kiện EVT-20991231-001 tại CAM-02.", []))
    r = client.post("/api/v1/chat", json={"message": "cho tôi xem EVT-20991231-001", "thread_id": "t12"}).json()
    assert (r["video_url"], r["seek_second"], r["active_camera"]) == ("/data/videos/su_co.mp4", 25.0, "CAM-02")
    assert r["events"][0]["videoUrl"] == "/data/videos/su_co.mp4"
    r = client.post("/api/v1/chat", json={"message": "camera 2 thế nào", "thread_id": "t12b"}).json()
    assert r["video_url"] == "/data/videos/nen.mp4"                           # khong co su kien -> video nen cua cam


# ------------------------------------------------------------------ events.json / su kien mau
def test_events_json_khong_ghi_de_trang_thai_va_recording(db, tmp_path):
    db.update_event_status("EVT-20261019-001", "RESOLVED")
    assert db.link_event_recording("EVT-20261019-001", "REC-0007") is True
    assert db.link_event_recording("EVT-20261019-001", "REC-9999") is False   # da gan -> khong ghi de
    DatabaseManager(db_path=db.db_path)                                        # khoi dong lai -> nap events.json
    ev = db.get_event_by_id("EVT-20261019-001")
    assert (ev["status"], ev["recording_id"]) == ("RESOLVED", "REC-0007")


def test_seed_gan_video_cho_su_kien_mau():
    """Danh sach su kien mau trong seed_recordings.py khop voi events.json (khong sot / sai ma)."""
    import json
    spec = (PROJECT_ROOT / "scripts" / "seed_recordings.py").read_text(encoding="utf-8")
    mapped = set(re.findall(r"EVT-\d{8}-\d{3}", spec))
    sample = {e["event_id"] for e in json.loads((PROJECT_ROOT / "storage/events/events.json").read_text(encoding="utf-8"))}
    assert sample <= mapped


# ------------------------------------------------------------------ quet offline dung chung tracker
class BrightModel:
    def predict(self, frame, **kw):
        return [((20, 10, 44, 40), 0.9, "chair")] if frame.mean() > 100 else []


def test_quet_offline_dung_chung_tracker_ma_khong_trung(db, tmp_path):
    from datetime import datetime
    from src.cv_engine.detectors import CameraAnalyzer, ObstacleDetector
    from src.cv_engine.offline_scan import scan_recording

    path = tmp_path / "v.avi"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    for s in range(12):                                                        # sang giay 3-6 -> 1 su kien
        for _ in range(10):
            w.write(np.full((48, 64, 3), 200 if 3 <= s <= 6 else 20, np.uint8))
    w.release()
    cfg = {"camera_id": "CAM-T", "fps_sample_rate": 1, "gap_seconds": 2, "frame_size": [64, 48],
           "danger_zones": [{"zone_id": "Z", "polygon": [[0, 0], [63, 0], [63, 47], [0, 47]],
                             "rules": [{"detector": "obstacle", "model": "coco", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION"}]}]}
    db.upsert_camera({"camera_id": "CAM-T", "name": "T", "location": "", "video_path": "", "virtual_start_time": "x",
                      "fps_sample_rate": 1, "polygon_json": "[]"})
    an = CameraAnalyzer(cfg, detectors={"obstacle:coco": ObstacleDetector("coco", model=BrightModel(), min_size=10)})
    rec = {"recording_id": "REC-0042", "file_path": str(path)}
    start = datetime(2099, 1, 2, 9, 0, 0)
    a1 = scan_recording(rec, cfg, db, start_at=start, evidence_dir=str(tmp_path / "ev"), analyzer=an)
    a2 = scan_recording(rec, cfg, db, start_at=start, evidence_dir=str(tmp_path / "ev"), analyzer=an)   # quet lai
    assert [a["event_id"] for a in a1 + a2] == ["EVT-20990102-001", "EVT-20990102-002"]   # khong ghi de
    ev = db.get_event_by_id("EVT-20990102-001")
    assert (ev["recording_id"], ev["start_second"], ev["start_timestamp"], ev["lifecycle_status"]) == \
        ("REC-0042", 3, "09:00:03", "ENDED")
    assert Path(ev["evidence_image"]).exists()


def test_video_scanner_cu_da_deprecated():
    from src.cv_engine import video_scanner
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        video_scanner.VideoScanner()
    assert any(issubclass(x.category, DeprecationWarning) for x in w)


# ------------------------------------------------------------------ log ra file
def test_log_camera_ghi_ra_file(tmp_path, monkeypatch):
    from src.cv_engine import camera_manager as cm
    root = logging.getLogger("cv_engine")
    saved = (list(root.handlers), root.level, root.propagate)
    extra = {n: list(logging.getLogger(n).handlers) for n in ("services.alert_bus", "api.admin", "api.stream")}
    root.handlers = []
    monkeypatch.setattr(cm, "LOG_FILE", tmp_path / "logs" / "camera.log")
    try:
        cm._ensure_console_logging()
        logging.getLogger("cv_engine.test").info("dong log thu nghiem Task 12")
        for h in root.handlers:
            h.flush()
        assert "dong log thu nghiem Task 12" in (tmp_path / "logs" / "camera.log").read_text(encoding="utf-8")
    finally:
        for h in root.handlers:
            h.close()
        root.handlers, root.level, root.propagate = saved
        for n, hs in extra.items():
            logging.getLogger(n).handlers = hs
