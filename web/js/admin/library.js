/* =========================================================
   QUẢN TRỊ – 8.2 Thư viện video: xem trước, đặt làm video nền, phát ngay / hẹn giờ, xóa
   ========================================================= */
const L = { timer: null, recs: [], unused: new Set() };

function initLibrary() {
  $a('libCam').addEventListener('change', renderLibrary);
  $a('libKind').addEventListener('change', renderLibrary);
  $a('btnCleanEvidence').addEventListener('click', cleanEvidence);
}

/* Task 12: dung lượng data/videos + storage/evidence, video không dùng */
async function loadStorage() {
  try {
    const s = await api('/storage');
    $a('stVideos').textContent = `🎞 Video: ${s.videos.count} file · ${fmtSize(s.videos.bytes)}`;
    $a('stEvidence').textContent = `🖼 Ảnh bằng chứng: ${s.evidence.count} file · ${fmtSize(s.evidence.bytes)}`;
    L.unused = new Set(s.unused_recordings.map((r) => r.recording_id));
    const ub = s.unused_recordings.reduce((a, r) => a + r.bytes, 0);
    $a('stUnused').textContent = s.unused_recordings.length
      ? `⚠ ${s.unused_recordings.length} video không dùng (${fmtSize(ub)}) – chọn lọc "Video không dùng" để xem/xóa` : '✓ Không có video thừa';
  } catch (e) { if (e.status !== 401) $a('stVideos').textContent = 'Không đọc được dung lượng: ' + e.message; }
}

async function cleanEvidence() {
  const inp = numInput(30, 1);
  inp.min = 1;
  const info = mk('p', 'hint', '');
  const check = async () => {
    try {
      const s = await api(`/storage?days=${Number(inp.value) || 30}`);
      info.textContent = `${s.old_evidence.count} ảnh (${fmtSize(s.old_evidence.bytes)}) của sự kiện ĐÃ XỬ LÝ cũ hơn ${s.old_evidence.days} ngày sẽ bị xóa. Sự kiện vẫn giữ trong hệ thống.`;
    } catch (e) { info.textContent = e.message; }
  };
  inp.addEventListener('change', check);
  check();
  const body = mk('div');
  body.append(field('Xóa ảnh bằng chứng của sự kiện đã xử lý cũ hơn (ngày)', inp), info);
  const ok = await openDialog({ title: 'Dọn ảnh bằng chứng cũ', body,
    buttons: [{ label: 'Hủy', value: null }, { label: 'Xóa ảnh cũ', cls: 'btn-danger', value: 'ok' }] });
  if (!ok) return;
  try {
    const r = await api('/storage/cleanup-evidence', { method: 'POST', body: { days: Number(inp.value) || 30 } });
    toast(`Đã xóa ${r.removed.length} ảnh, giải phóng ${fmtSize(r.freed_bytes)}`, 'success');
    loadStorage();
  } catch (e) { toast(e.message, 'error'); }
}

async function loadLibrary() {
  clearTimeout(L.timer);
  try { L.recs = await api('/recordings'); } catch (e) { if (e.status !== 401) toast('Không tải được thư viện: ' + e.message, 'error'); }
  await loadStorage();
  renderLibrary();
  const busy = L.recs.some((r) => r.status === 'processing');
  if (!$a('libraryView').hidden) L.timer = setTimeout(loadLibrary, busy ? 1500 : 5000);
}

function fillCameraFilter(sel, allLabel) {
  const keep = sel.value;
  sel.innerHTML = `<option value="">${allLabel}</option>`;
  A.cameras.forEach((c) => sel.add(new Option(`${c.camera_id} – ${c.name || ''}`, c.camera_id)));
  sel.value = keep;
}

function renderLibrary() {
  const cam = $a('libCam').value, kind = $a('libKind').value;
  const recs = L.recs.filter((r) => (!cam || r.camera_id === cam)
    && (!kind || (kind === 'unused' ? L.unused.has(r.recording_id) : r.kind === kind)));
  const list = $a('libList');
  $a('libCount').textContent = recs.length;
  list.innerHTML = '';
  if (!recs.length) { list.appendChild(mk('div', 'empty', 'Không có video nào phù hợp.')); return; }
  recs.forEach((r) => list.appendChild(libCard(r)));
}

function libCard(r) {
  const card = mk('div', 'lib-card' + (r.is_playing ? ' playing' : ''));
  const head = mk('div', 'lib-head');
  head.append(mk('b', 'mono', r.recording_id), mk('span', 'kind-tag ' + r.kind, r.kind === 'idle' ? 'NỀN' : 'SỰ CỐ'));
  if (r.is_active_idle) head.appendChild(mk('span', 'tag-active', '★ Video nền đang dùng'));
  if (L.unused.has(r.recording_id)) head.appendChild(mk('span', 'kind-tag', 'không dùng'));
  if (r.is_playing) head.appendChild(mk('span', 'tag-playing', '▶ Đang phát'));
  card.appendChild(head);
  card.appendChild(mk('div', 'lib-file', r.file_name));
  card.appendChild(mk('div', 'vmeta', `${camName(r.camera_id)} · ${fmtDur(r.duration_seconds)} · ${r.width || '?'}x${r.height || '?'}`));
  const [label, cls] = REC_STATUS[r.status] || [r.status, 'st-none'];
  card.appendChild(mk('div', 'vstatus ' + cls, label));
  if (r.notes && r.notes.length) {
    const ul = mk('ul', 'rec-notes');
    r.notes.forEach((n) => ul.appendChild(mk('li', n.level, n.message)));
    card.appendChild(ul);
  }
  const acts = mk('div', 'vactions');
  const ready = r.status === 'ready';
  acts.appendChild(libBtn('▶ Xem trước', '', () => previewVideo(r), !r.url));
  if (r.kind === 'incident') {
    acts.appendChild(libBtn('Phát ngay', 'btn-primary', () => playNow(r), !ready));
    acts.appendChild(libBtn('Hẹn giờ', '', () => scheduleLater(r), !ready));
  } else if (!r.is_active_idle) {
    acts.appendChild(libBtn('Đặt làm video nền', 'btn-primary', () => setIdle(r), !ready));
  }
  if ((r.notes || []).some((n) => n.type === 'resolution')) {
    acts.appendChild(libBtn('✎ Vẽ lại vùng', 'btn-warning', () => openZoneEditor(r.camera_id, r.recording_id), !ready));
  }
  const why = r.is_playing ? 'Video đang phát' : r.is_active_idle ? 'Đang là video nền của camera'
    : r.status === 'processing' ? 'Đang xử lý' : '';
  const del = libBtn('Xóa', 'btn-danger', () => deleteRec(r), !!why);
  if (why) del.title = `Không xóa được: ${why}`;
  acts.appendChild(del);
  card.appendChild(acts);
  return card;
}

function libBtn(text, cls, fn, disabled) {
  const b = mk('button', 'btn btn-sm ' + cls, text);
  b.type = 'button';
  b.disabled = !!disabled;
  b.addEventListener('click', async () => { b.disabled = true; try { await fn(); } finally { b.disabled = false; } });
  return b;
}

function previewVideo(r) {
  const v = document.createElement('video');
  v.src = r.url; v.controls = true; v.autoplay = true; v.muted = true; v.className = 'dlg-video';
  openDialog({ title: `${r.recording_id} · ${r.file_name}`, body: v, wide: true });
}

async function playNow(r) {
  try {
    const mode = await askConflict(r.camera_id, '', r.duration_seconds);
    if (!mode) return;
    const res = await api('/schedules', { method: 'POST', body: { camera_id: r.camera_id, recording_id: r.recording_id, mode } });
    toast(`Đã lên lịch ${res.schedule_id}: ${r.recording_id} ${mode === 'replace' ? '(thay thế ngay)' : '(phát ngay / xếp sau)'}`, 'success');
    afterScheduleChange();
  } catch (e) { toast(e.message, 'error'); }
}

async function scheduleLater(r) {
  const wrap = mk('div', 'form-grid');
  const lab = mk('label', 'span2', 'Phát lúc');
  const inp = document.createElement('input');
  inp.type = 'datetime-local'; inp.step = 1;
  const soon = new Date(Date.now() + 5 * 60000);
  inp.value = localInputValue(soon); inp.min = localInputValue(new Date());
  lab.appendChild(inp);
  const info = mk('p', 'hint span2', '');
  wrap.append(lab, info);
  const check = async () => {
    try {
      const p = await api('/schedules/preview', { method: 'POST', body: { camera_id: r.camera_id, start_at: inp.value, duration_seconds: r.duration_seconds || 0 } });
      info.textContent = p.busy ? `⚠ Camera bận tới ${fmtTime(p.busy_until)} → sẽ xếp sau, dự kiến phát ${fmtTime(p.expected_start)} → ${fmtTime(p.expected_end)}`
        : `Dự kiến phát ${fmtTime(p.expected_start)} → ${fmtTime(p.expected_end)}`;
      info.className = 'hint span2' + (p.busy ? ' st-busy' : '');
    } catch (e) { info.textContent = e.message; info.className = 'hint span2 st-err'; }
  };
  inp.addEventListener('change', check);
  check();
  const ok = await openDialog({
    title: `Hẹn giờ phát ${r.recording_id} (${r.camera_id})`, body: wrap,
    buttons: [{ label: 'Hủy', value: null }, {
      label: 'Lên lịch', cls: 'btn-primary', value: 'ok',
      validate: () => { if (!inp.value || new Date(inp.value) < new Date(Date.now() - 60000)) { info.textContent = 'Không được chọn thời điểm trong quá khứ.'; info.className = 'hint span2 st-err'; return false; } return true; },
    }],
  });
  if (!ok) return;
  try {
    const res = await api('/schedules', { method: 'POST', body: { camera_id: r.camera_id, recording_id: r.recording_id, start_at: inp.value, mode: 'queue' } });
    toast(`Đã hẹn giờ ${res.schedule_id} lúc ${fmtTime(res.schedule.start_at, true)}`, 'success');
    afterScheduleChange();
  } catch (e) { toast(e.message, 'error'); }
}

async function setIdle(r) {
  const ok = await openDialog({
    title: 'Đặt làm video nền', body: `${r.camera_id} sẽ chuyển sang phát ${r.recording_id} (${r.file_name}) làm video nền ngay.`,
    buttons: [{ label: 'Hủy', value: null }, { label: 'Đặt làm video nền', cls: 'btn-primary', value: 'ok' }],
  });
  if (!ok) return;
  try {
    await api(`/recordings/${r.recording_id}/set-idle`, { method: 'POST' });
    toast(`${r.recording_id} là video nền mới của ${r.camera_id}`, 'success');
    loadLibrary(); loadCameras();
  } catch (e) { toast(e.message, 'error'); }
}

async function deleteRec(r) {
  const ok = await openDialog({
    title: `Xóa ${r.recording_id}?`,
    body: `Xóa vĩnh viễn video ${r.file_name} khỏi thư viện và khỏi ổ đĩa. Sự kiện cũ đã ghi nhận trên video này sẽ không xem lại được nữa. Không thể hoàn tác.`,
    buttons: [{ label: 'Hủy', value: null }, { label: 'Xóa vĩnh viễn', cls: 'btn-danger', value: 'ok' }],
  });
  if (!ok) return;
  try {
    const res = await api(`/recordings/${r.recording_id}`, { method: 'DELETE' });
    toast(`Đã xóa ${r.recording_id}` + (res.events_without_video ? ` (${res.events_without_video} sự kiện cũ không còn video)` : ''), 'success');
    loadLibrary(); loadRecordings();
  } catch (e) { toast(e.message, 'error'); }
}

function afterScheduleChange() {
  loadLibrary(); loadCameras();
  if (typeof loadSchedules === 'function') loadSchedules();
}
