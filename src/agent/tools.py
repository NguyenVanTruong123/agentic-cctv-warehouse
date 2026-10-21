"""
Module tools.py:
Dinh nghia cac cong cu (@tool) ket noi truc tiep vao Database SQLite.
Cac cong cu nay duoc bien dich thanh JSON Schema de LLM tu dong goi thong qua Function Calling.
"""

import json
from typing import Optional, List, Dict, Any
from langchain_core.tools import tool

from src.database.db_manager import db_manager


@tool
def query_safety_events(
    camera_id: Optional[str] = None,
    date: Optional[str] = None,
    violation_type: Optional[str] = None,
    status: Optional[str] = None,
    lifecycle_status: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    limit: int = 10
) -> str:
    """
    Tra cuu danh sach cac su kien vi pham an toan kho bai tu Database SQLite.
    
    Tham so:
      - camera_id: Ma camera can loc (VD: 'CAM-01' xe nang, 'CAM-02' hanh lang thoat hiem, 'CAM-03' dock boc do). De trong de tim toan bo.
      - date: Ngay dien ra su kien theo dinh dang YYYY-MM-DD (VD: '2026-10-21'). BAT BUOC phai co yeu to thoi gian tu nguoi dung, khong tu doan ngay.
      - violation_type: Ma loai vi pham cu the (VD: 'EMERGENCY_EXIT_OBSTRUCTION', 'PATHWAY_OBSTRUCTION', 'DANGER_ZONE_INTRUSION').
      - status: Trang thai hanh chinh/xu phat: 'UNRESOLVED' (chua phat) hoac 'RESOLVED' (da phat).
      - lifecycle_status: Trang thai hien truong: 'ONGOING' (vat can dang chiem loi) hoac 'ENDED' (vat can da duoc don ra ngoai).
      - start_time: Gio bat dau theo dinh dang HH:MM:SS (VD: '14:00:00').
      - end_time: Gio ket thuc theo dinh dang HH:MM:SS (VD: '15:00:00').
      - limit: So luong ban ghi toi da (mac dinh 10).
    """
    # Tu dong chuan hoa alias cho loai vi pham
    target_vt = violation_type
    if target_vt:
        vt_upper = target_vt.upper().strip()
        if any(k in vt_upper for k in ["THOAT_HIEM", "EMERGENCY", "EXIT", "PCCC"]):
            target_vt = "EMERGENCY_EXIT_OBSTRUCTION"

    events = db_manager.query_events(
        camera_id=camera_id,
        date=date,
        violation_type=target_vt,
        status=status,
        lifecycle_status=lifecycle_status,
        start_time=start_time,
        end_time=end_time,
        limit=limit
    )

    # Neu tim theo CAM-02 ma chua thay su kien do LLM loc PATHWAY_OBSTRUCTION, thu tim lai voi EMERGENCY_EXIT_OBSTRUCTION
    if not events and camera_id == "CAM-02" and target_vt == "PATHWAY_OBSTRUCTION":
        events = db_manager.query_events(
            camera_id=camera_id,
            date=date,
            violation_type="EMERGENCY_EXIT_OBSTRUCTION",
            start_time=start_time,
            end_time=end_time,
            limit=limit
        )

    # Kiem tra xem camera nay co su kien qua khu nao chua xu ly khong de bao cho LLM biet nhac nho o cuoi cau
    past_unresolved = []
    if camera_id and date:
        past_events = db_manager.query_events(camera_id=camera_id, status="UNRESOLVED", limit=3)
        for pe in past_events:
            if pe.get("date") and pe["date"] < date:
                past_unresolved.append({
                    "event_id": pe["event_id"],
                    "violation_name": pe.get("violation_name", pe.get("violation_type")),
                    "date": pe["date"],
                    "status": "UNRESOLVED"
                })

    if not events:
        filter_desc = []
        if camera_id: filter_desc.append(f"camera {camera_id}")
        if date: filter_desc.append(f"ngay {date}")
        if target_vt: filter_desc.append(f"loai {target_vt}")
        ctx = " ".join(filter_desc) if filter_desc else "toan bo he thong"
        msg = f"Khong tim thay su kien vi pham nao phu hop voi {ctx} trong co so du lieu."
        if past_unresolved:
            reminders_str = "; ".join([f"{p['event_id']} ({p['violation_name']} ngay {p['date']})" for p in past_unresolved])
            msg += f" (Luu y he thong: tren camera nay co su kien qua khu van CHUA XU LY: {reminders_str}. Hay nhac nho quan doc 1 chut o cuoi cau de hoi y kien xem co muon xu ly khong, khong gui anh)."
        return msg

    result_payload = {"events": events}
    if past_unresolved:
        result_payload["note_past_unresolved"] = past_unresolved
    return json.dumps(result_payload, ensure_ascii=False, indent=2)


@tool
def get_camera_list(keyword: Optional[str] = None) -> str:
    """
    Lay danh sach tat ca camera dang giam sat trong nha kho va vi tri lap dat cua chung.
    
    Tham so:
      - keyword: Tu khoa vi tri muon tim (VD: 'xe nang', 'boc do', 'cua'). De trong de lay toan bo.
    """
    cameras = db_manager.get_cameras()
    if keyword:
        kw = keyword.lower()
        cameras = [
            c for c in cameras 
            if kw in c["name"].lower() or kw in c.get("location", "").lower() or kw in c["camera_id"].lower()
        ]

    if not cameras:
        return f"Khong tim thay camera nao phu hop voi tu khoa '{keyword}'."

    return json.dumps(cameras, ensure_ascii=False, indent=2)


@tool
def get_violation_policy(violation_type: Optional[str] = None) -> str:
    """
    Tra cuu quy che an toan lao dong va muc xu phat cua cac loai vi pham trong nha kho.
    
    Tham so:
      - violation_type: Ma loai vi pham cu the:
          + 'DANGER_ZONE_INTRUSION': Di vao lan xe nang / vung cam
          + 'UNIFORM_PPE_VIOLATION': Khong mac dong phuc / do bao ho
          + 'PATHWAY_OBSTRUCTION': Vat can chan loi di / loi thoat hiem
        De trong de xem quy che tat ca cac loai.
    """
    v_types = db_manager.get_violation_types()
    if violation_type:
        vt_clean = violation_type.upper().strip()
        v_types = [v for v in v_types if v["violation_type"] == vt_clean]

    if not v_types:
        return f"Khong tim thay quy che cho loai vi pham '{violation_type}'."

    return json.dumps(v_types, ensure_ascii=False, indent=2)


@tool
def get_safety_stats() -> str:
    """
    Lay so lieu thong ke tong quan ve tinh hinh an toan toan xuong:
    Tong so vu vi pham, so vu chua xu ly, va tong so camera dang hoat dong.
    """
    stats = db_manager.get_summary_stats()
    return json.dumps(stats, ensure_ascii=False, indent=2)


@tool
def update_safety_event_status(event_id: str, status: str) -> str:
    """
    Cap nhat trang thai xu ly cua mot su kien vi pham an toan trong he thong.
    
    Tham so:
      - event_id: Ma su kien can cap nhat (VD: 'EVT-20261020-002', 'EVT-20261019-001').
      - status: Trang thai moi, chap nhan:
          + 'RESOLVED' (hoac 'Đã xử lý'): Khi nguoi quan ly da giai quyet xong su co.
          + 'UNRESOLVED' (hoac 'Chưa xử lý'): Khi su co chua duoc giai quyet hoac can mo lai.
          + 'IN_PROGRESS' (hoac 'Đang xử lý'): Dang cu nguoi di kiem tra/giai toa.
    """
    clean_id = event_id.strip()
    status_lower = status.lower().strip()
    if "unresolved" in status_lower or "chưa" in status_lower or "chua" in status_lower:
        mapped_status = "UNRESOLVED"
        vi_status = "Chưa xử lý"
    elif any(k in status_lower for k in ["đã", "da", "xong", "giai toa", "resolved", "done"]):
        mapped_status = "RESOLVED"
        vi_status = "Đã xử lý"
    elif any(k in status_lower for k in ["dang", "đang", "progress"]):
        mapped_status = "IN_PROGRESS"
        vi_status = "Đang xử lý"
    else:
        mapped_status = "UNRESOLVED"
        vi_status = "Chưa xử lý"


    success = db_manager.update_event_status(clean_id, mapped_status)
    if success:
        return f"Cap nhat thanh cong: Su kien {clean_id} da chuyen sang trang thai '{vi_status}' ({mapped_status})."
    else:
        return f"Khong the cap nhat: Khong tim thay ma su kien '{clean_id}' trong co so du lieu."


# Danh sach toan bo tools cung cap cho Agent
ALL_TOOLS = [
    query_safety_events,
    get_camera_list,
    get_violation_policy,
    get_safety_stats,
    update_safety_event_status
]

