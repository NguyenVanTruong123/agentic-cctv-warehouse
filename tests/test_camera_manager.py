"""
Test Task 5 - src/cv_engine/camera_manager.py (khong can YOLO).
  - Video gia: video NEN toi (do sang 20), video SU CO sang (200).
  - Detector gia: frame sang -> 1 "ghe" trong vung, frame toi -> khong co gi.
  - DB tam, alert gom vao list, toc do phat x5 cho test nhanh.

Chay:  .venv\\Scripts\\python.exe -m pytest tests/test_camera_manager.py -v
"""

import os
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.cv_engine.camera_manager import CameraManager, NO_SIGNAL, RUNNING, STOPPED  # noqa: E402
from src.cv_engine.detectors import CameraAnalyzer, ObstacleDetector  # noqa: E402
from src.database.db_manager import DatabaseManager  # noqa: E402

FPS = 10
V = "EMERGENCY_EXIT_OBSTRUCTION"


class BrightModel:
    """Frame sang -> 1 ghe giua khung (trong vung); frame toi -> khong co gi."""

    def predict(self, frame, **kw):
        return [((20, 10, 44, 40), 0.9, "chair")] if frame.mean() > 100 else []


def write_video(path, seconds, value):
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), FPS, (64, 48))
    for _ in range(int(seconds * FPS)):
        w.write(np.full((48, 64, 3), value, np.uint8))
    w.release()
    return str(path)


def cam_cfg(cid="CAM-T"):
    return {"camera_id": cid, "name": cid, "fps_sample_rate": 1, "gap_seconds": 2, "escalate_after_seconds": None,
            "source": None, "frame_size": [64, 48],
            "danger_zones": [{"zone_id": "Z", "name": "Loi", "polygon": [[0, 0], [63, 0], [63, 47], [0, 47]],
                              "rules": [{"detector": "obstacle", "model": "coco", "violation_type": V}]}]}


def fake_analyzer(cfg):
    return CameraAnalyzer(cfg, detectors={"obstacle:coco": ObstacleDetector("coco", model=BrightModel(), min_size=10)})


class Alerts(list):
    def __init__(self):
        super().__init__()
        self.lock = threading.Lock()

    def __call__(self, a):
        with self.lock:
            self.append(dict(a))

    def of(self, *types):
        with self.lock:
            return [a for a in self if a["type"] in types]

    def modes(self, cam="CAM-T"):
        return [(a["mode"], a["recording_id"]) for a in self.of("SOURCE_CHANGED") if a["camera_id"] == cam]


def wait_until(cond, timeout=8.0, step=0.02):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(step)
    return False


@pytest.fixture
def env(tmp_path, monkeypatch):
    from src.cv_engine import camera_manager as cm
    monkeypatch.setattr(cm, "LOG_FILE", tmp_path / "logs" / "camera.log")   # khong ghi log test vao storage/logs
    db = DatabaseManager(db_path=str(tmp_path / "t.db"))
    vids = {
        "idle": write_video(tmp_path / "idle.avi", 3, 20),
        "a": write_video(tmp_path / "a.avi", 2, 200),
        "b": write_video(tmp_path / "b.avi", 2, 200),
        "long": write_video(tmp_path / "long.avi", 8, 200),
    }
    rec = {k: db.insert_recording({"camera_id": "CAM-T", "file_path": p, "kind": "idle" if k == "idle" else "incident",
                                   "duration_seconds": {"idle": 3, "a": 2, "b": 2, "long": 8}[k]})
           for k, p in vids.items()}
    alerts = Alerts()
    managers = []

    def make(cameras=None, **kw):
        m = CameraManager(db=db, cameras=cameras or [cam_cfg()], analyzer_factory=fake_analyzer, publisher=alerts,
                          evidence_dir=str(tmp_path / "ev"), tick=0.1, default_speed=5, **kw)
        managers.append(m)
        return m

    yield {"db": db, "rec": rec, "alerts": alerts, "make": make, "tmp": tmp_path, "vids": vids}
    for m in managers:
        m.stop_all(timeout=5)


def status_of(m, cam="CAM-T"):
    return next(s for s in m.status() if s["camera_id"] == cam)


# ------------------------------------------------------------------ khoi dong / dung
def test_khoi_dong_phat_video_nen_va_dung_sach(env):
    m = env["make"]()
    m.start_all()
    assert wait_until(lambda: env["alerts"].modes() == [("idle", env["rec"]["idle"])])
    st = status_of(m)
    assert (st["state"], st["mode"], st["recording_id"]) == (RUNNING, "idle", env["rec"]["idle"])
    assert env["db"].find_playback_at("CAM-T", datetime.now())["recording_id"] == env["rec"]["idle"]
    t0 = time.monotonic()
    m.stop_all()
    assert time.monotonic() - t0 < 2                                        # Ctrl+C khong treo
    assert not m.workers["CAM-T"].thread.is_alive()
    assert status_of(m)["state"] == STOPPED
    assert env["db"].get_playbacks("CAM-T", datetime.now().strftime("%Y-%m-%d"))[-1]["ended_at"] is not None


def test_video_nen_lap_lai(env):
    m = env["make"]()
    m.start_all()
    assert wait_until(lambda: status_of(m)["loop_index"] >= 1, timeout=5)  # video nen 3s / x5 = 0.6s


def test_chua_co_video_nen_no_signal_roi_co_lai_sau_reload(env):
    m = env["make"](cameras=[cam_cfg("CAM-N")])
    m.start_all()
    assert wait_until(lambda: status_of(m, "CAM-N")["state"] == NO_SIGNAL)
    assert [a["type"] for a in env["alerts"].of("CAMERA_OFFLINE")] == ["CAMERA_OFFLINE"]
    env["db"].insert_recording({"camera_id": "CAM-N", "file_path": env["vids"]["idle"], "kind": "idle"})
    m.reload_camera("CAM-N")
    assert wait_until(lambda: status_of(m, "CAM-N")["state"] == RUNNING)
    assert env["alerts"].of("CAMERA_ONLINE")[0]["camera_id"] == "CAM-N"


def test_camera_loi_khong_anh_huong_camera_khac(env):
    env["db"].insert_recording({"camera_id": "CAM-X", "file_path": str(env["tmp"] / "khong_co.mp4"), "kind": "idle"})
    m = env["make"](cameras=[cam_cfg("CAM-T"), cam_cfg("CAM-X")])
    m.start_all()
    assert wait_until(lambda: status_of(m, "CAM-X")["state"] == NO_SIGNAL and status_of(m)["state"] == RUNNING)
    off = env["alerts"].of("CAMERA_OFFLINE")
    assert off[0]["camera_id"] == "CAM-X" and "video nền lỗi" in off[0]["reason"]


# ------------------------------------------------------------------ phat su co
def test_play_incident_roi_tu_ve_nen_va_su_kien_ket_thuc_sau_gap(env):
    m, r, al = env["make"](), env["rec"], env["alerts"]
    m.start_all()
    assert wait_until(lambda: al.modes())
    sid = m.play_incident("CAM-T", r["a"])
    assert wait_until(lambda: al.of("EVENT_ENDED"), timeout=8)
    assert al.modes() == [("idle", r["idle"]), ("incident", r["a"]), ("idle", r["idle"])]
    assert env["db"].get_schedule(sid)["status"] == "DONE"
    # thu tu: STARTED -> ve nen -> ENDED (tracker giu trang thai qua doi nguon)
    seq = [a["type"] for a in al if a["type"] in ("EVENT_STARTED", "EVENT_ENDED", "SOURCE_CHANGED")]
    assert seq == ["SOURCE_CHANGED", "SOURCE_CHANGED", "EVENT_STARTED", "SOURCE_CHANGED", "EVENT_ENDED"]
    ev = env["db"].get_event_by_id(al.of("EVENT_ENDED")[0]["event_id"])
    assert ev["lifecycle_status"] == "ENDED" and ev["recording_id"] == r["a"]
    logs = env["db"].get_playbacks("CAM-T", datetime.now().strftime("%Y-%m-%d"))
    assert [(p["recording_id"], p["schedule_id"]) for p in logs] == [(r["idle"], None), (r["a"], sid), (r["idle"], None)]


def test_2_video_xep_hang_phat_noi_tiep_khong_ve_nen_o_giua(env):
    m, r, al = env["make"](), env["rec"], env["alerts"]
    m.start_all()
    assert wait_until(lambda: al.modes())
    s1 = m.play_incident("CAM-T", r["long"])
    assert wait_until(lambda: status_of(m)["mode"] == "incident")
    s2 = m.play_incident("CAM-T", r["b"])                                     # "phat ngay" khi dang ban
    q = m.get_queue("CAM-T")
    assert [x["schedule_id"] for x in q] == [s2] and q[0]["state"] == "QUEUED"
    exp = datetime.fromisoformat(q[0]["expected_start"]) - datetime.now()
    assert 0 <= exp.total_seconds() <= 1.7                                    # con lai cua video 8s / x5
    assert wait_until(lambda: len(al.modes()) == 4, timeout=10)
    assert al.modes() == [("idle", r["idle"]), ("incident", r["long"]), ("incident", r["b"]), ("idle", r["idle"])]
    assert [env["db"].get_schedule(s)["status"] for s in (s1, s2)] == ["DONE", "DONE"]


def test_replace_cat_video_dang_phat(env):
    m, r, al = env["make"](), env["rec"], env["alerts"]
    m.start_all()
    assert wait_until(lambda: al.modes())
    s1 = m.play_incident("CAM-T", r["long"])
    assert wait_until(lambda: status_of(m)["mode"] == "incident")
    s2 = m.play_incident("CAM-T", r["b"], mode="replace")
    assert wait_until(lambda: env["db"].get_schedule(s2)["status"] == "DONE", timeout=8)
    assert env["db"].get_schedule(s1)["status"] == "INTERRUPTED"
    assert al.modes()[1:3] == [("incident", r["long"]), ("incident", r["b"])]


def test_cancel_incident_ve_nen(env):
    m, r, al = env["make"](), env["rec"], env["alerts"]
    m.start_all()
    assert wait_until(lambda: al.modes())
    sid = m.play_incident("CAM-T", r["long"])
    assert wait_until(lambda: status_of(m)["mode"] == "incident")
    assert m.cancel_incident("CAM-T") is True
    assert wait_until(lambda: status_of(m)["mode"] == "idle")
    assert env["db"].get_schedule(sid)["status"] == "INTERRUPTED"
    assert m.cancel_incident("CAM-T") is False                                # dang nen -> khong co gi de huy


def test_cancel_schedule_va_get_queue_hen_gio(env):
    m, r = env["make"](), env["rec"]
    m.start_all()
    now = datetime.now()
    s1 = env["db"].insert_schedule("CAM-T", r["long"], now + timedelta(hours=1))
    s2 = env["db"].insert_schedule("CAM-T", r["b"], now + timedelta(hours=1, seconds=1))   # trung gio -> xep sau
    q = m.get_queue("CAM-T", now=now)
    assert [x["schedule_id"] for x in q] == [s1, s2] and {x["state"] for x in q} == {"SCHEDULED"}
    assert q[1]["expected_start"] == q[0]["expected_end"]                      # noi tiep: bat dau khi s1 het
    assert m.cancel_schedule(s1) is True and env["db"].get_schedule(s1)["status"] == "CANCELLED"
    assert m.cancel_schedule(s1) is False                                       # da huy roi
    assert [x["schedule_id"] for x in m.get_queue("CAM-T", now=now)] == [s2]


def test_bo_hen_gio_nhan_lich_moi_khong_can_khoi_dong_lai(env):
    m, r, al = env["make"](), env["rec"], env["alerts"]
    m.start_all()
    assert wait_until(lambda: al.modes())
    # start_at luu theo giay (cat phan le) -> hen +3s thi som nhat la +2s
    sid = env["db"].insert_schedule("CAM-T", r["a"], datetime.now() + timedelta(seconds=3))  # quan tri ghi DB
    time.sleep(1.0)
    assert env["db"].get_schedule(sid)["status"] == "PENDING"                 # chua toi gio -> chua phat
    assert wait_until(lambda: env["db"].get_schedule(sid)["status"] in ("PLAYING", "DONE"), timeout=6)


def test_khoi_dong_lai_sau_khi_tat_dot_ngot(env):
    db, r, al = env["db"], env["rec"], env["alerts"]
    now = datetime.now()
    playing = db.insert_schedule("CAM-T", r["a"], now - timedelta(minutes=10))
    db.update_schedule_status(playing, "PLAYING", started_at=now - timedelta(minutes=10))
    missed = db.insert_schedule("CAM-T", r["a"], now - timedelta(minutes=2))  # qua gio > 60s
    recent = db.insert_schedule("CAM-T", r["b"], now - timedelta(seconds=20))  # qua gio < 60s -> van phat
    db.start_playback("CAM-T", r["a"], playing, now - timedelta(minutes=10))
    db.upsert_camera({"camera_id": "CAM-T", "name": "T", "location": "", "video_path": "",
                      "virtual_start_time": "00:00:00", "fps_sample_rate": 1, "polygon_json": "[]"})
    db.insert_event({"event_id": "EVT-20261121-050", "camera_id": "CAM-T", "violation_type": V, "start_second": 1,
                     "end_second": 2, "start_timestamp": "x", "end_timestamp": "x", "lifecycle_status": "ONGOING",
                     "recording_id": r["a"]})
    m = env["make"]()
    m.start_all()
    assert db.get_schedule(playing)["status"] == "INTERRUPTED"
    assert db.get_schedule(missed)["status"] == "MISSED"
    assert db.get_event_by_id("EVT-20261121-050")["lifecycle_status"] == "ENDED"
    assert db.get_event_by_id("EVT-20261020-003")["lifecycle_status"] == "ONGOING"   # du lieu mau cu khong dung toi
    assert wait_until(lambda: db.get_schedule(recent)["status"] == "DONE", timeout=8)
    assert all(p["ended_at"] for p in db.get_playbacks("CAM-T", now.strftime("%Y-%m-%d"))[:1])


def test_stop_camera_khi_dang_su_kien_chot_ended(env):
    m, r, al = env["make"](), env["rec"], env["alerts"]
    m.start_all()
    assert wait_until(lambda: al.modes())
    sid = m.play_incident("CAM-T", r["long"])
    assert wait_until(lambda: al.of("EVENT_STARTED"))
    m.stop("CAM-T")
    ev = env["db"].get_event_by_id(al.of("EVENT_STARTED")[0]["event_id"])
    assert ev["lifecycle_status"] == "ENDED" and "camera dừng" in ev["description"]
    assert env["db"].get_schedule(sid)["status"] == "INTERRUPTED"
    assert status_of(m)["state"] == STOPPED
    m.start("CAM-T")                                                           # bat lai duoc
    assert wait_until(lambda: status_of(m)["state"] == RUNNING)


def test_play_incident_kiem_tra_dau_vao(env):
    m, r, db = env["make"](), env["rec"], env["db"]
    m.start_all()
    other = db.insert_recording({"camera_id": "CAM-KHAC", "file_path": env["vids"]["a"], "kind": "incident"})
    busy = db.insert_recording({"camera_id": "CAM-T", "file_path": env["vids"]["a"], "kind": "incident",
                                "status": "processing"})
    for bad in ("REC-9999", other, busy):
        with pytest.raises(ValueError):
            m.play_incident("CAM-T", bad)
    with pytest.raises(ValueError):
        m.play_incident("CAM-T", r["a"], mode="abc")
    m.stop("CAM-T")
    with pytest.raises(RuntimeError):
        m.play_incident("CAM-T", r["a"])


def test_set_speed_va_status_du_truong(env):
    m = env["make"]()
    m.start_all()
    assert wait_until(lambda: status_of(m)["state"] == RUNNING)
    m.set_speed("CAM-T", 2)
    st = status_of(m)
    assert st["speed"] == 2
    for k in ["camera_id", "state", "mode", "recording_id", "file_path", "url", "video_second",
              "ongoing_event_id", "queue", "position", "started_at"]:
        assert k in st, k
    with pytest.raises(ValueError):
        m.set_speed("CAM-T", 0)
