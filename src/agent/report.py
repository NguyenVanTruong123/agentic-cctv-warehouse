"""Báo cáo giao ca: số liệu tính từ database (không để LLM tự đếm), LLM chỉ viết lời nhận xét."""

from __future__ import annotations

import json
import logging
from collections import Counter
from datetime import datetime
from typing import Any, Dict, List, Optional

from langchain_core.messages import HumanMessage

from src.agent.journal import journal as default_journal
from src.database.db_manager import db_manager

logger = logging.getLogger("agent.report")


def collect(date: str, db=None, journal=None) -> Dict[str, Any]:
    events = (db or db_manager).query_events(date=date, limit=1000)
    open_events = [e for e in events if e.get("status") != "RESOLVED"]
    hours = Counter((e.get("start_timestamp") or "")[:2] for e in events if e.get("start_timestamp"))
    return {
        "ngay": date,
        "tong_vi_pham": len(events),
        "chua_xu_ly_xong": len(open_events),
        "dang_dien_ra": sum(e.get("lifecycle_status") == "ONGOING" for e in events),
        "theo_camera": dict(Counter(e["camera_id"] for e in events)),
        "theo_loai": dict(Counter(e.get("violation_name") or e["violation_type"] for e in events)),
        "gio_cao_diem": f"{hours.most_common(1)[0][0]}h" if hours else None,
        "viec_ton": [f"{e['event_id']} · {e['camera_id']} · {e.get('violation_name') or e['violation_type']}"
                     for e in open_events[:10]],
        "agent": (journal or default_journal).stats(date)["counts"],
    }


def _lines(title: str, data: Dict[str, Any]) -> List[str]:
    return [f"{title}:"] + [f"  - {k}: {v}" for k, v in data.items()] if data else []


def figures(s: Dict[str, Any]) -> str:
    out = [f"BÁO CÁO GIAO CA NGÀY {s['ngay']}",
           f"Tổng vi phạm: {s['tong_vi_pham']} · Chưa xử lý xong: {s['chua_xu_ly_xong']} · "
           f"Đang diễn ra: {s['dang_dien_ra']}"]
    out += _lines("Theo camera", s["theo_camera"]) + _lines("Theo loại lỗi", s["theo_loai"])
    if s["gio_cao_diem"]:
        out.append(f"Giờ nhiều vi phạm nhất: {s['gio_cao_diem']}")
    if s["viec_ton"]:
        out += ["Việc còn tồn cho ca sau:"] + [f"  - {x}" for x in s["viec_ton"]]
    return "\n".join(out)


def build_shift_report(date: Optional[str] = None, models: Optional[list] = None, db=None,
                       journal=None) -> Dict[str, Any]:
    date = date or datetime.now().strftime("%Y-%m-%d")
    stats = collect(date, db=db, journal=journal)
    comment, source = "", "rules"
    if stats["tong_vi_pham"]:
        if models is None:
            from src.agent.graph import init_models
            models = [m for m in init_models(None) if m is not None]
        prompt = ("Ban la tro ly an toan kho. Dua CHI vao so lieu duoi day, viet bang tieng Viet co dau muc "
                  "'Nhận xét' (2-3 cau) va 'Đề xuất cho ca sau' (toi da 3 gach dau dong). Khong dung markdown, "
                  "khong bia so.\n" + json.dumps(stats, ensure_ascii=False))
        for model in models:
            try:
                content = model.invoke([HumanMessage(content=prompt)]).content
                if isinstance(content, list):
                    content = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
                comment, source = content.strip(), "llm"
                break
            except Exception as e:  # noqa: BLE001
                logger.warning("Bao cao giao ca: model loi (%s)", e)
    body = figures(stats) + ("\n\n" + comment if comment else "")
    return {"date": date, "subject": f"Báo cáo giao ca an toàn kho ngày {date}", "body": body,
            "stats": stats, "source": source}
