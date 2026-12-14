"""
Script play_incident.py (Task 6 - che do demo): phat / hen gio video su co KHONG CAN giao dien.
Goi API quan tri cua server dang chay (giong het nut "Phat ngay" / "Hen gio" tren /admin.html).

Cach chay (server dang chay, .env co ADMIN_PASSWORD):
    .venv\\Scripts\\python.exe scripts\\play_incident.py CAM-02 REC-0005                 # phat ngay (xep sau neu ban)
    .venv\\Scripts\\python.exe scripts\\play_incident.py CAM-02 REC-0005 --replace       # cat video dang phat, phat ngay
    .venv\\Scripts\\python.exe scripts\\play_incident.py CAM-02 REC-0006 --at 2026-11-21T10:30:00   # hen gio
    .venv\\Scripts\\python.exe scripts\\play_incident.py --list                          # xem video co the phat
    .venv\\Scripts\\python.exe scripts\\play_incident.py CAM-02 REC-0005 --speed 4       # kem doi toc do demo

Mat khau lay tu --password, bien moi truong ADMIN_PASSWORD hoac file .env.
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _password(cli: str) -> str:
    if cli:
        return cli
    try:
        from dotenv import load_dotenv
        load_dotenv(PROJECT_ROOT / ".env")
    except ImportError:
        pass
    pw = os.getenv("ADMIN_PASSWORD", "")
    if not pw:
        sys.exit("Chua co mat khau quan tri: dat ADMIN_PASSWORD trong .env hoac truyen --password")
    return pw


class Api:
    def __init__(self, base: str):
        self.base = base.rstrip("/")
        self.token = None

    def call(self, method: str, path: str, body=None):
        req = urllib.request.Request(self.base + "/api/v1/admin" + path, method=method,
                                     data=json.dumps(body).encode() if body is not None else None)
        req.add_header("Content-Type", "application/json")
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read() or b"null")
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read()).get("detail")
            except Exception:
                detail = e.reason
            sys.exit(f"Loi {e.code}: {detail}")
        except urllib.error.URLError as e:
            sys.exit(f"Khong ket noi duoc server {self.base} ({e.reason}) - server da chay chua?")


def main() -> None:
    p = argparse.ArgumentParser(description="Phat / hen gio video su co qua API quan tri")
    p.add_argument("camera_id", nargs="?")
    p.add_argument("recording_id", nargs="?")
    p.add_argument("--at", help="Hen gio (ISO, VD 2026-11-21T10:30:00). Bo trong = phat ngay")
    p.add_argument("--replace", action="store_true", help="Cat video su co dang phat, phat ngay")
    p.add_argument("--speed", type=float, help="Doi toc do phat cua camera truoc khi phat (demo)")
    p.add_argument("--list", action="store_true", help="Liet ke video su co san sang")
    p.add_argument("--url", default="http://localhost:8000")
    p.add_argument("--password", default="")
    args = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    api = Api(args.url)
    api.token = api.call("POST", "/login", {"password": _password(args.password)})["token"]

    if args.list or not (args.camera_id and args.recording_id):
        for r in api.call("GET", "/recordings"):
            if r["kind"] == "incident":
                print(f"  {r['recording_id']}  {r['camera_id']}  {r['status']:10s} {r['duration_seconds'] or 0:6.1f}s  {r['file_name']}")
        if not args.list:
            print("\nCach dung: play_incident.py <CAMERA_ID> <RECORDING_ID> [--at ISO] [--replace]")
        return

    if args.speed:
        r = api.call("POST", f"/cameras/{args.camera_id}/speed", {"speed": args.speed})
        print(f"{args.camera_id}: toc do x{r['speed']}")
    if not args.at:
        pv = api.call("POST", "/schedules/preview", {"camera_id": args.camera_id})
        if pv["busy"] and not args.replace:
            print(f"{args.camera_id} dang ban toi {pv['busy_until']} -> xep sau (dung --replace de phat ngay)")
    res = api.call("POST", "/schedules", {"camera_id": args.camera_id, "recording_id": args.recording_id,
                                          "start_at": args.at, "mode": "replace" if args.replace else "queue"})
    s = res["schedule"]
    print(f"Da tao lich {res['schedule_id']}: {args.camera_id} phat {args.recording_id} luc {s['start_at']} "
          f"({'thay the ngay' if args.replace else 'hen gio' if args.at else 'phat ngay / xep sau'})")


if __name__ == "__main__":
    main()
