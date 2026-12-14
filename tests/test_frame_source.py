"""
Test Task 1 - FrameSource (src/cv_engine/frame_source.py).
Dung video gia 6 giay / 10 fps tu tao: frame thu i co do sang = i*4 -> kiem tra lay dung frame.

Chay:  .venv\\Scripts\\python.exe -m pytest tests/test_frame_source.py -v
"""

import os
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.cv_engine.frame_source import (  # noqa: E402
    OFFLINE, ONLINE, FrameSource, FrameSourceError, is_live_source,
)

FPS, SECONDS = 10, 6


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    path = str(tmp_path_factory.mktemp("vid") / "fake.avi")
    w = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), FPS, (64, 48))
    for i in range(FPS * SECONDS):
        w.write(np.full((48, 64, 3), i * 4, np.uint8))
    w.release()
    return path


def brightness(frame) -> float:
    return float(frame.mean())


def collect(src, limit=1000, work=0.0):
    out = []
    for fd in src:
        out.append(fd)
        if work:
            time.sleep(work)
        if len(out) >= limit:
            break
    return out


def test_lay_dung_1_frame_moi_giay(video):
    src = FrameSource(video, loop=False, speed=20)
    frames = collect(src)
    assert [f.video_second for f in frames] == [0, 1, 2, 3, 4, 5]
    assert [f.frame_index for f in frames] == [0, 10, 20, 30, 40, 50]
    for f in frames:
        assert abs(brightness(f.frame) - f.frame_index * 4) < 3      # dung noi dung frame do
    assert src.finished and src.skipped_frames == 0
    assert (src.width, src.height, src.fps) == (64, 48, FPS)


def test_toc_do_speed_dung_dong_ho(video):
    t0 = time.monotonic()
    collect(FrameSource(video, loop=False, speed=10))                  # 6s video / 10 = 0.6s
    assert 0.5 <= time.monotonic() - t0 <= 1.0


def test_fps_sample_rate_2_frame_moi_giay(video):
    frames = collect(FrameSource(video, loop=False, speed=5, fps_sample_rate=2))
    assert [f.video_second for f in frames][:4] == [0, 0.5, 1.0, 1.5]
    assert len(frames) == 12


def test_loop_phat_lai_tu_dau(video):
    frames = collect(FrameSource(video, loop=True, speed=10), limit=14)
    assert [f.video_second for f in frames] == [0, 1, 2, 3, 4, 5, 0, 1, 2, 3, 4, 5, 0, 1]
    assert [f.loop_index for f in frames] == [0] * 6 + [1] * 6 + [2] * 2
    assert abs(brightness(frames[6].frame) - 0) < 3                    # quay ve dung frame dau


def test_xu_ly_cham_thi_bo_frame_khong_tre_dan(video):
    # nhip 0.1s, moi frame xu ly 0.25s -> phai bo frame, tong thoi gian van ~0.6s
    src = FrameSource(video, loop=False, speed=10)
    t0 = time.monotonic()
    frames = collect(src, work=0.25)
    elapsed = time.monotonic() - t0
    assert src.skipped_frames > 0
    assert len(frames) + src.skipped_frames == 6
    assert elapsed < 1.2
    secs = [f.video_second for f in frames]
    assert secs == sorted(secs) and secs[0] == 0


def test_stop_dung_ngay_ca_khi_dang_cho(video):
    src = FrameSource(video, loop=True, speed=0.1)                     # nhip 10s / frame
    threading.Timer(0.3, src.stop).start()
    t0 = time.monotonic()
    frames = collect(src)
    assert len(frames) == 1 and time.monotonic() - t0 < 1.5


def test_set_speed_khi_dang_phat(video):
    src = FrameSource(video, loop=False, speed=1)
    t0 = time.monotonic()
    out = []
    for fd in src:
        out.append(fd)
        if len(out) == 1:
            src.set_speed(20)                                          # con 5s video -> ~0.25s
    assert len(out) == 6 and time.monotonic() - t0 < 1.0


def test_position_theo_dong_ho(video):
    src = FrameSource(video, loop=False, speed=10)
    it = iter(src)
    next(it)
    time.sleep(0.25)
    assert 2.0 <= src.position <= 3.5                                  # ~2.5s video
    src.close()


def test_file_khong_ton_tai_bao_loi():
    with pytest.raises(FrameSourceError):
        FrameSource("data/videos/khong_co_file_nay.mp4")


def test_nhan_dien_nguon_truc_tiep():
    assert is_live_source(0) and is_live_source("0") and is_live_source("rtsp://1.2.3.4/cam")
    assert not is_live_source("data/videos/a.mp4")
    assert FrameSource("0", live=True, name="x").source == 0          # chuoi "0" -> so webcam 0


def test_nguon_truc_tiep_mat_ket_noi_khong_sap():
    states = []
    src = FrameSource("rtsp://127.0.0.1:1/khong_co", reconnect_delay=0.2, network_timeout=1,
                      on_status=states.append)
    threading.Timer(1.5, src.stop).start()
    frames = collect(src)
    assert frames == [] and src.state == OFFLINE                       # khong frame, khong exception
    src.close()


def test_nguon_truc_tiep_lay_frame_moi_nhat(video):
    # Ep doc file nhu nguon truc tiep: thread nen doc het rat nhanh -> chi tra frame MOI NHAT,
    # het file = "mat tin hieu" -> OFFLINE -> tu ket noi lai -> ONLINE
    states = []
    src = FrameSource(video, live=True, fps_sample_rate=10, reconnect_delay=0.1, on_status=states.append)
    threading.Timer(0.8, src.stop).start()
    frames = collect(src)
    assert frames, "phai nhan duoc it nhat 1 frame"
    assert ONLINE in states and OFFLINE in states and states.count(ONLINE) >= 2
    assert all(f.loop_index == 0 for f in frames)
    src.close()


REAL = PROJECT_ROOT / "data" / "videos" / "cam02_idle.mp4"


@pytest.mark.skipif(not REAL.exists(), reason="chua chay scripts/seed_recordings.py")
def test_video_that_h264_cam02():
    src = FrameSource(str(REAL), loop=False, speed=20, name="CAM-02")
    t0 = time.monotonic()
    frames = collect(src)
    assert [f.video_second for f in frames] == list(range(20))
    assert frames[0].frame.shape == (720, 1280, 3)                     # giu do phan giai goc
    assert 0.9 <= time.monotonic() - t0 <= 1.6                         # 20s / 20
