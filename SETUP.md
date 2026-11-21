# Hướng dẫn cài đặt & chạy dự án trên máy mới

> Tài liệu này dành cho người mới clone repo **và cả trợ lý AI (Claude, Copilot, ChatGPT...)** hỗ trợ họ.
> Làm lần lượt từng bước, chạy lệnh tại **thư mục gốc của repo** (nơi có file `README.md`).

## 0. Vì sao cần file zip?

Git **không chứa** video, ảnh bằng chứng và model AI (file quá lớn, đã bị loại trong `.gitignore`).
Các file này được gửi riêng trong gói **`cctv_assets.zip`** (~250 MB). Thiếu gói này thì:
- Web không phát được video camera.
- Agent không gửi được ảnh bằng chứng.
- Không phát hiện được vật cản (thiếu model `weights/pallet_*.pt`).

## 1. Yêu cầu

- Python **3.10** (khuyến nghị 3.10.x; đã kiểm tra trên 3.10.11)
- Git
- Windows / macOS / Linux đều được (lệnh bên dưới viết cho Windows PowerShell)
- API key Google Gemini (miễn phí tại https://aistudio.google.com/apikey)

## 2. Clone repo

```powershell
git clone https://github.com/NguyenVanTruong123/agentic-cctv-warehouse.git
cd agentic-cctv-warehouse
```

## 3. Giải nén gói tài nguyên `cctv_assets.zip`

Chép `cctv_assets.zip` vào **thư mục gốc của repo**, rồi giải nén **ngay tại đó** (đường dẫn trong zip đã đúng cấu trúc, KHÔNG giải nén vào thư mục con mới):

```powershell
Expand-Archive -Path cctv_assets.zip -DestinationPath . -Force
```

> macOS/Linux: `unzip -o cctv_assets.zip`
> Nếu giải nén bằng WinRAR/7-Zip: chọn **"Extract Here"**, không chọn "Extract to cctv_assets\".

### Cấu trúc sau khi giải nén (bắt buộc đúng như sau)

```text
agentic-cctv-warehouse/
├── yolov8n.pt                          ← từ zip
├── yolov8s-worldv2.pt                  ← từ zip
├── weights/                            ← từ zip
│   ├── pallet_yolo.pt
│   └── pallet_forklift_yolo.pt
├── data/videos/                        ← video gốc (từ zip) - dùng để quét / giả lập camera
│   ├── vatcanchanduongxenang.mp4                       (CAM-01)
│   ├── vat_can_chan_duong_di_thoat_hiem_1.mp4          (CAM-02, video 1)
│   ├── vat_can_chan_duong_di_thoat_hiem_2.mp4          (CAM-02, video 2)
│   └── YTSave.to_YouTube_Media_DU4aGZdyJBI_warehouse-camera-hd-sdi_001_1080p.mp4  (CAM-03)
├── storage/
│   ├── cctv_videos/                    ← video đã render khung đỏ để phát trên web (từ zip)
│   │   ├── vat_can_xe_nang_preview.mp4
│   │   ├── hanh_lang_thoat_hiem_preview_1.mp4
│   │   ├── hanh_lang_thoat_hiem_preview_2.mp4
│   │   └── dock_boc_do_preview.mp4
│   ├── evidence/                       ← ảnh bằng chứng EVT-*.jpg (từ zip)
│   ├── events/events.json              (có sẵn trong git)
│   └── cctv_warehouse.db               (có sẵn trong git - SQLite)
├── config/cameras.json                 (có sẵn trong git)
├── src/  web/  scripts/  docs/ ...     (có sẵn trong git)
```

**Lưu ý:** tên file video phải giữ nguyên, vì `config/cameras.json` và `src/api/main.py` tham chiếu đúng các tên này.

### Kiểm tra nhanh

```powershell
Get-ChildItem data/videos, storage/cctv_videos, weights -Filter *.* | Select-Object FullName, Length
```

Phải thấy đủ 4 video gốc, 4 video preview và 2 file `.pt` trong `weights/`.

## 4. Tạo môi trường Python & cài thư viện

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
pip install av
```

> Nếu PowerShell báo lỗi "running scripts is disabled", chạy một lần:
> `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`
>
> `av` cần cho các script render video trong `scripts/` (chưa có trong `requirements.txt`).

## 5. Cấu hình biến môi trường `.env`

```powershell
Copy-Item .env.example .env
```

Mở `.env` và điền:

```env
# Bắt buộc - LLM chính
GOOGLE_API_KEY=<gemini_api_key_cua_ban>

# Tùy chọn - LLM dự phòng
DEEPSEEK_API_KEY=
DEEPSEEK_BASE_URL=https://api.deepseek.com

# Tùy chọn - chỉ cần nếu muốn Agent gửi email điều phối thật
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_SENDER_EMAIL=<gmail_gui_di>
SMTP_APP_PASSWORD=<app_password_16_ky_tu_cua_gmail>
DEFAULT_DISPATCH_RECIPIENT=<email_nguoi_nhan_mac_dinh>
```

> **Không commit file `.env`** (đã có trong `.gitignore`). Mỗi người dùng API key của riêng mình.
> Gmail App Password tạo tại: Google Account → Security → 2-Step Verification → App passwords.

## 6. Chạy hệ thống

```powershell
uvicorn src.api.main:app --reload --port 8000
```

Mở trình duyệt: **http://localhost:8000**

- Khung trái: video camera (LIVE / PLAYBACK).
- Khung phải: chat với Agent. Thử hỏi: *"Tình hình cam 2 hôm nay thế nào?"*, *"Liệt kê tất cả vi phạm từ trước tới nay"*.
- Nút micro: nói tiếng Việt (nên dùng Chrome / Edge).

Kiểm tra API: http://localhost:8000/api/v1/health

## 7. Các script hữu ích (không bắt buộc)

| Lệnh | Tác dụng |
|---|---|
| `python scripts/view_db.py` | Xem nhanh dữ liệu trong SQLite |
| `python scripts/scan_cam02_obstruction.py` | Quét lại video CAM-02 tìm vật cản, ghi sự kiện vào DB |
| `python scripts/render_obstacle_video.py` | Render lại video preview có khung đỏ |
| `python scripts/select_zone.py` | Vẽ lại vùng đa giác nguy hiểm cho camera (khi đổi video) |
| `python scripts/train_yolo.py` | Huấn luyện lại model pallet/xe nâng từ `dataset/` |

> Script dùng YOLO-World (`yolov8s-worldv2.pt`) sẽ tự tải thêm model CLIP lần đầu chạy (~340 MB, cần Internet).

## 8. Lỗi thường gặp

| Hiện tượng | Nguyên nhân / cách sửa |
|---|---|
| Web hiện camera nhưng video đen / 404 | Chưa giải nén zip, hoặc giải nén sai chỗ (bị lồng thêm thư mục `cctv_assets/`). Xem lại bước 3 |
| Ảnh bằng chứng không hiển thị | Thiếu `storage/evidence/*.jpg` |
| Agent trả lời lỗi / không phản hồi | Thiếu hoặc sai `GOOGLE_API_KEY` trong `.env` |
| `ModuleNotFoundError: src` | Phải chạy lệnh từ thư mục gốc repo, không `cd` vào `src/` |
| `FileNotFoundError: weights/pallet_...pt` | Thiếu thư mục `weights/` từ zip |
| Gửi email thất bại | Chưa cấu hình `SMTP_*`, hoặc dùng mật khẩu Gmail thường thay vì App Password |

## 9. Ghi chú cho trợ lý AI

- Kiến trúc tổng quan: xem `README.md` và `docs/SYSTEM_ARCHITECTURE.md`.
- Backend: `src/api/main.py` (FastAPI). Agent: `src/agent/` (LangGraph, Gemini 2.5 Flash, fallback DeepSeek). CV: `src/cv_engine/` + `scripts/`. DB: `src/database/db_manager.py` (SQLite `storage/cctv_warehouse.db`).
- Tọa độ polygon trong `config/cameras.json` được vẽ cho **đúng các video trong zip** (theo độ phân giải gốc). Nếu dùng video khác phải vẽ lại bằng `scripts/select_zone.py`.
- Không commit các file media/model/`.env`; chúng đã được loại trong `.gitignore`.
