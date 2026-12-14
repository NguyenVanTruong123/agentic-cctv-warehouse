/* =========================================================
   QUẢN TRỊ – 8.5 Vẽ vùng nguy hiểm + 11.1 chọn luật cho từng vùng
   - Ảnh nền: 1 frame video nền ở độ phân giải GỐC (API /cameras/{id}/frame).
   - Tọa độ lưu theo độ phân giải gốc (ảnh hiển thị thu nhỏ -> chia/nhân tỉ lệ).
   ========================================================= */
const Z = {
  cam: null, frameSize: null, img: null, recId: null, zones: [], sel: 0,
  drag: null, dirty: false, opts: null, k: 1,
};
const ZONE_COLORS = ['#FF4D4F', '#F2B544', '#35C98A', '#3B82F6', '#A855F7', '#EC4899'];
const HIT_PX = 10;

function initZones() {
  const cv = $a('zCanvas');
  cv.addEventListener('mousedown', zoneMouseDown);
  window.addEventListener('mousemove', zoneMouseMove);
  window.addEventListener('mouseup', () => { if (Z.drag) { Z.drag = null; renderZoneList(); } });
  cv.addEventListener('dblclick', zoneDeletePoint);
  cv.addEventListener('contextmenu', (e) => { e.preventDefault(); zoneDeletePoint(e); });
  $a('zCam').addEventListener('change', async () => {
    if (Z.dirty && !(await confirmDiscard())) { $a('zCam').value = Z.cam; return; }
    loadZoneEditor($a('zCam').value);
  });
  $a('zReload').addEventListener('click', () => loadFrame(Z.recId));
  $a('zAdd').addEventListener('click', addZone);
  $a('zSave').addEventListener('click', saveZones);
  if (window.ResizeObserver) new ResizeObserver(() => drawZones()).observe($a('zWrap'));
  window.addEventListener('beforeunload', (e) => { if (Z.dirty) { e.preventDefault(); e.returnValue = ''; } });
}

async function confirmDiscard() {
  return !!(await openDialog({ title: 'Chưa lưu vùng', body: `Các thay đổi vùng của ${Z.cam} chưa được lưu. Bỏ thay đổi?`,
    buttons: [{ label: 'Ở lại', value: null }, { label: 'Bỏ thay đổi', cls: 'btn-danger', value: 'ok' }] }));
}

/* Mở trình vẽ vùng (từ tab hoặc từ cảnh báo "sai độ phân giải" của thư viện) */
async function openZoneEditor(cameraId, recordingId) {
  const cam = cameraId || Z.cam || (A.cameras[0] && A.cameras[0].camera_id);
  Z.cam = cam;                     // để showTab không tự nạp camera mặc định (tránh nạp 2 lần)
  await showTab('zones');
  await loadZoneEditor(cam, recordingId);
}

async function loadZoneEditor(cameraId, recordingId) {
  if (!Z.opts) { try { Z.opts = await api('/options'); } catch (e) { toast(e.message, 'error'); return; } }
  fillCameraFilter($a('zCam'), '— chọn camera —');
  if (!cameraId) return;
  $a('zCam').value = cameraId;
  const cam = A.cameras.find((c) => c.camera_id === cameraId);
  if (!cam) return;
  Z.cam = cameraId; Z.dirty = false; Z.sel = 0; $a('zErr').textContent = '';
  // Lấy vùng đầy đủ (kèm polygon) từ cấu hình hiển thị của web xem
  const st = await (await fetch('/api/v1/cameras/status', { cache: 'no-store' })).json();
  const full = (st.cameras || []).find((c) => c.camera_id === cameraId) || {};
  const rules = {};
  (cam.zones || []).forEach((z) => { rules[z.zone_id] = z.rules || []; });
  Z.zones = (full.zones || []).map((z) => ({
    zone_id: z.zone_id, name: z.name || z.zone_id, polygon: (z.polygon || []).map((p) => [p[0], p[1]]),
    rules: JSON.parse(JSON.stringify(rules[z.zone_id] || [])),
  }));
  Z.cfgSize = cam.frame_size || full.frame_size || null;
  Z.frameSize = Z.cfgSize ? [...Z.cfgSize] : [1280, 720];
  await loadFrame(recordingId);
  renderZoneList();
}

async function loadFrame(recordingId) {
  const warn = $a('zWarn');
  warn.hidden = true;
  const qs = new URLSearchParams({ second: $a('zSec').value || 1 });
  if (recordingId) qs.set('recording_id', recordingId);
  try {
    const res = await fetch(`/api/v1/admin/cameras/${Z.cam}/frame?${qs}`, { credentials: 'same-origin' });
    if (res.status === 401) { A.onUnauthorized && A.onUnauthorized(); return; }
    if (!res.ok) throw new Error((await res.json()).detail);
    const w = +res.headers.get('X-Frame-Width'), h = +res.headers.get('X-Frame-Height');
    Z.recId = res.headers.get('X-Recording-Id');
    const url = URL.createObjectURL(await res.blob());
    const img = new Image();
    await new Promise((ok, fail) => { img.onload = ok; img.onerror = fail; img.src = url; });
    Z.img = img;
    if (Z.cfgSize && (Z.cfgSize[0] !== w || Z.cfgSize[1] !== h)) {
      // Video khác độ phân giải lúc vẽ vùng cũ -> quy đổi vùng cũ sang khung mới để vẽ lại
      const sx = w / Z.cfgSize[0], sy = h / Z.cfgSize[1];
      Z.zones.forEach((z) => { z.polygon = z.polygon.map(([x, y]) => [Math.round(x * sx), Math.round(y * sy)]); });
      warn.textContent = `⚠ Video ${Z.recId} có độ phân giải ${w}x${h}, khác khung vẽ vùng cũ ${Z.cfgSize[0]}x${Z.cfgSize[1]}. ` +
        'Vùng cũ đã được quy đổi tỉ lệ – kiểm tra, chỉnh lại rồi bấm Lưu.';
      warn.hidden = false;
      Z.dirty = true;
      Z.cfgSize = [w, h];
    }
    Z.frameSize = [w, h];
  } catch (e) {
    Z.img = null; Z.recId = null;
    warn.textContent = `Không lấy được ảnh: ${e.message}. Vẫn có thể vẽ trên khung trống ${Z.frameSize[0]}x${Z.frameSize[1]}.`;
    warn.hidden = false;
  }
  drawZones();
}

/* ---------- vẽ canvas ---------- */
function drawZones() {
  const cv = $a('zCanvas');
  const wrap = $a('zWrap');
  if (!Z.frameSize || !wrap.clientWidth) return;
  const [fw, fh] = Z.frameSize;
  const W = Math.min(wrap.clientWidth, 1100);
  Z.k = W / fw;
  const H = Math.round(fh * Z.k);
  const dpr = window.devicePixelRatio || 1;
  cv.style.width = W + 'px'; cv.style.height = H + 'px';
  cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.fillStyle = '#0c0d0f'; ctx.fillRect(0, 0, W, H);
  if (Z.img) ctx.drawImage(Z.img, 0, 0, W, H);
  else { ctx.fillStyle = '#A0A6B0'; ctx.font = '14px Segoe UI'; ctx.fillText(`Khung trống ${fw}x${fh}`, 12, 22); }
  Z.zones.forEach((z, i) => {
    const color = ZONE_COLORS[i % ZONE_COLORS.length];
    const sel = i === Z.sel;
    const pts = z.polygon.map(([x, y]) => [x * Z.k, y * Z.k]);
    if (pts.length) {
      ctx.beginPath();
      pts.forEach(([x, y], j) => (j ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      if (pts.length >= 3) ctx.closePath();
      ctx.fillStyle = color + (sel ? '44' : '22');
      if (pts.length >= 3) ctx.fill();
      ctx.lineWidth = sel ? 3 : 2; ctx.strokeStyle = color; ctx.setLineDash(sel ? [] : [6, 4]); ctx.stroke(); ctx.setLineDash([]);
      const [lx, ly] = pts[0];
      ctx.font = '600 12px Segoe UI';
      const label = z.name || z.zone_id;
      ctx.fillStyle = color; ctx.fillRect(lx, ly - 18, ctx.measureText(label).width + 10, 18);
      ctx.fillStyle = '#08130F'; ctx.fillText(label, lx + 5, ly - 5);
    }
    if (sel) pts.forEach(([x, y], j) => {
      ctx.beginPath(); ctx.arc(x, y, 6, 0, Math.PI * 2);
      ctx.fillStyle = j === 0 ? '#fff' : color; ctx.fill();
      ctx.lineWidth = 2; ctx.strokeStyle = '#08130F'; ctx.stroke();
    });
  });
}

/* ---------- chuột ---------- */
function canvasPoint(e) {
  const r = $a('zCanvas').getBoundingClientRect();
  const [fw, fh] = Z.frameSize;
  return [Math.max(0, Math.min(fw, Math.round((e.clientX - r.left) / Z.k))),
    Math.max(0, Math.min(fh, Math.round((e.clientY - r.top) / Z.k)))];
}

function hitPoint(p) {
  const tol = HIT_PX / Z.k;
  const order = [Z.sel, ...Z.zones.map((_, i) => i).filter((i) => i !== Z.sel)];   // ưu tiên vùng đang chọn
  for (const zi of order) {
    const z = Z.zones[zi];
    if (!z) continue;
    const pi = z.polygon.findIndex(([x, y]) => Math.hypot(x - p[0], y - p[1]) <= tol);
    if (pi >= 0) return { zi, pi };
  }
  return null;
}

function zoneMouseDown(e) {
  if (e.button !== 0 || !Z.zones.length) return;
  const p = canvasPoint(e);
  const hit = hitPoint(p);
  if (hit) { Z.sel = hit.zi; Z.drag = hit; drawZones(); return; }
  const z = Z.zones[Z.sel];
  if (!z) return;
  // Thêm điểm: chèn vào cạnh gần nhất (sửa vùng dễ hơn), vùng < 3 điểm thì nối tiếp
  let at = z.polygon.length;
  if (z.polygon.length >= 3) {
    let best = Infinity;
    z.polygon.forEach((a, i) => {
      const b = z.polygon[(i + 1) % z.polygon.length];
      const d = segDist(p, a, b);
      if (d < best) { best = d; at = i + 1; }
    });
  }
  z.polygon.splice(at, 0, p);
  Z.drag = { zi: Z.sel, pi: at };
  Z.dirty = true;
  drawZones();
}

function segDist(p, a, b) {
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy || 1)));
  return Math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy));
}

function zoneMouseMove(e) {
  if (!Z.drag) return;
  Z.zones[Z.drag.zi].polygon[Z.drag.pi] = canvasPoint(e);
  Z.dirty = true;
  drawZones();
}

function zoneDeletePoint(e) {
  const hit = hitPoint(canvasPoint(e));
  if (!hit) return;
  Z.zones[hit.zi].polygon.splice(hit.pi, 1);
  Z.sel = hit.zi; Z.dirty = true;
  drawZones(); renderZoneList();
}

/* ---------- danh sách vùng + luật ---------- */
function addZone() {
  const n = Z.zones.length + 1;
  let id = `ZONE_${n}`;
  while (Z.zones.some((z) => z.zone_id === id)) id += '_';
  Z.zones.push({ zone_id: id, name: `Vùng ${n}`, polygon: [], rules: [{ detector: 'person', violation_type: Z.opts.violation_types[0] }] });
  Z.sel = Z.zones.length - 1; Z.dirty = true;
  renderZoneList(); drawZones();
  toast('Đã thêm vùng mới – bấm lên ảnh để chấm điểm.', 'info');
}

function renderZoneList() {
  const list = $a('zList');
  list.innerHTML = '';
  if (!Z.zones.length) list.appendChild(mk('div', 'empty', 'Camera chưa có vùng nguy hiểm. Bấm "+ Thêm vùng".'));
  Z.zones.forEach((z, i) => {
    const color = ZONE_COLORS[i % ZONE_COLORS.length];
    const card = mk('div', 'zone-card' + (i === Z.sel ? ' sel' : ''));
    card.style.borderLeftColor = color;
    card.addEventListener('mousedown', (e) => { if (Z.sel !== i && !e.target.closest('input,select,button')) { Z.sel = i; renderZoneList(); drawZones(); } });
    const head = mk('div', 'zone-head');
    const pick = mk('button', 'btn btn-sm' + (i === Z.sel ? ' btn-primary' : ''), i === Z.sel ? '✎ Đang vẽ' : 'Vẽ vùng này');
    pick.type = 'button';
    pick.addEventListener('click', () => { Z.sel = i; renderZoneList(); drawZones(); });
    head.append(mk('b', '', `${z.polygon.length} điểm`), pick);
    card.appendChild(head);
    const id = textInput(z.zone_id, 'ZONE_...');
    id.addEventListener('input', () => { z.zone_id = id.value.toUpperCase().replace(/[^A-Z0-9_]/g, '_'); id.value = z.zone_id; Z.dirty = true; });
    const name = textInput(z.name);
    name.addEventListener('input', () => { z.name = name.value; Z.dirty = true; drawZones(); });
    card.append(field('Mã vùng', id), field('Tên vùng', name));

    card.appendChild(mk('div', 'zone-sub', 'Luật phát hiện trong vùng'));
    if (!z.rules.length) card.appendChild(mk('small', 'hint', 'Chưa có luật – dùng "phát hiện / loại vi phạm mặc định" của camera.'));
    z.rules.forEach((r, ri) => card.appendChild(ruleRow(z, r, ri)));
    const addRule = mk('button', 'btn btn-sm', '+ Thêm luật');
    addRule.type = 'button';
    addRule.addEventListener('click', () => { z.rules.push({ detector: 'obstacle', model: 'pallet', violation_type: Z.opts.violation_types[0] }); Z.dirty = true; renderZoneList(); });
    const clear = mk('button', 'btn btn-sm', 'Vẽ lại (xóa điểm)');
    clear.type = 'button';
    clear.addEventListener('click', () => { z.polygon = []; Z.sel = i; Z.dirty = true; renderZoneList(); drawZones(); });
    const del = mk('button', 'btn btn-sm btn-danger', 'Xóa vùng');
    del.type = 'button';
    del.addEventListener('click', () => { Z.zones.splice(i, 1); Z.sel = Math.max(0, Math.min(Z.sel, Z.zones.length - 1)); Z.dirty = true; renderZoneList(); drawZones(); });
    const acts = mk('div', 'vactions');
    acts.append(addRule, clear, del);
    card.appendChild(acts);
    list.appendChild(card);
  });
}

function ruleRow(z, r, ri) {
  const row = mk('div', 'rule-row');
  const det = selectInput([['obstacle', 'Vật cản'], ['person', 'Người'], ['ppe', 'Thiếu áo bảo hộ']], r.detector);
  const model = selectInput([['pallet', 'pallet'], ['coco', 'COCO']], r.model || 'pallet');
  model.disabled = r.detector !== 'obstacle';
  const vt = selectInput(Z.opts.violation_types.map((v) => [v, v]), r.violation_type);
  const sev = selectInput([['', 'mức theo loại'], ...Z.opts.severities.map((s) => [s, s])], r.severity || '');
  det.addEventListener('change', () => { r.detector = det.value; if (det.value === 'obstacle') r.model = r.model || 'pallet'; else delete r.model; Z.dirty = true; renderZoneList(); });
  model.addEventListener('change', () => { r.model = model.value; Z.dirty = true; });
  vt.addEventListener('change', () => { r.violation_type = vt.value; Z.dirty = true; });
  sev.addEventListener('change', () => { if (sev.value) r.severity = sev.value; else delete r.severity; Z.dirty = true; });
  const rm = mk('button', 'icon-btn', '✕');
  rm.type = 'button'; rm.title = 'Xóa luật';
  rm.addEventListener('click', () => { z.rules.splice(ri, 1); Z.dirty = true; renderZoneList(); });
  row.append(det, model, vt, sev, rm);
  return row;
}

async function saveZones() {
  const err = $a('zErr');
  err.textContent = '';
  const bad = Z.zones.find((z) => z.polygon.length < 3);
  if (bad) { err.textContent = `Vùng ${bad.zone_id} cần ít nhất 3 điểm.`; return; }
  try {
    const res = await api(`/cameras/${Z.cam}/zones`, { method: 'PUT', body: { frame_size: Z.frameSize, zones: Z.zones } });
    Z.dirty = false; Z.cfgSize = res.frame_size; $a('zWarn').hidden = true;
    toast(`Đã lưu ${res.zones.length} vùng cho ${Z.cam} – camera đã nạp lại`, 'success');
    loadCameras();
  } catch (e) { err.textContent = e.message; }
}
