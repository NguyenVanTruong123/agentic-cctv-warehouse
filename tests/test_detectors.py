"""
Test Task 2 + 11.1 + 11.4 - src/cv_engine/detectors.py.
  - Phan 1: model GIA (khong can YOLO) -> kiem tra diem xet, loc kich thuoc, chia theo vung/luat, config cu.
  - Phan 2: YOLO THAT tren frame video cua 3 camera (bo qua neu thieu video/model).

Chay:  .venv\\Scripts\\python.exe -m pytest tests/test_detectors.py -v
"""

import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.cv_engine import detectors as D  # noqa: E402


class FakeModel:
    """Gia SharedModel: tra san danh sach (bbox, conf, class_name)."""

    def __init__(self, boxes):
        self.boxes = boxes
        self.calls = 0

    def predict(self, frame, **kw):
        self.calls += 1
        classes = kw.get("classes")
        if classes == [0]:
            return [b for b in self.boxes if b[2] == "person"]
        return list(self.boxes)


FRAME = np.zeros((720, 1280, 3), np.uint8)
ZONE = [[500, 300], [800, 300], [800, 700], [500, 700]]


# ------------------------------------------------------------------ phan 1
def test_person_diem_ban_chan():
    m = FakeModel([((600, 100, 700, 400), 0.9, "person"),     # chan (650,400) trong vung
                   ((100, 100, 200, 400), 0.9, "person")])    # ngoai vung
    det = D.PersonIntrusionDetector(model=m)
    poly = np.array(ZONE, np.int32)
    assert [d.point for d in det.detect(FRAME, poly)] == [(650, 400)]
    assert len(det.detect(FRAME)) == 2


def test_obstacle_diem_065_va_loc_kich_thuoc_va_lop():
    m = FakeModel([((600, 200, 700, 400), 0.8, "chair"),       # diem (650, 330) trong vung
                   ((600, 400, 630, 430), 0.8, "chair"),       # nho hon 40px -> bo
                   ((600, 400, 700, 500), 0.8, "laptop"),      # khong phai vat can -> bo
                   ((600, 400, 700, 500), 0.8, "person")])
    det = D.ObstacleDetector("coco", model=m)
    out = det.detect(FRAME, np.array(ZONE, np.int32))
    assert [(d.class_name, d.point) for d in out] == [("chair", (650, 330))]


def test_obstacle_pallet_bo_hop_qua_lon_va_bo_xe_nang():
    m = FakeModel([((0, 0, 1200, 700), 0.9, "pallet"),         # > 5% khung hinh -> bo (model hay khoanh nham)
                   ((600, 400, 700, 500), 0.9, "pallet"),      # pallet that
                   ((550, 300, 750, 600), 0.9, "forklift")])   # xe nang chay trong lan la binh thuong
    out = D.ObstacleDetector("pallet", model=m).detect(FRAME)
    assert [d.bbox for d in out] == [(600, 400, 700, 500)]


def test_model_vat_can_khong_hop_le():
    with pytest.raises(ValueError):
        D.ObstacleDetector("abc", model=FakeModel([]))


def test_box_khong_con_trong_danh_sach_coco():
    assert "box" not in D.COCO_OBSTACLE_CLASSES


def _cam(rules=None, **extra):
    zone = {"zone_id": "Z1", "name": "Lan", "polygon": ZONE}
    if rules is not None:
        zone["rules"] = rules
    return {"camera_id": "CAM-X", "danger_zones": [zone], **extra}


def test_config_cu_khong_co_rules_dung_detector_cua_camera():
    zones = D.parse_zones(_cam(detector="person", violation_type="DANGER_ZONE_INTRUSION"))
    assert [(r.key, r.detector_key) for r in zones[0].rules] == [("Z1:DANGER_ZONE_INTRUSION", "person")]
    assert D.parse_zones(_cam()) == []                                  # khong co luat nao -> bo qua vung


def test_config_detector_sai_bao_loi_ngay():
    with pytest.raises(ValueError):
        D.parse_zones(_cam(rules=[{"detector": "xe_tang", "violation_type": "X"}]))


def test_analyzer_1_vung_2_luat_detector_chay_1_lan_moi_frame():
    shared = FakeModel([((600, 400, 700, 500), 0.9, "pallet"),
                        ((600, 100, 700, 600), 0.9, "person"),
                        ((100, 100, 160, 200), 0.9, "person")])          # nguoi ngoai vung
    cam = _cam(rules=[{"detector": "obstacle", "model": "pallet", "violation_type": "PATHWAY_OBSTRUCTION"},
                      {"detector": "person", "violation_type": "DANGER_ZONE_INTRUSION"}])
    an = D.CameraAnalyzer(cam, detectors={"obstacle:pallet": D.ObstacleDetector("pallet", model=shared),
                                          "person": D.PersonIntrusionDetector(model=shared)})
    res = an.analyze(FRAME)
    assert shared.calls == 2                                            # 1 lan cho moi detector, khong theo vung
    assert {k: len(v) for k, v in res.violations.items()} == {"Z1:PATHWAY_OBSTRUCTION": 1,
                                                              "Z1:DANGER_ZONE_INTRUSION": 1}
    assert res.has_violation and (res.frame_width, res.frame_height) == (1280, 720)
    inside = sorted((b["class_name"], b["inside_zone"]) for b in res.boxes)
    assert inside == [("pallet", True), ("person", False), ("person", True)]


def test_analyzer_2_vung_chia_dung_vung():
    m = FakeModel([((600, 400, 700, 500), 0.9, "chair")])
    cam = {"camera_id": "CAM-X", "danger_zones": [
        {"zone_id": "A", "polygon": ZONE, "rules": [{"detector": "obstacle", "model": "coco", "violation_type": "V"}]},
        {"zone_id": "B", "polygon": [[0, 0], [100, 0], [100, 100], [0, 100]],
         "rules": [{"detector": "obstacle", "model": "coco", "violation_type": "V"}]}]}
    res = D.CameraAnalyzer(cam, detectors={"obstacle:coco": D.ObstacleDetector("coco", model=m)}).analyze(FRAME)
    assert {k: len(v) for k, v in res.violations.items()} == {"A:V": 1, "B:V": 0}
    assert m.calls == 1


def test_quy_doi_polygon_khi_frame_khac_do_phan_giai():
    m = FakeModel([((300, 200, 350, 250), 0.9, "chair")])               # frame nho 640x360: diem (325, 232)
    cam = _cam(rules=[{"detector": "obstacle", "model": "coco", "violation_type": "V"}], frame_size=[1280, 720])
    an = D.CameraAnalyzer(cam, detectors={"obstacle:coco": D.ObstacleDetector("coco", model=m)})
    small = np.zeros((360, 640, 3), np.uint8)
    assert len(an.analyze(small).violations["Z1:V"]) == 1               # polygon da chia doi theo frame
    assert an.polygons_for(640, 360)["Z1"].tolist() == [[250, 150], [400, 150], [400, 350], [250, 350]]


def test_config_that_doc_duoc_va_dung_luat():
    cams = {c["camera_id"]: c for c in D.load_cameras_config()}
    keys = {cid: [r.key for z in D.parse_zones(c) for r in z.rules] for cid, c in cams.items()}
    assert keys["CAM-01"] == ["ZONE_FORKLIFT_OBSTACLE:PATHWAY_OBSTRUCTION", "ZONE_FORKLIFT_OBSTACLE:DANGER_ZONE_INTRUSION"]
    assert keys["CAM-02"] == ["ZONE_EMERGENCY_EXIT:EMERGENCY_EXIT_OBSTRUCTION", "ZONE_PPE_CAM02:UNIFORM_PPE_VIOLATION"]
    assert keys["CAM-03"] == ["ZONE_FORKLIFT_LANE:DANGER_ZONE_INTRUSION"]
    for c in cams.values():
        assert c["video_path"] and c["gap_seconds"] == 5 and "source" in c   # giu truong cu + them truong moi


# ------------------------------------------------------------------ phan 2: YOLO that
VIDEOS = PROJECT_ROOT / "data" / "videos"
need_assets = pytest.mark.skipif(
    not (PROJECT_ROOT / "weights" / "pallet_forklift_yolo.pt").exists() or not (VIDEOS / "cam02_idle.mp4").exists(),
    reason="thieu model / video (giai nen cctv_assets.zip + chay seed_recordings.py)")


def frame_at(name, second):
    cap = cv2.VideoCapture(str(VIDEOS / name))
    cap.set(cv2.CAP_PROP_POS_FRAMES, int(second * cap.get(cv2.CAP_PROP_FPS)))
    ok, frame = cap.read()
    cap.release()
    assert ok
    return frame


@pytest.fixture(scope="module")
def analyzers():
    return {c["camera_id"]: D.CameraAnalyzer(c) for c in D.load_cameras_config()}


@need_assets
@pytest.mark.parametrize("cam, video, second, rule, expect", [
    # Tieu chi "Xong khi": frame co vat can CAM-02 -> >= 1 hop; hanh lang trong -> rong
    ("CAM-02", "vat_can_chan_duong_di_thoat_hiem_1.mp4", 40, "ZONE_EMERGENCY_EXIT:EMERGENCY_EXIT_OBSTRUCTION", True),
    ("CAM-02", "vat_can_chan_duong_di_thoat_hiem_2.mp4", 75, "ZONE_EMERGENCY_EXIT:EMERGENCY_EXIT_OBSTRUCTION", True),
    ("CAM-02", "cam02_idle.mp4", 5, "ZONE_EMERGENCY_EXIT:EMERGENCY_EXIT_OBSTRUCTION", False),
    ("CAM-02", "vat_can_chan_duong_di_thoat_hiem_2.mp4", 50, "ZONE_EMERGENCY_EXIT:EMERGENCY_EXIT_OBSTRUCTION", False),
    ("CAM-01", "vatcanchanduongxenang.mp4", 0, "ZONE_FORKLIFT_OBSTACLE:PATHWAY_OBSTRUCTION", True),
    ("CAM-01", "cam01_idle.mp4", 15, "ZONE_FORKLIFT_OBSTACLE:PATHWAY_OBSTRUCTION", False),
    ("CAM-01", "cam01_idle.mp4", 15, "ZONE_FORKLIFT_OBSTACLE:DANGER_ZONE_INTRUSION", False),
    ("CAM-03", "YTSave.to_YouTube_Media_DU4aGZdyJBI_warehouse-camera-hd-sdi_001_1080p.mp4", 6,
     "ZONE_FORKLIFT_LANE:DANGER_ZONE_INTRUSION", True),
    ("CAM-03", "cam03_idle.mp4", 8, "ZONE_FORKLIFT_LANE:DANGER_ZONE_INTRUSION", False),
])
def test_yolo_that(analyzers, cam, video, second, rule, expect):
    res = analyzers[cam].analyze(frame_at(video, second))
    assert bool(res.violations[rule]) is expect, [d.to_dict() for d in res.violations[rule]]


@need_assets
def test_model_load_1_lan_dung_chung(analyzers):
    # CAM-02 (obstacle:coco) va CAM-03 (person) cung dung yolov8n.pt -> cung 1 doi tuong model
    assert analyzers["CAM-02"].detectors["obstacle:coco"].model is analyzers["CAM-03"].detectors["person"].model
    assert analyzers["CAM-01"].detectors["person"].model is analyzers["CAM-03"].detectors["person"].model


@need_assets
def test_toc_do_1_frame_du_nhanh_cho_1fps(analyzers):
    frame = frame_at("vatcanchanduongxenang.mp4", 0)
    analyzers["CAM-01"].analyze(frame)                                  # lan dau co the cham (khoi dong)
    t0 = time.monotonic()
    for _ in range(3):
        analyzers["CAM-01"].analyze(frame)                              # CAM-01 chay 2 detector / frame
    per_frame = (time.monotonic() - t0) / 3
    assert per_frame < 1.0, f"{per_frame:.2f}s/frame - qua cham cho 1 frame/giay"
