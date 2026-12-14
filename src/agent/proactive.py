"""
Agent trực ca (proactive): TỰ phản ứng khi camera phát hiện vi phạm, không cần ai hỏi.

    camera -> alert_bus (EVENT_STARTED / EVENT_ESCALATED)
           -> Agent điều tra (LangGraph: tự gọi tool đọc dữ liệu: lịch sử tái phạm, quy chế, sự kiện)
           -> Agent nộp "phiếu đề xuất" (mức ưu tiên, nhận định, hành động, bản thảo email)
           -> web hiện thẻ kèm TỪNG BƯỚC Agent đã làm -> quản đốc DUYỆT thì mới gửi email.

An toàn: Agent này chỉ có tool ĐỌC; gửi email / đổi trạng thái chỉ xảy ra khi người đã đăng nhập bấm duyệt.
LLM lỗi hoặc hết quota -> vẫn ra phiếu theo luật có sẵn (source="rules").
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from datetime import datetime
from typing import Annotated, Any, Dict, List, Optional, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.tools import tool
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from src.agent.journal import journal as default_journal
from src.agent.tools import get_violation_policy, query_safety_events
from src.agent.vision import describe_evidence
from src.database.db_manager import db_manager
from src.services import alert_bus

logger = logging.getLogger("agent.proactive")

TRIGGERS = ("EVENT_STARTED", "EVENT_ESCALATED")
COOLDOWN_SECONDS = float(os.getenv("AGENT_COOLDOWN_SECONDS", "300"))   # cùng camera + lỗi: không báo dồn
FOLLOWUP_SECONDS = float(os.getenv("AGENT_FOLLOWUP_SECONDS", "60"))     # sau bao lau thi quay lai kiem tra
MAX_TURNS = 5
MAX_BRIEFS = 30


@tool
def get_violation_history(camera_id: str, violation_type: str) -> str:
    """Lich su tai pham cua 1 loai loi tai 1 camera: so lan hom nay, tong so, so lan chua xu ly, 5 lan gan nhat."""
    events = db_manager.query_events(camera_id=camera_id, violation_type=violation_type, limit=500)
    today = datetime.now().strftime("%Y-%m-%d")
    recent = sorted(events, key=lambda e: (e.get("date") or "", e.get("start_timestamp") or ""), reverse=True)[:5]
    return json.dumps({
        "hom_nay": sum(e.get("date") == today for e in events),
        "tong_cong": len(events),
        "chua_xu_ly": sum(e.get("status") == "UNRESOLVED" for e in events),
        "gan_nhat": [{k: e.get(k) for k in ("event_id", "date", "start_timestamp", "status")} for e in recent],
    }, ensure_ascii=False)


@tool
def submit_incident_brief(priority: str, assessment: str, recommended_action: str,
                          email_subject: str, email_body: str) -> str:
    """Nop phieu de xuat cho quan doc (buoc CUOI CUNG).
    priority: 'KHẨN CẤP' | 'CAO' | 'THƯỜNG' (viet co dau). assessment: nhan dinh 1-3 cau, co neu so lan tai pham.
    recommended_action: viec nen lam ngay. email_subject / email_body: ban thao email tieng Viet gui to truong."""
    return "OK"


READ_TOOLS = [get_violation_history, get_violation_policy, query_safety_events]
TOOL_LABEL = {
    "get_violation_history": "Tra lịch sử tái phạm",
    "get_violation_policy": "Đọc quy chế an toàn",
    "query_safety_events": "Tra sổ sự kiện",
    "submit_incident_brief": "Soạn đề xuất và email",
}

SYSTEM_PROMPT = """Ban la AGENT TRUC CA cua he thong giam sat an toan kho. Camera vua phat hien 1 vi pham va ban
phai TU xu ly, khong co ai hoi ban. Viet tieng Viet co dau.
Quy trinh: (1) get_violation_history de biet co tai pham khong; (2) get_violation_policy de biet quy dinh va muc phat;
(3) chi khi can thi query_safety_events; (4) BAT BUOC ket thuc bang submit_incident_brief.
Cach xep uu tien: KHẨN CẤP = loi CRITICAL, su kien leo thang, hoac tai pham tu 3 lan trong ngay; CAO = loi HIGH;
con lai THƯỜNG. Tai pham cang nhieu thi giong email cang nghiem. Chi dung so lieu lay tu tool, khong bia.
VIET NGAN, nguoi doc dang xem tren dien thoai: assessment toi da 2 cau (duoi 250 ky tu), recommended_action
1 cau (duoi 150 ky tu), khong liet ke tung gio vi pham, khong nhac lai muc do / muc uu tien trong assessment. Trong moi noi dung KHONG dung ma tieng Anh
(UNIFORM_PPE_VIOLATION, ONGOING, UNRESOLVED, HIGH...), chi dung ten tieng Viet."""


class _State(TypedDict):
    messages: Annotated[list, add_messages]
    brief: Optional[Dict[str, Any]]
    steps: List[Dict[str, str]]


def _default_models() -> list:
    from src.agent.graph import init_models
    return [m for m in init_models(READ_TOOLS + [submit_incident_brief]) if m is not None]


def investigate(alert: Dict[str, Any], models: Optional[list] = None,
                observation: Optional[Dict[str, str]] = None) -> Dict[str, Any]:
    """Chạy đồ thị điều tra cho 1 cảnh báo, trả phiếu đề xuất (không gửi gì ra ngoài)."""
    models = _default_models() if models is None else models
    tools_by_name = {t.name: t for t in READ_TOOLS}

    def think(state: _State):
        error: Exception = RuntimeError("Khong co mo hinh LLM")
        for model in models:                      # Gemini truoc, loi thi DeepSeek
            try:
                return {"messages": [model.invoke(state["messages"])]}
            except Exception as e:  # noqa: BLE001
                error = e
                logger.warning("Agent truc ca: model loi (%s)", e)
        raise error

    def act(state: _State):
        replies, steps, brief = [], list(state["steps"]), state.get("brief")
        for call in state["messages"][-1].tool_calls:
            name, args = call["name"], call["args"]
            if name == submit_incident_brief.name:
                brief, result, note = dict(args), "OK", args.get("priority", "")
            elif name in tools_by_name:
                result = str(tools_by_name[name].invoke(args))
                note = _summarize(name, result)
            else:
                result, note = "Khong co tool nay", "bị từ chối"
            steps.append({"tool": name, "label": TOOL_LABEL.get(name, name), "result": note})
            replies.append(ToolMessage(content=result, tool_call_id=call["id"], name=name))
        return {"messages": replies, "steps": steps, "brief": brief}

    graph = StateGraph(_State)
    graph.add_node("think", think)
    graph.add_node("act", act)
    graph.add_edge(START, "think")
    graph.add_conditional_edges("think", lambda s: "act" if getattr(s["messages"][-1], "tool_calls", None) else END,
                                {"act": "act", END: END})
    graph.add_conditional_edges("act", lambda s: END if s.get("brief") else "think", {"think": "think", END: END})

    facts = {k: alert.get(k) for k in ("type", "event_id", "camera_id", "violation_type", "violation_name",
                                       "severity", "duration_seconds", "lifecycle_status", "timestamp")}
    if observation:      # Agent da tu xem anh
        facts["xac_minh_bang_anh"] = observation
    state: _State = {"messages": [SystemMessage(content=SYSTEM_PROMPT),
                                  HumanMessage(content="Canh bao moi: " + json.dumps(facts, ensure_ascii=False))],
                     "brief": None, "steps": []}
    try:
        final = graph.compile().invoke(state, config={"recursion_limit": 2 * MAX_TURNS + 1})
        if final.get("brief"):
            return _enforce_priority(alert, {**final["brief"], "steps": final["steps"], "source": "llm"})
        logger.warning("Agent truc ca: LLM khong nop phieu -> dung luat co san")
    except Exception as e:  # noqa: BLE001
        logger.warning("Agent truc ca: LLM that bai (%s) -> dung luat co san", e)
    return _rule_brief(alert)


def _summarize(name: str, result: str) -> str:
    """1 dòng kết quả tool để hiện trên web."""
    if name == "get_violation_history":
        d = json.loads(result)
        return f"hôm nay {d['hom_nay']} lần, tổng {d['tong_cong']}, chưa xử lý {d['chua_xu_ly']}"
    if name == "get_violation_policy":
        try:
            data = json.loads(result)
            item = data[0] if isinstance(data, list) else data
            return f"mức {item['severity']}. {item['penalty']}"
        except (ValueError, KeyError, IndexError, TypeError):
            pass
    if name == "query_safety_events" and result.lstrip().startswith("{"):
        try:
            return f"xem {len(json.loads(result)['events'])} sự kiện liên quan"
        except (ValueError, KeyError, TypeError):
            pass
    text = " ".join(result.split())
    return text[:110] + ("…" if len(text) > 110 else "")


def _priority(alert: Dict[str, Any], today: int) -> str:
    """Quy tắc ưu tiên tính bằng code, không để LLM tự chọn."""
    urgent = alert.get("type") == "EVENT_ESCALATED" or alert.get("severity") == "CRITICAL" or today >= 3
    return "KHẨN CẤP" if urgent else ("CAO" if alert.get("severity") == "HIGH" else "THƯỜNG")


def _enforce_priority(alert: Dict[str, Any], brief: Dict[str, Any]) -> Dict[str, Any]:
    history = get_violation_history.invoke({"camera_id": alert.get("camera_id"),
                                            "violation_type": alert.get("violation_type")})
    priority = _priority(alert, json.loads(history)["hom_nay"])
    subject = re.sub(r"^\s*\[[^\]]*\]\s*", "", str(brief.get("email_subject") or ""))     # bỏ nhãn LLM tự ghi
    return {**brief, "priority": priority, "email_subject": f"[{priority}] {subject}"}


def _rule_brief(alert: Dict[str, Any]) -> Dict[str, Any]:
    cam, name = alert.get("camera_id"), alert.get("violation_name") or alert.get("violation_type")
    history = get_violation_history.invoke({"camera_id": cam, "violation_type": alert.get("violation_type")})
    today = json.loads(history)["hom_nay"]
    priority = _priority(alert, today)
    return {
        "priority": priority,
        "assessment": f"{name} tại {cam}. Đây là lần thứ {today} trong ngày ở camera này.",
        "recommended_action": "Cử tổ trưởng tới hiện trường kiểm tra và chấn chỉnh ngay.",
        "email_subject": f"[{priority}] {name} tại {cam}",
        "email_body": (f"Camera {cam} phát hiện: {name} (sự kiện {alert.get('event_id')}).\n"
                       f"Đề nghị kiểm tra hiện trường, khắc phục và phản hồi lại."),
        "steps": [{"tool": "get_violation_history", "label": TOOL_LABEL["get_violation_history"],
                   "result": _summarize("get_violation_history", history)}],
        "source": "rules",
    }


# ===================================================================== bộ điều phối
class ProactiveAgent:
    """Nghe alert_bus, điều tra tuần tự trên 1 thread riêng (không chặn camera), giữ danh sách phiếu."""

    def __init__(self, bus: Optional[alert_bus.AlertBus] = None, models: Optional[list] = None,
                 cooldown: float = COOLDOWN_SECONDS, vision=None, journal=None,
                 followup_seconds: float = 0, db=None, store: Optional[Path] = None):
        self.store = store                        # file giu de xuat qua lan khoi dong lai; None = chi trong bo nho
        self.bus = bus or alert_bus.get_bus()
        self.models = models
        self.cooldown = cooldown
        self.vision = vision                      # ham (alert) -> {verdict, description}; None = khong xem anh
        self.journal = journal or default_journal
        self.followup_seconds = followup_seconds  # 0 = khong tu quay lai kiem tra
        self.db = db or db_manager
        self._timers: List[threading.Timer] = []
        self.briefs: "OrderedDict[str, Dict[str, Any]]" = OrderedDict()
        self._last: Dict[tuple, float] = {}
        self._lock = threading.Lock()
        self._executor: Optional[ThreadPoolExecutor] = None

    def start(self) -> None:
        if self._executor is None:
            self._load()
            self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="agent-truc-ca")
            self.bus.add_listener(self.on_alert, types=TRIGGERS)
            logger.info("Agent truc ca da san sang")

    def stop(self) -> None:
        if self._executor is not None:
            self.bus.remove_listener(self.on_alert)
            for timer in self._timers:
                timer.cancel()
            self._timers = []
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None

    def on_alert(self, alert: Dict[str, Any]) -> None:
        if not self._should_handle(alert):
            return
        if self._executor is None:
            self.handle(alert)
        else:
            self._executor.submit(self.handle, alert)

    def _should_handle(self, alert: Dict[str, Any]) -> bool:
        # leo thang luon duoc xu ly (1 lan / su kien); su kien moi thi co thoi gian nghi theo camera + loi
        escalated = alert.get("type") == "EVENT_ESCALATED"
        key = (alert.get("event_id"),) if escalated else (alert.get("camera_id"), alert.get("violation_type"))
        now = time.monotonic()
        with self._lock:
            if key in self._last and (escalated or now - self._last[key] < self.cooldown):
                return False
            self._last[key] = now
        return True

    def handle(self, alert: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        head = {"camera_id": alert.get("camera_id"), "event_id": alert.get("event_id"),
                "violation_name": alert.get("violation_name"), "trigger": alert.get("type")}
        try:
            began = time.monotonic()
            self.bus.publish_alert({"type": "AGENT_WORKING", **head})
            self._log("Phát hiện", f"{head['violation_name']} ({head['trigger']})", head)
            seen = self.vision(alert) if self.vision else None
            result = investigate(alert, self.models, seen)
            if seen:
                label = {"DUNG": "đúng là vi phạm", "SAI": "nghi báo nhầm", "KHONG RO": "không rõ"}[seen["verdict"]]
                result["steps"] = [{"tool": "describe_evidence", "label": "Xem ảnh bằng chứng",
                                    "result": f"{label}. {seen['description']}"}, *result["steps"]]
                result["verdict"] = seen["verdict"]
                if seen["verdict"] == "SAI":          # khong tu bo qua: nguoi quyet dinh
                    result["priority"] = "CẦN KIỂM TRA LẠI"
                self._log("Xác minh ảnh", f"{label}. {seen['description']}", head)
            brief = {**head, **result, "brief_id": uuid.uuid4().hex[:8], "status": "PENDING",
                     "created_at": datetime.now().isoformat(timespec="seconds")}
            with self._lock:
                self.briefs[brief["brief_id"]] = brief
                while len(self.briefs) > MAX_BRIEFS:
                    self.briefs.popitem(last=False)
            self._publish(brief)
            self._log("Đề xuất", f"[{brief['priority']}] {brief['recommended_action']}", head,
                      seconds=round(time.monotonic() - began, 1))
            if self.followup_seconds > 0:
                timer = threading.Timer(self.followup_seconds, self.follow_up, args=(brief["brief_id"],))
                timer.daemon = True
                self._timers = [t for t in self._timers if t.is_alive()] + [timer]
                timer.start()
            return brief
        except Exception:
            logger.exception("Agent truc ca loi khi xu ly %s", alert.get("event_id"))
            return None

    def _log(self, action: str, detail: str, item: Dict[str, Any], actor: str = "Agent",
             seconds: Optional[float] = None) -> None:
        self.journal.add(action, detail, item.get("camera_id"), item.get("event_id"), actor, seconds)

    def publish(self, brief_id: str) -> None:
        """Phat lai trang thai moi cua 1 de xuat (web va Telegram cap nhat nut bam)."""
        with self._lock:
            brief = dict(self.briefs[brief_id]) if brief_id in self.briefs else None
        if brief:
            self._publish(brief)

    def _load(self) -> None:
        if not self.store or not self.store.is_file():
            return
        try:
            saved = json.loads(self.store.read_text(encoding="utf-8"))
            with self._lock:
                for brief in saved:
                    self.briefs.setdefault(brief["brief_id"], brief)
        except (OSError, ValueError, KeyError, TypeError) as e:
            logger.warning("Khong doc duoc de xuat da luu: %s", e)

    def _save(self) -> None:
        if not self.store:
            return
        with self._lock:
            data = json.dumps(list(self.briefs.values())[-50:], ensure_ascii=False)
            try:
                self.store.parent.mkdir(parents=True, exist_ok=True)
                temp = self.store.with_suffix(".tmp")
                temp.write_text(data, encoding="utf-8")
                temp.replace(self.store)               # ghi nguyen ven, khong de file do dang
            except OSError as e:
                logger.warning("Khong luu duoc de xuat: %s", e)

    def _publish(self, brief: Dict[str, Any]) -> None:
        self._save()
        self.bus.publish_alert({"type": "AGENT_BRIEF", "camera_id": brief["camera_id"], "brief": dict(brief)})

    def follow_up(self, brief_id: str) -> Optional[Dict[str, Any]]:
        """Quay lai kiem tra: hien truong da het vi pham -> de xuat dong; con -> de xuat leo thang."""
        with self._lock:
            brief = self.briefs.get(brief_id)
        if not brief or brief["status"] == "DISMISSED":
            return None
        with self._lock:      # da co de xuat moi hon cho cung su kien (leo thang) -> de no theo doi, tranh bao 2 lan
            same = [b["brief_id"] for b in self.briefs.values() if b["event_id"] == brief["event_id"]]
        if same and same[-1] != brief_id:
            return None
        try:
            event = self.db.get_event_by_id(brief["event_id"])
            if not event or event.get("status") == "RESOLVED":
                return None
            if event.get("lifecycle_status") == "ONGOING":
                followup = {"state": "ESCALATE", "text": "Vi phạm vẫn đang tiếp diễn. Đề xuất báo lên quản lý cấp trên.",
                            "email_subject": f"[LEO THANG] {brief['violation_name']} tại {brief['camera_id']} chưa được khắc phục",
                            "email_body": (f"Kính gửi Quản lý,\n\nSự kiện {brief['event_id']} ({brief['violation_name']}) tại "
                                           f"{brief['camera_id']} vẫn chưa được khắc phục sau cảnh báo đầu tiên. "
                                           "Đề nghị hỗ trợ xử lý.")}
            else:
                followup = {"state": "CLOSE", "text": "Camera không còn ghi nhận vi phạm. Đề xuất đóng sự kiện."}
            followup["done"] = False
            with self._lock:
                brief["followup"] = followup
            self._log("Theo dõi", followup["text"], brief)
            self._publish(brief)
            return followup
        except Exception:
            logger.exception("Agent khong theo doi duoc %s", brief.get("event_id"))
            return None

    def claim_followup(self, brief_id: str, state: str) -> Optional[Dict[str, Any]]:
        """Nhan quyen thuc hien buoc theo doi (1 lan). None neu khong co / da lam."""
        with self._lock:
            brief = self.briefs.get(brief_id)
            followup = (brief or {}).get("followup")
            if not followup or followup["state"] != state or followup["done"]:
                return None
            followup["done"] = True
            return dict(brief)

    def release_followup(self, brief_id: str) -> None:
        with self._lock:
            if self.briefs.get(brief_id, {}).get("followup"):
                self.briefs[brief_id]["followup"]["done"] = False

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return [dict(b) for b in self.briefs.values()]

    def claim(self, brief_id: str, status: str) -> Optional[Dict[str, Any]]:
        """Chuyen phieu PENDING sang `status` (chong bam duyet 2 lan). None neu khong con PENDING."""
        with self._lock:
            brief = self.briefs.get(brief_id)
            if not brief or brief["status"] != "PENDING":
                return None
            brief["status"] = status
            return dict(brief)

    def release(self, brief_id: str) -> None:
        with self._lock:
            if brief_id in self.briefs:
                self.briefs[brief_id]["status"] = "PENDING"


proactive_agent = ProactiveAgent(vision=describe_evidence, followup_seconds=FOLLOWUP_SECONDS,
                                 store=Path(__file__).resolve().parents[2] / "storage" / "agent_briefs.json")
