"""
Module DatabaseManager:
Quan ly Co so Du lieu SQLite (storage/cctv_warehouse.db).
Ho tro luu tru co cau truc, lap chi muc (Index) va truy van sieu toc (< 0.001s).
"""

import sqlite3
import json
import os
import threading
from datetime import datetime
from typing import List, Dict, Any, Optional


DB_PATH = "storage/cctv_warehouse.db"

# Khoa dung chung khi "lay so lon nhat + insert" de 2 thread khong sinh trung ma (REC-/SCH-)
_ID_LOCK = threading.Lock()


class DatabaseManager:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        self.init_db()

    def get_connection(self) -> sqlite3.Connection:
        """Tao ket noi voi SQLite co bat Foreign Key va Row Factory tra ve Dict.

        timeout=10: nhieu thread (camera, bo hen gio, web) cung ghi -> cho khoa toi 10s
        thay vi loi ngay 'database is locked'.
        """
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def init_db(self) -> None:
        """Khoi tao cac bang du lieu va danh muc chi muc (Indexes)."""
        with self.get_connection() as conn:
            cursor = conn.cursor()

            # WAL: cho phep doc trong khi dang ghi (camera + web + bo hen gio cung luc).
            # Che do nay luu vinh vien trong file DB, chi can bat 1 lan.
            cursor.execute("PRAGMA journal_mode=WAL;")

            # 1. Bang quan ly danh muc Loai Vi Pham (Violation Types)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS violation_types (
                violation_type TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                severity TEXT NOT NULL,
                description TEXT,
                penalty TEXT,
                color_code TEXT DEFAULT '#EF4444',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            # 2. Bang quan ly danh muc Camera
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS cameras (
                camera_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                location TEXT,
                video_path TEXT,
                virtual_start_time TEXT DEFAULT '14:05:00',
                fps_sample_rate INTEGER DEFAULT 1,
                polygon_json TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)

            # 3. Bang quan ly Su kien Vi pham (Events)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                camera_id TEXT NOT NULL,
                location TEXT,
                zone_id TEXT,
                violation_type TEXT NOT NULL,
                violation_name TEXT,
                date TEXT NOT NULL,
                start_second INTEGER NOT NULL,
                end_second INTEGER NOT NULL,
                duration_seconds INTEGER NOT NULL,
                start_timestamp TEXT NOT NULL,
                end_timestamp TEXT NOT NULL,
                severity TEXT DEFAULT 'CRITICAL',
                evidence_image TEXT,
                description TEXT,
                status TEXT DEFAULT 'UNRESOLVED',
                lifecycle_status TEXT DEFAULT 'ENDED',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (camera_id) REFERENCES cameras(camera_id),
                FOREIGN KEY (violation_type) REFERENCES violation_types(violation_type)
            );
            """)

            # Kiem tra va migrate them cot lifecycle_status neu table da ton tai tu truoc
            try:
                cursor.execute("ALTER TABLE events ADD COLUMN lifecycle_status TEXT DEFAULT 'ENDED';")
            except Exception:
                pass  # Cot da ton tai

            # Migrate them cot recording_id: su kien tao ra khi dang phat video nao
            # (de xem lai dung video, dung giay). NULL voi su kien cu.
            try:
                cursor.execute("ALTER TABLE events ADD COLUMN recording_id TEXT;")
            except Exception:
                pass  # Cot da ton tai

            # 4. Tao Indexes de tim kiem theo camera va ngay thang cuc nhanh
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_camera_date ON events(camera_id, date);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_violation_type ON events(violation_type);")

            # 5. Thu vien video (trang quan tri ghi vao khi upload)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS recordings (
                recording_id TEXT PRIMARY KEY,          -- VD: REC-0001
                camera_id TEXT NOT NULL,
                file_path TEXT NOT NULL,                -- VD: data/videos/xxx.mp4
                kind TEXT NOT NULL,                     -- 'idle' | 'incident'
                duration_seconds REAL,
                fps REAL,
                width INTEGER,
                height INTEGER,
                status TEXT DEFAULT 'ready',            -- 'processing' | 'ready' | 'error' (chi phat 'ready')
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_recordings_camera_kind ON recordings(camera_id, kind);")
            # Ghi chu xu ly khi upload (JSON list canh bao: video nen khong sach, sai do phan giai, loi chuyen ma...)
            try:
                cursor.execute("ALTER TABLE recordings ADD COLUMN processing_note TEXT;")
            except Exception:
                pass  # Cot da ton tai
            # Video nen dang dung cua camera (quan tri bam "Dat lam video nen"). 0 het -> dung video nen moi nhat
            try:
                cursor.execute("ALTER TABLE recordings ADD COLUMN idle_active INTEGER DEFAULT 0;")
            except Exception:
                pass  # Cot da ton tai

            # 6. Lich phat video su co (trang quan tri ghi, CameraManager doc & cap nhat status)
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS schedules (
                schedule_id TEXT PRIMARY KEY,           -- VD: SCH-0001
                camera_id TEXT NOT NULL,
                recording_id TEXT NOT NULL,
                start_at TEXT NOT NULL,                 -- ISO, gio that SOM NHAT duoc phat
                status TEXT DEFAULT 'PENDING',          -- PENDING | PLAYING | DONE | INTERRUPTED | MISSED | CANCELLED
                started_at TEXT,                        -- gio phat THUC TE
                ended_at TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            );
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_schedules_status_start ON schedules(status, start_at);")

            # 7. Lich su phat thuc te (CameraManager ghi) - ve dong thoi gian & tim video khi xem lai
            cursor.execute("""
            CREATE TABLE IF NOT EXISTS playback_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                camera_id TEXT NOT NULL,
                recording_id TEXT NOT NULL,
                schedule_id TEXT,                       -- NULL neu la video nen
                started_at TEXT NOT NULL,
                ended_at TEXT                           -- NULL khi dang phat
            );
            """)
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_playback_camera_start ON playback_log(camera_id, started_at);")

            conn.commit()

        # Tu dong nap du lieu mau tu violations.json, cameras.json va events.json neu bang dang trong
        self._sync_from_json_files()

    def _sync_from_json_files(self) -> None:
        """Dong bo du lieu co san tu config va storage vao DB."""
        # 1. Sync violation types
        violations_path = "config/violations.json"
        if os.path.exists(violations_path):
            try:
                with open(violations_path, "r", encoding="utf-8") as f:
                    v_config = json.load(f)
                for vt in v_config.get("violation_types", []):
                    self.upsert_violation_type(vt)
            except Exception as e:
                print(f"[DB] Loi dong bo violations.json: {e}")

        # 2. Sync cameras
        config_path = "config/cameras.json"
        if os.path.exists(config_path):
            try:
                with open(config_path, "r", encoding="utf-8") as f:
                    config = json.load(f)
                for cam in config.get("cameras", []):
                    polygon_str = json.dumps(cam.get("danger_zones", [{}])[0].get("polygon", []))
                    self.upsert_camera({
                        "camera_id": cam["camera_id"],
                        "name": cam["name"],
                        "location": cam.get("location", ""),
                        "video_path": cam.get("video_path", ""),
                        "virtual_start_time": cam.get("virtual_start_time", "14:05:00"),
                        "fps_sample_rate": cam.get("fps_sample_rate", 1),
                        "polygon_json": polygon_str
                    })
            except Exception as e:
                print(f"[DB] Loi dong bo cameras.json: {e}")

        # 3. Su kien MAU tu events.json: chi them su kien chua co trong DB, KHONG ghi de
        #    (truoc day INSERT OR REPLACE moi lan khoi dong -> mat trang thai xu ly / recording_id da gan).
        #    Su kien moi chi ghi vao DB (camera ao), khong ghi nguoc ra events.json.
        events_path = "storage/events/events.json"
        if os.path.exists(events_path):
            try:
                with open(events_path, "r", encoding="utf-8") as f:
                    events = json.load(f)
                for ev in events:
                    if self.get_event_by_id(ev["event_id"]) is None:
                        self.insert_event(ev)
            except Exception as e:
                print(f"[DB] Loi dong bo events.json: {e}")

    def upsert_violation_type(self, v_type_data: Dict[str, Any]) -> None:
        """Them hoac cap nhat danh muc loai vi pham."""
        query = """
        INSERT INTO violation_types (violation_type, name, severity, description, penalty, color_code)
        VALUES (:violation_type, :name, :severity, :description, :penalty, :color_code)
        ON CONFLICT(violation_type) DO UPDATE SET
            name = excluded.name,
            severity = excluded.severity,
            description = excluded.description,
            penalty = excluded.penalty,
            color_code = excluded.color_code;
        """
        with self.get_connection() as conn:
            conn.execute(query, {
                "violation_type": v_type_data["violation_type"],
                "name": v_type_data["name"],
                "severity": v_type_data.get("severity", "MEDIUM"),
                "description": v_type_data.get("description", ""),
                "penalty": v_type_data.get("penalty", ""),
                "color_code": v_type_data.get("color_code", "#EF4444")
            })
            conn.commit()

    def get_violation_types(self) -> List[Dict[str, Any]]:
        """Lay danh sach tat ca cac loai vi pham quy dinh."""
        with self.get_connection() as conn:
            cursor = conn.execute("SELECT * FROM violation_types ORDER BY severity ASC;")
            return [dict(row) for row in cursor.fetchall()]

    def upsert_camera(self, camera_data: Dict[str, Any]) -> None:
        """Them hoac cap nhat camera vao bang cameras."""
        query = """
        INSERT INTO cameras (camera_id, name, location, video_path, virtual_start_time, fps_sample_rate, polygon_json)
        VALUES (:camera_id, :name, :location, :video_path, :virtual_start_time, :fps_sample_rate, :polygon_json)
        ON CONFLICT(camera_id) DO UPDATE SET
            name = excluded.name,
            location = excluded.location,
            video_path = excluded.video_path,
            virtual_start_time = excluded.virtual_start_time,
            fps_sample_rate = excluded.fps_sample_rate,
            polygon_json = excluded.polygon_json;
        """
        with self.get_connection() as conn:
            conn.execute(query, camera_data)
            conn.commit()

    def insert_event(self, event_data: Dict[str, Any]) -> bool:
        """Them mot su kien vi pham moi vao bang events."""
        query = """
        INSERT OR REPLACE INTO events (
            event_id, camera_id, location, zone_id, violation_type, violation_name,
            date, start_second, end_second, duration_seconds, start_timestamp,
            end_timestamp, severity, evidence_image, description, status, lifecycle_status,
            recording_id
        ) VALUES (
            :event_id, :camera_id, :location, :zone_id, :violation_type, :violation_name,
            :date, :start_second, :end_second, :duration_seconds, :start_timestamp,
            :end_timestamp, :severity, :evidence_image, :description, :status, :lifecycle_status,
            :recording_id
        );
        """
        # Loai bo cac field phu neu co
        clean_data = {
            "event_id": event_data["event_id"],
            "camera_id": event_data["camera_id"],
            "location": event_data.get("location", ""),
            "zone_id": event_data.get("zone_id", ""),
            "violation_type": event_data["violation_type"],
            "violation_name": event_data.get("violation_name", ""),
            "date": event_data.get("date", datetime.now().strftime("%Y-%m-%d")),
            "start_second": event_data["start_second"],
            "end_second": event_data["end_second"],
            "duration_seconds": event_data.get("duration_seconds", event_data["end_second"] - event_data["start_second"] + 1),
            "start_timestamp": event_data["start_timestamp"],
            "end_timestamp": event_data["end_timestamp"],
            "severity": event_data.get("severity", "CRITICAL"),
            "evidence_image": event_data.get("evidence_image", ""),
            "description": event_data.get("description", ""),
            "status": event_data.get("status", "UNRESOLVED"),
            "lifecycle_status": event_data.get("lifecycle_status", "ENDED"),
            "recording_id": event_data.get("recording_id")
        }
        with self.get_connection() as conn:
            cursor = conn.execute(query, clean_data)
            conn.commit()
            return cursor.rowcount > 0

    def query_events(
        self,
        camera_id: Optional[str] = None,
        date: Optional[str] = None,
        violation_type: Optional[str] = None,
        status: Optional[str] = None,
        lifecycle_status: Optional[str] = None,
        start_time: Optional[str] = None,
        end_time: Optional[str] = None,
        limit: int = 50
    ) -> List[Dict[str, Any]]:
        """Truy van danh sach su kien theo nhieu tieu chi linh hoat."""
        conditions = []
        params = {}

        if camera_id:
            conditions.append("camera_id = :camera_id")
            params["camera_id"] = camera_id

        if date:
            conditions.append("date = :date")
            params["date"] = date

        if violation_type:
            conditions.append("violation_type = :violation_type")
            params["violation_type"] = violation_type

        if status:
            conditions.append("status = :status")
            params["status"] = status

        if lifecycle_status:
            conditions.append("lifecycle_status = :lifecycle_status")
            params["lifecycle_status"] = lifecycle_status

        if start_time:
            conditions.append("start_timestamp >= :start_time")
            params["start_time"] = start_time

        if end_time:
            conditions.append("end_timestamp <= :end_time")
            params["end_time"] = end_time

        where_clause = " AND ".join(conditions) if conditions else "1=1"
        query = f"""
        SELECT * FROM events 
        WHERE {where_clause} 
        ORDER BY date DESC, start_timestamp DESC 
        LIMIT :limit;
        """
        params["limit"] = limit

        with self.get_connection() as conn:
            cursor = conn.execute(query, params)
            rows = cursor.fetchall()
            return [dict(row) for row in rows]

    def get_event_by_id(self, event_id: str) -> Optional[Dict[str, Any]]:
        """Tra cuu chi tiet mot su kien theo ma event_id."""
        with self.get_connection() as conn:
            cursor = conn.execute("SELECT * FROM events WHERE event_id = :event_id LIMIT 1;", {"event_id": event_id.strip()})
            row = cursor.fetchone()
            return dict(row) if row else None

    def get_cameras(self) -> List[Dict[str, Any]]:
        """Lay danh sach tat ca camera."""
        with self.get_connection() as conn:
            cursor = conn.execute("SELECT * FROM cameras ORDER BY camera_id ASC;")
            return [dict(row) for row in cursor.fetchall()]

    def update_event_status(self, event_id: str, status: str) -> bool:
        """Cap nhat trang thai xu ly cua su kien (UNRESOLVED, RESOLVED, PENDING, IN_PROGRESS)."""
        clean_status = status.upper().strip()
        with self.get_connection() as conn:
            cursor = conn.execute(
                "UPDATE events SET status = :status WHERE event_id = :event_id;",
                {"event_id": event_id, "status": clean_status}
            )
            conn.commit()
            return cursor.rowcount > 0

    # ==========================================================================
    # CAMERA AO: THU VIEN VIDEO (recordings), LICH PHAT (schedules), LICH SU PHAT (playback_log)
    # Moc thoi gian luu dang ISO gio that dia phuong: "2026-11-21T10:30:00".
    # ==========================================================================

    @staticmethod
    def _to_iso(value: Any = None) -> str:
        """Chuan hoa thoi gian ve chuoi ISO (giay). None -> bay gio."""
        if value is None:
            return datetime.now().isoformat(timespec="seconds")
        if isinstance(value, datetime):
            return value.isoformat(timespec="seconds")
        return str(value).replace(" ", "T")

    def _next_id(self, conn: sqlite3.Connection, table: str, column: str, prefix: str, width: int = 4) -> str:
        """Sinh ma tiep theo dang PREFIX-0001 dua tren so lon nhat dang co trong bang."""
        row = conn.execute(
            f"SELECT MAX(CAST(SUBSTR({column}, :start) AS INTEGER)) FROM {table} WHERE {column} LIKE :pattern;",
            {"start": len(prefix) + 2, "pattern": f"{prefix}-%"}
        ).fetchone()
        next_num = (row[0] or 0) + 1
        return f"{prefix}-{next_num:0{width}d}"

    # ---------------------------- recordings ---------------------------------
    def insert_recording(self, data: Dict[str, Any]) -> str:
        """Dang ky 1 video vao thu vien. Tu sinh recording_id (REC-0001) neu thieu. Tra ve recording_id."""
        kind = data.get("kind")
        if kind not in ("idle", "incident"):
            raise ValueError(f"kind phai la 'idle' hoac 'incident', nhan duoc: {kind!r}")
        with _ID_LOCK, self.get_connection() as conn:
            rec_id = data.get("recording_id") or self._next_id(conn, "recordings", "recording_id", "REC")
            conn.execute("""
            INSERT INTO recordings (recording_id, camera_id, file_path, kind, duration_seconds, fps,
                                    width, height, status)
            VALUES (:recording_id, :camera_id, :file_path, :kind, :duration_seconds, :fps,
                    :width, :height, :status);
            """, {
                "recording_id": rec_id,
                "camera_id": data["camera_id"],
                "file_path": data["file_path"].replace("\\", "/"),
                "kind": kind,
                "duration_seconds": data.get("duration_seconds"),
                "fps": data.get("fps"),
                "width": data.get("width"),
                "height": data.get("height"),
                "status": data.get("status", "ready"),
            })
            conn.commit()
        return rec_id

    def get_recording(self, recording_id: str) -> Optional[Dict[str, Any]]:
        with self.get_connection() as conn:
            row = conn.execute("SELECT * FROM recordings WHERE recording_id = ?;", (recording_id,)).fetchone()
            return dict(row) if row else None

    def get_recordings(
        self,
        camera_id: Optional[str] = None,
        kind: Optional[str] = None,
        status: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Danh sach video trong thu vien, loc theo camera / loai / trang thai."""
        conditions, params = [], {}
        if camera_id:
            conditions.append("camera_id = :camera_id")
            params["camera_id"] = camera_id
        if kind:
            conditions.append("kind = :kind")
            params["kind"] = kind
        if status:
            conditions.append("status = :status")
            params["status"] = status
        where = " AND ".join(conditions) if conditions else "1=1"
        with self.get_connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM recordings WHERE {where} ORDER BY camera_id, recording_id;", params
            ).fetchall()
            return [dict(r) for r in rows]

    def get_idle_recording(self, camera_id: str) -> Optional[Dict[str, Any]]:
        """Video nen dang dung cua camera: video 'idle' + 'ready' duoc danh dau idle_active,
        khong co thi video nen moi nhat. None neu chua co."""
        with self.get_connection() as conn:
            row = conn.execute("""
            SELECT * FROM recordings
            WHERE camera_id = ? AND kind = 'idle' AND status = 'ready'
            ORDER BY COALESCE(idle_active, 0) DESC, recording_id DESC LIMIT 1;
            """, (camera_id,)).fetchone()
            return dict(row) if row else None

    def set_active_idle(self, camera_id: str, recording_id: str) -> bool:
        """Dat 1 video nen lam video nen dang dung cua camera (bo danh dau cac video nen khac)."""
        with self.get_connection() as conn:
            cur = conn.execute("""
            UPDATE recordings SET idle_active = CASE WHEN recording_id = :rid THEN 1 ELSE 0 END
            WHERE camera_id = :cam AND kind = 'idle';
            """, {"rid": recording_id, "cam": camera_id})
            conn.commit()
            return cur.rowcount > 0

    def delete_recording(self, recording_id: str) -> bool:
        """Xoa 1 video khoi thu vien (chi dong DB; file do trang quan tri xoa)."""
        with self.get_connection() as conn:
            cur = conn.execute("DELETE FROM recordings WHERE recording_id = ?;", (recording_id,))
            conn.commit()
            return cur.rowcount > 0

    def recording_usage(self, recording_id: str) -> Dict[str, int]:
        """So lich dang cho / dang phat va so su kien dang tham chieu toi video (truoc khi xoa)."""
        with self.get_connection() as conn:
            pending = conn.execute(
                "SELECT COUNT(*) FROM schedules WHERE recording_id = ? AND status IN ('PENDING', 'PLAYING');",
                (recording_id,)).fetchone()[0]
            events = conn.execute("SELECT COUNT(*) FROM events WHERE recording_id = ?;", (recording_id,)).fetchone()[0]
            files = conn.execute(
                "SELECT COUNT(*) FROM recordings WHERE file_path = (SELECT file_path FROM recordings WHERE recording_id = ?);",
                (recording_id,)).fetchone()[0]
            return {"active_schedules": pending, "events": events, "same_file": files}

    def update_recording(self, recording_id: str, **fields: Any) -> bool:
        """Cap nhat mot so truong cua video (VD: status='ready', duration_seconds=...)."""
        allowed = {"camera_id", "file_path", "kind", "duration_seconds", "fps", "width", "height", "status",
                   "processing_note", "idle_active"}
        fields = {k: v for k, v in fields.items() if k in allowed}
        if not fields:
            return False
        sets = ", ".join(f"{k} = :{k}" for k in fields)
        with self.get_connection() as conn:
            cur = conn.execute(f"UPDATE recordings SET {sets} WHERE recording_id = :rid;",
                               {**fields, "rid": recording_id})
            conn.commit()
            return cur.rowcount > 0

    # ----------------------------- schedules ---------------------------------
    def insert_schedule(self, camera_id: str, recording_id: str, start_at: Any = None) -> str:
        """Tao lich phat video su co. start_at mac dinh = bay gio. Tra ve schedule_id (SCH-0001)."""
        with _ID_LOCK, self.get_connection() as conn:
            sch_id = self._next_id(conn, "schedules", "schedule_id", "SCH")
            conn.execute("""
            INSERT INTO schedules (schedule_id, camera_id, recording_id, start_at, status)
            VALUES (?, ?, ?, ?, 'PENDING');
            """, (sch_id, camera_id, recording_id, self._to_iso(start_at)))
            conn.commit()
        return sch_id

    def get_schedule(self, schedule_id: str) -> Optional[Dict[str, Any]]:
        with self.get_connection() as conn:
            row = conn.execute("SELECT * FROM schedules WHERE schedule_id = ?;", (schedule_id,)).fetchone()
            return dict(row) if row else None

    def get_schedules(
        self,
        camera_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 200
    ) -> List[Dict[str, Any]]:
        """Danh sach lich (kem thong tin video), moi nhat truoc."""
        conditions, params = [], {"limit": limit}
        if camera_id:
            conditions.append("s.camera_id = :camera_id")
            params["camera_id"] = camera_id
        if status:
            conditions.append("s.status = :status")
            params["status"] = status
        where = " AND ".join(conditions) if conditions else "1=1"
        with self.get_connection() as conn:
            rows = conn.execute(f"""
            SELECT s.*, r.file_path, r.duration_seconds, r.status AS recording_status
            FROM schedules s LEFT JOIN recordings r ON r.recording_id = s.recording_id
            WHERE {where}
            ORDER BY s.start_at DESC, s.schedule_id DESC LIMIT :limit;
            """, params).fetchall()
            return [dict(r) for r in rows]

    def get_due_schedules(self, now: Any = None, camera_id: Optional[str] = None) -> List[Dict[str, Any]]:
        """Lich PENDING da toi gio (start_at <= now) va video da 'ready'.
        Sap xep theo start_at roi thu tu tao (schedule_id) -> dung thu tu xep hang."""
        params = {"now": self._to_iso(now)}
        cam_cond = ""
        if camera_id:
            cam_cond = "AND s.camera_id = :camera_id"
            params["camera_id"] = camera_id
        with self.get_connection() as conn:
            rows = conn.execute(f"""
            SELECT s.*, r.file_path, r.duration_seconds
            FROM schedules s JOIN recordings r ON r.recording_id = s.recording_id
            WHERE s.status = 'PENDING' AND s.start_at <= :now AND r.status = 'ready' {cam_cond}
            ORDER BY s.start_at ASC, s.schedule_id ASC;
            """, params).fetchall()
            return [dict(r) for r in rows]

    def update_schedule_status(
        self,
        schedule_id: str,
        status: str,
        started_at: Any = None,
        ended_at: Any = None
    ) -> bool:
        """Doi trang thai lich. started_at / ended_at chi ghi khi duoc truyen vao."""
        valid = {"PENDING", "PLAYING", "DONE", "INTERRUPTED", "MISSED", "CANCELLED"}
        status = status.upper()
        if status not in valid:
            raise ValueError(f"Trang thai lich khong hop le: {status}")
        sets, params = ["status = :status"], {"status": status, "sid": schedule_id}
        if started_at is not None:
            sets.append("started_at = :started_at")
            params["started_at"] = self._to_iso(started_at)
        if ended_at is not None:
            sets.append("ended_at = :ended_at")
            params["ended_at"] = self._to_iso(ended_at)
        with self.get_connection() as conn:
            cur = conn.execute(f"UPDATE schedules SET {', '.join(sets)} WHERE schedule_id = :sid;", params)
            conn.commit()
            return cur.rowcount > 0

    # ---------------------------- playback_log -------------------------------
    def start_playback(
        self,
        camera_id: str,
        recording_id: str,
        schedule_id: Optional[str] = None,
        started_at: Any = None
    ) -> int:
        """Ghi lai luc camera bat dau phat 1 video. Tra ve id dong log (de goi end_playback)."""
        with self.get_connection() as conn:
            cur = conn.execute("""
            INSERT INTO playback_log (camera_id, recording_id, schedule_id, started_at)
            VALUES (?, ?, ?, ?);
            """, (camera_id, recording_id, schedule_id, self._to_iso(started_at)))
            conn.commit()
            return cur.lastrowid

    def end_playback(self, playback_id: int, ended_at: Any = None) -> bool:
        with self.get_connection() as conn:
            cur = conn.execute("UPDATE playback_log SET ended_at = ? WHERE id = ? AND ended_at IS NULL;",
                               (self._to_iso(ended_at), playback_id))
            conn.commit()
            return cur.rowcount > 0

    def close_open_playbacks(self, ended_at: Any = None) -> int:
        """Dong moi dong playback_log con dang mo (dung khi khoi dong lai sau khi tat dot ngot)."""
        with self.get_connection() as conn:
            cur = conn.execute("UPDATE playback_log SET ended_at = ? WHERE ended_at IS NULL;",
                               (self._to_iso(ended_at),))
            conn.commit()
            return cur.rowcount

    def find_playback_at(self, camera_id: str, at: Any) -> Optional[Dict[str, Any]]:
        """Camera dang phat video nao tai thoi diem `at`. Tra kem file_path, kind cua video."""
        at_iso = self._to_iso(at)
        with self.get_connection() as conn:
            row = conn.execute("""
            SELECT p.*, r.file_path, r.kind, r.duration_seconds
            FROM playback_log p LEFT JOIN recordings r ON r.recording_id = p.recording_id
            WHERE p.camera_id = :cam AND p.started_at <= :at
              AND (p.ended_at IS NULL OR p.ended_at >= :at)
            ORDER BY p.started_at DESC, p.id DESC LIMIT 1;
            """, {"cam": camera_id, "at": at_iso}).fetchone()
            return dict(row) if row else None

    def get_playbacks(self, camera_id: str, date: str) -> List[Dict[str, Any]]:
        """Cac doan video da phat cua camera trong 1 ngay (YYYY-MM-DD) - cho dong thoi gian."""
        with self.get_connection() as conn:
            rows = conn.execute("""
            SELECT p.*, r.file_path, r.kind
            FROM playback_log p LEFT JOIN recordings r ON r.recording_id = p.recording_id
            WHERE p.camera_id = :cam AND SUBSTR(p.started_at, 1, 10) <= :d
              AND (p.ended_at IS NULL OR SUBSTR(p.ended_at, 1, 10) >= :d)
            ORDER BY p.started_at ASC, p.id ASC;
            """, {"cam": camera_id, "d": date}).fetchall()
            return [dict(r) for r in rows]

    def set_event_evidence(self, event_id: str, evidence_image: str) -> bool:
        """Doi / xoa duong dan anh bang chung cua su kien (VD sau khi don anh cu)."""
        with self.get_connection() as conn:
            cur = conn.execute("UPDATE events SET evidence_image = ? WHERE event_id = ?;", (evidence_image, event_id))
            conn.commit()
            return cur.rowcount > 0

    def link_event_recording(self, event_id: str, recording_id: str) -> bool:
        """Gan video cho su kien chua co recording_id (su kien mau cu) -> xem lai duoc. Khong ghi de."""
        with self.get_connection() as conn:
            cur = conn.execute("UPDATE events SET recording_id = ? WHERE event_id = ? AND recording_id IS NULL;",
                               (recording_id, event_id))
            conn.commit()
            return cur.rowcount > 0

    def end_dangling_events(self, note: str = "server tắt đột ngột") -> int:
        """Chot ENDED cac su kien cua camera ao (co recording_id) con treo ONGOING do lan truoc tat
        dot ngot. Khong dung toi du lieu mau cu (recording_id NULL)."""
        with self.get_connection() as conn:
            cur = conn.execute("""
            UPDATE events SET lifecycle_status = 'ENDED',
                   description = COALESCE(description, '') || ' (' || :note || ')'
            WHERE lifecycle_status = 'ONGOING' AND recording_id IS NOT NULL;
            """, {"note": note})
            conn.commit()
            return cur.rowcount

    def get_max_event_seq(self, date_compact: str) -> int:
        """So thu tu NNN lon nhat cua ma EVT-<date_compact>-NNN dang co trong DB (0 neu chua co).
        date_compact dang YYYYMMDD. Dung de sinh ma su kien khong trung (EventTracker)."""
        prefix = f"EVT-{date_compact}-"
        with self.get_connection() as conn:
            row = conn.execute(
                "SELECT MAX(CAST(SUBSTR(event_id, :start) AS INTEGER)) FROM events WHERE event_id LIKE :pattern;",
                {"start": len(prefix) + 1, "pattern": prefix + "%"}
            ).fetchone()
            return row[0] or 0

    def get_summary_stats(self) -> Dict[str, Any]:
        """Thong ke tong quan so luong su kien trong he thong."""
        with self.get_connection() as conn:
            total_events = conn.execute("SELECT COUNT(*) FROM events;").fetchone()[0]
            unresolved = conn.execute("SELECT COUNT(*) FROM events WHERE status IN ('UNRESOLVED', 'NEW', 'PENDING');").fetchone()[0]
            cameras_count = conn.execute("SELECT COUNT(*) FROM cameras;").fetchone()[0]
            return {
                "total_events": total_events,
                "unresolved_events": unresolved,
                "total_cameras": cameras_count
            }


# Khoi tao singleton instance dung chung toan du an
db_manager = DatabaseManager()


if __name__ == "__main__":
    print("[TEST] Khoi tao Database thanh cong!")
    stats = db_manager.get_summary_stats()
    print("[TEST] Thong ke Database:", stats)
    events = db_manager.query_events()
    print(f"[TEST] So su kien tim thay: {len(events)}")
    for ev in events:
        safe_desc = ev['description'].encode('ascii', 'replace').decode('ascii')
        print(f"  -> [{ev['event_id']}] {ev['camera_id']} ({ev['start_timestamp']}): {safe_desc}")
