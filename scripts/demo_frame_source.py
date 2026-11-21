"""
Script demo_frame_source.py (Task 1 - Camera ao):
Chay thu FrameSource, in moi frame 1 dong:  CAM-02 | giay 12 | 14:30:05

Cach chay (tai thu muc goc repo):
    # Video nen cua CAM-02 (lay tu bang recordings), lap vo han, Ctrl+C de dung
    .venv\\Scripts\\python.exe scripts\\demo_frame_source.py CAM-02
    # Video su co REC-0005, phat 1 lan, nhanh gap 5
    .venv\\Scripts\\python.exe scripts\\demo_frame_source.py CAM-02 --recording REC-0005 --speed 5
    # File bat ky / webcam / RTSP
    .venv\\Scripts\\python.exe scripts\\demo_frame_source.py CAM-02 --source data/videos/cam02_idle.mp4 --no-loop
    .venv\\Scripts\\python.exe scripts\\demo_frame_source.py WEBCAM --source 0 --max-seconds 10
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

from src.cv_engine.frame_source import FrameSource  # noqa: E402


def resolve_source(args) -> tuple:
    """Tra (source, loop). Uu tien --source, roi --recording, cuoi cung video nen cua camera."""
    if args.source is not None:
        return args.source, not args.no_loop
    from src.database.db_manager import db_manager
    if args.recording:
        rec = db_manager.get_recording(args.recording)
        if not rec:
            sys.exit(f"Khong tim thay {args.recording} trong bang recordings")
        return rec["file_path"], rec["kind"] == "idle" and not args.no_loop
    rec = db_manager.get_idle_recording(args.camera_id)
    if not rec:
        sys.exit(f"{args.camera_id} chua co video nen - chay scripts/seed_recordings.py truoc")
    return rec["file_path"], not args.no_loop


def main() -> None:
    p = argparse.ArgumentParser(description="Chay thu nguon video theo thoi gian thuc")
    p.add_argument("camera_id", help="VD: CAM-02 (chi de lay video nen / hien thi)")
    p.add_argument("--recording", help="Ma video trong bang recordings, VD REC-0005")
    p.add_argument("--source", help="Duong dan mp4, rtsp://... hoac 0 (webcam)")
    p.add_argument("--speed", type=float, default=1.0)
    p.add_argument("--fps", type=float, default=1.0, help="So frame lay moi giay video")
    p.add_argument("--no-loop", action="store_true", help="Phat 1 lan roi dung")
    p.add_argument("--max-seconds", type=float, help="Tu dung sau N giay that")
    p.add_argument("--work", type=float, default=0.0, help="Gia lap thoi gian xu ly moi frame (giay)")
    args = p.parse_args()

    # Console Windows mac dinh cp1252 -> in tieng Viet co dau bi loi
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    source, loop = resolve_source(args)
    src = FrameSource(source, fps_sample_rate=args.fps, loop=loop, speed=args.speed, name=args.camera_id)
    if not src.live:
        print(f"Nguon: {source} | {src.duration:.1f}s | loop={loop} | x{args.speed} "
              f"-> du kien {src.duration / args.speed:.1f}s that moi luot")

    t0 = time.monotonic()
    count = 0
    try:
        for fd in src:
            count += 1
            print(f"{args.camera_id} | giây {fd.video_second:>5.0f} | {fd.wall_time:%H:%M:%S} "
                  f"| lần {fd.loop_index} | +{time.monotonic() - t0:6.2f}s")
            if args.work:
                time.sleep(args.work)
            if args.max_seconds and time.monotonic() - t0 >= args.max_seconds:
                break
    except KeyboardInterrupt:
        print("Ctrl+C -> dung")
    finally:
        src.close()
    print(f"Tong: {count} frame trong {time.monotonic() - t0:.2f}s that, bo qua {src.skipped_frames} frame")


if __name__ == "__main__":
    main()
