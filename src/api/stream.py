"""
Router stream.py (Task 7 - Camera ao): API trang thai camera & luong canh bao realtime (SSE).

| Endpoint                                   | Tac dung                                                              |
|--------------------------------------------|-----------------------------------------------------------------------|
| GET /api/v1/cameras/status                 | Trang thai moi camera + `url` video dang phat + `video_offset` (so    |
|                                            | giay da phat TINH TOI LUC GOI) + `server_time` -> web mo giua chung   |
|                                            | van tua dung cho                                                      |
| GET /api/v1/alerts/stream[?camera_id=]     | SSE: moi alert gui `event: <type>\\ndata: <json>\\n\\n`, `: ping` 15s  |
| GET /api/v1/cameras/{id}/timeline?date=    | Doan video da phat (playback_log) + su kien + lich sap toi trong ngay |
| GET /api/v1/events/{id}/playback           | `{url, seek_second}` cua video chua su kien (theo recording_id)       |

Video phuc vu qua mount `/data` co san (StaticFiles ho tro HTTP Range -> trinh duyet tua duoc).
SSE chi gui DUONG DAN video, khong gui du lieu video.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from datetime import date as date_cls, datetime
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from src.services import alert_bus

logger = logging.getLogger("api.stream")

router = APIRouter(prefix="/api/v1", tags=["camera-ao"])

PING_SECONDS = 15.0      # giu ket noi SSE (proxy / trinh duyet hay cat ket noi im lang lau)
SSE_RETRY_MS = 3000      # trinh duyet tu ket noi lai sau 3s neu rot


# ------------------------------------------------------------ phu thuoc (de test thay the)
def get_manager():
    from src.cv_engine.camera_manager import camera_manager
    return camera_manager


def get_db():
    from src.database.db_manager import db_manager
    return db_manager


def get_bus() -> alert_bus.AlertBus:
    return alert_bus.get_bus()


def _url(file_path: Optional[str]) -> Optional[str]:
    if not file_path:
        return None
    return "/" + file_path.replace("\\", "/").lstrip("/")


# =============================================================== trang thai
@router.get("/cameras/status")
def cameras_status(manager=Depends(get_manager)) -> Dict[str, Any]:
    """Trang thai camera ao. `video_offset` = vi tri dang phat trong video tai thoi diem goi API."""
    now = datetime.now()
    cameras = []
    for s in manager.status():
        cam = dict(s)
        cam["url"] = cam.get("url") or _url(cam.get("file_path"))
        cam["video_offset"] = round(float(cam.get("position") or 0.0), 2)
        cam["loop"] = cam.get("mode") == "idle"        # web bat <video loop> cho video nen
        # Vung nguy hiem de web ve polygon len canvas (toa do theo frame_size goc cua camera)
        cfg = manager.camera_config(cam["camera_id"]) if hasattr(manager, "camera_config") else None
        if cfg:
            cam["frame_size"] = cfg.get("frame_size")
            cam["zones"] = [{"zone_id": z.get("zone_id"), "name": z.get("name"), "polygon": z.get("polygon", [])}
                            for z in cfg.get("danger_zones", [])]
        cameras.append(cam)
    return {"server_time": now.isoformat(timespec="milliseconds"), "enabled": bool(getattr(manager, "started", False)),
            "cameras": cameras}


# ===================================================================== SSE
def _sse(alert: Dict[str, Any]) -> str:
    data = json.dumps(alert, ensure_ascii=False, default=str)
    return f"event: {alert.get('type', 'message')}\ndata: {data}\n\n"


@router.get("/alerts/stream")
async def alerts_stream(request: Request, camera_id: Optional[str] = Query(None),
                        bus: alert_bus.AlertBus = Depends(get_bus)):
    """Luong canh bao realtime (Server-Sent Events). Moi tab trinh duyet = 1 subscriber rieng."""
    sub = bus.subscribe(camera_id=camera_id, loop=asyncio.get_running_loop())

    async def events():
        try:
            yield f"retry: {SSE_RETRY_MS}\n: ket noi #{sub.id}{' camera ' + camera_id if camera_id else ''}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                alert = await sub.aget(timeout=PING_SECONDS)
                if alert is None:
                    if sub.closed:               # server dang tat
                        break
                    yield ": ping\n\n"
                    continue
                yield _sse(alert)
        except asyncio.CancelledError:          # trinh duyet dong tab
            pass
        finally:
            bus.unsubscribe(sub)

    return StreamingResponse(events(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"})


# ================================================================ dong thoi gian
@router.get("/cameras/{camera_id}/timeline")
def camera_timeline(camera_id: str, date: Optional[str] = Query(None, description="YYYY-MM-DD, mac dinh hom nay"),
                    db=Depends(get_db), manager=Depends(get_manager)) -> Dict[str, Any]:
    """Cac doan video da phat + su kien + lich sap toi cua 1 camera trong 1 ngay (cho dong thoi gian)."""
    day = date or date_cls.today().isoformat()
    try:
        date_cls.fromisoformat(day)
    except ValueError:
        raise HTTPException(status_code=400, detail="date phai co dang YYYY-MM-DD")

    segments = []
    for p in db.get_playbacks(camera_id, day):
        segments.append({
            "recording_id": p["recording_id"], "kind": p.get("kind") or ("live" if p["recording_id"] == "LIVE" else None),
            "schedule_id": p.get("schedule_id"), "file_path": p.get("file_path"), "url": _url(p.get("file_path")),
            "started_at": p["started_at"], "ended_at": p.get("ended_at"),   # ended_at null = dang phat
        })

    events = []
    for ev in db.query_events(camera_id=camera_id, date=day, limit=1000):
        events.append({
            "event_id": ev["event_id"], "violation_type": ev["violation_type"],
            "violation_name": ev.get("violation_name"), "severity": ev.get("severity"),
            "lifecycle_status": ev.get("lifecycle_status"), "status": ev.get("status"),
            "start_at": f"{day}T{ev['start_timestamp']}" if len(str(ev.get("start_timestamp", ""))) == 8 else ev.get("start_timestamp"),
            "end_at": f"{day}T{ev['end_timestamp']}" if len(str(ev.get("end_timestamp", ""))) == 8 else ev.get("end_timestamp"),
            "duration_seconds": ev.get("duration_seconds"), "recording_id": ev.get("recording_id"),
            "start_second": ev.get("start_second"), "evidence_image": _url(ev.get("evidence_image")),
        })
    events.sort(key=lambda e: e["start_at"] or "")

    upcoming = []
    try:
        for q in manager.get_queue(camera_id):
            if str(q.get("expected_start", ""))[:10] == day:
                upcoming.append({k: q.get(k) for k in ("schedule_id", "recording_id", "state", "start_at",
                                                        "expected_start", "expected_end")})
    except Exception:
        logger.exception("Khong lay duoc hang cho cua %s", camera_id)

    return {"camera_id": camera_id, "date": day, "segments": segments, "events": events, "upcoming": upcoming}


# ================================================================ khung khi xem lai
BOX_STEP = 0.5                       # giay giua 2 lan phan tich
_BOX_CACHE: Dict[str, Any] = {}      # (video + cau hinh vung) -> ket qua
_BOX_LOCK = threading.Lock()         # moi luc chi phan tich 1 video


def _analyze_video(cfg: Dict[str, Any], file_path: str) -> Dict[str, Any]:
    """Chay detector cua camera tren ca video -> khung theo tung moc thoi gian."""
    import cv2
    from src.cv_engine.detectors import CameraAnalyzer

    analyzer = CameraAnalyzer(cfg)
    cap = cv2.VideoCapture(file_path)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    stride = max(1, round(fps * BOX_STEP))
    frames, size, index = [], None, 0
    while cap.grab():                # doc tuan tu, khong seek (nhanh va dung frame)
        if index % stride == 0:
            ok, frame = cap.retrieve()
            if not ok:
                break
            res = analyzer.analyze(frame)
            size = (res.frame_width, res.frame_height)
            frames.append({"t": round(index / fps, 2), "boxes": res.boxes})
        index += 1
    cap.release()
    return {"step": BOX_STEP, "frame_width": size[0] if size else None,
            "frame_height": size[1] if size else None, "frames": frames}


@router.get("/cameras/{camera_id}/boxes")
def playback_boxes(camera_id: str, url: str, db=Depends(get_db), manager=Depends(get_manager)) -> Dict[str, Any]:
    """Khung doi tuong cua 1 video da dang ky, de web ve lai khi xem lai (video goc khong co khung)."""
    rec = next((r for r in db.get_recordings(camera_id=camera_id) if _url(r["file_path"]) == url), None)
    cfg = manager.camera_config(camera_id) if hasattr(manager, "camera_config") else None
    if rec is None or cfg is None:
        raise HTTPException(status_code=404, detail="Khong co video / cau hinh de phan tich")
    key = json.dumps([rec["file_path"], cfg.get("danger_zones"), cfg.get("frame_size")], sort_keys=True)
    with _BOX_LOCK:
        if key not in _BOX_CACHE:
            _BOX_CACHE[key] = _analyze_video(cfg, rec["file_path"])
    return _BOX_CACHE[key]


# ================================================================ xem lai su kien
def resolve_event_video(db, ev: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Video + giay can tua cua 1 su kien (dung chung cho /playback, /api/v1/events va chatbot):
    1) Theo recording_id luu cung su kien (su kien camera ao tao / su kien mau da gan video).
    2) Khong co -> tim trong playback_log video camera dang phat luc su kien bat dau.
    Khong tim duoc -> None."""
    rec = db.get_recording(ev["recording_id"]) if ev.get("recording_id") else None
    source = "recording_id"
    seek = float(ev.get("start_second") or 0)
    if rec is None:
        start_ts = str(ev.get("start_timestamp", ""))
        at = f"{ev.get('date')}T{start_ts}" if len(start_ts) == 8 else start_ts
        try:
            hit = db.find_playback_at(ev["camera_id"], at) if at and ev.get("date") else None
        except Exception:
            hit = None
        if hit and hit.get("file_path"):
            rec = {"recording_id": hit["recording_id"], "file_path": hit["file_path"]}
            source = "playback_log"
            # giay trong video = thoi gian tu luc bat dau phat (gia su toc do x1); video nen lap -> lay du
            elapsed = max(0.0, (datetime.fromisoformat(at) - datetime.fromisoformat(hit["started_at"])).total_seconds())
            dur = hit.get("duration_seconds") or 0
            seek = elapsed % dur if hit.get("kind") == "idle" and dur else elapsed
    if rec is None:
        return None
    return {"recording_id": rec["recording_id"], "url": _url(rec["file_path"]), "seek_second": seek, "source": source}


def camera_video_url(db, camera_id: str, fallback_path: Optional[str] = None) -> Optional[str]:
    """Video dai dien cua camera: video nen dang dung; chua co thi video_path cu trong cau hinh."""
    idle = db.get_idle_recording(camera_id)
    if idle:
        return _url(idle["file_path"])
    return _url(fallback_path) if fallback_path else None


@router.get("/events/{event_id}/playback")
def event_playback(event_id: str, db=Depends(get_db)) -> Dict[str, Any]:
    """Video + giay can tua de xem lai su kien."""
    ev = db.get_event_by_id(event_id)
    if not ev:
        raise HTTPException(status_code=404, detail=f"Khong tim thay su kien {event_id}")
    video = resolve_event_video(db, ev)
    if video is None:
        raise HTTPException(status_code=404, detail=(
            f"Su kien {event_id} khong co video de xem lai (su kien cu chua gan recording_id, "
            f"hoac camera dang doc nguon truc tiep khong luu video)"))
    return {"event_id": event_id, "camera_id": ev["camera_id"], **video}
