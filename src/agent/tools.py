"""
Module tools.py:
Dinh nghia cac cong cu (@tool) ket noi truc tiep vao Database SQLite.
Cac cong cu nay duoc bien dich thanh JSON Schema de LLM tu dong goi thong qua Function Calling.
"""

import contextvars
import json
from collections import Counter
from datetime import datetime
from typing import Optional, List, Dict, Any
from langchain_core.tools import tool

from src.database.db_manager import db_manager


def _tally(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Cộng sẵn số liệu để mô hình không phải tự đếm (tự đếm hay sai)."""
    def name(e):
        return e.get("violation_name") or e.get("violation_type")

    cameras = {cam: {"so_su_kien": total,
                     "theo_loi": dict(Counter(name(e) for e in events if e.get("camera_id") == cam))}
               for cam, total in Counter(e.get("camera_id") for e in events).most_common()}
    return {"tong_su_kien": len(events),
            "chua_xu_ly": sum(e.get("status") == "UNRESOLVED" for e in events),
            "dang_dien_ra": sum(e.get("lifecycle_status") == "ONGOING" for e in events),
            "theo_camera": cameras,
            "theo_loai_loi": dict(Counter(name(e) for e in events).most_common())}


@tool
def query_safety_events(
    camera_id: Optional[str] = None,
    date: Optional[str] = None,
    violation_type: Optional[str] = None,
    status: Optional[str] = None,
    lifecycle_status: Optional[str] = None,
    start_time: Optional[str] = None,
    end_time: Optional[str] = None,
    limit: int = 10,
    event_id: Optional[str] = None
) -> str:
    """
    Tra cuu danh sach cac su kien vi pham an toan kho bai tu Database SQLite.
    
    Tham so:
      - camera_id: Ma camera can loc (VD: 'CAM-01', 'CAM-04'). De trong de tim toan bo.
      - date: Ngay theo dinh dang YYYY-MM-DD (VD: '2026-10-21'). De trong = toan bo lich su.
      - violation_type: Ma loai vi pham cu the (VD: 'EMERGENCY_EXIT_OBSTRUCTION', 'PATHWAY_OBSTRUCTION', 'DANGER_ZONE_INTRUSION', 'UNIFORM_PPE_VIOLATION').
      - status: Trang thai hanh chinh/xu phat: 'UNRESOLVED' (chua phat) hoac 'RESOLVED' (da phat).
      - lifecycle_status: Trang thai hien truong: 'ONGOING' (vat can dang chiem loi) hoac 'ENDED' (vat can da duoc don ra ngoai).
      - start_time: Gio bat dau theo dinh dang HH:MM:SS (VD: '14:00:00').
      - end_time: Gio ket thuc theo dinh dang HH:MM:SS (VD: '15:00:00').
      - limit: So luong ban ghi chi tiet toi da (mac dinh 10).
      - event_id: Ma su kien (VD: 'EVT-20261214-007'). Co ma thi chi tra dung su kien do, bo qua cac bo loc khac.
    Ket qua co `tong_hop`: so lieu da cong san tren TAT CA su kien khop bo loc (khong bi gioi han boi limit).
    """
    if event_id:
        found = db_manager.get_event_by_id(event_id.upper())
        if not found:
            return f"Khong co su kien nao ma {event_id}."
        return json.dumps({"tong_hop": _tally([found]), "events": [found]}, ensure_ascii=False, indent=2)

    everything = 100000                  # lay het de cong so lieu, chi cat bot phan chi tiet tra ve
    # Tu dong chuan hoa alias cho loai vi pham
    target_vt = violation_type
    if target_vt:
        vt_upper = target_vt.upper().strip()
        if any(k in vt_upper for k in ["THOAT_HIEM", "EMERGENCY", "EXIT", "PCCC"]):
            target_vt = "EMERGENCY_EXIT_OBSTRUCTION"
        elif any(k in vt_upper for k in ["PPE", "UNIFORM", "BAO_HO", "AO"]):
            target_vt = "UNIFORM_PPE_VIOLATION"

    events = db_manager.query_events(
        camera_id=camera_id,
        date=date,
        violation_type=target_vt,
        status=status,
        lifecycle_status=lifecycle_status,
        start_time=start_time,
        end_time=end_time,
        limit=everything
    )

    # Neu tim theo CAM-02 ma chua thay su kien do LLM loc PATHWAY_OBSTRUCTION, thu tim lai voi EMERGENCY_EXIT_OBSTRUCTION
    if not events and camera_id == "CAM-02" and target_vt == "PATHWAY_OBSTRUCTION":
        events = db_manager.query_events(
            camera_id=camera_id,
            date=date,
            violation_type="EMERGENCY_EXIT_OBSTRUCTION",
            start_time=start_time,
            end_time=end_time,
            limit=everything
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

    result_payload = {"tong_hop": _tally(events), "events": events[:max(1, min(limit, 50))]}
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
    Thong ke tong quan, so lieu da cong san, tach rieng `hom_nay` va `toan_bo_lich_su`
    (moi phan: tong su kien, chua xu ly, dang dien ra, theo camera, theo loai loi) va so camera.
    """
    events = db_manager.query_events(limit=100000)
    today = datetime.now().strftime("%Y-%m-%d")
    return json.dumps({"hom_nay": _tally([e for e in events if e.get("date") == today]),
                       "toan_bo_lich_su": _tally(events),
                       "so_camera": db_manager.get_summary_stats()["total_cameras"]}, ensure_ascii=False, indent=2)


# Chi True khi nguoi goi da dang nhap quan doc (API chat dat theo phien). Cac tool lam thay doi du lieu /
# gui email ra ngoai phai kiem tra co nay, neu khong ai cung sai khien duoc Agent.
IS_ADMIN: contextvars.ContextVar[bool] = contextvars.ContextVar("is_admin", default=False)
NEED_LOGIN = ("TU CHOI: thao tac nay can dang nhap quan doc. Hay bao nguoi dung bam nut 'Đăng nhập' o dau trang "
              "roi yeu cau lai. Chua co gi duoc thay doi / gui di.")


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
    if not IS_ADMIN.get():
        return NEED_LOGIN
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


from src.services.email_service import email_service


@tool
def draft_dispatch_email(
    camera_id: Optional[str] = "CAM-02",
    event_id: Optional[str] = None,
    email_subject: Optional[str] = None,
    email_body: Optional[str] = None,
    note: Optional[str] = None
) -> str:
    """
    Soan thao ban xem truoc (Preview) cua Email yeu cau giai toa khan cap tai hien truong.
    AI TRUC TIEP TU VIET:
      - email_subject: Tieu de email do AI tu soan thao phu hop voi giong dieu va yeu cau cua Quan doc.
      - email_body: Toan bo noi dung than bai thong diep chi dao do AI tu sang tac/soan thao theo dung ngu canh va chi dao cua Quan doc (VD: Nhẹ nhàng, gay gắt, thời hạn giải tỏa, yêu cầu báo cáo lại...).
    
    Tham so:
      - camera_id: Ma camera can giai toa (VD: 'CAM-02').
      - event_id: Ma su kien vi pham cu the neu co (VD: 'EVT-20261020-003').
      - email_subject: Tieu de email do AI tu soan theo ngu canh.
      - email_body: Than bai thong diep chi dao do AI tu soan thao.
      - note: Ghi chu dac biet tu Quan doc neu co.
    """
    target_event = None
    if event_id:
        target_event = db_manager.get_event_by_id(event_id)
    if not target_event and camera_id:
        # Tim su kien ONGOING gan nhat
        events = db_manager.query_events(camera_id=camera_id, lifecycle_status="ONGOING", limit=1)
        if not events:
            # Neu khong co ongoing, tim su kien unresolved gan nhat
            events = db_manager.query_events(camera_id=camera_id, status="UNRESOLVED", limit=1)
        if events:
            target_event = events[0]

    if not target_event:
        return f"Khong tim thay su kien vi pham nao can giai toa tai {camera_id}."

    draft = email_service.compose_dispatch_email(
        event=target_event,
        custom_subject=email_subject,
        custom_message=email_body,
        custom_note=note
    )

    result = {
        "action": "DRAFT_PREVIEW",
        "event_id": target_event["event_id"],
        "camera_id": target_event["camera_id"],
        "recipient": draft["recipient"],
        "subject": draft["subject"],
        "ai_generated_message": email_body or "Đề nghị kiểm tra hiện trường, khắc phục và phản hồi lại.",
        "summary": f"Cảnh báo {target_event.get('violation_name', 'vi phạm')} tại {target_event.get('location', camera_id)} (Bắt đầu: {target_event.get('start_timestamp')})",
        "evidence_image": target_event.get("evidence_image", ""),
        "instruction_to_manager": "Tôi đã soạn xong bản thảo email theo đúng chỉ đạo của Quản đốc. Quản đốc vui lòng kiểm tra nội dung và xác nhận GỬI ĐI đến " + draft["recipient"] + " không?"
    }
    return json.dumps(result, ensure_ascii=False, indent=2)


@tool
def confirm_and_send_dispatch_email(
    event_id: str,
    recipient: Optional[str] = None,
    email_subject: Optional[str] = None,
    email_body: Optional[str] = None,
    note: Optional[str] = None
) -> str:
    """
    Xac nhan va thuc su ban email dieu phoi khan cap den To truong/Bo phan hien truong qua Gmail SMTP.
    CHI DUOC GOI TOOL NAY KHI QUAN DOC DA XAC NHAN (VD: 'dong y', 'gui di', 'xac nhan', 'ok gui').
    
    Tham so:
      - event_id: Ma su kien vi pham can giai toa (VD: 'EVT-20261020-003').
      - recipient: Dia chi email nguoi nhan (neu muon doi).
      - email_subject: Tieu de email da duoc xac nhan.
      - email_body: Than bai thong diep da duoc xac nhan.
      - note: Ghi chu them cua Quan doc.
    """
    if not IS_ADMIN.get():
        return NEED_LOGIN
    target_event = db_manager.get_event_by_id(event_id)
    if not target_event:
        return f"Khong tim thay su kien vi pham '{event_id}'."

    draft = email_service.compose_dispatch_email(
        event=target_event,
        recipient=recipient,
        custom_subject=email_subject,
        custom_message=email_body,
        custom_note=note
    )

    res = email_service.send_email(
        recipient=draft["recipient"],
        subject=draft["subject"],
        body_html=draft["body_html"],
        body_text=draft["body_text"],
        evidence_path=draft["evidence_path"]
    )

    if res.get("success"):
        return f"THÀNH CÔNG: Đã gửi email yêu cầu giải tỏa khẩn cấp đến {res['recipient']} lúc {res['sent_at']} kèm ảnh bằng chứng khoanh đỏ ({target_event.get('evidence_image')})!"
    else:
        return f"THẤT BẠI: Lỗi gửi email qua SMTP: {res.get('error')}"


@tool
def create_shift_report(date: Optional[str] = None) -> str:
    """Lap bao cao giao ca (so lieu, viec ton, nhan xet). date dang YYYY-MM-DD, de trong = hom nay.
    Dung khi nguoi dung hoi 'bao cao giao ca', 'tong ket ca', 'tong ket hom nay'."""
    from src.agent.report import build_shift_report
    return build_shift_report(date)["body"]


# Danh sach toan bo tools cung cap cho Agent
ALL_TOOLS = [
    query_safety_events,
    get_camera_list,
    get_violation_policy,
    get_safety_stats,
    update_safety_event_status,
    draft_dispatch_email,
    confirm_and_send_dispatch_email,
    create_shift_report
]

