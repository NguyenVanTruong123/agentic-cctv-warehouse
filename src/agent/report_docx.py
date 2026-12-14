"""Xuất báo cáo giao ca ra file Word: nội dung (đã được người duyệt sửa) + bảng việc tồn + ảnh bằng chứng."""

from __future__ import annotations

import io
import re
from datetime import datetime
from pathlib import Path
from typing import Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt

from src.database.db_manager import db_manager

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
MAX_ROWS = 50
MAX_IMAGES = 8
STATUS_VI = {"UNRESOLVED": "Chưa xử lý", "IN_PROGRESS": "Đang xử lý", "PENDING": "Chờ xử lý"}
_ILLEGAL_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")   # ky tu Word khong chap nhan


def build_docx(body: str, date: Optional[str] = None, db=None) -> bytes:
    date = date or datetime.now().strftime("%Y-%m-%d")
    events = (db or db_manager).query_events(date=date, limit=1000)
    open_events = [e for e in events if e.get("status") != "RESOLVED"]

    doc = Document()
    style = doc.styles["Normal"]
    style.font.name, style.font.size = "Times New Roman", Pt(12)
    for section in doc.sections:
        section.page_height, section.page_width = Cm(29.7), Cm(21)          # A4
        section.left_margin = section.right_margin = Cm(2)

    title = doc.add_heading(f"BÁO CÁO GIAO CA AN TOÀN KHO NGÀY {date}", level=1)
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    doc.add_paragraph(f"Lập lúc {datetime.now():%H:%M %d/%m/%Y} từ hệ thống Agentic CCTV.")

    doc.add_heading("1. Tổng hợp", level=2)
    lines = _ILLEGAL_XML.sub("", body).splitlines()
    for line in lines:
        text = line.strip()
        if not text or text.startswith("BÁO CÁO GIAO CA"):
            continue
        if text == "Việc còn tồn cho ca sau:":      # đã có bảng riêng bên dưới
            continue
        if re.match(r"-\s+EVT-", text):
            continue
        if text.startswith(("- ", "• ")):
            doc.add_paragraph(text[2:], style="List Bullet")
        else:
            doc.add_paragraph(text)

    doc.add_heading(f"2. Vi phạm còn tồn ({len(open_events)})", level=2)
    if open_events:
        table = doc.add_table(rows=1, cols=5)
        table.style = "Table Grid"
        for cell, head in zip(table.rows[0].cells, ("Mã sự kiện", "Camera", "Lỗi vi phạm", "Giờ", "Trạng thái")):
            cell.text = head
            cell.paragraphs[0].runs[0].bold = True
        for e in open_events[:MAX_ROWS]:
            values = (e["event_id"], e["camera_id"], e.get("violation_name") or e["violation_type"],
                      e.get("start_timestamp") or "", STATUS_VI.get(e.get("status"), e.get("status") or ""))
            for cell, value in zip(table.add_row().cells, values):
                cell.text = str(value)
        if len(open_events) > MAX_ROWS:
            doc.add_paragraph(f"(Còn {len(open_events) - MAX_ROWS} sự kiện, xem trên hệ thống.)")
    else:
        doc.add_paragraph("Không còn việc tồn.")

    images = [(e, PROJECT_ROOT / e["evidence_image"]) for e in open_events if e.get("evidence_image")]
    images = [(e, p) for e, p in images if p.is_file()][:MAX_IMAGES]
    if images:
        doc.add_heading("3. Ảnh bằng chứng", level=2)
        for e, path in images:
            try:
                doc.add_picture(str(path), width=Cm(15))
                doc.add_paragraph(f"{e['event_id']} · {e['camera_id']} · {e.get('start_timestamp') or ''}")
            except Exception:                                   # anh hong: bo qua, van ra bao cao
                doc.add_paragraph(f"(Không đọc được ảnh của {e['event_id']})")

    doc.add_paragraph("")
    sign = doc.add_table(rows=2, cols=2)
    for cell, text in zip(sign.rows[0].cells, ("Người giao ca", "Người nhận ca")):
        cell.text = text
        cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER
        cell.paragraphs[0].runs[0].bold = True
    for cell in sign.rows[1].cells:
        cell.text = "\n(Ký, ghi rõ họ tên)\n\n\n"
        cell.paragraphs[0].alignment = WD_ALIGN_PARAGRAPH.CENTER

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()
