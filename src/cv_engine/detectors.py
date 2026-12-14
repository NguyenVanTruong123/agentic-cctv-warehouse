"""
Module detectors (Task 2 + 11.1 + 11.4 - Camera ao):
Bo phat hien vi pham dung chung cho moi camera.

  - PersonIntrusionDetector : YOLO lop `person`, diem xet = ban chan (giua canh day hop).
  - ObstacleDetector        : vat can, diem xet = (giua hop, y1 + 0.65*h), bo hop nho hon 40px.
        model="pallet" (mac dinh, theo 11.4): weights/pallet_forklift_yolo.pt, chi lay lop `pallet`,
                       BO HOP QUA LON (> 5% khung hinh) vi model hay khoanh nham ca khung hinh.
        model="coco"  : yolov8n.pt, cac lop vat can COCO (chair, suitcase...). Dung cho CAM-02 (ghe chan loi).
  - Ca 2 co chung:  detect(frame, polygon=None) -> list[Detection]
        (truyen polygon -> chi tra doi tuong NAM TRONG vung nguy hiem).
  - Model YOLO load 1 LAN cho ca chuong trinh (cache theo duong dan), goi model trong khoa (Lock)
    vi nhieu camera (nhieu thread) dung chung 1 model.

  - CameraAnalyzer (11.1): 1 camera nhieu vung, moi vung nhieu luat {detector, violation_type}.
    Moi loai detector chi chay 1 LAN / frame cho ca camera, roi chia ket qua theo (vung, luat).
    Cau hinh cu (vung chua co `rules`) -> dung `detector` / `violation_type` cua camera.

Vi du:
    analyzer = CameraAnalyzer(camera_cfg)          # 1 phan tu trong config/cameras.json
    result = analyzer.analyze(frame)
    result.violations   # {"ZONE_EMERGENCY_EXIT:EMERGENCY_EXIT_OBSTRUCTION": [Detection, ...], ...}
    result.boxes        # moi doi tuong de web ve khung (kem inside_zone)
"""

from __future__ import annotations

import json
import logging
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import cv2
import numpy as np

logger = logging.getLogger("cv_engine.detectors")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

# Lop vat can co trong tap COCO. "box" KHONG co trong COCO (11.4) -> da bo; thung carton dung model rieng.
COCO_OBSTACLE_CLASSES = ("chair", "couch", "suitcase", "backpack", "bench", "bed")

# Cau hinh san cho tung loai model vat can
OBSTACLE_MODELS: Dict[str, Dict[str, Any]] = {
    "pallet": {
        "weights": "weights/pallet_forklift_yolo.pt",
        "classes": ("pallet",),           # forklift chay trong lan la binh thuong, khong phai vat can
        "max_area_ratio": 0.05,           # model tu train hay khoanh hop khong lo -> bo
    },
    "coco": {
        "weights": "yolov8n.pt",
        "classes": COCO_OBSTACLE_CLASSES,
        "max_area_ratio": None,
    },
}
PERSON_WEIGHTS = "yolov8n.pt"
DEFAULT_CONF = 0.35
MIN_BOX_SIZE = 40


# ============================================================================== du lieu
@dataclass
class Detection:
    bbox: Tuple[int, int, int, int]   # x1, y1, x2, y2 theo do phan giai goc cua frame
    conf: float
    class_name: str
    point: Tuple[int, int]            # diem dung de xet trong / ngoai vung

    @property
    def area(self) -> int:
        x1, y1, x2, y2 = self.bbox
        return max(0, x2 - x1) * max(0, y2 - y1)

    def to_dict(self) -> Dict[str, Any]:
        return {"bbox": list(self.bbox), "conf": round(self.conf, 3),
                "class_name": self.class_name, "point": list(self.point)}


# ============================================================ model dung chung
class SharedModel:
    """1 model YOLO dung chung giua cac thread: moi lan goi deu nam trong khoa."""

    def __init__(self, weights: str):
        from ultralytics import YOLO  # import cham: test khong can YOLO van import duoc module

        path = weights if os.path.isabs(weights) else str(PROJECT_ROOT / weights)
        if not os.path.exists(path):
            raise FileNotFoundError(f"Thieu file model {path} - giai nen cctv_assets.zip (xem SETUP.md)")
        logger.info("Load model YOLO: %s", weights)
        self.weights = weights
        self.model = YOLO(path)
        self.names: Dict[int, str] = self.model.names
        self.lock = threading.Lock()

    def predict(self, frame: np.ndarray, **kwargs) -> List[Tuple[Tuple[int, int, int, int], float, str]]:
        """Tra list (bbox, conf, class_name)."""
        with self.lock:
            result = self.model(frame, verbose=False, **kwargs)[0]
        out = []
        for b in result.boxes:
            x1, y1, x2, y2 = (int(v) for v in b.xyxy[0])
            out.append(((x1, y1, x2, y2), float(b.conf[0]), self.names.get(int(b.cls[0]), "object")))
        return out


_MODEL_CACHE: Dict[str, SharedModel] = {}
_MODEL_CACHE_LOCK = threading.Lock()


def get_model(weights: str) -> SharedModel:
    """Lay model tu cache; chua co thi load (dung 1 lan cho ca chuong trinh)."""
    with _MODEL_CACHE_LOCK:
        if weights not in _MODEL_CACHE:
            _MODEL_CACHE[weights] = SharedModel(weights)
        return _MODEL_CACHE[weights]


# ==================================================================== hinh hoc
def point_in_polygon(polygon: np.ndarray, point: Sequence[float]) -> bool:
    return cv2.pointPolygonTest(polygon, (float(point[0]), float(point[1])), False) >= 0


def scale_polygon(polygon: np.ndarray, from_size: Sequence[int], to_size: Sequence[int]) -> np.ndarray:
    """Quy doi polygon ve theo do phan giai (w, h) goc sang do phan giai frame thuc te."""
    sx = to_size[0] / from_size[0]
    sy = to_size[1] / from_size[1]
    return np.round(polygon.astype(np.float64) * [sx, sy]).astype(np.int32)


# =================================================================== detectors
class BaseDetector:
    kind = "base"

    def __init__(self, model: SharedModel, conf: float = DEFAULT_CONF):
        self.model = model
        self.conf = conf

    def candidates(self, frame: np.ndarray) -> List[Detection]:
        """Moi doi tuong dung loai (chua xet vung)."""
        raise NotImplementedError

    def detect(self, frame: np.ndarray, polygon: Optional[np.ndarray] = None) -> List[Detection]:
        """Doi tuong vi pham. Co polygon -> chi tra doi tuong nam trong vung nguy hiem."""
        found = self.candidates(frame)
        if polygon is None:
            return found
        return [d for d in found if point_in_polygon(polygon, d.point)]


class PersonIntrusionDetector(BaseDetector):
    """Nguoi di bo: xet diem ban chan (giua canh day hop) co nam trong vung khong."""

    kind = "person"

    def __init__(self, model: Optional[SharedModel] = None, conf: float = DEFAULT_CONF):
        super().__init__(model or get_model(PERSON_WEIGHTS), conf)

    def candidates(self, frame: np.ndarray) -> List[Detection]:
        out = []
        for bbox, conf, name in self.model.predict(frame, classes=[0], conf=self.conf):
            x1, y1, x2, y2 = bbox
            out.append(Detection(bbox, conf, name, ((x1 + x2) // 2, y2)))
        return out


class ObstacleDetector(BaseDetector):
    """Vat can: xet diem (giua hop, y1 + 0.65*h) ~ cho vat cham san; bo hop qua nho / qua lon."""

    kind = "obstacle"

    def __init__(
        self,
        model_name: str = "pallet",
        conf: float = DEFAULT_CONF,
        min_size: int = MIN_BOX_SIZE,
        model: Optional[SharedModel] = None,
    ):
        if model_name not in OBSTACLE_MODELS:
            raise ValueError(f"model vat can khong hop le: {model_name!r} (chon: {', '.join(OBSTACLE_MODELS)})")
        preset = OBSTACLE_MODELS[model_name]
        super().__init__(model or get_model(preset["weights"]), conf)
        self.model_name = model_name
        self.classes = set(preset["classes"])
        self.max_area_ratio = preset["max_area_ratio"]
        self.min_size = min_size

    def candidates(self, frame: np.ndarray) -> List[Detection]:
        frame_area = frame.shape[0] * frame.shape[1]
        out = []
        for bbox, conf, name in self.model.predict(frame, conf=self.conf):
            if name not in self.classes:
                continue
            x1, y1, x2, y2 = bbox
            w, h = x2 - x1, y2 - y1
            if w < self.min_size or h < self.min_size:
                continue
            if self.max_area_ratio and w * h > self.max_area_ratio * frame_area:
                continue
            out.append(Detection(bbox, conf, name, ((x1 + x2) // 2, int(y1 + 0.65 * h))))
        return out


class PPEDetector(PersonIntrusionDetector):
    """
    Nguoi KHONG mac ao phan quang (ban don gian): phat hien nguoi, roi xet mau phan quang
    (cam / vang / xanh la chanh: bao hoa cao va sang) tren than ao. Khong can train.
    Han che: ao thuong mau neon se bi coi la ao bao ho; ao phan quang trong toi co the bi bo sot.
    """

    kind = "ppe"
    MIN_HEIGHT = 100        # nguoi qua nho (o xa) khong du pixel de xet mau ao
    VEST_RATIO = 0.08       # >= 8% than ao co mau phan quang -> coi la co mac ao

    @staticmethod
    def vest_ratio(frame: np.ndarray, bbox: Tuple[int, int, int, int]) -> float:
        x1, y1, x2, y2 = bbox
        w, h = x2 - x1, y2 - y1
        torso = frame[max(0, y1 + int(0.18 * h)): max(0, y1 + int(0.55 * h)),
                      max(0, x1 + int(0.2 * w)): max(0, x2 - int(0.2 * w))]
        if torso.size == 0:
            return 0.0
        hsv = cv2.cvtColor(torso, cv2.COLOR_BGR2HSV)
        # cam: phai sang (tranh nham carton / ao nau); vang chanh: chap nhan ca khi vao cho toi
        mask = (cv2.inRange(hsv, (5, 130, 140), (21, 255, 255))
              | cv2.inRange(hsv, (22, 130, 80), (45, 255, 255)))
        return float(np.count_nonzero(mask)) / mask.size

    def candidates(self, frame: np.ndarray) -> List[Detection]:
        out = []
        for d in super().candidates(frame):
            if d.bbox[3] - d.bbox[1] < self.MIN_HEIGHT:
                continue
            if self.vest_ratio(frame, d.bbox) >= self.VEST_RATIO:
                continue
            out.append(Detection(d.bbox, d.conf, "khong ao bao ho", d.point))
        return out


def detector_key(detector: str, model: Optional[str] = None) -> str:
    """Khoa nhan dien 1 detector: 'person', 'obstacle:pallet', 'obstacle:coco'."""
    if detector in ("person", "ppe"):
        return detector
    if detector == "obstacle":
        return f"obstacle:{model or 'pallet'}"
    raise ValueError(f"detector khong hop le: {detector!r} (chon: person, obstacle, ppe)")


def build_detector(key: str) -> BaseDetector:
    if key == "person":
        return PersonIntrusionDetector()
    if key == "ppe":
        return PPEDetector()
    kind, _, model_name = key.partition(":")
    if kind == "obstacle":
        return ObstacleDetector(model_name or "pallet")
    raise ValueError(f"detector khong hop le: {key!r}")


# ============================================================== vung & luat
@dataclass
class Rule:
    zone_id: str
    zone_name: str
    detector: str                  # "person" | "obstacle"
    violation_type: str
    model: Optional[str] = None    # chi voi obstacle: "pallet" | "coco"
    severity: Optional[str] = None # ghi de muc do cua violations.json (Task 11.2), None = theo loai vi pham

    @property
    def key(self) -> str:
        """Ma (vung, luat) - moi ma co 1 tracker su kien rieng (Task 3)."""
        return f"{self.zone_id}:{self.violation_type}"

    @property
    def detector_key(self) -> str:
        return detector_key(self.detector, self.model)


@dataclass
class Zone:
    zone_id: str
    name: str
    polygon: np.ndarray            # theo do phan giai `frame_size` cua camera
    rules: List[Rule]
    severity: Optional[str] = None # truong cu trong cameras.json (du phong khi tra muc do)


def parse_zones(camera_cfg: Dict[str, Any]) -> List[Zone]:
    """Doc danger_zones cua 1 camera. Vung chua co `rules` -> dung detector/violation_type cua camera."""
    zones = []
    for z in camera_cfg.get("danger_zones", []):
        raw_rules = z.get("rules")
        if not raw_rules:
            if not camera_cfg.get("detector") or not camera_cfg.get("violation_type"):
                logger.warning("[%s] Vung %s khong co luat (rules) va camera khong co detector -> bo qua",
                               camera_cfg.get("camera_id"), z.get("zone_id"))
                continue
            raw_rules = [{"detector": camera_cfg["detector"], "violation_type": camera_cfg["violation_type"],
                          "model": camera_cfg.get("obstacle_model")}]
        rules = [
            Rule(zone_id=z["zone_id"], zone_name=z.get("name", z["zone_id"]), detector=r["detector"],
                 violation_type=r["violation_type"], model=r.get("model"), severity=r.get("severity"))
            for r in raw_rules
        ]
        for r in rules:
            detector_key(r.detector, r.model)  # kiem tra hop le ngay khi doc config
        zones.append(Zone(z["zone_id"], z.get("name", z["zone_id"]),
                          np.array(z["polygon"], dtype=np.int32), rules, z.get("severity")))
    return zones


@dataclass
class FrameAnalysis:
    frame_width: int
    frame_height: int
    # Ma (vung:loai vi pham) -> doi tuong vi pham. Co du ma cua moi luat (list rong = sach).
    violations: Dict[str, List[Detection]] = field(default_factory=dict)
    # Moi doi tuong phat hien (de web ve khung do): bbox, class_name, conf, inside_zone, zones
    boxes: List[Dict[str, Any]] = field(default_factory=list)

    @property
    def has_violation(self) -> bool:
        return any(self.violations.values())


class CameraAnalyzer:
    """Phan tich 1 frame cua 1 camera theo moi (vung, luat). Detector chay 1 lan / frame."""

    def __init__(self, camera_cfg: Dict[str, Any], detectors: Optional[Dict[str, BaseDetector]] = None):
        """
        :param camera_cfg: 1 camera trong config/cameras.json
        :param detectors: (de test) truyen san detector theo khoa; mac dinh tu tao + model dung chung
        """
        self.camera_id = camera_cfg.get("camera_id", "?")
        self.zones = parse_zones(camera_cfg)
        self.frame_size = tuple(camera_cfg["frame_size"]) if camera_cfg.get("frame_size") else None
        self.rules: List[Rule] = [r for z in self.zones for r in z.rules]
        needed = {r.detector_key for r in self.rules}
        self.detectors: Dict[str, BaseDetector] = {}
        for key in sorted(needed):
            self.detectors[key] = (detectors or {}).get(key) or build_detector(key)
        self._scaled: Dict[Tuple[int, int], Dict[str, np.ndarray]] = {}

    def polygons_for(self, width: int, height: int) -> Dict[str, np.ndarray]:
        """Polygon tung vung da quy doi theo kich thuoc frame (cache theo kich thuoc)."""
        size = (width, height)
        if size not in self._scaled:
            if self.frame_size and tuple(self.frame_size) != size:
                logger.warning("[%s] Frame %dx%d khac frame_size %s cua polygon -> quy doi toa do",
                               self.camera_id, width, height, self.frame_size)
                self._scaled[size] = {z.zone_id: scale_polygon(z.polygon, self.frame_size, size) for z in self.zones}
            else:
                self._scaled[size] = {z.zone_id: z.polygon for z in self.zones}
        return self._scaled[size]

    def analyze(self, frame: np.ndarray) -> FrameAnalysis:
        h, w = frame.shape[:2]
        polygons = self.polygons_for(w, h)
        result = FrameAnalysis(frame_width=w, frame_height=h)

        # 1) Moi detector chay 1 lan cho ca camera
        found: Dict[str, List[Detection]] = {key: det.candidates(frame) for key, det in self.detectors.items()}

        # 2) Chia theo (vung, luat)
        hits: Dict[int, List[str]] = {}   # id(Detection) -> danh sach vung chua no
        for rule in self.rules:
            poly = polygons[rule.zone_id]
            inside = [d for d in found[rule.detector_key] if point_in_polygon(poly, d.point)]
            result.violations[rule.key] = inside
            for d in inside:
                zones = hits.setdefault(id(d), [])
                if rule.zone_id not in zones:
                    zones.append(rule.zone_id)

        # 3) Danh sach hop cho web (khong trung lap neu 2 detector cung 1 model)
        for key, dets in found.items():
            for d in dets:
                zones = hits.get(id(d), [])
                result.boxes.append({**d.to_dict(), "detector": key, "inside_zone": bool(zones), "zones": zones})
        return result


# ===================================================================== config
def load_cameras_config(path: str = "config/cameras.json") -> List[Dict[str, Any]]:
    full = path if os.path.isabs(path) else str(PROJECT_ROOT / path)
    with open(full, "r", encoding="utf-8") as f:
        return json.load(f).get("cameras", [])


def get_camera_config(camera_id: str, path: str = "config/cameras.json") -> Dict[str, Any]:
    for cam in load_cameras_config(path):
        if cam["camera_id"] == camera_id:
            return cam
    raise KeyError(f"Khong tim thay camera {camera_id} trong {path}")
