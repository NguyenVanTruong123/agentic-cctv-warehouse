"""Nhật ký Agent: ghi lại mọi việc Agent và người duyệt đã làm (bảng agent_actions trong SQLite)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Dict, List, Optional

from src.database.db_manager import db_manager

logger = logging.getLogger("agent.journal")

_SCHEMA = """CREATE TABLE IF NOT EXISTS agent_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL,
    camera_id TEXT, event_id TEXT, detail TEXT, seconds REAL)"""


class Journal:
    def __init__(self, db=None):
        self.db = db or db_manager

    def _run(self, query: str, params: tuple = ()) -> list:
        conn = self.db.get_connection()
        try:
            with conn:                                   # commit khi xong
                conn.execute(_SCHEMA)
                return [dict(r) for r in conn.execute(query, params).fetchall()]
        finally:
            conn.close()

    def add(self, action: str, detail: str = "", camera_id: Optional[str] = None, event_id: Optional[str] = None,
            actor: str = "Agent", seconds: Optional[float] = None) -> None:
        """Ghi 1 dòng. Lỗi ghi nhật ký không được làm hỏng việc chính."""
        try:
            self._run("INSERT INTO agent_actions (ts, actor, action, camera_id, event_id, detail, seconds) "
                      "VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (datetime.now().isoformat(timespec="seconds"), actor, action, camera_id, event_id,
                       detail[:500], seconds))
        except Exception:
            logger.exception("Khong ghi duoc nhat ky Agent")

    def list(self, limit: int = 200) -> List[Dict[str, Any]]:
        return self._run("SELECT * FROM agent_actions ORDER BY id DESC LIMIT ?", (max(1, min(limit, 1000)),))

    def stats(self, date: Optional[str] = None) -> Dict[str, Any]:
        day = date or datetime.now().strftime("%Y-%m-%d")
        rows = self._run("SELECT action, COUNT(*) n, AVG(seconds) s FROM agent_actions WHERE ts LIKE ? GROUP BY action",
                         (day + "%",))
        count = {r["action"]: r["n"] for r in rows}
        if "Phát hiện" in count:      # 1 su kien co the duoc bao 2 lan (moi + leo thang): chi dem 1
            count["Phát hiện"] = self._run("SELECT COUNT(DISTINCT event_id) n FROM agent_actions "
                                           "WHERE ts LIKE ? AND action = 'Phát hiện'", (day + "%",))[0]["n"]
        speed = next((r["s"] for r in rows if r["action"] == "Đề xuất"), None)
        return {"date": day, "counts": count, "avg_seconds_to_propose": round(speed, 1) if speed is not None else None}


journal = Journal()
