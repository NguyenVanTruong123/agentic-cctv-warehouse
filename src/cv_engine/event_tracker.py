"""
Module event_tracker (Task 3 + 11.2 - Camera ao):
Theo doi PHIEN SU KIEN realtime. May trang thai cho TUNG (vung, luat) cua tung camera:

    Khong co su kien --(vi pham >= 2 frame lien tiep)--> ONGOING   (tao event moi, EVENT_STARTED)
    ONGOING --(van con vi pham)--> cap nhat end_second, duration, anh bang chung (EVENT_UPDATED ~5s/lan)
    ONGOING --(keo dai >= escalate_after_seconds)--> EVENT_ESCALATED (chi 1 lan)
    ONGOING --(sach lien tuc >= gap_seconds)--> ENDED                (EVENT_ENDED)
    close() khi camera dung / tat server dang ONGOING --> ENDED ngay (ghi chu "camera dung")

Quy uoc:
  - Thoi luong & nguong dem theo GIAY VIDEO (cong don qua cac lan doi nguon / lap video), khong theo
    giay that -> demo speed=5 thi leo thang cung toi nhanh gap 5.
  - date / start_timestamp / end_timestamp la GIO THAT (wall_time).
  - Ma su kien EVT-YYYYMMDD-NNN: NNN = so lon nhat dang co trong DB cua ngay do + 1, buoc "lay so +
    insert" nam trong 1 khoa dung chung -> nhieu camera tao su kien cung luc khong trung ma.
  - Ghi DB khi: tao moi, ~5s cap nhat 1 lan, ESCALATED, ENDED (khong ghi moi frame).
  - Moi lan doi trang thai tra ve 1 alert (dict) dung hop dong cua alert_bus (Task 4) va goi `publisher`.

Phan cap canh bao (11.2): muc do / nguong leo thang / popup / am bao lay theo loai vi pham trong
config/violations.json (ViolationPolicy). Thu tu uu tien nguong leo thang:
    luat (rule) > camera (escalate_after_seconds khac null) > violations.json > mac dinh theo muc do.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import cv2
import numpy as np

from src.cv_engine.detectors import CameraAnalyzer, Detection, FrameAnalysis, Rule

logger = logging.getLogger("cv_engine.event_tracker")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# 11.2 - gia tri mac dinh theo muc do (dung khi violations.json thieu truong)
SEVERITY_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "CRITICAL": {"escalate_after_seconds": 30, "popup": True, "sound": "repeat"},
    "HIGH": {"escalate_after_seconds": 120, "popup": True, "sound": "once"},
    "MEDIUM": {"escalate_after_seconds": 300, "popup": False, "sound": "none"},
    "LOW": {"escalate_after_seconds": None, "popup": False, "sound": "none"},
}
DEFAULT_GAP_SECONDS = 5
MIN_CONSECUTIVE = 2          # chong nhieu: chi mo su kien khi thay vi pham >= 2 frame lien tiep
UPDATE_EVERY_SECONDS = 5     # ghi DB / gui EVENT_UPDATED toi da ~5s video 1 lan
MAX_CLOCK_JUMP = 10          # buoc nhay giay video lon hon -> coi la doi nguon, chi cong 1 nhip

# Khoa dung chung cho "lay so lon nhat + insert" ma su kien (moi camera / thread)
_EVENT_ID_LOCK = threading.Lock()


# =============================================================== 11.2 chinh sach
class ViolationPolicy:
    """Tra thong tin loai vi pham (ten, muc do, mau, nguong leo thang, popup, am bao)."""

    def __init__(self, violations: Optional[List[Dict[str, Any]]] = None, path: str = "config/violations.json"):
        if violations is None:
            full = path if os.path.isabs(path) else str(PROJECT_ROOT / path)
            violations = []
            if os.path.exists(full):
                with open(full, "r", encoding="utf-8") as f:
                    violations = json.load(f).get("violation_types", [])
        self._by_type = {v["violation_type"]: v for v in violations}

    def info(self, violation_type: str, severity_override: Optional[str] = None,
             fallback_severity: Optional[str] = None) -> Dict[str, Any]:
        """Thong tin day du cho 1 loai vi pham (da dien gia tri mac dinh theo muc do)."""
        v = self._by_type.get(violation_type, {})
        severity = (severity_override or v.get("severity") or fallback_severity or "HIGH").upper()
        defaults = SEVERITY_DEFAULTS.get(severity, SEVERITY_DEFAULTS["HIGH"])
        return {
            "violation_type": violation_type,
            "name": v.get("name", violation_type),
            "severity": severity,
            "color_code": v.get("color_code", "#EF4444"),
            # Muc do bi ghi de -> nguong/popup/am bao theo muc do moi, khong theo violations.json
            "escalate_after_seconds": (defaults["escalate_after_seconds"] if severity_override
                                       else v.get("escalate_after_seconds", defaults["escalate_after_seconds"])),
            "popup": defaults["popup"] if severity_override else v.get("popup", defaults["popup"]),
            "sound": defaults["sound"] if severity_override else v.get("sound", defaults["sound"]),
        }


# ============================================================ anh bang chung
def draw_evidence(frame: np.ndarray, polygon: np.ndarray, detections: List[Detection], event_id: str,
                  label: str, timestamp: str, severity: str) -> np.ndarray:
    """Ve vung nguy hiem do mo + hop do + nhan + banner (cung phong cach video_scanner._draw_annotations)."""
    out = frame.copy()
    overlay = out.copy()
    cv2.fillPoly(overlay, [polygon], (0, 0, 255))
    cv2.addWeighted(overlay, 0.3, out, 0.7, 0, out)
    cv2.polylines(out, [polygon], isClosed=True, color=(0, 0, 255), thickness=3)
    for d in detections:
        x1, y1, x2, y2 = d.bbox
        cv2.rectangle(out, (x1, y1), (x2, y2), (0, 0, 255), 3)
        text = f"{d.class_name.upper()} {d.conf * 100:.0f}%"
        cv2.rectangle(out, (x1, max(0, y1 - 26)), (x1 + 12 * len(text) + 10, max(0, y1)), (0, 0, 200), -1)
        cv2.putText(out, text, (x1 + 5, max(0, y1) - 7), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        cv2.circle(out, (int(d.point[0]), int(d.point[1])), 6, (0, 255, 255), -1)
    w = out.shape[1]
    cv2.rectangle(out, (0, 0), (w, 42), (20, 20, 20), -1)
    cv2.putText(out, f"[EVIDENCE] {event_id} | {label} | {timestamp} | {severity}", (14, 28),
                cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2)
    return out


# ================================================================= tracker
@dataclass
class _Event:
    event_id: str
    start_t: float                 # dong ho video (cong don) luc bat dau
    last_hit_t: float
    start_second: float            # giay trong video luc bat dau (de tua khi xem lai)
    recording_id: Optional[str]
    start_wall: datetime
    end_wall: datetime
    escalated: bool = False
    last_saved_t: float = 0.0
    best_area: int = -1
    best_frame: Optional[np.ndarray] = None
    best_dets: List[Detection] = field(default_factory=list)
    evidence_dirty: bool = False
    note: str = ""


class RuleTracker:
    """May trang thai su kien cua 1 (vung, luat) tren 1 camera."""

    def __init__(self, camera_cfg: Dict[str, Any], rule: Rule, info: Dict[str, Any], db,
                 evidence_dir: str, interval: float, gap_seconds: float,
                 escalate_after: Optional[float], min_consecutive: int = MIN_CONSECUTIVE):
        self.camera_id = camera_cfg["camera_id"]
        self.location = camera_cfg.get("location", "")
        self.rule = rule
        self.info = info
        self.db = db
        self.evidence_dir = evidence_dir
        self.interval = interval
        self.gap_seconds = gap_seconds
        self.escalate_after = escalate_after
        self.min_consecutive = min_consecutive
        self.event: Optional[_Event] = None
        self._streak: List[tuple] = []     # cac frame vi pham lien tiep khi chua mo su kien
        self._pending: Optional[tuple] = None   # (dien tich, frame, detections) ro nhat trong chuoi cho

    # ----------------------------------------------------------- tien ich
    def _duration(self, ev: _Event) -> int:
        """Thoi luong (giay video) tinh ca frame dau, giong cach cu: end - start + 1."""
        return int(round(ev.last_hit_t - ev.start_t + self.interval))

    def _alert(self, type_: str, ev: _Event, lifecycle: str) -> Dict[str, Any]:
        return {
            "type": type_,
            "event_id": ev.event_id,
            "camera_id": self.camera_id,
            "zone_id": self.rule.zone_id,
            "violation_type": self.rule.violation_type,
            "violation_name": self.info["name"],
            "severity": self.info["severity"],
            "color_code": self.info["color_code"],
            "popup": self.info["popup"],
            "sound": self.info["sound"],
            "lifecycle_status": lifecycle,
            "duration_seconds": self._duration(ev),
            "evidence_image": self._evidence_rel(ev),
            "recording_id": ev.recording_id,
            "start_second": int(ev.start_second),
            "timestamp": ev.end_wall.isoformat(timespec="seconds"),
        }

    def _evidence_rel(self, ev: _Event) -> str:
        return f"{self.evidence_dir}/{ev.event_id}.jpg".replace("\\", "/")

    def _save_evidence(self, ev: _Event, polygon: np.ndarray) -> None:
        if not ev.evidence_dirty or ev.best_frame is None:
            return
        path = self._evidence_rel(ev)
        full = path if os.path.isabs(path) else str(PROJECT_ROOT / path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        img = draw_evidence(ev.best_frame, polygon, ev.best_dets, ev.event_id, self.info["name"],
                            ev.start_wall.strftime("%Y-%m-%d %H:%M:%S"), self.info["severity"])
        if not cv2.imwrite(full, img):
            logger.error("[%s] Khong ghi duoc anh bang chung %s", self.camera_id, full)
        ev.evidence_dirty = False

    def _record(self, ev: _Event, lifecycle: str) -> Dict[str, Any]:
        duration = self._duration(ev)
        desc = (f"{self.info['name']} tại {self.rule.zone_name} ({self.camera_id}): kéo dài {duration} giây, "
                f"từ {ev.start_wall:%H:%M:%S} đến {ev.end_wall:%H:%M:%S}"
                + (" - đã leo thang cảnh báo" if ev.escalated else "")
                + (" - đang diễn ra" if lifecycle == "ONGOING" else " - đã kết thúc")
                + (f" ({ev.note})" if ev.note else ""))
        return {
            "event_id": ev.event_id,
            "camera_id": self.camera_id,
            "location": self.location,
            "zone_id": self.rule.zone_id,
            "violation_type": self.rule.violation_type,
            "violation_name": self.info["name"],
            "date": ev.start_wall.strftime("%Y-%m-%d"),
            "start_second": int(ev.start_second),
            "end_second": int(round(ev.start_second + ev.last_hit_t - ev.start_t)),
            "duration_seconds": duration,
            "start_timestamp": ev.start_wall.strftime("%H:%M:%S"),
            "end_timestamp": ev.end_wall.strftime("%H:%M:%S"),
            "severity": self.info["severity"],
            "evidence_image": self._evidence_rel(ev),
            "description": desc,
            "status": "UNRESOLVED",          # xu ly vi pham la viec cua quan doc
            "lifecycle_status": lifecycle,
            "recording_id": ev.recording_id,
        }

    def _persist(self, ev: _Event, lifecycle: str, polygon: np.ndarray, t: float) -> None:
        self._save_evidence(ev, polygon)
        try:
            self.db.insert_event(self._record(ev, lifecycle))
        except Exception:
            logger.exception("[%s] Loi ghi su kien %s vao DB", self.camera_id, ev.event_id)
        ev.last_saved_t = t

    def _new_event(self, first: tuple, t: float, wall_time: datetime, polygon: np.ndarray) -> _Event:
        """Tao su kien: ma = so lon nhat trong DB cua ngay + 1. Lay so va insert trong CUNG 1 khoa
        dung chung -> camera khac tao su kien cung luc se thay so nay, khong bi trung."""
        first_t, first_vs, first_wall, first_rec = first
        date_compact = first_wall.strftime("%Y%m%d")
        with _EVENT_ID_LOCK:
            seq = self.db.get_max_event_seq(date_compact) + 1
            ev = _Event(event_id=f"EVT-{date_compact}-{seq:03d}", start_t=first_t, last_hit_t=t,
                        start_second=first_vs, recording_id=first_rec, start_wall=first_wall, end_wall=wall_time)
            if self._pending is not None:
                ev.best_area, ev.best_frame, ev.best_dets = self._pending
                ev.evidence_dirty = True
            self.event = ev
            self._persist(ev, "ONGOING", polygon, t)
        self._pending = None
        return ev

    def _consider_evidence(self, ev: _Event, frame: np.ndarray, dets: List[Detection]) -> None:
        area = max((d.area for d in dets), default=0)
        if area > ev.best_area:                 # giu frame co vat can / nguoi lon nhat (ro nhat)
            ev.best_area, ev.best_frame, ev.best_dets = area, frame.copy(), list(dets)
            ev.evidence_dirty = True

    # ------------------------------------------------------------- xu ly
    def update(self, dets: List[Detection], t: float, video_second: float, wall_time: datetime,
               frame: np.ndarray, recording_id: Optional[str], polygon: np.ndarray) -> List[Dict[str, Any]]:
        """Nhan ket qua 1 frame. Tra danh sach alert phat sinh (co the rong)."""
        alerts: List[Dict[str, Any]] = []
        ev = self.event

        if ev is None:
            if not dets:
                self._streak.clear()          # chuoi bi ngat -> dem lai (chong YOLO nhay 1 frame)
                self._pending = None
                return alerts
            self._streak.append((t, video_second, wall_time, recording_id))
            area = max(d.area for d in dets)
            if self._pending is None or area > self._pending[0]:
                self._pending = (area, frame.copy(), list(dets))   # frame ro nhat trong chuoi cho
            if len(self._streak) < self.min_consecutive:
                return alerts
            first = self._streak[0]
            self._streak.clear()
            ev = self._new_event(first, t, wall_time, polygon)
            logger.info("[%s] BAT DAU %s %s (%s) tai giay %s", self.camera_id, ev.event_id,
                        self.rule.violation_type, self.info["severity"], int(ev.start_second))
            alerts.append(self._alert("EVENT_STARTED", ev, "ONGOING"))
            alerts.extend(self._check_escalate(ev, t, polygon))
            return alerts

        # Dang co su kien ONGOING
        if dets:
            ev.last_hit_t = t
            ev.end_wall = wall_time
            self._consider_evidence(ev, frame, dets)
            esc = self._check_escalate(ev, t, polygon)
            alerts.extend(esc)
            if not esc and t - ev.last_saved_t >= UPDATE_EVERY_SECONDS:
                self._persist(ev, "ONGOING", polygon, t)
                alerts.append(self._alert("EVENT_UPDATED", ev, "ONGOING"))
            return alerts

        if t - ev.last_hit_t >= self.gap_seconds:
            alerts.append(self._end(ev, polygon, t))
        return alerts

    def _check_escalate(self, ev: _Event, t: float, polygon: np.ndarray) -> List[Dict[str, Any]]:
        if ev.escalated or self.escalate_after is None:
            return []
        if self._duration(ev) < self.escalate_after:
            return []
        ev.escalated = True
        self._persist(ev, "ONGOING", polygon, t)
        logger.warning("[%s] LEO THANG %s sau %ss (nguong %ss)", self.camera_id, ev.event_id,
                       self._duration(ev), self.escalate_after)
        return [self._alert("EVENT_ESCALATED", ev, "ONGOING")]

    def _end(self, ev: _Event, polygon: np.ndarray, t: float) -> Dict[str, Any]:
        self._persist(ev, "ENDED", polygon, t)
        self.event = None
        self._streak.clear()
        self._pending = None
        logger.info("[%s] KET THUC %s, keo dai %ss%s", self.camera_id, ev.event_id, self._duration(ev),
                    f" ({ev.note})" if ev.note else "")
        return self._alert("EVENT_ENDED", ev, "ENDED")

    def close(self, polygon: np.ndarray, t: float, note: str = "camera dừng") -> List[Dict[str, Any]]:
        """Camera dung khi dang co su kien -> chot ENDED ngay, khong de treo ONGOING."""
        self._streak.clear()
        if self.event is None:
            return []
        self.event.note = note
        return [self._end(self.event, polygon, t)]


class CameraEventTracker:
    """Gom cac RuleTracker cua 1 camera; giu dong ho video cong don qua doi nguon / lap video."""

    def __init__(self, analyzer: CameraAnalyzer, camera_cfg: Dict[str, Any], db=None,
                 policy: Optional[ViolationPolicy] = None, evidence_dir: str = "storage/evidence",
                 publisher: Optional[Callable[[Dict[str, Any]], None]] = None):
        if db is None:
            from src.database.db_manager import db_manager as db
        self.analyzer = analyzer
        self.camera_id = camera_cfg["camera_id"]
        self.db = db
        self.publisher = publisher
        self.policy = policy or ViolationPolicy()
        self.interval = 1.0 / float(camera_cfg.get("fps_sample_rate") or 1)
        gap = camera_cfg.get("gap_seconds")
        gap = DEFAULT_GAP_SECONDS if gap is None else gap
        cam_escalate = camera_cfg.get("escalate_after_seconds")
        zone_severity = {z.zone_id: z.severity for z in analyzer.zones}

        self.trackers: Dict[str, RuleTracker] = {}
        cam_severity = camera_cfg.get("severity") or None      # quan tri ghi de muc do cho ca camera (8.4)
        for rule in analyzer.rules:
            info = self.policy.info(rule.violation_type, rule.severity or cam_severity, zone_severity.get(rule.zone_id))
            escalate = cam_escalate if cam_escalate is not None else info["escalate_after_seconds"]
            self.trackers[rule.key] = RuleTracker(camera_cfg, rule, info, db, evidence_dir,
                                                  self.interval, gap, escalate)
        self.clock = 0.0                      # giay video cong don
        self._last_vs: Optional[float] = None
        self._last_size = (camera_cfg.get("frame_size") or [0, 0])

    def _advance(self, video_second: float) -> float:
        if self._last_vs is not None:
            delta = video_second - self._last_vs
            # lap video / doi nguon (giay lui ve 0) hoac nhay qua xa -> chi cong 1 nhip
            self.clock += delta if 0 < delta <= MAX_CLOCK_JUMP else self.interval
        self._last_vs = video_second
        return self.clock

    def process(self, analysis: FrameAnalysis, frame: np.ndarray, video_second: float,
                wall_time: Optional[datetime] = None, recording_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Nhan ket qua phan tich 1 frame -> cap nhat moi tracker -> tra (va phat) alert."""
        wall_time = wall_time or datetime.now()
        t = self._advance(video_second)
        polygons = self.analyzer.polygons_for(analysis.frame_width, analysis.frame_height)
        self._last_size = (analysis.frame_width, analysis.frame_height)
        alerts: List[Dict[str, Any]] = []
        for key, tracker in self.trackers.items():
            alerts.extend(tracker.update(analysis.violations.get(key, []), t, video_second, wall_time,
                                         frame, recording_id, polygons[tracker.rule.zone_id]))
        self._publish(alerts)
        return alerts

    def close(self, note: str = "camera dừng") -> List[Dict[str, Any]]:
        """Goi khi camera stop() / server tat: chot moi su kien ONGOING thanh ENDED."""
        polygons = self.analyzer.polygons_for(*self._last_size) if all(self._last_size) else \
            {z.zone_id: z.polygon for z in self.analyzer.zones}
        alerts: List[Dict[str, Any]] = []
        for tracker in self.trackers.values():
            alerts.extend(tracker.close(polygons[tracker.rule.zone_id], self.clock, note))
        self._publish(alerts)
        return alerts

    def ongoing_event_ids(self) -> List[str]:
        return [t.event.event_id for t in self.trackers.values() if t.event is not None]

    def _publish(self, alerts: List[Dict[str, Any]]) -> None:
        if self.publisher is None:
            return
        for a in alerts:
            try:
                self.publisher(a)
            except Exception:   # loi phat canh bao khong duoc lam dung camera
                logger.exception("[%s] Loi phat alert %s", self.camera_id, a.get("type"))
