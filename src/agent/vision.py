"""Xác minh bằng ảnh: Gemini xem ảnh bằng chứng để mô tả hiện trường và phát hiện báo nhầm.

Lưu ý: ảnh camera được gửi tới Google. Tắt bằng AGENT_VISION=false trong .env.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, Optional

import cv2
from langchain_core.messages import HumanMessage

logger = logging.getLogger("agent.vision")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
VERDICTS = ("DUNG", "SAI", "KHONG RO")

# Luật cụ thể cho từng loại lỗi: không có luật, mô hình tự suy diễn (vd áo blouse trắng = "đã mặc bảo hộ")
CRITERIA = {
    "UNIFORM_PPE_VIOLATION": ("Quy dinh: moi nguoi BAT BUOC mac AO PHAN QUANG mau vang chanh hoac cam. Mu bao ho, "
                              "ao blouse trang, dong phuc thuong KHONG thay the duoc. DUNG = nguoi trong khung do "
                              "khong mac ao phan quang; SAI = ho co mac ao phan quang."),
    "DANGER_ZONE_INTRUSION": "Quy dinh: nguoi di bo khong duoc buoc vao lan xe nang.",
    "PATHWAY_OBSTRUCTION": "Quy dinh: khong duoc de hang, pallet, vat dung chan lan xe nang.",
    "EMERGENCY_EXIT_OBSTRUCTION": "Quy dinh: loi thoat hiem phai hoan toan thong thoang.",
}


def _encode(path: Path) -> Optional[str]:
    img = cv2.imread(str(path))
    if img is None:
        return None
    if img.shape[1] > 960:
        img = cv2.resize(img, (960, int(img.shape[0] * 960 / img.shape[1])))
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return base64.b64encode(buf.tobytes()).decode() if ok else None


def parse_verdict(text: str) -> Dict[str, str]:
    match = re.search(r"\{.*\}", text, re.DOTALL)
    data: Dict[str, Any] = json.loads(match.group(0)) if match else {}
    verdict = str(data.get("verdict", "")).upper().strip()
    description = str(data.get("description", "")).strip()
    if not description:
        raise ValueError("Khong co mo ta trong cau tra loi")
    return {"verdict": verdict if verdict in VERDICTS else "KHONG RO", "description": description}


def describe_evidence(alert: Dict[str, Any], model=None) -> Optional[Dict[str, str]]:
    """Trả {verdict, description} hoặc None nếu không xem được (thiếu ảnh, tắt, hết quota)."""
    if os.getenv("AGENT_VISION", "true").lower() == "false":
        return None
    rel = alert.get("evidence_image")
    if not rel:
        return None
    data = _encode(PROJECT_ROOT / rel)
    if data is None:
        return None
    try:
        if model is None:
            from src.agent.graph import init_models
            model = init_models(None)[0]                 # chi Gemini doc duoc anh
        if model is None:
            return None
        prompt = (f"Anh chup tu camera kho. He thong nghi co loi: '{alert.get('violation_name')}'. Khung do danh dau "
                  "doi tuong nghi van. "
                  f"{CRITERIA.get(alert.get('violation_type'), '')} Chi danh gia theo quy dinh nay. Tra loi DUY NHAT 1 JSON: "
                  '{"verdict": "DUNG" | "SAI" | "KHONG RO", "description": "1-2 cau tieng Viet co dau mo ta '
                  'nguoi/vat trong khung do dang lam gi, mac gi, o dau"}. Khong nhan dang danh tinh ai. '
                  'Phần description BẮT BUỘC viết tiếng Việt CÓ DẤU.')
        reply = model.invoke([HumanMessage(content=[
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{data}"}},
        ])])
        content = reply.content
        if isinstance(content, list):
            content = "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)
        return parse_verdict(content)
    except Exception as e:  # noqa: BLE001
        logger.warning("Khong xac minh duoc bang anh: %s", e)
        return None
