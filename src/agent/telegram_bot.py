"""
Bot Telegram: đề xuất của Agent về thẳng điện thoại (ảnh khoanh đỏ + nút Duyệt / Bỏ qua).

  - Agent ra đề xuất  -> gửi ảnh bằng chứng + nhận định + nút bấm.
  - Agent quay lại kiểm tra -> gửi tin "Đóng sự kiện" / "Gửi email leo thang".
  - Bấm nút -> chạy đúng thao tác như nút trên web (src/agent/actions.py), sửa tin nhắn theo kết quả.
  - Duyệt ở web trước -> nút trên điện thoại tự biến mất.

Chỉ làm theo nút bấm của đúng tài khoản TELEGRAM_CHAT_ID. Chưa có mã chat: nhắn /start cho bot để lấy.
Không cần mở cổng mạng: bot tự hỏi Telegram tin mới (long polling).
"""

from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import httpx

from src.services import alert_bus

logger = logging.getLogger("agent.telegram")
logging.getLogger("httpx").setLevel(logging.WARNING)     # httpx ghi ca URL (co ma bot) o muc INFO

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
API = "https://api.telegram.org/bot{token}/{method}"
CAPTION_LIMIT = 1024
ACTOR = "Quản đốc (Telegram)"
RESULT_TEXT = {
    "approve": lambda r: f"✅ Đã gửi email tới {r.get('recipient')}. Sự kiện chuyển sang Đang xử lý.",
    "dismiss": lambda r: "Đã bỏ qua đề xuất.",
    "close": lambda r: "✅ Đã đóng sự kiện (Đã xử lý).",
    "escalate": lambda r: f"⚠ Đã báo lên {r.get('recipient')}.",
}


def clip(text: str, limit: int) -> str:
    """Rút gọn ở cuối câu (hoặc cuối từ) để tin trên điện thoại dễ đọc."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    head = text[:limit]
    end = max(head.rfind(". "), head.rfind("; "))
    if end >= limit // 2:
        return head[:end] + "."
    return head[:head.rfind(" ")].rstrip(",;:.") + "…"


def read_jpeg(path: Path, tries: int = 5, wait: float = 0.4) -> Optional[bytes]:
    """Đọc trọn ảnh vào bộ nhớ: camera có thể đang ghi đè ảnh bằng chứng đúng lúc gửi."""
    for _ in range(tries):
        try:
            data = path.read_bytes()
        except OSError:
            data = b""
        if data[:2] == b"\xff\xd8" and data[-2:] == b"\xff\xd9":      # đủ đầu và cuối file JPEG
            return data
        time.sleep(wait)
    return None


def caption(brief: Dict[str, Any]) -> str:
    steps = ", ".join(s["label"] for s in brief.get("steps", []))
    text = "\n".join([
        f"🚨 [{brief.get('priority')}] {brief.get('violation_name')}",
        f"📷 {brief.get('camera_id')} · {brief.get('event_id')}",
        "",
        f"🤖 {clip(brief.get('assessment'), 280)}",
        f"👉 {clip(brief.get('recommended_action'), 180)}",
        "",
        f"🔍 Agent đã tự làm: {steps}",
        f"📧 Email soạn sẵn: {clip(brief.get('email_subject'), 120)}",
    ])
    return text if len(text) <= CAPTION_LIMIT else text[:CAPTION_LIMIT - 1] + "…"


def keyboard(*buttons: tuple) -> Dict[str, Any]:
    return {"inline_keyboard": [[{"text": text, "callback_data": data} for text, data in buttons]]}


class TelegramBot:
    def __init__(self, token: Optional[str] = None, chat_id: Optional[str] = None,
                 bus: Optional[alert_bus.AlertBus] = None, http: Optional[Callable[..., Dict[str, Any]]] = None,
                 actions: Optional[Dict[str, Callable[..., Dict[str, Any]]]] = None):
        self.token = (token or "").strip()
        self.chat_id = (chat_id or "").strip()
        self._from_env = token is None
        self.bus = bus or alert_bus.get_bus()
        self.http = http or self._http
        self._actions = actions
        self._messages: Dict[str, int] = {}          # brief_id -> tin nhắn đề xuất
        self._followups: Dict[str, int] = {}         # brief_id -> tin nhắn theo dõi
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._executor: Optional[ThreadPoolExecutor] = None
        self._poller: Optional[threading.Thread] = None

    # ------------------------------------------------------------------ vòng đời
    def start(self) -> None:
        if self._from_env:
            from dotenv import load_dotenv
            load_dotenv(PROJECT_ROOT / ".env")
            self.token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
            self.chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if not self.token:
            logger.info("Chua co TELEGRAM_BOT_TOKEN -> khong bat bot Telegram")
            return
        if self._executor is not None:
            return
        self._stop.clear()
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="telegram-send")
        self.bus.add_listener(self.on_alert, types={"AGENT_BRIEF"})
        self._poller = threading.Thread(target=self._poll, name="telegram-poll", daemon=True)
        self._poller.start()
        logger.info("Bot Telegram da bat (%s)", "da co ma chat" if self.chat_id else "CHUA co TELEGRAM_CHAT_ID")

    def stop(self) -> None:
        self._stop.set()
        if self._executor is not None:
            self.bus.remove_listener(self.on_alert)
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None

    # ------------------------------------------------------------------ gọi Telegram
    def _mask(self, error: Exception) -> str:
        text = str(error)
        return text.replace(self.token, "***") if self.token else text

    def _http(self, method: str, data: Optional[Dict[str, Any]] = None, files: Optional[Dict[str, Any]] = None,
              timeout: float = 20) -> Dict[str, Any]:
        url = API.format(token=self.token, method=method)
        if files:
            form = {k: v if isinstance(v, str) else httpx_json(v) for k, v in (data or {}).items()}
            resp = httpx.post(url, data=form, files=files, timeout=timeout)
        else:
            resp = httpx.post(url, json=data or {}, timeout=timeout)
        body = resp.json()
        if not body.get("ok"):
            raise RuntimeError(f"Telegram {method}: {body.get('description')}")
        return body.get("result") or {}

    def _call(self, method: str, data: Dict[str, Any], files: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        try:
            return self.http(method, data, files) if files else self.http(method, data)
        except Exception as e:  # noqa: BLE001 - mất mạng không được làm hỏng hệ thống
            logger.warning("Loi goi Telegram %s: %s", method, self._mask(e))
            return {}

    # ------------------------------------------------------------------ gửi đề xuất
    def on_alert(self, alert: Dict[str, Any]) -> None:
        if self._executor is not None:
            self._executor.submit(self.notify, alert.get("brief") or {})

    def notify(self, brief: Dict[str, Any]) -> None:
        brief_id = brief.get("brief_id")
        if not self.chat_id or not brief_id:
            return
        with self._lock:
            known = brief_id in self._messages
        if not known and brief.get("status") == "PENDING":
            self._send_brief(brief)
        elif known and brief.get("status") != "PENDING":
            self._clear_buttons(self._messages.get(brief_id))       # đã duyệt / bỏ qua ở nơi khác
        follow = brief.get("followup")
        with self._lock:
            follow_msg = self._followups.get(brief_id)
        if follow and follow_msg is None and not follow.get("done") and brief.get("status") != "DISMISSED":
            self._send_followup(brief)
        elif follow and follow_msg is not None and follow.get("done"):
            self._clear_buttons(follow_msg)

    def _send_brief(self, brief: Dict[str, Any]) -> None:
        bid = brief["brief_id"]
        data = {"chat_id": self.chat_id,
                "reply_markup": keyboard(("✓ Duyệt và gửi email", f"approve:{bid}"), ("Bỏ qua", f"dismiss:{bid}"))}
        photo = self._evidence(brief)
        image = read_jpeg(photo) if photo else None
        msg = self._call("sendPhoto", {**data, "caption": caption(brief)},
                         files={"photo": (photo.name, image, "image/jpeg")}) if image else {}
        if not msg:      # không có ảnh / gửi ảnh lỗi -> gửi chữ
            msg = self._call("sendMessage", {**data, "text": caption(brief)})
        if msg.get("message_id"):
            with self._lock:
                self._messages[bid] = msg["message_id"]

    def _send_followup(self, brief: Dict[str, Any]) -> None:
        bid, follow = brief["brief_id"], brief["followup"]
        close = follow["state"] == "CLOSE"
        button = ("✓ Đóng sự kiện", f"close:{bid}") if close else ("⚠ Gửi email leo thang", f"escalate:{bid}")
        data = {"chat_id": self.chat_id, "text": f"🔁 {brief.get('camera_id')} · {brief.get('event_id')}\n"
                f"Agent đã quay lại kiểm tra: {follow['text']}", "reply_markup": keyboard(button)}
        if self._messages.get(bid):
            data["reply_parameters"] = {"message_id": self._messages[bid], "allow_sending_without_reply": True}
        msg = self._call("sendMessage", data)
        if msg.get("message_id"):
            with self._lock:
                self._followups[bid] = msg["message_id"]

    def _evidence(self, brief: Dict[str, Any]) -> Optional[Path]:
        from src.database.db_manager import db_manager
        try:
            ev = db_manager.get_event_by_id(brief.get("event_id") or "")
        except Exception:  # noqa: BLE001
            ev = None
        rel = (ev or {}).get("evidence_image")
        path = PROJECT_ROOT / rel if rel else None
        return path if path and path.is_file() else None

    def _clear_buttons(self, message_id: Optional[int]) -> None:
        if message_id:
            self._call("editMessageReplyMarkup", {"chat_id": self.chat_id, "message_id": message_id,
                                                  "reply_markup": {"inline_keyboard": []}})

    # ------------------------------------------------------------------ nhận nút bấm
    def _poll(self) -> None:
        offset = 0
        while not self._stop.is_set():
            try:
                updates = self.http("getUpdates", {"offset": offset, "timeout": 25,
                                                   "allowed_updates": ["message", "callback_query"]}, None, 35)
            except Exception as e:  # noqa: BLE001
                logger.warning("Khong nhan duoc tin Telegram: %s", self._mask(e))
                self._stop.wait(5)
                continue
            for update in updates or []:
                offset = max(offset, update["update_id"] + 1)
                try:
                    self.handle_update(update)
                except Exception:
                    logger.exception("Loi xu ly tin Telegram")

    def _is_owner(self, user: Dict[str, Any]) -> bool:
        return bool(self.chat_id) and str(user.get("id")) == self.chat_id

    def handle_update(self, update: Dict[str, Any]) -> None:
        if "message" in update:
            msg = update["message"]
            chat = msg.get("chat", {})
            if not self.chat_id:
                text = (f"Mã chat của bạn là {chat.get('id')}.\nThêm dòng TELEGRAM_CHAT_ID={chat.get('id')} "
                        "vào file .env rồi khởi động lại server để nhận cảnh báo.")
            elif self._is_owner(msg.get("from", {})):
                text = "✅ Bot đã kết nối. Cảnh báo vi phạm và đề xuất của Agent sẽ gửi về đây."
            else:
                text = "Bot này chỉ phục vụ quản đốc đã đăng ký."
            self._call("sendMessage", {"chat_id": chat.get("id"), "text": text})
            return

        query = update.get("callback_query")
        if not query:
            return
        if not self._is_owner(query.get("from", {})):
            self._call("answerCallbackQuery", {"callback_query_id": query["id"], "text": "Bạn không có quyền.",
                                               "show_alert": True})
            return
        action, _, brief_id = (query.get("data") or "").partition(":")
        actions = self._actions
        if actions is None:
            from src.agent.actions import ACTIONS as actions
        func = actions.get(action)
        if func is None or not brief_id:
            self._call("answerCallbackQuery", {"callback_query_id": query["id"], "text": "Nút không hợp lệ."})
            return
        self._call("answerCallbackQuery", {"callback_query_id": query["id"], "text": "Đang thực hiện…"})
        stale = False
        try:
            text = RESULT_TEXT[action](func(brief_id, actor=ACTOR))
        except Exception as e:  # noqa: BLE001 - ActionError hoặc lỗi gửi email
            text = f"❌ Không thực hiện được: {getattr(e, 'message', None) or e}"
            stale = getattr(e, "status", None) == 409        # đã xử lý / không còn -> bỏ nút
        message = query.get("message") or {}
        if message.get("message_id") and (stale or not text.startswith("❌")):
            self._clear_buttons(message["message_id"])
        data = {"chat_id": self.chat_id, "text": text}
        if message.get("message_id"):
            data["reply_parameters"] = {"message_id": message["message_id"], "allow_sending_without_reply": True}
        self._call("sendMessage", data)


def httpx_json(value: Any) -> str:
    import json
    return json.dumps(value, ensure_ascii=False)


telegram_bot = TelegramBot()
