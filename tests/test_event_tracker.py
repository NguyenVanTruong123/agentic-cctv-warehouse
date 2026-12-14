"""
Test Task 3 + 11.2 - src/cv_engine/event_tracker.py.
Dua chuoi ket qua phat hien GIA (co / khong vi pham moi giay) vao tracker, kiem tra su kien & alert.
DB tam rieng cho moi test, anh bang chung ghi vao thu muc tam.

Chay:  .venv\\Scripts\\python.exe -m pytest tests/test_event_tracker.py -v
"""

import os
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.cv_engine.detectors import CameraAnalyzer, Detection, FrameAnalysis, ObstacleDetector, PersonIntrusionDetector  # noqa: E402
from src.cv_engine.event_tracker import CameraEventTracker, ViolationPolicy  # noqa: E402
from src.database.db_manager import DatabaseManager  # noqa: E402

V = "EMERGENCY_EXIT_OBSTRUCTION"
KEY = f"Z1:{V}"
T0 = datetime(2026, 11, 21, 10, 0, 0)
FRAME = np.zeros((720, 1280, 3), np.uint8)
CHAIR = Detection((600, 300, 700, 500), 0.9, "chair", (650, 430))


class NoModel:
    def predict(self, frame, **kw):
        return []


def make_cam(**extra):
    cam = {"camera_id": "CAM-02", "location": "Hanh lang", "fps_sample_rate": 1, "gap_seconds": 5,
           "escalate_after_seconds": None, "frame_size": [1280, 720],
           "danger_zones": [{"zone_id": "Z1", "name": "Loi thoat hiem",
                             "polygon": [[500, 200], [900, 200], [900, 700], [500, 700]],
                             "rules": [{"detector": "obstacle", "model": "coco", "violation_type": V}]}]}
    cam.update(extra)
    return cam


@pytest.fixture
def db(tmp_path):
    return DatabaseManager(db_path=str(tmp_path / "t.db"))


def make_tracker(db, tmp_path, cam=None, publisher=None, policy=None):
    cam = cam or make_cam()
    analyzer = CameraAnalyzer(cam, detectors={"obstacle:coco": ObstacleDetector("coco", model=NoModel()),
                                              "person": PersonIntrusionDetector(model=NoModel())})
    return CameraEventTracker(analyzer, cam, db=db, policy=policy, evidence_dir=str(tmp_path / "evidence"),
                              publisher=publisher)


def feed(tr, pattern, start_second=0, recording_id="REC-0005", key=KEY, t0=T0):
    """pattern: chuoi 1/0 moi giay. Tra list (giay_thu, alert)."""
    out = []
    for i, hit in enumerate(pattern):
        an = FrameAnalysis(1280, 720, violations={key: [CHAIR] if hit else []})
        for a in tr.process(an, FRAME, start_second + i, t0 + timedelta(seconds=i), recording_id):
            out.append((i, a))
    return out


def types(alerts):
    return [(i, a["type"]) for i, a in alerts]


# ---------------------------------------------------------------- tieu chi
def test_chuoi_tieu_chi_co_co_co_khong6_co_co(db, tmp_path):
    """[co, co, co, khong x6, co, co] -> dung 2 su kien, dung thoi diem STARTED / ENDED / ESCALATED."""
    tr = make_tracker(db, tmp_path, cam=make_cam(escalate_after_seconds=3))
    pattern = [1, 1, 1] + [0] * 6 + [1, 1]
    alerts = feed(tr, pattern)
    assert types(alerts) == [
        (1, "EVENT_STARTED"),     # du 2 frame lien tiep (giay 0, 1) moi mo
        (2, "EVENT_ESCALATED"),   # keo dai 3s (giay 0-2) >= nguong 3s
        (7, "EVENT_ENDED"),       # sach lien tuc 5s (giay 3..7) >= gap 5
        (10, "EVENT_STARTED"),    # vi pham lai giay 9, 10 -> su kien thu 2
    ]
    ids = [a["event_id"] for _, a in alerts]
    assert ids[0] == ids[1] == ids[2] == "EVT-20261121-001" and ids[3] == "EVT-20261121-002"
    e1 = db.get_event_by_id("EVT-20261121-001")
    assert (e1["lifecycle_status"], e1["start_second"], e1["end_second"], e1["duration_seconds"]) == ("ENDED", 0, 2, 3)
    assert (e1["date"], e1["start_timestamp"], e1["end_timestamp"]) == ("2026-11-21", "10:00:00", "10:00:02")
    assert e1["status"] == "UNRESOLVED" and e1["recording_id"] == "REC-0005"
    e2 = db.get_event_by_id("EVT-20261121-002")
    assert e2["lifecycle_status"] == "ONGOING" and e2["start_second"] == 9
    assert tr.ongoing_event_ids() == ["EVT-20261121-002"]


def test_vi_pham_1_frame_le_bi_bo_qua(db, tmp_path):
    tr = make_tracker(db, tmp_path)
    assert feed(tr, [0, 1, 0, 0, 1, 0, 1, 0]) == []
    assert db.query_events(date="2026-11-21") == []                  # (DB tam co san su kien mau tu events.json)


def test_ngat_quang_ngan_hon_gap_van_la_1_su_kien(db, tmp_path):
    tr = make_tracker(db, tmp_path)
    alerts = feed(tr, [1, 1, 0, 0, 0, 0, 1, 1, 0, 0, 0, 0, 0])    # ngat 4s < 5s
    assert [x for x in types(alerts) if x[1] != "EVENT_UPDATED"] == [(1, "EVENT_STARTED"), (12, "EVENT_ENDED")]
    assert len({a["event_id"] for _, a in alerts}) == 1
    assert alerts[-1][1]["duration_seconds"] == 8                    # giay 0 -> 7


def test_leo_thang_chi_1_lan(db, tmp_path):
    tr = make_tracker(db, tmp_path, cam=make_cam(escalate_after_seconds=3))
    alerts = feed(tr, [1] * 20)
    assert [t for _, t in types(alerts)].count("EVENT_ESCALATED") == 1


def test_event_updated_toi_da_5s_1_lan_va_khong_ghi_db_moi_frame(db, tmp_path):
    calls = []
    real = db.insert_event
    db.insert_event = lambda ev: (calls.append(ev["lifecycle_status"]), real(ev))[1]
    tr = make_tracker(db, tmp_path)                                  # CRITICAL -> leo thang 30s
    alerts = feed(tr, [1] * 25 + [0] * 5)
    upd = [i for i, t in types(alerts) if t == "EVENT_UPDATED"]
    assert upd == [6, 11, 16, 21]                                    # cach nhau 5s
    assert len(calls) == 1 + len(upd) + 1                            # tao + cap nhat + ket thuc (30 frame)


def test_nguong_theo_muc_do_11_2(db, tmp_path):
    tr = make_tracker(db, tmp_path)                                  # CRITICAL -> 30s
    alerts = feed(tr, [1] * 32)
    esc = [(i, a) for i, a in alerts if a["type"] == "EVENT_ESCALATED"]
    assert [i for i, _ in esc] == [29]                               # giay 0..29 = 30s
    a = esc[0][1]
    assert (a["severity"], a["popup"], a["sound"], a["color_code"]) == ("CRITICAL", True, "repeat", "#DC2626")


def test_muc_do_high_120s_va_low_khong_leo_thang(db, tmp_path):
    pol = ViolationPolicy([{"violation_type": V, "name": "X", "severity": "HIGH"}])
    assert pol.info(V)["escalate_after_seconds"] == 120 and pol.info(V)["sound"] == "once"
    low = ViolationPolicy([{"violation_type": V, "name": "X", "severity": "LOW"}])
    tr = make_tracker(db, tmp_path, policy=low)
    assert all(a["type"] != "EVENT_ESCALATED" for _, a in feed(tr, [1] * 400))
    assert pol.info(V, severity_override="MEDIUM")["escalate_after_seconds"] == 300   # luat ghi de muc do
    assert ViolationPolicy([]).info("LA").get("severity") == "HIGH"                   # thieu -> mac dinh


def test_camera_ghi_de_nguong_leo_thang(db, tmp_path):
    tr = make_tracker(db, tmp_path, cam=make_cam(escalate_after_seconds=10))
    esc = [i for i, t in types(feed(tr, [1] * 15)) if t == "EVENT_ESCALATED"]
    assert esc == [9]


def test_ma_su_kien_tiep_noi_so_lon_nhat_trong_db(db, tmp_path):
    db.insert_event({"event_id": "EVT-20261121-007", "camera_id": "CAM-01", "violation_type": V,
                     "start_second": 0, "end_second": 1, "start_timestamp": "x", "end_timestamp": "x"})
    tr = make_tracker(db, tmp_path)
    assert feed(tr, [1, 1])[0][1]["event_id"] == "EVT-20261121-008"


def test_nhieu_camera_cung_luc_khong_trung_ma(db, tmp_path):
    trackers = [make_tracker(db, tmp_path) for _ in range(8)]
    ids, lock = [], threading.Lock()

    def run(tr):
        for _, a in feed(tr, [1, 1]):
            with lock:
                ids.append(a["event_id"])

    threads = [threading.Thread(target=run, args=(tr,)) for tr in trackers]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert len(ids) == 8 and len(set(ids)) == 8


def test_doi_nguon_giua_su_kien_van_1_su_kien_recording_bat_dau(db, tmp_path):
    tr = make_tracker(db, tmp_path)
    a1 = feed(tr, [1, 1, 1], start_second=58, recording_id="REC-0005")          # cuoi video su co 1
    a2 = feed(tr, [1, 1, 0, 0, 0, 0, 0], start_second=0, recording_id="REC-0006",  # giay video ve 0
              t0=T0 + timedelta(seconds=3))
    assert types(a1) == [(1, "EVENT_STARTED")] and types(a2) == [(6, "EVENT_ENDED")]
    ev = db.get_event_by_id(a1[0][1]["event_id"])
    assert ev["recording_id"] == "REC-0005" and ev["start_second"] == 58 and ev["duration_seconds"] == 5


def test_video_nen_lap_lai_dong_ho_khong_lui(db, tmp_path):
    tr = make_tracker(db, tmp_path)
    for vs in [17, 18, 19, 0, 1, 2]:                                 # video nen 20s lap lai
        tr.process(FrameAnalysis(1280, 720, violations={KEY: []}), FRAME, vs, T0, "REC-0002")
    assert tr.clock == 5


def test_close_khi_dang_ongoing_chot_ended(db, tmp_path):
    got = []
    tr = make_tracker(db, tmp_path, publisher=got.append)
    feed(tr, [1, 1, 1])
    end = tr.close()
    assert [a["type"] for a in end] == ["EVENT_ENDED"]
    ev = db.get_event_by_id(end[0]["event_id"])
    assert ev["lifecycle_status"] == "ENDED" and "camera dừng" in ev["description"]
    assert [a["type"] for a in got] == ["EVENT_STARTED", "EVENT_ENDED"]     # publisher nhan du
    assert tr.close() == [] and tr.ongoing_event_ids() == []


def test_publisher_loi_khong_lam_dung_tracker(db, tmp_path):
    def boom(alert):
        raise RuntimeError("alert bus hong")
    tr = make_tracker(db, tmp_path, publisher=boom)
    assert types(feed(tr, [1, 1])) == [(1, "EVENT_STARTED")]


def test_anh_bang_chung_duoc_luu(db, tmp_path):
    tr = make_tracker(db, tmp_path)
    alerts = feed(tr, [1, 1, 0, 0, 0, 0, 0])
    path = alerts[0][1]["evidence_image"]
    assert os.path.exists(path) and path.endswith(f"{alerts[0][1]['event_id']}.jpg")
    assert db.get_event_by_id(alerts[0][1]["event_id"])["evidence_image"] == path


def test_hop_dong_alert_du_truong(db, tmp_path):
    a = feed(make_tracker(db, tmp_path), [1, 1])[0][1]
    for k in ["type", "event_id", "camera_id", "violation_type", "severity", "lifecycle_status",
              "duration_seconds", "evidence_image", "timestamp", "color_code", "popup", "sound"]:
        assert k in a, k
    assert a["timestamp"] == "2026-11-21T10:00:01" and a["lifecycle_status"] == "ONGOING"


def test_2_luat_cung_vung_ra_2_su_kien_rieng(db, tmp_path):
    cam = make_cam()
    cam["danger_zones"][0]["rules"] = [{"detector": "obstacle", "model": "coco", "violation_type": "PATHWAY_OBSTRUCTION"},
                                       {"detector": "person", "violation_type": "DANGER_ZONE_INTRUSION"}]
    tr = make_tracker(db, tmp_path, cam=cam)
    out = []
    for i in range(3):
        an = FrameAnalysis(1280, 720, violations={"Z1:PATHWAY_OBSTRUCTION": [CHAIR],
                                                  "Z1:DANGER_ZONE_INTRUSION": [CHAIR] if i else []})
        out += tr.process(an, FRAME, i, T0 + timedelta(seconds=i), "REC-1")
    started = [(a["violation_type"], a["severity"]) for a in out if a["type"] == "EVENT_STARTED"]
    assert started == [("PATHWAY_OBSTRUCTION", "HIGH"), ("DANGER_ZONE_INTRUSION", "CRITICAL")]


def test_camera_ghi_de_muc_do(db, tmp_path):
    """8.4: quan tri dat muc do cho ca camera -> nguong / popup / am bao theo muc do do."""
    tr = make_tracker(db, tmp_path, cam=make_cam(severity="LOW"))
    alerts = feed(tr, [1] * 40)
    assert all(a["type"] != "EVENT_ESCALATED" for _, a in alerts)
    assert alerts[0][1]["severity"] == "LOW" and alerts[0][1]["popup"] is False
