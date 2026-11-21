/* =========================================================
   QUẢN TRỊ – 8.3 Bảng lịch phát (Chờ / Đang phát / Đã phát / Bị ngắt / Bỏ lỡ / Đã hủy)
   ========================================================= */
const S = { timer: null, loading: false };

function initSchedules() {
  $a('fCam').addEventListener('change', loadSchedules);
  $a('fStatus').addEventListener('change', loadSchedules);
  $a('btnRefresh').addEventListener('click', () => { loadCameras(); loadSchedules(); });
}

async function loadCameras() {
  try {
    A.cameras = await api('/cameras');
  } catch (e) { return; }
  const sel = $a('uCam');
  const keep = sel.value;
  sel.innerHTML = '';
  A.cameras.forEach((c) => sel.add(new Option(`${c.camera_id} – ${c.name || ''}`, c.camera_id)));
  if (keep) sel.value = keep;
  const f = $a('fCam');
  const keepF = f.value;
  f.innerHTML = '<option value="">Tất cả camera</option>';
  A.cameras.forEach((c) => f.add(new Option(c.camera_id, c.camera_id)));
  f.value = keepF;
  renderCamStrip();
  if (typeof renderCameraGrid === 'function') renderCameraGrid();
  if (typeof fillCameraFilter === 'function') fillCameraFilter($a('libCam'), 'Tất cả camera');
}

function renderCamStrip() {
  const strip = $a('camStrip');
  strip.innerHTML = '';
  A.cameras.forEach((c) => {
    const down = !c.state || ['NO_SIGNAL', 'STOPPED', 'ERROR'].includes(c.state);
    const card = mk('div', 'cam-card' + (down ? ' down' : c.mode === 'incident' ? ' incident' : ''));
    card.appendChild(mk('b', '', c.camera_id));
    card.appendChild(mk('small', '', down ? (c.state || 'STOPPED')
      : `${c.mode === 'incident' ? '▶ Video sự cố' : 'Video nền'} · ${c.recording_id || ''}`));
    card.appendChild(mk('small', '', `Hàng chờ: ${(c.queue || []).length}`));
    strip.appendChild(card);
  });
}

async function loadSchedules() {
  if (S.loading) return;
  S.loading = true;
  clearTimeout(S.timer);
  try {
    const qs = new URLSearchParams();
    if ($a('fCam').value) qs.set('camera_id', $a('fCam').value);
    if ($a('fStatus').value) qs.set('status', $a('fStatus').value);
    qs.set('limit', '100');
    renderSchedules(await api('/schedules?' + qs));
  } catch (e) {
    if (e.status !== 401) toast('Không tải được lịch phát: ' + e.message, 'error');
  } finally {
    S.loading = false;
    S.timer = setTimeout(loadSchedules, 3000);
  }
}

function renderSchedules(rows) {
  const body = $a('schedBody');
  body.innerHTML = '';
  if (!rows.length) {
    const tr = mk('tr');
    const td = mk('td', '', 'Chưa có lịch phát nào.');
    td.colSpan = 7; td.style.color = 'var(--muted)';
    tr.appendChild(td); body.appendChild(tr);
    return;
  }
  rows.forEach((r) => {
    const tr = mk('tr', r.status === 'PLAYING' ? 'playing' : '');
    tr.appendChild(mk('td', 'mono', r.schedule_id));
    tr.appendChild(mk('td', '', r.camera_id));
    const v = mk('td');
    v.append(mk('span', 'mono', r.recording_id), mk('small', '', `${r.file_name || ''} · ${fmtDur(r.duration_seconds)}`));
    tr.appendChild(v);
    tr.appendChild(mk('td', 'mono', fmtTime(r.start_at)));
    const t = mk('td', 'mono');
    if (r.status === 'PENDING') {
      t.textContent = r.expected_start ? `${fmtTime(r.expected_start)} → ${fmtTime(r.expected_end)}` : '—';
      t.appendChild(mk('small', '', r.queue_state === 'QUEUED' ? 'đang xếp hàng' : r.recording_status !== 'ready' ? 'chờ xử lý video' : 'dự kiến'));
    } else {
      t.textContent = r.started_at ? `${fmtTime(r.started_at)} → ${r.ended_at ? fmtTime(r.ended_at) : '…'}` : '—';
      t.appendChild(mk('small', '', 'thực tế'));
    }
    tr.appendChild(t);
    const st = mk('td');
    st.appendChild(mk('span', 'st st-' + r.status, r.status_vi));
    tr.appendChild(st);
    const act = mk('td');
    const box = mk('div', 'actions');
    if (r.status === 'PENDING') box.appendChild(actionBtn('Hủy', 'btn-danger', () => cancelSchedule(r, 'Hủy lịch')));
    else if (r.status === 'PLAYING') box.appendChild(actionBtn('Dừng', 'btn-danger', () => cancelSchedule(r, 'Dừng video đang phát của')));
    else box.appendChild(actionBtn('Phát lại', '', () => replaySchedule(r)));
    act.appendChild(box);
    tr.appendChild(act);
    body.appendChild(tr);
  });
}

function actionBtn(text, cls, fn) {
  const b = mk('button', 'btn btn-sm ' + cls, text);
  b.type = 'button';
  b.addEventListener('click', async () => { b.disabled = true; try { await fn(); } finally { b.disabled = false; } });
  return b;
}

async function cancelSchedule(r, verb) {
  const ok = await openDialog({ title: 'Xác nhận', body: `${verb} ${r.schedule_id} (${r.camera_id} · ${r.recording_id})?`,
    buttons: [{ label: 'Không', value: null }, { label: verb.split(' ')[0], cls: 'btn-danger', value: 'ok' }] });
  if (!ok) return;
  try {
    const res = await api(`/schedules/${r.schedule_id}/cancel`, { method: 'POST' });
    toast(res.action === 'stopped' ? `Đã dừng ${r.schedule_id}` : `Đã hủy ${r.schedule_id}`, 'success');
  } catch (e) { toast(e.message, 'error'); }
  loadSchedules(); loadCameras();
}

async function replaySchedule(r) {
  try {
    const res = await api(`/schedules/${r.schedule_id}/replay`, { method: 'POST' });
    toast(`Đã tạo lịch phát lại ${res.schedule_id} (${r.recording_id})`, 'success');
  } catch (e) { toast(e.message, 'error'); }
  loadSchedules(); loadCameras();
}
