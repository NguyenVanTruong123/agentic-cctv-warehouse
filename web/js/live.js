/* =========================================================
   CAMERA ẢO – XEM TRỰC TIẾP (Task 9)
   - Mở trang: GET /api/v1/cameras/status -> <video> nạp url, tua tới video_offset.
   - SSE /api/v1/alerts/stream (EventSource tự kết nối lại; kết nối lại thì đồng bộ lại status):
       SOURCE_CHANGED -> đổi video  | DETECTIONS -> canvas khung đỏ
       EVENT_*        -> viền nhấp nháy, popup, âm báo, badge | CAMERA_OFFLINE/ONLINE -> MẤT TÍN HIỆU
   - Mỗi ~10s so currentTime với server, lệch > 2s thì tua lại.
   - Xem lại sự kiện: ⏪ PLAYBACK + nút "Quay về LIVE".
   Camera ảo tắt (enabled=false) -> giữ nguyên cách hiển thị cũ của web.
   ========================================================= */
const LIVE = {
  enabled: false,
  status: {},          // camera_id -> trạng thái (kèm base/baseAt để ngoại suy vị trí đang phát)
  es: null,
  everOpened: false,
  detections: {},      // camera_id -> { msg, at }
  ongoing: {},         // camera_id -> Map(event_id -> alert)
  playback: null,      // { camId, url, seek, label } khi đang xem lại
  sound: { enabled: false, ctx: null, timer: null, repeatIds: new Set() },
  popups: new Map(),   // event_id -> phần tử popup
};
const LV = {};
const LIVE_SYNC_MS = 10000;
const LIVE_MAX_DRIFT = 2;          // giây
const DETECTION_TTL_MS = 2000;     // không có DETECTIONS mới trong 2s -> xóa khung
const DOWN_STATES = ['NO_SIGNAL', 'STOPPED', 'ERROR'];
const MODE_LABEL = { idle: 'VIDEO NỀN', incident: 'VIDEO SỰ CỐ' };
const ALERT_TYPES = ['SOURCE_CHANGED', 'DETECTIONS', 'EVENT_STARTED', 'EVENT_UPDATED', 'EVENT_ESCALATED',
  'EVENT_ENDED', 'CAMERA_OFFLINE', 'CAMERA_ONLINE', 'AGENT_WORKING', 'AGENT_BRIEF'];

/* ---------------------------------------------------------- khởi động */
async function initLive() {
  LV.canvas = document.getElementById('overlay');
  LV.btnLive = document.getElementById('btnLive');
  LV.btnSound = document.getElementById('btnSound');
  LV.chip = document.getElementById('liveChip');
  LV.stack = document.getElementById('alertStack');
  if (LV.btnLive) LV.btnLive.addEventListener('click', backToLive);
  if (LV.btnSound) LV.btnSound.addEventListener('click', toggleSound);

  await fetchLiveStatus();
  if (!LIVE.enabled) return;                       // camera ảo đang tắt -> web chạy như cũ
  if (LV.chip) LV.chip.hidden = false;
  if (LV.btnSound) LV.btnSound.hidden = false;
  connectAlerts();
  if (window.ResizeObserver) new ResizeObserver(drawOverlay).observe(el.stage);
  el.video.addEventListener('loadedmetadata', drawOverlay);
  setInterval(drawOverlay, 500);                   // xóa khung cũ sau 2s
  setInterval(syncTick, LIVE_SYNC_MS);
  renderCameras();
  renderStage();
}

async function fetchLiveStatus() {
  try {
    const res = await fetch('/api/v1/cameras/status', { cache: 'no-store' });
    if (!res.ok) return false;
    const body = await res.json();
    LIVE.enabled = !!body.enabled;
    const now = performance.now();
    (body.cameras || []).forEach((c) => {
      LIVE.status[c.camera_id] = { ...c, base: c.video_offset || 0, baseAt: now };
      // đồng bộ danh sách sự kiện đang diễn ra (ví dụ mở trang giữa chừng)
      const ids = new Set(c.ongoing_event_ids || []);
      const map = LIVE.ongoing[c.camera_id] || new Map();
      [...map.keys()].forEach((id) => { if (!ids.has(id)) map.delete(id); });
      ids.forEach((id) => { if (!map.has(id)) map.set(id, { event_id: id, camera_id: c.camera_id }); });
      LIVE.ongoing[c.camera_id] = map;
      if (!state.cameras.some((x) => x.id === c.camera_id)) {
        state.cameras.push({ id: c.camera_id, name: `${c.camera_id} - ${c.name || ''}`, live: true });
      }
    });
    return true;
  } catch (e) {
    console.warn('Không lấy được trạng thái camera ảo:', e);
    return false;
  }
}

/* ---------------------------------------------------------- SSE */
function connectAlerts() {
  const es = new EventSource('/api/v1/alerts/stream');
  LIVE.es = es;
  es.onopen = async () => {
    setLiveChip(true);
    if (LIVE.everOpened) {                         // kết nối lại sau khi rớt -> đồng bộ lại toàn bộ
      await fetchLiveStatus();
      renderCameras();
      renderStage();
    }
    LIVE.everOpened = true;
  };
  es.onerror = () => setLiveChip(false);           // EventSource tự kết nối lại (retry 3s)
  ALERT_TYPES.forEach((t) => es.addEventListener(t, (e) => {
    try { handleAlert(JSON.parse(e.data)); } catch (err) { console.warn('Alert lỗi:', err); }
  }));
}

function setLiveChip(ok) {
  if (!LV.chip) return;
  LV.chip.textContent = ok ? '● Camera ảo: trực tiếp' : '○ Camera ảo: mất kết nối, đang thử lại…';
  LV.chip.className = 'chip ' + (ok ? 'done' : 'chip-warn');
}

function handleAlert(a) {
  const cam = a.camera_id;
  switch (a.type) {
    case 'AGENT_WORKING': showAgentWorking(a); break;
    case 'AGENT_BRIEF': showAgentBrief(a.brief); break;
    case 'SOURCE_CHANGED': {
      const s = LIVE.status[cam] || (LIVE.status[cam] = { camera_id: cam, speed: 1 });
      Object.assign(s, {
        state: 'RUNNING', mode: a.mode, url: a.url, file_path: a.file_path, recording_id: a.recording_id,
        schedule_id: a.schedule_id, started_at: a.started_at, base: a.video_offset || 0,
        baseAt: performance.now(), duration: null, loop: a.mode === 'idle',
      });
      delete LIVE.detections[cam];
      if (a.mode === 'incident') toast(`${cam}: đang phát video sự cố ${a.recording_id || ''}`, 'warn');
      if (cam === state.selectedCam) renderStage();
      renderCameras();
      setTimeout(async () => { await fetchLiveStatus(); }, 800);   // lấy thời lượng / tốc độ
      break;
    }
    case 'DETECTIONS':
      LIVE.detections[cam] = { msg: a, at: performance.now() };
      if (cam === state.selectedCam) drawOverlay();
      break;
    case 'EVENT_STARTED':
    case 'EVENT_UPDATED':
    case 'EVENT_ESCALATED': {
      const map = LIVE.ongoing[cam] || (LIVE.ongoing[cam] = new Map());
      map.set(a.event_id, { ...(map.get(a.event_id) || {}), ...a });
      if (a.type !== 'EVENT_UPDATED') {
        if (a.popup) showPopup(a);
        playAlarm(a);
        toast(`${a.type === 'EVENT_ESCALATED' ? '⚠ LEO THANG' : '🚨 Vi phạm mới'}: ${a.violation_name || a.violation_type} (${cam})`,
          a.type === 'EVENT_ESCALATED' ? 'error' : 'warn');
      } else if (LIVE.popups.has(a.event_id)) {
        showPopup(a, true);                        // cập nhật thời lượng trên popup đang mở
      }
      refreshAlarmUI();
      break;
    }
    case 'EVENT_ENDED': {
      const map = LIVE.ongoing[cam];
      if (map) map.delete(a.event_id);
      closePopup(a.event_id);
      stopRepeat(a.event_id);
      toast(`✓ Kết thúc ${a.event_id} (${cam}) sau ${a.duration_seconds}s`, 'success');
      refreshAlarmUI();
      break;
    }
    case 'CAMERA_OFFLINE': {
      const s = LIVE.status[cam] || (LIVE.status[cam] = { camera_id: cam });
      Object.assign(s, { state: 'NO_SIGNAL', url: null, mode: null, last_error: a.reason || '' });
      toast(`${cam}: MẤT TÍN HIỆU${a.reason ? ' – ' + a.reason : ''}`, 'error');
      if (cam === state.selectedCam) renderStage();
      renderCameras();
      break;
    }
    case 'CAMERA_ONLINE':
      toast(`${cam}: có tín hiệu trở lại`, 'success');
      fetchLiveStatus().then(() => { if (cam === state.selectedCam) renderStage(); renderCameras(); });
      break;
    default:
  }
}

/* ---------------------------------------------------------- khung xem LIVE */
function liveDown(s) { return !s || !s.url || DOWN_STATES.includes(s.state); }

function expectedPos(s) {
  let p = (s.base || 0) + (performance.now() - (s.baseAt || performance.now())) / 1000 * (s.speed || 1);
  const dur = isFinite(el.video.duration) && el.video.duration > 0 ? el.video.duration : s.duration;
  if (dur) p = s.mode === 'idle' ? p % dur : Math.min(p, dur);
  return Math.max(0, p);
}

/* Gọi từ renderStage() (player.js) khi camera ảo đang bật */
function renderLiveStage(camId) {
  const cam = state.cameras.find((c) => c.id === camId);
  const v = el.video;
  clearBoxes();
  if (LIVE.playback && LIVE.playback.camId === camId) { showPlayback(); return; }
  if (LV.btnLive) LV.btnLive.hidden = true;
  const s = LIVE.status[camId];
  if (liveDown(s)) {
    v.pause(); v.removeAttribute('src'); delete v.dataset.liveUrl; v.load();
    v.hidden = true; el.placeholder.hidden = false;
    el.placeholder.className = 'placeholder nosignal';
    el.placeholder.textContent = '';
    el.placeholder.append(makeEl('b', '', 'MẤT TÍN HIỆU'),
      makeEl('small', '', s && s.last_error ? s.last_error : (s ? `Camera ${s.state || 'không hoạt động'}` : 'Chưa có dữ liệu camera')));
    el.srcBadge.textContent = 'MẤT TÍN HIỆU'; el.srcBadge.className = 'badge badge-danger';
    el.camName.textContent = cam ? cam.name : camId;
    el.osdCode.textContent = camId; el.osdState.textContent = 'NO SIGNAL';
    el.btnPlay.disabled = true;
    drawOverlay();
    return;
  }
  el.placeholder.className = 'placeholder';
  v.hidden = false; el.placeholder.hidden = true;
  el.srcBadge.textContent = '🔴 LIVE'; el.srcBadge.className = 'badge badge-live';
  el.camName.textContent = `${cam ? cam.name : camId} · ${MODE_LABEL[s.mode] || ''}`;
  el.osdCode.textContent = camId;
  el.osdState.textContent = `LIVE · ${MODE_LABEL[s.mode] || ''}${s.speed && s.speed !== 1 ? ' · x' + s.speed : ''}`;
  el.btnPlay.disabled = false;
  v.muted = true;
  v.loop = s.mode === 'idle';
  // (src có thể đã bị đổi bởi video nạp tay trong thư viện -> kiểm tra cả src thật)
  if (v.dataset.liveUrl !== s.url || v.dataset.view !== 'live' || !decodeURI(v.src).endsWith(s.url)) {
    v.dataset.liveUrl = s.url; v.dataset.view = 'live';
    v.src = s.url;
    v.addEventListener('loadedmetadata', () => {
      v.playbackRate = s.speed || 1;
      v.currentTime = expectedPos(LIVE.status[camId] || s);
      v.play().catch(() => {});
    }, { once: true });
    v.load();
  } else {
    v.playbackRate = s.speed || 1;
  }
  drawOverlay();
}

function syncTick() {
  if (!LIVE.enabled) return;
  fetchLiveStatus().then(() => {
    renderCameras();
    const camId = state.selectedCam;
    if (state.activeVideo || LIVE.playback) return;
    const s = LIVE.status[camId];
    const v = el.video;
    if (liveDown(s) || v.dataset.liveUrl !== s.url) { renderStage(); return; }
    v.playbackRate = s.speed || 1;
    if (v.readyState >= 1 && !v.seeking) {
      const target = expectedPos(s);
      if (Math.abs(v.currentTime - target) > LIVE_MAX_DRIFT) {
        v.currentTime = target;
        if (v.paused) v.play().catch(() => {});
      }
    }
  });
}

/* ---------------------------------------------------------- xem lại (PLAYBACK) */
function enterPlayback(camId, url, seconds, label) {
  if (!url) { toast('Không có video để xem lại.', 'warn'); return; }
  LIVE.playback = { camId, url, seek: Math.max(0, seconds || 0), label: label || 'Xem lại' };
  if (state.selectedCam !== camId || state.activeVideo) {
    state.selectedCam = camId; state.activeVideo = null;
    renderCameras();
  }
  renderStage();
  toast(`⏪ Xem lại ${camId} từ giây ${Math.floor(LIVE.playback.seek)}`, 'success');
  loadPlaybackBoxes(LIVE.playback);
}

/* Video xem lại là video gốc (không có khung) -> xin server phân tích rồi vẽ theo currentTime */
async function loadPlaybackBoxes(p) {
  try {
    const path = decodeURIComponent(new URL(p.url, location.href).pathname);
    const res = await fetch(`/api/v1/cameras/${encodeURIComponent(p.camId)}/boxes?url=${encodeURIComponent(path)}`);
    if (!res.ok || LIVE.playback !== p) return;
    p.boxes = await res.json();
    const tick = () => {
      if (LIVE.playback !== p) return;
      drawOverlay();
      requestAnimationFrame(tick);
    };
    tick();
  } catch (e) {
    console.warn('Không lấy được khung khi xem lại:', e);
  }
}

function playbackDetections() {
  const data = LIVE.playback.boxes;
  if (!data || el.video.dataset.view !== 'playback') return null;
  const t = el.video.currentTime;
  let best = null;
  data.frames.forEach((f) => { if (!best || Math.abs(f.t - t) < Math.abs(best.t - t)) best = f; });
  if (!best || Math.abs(best.t - t) > data.step) return null;
  return { frame_width: data.frame_width, frame_height: data.frame_height, boxes: best.boxes };
}

function showPlayback() {
  const p = LIVE.playback;
  const v = el.video;
  const cam = state.cameras.find((c) => c.id === p.camId);
  v.hidden = false; el.placeholder.hidden = true; el.placeholder.className = 'placeholder';
  el.srcBadge.textContent = '⏪ PLAYBACK'; el.srcBadge.className = 'badge badge-video';
  el.camName.textContent = `${cam ? cam.name : p.camId} · ${p.label}`;
  el.osdCode.textContent = p.camId; el.osdState.textContent = `PLAYBACK · giây ${Math.floor(p.seek)}`;
  el.btnPlay.disabled = false;
  if (LV.btnLive) LV.btnLive.hidden = false;
  v.loop = false; v.playbackRate = 1;
  const go = () => { v.currentTime = Math.min(p.seek, v.duration || p.seek); v.play().catch(() => {}); };
  const full = new URL(p.url, location.href).href;
  if (v.dataset.view !== 'playback' || v.src !== full) {
    v.dataset.view = 'playback'; delete v.dataset.liveUrl;
    v.src = p.url;
    v.addEventListener('loadedmetadata', go, { once: true });
    v.load();
  } else {
    go();
  }
  drawOverlay();
}

async function openEventPlayback(eventId) {
  try {
    const res = await fetch(`/api/v1/events/${encodeURIComponent(eventId)}/playback`);
    const body = await res.json();
    if (!res.ok) throw new Error(body.detail || 'HTTP ' + res.status);
    enterPlayback(body.camera_id, body.url, body.seek_second, `Xem lại ${eventId}`);
  } catch (e) {
    toast(`Không xem lại được ${eventId}: ${e.message}`, 'error');
  }
}

async function backToLive() {
  LIVE.playback = null;
  if (LV.btnLive) LV.btnLive.hidden = true;
  await fetchLiveStatus();
  renderStage();
}

/* ---------------------------------------------------------- canvas: vùng + khung đỏ */
function videoRect() {
  const W = el.stage.clientWidth, H = el.stage.clientHeight;
  const vw = el.video.videoWidth, vh = el.video.videoHeight;
  if (!vw || !vh) return null;
  const k = Math.min(W / vw, H / vh);                  // video dùng object-fit: contain
  return { x: (W - vw * k) / 2, y: (H - vh * k) / 2, w: vw * k, h: vh * k };
}

function drawOverlay() {
  const c = LV.canvas;
  if (!c) return;
  const dpr = window.devicePixelRatio || 1;
  const W = el.stage.clientWidth, H = el.stage.clientHeight;
  if (c.width !== Math.round(W * dpr) || c.height !== Math.round(H * dpr)) {
    c.width = Math.round(W * dpr); c.height = Math.round(H * dpr);
  }
  const ctx = c.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
  if (!LIVE.enabled || state.activeVideo || el.video.hidden) return;
  const camId = state.selectedCam;
  const s = LIVE.status[camId];
  const r = videoRect();
  if (!s || !r) return;

  // Vùng nguy hiểm (đỏ đậm khi đang có sự kiện)
  const alarm = (LIVE.ongoing[camId] || new Map()).size > 0;
  const [fw, fh] = s.frame_size || [el.video.videoWidth, el.video.videoHeight];
  (s.zones || []).forEach((z) => {
    if (!z.polygon || z.polygon.length < 3) return;
    ctx.beginPath();
    z.polygon.forEach(([x, y], i) => {
      const px = r.x + x * r.w / fw, py = r.y + y * r.h / fh;
      i ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
    });
    ctx.closePath();
    ctx.fillStyle = alarm ? 'rgba(255,77,79,0.22)' : 'rgba(242,181,68,0.08)';
    ctx.fill();
    ctx.lineWidth = 2;
    ctx.setLineDash(alarm ? [] : [6, 4]);
    ctx.strokeStyle = alarm ? '#FF4D4F' : 'rgba(242,181,68,0.9)';
    ctx.stroke();
    ctx.setLineDash([]);
  });

  // Khung đối tượng: LIVE lấy tin DETECTIONS còn mới; xem lại lấy khung theo giây của video
  let m;
  if (LIVE.playback) {
    m = playbackDetections();
  } else {
    const d = LIVE.detections[camId];
    if (d && performance.now() - d.at <= DETECTION_TTL_MS) m = d.msg;
  }
  if (!m) return;
  const sx = r.w / (m.frame_width || fw), sy = r.h / (m.frame_height || fh);
  ctx.font = '600 12px "Segoe UI", Arial, sans-serif';
  m.boxes.forEach((b) => {
    const [x1, y1, x2, y2] = b.bbox;
    const X = r.x + x1 * sx, Y = r.y + y1 * sy, w = (x2 - x1) * sx, h = (y2 - y1) * sy;
    if (b.inside_zone) {
      ctx.lineWidth = 3; ctx.strokeStyle = '#FF4D4F'; ctx.strokeRect(X, Y, w, h);
      const label = `${b.class_name.toUpperCase()} ${Math.round(b.conf * 100)}%`;
      const tw = ctx.measureText(label).width + 10;
      ctx.fillStyle = '#FF4D4F'; ctx.fillRect(X - 1.5, Math.max(0, Y - 18), tw, 18);
      ctx.fillStyle = '#fff'; ctx.fillText(label, X + 4, Math.max(13, Y - 5));
    } else {
      ctx.lineWidth = 1; ctx.setLineDash([4, 3]); ctx.strokeStyle = 'rgba(160,166,176,0.55)';
      ctx.strokeRect(X, Y, w, h); ctx.setLineDash([]);
    }
  });
}

/* ---------------------------------------------------------- cảnh báo: viền, badge, popup */
function ongoingCount(camId) { return (LIVE.ongoing[camId] || new Map()).size; }

/* Thông tin LIVE cho nút camera (camera.js gọi) */
function liveCamInfo(camId) {
  if (!LIVE.enabled) return null;
  const s = LIVE.status[camId];
  const n = ongoingCount(camId);
  let text = 'Ngoại tuyến';
  if (s && !liveDown(s)) text = `Trực tiếp · ${MODE_LABEL[s.mode] || ''}`;
  else if (s) text = 'MẤT TÍN HIỆU';
  return { text, alarm: n > 0, count: n, down: liveDown(s) };
}

function refreshAlarmUI() {
  el.stage.classList.toggle('alarm', ongoingCount(state.selectedCam) > 0);
  renderCameras();
  drawOverlay();
}

function showPopup(a, updateOnly) {
  if (!LV.stack) return;
  let card = LIVE.popups.get(a.event_id);
  if (!card) {
    if (updateOnly) return;
    card = makeEl('div', 'alert-card');
    LIVE.popups.set(a.event_id, card);
    LV.stack.prepend(card);
  }
  card.innerHTML = '';
  card.style.borderColor = a.color_code || '#FF4D4F';
  card.classList.toggle('escalated', a.type === 'EVENT_ESCALATED' || card.classList.contains('escalated'));
  const head = makeEl('div', 'alert-head');
  head.append(makeEl('span', 'badge badge-danger', card.classList.contains('escalated') ? '⚠ LEO THANG' : '🚨 VI PHẠM'),
    makeEl('b', '', a.camera_id), makeEl('span', 'mono', (a.timestamp || '').slice(11, 19)));
  card.appendChild(head);
  if (a.evidence_image) {
    const img = makeEl('img');
    img.alt = 'Ảnh bằng chứng ' + a.event_id;
    img.src = '/' + a.evidence_image.replace(/^\/+/, '') + '?t=' + Date.now();
    img.addEventListener('error', () => img.remove());
    card.appendChild(img);
  }
  card.appendChild(makeEl('div', 'alert-title', a.violation_name || a.violation_type || ''));
  card.appendChild(makeEl('div', 'alert-meta',
    `${a.event_id} · ${a.severity || ''} · đã kéo dài ${a.duration_seconds ?? 0}s`));
  const row = makeEl('div', 'row');
  const ack = makeEl('button', 'btn btn-sm btn-primary', 'Đã biết');
  ack.type = 'button';
  ack.addEventListener('click', () => { stopRepeat(a.event_id); closePopup(a.event_id); });
  const view = makeEl('button', 'btn btn-sm', 'Xem camera');
  view.type = 'button';
  view.addEventListener('click', () => { LIVE.playback = null; selectCamera(a.camera_id); });
  const replay = makeEl('button', 'btn btn-sm', '⏪ Xem lại');
  replay.type = 'button';
  replay.addEventListener('click', () => openEventPlayback(a.event_id));
  row.append(ack, view, replay);
  card.appendChild(row);
}

function closePopup(eventId) {
  const card = LIVE.popups.get(eventId);
  if (card) card.remove();
  LIVE.popups.delete(eventId);
}

/* ---------------------------------------------------------- âm báo (Web Audio, không cần file) */
function toggleSound() {
  const s = LIVE.sound;
  if (!s.ctx) {
    try { s.ctx = new (window.AudioContext || window.webkitAudioContext)(); } catch (e) {
      toast('Trình duyệt không hỗ trợ âm báo.', 'error'); return;
    }
  }
  s.enabled = !s.enabled;
  if (s.enabled) { s.ctx.resume(); beep(); } else { s.repeatIds.clear(); updateRepeatTimer(); }
  LV.btnSound.textContent = s.enabled ? '🔔 Âm báo: BẬT' : '🔕 Bật âm báo';
  LV.btnSound.classList.toggle('btn-wake-on', s.enabled);
}

function beep() {
  const s = LIVE.sound;
  if (!s.enabled || !s.ctx) return;
  const t = s.ctx.currentTime;
  [[880, 0], [660, 0.28]].forEach(([f, dt]) => {
    const o = s.ctx.createOscillator(), g = s.ctx.createGain();
    o.type = 'square'; o.frequency.value = f; g.gain.value = 0.06;
    o.connect(g); g.connect(s.ctx.destination);
    o.start(t + dt); o.stop(t + dt + 0.22);
  });
}

function playAlarm(a) {
  if (a.sound === 'repeat') { LIVE.sound.repeatIds.add(a.event_id); updateRepeatTimer(); beep(); }
  else if (a.sound === 'once') beep();
}

function stopRepeat(eventId) { LIVE.sound.repeatIds.delete(eventId); updateRepeatTimer(); }

function updateRepeatTimer() {
  const s = LIVE.sound;
  if (s.repeatIds.size && !s.timer) s.timer = setInterval(beep, 2000);
  if (!s.repeatIds.size && s.timer) { clearInterval(s.timer); s.timer = null; }
}
