"""
Script build_timelines.py (Task 6 - che do replay cho may yeu):
Chay YOLO TRUOC 1 lan tren moi video (nen + su co, da 'ready') cua camera, luu ket qua theo tung giay ra
storage/timelines/<camera_id>.json. Camera co "detector_mode": "replay" (sua o trang quan tri / cameras.json)
se doc file nay thay cho goi YOLO -> gan nhu khong ton CPU, ket qua giong nhau moi lan demo.

Chay lai moi khi: them / doi video, doi vung nguy hiem hoac luat cua camera.

    .venv\\Scripts\\python.exe scripts\\build_timelines.py              # moi camera
    .venv\\Scripts\\python.exe scripts\\build_timelines.py CAM-02       # 1 camera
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

from src.cv_engine.detectors import load_cameras_config  # noqa: E402
from src.cv_engine.replay import build_timeline  # noqa: E402
from src.database.db_manager import db_manager  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description="Tinh san ket qua YOLO cho che do replay")
    p.add_argument("cameras", nargs="*", help="Ma camera (bo trong = tat ca)")
    args = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.WARNING)
    for cfg in load_cameras_config():
        if args.cameras and cfg["camera_id"] not in args.cameras:
            continue
        recs = db_manager.get_recordings(camera_id=cfg["camera_id"], status="ready")
        if not recs:
            print(f"{cfg['camera_id']}: chua co video - bo qua")
            continue
        t0 = time.monotonic()
        out = build_timeline(cfg, recs, resolve_path=lambda fp: PROJECT_ROOT / fp)
        mode = cfg.get("detector_mode", "live")
        print(f"{cfg['camera_id']}: {len(recs)} video -> {out.relative_to(PROJECT_ROOT)} ({time.monotonic() - t0:.1f}s)"
              f"{'' if mode == 'replay' else '  [camera dang o che do live - doi sang replay o trang quan tri de dung]'}")


if __name__ == "__main__":
    main()
