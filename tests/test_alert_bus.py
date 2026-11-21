"""
Test Task 4 - src/services/alert_bus.py. Moi test dung 1 AlertBus rieng (khong dung bus chung).

Chay:  .venv\\Scripts\\python.exe -m pytest tests/test_alert_bus.py -v
"""

import asyncio
import sys
import threading
import time
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.services import alert_bus as AB  # noqa: E402


@pytest.fixture
def bus():
    b = AB.AlertBus()
    yield b
    b.shutdown()


def ev(i=0, cam="CAM-02", type_="EVENT_UPDATED"):
    return {"type": type_, "camera_id": cam, "n": i}


def test_listener_nhan_dung_thu_tu_va_tu_gan_timestamp(bus):
    got = []
    bus.add_listener(got.append)
    th = threading.Thread(target=lambda: [bus.publish_alert(ev(i)) for i in range(50)])   # tu thread camera
    th.start()
    th.join()
    assert bus.flush()
    assert [m["n"] for m in got] == list(range(50))
    assert all(len(m["timestamp"]) == 19 for m in got)                     # 2026-11-21T10:00:00
    bus.publish_alert({**ev(), "timestamp": "2026-01-01T00:00:00"})
    bus.flush()
    assert got[-1]["timestamp"] == "2026-01-01T00:00:00"                   # co san thi giu nguyen


def test_publish_khong_bi_chan_boi_listener_cham(bus):
    bus.add_listener(lambda m: time.sleep(0.2))
    t0 = time.monotonic()
    for i in range(100):
        bus.publish_alert(ev(i))
    assert time.monotonic() - t0 < 0.1                                     # camera khong phai cho


def test_listener_loi_khong_anh_huong_listener_khac(bus):
    got = []
    bus.add_listener(lambda m: 1 / 0)
    bus.add_listener(got.append)
    bus.publish_alert(ev())
    bus.flush()
    assert len(got) == 1


def test_listener_loc_theo_loai(bus):
    got = []
    bus.add_listener(got.append, types={"EVENT_ESCALATED"})                # VD: phan Agent chi can leo thang
    for t in ["EVENT_STARTED", "EVENT_ESCALATED", "DETECTIONS", "EVENT_ENDED"]:
        bus.publish_alert(ev(type_=t))
    bus.flush()
    assert [m["type"] for m in got] == ["EVENT_ESCALATED"]


def test_publish_du_lieu_sai_khong_nem_loi(bus):
    bus.publish_alert(None)
    bus.publish_alert("abc")
    bus.publish_alert({"khong_co_type": 1})
    assert bus.published == 0


def test_moi_subscriber_deu_nhan_va_loc_camera(bus):
    a, b, only2 = bus.subscribe(), bus.subscribe(), bus.subscribe(camera_id="CAM-02")
    bus.publish_alert(ev(1, "CAM-01"))
    bus.publish_alert(ev(2, "CAM-02"))
    bus.flush()
    assert [m["n"] for m in a.drain()] == [1, 2]
    assert [m["n"] for m in b.drain()] == [1, 2]
    assert [m["n"] for m in only2.drain()] == [2]
    assert bus.subscriber_count == 3


def test_subscriber_day_bo_tin_cu_khong_anh_huong_nguoi_khac(bus):
    slow = bus.subscribe(maxsize=5)
    fast = bus.subscribe(maxsize=1000)
    for i in range(20):
        bus.publish_alert(ev(i))
    bus.flush()
    assert [m["n"] for m in slow.drain()] == [15, 16, 17, 18, 19] and slow.dropped == 15
    assert len(fast.drain()) == 20


def test_unsubscribe_ngung_nhan(bus):
    s = bus.subscribe()
    bus.unsubscribe(s)
    bus.publish_alert(ev())
    bus.flush()
    assert s.drain() == [] and bus.subscriber_count == 0 and s.get(timeout=0.01) is None


def test_get_cho_tin_tu_thread_khac(bus):
    s = bus.subscribe()
    threading.Timer(0.1, lambda: bus.publish_alert(ev(7))).start()
    assert s.get(timeout=2)["n"] == 7
    assert s.get(timeout=0.05) is None                                     # het gio -> None


def test_subscriber_async_cho_endpoint_sse(bus):
    async def main():
        s = bus.subscribe(loop=asyncio.get_running_loop())
        threading.Timer(0.1, lambda: bus.publish_alert(ev(9))).start()      # camera la thread khac
        first = await s.aget(timeout=2)
        none = await s.aget(timeout=0.05)
        bus.unsubscribe(s)
        return first, none
    first, none = asyncio.run(main())
    assert first["n"] == 9 and none is None


def test_shutdown_dong_subscriber(bus):
    s = bus.subscribe()
    bus.publish_alert(ev())
    bus.shutdown()
    assert s.closed


def test_tao_tin_source_changed_va_camera_status():
    m = AB.source_changed("CAM-02", "REC-0005", "data\\videos\\a.mp4", "incident", schedule_id="SCH-0001")
    assert (m["type"], m["url"], m["file_path"], m["mode"], m["video_offset"]) == \
        ("SOURCE_CHANGED", "/data/videos/a.mp4", "data/videos/a.mp4", "incident", 0)
    assert AB.camera_status("CAM-01", False, "mat RTSP")["type"] == "CAMERA_OFFLINE"
    assert AB.camera_status("CAM-01", True)["type"] == "CAMERA_ONLINE"


def test_detections_chi_gui_khi_co_hoac_vua_het():
    th = AB.DetectionsThrottle("CAM-02")
    box = [{"bbox": [1, 2, 3, 4], "class_name": "chair", "conf": 0.9, "inside_zone": True, "detector": "x"}]
    seq = [th.make(b, i, 1280, 720) for i, b in enumerate([[], box, box, [], [], box])]
    sent = [None if m is None else len(m["boxes"]) for m in seq]
    assert sent == [None, 1, 1, 0, None, 1]                                # 0 = 1 tin rong de web xoa khung
    assert set(seq[1]["boxes"][0]) == {"bbox", "class_name", "conf", "inside_zone"}
    assert (seq[1]["frame_width"], seq[1]["frame_height"], seq[1]["video_second"]) == (1280, 720, 1)


def test_event_tracker_phat_qua_alert_bus(bus, tmp_path):
    """Noi Task 3 -> Task 4: tracker.publisher = bus.publish_alert -> listener nhan du EVENT_*."""
    import os
    import numpy as np
    from datetime import datetime, timedelta
    from src.cv_engine.detectors import CameraAnalyzer, Detection, FrameAnalysis, ObstacleDetector
    from src.cv_engine.event_tracker import CameraEventTracker
    from src.database.db_manager import DatabaseManager

    class NoModel:
        def predict(self, frame, **kw):
            return []

    os.chdir(PROJECT_ROOT)
    cam = {"camera_id": "CAM-02", "fps_sample_rate": 1, "gap_seconds": 5, "escalate_after_seconds": 3,
           "danger_zones": [{"zone_id": "Z1", "polygon": [[0, 0], [10, 0], [10, 10], [0, 10]],
                             "rules": [{"detector": "obstacle", "model": "coco", "violation_type": "V"}]}]}
    an = CameraAnalyzer(cam, detectors={"obstacle:coco": ObstacleDetector("coco", model=NoModel())})
    tr = CameraEventTracker(an, cam, db=DatabaseManager(str(tmp_path / "t.db")),
                            evidence_dir=str(tmp_path), publisher=bus.publish_alert)
    got = []
    bus.add_listener(got.append)
    hit = [Detection((1, 1, 5, 5), 0.9, "chair", (3, 3))]
    t0 = datetime(2026, 11, 21, 10)
    for i, h in enumerate([1, 1, 1, 0, 0, 0, 0, 0]):
        tr.process(FrameAnalysis(10, 10, violations={"Z1:V": hit if h else []}),
                   np.zeros((10, 10, 3), np.uint8), i, t0 + timedelta(seconds=i))
    bus.flush()
    assert [m["type"] for m in got] == ["EVENT_STARTED", "EVENT_ESCALATED", "EVENT_ENDED"]


def test_ham_cap_module_dung_bus_chung():
    got = []
    AB.add_listener(got.append)
    sub = AB.subscribe()
    AB.publish_alert(ev(5))
    AB.get_bus().flush()
    AB.remove_listener(got.append)
    AB.unsubscribe(sub)
    assert got and got[0]["n"] == 5 and sub.drain()[0]["n"] == 5
