# Báo cáo kiểm thử trọn luồng – Camera ảo (Task 10)

- Chạy lúc: 2026-11-21 20:52:30, mất 191 giây
- Cách chạy: `.venv\Scripts\python.exe scripts\e2e_virtual_camera.py [--with-agent]`
- Môi trường: server thật (uvicorn) + 3 camera ảo + YOLO, CAM-02 tốc độ x4; DB và cấu hình được sao lưu trước khi chạy và khôi phục sau khi chạy.

**Kết quả: 7/7 kịch bản đạt.**

| # | Kịch bản | Kết quả | Chi tiết |
|---|---|---|---|
| 1 | Khởi động server → 3 camera phát video nền, không cảnh báo | ✅ Đạt | enabled=True, trạng thái={'CAM-01': ('RUNNING', 'idle'), 'CAM-02': ('RUNNING', 'idle'), 'CAM-03': ('RUNNING', 'idle')}, cảnh báo sự kiện=0 |
| 2 | Upload video sự cố CAM-02 'phát ngay' → đổi video, khung đỏ, EVENT_STARTED (popup) | ✅ Đạt | REC-0008/SCH-0001; SOURCE_CHANGED=True; DETECTIONS trong vùng=2; EVENT_STARTED EVT-20261121-001 giây 25 popup=True sound=repeat |
| 3 | Đợi ≥30s → ESCALATED; hết video → về nền → sau 5s ENDED, DB ENDED | ✅ Đạt | chuỗi=['SOURCE_CHANGED', 'EVENT_STARTED', 'EVENT_ESCALATED', 'SOURCE_CHANGED', 'EVENT_ENDED']; leo thang ở 31s; DB EVT-20261121-001 ENDED dài 37s, lịch DONE |
| 4 | Upload 2 video nối tiếp → phát đúng thứ tự, đúng giờ dự kiến, không về nền ở giữa | ✅ Đạt | trùng lịch busy=True; thứ tự=[('incident', 'REC-0009'), ('incident', 'REC-0010'), ('idle', 'REC-0002')]; B 20:53:10→20:53:26, C 20:53:26→20:53:31 (dự kiến 20:53:26, lệch 0s), khoảng hở 0s |
| 5 | Hẹn giờ → đúng giờ mới phát; tắt server trước giờ hẹn, bật lại muộn → MISSED | ✅ Đạt | hẹn 20:54:12: phát lúc 20:54:12 (trễ 0s, phát sớm=None); lịch SCH-0005 hẹn 20:54:27, tắt server tới 20:55:32 → MISSED |
| 6 | Bấm sự kiện vừa tạo → xem lại đúng video, đúng giây | ✅ Đạt | EVT-20261121-001 → /data/videos/CAM-02_20261121_205245.mp4 giây 25.0 (sự kiện bắt đầu giây 25); tua video HTTP 206; có trên dòng thời gian |
| 7 | Hỏi chatbot 'cam 2 hôm nay thế nào' → Agent thấy sự kiện mới | ✅ Đạt | Agent nhắc EVT-20261121-001: True; trích trả lời: '**Báo cáo tình hình CAM-02 hôm nay (2026-11-21):**\n\n⚠️ Có **02 sự kiện vi phạm** đều ở mức **CRITICAL** – Vật cản chắn lối thoát hiểm PCCC tại Tuyến Hành Lang Thoát Hiểm Tầng 1:\n\n/ Mã sự kiện / Thời gian / Kéo dài / Hiện' |

<details><summary>Nhật ký chạy</summary>

```
[20:52:30] Đã sao lưu DB + cấu hình vào C:\Users\Admin\AppData\Local\Temp\e2e_backup_94r9t_2s
[20:52:45] PASS – KB1 Khởi động server → 3 camera phát video nền, không cảnh báo: enabled=True, trạng thái={'CAM-01': ('RUNNING', 'idle'), 'CAM-02': ('RUNNING', 'idle'), 'CAM-03': ('RUNNING', 'idle')}, cảnh báo sự kiện=0
[20:52:54] PASS – KB2 Upload video sự cố CAM-02 'phát ngay' → đổi video, khung đỏ, EVENT_STARTED (popup): REC-0008/SCH-0001; SOURCE_CHANGED=True; DETECTIONS trong vùng=2; EVENT_STARTED EVT-20261121-001 giây 25 popup=True sound=repeat
[20:53:05] PASS – KB3 Đợi ≥30s → ESCALATED; hết video → về nền → sau 5s ENDED, DB ENDED: chuỗi=['SOURCE_CHANGED', 'EVENT_STARTED', 'EVENT_ESCALATED', 'SOURCE_CHANGED', 'EVENT_ENDED']; leo thang ở 31s; DB EVT-20261121-001 ENDED dài 37s, lịch DONE
[20:53:32] PASS – KB4 Upload 2 video nối tiếp → phát đúng thứ tự, đúng giờ dự kiến, không về nền ở giữa: trùng lịch busy=True; thứ tự=[('incident', 'REC-0009'), ('incident', 'REC-0010'), ('idle', 'REC-0002')]; B 20:53:10→20:53:26, C 20:53:26→20:53:31 (dự kiến 20:53:26, lệch 0s), khoảng hở 0s
[20:54:12] KB5: tắt server trước giờ hẹn, chờ qua giờ hẹn > 60s rồi bật lại…
[20:55:32] PASS – KB5 Hẹn giờ → đúng giờ mới phát; tắt server trước giờ hẹn, bật lại muộn → MISSED: hẹn 20:54:12: phát lúc 20:54:12 (trễ 0s, phát sớm=None); lịch SCH-0005 hẹn 20:54:27, tắt server tới 20:55:32 → MISSED
[20:55:33] PASS – KB6 Bấm sự kiện vừa tạo → xem lại đúng video, đúng giây: EVT-20261121-001 → /data/videos/CAM-02_20261121_205245.mp4 giây 25.0 (sự kiện bắt đầu giây 25); tua video HTTP 206; có trên dòng thời gian
[20:55:38] PASS – KB7 Hỏi chatbot 'cam 2 hôm nay thế nào' → Agent thấy sự kiện mới: Agent nhắc EVT-20261121-001: True; trích trả lời: '**Báo cáo tình hình CAM-02 hôm nay (2026-11-21):**\n\n⚠️ Có **02 sự kiện vi phạm** đều ở mức **CRITICAL** – Vật cản chắn lối thoát hiểm PCCC tại Tuyến Hành Lang Thoát Hiểm Tầng 1:\n\n| Mã sự kiện | Thời gian | Kéo dài | Hiện'
```
</details>
