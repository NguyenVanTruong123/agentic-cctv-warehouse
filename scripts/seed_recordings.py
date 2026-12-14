"""
Script seed_recordings.py (Task 0 - Camera ao):
Dang ky san cac video trong data/videos/ vao bang `recordings`:
  - Moi camera 1 VIDEO NEN (kind='idle'): cat tu doan "sach" (khong co vi pham) cua video goc
    bang ffmpeg, ma hoa lai H.264 + faststart de trinh duyet phat & tua duoc.
  - Cac VIDEO SU CO (kind='incident'): video goc co vi pham.

Chay lai nhieu lan van an toan: video da cat thi khong cat lai, file da dang ky thi khong dang ky lai.

Cach chay (tai thu muc goc repo):
    .venv\\Scripts\\python.exe scripts\\seed_recordings.py
    .venv\\Scripts\\python.exe scripts\\seed_recordings.py --force-cut   # cat lai video nen

Doan sach duoc chon bang cach do YOLO tung giay (xem docs/PROGRESS_VIRTUAL_CAMERA.md, Task 0).
"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

import cv2

PROJECT_ROOT = Path(__file__).resolve().parent.parent
os.chdir(PROJECT_ROOT)
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.database.db_manager import db_manager  # noqa: E402

VIDEO_DIR = "data/videos"

# Video nen: cat tu video goc, doan [start, end) giay da kiem tra la sach
IDLE_CUTS = [
    {"camera_id": "CAM-01", "source": "vatcanchanduongxenang.mp4", "start": 15, "end": 52,
     "output": "cam01_idle.mp4", "note": "lan xe nang trong (pallet chi xuat hien giay 0-2)"},
    {"camera_id": "CAM-02", "source": "vat_can_chan_duong_di_thoat_hiem_1.mp4", "start": 0, "end": 20,
     "output": "cam02_idle.mp4", "note": "hanh lang trong, vat can xuat hien tu giay ~25"},
    {"camera_id": "CAM-03", "source": "YTSave.to_YouTube_Media_DU4aGZdyJBI_warehouse-camera-hd-sdi_001_1080p.mp4",
     "start": 9, "end": 27, "output": "cam03_idle.mp4", "note": "lan xe nang khong co nguoi (nguoi o giay 6-7)"},
    {"camera_id": "CAM-04", "source": "4477607-hd_1280_720_30fps.mp4", "start": 0, "end": 14,
     "output": "cam04_idle.mp4", "note": "moi nguoi deu mac ao phan quang"},
]

# Video su co: dung nguyen video goc. `sample_events` = su kien MAU (events.json / quet cu) duoc ghi nhan
# tren video nay -> gan recording_id de web / chatbot xem lai dung video, dung giay (start_second).
INCIDENTS = [
    {"camera_id": "CAM-01", "file": "vatcanchanduongxenang.mp4", "sample_events": ["EVT-20261020-002"]},
    {"camera_id": "CAM-02", "file": "vat_can_chan_duong_di_thoat_hiem_1.mp4", "sample_events": ["EVT-20261020-003"]},
    {"camera_id": "CAM-02", "file": "vat_can_chan_duong_di_thoat_hiem_2.mp4",
     "sample_events": ["EVT-20261021-001", "EVT-20261021-002"]},
    {"camera_id": "CAM-03", "file": "YTSave.to_YouTube_Media_DU4aGZdyJBI_warehouse-camera-hd-sdi_001_1080p.mp4",
     "sample_events": ["EVT-20261019-001"]},
    {"camera_id": "CAM-04", "file": "10817415-hd_1280_720_30fps.mp4"},       # 1 nguoi khong mac ao phan quang
]


def find_ffmpeg() -> str:
    """Uu tien ffmpeg cai tren he thong, neu khong co thi dung ban kem goi pip imageio-ffmpeg."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        sys.exit("[LOI] Khong tim thay ffmpeg. Cai bang: pip install imageio-ffmpeg  (hoac winget install Gyan.FFmpeg)")


def probe_video(path: str) -> dict:
    """Doc thoi luong / fps / do phan giai bang OpenCV."""
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise IOError(f"Khong mo duoc video: {path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    info = {
        "fps": round(fps, 3),
        "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        "duration_seconds": round(frames / fps, 2) if fps else None,
    }
    cap.release()
    return info


def cut_idle(ffmpeg: str, cut: dict, force: bool) -> str:
    src = f"{VIDEO_DIR}/{cut['source']}"
    dst = f"{VIDEO_DIR}/{cut['output']}"
    if os.path.exists(dst) and not force:
        print(f"  = Da co {dst} (bo qua cat)")
        return dst
    if not os.path.exists(src):
        raise FileNotFoundError(f"Thieu video goc {src} - giai nen cctv_assets.zip truoc (xem SETUP.md)")
    cmd = [
        ffmpeg, "-y", "-loglevel", "error",
        "-ss", str(cut["start"]), "-i", src, "-t", str(cut["end"] - cut["start"]),
        "-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", dst,
    ]
    subprocess.run(cmd, check=True)
    print(f"  + Cat {src} [{cut['start']}s-{cut['end']}s] -> {dst}  ({cut['note']})")
    return dst


def register(camera_id: str, file_path: str, kind: str) -> None:
    existing = [r for r in db_manager.get_recordings(camera_id=camera_id) if r["file_path"] == file_path]
    if existing:
        print(f"  = {existing[0]['recording_id']} {camera_id} {kind:8s} {file_path} (da dang ky)")
        return
    info = probe_video(file_path)
    rec_id = db_manager.insert_recording({
        "camera_id": camera_id, "file_path": file_path, "kind": kind, "status": "ready", **info,
    })
    print(f"  + {rec_id} {camera_id} {kind:8s} {file_path} ({info['duration_seconds']}s, "
          f"{info['width']}x{info['height']}, {info['fps']}fps)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Dang ky video nen + video su co vao bang recordings")
    parser.add_argument("--force-cut", action="store_true", help="Cat lai video nen du da ton tai")
    args = parser.parse_args()

    ffmpeg = find_ffmpeg()
    print(f"[1] Cat video nen (ffmpeg: {ffmpeg})")
    idle_files = [(c["camera_id"], cut_idle(ffmpeg, c, args.force_cut)) for c in IDLE_CUTS]

    print("[2] Dang ky video vao bang recordings")
    for cam_id, path in idle_files:
        register(cam_id, path, "idle")
    for inc in INCIDENTS:
        path = f"{VIDEO_DIR}/{inc['file']}"
        if not os.path.exists(path):
            print(f"  ! Bo qua {path} (khong ton tai)")
            continue
        register(inc["camera_id"], path, "incident")

    print("[3] Video nen dang dung cua tung camera:")
    for c in IDLE_CUTS:
        idle = db_manager.get_idle_recording(c["camera_id"])
        print(f"  {c['camera_id']}: {idle['recording_id'] + ' ' + idle['file_path'] if idle else 'CHUA CO'}")

    print("[4] Gan video cho su kien mau (xem lai dung video, dung giay)")
    for inc in INCIDENTS:
        path = f"{VIDEO_DIR}/{inc['file']}"
        rec = next((r for r in db_manager.get_recordings(camera_id=inc["camera_id"]) if r["file_path"] == path), None)
        for event_id in inc.get("sample_events", []):
            ev = db_manager.get_event_by_id(event_id)
            if not ev or not rec:
                print(f"  ! {event_id}: {'khong co trong DB' if not ev else 'chua co video ' + path}")
            elif ev.get("recording_id"):
                print(f"  = {event_id} -> {ev['recording_id']} (da gan)")
            elif db_manager.link_event_recording(event_id, rec["recording_id"]):
                print(f"  + {event_id} -> {rec['recording_id']} ({inc['file']}, giay {ev['start_second']})")


if __name__ == "__main__":
    main()
