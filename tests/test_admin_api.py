"""
Test Task 8a - src/api/admin.py (dang nhap, upload + xu ly, lich phat).
DB tam + thu muc video tam + xu ly dong bo (process_inline) + quet video nen gia.

Chay:  .venv\\Scripts\\python.exe -m pytest tests/test_admin_api.py -v
"""

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.api import admin  # noqa: E402
from src.cv_engine.camera_manager import CameraManager  # noqa: E402
from src.database.db_manager import DatabaseManager  # noqa: E402

PASSWORD = "mat-khau-test-123"
CAM = {"camera_id": "CAM-02", "name": "Hanh lang", "fps_sample_rate": 1, "frame_size": [320, 240],
       "danger_zones": [{"zone_id": "Z", "polygon": [[0, 0], [10, 0], [10, 10]],
                         "rules": [{"detector": "obstacle", "model": "coco", "violation_type": "V"}]}]}


def ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


@pytest.fixture(scope="module")
def videos(tmp_path_factory):
    d = tmp_path_factory.mktemp("src")
    h264 = d / "canh_bao.mp4"
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=3:size=320x240:rate=10",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", str(h264)], check=True)
    wide = d / "wide.mp4"
    subprocess.run([ffmpeg(), "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=640x360:rate=10",
                    "-pix_fmt", "yuv420p", "-c:v", "libx264", str(wide)], check=True)
    mp4v = d / "mpeg4.mp4"                                     # codec trinh duyet khong phat duoc
    w = cv2.VideoWriter(str(mp4v), cv2.VideoWriter_fourcc(*"mp4v"), 10, (320, 240))
    for i in range(20):
        w.write(np.full((240, 320, 3), i * 10, np.uint8))
    w.release()
    return {"h264": h264, "wide": wide, "mp4v": mp4v}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", PASSWORD)
    monkeypatch.setattr(admin, "_admin_password", lambda: os.environ.get("ADMIN_PASSWORD", ""))
    db = DatabaseManager(db_path=str(tmp_path / "t.db"))
    cfg_path = tmp_path / "cameras.json"                   # cameras.json TAM - test khong dung toi file that
    cfg_path.write_text(json.dumps({"cameras": [CAM]}, ensure_ascii=False), encoding="utf-8")
    vio_path = tmp_path / "violations.json"                # violations.json TAM (ban sao file that)
    vio_path.write_text((PROJECT_ROOT / "config" / "violations.json").read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setattr(admin, "VIOLATIONS_PATH", vio_path)
    manager = CameraManager(db=db, config_path=str(cfg_path), analyzer_factory=lambda c: None)   # khong bat camera
    scans = []
    ctx = admin.AdminContext(db=db, manager=manager, video_dir=tmp_path / "videos", process_inline=True,
                             scan_idle=lambda path, cfg: scans.pop(0) if scans else [])
    app = FastAPI()
    app.include_router(admin.router)
    app.dependency_overrides[admin.get_ctx] = lambda: ctx
    client = TestClient(app)
    return {"db": db, "ctx": ctx, "client": client, "scans": scans, "tmp": tmp_path, "manager": manager,
            "cfg_path": cfg_path, "vio_path": vio_path}


def login(c):
    r = c.post("/api/v1/admin/login", json={"password": PASSWORD})
    assert r.status_code == 200
    return r.json()["token"]


def upload(c, path, **form):
    data = {"camera_id": "CAM-02", "kind": "incident", **form}
    with open(path, "rb") as f:
        return c.post("/api/v1/admin/recordings", data=data, files={"file": (Path(path).name, f, "video/mp4")})


# ------------------------------------------------------------------ dang nhap
def test_dang_nhap_sai_dung_va_dang_xuat(env, monkeypatch):
    c = env["client"]
    assert c.get("/api/v1/admin/me").status_code == 401
    assert c.post("/api/v1/admin/login", json={"password": "sai"}).status_code == 401
    token = login(c)
    assert c.get("/api/v1/admin/me").status_code == 200                       # cookie
    fresh = TestClient(c.app)
    assert fresh.get("/api/v1/admin/me", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    c.post("/api/v1/admin/logout")
    assert c.get("/api/v1/admin/me").status_code == 401
    assert fresh.get("/api/v1/admin/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    assert c.post("/api/v1/admin/login", json={"password": ""}).status_code == 503   # chua cau hinh


def test_moi_api_admin_can_dang_nhap(env, videos):
    c = env["client"]
    for method, path in [("get", "/api/v1/admin/recordings"), ("get", "/api/v1/admin/schedules"),
                         ("get", "/api/v1/admin/cameras"), ("post", "/api/v1/admin/schedules/SCH-0001/cancel")]:
        assert getattr(c, method)(path).status_code == 401, path
    assert upload(c, videos["h264"]).status_code == 401
    assert not (env["tmp"] / "videos").exists()                               # khong ghi file khi chua dang nhap


# ------------------------------------------------------------------ upload
def test_upload_su_co_phat_ngay(env, videos):
    c = env["client"]
    login(c)
    r = upload(c, videos["h264"])
    assert r.status_code == 200, r.text
    body = r.json()
    rec = env["db"].get_recording(body["recording"]["recording_id"])
    assert rec["status"] == "ready" and rec["kind"] == "incident"
    name = Path(rec["file_path"]).name
    assert name.startswith("CAM-02_") and "canh_bao" not in name             # ten do server dat
    assert (rec["width"], rec["height"], round(rec["duration_seconds"])) == (320, 240, 3)
    s = env["db"].get_schedule(body["schedule_id"])
    assert s["status"] == "PENDING" and abs(datetime.fromisoformat(s["start_at"]) - datetime.now()) < timedelta(seconds=5)
    with open(PROJECT_ROOT / rec["file_path"] if not Path(rec["file_path"]).is_absolute() else rec["file_path"], "rb") as f:
        head = f.read(64)
    assert b"ftyp" in head


def test_upload_hen_gio_chi_luu_thu_vien_va_qua_khu(env, videos):
    c = env["client"]
    login(c)
    future = (datetime.now() + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M")
    s = env["db"].get_schedule(upload(c, videos["h264"], start_at=future).json()["schedule_id"])
    assert s["start_at"].startswith(future)
    assert upload(c, videos["h264"], library_only="true").json()["schedule_id"] is None
    past = (datetime.now() - timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M")
    r = upload(c, videos["h264"], start_at=past)
    assert r.status_code == 400 and "quá khứ" in r.json()["detail"]


def test_upload_tu_choi_file_sai(env, videos, monkeypatch):
    c = env["client"]
    login(c)
    with open(videos["h264"], "rb") as f:
        r = c.post("/api/v1/admin/recordings", data={"camera_id": "CAM-02", "kind": "incident"},
                   files={"file": ("video.avi", f, "video/avi")})
    assert r.status_code == 400                                               # khong phai .mp4
    r = c.post("/api/v1/admin/recordings", data={"camera_id": "CAM-02", "kind": "incident"},
               files={"file": ("gia.mp4", b"day khong phai video mp4 dau", "video/mp4")})
    assert r.status_code == 400 and "MP4" in r.json()["detail"]
    assert upload(c, videos["h264"], camera_id="CAM-99").status_code == 404
    assert upload(c, videos["h264"], kind="abc").status_code == 400
    monkeypatch.setattr(admin, "MAX_UPLOAD_MB", 0.001)                      # ~1KB
    r = upload(c, videos["h264"])
    assert r.status_code == 413
    assert list((env["tmp"] / "videos").glob("*.mp4")) == []                  # file do dang da bi xoa
    assert env["db"].get_recordings() == []


def test_upload_codec_khong_phai_h264_duoc_chuyen_ma(env, videos):
    c = env["client"]
    login(c)
    rid = upload(c, videos["mp4v"]).json()["recording"]["recording_id"]
    rec = c.get(f"/api/v1/admin/recordings/{rid}").json()
    assert rec["status"] == "ready"
    assert any(n["type"] == "transcoded" for n in rec["notes"])
    assert admin.probe_video(str(env["ctx"].abs_path(rec["file_path"])))["codec"] in ("h264", "avc1")


def test_upload_video_nen_quet_khong_sach_va_sai_do_phan_giai(env, videos):
    c = env["client"]
    login(c)
    env["scans"].append([4, 6])                                               # gia: AI thay vi pham giay 4, 6
    body = upload(c, videos["wide"], kind="idle").json()
    assert body["schedule_id"] is None                                        # video nen khong co lich
    rec = c.get(f"/api/v1/admin/recordings/{body['recording']['recording_id']}").json()
    types = {n["type"]: n for n in rec["notes"]}
    assert "dirty_idle" in types and "4, 6" in types["dirty_idle"]["message"]
    assert "resolution" in types and "640x360" in types["resolution"]["message"]
    assert rec["status"] == "ready"
    assert env["db"].get_idle_recording("CAM-02")["recording_id"] == rec["recording_id"]


def test_xu_ly_loi_thi_error_va_huy_lich(env, videos, monkeypatch):
    c = env["client"]
    login(c)
    calls = {"n": 0}
    real = admin.probe_video

    def flaky(path):
        calls["n"] += 1
        if calls["n"] >= 2:                                                   # lan 1 (luc upload) ok, sau do hong
            raise ValueError("video hỏng giữa chừng")
        return real(path)
    monkeypatch.setattr(admin, "probe_video", flaky)
    body = upload(c, videos["h264"]).json()
    rec = env["db"].get_recording(body["recording"]["recording_id"])
    assert rec["status"] == "error" and "hỏng" in json.loads(rec["processing_note"])[0]["message"]
    assert env["db"].get_schedule(body["schedule_id"])["status"] == "CANCELLED"


# ------------------------------------------------------------------ lich phat
def _ready_incident(env, videos):
    return upload(env["client"], videos["h264"], library_only="true").json()["recording"]["recording_id"]


def test_preview_trung_lich_tinh_gio_du_kien(env, videos, monkeypatch):
    c = env["client"]
    login(c)
    now = datetime.now().replace(microsecond=0)
    monkeypatch.setattr(env["manager"], "get_queue", lambda cam: [
        {"schedule_id": "SCH-0001", "recording_id": "REC-0001", "state": "QUEUED",
         "expected_start": (now - timedelta(seconds=30)).isoformat(), "expected_end": (now + timedelta(minutes=3)).isoformat()}])
    p = c.post("/api/v1/admin/schedules/preview", json={"camera_id": "CAM-02", "duration_seconds": 180}).json()
    assert p["busy"] and p["conflicts"][0]["schedule_id"] == "SCH-0001"
    exp = datetime.fromisoformat(p["expected_start"])
    assert exp == now + timedelta(minutes=3)                                  # xep sau: bat dau khi lich kia het
    assert datetime.fromisoformat(p["expected_end"]) == exp + timedelta(minutes=3)
    later = (now + timedelta(hours=1)).isoformat()
    assert c.post("/api/v1/admin/schedules/preview", json={"camera_id": "CAM-02", "start_at": later}).json()["busy"] is False


def test_tao_huy_phat_lai_lich(env, videos):
    c = env["client"]
    login(c)
    rid = _ready_incident(env, videos)
    future = (datetime.now() + timedelta(hours=2)).isoformat(timespec="seconds")
    sid = c.post("/api/v1/admin/schedules", json={"camera_id": "CAM-02", "recording_id": rid, "start_at": future}).json()["schedule_id"]
    rows = c.get("/api/v1/admin/schedules").json()
    row = next(r for r in rows if r["schedule_id"] == sid)
    assert row["status_vi"] == "Chờ" and row["expected_start"].startswith(future[:16])
    assert c.post(f"/api/v1/admin/schedules/{sid}/cancel").json()["schedule"]["status"] == "CANCELLED"
    assert c.post(f"/api/v1/admin/schedules/{sid}/cancel").status_code == 409            # da huy roi
    new = c.post(f"/api/v1/admin/schedules/{sid}/replay").json()
    assert new["schedule_id"] != sid and new["schedule"]["status"] == "PENDING"
    assert c.get("/api/v1/admin/schedules?status=cancelled").json()[0]["schedule_id"] == sid


def test_tao_lich_kiem_tra_video(env, videos):
    c = env["client"]
    login(c)
    idle = upload(c, videos["h264"], kind="idle").json()["recording"]["recording_id"]
    r = c.post("/api/v1/admin/schedules", json={"camera_id": "CAM-02", "recording_id": idle})
    assert r.status_code == 400                                               # video nen khong len lich
    rid = _ready_incident(env, videos)
    env["db"].update_recording(rid, status="processing")
    assert c.post("/api/v1/admin/schedules", json={"camera_id": "CAM-02", "recording_id": rid}).status_code == 409
    assert c.post("/api/v1/admin/schedules", json={"camera_id": "CAM-02", "recording_id": "REC-9999"}).status_code == 404


def test_danh_sach_camera_va_video(env, videos):
    c = env["client"]
    login(c)
    upload(c, videos["h264"])
    cams = c.get("/api/v1/admin/cameras").json()
    assert cams[0]["camera_id"] == "CAM-02" and cams[0]["frame_size"] == [320, 240]
    recs = c.get("/api/v1/admin/recordings").json()
    assert recs[0]["url"].endswith(".mp4") and recs[0]["notes"] == [] and "processing_note" not in recs[0]


# ================================================================== 8b: thu vien
def test_dat_lam_video_nen(env, videos):
    c, db = env["client"], env["db"]
    login(c)
    a = upload(c, videos["h264"], kind="idle").json()["recording"]["recording_id"]
    b = upload(c, videos["h264"], kind="idle").json()["recording"]["recording_id"]
    assert db.get_idle_recording("CAM-02")["recording_id"] == b               # video nen moi upload -> dang dung
    assert c.post(f"/api/v1/admin/recordings/{a}/set-idle").status_code == 200
    assert db.get_idle_recording("CAM-02")["recording_id"] == a               # dat lai video cu lam nen
    lib = {r["recording_id"]: r for r in c.get("/api/v1/admin/recordings").json()}
    assert lib[a]["is_active_idle"] and not lib[b]["is_active_idle"]
    inc = _ready_incident(env, videos)
    assert c.post(f"/api/v1/admin/recordings/{inc}/set-idle").status_code == 400   # video su co khong lam nen
    db.update_recording(b, status="processing")
    assert c.post(f"/api/v1/admin/recordings/{b}/set-idle").status_code == 409


def test_xoa_video_co_chan(env, videos):
    c, db = env["client"], env["db"]
    login(c)
    idle = upload(c, videos["h264"], kind="idle").json()["recording"]["recording_id"]
    r = c.delete(f"/api/v1/admin/recordings/{idle}")
    assert r.status_code == 409 and "video nền" in r.json()["detail"]        # dang la video nen
    body = upload(c, videos["h264"]).json()                                   # su co + lich cho
    inc = body["recording"]["recording_id"]
    assert c.delete(f"/api/v1/admin/recordings/{inc}").status_code == 409     # dang co lich cho
    c.post(f"/api/v1/admin/schedules/{body['schedule_id']}/cancel")
    path = env["ctx"].abs_path(db.get_recording(inc)["file_path"])
    db.upsert_camera({"camera_id": "CAM-02", "name": "x", "location": "", "video_path": "",
                      "virtual_start_time": "00:00:00", "fps_sample_rate": 1, "polygon_json": "[]"})
    db.insert_event({"event_id": "EVT-X-1", "camera_id": "CAM-02", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION",
                     "start_second": 1, "end_second": 2, "start_timestamp": "x", "end_timestamp": "x",
                     "recording_id": inc})
    r = c.delete(f"/api/v1/admin/recordings/{inc}").json()
    assert r["file_deleted"] and r["events_without_video"] == 1
    assert db.get_recording(inc) is None and not path.exists()


def test_xoa_video_dang_phat_bi_chan_va_file_ngoai_thu_muc_giu_nguyen(env, videos, monkeypatch):
    c, db = env["client"], env["db"]
    login(c)
    inc = _ready_incident(env, videos)
    real_status = env["manager"].status
    monkeypatch.setattr(env["manager"], "status",
                        lambda: [{"camera_id": "CAM-02", "state": "RUNNING", "recording_id": inc}])
    assert c.delete(f"/api/v1/admin/recordings/{inc}").status_code == 409     # dang phat
    monkeypatch.setattr(env["manager"], "status", real_status)
    outside = db.insert_recording({"camera_id": "CAM-02", "file_path": str(videos["h264"]), "kind": "incident"})
    r = c.delete(f"/api/v1/admin/recordings/{outside}").json()
    assert r["file_deleted"] is False and videos["h264"].exists()            # file ngoai data/videos: giu nguyen


# ================================================================== 8b: camera
def test_danh_sach_camera_va_lua_chon(env):
    c = env["client"]
    login(c)
    cam = c.get("/api/v1/admin/cameras").json()[0]
    assert cam["camera_id"] == "CAM-02" and cam["zones"][0]["zone_id"] == "Z" and cam["zones"][0]["points"] == 3
    opts = c.get("/api/v1/admin/options").json()
    assert "EMERGENCY_EXIT_OBSTRUCTION" in opts["violation_types"] and "CRITICAL" in opts["severities"]


def test_sua_camera_ghi_file_tam_giu_vung(env):
    c = env["client"]
    login(c)
    r = c.put("/api/v1/admin/cameras/CAM-02", json={
        "name": "Hành lang mới", "gap_seconds": 8, "escalate_after_seconds": "", "severity": "HIGH",
        "source": "0", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION", "fps_sample_rate": 2})
    assert r.status_code == 200, r.text
    saved = json.loads(env["cfg_path"].read_text(encoding="utf-8"))["cameras"][0]
    assert (saved["name"], saved["gap_seconds"], saved["escalate_after_seconds"], saved["severity"], saved["source"],
            saved["fps_sample_rate"]) == ("Hành lang mới", 8, None, "HIGH", 0, 2)
    assert saved["danger_zones"][0]["polygon"] == CAM["danger_zones"][0]["polygon"]   # vung giu nguyen
    c.put("/api/v1/admin/cameras/CAM-02", json={"severity": "", "source": ""})
    saved = json.loads(env["cfg_path"].read_text(encoding="utf-8"))["cameras"][0]
    assert "severity" not in saved and saved["source"] is None
    row = next(x for x in env["db"].get_cameras() if x["camera_id"] == "CAM-02")
    assert row["name"] == "Hành lang mới"                                    # bang cameras dong bo


@pytest.mark.parametrize("bad", [{"gap_seconds": 0}, {"gap_seconds": "abc"}, {"source": "C:/video.mp4"},
                                 {"violation_type": "KHONG_CO"}, {"severity": "RAT_CAO"}, {"detector": "xe"},
                                 {"name": "  "}, {"fps_sample_rate": 30}])
def test_sua_camera_tu_choi_gia_tri_sai(env, bad):
    c = env["client"]
    login(c)
    before = env["cfg_path"].read_text(encoding="utf-8")
    assert c.put("/api/v1/admin/cameras/CAM-02", json=bad).status_code == 400
    assert env["cfg_path"].read_text(encoding="utf-8") == before             # file khong bi dong


def test_them_camera(env):
    c = env["client"]
    login(c)
    r = c.post("/api/v1/admin/cameras", json={"camera_id": "cam-04", "name": "Kho lạnh", "frame_size": [1920, 1080],
                                               "detector": "person", "violation_type": "DANGER_ZONE_INTRUSION"})
    assert r.status_code == 200, r.text
    cams = {x["camera_id"]: x for x in json.loads(env["cfg_path"].read_text(encoding="utf-8"))["cameras"]}
    assert cams["CAM-04"]["frame_size"] == [1920, 1080] and cams["CAM-04"]["danger_zones"] == []
    assert cams["CAM-04"]["detector"] == "person" and "CAM-02" in cams
    assert any(x["camera_id"] == "CAM-04" for x in env["db"].get_cameras())  # co trong bang cameras (khoa ngoai)
    assert c.post("/api/v1/admin/cameras", json={"camera_id": "CAM-04"}).status_code == 409
    assert c.post("/api/v1/admin/cameras", json={"camera_id": "cam 05!"}).status_code == 400
    assert c.post("/api/v1/admin/cameras", json={"camera_id": "CAM-06", "frame_size": [0, 0]}).status_code == 400


def test_bat_tat_camera(env, monkeypatch):
    c, m = env["client"], env["manager"]
    login(c)
    assert c.post("/api/v1/admin/cameras/CAM-02/stop").status_code == 409  # camera ao dang tat tren server
    calls = []
    monkeypatch.setattr(m, "started", True)
    for name in ("start", "stop", "restart"):
        monkeypatch.setattr(m, name, lambda cam, _n=name: calls.append((_n, cam)))
    monkeypatch.setattr(m, "set_speed", lambda cam, s: calls.append(("speed", cam, s)))
    for action in ("stop", "start", "restart"):
        assert c.post(f"/api/v1/admin/cameras/CAM-02/{action}").status_code == 200
    assert c.post("/api/v1/admin/cameras/CAM-02/speed", json={"speed": 2}).status_code == 200
    assert c.post("/api/v1/admin/cameras/CAM-02/speed", json={"speed": 50}).status_code == 400
    assert c.post("/api/v1/admin/cameras/CAM-02/bay").status_code == 404
    assert c.post("/api/v1/admin/cameras/CAM-99/start").status_code == 404
    assert calls == [("stop", "CAM-02"), ("start", "CAM-02"), ("restart", "CAM-02"), ("speed", "CAM-02", 2.0)]


# ================================================================== 8c: ve vung
def test_anh_frame_video_nen_do_phan_giai_goc(env, videos):
    c = env["client"]
    assert c.get("/api/v1/admin/cameras/CAM-02/frame").status_code == 401
    login(c)
    assert c.get("/api/v1/admin/cameras/CAM-02/frame").status_code == 404           # chua co video nen
    rid = upload(c, videos["h264"], kind="idle").json()["recording"]["recording_id"]
    r = c.get("/api/v1/admin/cameras/CAM-02/frame?second=1")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg" and r.content[:2] == b"\xff\xd8"
    assert (r.headers["x-frame-width"], r.headers["x-frame-height"], r.headers["x-recording-id"]) == ("320", "240", rid)
    wide = upload(c, videos["wide"], library_only="true").json()["recording"]["recording_id"]
    r = c.get(f"/api/v1/admin/cameras/CAM-02/frame?recording_id={wide}&second=999")    # giay qua lon -> frame cuoi
    assert r.status_code == 200 and r.headers["x-frame-width"] == "640"
    assert c.get("/api/v1/admin/cameras/CAM-99/frame").status_code == 404


ZONES = [
    {"zone_id": "zone_loi_ra", "name": "Lối ra", "polygon": [[10, 10], [200, 10], [200, 200], [10, 200]],
     "rules": [{"detector": "obstacle", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION"},
               {"detector": "person", "violation_type": "DANGER_ZONE_INTRUSION", "severity": "HIGH", "model": "coco"}]},
    {"zone_id": "ZONE_B", "name": "Góc kho", "polygon": [[220, 20], [310, 20], [300.4, 230.6]], "rules": []},
]


def test_luu_vung_va_luat(env):
    c = env["client"]
    login(c)
    r = c.put("/api/v1/admin/cameras/CAM-02/zones", json={"frame_size": [320, 240], "zones": ZONES})
    assert r.status_code == 200, r.text
    cam = json.loads(env["cfg_path"].read_text(encoding="utf-8"))["cameras"][0]
    assert cam["frame_size"] == [320, 240] and [z["zone_id"] for z in cam["danger_zones"]] == ["ZONE_LOI_RA", "ZONE_B"]
    z1 = cam["danger_zones"][0]
    assert z1["rules"] == [{"detector": "obstacle", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION", "model": "pallet"},
                           {"detector": "person", "violation_type": "DANGER_ZONE_INTRUSION", "severity": "HIGH"}]
    assert cam["danger_zones"][1]["polygon"][2] == [300, 231]                 # lam tron toa do
    # analyzer doc duoc cau hinh moi: 2 luat (vung B khong co luat -> dung luat mac dinh cua camera)
    from src.cv_engine.detectors import parse_zones
    assert [r.key for z in parse_zones(cam) for r in z.rules] == [
        "ZONE_LOI_RA:EMERGENCY_EXIT_OBSTRUCTION", "ZONE_LOI_RA:DANGER_ZONE_INTRUSION"]


@pytest.mark.parametrize("change, msg", [
    (lambda z: z[0].update(polygon=[[1, 1], [50, 1]]), "3 điểm"),
    (lambda z: z[0].update(polygon=[[1, 1], [500, 1], [500, 100]]), "ngoài khung"),
    (lambda z: z[1].update(zone_id="ZONE_LOI_RA"), "trùng"),
    (lambda z: z[0].update(zone_id="vùng 1!"), "mã vùng"),
    (lambda z: z[0].update(name=""), "tên"),
    (lambda z: z[0]["rules"].append({"detector": "xe", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION"}), "detector"),
    (lambda z: z[0]["rules"].append({"detector": "person", "violation_type": "KHONG_CO"}), "loại vi phạm"),
    (lambda z: z[0]["rules"].append({"detector": "obstacle", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION"}), "trùng"),
    (lambda z: z[0].update(polygon=[[1, 1], [100, 1], [200, 1]]), "thẳng hàng"),
])
def test_luu_vung_tu_choi_sai(env, change, msg):
    c = env["client"]
    login(c)
    zones = json.loads(json.dumps(ZONES))
    change(zones)
    before = env["cfg_path"].read_text(encoding="utf-8")
    r = c.put("/api/v1/admin/cameras/CAM-02/zones", json={"frame_size": [320, 240], "zones": zones})
    assert r.status_code == 400 and msg in r.json()["detail"], r.text
    assert env["cfg_path"].read_text(encoding="utf-8") == before
    assert c.put("/api/v1/admin/cameras/CAM-02/zones", json={"frame_size": [0, 1], "zones": ZONES}).status_code == 400


# ================================================================== 8c: bang muc do
def test_bang_muc_do_xem_va_sua(env):
    c, db = env["client"], env["db"]
    login(c)
    rows = {v["violation_type"]: v for v in c.get("/api/v1/admin/violations").json()}
    assert rows["EMERGENCY_EXIT_OBSTRUCTION"]["escalate_after_seconds"] == 30 and rows["PATHWAY_OBSTRUCTION"]["sound"] == "once"
    r = c.put("/api/v1/admin/violations/PATHWAY_OBSTRUCTION", json={
        "escalate_after_seconds": 45, "popup": False, "sound": "repeat", "color_code": "#123abc", "name": "Chắn làn"})
    assert r.status_code == 200, r.text
    saved = {v["violation_type"]: v for v in json.loads(env["vio_path"].read_text(encoding="utf-8"))["violation_types"]}
    p = saved["PATHWAY_OBSTRUCTION"]
    assert (p["escalate_after_seconds"], p["popup"], p["sound"], p["color_code"], p["name"]) == (45, False, "repeat", "#123ABC", "Chắn làn")
    assert next(x for x in db.get_violation_types() if x["violation_type"] == "PATHWAY_OBSTRUCTION")["name"] == "Chắn làn"
    # camera dung ngay nguong moi (policy duoc nap lai tu file)
    assert env["manager"].policy.info("PATHWAY_OBSTRUCTION")["escalate_after_seconds"] == 45
    # doi muc do -> nhan mac dinh cua muc moi (khong gui kem gia tri)
    c.put("/api/v1/admin/violations/PATHWAY_OBSTRUCTION", json={"severity": "LOW"})
    p = {v["violation_type"]: v for v in json.loads(env["vio_path"].read_text(encoding="utf-8"))["violation_types"]}["PATHWAY_OBSTRUCTION"]
    assert (p["severity"], p["escalate_after_seconds"], p["popup"], p["sound"]) == ("LOW", None, False, "none")
    c.put("/api/v1/admin/violations/PATHWAY_OBSTRUCTION", json={"escalate_after_seconds": ""})
    assert c.get("/api/v1/admin/violations").json()[2]["escalate_after_seconds"] is None


@pytest.mark.parametrize("bad", [{"color_code": "red"}, {"sound": "loa"}, {"escalate_after_seconds": 0},
                                 {"escalate_after_seconds": "abc"}, {"severity": "RAT_CAO"}, {"name": ""}])
def test_bang_muc_do_tu_choi_sai(env, bad):
    c = env["client"]
    login(c)
    before = env["vio_path"].read_text(encoding="utf-8")
    assert c.put("/api/v1/admin/violations/PATHWAY_OBSTRUCTION", json=bad).status_code == 400
    assert env["vio_path"].read_text(encoding="utf-8") == before
    assert c.put("/api/v1/admin/violations/KHONG_CO", json={"name": "x"}).status_code == 404


def test_them_loai_vi_pham_roi_dung_trong_vung(env):
    c = env["client"]
    login(c)
    r = c.post("/api/v1/admin/violations", json={"violation_type": "forklift_speeding", "name": "Xe nâng chạy quá tốc độ",
                                                 "severity": "MEDIUM"})
    assert r.status_code == 200, r.text
    v = r.json()["violation"]
    assert (v["violation_type"], v["escalate_after_seconds"], v["popup"]) == ("FORKLIFT_SPEEDING", 300, False)
    assert c.post("/api/v1/admin/violations", json={"violation_type": "FORKLIFT_SPEEDING", "name": "x"}).status_code == 409
    assert c.post("/api/v1/admin/violations", json={"violation_type": "x", "name": "x"}).status_code == 400
    zones = [{"zone_id": "Z1", "name": "Làn", "polygon": [[0, 0], [100, 0], [100, 100]],
              "rules": [{"detector": "person", "violation_type": "FORKLIFT_SPEEDING"}]}]
    assert c.put("/api/v1/admin/cameras/CAM-02/zones", json={"frame_size": [320, 240], "zones": zones}).status_code == 200


# ================================================================== Task 12: luu tru
def test_dung_luong_video_khong_dung_va_don_anh_cu(env, videos, monkeypatch):
    c, db = env["client"], env["db"]
    login(c)
    evdir = env["tmp"] / "evidence"
    evdir.mkdir()
    monkeypatch.setattr(admin, "EVIDENCE_DIR", evdir)
    idle = upload(c, videos["h264"], kind="idle").json()["recording"]["recording_id"]          # dang dung
    spare = upload(c, videos["h264"], library_only="true").json()["recording"]["recording_id"]  # khong dung
    used = upload(c, videos["h264"], library_only="true").json()["recording"]["recording_id"]   # co su kien
    db.upsert_camera({"camera_id": "CAM-02", "name": "x", "location": "", "video_path": "",
                      "virtual_start_time": "x", "fps_sample_rate": 1, "polygon_json": "[]"})
    for eid, date, status in [("EVT-OLD-1", "2020-01-01", "RESOLVED"), ("EVT-OLD-2", "2020-01-01", "UNRESOLVED"),
                              ("EVT-NEW-1", "2099-01-01", "RESOLVED")]:
        img = evdir / f"{eid}.jpg"
        img.write_bytes(b"\xff\xd8" + b"0" * 1000)
        db.insert_event({"event_id": eid, "camera_id": "CAM-02", "violation_type": "EMERGENCY_EXIT_OBSTRUCTION",
                         "date": date, "start_second": 0, "end_second": 1, "start_timestamp": "x", "end_timestamp": "x",
                         "status": status, "evidence_image": str(img), "recording_id": used})
    s = c.get("/api/v1/admin/storage?days=30").json()
    assert s["videos"]["count"] == 3 and s["videos"]["bytes"] > 0 and s["evidence"]["count"] == 3
    assert [u["recording_id"] for u in s["unused_recordings"]] == [spare]     # khong tinh video nen dang dung / co su kien
    assert s["old_evidence"]["count"] == 1                                    # chi su kien DA XU LY va cu
    r = c.post("/api/v1/admin/storage/cleanup-evidence", json={"days": 30}).json()
    assert r["removed"] == ["EVT-OLD-1"] and r["freed_bytes"] == 1002
    assert not (evdir / "EVT-OLD-1.jpg").exists() and (evdir / "EVT-OLD-2.jpg").exists() and (evdir / "EVT-NEW-1.jpg").exists()
    assert db.get_event_by_id("EVT-OLD-1")["evidence_image"] == ""            # su kien van con, bo anh
    assert c.post("/api/v1/admin/storage/cleanup-evidence", json={"days": 0}).status_code == 400
