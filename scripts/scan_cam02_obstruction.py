"""
DEPRECATED (Task 12 - camera ao): script quet vat can CAM-02 cu.

Script cu gan cung ngay gio (2026-10-20 10:30, 2026-10-21 14:15) va ma su kien (EVT-20261020-003...), dung
danh sach vat can co lop "box" (YOLO COCO khong co lop nay) va ghi de events.json. Da duoc thay bang:

  - Camera ao (tu dong, theo gio that): bat ENABLE_VIRTUAL_CAMERAS=true, web quan tri /admin.html
  - Quet nhanh video CAM-02 de nap su kien (cung detector + tracker cua camera ao):
        python scripts/scan_recording.py --camera CAM-02 --start 2026-10-20T10:30:00

Cac su kien mau cu van con trong DB (nap tu storage/events/events.json) va da duoc gan video bang
scripts/seed_recordings.py.
"""

import sys

if __name__ == "__main__":
    sys.exit(__doc__)
