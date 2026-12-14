"""Agent truc ca: tu goi tool, nop phieu, co thoi gian nghi, loi LLM thi dung luat; duyet phai dang nhap."""
import io

import pytest
from docx import Document
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from src.agent import proactive
from src.agent.journal import Journal
from src.agent.report import build_shift_report
from src.agent.report_docx import build_docx
from src.agent.vision import parse_verdict
from src.database.db_manager import DatabaseManager
from src.services import alert_bus

ALERT = {"type": "EVENT_STARTED", "event_id": "EVT-X", "camera_id": "CAM-04",
         "violation_type": "UNIFORM_PPE_VIOLATION", "violation_name": "Thieu ao", "severity": "HIGH"}


class FakeJournal:
    def __init__(self):
        self.rows = []

    def add(self, action, *args, **kwargs):
        self.rows.append(action)


class FakeDb:
    def __init__(self, lifecycle):
        self.lifecycle = lifecycle

    def get_event_by_id(self, event_id):
        return {"event_id": event_id, "status": "UNRESOLVED", "lifecycle_status": self.lifecycle}


class FakeModel:
    def __init__(self, *turns):
        self.turns = list(turns)

    def invoke(self, messages):
        turn = self.turns.pop(0)
        if isinstance(turn, Exception):
            raise turn
        return AIMessage(content="", tool_calls=[{"name": turn[0], "args": turn[1], "id": turn[0]}])


BRIEF = {"priority": "CAO", "assessment": "a", "recommended_action": "b", "email_subject": "s", "email_body": "t"}


def test_agent_tu_goi_tool_roi_nop_phieu(monkeypatch):
    class LanDau:                                  # khong phu thuoc so vi pham dang co trong database
        def invoke(self, args):
            return '{"hom_nay": 1}'
    monkeypatch.setattr(proactive, "get_violation_history", LanDau())
    model = FakeModel(("get_violation_history", {"camera_id": "CAM-04", "violation_type": "UNIFORM_PPE_VIOLATION"}),
                      ("submit_incident_brief", BRIEF))
    out = proactive.investigate(ALERT, [model])
    assert out["source"] == "llm" and out["priority"] == "CAO"
    assert [s["tool"] for s in out["steps"]] == ["get_violation_history", "submit_incident_brief"]


def test_llm_loi_thi_van_co_phieu_theo_luat():
    out = proactive.investigate(ALERT, [FakeModel(RuntimeError("429"))])
    assert out["source"] == "rules" and out["email_body"]


def test_khong_bao_don_cung_camera_cung_loi():
    agent = proactive.ProactiveAgent(bus=alert_bus.AlertBus(), models=[], cooldown=60, journal=FakeJournal())
    agent.on_alert(ALERT)
    agent.on_alert({**ALERT, "event_id": "EVT-Y"})
    agent.on_alert({**ALERT, "type": "EVENT_ESCALATED"})
    assert [b["trigger"] for b in agent.list()] == ["EVENT_STARTED", "EVENT_ESCALATED"]


def test_duyet_va_bo_qua_phai_dang_nhap():
    from src.api.main import app
    client = TestClient(app)
    for action in ("approve", "dismiss"):
        assert client.post(f"/api/v1/agent/briefs/x/{action}", json={}).status_code == 401


def test_dang_nhap_dung_thi_qua_duoc(monkeypatch):
    from src.api.main import app
    monkeypatch.setenv("ADMIN_PASSWORD", "chi-dung-trong-test")
    monkeypatch.setattr("src.api.admin._admin_password", lambda: "chi-dung-trong-test")
    client = TestClient(app)
    assert client.post("/api/v1/admin/login", json={"password": "chi-dung-trong-test"}).status_code == 200
    assert client.post("/api/v1/agent/briefs/x/dismiss").status_code == 409


def test_xem_anh_nghi_bao_nham_thi_yeu_cau_kiem_tra_lai():
    log = FakeJournal()
    agent = proactive.ProactiveAgent(bus=alert_bus.AlertBus(), models=[], journal=log,
                                     vision=lambda a: {"verdict": "SAI", "description": "co ao"})
    brief = agent.handle(ALERT)
    assert brief["priority"] == "CẦN KIỂM TRA LẠI" and brief["steps"][0]["tool"] == "describe_evidence"
    assert log.rows == ["Phát hiện", "Xác minh ảnh", "Đề xuất"]


@pytest.mark.parametrize("lifecycle,state", [("ENDED", "CLOSE"), ("ONGOING", "ESCALATE")])
def test_quay_lai_kiem_tra(lifecycle, state):
    agent = proactive.ProactiveAgent(bus=alert_bus.AlertBus(), models=[], journal=FakeJournal(), db=FakeDb(lifecycle))
    brief = agent.handle(ALERT)
    assert agent.follow_up(brief["brief_id"])["state"] == state
    assert agent.claim_followup(brief["brief_id"], state) and agent.claim_followup(brief["brief_id"], state) is None


def test_nhat_ky_va_bao_cao_giao_ca(tmp_path):
    db = DatabaseManager(str(tmp_path / "t.db"))
    log = Journal(db)
    log.add("Đề xuất", "x", "CAM-04", "EVT-X", seconds=4.0)
    assert log.list()[0]["action"] == "Đề xuất" and log.stats()["avg_seconds_to_propose"] == 4.0
    report = build_shift_report(models=[], db=db, journal=log)
    assert report["stats"]["tong_vi_pham"] == 0 and "BÁO CÁO GIAO CA" in report["body"]


def test_doc_ket_qua_xac_minh_anh():
    assert parse_verdict('```json\n{"verdict": "dung", "description": "nguoi ao trang"}\n```')["verdict"] == "DUNG"


def test_xuat_bao_cao_word(tmp_path):
    db = DatabaseManager(str(tmp_path / "t.db"))
    data = build_docx("BÁO CÁO GIAO CA\nTheo camera:\n  - CAM-04: 1\x01", "2026-01-01", db=db)
    text = [p.text for p in Document(io.BytesIO(data)).paragraphs]
    assert "BÁO CÁO GIAO CA AN TOÀN KHO NGÀY 2026-01-01" in text and "CAM-04: 1" in text
    assert "Không còn việc tồn." in text


def test_muc_uu_tien_tinh_bang_code_khong_theo_llm():
    from src.agent import proactive
    alert = {"camera_id": "CAM-KHONG-CO", "violation_type": "X", "severity": "CRITICAL"}
    brief = proactive._enforce_priority(alert, {"priority": "THƯỜNG", "email_subject": "[CẢNH BÁO] Thiếu áo"})
    assert brief["priority"] == "KHẨN CẤP" and brief["email_subject"] == "[KHẨN CẤP] Thiếu áo"
    assert proactive._priority({"severity": "HIGH"}, 3) == "KHẨN CẤP"
    assert proactive._priority({"severity": "HIGH"}, 2) == "CAO"


def test_khoi_dong_lai_van_giu_de_xuat(tmp_path):
    from src.agent import proactive
    store = tmp_path / "briefs.json"
    first = proactive.ProactiveAgent(bus=alert_bus.AlertBus(), models=[], journal=FakeJournal(), store=store)
    first.on_alert(ALERT)
    again = proactive.ProactiveAgent(bus=alert_bus.AlertBus(), models=[], journal=FakeJournal(), store=store)
    again.start()
    assert [b["brief_id"] for b in again.list()] == [b["brief_id"] for b in first.list()]
    assert again.claim(again.list()[0]["brief_id"], "SENT")
    again.stop()
