"""
Module FrameSource (Task 1 - Camera ao):
Tra lan luot tung frame THEO DONG HO THAT, gia lap camera dang quay truc tiep.

  - Nguon FILE (.mp4): lay 1 frame moi `1 / fps_sample_rate` giay video, roi cho (sleep) cho du nhip.
      * loop=True  : het video -> phat lai tu dau (video nen), `loop_index` tang 1.
      * loop=False : het video -> dung vong lap (video su co -> CameraManager chuyen ve nen).
      * speed      : 1.0 = thoi gian thuc, 5.0 = nhanh gap 5 (demo).
      * Xu ly cham (VD YOLO > 1s/frame) -> BO QUA cac frame da tre, khong de camera chay cham dan
        so voi gio that. So frame bi bo dem trong `skipped_frames`.
  - Nguon TRUC TIEP: chuoi "rtsp://..." / "http://..." hoac so 0 (webcam):
      * 1 thread nen doc lien tuc, luon giu frame MOI NHAT (khong de bo dem OpenCV bi tre).
      * Mat ket noi -> trang thai OFFLINE, tu thu ket noi lai sau `reconnect_delay` giay, khong sap.

Moi frame tra ve `FrameData(frame, video_second, wall_time, loop_index, frame_index)`.
`stop()` dung ngay ca khi dang cho (an toan khi Ctrl+C / tat server).

Vi du:
    src = FrameSource("data/videos/cam02_idle.mp4", loop=True, speed=1.0, name="CAM-02")
    for fd in src:
        xu_ly(fd.frame, fd.video_second, fd.wall_time)
"""

from __future__ import annotations

import logging
import math
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Iterator, Optional, Union

import cv2
import numpy as np

logger = logging.getLogger("cv_engine.frame_source")

SourceType = Union[str, int]

ONLINE = "ONLINE"
OFFLINE = "OFFLINE"


class FrameSourceError(Exception):
    """Khong mo duoc nguon video (thieu file, file hong...)."""


@dataclass
class FrameData:
    frame: np.ndarray       # anh BGR, giu nguyen do phan giai goc (polygon ve theo do phan giai nay)
    video_second: float     # giay trong video (nguon file) / so giay tu luc ket noi (nguon truc tiep)
    wall_time: datetime     # gio that luc frame duoc tra ra
    loop_index: int         # lan phat thu may (0 = lan dau). Nguon truc tiep luon 0
    frame_index: int        # chi so frame trong file (nguon truc tiep: so thu tu frame doc duoc)


def is_live_source(source: SourceType) -> bool:
    """RTSP/HTTP stream hoac so webcam (0, "0", "1"...) la nguon truc tiep."""
    if isinstance(source, int):
        return True
    s = str(source).strip().lower()
    return s.isdigit() or s.startswith(("rtsp://", "rtmp://", "http://", "https://", "udp://", "tcp://"))


class FrameSource:
    def __init__(
        self,
        source: SourceType,
        fps_sample_rate: float = 1.0,
        loop: bool = True,
        speed: float = 1.0,
        name: str = "",
        reconnect_delay: float = 3.0,
        on_status: Optional[Callable[[str], None]] = None,
        live: Optional[bool] = None,
        network_timeout: float = 5.0,
    ):
        """
        :param source: duong dan file mp4, chuoi rtsp://..., hoac so webcam (0)
        :param fps_sample_rate: so frame lay moi giay video (mac dinh 1)
        :param loop: chi ap dung nguon file - phat lai khi het video
        :param speed: he so toc do phat (chi ap dung nguon file)
        :param name: ten de ghi log (VD "CAM-02")
        :param reconnect_delay: so giay cho truoc khi ket noi lai (nguon truc tiep)
        :param on_status: callback(ONLINE|OFFLINE) khi nguon truc tiep doi trang thai
        :param live: ep kieu nguon (None = tu nhan dien bang is_live_source)
        :param network_timeout: so giay toi da cho mo / doc nguon mang (rtsp/http). Mac dinh OpenCV
            cho ~30s va giu khoa FFmpeg chung -> lam treo ca cac camera khac.
        """
        if fps_sample_rate <= 0:
            raise ValueError("fps_sample_rate phai > 0")
        if speed <= 0:
            raise ValueError("speed phai > 0")
        self.source = int(source) if isinstance(source, str) and source.strip().isdigit() else source
        self.interval = 1.0 / fps_sample_rate          # khoang cach giua 2 frame lay mau (giay video)
        self.loop = loop
        self.name = name or str(source)
        self.reconnect_delay = reconnect_delay
        self.network_timeout = network_timeout
        self.on_status = on_status
        self.live = is_live_source(source) if live is None else live

        self._speed = float(speed)
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._cap: Optional[cv2.VideoCapture] = None
        self._next_frame = 0          # chi so frame ma cap.read() se tra tiep theo (nguon file)
        self._loop_start = 0.0        # moc time.monotonic() ung voi giay 0 cua lan phat hien tai
        self.loop_index = 0
        self.skipped_frames = 0
        self.finished = False
        self.state = OFFLINE

        # Thong so video (nguon file)
        self.fps = 0.0
        self.total_frames = 0
        self.width = 0
        self.height = 0
        self.duration = 0.0

        # Nguon truc tiep: frame moi nhat do thread nen doc
        self._latest: Optional[np.ndarray] = None
        self._latest_seq = 0
        self._reader: Optional[threading.Thread] = None
        self._connected_at: Optional[float] = None

        if not self.live:
            self._open_file()

    # ------------------------------------------------------------------ chung
    @property
    def speed(self) -> float:
        return self._speed

    def set_speed(self, speed: float) -> None:
        """Doi toc do khi dang phat, giu nguyen vi tri hien tai trong video."""
        if speed <= 0:
            raise ValueError("speed phai > 0")
        with self._lock:
            now = time.monotonic()
            position = (now - self._loop_start) * self._speed   # giay video da phat
            self._speed = float(speed)
            self._loop_start = now - position / self._speed
        logger.info("[%s] Doi toc do phat -> x%s", self.name, speed)

    @property
    def position(self) -> float:
        """Giay video hien tai theo dong ho (dung cho web tua toi dung cho). Nguon truc tiep: 0."""
        if self.live or self.finished:
            return 0.0
        return max(0.0, min(self.duration, (time.monotonic() - self._loop_start) * self._speed))

    def stop(self) -> None:
        """Dung nguon: vong lap __iter__ thoat ngay ca khi dang cho."""
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def close(self) -> None:
        self.stop()
        if self._reader and self._reader.is_alive() and self._reader is not threading.current_thread():
            self._reader.join(timeout=self.reconnect_delay + 2)
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def __enter__(self) -> "FrameSource":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def __iter__(self) -> Iterator[FrameData]:
        try:
            if self.live:
                yield from self._iter_live()
            else:
                yield from self._iter_file()
        finally:
            if not self.live and self._cap is not None:
                self._cap.release()
                self._cap = None

    # ---------------------------------------------------------- nguon file
    def _open_file(self) -> None:
        path = str(self.source)
        if not os.path.exists(path):
            raise FrameSourceError(f"Khong tim thay file video: {path}")
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            raise FrameSourceError(f"Khong mo duoc video: {path}")
        self.fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        self.total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        self.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.duration = self.total_frames / self.fps if self.fps else 0.0
        if self.total_frames <= 0:
            cap.release()
            raise FrameSourceError(f"Video rong hoac hong: {path}")
        self._cap = cap
        self._next_frame = 0
        self.state = ONLINE

    @property
    def _slots_per_loop(self) -> int:
        """So frame lay mau trong 1 lan phat (giay 0, 1, 2 ... cuoi cung con frame)."""
        last_frame_time = (self.total_frames - 1) / self.fps
        return int(math.floor(last_frame_time / self.interval + 1e-9)) + 1

    def _read_frame_at(self, frame_idx: int) -> Optional[np.ndarray]:
        """Doc frame thu `frame_idx`. Nhay gan: grab() (khong giai ma ra anh), nhay xa / lui: seek."""
        cap = self._cap
        gap = frame_idx - self._next_frame
        if gap < 0 or gap > 3 * self.fps:
            cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
        else:
            for _ in range(gap):
                if not cap.grab():
                    return None
        ok, frame = cap.read()
        self._next_frame = frame_idx + 1
        return frame if ok else None

    def _iter_file(self) -> Iterator[FrameData]:
        slots = self._slots_per_loop
        self._loop_start = time.monotonic()
        last_slot = -1                 # slot da tra ra gan nhat trong lan phat hien tai
        logger.info("[%s] Bat dau phat %s (%.1fs, %dx%d, %.1ffps, loop=%s, x%s)",
                    self.name, self.source, self.duration, self.width, self.height,
                    self.fps, self.loop, self._speed)

        while not self._stop.is_set():
            with self._lock:
                speed, loop_start = self._speed, self._loop_start
            now = time.monotonic()
            due = int(math.floor((now - loop_start) * speed / self.interval + 1e-9))

            if due <= last_slot:
                # Chua toi nhip frame tiep theo -> cho (stop() danh thuc ngay)
                wake_at = loop_start + (last_slot + 1) * self.interval / speed
                self._stop.wait(max(0.0, wake_at - now))
                continue

            frame = None
            if due < slots:
                frame_idx = min(self.total_frames - 1, int(round(due * self.interval * self.fps)))
                frame = self._read_frame_at(frame_idx)

            if frame is None:
                # Het video (hoac metadata so frame sai -> doc hong som hon du kien)
                used = due if due < slots else slots
                if not self.loop:
                    end_at = loop_start + used * self.interval / speed
                    self._stop.wait(max(0.0, end_at - time.monotonic()))   # phat het giay cuoi
                    self.finished = True
                    logger.info("[%s] Het video %s", self.name, self.source)
                    return
                with self._lock:
                    self._loop_start = loop_start + max(1, used) * self.interval / speed
                self.loop_index += 1
                last_slot = -1
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                self._next_frame = 0
                logger.debug("[%s] Phat lai tu dau (lan %d)", self.name, self.loop_index)
                continue

            if due > last_slot + 1:
                skipped = due - last_slot - 1
                self.skipped_frames += skipped
                logger.warning("[%s] Xu ly cham, bo qua %d frame (giay %.0f)", self.name, skipped,
                               due * self.interval)
            last_slot = due
            yield FrameData(
                frame=frame,
                video_second=round(due * self.interval, 3),
                wall_time=datetime.now(),
                loop_index=self.loop_index,
                frame_index=frame_idx,
            )

    # ---------------------------------------------------- nguon truc tiep
    def _set_state(self, state: str) -> None:
        if state == self.state:
            return
        self.state = state
        logger.log(logging.INFO if state == ONLINE else logging.WARNING,
                   "[%s] Nguon %s -> %s", self.name, self.source, state)
        if self.on_status:
            try:
                self.on_status(state)
            except Exception:  # callback loi khong duoc lam chet thread doc
                logger.exception("[%s] Loi trong callback on_status", self.name)

    def _open_live(self) -> cv2.VideoCapture:
        """Mo nguon truc tiep. Nguon mang: gioi han thoi gian mo / doc (mat mang -> bao loi sau vai giay)."""
        if isinstance(self.source, str) and "://" in self.source:
            ms = int(self.network_timeout * 1000)
            return cv2.VideoCapture(self.source, cv2.CAP_FFMPEG,
                                    [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, ms, cv2.CAP_PROP_READ_TIMEOUT_MSEC, ms])
        return cv2.VideoCapture(self.source)

    def _reader_loop(self) -> None:
        """Thread nen: doc lien tuc, chi giu frame moi nhat; mat ket noi thi thu lai."""
        while not self._stop.is_set():
            cap = self._open_live()
            if not cap.isOpened():
                cap.release()
                self._set_state(OFFLINE)
                logger.warning("[%s] Khong ket noi duoc %s, thu lai sau %ss",
                               self.name, self.source, self.reconnect_delay)
                self._stop.wait(self.reconnect_delay)
                continue
            self._cap = cap
            self.width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            self.height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            while not self._stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                with self._lock:
                    self._latest = frame
                    self._latest_seq += 1
                if self._connected_at is None:
                    self._connected_at = time.monotonic()
                self._set_state(ONLINE)
            cap.release()
            self._cap = None
            if not self._stop.is_set():
                self._set_state(OFFLINE)
                logger.warning("[%s] Mat tin hieu, thu ket noi lai sau %ss", self.name, self.reconnect_delay)
                self._stop.wait(self.reconnect_delay)

    def _iter_live(self) -> Iterator[FrameData]:
        self._reader = threading.Thread(target=self._reader_loop, name=f"reader-{self.name}", daemon=True)
        self._reader.start()
        last_seq = 0
        next_tick = time.monotonic()
        try:
            while not self._stop.is_set():
                self._stop.wait(max(0.0, next_tick - time.monotonic()))
                if self._stop.is_set():
                    break
                # Xu ly cham -> nhay toi nhip gan nhat, khong don nhip
                next_tick = max(next_tick + self.interval, time.monotonic())
                with self._lock:
                    frame, seq = self._latest, self._latest_seq
                if frame is None or seq == last_seq:
                    continue   # chua co frame moi (dang ket noi / mat tin hieu)
                last_seq = seq
                yield FrameData(
                    frame=frame,
                    video_second=round(time.monotonic() - (self._connected_at or time.monotonic()), 3),
                    wall_time=datetime.now(),
                    loop_index=0,
                    frame_index=seq,
                )
        finally:
            self.stop()
            if self._reader.is_alive():
                self._reader.join(timeout=self.reconnect_delay + 2)
