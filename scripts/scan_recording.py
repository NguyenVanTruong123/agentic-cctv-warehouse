"""
Script scan_recording.py (Task 12): quet nhanh video trong thu vien bang detector + tracker cua camera ao,
nap su kien vao DB (dung chung 1 cach tao su kien voi camera ao). Thay cho cac script quet cu.

Cach chay (tai thu muc goc repo):
    # Quet 1 video, gio su kien tinh tu bay gio
    .venv\\Scripts\\python.exe scripts\\scan_recording.py REC-0005
    # Quet moi video su co cua CAM-02, gio bat dau 21/11 10:30 (VD nap du lieu mau cho 1 ngay)
    .venv\\Scripts\\python.exe scripts\\scan_recording.py --camera CAM-02 --start 2026-11-21T10:30:00
    # Ghi vao DB tam de thu
    .venv\\Scripts\\python.exe scripts\\scan_recording.py REC-0005 --db storage/temp/thu.db
"""

import argparse
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.cv_engine.detectors import get_camera_config  # noqa: E402
from src.cv_engine.offline_scan import scan_recording  # noqa: E402


def main() -> None:
    p = argparse.ArgumentParser(description="Quet nhanh video -> su kien (detector + tracker cua camera ao)")
    p.add_argument("recordings", nargs="*", help="Ma video, VD REC-0005")
    p.add_argument("--camera", help="Quet moi video su co (ready) cua camera nay")
    p.add_argument("--start", help="Gio that ung voi giay 0 cua video (ISO). Mac dinh: bay gio")
    p.add_argument("--db", help="Duong dan DB (mac dinh: DB that)")
    p.add_argument("--evidence-dir", default="storage/evidence")
    args = p.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(message)s")

    from src.database.db_manager import DatabaseManager, db_manager
    db = DatabaseManager(db_path=args.db) if args.db else db_manager
    recs = [db.get_recording(r) for r in args.recordings]
    if any(r is None for r in recs):
        sys.exit(f"Khong tim thay video: {[a for a, r in zip(args.recordings, recs) if r is None]}")
    if args.camera:
        recs += [r for r in db.get_recordings(camera_id=args.camera, kind="incident", status="ready")]
    if not recs:
        sys.exit("Chua chon video nao (truyen REC-xxxx hoac --camera CAM-xx)")
    start = datetime.fromisoformat(args.start) if args.start else datetime.now().replace(microsecond=0)

    for rec in recs:
        cfg = get_camera_config(rec["camera_id"])
        print(f"Quet {rec['recording_id']} ({rec['camera_id']}) {rec['file_path']} – giây 0 = {start:%Y-%m-%d %H:%M:%S}")
        for a in scan_recording(rec, cfg, db, start_at=start, evidence_dir=args.evidence_dir,
                                file_path=str(PROJECT_ROOT / rec["file_path"])):
            print(f"  + {a['event_id']} {a['violation_type']} {a['severity']} giây {a['start_second']} "
                  f"({a['duration_seconds']}s) -> {a['evidence_image']}")


if __name__ == "__main__":
    main()
