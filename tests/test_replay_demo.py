"""
Test Task 6 - che do demo: replay (timeline YOLO tinh san) + scripts/play_incident.py.

Chay:  .venv\\Scripts\\python.exe -m pytest tests/test_replay_demo.py -v
"""

import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.cv_engine import replay  # noqa: E402
from src.cv_engine.detectors import CameraAnalyzer, ObstacleDetector  # noqa: E402
from src.database.db_manager import DatabaseManager  # noqa: E402

V = "EMERGENCY_EXIT_OBSTRUCTION"


class BrightModel:
    calls = 0

    def predict(self, frame, **kw):
        BrightModel.calls += 1
        return [((20, 10, 44, 40), 0.9, "chair")] if frame.mean() > 100 else []


def cam_cfg(**extra):
    cfg = {"camera_id": "CAM-R", "fps_sample_rate": 1, "gap_seconds": 2, "frame_size": [64, 48],
           "danger_zones": [{"zone_id": "Z", "polygon": [[0, 0], [63, 0], [63, 47], [0, 47]],
                             "rules": [{"detector": "obstacle", "model": "coco", "violation_type": V}]}]}
    cfg.update(extra)
    return cfg


def live_analyzer(cfg):
    return CameraAnalyzer(cfg, detectors={"obstacle:coco": ObstacleDetector("coco", model=BrightModel(), min_size=10)})


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "v.avi"
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    for s in range(8):                                                         # sang giay 2-4
        for _ in range(10):
            w.write(np.full((48, 64, 3), 200 if 2 <= s <= 4 else 20, np.uint8))
    w.release()
    return str(path)


def test_build_timeline_va_replay_tra_dung_ket_qua(tmp_path, video):
    cfg = cam_cfg()
    out = replay.build_timeline(cfg, [{"recording_id": "REC-1", "file_path": video}], analyzer=live_analyzer(cfg),
                                directory=tmp_path)
    tl = json.loads(out.read_text(encoding="utf-8"))
    assert sorted(tl["recordings"]["REC-1"]["frames"], key=float) == [str(i) for i in range(8)]
    assert tl["config_hash"] == replay.config_hash(cfg)
    BrightModel.calls = 0
    ra = replay.ReplayAnalyzer(cfg, tl)
    frame = np.zeros((48, 64, 3), np.uint8)                                    # frame thuc te khong quan trong
    hits = [bool(ra.analyze_at(frame, "REC-1", s).violations[f"Z:{V}"]) for s in range(8)]
    assert hits == [False, False, True, True, True, False, False, False]
    assert BrightModel.calls == 0                                              # replay KHONG goi model
    r = ra.analyze_at(frame, "REC-1", 3.4)                                     # giay le -> giay gan nhat
    assert r.violations[f"Z:{V}"][0].class_name == "chair" and r.boxes[0]["inside_zone"]
    assert ra.analyze_at(frame, "REC-KHAC", 3).violations[f"Z:{V}"] == []     # thieu timeline -> rong


def test_timeline_cu_khi_doi_vung_co_canh_bao(tmp_path, video, caplog):
    cfg = cam_cfg()
    replay.build_timeline(cfg, [{"recording_id": "REC-1", "file_path": video}], analyzer=live_analyzer(cfg), directory=tmp_path)
    tl = replay.load_timeline("CAM-R", tmp_path)
    changed = cam_cfg()
    changed["danger_zones"][0]["polygon"] = [[0, 0], [30, 0], [30, 30]]
    with caplog.at_level(logging.WARNING, logger="cv_engine.replay"):
        replay.ReplayAnalyzer(changed, tl)
    assert "CU" in caplog.text


def test_make_analyzer_chon_che_do(tmp_path, video, monkeypatch):
    monkeypatch.setattr(replay, "TIMELINE_DIR", tmp_path)
    monkeypatch.setattr(replay, "CameraAnalyzer", lambda cfg: "LIVE")         # tranh load YOLO that
    assert replay.make_analyzer(cam_cfg()) == "LIVE"                            # mac dinh live
    assert replay.make_analyzer(cam_cfg(detector_mode="replay")) == "LIVE"      # replay chua co timeline -> live
    cfg = cam_cfg(detector_mode="replay")
    replay.build_timeline(cfg, [{"recording_id": "REC-1", "file_path": video}], analyzer=live_analyzer(cfg))
    monkeypatch.undo()
    monkeypatch.setattr(replay, "TIMELINE_DIR", tmp_path)
    assert isinstance(replay.make_analyzer(cfg), replay.ReplayAnalyzer)


def test_camera_manager_che_do_replay_ra_su_kien_giong_live(tmp_path, video):
    """Chay camera ao that (FrameSource + tracker) voi ReplayAnalyzer -> su kien dung giay 2-4, giong het live."""
    from src.cv_engine.camera_manager import CameraManager
    db = DatabaseManager(db_path=str(tmp_path / "t.db"))
    cfg = cam_cfg(detector_mode="replay")
    idle = tmp_path / "idle.avi"
    w = cv2.VideoWriter(str(idle), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    for _ in range(30):
        w.write(np.full((48, 64, 3), 20, np.uint8))
    w.release()
    rid_idle = db.insert_recording({"camera_id": "CAM-R", "file_path": str(idle), "kind": "idle"})
    rid = db.insert_recording({"camera_id": "CAM-R", "file_path": video, "kind": "incident", "duration_seconds": 8})
    tl_path = replay.build_timeline(cfg, db.get_recordings(camera_id="CAM-R"), analyzer=live_analyzer(cfg), directory=tmp_path)
    tl = json.loads(tl_path.read_text(encoding="utf-8"))
    alerts = []
    m = CameraManager(db=db, cameras=[cfg], analyzer_factory=lambda c: replay.ReplayAnalyzer(c, tl),
                      publisher=alerts.append, evidence_dir=str(tmp_path / "ev"), tick=0.1, default_speed=8)
    m.start_all()
    try:
        end = time.monotonic() + 10
        while time.monotonic() < end and not any(a["type"] == "EVENT_ENDED" for a in alerts):
            if any(a["type"] == "SOURCE_CHANGED" for a in alerts) and not m._known and not db.get_schedules():
                m.play_incident("CAM-R", rid)
            time.sleep(0.05)
    finally:
        m.stop_all()
    ended = [a for a in alerts if a["type"] == "EVENT_ENDED"]
    assert ended and ended[0]["recording_id"] == rid and ended[0]["start_second"] == 2
    assert rid_idle


# ------------------------------------------------------------------ play_incident.py
def test_script_play_incident(tmp_path, monkeypatch):
    import uvicorn
    from fastapi import FastAPI
    from src.api import admin
    from src.cv_engine.camera_manager import CameraManager

    db = DatabaseManager(db_path=str(tmp_path / "t.db"))
    cfg_path = tmp_path / "cameras.json"
    cfg_path.write_text(json.dumps({"cameras": [cam_cfg()]}), encoding="utf-8")
    manager = CameraManager(db=db, config_path=str(cfg_path), analyzer_factory=lambda c: None)
    ctx = admin.AdminContext(db=db, manager=manager, video_dir=tmp_path / "videos", process_inline=True)
    monkeypatch.setattr(admin, "_admin_password", lambda: "pw-test")
    rid = db.insert_recording({"camera_id": "CAM-R", "file_path": "x.mp4", "kind": "incident", "duration_seconds": 8})
    app = FastAPI()
    app.include_router(admin.router)
    app.dependency_overrides[admin.get_ctx] = lambda: ctx
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=srv.run, daemon=True)
    th.start()
    while not srv.started:
        time.sleep(0.05)
    try:
        run = lambda *a: subprocess.run([sys.executable, "scripts/play_incident.py", *a, "--url", f"http://127.0.0.1:{port}",
                                         "--password", "pw-test"], capture_output=True, text=True, encoding="utf-8", timeout=60)
        r = run("--list")
        assert r.returncode == 0 and rid in r.stdout
        r = run("CAM-R", rid)
        assert r.returncode == 0 and "Da tao lich SCH-0001" in r.stdout, r.stdout + r.stderr
        r = run("CAM-R", rid, "--at", "2099-01-01T08:00:00")
        assert r.returncode == 0 and db.get_schedule("SCH-0002")["start_at"] == "2099-01-01T08:00:00"
        r = subprocess.run([sys.executable, "scripts/play_incident.py", "CAM-R", rid, "--url", f"http://127.0.0.1:{port}",
                            "--password", "sai"], capture_output=True, text=True, encoding="utf-8", timeout=60)
        assert r.returncode != 0 and "401" in r.stderr
    finally:
        srv.should_exit = True
        th.join(5)
