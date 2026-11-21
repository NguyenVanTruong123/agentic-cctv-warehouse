"""
Module replay (Task 6 - che do demo cho may yeu): `"detector_mode": "replay"` trong cameras.json.

  - build_timeline(): chay YOLO TRUOC 1 lan tren moi video (nen + su co) cua camera, luu ket qua theo tung
    giay ra storage/timelines/<camera_id>.json  (scripts/build_timelines.py).
  - ReplayAnalyzer: luc demo doc file nay thay cho goi YOLO -> gan nhu khong ton CPU, ket qua GIONG NHAU
    moi lan chay. Cung giao dien voi CameraAnalyzer (zones, rules, polygons_for, analyze) + analyze_at().
  - Thieu timeline cho video / giay nao -> coi nhu khong co doi tuong (ghi canh bao 1 lan).
  - Doi vung / luat sau khi build -> canh bao "timeline cu", can chay lai build_timelines.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
import numpy as np

from src.cv_engine.detectors import BaseDetector, CameraAnalyzer, Detection, FrameAnalysis

logger = logging.getLogger("cv_engine.replay")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
TIMELINE_DIR = PROJECT_ROOT / "storage" / "timelines"


def config_hash(camera_cfg: Dict[str, Any]) -> str:
    """Dau van tay cua vung + luat + frame_size: doi cau hinh -> timeline cu khong con dung."""
    key = {k: camera_cfg.get(k) for k in ("danger_zones", "frame_size", "detector", "obstacle_model",
                                          "violation_type", "fps_sample_rate")}
    return hashlib.sha1(json.dumps(key, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def timeline_path(camera_id: str, directory: Optional[Path] = None) -> Path:
    return (directory or TIMELINE_DIR) / f"{camera_id}.json"


def _sec_key(second: float) -> str:
    return f"{round(float(second), 3):g}"


# ======================================================================= build
def build_timeline(camera_cfg: Dict[str, Any], recordings: List[Dict[str, Any]],
                   analyzer: Optional[CameraAnalyzer] = None, directory: Optional[Path] = None,
                   resolve_path=None) -> Path:
    """Chay detector tren moi giay lay mau cua tung video -> ghi timeline JSON. Tra duong dan file."""
    analyzer = analyzer or CameraAnalyzer(camera_cfg)
    step = 1.0 / float(camera_cfg.get("fps_sample_rate") or 1)
    data: Dict[str, Any] = {"camera_id": camera_cfg["camera_id"], "built_at": datetime.now().isoformat(timespec="seconds"),
                            "config_hash": config_hash(camera_cfg), "fps_sample_rate": camera_cfg.get("fps_sample_rate", 1),
                            "recordings": {}}
    for rec in recordings:
        path = resolve_path(rec["file_path"]) if resolve_path else rec["file_path"]
        cap = cv2.VideoCapture(str(path))
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        frames: Dict[str, Any] = {}
        second = 0.0
        while second * fps < total:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(second * fps))
            ok, frame = cap.read()
            if not ok:
                break
            res = analyzer.analyze(frame)
            entry = {"w": res.frame_width, "h": res.frame_height,
                     "v": {k: [d.to_dict() for d in dets] for k, dets in res.violations.items() if dets},
                     "b": res.boxes}
            frames[_sec_key(second)] = entry
            second += step
        cap.release()
        data["recordings"][rec["recording_id"]] = {"file_path": rec["file_path"], "frames": frames}
        logger.info("Timeline %s / %s: %d giay", camera_cfg["camera_id"], rec["recording_id"], len(frames))
    out = timeline_path(camera_cfg["camera_id"], directory)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, out)
    return out


# ====================================================================== replay
class _NullDetector(BaseDetector):
    """Detector rong: ReplayAnalyzer khong can load YOLO."""

    def __init__(self):
        super().__init__(model=None)

    def candidates(self, frame):
        return []


class ReplayAnalyzer(CameraAnalyzer):
    """Doc ket qua phat hien tinh san thay cho goi YOLO."""

    replay = True

    def __init__(self, camera_cfg: Dict[str, Any], timeline: Dict[str, Any]):
        from src.cv_engine.detectors import parse_zones
        keys = {r.detector_key for z in parse_zones(camera_cfg) for r in z.rules}
        super().__init__(camera_cfg, detectors={k: _NullDetector() for k in keys})
        self.timeline = timeline
        self._warned: set = set()
        if timeline.get("config_hash") != config_hash(camera_cfg):
            logger.warning("[%s] Timeline replay duoc tao voi vung/luat CU (%s) - chay lai scripts/build_timelines.py",
                           self.camera_id, timeline.get("built_at"))

    def analyze(self, frame: np.ndarray) -> FrameAnalysis:      # khong biet video / giay -> rong
        h, w = frame.shape[:2]
        return FrameAnalysis(w, h, violations={r.key: [] for r in self.rules})

    def analyze_at(self, frame: np.ndarray, recording_id: Optional[str], video_second: float) -> FrameAnalysis:
        h, w = frame.shape[:2]
        rec = self.timeline.get("recordings", {}).get(recording_id or "")
        entry = rec["frames"].get(_sec_key(video_second)) if rec else None
        if entry is None and rec:
            # giay le (fps_sample_rate khac / bo frame) -> lay giay lay mau gan nhat
            near = min(rec["frames"], key=lambda k: abs(float(k) - video_second), default=None)
            if near is not None and abs(float(near) - video_second) <= 1.0:
                entry = rec["frames"][near]
        if entry is None:
            tag = recording_id or "LIVE"
            if tag not in self._warned:
                self._warned.add(tag)
                logger.warning("[%s] Khong co timeline cho %s -> coi nhu khong co doi tuong", self.camera_id, tag)
            return FrameAnalysis(w, h, violations={r.key: [] for r in self.rules})
        violations = {r.key: [] for r in self.rules}
        for key, dets in entry.get("v", {}).items():
            if key in violations:
                violations[key] = [Detection(tuple(d["bbox"]), d["conf"], d["class_name"], tuple(d["point"])) for d in dets]
        return FrameAnalysis(entry.get("w", w), entry.get("h", h), violations=violations, boxes=list(entry.get("b", [])))


def load_timeline(camera_id: str, directory: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    p = timeline_path(camera_id, directory)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        logger.exception("Timeline %s hong", p)
        return None


def make_analyzer(camera_cfg: Dict[str, Any]) -> CameraAnalyzer:
    """Tao bo phan tich theo `detector_mode`: 'replay' (doc timeline) hoac 'live' (YOLO, mac dinh).
    Replay ma chua co timeline -> canh bao va dung YOLO."""
    if camera_cfg.get("detector_mode") == "replay":
        tl = load_timeline(camera_cfg["camera_id"])
        if tl is not None:
            logger.info("[%s] Che do REPLAY (timeline %s)", camera_cfg["camera_id"], tl.get("built_at"))
            return ReplayAnalyzer(camera_cfg, tl)
        logger.warning("[%s] detector_mode=replay nhung chua co %s -> dung YOLO (live). Chay scripts/build_timelines.py",
                       camera_cfg["camera_id"], timeline_path(camera_cfg["camera_id"]))
    return CameraAnalyzer(camera_cfg)
