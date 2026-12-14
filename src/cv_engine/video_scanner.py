"""
DEPRECATED (Task 12 - camera ao): module quet video cu.

Luong cu quet ca file mot lan, gan cung ngay gio va DEM MA SU KIEN TU 001 (quet lai se ghi de su kien cu),
ghi ra storage/events/events.json. Da duoc thay bang:
  - Camera ao chay lien tuc: src/cv_engine/camera_manager.py (FrameSource -> detectors -> event_tracker)
  - Quet nhanh 1 video de nap du lieu: src/cv_engine/offline_scan.py / scripts/scan_recording.py

Module nay chi con la lop vo de code cu `VideoScanner().scan_camera(...)` khong bi hong: no goi sang luong moi
(cung detector + tracker, ma su kien khong trung, chi ghi DB). Khong con 2 cach tao su kien song song.
"""

import logging
import warnings
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

logger = logging.getLogger("cv_engine.video_scanner")
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class VideoScanner:
    """[DEPRECATED] Dung src.cv_engine.offline_scan.scan_recording thay the."""

    def __init__(self, *args, **kwargs):
        warnings.warn("VideoScanner da ngung dung - dung src.cv_engine.offline_scan / scripts/scan_recording.py",
                      DeprecationWarning, stacklevel=2)

    def scan_camera(self, camera_id: str) -> List[Dict[str, Any]]:
        """Quet moi video su co cua camera bang luong moi. Tra danh sach su kien (alert EVENT_ENDED)."""
        from src.cv_engine.detectors import get_camera_config
        from src.cv_engine.offline_scan import scan_recording
        from src.database.db_manager import db_manager

        cfg = get_camera_config(camera_id)
        start = datetime.now().replace(microsecond=0)
        out: List[Dict[str, Any]] = []
        for rec in db_manager.get_recordings(camera_id=camera_id, kind="incident", status="ready"):
            out += scan_recording(rec, cfg, db_manager, start_at=start, file_path=str(PROJECT_ROOT / rec["file_path"]))
        logger.warning("VideoScanner (deprecated) da quet %s bang luong moi: %d su kien", camera_id, len(out))
        return out


if __name__ == "__main__":
    raise SystemExit("video_scanner.py da ngung dung. Dung:  python scripts/scan_recording.py --camera CAM-03")
