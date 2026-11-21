"""
Module alert_bus (Task 4 - Camera ao): kenh phat canh bao dung chung cho ca he thong.

    Thread camera ──publish_alert(dict)──► [hang doi] ──thread phat──► moi subscriber (SSE trinh duyet)
                                                                    └─► moi listener (code server, VD Agent)

  - publish_alert(alert): goi duoc tu THREAD CAMERA (khong async), KHONG BAO GIO chan / nem loi:
        chi dua vao hang doi roi tra ve ngay; tu gan `timestamp` (ISO gio that) neu thieu.
  - subscribe(camera_id=None, loop=None) / unsubscribe(sub): moi trinh duyet dang mo SSE = 1 subscriber,
        co hang doi rieng. 1 alert phat cho TAT CA subscriber (loc theo camera neu can).
        Subscriber cham / day hang doi -> bo tin CU NHAT, khong lam cham camera hay subscriber khac.
        Truyen `loop` (asyncio) -> nhan bang `await sub.aget()` trong endpoint async (Task 7).
  - add_listener(callback, types=None): cho code phia server dang ky nhan alert.
        >>> DAY LA CHO PHAN AGENT CAM VAO <<<  VD: add_listener(xu_ly, types={"EVENT_ESCALATED"})
        Callback chay tren thread phat rieng; callback loi / cham khong anh huong camera.

Cac loai tin (truong `type`):
  EVENT_STARTED | EVENT_UPDATED | EVENT_ESCALATED | EVENT_ENDED  (tu EventTracker - Task 3)
  SOURCE_CHANGED  : {camera_id, recording_id, url, file_path, mode: idle|incident, schedule_id, started_at, video_offset}
  DETECTIONS      : {camera_id, video_second, frame_width, frame_height, boxes: [{bbox, class_name, conf, inside_zone}]}
  CAMERA_OFFLINE / CAMERA_ONLINE : {camera_id, reason}   (11.3 - canh bao he thong, khong luu bang events)
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import queue
import threading
from collections import deque
from datetime import datetime
from typing import Any, Callable, Deque, Dict, Iterable, List, Optional, Set

logger = logging.getLogger("services.alert_bus")

EVENT_TYPES = ("EVENT_STARTED", "EVENT_UPDATED", "EVENT_ESCALATED", "EVENT_ENDED")
SYSTEM_TYPES = ("SOURCE_CHANGED", "DETECTIONS", "CAMERA_OFFLINE", "CAMERA_ONLINE")
ALL_TYPES = EVENT_TYPES + SYSTEM_TYPES

_STOP = object()


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Subscription:
    """Hang doi rieng cua 1 nguoi nghe (VD 1 tab trinh duyet mo SSE). Day -> bo tin cu nhat."""

    _ids = itertools.count(1)

    def __init__(self, camera_id: Optional[str] = None, maxsize: int = 200,
                 loop: Optional[asyncio.AbstractEventLoop] = None):
        self.id = next(self._ids)
        self.camera_id = camera_id
        self.maxsize = maxsize
        self.dropped = 0
        self._loop = loop
        self._items: Deque[Dict[str, Any]] = deque()
        self._cond = threading.Condition()
        self._async_event: Optional[asyncio.Event] = asyncio.Event() if loop else None
        self.closed = False

    def wants(self, alert: Dict[str, Any]) -> bool:
        return self.camera_id is None or alert.get("camera_id") == self.camera_id

    def _push(self, alert: Dict[str, Any]) -> None:
        """Goi tu thread phat. Khong bao gio chan."""
        with self._cond:
            if len(self._items) >= self.maxsize:
                self._items.popleft()          # bo tin cu nhat, giu tin moi
                self.dropped += 1
            self._items.append(alert)
            self._cond.notify()
        if self._loop is not None and self._async_event is not None:
            try:
                self._loop.call_soon_threadsafe(self._async_event.set)
            except RuntimeError:               # vong lap da dong (trinh duyet ngat) -> bo qua
                pass

    def get(self, timeout: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """Lay 1 tin (cho toi da `timeout` giay). Het gio -> None."""
        with self._cond:
            if not self._items and not self.closed:
                self._cond.wait(timeout)
            return self._items.popleft() if self._items else None

    async def aget(self, timeout: Optional[float] = None) -> Optional[Dict[str, Any]]:
        """Ban async cua get() - dung trong endpoint SSE. Can subscribe(loop=...)."""
        if self._async_event is None:
            raise RuntimeError("Subscription khong gan voi asyncio loop - goi subscribe(loop=...)")
        while True:
            with self._cond:
                if self._items:
                    return self._items.popleft()
                if self.closed:
                    return None
                self._async_event.clear()
            try:
                await asyncio.wait_for(self._async_event.wait(), timeout)
            except asyncio.TimeoutError:
                return None

    def drain(self) -> List[Dict[str, Any]]:
        with self._cond:
            items = list(self._items)
            self._items.clear()
            return items

    def close(self) -> None:
        with self._cond:
            self.closed = True
            self._cond.notify_all()
        if self._loop is not None and self._async_event is not None:
            try:
                self._loop.call_soon_threadsafe(self._async_event.set)
            except RuntimeError:
                pass


class AlertBus:
    def __init__(self, max_pending: int = 10000):
        self._queue: "queue.Queue[Any]" = queue.Queue(maxsize=max_pending)
        self._subs: Dict[int, Subscription] = {}
        self._listeners: List[tuple] = []
        self._lock = threading.Lock()
        self._thread: Optional[threading.Thread] = None
        self.published = 0
        self.dropped = 0

    # --------------------------------------------------------------- phat
    def publish_alert(self, alert: Dict[str, Any]) -> None:
        """Dua alert vao hang doi roi tra ve ngay. Khong bao gio nem loi ra thread camera."""
        try:
            if not isinstance(alert, dict) or not alert.get("type"):
                logger.error("Bo qua alert khong hop le: %r", alert)
                return
            msg = dict(alert)                      # ban sao: camera sua dict goc cung khong anh huong
            msg.setdefault("timestamp", _now_iso())
            self._ensure_thread()
            self._queue.put_nowait(msg)
            self.published += 1
        except queue.Full:
            self.dropped += 1
            logger.warning("Hang doi alert day, bo tin %s", alert.get("type"))
        except Exception:
            logger.exception("Loi publish_alert (da bo qua)")

    def _ensure_thread(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        with self._lock:
            if self._thread is None or not self._thread.is_alive():
                self._thread = threading.Thread(target=self._run, name="alert-bus", daemon=True)
                self._thread.start()

    def _run(self) -> None:
        while True:
            msg = self._queue.get()
            if msg is _STOP:
                return
            if isinstance(msg, threading.Event):   # moc flush(): moi tin truoc no da phat xong
                msg.set()
                continue
            with self._lock:
                subs = list(self._subs.values())
                listeners = list(self._listeners)
            for sub in subs:
                if sub.wants(msg):
                    sub._push(msg)
            for callback, types in listeners:
                if types is None or msg["type"] in types:
                    try:
                        callback(msg)
                    except Exception:
                        logger.exception("Listener %r loi khi xu ly %s", callback, msg["type"])

    def flush(self, timeout: float = 5.0) -> bool:
        """Cho tat ca tin da publish duoc phat xong (dung trong test / truoc khi tat)."""
        done = threading.Event()
        self._ensure_thread()
        try:
            self._queue.put(done, timeout=timeout)   # moc noi bo, khong toi subscriber / listener
        except queue.Full:
            return False
        return done.wait(timeout)

    def shutdown(self, timeout: float = 2.0) -> None:
        """Dung thread phat (goi khi tat server). Dong moi subscriber de SSE ket thuc."""
        if self._thread is not None and self._thread.is_alive():
            try:
                self._queue.put(_STOP, timeout=timeout)
            except queue.Full:
                pass
            self._thread.join(timeout)
        with self._lock:
            subs = list(self._subs.values())
            self._subs.clear()
        for s in subs:
            s.close()

    # ----------------------------------------------------- subscriber/listener
    def subscribe(self, camera_id: Optional[str] = None, maxsize: int = 200,
                  loop: Optional[asyncio.AbstractEventLoop] = None) -> Subscription:
        sub = Subscription(camera_id, maxsize, loop)
        with self._lock:
            self._subs[sub.id] = sub
        logger.info("Subscriber #%d dang ky (camera=%s), tong %d", sub.id, camera_id or "tat ca", len(self._subs))
        return sub

    def unsubscribe(self, sub: Subscription) -> None:
        with self._lock:
            self._subs.pop(sub.id, None)
        sub.close()
        logger.info("Subscriber #%d huy dang ky", sub.id)

    def add_listener(self, callback: Callable[[Dict[str, Any]], None],
                     types: Optional[Iterable[str]] = None) -> Callable[[Dict[str, Any]], None]:
        """Dang ky ham nhan alert (chay tren thread phat). `types` = chi nhan cac loai nay."""
        with self._lock:
            self._listeners.append((callback, set(types) if types else None))
        return callback

    def remove_listener(self, callback: Callable[[Dict[str, Any]], None]) -> None:
        with self._lock:
            self._listeners = [l for l in self._listeners if l[0] is not callback]

    @property
    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subs)


# ================================================================ tao tin chuan
def source_changed(camera_id: str, recording_id: Optional[str], file_path: Optional[str], mode: str,
                   schedule_id: Optional[str] = None, started_at: Optional[str] = None,
                   video_offset: float = 0) -> Dict[str, Any]:
    """Tin camera doi video dang phat -> web xem doi src <video> theo."""
    path = (file_path or "").replace("\\", "/").lstrip("/")
    return {
        "type": "SOURCE_CHANGED", "camera_id": camera_id, "recording_id": recording_id,
        "file_path": path or None, "url": f"/{path}" if path else None, "mode": mode,
        "schedule_id": schedule_id, "started_at": started_at or _now_iso(), "video_offset": video_offset,
    }


def camera_status(camera_id: str, online: bool, reason: str = "") -> Dict[str, Any]:
    """11.3 - canh bao he thong (mat / co lai tin hieu). Khong luu vao bang events."""
    return {"type": "CAMERA_ONLINE" if online else "CAMERA_OFFLINE", "camera_id": camera_id, "reason": reason}


class DetectionsThrottle:
    """Quyet dinh khi nao gui DETECTIONS cho 1 camera: khi CO doi tuong, va 1 tin rong ngay khi VUA HET
    (de web xoa khung). Khong co gi lien tiep -> im lang."""

    def __init__(self, camera_id: str):
        self.camera_id = camera_id
        self._had_boxes = False

    def make(self, boxes: List[Dict[str, Any]], video_second: float, frame_width: int,
             frame_height: int) -> Optional[Dict[str, Any]]:
        if not boxes and not self._had_boxes:
            return None
        self._had_boxes = bool(boxes)
        return {
            "type": "DETECTIONS", "camera_id": self.camera_id, "video_second": video_second,
            "frame_width": frame_width, "frame_height": frame_height,
            "boxes": [{"bbox": b["bbox"], "class_name": b["class_name"], "conf": b["conf"],
                       "inside_zone": b.get("inside_zone", False)} for b in boxes],
        }


# ============================================================ bus dung chung
_default_bus = AlertBus()


def get_bus() -> AlertBus:
    return _default_bus


def publish_alert(alert: Dict[str, Any]) -> None:
    _default_bus.publish_alert(alert)


def subscribe(camera_id: Optional[str] = None, maxsize: int = 200,
              loop: Optional[asyncio.AbstractEventLoop] = None) -> Subscription:
    return _default_bus.subscribe(camera_id, maxsize, loop)


def unsubscribe(sub: Subscription) -> None:
    _default_bus.unsubscribe(sub)


def add_listener(callback: Callable[[Dict[str, Any]], None],
                 types: Optional[Iterable[str]] = None) -> Callable[[Dict[str, Any]], None]:
    return _default_bus.add_listener(callback, types)


def remove_listener(callback: Callable[[Dict[str, Any]], None]) -> None:
    _default_bus.remove_listener(callback)
