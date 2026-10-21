"""
Module email_service.py:
Dich vu gui email dieu phoi tac nghiep va canh bao an toan khan cap (Operational Dispatch Email).
Su dung Gmail SMTP voi giao thuc TLS bao mat.
Dinh kem truc tiep anh bang chung vi pham khoanh do vao noi dung email (Inline CID + Attachment).
"""

import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.image import MIMEImage
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
load_dotenv(PROJECT_ROOT / ".env")


class EmailService:
    def __init__(self):
        self.host = os.getenv("SMTP_HOST", "smtp.gmail.com")
        self.port = int(os.getenv("SMTP_PORT", 587))
        self.sender_email = os.getenv("SMTP_SENDER_EMAIL", "")
        self.app_password = os.getenv("SMTP_APP_PASSWORD", "").replace(" ", "")
        self.default_recipient = os.getenv("DEFAULT_DISPATCH_RECIPIENT", "")

    def is_configured(self) -> bool:
        """Kiem tra xem he thong da duoc cau hinh day du thong tin SMTP chua."""
        return bool(self.sender_email and self.app_password)

    def compose_dispatch_email(
        self,
        event: Dict[str, Any],
        recipient: Optional[str] = None,
        supervisor_name: Optional[str] = None,
        custom_subject: Optional[str] = None,
        custom_message: Optional[str] = None,
        custom_note: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Soan thao noi dung email dieu phoi tac nghiep yeu cau giai toa hien truong.
        Ho tro AI tu do soan thao Tiêu đề (custom_subject) va Thân bài chi dao (custom_message)
        theo dung giong dieu va ngu canh cua Quan doc.
        """
        target_recipient = recipient or self.default_recipient
        cam_id = event.get("camera_id", "CAM-02")
        location = event.get("location", "Tuyến Hành Lang Thoát Hiểm Tầng 1")
        v_name = event.get("violation_name", "Vật cản chắn lối thoát hiểm PCCC")
        start_time = event.get("start_timestamp", "10:30:25")
        date_str = event.get("date", datetime.now().strftime("%Y-%m-%d"))
        evt_id = event.get("event_id", "EVT-CCTV")
        duration = event.get("duration_seconds", 30)

        # 1. Tieu de do AI tu soan hoac dung tieu de mac dinh
        if custom_subject and custom_subject.strip():
            subject = custom_subject.strip()
        else:
            subject = f"🚨 [YÊU CẦU GIẢI TỎA KHẨN CẤP] {v_name.upper()} TẠI {cam_id} - {date_str}"

        sup_display = supervisor_name or "Tổ trưởng & Bộ phận Vận hành phụ trách khu vực"

        # 2. Than bai chi dao do AI tu soan hoac dung ban mac dinh
        if custom_message and custom_message.strip():
            ai_message_text = custom_message.strip()
            ai_message_html = ai_message_text.replace("\n", "<br>")
        else:
            ai_message_text = (
                "1. Cử nhân viên di dời vật cản ra khỏi lối thoát hiểm trong vòng 05 phút.\n"
                "2. Đảm bảo toàn bộ tuyến hành lang thông thoáng theo quy chuẩn an toàn PCCC.\n"
                "3. Hệ thống camera sẽ tự động quét lại và ghi nhận thời điểm hoàn thành giải tỏa."
            )
            ai_message_html = (
                "1. Cử nhân viên di dời vật cản ra khỏi lối thoát hiểm trong vòng <strong>05 phút</strong>.<br>"
                "2. Đảm bảo toàn bộ tuyến hành lang thông thoáng theo quy chuẩn an toàn PCCC.<br>"
                "3. Hệ thống camera sẽ tự động quét lại và ghi nhận thời điểm hoàn thành giải tỏa."
            )

        # Evidence path
        raw_img = event.get("evidence_image", "")
        evidence_abs = None
        if raw_img:
            clean_path = raw_img.lstrip("/\\")
            candidate = PROJECT_ROOT / clean_path
            if candidate.exists():
                evidence_abs = candidate

        plain_text = f"""
[YÊU CẦU GIẢI TỎA KHẨN CẤP TẠI HIỆN TRƯỜNG]
Kính gửi: {sup_display}

Hệ thống Camera Giám sát An toàn Nhà kho Thông minh phát hiện sự cố an toàn ĐANG DIỄN RA:
- Mã sự kiện: {evt_id}
- Vị trí: {location} ({cam_id})
- Loại vi phạm: {v_name}
- Thời điểm bắt đầu: {date_str} lúc {start_time}
- Trạng thái hiện trường: ĐANG DIỄN RA (ONGOING) - Kéo dài ~{duration} giây

CHỈ ĐẠO XỬ LÝ TỪ QUẢN ĐỐC:
{ai_message_text}

{f'Ghi chú bổ sung: {custom_note}' if custom_note else ''}
Ảnh bằng chứng vi phạm đã được đính kèm trong thư này.
Hệ thống Giám sát An toàn CCTV - Trung tâm Điều hành Kho vận.
"""

        html_content = f"""<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif; background-color: #f3f4f6; margin: 0; padding: 20px; color: #1f2937; }}
    .container {{ max-width: 650px; margin: 0 auto; background: #ffffff; border-radius: 8px; overflow: hidden; box-shadow: 0 4px 12px rgba(0,0,0,0.1); border: 1px solid #e5e7eb; }}
    .header {{ background: #dc2626; color: #ffffff; padding: 20px; text-align: center; }}
    .header h1 {{ margin: 0; font-size: 20px; text-transform: uppercase; letter-spacing: 0.5px; }}
    .header p {{ margin: 6px 0 0; font-size: 14px; opacity: 0.9; }}
    .body-content {{ padding: 24px; }}
    .alert-box {{ background: #fef2f2; border-left: 4px solid #ef4444; padding: 12px 16px; margin-bottom: 20px; border-radius: 0 4px 4px 0; }}
    .alert-box strong {{ color: #991b1b; }}
    table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; }}
    th, td {{ padding: 10px 12px; text-align: left; border-bottom: 1px solid #e5e7eb; font-size: 14px; }}
    th {{ background-color: #f9fafb; color: #4b5563; font-weight: 600; width: 35%; }}
    td {{ color: #111827; }}
    .badge-ongoing {{ display: inline-block; background: #fee2e2; color: #991b1b; padding: 3px 8px; border-radius: 9999px; font-weight: 700; font-size: 12px; }}
    .action-card {{ background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px; padding: 14px 16px; margin-bottom: 20px; }}
    .action-card h3 {{ margin: 0 0 8px; color: #1e40af; font-size: 15px; }}
    .action-card p {{ margin: 0; font-size: 13.5px; color: #1e3a8a; line-height: 1.6; }}
    .evidence-section {{ text-align: center; margin-top: 15px; padding-top: 15px; border-top: 1px dashed #d1d5db; }}
    .evidence-section img {{ max-width: 100%; border-radius: 6px; border: 2px solid #ef4444; }}
    .footer {{ background: #f9fafb; padding: 16px; text-align: center; font-size: 12px; color: #6b7280; border-top: 1px solid #e5e7eb; }}
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>🚨 YÊU CẦU GIẢI TỎA KHẨN CẤP</h1>
      <p>Hệ thống Giám sát An toàn Nhà kho Thông minh (CCTV AI)</p>
    </div>
    
    <div class="body-content">
      <div class="alert-box">
        <strong>Kính gửi: {sup_display}</strong><br>
        Hệ thống phát hiện chướng ngại vật chiếm dụng khu vực an toàn PCCC đang ở trạng thái <strong>CHƯA GIẢI TỎA</strong>. Đề nghị có mặt xử lý ngay!
      </div>

      <table>
        <tr>
          <th>Mã sự kiện</th>
          <td><strong>{evt_id}</strong></td>
        </tr>
        <tr>
          <th>Camera giám sát</th>
          <td><strong>{cam_id}</strong> — {location}</td>
        </tr>
        <tr>
          <th>Loại sự cố</th>
          <td><span style="color: #dc2626; font-weight: bold;">{v_name}</span></td>
        </tr>
        <tr>
          <th>Thời điểm phát hiện</th>
          <td>{date_str} lúc <strong>{start_time}</strong> (kéo dài ~{duration}s)</td>
        </tr>
        <tr>
          <th>Trạng thái hiện trường</th>
          <td><span class="badge-ongoing">🔴 ĐANG DIỄN RA (ONGOING)</span></td>
        </tr>
      </table>

      <div class="action-card">
        <h3>⚡ CHỈ ĐẠO XỬ LÝ TỪ QUẢN ĐỐC</h3>
        <p>{ai_message_html}</p>
      </div>

      {f'<p style="font-size:13px; color:#4b5563; font-style:italic;"><strong>Ghi chú bổ sung:</strong> {custom_note}</p>' if custom_note else ''}

      <div class="evidence-section">
        <p style="font-weight: 600; font-size: 13px; color: #374151; margin-bottom: 8px;">📷 ẢNH BẰNG CHỨNG TẠI HIỆN TRƯỜNG:</p>
        <img src="cid:evidence_image" alt="Ảnh bằng chứng vi phạm" />
      </div>
    </div>

    <div class="footer">
      Email tự động được gửi từ Hệ thống Điều hành Giám sát An toàn CCTV Warehouse.<br>
      Thời gian phát lệnh: {datetime.now().strftime("%d/%m/%Y %H:%M:%S")}
    </div>
  </div>
</body>
</html>"""

        return {
            "event_id": evt_id,
            "camera_id": cam_id,
            "recipient": target_recipient,
            "supervisor_name": sup_display,
            "subject": subject,
            "body_text": plain_text.strip(),
            "body_html": html_content,
            "evidence_path": str(evidence_abs) if evidence_abs else None
        }

    def send_email(
        self,
        recipient: str,
        subject: str,
        body_html: str,
        body_text: Optional[str] = None,
        evidence_path: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Ket noi Gmail SMTP de gui email that kem anh bang chung.
        """
        if not self.is_configured():
            return {
                "success": False,
                "error": "Chưa cấu hình tài khoản gửi (SMTP_SENDER_EMAIL / SMTP_APP_PASSWORD) trong .env"
            }

        try:
            msg = MIMEMultipart("related")
            msg["Subject"] = subject
            msg["From"] = f"CCTV Safety Warehouse System <{self.sender_email}>"
            msg["To"] = recipient

            msg_alternative = MIMEMultipart("alternative")
            msg.attach(msg_alternative)

            if body_text:
                msg_alternative.attach(MIMEText(body_text, "plain", "utf-8"))
            msg_alternative.attach(MIMEText(body_html, "html", "utf-8"))

            # Dinh kem anh bang chung
            if evidence_path and os.path.exists(evidence_path):
                try:
                    with open(evidence_path, "rb") as f:
                        img_data = f.read()
                    
                    # 1. Inline image de hien thi trong the <img src="cid:evidence_image">
                    img_part = MIMEImage(img_data)
                    img_part.add_header("Content-ID", "<evidence_image>")
                    img_part.add_header("Content-Disposition", "inline", filename=os.path.basename(evidence_path))
                    msg.attach(img_part)
                except Exception as img_err:
                    print(f"[EMAIL] Khong the dinh kem anh: {img_err}")

            # Ket noi SMTP Gmail
            server = smtplib.SMTP(self.host, self.port, timeout=15)
            server.starttls()
            server.login(self.sender_email, self.app_password)
            server.sendmail(self.sender_email, [recipient], msg.as_string())
            server.quit()

            sent_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            print(f"[EMAIL SUCCESS] Da gui email den {recipient} luc {sent_time}!")
            return {
                "success": True,
                "recipient": recipient,
                "sent_at": sent_time,
                "subject": subject
            }

        except Exception as e:
            err_msg = str(e)
            print(f"[EMAIL ERROR] Gui email that bai: {err_msg}")
            return {
                "success": False,
                "error": err_msg
            }


email_service = EmailService()
