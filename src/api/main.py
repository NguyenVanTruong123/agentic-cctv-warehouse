"""
Module main.py:
FastAPI Backend Gateway - May chu tich hop toan dien cho He thong Giam sat Kho Thong minh:
  1. Phuc vu REST API cho Frontend (/api/v1/cameras, /api/v1/chat, /api/v1/events)
  2. Ket noi truc tiep vao LangGraph Agent (gemini-2.5-flash + DeepSeek fallback)
  3. Mount Static Files cho anh bang chung (/storage/evidence) va video (/storage/cctv_videos)
  4. Mount toan bo giao dien Frontend tai thu muc / de nguoi dung truy cap truc tiep tren trinh duyet.
"""

import html
from datetime import datetime
import os
import sys
from pathlib import Path
from typing import Optional, List, Dict, Any
from pydantic import BaseModel
from fastapi import FastAPI, HTTPException, Response, Depends, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

# Thiet lap duong dan goc cua du an
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.database.db_manager import db_manager
from src.agent.graph import chat_with_agent
from src.agent.tools import IS_ADMIN
from src.agent.proactive import proactive_agent
from src.agent.journal import journal
from src.agent.report import build_shift_report
from src.agent.report_docx import build_docx
from src.api.admin import require_admin
from src.api.stream import camera_video_url, resolve_event_video

# Khoi tao ung dung FastAPI
app = FastAPI(
    title="Smart Warehouse Operations - Agentic CCTV API",
    description="Backend API Gateway ket noi Computer Vision, SQLite va LangGraph Multi-Agent",
    version="1.0.0"
)

# Cau hinh CORS cho phep moi domain ket noi
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,   # web cung nguon; khong cho trang khac gui kem cookie dang nhap
    allow_methods=["*"],
    allow_headers=["*"],
)

# Mount cac thu muc tinh (Static Files) - CHI phuc vu dung loai file can thiet (Task 12):
# truoc day mount ca thu muc storage/ va data/ -> lo ca file DB (storage/cctv_warehouse.db), events.json...
STORAGE_DIR = PROJECT_ROOT / "storage"
WEB_DIR = PROJECT_ROOT / "web"
DATA_DIR = PROJECT_ROOT / "data"


class RestrictedStaticFiles(StaticFiles):
    """StaticFiles chi tra file co duoi cho phep (con lai 404)."""

    def __init__(self, *args, allowed_suffixes=(), **kwargs):
        self.allowed_suffixes = tuple(s.lower() for s in allowed_suffixes)
        super().__init__(*args, **kwargs)

    async def get_response(self, path: str, scope):
        if not path.lower().endswith(self.allowed_suffixes):
            raise HTTPException(status_code=404, detail="Not Found")
        return await super().get_response(path, scope)


for _url_path, _dir, _suffixes in [
    ("/data/videos", DATA_DIR / "videos", (".mp4",)),                          # video camera ao (tua duoc - HTTP Range)
    ("/storage/evidence", STORAGE_DIR / "evidence", (".jpg", ".jpeg", ".png")),  # anh bang chung
    ("/storage/cctv_videos", STORAGE_DIR / "cctv_videos", (".mp4",)),           # video preview cu
]:
    _dir.mkdir(parents=True, exist_ok=True)
    app.mount(_url_path, RestrictedStaticFiles(directory=str(_dir), allowed_suffixes=_suffixes),
              name=_url_path.strip("/").replace("/", "_"))


# ==============================================================================
# SCHEMAS (Pydantic Models)
# ==============================================================================
class ChatRequest(BaseModel):
    message: str
    active_camera: Optional[str] = "CAM-03"
    thread_id: Optional[str] = None


class ChatResponse(BaseModel):
    status: str
    reply: str
    active_camera: Optional[str] = "CAM-03"
    seek_second: Optional[float] = None
    video_url: Optional[str] = None
    evidence_image: Optional[str] = None
    events: Optional[List[Dict[str, Any]]] = None


# ==============================================================================
# REST API ENDPOINTS
# ==============================================================================

@app.get("/api/v1/health")
def health_check():
    """Kiem tra trang thai hoat dong cua Server, Database va AI."""
    stats = db_manager.get_summary_stats()
    return {
        "status": "healthy",
        "service": "Smart Warehouse CCTV Agent",
        "database": "connected",
        "active_cameras": stats.get("total_cameras", 0),
        "total_violations": stats.get("total_events", 0)
    }


@app.get("/api/v1/cameras")
def get_cameras():
    """Lay danh sach tat ca camera tu Database de hien thi len Frontend."""
    cameras = db_manager.get_cameras()
    result = []
    for c in cameras:
        cam_id = c["camera_id"]
        # Video dai dien: video nen dang dung cua camera (bang recordings), chua co thi video_path trong cau hinh
        video_url = camera_video_url(db_manager, cam_id, c.get("video_path")) or ""

        result.append({
            "id": cam_id,
            "name": f"{cam_id} - {c['name']}",
            "location": c.get("location", ""),
            "live": True,
            "videoUrl": video_url,
            "dangerZones": c.get("polygon_json", "")
        })
    return result


@app.get("/api/v1/events")
def get_events(camera_id: Optional[str] = None, date: Optional[str] = None):
    """Truy van danh sach cac su kien vi pham tu Database."""
    events = db_manager.query_events(camera_id=camera_id, date=date)
    formatted = []
    for ev in events:
        evidence_url = ""
        if ev.get("evidence_image"):
            evidence_url = "/" + ev["evidence_image"].replace("\\", "/")

        # Video chua su kien: theo recording_id / playback_log (khong gan cung ten file)
        video = resolve_event_video(db_manager, ev) or {}
        ev_video_url = video.get("url") or ""

        formatted.append({
            "id": ev["event_id"],
            "camera_id": ev["camera_id"],
            "violation_type": ev["violation_type"],
            "violation_name": ev.get("violation_name", ev["violation_type"]),
            "start_time": ev.get("start_timestamp", ""),
            "end_time": ev.get("end_timestamp", ""),
            "duration": ev.get("duration_seconds", 0),
            "severity": ev.get("severity", "Cao"),
            "status": ev.get("status", "UNRESOLVED"),
            "lifecycle_status": ev.get("lifecycle_status", "ENDED"),
            "seek_second": video.get("seek_second", ev.get("start_second", 0)),
            "evidenceUrl": evidence_url,
            "videoUrl": ev_video_url,
            "description": ev.get("description", "")
        })
    return formatted


class UpdateEventStatusRequest(BaseModel):
    status: str


@app.post("/api/v1/events/{event_id}/status")
def update_event_status_api(event_id: str, req: UpdateEventStatusRequest, _: str = Depends(require_admin)):
    """Cap nhat trang thai xu ly cua mot su kien vi pham."""
    raw_status = req.status.strip()
    status_lower = raw_status.lower()
    if "unresolved" in status_lower or "chưa" in status_lower or "chua" in status_lower:
        mapped_status = "UNRESOLVED"
    elif any(k in status_lower for k in ["đã", "da", "resolved", "done", "xong"]):
        mapped_status = "RESOLVED"
    elif any(k in status_lower for k in ["đang", "dang", "progress"]):
        mapped_status = "IN_PROGRESS"
    else:
        mapped_status = "UNRESOLVED"


    success = db_manager.update_event_status(event_id, mapped_status)
    if not success:
        raise HTTPException(status_code=404, detail=f"Khong tim thay su kien '{event_id}'")

    vi_status = "Đã xử lý" if mapped_status == "RESOLVED" else ("Đang xử lý" if mapped_status == "IN_PROGRESS" else "Chưa xử lý")
    return {
        "status": "success",
        "event_id": event_id,
        "db_status": mapped_status,
        "vi_status": vi_status
    }


# ==============================================================================
# DISPATCH EMAIL ENDPOINTS (YÊU CẦU GIẢI TỎA HIỆN TRƯỜNG KHẨN CẤP)
# ==============================================================================
from src.services.email_service import email_service


class DispatchDraftRequest(BaseModel):
    event_id: str
    recipient: Optional[str] = None
    subject: Optional[str] = None
    message: Optional[str] = None
    note: Optional[str] = None


class DispatchSendRequest(BaseModel):
    event_id: str
    recipient: Optional[str] = None
    subject: Optional[str] = None
    body_html: Optional[str] = None
    body_text: Optional[str] = None
    note: Optional[str] = None


@app.post("/api/v1/dispatch/draft")
def draft_dispatch_email_api(req: DispatchDraftRequest, _: str = Depends(require_admin)):
    """Tao ban thao email yeu cau giai toa hien truong de quan doc kiem tra truoc khi gui."""
    ev = db_manager.get_event_by_id(req.event_id)
    if not ev:
        raise HTTPException(status_code=404, detail=f"Khong tim thay su kien '{req.event_id}'")

    draft = email_service.compose_dispatch_email(
        event=ev,
        recipient=req.recipient,
        custom_subject=req.subject,
        custom_message=req.message,
        custom_note=req.note
    )
    img_url = "/" + ev["evidence_image"].replace("\\", "/") if ev.get("evidence_image") else ""
    return {
        "status": "draft_created",
        "event_id": ev["event_id"],
        "camera_id": ev["camera_id"],
        "recipient": draft["recipient"],
        "supervisor_name": draft["supervisor_name"],
        "subject": draft["subject"],
        "body_text": draft["body_text"],
        "body_html": draft["body_html"],
        "evidence_url": img_url
    }


@app.post("/api/v1/dispatch/send")
def send_dispatch_email_api(req: DispatchSendRequest, _: str = Depends(require_admin)):
    """Xac nhan va thuc su ban email dieu phoi khan cap qua Gmail SMTP."""
    ev = db_manager.get_event_by_id(req.event_id)
    if not ev:
        raise HTTPException(status_code=404, detail=f"Khong tim thay su kien '{req.event_id}'")

    draft = email_service.compose_dispatch_email(
        event=ev,
        recipient=req.recipient,
        custom_note=req.note
    )

    res = email_service.send_email(
        recipient=req.recipient or draft["recipient"],
        subject=req.subject or draft["subject"],
        body_html=req.body_html or draft["body_html"],
        body_text=req.body_text or draft["body_text"],
        evidence_path=draft["evidence_path"]
    )

    if not res.get("success"):
        raise HTTPException(status_code=500, detail=f"Loi gui email: {res.get('error')}")

    return {
        "status": "sent",
        "event_id": req.event_id,
        "recipient": res["recipient"],
        "sent_at": res["sent_at"],
        "subject": res["subject"],
        "message": f"Đã gửi email yêu cầu giải tỏa khẩn cấp tới {res['recipient']} thành công!"
    }


# ==============================================================================
# AGENT TRUC CA (tu dieu tra khi co vi pham; nguoi duyet moi gui)
# ==============================================================================
class ApproveBriefRequest(BaseModel):
    email_body: Optional[str] = None


@app.get("/api/v1/agent/briefs")
def list_agent_briefs():
    return proactive_agent.list()


@app.post("/api/v1/agent/briefs/{brief_id}/approve")
def approve_agent_brief(brief_id: str, req: ApproveBriefRequest, _: str = Depends(require_admin)):
    """Quan doc duyet -> gui email Agent da soan (co the da sua) va chuyen su kien sang dang xu ly."""
    brief = proactive_agent.claim(brief_id, "SENT")
    if brief is None:
        raise HTTPException(status_code=409, detail="Đề xuất không còn chờ duyệt")
    ev = db_manager.get_event_by_id(brief["event_id"])
    if not ev:
        proactive_agent.release(brief_id)
        raise HTTPException(status_code=404, detail=f"Không tìm thấy sự kiện {brief['event_id']}")
    draft = email_service.compose_dispatch_email(event=ev, custom_subject=brief["email_subject"],
                                                 custom_message=req.email_body or brief["email_body"])
    res = email_service.send_email(recipient=draft["recipient"], subject=draft["subject"],
                                   body_html=draft["body_html"], body_text=draft["body_text"],
                                   evidence_path=draft["evidence_path"])
    if not res.get("success"):
        proactive_agent.release(brief_id)
        raise HTTPException(status_code=502, detail=f"Lỗi gửi email: {res.get('error')}")
    db_manager.update_event_status(ev["event_id"], "IN_PROGRESS")
    journal.add("Duyệt và gửi email", f"Gửi tới {res['recipient']}", ev["camera_id"], ev["event_id"], "Quản đốc")
    return {"ok": True, "recipient": res["recipient"]}


@app.post("/api/v1/agent/briefs/{brief_id}/dismiss")
def dismiss_agent_brief(brief_id: str, _: str = Depends(require_admin)):
    brief = proactive_agent.claim(brief_id, "DISMISSED")
    if brief is None:
        raise HTTPException(status_code=409, detail="Đề xuất không còn chờ duyệt")
    journal.add("Bỏ qua đề xuất", "", brief["camera_id"], brief["event_id"], "Quản đốc")
    return {"ok": True}


@app.post("/api/v1/agent/briefs/{brief_id}/close")
def close_agent_brief(brief_id: str, _: str = Depends(require_admin)):
    brief = proactive_agent.claim_followup(brief_id, "CLOSE")
    if brief is None:
        raise HTTPException(status_code=409, detail="Không có đề xuất đóng sự kiện")
    db_manager.update_event_status(brief["event_id"], "RESOLVED")
    journal.add("Đóng sự kiện", "Theo đề xuất của Agent", brief["camera_id"], brief["event_id"], "Quản đốc")
    return {"ok": True}


@app.post("/api/v1/agent/briefs/{brief_id}/escalate")
def escalate_agent_brief(brief_id: str, _: str = Depends(require_admin)):
    brief = proactive_agent.claim_followup(brief_id, "ESCALATE")
    if brief is None:
        raise HTTPException(status_code=409, detail="Không có đề xuất leo thang")
    follow = brief["followup"]
    recipient = os.getenv("MANAGER_EMAIL") or email_service.default_recipient
    res = _send_text_email(recipient, follow["email_subject"], follow["email_body"])
    if not res.get("success"):
        proactive_agent.release_followup(brief_id)
        raise HTTPException(status_code=502, detail=f"Lỗi gửi email: {res.get('error')}")
    journal.add("Leo thang", f"Gửi tới {recipient}", brief["camera_id"], brief["event_id"], "Quản đốc")
    return {"ok": True, "recipient": recipient}


def _send_text_email(recipient: str, subject: str, body: str) -> Dict[str, Any]:
    safe = html.escape(body).replace("\n", "<br>")
    return email_service.send_email(recipient=recipient, subject=subject, body_html=safe, body_text=body)


class ShiftReportRequest(BaseModel):
    subject: str
    body: str


@app.post("/api/v1/agent/shift-report")
def make_shift_report(date: Optional[str] = None):
    report = build_shift_report(date)
    journal.add("Lập báo cáo giao ca", f"Ngày {report['date']}: {report['stats']['tong_vi_pham']} vi phạm")
    return report


class ShiftReportFileRequest(BaseModel):
    body: str
    date: Optional[str] = None


@app.post("/api/v1/agent/shift-report/docx")
def export_shift_report(req: ShiftReportFileRequest):
    """Tai bao cao giao ca dang Word (noi dung nguoi dung da xem / sua tren web)."""
    try:
        date = datetime.strptime(req.date, "%Y-%m-%d").strftime("%Y-%m-%d") if req.date else None
    except ValueError:
        raise HTTPException(status_code=400, detail="date phải dạng YYYY-MM-DD")
    if len(req.body) > 20000:
        raise HTTPException(status_code=413, detail="Nội dung báo cáo quá dài")
    name = f"bao_cao_giao_ca_{date or datetime.now().strftime('%Y-%m-%d')}.docx"
    data = build_docx(req.body, date)
    journal.add("Xuất báo cáo Word", name, actor="Người dùng")
    return Response(content=data, headers={"Content-Disposition": f'attachment; filename="{name}"'},
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document")


@app.post("/api/v1/agent/shift-report/send")
def send_shift_report(req: ShiftReportRequest, _: str = Depends(require_admin)):
    recipient = os.getenv("MANAGER_EMAIL") or email_service.default_recipient
    res = _send_text_email(recipient, req.subject, req.body)
    if not res.get("success"):
        raise HTTPException(status_code=502, detail=f"Lỗi gửi email: {res.get('error')}")
    journal.add("Gửi báo cáo giao ca", f"Gửi tới {recipient}", actor="Quản đốc")
    return {"ok": True, "recipient": recipient}


@app.get("/api/v1/agent/journal")
def agent_journal(limit: int = 200):
    return {"stats": journal.stats(), "actions": journal.list(limit)}


# Luu tru bo nho hoi thoai theo phien (Session Memory by thread_id)
CHAT_SESSIONS: Dict[str, list] = {}


def trim_chat_history(messages: list, max_messages: int = 16) -> list:
    """
    Cat tia lich su hoi thoai an toan:
    - Bat dau danh sach luon luon tu mot HumanMessage de dam bao tron ven cap hoi - dap.
    - Khong bao gio bat dau tu mot ToolMessage hoac AIMessage goi tool bi mo coi.
    """
    if not messages:
        return []
    
    sliced = list(messages)[-max_messages:]
    # Tim HumanMessage dau tien trong sliced de lam moc bat dau
    for idx, msg in enumerate(sliced):
        msg_type = getattr(msg, "type", None) or msg.__class__.__name__
        if msg_type in ["human", "HumanMessage"]:
            return sliced[idx:]
    return sliced


@app.post("/api/v1/chat", response_model=ChatResponse)
def handle_chat(req: ChatRequest, request: Request):
    """
    Endpoint tiep nhan hoi thoai tu nguoi dung, kich hoat LangGraph ReAct Agent:
      - Duy tri bo nho hoi thoai State theo thread_id (Multi-turn conversation)
      - Tu dong goi Tools de doc Database SQLite
      - Trich xuat giay tua video (seek_second) va anh bang chung (evidence_image)
    """
    user_msg = req.message.strip()
    if not user_msg:
        raise HTTPException(status_code=400, detail="Tin nhan khong duoc de trong.")

    # 1. Lay lich su hoi thoai cua phien hien tai (cat tia an toan tu HumanMessage)
    session_id = req.thread_id or "default_session"
    history = trim_chat_history(CHAT_SESSIONS.get(session_id, []), max_messages=16)

    try:
        require_admin(request)
        is_admin = True
    except HTTPException:
        is_admin = False
    IS_ADMIN.set(is_admin)     # moi request chay trong context rieng

    try:
        reply_text, updated_messages = chat_with_agent(
            user_message=user_msg,
            history=history,
            active_camera=req.active_camera or "CAM-03"
        )

        # 2. Luu lai lich su hoi thoai vao State cua session (loc an toan tranh loi 400 OpenAI/DeepSeek)
        CHAT_SESSIONS[session_id] = trim_chat_history(updated_messages, max_messages=16)

        # ======================================================================
        # TRIPLE-LOCK EVENT GROUNDING (CHỐNG HIỂN THỊ NHẦM TRIỆT ĐỂ)
        # ======================================================================
        import re
        import json

        target_event_ids = []

        # 1. KHÓA 1 (User Intent): Người dùng chỉ đích danh mã EVT trong câu hỏi
        user_targets = re.findall(r"EVT-\d{8}-\d{3}", user_msg, re.IGNORECASE)
        if user_targets:
            target_event_ids = [t.upper() for t in user_targets]
        else:
            # 2. KHÓA 2 (Tool Output): Lấy các event_id thực sự được Tool trả về trong lượt gọi này
            tool_event_ids = []
            for msg in reversed(updated_messages):
                if hasattr(msg, "name") and msg.name == "query_safety_events":
                    try:
                        content_data = json.loads(msg.content)
                        if isinstance(content_data, list):
                            for item in content_data:
                                if isinstance(item, dict) and "event_id" in item:
                                    tool_event_ids.append(item["event_id"])
                    except Exception:
                        pass
                if msg.__class__.__name__ == "HumanMessage":
                    break

            if tool_event_ids:
                # Chỉ giữ lại mã từ Tool mà thực sự được đề cập trong câu trả lời
                target_event_ids = [eid for eid in tool_event_ids if eid in reply_text]
                if not target_event_ids:
                    target_event_ids = tool_event_ids
            else:
                # 3. KHÓA 3 (Regex Text): Tìm mã EVT xuất hiện trong văn bản trả lời
                reply_evts = re.findall(r"EVT-\d{8}-\d{3}", reply_text)
                if reply_evts:
                    seen = set()
                    target_event_ids = [x for x in reply_evts if not (x in seen or seen.add(x))]

        matched_events = []
        seek_sec = None
        evidence_img = None

        # KIỂM TRA ĐIỀU KIỆN HIỂN THỊ ẢNH BẰNG CHỨNG / THẺ CHI TIẾT (TUÂN THỦ QUY TẮC NGƯỜI DÙNG)
        # Chỉ hiển thị ảnh khi:
        # 1. Trong câu trả lời của AI thực sự có cung cấp ảnh bằng chứng ('storage/evidence/')
        # 2. Hoặc người dùng chủ động yêu cầu xem ảnh / bằng chứng / chi tiết / xác nhận muốn xử lý
        user_msg_lower = user_msg.lower()
        user_wants_details = any(k in user_msg_lower for k in [
            "ảnh", "anh", "bằng chứng", "bang chung", "xử lý", "xu ly", "chi tiết", "chi tiet",
            "có", "co", "ok", "được", "duoc", "tua", "xem", "evt-"
        ])
        has_evidence_in_reply = "storage/evidence/" in reply_text or "ảnh bằng chứng" in reply_text.lower()
        should_render_evidence_cards = has_evidence_in_reply or user_wants_details

        if should_render_evidence_cards:
            # Lấy thông tin chính xác từ Database cho các sự kiện đã được khóa mục tiêu
            for ev_id in target_event_ids:
                ev = db_manager.get_event_by_id(ev_id)
                if not ev:
                    continue

                # Xác định đúng tệp video + giây tua của sự kiện (recording_id / playback_log, không gán cứng)
                video = resolve_event_video(db_manager, ev) or {}
                ev_video_url = video.get("url") or ""
                cur_seek = float(video.get("seek_second", ev.get("start_second") or 0))
                cur_img = "/" + ev["evidence_image"].replace("\\", "/") if ev.get("evidence_image") else ""

                if seek_sec is None:
                    seek_sec = cur_seek
                if evidence_img is None and cur_img:
                    evidence_img = cur_img

                matched_events.append({
                    "id": ev["event_id"],
                    "source": f"{ev['camera_id']} ({ev['violation_type']})",
                    "time": cur_seek,
                    "type": ev.get("violation_name", ev["violation_type"]),
                    "level": ev.get("severity", "Cao"),
                    "lifecycle_status": ev.get("lifecycle_status", "ENDED"),
                    "status": "Đã xử lý" if ev.get("status") in ["RESOLVED", "PROCESSED", "DONE"] else "Chưa xử lý",
                    "evidenceUrl": cur_img,
                    "videoUrl": ev_video_url,
                    "description": ev.get("description", "")
                })

            # Neu trong cau tra loi co chua chuoi 'storage/evidence/'
            if not evidence_img and "storage/evidence/" in reply_text:
                import re
                img_match = re.search(r"storage/evidence/[A-Za-z0-9_\-\.]+\.jpg", reply_text)
                if img_match:
                    evidence_img = "/" + img_match.group(0)

            # Neu trong cau tra loi co giay tua video
            if seek_sec is None:
                import re
                sec_match = re.search(r"(?:giây|thứ)\s*(\d+)", reply_text)
                if sec_match:
                    seek_sec = float(sec_match.group(1))

        ev_video_target = None
        target_cam_id = req.active_camera

        if matched_events:
            ev_video_target = matched_events[0].get("videoUrl")
            ev_src = matched_events[0].get("source", "")
            cam_m = re.search(r"CAM-\d+", ev_src, re.IGNORECASE)
            if cam_m:
                target_cam_id = cam_m.group(0).upper()
            elif ev_src:
                target_cam_id = ev_src.split()[0]
        else:
            # Neu matched_events rong, tim camera duoc nhac toi trong user_msg hoac reply_text
            known = {c["camera_id"] for c in db_manager.get_cameras()}
            for text in (user_msg, reply_text):
                found = [f"CAM-{int(n):02d}" for n in
                         re.findall(r"(?:CAM-|cam(?:era)?\s*)0*(\d{1,3})", text, re.IGNORECASE)]
                found = [c for c in found if c in known]
                if found:
                    target_cam_id = found[0]
                    break

        # Neu da xac dinh duoc target_cam_id ma chua co video_url thi lay video nen dang dung cua cam do
        if not ev_video_target and target_cam_id:
            ev_video_target = camera_video_url(db_manager, target_cam_id) or None

        return ChatResponse(
            status="success",
            reply=reply_text,
            active_camera=target_cam_id,
            seek_second=seek_sec,
            video_url=ev_video_target,
            evidence_image=evidence_img,
            events=matched_events if matched_events else None
        )

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Loi xu ly Agent: {str(e)}")


# ==============================================================================
# TTS PROXY ENDPOINT (Text-to-Speech Tieng Viet Chuan Tu Nhien)
# ==============================================================================
@app.get("/api/v1/tts")
def text_to_speech(text: str):
    """
    Chuyen doi van ban thanh giong doc tieng Viet tu nhien 100%.
    Su dung Google TTS audio stream voi co che tu dong phan tach doan van.
    """
    if not text or not text.strip():
        raise HTTPException(status_code=400, detail="Văn bản không được để trống")

    try:
        import urllib.request
        import urllib.parse
        import re

        clean_text = text.strip()
        # Tach thanh cac phan theo dau cau
        sentences = re.split(r'([.?!,;\n]+)', clean_text)
        chunks = []
        curr = ""
        for part in sentences:
            if len(curr) + len(part) < 120:
                curr += part
            else:
                if curr.strip():
                    chunks.append(curr.strip())
                curr = part
        if curr.strip():
            chunks.append(curr.strip())

        # Chia nho hon neu mot doan khong co dau cau van vuot qua 120 ky tu
        final_chunks = []
        for ch in chunks:
            if len(ch) > 120:
                words = ch.split()
                sub = []
                sub_len = 0
                for w in words:
                    if sub_len + len(w) + 1 > 120:
                        final_chunks.append(" ".join(sub))
                        sub = [w]
                        sub_len = len(w)
                    else:
                        sub.append(w)
                        sub_len += len(w) + 1
                if sub:
                    final_chunks.append(" ".join(sub))
            else:
                final_chunks.append(ch)

        # Gioi han toi da 6 doan de phan hoi nhanh nhat
        mp3_bytes = b""
        for chunk in final_chunks[:6]:
            chunk_s = chunk.strip()
            if not chunk_s:
                continue
            url = f"https://translate.google.com/translate_tts?ie=UTF-8&q={urllib.parse.quote(chunk_s)}&tl=vi&client=tw-ob"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
            with urllib.request.urlopen(req, timeout=8) as resp:
                mp3_bytes += resp.read()

        if not mp3_bytes:
            raise HTTPException(status_code=500, detail="Không thể tạo dữ liệu âm thanh")

        return Response(content=mp3_bytes, media_type="audio/mpeg")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Lỗi phát giọng nói: {str(e)}")


# ==============================================================================
# CAMERA AO (Task 5): bat cung server, tat sach khi Ctrl+C. Bat bang ENABLE_VIRTUAL_CAMERAS=true trong .env
# ==============================================================================
from src.cv_engine.camera_manager import camera_manager, virtual_cameras_enabled
from src.services import alert_bus
from src.api.stream import router as stream_router
from src.api.admin import router as admin_router

# Task 7: /api/v1/cameras/status, /api/v1/alerts/stream (SSE), timeline, events/{id}/playback
# Task 8: /api/v1/admin/* (web quan tri: dang nhap, upload, lich phat) - giao dien tai /admin.html
# (phai dang ky TRUOC khi mount "/" ben duoi, neu khong se bi trang web nuot mat duong dan)
app.include_router(stream_router)
app.include_router(admin_router)


@app.on_event("startup")
def start_virtual_cameras():
    if virtual_cameras_enabled():
        if os.getenv("AGENT_PROACTIVE", "true").lower() != "false":
            proactive_agent.start()      # dang ky truoc khi camera phat canh bao dau tien
        camera_manager.start_all()


@app.on_event("shutdown")
def stop_virtual_cameras():
    camera_manager.stop_all()
    proactive_agent.stop()
    alert_bus.get_bus().shutdown()


# Mount thu muc web tai root '/' DE TRINH DUYET MO THANG VAO INDEX.HTML
if WEB_DIR.exists():
    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="frontend")
