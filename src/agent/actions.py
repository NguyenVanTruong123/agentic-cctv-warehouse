"""Các thao tác người duyệt làm với đề xuất của Agent. Dùng chung cho nút trên web và nút trên Telegram,
nên hai nơi luôn cùng kết quả, cùng ghi nhật ký."""

from __future__ import annotations

import html
import os
from typing import Any, Dict, Optional

from src.agent.journal import journal
from src.agent.proactive import proactive_agent
from src.database.db_manager import db_manager
from src.services.email_service import email_service


class ActionError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def send_text_email(recipient: str, subject: str, body: str) -> Dict[str, Any]:
    safe = html.escape(body).replace("\n", "<br>")
    return email_service.send_email(recipient=recipient, subject=subject, body_html=safe, body_text=body)


def manager_email() -> str:
    return os.getenv("MANAGER_EMAIL") or email_service.default_recipient


def approve(brief_id: str, email_body: Optional[str] = None, actor: str = "Quản đốc") -> Dict[str, Any]:
    """Gửi email Agent đã soạn (có thể đã sửa) và chuyển sự kiện sang Đang xử lý."""
    brief = proactive_agent.claim(brief_id, "SENT")
    if brief is None:
        raise ActionError(409, "Đề xuất không còn chờ duyệt")
    ev = db_manager.get_event_by_id(brief["event_id"])
    if not ev:
        proactive_agent.release(brief_id)
        raise ActionError(404, f"Không tìm thấy sự kiện {brief['event_id']}")
    draft = email_service.compose_dispatch_email(event=ev, custom_subject=brief["email_subject"],
                                                 custom_message=email_body or brief["email_body"])
    res = email_service.send_email(recipient=draft["recipient"], subject=draft["subject"],
                                   body_html=draft["body_html"], body_text=draft["body_text"],
                                   evidence_path=draft["evidence_path"])
    if not res.get("success"):
        proactive_agent.release(brief_id)
        raise ActionError(502, f"Lỗi gửi email: {res.get('error')}")
    db_manager.update_event_status(ev["event_id"], "IN_PROGRESS")
    journal.add("Duyệt và gửi email", f"Gửi tới {res['recipient']}", ev["camera_id"], ev["event_id"], actor)
    return {"ok": True, "recipient": res["recipient"]}


def dismiss(brief_id: str, actor: str = "Quản đốc") -> Dict[str, Any]:
    brief = proactive_agent.claim(brief_id, "DISMISSED")
    if brief is None:
        raise ActionError(409, "Đề xuất không còn chờ duyệt")
    journal.add("Bỏ qua đề xuất", "", brief["camera_id"], brief["event_id"], actor)
    return {"ok": True}


def close(brief_id: str, actor: str = "Quản đốc") -> Dict[str, Any]:
    brief = proactive_agent.claim_followup(brief_id, "CLOSE")
    if brief is None:
        raise ActionError(409, "Không có đề xuất đóng sự kiện")
    db_manager.update_event_status(brief["event_id"], "RESOLVED")
    journal.add("Đóng sự kiện", "Theo đề xuất của Agent", brief["camera_id"], brief["event_id"], actor)
    return {"ok": True}


def escalate(brief_id: str, actor: str = "Quản đốc") -> Dict[str, Any]:
    brief = proactive_agent.claim_followup(brief_id, "ESCALATE")
    if brief is None:
        raise ActionError(409, "Không có đề xuất leo thang")
    follow = brief["followup"]
    recipient = manager_email()
    res = send_text_email(recipient, follow["email_subject"], follow["email_body"])
    if not res.get("success"):
        proactive_agent.release_followup(brief_id)
        raise ActionError(502, f"Lỗi gửi email: {res.get('error')}")
    journal.add("Leo thang", f"Gửi tới {recipient}", brief["camera_id"], brief["event_id"], actor)
    return {"ok": True, "recipient": recipient}


def _then_publish(func):
    """Sau khi lam xong: bao cho web va Telegram de an nut o noi con lai."""
    def run(brief_id: str, *args, **kwargs):
        result = func(brief_id, *args, **kwargs)
        proactive_agent.publish(brief_id)
        return result
    run.__name__ = func.__name__
    return run


ACTIONS = {name: _then_publish(f) for name, f in
           {"approve": approve, "dismiss": dismiss, "close": close, "escalate": escalate}.items()}
