# Giao việc: Module Camera ảo trọn luồng (Quản trị → Phân tích AI → Hiển thị)

> **Phạm vi trọn gói:** Web quản trị (upload / hẹn giờ video) → Camera ảo phát theo giờ thật → YOLO phân tích & tạo sự kiện → Đẩy (SSE) sang web xem camera → Web xem hiển thị video, khung đỏ, cảnh báo.
> **Không thuộc phạm vi:** phần Agent/chatbot (`src/agent/`) — người khác làm: nhận `EVENT_ESCALATED` để tự soạn mail điều phối.

> Dành cho người được giao (và trợ lý AI của họ). Đọc `SETUP.md` để cài đặt trước, `README.md` để hiểu tổng quan.

## Mục tiêu

Hiện tại hệ thống **quét cả file video một lần** (offline) rồi ghi sự kiện vào DB.
Cần chuyển sang **giả lập camera chạy liên tục**: video được đọc **đúng tốc độ thời gian thực** (1 frame/giây), YOLO phát hiện vi phạm **ngay khi frame tới**, sự kiện được tạo/cập nhật/kết thúc **trong lúc video đang chạy**, và mỗi thay đổi trạng thái được **phát ra cho hệ thống cảnh báo**.

Không có camera thật → nguồn là file mp4 (bắt buộc), RTSP và webcam (mở rộng).

## Cơ chế vận hành đã chốt: Video nền + Video sự cố hẹn giờ

```
CAM-02:  [nền][nền][nền][── video sự cố ──][nền][nền][nền] ...
                        ▲ tới giờ hẹn      ▲ hết video sự cố → tự quay về nền
```

- **Video nền (`kind = idle`)**: mỗi camera có đúng 1 video cảnh bình thường, **lặp vô hạn**. Khi chưa có gì xảy ra, camera chỉ phát video này → không có sự kiện.
- **Video sự cố (`kind = incident`)**: video có vi phạm (vật cản, người vào làn cấm...). Được **lên lịch phát** vào một thời điểm `start_at`. Tới giờ → camera chuyển từ nền sang video sự cố; phát hết → **tự quay về video nền**.
- **Quy tắc thời gian khi upload** (trang quản trị — người khác làm): ô "Phát lúc" **mặc định = thời gian hiện tại** (upload xong là phát ngay); chỉnh sang tương lai = hẹn giờ; không cho chọn quá khứ. Video nền không có ô thời gian.
- **YOLO chạy trên mọi frame** (cả video nền) — nên video nền phải "sạch", và khi chuyển nguồn **giữ nguyên trạng thái tracker**: hết video sự cố → về nền (sạch) → sau `gap_seconds` sự kiện tự chuyển ENDED, đúng như vật cản được dọn đi. Không cần xử lý đặc biệt "hết video giữa sự kiện".
- Giờ của sự kiện = **giờ thật** lúc frame được xử lý.

## Phạm vi file

| Được tạo / sửa | Không sửa (người khác đang làm) |
|---|---|
| `src/cv_engine/` (thêm file mới) | `src/agent/` (Agent, tools, prompts) |
| `src/services/alert_bus.py` (mới) | `src/services/email_service.py` |
| `src/api/admin.py`, `src/api/stream.py` (router mới) | `web/js/chat.js`, `web/js/voice.js` |
| `src/api/main.py` — **chỉ thêm**: `include_router(...)` + đoạn startup/shutdown | Các endpoint cũ trong `main.py` (chat, tts, dispatch). Riêng `get_cameras` / `get_events` được sửa ở Task 12 — báo trước |
| `src/database/db_manager.py` — **chỉ thêm** bảng mới + hàm truy vấn | |
| `config/cameras.json` (thêm trường `detector`, `gap_seconds`...) | |
| `web/admin.html`, `web/js/admin/*.js` (mới) | |
| `web/js/player.js`, `web/js/camera.js`, `web/index.html`, `web/style.css` (phần hiển thị camera) | |
| `scripts/`, `tests/` | |

Làm trên nhánh riêng: `git checkout -b feature/virtual-camera`, xong tạo Pull Request.

---

## Danh sách công việc

### Task 0 — Bảng dữ liệu mới (`src/database/db_manager.py`)

Thêm vào `init_db()` (dùng `CREATE TABLE IF NOT EXISTS`, không đụng bảng cũ):

```sql
-- Thư viện video (trang quản trị ghi vào khi upload)
CREATE TABLE IF NOT EXISTS recordings (
    recording_id TEXT PRIMARY KEY,          -- VD: REC-0001
    camera_id TEXT NOT NULL,
    file_path TEXT NOT NULL,                -- VD: data/videos/xxx.mp4
    kind TEXT NOT NULL,                     -- 'idle' | 'incident'
    duration_seconds REAL, fps REAL, width INTEGER, height INTEGER,
    status TEXT DEFAULT 'ready',            -- 'processing' (đang kiểm tra/chuyển mã) | 'ready' | 'error' — CHỈ phát video 'ready'
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
-- Lịch phát video sự cố (trang quản trị ghi, CameraManager đọc & cập nhật status)
CREATE TABLE IF NOT EXISTS schedules (
    schedule_id TEXT PRIMARY KEY,           -- VD: SCH-0001
    camera_id TEXT NOT NULL,
    recording_id TEXT NOT NULL,
    start_at TEXT NOT NULL,                 -- ISO, giờ thật SỚM NHẤT được phát: 2026-11-21T10:30:00
    status TEXT DEFAULT 'PENDING',          -- PENDING | PLAYING | DONE | INTERRUPTED | MISSED | CANCELLED
    started_at TEXT,                        -- giờ phát THỰC TẾ (có thể muộn hơn start_at nếu phải xếp hàng)
    ended_at TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
-- Lịch sử phát thực tế (CameraManager ghi) — dùng vẽ dòng thời gian & tìm video khi xem lại sự kiện
CREATE TABLE IF NOT EXISTS playback_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    camera_id TEXT NOT NULL,
    recording_id TEXT NOT NULL,
    schedule_id TEXT,                       -- NULL nếu là video nền
    started_at TEXT NOT NULL,
    ended_at TEXT                           -- NULL khi đang phát
);
```

Thêm hàm: `insert_recording`, `get_recordings(camera_id, kind)`, `get_idle_recording(camera_id)`, `insert_schedule`, `get_due_schedules(now)`, `update_schedule_status`, `start_playback`, `end_playback`, `find_playback_at(camera_id, datetime)`.
Bảng `events` thêm cột `recording_id TEXT` (migrate bằng `ALTER TABLE` như cách đang làm với `lifecycle_status`).

Dữ liệu mẫu: script `scripts/seed_recordings.py` đăng ký sẵn các video trong `data/videos/` vào `recordings` (mỗi camera 1 video nền + video sự cố).
**Video nền chưa có** → cắt từ chính video sự cố đoạn hành lang trống (trước khi vật cản xuất hiện) bằng ffmpeg, ví dụ:
`ffmpeg -ss 0 -t 20 -i data/videos/vat_can_chan_duong_di_thoat_hiem_1.mp4 -c copy data/videos/cam02_idle.mp4`
(chạy YOLO kiểm tra đoạn cắt **không có** vật cản nào).

**Xong khi:** chạy server lần đầu tự tạo 3 bảng; `seed_recordings.py` chạy xong `get_idle_recording("CAM-02")` trả về video nền.

### Task 1 — Nguồn video theo thời gian thực (`src/cv_engine/frame_source.py`)

Một lớp `FrameSource` trả lần lượt từng frame **theo đồng hồ thật**:

- Nguồn là **file mp4**: lấy 1 frame mỗi `1 / fps_sample_rate` giây (bỏ qua các frame ở giữa, đừng decode từng frame rồi vứt nếu chậm — dùng `CAP_PROP_POS_FRAMES` hoặc `grab()`), sau đó `sleep` cho đủ nhịp. Tham số `loop=True` (video nền: hết thì phát lại từ đầu) / `loop=False` (video sự cố: hết thì báo kết thúc để chuyển về nền).
- Nguồn là **chuỗi `rtsp://...`** hoặc **số `0`** (webcam): đọc frame mới nhất, không cần sleep.
- Mỗi frame trả về kèm: `frame`, `video_second` (giây trong video), `wall_time` (giờ thật), `loop_index` (lần phát thứ mấy).
- Có tham số `speed` (mặc định 1.0; 5.0 = nhanh gấp 5 lần) để demo không phải chờ lâu.
- Mất kết nối RTSP/webcam → thử kết nối lại sau vài giây, không làm sập chương trình.

**Xong khi:** chạy thử script in ra mỗi giây một dòng `CAM-02 | giây 12 | 14:30:05`, video 60s mất đúng ~60s (speed=1) hoặc ~12s (speed=5).

### Task 2 — Bộ phát hiện theo từng camera (`src/cv_engine/detectors.py`)

Tách logic phát hiện ra khỏi script cũ để dùng chung:

- `PersonIntrusionDetector`: lấy từ `src/cv_engine/video_scanner.py` (YOLO class `person`, kiểm tra điểm bàn chân `foot_point` trong polygon).
- `ObstacleDetector`: lấy từ `scripts/scan_cam02_obstruction.py` (`OBSTACLE_CLASSES`, điểm `cy = y1 + 0.65*h`, lọc hộp nhỏ hơn 40px) và/hoặc model tự train `weights/pallet_forklift_yolo.pt`.
- Cả hai có chung hàm: `detect(frame) -> list[{"bbox", "conf", "class_name", "point"}]` (chỉ trả các đối tượng **nằm trong vùng nguy hiểm**).
- Model chỉ load **1 lần** khi khởi động, không load lại mỗi frame.
- Trong `config/cameras.json` mỗi camera thêm trường chọn detector và loại vi phạm, ví dụ:

```json
"detector": "obstacle",
"violation_type": "EMERGENCY_EXIT_OBSTRUCTION",
"gap_seconds": 5,
"escalate_after_seconds": 30,
"source": null
```

- **Video mp4 không khai báo trong `cameras.json`** nữa: video nền / video sự cố lấy từ bảng `recordings` (Task 0).
- `source` chỉ dùng cho **nguồn trực tiếp**: `"rtsp://..."` hoặc `0` (webcam). Có `source` → camera đọc nguồn đó thay cho video nền, lịch phát video sự cố vẫn chen vào được.
- Giữ nguyên `video_path` cũ để không làm hỏng web hiện tại.

**Xong khi:** đưa 1 frame có vật cản của CAM-02 vào → trả về ít nhất 1 hộp; frame hành lang trống → trả về rỗng.

### Task 3 — Theo dõi phiên sự kiện realtime (`src/cv_engine/event_tracker.py`)

Máy trạng thái **cho từng camera**, nhận kết quả phát hiện của mỗi frame:

```
Không có sự kiện ──(phát hiện vi phạm)──► ONGOING (tạo event mới)
ONGOING ──(vẫn còn vi phạm)──► cập nhật end_second, duration, ảnh bằng chứng
ONGOING ──(kéo dài ≥ escalate_after_seconds, mặc định 30s)──► phát ESCALATED (chỉ 1 lần)
ONGOING ──(sạch vi phạm liên tục ≥ gap_seconds, mặc định 5s)──► ENDED
```

- `gap_seconds`, `escalate_after_seconds` đọc từ `cameras.json` (có giá trị mặc định). Lưu ý script cũ đang dùng gap = 7s, commit trước ghi 5s → thống nhất đưa vào config.
- Chống nhiễu: chỉ mở sự kiện khi thấy vi phạm ở **≥ 2 frame liên tiếp** (tránh báo động giả do YOLO nháy).
- **Mã sự kiện không được trùng**: dạng `EVT-YYYYMMDD-NNN`, số `NNN` lấy theo số lớn nhất **đang có trong DB của ngày đó** + 1 (không đếm lại từ 1 như `video_scanner.py` cũ — quét lại sẽ ghi đè sự kiện cũ). Nhiều camera có thể tạo sự kiện **cùng lúc** → bọc bước "lấy số + insert" trong **1 khóa dùng chung** (`threading.Lock`) để 2 camera không lấy trùng số.
- **Thời lượng & ngưỡng tính theo giây video**, không theo giây thật: `duration_seconds`, `gap_seconds`, `escalate_after_seconds` đếm bằng `video_second`. Nhờ vậy khi demo `speed=5` thì cảnh báo leo thang cũng tới nhanh gấp 5. (`start_timestamp`/`end_timestamp` vẫn là giờ thật.)
- Sự kiện kéo dài qua 2 video sự cố nối tiếp → **vẫn là 1 sự kiện**, `recording_id` = video lúc sự kiện **bắt đầu**.
- Camera bị `stop()` / server tắt khi đang có sự kiện ONGOING → **chốt ENDED ngay** (ghi chú "camera dừng"), không để treo ONGOING.
- `date`, `start_timestamp`, `end_timestamp` dùng **giờ thật** (`wall_time`), không dùng `virtual_start_time`.
- Ảnh bằng chứng: lưu `storage/evidence/<event_id>.jpg` có khoanh polygon + hộp đỏ (tái dùng `_draw_annotations` của `video_scanner.py`), cập nhật ảnh khi diện tích vật cản lớn nhất.
- Ghi DB qua `db_manager.insert_event(...)` (hàm này là `INSERT OR REPLACE`, gọi lại cùng `event_id` để cập nhật). Trường bắt buộc: xem `src/database/db_manager.py` dòng ~193. Sự kiện đang diễn ra: `lifecycle_status="ONGOING"`, kết thúc: `"ENDED"`. `status` luôn để `"UNRESOLVED"` (việc xử lý là của quản đốc).
- Không ghi DB **mỗi frame** — chỉ ghi khi: tạo mới, mỗi ~5s cập nhật, ESCALATED, ENDED.

**Xong khi:** có unit test trong `tests/test_event_tracker.py` đưa chuỗi kết quả giả (`[có, có, có, không ×6, có, có]`) và kiểm tra ra đúng 2 sự kiện, đúng thời điểm STARTED / ENDED / ESCALATED.

### Task 4 — Phát sự kiện cảnh báo (hợp đồng với hệ thống cảnh báo)

Mỗi lần đổi trạng thái, gọi **đúng một hàm**:

```python
from src.services.alert_bus import publish_alert

publish_alert({
    "type": "EVENT_STARTED",        # EVENT_STARTED | EVENT_UPDATED | EVENT_ESCALATED | EVENT_ENDED (+ SOURCE_CHANGED, DETECTIONS, CAMERA_OFFLINE, CAMERA_ONLINE)
    "event_id": "EVT-20261121-004",
    "camera_id": "CAM-02",
    "violation_type": "EMERGENCY_EXIT_OBSTRUCTION",
    "severity": "CRITICAL",
    "lifecycle_status": "ONGOING",  # ENDED khi type = EVENT_ENDED
    "duration_seconds": 12,
    "evidence_image": "storage/evidence/EVT-20261121-004.jpg",
    "timestamp": "2026-11-21T14:30:05"  # ISO, giờ thật
})
```

- Tự viết `src/services/alert_bus.py`:
  - `publish_alert(alert: dict)` — gọi được từ **thread camera** (không phải async): đẩy vào hàng đợi thread-safe, tự gắn `timestamp` nếu thiếu.
  - `subscribe()` / `unsubscribe()` — mỗi trình duyệt đang mở SSE là 1 subscriber (1 `asyncio.Queue`/`queue.Queue` riêng); 1 alert phát cho **tất cả** subscriber. Subscriber chậm/đầy hàng đợi → bỏ tin cũ, không làm chậm camera.
  - `add_listener(callback)` — cho code phía server (VD: Agent) đăng ký nhận alert. **Đây là chỗ phần Agent sẽ cắm vào**, không cần sửa module camera.
- Ngoài các loại `EVENT_*`, còn 2 loại tin:
  - `SOURCE_CHANGED`: `{camera_id, recording_id, url: "/data/videos/xxx.mp4", mode: "idle"|"incident", started_at, video_offset: 0}`
  - `DETECTIONS` (mỗi frame phân tích, chỉ khi có/vừa hết đối tượng): `{camera_id, video_second, frame_width, frame_height, boxes: [{bbox, class_name, conf, inside_zone}]}` — để web xem vẽ khung đỏ.
- `EVENT_UPDATED` chỉ gửi tối đa ~5s/lần.
- Hàm `publish_alert` **không được chặn** luồng camera (nếu lỗi thì log và bỏ qua).

**Xong khi:** chạy CAM-02 với 1 listener `print` thấy chuỗi `SOURCE_CHANGED → DETECTIONS… → EVENT_STARTED → UPDATED… → ESCALATED → ENDED → SOURCE_CHANGED` đúng thời điểm vật cản xuất hiện/biến mất trong video.

### Task 5 — Quản lý camera, video nền & lịch phát (`src/cv_engine/camera_manager.py`)

- `CameraManager` đọc `config/cameras.json`, mỗi camera chạy trong **1 thread riêng**: `FrameSource → Detector → EventTracker`.
- **Mặc định mỗi camera phát video nền** (`get_idle_recording`) với `loop=True`. Camera chưa có video nền → trạng thái `NO_SIGNAL`, không lỗi.
- **Chuyển nguồn** `play_incident(camera_id, recording_id, schedule_id=None)`: dừng video nền, phát video sự cố (`loop=False`); hết video → tự quay về nền. **Tracker giữ nguyên trạng thái** khi chuyển nguồn (xem mục Cơ chế vận hành).
- **Bộ hẹn giờ** (1 thread chung, kiểm tra mỗi 1 giây): lấy `get_due_schedules(now)` → gọi `play_incident` → `status = PLAYING` → phát xong `DONE`.
  - **Hàng chờ nằm ở phía camera ảo (bộ hẹn giờ này), không nằm ở web quản trị.** Web quản trị chỉ ghi lịch vào DB; đóng trình duyệt quản trị lịch vẫn chạy.
  - **Mỗi camera chỉ phát 1 video tại 1 thời điểm.** Lịch tới giờ mà camera đang phát video sự cố khác → **xếp hàng** (theo `start_at`, rồi `created_at`).
  - Video xếp hàng **phát nối tiếp ngay** khi video trước hết — **không** quay về nền ở giữa. Hết hàng chờ mới về nền.
  - Ví dụ: 10:00 upload A (3') → phát 10:00–10:03; 10:01 upload B (3', "phát ngay") → B chờ, **10:03** phát B (10:03–10:06); 10:06 về nền. Nếu A bị hủy/thay thế lúc 10:02 → B phát luôn lúc 10:02 (giờ dự kiến chỉ để hiển thị, giờ thật ghi vào `started_at`).
  - Các camera khác nhau chạy **song song, độc lập**.
  - Khởi động server mà có lịch `PENDING` đã quá giờ > 60s → `MISSED` (không tự phát). (Lịch đang **xếp hàng** trong lúc server chạy thì dù quá `start_at` cũng **không** bị MISSED.)
  - Khởi động server mà có lịch còn `PLAYING` (do lần trước tắt đột ngột) → chuyển `INTERRUPTED`, và đóng các dòng `playback_log` còn `ended_at = NULL`.
  - Lịch bị `mode="replace"` cắt ngang → `INTERRUPTED` (không phải `DONE`). Thêm `INTERRUPTED` vào danh sách status của bảng `schedules`.
  - Trang quản trị chèn lịch vào DB bất cứ lúc nào — bộ hẹn giờ phải nhận được **mà không cần khởi động lại server**.
- Mỗi lần đổi nguồn: ghi `playback_log` (`start_playback` / `end_playback`) và gọi `publish_alert({"type": "SOURCE_CHANGED", "camera_id", "recording_id", "file_path", "started_at"})` để trình phát LIVE trên web đổi video theo.
- Sự kiện tạo ra trong lúc phát video sự cố → lưu kèm `recording_id` (để xem lại đúng video, đúng giây).
- **Hàm điều khiển cho trang quản trị gọi** (bắt buộc đúng tên):

| Hàm | Tác dụng |
|---|---|
| `start(camera_id)`, `stop(camera_id)`, `restart(camera_id)` | Bật / tắt / khởi động lại 1 camera |
| `play_incident(camera_id, recording_id, schedule_id=None, mode="queue")` | `mode="queue"`: xếp sau video đang phát (mặc định). `mode="replace"`: dừng video đang phát (lịch đó → `INTERRUPTED`), phát video này ngay |
| `cancel_incident(camera_id)` | Dừng video sự cố đang phát → phát video kế tiếp trong hàng chờ, hết hàng thì về nền |
| `cancel_schedule(schedule_id)` | Hủy 1 lịch đang chờ (`CANCELLED`) |
| `get_queue(camera_id)` | Danh sách lịch chờ kèm **giờ dự kiến** phát / kết thúc (tính nối tiếp từ thời lượng video) — trang quản trị dùng để cảnh báo trùng lịch và vẽ dòng thời gian |
| `reload_camera(camera_id)` | Đọc lại cấu hình / video nền / polygon sau khi quản trị sửa |
| `set_speed(camera_id, x)` | Tốc độ phát (demo) |
| `status()` | Trả `[{camera_id, state: RUNNING/STOPPED/NO_SIGNAL/ERROR, mode: idle/incident, recording_id, file_path, video_second, ongoing_event_id, queue: [{schedule_id, recording_id, expected_start, expected_end}]}]` |

- Một camera lỗi (thiếu file, mất RTSP) **không làm dừng** camera khác.
- Biến môi trường `ENABLE_VIRTUAL_CAMERAS=true|false` (thêm vào `.env.example`) để bật/tắt.
- Khởi động cùng server: thêm **duy nhất** một đoạn `@app.on_event("startup")` / `shutdown` trong `src/api/main.py` gọi `start_all()` / `stop_all()`. Báo trước khi sửa file này để tránh xung đột.

**Xong khi:** `uvicorn src.api.main:app` bật lên là 3 camera chạy nền, log hiện sự kiện; tắt server thì thread dừng sạch (Ctrl+C không bị treo).

### Task 6 — Chế độ demo (nên có)

- "Phát ngay" trên trang quản trị = tạo lịch với `start_at = bây giờ` → ~1 giây sau `play_incident` chạy. Lúc thuyết trình bấm là ~10 giây sau cảnh báo xuất hiện.
- Script `scripts/play_incident.py CAM-02 REC-0002` để test không cần giao diện.
- Nếu máy yếu: chế độ **replay** — chạy YOLO một lần trước, lưu kết quả theo từng giây ra `storage/timelines/<camera_id>.json`, lúc demo đọc file này thay cho gọi YOLO (kết quả giống nhau mọi lần chạy). Bật bằng `"detector_mode": "live" | "replay"` trong config.

### Task 7 — API trạng thái & luồng SSE (`src/api/stream.py`)

Router mới, `main.py` chỉ thêm `app.include_router(...)`.

| Endpoint | Tác dụng |
|---|---|
| `GET /api/v1/cameras/status` | Trả `camera_manager.status()` + với mỗi camera: `url` video đang phát, `video_offset` = số giây đã phát **tính tới lúc gọi** (để web mở trang giữa chừng vẫn tua đúng chỗ), `server_time` |
| `GET /api/v1/alerts/stream` | **SSE** (`text/event-stream`): mỗi alert gửi `event: <type>\ndata: <json>\n\n`. Gửi `: ping` mỗi 15s để giữ kết nối. Có thể lọc `?camera_id=CAM-02` |
| `GET /api/v1/cameras/{id}/timeline?date=YYYY-MM-DD` | Từ `playback_log` + `events`: danh sách đoạn video đã phát và các sự kiện của ngày đó (cho dòng thời gian) |
| `GET /api/v1/events/{id}/playback` | Trả `{url, seek_second}` của video sự cố chứa sự kiện (theo `recording_id`) — **thay thế** đoạn gán cứng video preview trong `main.py` (`get_events`, dòng ~145) |

- Video phục vụ qua mount `/data` có sẵn — đảm bảo trình duyệt **tua được** (StaticFiles của Starlette hỗ trợ HTTP Range; kiểm tra tua video không bị tải lại từ đầu).
- **Không sao chép video**: SSE chỉ gửi đường dẫn, trình duyệt tự tải dần từ server.

**Xong khi:** mở `http://localhost:8000/api/v1/alerts/stream` trên trình duyệt thấy các tin nhảy ra liên tục khi CAM-02 phát video sự cố.

### Task 8 — Web quản trị (`web/admin.html` + `src/api/admin.py`)

**Đăng nhập:** mật khẩu `ADMIN_PASSWORD` trong `.env` (thêm vào `.env.example`). Mọi API `/api/v1/admin/*` yêu cầu token (cookie hoặc header), sai → 401.

**8.1 Upload & lên lịch** (1 form):
- Chọn file `.mp4`, camera, loại (**Video nền** / **Video sự cố**), ô **"Phát lúc"** mặc định = bây giờ (chỉ hiện với video sự cố), ô tích **"Chỉ lưu vào thư viện"**. **Không có ô chọn loại vi phạm** — loại vi phạm do vùng của camera quyết định (Task 11.1), AI tự phát hiện.
- Không cho chọn quá khứ. Nếu trùng giờ camera đang bận → hiện cảnh báo + chọn **Xếp sau** (mặc định, hiện giờ dự kiến từ `get_queue`) / **Thay thế ngay**.
- Server: lưu vào `data/videos/<camera_id>_<timestamp>.mp4` (đặt tên an toàn, không dùng tên file người dùng gửi), giới hạn dung lượng (VD 500MB), chỉ nhận mp4.
- Đọc thời lượng / độ phân giải / fps / codec (OpenCV hoặc `ffprobe`) → ghi `recordings` với `status='processing'`, rồi **xử lý nền**:
  - Codec không phải H.264 → chuyển mã bằng `ffmpeg -c:v libx264 -pix_fmt yuv420p -movflags +faststart` (trình duyệt mới phát được).
  - Video nền → quét YOLO nhanh (~1 frame/2s), có vi phạm → cảnh báo "video nền không sạch".
  - Độ phân giải khác polygon của camera → cảnh báo + nút "Vẽ lại vùng".
  - Xong → `status='ready'` (lịch chỉ được phát khi `ready`).
- Upload **trả kết quả ngay**, trạng thái xử lý cập nhật trên giao diện (`⏳ Đang xử lý` → `✅ Sẵn sàng` / `⚠ Lỗi`).

**8.2 Thư viện video:** danh sách theo camera, xem trước, đặt làm video nền, nút **Phát ngay** / **Hẹn giờ**, xóa (không cho xóa video đang phát hoặc đang có lịch chờ).

**8.3 Lịch phát:** bảng lịch (Chờ / Đang phát / Đã phát / Bị ngắt / Bỏ lỡ / Đã hủy), nút **Hủy**, **Phát lại**.

**8.4 Camera:** thêm / sửa (tên, vị trí, detector, loại vi phạm, mức độ, `gap_seconds`, `escalate_after_seconds`, `source` RTSP/webcam), nút **Bật / Tắt / Khởi động lại**, trạng thái realtime (dùng chung SSE). Lưu → ghi `cameras.json` + gọi `reload_camera`.

**8.5 Vẽ vùng nguy hiểm:** hiện 1 frame của video nền (API trả ảnh JPG), bấm chuột chấm điểm polygon, kéo sửa điểm, lưu. Tọa độ quy đổi về **độ phân giải gốc** của video (ảnh hiển thị thu nhỏ thì phải nhân lại tỉ lệ).

**8.6 Dòng thời gian:** mỗi camera 1 thanh ngang theo ngày: đoạn video nền (xám), video sự cố (xanh), lịch chờ (nét đứt), chấm đỏ = sự kiện. Bấm chấm đỏ → mở xem lại.

**Xong khi:** từ trình duyệt, đăng nhập → upload video 3' cho CAM-02 "phát ngay" → upload video thứ 2 → thấy xếp sau với giờ dự kiến đúng → web xem tự phát lần lượt 2 video rồi về nền.

### Task 9 — Web xem camera (`web/js/player.js`, `web/js/camera.js`, `web/index.html`)

- **Mở trang:** gọi `/api/v1/cameras/status` → `<video>` nạp `url`, tua tới `video_offset`, phát. Video nền bật `loop`.
- **Kết nối SSE** `/api/v1/alerts/stream` bằng `EventSource` (tự kết nối lại khi rớt; khi kết nối lại gọi lại `status` để đồng bộ).
- `SOURCE_CHANGED` → đổi `src` video, tua tới `video_offset`, nhãn `🔴 LIVE` + tên chế độ.
- **Đồng bộ:** mỗi ~10s so `currentTime` với giây của server, lệch > 2s thì tua lại.
- `DETECTIONS` → **canvas phủ lên video**: vẽ polygon vùng nguy hiểm + khung đỏ + nhãn. Tọa độ quy đổi theo tỉ lệ `frame_width/height` ↔ kích thước hiển thị (kể cả khi đổi cỡ cửa sổ). Không nhận `DETECTIONS` mới trong 2s → xóa khung.
- `EVENT_STARTED` / `EVENT_ESCALATED` → viền camera nhấp nháy đỏ, popup (ảnh bằng chứng, camera, giờ, loại vi phạm), âm báo (trình duyệt chặn âm thanh tới khi người dùng bấm vào trang 1 lần → có nút "Bật âm báo"). Danh sách camera hiện badge số sự kiện đang diễn ra. `EVENT_ENDED` → tắt cảnh báo.
- **Xem lại sự kiện:** bấm sự kiện (popup / thư viện / dòng thời gian) → gọi `/api/v1/events/{id}/playback` → chế độ `⏪ PLAYBACK`, tua tới `seek_second`; nút "Quay về LIVE" lấy lại `status`.
- Camera `NO_SIGNAL` / `STOPPED` → màn hình đen "MẤT TÍN HIỆU".
- **Không sửa** `chat.js` / `voice.js` (phần Agent).

**Xong khi:** mở 2 tab web xem cùng lúc, cả 2 thấy cùng video, cùng khung đỏ, cùng cảnh báo; mở tab thứ 3 giữa chừng vẫn vào đúng đoạn đang phát.

### Task 10 — Kiểm thử trọn luồng & bàn giao

- **Kịch bản kiểm thử** (ghi vào PR, kèm ảnh/GIF):
  1. Khởi động server → 3 camera phát video nền, web xem hiện LIVE, không có cảnh báo.
  2. Web quản trị: upload video sự cố CAM-02 "phát ngay" → web xem đổi video, khung đỏ hiện khi vật cản xuất hiện, `EVENT_STARTED` → popup.
  3. Đợi ≥ 30s → `EVENT_ESCALATED`; hết video → về nền → sau 5s `EVENT_ENDED`, sự kiện trong DB `ENDED`.
  4. Upload 2 video nối tiếp → phát đúng thứ tự, đúng giờ dự kiến.
  5. Hẹn giờ 2 phút sau → đúng giờ mới phát. Tắt server trước giờ hẹn rồi bật lại muộn → lịch `MISSED`.
  6. Bấm sự kiện vừa tạo → xem lại đúng video, đúng giây.
  7. Hỏi chatbot "cam 2 hôm nay thế nào" → Agent thấy sự kiện mới (Agent đọc chung DB).
- Cập nhật `SETUP.md`: cách bật camera ảo, đăng nhập quản trị, cách dùng webcam (`"source": 0`), RTSP giả lập (tùy chọn: MediaMTX + `ffmpeg -re -stream_loop -1 -i video.mp4 -f rtsp rtsp://localhost:8554/cam02`), cài `ffmpeg`.
- Thêm thư viện mới vào `requirements.txt`; biến mới (`ENABLE_VIRTUAL_CAMERAS`, `ADMIN_PASSWORD`) vào `.env.example`.
- Tạo Pull Request vào `main`.

### Task 11 — Loại vi phạm theo vùng & phân cấp cảnh báo

**Nguyên tắc:** loại vi phạm gắn với **vùng của camera**, KHÔNG gắn với video. Upload video không chọn loại vi phạm — AI tự phát hiện.

**11.1 Nhiều vùng, mỗi vùng 1 loại vi phạm** (`config/cameras.json`):

```json
"danger_zones": [
  { "zone_id": "ZONE_FORKLIFT_LANE", "name": "Làn xe nâng", "polygon": [[...]],
    "rules": [
      { "detector": "obstacle", "violation_type": "PATHWAY_OBSTRUCTION" },
      { "detector": "person",   "violation_type": "DANGER_ZONE_INTRUSION" }
    ] }
]
```

- 1 camera nhiều vùng, 1 vùng nhiều luật. Mỗi cặp (vùng, luật) có **tracker riêng** → cùng lúc có thể ra 2 sự kiện khác loại.
- `severity` lấy từ `violations.json` theo `violation_type` (vùng có thể ghi đè).
- Giữ tương thích cấu hình cũ (vùng chưa có `rules` → dùng `detector`/`violation_type` của camera như Task 2).
- Web quản trị (Task 8.4/8.5): khi vẽ vùng, chọn các luật cho vùng đó.
- Detector chạy **1 lần mỗi frame** cho cả camera, rồi chia kết quả theo vùng/luật (không chạy YOLO riêng cho từng vùng).

**11.2 Phân cấp cảnh báo theo mức độ** — thêm vào mỗi mục trong `config/violations.json` (có giá trị mặc định nếu thiếu):

| Mức | `escalate_after_seconds` | Popup | Âm báo |
|---|---|---|---|
| `CRITICAL` | 30 | Có | Lặp tới khi bấm "Đã biết" |
| `HIGH` | 120 | Có | 1 lần |
| `MEDIUM` | 300 | Không (chỉ badge) | Không |
| `LOW` | — (không leo thang) | Không | Không |

- Tracker lấy ngưỡng leo thang theo loại vi phạm (thay cho 1 ngưỡng chung của camera; camera vẫn ghi đè được).
- Alert gửi kèm `severity`, `color_code`, `popup`, `sound` để web xem không phải tự tra.
- Web quản trị: sửa được bảng này (lưu vào `violations.json` + `upsert_violation_type`).

**11.3 Cảnh báo hệ thống** (không phải vi phạm, không lưu bảng `events`):
- `CAMERA_OFFLINE` (mất RTSP/webcam, file video lỗi, thread chết), `CAMERA_ONLINE` (có lại tín hiệu). Web xem hiện "MẤT TÍN HIỆU" + thông báo nhỏ.

**11.4 Sửa danh sách vật cản:** `OBSTACLE_CLASSES` trong `scripts/scan_cam02_obstruction.py` có `"box"` nhưng YOLO COCO **không có lớp này** → thùng carton bị bỏ sót. `ObstacleDetector` dùng model tự train `weights/pallet_forklift_yolo.pt` làm chính; YOLO-World (`set_classes(["cardboard box", "pallet", ...])`) làm tùy chọn.

**11.5 (Tùy chọn, làm cuối) Detector đồ bảo hộ** `UNIFORM_PPE_VIOLATION`: với mỗi người trong vùng, kiểm tra áo phản quang / mũ bảo hộ (YOLO-World prompt "safety vest", "hard hat" trên vùng cắt người, hoặc model PPE có sẵn). Vi phạm = có người nhưng không thấy đồ bảo hộ ở ≥ 3 frame liên tiếp.

**11.6 (Tùy chọn) Ghi chú kịch bản khi upload:** ô `scenario_note` (VD "pallet chắn lối từ ~giây 20") + `expected_violation_types` — **chỉ để người quản trị đối chiếu, AI không đọc**. Trang thư viện hiện cột "Mong đợi" vs "AI phát hiện" (sự kiện thực tế theo `recording_id`) → dùng chứng minh độ chính xác khi bảo vệ. Thêm 2 cột vào `recordings`.

**Xong khi:** CAM-01 phát video có cả pallet và người đi vào làn → ra **2 sự kiện** khác loại; sự kiện HIGH leo thang sau 2 phút, CRITICAL sau 30s; rút file video nền đang phát → `CAMERA_OFFLINE`.

### Task 12 — Dọn code cũ & quản lý lưu trữ

- **Thay thế luồng quét cũ:** `src/cv_engine/video_scanner.py` và `scripts/scan_cam02_obstruction.py` (ngày giờ & mã sự kiện gán cứng) → chuyển thành script **nạp dữ liệu mẫu** dùng chung detector/tracker mới, hoặc đánh dấu `deprecated` ở đầu file. Không để 2 cách tạo sự kiện song song.
- **`events.json`:** `db_manager._sync_from_json_files` đang nạp `storage/events/events.json` khi bảng trống → giữ làm dữ liệu mẫu, nhưng sự kiện mới **chỉ ghi DB** (bỏ `_save_events_to_file` trong luồng mới).
- **Bỏ gán cứng video preview** trong `src/api/main.py` (`get_cameras` dòng ~100–117, `get_events` dòng ~145–152) → dùng `recordings` / `playback_log` (Task 7). Đây là sửa **đoạn cũ trong main.py** → báo trước khi sửa.
- **Giới hạn mount `/data`:** chỉ phục vụ `data/videos/*.mp4` (không lộ file khác trong `data/`).
- **Dọn dung lượng:** trang quản trị hiện tổng dung lượng `data/videos` + `storage/evidence`; nút xóa video không dùng; (tùy chọn) tự xóa ảnh bằng chứng cũ hơn N ngày của sự kiện đã `RESOLVED`.
- **Log:** dùng `logging` (không `print`) cho module camera, ghi ra `storage/logs/camera.log` (thêm `storage/logs/` vào `.gitignore`).

**Xong khi:** không còn chỗ nào gán cứng tên file video / ngày sự kiện trong `src/`; tìm `print(` trong `src/cv_engine/` không còn.

---

## Thứ tự làm đề xuất

| Giai đoạn | Task | Kết quả để kiểm tra |
|---|---|---|
| 1. Nền móng | 0 | Có bảng dữ liệu + video nền mẫu |
| 2. Lõi camera & AI | 1 → 2 → 3 → 4, kèm 11.1 – 11.4 | Chạy script: video phát theo giờ thật, in ra sự kiện đúng lúc, đúng loại theo vùng |
| 3. Gắn vào server | 5 → 7 | Mở `/api/v1/alerts/stream` thấy tin nhảy ra |
| 4. Web xem | 9 | Thấy video + khung đỏ + popup (theo mức độ) trên trang chính |
| 5. Web quản trị | 8 | Upload / hẹn giờ / vẽ vùng + chọn luật từ trình duyệt |
| 6. Dọn dẹp | 12 | Không còn gán cứng, luồng cũ đã thay thế |
| 7. Hoàn thiện | 6 → 10 | Chạy đủ kịch bản kiểm thử, tạo PR |
| 8. Tùy chọn | 11.5 (PPE), 11.6 (ghi chú kịch bản) | Nếu còn thời gian |

> **Nên làm 11.1 cùng lúc với Task 2–3** (thiết kế tracker theo vùng/luật ngay từ đầu), tránh viết xong rồi phải sửa lại.

Nên **push và báo** sau mỗi giai đoạn (không dồn tới cuối) để người làm phần Agent ghép sớm qua `alert_bus.add_listener`.

## Lưu ý quan trọng

- Polygon trong `cameras.json` vẽ theo **độ phân giải gốc của đúng các video trong gói zip**. Đổi video/webcam → vẽ lại bằng `python scripts/select_zone.py`, và frame phải **giữ nguyên độ phân giải** khi kiểm tra polygon (nếu resize để YOLO chạy nhanh thì phải quy đổi tọa độ).
- Không commit video, model, `.env`, `storage/cctv_warehouse.db` thay đổi do chạy thử.
- Chạy YOLO trên CPU khá chậm: dùng `yolov8n` / model tự train (nhẹ), 1 frame/giây là đủ. Nhiều camera dùng chung 1 model → gọi model trong **khóa** (`Lock`) hoặc mỗi camera 1 instance; nếu xử lý 1 frame lâu hơn 1 giây thì **bỏ frame**, không để camera chạy chậm dần so với giờ thật.
- **SQLite + nhiều thread**: mỗi lần ghi mở kết nối riêng (`get_connection()` đang làm vậy), bật `PRAGMA journal_mode=WAL` và `timeout=10` khi `sqlite3.connect` để tránh lỗi `database is locked` khi camera, bộ hẹn giờ và web cùng ghi.
