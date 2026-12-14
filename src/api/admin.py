"""
Router admin.py (Task 8a - Web quan tri camera ao): dang nhap, upload video & len lich phat.

Dang nhap: mat khau ADMIN_PASSWORD trong .env. Moi API /api/v1/admin/* (tru /login) can token
(cookie HttpOnly `admin_token` hoac header `Authorization: Bearer <token>`), sai / het han -> 401.

| Endpoint                                   | Tac dung                                                          |
|--------------------------------------------|-------------------------------------------------------------------|
| POST /api/v1/admin/login, /logout, GET /me | Dang nhap / dang xuat / kiem tra phien                            |
| GET  /api/v1/admin/cameras                 | Camera + trang thai + hang cho (cho form upload)                  |
| POST /api/v1/admin/recordings              | Upload mp4 (+ len lich phat). Tra ve NGAY, xu ly nen:             |
|                                            |   chuyen ma H.264 / faststart, quet video nen, so do phan giai    |
| GET  /api/v1/admin/recordings[/{id}]       | Thu vien video + trang thai xu ly (processing / ready / error)    |
| POST /api/v1/admin/schedules/preview       | Kiem tra trung lich: camera ban toi khi nao, gio du kien neu xep  |
| GET  /api/v1/admin/schedules               | Bang lich phat (kem gio du kien voi lich dang cho)                |
| POST /api/v1/admin/schedules               | Phat ngay / hen gio 1 video co san trong thu vien                 |
| POST /api/v1/admin/schedules/{id}/cancel   | Huy lich dang cho / dung video dang phat                          |
| POST /api/v1/admin/schedules/{id}/replay   | Phat lai (tao lich moi "phat ngay")                               |
"""

from __future__ import annotations

import hmac
import json
import logging
import os
import secrets
import shutil
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import cv2
import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile
from pydantic import BaseModel

logger = logging.getLogger("api.admin")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
router = APIRouter(prefix="/api/v1/admin", tags=["quan-tri"])

COOKIE_NAME = "admin_token"
TOKEN_TTL = timedelta(hours=12)
MAX_UPLOAD_MB = 500
PAST_TOLERANCE = timedelta(seconds=120)    # "Phat luc" cham hon bay gio toi da 2 phut (thoi gian dien form)
IDLE_SCAN_STEP = 2.0                       # quet video nen ~1 frame / 2s
STATUS_VI = {"PENDING": "Chờ", "PLAYING": "Đang phát", "DONE": "Đã phát", "INTERRUPTED": "Bị ngắt",
             "MISSED": "Bỏ lỡ", "CANCELLED": "Đã hủy"}


# ===================================================================== ngu canh
class AdminContext:
    """Gom phu thuoc cua trang quan tri -> test thay bang DB tam / thu muc tam / xu ly dong bo."""

    def __init__(self, db=None, manager=None, video_dir: Optional[Path] = None, process_inline: bool = False,
                 scan_idle: Optional[Callable[[str, Dict[str, Any]], List[int]]] = None):
        self._db = db
        self._manager = manager
        self.video_dir = Path(video_dir) if video_dir else PROJECT_ROOT / "data" / "videos"
        self.process_inline = process_inline
        self.scan_idle = scan_idle or scan_idle_video
        self._executor: Optional[ThreadPoolExecutor] = None

    @property
    def db(self):
        if self._db is None:
            from src.database.db_manager import db_manager
            self._db = db_manager
        return self._db

    @property
    def manager(self):
        if self._manager is None:
            from src.cv_engine.camera_manager import camera_manager
            self._manager = camera_manager
        return self._manager

    def rel_path(self, path: Path) -> str:
        """Duong dan luu DB: tuong doi tu goc repo neu duoc (data/videos/x.mp4)."""
        try:
            return path.resolve().relative_to(PROJECT_ROOT).as_posix()
        except ValueError:
            return path.resolve().as_posix()

    def abs_path(self, file_path: str) -> Path:
        p = Path(file_path)
        return p if p.is_absolute() else PROJECT_ROOT / p

    def submit(self, fn, *args) -> None:
        if self.process_inline:
            fn(*args)
            return
        if self._executor is None:
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="upload-process")
        self._executor.submit(fn, *args)


_ctx: Optional[AdminContext] = None


def get_ctx() -> AdminContext:
    global _ctx
    if _ctx is None:                 # tao luc goi lan dau (cac ham ben duoi da duoc dinh nghia)
        _ctx = AdminContext()
    return _ctx


# ===================================================================== dang nhap
_TOKENS: Dict[str, datetime] = {}
_TOKENS_LOCK = threading.Lock()


def _admin_password() -> str:
    try:
        from dotenv import load_dotenv
        load_dotenv(PROJECT_ROOT / ".env")
    except ImportError:
        pass
    return os.getenv("ADMIN_PASSWORD", "")


def _token_from(request: Request) -> Optional[str]:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.cookies.get(COOKIE_NAME)


def require_admin(request: Request) -> str:
    token = _token_from(request)
    now = datetime.now()
    with _TOKENS_LOCK:
        exp = _TOKENS.get(token or "")
        if exp is None or exp < now:
            if token:
                _TOKENS.pop(token, None)
            raise HTTPException(status_code=401, detail="Chưa đăng nhập hoặc phiên đã hết hạn")
    return token


class LoginRequest(BaseModel):
    password: str


@router.post("/login")
def login(req: LoginRequest, response: Response) -> Dict[str, Any]:
    expected = _admin_password()
    if not expected:
        raise HTTPException(status_code=503, detail="Chưa cấu hình ADMIN_PASSWORD trong file .env")
    if not hmac.compare_digest(req.password.encode("utf-8"), expected.encode("utf-8")):
        time.sleep(0.5)                                   # lam cham do mat khau
        raise HTTPException(status_code=401, detail="Sai mật khẩu")
    token = secrets.token_urlsafe(32)
    expires = datetime.now() + TOKEN_TTL
    with _TOKENS_LOCK:
        _TOKENS[token] = expires
    response.set_cookie(COOKIE_NAME, token, max_age=int(TOKEN_TTL.total_seconds()), httponly=True,
                        samesite="strict", path="/")
    return {"ok": True, "token": token, "expires_at": expires.isoformat(timespec="seconds")}


@router.post("/logout")
def logout(request: Request, response: Response) -> Dict[str, Any]:
    token = _token_from(request)
    with _TOKENS_LOCK:
        _TOKENS.pop(token or "", None)
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"ok": True}


@router.get("/me")
def me(_: str = Depends(require_admin)) -> Dict[str, Any]:
    return {"ok": True}


# ===================================================================== tien ich
def _now() -> datetime:
    return datetime.now().replace(microsecond=0)


def _parse_start(value: Optional[str]) -> datetime:
    """'Phat luc' tu form (datetime-local). Trong = bay gio. Qua khu (qua 2 phut) -> 400."""
    now = _now()
    if not value or not str(value).strip():
        return now
    try:
        start = datetime.fromisoformat(str(value).strip().replace(" ", "T")).replace(microsecond=0)
    except ValueError:
        raise HTTPException(status_code=400, detail="Thời điểm phát không hợp lệ")
    if start.tzinfo is not None:
        start = start.astimezone().replace(tzinfo=None)
    if start < now - PAST_TOLERANCE:
        raise HTTPException(status_code=400, detail="Không được chọn thời điểm trong quá khứ")
    return max(start, now)


def _camera_cfg(ctx: AdminContext, camera_id: str) -> Dict[str, Any]:
    cfg = ctx.manager.camera_config(camera_id)
    if cfg is None:
        raise HTTPException(status_code=404, detail=f"Không có camera {camera_id}")
    return cfg


def probe_video(path: str) -> Dict[str, Any]:
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        cap.release()
        raise ValueError("không mở được video")
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
    fourcc = int(cap.get(cv2.CAP_PROP_FOURCC))
    info = {
        "fps": round(fps, 3), "width": int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),
        "height": int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
        "duration_seconds": round(frames / fps, 2) if fps else None,
        "codec": "".join(chr((fourcc >> 8 * i) & 0xFF) for i in range(4)).strip("\x00").lower(),
    }
    cap.release()
    if not info["width"] or not frames:
        raise ValueError("video rỗng hoặc hỏng")
    return info


def find_ffmpeg() -> Optional[str]:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except ImportError:
        return None


def scan_idle_video(path: str, cfg: Dict[str, Any]) -> List[int]:
    """Quet nhanh video nen (~1 frame / 2s) bang detector cua camera. Tra cac giay co vi pham."""
    from src.cv_engine.detectors import CameraAnalyzer

    analyzer = CameraAnalyzer(cfg)
    cap = cv2.VideoCapture(path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    bad: List[int] = []
    sec = 0.0
    while sec * fps < total:
        cap.set(cv2.CAP_PROP_POS_FRAMES, int(sec * fps))
        ok, frame = cap.read()
        if not ok:
            break
        if analyzer.analyze(frame).has_violation:
            bad.append(int(sec))
        sec += IDLE_SCAN_STEP
    cap.release()
    return bad


def _notes(rec: Dict[str, Any]) -> List[Dict[str, Any]]:
    try:
        return json.loads(rec.get("processing_note") or "[]")
    except ValueError:
        return []


def _recording_out(rec: Dict[str, Any], active_idle: Optional[str] = None,
                   playing: Optional[set] = None) -> Dict[str, Any]:
    out = dict(rec)
    out["notes"] = _notes(rec)
    out.pop("processing_note", None)
    out.pop("idle_active", None)
    out["url"] = "/" + rec["file_path"].lstrip("/") if rec.get("file_path") else None
    out["file_name"] = Path(rec["file_path"]).name if rec.get("file_path") else None
    out["is_active_idle"] = active_idle is not None and rec["recording_id"] == active_idle
    out["is_playing"] = bool(playing) and rec["recording_id"] in playing
    return out


def _playing_ids(ctx: AdminContext) -> set:
    """Cac video camera dang phat ngay luc nay."""
    return {s["recording_id"] for s in ctx.manager.status()
            if s.get("recording_id") and s.get("state") == "RUNNING"}


# ===================================================================== xu ly nen
def process_recording(ctx: AdminContext, recording_id: str, mode: str = "queue",
                      schedule_id: Optional[str] = None) -> None:
    """Sau upload: chuan hoa video cho trinh duyet, kiem tra, roi danh dau 'ready' (hoac 'error')."""
    db = ctx.db
    rec = db.get_recording(recording_id)
    if not rec:
        return
    notes: List[Dict[str, Any]] = []
    path = ctx.abs_path(rec["file_path"])
    try:
        cfg = ctx.manager.camera_config(rec["camera_id"]) or {}
        info = probe_video(str(path))
        ffmpeg = find_ffmpeg()
        if info["codec"] not in ("h264", "avc1"):
            if not ffmpeg:
                raise RuntimeError(f"Codec {info['codec']} trình duyệt không phát được và máy chưa có ffmpeg để chuyển mã")
            _ffmpeg(ffmpeg, path, ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-an"])
            notes.append({"level": "info", "type": "transcoded",
                          "message": f"Đã chuyển mã {info['codec'] or '?'} → H.264 để trình duyệt phát được"})
        elif ffmpeg:
            try:   # dua moov len dau file -> trinh duyet phat / tua ngay khong can tai het
                _ffmpeg(ffmpeg, path, ["-c", "copy"])
            except Exception as e:
                logger.warning("Khong toi uu faststart duoc %s: %s", path, e)
        info = probe_video(str(path))
        fs = cfg.get("frame_size")
        if fs and [info["width"], info["height"]] != list(fs):
            notes.append({"level": "warn", "type": "resolution",
                          "message": f"Độ phân giải {info['width']}x{info['height']} khác khung vẽ vùng nguy hiểm "
                                     f"{fs[0]}x{fs[1]} của {rec['camera_id']}: vùng sẽ được tự quy đổi tỉ lệ, "
                                     f"nên kiểm tra và vẽ lại vùng."})
        if rec["kind"] == "idle" and cfg:
            bad = ctx.scan_idle(str(path), cfg)
            if bad:
                shown = ", ".join(str(s) for s in bad[:10]) + ("…" if len(bad) > 10 else "")
                notes.append({"level": "warn", "type": "dirty_idle",
                              "message": f"Video nền không sạch: AI phát hiện vi phạm ở giây {shown}. "
                                         f"Camera sẽ báo sự kiện liên tục khi phát video này."})
        db.update_recording(recording_id, status="ready", fps=info["fps"], width=info["width"],
                            height=info["height"], duration_seconds=info["duration_seconds"],
                            processing_note=json.dumps(notes, ensure_ascii=False))
        if rec["kind"] == "idle":
            db.set_active_idle(rec["camera_id"], recording_id)   # video nen vua upload thanh video nen dang dung
        logger.info("Video %s san sang (%s)", recording_id, [n["type"] for n in notes])
    except Exception as e:
        logger.exception("Xu ly video %s loi", recording_id)
        notes.append({"level": "error", "type": "error", "message": f"Lỗi xử lý video: {e}"})
        db.update_recording(recording_id, status="error", processing_note=json.dumps(notes, ensure_ascii=False))
        if schedule_id:
            db.update_schedule_status(schedule_id, "CANCELLED", ended_at=_now())
        return

    manager = ctx.manager
    if not getattr(manager, "started", False):
        return
    try:
        if rec["kind"] == "idle":
            manager.reload_camera(rec["camera_id"])          # camera chuyen sang video nen moi
        elif schedule_id and mode == "replace":
            s = db.get_schedule(schedule_id)
            if s and s["status"] == "PENDING" and datetime.fromisoformat(s["start_at"]) <= datetime.now():
                manager.play_incident(rec["camera_id"], recording_id, schedule_id, mode="replace")
    except Exception:
        logger.exception("Khong kich hoat duoc camera sau khi xu ly %s", recording_id)


def _ffmpeg(ffmpeg: str, path: Path, codec_args: List[str]) -> None:
    tmp = path.with_suffix(".processing.mp4")
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", str(path), *codec_args, "-movflags", "+faststart", str(tmp)]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if res.returncode != 0 or not tmp.exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError((res.stderr or "ffmpeg lỗi").strip()[-300:])
    os.replace(tmp, path)


# ===================================================================== camera (8.4)
CAMERA_ID_RE = __import__("re").compile(r"^[A-Z0-9][A-Z0-9_-]{1,31}$")
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW")
EDITABLE_FIELDS = ("name", "location", "detector", "obstacle_model", "violation_type", "severity", "gap_seconds",
                   "escalate_after_seconds", "source", "fps_sample_rate", "detector_mode")
_CFG_LOCK = threading.Lock()


def _config_path(ctx: AdminContext) -> Path:
    p = Path(getattr(ctx.manager, "config_path", "config/cameras.json"))
    return p if p.is_absolute() else PROJECT_ROOT / p


def _read_config(ctx: AdminContext) -> Dict[str, Any]:
    with open(_config_path(ctx), "r", encoding="utf-8") as f:
        return json.load(f)


def _write_config(ctx: AdminContext, cfg: Dict[str, Any]) -> None:
    """Ghi cameras.json an toan: ghi file tam roi doi ten (khong bao gio de file ghi do dang)."""
    _write_json_atomic(_config_path(ctx), cfg)


VIOLATIONS_PATH = PROJECT_ROOT / "config" / "violations.json"     # test thay bang file tam


def _read_violations() -> Dict[str, Any]:
    try:
        with open(VIOLATIONS_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"violation_types": []}


def _violation_types() -> List[str]:
    return [v["violation_type"] for v in _read_violations().get("violation_types", [])]


def _write_json_atomic(path: Path, data: Dict[str, Any]) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def _clean_camera_fields(data: Dict[str, Any]) -> Dict[str, Any]:
    """Kiem tra + chuan hoa cac truong camera quan tri gui len. Sai -> 400."""
    out: Dict[str, Any] = {}

    def num(key, lo, hi, allow_none=False, as_int=False):
        v = data[key]
        if v in (None, "") and allow_none:
            return None
        try:
            v = float(v)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail=f"{key} phải là số")
        if not lo <= v <= hi:
            raise HTTPException(status_code=400, detail=f"{key} phải trong khoảng {lo}–{hi}")
        return int(v) if as_int or v.is_integer() else v

    for key in EDITABLE_FIELDS:
        if key not in data:
            continue
        v = data[key]
        if key in ("name", "location"):
            v = str(v or "").strip()
            if key == "name" and not v:
                raise HTTPException(status_code=400, detail="Tên camera không được để trống")
            out[key] = v[:200]
        elif key == "detector":
            if v not in ("obstacle", "person", "ppe"):
                raise HTTPException(status_code=400, detail="detector phải là 'obstacle', 'person' hoặc 'ppe'")
            out[key] = v
        elif key == "obstacle_model":
            if v not in ("pallet", "coco"):
                raise HTTPException(status_code=400, detail="obstacle_model phải là 'pallet' hoặc 'coco'")
            out[key] = v
        elif key == "violation_type":
            if v not in _violation_types():
                raise HTTPException(status_code=400, detail=f"Loại vi phạm {v!r} không có trong violations.json")
            out[key] = v
        elif key == "severity":
            v = (v or "").upper() or None
            if v is not None and v not in SEVERITIES:
                raise HTTPException(status_code=400, detail="Mức độ phải là CRITICAL / HIGH / MEDIUM / LOW")
            out[key] = v
        elif key == "gap_seconds":
            out[key] = num(key, 1, 600)
        elif key == "escalate_after_seconds":
            out[key] = num(key, 1, 86400, allow_none=True)
        elif key == "fps_sample_rate":
            out[key] = num(key, 0.2, 5)
        elif key == "detector_mode":
            if v not in ("live", "replay"):
                raise HTTPException(status_code=400, detail="detector_mode phải là 'live' hoặc 'replay'")
            out[key] = v
        elif key == "source":
            if v in (None, ""):
                out[key] = None
            elif isinstance(v, int) or str(v).strip().isdigit():
                out[key] = int(v)                                    # webcam 0, 1...
            elif str(v).strip().lower().startswith(("rtsp://", "rtmp://", "http://", "https://", "udp://", "tcp://")):
                out[key] = str(v).strip()
            else:
                raise HTTPException(status_code=400, detail="Nguồn trực tiếp phải để trống, là số webcam (0) "
                                                            "hoặc địa chỉ rtsp:// / http://")
    return out


def _camera_out(cfg: Dict[str, Any], s: Dict[str, Any]) -> Dict[str, Any]:
    zones = cfg.get("danger_zones", [])
    return {
        **{k: cfg.get(k) for k in ("camera_id", "name", "location", "frame_size", *EDITABLE_FIELDS[2:])},
        "zones": [{"zone_id": z.get("zone_id"), "name": z.get("name"), "points": len(z.get("polygon", [])),
                   "rules": z.get("rules") or []} for z in zones],
        "state": s.get("state"), "mode": s.get("mode"), "recording_id": s.get("recording_id"),
        "schedule_id": s.get("schedule_id"), "speed": s.get("speed"), "online": s.get("online"),
        "last_error": s.get("last_error"), "video_second": s.get("video_second"),
        "ongoing_event_ids": s.get("ongoing_event_ids", []), "queue": s.get("queue", []),
    }


@router.get("/cameras")
def admin_cameras(_: str = Depends(require_admin), ctx: AdminContext = Depends(get_ctx)) -> List[Dict[str, Any]]:
    status = {s["camera_id"]: s for s in ctx.manager.status()}
    return [_camera_out(cfg, status.get(cfg["camera_id"], {})) for cfg in ctx.manager.camera_configs()]


@router.get("/options")
def admin_options(_: str = Depends(require_admin)) -> Dict[str, Any]:
    """Danh sach lua chon cho form camera."""
    return {"violation_types": _violation_types(), "severities": list(SEVERITIES),
            "detectors": ["obstacle", "person", "ppe"], "obstacle_models": ["pallet", "coco"]}


def _apply_camera_change(ctx: AdminContext, camera_id: str, new_cfg: Dict[str, Any]) -> None:
    """Sau khi ghi cameras.json: dong bo bang cameras + camera dang chay nap lai cau hinh."""
    manager = ctx.manager
    if hasattr(manager, "sync_camera_row"):
        manager.sync_camera_row(new_cfg)
    if getattr(manager, "started", False):
        if camera_id in getattr(manager, "workers", {}):
            manager.reload_camera(camera_id)
        else:
            manager.start(camera_id)          # camera moi them -> bat luon


@router.put("/cameras/{camera_id}")
def update_camera(camera_id: str, data: Dict[str, Any], _: str = Depends(require_admin),
                  ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    """Sua camera: ghi cameras.json + reload_camera. Vung nguy hiem / luat sua o man hinh ve vung (8c)."""
    changes = _clean_camera_fields(data)
    with _CFG_LOCK:
        cfg = _read_config(ctx)
        cam = next((c for c in cfg.get("cameras", []) if c["camera_id"] == camera_id), None)
        if cam is None:
            raise HTTPException(status_code=404, detail=f"Không có camera {camera_id}")
        for k, v in changes.items():
            if v is None and k in ("severity",):
                cam.pop(k, None)
            else:
                cam[k] = v
        _write_config(ctx, cfg)
    _apply_camera_change(ctx, camera_id, cam)
    logger.info("Sua camera %s: %s", camera_id, sorted(changes))
    return {"ok": True, "camera": cam}


@router.post("/cameras")
def create_camera(data: Dict[str, Any], _: str = Depends(require_admin),
                  ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    """Them camera moi (chua co vung nguy hiem -> chi phat video, ve vung o 8c)."""
    camera_id = str(data.get("camera_id", "")).strip().upper()
    if not CAMERA_ID_RE.match(camera_id):
        raise HTTPException(status_code=400, detail="Mã camera chỉ gồm chữ in hoa, số, '-' hoặc '_' (VD CAM-04)")
    fields = _clean_camera_fields({"name": data.get("name") or camera_id, "detector": "obstacle",
                                   "obstacle_model": "pallet", "violation_type": "PATHWAY_OBSTRUCTION",
                                   "gap_seconds": 5, "fps_sample_rate": 1, **data})
    try:
        fs = [int(x) for x in (data.get("frame_size") or [1280, 720])][:2]
        assert len(fs) == 2 and all(16 <= x <= 7680 for x in fs)
    except (TypeError, ValueError, AssertionError):
        raise HTTPException(status_code=400, detail="frame_size phải là [rộng, cao] tính bằng pixel")
    with _CFG_LOCK:
        cfg = _read_config(ctx)
        if any(c["camera_id"] == camera_id for c in cfg.get("cameras", [])):
            raise HTTPException(status_code=409, detail=f"Camera {camera_id} đã tồn tại")
        cam = {"camera_id": camera_id, "name": fields.pop("name"), "location": fields.pop("location", ""),
               "video_path": "", "virtual_start_time": "00:00:00", "fps_sample_rate": fields.pop("fps_sample_rate", 1),
               **fields, "escalate_after_seconds": fields.get("escalate_after_seconds"),
               "source": fields.get("source"), "frame_size": fs, "danger_zones": []}
        if not cam.get("severity"):
            cam.pop("severity", None)
        cfg.setdefault("cameras", []).append(cam)
        _write_config(ctx, cfg)
    _apply_camera_change(ctx, camera_id, cam)
    logger.info("Them camera %s", camera_id)
    return {"ok": True, "camera": cam}


@router.post("/cameras/{camera_id}/{action}")
def camera_action(camera_id: str, action: str, data: Optional[Dict[str, Any]] = None,
                  _: str = Depends(require_admin), ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    """Bat / tat / khoi dong lai camera, doi toc do phat (demo)."""
    manager = ctx.manager
    if manager.camera_config(camera_id) is None:
        raise HTTPException(status_code=404, detail=f"Không có camera {camera_id}")
    if not getattr(manager, "started", False):
        raise HTTPException(status_code=409, detail="Camera ảo đang tắt trên máy chủ (ENABLE_VIRTUAL_CAMERAS=false)")
    try:
        if action == "start":
            manager.start(camera_id)
        elif action == "stop":
            manager.stop(camera_id)
        elif action == "restart":
            manager.restart(camera_id)
        elif action == "speed":
            speed = float((data or {}).get("speed", 0))
            if not 0.25 <= speed <= 10:
                raise HTTPException(status_code=400, detail="Tốc độ phải trong khoảng 0.25–10")
            manager.set_speed(camera_id, speed)
        else:
            raise HTTPException(status_code=404, detail=f"Không có thao tác {action}")
    except KeyError as e:
        raise HTTPException(status_code=409, detail=str(e))
    logger.info("Camera %s: %s %s", camera_id, action, data or "")
    status = next((s for s in manager.status() if s["camera_id"] == camera_id), {})
    return {"ok": True, "camera_id": camera_id, "action": action, "state": status.get("state"),
            "speed": status.get("speed")}


# ===================================================================== thu vien
@router.get("/recordings")
def list_recordings(camera_id: Optional[str] = None, kind: Optional[str] = None, _: str = Depends(require_admin),
                    ctx: AdminContext = Depends(get_ctx)) -> List[Dict[str, Any]]:
    rows = ctx.db.get_recordings(camera_id=camera_id, kind=kind)
    rows.sort(key=lambda r: r["recording_id"], reverse=True)
    active = {}
    for cam in {r["camera_id"] for r in rows}:
        idle = ctx.db.get_idle_recording(cam)
        active[cam] = idle["recording_id"] if idle else None
    playing = _playing_ids(ctx)
    return [_recording_out(r, active.get(r["camera_id"]), playing) for r in rows]


@router.get("/recordings/{recording_id}")
def get_recording(recording_id: str, _: str = Depends(require_admin),
                  ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    rec = ctx.db.get_recording(recording_id)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Không có video {recording_id}")
    idle = ctx.db.get_idle_recording(rec["camera_id"])
    return _recording_out(rec, idle["recording_id"] if idle else None, _playing_ids(ctx))


@router.post("/recordings/{recording_id}/set-idle")
def set_idle(recording_id: str, _: str = Depends(require_admin),
             ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    """8.2 'Dat lam video nen': video nen nay thanh video nen dang dung cua camera, camera doi ngay."""
    rec = ctx.db.get_recording(recording_id)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Không có video {recording_id}")
    if rec["kind"] != "idle":
        raise HTTPException(status_code=400, detail="Chỉ video nền mới đặt làm video nền được "
                                                    "(video sự cố có vi phạm sẽ làm camera báo động liên tục)")
    if rec["status"] != "ready":
        raise HTTPException(status_code=409, detail=f"Video {recording_id} chưa sẵn sàng ({rec['status']})")
    ctx.db.set_active_idle(rec["camera_id"], recording_id)
    if getattr(ctx.manager, "started", False) and rec["camera_id"] in getattr(ctx.manager, "workers", {}):
        ctx.manager.reload_camera(rec["camera_id"])
    return {"ok": True, "camera_id": rec["camera_id"], "recording_id": recording_id}


@router.delete("/recordings/{recording_id}")
def delete_recording(recording_id: str, _: str = Depends(require_admin),
                     ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    """Xoa video: KHONG cho xoa video dang phat / dang co lich cho / dang la video nen cua camera."""
    rec = ctx.db.get_recording(recording_id)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Không có video {recording_id}")
    if recording_id in _playing_ids(ctx):
        raise HTTPException(status_code=409, detail=f"{recording_id} đang phát trên camera, không xóa được")
    usage = ctx.db.recording_usage(recording_id)
    if usage["active_schedules"]:
        raise HTTPException(status_code=409, detail=f"{recording_id} đang có {usage['active_schedules']} lịch "
                                                    f"chờ/đang phát – hủy lịch trước khi xóa")
    idle = ctx.db.get_idle_recording(rec["camera_id"])
    if rec["status"] == "processing":
        raise HTTPException(status_code=409, detail=f"{recording_id} đang được xử lý, chờ xử lý xong rồi xóa")
    if idle and idle["recording_id"] == recording_id:
        raise HTTPException(status_code=409, detail=f"{recording_id} đang là video nền của {rec['camera_id']} – "
                                                    f"đặt video nền khác trước khi xóa")
    ctx.db.delete_recording(recording_id)
    removed_file = False
    path = ctx.abs_path(rec["file_path"])
    try:   # chi xoa file nam trong thu muc video va khong con dong nao khac dung chung file
        inside = path.resolve().is_relative_to(ctx.video_dir.resolve())
        if inside and usage["same_file"] <= 1 and path.exists():
            path.unlink()
            removed_file = True
    except OSError as e:
        logger.warning("Khong xoa duoc file %s: %s", path, e)
    logger.info("Xoa video %s (file %s, %d su kien tham chieu)", recording_id, "da xoa" if removed_file else "giu",
                usage["events"])
    return {"ok": True, "recording_id": recording_id, "file_deleted": removed_file,
            "events_without_video": usage["events"]}


@router.post("/recordings")
def upload_recording(
    file: UploadFile = File(...),
    camera_id: str = Form(...),
    kind: str = Form(...),
    start_at: Optional[str] = Form(None),
    library_only: bool = Form(False),
    mode: str = Form("queue"),
    _: str = Depends(require_admin),
    ctx: AdminContext = Depends(get_ctx),
) -> Dict[str, Any]:
    """Upload mp4. Tra ve ngay (status 'processing'); xu ly nen roi chuyen 'ready' / 'error'."""
    _camera_cfg(ctx, camera_id)
    if kind not in ("idle", "incident"):
        raise HTTPException(status_code=400, detail="Loại video phải là 'idle' (nền) hoặc 'incident' (sự cố)")
    if mode not in ("queue", "replace"):
        raise HTTPException(status_code=400, detail="mode phải là 'queue' hoặc 'replace'")
    if not (file.filename or "").lower().endswith(".mp4"):
        raise HTTPException(status_code=400, detail="Chỉ nhận file .mp4")
    schedule = kind == "incident" and not library_only
    start = _parse_start(start_at) if schedule else None

    head = file.file.read(12)
    if len(head) < 12 or head[4:8] != b"ftyp":
        raise HTTPException(status_code=400, detail="File không phải video MP4 hợp lệ")

    # Ten file an toan do server dat (khong dung ten nguoi dung gui)
    ctx.video_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = ctx.video_dir / f"{camera_id}_{stamp}.mp4"
    n = 2
    while dest.exists():
        dest = ctx.video_dir / f"{camera_id}_{stamp}_{n}.mp4"
        n += 1
    limit = MAX_UPLOAD_MB * 1024 * 1024
    size = 0
    try:
        with open(dest, "wb") as out:
            out.write(head)
            size = len(head)
            while True:
                chunk = file.file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > limit:
                    raise HTTPException(status_code=413, detail=f"File vượt quá {MAX_UPLOAD_MB}MB")
                out.write(chunk)
        info = probe_video(str(dest))
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise
    except ValueError as e:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Không đọc được video: {e}")

    rec_id = ctx.db.insert_recording({
        "camera_id": camera_id, "file_path": ctx.rel_path(dest), "kind": kind, "status": "processing",
        "duration_seconds": info["duration_seconds"], "fps": info["fps"], "width": info["width"],
        "height": info["height"],
    })
    schedule_id = ctx.db.insert_schedule(camera_id, rec_id, start) if schedule else None
    logger.info("Upload %s -> %s (%s, %.1fMB, lich %s, %s)", file.filename, rec_id, kind, size / 1e6,
                schedule_id, mode)
    ctx.submit(process_recording, ctx, rec_id, mode, schedule_id)
    rec = ctx.db.get_recording(rec_id)
    return {"recording": _recording_out(rec), "schedule_id": schedule_id,
            "start_at": start.isoformat() if start else None, "size_bytes": size}


# ===================================================================== lich phat
class PreviewRequest(BaseModel):
    camera_id: str
    start_at: Optional[str] = None
    duration_seconds: float = 0


def busy_intervals(ctx: AdminContext, camera_id: str, now: datetime) -> List[Dict[str, Any]]:
    """Cac khoang camera da ban: video su co dang phat + lich dang cho (gio du kien)."""
    out = []
    st = next((s for s in ctx.manager.status() if s["camera_id"] == camera_id), None)
    if st and st.get("mode") == "incident" and st.get("duration"):
        remain = max(0.0, (st["duration"] - (st.get("position") or 0)) / (st.get("speed") or 1))
        out.append({"schedule_id": st.get("schedule_id"), "recording_id": st.get("recording_id"), "state": "PLAYING",
                    "start": now, "end": now + timedelta(seconds=remain)})
    for q in ctx.manager.get_queue(camera_id):
        out.append({"schedule_id": q["schedule_id"], "recording_id": q["recording_id"], "state": q["state"],
                    "start": datetime.fromisoformat(q["expected_start"]),
                    "end": datetime.fromisoformat(q["expected_end"])})
    out.sort(key=lambda x: x["start"])
    return out


@router.post("/schedules/preview")
def preview_schedule(req: PreviewRequest, _: str = Depends(require_admin),
                     ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    """Neu lich bat dau luc start_at thi co trung khong, va (neu xep sau) du kien phat luc nao."""
    _camera_cfg(ctx, req.camera_id)
    now = _now()
    start = _parse_start(req.start_at)
    cursor = start
    conflicts = []
    for b in busy_intervals(ctx, req.camera_id, now):
        if b["start"] <= cursor < b["end"]:
            conflicts.append({k: (v.isoformat(timespec="seconds") if isinstance(v, datetime) else v)
                              for k, v in b.items()})
            cursor = b["end"]
    end = cursor + timedelta(seconds=req.duration_seconds or 0)
    return {"camera_id": req.camera_id, "requested_start": start.isoformat(timespec="seconds"),
            "busy": bool(conflicts), "busy_until": cursor.isoformat(timespec="seconds") if conflicts else None,
            "expected_start": cursor.isoformat(timespec="seconds"), "expected_end": end.isoformat(timespec="seconds"),
            "conflicts": conflicts}


@router.get("/schedules")
def list_schedules(camera_id: Optional[str] = None, status: Optional[str] = None, limit: int = 100,
                   _: str = Depends(require_admin), ctx: AdminContext = Depends(get_ctx)) -> List[Dict[str, Any]]:
    rows = ctx.db.get_schedules(camera_id=camera_id, status=status.upper() if status else None, limit=limit)
    expected: Dict[str, Dict[str, Any]] = {}
    for cam in {r["camera_id"] for r in rows if r["status"] == "PENDING"}:
        try:
            for q in ctx.manager.get_queue(cam):
                expected[q["schedule_id"]] = q
        except Exception:
            logger.exception("Khong lay duoc hang cho %s", cam)
    out = []
    for r in rows:
        q = expected.get(r["schedule_id"], {})
        out.append({**r, "status_vi": STATUS_VI.get(r["status"], r["status"]),
                    "file_name": Path(r["file_path"]).name if r.get("file_path") else None,
                    "expected_start": q.get("expected_start"), "expected_end": q.get("expected_end"),
                    "queue_state": q.get("state")})
    return out


class ScheduleRequest(BaseModel):
    camera_id: str
    recording_id: str
    start_at: Optional[str] = None
    mode: str = "queue"


def _create_schedule(ctx: AdminContext, camera_id: str, recording_id: str, start: datetime, mode: str) -> str:
    rec = ctx.db.get_recording(recording_id)
    if not rec:
        raise HTTPException(status_code=404, detail=f"Không có video {recording_id}")
    if rec["camera_id"] != camera_id:
        raise HTTPException(status_code=400, detail=f"Video {recording_id} thuộc {rec['camera_id']}")
    if rec["kind"] != "incident":
        raise HTTPException(status_code=400, detail="Chỉ lên lịch được video sự cố (video nền phát liên tục)")
    if rec["status"] != "ready":
        raise HTTPException(status_code=409, detail=f"Video {recording_id} chưa sẵn sàng ({rec['status']})")
    if mode not in ("queue", "replace"):
        raise HTTPException(status_code=400, detail="mode phải là 'queue' hoặc 'replace'")
    sid = ctx.db.insert_schedule(camera_id, recording_id, start)
    if start <= datetime.now() and getattr(ctx.manager, "started", False):
        try:   # phat ngay: dua thang vao hang cho (khong doi bo hen gio 1s)
            ctx.manager.play_incident(camera_id, recording_id, sid, mode=mode)
        except Exception as e:
            logger.warning("play_incident %s loi (de bo hen gio xu ly): %s", sid, e)
    return sid


@router.post("/schedules")
def create_schedule(req: ScheduleRequest, _: str = Depends(require_admin),
                    ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    _camera_cfg(ctx, req.camera_id)
    sid = _create_schedule(ctx, req.camera_id, req.recording_id, _parse_start(req.start_at), req.mode)
    return {"schedule_id": sid, "schedule": ctx.db.get_schedule(sid)}


@router.post("/schedules/{schedule_id}/cancel")
def cancel_schedule(schedule_id: str, _: str = Depends(require_admin),
                    ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    s = ctx.db.get_schedule(schedule_id)
    if not s:
        raise HTTPException(status_code=404, detail=f"Không có lịch {schedule_id}")
    if s["status"] == "PENDING":
        ctx.manager.cancel_schedule(schedule_id)
        return {"ok": True, "action": "cancelled", "schedule": ctx.db.get_schedule(schedule_id)}
    if s["status"] == "PLAYING":
        cur = next((x for x in ctx.manager.status() if x["camera_id"] == s["camera_id"]), {})
        if cur.get("schedule_id") == schedule_id and ctx.manager.cancel_incident(s["camera_id"]):
            return {"ok": True, "action": "stopped", "schedule": ctx.db.get_schedule(schedule_id)}
    raise HTTPException(status_code=409, detail=f"Lịch {schedule_id} đang ở trạng thái {STATUS_VI.get(s['status'], s['status'])}, không hủy được")


@router.post("/schedules/{schedule_id}/replay")
def replay_schedule(schedule_id: str, _: str = Depends(require_admin),
                    ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    s = ctx.db.get_schedule(schedule_id)
    if not s:
        raise HTTPException(status_code=404, detail=f"Không có lịch {schedule_id}")
    sid = _create_schedule(ctx, s["camera_id"], s["recording_id"], _now(), "queue")
    return {"schedule_id": sid, "schedule": ctx.db.get_schedule(sid)}


# ===================================================================== 8c: ve vung nguy hiem (8.5 + 11.1)
ZONE_ID_RE = __import__("re").compile(r"^[A-Z0-9][A-Z0-9_]{1,39}$")


@router.get("/cameras/{camera_id}/frame")
def camera_frame(camera_id: str, recording_id: Optional[str] = None, second: float = 1.0,
                 _: str = Depends(require_admin), ctx: AdminContext = Depends(get_ctx)) -> Response:
    """1 frame JPG o DO PHAN GIAI GOC cua video nen (hoac video chi dinh) - nen de ve vung nguy hiem."""
    _camera_cfg(ctx, camera_id)
    rec = ctx.db.get_recording(recording_id) if recording_id else ctx.db.get_idle_recording(camera_id)
    if not rec or rec["camera_id"] != camera_id:
        raise HTTPException(status_code=404, detail=f"{camera_id} chưa có video nền để lấy ảnh vẽ vùng")
    cap = cv2.VideoCapture(str(ctx.abs_path(rec["file_path"])))
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total <= 0:
            raise HTTPException(status_code=422, detail=f"Không đọc được video {rec['recording_id']}")
        cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, min(total - 1, int(second * fps))))
        ok, frame = cap.read()
    finally:
        cap.release()
    if not ok:
        raise HTTPException(status_code=422, detail=f"Không đọc được frame giây {second} của {rec['recording_id']}")
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
    h, w = frame.shape[:2]
    return Response(content=buf.tobytes(), media_type="image/jpeg", headers={
        "X-Frame-Width": str(w), "X-Frame-Height": str(h), "X-Recording-Id": rec["recording_id"],
        "X-Duration": str(rec.get("duration_seconds") or 0), "Cache-Control": "no-store"})


def _clean_zones(raw: Any, frame_size: List[int]) -> List[Dict[str, Any]]:
    """Kiem tra danh sach vung + luat quan tri gui len. Sai -> 400 kem ly do."""
    if not isinstance(raw, list):
        raise HTTPException(status_code=400, detail="zones phải là danh sách")
    w, h = frame_size
    types = set(_violation_types())
    seen = set()
    out = []
    for i, z in enumerate(raw, 1):
        zid = str(z.get("zone_id", "")).strip().upper()
        if not ZONE_ID_RE.match(zid):
            raise HTTPException(status_code=400, detail=f"Vùng {i}: mã vùng chỉ gồm chữ in hoa, số, '_' (VD ZONE_LOI_RA)")
        if zid in seen:
            raise HTTPException(status_code=400, detail=f"Mã vùng {zid} bị trùng")
        seen.add(zid)
        name = str(z.get("name", "")).strip()
        if not name:
            raise HTTPException(status_code=400, detail=f"Vùng {zid}: chưa đặt tên")
        try:
            pts = [[int(round(float(p[0]))), int(round(float(p[1])))] for p in z.get("polygon", [])]
        except (TypeError, ValueError, IndexError):
            raise HTTPException(status_code=400, detail=f"Vùng {zid}: tọa độ điểm không hợp lệ")
        if len(pts) < 3:
            raise HTTPException(status_code=400, detail=f"Vùng {zid}: cần ít nhất 3 điểm")
        if any(not (0 <= x <= w and 0 <= y <= h) for x, y in pts):
            raise HTTPException(status_code=400, detail=f"Vùng {zid}: có điểm nằm ngoài khung {w}x{h}")
        if abs(cv2.contourArea(np.array(pts, dtype=np.int32))) < 100:
            raise HTTPException(status_code=400, detail=f"Vùng {zid}: vùng quá nhỏ / các điểm thẳng hàng")
        rules = []
        for r in z.get("rules") or []:
            det = r.get("detector")
            if det not in ("obstacle", "person", "ppe"):
                raise HTTPException(status_code=400, detail=f"Vùng {zid}: detector phải là obstacle hoặc person")
            vt = r.get("violation_type")
            if vt not in types:
                raise HTTPException(status_code=400, detail=f"Vùng {zid}: loại vi phạm {vt!r} không có trong bảng mức độ")
            rule = {"detector": det, "violation_type": vt}
            if det == "obstacle":
                model = r.get("model") or "pallet"
                if model not in ("pallet", "coco"):
                    raise HTTPException(status_code=400, detail=f"Vùng {zid}: model phải là pallet hoặc coco")
                rule["model"] = model
            sev = (r.get("severity") or "").upper()
            if sev:
                if sev not in SEVERITIES:
                    raise HTTPException(status_code=400, detail=f"Vùng {zid}: mức độ không hợp lệ")
                rule["severity"] = sev
            if any(x["detector"] == rule["detector"] and x["violation_type"] == vt for x in rules):
                raise HTTPException(status_code=400, detail=f"Vùng {zid}: luật {det} → {vt} bị trùng")
            rules.append(rule)
        zone = {"zone_id": zid, "name": name[:120], "description": str(z.get("description", ""))[:300],
                "polygon": pts, "rules": rules}
        if z.get("severity") in SEVERITIES:
            zone["severity"] = z["severity"]
        out.append(zone)
    return out


@router.put("/cameras/{camera_id}/zones")
def save_zones(camera_id: str, data: Dict[str, Any], _: str = Depends(require_admin),
               ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    """Luu vung nguy hiem + luat tung vung (toa do theo do phan giai GOC frame_size) -> reload camera."""
    try:
        fs = [int(x) for x in data.get("frame_size") or []][:2]
        assert len(fs) == 2 and all(16 <= x <= 7680 for x in fs)
    except (TypeError, ValueError, AssertionError):
        raise HTTPException(status_code=400, detail="frame_size phải là [rộng, cao] tính bằng pixel")
    zones = _clean_zones(data.get("zones"), fs)
    with _CFG_LOCK:
        cfg = _read_config(ctx)
        cam = next((c for c in cfg.get("cameras", []) if c["camera_id"] == camera_id), None)
        if cam is None:
            raise HTTPException(status_code=404, detail=f"Không có camera {camera_id}")
        cam["frame_size"] = fs
        cam["danger_zones"] = zones
        _write_config(ctx, cfg)
    _apply_camera_change(ctx, camera_id, cam)
    logger.info("Luu %d vung cho %s (%dx%d)", len(zones), camera_id, *fs)
    return {"ok": True, "camera_id": camera_id, "frame_size": fs, "zones": zones}


# ===================================================================== 8c: bang muc do vi pham (11.2)
SOUNDS = ("repeat", "once", "none")
VIOLATION_ID_RE = __import__("re").compile(r"^[A-Z][A-Z0-9_]{2,60}$")


def _clean_violation(data: Dict[str, Any], base: Dict[str, Any]) -> Dict[str, Any]:
    from src.cv_engine.event_tracker import SEVERITY_DEFAULTS

    v = dict(base)
    if "name" in data:
        v["name"] = str(data["name"] or "").strip()[:150]
    if not v.get("name"):
        raise HTTPException(status_code=400, detail="Tên loại vi phạm không được để trống")
    if "severity" in data:
        sev = str(data["severity"] or "").upper()
        if sev not in SEVERITIES:
            raise HTTPException(status_code=400, detail="Mức độ phải là CRITICAL / HIGH / MEDIUM / LOW")
        if sev != v.get("severity"):                 # doi muc do -> nhan gia tri mac dinh cua muc moi neu khong gui kem
            for k, d in SEVERITY_DEFAULTS[sev].items():
                if k not in data:
                    v[k] = d
        v["severity"] = sev
    if "escalate_after_seconds" in data:
        e = data["escalate_after_seconds"]
        if e in (None, ""):
            v["escalate_after_seconds"] = None       # khong leo thang
        else:
            try:
                e = float(e)
            except (TypeError, ValueError):
                raise HTTPException(status_code=400, detail="Ngưỡng leo thang phải là số giây")
            if not 1 <= e <= 86400:
                raise HTTPException(status_code=400, detail="Ngưỡng leo thang phải từ 1 tới 86400 giây")
            v["escalate_after_seconds"] = int(e) if e.is_integer() else e
    if "popup" in data:
        v["popup"] = bool(data["popup"])
    if "sound" in data:
        if data["sound"] not in SOUNDS:
            raise HTTPException(status_code=400, detail="Âm báo phải là repeat / once / none")
        v["sound"] = data["sound"]
    if "color_code" in data:
        if not __import__("re").match(r"^#[0-9A-Fa-f]{6}$", str(data["color_code"] or "")):
            raise HTTPException(status_code=400, detail="Màu phải có dạng #RRGGBB")
        v["color_code"] = data["color_code"].upper()
    for k in ("description", "penalty"):
        if k in data:
            v[k] = str(data[k] or "")[:1000]
    return v


def _after_violations_change(ctx: AdminContext, violation: Dict[str, Any]) -> None:
    """Dong bo DB (Agent doc bang violation_types) + camera ap dung nguong moi."""
    try:
        ctx.db.upsert_violation_type(violation)
    except Exception:
        logger.exception("Khong dong bo violation_types")
    manager = ctx.manager
    if hasattr(manager, "_policy"):
        from src.cv_engine.event_tracker import ViolationPolicy
        manager._policy = ViolationPolicy(path=str(VIOLATIONS_PATH))
    if getattr(manager, "started", False):
        for cam_id in list(getattr(manager, "workers", {})):
            manager.reload_camera(cam_id)


@router.get("/violations")
def list_violations(_: str = Depends(require_admin)) -> List[Dict[str, Any]]:
    from src.cv_engine.event_tracker import ViolationPolicy

    data = _read_violations().get("violation_types", [])
    policy = ViolationPolicy(data)
    out = []
    for v in data:
        info = policy.info(v["violation_type"])                  # gia tri da dien mac dinh
        out.append({**v, "escalate_after_seconds": info["escalate_after_seconds"], "popup": info["popup"],
                    "sound": info["sound"], "color_code": info["color_code"]})
    return out


@router.put("/violations/{violation_type}")
def update_violation(violation_type: str, data: Dict[str, Any], _: str = Depends(require_admin),
                     ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    with _CFG_LOCK:
        cfg = _read_violations()
        items = cfg.get("violation_types", [])
        idx = next((i for i, v in enumerate(items) if v["violation_type"] == violation_type), None)
        if idx is None:
            raise HTTPException(status_code=404, detail=f"Không có loại vi phạm {violation_type}")
        items[idx] = _clean_violation(data, items[idx])
        _write_json_atomic(VIOLATIONS_PATH, cfg)
    _after_violations_change(ctx, items[idx])
    logger.info("Sua loai vi pham %s: %s", violation_type, sorted(data))
    return {"ok": True, "violation": items[idx]}


@router.post("/violations")
def create_violation(data: Dict[str, Any], _: str = Depends(require_admin),
                     ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    from src.cv_engine.event_tracker import SEVERITY_DEFAULTS

    vt = str(data.get("violation_type", "")).strip().upper()
    if not VIOLATION_ID_RE.match(vt):
        raise HTTPException(status_code=400, detail="Mã loại vi phạm chỉ gồm chữ in hoa, số, '_' (VD FORKLIFT_SPEEDING)")
    sev = str(data.get("severity") or "HIGH").upper()
    if sev not in SEVERITIES:
        raise HTTPException(status_code=400, detail="Mức độ phải là CRITICAL / HIGH / MEDIUM / LOW")
    base = {"violation_type": vt, "name": "", "severity": sev, "description": "", "penalty": "",
            "color_code": "#EF4444", **SEVERITY_DEFAULTS[sev]}
    v = _clean_violation({k: x for k, x in data.items() if k not in ("violation_type", "severity")}, base)
    with _CFG_LOCK:
        cfg = _read_violations()
        if any(x["violation_type"] == vt for x in cfg.get("violation_types", [])):
            raise HTTPException(status_code=409, detail=f"Loại vi phạm {vt} đã tồn tại")
        cfg.setdefault("violation_types", []).append(v)
        _write_json_atomic(VIOLATIONS_PATH, cfg)
    _after_violations_change(ctx, v)
    return {"ok": True, "violation": v}


# ===================================================================== Task 12: quan ly luu tru
EVIDENCE_DIR = PROJECT_ROOT / "storage" / "evidence"      # test thay bang thu muc tam


def _dir_usage(path: Path, suffixes) -> Dict[str, Any]:
    files = [p for p in path.glob("*") if p.is_file() and p.suffix.lower() in suffixes] if path.exists() else []
    return {"count": len(files), "bytes": sum(p.stat().st_size for p in files)}


def _old_evidence(ctx: AdminContext, days: int) -> List[Dict[str, Any]]:
    """Anh bang chung cua su kien DA XU LY (RESOLVED) cu hon `days` ngay, con file tren dia."""
    cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d")
    out = []
    for ev in ctx.db.query_events(status="RESOLVED", limit=100000):
        img = ev.get("evidence_image")
        if not img or (ev.get("date") or "9999") >= cutoff:
            continue
        p = Path(img) if Path(img).is_absolute() else PROJECT_ROOT / img
        try:
            if p.is_file() and p.resolve().is_relative_to(EVIDENCE_DIR.resolve()):
                out.append({"event_id": ev["event_id"], "date": ev["date"], "path": p, "bytes": p.stat().st_size})
        except OSError:
            continue
    return out


@router.get("/storage")
def storage_usage(days: int = 30, _: str = Depends(require_admin),
                  ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    """Dung luong data/videos + storage/evidence, video khong dung, anh bang chung cu co the don."""
    playing = _playing_ids(ctx)
    unused = []
    for r in ctx.db.get_recordings():
        idle = ctx.db.get_idle_recording(r["camera_id"])
        usage = ctx.db.recording_usage(r["recording_id"])
        if (idle and idle["recording_id"] == r["recording_id"]) or usage["events"] or usage["active_schedules"] \
                or r["recording_id"] in playing or r["status"] == "processing":
            continue
        p = ctx.abs_path(r["file_path"])
        unused.append({"recording_id": r["recording_id"], "camera_id": r["camera_id"], "kind": r["kind"],
                       "file_name": p.name, "bytes": p.stat().st_size if p.is_file() else 0})
    old = _old_evidence(ctx, max(0, days))
    return {
        "videos": {"dir": ctx.rel_path(ctx.video_dir), **_dir_usage(ctx.video_dir, {".mp4"})},
        "evidence": {"dir": ctx.rel_path(EVIDENCE_DIR), **_dir_usage(EVIDENCE_DIR, {".jpg", ".jpeg", ".png"})},
        "unused_recordings": unused,
        "old_evidence": {"days": days, "count": len(old), "bytes": sum(o["bytes"] for o in old)},
    }


@router.post("/storage/cleanup-evidence")
def cleanup_evidence(data: Dict[str, Any], _: str = Depends(require_admin),
                     ctx: AdminContext = Depends(get_ctx)) -> Dict[str, Any]:
    """Xoa anh bang chung cua su kien da xu ly (RESOLVED) cu hon N ngay. Su kien van giu trong DB."""
    try:
        days = int(data.get("days", 30))
        assert 1 <= days <= 3650
    except (TypeError, ValueError, AssertionError):
        raise HTTPException(status_code=400, detail="Số ngày phải từ 1 tới 3650")
    removed, freed = [], 0
    for o in _old_evidence(ctx, days):
        try:
            o["path"].unlink()
            ctx.db.set_event_evidence(o["event_id"], "")
            removed.append(o["event_id"])
            freed += o["bytes"]
        except OSError as e:
            logger.warning("Khong xoa duoc anh %s: %s", o["path"], e)
    logger.info("Don %d anh bang chung (su kien da xu ly > %d ngay), giai phong %d byte", len(removed), days, freed)
    return {"ok": True, "removed": removed, "freed_bytes": freed}
