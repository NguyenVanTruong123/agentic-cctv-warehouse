# Báo cáo tiến độ: Module Camera ảo

> Theo dõi tiến độ thực hiện [`TASK_VIRTUAL_CAMERA.md`](TASK_VIRTUAL_CAMERA.md).
> Nhánh làm việc: `feature/virtual-camera` (tạo từ `main` @ `5e3f901`).
> Quy trình: làm từng phần nhỏ → test → ghi báo cáo vào file này → chờ xác nhận rồi mới làm phần tiếp theo.

## Tổng hợp trạng thái

| Task | Nội dung | Trạng thái |
|---|---|---|
| 0 | Bảng dữ liệu mới + video nền mẫu | ✅ Xong, đã xác nhận (21/11/2026) |
| 1 | `FrameSource` – đọc video theo thời gian thực | ✅ Xong, đã xác nhận (21/11/2026) |
| 2 | Detectors theo camera (người / vật cản) | ✅ Xong, đã xác nhận (21/11/2026) |
| 3 | `EventTracker` – máy trạng thái sự kiện realtime | ✅ Xong, đã xác nhận (21/11/2026) |
| 4 | `alert_bus` – phát cảnh báo | ✅ Xong, đã xác nhận (21/11/2026) |
| 5 | `CameraManager` – thread camera, video nền, lịch phát | ✅ Xong, đã xác nhận (21/11/2026) |
| 6 | Chế độ demo (phát ngay, script, replay) | ✅ Xong (21/11/2026), chờ xác nhận |
| 7 | API trạng thái + SSE (`stream.py`) | ✅ Xong, đã xác nhận (21/11/2026) |
| 8 | Web quản trị (`admin.html` + `admin.py`) | ✅ Xong, đã xác nhận (8a, 8b, 8c – 21/11/2026) |
| 9 | Web xem camera (LIVE, khung đỏ, popup) | ✅ Xong, đã xác nhận (21/11/2026) |
| 10 | Kiểm thử trọn luồng + bàn giao + PR | ✅ Kiểm thử 7/7 đạt, SETUP.md xong (21/11/2026). **Còn: commit + tạo PR (chờ bạn đồng ý)** |
| 11.1 | Nhiều vùng, mỗi vùng nhiều luật | ✅ Xong: detector (Task 2), tracker cho từng (vùng, luật) (Task 3), vẽ vùng và chọn luật trên web (8c) |
| 11.2 | Phân cấp cảnh báo theo mức độ | ✅ Xong: ngưỡng, popup, âm báo (Task 3), hiển thị trên web (Task 9), sửa bảng mức độ trên web (8c) |
| 11.3 | Cảnh báo hệ thống `CAMERA_OFFLINE`/`ONLINE` | ✅ Phần backend xong (Task 5): chưa có video nền, file lỗi, mất RTSP/webcam, luồng lỗi → OFFLINE; có lại tín hiệu → ONLINE. Phần hiển thị trên web làm ở Task 9 |
| 11.4 | Sửa danh sách vật cản | ✅ Bỏ `box`, model pallet làm chính. YOLO-World chưa làm (tùy chọn, xem Phần 3) |
| 11.5–11.6 | (Tùy chọn) Đồ bảo hộ PPE, ghi chú kịch bản | ⬜ Chưa làm |
| 12 | Dọn code cũ, quản lý lưu trữ | ✅ Xong (21/11/2026), chờ xác nhận |

---

## Phần 1 – Task 0: Bảng dữ liệu mới + video nền (21/11/2026)

### Đã làm

**1. `src/database/db_manager.py`** (chỉ thêm, không đổi hành vi cũ)
- Thêm 3 bảng trong `init_db()` bằng `CREATE TABLE IF NOT EXISTS`, kèm index:
  - `recordings`: thư viện video (`kind` = `idle` / `incident`, `status` = `processing` / `ready` / `error`).
  - `schedules`: lịch phát video sự cố (`PENDING | PLAYING | DONE | INTERRUPTED | MISSED | CANCELLED`).
  - `playback_log`: lịch sử phát thực tế.
- Bảng `events` thêm cột `recording_id` bằng `ALTER TABLE`, giống cách đã làm với `lifecycle_status`. `insert_event()` nhận thêm `recording_id`; code cũ không truyền thì cột này để `NULL`.
- Chống lỗi `database is locked`: `sqlite3.connect(timeout=10)` và `PRAGMA journal_mode=WAL`.
- Các hàm mới:
  - Theo yêu cầu: `insert_recording`, `get_recordings(camera_id, kind)`, `get_idle_recording(camera_id)`, `insert_schedule`, `get_due_schedules(now)`, `update_schedule_status`, `start_playback`, `end_playback`, `find_playback_at(camera_id, datetime)`.
  - Thêm để dùng cho các task sau: `get_recording`, `update_recording`, `get_schedule`, `get_schedules`, `close_open_playbacks` (Task 5: dọn sau khi tắt đột ngột), `get_playbacks` (Task 7: dòng thời gian).
- Mã tự sinh dạng `REC-0001` / `SCH-0001`, lấy theo số lớn nhất đang có cộng 1. Bước lấy số và insert được bọc trong một khóa `threading.Lock`, nên nhiều thread cùng ghi cũng không bị trùng mã.
- `get_due_schedules` chỉ trả lịch có video đã `ready`, sắp theo `start_at` rồi đến thứ tự tạo, đúng thứ tự xếp hàng ở Task 5.

**2. `scripts/seed_recordings.py`** (mới)
- Cắt video nền cho từng camera bằng ffmpeg, mã hóa lại H.264 + `yuv420p` + `faststart` để trình duyệt phát và tua được.
- Đăng ký 3 video nền và 4 video sự cố vào `recordings`. Chạy lại nhiều lần vẫn an toàn: không cắt lại, không đăng ký trùng. Có tùy chọn `--force-cut` để cắt lại.

| Mã | Camera | Loại | File | Thời lượng |
|---|---|---|---|---|
| REC-0001 | CAM-01 | idle | `data/videos/cam01_idle.mp4` (cắt giây 15–52) | 37s |
| REC-0002 | CAM-02 | idle | `data/videos/cam02_idle.mp4` (cắt giây 0–20) | 20s |
| REC-0003 | CAM-03 | idle | `data/videos/cam03_idle.mp4` (cắt giây 9–27) | 18s |
| REC-0004 | CAM-01 | incident | `vatcanchanduongxenang.mp4` | 52s |
| REC-0005 | CAM-02 | incident | `vat_can_chan_duong_di_thoat_hiem_1.mp4` | 62s |
| REC-0006 | CAM-02 | incident | `vat_can_chan_duong_di_thoat_hiem_2.mp4` | 111s |
| REC-0007 | CAM-03 | incident | `YTSave...1080p.mp4` | 27s |

**3. File khác**
- `tests/test_db_virtual_camera.py` (mới): 12 unit test, mỗi test dùng một DB tạm riêng.
- `requirements.txt`: thêm `imageio-ffmpeg` (có sẵn ffmpeg, không cần cài vào hệ thống) và `pytest`.
- `.gitignore`: thêm `storage/*.db-wal`, `storage/*.db-shm` (file phụ của chế độ WAL).

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/test_db_virtual_camera.py` (12 test: tạo bảng, WAL, migrate cột, sinh mã, lọc video nền, thứ tự lịch tới giờ, đổi trạng thái lịch, playback log, `recording_id` trong events, 20 thread ghi cùng lúc không trùng mã) | ✅ 12/12 passed |
| DB thật sau khi chạy: có đủ 6 bảng, chế độ `wal`, 5 sự kiện cũ còn nguyên | ✅ |
| `seed_recordings.py` chạy 2 lần: lần 2 không tạo trùng | ✅ |
| `get_idle_recording("CAM-02")` trả về video nền | ✅ `REC-0002 data/videos/cam02_idle.mp4` |
| Chạy YOLO trên từng giây của 3 video nền: không có vi phạm trong vùng nguy hiểm | ✅ CAM-01: 37/37 giây sạch, CAM-02: 20/20, CAM-03: 18/18. Cả 3 đều codec h264 |
| Server: `/api/v1/health`, `/api/v1/cameras`, `/api/v1/events` vẫn chạy | ✅ |
| Tua video: `GET /data/videos/cam02_idle.mp4` với header `Range` | ✅ trả `206 Partial Content` (tua được, không tải lại từ đầu) |

**Cách tự kiểm tra lại:**
```powershell
.venv\Scripts\python.exe -m pytest tests/test_db_virtual_camera.py -v
.venv\Scripts\python.exe scripts\seed_recordings.py
```

### Phát hiện quan trọng (ảnh hưởng các task sau)

1. **Model tự train `weights/pallet_forklift_yolo.pt` bị học thuộc (overfit).** Model chỉ có 2 lớp `pallet` và `forklift`, train từ khoảng 19 ảnh. Nó thường khoanh các hộp khổng lồ gần bằng cả khung hình, khiến **giây nào cũng báo có pallet**. Sau khi bỏ các hộp lớn hơn 5% khung hình thì kết quả mới đúng. Ở Task 2, `ObstacleDetector` phải có bộ lọc kích thước hộp này.
2. **CAM-02 không nên dùng model pallet:** ở hành lang này nó báo nhầm lác đác (giây 1, 7, 10–15…). Các lớp COCO (`chair`, `suitcase`…) thì bắt vật cản chính xác: video 1 có vật cản từ giây 25 đến hết; video 2 có 2 đợt, giây 15–33 và 61–89. Vì vậy detector phải chọn model theo từng camera.
3. **Video sự cố CAM-01 chỉ có pallet chắn làn ở giây 0–2**, sau đó xe nâng dọn đi. Sự kiện sẽ rất ngắn, và không bao giờ đạt ngưỡng leo thang HIGH (120 giây).
4. **Video sự cố CAM-03 chỉ có người trong làn ở giây 6–7.** Sự kiện cũng ngắn, không leo thang được.
   → Để demo ESCALATED, nên dùng CAM-02 (vật cản kéo dài khoảng 37 giây, đủ ngưỡng CRITICAL 30 giây), hoặc xếp nhiều video liên tiếp hay tăng `speed`.

### Khác với tài liệu giao việc

- Cắt video nền bằng cách **mã hóa lại** (`libx264`) thay cho `-c copy`. Lý do: `-c copy` chỉ cắt được ở keyframe nên điểm cắt bị lệch, dễ dính vật cản vào đầu hoặc cuối đoạn.
- Dùng ffmpeg đi kèm gói `imageio-ffmpeg`, vì máy chưa cài ffmpeg. Nếu sau này cài ffmpeg vào hệ thống thì script sẽ tự ưu tiên dùng bản đó.

### Lưu ý

- `storage/cctv_warehouse.db` đã có thêm bảng mới và 7 video. **Không commit** file này, theo lưu ý trong tài liệu giao việc. Bản sao lưu DB trước khi sửa nằm ở scratchpad của phiên làm việc.
- 3 file `data/videos/cam0*_idle.mp4` không lên git (đã nằm trong `.gitignore`). Máy khác cần chạy `seed_recordings.py` để tự tạo.
- Chưa commit gì. Chờ xác nhận.

---

## Phần 2 – Task 1: `FrameSource` – nguồn video theo thời gian thực (21/11/2026)

### Đã làm

**1. `src/cv_engine/frame_source.py`** (mới)
- Lớp `FrameSource(source, fps_sample_rate=1, loop=True, speed=1.0, name, reconnect_delay=3, on_status, network_timeout=5)`. Dùng bằng `for fd in source:`, mỗi lần nhận về `FrameData(frame, video_second, wall_time, loop_index, frame_index)`.
- **Nguồn file mp4:**
  - Tính "frame nào đến lượt" dựa theo đồng hồ (`time.monotonic`), không cộng dồn `sleep`, nên chạy lâu cũng không bị lệch giờ.
  - Lấy frame nhanh: nếu frame cần lấy ở gần thì dùng `grab()` (bỏ qua mà không giải mã ra ảnh), nếu ở xa hoặc phải lùi lại thì nhảy thẳng bằng `CAP_PROP_POS_FRAMES`.
  - `loop=True`: hết video thì phát lại từ đầu, `loop_index` tăng 1. `loop=False`: phát hết giây cuối thì dừng và đặt `finished=True`.
  - **Xử lý chậm thì bỏ frame:** nếu xử lý một frame (ví dụ chạy YOLO) lâu hơn nhịp, các frame đã trễ bị bỏ qua, camera luôn bám giờ thật. Số frame bị bỏ được đếm trong `skipped_frames` và ghi log cảnh báo.
  - `speed` để tua nhanh khi demo. `set_speed(x)` đổi tốc độ ngay khi đang phát mà giữ nguyên vị trí (sẽ dùng cho `set_speed` của Task 5).
  - Thuộc tính `position` cho biết đang ở giây thứ mấy của video, dùng cho `video_offset` của web ở Task 7.
  - Thiếu file hoặc file hỏng thì báo `FrameSourceError` ngay khi tạo nguồn, để CameraManager chuyển sang trạng thái `NO_SIGNAL`/`ERROR`.
- **Nguồn trực tiếp (`rtsp://`, `http://`, webcam `0`):**
  - Một luồng nền đọc liên tục và chỉ giữ frame **mới nhất**, nên không bị trễ do bộ đệm của OpenCV. Vẫn trả ra theo nhịp `fps_sample_rate`.
  - Mất kết nối thì chuyển sang `OFFLINE` và tự thử kết nối lại sau `reconnect_delay` giây, không làm sập chương trình. Callback `on_status(ONLINE|OFFLINE)` sẽ được dùng cho `CAMERA_OFFLINE`/`CAMERA_ONLINE` ở Task 11.3.
  - **Có giới hạn thời gian kết nối mạng** (`network_timeout`, mặc định 5 giây). Lý do xem mục *Phát hiện* bên dưới.
- `stop()` dừng ngay cả khi đang chờ giữa hai nhịp (dùng `threading.Event`), nên Ctrl+C hay tắt server không bị treo. `close()` giải phóng tài nguyên.
- Ghi log bằng `logging`, không dùng `print` (theo yêu cầu Task 12).

**2. `scripts/demo_frame_source.py`** (mới): chạy thử và in mỗi frame một dòng `CAM-02 | giây 12 | 14:30:05`.
```powershell
.venv\Scripts\python.exe scripts\demo_frame_source.py CAM-02                         # video nền, lặp, Ctrl+C để dừng
.venv\Scripts\python.exe scripts\demo_frame_source.py CAM-02 --recording REC-0005 --speed 5
.venv\Scripts\python.exe scripts\demo_frame_source.py CAM-02 --work 1.5 --max-seconds 7   # giả lập xử lý chậm
.venv\Scripts\python.exe scripts\demo_frame_source.py WEBCAM --source 0 --max-seconds 10  # webcam
```

**3. `tests/test_frame_source.py`** (mới): 13 test. Test dùng một video giả 6 giây, trong đó frame thứ *i* có độ sáng = *i*×4, nên kiểm tra được frame lấy ra có **đúng là frame cần lấy** hay không.

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/` (12 test DB + 13 test FrameSource: lấy đúng frame mỗi giây, tốc độ, lấy 2 frame/giây, lặp video, bỏ frame khi chậm, `stop()` khi đang chờ, `set_speed` khi đang phát, `position`, thiếu file, nhận diện nguồn, RTSP không kết nối được, nguồn trực tiếp tự kết nối lại, video thật h264) | ✅ 25/25 passed. Chạy lặp 3 lần đều qua, không lúc qua lúc hỏng |
| **Tiêu chí "Xong khi":** video nền CAM-02 dài 20s, `speed=1` | ✅ 20 frame trong **20,03s** thực, mỗi giây 1 dòng |
| **Tiêu chí "Xong khi":** video sự cố CAM-02 (REC-0005) dài 62,4s, `speed=5` | ✅ 63 frame trong **12,64s** thực (dự kiến 12,5s) |
| Lặp video nền CAM-03 (18s) ở x5 | ✅ giây 0→17 rồi quay về 0, `lần 0 → 1 → 2`, mỗi vòng khoảng 3,6s |
| Giả lập YOLO chậm 1,5s/frame ở x1 | ✅ bỏ frame giây 2 và 5. Ở +6,14s thực đang đúng giây 6, **không bị trễ dần** |

### Phát hiện

- **OpenCV treo khoảng 36 giây khi mở một địa chỉ RTSP không kết nối được**, và trong lúc đó **chặn luôn các luồng khác** mở video, vì OpenCV dùng chung một khóa FFmpeg cho mọi luồng. Nếu để nguyên, chỉ một camera RTSP mất mạng cũng làm cả 3 camera đứng hình. Mình đã sửa bằng cách đặt `CAP_PROP_OPEN_TIMEOUT_MSEC` / `CAP_PROP_READ_TIMEOUT_MSEC` cho nguồn mạng: thời gian chờ giảm từ 36 giây xuống còn 2 giây (đã đo).
- Nếu tốc độ quá cao, ví dụ x50 khi lấy 2 frame/giây, thì nhịp ngắn hơn thời gian giải mã một frame và bộ đọc sẽ bỏ frame. Đây là hành vi đúng (luôn bám giờ thật), nhưng khi demo nên dùng `speed` không quá 10.

### Chưa làm trong phần này (thuộc task sau)

- Chưa nối vào YOLO, EventTracker hay CameraManager (Task 2–5).
- Chưa thử với webcam thật hoặc RTSP thật. Mới test bằng địa chỉ RTSP không tồn tại, và bằng cách đọc file như một nguồn trực tiếp. Phần này sẽ thử ở Task 10 với MediaMTX.

### Lưu ý

- Chưa commit gì. Chờ xác nhận.

---

## Phần 3 – Task 2 + 11.1 + 11.4: Detectors theo vùng/luật (21/11/2026)

### Đã làm

**1. `src/cv_engine/detectors.py`** (mới)
- `PersonIntrusionDetector`: lấy logic từ `video_scanner.py`. YOLO lớp `person`, điểm xét là **bàn chân** (giữa cạnh đáy hộp).
- `ObstacleDetector(model_name)`: lấy logic từ `scan_cam02_obstruction.py`. Điểm xét `cy = y1 + 0.65*h`, bỏ hộp nhỏ hơn 40px. Có 2 cấu hình model:
  - `"pallet"` (mặc định, theo 11.4): dùng `weights/pallet_forklift_yolo.pt`, chỉ lấy lớp `pallet` (xe nâng chạy trong làn là bình thường). **Bỏ các hộp lớn hơn 5% khung hình**, vì model hay khoanh nhầm cả khung (phát hiện ở Phần 1).
  - `"coco"`: dùng `yolov8n.pt` với các lớp `chair, couch, suitcase, backpack, bench, bed`. **Đã bỏ `box`**, vì COCO không có lớp này (11.4).
- Cả hai có chung hàm `detect(frame, polygon=None) -> list[Detection{bbox, conf, class_name, point}]`. Nếu truyền polygon thì chỉ trả đối tượng **nằm trong vùng**.
- **Mỗi model chỉ load một lần cho cả chương trình** (cache theo đường dẫn), và mọi lần gọi model đều nằm trong `Lock`, vì nhiều camera chạy song song dùng chung model. Ví dụ CAM-01 (người), CAM-02 (vật cản COCO) và CAM-03 (người) dùng chung một model `yolov8n` (đã test).
- **`CameraAnalyzer` (11.1):** một camera có nhiều vùng, mỗi vùng có nhiều luật `{detector, violation_type, model?, severity?}`.
  - Mỗi loại detector **chỉ chạy một lần mỗi frame** cho cả camera, sau đó kết quả được chia theo khóa `vùng:loại_vi_phạm`. Mỗi khóa này sẽ có một tracker riêng ở Task 3.
  - Kết quả trả về `FrameAnalysis` gồm `violations` (theo từng luật) và `boxes` (mọi đối tượng, có cờ `inside_zone`, chuẩn bị cho tin `DETECTIONS` ở Task 4).
  - Vùng chưa có `rules` thì dùng `detector`/`violation_type` khai báo ở cấp camera, nên cấu hình cũ vẫn chạy được.
  - Nếu frame có độ phân giải khác `frame_size` của camera (ví dụ webcam), polygon **tự quy đổi tọa độ**.
  - Cấu hình sai, ví dụ tên detector không tồn tại, sẽ báo lỗi ngay khi đọc config.

**2. `config/cameras.json`**: thêm `detector`, `obstacle_model`, `violation_type`, `gap_seconds: 5`, `escalate_after_seconds: null` (lấy theo mức độ vi phạm ở 11.2), `source: null`, `frame_size`, và `rules` cho từng vùng. Giữ nguyên `video_path`, `virtual_start_time` để web cũ không hỏng.

| Camera | Vùng | Luật |
|---|---|---|
| CAM-01 | Làn xe nâng | vật cản (model pallet) → `PATHWAY_OBSTRUCTION`, người → `DANGER_ZONE_INTRUSION` |
| CAM-02 | Lối thoát hiểm | vật cản (model COCO, vì vật cản là **ghế văn phòng**) → `EMERGENCY_EXIT_OBSTRUCTION` |
| CAM-03 | Làn xe nâng | người → `DANGER_ZONE_INTRUSION` |

> CAM-02 không có luật "người", vì người đi qua lối thoát hiểm là bình thường. Trong video 2 có người đi vào để đẩy ghế.

**3. `tests/test_detectors.py`** (mới): 21 test.
- 11 test dùng **model giả**, không cần YOLO: điểm bàn chân, điểm 0,65h, lọc kích thước, lọc lớp, bỏ hộp pallet khổng lồ, bỏ xe nâng, cấu hình cũ, cấu hình sai, một vùng hai luật (detector chạy một lần), hai vùng, quy đổi polygon, đọc config thật.
- 10 test dùng **YOLO thật** trên frame video của cả 3 camera, kiểm tra model dùng chung, và kiểm tra tốc độ dưới 1 giây/frame.

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/` (12 DB + 13 FrameSource + 21 detectors) | ✅ 47/47 passed (25,9s) |
| **Tiêu chí "Xong khi":** frame có vật cản CAM-02 (video 1 giây 40, video 2 giây 75) | ✅ có hộp `chair` trong vùng |
| **Tiêu chí "Xong khi":** frame hành lang trống CAM-02 (video nền giây 5, video 2 giây 50) | ✅ rỗng |
| CAM-01: pallet ở giây 0 → có; video nền → không có vật cản, không có người | ✅ |
| CAM-03: người trong làn ở giây 6 → có; video nền → không | ✅ |

**Chạy hết từng giây của cả 7 video (329 frame):**

| Video | Luật | Giây vi phạm |
|---|---|---|
| REC-0001 nền CAM-01 | vật cản / người | sạch / sạch |
| REC-0004 sự cố CAM-01 | vật cản / người | **0–2s** / sạch |
| REC-0002 nền CAM-02 | vật cản | **1 giây lẻ (giây 11)** – xem *Phát hiện* |
| REC-0005 sự cố CAM-02 | vật cản | **25–62s** (38 giây) |
| REC-0006 sự cố CAM-02 | vật cản | **15–33s và 61–88s** (2 đợt) |
| REC-0003 nền CAM-03 | người | sạch |
| REC-0007 sự cố CAM-03 | người | **6–7s** |

**Tốc độ trên CPU:** trung bình **0,13 giây/frame**, p95 là 0,19 giây. Lần chạy đầu mất 3,2 giây do khởi động model. Cả 3 camera ở 1 frame/giây chỉ tốn khoảng 0,4 giây CPU mỗi giây, nên đủ nhanh.

### Phát hiện

1. **Video nền CAM-02 báo vật cản 1 giây lẻ ở giây 11.** Đó là ghế đặt ở bàn làm việc, nằm **sát mép phải của vùng**: điểm xét x=807, mép vùng x≈808. Vì quá sát mép nên nó lúc lọt vào lúc không. Có 3 cách xử lý:
   - (a) Để quy tắc chống nhiễu "≥ 2 frame liên tiếp" ở Task 3 tự lọc. Vì giây 10 và 12 đều sạch nên lọc được, và video nền lặp lại luôn lấy đúng các frame đó nên kết quả mỗi vòng giống hệt nhau.
   - (b) Thu mép phải polygon CAM-02 vào khoảng 15px.
   - (c) Thêm tùy chọn "điểm phải nằm sâu trong vùng ít nhất N px".

   → **Mình chọn (a)** và chưa sửa gì. Nếu bạn muốn chắc chắn hơn thì chọn (b).
2. **Hiện không có video nào có cả pallet và người trong làn CAM-01.** Vì vậy chưa chạy được tiêu chí "CAM-01 ra 2 sự kiện khác loại" của Task 11 bằng video thật. Logic 1 vùng 2 luật đã được test bằng model giả. Nếu cần demo thật thì phải có thêm video, ví dụ dựng bằng Blender (thư mục `simulation/`).
3. **YOLO-World (tùy chọn trong 11.4) chưa làm.** Lý do: `set_classes()` phải tải model CLIP từ Internet ở lần chạy đầu, và hiện chưa có video thùng carton nào để kiểm chứng. Sẽ làm sau nếu bạn cần.

### Lưu ý

- `video_scanner.py` và `scan_cam02_obstruction.py` chưa bị sửa. Hai file này sẽ được chuyển sang dùng detector mới ở Task 12.
- Chưa commit gì. Chờ xác nhận.

---

## Phần 4 – Task 3 + 11.2: `EventTracker` và phân cấp cảnh báo (21/11/2026)

### Đã làm

**1. `src/cv_engine/event_tracker.py`** (mới)
- **`RuleTracker`**: máy trạng thái cho **một cặp (vùng, luật)**. Một camera có 2 luật thì có 2 tracker, nên có thể ra 2 sự kiện khác loại cùng lúc (11.1).
  - Chống nhiễu: chỉ mở sự kiện khi thấy vi phạm **≥ 2 frame liên tiếp**. Sự kiện tính thời gian bắt đầu từ frame đầu tiên của chuỗi.
  - `ONGOING` → cập nhật `end_second`, `duration` và ảnh bằng chứng → `EVENT_UPDATED` tối đa 5 giây video một lần.
  - Kéo dài ≥ ngưỡng → `EVENT_ESCALATED` (**chỉ một lần**).
  - Sạch liên tục ≥ `gap_seconds` (mặc định 5) → `ENDED`.
- **`CameraEventTracker`**: gom các tracker của một camera.
  - Có **đồng hồ giây video cộng dồn**: khi video nền lặp lại hoặc khi đổi nguồn, giây video quay về 0 nhưng đồng hồ không lùi. Vì vậy một sự kiện kéo dài qua 2 video vẫn là **một sự kiện**, với `recording_id` và `start_second` của video lúc sự kiện bắt đầu.
  - `close()` (khi camera dừng hoặc tắt server) chốt mọi sự kiện `ONGOING` thành `ENDED`, ghi chú *"camera dừng"*.
- **Mọi thời lượng và ngưỡng đếm theo giây video.** Vì vậy demo `speed=4` thì cảnh báo leo thang cũng đến nhanh gấp 4. Còn `date`, `start_timestamp`, `end_timestamp` dùng **giờ thật**.
- **Mã sự kiện `EVT-YYYYMMDD-NNN` không trùng:** NNN bằng số lớn nhất đang có trong DB của ngày đó cộng 1 (hàm mới `db_manager.get_max_event_seq`). Việc lấy số và insert nằm **trong cùng một khóa dùng chung**, nên nhiều camera tạo sự kiện cùng lúc không bị trùng (đã test với 8 luồng).
- **Ghi DB không theo từng frame:** chỉ ghi khi tạo mới, khoảng mỗi 5 giây, khi leo thang và khi kết thúc (dùng `insert_event`, kiểu `INSERT OR REPLACE`). `status` luôn là `UNRESOLVED`.
- **Ảnh bằng chứng** `storage/evidence/<event_id>.jpg`: tô đỏ vùng nguy hiểm, vẽ hộp đỏ, nhãn và dải thông tin. Ảnh chọn **frame có đối tượng lớn nhất** (rõ nhất) và chỉ ghi file khi DB được cập nhật.
- Mỗi lần đổi trạng thái trả về một **alert đúng hợp đồng Task 4**: `type, event_id, camera_id, violation_type, severity, lifecycle_status, duration_seconds, evidence_image, timestamp`, cộng thêm `color_code, popup, sound, zone_id, violation_name, recording_id, start_second`. Alert được gọi qua `publisher(alert)`; nếu `publisher` lỗi thì camera vẫn chạy tiếp.
- **11.2 – `ViolationPolicy`**: tra mức độ, màu, ngưỡng leo thang, popup và âm báo theo loại vi phạm. Thứ tự ưu tiên của ngưỡng: luật → camera (`escalate_after_seconds` khác null) → `violations.json` → mặc định theo mức độ.

**2. `config/violations.json`**: mỗi loại vi phạm thêm `escalate_after_seconds`, `popup`, `sound` theo bảng 11.2:

| Mức | Leo thang | Popup | Âm báo | Loại vi phạm |
|---|---|---|---|---|
| CRITICAL | 30s | có | `repeat` (lặp tới khi bấm "Đã biết") | `DANGER_ZONE_INTRUSION`, `EMERGENCY_EXIT_OBSTRUCTION` |
| HIGH | 120s | có | `once` | `UNIFORM_PPE_VIOLATION`, `PATHWAY_OBSTRUCTION` |
| MEDIUM / LOW | 300s / không | không | `none` | (chưa có loại nào) |

**3. `src/database/db_manager.py`**: thêm hàm `get_max_event_seq(YYYYMMDD)`.

**4. `scripts/demo_event_tracker.py`** (mới): chạy trọn chuỗi `FrameSource → CameraAnalyzer → CameraEventTracker`, phát lần lượt nhiều video giống camera thật, và in từng alert ra.
```powershell
.venv\Scripts\python.exe scripts\demo_event_tracker.py CAM-02 REC-0002 REC-0005 REC-0002:10 --speed 4 --db storage/temp/demo.db
```

**5. `tests/test_event_tracker.py`** (mới): 17 test.

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/` (12 DB + 13 FrameSource + 21 detectors + 17 tracker) | ✅ **64/64 passed** |
| **Tiêu chí "Xong khi":** chuỗi `[có, có, có, không ×6, có, có]`, ngưỡng 3s | ✅ Đúng **2 sự kiện**: STARTED ở giây 1, ESCALATED ở giây 2, ENDED ở giây 7, sự kiện 2 STARTED ở giây 10 |
| Nhiễu 1 frame bị bỏ qua; ngắt quãng < 5 giây vẫn là 1 sự kiện; leo thang chỉ 1 lần; UPDATED cách nhau 5 giây; số lần ghi DB = tạo + cập nhật + kết thúc | ✅ |
| Ngưỡng theo mức độ: CRITICAL leo thang đúng ở giây thứ 30; HIGH 120s; LOW không leo thang; camera ghi đè được ngưỡng | ✅ |
| Mã nối tiếp số lớn nhất trong DB (đã có 007 → ra 008); 8 camera tạo sự kiện cùng lúc không trùng mã | ✅ |
| Đổi video giữa sự kiện vẫn là 1 sự kiện; video nền lặp lại không làm lùi đồng hồ; `close()` chốt ENDED; publisher lỗi không làm dừng tracker | ✅ |

**Chạy thật CAM-02** (video nền → sự cố REC-0005 → nền, x4, DB tạm):
```
[+ 5.2s] Phát REC-0005 (incident)
  + 11.9s  EVENT_STARTED    EVT-20261121-001  CRITICAL  2s
  + 13.1s … 18.2s  EVENT_UPDATED (7s, 12s, 17s, 22s, 27s)
  + 18.9s  EVENT_ESCALATED  30s        ← đủ 30 giây video
  + 20.1s  EVENT_UPDATED    35s
[+21.0s] Phát REC-0002 (idle)          ← ghế không còn
  + 22.2s  EVENT_ENDED      38s        ← sạch 5 giây video
DB: EVT-20261121-001 ENDED REC-0005 giây 25-62 (38s)
```
- Đúng mốc giây 25–62 đã dò ở Phần 3. Ảnh bằng chứng có vùng tô đỏ, hộp `CHAIR 79%` và dải thông tin tiếng Việt có dấu.
- Video nền CAM-02 chạy **3 vòng → 0 sự kiện**: nhiễu 1 frame ở giây 11 (phát hiện ở Phần 3) đã được quy tắc ≥ 2 frame liên tiếp lọc.

### Phát hiện

- **Lần gọi YOLO đầu tiên mất khoảng 3–4 giây** để khởi động model, nên vòng đầu bị bỏ 8–18 frame. Đây đúng là hành vi bám giờ thật, nhưng làm mất vài giây đầu. → Ở Task 5, CameraManager sẽ **khởi động sẵn model** (chạy thử một frame trống) trước khi các camera bắt đầu phát.
- `start_timestamp`/`end_timestamp` vẫn giữ định dạng `HH:MM:SS` như dữ liệu cũ, vì Agent và web đang đọc theo định dạng này. Riêng `timestamp` của alert dùng ISO đầy đủ.

### Lưu ý

- Chạy thử chỉ ghi vào DB tạm. **DB thật không có sự kiện thử nào.**
- Chưa commit gì. Chờ xác nhận.

---

## Phần 5 – Task 4: `alert_bus` – phát cảnh báo (21/11/2026)

### Đã làm

**1. `src/services/alert_bus.py`** (mới)
```
Luồng camera ──publish_alert(dict)──► [hàng đợi] ──luồng phát riêng──► mọi subscriber (SSE trình duyệt)
                                                                    └─► mọi listener (code server, ví dụ Agent)
```
- **`publish_alert(alert)`**: gọi được từ luồng camera, **không bao giờ chặn và không bao giờ báo lỗi ra ngoài**. Hàm chỉ sao một bản tin, đưa vào hàng đợi rồi trả về ngay. Nếu thiếu `timestamp` thì tự gắn (ISO, giờ thật). Dữ liệu sai thì ghi log và bỏ qua.
- Một **luồng phát riêng** gửi tin đến người nhận theo đúng thứ tự. Nhờ vậy, listener chậm (ví dụ Agent gọi LLM) không làm camera chậm theo.
- **`subscribe(camera_id=None, loop=None)` / `unsubscribe(sub)`**: mỗi tab trình duyệt mở SSE là một subscriber, có hàng đợi riêng (mặc định 200 tin). Một alert được gửi tới **tất cả** subscriber, có thể lọc theo camera.
  - Subscriber chậm làm đầy hàng đợi → **bỏ tin cũ nhất, giữ tin mới**, và không ảnh hưởng subscriber khác.
  - Có `get(timeout)` cho code chạy theo luồng, và `await aget(timeout)` cho endpoint async (Task 7, truyền `loop=`).
- **`add_listener(callback, types=None)`**: **chỗ để phần Agent cắm vào**, ví dụ `add_listener(xu_ly, types={"EVENT_ESCALATED"})`. Không cần sửa module camera. Listener lỗi không ảnh hưởng listener khác.
- `flush()` (chờ phát hết, dùng cho test) và `shutdown()` (dừng luồng phát, đóng subscriber để SSE kết thúc khi tắt server).
- Các hàm tạo tin chuẩn:
  - `source_changed(camera_id, recording_id, file_path, mode, schedule_id, started_at, video_offset)` trả về `{type, camera_id, recording_id, url: "/data/videos/x.mp4", file_path, mode, schedule_id, started_at, video_offset}`.
  - `camera_status(camera_id, online, reason)` trả về `CAMERA_ONLINE` / `CAMERA_OFFLINE` (11.3).
  - `DetectionsThrottle`: chỉ tạo tin `DETECTIONS` **khi có đối tượng**, cộng **một tin rỗng ngay lúc vừa hết** để web xóa khung. Tin có dạng `{camera_id, video_second, frame_width, frame_height, boxes: [{bbox, class_name, conf, inside_zone}]}`.
- `EVENT_UPDATED` tối đa ~5 giây một lần. Việc giới hạn này đã nằm trong EventTracker (Task 3).

**2. `scripts/demo_event_tracker.py`** (nâng cấp): chạy trọn chuỗi `FrameSource → CameraAnalyzer → CameraEventTracker → alert_bus`. Script phát `SOURCE_CHANGED` mỗi lần đổi video và `DETECTIONS` mỗi frame, rồi in ra bằng **một listener `print`** đăng ký qua `add_listener`, đúng cách phần Agent sẽ dùng. Script cũng **khởi động sẵn model** trước khi phát (sửa lỗi bỏ frame ở lần đầu đã ghi ở Phần 4).

**3. `tests/test_alert_bus.py`** (mới): 15 test.

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/` (DB 12 + FrameSource 13 + detectors 21 + tracker 17 + alert_bus 15) | ✅ **79/79 passed** |
| Publish từ luồng khác: listener nhận đủ 50 tin đúng thứ tự, có `timestamp` | ✅ |
| Listener chậm 0,2s/tin: publish 100 tin vẫn xong dưới 0,1s (camera không phải chờ) | ✅ |
| Listener lỗi không ảnh hưởng listener khác; lọc theo loại tin; dữ liệu sai không báo lỗi ra ngoài | ✅ |
| Mọi subscriber đều nhận được; lọc theo camera; subscriber đầy (5 tin) giữ 5 tin mới nhất, subscriber khác vẫn nhận đủ 20 | ✅ |
| `get()` chờ tin từ luồng khác; `aget()` trong asyncio (giả lập endpoint SSE); `shutdown()` đóng subscriber | ✅ |
| `DETECTIONS` chỉ gửi khi có hoặc vừa hết đối tượng: `[], [hộp], [hộp], [], [], [hộp]` → gửi, gửi, rỗng, im lặng, gửi | ✅ |
| Nối Task 3 → 4: tracker phát qua bus, listener nhận `STARTED → ESCALATED → ENDED` | ✅ |

**Tiêu chí "Xong khi": chạy CAM-02 với một listener `print`** (nền → sự cố REC-0005 → nền, x4, DB tạm):
```
  +  0.0s  SOURCE_CHANGED   REC-0002 (idle) /data/videos/cam02_idle.mp4
  +  0.1s  DETECTIONS       giây 0: 5 hộp, 0 trong vùng      ← ghế ở bàn làm việc, ngoài vùng
  +  2.9s  DETECTIONS       giây 11: 6 hộp, 1 trong vùng     ← nhiễu sát mép (Phần 3), không mở sự kiện
  +  5.1s  SOURCE_CHANGED   REC-0005 (incident) /data/videos/vat_can_chan_duong_di_thoat_hiem_1.mp4
  + 11.4s  DETECTIONS       giây 25: 4 hộp, 1 trong vùng     ← ghế vào lối thoát hiểm
  + 11.7s  EVENT_STARTED    EVT-20261121-001 CRITICAL 2s
  + 13.0s … 18.0s  EVENT_UPDATED  7s → 27s (mỗi 5s)
  + 18.8s  EVENT_ESCALATED  30s
  + 20.0s  EVENT_UPDATED    35s
  + 20.9s  SOURCE_CHANGED   REC-0002 (idle)                  ← hết video sự cố, về video nền
  + 21.1s  DETECTIONS       giây 0: 5 hộp, 0 trong vùng
  + 22.1s  EVENT_ENDED      38s                               ← sạch 5 giây video
  Tổng 93 frame (không bỏ frame nào), 105 tin qua alert_bus. DB: EVT-20261121-001 ENDED REC-0005 giây 25–62
```
✅ Đủ các loại tin và đúng thời điểm vật cản xuất hiện / biến mất.

> Thứ tự thực tế cuối chuỗi là `SOURCE_CHANGED (về nền) → EVENT_ENDED`, không phải `ENDED → SOURCE_CHANGED` như tài liệu ghi. Thứ tự này đúng với cơ chế đã chốt: hết video sự cố thì về video nền (sạch), **sau `gap_seconds`** sự kiện mới chuyển ENDED, giống như vật cản đã được dọn đi.

### Phát hiện

- Ở CAM-02, lúc nào cũng có ghế đặt ở bàn làm việc (ngoài vùng), nên `DETECTIONS` được gửi **mỗi giây**, tức khoảng 1 tin/giây mỗi camera. Lượng này nhỏ, không đáng lo. Tin vẫn chứa cả hộp ngoài vùng (`inside_zone=false`) để web tùy chọn vẽ khung mờ.

### Lưu ý

- Chưa sửa `main.py`. Endpoint SSE `/api/v1/alerts/stream` thuộc Task 7.
- Chạy thử chỉ ghi vào DB tạm. Chưa commit gì. Chờ xác nhận.

---

## Phần 6 – Task 5: `CameraManager` – camera ảo, video nền, lịch phát (21/11/2026)

### Đã làm

**1. `src/cv_engine/camera_manager.py`** (mới)
- **`CameraWorker`**: mỗi camera chạy trong **một luồng riêng**: `FrameSource → CameraAnalyzer → CameraEventTracker → alert_bus`.
  - Mặc định phát **video nền** (`get_idle_recording`) lặp vô hạn.
  - Chưa có video nền hoặc file nền lỗi → trạng thái `NO_SIGNAL` cộng tin `CAMERA_OFFLINE`, rồi tự thử lại sau mỗi 5 giây. Khi có video nền trở lại → `CAMERA_ONLINE`.
  - Camera có `source` (`rtsp://…` hoặc `0`) thì đọc nguồn trực tiếp thay cho video nền. Mất tín hiệu → `CAMERA_OFFLINE`/`ONLINE` (11.3).
  - **Khởi động sẵn model** trong luồng camera trước khi phát, nên không mất mấy giây đầu (vấn đề đã ghi ở Phần 4).
  - **Tracker giữ nguyên trạng thái khi đổi nguồn.** Hết video sự cố → về video nền (sạch) → sau `gap_seconds` sự kiện tự chuyển `ENDED`.
  - Mọi lỗi bất ngờ trong một camera chỉ làm camera đó sang `ERROR` rồi thử lại. **Không làm dừng camera khác.** Lỗi của một frame thì bỏ qua frame đó.
- **Hàng chờ nằm ở phía camera ảo**:
  - Mỗi camera chỉ phát một video tại một thời điểm. Video tới giờ khi camera đang bận thì **xếp hàng**, rồi **phát nối tiếp ngay**, không quay về nền ở giữa. Hết hàng chờ mới về nền. Đang phát nền mà có lịch tới → chuyển sang video sự cố ngay.
- **Bộ hẹn giờ** (một luồng chung, kiểm tra mỗi giây):
  - Đọc `get_due_schedules(now)` từ DB, nên trang quản trị **chèn lịch bất cứ lúc nào, không cần khởi động lại server** (đã test trên server thật).
  - Video bắt đầu phát → `PLAYING`, hết video → `DONE`, bị cắt ngang (replace / cancel / tắt camera) → `INTERRUPTED`.
- **Khởi động server**:
  - Lịch còn `PLAYING` (lần trước tắt đột ngột) → `INTERRUPTED`. Đóng các dòng `playback_log` còn mở.
  - Lịch `PENDING` đã quá giờ hơn 60 giây → `MISSED`, không tự phát. Lịch quá giờ dưới 60 giây thì vẫn phát.
  - **Sự kiện của camera ảo còn kẹt ở `ONGOING` → `ENDED`.** Dữ liệu mẫu cũ (`recording_id` rỗng) không bị đụng tới.
- Mỗi lần đổi nguồn: ghi `playback_log` (`start_playback` / `end_playback`) và phát `SOURCE_CHANGED`. Sự kiện được lưu kèm `recording_id` của video đang phát.
- **Các hàm điều khiển** (đúng tên trong tài liệu):

| Hàm | Đã làm |
|---|---|
| `start / stop / restart(camera_id)` | ✅ `stop` chốt sự kiện `ENDED` ("camera dừng"), lịch đang phát → `INTERRUPTED`, lịch đang xếp hàng vẫn `PENDING` (bật lại sẽ phát) |
| `play_incident(camera_id, recording_id, schedule_id=None, mode="queue"\|"replace")` | ✅ Tự tạo lịch nếu chưa có. Kiểm tra video tồn tại, đúng camera, đã `ready`; camera đang tắt thì báo lỗi |
| `cancel_incident(camera_id)` | ✅ Dừng video sự cố → video kế tiếp, hết hàng chờ thì về nền |
| `cancel_schedule(schedule_id)` | ✅ Chỉ hủy lịch `PENDING` → `CANCELLED` |
| `get_queue(camera_id)` | ✅ Lịch đang xếp hàng (`QUEUED`) và lịch hẹn giờ (`SCHEDULED`) kèm **giờ dự kiến bắt đầu/kết thúc tính nối tiếp**, có tính phần còn lại của video đang phát và tốc độ |
| `reload_camera(camera_id)` | ✅ Nạp lại cấu hình, polygon, video nền mà không cắt video sự cố đang phát (sự kiện đang mở được chốt "cập nhật cấu hình camera") |
| `set_speed(camera_id, x)` | ✅ Áp dụng ngay cho video đang phát |
| `status()` | ✅ `{camera_id, name, state, mode, recording_id, schedule_id, file_path, url, started_at, video_second, position, duration, loop_index, speed, online, last_error, ongoing_event_id(s), queue}` |

- Tự đồng bộ camera vào bảng `cameras` khi khởi tạo hoặc reload. Lý do: bảng `events` có **khóa ngoại** tới `camera_id`, nên camera mới thêm mà chưa có trong bảng sẽ làm việc ghi sự kiện bị lỗi (phát hiện khi test).

**2. `src/api/main.py`** – chỉ **thêm một đoạn** startup/shutdown, không sửa code cũ:
```python
@app.on_event("startup")   → camera_manager.start_all()  (nếu ENABLE_VIRTUAL_CAMERAS=true)
@app.on_event("shutdown")  → camera_manager.stop_all(); alert_bus.shutdown()
```
**3. `.env.example`**: thêm `ENABLE_VIRTUAL_CAMERAS=true`. **Mặc định là tắt** nếu `.env` không có dòng này, để máy chưa có model hay video vẫn chạy server bình thường.
**4. `src/database/db_manager.py`**: thêm `end_dangling_events()`.
**5. Sửa lỗi nhỏ ở `event_tracker.py`**: `if not self.publisher` → `if self.publisher is None`. Cách viết cũ làm publisher dạng list rỗng bị bỏ qua (phát hiện khi test).
**6. `tests/test_camera_manager.py`** (mới): 14 test, dùng video giả (nền tối, sự cố sáng) và detector giả (frame sáng thì có vật cản), nên không cần YOLO.

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/` (DB 12 + FrameSource 13 + detectors 21 + tracker 17 + alert_bus 15 + manager 14) | ✅ **93/93 passed**, chạy 3 lần liên tiếp đều qua |
| Bật thì phát video nền, video nền lặp lại; `stop_all` dừng dưới 2 giây, không còn luồng nào | ✅ |
| Chưa có video nền → `NO_SIGNAL` + `CAMERA_OFFLINE`; thêm video nền + `reload_camera` → `RUNNING` + `CAMERA_ONLINE` | ✅ |
| Một camera có file nền lỗi → `NO_SIGNAL`, camera kia vẫn `RUNNING` | ✅ |
| `play_incident`: nền → sự cố → nền; lịch `DONE`; thứ tự `STARTED → SOURCE_CHANGED(nền) → ENDED`; `playback_log` có 3 đoạn đúng; sự kiện có `recording_id` | ✅ |
| 2 video xếp hàng: phát **nối tiếp, không về nền ở giữa**; giờ dự kiến của video 2 = phần còn lại của video 1 | ✅ |
| `replace` → lịch cũ `INTERRUPTED`, video mới `DONE`; `cancel_incident` → về nền; `cancel_schedule` → `CANCELLED`; 2 lịch hẹn trùng giờ → giờ dự kiến nối tiếp | ✅ |
| Ghi lịch thẳng vào DB lúc +1,5s: chưa tới giờ thì chưa phát, tới giờ thì phát | ✅ |
| Khởi động sau khi tắt đột ngột: `PLAYING→INTERRUPTED`, quá 2 phút → `MISSED`, quá 20 giây → vẫn phát, sự kiện kẹt → `ENDED`, dữ liệu mẫu cũ giữ nguyên | ✅ |
| `stop` khi đang có sự kiện → `ENDED` "camera dừng", lịch `INTERRUPTED`, bật lại được; kiểm tra đầu vào `play_incident` (video sai camera, chưa ready, không tồn tại, camera đang tắt) | ✅ |

**Tiêu chí "Xong khi" – chạy server thật** (uvicorn, `ENABLE_VIRTUAL_CAMERAS=true`, DB thật đã sao lưu và **khôi phục lại sau khi test**):
```
[ 3.7s] uvicorn đã chạy → log: [CAM-01/02/03] Bắt đầu thread camera → Phát idle REC-0001/0002/0003
[ 9.8s] /api/v1/health 62ms → healthy;  CAM-01/02/03: RUNNING idle
[ 9.8s] Giả lập trang quản trị ghi lịch SCH-0001 (CAM-02, REC-0005, "phát ngay") vào DB, tốc độ x4
  +10.8s CAM-02 SOURCE_CHANGED  incident REC-0005     ← bộ hẹn giờ tự nhận lịch sau ~1 giây
  +18.0s CAM-02 EVENT_STARTED   EVT-20261121-001
  +24.9s CAM-02 EVENT_ESCALATED 31s
  +26.6s CAM-02 SOURCE_CHANGED  idle REC-0002         ← hết video → tự về nền; lịch DONE
  +27.7s CAM-02 EVENT_ENDED     38s
  /api/v1/health trong lúc 3 camera chạy: 0–31ms      ← API không bị chậm
[27.9s] Gửi tín hiệu tắt (giống Ctrl+C) → tắt xong sau 0,4s, không còn thread camera nào
```
✅ `uvicorn` bật lên thì 3 camera chạy nền, log hiện sự kiện; tắt server thì luồng dừng sạch, không treo.

### Phát hiện

- **3 camera cùng chạy ở tốc độ x4 trên CPU thì cứ khoảng 2 frame lại bỏ 1.** Ba camera dùng chung khóa model, mỗi frame mất khoảng 0,13 giây, cộng lại xấp xỉ 0,4 giây, lâu hơn nhịp 0,25 giây của x4. Sự kiện vẫn đúng (bắt đầu giây 25, kéo dài 38 giây). Ở tốc độ x1 thì gần như không bỏ frame. → **Khi demo cả 3 camera, nên để tốc độ ≤ 2.**
- `@app.on_event` đã bị FastAPI đánh dấu "deprecated" (sẽ bỏ trong tương lai) nhưng vẫn chạy tốt. Mình dùng đúng như tài liệu yêu cầu. Nếu sau này nâng cấp FastAPI thì chuyển sang `lifespan`.

### Việc bạn cần làm để bật camera ảo

File `.env` của bạn **chưa có** dòng bật camera ảo, nên hiện camera ảo đang **tắt**. Thêm dòng sau vào `.env`:
```
ENABLE_VIRTUAL_CAMERAS=true
```

### Lưu ý

- Web hiện tại **chưa thay đổi gì**. Web xem camera theo trạng thái camera ảo là Task 9, còn API/SSE là Task 7.
- DB thật đã được khôi phục về trạng thái trước khi test (5 sự kiện, 7 video, không có lịch nào), và ảnh bằng chứng thử đã xóa. Chưa commit gì. Chờ xác nhận.

---

## Phần 7 – Task 7: API trạng thái và luồng SSE (21/11/2026)

### Đã làm

**1. `src/api/stream.py`** (mới): router riêng, gồm 4 endpoint.

| Endpoint | Trả về |
|---|---|
| `GET /api/v1/cameras/status` | `{server_time, enabled, cameras: [...]}`. Mỗi camera gồm toàn bộ `status()` (Task 5), cộng thêm `url` của video đang phát, **`video_offset` = giây đang phát tính tới lúc gọi API** (mở trang giữa chừng vẫn tua đúng chỗ), và `loop` (`true` với video nền để web bật `<video loop>`) |
| `GET /api/v1/alerts/stream[?camera_id=CAM-02]` | **SSE** `text/event-stream`. Mỗi alert là `event: <type>\ndata: <json>\n\n` (JSON giữ nguyên tiếng Việt), cứ 15 giây gửi `: ping` để giữ kết nối, kèm `retry: 3000` để trình duyệt tự kết nối lại sau 3 giây. **Mỗi tab là một subscriber riêng**; đóng tab thì tự hủy đăng ký. Khi tắt server thì luồng tự kết thúc |
| `GET /api/v1/cameras/{id}/timeline?date=YYYY-MM-DD` | `segments` (các đoạn đã phát từ `playback_log`: `kind` idle/incident, `started_at`, `ended_at`, trong đó `ended_at = null` nghĩa là đang phát), `events` (sự kiện trong ngày kèm `start_at` ISO và `recording_id`), `upcoming` (lịch sắp phát trong ngày, lấy từ `get_queue`). Ngày mặc định là hôm nay; sai định dạng → 400 |
| `GET /api/v1/events/{id}/playback` | `{url, seek_second, recording_id, source}`. **Ưu tiên `recording_id`** lưu cùng sự kiện; nếu không có thì **tìm trong `playback_log`** xem lúc sự kiện bắt đầu camera đang phát video nào. Không tìm thấy → 404 kèm lý do |

- Các phụ thuộc (`get_manager`, `get_db`, `get_bus`) dùng `Depends`, nên test có thể thay bằng bản giả.
- SSE chỉ gửi **đường dẫn** video. Video được phục vụ qua mount `/data` có sẵn, **hỗ trợ HTTP Range** nên tua không phải tải lại từ đầu (đã test).

**2. `src/api/main.py`**: chỉ **thêm** `app.include_router(stream_router)`, đặt **trước** dòng mount `/`. Nếu đặt sau, trang web sẽ chiếm hết đường dẫn và các API mới sẽ không ai gọi tới được.

**3. `tests/test_stream_api.py`** (mới): 10 test. Phần REST dùng `TestClient` với manager giả và DB tạm. Phần SSE chạy trên **uvicorn thật** trong luồng nền, vì luồng SSE không bao giờ tự kết thúc.

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/` (… + stream API 10) | ✅ **103/103 passed** |
| `status`: có `url`, `video_offset`, `server_time`; camera `NO_SIGNAL` thì `url = null` | ✅ |
| `timeline`: 3 đoạn nền → sự cố → nền (đoạn cuối `ended_at = null`), sự kiện có `recording_id`, chỉ lấy lịch trong ngày; ngày sai → 400 | ✅ |
| `playback`: theo `recording_id` → giây 25; dự phòng theo `playback_log` → đúng video, đúng giây 40; sự kiện không tồn tại hoặc sự kiện mẫu cũ → 404 | ✅ |
| HTTP Range → 206, đúng đoạn byte | ✅ |
| SSE: đúng định dạng `event:`/`data:`, có ping, giữ tiếng Việt, có `timestamp`; 2 tab cùng nhận; lọc `?camera_id=`; đóng tab → hủy đăng ký | ✅ |

**Tiêu chí "Xong khi": chạy server thật** (3 camera, x2, một client SSE thật đọc `/api/v1/alerts/stream?camera_id=CAM-02` giống `EventSource` của trình duyệt; DB thật đã sao lưu và **khôi phục sau khi test**):
```
header: HTTP 200, text/event-stream; charset=utf-8
 + 2.9s  : kết nối #1 camera CAM-02
 + 6.2s  SOURCE_CHANGED   idle     /data/videos/cam02_idle.mp4
 + 6.5s  DETECTIONS       giây 0, 0 hộp trong vùng / 5
 + 8.0s  SOURCE_CHANGED   incident /data/videos/vat_can_chan_duong_di_thoat_hiem_1.mp4
 +21.2s  EVENT_STARTED    EVT-20261121-001
 +21.6s  DETECTIONS       giây 27, 1 hộp trong vùng / 5
 +23.6s … +35.6s  EVENT_UPDATED  7s → 27s
 +38.5s  EVENT_ESCALATED  31s
 +40.2s  SOURCE_CHANGED   idle
 +44.5s  EVENT_ENDED      37s
 Tổng: 3 SOURCE_CHANGED, 57 DETECTIONS, 1 STARTED, 6 UPDATED, 1 ESCALATED, 1 ENDED
```
- Gọi `/cameras/status` giữa chừng: CAM-02 `incident` với `video_offset=15.69s`; một giây sau là `17.75s` (x2 → tăng khoảng 2s). ✅
- `/events/EVT-20261121-001/playback` → `{url: /data/videos/vat_can_chan_duong_di_thoat_hiem_1.mp4, seek_second: 25.0, source: recording_id}`. ✅
- `/cameras/CAM-02/timeline` → 3 đoạn `idle 19:10:06–08`, `incident 19:10:08–40`, `idle 19:10:40–đang phát` và sự kiện lúc `19:10:21`. ✅
- Tua video thật bằng Range → `HTTP 206 bytes 5000000-5000999/19849752`. ✅

> Bạn có thể tự xem SSE trên trình duyệt: bật server (có `ENABLE_VIRTUAL_CAMERAS=true` trong `.env`) rồi mở `http://localhost:8000/api/v1/alerts/stream`. Các tin sẽ hiện ra liên tục.

### Phát hiện

- **5 sự kiện mẫu cũ (`EVT-20261019-001` … `EVT-20261021-002`) chưa có `recording_id`**, nên `/playback` trả 404 cho các sự kiện này. Hiện web vẫn chạy được, vì web đang dùng `videoUrl` gán cứng trong `get_events`, và phần đó **chưa bị đụng tới**. Không thể chỉ điền `recording_id` vào DB, vì `db_manager._sync_from_json_files` **nạp lại `events.json` mỗi lần khởi động** (INSERT OR REPLACE) và sẽ xóa mất. → Việc này làm ở **Task 12**: gắn `recording_id` cho dữ liệu mẫu trong `events.json`, rồi bỏ đoạn gán cứng video trong `main.py`.
- Theo cách dự phòng bằng `playback_log`, `seek_second` tính theo thời gian thực từ lúc video bắt đầu phát, giả định tốc độ x1. Sự kiện do camera ảo tạo luôn có `recording_id` nên không bị ảnh hưởng.

### Lưu ý

- Chưa sửa web (`index.html`, `player.js`, `camera.js`). Đó là Task 9.
- DB thật đã khôi phục (5 sự kiện, 7 video, không có lịch), ảnh thử đã xóa. Chưa commit gì. Chờ xác nhận.

---

## Phần 8 – Task 9: Web xem camera (21/11/2026)

### Đã làm

**1. `web/js/live.js`** (mới): toàn bộ phần xem trực tiếp camera ảo.
- **Mở trang:** gọi `/api/v1/cameras/status` → `<video>` nạp `url`, tua tới `video_offset`, đặt `playbackRate = speed` (để demo x2 thì trình duyệt cũng chạy x2). Video nền bật `loop`.
- **SSE:** `EventSource('/api/v1/alerts/stream')` tự kết nối lại; mỗi lần kết nối lại thì gọi lại `status` để đồng bộ. Trên thanh tiêu đề có chip trạng thái "● Camera ảo: trực tiếp" / "mất kết nối, đang thử lại…".
- **`SOURCE_CHANGED`:** đổi `src` video, tua tới đúng vị trí, gắn nhãn **`🔴 LIVE`** kèm chế độ `VIDEO NỀN` / `VIDEO SỰ CỐ`.
- **Đồng bộ:** khoảng 10 giây một lần, lấy lại `status` và so `currentTime` với vị trí ngoại suy từ server; lệch quá 2 giây thì tua lại.
- **`DETECTIONS` → canvas `#overlay` phủ lên video:**
  - Vẽ **vùng nguy hiểm**: nét đứt vàng khi bình thường, **tô đỏ** khi đang có sự kiện.
  - Vẽ **khung đỏ kèm nhãn** (`CHAIR 65%`) cho đối tượng trong vùng; đối tượng ngoài vùng vẽ khung xám nét đứt.
  - Tọa độ quy đổi theo `frame_width/height` và phần video thật sự hiển thị (`object-fit: contain`), kể cả khi **đổi cỡ cửa sổ** (dùng `ResizeObserver`, có hỗ trợ màn hình độ phân giải cao).
  - Quá 2 giây không có tin `DETECTIONS` mới thì xóa khung.
- **`EVENT_STARTED` / `EVENT_ESCALATED`:**
  - Viền camera **nhấp nháy đỏ**.
  - **Popup**: ảnh bằng chứng, camera, giờ, loại vi phạm, mức độ, thời lượng; các nút "Đã biết", "Xem camera", "⏪ Xem lại". Khi leo thang, popup đổi sang "⚠ LEO THANG" và nhấp nháy.
  - **Âm báo** theo mức độ: `repeat` lặp mỗi 2 giây tới khi bấm "Đã biết"; `once` kêu một lần; `none` im lặng. Âm được tạo bằng Web Audio nên không cần file âm thanh. Có nút **"🔕 Bật âm báo"**, vì trình duyệt chặn âm thanh tới khi người dùng bấm vào trang.
  - Danh sách camera hiện **badge số sự kiện đang diễn ra**.
  - Mức không có popup (MEDIUM/LOW) chỉ hiện badge.
- **`EVENT_ENDED`:** đóng popup, tắt âm lặp, tắt viền đỏ, giảm badge.
- **`EVENT_UPDATED`:** cập nhật thời lượng trên popup đang mở.
- **Xem lại sự kiện:** gọi `/api/v1/events/{id}/playback` → chế độ **`⏪ PLAYBACK`**, tua tới `seek_second`, hiện nút **"⟲ Quay về LIVE"**. Chọn camera khác cũng tự quay về LIVE.
- **`NO_SIGNAL` / `STOPPED` / `ERROR` / `CAMERA_OFFLINE`:** màn hình đen **"MẤT TÍN HIỆU"** kèm lý do, chấm đỏ ở danh sách camera, và một thông báo nhỏ. Khi nhận `CAMERA_ONLINE` hoặc tới nhịp đồng bộ tiếp theo thì tự trở lại LIVE.
- **Camera ảo tắt** (`enabled=false`): `initLive()` dừng ngay, nên web **giữ nguyên cách hiển thị cũ**.

**2. Sửa các file có sẵn (chỉ phần hiển thị camera):**
- `web/js/player.js`:
  - `renderStage()` thêm nhánh camera ảo, gọi `renderLiveStage()`.
  - `seekTo()` (chatbot đang gọi) khi camera ảo bật thì chuyển sang chế độ ⏪ PLAYBACK, không ghi đè video LIVE.
  - Video nạp tay trong thư viện vẫn chạy như cũ.
- `web/js/camera.js`:
  - Gọi `initLive()` sau khi tải danh sách camera.
  - Nút camera hiện trạng thái live, badge và nhấp nháy khi có cảnh báo.
  - `selectCamera()` thì quay về LIVE.
- `web/index.html`: thêm chip "Camera ảo", nút "Quay về LIVE", nút "Bật âm báo", `<canvas id="overlay">`, khung popup `#alertStack`, script `live.js`. Đổi `?v=` để trình duyệt không dùng bản cũ trong bộ nhớ đệm.
- `web/style.css`: thêm style cho canvas, màn hình mất tín hiệu, viền nhấp nháy, badge, popup. Có tôn trọng chế độ giảm chuyển động của người dùng (`prefers-reduced-motion`).
- `src/api/stream.py`: `/cameras/status` trả thêm `zones` (polygon) và `frame_size` để web vẽ vùng.
- **Không sửa** `chat.js` / `voice.js`. Hai hàm mà chat dùng là `seekTo(cam, giây, url)` và `selectCamera(id)` vẫn giữ nguyên cách gọi.

### Kiểm thử trên trình duyệt thật

Server thật chạy 3 camera ở tốc độ x1, mở 2 tab, ghi lịch "phát ngay" REC-0005 cho CAM-02 vào DB. DB thật đã sao lưu và **khôi phục sau khi test**.

| Kiểm tra | Kết quả |
|---|---|
| Mở trang: `🔴 LIVE · VIDEO NỀN`, vùng làn xe nâng vẽ nét đứt vàng khớp với video, danh sách camera ghi "Trực tiếp · VIDEO NỀN", chip "Camera ảo: trực tiếp" | ✅ |
| **Mở tab 2 giữa chừng** (video sự cố đã chạy khoảng 9 giây): vào đúng `00:00:09`, nhãn `LIVE · VIDEO SỰ CỐ` | ✅ |
| Ghế bị đẩy vào lối thoát hiểm: **cả 2 tab** cùng hiện vùng tô đỏ, khung `CHAIR 65%` bám đúng ghế, viền đỏ, badge (1) trên CAM-02, popup có ảnh bằng chứng `EVT-20261121-001 · CRITICAL` | ✅ |
| Ghế ở bàn làm việc (ngoài vùng): khung xám nét đứt, không tính là vi phạm | ✅ |
| "⏪ Xem lại" trên popup: `⏪ PLAYBACK`, tua đúng **giây 25** (lúc ghế bị đẩy vào), có nút "Quay về LIVE"; popup vẫn cập nhật "đã kéo dài 22s" | ✅ |
| Sau 30 giây: popup đổi thành **"⚠ LEO THANG" (35s)** | ✅ |
| Hết video → về video nền → **ENDED**: popup tự đóng, viền đỏ tắt, badge biến mất, vùng trở lại nét đứt vàng | ✅ |
| "Quay về LIVE" → `🔴 LIVE · VIDEO NỀN` | ✅ |
| **2 tab đồng bộ:** cùng `currentTime = 6.3s` của video nền | ✅ |
| Giả lập `CAMERA_OFFLINE` CAM-03: màn hình "MẤT TÍN HIỆU" kèm lý do, chấm đỏ, thông báo; sau nhịp đồng bộ 10 giây tự trở lại `🔴 LIVE` | ✅ |
| Nút "Bật âm báo": AudioContext `running`, nút đổi thành "🔔 Âm báo: BẬT"; âm `repeat` bật bộ hẹn giờ, bấm "Đã biết" thì tắt | ✅ (chỉ kiểm tra trạng thái, **không nghe được âm thanh thật** trong môi trường kiểm thử) |
| `seekTo()` mà chatbot gọi → `⏪ PLAYBACK` đúng camera và video; "Quay về LIVE" trở lại video nền | ✅ |
| Khung trình duyệt **đổi cỡ giữa lúc test** (chuyển sang bố cục dọc): canvas vẫn khớp vùng | ✅ |
| Console của cả 2 tab: **không có lỗi** | ✅ |
| Camera ảo tắt: `/cameras/status` trả `enabled=false`, trang chủ và `live.js` trả 200, web chạy như cũ | ✅ |
| `node --check` cho live.js, player.js, camera.js; `pytest tests/` | ✅ 103/103 passed |

✅ **Tiêu chí "Xong khi":** 2 tab cùng thấy một video, cùng khung đỏ, cùng cảnh báo; tab mở giữa chừng vẫn vào đúng đoạn đang phát.

### Phát hiện và hạn chế

- **Lúc test thấy thanh cuộn ngang** khi popup trượt vào, do hiệu ứng trượt vượt khỏi khung. Đã sửa (`overflow-x: hidden`).
- **Chatbot tua sự kiện mới tạo vẫn có thể ra sai video.** Chatbot lấy `videoUrl` từ đoạn gán cứng trong `main.py` (`handle_chat`), vốn chỉ biết các file preview cũ. Web đã chuyển đúng sang PLAYBACK, nhưng URL do backend chat trả về. → Sửa ở **Task 12**: bỏ gán cứng, dùng `/events/{id}/playback`.
- Ở màn hình hẹp, thanh thông tin trên video xuống 2 dòng vì có thêm 2 nút. Vẫn dùng được, chưa tối ưu.
- Modal "+ Nạp video" và thư viện video cũ (lưu ở trình duyệt) **chưa thay đổi**. Phần này sẽ được thay bằng web quản trị ở Task 8.

### Lưu ý

- DB thật đã khôi phục (5 sự kiện, không có lịch), ảnh thử đã xóa, file cấu hình chạy thử `.claude/launch.json` đã xóa. Chưa commit gì. Chờ xác nhận.

---

## Phần 9 – Task 8a: Web quản trị – đăng nhập, upload, lịch phát (21/11/2026)

### Đã làm

**1. `src/api/admin.py`** (mới): router `/api/v1/admin/*`.
- **Đăng nhập:**
  - `POST /login` so mật khẩu với `ADMIN_PASSWORD` trong `.env`. So bằng `hmac.compare_digest` để không lộ thông tin qua thời gian phản hồi; sai mật khẩu thì chờ 0,5 giây để làm chậm việc dò thử.
  - Đúng mật khẩu thì cấp token ngẫu nhiên có hạn 12 giờ, gửi kèm **cookie HttpOnly, SameSite=Strict**. Cũng nhận header `Authorization: Bearer`.
  - Mọi API khác thiếu token hoặc token sai → **401**.
  - Chưa đặt `ADMIN_PASSWORD` → **503**, không ai đăng nhập được.
  - Có `POST /logout` và `GET /me`.
- **Upload `POST /recordings`** (multipart: file, camera, loại `idle`/`incident`, `start_at`, `library_only`, `mode`):
  - Chỉ nhận `.mp4`. Kiểm tra **chữ ký `ftyp`** trong file thật, không tin phần đuôi tên file.
  - Giới hạn **500MB**, ghi từng khúc và đếm dung lượng; vượt giới hạn → 413 và xóa phần đã ghi.
  - **Tên file do server đặt** (`CAM-02_20261121_194028.mp4`), không dùng tên người dùng gửi.
  - "Phát lúc" để trống nghĩa là bây giờ. **Không cho chọn quá khứ** (cho lệch tối đa 2 phút, tính cả thời gian điền form) → 400.
  - Ghi vào `recordings` với `status='processing'`, tạo lịch `PENDING` (lịch chỉ phát khi video đã `ready`), rồi **trả kết quả ngay**.
- **Xử lý nền** (một luồng riêng):
  - Codec không phải H.264 → chuyển mã `libx264 + yuv420p + faststart`.
  - Đã là H.264 → chỉ sắp xếp lại file (faststart) để trình duyệt phát và tua được ngay.
  - Video nền → **quét YOLO khoảng 2 giây một frame**; có vi phạm thì cảnh báo "video nền không sạch, vi phạm ở giây …".
  - Độ phân giải khác `frame_size` của camera → cảnh báo nên vẽ lại vùng.
  - Xong → `ready`. Video nền mới thì gọi `reload_camera` để camera chuyển sang dùng ngay.
  - Lỗi → `error` kèm lý do, lịch đi kèm chuyển `CANCELLED`.
  - Các cảnh báo lưu ở cột mới `recordings.processing_note` (dạng JSON).
- **Lịch phát:**
  - `POST /schedules/preview`: kiểm tra trùng lịch, có tính video đang phát và hàng chờ → trả `busy`, `busy_until`, `expected_start/end` nếu xếp sau.
  - `GET /schedules`: bảng lịch, có tên trạng thái tiếng Việt và giờ dự kiến cho lịch đang chờ.
  - `POST /schedules`: phát ngay hoặc hẹn giờ một video có sẵn. Chỉ nhận video sự cố đã `ready` và đúng camera.
  - `POST /schedules/{id}/cancel`: lịch đang chờ → `CANCELLED`; lịch đang phát → dừng (`INTERRUPTED`).
  - `POST /schedules/{id}/replay`: phát lại.
- Các phụ thuộc gom trong `AdminContext` (DB, manager, thư mục video, có xử lý đồng bộ hay không, hàm quét video nền), nên test thay được bằng bản giả.

**2. Giao diện `web/admin.html`** (mở tại `http://localhost:8000/admin.html`), cùng `web/admin.css` và `web/js/admin/{api,upload,schedules,main}.js`:
- **Đăng nhập / Đăng xuất.** Phiên hết hạn thì tự quay về màn hình đăng nhập.
- **Form upload (8.1):**
  - Chọn camera, loại **Video sự cố / Video nền**, file mp4. Trang đọc sẵn thời lượng và độ phân giải ngay trong trình duyệt, báo trước nếu khác vùng vẽ.
  - Ô **"Phát lúc"** mặc định là bây giờ và tự chạy theo đồng hồ khi chưa bị sửa. Nút "Bây giờ". `min` bằng bây giờ, nên không chọn được quá khứ.
  - Ô tích **"Chỉ lưu vào thư viện"**. Video nền thì ẩn ô thời gian.
  - **Không có ô chọn loại vi phạm.**
  - **Trùng lịch:** khung "⚠ CAM-02 đang bận tới …", có 2 lựa chọn **Xếp sau – dự kiến phát hh:mm:ss → hh:mm:ss** (mặc định) và **Thay thế ngay** (chỉ hiện khi chọn phát ngay).
  - Thanh tiến trình upload (dùng XHR).
- **Thư viện video:** trạng thái **⏳ Đang xử lý → ✅ Sẵn sàng / ⚠ Lỗi**; đang có video xử lý thì 1,5 giây cập nhật một lần. Hiện các cảnh báo xử lý.
- **Lịch phát (8.3):**
  - Bảng gồm mã lịch, camera, video, phát lúc, dự kiến hoặc thực tế, trạng thái (**Chờ / Đang phát / Đã phát / Bị ngắt / Bỏ lỡ / Đã hủy**).
  - Nút **Hủy** (lịch chờ), **Dừng** (đang phát), **Phát lại** (lịch đã xong). Có lọc theo camera và trạng thái.
  - Thẻ trạng thái từng camera, gồm chế độ hiện tại và số video trong hàng chờ.
  - Tự làm mới mỗi 3 giây, và ngay lập tức khi SSE báo camera đổi nguồn.

**3. File khác:**
- `main.py`: chỉ thêm `include_router(admin_router)`.
- `.env.example`: thêm `ADMIN_PASSWORD=` (để trống).
- `db_manager.py`: thêm cột `processing_note`.
- `style.css`: sửa thanh tiêu đề bị tràn ngang ở màn hình hẹp.

**4. `tests/test_admin_api.py`** (mới): 12 test. Test tạo video H.264 thật bằng ffmpeg, cùng một video codec MPEG-4 để thử chuyển mã.

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/` | ✅ **115/115 passed**, chạy 2 lần liên tiếp |
| Đăng nhập sai → 401; đúng → cookie hoặc Bearer dùng được; đăng xuất thì token hết hiệu lực; chưa cấu hình → 503; mọi API admin khi chưa đăng nhập → 401 và **không ghi file** | ✅ |
| Upload: file H.264 → `ready`, tên file do server đặt, lịch `PENDING` lúc bây giờ; hẹn giờ; chỉ lưu thư viện; chọn quá khứ → 400 | ✅ |
| Từ chối: `.avi`, file giả mp4 (không có `ftyp`), camera không tồn tại, loại sai; quá dung lượng → 413 và **không còn file dở dang, không có dòng DB** | ✅ |
| File MPEG-4 → **tự chuyển mã sang H.264**; video nền "bẩn" → cảnh báo giây 4, 6; độ phân giải 640x360 khác 320x240 → cảnh báo; lỗi xử lý → `error` và lịch `CANCELLED` | ✅ |
| Kiểm tra trùng lịch: đang bận tới +3 phút → dự kiến phát lúc +3 phút; hẹn 1 giờ sau thì không trùng; tạo / hủy / hủy lại → 409 / phát lại; video nền hay video chưa `ready` → 400 / 409 | ✅ |

**Tiêu chí "Xong khi" – chạy trên trình duyệt thật** (server thật với 3 camera; dùng mật khẩu thử tạm; DB đã sao lưu, **sau đó đã khôi phục và xóa video thử**):

1. Mở `/admin.html` → màn hình đăng nhập. Nhập sai → "Sai mật khẩu". Nhập đúng → vào trang quản trị. ✅
2. Upload video A (25 giây) cho CAM-02 "phát ngay" → **REC-0008** `✅ Sẵn sàng` sau khoảng 2 giây; lịch SCH-0001 **Đang phát từ 19:40:30**. ✅
3. Upload ngay video B → khung **"⚠ CAM-02 đang bận tới 19:40:55 – Trùng với SCH-0001 REC-0008 (đang phát)"**, mặc định **"Xếp sau – dự kiến phát 19:40:55 → 19:41:20"**. ✅
4. Trang xem camera (CAM-02): lúc 19:41:07 đang phát **REC-0009 (SCH-0002)** ở giây 10,6, kèm cảnh báo vi phạm; lúc 19:41:34 → **về video nền** REC-0002. ✅
5. Bảng lịch: `SCH-0001 19:40:30 → 19:40:56 Đã phát`, `SCH-0002 19:40:56 → 19:41:21 Đã phát`. **Hai video nối tiếp, không quay về nền ở giữa, B bắt đầu đúng giờ dự kiến.** ✅
6. "Phát lại" SCH-0001 → SCH-0003 Đang phát → "Dừng" → **Bị ngắt**. ✅
7. Upload **video nền** cho CAM-02 → ô thời gian bị ẩn, nút đổi thành "Tải lên làm video nền" → YOLO quét thật, không có cảnh báo → `ready` sau khoảng 15 giây → **CAM-02 tự chuyển sang video nền mới REC-0010**. ✅

### Phát hiện

- **Test hẹn giờ lúc qua lúc hỏng** (Task 5): `start_at` lưu theo giây, phần lẻ bị cắt, nên lịch hẹn ở "+1,5 giây" có thể chạy sớm hơn tối đa 1 giây. Ngoài đời không ảnh hưởng (giờ hẹn tính theo giây), nhưng test đặt khoảng thời gian quá sát. Đã nới khoảng thời gian trong test; chạy lặp lại đều qua.
- Thanh tiêu đề bị tràn ngang khi khung trình duyệt hẹp (khoảng 480px). Đã sửa.
- Upload video bằng giao diện trong lúc test được làm qua JavaScript (gắn `File` vào ô chọn file), vì công cụ kiểm thử không điều khiển được hộp chọn file của hệ điều hành. Phần còn lại (form, nút, cảnh báo trùng lịch, tải lên, bảng) đều chạy như người dùng bấm.

### Việc bạn cần làm

Thêm mật khẩu quản trị vào `.env` (đặt mật khẩu riêng của bạn), rồi khởi động lại server:
```
ADMIN_PASSWORD=<mật khẩu của bạn>
```

### Lưu ý

- Chưa có trong 8a: **xem trước, đặt làm video nền, xóa video** ở thư viện (8b); **bật/tắt camera, sửa cấu hình** (8b); **vẽ vùng, dòng thời gian, bảng mức độ** (8c).
- DB thật đã khôi phục, video và ảnh thử đã xóa, file cấu hình chạy thử đã xóa. Chưa commit gì. Chờ xác nhận.

---

## Phần 10 – Task 8b: Thư viện video và quản lý camera (21/11/2026)

### Đã làm

**1. Backend `src/api/admin.py`** (thêm vào router quản trị):

*Thư viện (8.2)*
- `GET /recordings` trả thêm `is_active_idle` (video nền đang dùng) và `is_playing` (camera đang phát video này).
- `POST /recordings/{id}/set-idle`: **đặt làm video nền**. Chỉ nhận video nền đã `ready`; video sự cố bị từ chối, vì nó có vi phạm nên camera sẽ báo động liên tục. Camera nạp lại và chuyển sang video này ngay.
- `DELETE /recordings/{id}`: **chặn** các trường hợp sau, kèm lý do rõ ràng (409):
  - video đang phát;
  - video đang có lịch chờ hoặc đang phát;
  - video đang là video nền của camera;
  - video đang xử lý.

  Xóa được thì xóa dòng DB. **File chỉ bị xóa khi nằm trong `data/videos` và không có dòng nào khác dùng chung file đó.** Kết quả trả về kèm số sự kiện cũ không còn video để xem lại.
- Video nền vừa upload xong sẽ **tự thành video nền đang dùng**.

*Camera (8.4)*
- `GET /cameras`: cấu hình đầy đủ (tên, vị trí, detector, loại vi phạm, mức độ, `gap_seconds`, `escalate_after_seconds`, `source`, `fps_sample_rate`, các vùng và luật) cộng trạng thái realtime (state, mode, video đang phát, tốc độ, lỗi, sự kiện đang diễn ra, hàng chờ).
- `GET /options`: danh sách loại vi phạm, mức độ, detector, model.
- `PUT /cameras/{id}`: sửa camera.
  - **Kiểm tra từng trường.** Ví dụ `gap_seconds` từ 1–600, `fps_sample_rate` từ 0,2–5; `source` phải để trống, là số webcam, hoặc là địa chỉ `rtsp://` / `http://`; loại vi phạm phải có trong `violations.json`.
  - **Ghi `cameras.json` an toàn:** có khóa, ghi ra file tạm rồi đổi tên, nên không bao giờ để lại file ghi dở. Vùng nguy hiểm và luật được giữ nguyên.
  - Sau khi ghi: đồng bộ bảng `cameras` và gọi `reload_camera`.
- `POST /cameras`: **thêm camera** (mã kiểm tra theo dạng `CAM-04`, có độ phân giải). Camera mới chưa có vùng, nên chỉ phát video. Camera được thêm vào bảng `cameras` (để không lỗi khóa ngoại khi có sự kiện) và **bật luôn**.
- `POST /cameras/{id}/start|stop|restart|speed`: **bật / tắt / khởi động lại / đổi tốc độ** (0,25–10). Camera ảo đang tắt trên server → 409.
- **Mức độ ghi đè cho cả camera** (8.4 "mức độ"): `event_tracker` dùng `camera.severity` khi luật không có mức độ riêng, nên ngưỡng leo thang, popup và âm báo cũng đổi theo.

**2. Database:**
- Thêm cột `recordings.idle_active`. `get_idle_recording` ưu tiên video được đánh dấu; nếu không có thì lấy video nền mới nhất, nên dữ liệu cũ vẫn chạy như trước.
- Thêm các hàm `set_active_idle`, `delete_recording`, `recording_usage`.

**3. Giao diện `admin.html`:** chia **3 tab**: *Tải lên & Lịch phát* | *Thư viện video* | *Camera*. Trang nhớ tab đang mở. Có hộp thoại dùng chung thay cho `confirm()` của trình duyệt.
- **Thư viện:**
  - Lọc theo camera và loại video. Thẻ video có nhãn **NỀN/SỰ CỐ**, **★ Video nền đang dùng**, **▶ Đang phát**, trạng thái xử lý và các cảnh báo.
  - Nút **▶ Xem trước** (mở hộp thoại phát video), **Phát ngay**, **Hẹn giờ**, **Đặt làm video nền**, **Xóa**.
  - **Phát ngay** khi camera đang bận → hộp thoại "⚠ Camera đang bận tới …" với 3 lựa chọn **Hủy / Thay thế ngay / Xếp sau (giờ dự kiến)**.
  - **Hẹn giờ:** ô chọn thời gian, tự báo trùng lịch và giờ dự kiến, không cho chọn quá khứ.
  - Nút Xóa bị khóa kèm chú thích khi không xóa được. Hộp thoại xóa cảnh báo "xóa vĩnh viễn, sự kiện cũ sẽ không xem lại được".
- **Camera:**
  - Thẻ từng camera: trạng thái (Đang chạy / Đã tắt / Mất tín hiệu / Lỗi), video đang phát, lỗi, nguồn, vùng và luật, mức độ, số giây kết thúc sự kiện, ngưỡng leo thang, hàng chờ, nhãn **🚨 n sự kiện**.
  - Nút **▶ Bật / ■ Tắt** (có xác nhận), **⟲ Khởi động lại**, **chọn tốc độ x0.5–x4**, **✎ Sửa**.
  - Form **Sửa** và **+ Thêm camera**: báo lỗi ngay trong form, không đóng form khi có lỗi.
  - Trang tự làm mới qua SSE khi camera đổi nguồn, mất tín hiệu hoặc có sự kiện.
- Tab Tải lên chỉ còn hiện **6 video gần đây**; danh sách đầy đủ nằm ở tab Thư viện.

**4. Test:** 16 test mới (15 cho admin, 1 cho tracker). **Test sửa camera ghi vào một `cameras.json` tạm**, không đụng file thật.

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/` | ✅ **131/131 passed** |
| Đặt làm video nền: video nền vừa upload thành video đang dùng; đặt lại video cũ; video sự cố → 400; video chưa `ready` → 409 | ✅ |
| Xóa: video nền đang dùng → 409; đang có lịch → 409; hủy lịch rồi xóa → **file bị xóa**, báo 1 sự kiện mất video; video đang phát → 409; **file gốc nằm ngoài `data/videos` → giữ nguyên** | ✅ |
| Sửa camera: ghi đúng các trường, **giữ polygon**, mức độ rỗng thì xóa khóa, bảng `cameras` được đồng bộ; 8 kiểu giá trị sai → 400 và **file không bị đụng** | ✅ |
| Thêm camera: ghi file, có trong bảng `cameras`; trùng mã → 409; mã sai / độ phân giải sai → 400 | ✅ |
| Bật/tắt/khởi động lại/tốc độ gọi đúng hàm; tốc độ 50 → 400; camera không tồn tại → 404; camera ảo tắt → 409 | ✅ |
| Mức độ ghi đè `LOW` cho camera → không leo thang, không popup | ✅ |

**Trên trình duyệt thật** (server thật với 3 camera; DB và `cameras.json` đã sao lưu, **sau đó đã khôi phục**, và mã kiểm tra của `cameras.json` khớp bản gốc):

| Thao tác | Kết quả |
|---|---|
| Tab Thư viện | 7 video; 3 video nền có nhãn **★ Video nền đang dùng** và nút Xóa bị khóa ✅ |
| ▶ Xem trước REC-0005 | Hộp thoại phát video, Esc để đóng ✅ |
| Phát ngay REC-0005 (CAM-02) | Thẻ video hiện **▶ Đang phát**, nút Xóa bị khóa; video nền REC-0002 không còn "đang phát" ✅ |
| Phát ngay REC-0006 khi CAM-02 đang bận | Hộp thoại **"CAM-02 đang bận tới 19:58:29 (REC-0005)"**, "Xếp sau: dự kiến phát 19:58:29 → 20:00:19" (đúng 110 giây); bấm **Hủy** thì **không tạo lịch** ✅ |
| Tab Camera | 3 thẻ đủ thông tin; CAM-02 "▶ Video sự cố REC-0005", nhãn **🚨 1 sự kiện** ✅ |
| Tắt CAM-03 | Hộp thoại xác nhận → **Đã tắt**, nút đổi thành "▶ Bật", "Khởi động lại" bị khóa; bật lại → **Đang chạy** ✅ |
| Tốc độ CAM-02 x4 | Video sự cố phát nhanh rồi về video nền REC-0002 ✅ |
| Sửa CAM-03: nhập nguồn "abc" | Báo lỗi ngay trong form, form không đóng ✅ |
| Sửa CAM-03: sửa tên, mức độ HIGH, 7 giây | **`cameras.json` được ghi đúng, polygon và luật giữ nguyên, không còn file tạm**; thẻ camera cập nhật ✅ |
| + Thêm camera "cam-04" | Thành `CAM-04` (tự viết hoa), hiện ở **cả trang quản trị lẫn trang xem camera**, trạng thái **"Mất tín hiệu – chưa có video nền"**, "Vùng: chưa vẽ" ✅ |
| Upload video nền thứ 2 cho CAM-02 | Camera tự chuyển sang REC-0008 → "Đặt làm video nền" REC-0002 → camera **chuyển lại REC-0002** → xóa REC-0008 (hộp thoại cảnh báo xóa vĩnh viễn) → **file bị xóa khỏi ổ đĩa** ✅ |

### Phát hiện và quyết định

- **"Đặt làm video nền" chỉ áp dụng cho video nền.** Nếu biến video sự cố thành video nền, camera sẽ báo vi phạm liên tục. Muốn dùng một đoạn video làm nền thì upload nó với loại "Video nền", để hệ thống quét kiểm tra xem có sạch không.
- **Xóa video chỉ xóa file nằm trong `data/videos`.** Các video gốc từ gói zip cũng nằm ở đó, nên nếu bấm xóa thì sẽ mất thật; hộp thoại có cảnh báo rõ. File ngoài thư mục này thì không bị xóa.
- Trong form sửa camera, các mục "Phát hiện / Loại vi phạm mặc định" **chỉ áp dụng cho vùng chưa có luật riêng**. Cả 3 camera hiện tại đều đã có luật cho từng vùng (Task 2), nên luật của vùng được ưu tiên. Sửa luật của từng vùng sẽ làm ở **8c** cùng với phần vẽ vùng; form có ghi chú điều này.
- Lúc test, mình dùng JavaScript để điền form và gắn file, vì công cụ không điều khiển được hộp chọn file của hệ điều hành. Các nút, hộp thoại, kiểm tra dữ liệu và việc lưu đều chạy bằng code thật của trang.

### Lưu ý

- Chưa làm (8c): vẽ vùng nguy hiểm và chọn luật cho từng vùng, bảng mức độ vi phạm (11.2), dòng thời gian theo ngày.
- DB, `cameras.json`, video và ảnh thử đều đã khôi phục hoặc xóa. Chưa commit gì. Chờ xác nhận.

---

## Phần 11 – Task 8c: Vẽ vùng nguy hiểm, bảng mức độ, dòng thời gian (21/11/2026)

### Đã làm

**1. Backend `src/api/admin.py`**
- `GET /cameras/{id}/frame?second=&recording_id=`: trả **một frame JPG ở độ phân giải gốc** của video nền (hoặc của video được chỉ định), kèm header `X-Frame-Width/Height`, `X-Recording-Id`. Camera chưa có video nền thì trả 404.
- `PUT /cameras/{id}/zones` `{frame_size, zones: [{zone_id, name, polygon, rules: [{detector, violation_type, model?, severity?}]}]}`:
  - Kiểm tra kỹ:
    - mã vùng (tự viết hoa) không trùng, có tên;
    - polygon **≥ 3 điểm**, mọi điểm **nằm trong khung**, **diện tích đủ lớn** (chặn trường hợp các điểm thẳng hàng);
    - detector và model hợp lệ, loại vi phạm phải có trong bảng mức độ, luật không trùng.
  - Ghi `cameras.json` an toàn (file tạm rồi đổi tên), gồm cả `frame_size`, rồi `reload_camera`.
- `GET /violations`, `PUT /violations/{type}`, `POST /violations` (11.2):
  - Sửa hoặc thêm loại vi phạm: tên, mức độ, ngưỡng leo thang (để trống = không leo thang), popup, âm báo `repeat`/`once`/`none`, màu `#RRGGBB`, mô tả, hình thức xử lý.
  - **Đổi mức độ** mà không gửi kèm giá trị khác thì tự lấy giá trị mặc định của mức mới theo bảng 11.2.
  - Ghi `violations.json` an toàn, gọi `upsert_violation_type` để bảng DB mà Agent đọc cũng được cập nhật, **nạp lại `ViolationPolicy`** và reload mọi camera, nên ngưỡng mới có hiệu lực ngay.

**2. Giao diện `admin.html`**: thêm 3 tab.
- **Vẽ vùng (8.5 + 11.1):**
  - Chọn camera, chọn giây cần lấy ảnh. Ảnh nền là frame gốc của video nền; các vùng cũ được vẽ đè lên, mỗi vùng một màu.
  - **Bấm** lên ảnh để thêm điểm (điểm mới **chèn vào cạnh gần nhất**), **kéo** để sửa điểm, **bấm đúp / chuột phải** để xóa điểm.
  - Tọa độ quy đổi về độ phân giải gốc (ảnh hiển thị thu nhỏ). Canvas hỗ trợ màn hình độ phân giải cao và tự vẽ lại khi đổi cỡ cửa sổ.
  - Mỗi vùng là một thẻ: mã, tên, **danh sách luật** (phát hiện Vật cản/Người, model pallet/COCO, loại vi phạm, mức độ riêng), các nút Thêm luật, Vẽ lại (xóa điểm), Xóa vùng; "+ Thêm vùng".
  - **Video khác độ phân giải** so với lúc vẽ vùng cũ → vùng cũ tự quy đổi tỉ lệ kèm cảnh báo "kiểm tra lại rồi Lưu". Ở tab Thư viện, video có cảnh báo sai độ phân giải sẽ có nút **"✎ Vẽ lại vùng"** dẫn thẳng tới đây.
  - Chưa lưu mà đổi camera, đổi tab hay đóng trang thì hỏi trước khi bỏ thay đổi.
- **Mức độ vi phạm (11.2):** bảng sửa trực tiếp từng dòng (tên, mức độ, leo thang, popup, âm báo, màu). Dòng có thay đổi được tô màu, nút Lưu chỉ bật khi có thay đổi. Đổi mức độ thì tự gợi ý giá trị theo bảng 11.2. Có nút "+ Thêm loại vi phạm".
- **Dòng thời gian (8.6):**
  - Mỗi camera một thanh ngang: **xám** = video nền, **xanh** = video sự cố, **tím** = nguồn trực tiếp, **nét đứt** = lịch chờ, **chấm đỏ** = sự kiện (nhấp nháy nếu đang diễn ra), **vạch xanh lá** = bây giờ.
  - Chọn ngày; chế độ "Quanh lúc có hoạt động" (tự chọn khoảng thời gian có dữ liệu) hoặc "Cả ngày". Thang thời gian tự chia từ 15 giây đến 3 giờ.
  - Di chuột lên đoạn hoặc chấm để xem chi tiết. **Bấm chấm đỏ** → hộp thoại **xem lại** video, tua đúng giây sự kiện bắt đầu, kèm ảnh bằng chứng.
  - Hôm nay thì tự làm mới mỗi 10 giây và mỗi khi SSE báo có sự kiện.

**3. Test:** 19 test mới. Test dùng **`cameras.json` và `violations.json` tạm**, file thật không bị đụng (mã kiểm tra trước và sau test trùng nhau).

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/` | ✅ **150/150 passed** |
| Ảnh frame: chưa đăng nhập → 401, chưa có video nền → 404; JPG 320x240 đúng video nền; chỉ định video 640x360; giây quá lớn → lấy frame cuối | ✅ |
| Lưu vùng: 2 vùng, mã tự viết hoa, model mặc định `pallet`, làm tròn tọa độ; analyzer đọc ra đúng luật | ✅ |
| Lưu vùng sai (9 trường hợp: < 3 điểm, điểm ngoài khung, trùng mã, mã sai, thiếu tên, detector sai, loại vi phạm không tồn tại, trùng luật, các điểm thẳng hàng) → 400 với lý do cụ thể, **file không bị đụng** | ✅ |
| Bảng mức độ: sửa ngưỡng / popup / âm / màu / tên → file + DB đều cập nhật, **camera dùng ngưỡng mới**; đổi sang LOW → không leo thang, không popup; 6 kiểu sai → 400; thêm loại mới (mức MEDIUM → 300s) rồi **dùng được ngay trong vùng**; trùng → 409 | ✅ |

**Trên trình duyệt thật** (server thật với 3 camera; DB, `cameras.json`, `violations.json` đã sao lưu, **sau đó khôi phục, mã kiểm tra khớp bản gốc**):

| Thao tác | Kết quả |
|---|---|
| Tab Vẽ vùng CAM-02 | Ảnh 1280x720 của REC-0002, vùng "Lối Thoát Hiểm PCCC" 4 điểm được vẽ đè ✅ |
| "+ Thêm vùng", **bấm chuột thật** 4 điểm lên sàn bên phải | Điểm rơi vào (902,431), (1200,431), (1253,700), (854,700), sai lệch ≤ 3 pixel ảnh gốc ✅ |
| **Kéo** điểm 2 | (1200,431) → (1148,491) ✅ |
| **Chuột phải** điểm 4 rồi bấm lại gần cạnh đáy | Xóa còn 3 điểm; điểm mới **chèn vào cạnh gần nhất** ✅ |
| Đặt mã `zone_khu_ban`, luật Người → `DANGER_ZONE_INTRUSION`, **Lưu** | `cameras.json` có 2 vùng (`ZONE_KHU_BAN` tự viết hoa), **vùng cũ giữ nguyên**, trang xem camera nhận 2 vùng ✅ |
| Tab Mức độ: `EMERGENCY_EXIT_OBSTRUCTION` leo thang 30 → **10**, Lưu | API trả về 10 ✅ |
| Phát REC-0005 trên CAM-02 (x2) | Log: **"LEO THANG EVT-20261121-001 sau 12s (ngưỡng 10s)"**, nghĩa là ngưỡng mới đã có hiệu lực ngay ✅ |
| Tab Dòng thời gian | 3 thanh; CAM-02 có đoạn **xanh** (video sự cố 20:11:10–20:11:42) và **chấm đỏ** 20:11:24; thang thời gian theo phút; vạch "bây giờ" ✅ |
| **Bấm chấm đỏ** | Hộp thoại "⏪ Xem lại EVT-20261121-001": REC-0005 **từ giây 26**, có thông tin và **ảnh bằng chứng** ✅ |

### Phát hiện và sửa trong lúc test

- **Hàng luật quá chật** trong thẻ vùng (ô loại vi phạm chỉ còn hiện "E"). Đã sửa: chia thành 2 dòng.
- **Dòng thời gian quá rộng** (tối thiểu 10 phút) làm đoạn video sự cố bị chấm đỏ che mất. Đã sửa: tối thiểu 2 phút, đặt dữ liệu ở giữa, thêm mốc 15 và 30 giây. Ô chọn ngày bị mờ cũng đã sửa.
- **Thêm luật "Người" cho CAM-02 làm tốn CPU hơn:** camera phải chạy thêm detector người (YOLO chạy 2 lần mỗi frame). Ở x2 cùng 3 camera thì cứ khoảng 3 frame bỏ 2–4, nên leo thang ra ở giây 12 thay vì 10. → Khi demo, chỉ thêm luật thật sự cần, hoặc để tốc độ x1.
- Khi giả lập khung trình duyệt 1280px, công cụ test quy đổi tọa độ bấm sai, nên lần đầu bấm lệch. Mình đã bỏ thay đổi đó, chuyển về cỡ thật của khung rồi làm lại. Đây là vấn đề của công cụ test, không phải lỗi của trang.

### Chưa kiểm tra trên trình duyệt

- Trường hợp **video khác độ phân giải** (tự quy đổi vùng cũ, cùng nút "Vẽ lại vùng" ở thư viện): dữ liệu hiện có không có video nào khác độ phân giải, nên mới kiểm tra phần code. Backend đã có test (cảnh báo độ phân giải ở 8a, lấy frame video 640x360).
- Vùng mới vẽ trên CAM-02 không bắt được người trong video thử: người đi qua khu bàn nhưng bàn chân không nằm trong vùng mình vẽ. Logic "một camera ra 2 sự kiện khác loại" đã được test bằng model giả ở Task 2–3.

### Lưu ý

- DB, `cameras.json`, `violations.json`, ảnh thử đều đã khôi phục hoặc xóa. Chưa commit gì. Chờ xác nhận.

---

## Phần 12 – Task 12: Dọn code cũ và quản lý lưu trữ (21/11/2026)

### Đã làm

**1. Bỏ gán cứng video trong `src/api/main.py`** (sửa đoạn cũ; trước đây đoạn này thuộc người làm Agent, giờ bạn tự làm toàn bộ dự án):
- Thêm `resolve_event_video(db, event)` trong `stream.py`, **dùng chung** cho `/events/{id}/playback`, `/api/v1/events` và chatbot. Hàm tìm video theo thứ tự: `recording_id` của sự kiện → `playback_log` → không có thì trả `None`, không đoán bừa.
- Thêm `camera_video_url(db, camera_id)`: trả video nền đang dùng của camera; nếu chưa có thì dùng `video_path` cũ.
- `get_cameras` lấy `videoUrl` từ video nền đang dùng. `get_events` lấy `videoUrl` và `seek_second` từ video thật của sự kiện.
- **`handle_chat`** cũng đổi sang dùng hai hàm trên, nên **chatbot giờ tua đúng video và đúng giây của sự kiện mới** do camera ảo tạo (lỗi đã ghi ở Task 9). Khi không có sự kiện cụ thể, chatbot dùng video nền của camera được nhắc tới.
- Kết quả: `src/` **không còn tên file video hay mã sự kiện nào bị gán cứng**. Đã có test quét toàn bộ `src/` để kiểm tra; chỉ còn các mã ví dụ trong chú thích công cụ của Agent.

**2. Mount tĩnh chỉ phục vụ đúng loại file** (`RestrictedStaticFiles`):

| Đường dẫn | Phục vụ | Trước đây |
|---|---|---|
| `/data/videos` | chỉ `*.mp4` (vẫn tua được bằng HTTP Range) | cả thư mục `data/` |
| `/storage/evidence` | chỉ `*.jpg/.jpeg/.png` | cả thư mục `storage/`, **gồm cả file DB** |
| `/storage/cctv_videos` | chỉ `*.mp4` (video preview cũ) | (như trên) |

> ⚠ **Lỗ hổng bảo mật đã vá (tài liệu chưa nêu):** trước đây ai mở `http://<máy>:8000/storage/cctv_warehouse.db` đều **tải được toàn bộ database**; `events.json` cũng bị lộ. Giờ cả hai trả về **404**.

**3. `events.json` và sự kiện mẫu**
- `db_manager._sync_from_json_files`: **chỉ nạp những sự kiện mẫu chưa có trong DB, không ghi đè nữa.** Trước đây mỗi lần khởi động đều INSERT OR REPLACE, làm mất trạng thái "đã xử lý" và mất `recording_id` vừa gắn. Sự kiện mới chỉ ghi vào DB.
- Thêm hàm `link_event_recording` (chỉ gắn khi sự kiện chưa có video) và `set_event_evidence`.
- `scripts/seed_recordings.py` thêm **bước [4]: gắn video cho 5 sự kiện mẫu** (bảng ánh xạ nằm trong script, không nằm trong `src/`). Đã chạy trên DB thật:

| Sự kiện mẫu | Video | Tua tới |
|---|---|---|
| EVT-20261019-001 (CAM-03) | REC-0007 | giây 6 |
| EVT-20261020-002 (CAM-01) | REC-0004 | giây 2 |
| EVT-20261020-003 (CAM-02) | REC-0005 | giây 25 |
| EVT-20261021-001 / 002 (CAM-02) | REC-0006 | giây 16 / 60 |

→ `/playback` của cả 5 sự kiện mẫu đều trả 200 (trước đây 404). Chạy lại script thì báo "đã gắn", không ghi đè.

**4. Thay luồng quét cũ – chỉ còn một cách tạo sự kiện**
- **Mới: `src/cv_engine/offline_scan.py` cùng `scripts/scan_recording.py`**: quét nhanh một video (không chờ theo giờ thật) bằng **chính `CameraAnalyzer` và `CameraEventTracker` của camera ảo**. Nhờ vậy có cùng vùng và luật, chống nhiễu, leo thang, mã sự kiện không trùng, ảnh bằng chứng và `recording_id`. Giờ của sự kiện bằng `--start` cộng giây video.
- `src/cv_engine/video_scanner.py` → **DEPRECATED**. Chỉ còn là lớp vỏ: `VideoScanner().scan_camera()` phát cảnh báo `DeprecationWarning` rồi gọi sang luồng mới.
- `scripts/scan_cam02_obstruction.py` → **DEPRECATED**. Chạy thì chỉ in hướng dẫn dùng script mới. Script cũ từng gán cứng ngày giờ và mã sự kiện, dùng lớp `box` mà COCO không có, và ghi đè `events.json`.
- `video_reader.py`: ghi chú "cũ"; bỏ `print`.
- Docstring trong `frame_source.py`: bỏ ví dụ có `print`.
- → **`src/cv_engine/` không còn `print(`** (đếm được 0 chỗ).
- `README.md`: đổi lệnh `python -m src.cv_engine.video_scanner` thành `seed_recordings.py` và `scan_recording.py`.

**5. Log ra file:** log của camera ảo (`cv_engine.*`), cùng `services.alert_bus`, `api.admin`, `api.stream`, được ghi vào **`storage/logs/camera.log`**. File tự xoay vòng 5MB × 5 bản và có tên luồng trong mỗi dòng. Đã thêm `storage/logs/` vào `.gitignore`. Test ghi log vào thư mục tạm, không ghi vào `storage/logs` thật.

**6. Quản lý lưu trữ (trang quản trị, tab Thư viện)**
- API `GET /api/v1/admin/storage`: dung lượng `data/videos` và `storage/evidence`; **video không dùng** (không phải video nền đang dùng, không có sự kiện, không có lịch, không đang phát hay đang xử lý); số ảnh bằng chứng cũ có thể dọn.
- API `POST /api/v1/admin/storage/cleanup-evidence {days}`: **chỉ xóa ảnh của sự kiện ĐÃ XỬ LÝ (RESOLVED) cũ hơn N ngày**. Sự kiện vẫn giữ trong DB, chỉ xóa đường dẫn ảnh.
- Giao diện: thanh dung lượng "🎞 Video … · 🖼 Ảnh bằng chứng … · ⚠ n video không dùng", bộ lọc **"Video không dùng"**, thẻ có nhãn "không dùng", nút **"Dọn ảnh bằng chứng cũ…"** (hộp thoại báo trước số ảnh và dung lượng sẽ xóa).

**7. Test:** `tests/test_task12_cleanup.py` (10 test) và 1 test lưu trữ trong `test_admin_api.py`.

### Kiểm thử

| Kiểm tra | Kết quả |
|---|---|
| `pytest tests/` | ✅ **161/161 passed** (4 cảnh báo deprecation đều đã biết: `@app.on_event`, `VideoScanner`) |
| **Tiêu chí "Xong khi":** không còn gán cứng tên file video / ngày sự kiện trong `src/` (test quét mã nguồn); không còn `print(` trong `src/cv_engine/` | ✅ |
| `/storage/cctv_warehouse.db`, `/storage/events/events.json`, `/data/videos/.gitkeep`, kiểu `../` → **404**; video → 206; ảnh → 200; trang chủ và `/admin.html` → 200 | ✅ |
| `/api/v1/cameras` dùng video nền đang dùng; `/api/v1/events` trả video và giây theo `recording_id`; sự kiện chưa gắn video → rỗng (không đoán bừa) | ✅ |
| **Chatbot** (dùng LLM giả): hỏi về `EVT-…` mới → `video_url` là video sự cố, `seek_second` 25, đúng camera; hỏi "camera 2 thế nào" → video nền CAM-02 | ✅ |
| `events.json` không ghi đè: sự kiện mẫu đã đặt RESOLVED và đã gắn video, khởi động lại vẫn giữ nguyên | ✅ |
| Quét offline 2 lần cùng một video → `EVT-…-001` rồi `EVT-…-002` (**không ghi đè**), có `recording_id`, giờ bằng `start` cộng giây, có ảnh bằng chứng | ✅ |
| Lưu trữ: đếm file và dung lượng; video không dùng chỉ ra đúng 1 video; dọn ảnh chỉ xóa ảnh của sự kiện **đã xử lý và cũ**, sự kiện vẫn còn; số ngày sai → 400 | ✅ |

**Chạy thật:**
- `seed_recordings.py` trên DB thật → gắn 5 sự kiện mẫu; chạy lại → "đã gắn". `/playback` cả 5 → 200, đúng video, đúng giây. ✅
- Server thật (3 camera) → `storage/logs/camera.log` có log khởi động camera và log alert_bus. ✅
- Trang quản trị, tab Thư viện: "🎞 Video: 7 file · 156,6 MB · 🖼 Ảnh bằng chứng: 10 file · 4,6 MB · ✓ Không có video thừa"; hộp thoại dọn ảnh báo "**1 ảnh (586 KB)** của sự kiện đã xử lý cũ hơn 30 ngày". Mình đã bấm **Hủy**, nên 10 ảnh vẫn còn nguyên. ✅
- Trang xem camera vẫn phát LIVE qua mount mới, vùng nguy hiểm được nạp, console không có lỗi. ✅

### Lưu ý

- **DB thật đã thay đổi có chủ đích:** 5 sự kiện mẫu đã được gắn `recording_id` (bằng `seed_recordings.py`). Mọi dữ liệu phát sinh khi chạy thử (lịch, `playback_log`, ảnh) đều đã khôi phục hoặc xóa. Máy khác chỉ cần chạy `seed_recordings.py` là có cùng kết quả.
- Sự kiện mẫu `EVT-20261020-003` vẫn để trạng thái `ONGOING` như dữ liệu gốc. Đây là dữ liệu mẫu cũ, camera ảo không tự chốt nó vì nó không có trong tracker. Nếu muốn, có thể đổi thành ENDED trong `events.json`.
- Video preview cũ trong `storage/cctv_videos/` (có khung đỏ vẽ sẵn) **không còn được `src/` dùng**; chỉ còn `camera.js` dùng làm dự phòng khi không gọi được backend. Có thể xóa sau.
- Chưa commit gì. Chờ xác nhận.

---

## Phần 13 – Task 6 + Task 10: Chế độ demo, kiểm thử trọn luồng, bàn giao (21/11/2026)

### Task 6 – Chế độ demo

- **"Phát ngay"**: chạy từ Task 5 và 8 (tạo lịch với `start_at` = bây giờ → video phát ngay lập tức, không phải chờ bộ hẹn giờ).
- **`scripts/play_incident.py`** (mới): phát, hẹn giờ hoặc thay thế video sự cố **không cần giao diện**, qua API quản trị của server đang chạy. Mật khẩu lấy từ `.env`.
  - `play_incident.py CAM-02 REC-0005`: phát ngay, xếp sau nếu camera đang bận.
  - `--replace`: cắt video đang phát. `--at 2026-11-21T10:30:00`: hẹn giờ. `--speed 2`: đổi tốc độ. `--list`: liệt kê video.
  - Sai mật khẩu hoặc server chưa chạy → báo lỗi rõ ràng.
- **Chế độ replay cho máy yếu** (`"detector_mode": "replay"`):
  - `src/cv_engine/replay.py` cùng `scripts/build_timelines.py`: chạy YOLO trước một lần cho mọi video, lưu kết quả theo từng giây ra `storage/timelines/<camera>.json` (đã thêm vào `.gitignore`).
  - `ReplayAnalyzer` có cùng giao diện với `CameraAnalyzer`, nên camera đọc kết quả tính sẵn theo **(video, giây)**. Thiếu dữ liệu thì coi như không có đối tượng.
  - **Timeline cũ** (vùng hoặc luật đã đổi sau khi build) → cảnh báo "chạy lại build_timelines". Camera đặt chế độ replay mà chưa có timeline → tự dùng YOLO.
  - Bật bằng `cameras.json` hoặc **trang quản trị → Camera → Sửa → "Chế độ phát hiện"**.
  - **Đo thật trên CAM-02** (REC-0005, x4): sự kiện **giống hệt live** (giây 25, leo thang ở 30 giây, dài 38 giây). CPU: **live 677% → replay 71%** của một nhân, **giảm khoảng 10 lần**. Phần còn lại là chi phí giải mã video, vẫn cần để lấy frame làm ảnh bằng chứng.
  - Build timeline cho 3 camera (7 video) mất khoảng 3 phút.
- Test: `tests/test_replay_demo.py` gồm 5 test. Có test chạy camera ảo thật ở chế độ replay; test `play_incident.py` chạy bằng subprocess với server uvicorn thật.

### Task 10 – Kiểm thử trọn luồng và bàn giao

- **`scripts/e2e_virtual_camera.py`** (mới): chạy **7 kịch bản** của tài liệu trên **server thật** (uvicorn, 3 camera, YOLO, API quản trị, SSE) và ghi kết quả ra **[`docs/TEST_REPORT_VIRTUAL_CAMERA.md`](TEST_REPORT_VIRTUAL_CAMERA.md)**.
  - **An toàn**: tự sao lưu DB và 2 file cấu hình rồi khôi phục khi chạy xong, kể cả khi lỗi. DB được khôi phục bằng API backup của SQLite. Video và ảnh thử tự xóa. Mật khẩu quản trị là mật khẩu tạm ngẫu nhiên.
- **Kết quả: 7/7 kịch bản đạt:**

| # | Kịch bản | Kết quả đo được |
|---|---|---|
| 1 | Khởi động → 3 camera phát nền, không cảnh báo | 3 × RUNNING/idle, 0 cảnh báo ✅ |
| 2 | Upload video sự cố CAM-02 "phát ngay" → đổi video, khung đỏ, popup | SOURCE_CHANGED, DETECTIONS trong vùng, EVENT_STARTED giây 25, popup + âm `repeat` ✅ |
| 3 | ≥ 30s → ESCALATED; hết video → về nền → 5s → ENDED, DB ENDED | Chuỗi `SOURCE_CHANGED → STARTED → ESCALATED → SOURCE_CHANGED → ENDED`, DB ENDED, lịch DONE ✅ |
| 4 | Upload 2 video nối tiếp → đúng thứ tự, đúng giờ dự kiến | Có cảnh báo trùng lịch; B → C → nền; **khoảng hở 0s**, C lệch giờ dự kiến 1s ✅ |
| 5 | Hẹn giờ → đúng giờ mới phát; tắt server, bật lại muộn → MISSED | Hẹn 20:54:12 → phát đúng 20:54:12 (trễ 0s, không phát sớm); tắt server qua giờ hẹn hơn 60s → **MISSED** ✅ |
| 6 | Bấm sự kiện → xem lại đúng video, đúng giây | `/playback` → đúng video upload, giây 25; tua HTTP 206; có trên dòng thời gian ✅ |
| 7 | Hỏi chatbot "cam 2 hôm nay thế nào" → Agent thấy sự kiện mới | Agent trả lời có nêu `EVT-20261121-001` ✅ (xem ghi chú về API key bên dưới) |

- **`SETUP.md`** thêm mục **6b "Camera ảo"**:
  - Lần đầu chạy `seed_recordings.py`; thêm `ENABLE_VIRTUAL_CAMERAS` và `ADMIN_PASSWORD` vào `.env`.
  - Hai trang `/` và `/admin.html`; demo bằng `play_incident.py`; chế độ replay.
  - Webcam (`0`) và RTSP giả lập bằng **MediaMTX + `ffmpeg -re -stream_loop -1 … -f rtsp`**; ffmpeg (đã có sẵn qua `imageio-ffmpeg`); vị trí file log.
  - Cập nhật bảng script (đánh dấu script cũ đã ngừng dùng), thêm 5 lỗi thường gặp mới, ghi chú cho trợ lý AI (kiến trúc camera ảo, chỗ Agent cắm vào `alert_bus`).
- **`requirements.txt`**: thêm `httpx`. Thư viện này cần cho `TestClient` và script e2e; trước đây nó chỉ tình cờ có sẵn trong `.venv`. Đã có `imageio-ffmpeg` và `pytest` từ trước.
- **`.env.example`**: có `ENABLE_VIRTUAL_CAMERAS=true` và `ADMIN_PASSWORD=` (để trống).
- `pytest tests/`: ✅ **166/166 passed**.

### Phát hiện

- **Khôi phục DB trong lúc server còn chạy trong cùng tiến trình bị lỗi trên Windows.** Lần chạy e2e đầu tiên, việc xóa `cctv_warehouse.db-wal` báo `PermissionError` vì kết nối SQLite chưa đóng. 7 kịch bản vẫn đạt, nhưng DB chưa được khôi phục. Mình đã **khôi phục tay từ bản sao lưu** (mã kiểm tra khớp 100%), rồi sửa script sang dùng API backup của SQLite. Chạy lại thì 7/7 đạt và tự khôi phục đúng.
- **`GOOGLE_API_KEY` trong `.env` của bạn không hợp lệ** (Gemini trả `API_KEY_INVALID`). Chatbot vẫn chạy nhờ **tự chuyển sang DeepSeek**, nên kịch bản 7 vẫn đạt. Nếu muốn dùng Gemini thì cần cấp key mới.
- Ảnh chụp màn hình và GIF cho PR: script e2e kiểm tra qua API và SSE nên không tự chụp được. Các bước giao diện (khung đỏ, popup, leo thang, xem lại, trang quản trị) đã được kiểm tra bằng trình duyệt thật ở Task 8, Task 9 và Task 12 (xem các phần trước). Nếu cần ảnh cho PR, bạn chụp trong lúc chạy demo `play_incident.py`.

### Việc còn lại: commit và Pull Request (chờ bạn đồng ý)

- **Sẽ commit**: toàn bộ code, test, script, tài liệu, `config/cameras.json` và `config/violations.json` (đã bổ sung luật, mức độ).
- **Không commit**:
  - `storage/cctv_warehouse.db`, vì tài liệu giao việc yêu cầu không commit DB thay đổi do chạy thử;
  - `simulation/` (không thuộc task);
  - các file đã nằm trong `.gitignore`: video, `storage/timelines/`, `storage/logs/`.
- Nhánh `feature/virtual-camera` → PR vào `main`. Máy chưa có `gh` CLI, nên PR sẽ tạo bằng nút "Create PR" của app hoặc trên GitHub.

**Nội dung PR soạn sẵn:**

> **Module camera ảo trọn luồng: quản trị → phân tích AI → hiển thị**
>
> Chuyển từ "quét cả file video một lần" sang **camera ảo chạy liên tục theo giờ thật**: video nền lặp và video sự cố hẹn giờ, YOLO 1 frame/giây, sự kiện được tạo, cập nhật, leo thang và kết thúc ngay trong lúc video chạy, đẩy realtime (SSE) sang web xem camera và trang quản trị.
>
> - Lõi: `frame_source`, `detectors` (vùng/luật), `event_tracker` (chống nhiễu, leo thang theo mức độ, mã không trùng), `alert_bus`, `camera_manager` (hàng chờ, hẹn giờ, khôi phục sau khi tắt đột ngột), `replay`, `offline_scan`.
> - API: `stream.py` (status, SSE, timeline, playback), `admin.py` (đăng nhập, upload + chuyển mã, lịch phát, thư viện, camera, vẽ vùng, mức độ, lưu trữ).
> - Web: `live.js` (LIVE, khung đỏ canvas, popup, âm báo, xem lại); `admin.html` (6 tab).
> - Dọn dẹp: bỏ gán cứng video (chatbot tua đúng sự kiện mới), **vá lỗi lộ file DB qua `/storage`**, `events.json` không ghi đè, chỉ còn một cách tạo sự kiện, log ra file.
> - Kiểm thử: 166 test tự động; 7/7 kịch bản trọn luồng (`docs/TEST_REPORT_VIRTUAL_CAMERA.md`).
> - Cài đặt: `SETUP.md` mục 6b. Tiến độ và quyết định thiết kế: `docs/PROGRESS_VIRTUAL_CAMERA.md`.

### Tùy chọn chưa làm

- **11.5** – phát hiện thiếu đồ bảo hộ (áo phản quang, mũ). Cần YOLO-World (phải tải model CLIP) hoặc model PPE, và video có công nhân.
- **11.6** – ghi chú kịch bản khi upload (cột "Mong đợi" so với "AI phát hiện").
- YOLO-World cho thùng carton (11.4 tùy chọn).
