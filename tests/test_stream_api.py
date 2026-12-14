"""
Test Task 7 - src/api/stream.py.
  - REST: TestClient + manager gia + DB tam (khong can YOLO, khong bat camera).
  - SSE : chay uvicorn THAT trong thread (luong SSE khong bao gio ket thuc) + AlertBus rieng.

Chay:  .venv\\Scripts\\python.exe -m pytest tests/test_stream_api.py -v
"""

import http.client
import json
import os
import socket
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.api import stream  # noqa: E402
from src.database.db_manager import DatabaseManager  # noqa: E402
from src.services.alert_bus import AlertBus  # noqa: E402

TODAY = datetime.now().strftime("%Y-%m-%d")


class FakeManager:
    started = True

    def __init__(self):
        self.queue = []

    def status(self):
        return [
            {"camera_id": "CAM-02", "state": "RUNNING", "mode": "incident", "recording_id": "REC-0005",
             "file_path": "data/videos/vat_can_chan_duong_di_thoat_hiem_1.mp4", "url": None, "position": 12.345,
             "video_second": 12, "ongoing_event_id": None, "queue": []},
            {"camera_id": "CAM-03", "state": "NO_SIGNAL", "mode": None, "recording_id": None, "file_path": None,
             "url": None, "position": 0, "video_second": 0, "ongoing_event_id": None, "queue": []},
        ]

    def get_queue(self, camera_id):
        return self.queue


@pytest.fixture
def db(tmp_path):
    return DatabaseManager(db_path=str(tmp_path / "t.db"))


def make_app(db, manager=None, bus=None):
    app = FastAPI()
    app.include_router(stream.router)
    app.dependency_overrides[stream.get_db] = lambda: db
    app.dependency_overrides[stream.get_manager] = lambda: manager or FakeManager()
    if bus is not None:
        app.dependency_overrides[stream.get_bus] = lambda: bus
    return app


# ---------------------------------------------------------------- status
def test_status_co_url_video_offset_server_time(db):
    body = TestClient(make_app(db)).get("/api/v1/cameras/status").json()
    assert body["enabled"] is True and datetime.fromisoformat(body["server_time"])
    c2, c3 = body["cameras"]
    assert c2["url"] == "/data/videos/vat_can_chan_duong_di_thoat_hiem_1.mp4"
    assert c2["video_offset"] == 12.35 and c2["loop"] is False
    assert c3["state"] == "NO_SIGNAL" and c3["url"] is None and c3["video_offset"] == 0


# ---------------------------------------------------------------- timeline
def _seed(db):
    idle = db.insert_recording({"camera_id": "CAM-02", "file_path": "data/videos/cam02_idle.mp4", "kind": "idle",
                                "duration_seconds": 20})
    inc = db.insert_recording({"camera_id": "CAM-02", "file_path": "data/videos/inc.mp4", "kind": "incident",
                               "duration_seconds": 62})
    t = datetime.now().replace(microsecond=0) - timedelta(minutes=10)
    p1 = db.start_playback("CAM-02", idle, None, t)
    db.end_playback(p1, t + timedelta(minutes=2))
    p2 = db.start_playback("CAM-02", inc, "SCH-0001", t + timedelta(minutes=2))
    db.end_playback(p2, t + timedelta(minutes=3))
    db.start_playback("CAM-02", idle, None, t + timedelta(minutes=3))
    db.insert_event({"event_id": f"EVT-{TODAY.replace('-', '')}-001", "camera_id": "CAM-02",
                     "violation_type": "EMERGENCY_EXIT_OBSTRUCTION", "date": TODAY, "start_second": 25,
                     "end_second": 62, "start_timestamp": (t + timedelta(minutes=2, seconds=25)).strftime("%H:%M:%S"),
                     "end_timestamp": (t + timedelta(minutes=3)).strftime("%H:%M:%S"), "recording_id": inc})
    return idle, inc, t


def test_timeline_doan_video_su_kien_va_lich_sap_toi(db):
    idle, inc, t = _seed(db)
    m = FakeManager()
    m.queue = [{"schedule_id": "SCH-0009", "recording_id": inc, "state": "SCHEDULED", "start_at": "x",
                "expected_start": f"{TODAY}T23:59:00", "expected_end": f"{TODAY}T23:59:59"},
               {"schedule_id": "SCH-0010", "recording_id": inc, "state": "SCHEDULED", "start_at": "x",
                "expected_start": "2099-01-01T00:00:00", "expected_end": "2099-01-01T00:01:00"}]
    body = TestClient(make_app(db, m)).get(f"/api/v1/cameras/CAM-02/timeline?date={TODAY}").json()
    assert [(s["kind"], s["schedule_id"]) for s in body["segments"]] == [("idle", None), ("incident", "SCH-0001"), ("idle", None)]
    assert body["segments"][-1]["ended_at"] is None and body["segments"][1]["url"] == "/data/videos/inc.mp4"
    assert [e["recording_id"] for e in body["events"]] == [inc]
    assert body["events"][0]["start_at"].startswith(TODAY + "T")
    assert [u["schedule_id"] for u in body["upcoming"]] == ["SCH-0009"]       # chi lich trong ngay


def test_timeline_mac_dinh_hom_nay_va_sai_ngay(db):
    c = TestClient(make_app(db))
    assert c.get("/api/v1/cameras/CAM-02/timeline").json()["date"] == TODAY
    assert c.get("/api/v1/cameras/CAM-02/timeline?date=21-11-2026").status_code == 400


# ---------------------------------------------------------------- playback
def test_playback_theo_recording_id(db):
    idle, inc, t = _seed(db)
    body = TestClient(make_app(db)).get(f"/api/v1/events/EVT-{TODAY.replace('-', '')}-001/playback").json()
    assert body == {"event_id": f"EVT-{TODAY.replace('-', '')}-001", "camera_id": "CAM-02", "recording_id": inc,
                    "url": "/data/videos/inc.mp4", "seek_second": 25.0, "source": "recording_id"}


def test_playback_du_phong_tim_trong_playback_log(db):
    idle, inc, t = _seed(db)
    db.insert_event({"event_id": "EVT-X", "camera_id": "CAM-02", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION",
                     "date": TODAY, "start_second": 0, "end_second": 1,
                     "start_timestamp": (t + timedelta(minutes=2, seconds=40)).strftime("%H:%M:%S"),
                     "end_timestamp": "x"})                                   # khong co recording_id
    body = TestClient(make_app(db)).get("/api/v1/events/EVT-X/playback").json()
    assert (body["recording_id"], body["seek_second"], body["source"]) == (inc, 40.0, "playback_log")


def test_playback_khong_co_video_hoac_khong_co_su_kien(db):
    c = TestClient(make_app(db))
    assert c.get("/api/v1/events/EVT-KHONG-CO/playback").status_code == 404
    r = c.get("/api/v1/events/EVT-20261019-001/playback")                    # su kien mau cu, chua gan video
    assert r.status_code == 404 and "recording_id" in r.json()["detail"]


def test_video_tua_duoc_bang_http_range(tmp_path):
    (tmp_path / "videos").mkdir()
    (tmp_path / "videos" / "a.mp4").write_bytes(bytes(range(256)) * 100)
    app = FastAPI()
    app.mount("/data", StaticFiles(directory=str(tmp_path)), name="data")
    r = TestClient(app).get("/data/videos/a.mp4", headers={"Range": "bytes=1000-1099"})
    assert r.status_code == 206 and r.headers["content-range"] == "bytes 1000-1099/25600"
    assert r.content == (bytes(range(256)) * 100)[1000:1100]


# ---------------------------------------------------------------- SSE (uvicorn that)
@pytest.fixture
def sse_server(db, monkeypatch):
    import uvicorn
    monkeypatch.setattr(stream, "PING_SECONDS", 0.3)
    bus = AlertBus()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(make_app(db, bus=bus), host="127.0.0.1", port=port, log_level="warning"))
    th = threading.Thread(target=server.run, daemon=True)
    th.start()
    while not server.started:
        time.sleep(0.05)
    yield port, bus
    server.should_exit = True
    th.join(5)
    bus.shutdown()


def read_sse(port, path, stop_after, timeout=5.0):
    """Doc luong SSE, tra list (event, data|None) - dung khi du `stop_after` tin (khong tinh ping)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    conn.request("GET", path)
    resp = conn.getresponse()
    assert resp.status == 200 and resp.getheader("content-type").startswith("text/event-stream")
    out, cur, pings = [], {}, 0
    end = time.monotonic() + timeout
    while time.monotonic() < end and len(out) < stop_after:
        line = resp.fp.readline().decode("utf-8").rstrip("\n")
        if line.startswith(": ping"):
            pings += 1
        elif line.startswith("event: "):
            cur["event"] = line[7:]
        elif line.startswith("data: "):
            cur["data"] = json.loads(line[6:])
        elif line == "" and cur:
            out.append(cur)
            cur = {}
    conn.close()
    return out, pings


def test_sse_nhan_tin_dung_dinh_dang_va_ping(sse_server):
    port, bus = sse_server

    def publish():
        time.sleep(0.8)                                                      # de co vai ping truoc
        bus.publish_alert({"type": "EVENT_STARTED", "camera_id": "CAM-02", "event_id": "EVT-1", "note": "Vật cản"})
        bus.publish_alert({"type": "DETECTIONS", "camera_id": "CAM-01", "boxes": []})
    threading.Thread(target=publish).start()
    msgs, pings = read_sse(port, "/api/v1/alerts/stream", stop_after=2)
    assert [m["event"] for m in msgs] == ["EVENT_STARTED", "DETECTIONS"]
    assert msgs[0]["data"]["note"] == "Vật cản" and msgs[0]["data"]["timestamp"]   # tieng Viet + timestamp
    assert pings >= 1


def test_sse_loc_camera_va_nhieu_tab_cung_nhan(sse_server):
    port, bus = sse_server
    results = {}

    def tab(name, path):
        results[name] = read_sse(port, path, stop_after=2)[0]

    tabs = [threading.Thread(target=tab, args=("all", "/api/v1/alerts/stream")),
            threading.Thread(target=tab, args=("cam2", "/api/v1/alerts/stream?camera_id=CAM-02"))]
    for t in tabs:
        t.start()
    assert wait(lambda: bus.subscriber_count == 2)
    for cam in ["CAM-01", "CAM-02", "CAM-02"]:
        bus.publish_alert({"type": "SOURCE_CHANGED", "camera_id": cam})
    for t in tabs:
        t.join(6)
    assert [m["data"]["camera_id"] for m in results["all"]] == ["CAM-01", "CAM-02"]
    assert [m["data"]["camera_id"] for m in results["cam2"]] == ["CAM-02", "CAM-02"]


def test_sse_dong_tab_thi_huy_dang_ky(sse_server):
    port, bus = sse_server
    read_sse(port, "/api/v1/alerts/stream", stop_after=0, timeout=0.5)       # mo roi dong ngay
    assert wait(lambda: bus.subscriber_count == 0, timeout=3)                 # server phat hien qua ping


def wait(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False
