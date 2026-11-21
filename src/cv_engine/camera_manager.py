"""
Module camera_manager (Task 5 - Camera ao): quan ly cac camera ao, video nen & lich phat.

  - Moi camera chay trong 1 THREAD rieng:  FrameSource -> CameraAnalyzer -> CameraEventTracker -> alert_bus
  - Mac dinh phat VIDEO NEN (get_idle_recording) lap vo han. Chua co video nen -> NO_SIGNAL (khong loi).
    Camera co `source` (rtsp://... / 0) -> doc nguon truc tiep thay cho video nen.
  - play_incident(): chuyen sang VIDEO SU CO (phat 1 lan); het video -> phat video ke tiep trong hang
    cho (NOI TIEP, khong ve nen o giua); het hang cho -> ve video nen.
    Tracker GIU NGUYEN trang thai khi doi nguon (ve nen sach -> sau gap_seconds su kien tu ENDED).
  - BO HEN GIO: 1 thread chung, moi ~1 giay doc get_due_schedules(now) -> dua vao hang cho cua camera.
    Hang cho nam o day (phia camera ao), web quan tri chi ghi lich vao DB -> chen lich bat ky luc nao,
    khong can khoi dong lai server. Moi camera chi phat 1 video tai 1 thoi diem; camera khac nhau doc lap.
  - Khoi dong server: lich PLAYING sot lai -> INTERRUPTED, dong playback_log dang mo, lich PENDING qua
    gio > 60s -> MISSED (khong tu phat), su kien camera ao con treo ONGOING -> ENDED.
  - Moi lan doi nguon: ghi playback_log + phat SOURCE_CHANGED. Mat / co lai tin hieu: CAMERA_OFFLINE / ONLINE (11.3).
  - 1 camera loi (thieu file, mat RTSP, loi xu ly) KHONG lam dung camera khac.

Ham dieu khien (trang quan tri - Task 8 goi):
  start / stop / restart(camera_id), play_incident(camera_id, recording_id, schedule_id=None, mode="queue"|"replace"),
  cancel_incident(camera_id), cancel_schedule(schedule_id), get_queue(camera_id), reload_camera(camera_id),
  set_speed(camera_id, x), status(), start_all(), stop_all()

Bat/tat bang bien moi truong ENABLE_VIRTUAL_CAMERAS=true|false (file .env).
"""

from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Deque, Dict, List, Optional, Set

import numpy as np

from src.cv_engine.detectors import CameraAnalyzer, load_cameras_config
from src.cv_engine.event_tracker import CameraEventTracker, ViolationPolicy
from src.cv_engine.frame_source import ONLINE, FrameSource, FrameSourceError
from src.services import alert_bus

logger = logging.getLogger("cv_engine.camera_manager")

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

RUNNING, STOPPED, NO_SIGNAL, ERROR = "RUNNING", "STOPPED", "NO_SIGNAL", "ERROR"
IDLE, INCIDENT = "idle", "incident"
LIVE_RECORDING = "LIVE"          # recording_id ghi vao playback_log khi doc nguon truc tiep
MISSED_AFTER_SECONDS = 60
RETRY_SECONDS = 5


def virtual_cameras_enabled() -> bool:
    """Doc ENABLE_VIRTUAL_CAMERAS tu moi truong / file .env (mac dinh: tat)."""
    try:
        from dotenv import load_dotenv
        load_dotenv(PROJECT_ROOT / ".env")
    except ImportError:
        pass
    return os.getenv("ENABLE_VIRTUAL_CAMERAS", "false").strip().lower() in ("1", "true", "yes", "on")


def _iso(dt: Optional[datetime] = None) -> str:
    return (dt or datetime.now()).isoformat(timespec="seconds")


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(str(value).replace(" ", "T"))


# ============================================================== 1 camera
class CameraWorker:
    """Thread cua 1 camera: chon nguon (su co trong hang cho / video nen) -> doc frame -> phan tich."""

    def __init__(self, manager: "CameraManager", cfg: Dict[str, Any]):
        self.m = manager
        self.cfg = cfg
        self.camera_id: str = cfg["camera_id"]
        self.state = STOPPED
        self.mode: Optional[str] = None
        self.current: Dict[str, Any] = {}
        self.source: Optional[FrameSource] = None
        self.video_second = 0.0
        self.speed = manager.default_speed
        self.online: Optional[bool] = None
        self.last_error = ""

        self._queue: Deque[Dict[str, Any]] = deque()
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._interrupt = threading.Event()   # cat ngang nguon dang phat (replace / cancel / co lich moi khi dang nen)
        self._wake = threading.Event()        # danh thuc khi dang NO_SIGNAL / cho thu lai
        self._reload = threading.Event()
        self.thread: Optional[threading.Thread] = None
        self._build_pipeline()

    # ----------------------------------------------------------- khoi tao
    def _build_pipeline(self) -> None:
        self.m.sync_camera_row(self.cfg)
        self.analyzer = self.m.analyzer_factory(self.cfg)
        self.tracker = CameraEventTracker(self.analyzer, self.cfg, db=self.m.db, policy=self.m.policy,
                                          evidence_dir=self.m.evidence_dir, publisher=self.m.publish)
        self.throttle = alert_bus.DetectionsThrottle(self.camera_id)

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive() and not self._stop.is_set()

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._interrupt.clear()
        self.thread = threading.Thread(target=self._run, name=f"camera-{self.camera_id}", daemon=True)
        self.thread.start()

    def signal_stop(self) -> None:
        self._stop.set()
        self._wake.set()
        self._interrupt.set()
        src = self.source
        if src is not None:
            src.stop()

    def join(self, timeout: float) -> bool:
        if self.thread is not None:
            self.thread.join(timeout)
            return not self.thread.is_alive()
        return True

    # -------------------------------------------------------- hang cho
    def enqueue(self, item: Dict[str, Any], front: bool = False) -> None:
        with self._lock:
            (self._queue.appendleft if front else self._queue.append)(item)
            is_idle = self.mode != INCIDENT
        if is_idle:
            self._cut_current()          # dang phat nen -> chuyen sang su co ngay
        self._wake.set()

    def remove(self, schedule_id: str) -> bool:
        with self._lock:
            for item in list(self._queue):
                if item["schedule_id"] == schedule_id:
                    self._queue.remove(item)
                    return True
        return False

    def queue_items(self) -> List[Dict[str, Any]]:
        with self._lock:
            return list(self._queue)

    def clear_queue(self) -> List[Dict[str, Any]]:
        with self._lock:
            items = list(self._queue)
            self._queue.clear()
            return items

    def _pop(self) -> Optional[Dict[str, Any]]:
        with self._lock:
            return self._queue.popleft() if self._queue else None

    def _cut_current(self) -> None:
        self._interrupt.set()
        src = self.source
        if src is not None:
            src.stop()

    def cancel_current_incident(self) -> bool:
        if self.mode != INCIDENT:
            return False
        self._cut_current()
        return True

    def request_reload(self) -> None:
        self._reload.set()
        self._wake.set()

    def set_speed(self, speed: float) -> None:
        self.speed = float(speed)
        src = self.source
        if src is not None and not src.live:
            src.set_speed(self.speed)

    # ---------------------------------------------------------- trang thai
    def _set_online(self, online: bool, reason: str = "") -> None:
        """Phat CAMERA_OFFLINE / CAMERA_ONLINE (11.3) khi trang thai tin hieu thay doi."""
        previous, self.online = self.online, online
        if previous == online or (previous is None and online):
            return                        # khong doi / lan dau co tin hieu -> khong can bao
        if not online:
            self.last_error = reason
            logger.warning("[%s] MAT TIN HIEU: %s", self.camera_id, reason)
        else:
            logger.info("[%s] Co lai tin hieu", self.camera_id)
        self.m.publish(alert_bus.camera_status(self.camera_id, online, reason))

    # ------------------------------------------------------------ vong lap
    def _run(self) -> None:
        logger.info("[%s] Bat dau thread camera", self.camera_id)
        self._warmup()
        try:
            while not self._stop.is_set():
                if self._reload.is_set():
                    self._apply_reload()
                item = self._pop()
                try:
                    if item is not None:
                        self._play_incident(item)
                    else:
                        self._play_idle()
                except Exception as e:  # loi bat ngo: camera nay bao loi, thu lai, khong anh huong camera khac
                    logger.exception("[%s] Loi thread camera", self.camera_id)
                    self.state = ERROR
                    self._set_online(False, f"lỗi xử lý: {e}")
                    self._stop.wait(RETRY_SECONDS)
        finally:
            try:
                self.tracker.close("camera dừng")
            except Exception:
                logger.exception("[%s] Loi chot su kien khi dung", self.camera_id)
            with self._lock:
                self.state, self.mode, self.current, self.source = STOPPED, None, {}, None
            logger.info("[%s] Da dung thread camera", self.camera_id)

    def _warmup(self) -> None:
        """Chay thu model 1 lan truoc khi phat -> khong mat may giay dau vi model khoi dong cham."""
        size = self.cfg.get("frame_size") or [640, 360]
        try:
            self.analyzer.analyze(np.zeros((size[1], size[0], 3), np.uint8))
        except Exception:
            logger.exception("[%s] Loi khoi dong model", self.camera_id)

    def _apply_reload(self) -> None:
        self._reload.clear()
        cfg = self.m.camera_config(self.camera_id)
        if cfg is None:
            logger.warning("[%s] reload: khong con trong cameras.json, giu cau hinh cu", self.camera_id)
            return
        try:
            self.tracker.close("cập nhật cấu hình camera")
            self.cfg = cfg
            self._build_pipeline()
            self._warmup()
            logger.info("[%s] Da nap lai cau hinh", self.camera_id)
        except Exception:
            logger.exception("[%s] Loi nap lai cau hinh", self.camera_id)

    def _wait_retry(self) -> None:
        self._wake.wait(RETRY_SECONDS)
        self._wake.clear()

    def _play_idle(self) -> None:
        fps = self.cfg.get("fps_sample_rate", 1)
        live = self.cfg.get("source")
        if live not in (None, ""):
            src = FrameSource(live, fps_sample_rate=fps, live=True, name=self.camera_id,
                              on_status=lambda s: self._set_online(s == ONLINE, "mất tín hiệu nguồn trực tiếp"))
            self._run_source(src, None, None, IDLE, None)
            return
        rec = self.m.db.get_idle_recording(self.camera_id)
        if not rec:
            with self._lock:
                self.state, self.mode, self.current = NO_SIGNAL, None, {}
            self._set_online(False, "chưa có video nền")
            self._wait_retry()
            return
        try:
            src = FrameSource(self.m.abs_path(rec["file_path"]), fps_sample_rate=fps, loop=True,
                              speed=self.speed, name=self.camera_id)
        except FrameSourceError as e:
            with self._lock:
                self.state, self.mode, self.current = NO_SIGNAL, None, {}
            self._set_online(False, f"video nền lỗi: {e}")
            self._wait_retry()
            return
        self._run_source(src, rec["recording_id"], rec["file_path"], IDLE, None)

    def _play_incident(self, item: Dict[str, Any]) -> None:
        sid = item["schedule_id"]
        try:
            src = FrameSource(self.m.abs_path(item["file_path"]), fps_sample_rate=self.cfg.get("fps_sample_rate", 1),
                              loop=False, speed=self.speed, name=self.camera_id)
        except FrameSourceError as e:
            logger.error("[%s] Khong phat duoc %s (%s): %s", self.camera_id, item["recording_id"], sid, e)
            self.m.db.update_schedule_status(sid, "INTERRUPTED", ended_at=_iso())
            self.m.forget(sid)
            return
        self.m.db.update_schedule_status(sid, "PLAYING", started_at=_iso())
        reason = self._run_source(src, item["recording_id"], item["file_path"], INCIDENT, sid)
        status = "DONE" if reason == "finished" else "INTERRUPTED"
        self.m.db.update_schedule_status(sid, status, ended_at=_iso())
        self.m.forget(sid)
        logger.info("[%s] Lich %s (%s) -> %s", self.camera_id, sid, item["recording_id"], status)

    def _run_source(self, src: FrameSource, recording_id: Optional[str], file_path: Optional[str],
                    mode: str, schedule_id: Optional[str]) -> str:
        """Phat 1 nguon toi khi het / bi cat / camera dung. Tra 'finished' | 'interrupted' | 'stopped' | 'ended'."""
        self._interrupt.clear()
        if mode == IDLE and self.queue_items():   # co lich chen vao dung luc vua chon nen
            src.close()
            return "interrupted"
        started = datetime.now()
        with self._lock:
            self.source, self.mode, self.state = src, mode, RUNNING
            self.current = {"recording_id": recording_id, "file_path": file_path, "schedule_id": schedule_id,
                            "started_at": _iso(started), "live": src.live}
            self.video_second = 0.0
        if self._stop.is_set():
            src.close()
            return "stopped"
        playback_id = self.m.db.start_playback(self.camera_id, recording_id or LIVE_RECORDING, schedule_id, started)
        self.m.publish(alert_bus.source_changed(self.camera_id, recording_id, file_path, mode, schedule_id, _iso(started)))
        if not src.live:
            self._set_online(True)
        logger.info("[%s] Phat %s %s %s", self.camera_id, mode, recording_id or src.source, schedule_id or "")
        event_recording = recording_id if not src.live else None
        try:
            for fd in src:
                if self._stop.is_set() or self._interrupt.is_set():
                    break
                if self._reload.is_set():
                    self._apply_reload()
                    if mode == IDLE:              # video nen co the da doi -> chon lai nguon
                        self._interrupt.set()
                        break
                self._process(fd, event_recording)
        finally:
            src.close()
            self.m.db.end_playback(playback_id)
            with self._lock:
                self.source = None
        if self._stop.is_set():
            return "stopped"
        if self._interrupt.is_set():
            self._interrupt.clear()
            return "interrupted"
        return "finished" if src.finished else "ended"

    def _process(self, fd, recording_id: Optional[str]) -> None:
        self.video_second = fd.video_second
        try:
            if getattr(self.analyzer, "replay", False):        # che do replay: tra ket qua tinh san theo video + giay
                analysis = self.analyzer.analyze_at(fd.frame, recording_id, fd.video_second)
            else:
                analysis = self.analyzer.analyze(fd.frame)
            det = self.throttle.make(analysis.boxes, fd.video_second, analysis.frame_width, analysis.frame_height)
            if det:
                self.m.publish(det)
            self.tracker.process(analysis, fd.frame, fd.video_second, fd.wall_time, recording_id)
        except Exception:
            logger.exception("[%s] Loi phan tich frame giay %s (bo qua frame)", self.camera_id, fd.video_second)

    # -------------------------------------------------------------- status
    def snapshot(self) -> Dict[str, Any]:
        with self._lock:
            src, cur = self.source, dict(self.current)
            state = self.state if (self.running or self.state != RUNNING) else STOPPED
            data = {
                "camera_id": self.camera_id,
                "name": self.cfg.get("name", self.camera_id),
                "state": state,
                "mode": self.mode,
                "recording_id": cur.get("recording_id"),
                "schedule_id": cur.get("schedule_id"),
                "file_path": cur.get("file_path"),
                "url": f"/{cur['file_path']}" if cur.get("file_path") else None,
                "started_at": cur.get("started_at"),
                "video_second": self.video_second,
                "position": round(src.position, 2) if src is not None else 0.0,
                "duration": round(src.duration, 2) if src is not None and not src.live else None,
                "loop_index": src.loop_index if src is not None else 0,
                "speed": self.speed,
                "online": self.online,
                "last_error": self.last_error if self.online is False else "",
            }
        ids = self.tracker.ongoing_event_ids()
        data["ongoing_event_ids"] = ids
        data["ongoing_event_id"] = ids[0] if ids else None
        return data


# ============================================================ quan ly chung
class CameraManager:
    def __init__(
        self,
        db=None,
        config_path: str = "config/cameras.json",
        cameras: Optional[List[Dict[str, Any]]] = None,
        analyzer_factory: Optional[Callable[[Dict[str, Any]], CameraAnalyzer]] = None,
        publisher: Optional[Callable[[Dict[str, Any]], None]] = None,
        policy: Optional[ViolationPolicy] = None,
        evidence_dir: str = "storage/evidence",
        tick: float = 1.0,
        default_speed: float = 1.0,
        missed_after: float = MISSED_AFTER_SECONDS,
    ):
        """Moi tham so deu co mac dinh dung cho server; test truyen DB tam / cau hinh / detector gia."""
        self._db = db
        self.config_path = config_path
        self._cameras_override = cameras
        if analyzer_factory is None:
            from src.cv_engine.replay import make_analyzer   # 'live' (YOLO) hoac 'replay' (timeline tinh san)
            analyzer_factory = make_analyzer
        self.analyzer_factory = analyzer_factory
        self.publish = publisher if publisher is not None else alert_bus.publish_alert
        self._policy = policy
        self.evidence_dir = evidence_dir
        self.tick = tick
        self.default_speed = default_speed
        self.missed_after = missed_after

        self.workers: Dict[str, CameraWorker] = {}
        self._known: Set[str] = set()         # lich da dua vao hang cho / dang phat
        self._lock = threading.RLock()
        self._sched_stop = threading.Event()
        self._sched_thread: Optional[threading.Thread] = None
        self._warned: Set[str] = set()
        self.started = False

    # ----------------------------------------------------------- tien ich
    @property
    def db(self):
        if self._db is None:
            from src.database.db_manager import db_manager
            self._db = db_manager
        return self._db

    @property
    def policy(self) -> ViolationPolicy:
        if self._policy is None:
            self._policy = ViolationPolicy()
        return self._policy

    @staticmethod
    def abs_path(path: str) -> str:
        return path if os.path.isabs(path) else str(PROJECT_ROOT / path)

    def camera_configs(self) -> List[Dict[str, Any]]:
        if self._cameras_override is not None:
            return self._cameras_override
        return load_cameras_config(self.config_path)

    def camera_config(self, camera_id: str) -> Optional[Dict[str, Any]]:
        return next((c for c in self.camera_configs() if c["camera_id"] == camera_id), None)

    def _worker(self, camera_id: str) -> CameraWorker:
        w = self.workers.get(camera_id)
        if w is None:
            raise KeyError(f"Khong co camera {camera_id}")
        return w

    def sync_camera_row(self, cfg: Dict[str, Any]) -> None:
        """Dam bao camera co trong bang `cameras` (bang events co khoa ngoai toi camera_id) -
        VD camera moi them tu trang quan tri chua tung duoc dong bo."""
        zones = cfg.get("danger_zones") or [{}]
        try:
            import json
            self.db.upsert_camera({
                "camera_id": cfg["camera_id"], "name": cfg.get("name", cfg["camera_id"]),
                "location": cfg.get("location", ""), "video_path": cfg.get("video_path", ""),
                "virtual_start_time": cfg.get("virtual_start_time", "00:00:00"),
                "fps_sample_rate": cfg.get("fps_sample_rate", 1),
                "polygon_json": json.dumps(zones[0].get("polygon", [])),
            })
        except Exception:
            logger.exception("[%s] Khong dong bo duoc vao bang cameras", cfg.get("camera_id"))

    def forget(self, schedule_id: str) -> None:
        with self._lock:
            self._known.discard(schedule_id)

    # ------------------------------------------------------ bat / tat
    def start_all(self) -> None:
        """Khoi dong cung server: don dep lan tat truoc, bat moi camera, bat bo hen gio."""
        if self.started:
            return
        _ensure_console_logging()
        self.recover_on_startup()
        for cfg in self.camera_configs():
            try:
                self.workers[cfg["camera_id"]] = CameraWorker(self, cfg)
                self.workers[cfg["camera_id"]].start()
            except Exception:   # cau hinh / model cua 1 camera loi khong chan camera khac
                logger.exception("[%s] Khong khoi dong duoc camera", cfg.get("camera_id"))
        self._sched_stop.clear()
        self._sched_thread = threading.Thread(target=self._scheduler_loop, name="camera-scheduler", daemon=True)
        self._sched_thread.start()
        self.started = True
        logger.info("Camera ao: da bat %d camera + bo hen gio", len(self.workers))

    def stop_all(self, timeout: float = 10.0) -> None:
        """Tat server: dung bo hen gio + moi camera (song song), chot su kien dang dien ra."""
        self._sched_stop.set()
        for w in self.workers.values():
            w.signal_stop()
        deadline = time.monotonic() + timeout
        for w in self.workers.values():
            if not w.join(max(0.1, deadline - time.monotonic())):
                logger.warning("[%s] Thread camera chua dung kip", w.camera_id)
        if self._sched_thread is not None:
            self._sched_thread.join(max(0.1, deadline - time.monotonic()))
        with self._lock:
            self._known.clear()
        self.started = False
        logger.info("Camera ao: da dung tat ca")

    def start(self, camera_id: str) -> None:
        w = self.workers.get(camera_id)
        if w is None:
            cfg = self.camera_config(camera_id)
            if cfg is None:
                raise KeyError(f"Khong co camera {camera_id} trong cau hinh")
            w = self.workers[camera_id] = CameraWorker(self, cfg)
        w.start()

    def stop(self, camera_id: str, timeout: float = 10.0) -> None:
        w = self._worker(camera_id)
        w.signal_stop()
        w.join(timeout)
        for item in w.clear_queue():          # lich dang xep hang van PENDING trong DB -> bat lai se phat
            self.forget(item["schedule_id"])

    def restart(self, camera_id: str) -> None:
        self.stop(camera_id)
        self.start(camera_id)

    def reload_camera(self, camera_id: str) -> None:
        """Doc lai cau hinh / video nen / polygon sau khi quan tri sua. Video su co dang phat van tiep tuc."""
        w = self.workers.get(camera_id)
        if w is None:
            self.start(camera_id)
            return
        w.request_reload()

    def set_speed(self, camera_id: str, speed: float) -> None:
        if speed <= 0:
            raise ValueError("speed phai > 0")
        self._worker(camera_id).set_speed(speed)

    # ------------------------------------------------------ lich phat
    def recover_on_startup(self, now: Optional[datetime] = None) -> Dict[str, int]:
        now = now or datetime.now()
        db = self.db
        stats = {"interrupted": 0, "missed": 0, "closed_playbacks": 0, "ended_events": 0}
        for s in db.get_schedules(status="PLAYING", limit=100000):
            db.update_schedule_status(s["schedule_id"], "INTERRUPTED", ended_at=now)
            stats["interrupted"] += 1
        stats["closed_playbacks"] = db.close_open_playbacks(now)
        cutoff = now - timedelta(seconds=self.missed_after)
        for s in db.get_schedules(status="PENDING", limit=100000):
            try:
                if _parse(s["start_at"]) < cutoff:
                    db.update_schedule_status(s["schedule_id"], "MISSED")
                    stats["missed"] += 1
            except ValueError:
                logger.error("Lich %s co start_at sai dinh dang: %r", s["schedule_id"], s["start_at"])
        stats["ended_events"] = db.end_dangling_events()
        if any(stats.values()):
            logger.warning("Don dep sau lan tat truoc: %s", stats)
        return stats

    def _scheduler_loop(self) -> None:
        while not self._sched_stop.wait(self.tick):
            try:
                self.check_schedules()
            except Exception:
                logger.exception("Loi bo hen gio")

    def check_schedules(self, now: Optional[datetime] = None) -> int:
        """Dua cac lich toi gio vao hang cho camera tuong ung. Tra so lich vua dua vao."""
        added = 0
        for s in self.db.get_due_schedules(now):
            sid, cam = s["schedule_id"], s["camera_id"]
            with self._lock:
                if sid in self._known:
                    continue
                w = self.workers.get(cam)
                if w is None or not w.running:
                    if sid not in self._warned:
                        logger.warning("Lich %s toi gio nhung camera %s khong chay -> cho", sid, cam)
                        self._warned.add(sid)
                    continue
                self._known.add(sid)
            w.enqueue(self._item(s))
            added += 1
            logger.info("[%s] Lich %s (%s) toi gio -> vao hang cho", cam, sid, s["recording_id"])
        return added

    @staticmethod
    def _item(s: Dict[str, Any]) -> Dict[str, Any]:
        return {"schedule_id": s["schedule_id"], "recording_id": s["recording_id"], "file_path": s["file_path"],
                "duration_seconds": s.get("duration_seconds") or 0, "start_at": s.get("start_at")}

    def play_incident(self, camera_id: str, recording_id: str, schedule_id: Optional[str] = None,
                      mode: str = "queue") -> str:
        """Phat video su co. mode='queue': xep sau video dang phat. mode='replace': cat video su co dang
        phat (lich do -> INTERRUPTED) va phat ngay. Tra schedule_id (tu tao lich neu chua co)."""
        if mode not in ("queue", "replace"):
            raise ValueError("mode phai la 'queue' hoac 'replace'")
        w = self._worker(camera_id)
        if not w.running:
            raise RuntimeError(f"Camera {camera_id} dang tat - bat camera truoc")
        rec = self.db.get_recording(recording_id)
        if not rec:
            raise ValueError(f"Khong co video {recording_id}")
        if rec["camera_id"] != camera_id:
            raise ValueError(f"Video {recording_id} thuoc {rec['camera_id']}, khong phai {camera_id}")
        if rec["status"] != "ready":
            raise ValueError(f"Video {recording_id} chua san sang (status={rec['status']})")
        if schedule_id is None:
            schedule_id = self.db.insert_schedule(camera_id, recording_id, datetime.now())
        else:
            s = self.db.get_schedule(schedule_id)
            if not s or s["status"] != "PENDING":
                raise ValueError(f"Lich {schedule_id} khong o trang thai PENDING")
        with self._lock:
            if schedule_id in self._known:
                return schedule_id               # da xep hang roi
            self._known.add(schedule_id)
        item = {"schedule_id": schedule_id, "recording_id": recording_id, "file_path": rec["file_path"],
                "duration_seconds": rec.get("duration_seconds") or 0, "start_at": _iso()}
        if mode == "replace":
            w.enqueue(item, front=True)
            w.cancel_current_incident()
        else:
            w.enqueue(item)
        logger.info("[%s] play_incident %s (%s, %s)", camera_id, recording_id, schedule_id, mode)
        return schedule_id

    def cancel_incident(self, camera_id: str) -> bool:
        """Dung video su co dang phat (lich -> INTERRUPTED) -> video ke tiep trong hang cho, het thi ve nen."""
        return self._worker(camera_id).cancel_current_incident()

    def cancel_schedule(self, schedule_id: str) -> bool:
        """Huy 1 lich dang cho (PENDING) -> CANCELLED. Lich dang phat / da xong -> False."""
        s = self.db.get_schedule(schedule_id)
        if not s or s["status"] != "PENDING":
            return False
        w = self.workers.get(s["camera_id"])
        if w is not None:
            w.remove(schedule_id)
        self.db.update_schedule_status(schedule_id, "CANCELLED", ended_at=_iso())
        self.forget(schedule_id)
        return True

    def get_queue(self, camera_id: str, now: Optional[datetime] = None) -> List[Dict[str, Any]]:
        """Lich cho kem GIO DU KIEN phat / ket thuc, tinh noi tiep tu thoi luong video (va toc do phat).
        Gom: video da toi gio dang xep hang (QUEUED) + lich hen gio chua toi (SCHEDULED)."""
        now = now or datetime.now()
        w = self.workers.get(camera_id)
        speed = w.speed if w else self.default_speed
        cursor = now
        if w is not None and w.mode == INCIDENT and w.source is not None:
            remaining = max(0.0, w.source.duration - w.source.position) / speed
            cursor = now + timedelta(seconds=remaining)
        out: List[Dict[str, Any]] = []
        queued = w.queue_items() if w else []
        for item in queued:
            dur = (item.get("duration_seconds") or 0) / speed
            out.append({**item, "state": "QUEUED", "expected_start": _iso(cursor),
                        "expected_end": _iso(cursor + timedelta(seconds=dur))})
            cursor += timedelta(seconds=dur)
        queued_ids = {i["schedule_id"] for i in queued}
        current_sid = w.current.get("schedule_id") if w else None
        pending = [s for s in self.db.get_schedules(camera_id=camera_id, status="PENDING", limit=100000)
                   if s["schedule_id"] not in queued_ids and s["schedule_id"] != current_sid]
        pending.sort(key=lambda s: (s["start_at"], s["schedule_id"]))
        for s in pending:
            start = max(_parse(s["start_at"]), cursor)
            dur = (s.get("duration_seconds") or 0) / speed
            out.append({**self._item(s), "state": "SCHEDULED", "expected_start": _iso(start),
                        "expected_end": _iso(start + timedelta(seconds=dur))})
            cursor = start + timedelta(seconds=dur)
        return out

    # ---------------------------------------------------------------- status
    def status(self) -> List[Dict[str, Any]]:
        out = []
        for cfg in self.camera_configs():
            w = self.workers.get(cfg["camera_id"])
            if w is None:
                out.append({"camera_id": cfg["camera_id"], "name": cfg.get("name"), "state": STOPPED, "mode": None,
                            "recording_id": None, "schedule_id": None, "file_path": None, "url": None,
                            "video_second": 0, "position": 0, "speed": self.default_speed,
                            "ongoing_event_id": None, "ongoing_event_ids": [], "queue": []})
                continue
            snap = w.snapshot()
            snap["queue"] = [{k: q[k] for k in ("schedule_id", "recording_id", "expected_start", "expected_end", "state")}
                             for q in self.get_queue(cfg["camera_id"])]
            out.append(snap)
        return out


LOG_FILE = PROJECT_ROOT / "storage" / "logs" / "camera.log"


def _ensure_console_logging() -> None:
    """Uvicorn khong cau hinh logger goc -> tu gan handler: log camera ra man hinh + file
    storage/logs/camera.log (xoay vong 5MB x 5 file, khong phinh mai)."""
    from logging.handlers import RotatingFileHandler

    root = logging.getLogger("cv_engine")
    if root.handlers:
        return
    console = logging.StreamHandler()
    console.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S"))
    root.addHandler(console)
    try:
        LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        fh = RotatingFileHandler(LOG_FILE, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
        fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(threadName)s]: %(message)s"))
        root.addHandler(fh)
        for name in ("services.alert_bus", "api.admin", "api.stream"):   # log quan tri / canh bao cung file
            logging.getLogger(name).addHandler(fh)
            logging.getLogger(name).setLevel(logging.INFO)
    except OSError as e:
        root.warning("Khong ghi duoc file log %s: %s", LOG_FILE, e)
    root.setLevel(logging.INFO)
    root.propagate = False


# Dung chung cho server (main.py) va trang quan tri (Task 8)
camera_manager = CameraManager()
