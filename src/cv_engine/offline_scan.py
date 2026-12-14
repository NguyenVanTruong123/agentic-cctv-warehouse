"""
Module offline_scan (Task 12): quet NHANH 1 video (khong cho theo gio that) bang DUNG detector + tracker
cua camera ao -> nap su kien vao DB. Thay the luong quet cu (video_scanner.py, scan_cam02_obstruction.py)
vot gan cung ngay gio / ma su kien.

  - Cung CameraAnalyzer (vung + luat trong cameras.json) va CameraEventTracker (chong nhieu, leo thang,
    gap_seconds, ma EVT-YYYYMMDD-NNN khong trung, anh bang chung, recording_id) -> 1 cach tao su kien duy nhat.
  - Gio su kien = `start_at` + giay video (mac dinh start_at = bay gio).

Dung tu dong lenh: scripts/scan_recording.py
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, Optional

import cv2

from src.cv_engine.detectors import CameraAnalyzer
from src.cv_engine.event_tracker import CameraEventTracker

logger = logging.getLogger("cv_engine.offline_scan")


def scan_recording(
    recording: Dict[str, Any],
    camera_cfg: Dict[str, Any],
    db,
    start_at: Optional[datetime] = None,
    evidence_dir: str = "storage/evidence",
    analyzer: Optional[CameraAnalyzer] = None,
    file_path: Optional[str] = None,
    publisher: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> List[Dict[str, Any]]:
    """Quet het video `recording` -> ghi su kien vao DB. Tra danh sach alert EVENT_ENDED (moi su kien 1 dong)."""
    start_at = start_at or datetime.now().replace(microsecond=0)
    analyzer = analyzer or CameraAnalyzer(camera_cfg)
    alerts: List[Dict[str, Any]] = []

    def collect(alert: Dict[str, Any]) -> None:
        alerts.append(alert)
        if publisher:
            publisher(alert)

    tracker = CameraEventTracker(analyzer, camera_cfg, db=db, evidence_dir=evidence_dir, publisher=collect)
    path = file_path or recording["file_path"]
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise IOError(f"Khong mo duoc video {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    step = 1.0 / float(camera_cfg.get("fps_sample_rate") or 1)
    second = 0.0
    frames = 0
    try:
        while second * fps < total:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(second * fps))
            ok, frame = cap.read()
            if not ok:
                break
            analysis = analyzer.analyze(frame)
            tracker.process(analysis, frame, round(second, 3), start_at + timedelta(seconds=second),
                            recording["recording_id"])
            frames += 1
            second += step
    finally:
        cap.release()
        tracker.close("hết video quét")
    ended = [a for a in alerts if a["type"] == "EVENT_ENDED"]
    logger.info("Quet %s (%s): %d frame, %d su kien", recording["recording_id"], path, frames, len(ended))
    return ended
