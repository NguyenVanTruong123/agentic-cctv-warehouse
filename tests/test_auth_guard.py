"""Thao tac doi du lieu / gui email phai dang nhap quan doc (API va tool cua Agent)."""
from fastapi.testclient import TestClient

from src.agent import tools
from src.api.main import app


def test_api_nhay_cam_tra_401_khi_chua_dang_nhap():
    client = TestClient(app)
    for path, body in [("/api/v1/events/EVT-X/status", {"status": "RESOLVED"}),
                       ("/api/v1/dispatch/draft", {"event_id": "EVT-X"}),
                       ("/api/v1/dispatch/send", {"event_id": "EVT-X", "recipient": "a@example.com"})]:
        assert client.post(path, json=body).status_code == 401, path


def test_tool_cua_agent_tu_choi_khi_chua_dang_nhap():
    assert tools.IS_ADMIN.get() is False
    for tool, args in [(tools.update_safety_event_status, {"event_id": "EVT-X", "status": "RESOLVED"}),
                       (tools.confirm_and_send_dispatch_email, {"event_id": "EVT-X"})]:
        assert tool.invoke(args) == tools.NEED_LOGIN
