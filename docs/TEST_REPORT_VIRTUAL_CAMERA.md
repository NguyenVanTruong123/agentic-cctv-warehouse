# Báo cáo kiểm thử trọn luồng – Camera ảo (Task 10)

- Chạy lúc: 2026-12-14 16:52:49, mất 174 giây
- Cách chạy: `.venv\Scripts\python.exe scripts\e2e_virtual_camera.py [--with-agent]`
- Môi trường: server thật (uvicorn) + 3 camera ảo + YOLO, CAM-02 tốc độ x4; DB và cấu hình được sao lưu trước khi chạy và khôi phục sau khi chạy.

**Kết quả: 6/6 kịch bản đạt.**

| # | Kịch bản | Kết quả | Chi tiết |
|---|---|---|---|
| 1 | Khởi động server → 3 camera phát video nền, không cảnh báo | ✅ Đạt | enabled=True, trạng thái={'CAM-01': ('RUNNING', 'idle'), 'CAM-02': ('RUNNING', 'idle'), 'CAM-03': ('RUNNING', 'idle'), 'CAM-04': ('RUNNING', 'idle')}, cảnh báo sự kiện=0 |
| 2 | Upload video sự cố CAM-02 'phát ngay' → đổi video, khung đỏ, EVENT_STARTED (popup) | ✅ Đạt | REC-0010/SCH-0008; SOURCE_CHANGED=True; DETECTIONS trong vùng=3; EVENT_STARTED EVT-20261214-008 giây 25 popup=True sound=repeat |
| 3 | Đợi ≥30s → ESCALATED; hết video → về nền → sau 5s ENDED, DB ENDED | ✅ Đạt | chuỗi=['SOURCE_CHANGED', 'EVENT_STARTED', 'EVENT_ESCALATED', 'SOURCE_CHANGED', 'EVENT_ENDED']; leo thang ở 30s; DB EVT-20261214-008 ENDED dài 38s, lịch DONE |
| 4 | Upload 2 video nối tiếp → phát đúng thứ tự, đúng giờ dự kiến, không về nền ở giữa | ✅ Đạt | trùng lịch busy=True; thứ tự=[('incident', 'REC-0011'), ('incident', 'REC-0012'), ('idle', 'REC-0002')]; B 16:53:20→16:53:36, C 16:53:36→16:53:41 (dự kiến 16:53:36, lệch 0s), khoảng hở 0s |
| 5 | Hẹn giờ → đúng giờ mới phát; tắt server trước giờ hẹn, bật lại muộn → MISSED | ✅ Đạt | hẹn 16:54:22: phát lúc 16:54:22 (trễ 0s, phát sớm=None); lịch SCH-0012 hẹn 16:54:37, tắt server tới 16:55:42 → MISSED |
| 6 | Bấm sự kiện vừa tạo → xem lại đúng video, đúng giây | ✅ Đạt | EVT-20261214-008 → /data/videos/CAM-02_20261214_165301.mp4 giây 25.0 (sự kiện bắt đầu giây 25); tua video HTTP 206; có trên dòng thời gian |
| 7 | Hỏi chatbot 'cam 2 hôm nay thế nào' → Agent thấy sự kiện mới | ⏭ Bỏ qua | bỏ qua (chạy lại với --with-agent để gọi LLM thật) |

<details><summary>Nhật ký chạy</summary>

```
[16:52:49] Đã sao lưu DB + cấu hình vào %TEMP%\e2e_backup_hf_qizid
[16:53:01] PASS – KB1 Khởi động server → 3 camera phát video nền, không cảnh báo: enabled=True, trạng thái={'CAM-01': ('RUNNING', 'idle'), 'CAM-02': ('RUNNING', 'idle'), 'CAM-03': ('RUNNING', 'idle'), 'CAM-04': ('RUNNING', 'idle')}, cảnh báo sự kiện=0
[16:53:09] PASS – KB2 Upload video sự cố CAM-02 'phát ngay' → đổi video, khung đỏ, EVENT_STARTED (popup): REC-0010/SCH-0008; SOURCE_CHANGED=True; DETECTIONS trong vùng=3; EVENT_STARTED EVT-20261214-008 giây 25 popup=True sound=repeat
[16:53:19] PASS – KB3 Đợi ≥30s → ESCALATED; hết video → về nền → sau 5s ENDED, DB ENDED: chuỗi=['SOURCE_CHANGED', 'EVENT_STARTED', 'EVENT_ESCALATED', 'SOURCE_CHANGED', 'EVENT_ENDED']; leo thang ở 30s; DB EVT-20261214-008 ENDED dài 38s, lịch DONE
[16:53:42] PASS – KB4 Upload 2 video nối tiếp → phát đúng thứ tự, đúng giờ dự kiến, không về nền ở giữa: trùng lịch busy=True; thứ tự=[('incident', 'REC-0011'), ('incident', 'REC-0012'), ('idle', 'REC-0002')]; B 16:53:20→16:53:36, C 16:53:36→16:53:41 (dự kiến 16:53:36, lệch 0s), khoảng hở 0s
[16:54:22] KB5: tắt server trước giờ hẹn, chờ qua giờ hẹn > 60s rồi bật lại…
[16:55:42] PASS – KB5 Hẹn giờ → đúng giờ mới phát; tắt server trước giờ hẹn, bật lại muộn → MISSED: hẹn 16:54:22: phát lúc 16:54:22 (trễ 0s, phát sớm=None); lịch SCH-0012 hẹn 16:54:37, tắt server tới 16:55:42 → MISSED
[16:55:42] PASS – KB6 Bấm sự kiện vừa tạo → xem lại đúng video, đúng giây: EVT-20261214-008 → /data/videos/CAM-02_20261214_165301.mp4 giây 25.0 (sự kiện bắt đầu giây 25); tua video HTTP 206; có trên dòng thời gian
```
</details>
