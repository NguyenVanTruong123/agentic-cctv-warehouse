# Hướng dẫn cài đặt & chạy dự án trên máy mới

> Tài liệu này dành cho người mới clone repo **và cả trợ lý AI (Claude, Copilot, ChatGPT...)** hỗ trợ họ.
> Làm lần lượt từng bước, chạy lệnh tại **thư mục gốc của repo** (nơi có file `README.md`).

## 0. Vì sao cần file zip?

Git **không chứa** video, ảnh bằng chứng và model AI (file quá lớn, đã bị loại trong `.gitignore`).
Các file này được gửi riêng trong gói **`cctv_assets.zip`** (~260 MB). Thiếu gói này thì:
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
│   ├── YTSave.to_YouTube_Media_DU4aGZdyJBI_warehouse-camera-hd-sdi_001_1080p.mp4  (CAM-03)
│   ├── 4477607-hd_1280_720_30fps.mp4                   (CAM-04, video nền - ai cũng mặc áo phản quang)
│   └── 10817415-hd_1280_720_30fps.mp4                  (CAM-04, video sự cố - 1 người không mặc áo)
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

Phải thấy đủ 6 video gốc, 4 video preview và 2 file `.pt` trong `weights/`.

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

## 6b. Camera ảo (giả lập camera chạy liên tục)

Camera ảo phát **video nền** lặp vô hạn; video **sự cố** được lên lịch phát chen vào (phát ngay / hẹn giờ).
YOLO phân tích **1 frame/giây theo giờ thật**, tạo / cập nhật / kết thúc sự kiện ngay khi video đang chạy và đẩy cảnh
báo realtime (SSE) sang web xem camera (khung đỏ, popup, âm báo).

**Lần đầu (sau khi giải nén zip):**

```powershell
pip install -r requirements.txt                 # có thêm imageio-ffmpeg (kèm sẵn ffmpeg) và pytest
python scripts/seed_recordings.py               # cắt 4 video nền, đăng ký video vào thư viện, gắn video cho sự kiện mẫu
```

**Thêm vào `.env`:**

```env
ENABLE_VIRTUAL_CAMERAS=true        # bật camera ảo cùng server (false/không có = tắt, web chạy như cũ)
ADMIN_PASSWORD=<mật khẩu riêng>    # đăng nhập trang quản trị; để trống = không ai đăng nhập được
```

Chạy server như bước 6 rồi mở:

| Trang | Dùng để |
|---|---|
| http://localhost:8000 | Xem camera LIVE: khung đỏ, popup + âm báo (bấm "🔕 Bật âm báo" 1 lần), ⏪ xem lại sự kiện |
| http://localhost:8000/admin.html | Quản trị: tải video lên & lên lịch, thư viện video, camera (bật/tắt/tốc độ/sửa/thêm), vẽ vùng nguy hiểm + luật, mức độ vi phạm, dòng thời gian, dung lượng |

**Demo nhanh (không cần giao diện)** – server đang chạy:

```powershell
python scripts/play_incident.py --list                     # xem video sự cố
python scripts/play_incident.py CAM-02 REC-0005 --speed 2  # CAM-02 phát video có ghế chắn lối thoát hiểm (x2)
```

→ ~12 giây sau (x2) web hiện khung đỏ + popup "VI PHẠM"; sau 30 giây video → "LEO THANG"; hết video → về nền → sau 5 giây kết thúc.

> **Máy yếu?** 3 camera cùng chạy YOLO tốn CPU (khi demo để tốc độ ≤ x2). Có thể dùng **chế độ replay**: chạy
> `python scripts/build_timelines.py` (tính sẵn kết quả YOLO, vài phút) rồi đổi camera sang "Replay" ở trang quản trị
> → giảm ~10 lần CPU, kết quả giống hệt. Chạy lại `build_timelines.py` sau khi đổi video / vùng / luật.

**Dùng camera thật (tùy chọn)** – trang quản trị → Camera → Sửa → "Nguồn trực tiếp":

- Webcam: nhập `0` (webcam đầu tiên).
- RTSP: nhập `rtsp://...`. Muốn giả lập RTSP từ file video: chạy [MediaMTX](https://github.com/bluenviron/mediamtx/releases)
  rồi `ffmpeg -re -stream_loop -1 -i data/videos/cam02_idle.mp4 -c copy -f rtsp rtsp://localhost:8554/cam02`,
  nhập nguồn `rtsp://localhost:8554/cam02`. Mất tín hiệu → web hiện "MẤT TÍN HIỆU", tự kết nối lại.
- Đổi nguồn khác độ phân giải → vẽ lại vùng ở tab "Vẽ vùng".

**ffmpeg:** đã có sẵn qua gói pip `imageio-ffmpeg` (cắt video nền, chuyển mã video upload sang H.264). Cài ffmpeg
hệ thống (`winget install Gyan.FFmpeg`) chỉ cần nếu muốn chạy lệnh `ffmpeg` trực tiếp (VD giả lập RTSP).

Log camera ảo: `storage/logs/camera.log`.

## 6c. Nhận cảnh báo trên điện thoại qua Telegram (tùy chọn)

Agent gửi ảnh vi phạm + nhận định + nút **Duyệt và gửi email / Bỏ qua** về Telegram. Bấm trên điện thoại = bấm trên web.

1. Cài Telegram, tìm **@BotFather**, gửi `/newbot`, đặt tên → nhận **mã bot** dạng `123456:ABC...`.
2. Thêm vào `.env` (**không gửi mã này cho ai, không commit**):
   ```env
   TELEGRAM_BOT_TOKEN=<mã bot>
   ```
3. Khởi động lại server, mở bot vừa tạo trên điện thoại, gửi `/start` → bot trả lời **mã chat** của bạn.
4. Thêm vào `.env` rồi khởi động lại server lần nữa:
   ```env
   TELEGRAM_CHAT_ID=<mã chat>
   ```
5. Gửi `/start` lần nữa, bot báo "Bot đã kết nối" là xong. Thử: `python scripts/play_incident.py CAM-04 REC-0009`.

Chỉ tài khoản có mã chat trên mới bấm được nút. Máy chạy server cần có mạng, không cần mở cổng.
Ảnh bằng chứng sẽ được gửi qua máy chủ Telegram.

## 7. Các script hữu ích (không bắt buộc)

| Lệnh | Tác dụng |
|---|---|
| `python scripts/view_db.py` | Xem nhanh dữ liệu trong SQLite |
| `python scripts/seed_recordings.py` | Đăng ký video nền / sự cố vào thư viện, gắn video cho sự kiện mẫu (chạy lại an toàn) |
| `python scripts/play_incident.py CAM-02 REC-0005` | Phát / hẹn giờ (`--at`) / thay thế (`--replace`) video sự cố qua API quản trị |
| `python scripts/scan_recording.py --camera CAM-02` | Quét nhanh video → nạp sự kiện (cùng detector + tracker của camera ảo) |
| `python scripts/build_timelines.py` | Tính sẵn kết quả YOLO cho chế độ replay |
| `python scripts/e2e_virtual_camera.py [--with-agent]` | Chạy 7 kịch bản kiểm thử trọn luồng → `docs/TEST_REPORT_VIRTUAL_CAMERA.md` (tự sao lưu & khôi phục DB) |
| `python -m pytest tests/` | Chạy toàn bộ test tự động |
| `python scripts/render_obstacle_video.py` | Render lại video preview có khung đỏ (cũ) |
| `python scripts/select_zone.py` | Vẽ vùng bằng cửa sổ OpenCV (cũ – nên dùng tab "Vẽ vùng" ở trang quản trị) |
| `python scripts/train_yolo.py` | Huấn luyện lại model pallet/xe nâng từ `dataset/` |
| ~~`python scripts/scan_cam02_obstruction.py`~~ | Đã ngừng dùng – thay bằng `scan_recording.py` |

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
| Web không có nhãn "🔴 LIVE", không có chip "Camera ảo" | Chưa có `ENABLE_VIRTUAL_CAMERAS=true` trong `.env` (web chạy chế độ cũ) |
| Camera "MẤT TÍN HIỆU – chưa có video nền" | Chưa chạy `scripts/seed_recordings.py`, hoặc camera mới chưa upload video nền |
| Trang quản trị báo "Chưa cấu hình ADMIN_PASSWORD" | Thêm `ADMIN_PASSWORD=...` vào `.env` rồi khởi động lại server |
| Log báo "Xu ly cham, bo qua N frame" | CPU không kịp (nhiều camera / tốc độ cao / nhiều luật): giảm tốc độ, bớt luật, hoặc dùng chế độ replay |
| Không nghe âm báo | Trình duyệt chặn âm thanh tới khi bấm "🔕 Bật âm báo" trên trang xem camera |

## 9. Ghi chú cho trợ lý AI

- Kiến trúc tổng quan: xem `README.md` và `docs/SYSTEM_ARCHITECTURE.md`.
- Backend: `src/api/main.py` (FastAPI). Agent: `src/agent/` (LangGraph, Gemini 2.5 Flash, fallback DeepSeek). CV: `src/cv_engine/` + `scripts/`. DB: `src/database/db_manager.py` (SQLite `storage/cctv_warehouse.db`).
- Tọa độ polygon trong `config/cameras.json` được vẽ cho **đúng các video trong zip** (theo độ phân giải gốc). Nếu dùng video khác phải vẽ lại ở tab "Vẽ vùng" của `/admin.html`.
- Camera ảo: `src/cv_engine/` (`frame_source` → `detectors` → `event_tracker` → `services/alert_bus`, điều phối bởi `camera_manager`; `replay`, `offline_scan`). API: `src/api/stream.py` (status, SSE, timeline, playback), `src/api/admin.py` (quản trị). Web: `web/js/live.js`, `web/admin.html` + `web/js/admin/`. Tiến độ & quyết định thiết kế: `docs/PROGRESS_VIRTUAL_CAMERA.md`.
- Phần Agent nhận cảnh báo realtime bằng `from src.services.alert_bus import add_listener; add_listener(fn, types={"EVENT_ESCALATED"})`.
- Không commit các file media/model/`.env`; chúng đã được loại trong `.gitignore`.
