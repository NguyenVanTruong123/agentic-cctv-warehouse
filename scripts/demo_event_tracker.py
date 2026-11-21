"""
Script demo_event_tracker.py (Task 3 + 4 - Camera ao):
Chay thu tron chuoi  FrameSource -> CameraAnalyzer (YOLO) -> CameraEventTracker -> alert_bus
cho 1 camera, phat lan luot cac video (gia lap camera: nen -> su co -> nen).
Moi alert di qua alert_bus; 1 listener `print` (cung cach phan Agent se cam vao) in ra man hinh.

Cach chay (tai thu muc goc repo):
    # CAM-02: video nen -> video su co REC-0005 -> nen 10s, nhanh gap 4, ghi vao DB tam
    .venv\\Scripts\\python.exe scripts\\demo_event_tracker.py CAM-02 REC-0002 REC-0005 REC-0002:10 --speed 4 --db storage/temp/demo.db

  - Moi doi so video: REC-xxxx (phat het) hoac REC-xxxx:N (chi phat N giay dau).
  - --db: duong dan DB. Bo trong = dung DB that storage/cctv_warehouse.db (su kien se hien tren web/Agent).
  - --all-detections: in moi tin DETECTIONS (mac dinh chi in tom tat khi so hop trong vung thay doi).
"""

import argparse
import logging
import os
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.cv_engine.detectors import CameraAnalyzer, get_camera_config  # noqa: E402
from src.cv_engine.event_tracker import CameraEventTracker  # noqa: E402
from src.cv_engine.frame_source import FrameSource  # noqa: E402
from src.services import alert_bus  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description="Chay thu FrameSource -> Detector -> EventTracker -> alert_bus")
    p.add_argument("camera_id")
    p.add_argument("videos", nargs="+", help="REC-xxxx hoac REC-xxxx:N (N giay dau)")
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--db", help="Duong dan DB (mac dinh: DB that)")
    p.add_argument("--evidence-dir", default="storage/evidence")
    p.add_argument("--all-detections", action="store_true")
    args = p.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")

    from src.database.db_manager import DatabaseManager, db_manager
    db = db_manager
    if args.db:
        os.makedirs(os.path.dirname(os.path.abspath(args.db)), exist_ok=True)
        db = DatabaseManager(db_path=args.db)

    cam = get_camera_config(args.camera_id)
    analyzer = CameraAnalyzer(cam)
    analyzer.analyze(__import__("numpy").zeros((cam["frame_size"][1], cam["frame_size"][0], 3), "uint8"))  # khoi dong model
    t0 = time.monotonic()
    last_inside = {"n": None}

    # ---- listener print: dung y cach phan Agent dang ky nhan alert ----
    def show(alert):
        typ = alert["type"]
        if typ == "DETECTIONS":
            inside = sum(b["inside_zone"] for b in alert["boxes"])
            if not args.all_detections and inside == last_inside["n"]:
                return
            last_inside["n"] = inside
            info = f"giây {alert['video_second']:.0f}: {len(alert['boxes'])} hộp, {inside} trong vùng"
        elif typ == "SOURCE_CHANGED":
            info = f"{alert['recording_id']} ({alert['mode']}) {alert['url']}"
        else:
            info = (f"{alert.get('event_id', '')} {alert.get('violation_type', '')} {alert.get('severity', '')} "
                    f"{alert.get('duration_seconds', '')}s")
        print(f"  +{time.monotonic() - t0:6.1f}s  {typ:16s} {info}")

    alert_bus.add_listener(show)
    tracker = CameraEventTracker(analyzer, cam, db=db, evidence_dir=args.evidence_dir,
                                 publisher=alert_bus.publish_alert)
    throttle = alert_bus.DetectionsThrottle(args.camera_id)
    frames = 0
    try:
        for item in args.videos:
            rec_id, _, limit = item.partition(":")
            rec = db.get_recording(rec_id) or db_manager.get_recording(rec_id)
            if not rec:
                sys.exit(f"Khong tim thay {rec_id}")
            alert_bus.publish_alert(alert_bus.source_changed(args.camera_id, rec_id, rec["file_path"], rec["kind"]))
            src = FrameSource(rec["file_path"], fps_sample_rate=cam.get("fps_sample_rate", 1),
                              loop=False, speed=args.speed, name=args.camera_id)
            for fd in src:
                if limit and fd.video_second >= float(limit):
                    break
                analysis = analyzer.analyze(fd.frame)
                det = throttle.make(analysis.boxes, fd.video_second, analysis.frame_width, analysis.frame_height)
                if det:
                    alert_bus.publish_alert(det)
                tracker.process(analysis, fd.frame, fd.video_second, fd.wall_time, rec_id)
                frames += 1
            src.close()
            if src.skipped_frames:
                print(f"           (bo qua {src.skipped_frames} frame do xu ly cham)")
    except KeyboardInterrupt:
        print("Ctrl+C")
    finally:
        tracker.close()
        alert_bus.get_bus().flush()
        print(f"[+{time.monotonic() - t0:6.1f}s] Dung camera. Tong {frames} frame, "
              f"{alert_bus.get_bus().published} tin da phat qua alert_bus")
    for ev in db.query_events(camera_id=args.camera_id, limit=10):
        if ev["date"] == time.strftime("%Y-%m-%d"):
            print(f"  DB: {ev['event_id']} {ev['lifecycle_status']:7s} {ev['recording_id']} giay {ev['start_second']}"
                  f"-{ev['end_second']} ({ev['duration_seconds']}s)")


if __name__ == "__main__":
    main()
