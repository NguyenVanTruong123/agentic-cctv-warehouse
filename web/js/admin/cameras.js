/* =========================================================
   QUẢN TRỊ – 8.4 Camera: bật / tắt / khởi động lại, tốc độ, sửa cấu hình, thêm camera
   ========================================================= */
const C = { options: null };
const STATE_VI = { RUNNING: 'Đang chạy', STOPPED: 'Đã tắt', NO_SIGNAL: 'Mất tín hiệu', ERROR: 'Lỗi' };
const SPEEDS = [0.5, 1, 2, 4];

function initCameras() {
  $a('btnAddCam').addEventListener('click', () => editCamera(null));
}

function renderCameraGrid() {
  const grid = $a('camGrid');
  if (!grid) return;
  grid.innerHTML = '';
  A.cameras.forEach((c) => grid.appendChild(camCard(c)));
  if (!A.cameras.length) grid.appendChild(mk('div', 'empty', 'Chưa có camera nào.'));
}

function camCard(c) {
  const down = !c.state || c.state !== 'RUNNING';
  const card = mk('div', 'cam-admin' + (down ? ' down' : ''));
  const head = mk('div', 'lib-head');
  head.append(mk('b', '', c.camera_id), mk('span', 'st st-' + (c.state === 'RUNNING' ? 'PLAYING' : c.state === 'STOPPED' ? 'CANCELLED' : 'MISSED'),
    STATE_VI[c.state] || c.state || 'Chưa chạy'));
  if ((c.ongoing_event_ids || []).length) head.appendChild(mk('span', 'tag-alarm', `🚨 ${c.ongoing_event_ids.length} sự kiện`));
  card.appendChild(head);
  card.appendChild(mk('div', 'lib-file', c.name || ''));
  if (c.location) card.appendChild(mk('div', 'vmeta', c.location));
  const lines = [
    c.state === 'RUNNING' ? `${c.mode === 'incident' ? '▶ Video sự cố' : 'Video nền'}: ${c.recording_id || (c.source != null ? 'nguồn trực tiếp' : '—')}` : null,
    c.last_error ? `⚠ ${c.last_error}` : null,
    `Nguồn: ${c.source == null ? 'video (nền + sự cố)' : c.source === 0 || /^\d+$/.test(String(c.source)) ? 'webcam ' + c.source : c.source}`,
    `Vùng: ${(c.zones || []).map((z) => `${z.zone_id} (${(z.rules || []).map((r) => r.violation_type).join(', ') || 'luật mặc định'})`).join('; ') || 'chưa vẽ'}`,
    `Mức độ: ${c.severity || 'theo loại vi phạm'} · Kết thúc sau ${c.gap_seconds ?? 5}s sạch · Leo thang: ${c.escalate_after_seconds ? c.escalate_after_seconds + 's' : 'theo mức độ'}`,
    `Hàng chờ: ${(c.queue || []).length}`,
  ].filter(Boolean);
  const ul = mk('ul', 'cam-lines');
  lines.forEach((t) => ul.appendChild(mk('li', t.startsWith('⚠') ? 'st-err' : '', t)));
  card.appendChild(ul);

  const acts = mk('div', 'vactions');
  if (c.state === 'STOPPED' || !c.state) acts.appendChild(libBtn('▶ Bật', 'btn-primary', () => camAction(c, 'start')));
  else acts.appendChild(libBtn('■ Tắt', 'btn-danger', () => camAction(c, 'stop', `Tắt ${c.camera_id}? Sự kiện đang diễn ra sẽ được chốt kết thúc.`)));
  acts.appendChild(libBtn('⟲ Khởi động lại', '', () => camAction(c, 'restart'), !c.state || c.state === 'STOPPED'));
  const sp = document.createElement('select');
  sp.className = 'speed-sel';
  sp.title = 'Tốc độ phát (demo)';
  SPEEDS.forEach((s) => sp.add(new Option(`x${s}`, s)));
  if (c.speed && !SPEEDS.includes(c.speed)) sp.add(new Option(`x${c.speed}`, c.speed));
  sp.value = String(c.speed || 1);
  sp.disabled = c.state !== 'RUNNING';
  sp.addEventListener('change', () => camAction(c, 'speed', null, { speed: Number(sp.value) }));
  acts.appendChild(sp);
  acts.appendChild(libBtn('✎ Sửa', '', () => editCamera(c)));
  card.appendChild(acts);
  return card;
}

async function camAction(c, action, confirmText, body) {
  if (confirmText) {
    const ok = await openDialog({ title: 'Xác nhận', body: confirmText,
      buttons: [{ label: 'Hủy', value: null }, { label: 'Đồng ý', cls: 'btn-danger', value: 'ok' }] });
    if (!ok) return;
  }
  try {
    const res = await api(`/cameras/${c.camera_id}/${action}`, { method: 'POST', body: body || {} });
    toast(action === 'speed' ? `${c.camera_id}: tốc độ x${res.speed}` : `${c.camera_id}: ${STATE_VI[res.state] || res.state}`, 'success');
  } catch (e) { toast(e.message, 'error'); }
  loadCameras();
}

/* ---------- Form sửa / thêm camera ---------- */
function field(label, input, hint, cls) {
  const l = mk('label', cls || '', label);
  l.appendChild(input);
  if (hint) l.appendChild(mk('small', 'hint', hint));
  return l;
}
function textInput(value, ph) { const i = document.createElement('input'); i.type = 'text'; i.value = value ?? ''; if (ph) i.placeholder = ph; return i; }
function numInput(value, step, ph) { const i = document.createElement('input'); i.type = 'number'; i.step = step || 'any'; i.value = value ?? ''; if (ph) i.placeholder = ph; return i; }
function selectInput(options, value) {
  const s = document.createElement('select');
  options.forEach(([v, t]) => s.add(new Option(t, v)));
  s.value = value ?? '';
  return s;
}

async function editCamera(c) {
  if (!C.options) { try { C.options = await api('/options'); } catch (e) { toast(e.message, 'error'); return; } }
  const isNew = !c;
  c = c || { detector: 'obstacle', obstacle_model: 'pallet', violation_type: 'PATHWAY_OBSTRUCTION', gap_seconds: 5, fps_sample_rate: 1, frame_size: [1280, 720] };
  const f = {
    camera_id: textInput(c.camera_id, 'VD: CAM-04'),
    name: textInput(c.name), location: textInput(c.location),
    fw: numInput((c.frame_size || [])[0], 1), fh: numInput((c.frame_size || [])[1], 1),
    source: textInput(c.source ?? '', 'để trống = video; 0 = webcam; rtsp://...'),
    detector: selectInput([['obstacle', 'Vật cản'], ['person', 'Người vào vùng cấm'], ['ppe', 'Không mặc áo bảo hộ']], c.detector),
    obstacle_model: selectInput([['pallet', 'Model pallet (tự train)'], ['coco', 'COCO (ghế, vali…)']], c.obstacle_model || 'pallet'),
    violation_type: selectInput(C.options.violation_types.map((v) => [v, v]), c.violation_type),
    severity: selectInput([['', 'Theo loại vi phạm'], ...C.options.severities.map((s) => [s, s])], c.severity || ''),
    gap_seconds: numInput(c.gap_seconds ?? 5, 1),
    escalate_after_seconds: numInput(c.escalate_after_seconds ?? '', 1, 'trống = theo mức độ'),
    fps_sample_rate: numInput(c.fps_sample_rate ?? 1, 0.1),
    detector_mode: selectInput([['live', 'Live – chạy YOLO trực tiếp'], ['replay', 'Replay – đọc kết quả tính sẵn (máy yếu)']],
      c.detector_mode || 'live'),
  };
  const form = mk('div', 'form-grid');
  if (isNew) form.append(field('Mã camera *', f.camera_id, 'Chữ in hoa, số, "-" (VD CAM-04)'),
    field('Độ phân giải video (rộng × cao)', (() => { const s = mk('span', 'inline'); s.append(f.fw, mk('span', '', '×'), f.fh); return s; })()));
  form.append(field('Tên camera *', f.name, null, isNew ? '' : 'span2'), field('Vị trí', f.location, null, isNew ? '' : 'span2'));
  form.append(field('Nguồn trực tiếp', f.source, 'Có nguồn thì camera đọc RTSP/webcam thay cho video nền', 'span2'));
  form.append(field('Phát hiện mặc định', f.detector), field('Model vật cản', f.obstacle_model),
    field('Loại vi phạm mặc định', f.violation_type), field('Mức độ (ghi đè)', f.severity),
    field('Kết thúc sự kiện sau (giây sạch)', f.gap_seconds), field('Leo thang sau (giây)', f.escalate_after_seconds),
    field('Số frame phân tích / giây', f.fps_sample_rate),
    field('Chế độ phát hiện', f.detector_mode, 'Replay cần chạy trước: python scripts/build_timelines.py'));
  const zones = (c.zones || []);
  form.appendChild(mk('p', 'hint span2', zones.length
    ? `Vùng nguy hiểm: ${zones.map((z) => `${z.zone_id} – ${(z.rules || []).map((r) => r.detector + '→' + r.violation_type).join(', ') || 'dùng luật mặc định ở trên'}`).join(' | ')}. Vẽ lại vùng / sửa luật từng vùng ở mục "Vẽ vùng" (8c).`
    : 'Camera chưa có vùng nguy hiểm: chỉ phát video, chưa phát hiện vi phạm. Vẽ vùng ở mục "Vẽ vùng" (8c). "Phát hiện / Loại vi phạm mặc định" dùng cho vùng chưa có luật riêng.'));
  const err = mk('small', 'err span2', '');
  form.appendChild(err);

  const payload = () => {
    const p = {
      name: f.name.value, location: f.location.value, source: f.source.value.trim(),
      detector: f.detector.value, obstacle_model: f.obstacle_model.value, violation_type: f.violation_type.value,
      severity: f.severity.value, gap_seconds: f.gap_seconds.value, escalate_after_seconds: f.escalate_after_seconds.value,
      fps_sample_rate: f.fps_sample_rate.value, detector_mode: f.detector_mode.value,
    };
    if (isNew) { p.camera_id = f.camera_id.value.trim().toUpperCase(); p.frame_size = [Number(f.fw.value), Number(f.fh.value)]; }
    return p;
  };
  let saved = null;
  await openDialog({
    title: isNew ? 'Thêm camera' : `Sửa ${c.camera_id}`, body: form, wide: true,
    buttons: [{ label: 'Hủy', value: null }, {
      label: isNew ? 'Thêm camera' : 'Lưu & nạp lại camera', cls: 'btn-primary', value: 'ok',
      validate: async () => {
        err.textContent = '';
        try {
          saved = isNew ? await api('/cameras', { method: 'POST', body: payload() })
            : await api(`/cameras/${c.camera_id}`, { method: 'PUT', body: payload() });
          return true;
        } catch (e) { err.textContent = e.message; return false; }
      },
    }],
  });
  if (saved) {
    toast(isNew ? `Đã thêm ${saved.camera.camera_id}` : `Đã lưu ${c.camera_id} và nạp lại cấu hình`, 'success');
    loadCameras();
  }
}
