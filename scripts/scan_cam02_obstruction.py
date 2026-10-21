"""
Script scan_cam02_obstruction.py:
Su dung YOLO-World (yolov8s-worldv2.pt) de quet tu dong 2 video vat can tren hanh lang thoat hiem CAM-02.
Tu dong lap chi muc 2 su kien vi pham:
  - Video 1 (Hom qua: 2026-10-20, gio: 10:30:00) -> EVT-20261020-003
  - Video 2 (Hom nay: 2026-10-21, gio: 14:15:00) -> EVT-20261021-001
Xuat anh bang chung khoanh do vao storage/evidence va cap nhat Database SQLite.
"""

import os
import sys
import json
import cv2
import numpy as np
from pathlib import Path
from datetime import datetime, timedelta

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from ultralytics import YOLO
from src.database.db_manager import db_manager


def scan_video_session(
    model: YOLO,
    video_path: str,
    date_str: str,
    start_time_str: str,
    event_id_prefix: str,
    polygon_pts: np.ndarray,
    cam_info: dict,
    evidence_dir: Path
):
    if not os.path.exists(video_path):
        print(f"[ERROR] Video {video_path} khong ton tai!")
        return []

    cap = cv2.VideoCapture(video_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    duration_sec = total_frames / fps
    print(f"\n[SCAN] Bat dau quet: {video_path}")
    print(f"       Ngay: {date_str} | Gio bat dau: {start_time_str} | Do dai: {duration_sec:.1f}s")

    base_time = datetime.strptime(start_time_str, "%H:%M:%S")

    # Lay mau moi giay 1 frame (1 FPS)
    step_frames = int(round(fps))
    current_sec = 0
    frame_idx = 0

    detections_by_sec = {}
    OBSTACLE_CLASSES = ["chair", "couch", "box", "suitcase", "backpack", "bench", "bed"]

    while frame_idx < total_frames:
        cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        ret, frame = cap.read()
        if not ret or frame is None:
            break

        current_time = base_time + timedelta(seconds=current_sec)

        # Nhan dien vat the bang YOLOv8
        results = model(frame, conf=0.35, verbose=False)
        frame_violations = []

        for r in results:
            for b in r.boxes:
                conf = float(b.conf[0])
                cls_id = int(b.cls[0])
                cls_name = model.names.get(cls_id, "obstacle")
                x1, y1, x2, y2 = map(int, b.xyxy[0])
                bw, bh = x2 - x1, y2 - y1

                if cls_name.lower() in OBSTACLE_CLASSES:
                    cx = (x1 + x2) // 2
                    cy = int(y1 + bh * 0.65)
                    inside_dist = cv2.pointPolygonTest(polygon_pts, (float(cx), float(cy)), False)
                    if inside_dist >= 0 and bw > 40 and bh > 40:
                        frame_violations.append({
                            "bbox": [x1, y1, x2, y2],
                            "conf": conf,
                            "class_name": cls_name,
                            "point": (cx, cy),
                            "area": bw * bh
                        })

        if frame_violations:
            detections_by_sec[current_sec] = {
                "frame": frame.copy(),
                "violations": frame_violations,
                "area": sum(v["area"] for v in frame_violations)
            }

        frame_idx += step_frames
        current_sec += 1

    cap.release()

    violating_seconds = sorted(list(detections_by_sec.keys()))
    if not violating_seconds:
        print(f"[INFO] Khong phat hien vat can trong vung thoat hiem tai video {video_path}.")
        return []

    # Thuật toán phân cụm sự kiện (Episode Clustering) với ngưỡng ngắt quãng gap > 7s
    clusters = []
    cur_cluster = [violating_seconds[0]]
    for s in violating_seconds[1:]:
        if s - cur_cluster[-1] > 7:
            clusters.append(cur_cluster)
            cur_cluster = [s]
        else:
            cur_cluster.append(s)
    clusters.append(cur_cluster)

    print(f"[CLUSTERING] Phat hien {len(clusters)} dot vi pham rieng biet trong video:")

    events_out = []
    for c_idx, c_secs in enumerate(clusters, 1):
        start_sec = c_secs[0]
        end_sec = c_secs[-1]
        duration = end_sec - start_sec + 1
        start_timestamp = (base_time + timedelta(seconds=start_sec)).strftime("%H:%M:%S")
        end_timestamp = (base_time + timedelta(seconds=end_sec)).strftime("%H:%M:%S")

        # Quy dinh ma su kien
        if len(clusters) == 1 and event_id_prefix.count("-") >= 2:
            evt_id = event_id_prefix
        else:
            base_id = event_id_prefix.rsplit("-", 1)[0] if (event_id_prefix.count("-") >= 2) else event_id_prefix
            evt_id = f"{base_id}-{c_idx:03d}"

        # Xac dinh 2 trang thai doc lap:
        # 1. Trang thai hien truong (lifecycle_status): ONGOING hoac ENDED (sau 7s sach bong)
        is_last = (c_idx == len(clusters))
        seconds_left_after_end = duration_sec - end_sec
        if not is_last or seconds_left_after_end >= 7:
            lifecycle_status = "ENDED"
            desc_lifecycle = "Vật cản đã được giải tỏa/di dời"
        else:
            lifecycle_status = "ONGOING"
            desc_lifecycle = "Vật cản vẫn đang chiếm lối"

        # 2. Trang thai hanh chinh/xu ly phat (status): UNRESOLVED (chua phat)
        status = "UNRESOLVED"

        print(f"  -> Dot {c_idx} [{evt_id}]: {start_sec}s ({start_timestamp}) -> {end_sec}s ({end_timestamp}) | Dai: {duration}s | Hien truong: {lifecycle_status} | Xu ly: {status}")

        # Tim frame ro net nhat trong dot nay
        best_sec = max(c_secs, key=lambda s: detections_by_sec[s]["area"])
        best_data = detections_by_sec[best_sec]
        best_frame = best_data["frame"].copy()
        best_boxes = best_data["violations"]

        # Ve anh bang chung
        annotated = best_frame
        overlay = annotated.copy()
        cv2.fillPoly(overlay, [polygon_pts], (0, 0, 220))
        cv2.addWeighted(overlay, 0.35, annotated, 0.65, 0, annotated)
        cv2.polylines(annotated, [polygon_pts], isClosed=True, color=(0, 0, 255), thickness=3)

        for item in best_boxes:
            x1, y1, x2, y2 = item["bbox"]
            cv2.rectangle(annotated, (x1, y1), (x2, y2), (0, 0, 255), 3)
            label = f"VAT CAN PCCC: {item['class_name'].upper()} {item['conf']*100:.0f}%"
            cv2.rectangle(annotated, (x1, max(0, y1 - 28)), (x1 + 320, max(0, y1)), (0, 0, 200), -1)
            cv2.putText(annotated, label, (x1 + 6, max(0, y1 - 8)), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 2)

        cv2.rectangle(annotated, (0, 0), (annotated.shape[1], 46), (15, 15, 15), -1)
        banner_text = f"[CAM-02] CANH BAO: VAT CAN CHAN HANH LANG PCCC (LAN {c_idx}) | {date_str} - {start_timestamp}"
        cv2.putText(annotated, banner_text, (20, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (0, 0, 255), 2)

        evidence_rel_path = f"storage/evidence/{evt_id}.jpg"
        evidence_abs_path = PROJECT_ROOT / evidence_rel_path
        cv2.imwrite(str(evidence_abs_path), annotated)
        print(f"     [EVIDENCE] Da xuat anh: {evidence_rel_path}")

        events_out.append({
            "event_id": evt_id,
            "camera_id": "CAM-02",
            "location": cam_info.get("location", "Nhà Kho Thông Minh - Tuyến Hành Lang Thoát Hiểm Tầng 1"),
            "zone_id": "ZONE_EMERGENCY_EXIT",
            "violation_type": "EMERGENCY_EXIT_OBSTRUCTION",
            "violation_name": "Vật cản chắn lối thoát hiểm PCCC",
            "date": date_str,
            "start_second": int(start_sec),
            "end_second": int(end_sec),
            "start_timestamp": start_timestamp,
            "end_timestamp": end_timestamp,
            "severity": "CRITICAL",
            "evidence_image": evidence_rel_path,
            "duration_seconds": int(duration),
            "description": f"Phát hiện vật cản chiếm dụng hành lang thoát hiểm PCCC (Lần {c_idx}: {start_timestamp} -> {end_timestamp}, kéo dài {duration}s - {desc_lifecycle})",
            "lifecycle_status": lifecycle_status,
            "status": status
        })

    return events_out


def main():
    config_path = PROJECT_ROOT / "config" / "cameras.json"
    with open(config_path, "r", encoding="utf-8") as f:
        cfg = json.load(f)

    cam_02 = next((c for c in cfg.get("cameras", []) if c["camera_id"] == "CAM-02"), None)
    if not cam_02:
        print("[ERROR] Khong tim thay CAM-02 trong config/cameras.json!")
        return

    polygon_pts = np.array(cam_02["danger_zones"][0]["polygon"], dtype=np.int32)
    print(f"[INFO] Toa do vung loi thoat hiem CAM-02:\n{polygon_pts.tolist()}")

    model_path = PROJECT_ROOT / "yolov8n.pt"
    print(f"[INFO] Dang khoi tao mo hinh YOLO tu {model_path}...")
    model = YOLO(str(model_path))

    evidence_dir = PROJECT_ROOT / "storage" / "evidence"
    evidence_dir.mkdir(parents=True, exist_ok=True)

    sessions = [
        {
            "video_path": "data/videos/vat_can_chan_duong_di_thoat_hiem_1.mp4",
            "date": "2026-10-20",
            "start_time": "10:30:00",
            "event_id": "EVT-20261020-003"
        },
        {
            "video_path": "data/videos/vat_can_chan_duong_di_thoat_hiem_2.mp4",
            "date": "2026-10-21",
            "start_time": "14:15:00",
            "event_id": "EVT-20261021"
        }
    ]

    new_events = []
    for s in sessions:
        ev_list = scan_video_session(
            model=model,
            video_path=str(PROJECT_ROOT / s["video_path"]),
            date_str=s["date"],
            start_time_str=s["start_time"],
            event_id_prefix=s["event_id"],
            polygon_pts=polygon_pts,
            cam_info=cam_02,
            evidence_dir=evidence_dir
        )
        if ev_list:
            new_events.extend(ev_list)

    if new_events:
        print("\n=========================================================")
        print(f"[SUCCESS] Da phat hien tong cong {len(new_events)} su kien vi pham!")

        # 1. Cap nhat vao Database SQLite
        for ev in new_events:
            db_manager.insert_event(ev)
            print(f"  -> Da ghi vao Database SQLite: {ev['event_id']} ({ev['date']} | {ev['start_timestamp']} | {ev['status']})")

        # 2. Dong bo vao file storage/events/events.json
        events_json_path = PROJECT_ROOT / "storage" / "events" / "events.json"
        existing_events = []
        if events_json_path.exists():
            try:
                with open(events_json_path, "r", encoding="utf-8") as f:
                    existing_events = json.load(f)
            except Exception:
                existing_events = []

        # Giu lai cac su kien cua cac camera khac (VD CAM-03)
        other_cam_events = [e for e in existing_events if e.get("camera_id") != "CAM-02"]
        final_events = other_cam_events + new_events

        with open(events_json_path, "w", encoding="utf-8") as f:
            json.dump(final_events, f, ensure_ascii=False, indent=2)
        print(f"  -> Da dong bo vao file {events_json_path}")
        print("=========================================================")


if __name__ == "__main__":
    main()
