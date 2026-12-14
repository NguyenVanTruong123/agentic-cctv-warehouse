# 🏭 Agentic CCTV Warehouse: AI Agent trực ca an toàn kho

[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![LangGraph](https://img.shields.io/badge/Agent-LangGraph-orange.svg)](https://github.com/langchain-ai/langgraph)
[![YOLOv8](https://img.shields.io/badge/CV-YOLOv8-green.svg)](https://github.com/ultralytics/ultralytics)
[![FastAPI](https://img.shields.io/badge/Backend-FastAPI-teal.svg)](https://fastapi.tiangolo.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Camera phát hiện vi phạm, và **Agent tự xử lý mà không cần ai hỏi**: xem ảnh bằng chứng, tra lịch sử tái phạm, đọc quy chế,
soạn đề xuất và email, rồi quay lại kiểm tra hiện trường. Con người giữ quyền quyết định cuối cùng.

## 🎬 Video demo (2 phút 28 giây)

https://github.com/user-attachments/assets/570eb671-7766-4e39-ba3d-40a9be6a31f4

Camera phát hiện vi phạm, Agent tự điều tra và soạn đề xuất, quản đốc duyệt trên web hoặc qua Telegram,
email kèm ảnh bằng chứng, Agent quay lại hiện trường, hỏi đáp tiếng Việt và báo cáo giao ca bằng file Word.
Bản nét hơn (1080p, 20 MB): [tải tại đây](https://github.com/NguyenVanTruong123/agentic-cctv-warehouse/raw/main/docs/demo/Video_Demo_AgenticCCTV.mp4).

---

## 🤖 Điểm khác một chatbot hỏi đáp

| | Chatbot thông thường | Agent trực ca trong dự án |
|---|---|---|
| Khi nào chạy | Khi người dùng hỏi | **Tự chạy** khi camera báo vi phạm hoặc sự kiện leo thang |
| Cách làm | Trả lời 1 lượt | **Tự chọn công cụ** nhiều bước, hiện từng bước trên web |
| Kiểm tra lại | Không | Xem ảnh để nghi ngờ báo nhầm; **quay lại hiện trường** sau 60 giây |
| Hành động | Chỉ nói | Đề xuất gửi email / đóng sự kiện / leo thang, **chờ người duyệt** |
| Dấu vết | Không | **Nhật ký** mọi việc Agent và người duyệt đã làm |

```mermaid
flowchart LR
    CAM[Camera ảo + YOLOv8] -->|vi phạm| BUS[Alert bus]
    BUS --> SEE[1. Xem ảnh bằng chứng<br/>Gemini]
    SEE --> INV[2. Điều tra bằng công cụ<br/>lịch sử · quy chế · sổ sự kiện]
    INV --> PRO[3. Đề xuất + bản thảo email]
    PRO --> HUMAN{Quản đốc duyệt?<br/>web hoặc điện thoại}
    PRO -->|ảnh + nút bấm| PHONE[📱 Telegram]
    PHONE --> HUMAN
    HUMAN -->|Duyệt| MAIL[Gửi email<br/>sự kiện: Đang xử lý]
    HUMAN -->|Bỏ qua| LOG[(Nhật ký Agent)]
    PRO -->|sau 60 giây| FOLLOW{4. Còn vi phạm?}
    FOLLOW -->|Hết| CLOSE[Đề xuất đóng sự kiện]
    FOLLOW -->|Còn| ESC[Đề xuất báo quản lý cấp trên]
    MAIL --> LOG
    LOG --> REPORT[📋 Báo cáo giao ca]
```

### Các khả năng của Agent

- **Trực ca chủ động** (`src/agent/proactive.py`): đồ thị LangGraph, công cụ *chỉ đọc*; chọn mức ưu tiên theo mức độ và số lần tái phạm.
- **Xác minh bằng ảnh** (`vision.py`): mô tả hiện trường theo đúng quy định của từng loại lỗi; nghi báo nhầm thì gắn nhãn "Cần kiểm tra lại".
- **Theo dõi sau cảnh báo**: hết vi phạm → đề xuất đóng; còn → đề xuất leo thang.
- **Báo cáo giao ca** (`report.py`): số liệu tính từ database (không để LLM tự đếm), LLM viết nhận xét; sửa được trước khi gửi email hoặc **tải file Word** có bảng việc tồn và ảnh bằng chứng.
- **Duyệt trên điện thoại** (`telegram_bot.py`): ảnh khoanh đỏ và nút Duyệt / Bỏ qua về Telegram; bấm ở đâu thì nơi còn lại tự cập nhật.
- **Nhật ký Agent** (`journal.py`, trang `/agent.html`): thời gian phản ứng, số đề xuất, duyệt, bỏ qua.
- **Chatbot tiếng Việt** (`graph.py`): tra cứu sự kiện, thống kê, quy chế, cập nhật trạng thái, soạn và gửi email, lập báo cáo; nói và nghe bằng giọng nói.

### An toàn khi để AI hành động

- Agent trực ca **không có công cụ gửi email hay sửa dữ liệu**; việc đó chỉ xảy ra khi người đã đăng nhập bấm duyệt.
- Chatbot bị từ chối gửi email / đổi trạng thái nếu chưa đăng nhập (kiểm tra trong code, không dựa vào lời nhắc).
- LLM lỗi hoặc hết quota → Gemini chuyển sang DeepSeek; vẫn lỗi thì Agent ra đề xuất theo luật có sẵn.

---

## 🎥 Giám sát camera

- **Camera ảo** phát video nền lặp liên tục, video sự cố phát theo lịch; phân tích theo giờ thật, khung đỏ + popup + âm báo, xem lại có khung.
- **Loại vi phạm:** đi vào làn xe nâng, vật cản làn xe nâng, vật cản lối thoát hiểm PCCC, không mặc áo phản quang.
- **Trang quản trị** (`/admin.html`): tải video, lên lịch, quản lý camera, vẽ vùng và gắn luật, mức độ vi phạm.

---

## 🚀 Chạy thử

Cần Python 3.10+ và gói `cctv_assets.zip` (video, model; không nằm trong git). Chi tiết: **[SETUP.md](SETUP.md)**.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Expand-Archive -Path cctv_assets.zip -DestinationPath . -Force
Copy-Item .env.example .env
```

Điền tối thiểu vào `.env`:

```env
GOOGLE_API_KEY=<gemini_api_key>
ENABLE_VIRTUAL_CAMERAS=true
ADMIN_PASSWORD=<mật khẩu quản trị>
```

```powershell
python scripts/seed_recordings.py
uvicorn src.api.main:app --port 8000
```

| Trang | Nội dung |
|---|---|
| http://localhost:8000 | Camera LIVE, chat, thẻ đề xuất của Agent, báo cáo giao ca |
| http://localhost:8000/agent.html | Nhật ký Agent |
| http://localhost:8000/admin.html | Quản trị camera và video |

## 🎬 Kịch bản demo (khoảng 2 phút)

Khi server đang chạy, phát video có người không mặc áo phản quang ở CAM-04:

```powershell
python scripts/play_incident.py CAM-04 REC-0009
```

1. Khung đỏ quanh người không mặc áo, popup vi phạm.
2. Thẻ **Agent trực ca** hiện ra; mở "các bước đã làm" để xem Agent tự gọi công cụ.
3. Nếu đã cài Telegram: điện thoại rung, có ảnh vi phạm và nút duyệt.
4. Chờ khoảng 1 phút: Agent quay lại và đề xuất đóng sự kiện.
5. Bấm **📋 Báo cáo giao ca**, sau đó mở **📖 Nhật ký Agent**.

Cùng camera, cùng lỗi thì Agent chỉ báo lại sau 5 phút (`AGENT_COOLDOWN_SECONDS`).

## ⚙️ Cấu hình Agent (`.env`)

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `AGENT_PROACTIVE` | `true` | Bật Agent trực ca |
| `AGENT_VISION` | `true` | Gửi ảnh bằng chứng cho Gemini xác minh (ảnh được gửi tới Google) |
| `AGENT_FOLLOWUP_SECONDS` | `60` | Sau bao lâu Agent quay lại kiểm tra |
| `AGENT_COOLDOWN_SECONDS` | `300` | Chống báo dồn |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | (trống) | Nhận và duyệt đề xuất trên Telegram (cách tạo bot: SETUP.md mục 6c) |
| `MANAGER_EMAIL` | (trống) | Nhận email leo thang và báo cáo giao ca |
| `SMTP_*`, `DEFAULT_DISPATCH_RECIPIENT` | | Cần để gửi email thật |

---

## 📂 Cấu trúc

```text
src/agent/      Agent trực ca, xác minh ảnh, báo cáo, nhật ký, chatbot và công cụ
src/cv_engine/  Camera ảo, YOLO, vùng/luật, theo dõi sự kiện
src/api/        FastAPI: chat, sự kiện, SSE, quản trị
src/database/   SQLite
src/services/   Alert bus, email
web/            Giao diện giám sát, quản trị, nhật ký
tests/          Kiểm thử tự động: python -m pytest tests/
```

## ⚠️ Giới hạn hiện tại

- Camera là **giả lập bằng video**; hệ thống có hỗ trợ webcam / RTSP nhưng demo dùng video.
- Nhận diện áo phản quang dựa trên **tỉ lệ màu** trên thân người, chưa phải mô hình huấn luyện riêng; áo thường màu vàng/cam có thể bị tính là áo bảo hộ.
- **Chưa đo precision / recall**; ngưỡng được chỉnh trên chính các video demo.
- Xác minh ảnh bằng LLM có thể sai, vì vậy người duyệt luôn là bước cuối.
- Khởi động lại server vẫn giữ đề xuất đang chờ duyệt, nhưng lịch "quay lại kiểm tra" chưa chạy thì bị bỏ.

## 📜 Giấy phép

[MIT License](LICENSE).
