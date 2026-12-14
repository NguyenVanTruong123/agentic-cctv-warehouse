"""
Script e2e_virtual_camera.py (Task 10): chay TRON LUONG 7 kich ban kiem thu cua camera ao tren server THAT
(uvicorn + 3 camera + YOLO + web API), ghi ket qua ra docs/TEST_REPORT_VIRTUAL_CAMERA.md.

AN TOAN: tu sao luu DB + config/cameras.json + config/violations.json truoc khi chay, va KHOI PHUC sau khi
chay xong (ke ca khi loi / Ctrl+C); xoa video upload thu va anh bang chung thu. Mat khau quan tri dung
mat khau tam ngau nhien cho lan chay (khong can sua .env).

    .venv\\Scripts\\python.exe scripts\\e2e_virtual_camera.py                # kich ban 1-6
    .venv\\Scripts\\python.exe scripts\\e2e_virtual_camera.py --with-agent   # + kich ban 7 (goi LLM that, can API key)

Mat khoang 4-5 phut (kich ban 5 phai cho hen gio that va "tat server" qua gio hen > 60s).
"""

import argparse
import json
import os
import secrets
import shutil
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
sys.path.insert(0, str(PROJECT_ROOT))

PASSWORD = "e2e-" + secrets.token_urlsafe(12)
os.environ["ENABLE_VIRTUAL_CAMERAS"] = "true"
os.environ["ADMIN_PASSWORD"] = PASSWORD          # chi trong tien trinh nay, khong ghi ra .env
os.environ["TELEGRAM_BOT_TOKEN"] = ""            # kiem thu khong duoc ban tin that ra dien thoai
PORT = 8799
BASE = f"http://127.0.0.1:{PORT}"
BACKUP_FILES = ["storage/cctv_warehouse.db", "config/cameras.json", "config/violations.json"]

results = []          # (so, ten, pass, chi tiet)
log_lines = []


def log(msg):
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    print(line, flush=True)
    log_lines.append(line)


def check(no, name, ok, detail):
    results.append((no, name, bool(ok), detail))
    log(f"{'PASS' if ok else 'FAIL'} – KB{no} {name}: {detail}")


# ------------------------------------------------------------------ server trong tien trinh
class Server:
    def __init__(self):
        import uvicorn
        from src.api.main import app
        from src.agent.proactive import proactive_agent
        proactive_agent.store = None             # khong ghi de xuat thu vao file that
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def start(self):
        self.thread.start()
        while not self.server.started:
            time.sleep(0.1)
        return self

    def stop(self):
        self.server.should_exit = True
        self.thread.join(30)


class Client:
    def __init__(self):
        import httpx
        self.h = httpx.Client(base_url=BASE, timeout=120)
        self.token = None

    def login(self):
        self.token = self.h.post("/api/v1/admin/login", json={"password": PASSWORD}).json()["token"]
        self.h.headers["Authorization"] = f"Bearer {self.token}"

    def get(self, path, **kw):
        r = self.h.get(path, **kw)
        r.raise_for_status()
        return r.json()

    def post(self, path, **kw):
        r = self.h.post(path, **kw)
        if r.status_code >= 400:
            raise RuntimeError(f"{path}: {r.status_code} {r.text}")
        return r.json()


class SSE:
    """Nghe /api/v1/alerts/stream giong trinh duyet; luu (thoi diem, loai, du lieu)."""

    def __init__(self, camera_id=None):
        self.items, self.stop_flag = [], False
        self.camera_id = camera_id
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        import httpx
        url = f"{BASE}/api/v1/alerts/stream" + (f"?camera_id={self.camera_id}" if self.camera_id else "")
        while not self.stop_flag:
            try:
                with httpx.stream("GET", url, timeout=None) as r:
                    ev = None
                    for line in r.iter_lines():
                        if self.stop_flag:
                            return
                        if line.startswith("event: "):
                            ev = line[7:]
                        elif line.startswith("data: "):
                            self.items.append((time.monotonic(), ev, json.loads(line[6:])))
            except Exception:
                time.sleep(0.5)

    def types(self, since=0.0, camera=None):
        return [(t, ty, d) for t, ty, d in self.items if t >= since and (camera is None or d.get("camera_id") == camera)]

    def wait(self, cond, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if cond():
                return True
            time.sleep(0.2)
        return False


def upload(c, path, camera="CAM-02", **form):
    with open(path, "rb") as f:
        r = c.h.post("/api/v1/admin/recordings", data={"camera_id": camera, "kind": "incident", **form},
                     files={"file": (Path(path).name, f, "video/mp4")})
    if r.status_code != 200:
        raise RuntimeError(r.text)
    body = r.json()
    rid = body["recording"]["recording_id"]
    end = time.monotonic() + 60
    while time.monotonic() < end and c.get(f"/api/v1/admin/recordings/{rid}")["status"] == "processing":
        time.sleep(0.5)
    return rid, body.get("schedule_id")


def wait_schedule(c, sid, statuses, timeout):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        s = next((x for x in c.get("/api/v1/admin/schedules?limit=200") if x["schedule_id"] == sid), None)
        if s and s["status"] in statuses:
            return s
        time.sleep(0.5)
    return next((x for x in c.get("/api/v1/admin/schedules?limit=200") if x["schedule_id"] == sid), None)


# ------------------------------------------------------------------ cac kich ban
def run(with_agent):
    vid1 = "data/videos/vat_can_chan_duong_di_thoat_hiem_1.mp4"     # ghe vao loi thoat hiem tu giay ~25
    clip = "data/videos/cam02_idle.mp4"                               # video sach 20s (de xep hang nhanh)
    srv = Server().start()
    c = Client()
    c.login()
    sse = SSE()
    time.sleep(6)

    # KB1 ----------------------------------------------------------------------------------------
    st = c.get("/api/v1/cameras/status")
    states = {x["camera_id"]: (x["state"], x["mode"]) for x in st["cameras"]}
    ev_alerts = [x for x in sse.types() if x[1] and x[1].startswith("EVENT_")]
    check(1, "Khởi động server → 3 camera phát video nền, không cảnh báo",
          st["enabled"] and all(v == ("RUNNING", "idle") for v in states.values()) and not ev_alerts,
          f"enabled={st['enabled']}, trạng thái={states}, cảnh báo sự kiện={len(ev_alerts)}")

    # KB2 + KB3 ----------------------------------------------------------------------------------
    c.post("/api/v1/admin/cameras/CAM-02/speed", json={"speed": 4})
    t2 = time.monotonic()
    rid_a, sid_a = upload(c, vid1)
    ok_src = sse.wait(lambda: any(d.get("recording_id") == rid_a for _, ty, d in sse.types(t2, "CAM-02") if ty == "SOURCE_CHANGED"), 20)
    # CAM-02 con co luat ao bao ho: KB2/KB3 chi theo su kien VAT CAN loi thoat hiem
    def mine(since):
        return [(t, ty, d) for t, ty, d in sse.types(since, "CAM-02")
                if not (ty or "").startswith("EVENT_") or d.get("violation_type") == "EMERGENCY_EXIT_OBSTRUCTION"]
    ok_start = sse.wait(lambda: any(ty == "EVENT_STARTED" for _, ty, _ in mine(t2)), 40)
    dets_inside = [d for _, ty, d in sse.types(t2, "CAM-02") if ty == "DETECTIONS" and any(b["inside_zone"] for b in d["boxes"])]
    started = next((d for _, ty, d in mine(t2) if ty == "EVENT_STARTED"), {})
    check(2, "Upload video sự cố CAM-02 'phát ngay' → đổi video, khung đỏ, EVENT_STARTED (popup)",
          ok_src and ok_start and dets_inside and started.get("popup"),
          f"{rid_a}/{sid_a}; SOURCE_CHANGED={ok_src}; DETECTIONS trong vùng={len(dets_inside)}; "
          f"EVENT_STARTED {started.get('event_id')} giây {started.get('start_second')} popup={started.get('popup')} sound={started.get('sound')}")
    ok_esc = sse.wait(lambda: any(ty == "EVENT_ESCALATED" for _, ty, _ in mine(t2)), 40)
    ok_end = sse.wait(lambda: any(ty == "EVENT_ENDED" for _, ty, _ in mine(t2)), 60)
    seq = [ty for _, ty, d in mine(t2) if ty in ("SOURCE_CHANGED", "EVENT_STARTED", "EVENT_ESCALATED", "EVENT_ENDED")]
    esc = next((d for _, ty, d in mine(t2) if ty == "EVENT_ESCALATED"), {})
    ev_db = c.get(f"/api/v1/events?camera_id=CAM-02")
    ev_db = next((e for e in ev_db if e["id"] == started.get("event_id")), {})
    check(3, "Đợi ≥30s → ESCALATED; hết video → về nền → sau 5s ENDED, DB ENDED",
          ok_esc and ok_end and esc.get("duration_seconds", 0) >= 30 and ev_db.get("lifecycle_status") == "ENDED"
          and seq[-2:] == ["SOURCE_CHANGED", "EVENT_ENDED"],
          f"chuỗi={seq}; leo thang ở {esc.get('duration_seconds')}s; DB {ev_db.get('id')} {ev_db.get('lifecycle_status')} "
          f"dài {ev_db.get('duration')}s, lịch {wait_schedule(c, sid_a, {'DONE'}, 5)['status']}")
    event_id = started.get("event_id")

    # KB4 ----------------------------------------------------------------------------------------
    t4 = time.monotonic()
    rid_b, sid_b = upload(c, vid1)
    time.sleep(1.5)
    pv = c.post("/api/v1/admin/schedules/preview", json={"camera_id": "CAM-02", "duration_seconds": 20})
    rid_c, sid_c = upload(c, clip)
    q = {x["schedule_id"]: x for x in c.get("/api/v1/admin/schedules?camera_id=CAM-02")}
    exp_c = datetime.fromisoformat(q[sid_c]["expected_start"]) if q[sid_c].get("expected_start") else None
    sc = wait_schedule(c, sid_c, {"DONE"}, 60)
    sb = wait_schedule(c, sid_b, {"DONE"}, 5)
    seq4 = [(d.get("mode"), d.get("recording_id")) for _, ty, d in sse.types(t4, "CAM-02") if ty == "SOURCE_CHANGED"]
    gap = (datetime.fromisoformat(sc["started_at"]) - datetime.fromisoformat(sb["ended_at"])).total_seconds() if sc and sb else None
    err = abs((datetime.fromisoformat(sc["started_at"]) - exp_c).total_seconds()) if exp_c and sc else None
    check(4, "Upload 2 video nối tiếp → phát đúng thứ tự, đúng giờ dự kiến, không về nền ở giữa",
          pv["busy"] and seq4[:3] == [("incident", rid_b), ("incident", rid_c), ("idle", seq4[2][1] if len(seq4) > 2 else None)]
          and gap is not None and gap <= 2 and err is not None and err <= 3,
          f"trùng lịch busy={pv['busy']}; thứ tự={seq4[:3]}; B {sb['started_at'][11:]}→{sb['ended_at'][11:]}, "
          f"C {sc['started_at'][11:]}→{sc['ended_at'][11:]} (dự kiến {exp_c:%H:%M:%S}, lệch {err:.0f}s), khoảng hở {gap:.0f}s")

    # KB5 ----------------------------------------------------------------------------------------
    at = (datetime.now() + timedelta(seconds=40)).replace(microsecond=0)
    sid_5 = c.post("/api/v1/admin/schedules", json={"camera_id": "CAM-02", "recording_id": rid_c,
                                                     "start_at": at.isoformat()})["schedule_id"]
    early = None
    while datetime.now() < at - timedelta(seconds=2):
        s = wait_schedule(c, sid_5, {"PLAYING", "DONE"}, 1)
        if s and s["status"] != "PENDING":
            early = s["status"]
        time.sleep(1)
    s5 = wait_schedule(c, sid_5, {"PLAYING", "DONE"}, 20)
    delay = (datetime.fromisoformat(s5["started_at"]) - at).total_seconds() if s5 and s5.get("started_at") else None
    late_at = (datetime.now() + timedelta(seconds=15)).replace(microsecond=0)
    sid_m = c.post("/api/v1/admin/schedules", json={"camera_id": "CAM-02", "recording_id": rid_c,
                                                     "start_at": late_at.isoformat()})["schedule_id"]
    sse.stop_flag = True
    log("KB5: tắt server trước giờ hẹn, chờ qua giờ hẹn > 60s rồi bật lại…")
    srv.stop()
    while datetime.now() < late_at + timedelta(seconds=65):
        time.sleep(1)
    srv = Server().start()
    c = Client()
    c.login()
    sse = SSE()
    sm = wait_schedule(c, sid_m, {"MISSED"}, 5)
    check(5, "Hẹn giờ → đúng giờ mới phát; tắt server trước giờ hẹn, bật lại muộn → MISSED",
          early is None and delay is not None and 0 <= delay <= 3 and sm and sm["status"] == "MISSED",
          f"hẹn {at:%H:%M:%S}: phát lúc {s5['started_at'][11:] if s5 else '?'} (trễ {delay:.0f}s, phát sớm={early}); "
          f"lịch {sid_m} hẹn {late_at:%H:%M:%S}, tắt server tới {datetime.now():%H:%M:%S} → {sm['status'] if sm else '?'}")

    # KB6 ----------------------------------------------------------------------------------------
    pb = c.get(f"/api/v1/events/{event_id}/playback")
    r = c.h.get(pb["url"], headers={"Range": "bytes=0-99"})
    tl = c.get("/api/v1/cameras/CAM-02/timeline")
    check(6, "Bấm sự kiện vừa tạo → xem lại đúng video, đúng giây",
          pb["recording_id"] == rid_a and pb["seek_second"] == started.get("start_second") and r.status_code == 206
          and any(e["event_id"] == event_id for e in tl["events"]),
          f"{event_id} → {pb['url']} giây {pb['seek_second']} (sự kiện bắt đầu giây {started.get('start_second')}); "
          f"tua video HTTP {r.status_code}; có trên dòng thời gian")

    # KB7 ----------------------------------------------------------------------------------------
    if with_agent:
        try:
            ans = c.post("/api/v1/chat", json={"message": "cam 2 hôm nay thế nào?", "active_camera": "CAM-02",
                                               "thread_id": "e2e-" + secrets.token_hex(4)})
            reply = ans.get("reply", "")
            seen = event_id in reply or any(e.get("id") == event_id for e in (ans.get("events") or []))
            check(7, "Hỏi chatbot 'cam 2 hôm nay thế nào' → Agent thấy sự kiện mới",
                  seen, f"Agent nhắc {event_id}: {seen}; trích trả lời: {reply[:220]!r}")
        except Exception as e:
            check(7, "Hỏi chatbot 'cam 2 hôm nay thế nào' → Agent thấy sự kiện mới", False, f"lỗi gọi Agent: {e}")
    else:
        results.append((7, "Hỏi chatbot 'cam 2 hôm nay thế nào' → Agent thấy sự kiện mới", None,
                        "bỏ qua (chạy lại với --with-agent để gọi LLM thật)"))
    sse.stop_flag = True
    srv.stop()


def write_report(started_at, duration):
    out = PROJECT_ROOT / "docs" / "TEST_REPORT_VIRTUAL_CAMERA.md"
    passed = sum(1 for r in results if r[2])
    lines = [
        "# Báo cáo kiểm thử trọn luồng – Camera ảo (Task 10)", "",
        f"- Chạy lúc: {started_at:%Y-%m-%d %H:%M:%S}, mất {duration:.0f} giây",
        "- Cách chạy: `.venv\\Scripts\\python.exe scripts\\e2e_virtual_camera.py [--with-agent]`",
        "- Môi trường: server thật (uvicorn) + 3 camera ảo + YOLO, CAM-02 tốc độ x4; DB và cấu hình được sao lưu "
        "trước khi chạy và khôi phục sau khi chạy.", "",
        f"**Kết quả: {passed}/{len([r for r in results if r[2] is not None])} kịch bản đạt.**", "",
        "| # | Kịch bản | Kết quả | Chi tiết |", "|---|---|---|---|",
    ]
    for no, name, ok, detail in sorted(results):
        mark = "⏭ Bỏ qua" if ok is None else ("✅ Đạt" if ok else "❌ Không đạt")
        lines.append(f"| {no} | {name} | {mark} | {detail.replace('|', '/')} |")
    lines += ["", "<details><summary>Nhật ký chạy</summary>", "", "```", *log_lines, "```", "</details>", ""]
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--with-agent", action="store_true", help="Chạy kịch bản 7 (gọi LLM thật qua chatbot)")
    args = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    import logging
    logging.basicConfig(level=logging.WARNING)

    backup = Path(tempfile.mkdtemp(prefix="e2e_backup_"))
    for f in BACKUP_FILES:
        shutil.copy2(PROJECT_ROOT / f, backup / Path(f).name)
    videos_before = set(os.listdir(PROJECT_ROOT / "data" / "videos"))
    evidence_before = set(os.listdir(PROJECT_ROOT / "storage" / "evidence"))
    log(f"Đã sao lưu DB + cấu hình vào {backup}")
    t0, started_at = time.monotonic(), datetime.now()
    try:
        run(args.with_agent)
    except Exception as e:
        log(f"LỖI: {e!r}")
        raise
    finally:
        time.sleep(1)
        out = write_report(started_at, time.monotonic() - t0)          # ghi bao cao TRUOC khi khoi phuc
        restore(backup, videos_before, evidence_before)
        print(f"\nBáo cáo: {out.relative_to(PROJECT_ROOT)}")


def restore(backup: Path, videos_before, evidence_before) -> None:
    """Khoi phuc an toan ke ca khi tien trinh con ket noi SQLite (Windows khoa file -wal):
    DB khoi phuc bang API backup cua SQLite (ghi du lieu cu vao DB dang mo), khong xoa / chep de file."""
    import sqlite3
    for name in set(os.listdir(PROJECT_ROOT / "data" / "videos")) - videos_before:
        (PROJECT_ROOT / "data" / "videos" / name).unlink(missing_ok=True)
    for name in set(os.listdir(PROJECT_ROOT / "storage" / "evidence")) - evidence_before:
        (PROJECT_ROOT / "storage" / "evidence" / name).unlink(missing_ok=True)
    src = sqlite3.connect(str(backup / "cctv_warehouse.db"))
    dst = sqlite3.connect(str(PROJECT_ROOT / "storage" / "cctv_warehouse.db"), timeout=30)
    try:
        src.backup(dst)
        dst.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    finally:
        src.close()
        dst.close()
    for f in BACKUP_FILES[1:]:
        shutil.copy2(backup / Path(f).name, PROJECT_ROOT / f)
    log(f"Đã khôi phục DB + cấu hình (bản sao lưu vẫn giữ ở {backup}), xóa video/ảnh thử")


if __name__ == "__main__":
    main()
