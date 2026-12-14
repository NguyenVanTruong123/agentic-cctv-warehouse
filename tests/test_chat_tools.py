"""Công cụ của chatbot phải tự cộng số liệu: mô hình ngôn ngữ đếm danh sách hay sai."""

import json
from datetime import datetime

from src.agent import tools


class _FakeDB:
    def __init__(self, events):
        self.events = events

    def query_events(self, camera_id=None, date=None, limit=50, **_):
        found = [e for e in self.events
                 if (not camera_id or e["camera_id"] == camera_id) and (not date or e["date"] == date)]
        return found[:limit]

    def get_event_by_id(self, event_id):
        return next((e for e in self.events if e["event_id"] == event_id), None)

    def get_summary_stats(self):
        return {"total_cameras": 4}


def _event(n, camera, date, status="UNRESOLVED", lifecycle="ENDED"):
    return {"event_id": f"EVT-20261214-{n:03d}", "camera_id": camera, "date": date, "status": status,
            "lifecycle_status": lifecycle, "violation_type": "X", "violation_name": "Lỗi X"}


def _use(monkeypatch):
    today = datetime.now().strftime("%Y-%m-%d")
    events = [_event(n, "CAM-02", today) for n in range(1, 16)]
    events += [_event(16, "CAM-04", today, "RESOLVED", "ONGOING"), _event(17, "CAM-01", "2000-01-01")]
    monkeypatch.setattr(tools, "db_manager", _FakeDB(events))
    return today


def test_tong_hop_khong_bi_cat_boi_limit(monkeypatch):
    today = _use(monkeypatch)
    data = json.loads(tools.query_safety_events.invoke({"date": today, "limit": 5}))
    assert len(data["events"]) == 5
    assert data["tong_hop"]["tong_su_kien"] == 16
    assert data["tong_hop"]["chua_xu_ly"] == 15
    assert data["tong_hop"]["dang_dien_ra"] == 1
    assert data["tong_hop"]["theo_camera"]["CAM-02"]["so_su_kien"] == 15


def test_tra_theo_ma_su_kien_du_da_cu(monkeypatch):
    _use(monkeypatch)
    data = json.loads(tools.query_safety_events.invoke({"event_id": "evt-20261214-017"}))
    assert [e["event_id"] for e in data["events"]] == ["EVT-20261214-017"]


def test_thong_ke_tach_hom_nay_va_lich_su(monkeypatch):
    _use(monkeypatch)
    data = json.loads(tools.get_safety_stats.invoke({}))
    assert data["hom_nay"]["tong_su_kien"] == 16
    assert data["toan_bo_lich_su"]["tong_su_kien"] == 17
