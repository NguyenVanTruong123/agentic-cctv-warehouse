/* =========================================================
   QUẢN TRỊ – 8.1 Upload & lên lịch, danh sách video (trạng thái xử lý)
   ========================================================= */
const U = { duration: null, previewTimer: null, recTimer: null, uploading: false };

function initUpload() {
  const f = $a('uploadForm');
  f.addEventListener('submit', (e) => { e.preventDefault(); doUpload(); });
  $a('uFile').addEventListener('change', onFileChosen);
  $a('uCam').addEventListener('change', schedulePreview);
  $a('uLibOnly').addEventListener('change', () => { updateKindUI(); schedulePreview(); });
  document.querySelectorAll('input[name=kind]').forEach((r) => r.addEventListener('change', () => { updateKindUI(); schedulePreview(); }));
  const start = $a('uStart');
  start.addEventListener('input', () => { start.dataset.auto = '0'; schedulePreview(); });
  $a('btnNow').addEventListener('click', () => { setStartNow(); schedulePreview(); });
  setStartNow();
  // Ô "Phát lúc" chưa bị sửa thì luôn chạy theo giờ hiện tại; đồng thời không cho chọn quá khứ
  setInterval(() => {
    start.min = localInputValue(new Date());
    if (start.dataset.auto === '1') start.value = localInputValue(new Date());
  }, 1000);
  updateKindUI();
}

function setStartNow() {
  const s = $a('uStart');
  s.value = localInputValue(new Date());
  s.min = s.value;
  s.dataset.auto = '1';
}

function currentKind() { return document.querySelector('input[name=kind]:checked').value; }
function needsSchedule() { return currentKind() === 'incident' && !$a('uLibOnly').checked; }

function updateKindUI() {
  const incident = currentKind() === 'incident';
  $a('uIncidentOpts').hidden = !incident;
  $a('uIdleHint').hidden = incident;
  $a('uStart').disabled = !needsSchedule();
  $a('btnNow').disabled = !needsSchedule();
  $a('btnUpload').textContent = !incident ? 'Tải lên làm video nền'
    : ($a('uLibOnly').checked ? 'Tải lên thư viện' : 'Tải lên & lên lịch');
  if (!needsSchedule()) $a('uConflict').hidden = true;
}

function onFileChosen() {
  const file = $a('uFile').files[0];
  const info = $a('uFileInfo');
  $a('uErr').textContent = '';
  U.duration = null;
  if (!file) { info.hidden = true; return; }
  if (!/\.mp4$/i.test(file.name)) { $a('uErr').textContent = 'Chỉ nhận file .mp4'; }
  if (file.size > 500 * 1048576) { $a('uErr').textContent = 'File vượt quá 500MB'; }
  info.hidden = false;
  info.innerHTML = '';
  info.append(mk('div', '', `Tên: ${file.name}`), mk('div', '', `Dung lượng: ${fmtSize(file.size)}`));
  const dur = mk('div', '', 'Thời lượng: đang đọc…');
  const res = mk('div', '', 'Độ phân giải: …');
  info.append(dur, res);
  const v = document.createElement('video');
  v.preload = 'metadata';
  const url = URL.createObjectURL(file);
  v.onloadedmetadata = () => {
    U.duration = v.duration;
    dur.textContent = `Thời lượng: ${fmtDur(v.duration)}`;
    const cam = A.cameras.find((c) => c.camera_id === $a('uCam').value);
    const fs = cam && cam.frame_size;
    const mismatch = fs && (v.videoWidth !== fs[0] || v.videoHeight !== fs[1]);
    res.textContent = `Độ phân giải: ${v.videoWidth}x${v.videoHeight}` + (mismatch ? ` (khác vùng vẽ ${fs[0]}x${fs[1]} của camera)` : '');
    if (mismatch) res.className = 'st-busy';
    URL.revokeObjectURL(url);
    schedulePreview();
  };
  v.onerror = () => { dur.textContent = 'Thời lượng: trình duyệt không đọc được (server vẫn kiểm tra lại)'; URL.revokeObjectURL(url); };
  v.src = url;
}

/* ---------- Kiểm tra trùng lịch ---------- */
function schedulePreview() {
  clearTimeout(U.previewTimer);
  U.previewTimer = setTimeout(runPreview, 250);
}

async function runPreview() {
  const box = $a('uConflict');
  if (!needsSchedule() || !$a('uCam').value) { box.hidden = true; return; }
  try {
    const p = await api('/schedules/preview', {
      method: 'POST',
      body: { camera_id: $a('uCam').value, start_at: startValue(), duration_seconds: U.duration || 0 },
    });
    if (!p.busy) { box.hidden = true; box.dataset.busy = '0'; return; }
    const prev = (document.querySelector('input[name=conflictMode]:checked') || {}).value || 'queue';
    const isNow = new Date(p.requested_start) <= new Date(Date.now() + 5000);
    box.innerHTML = '';
    box.dataset.busy = '1';
    const who = p.conflicts.map((c) => `${c.schedule_id || ''} ${c.recording_id || ''} (${c.state === 'PLAYING' ? 'đang phát' : 'chờ'})`).join(', ');
    box.append(mk('b', '', `⚠ ${$a('uCam').value} đang bận tới ${fmtTime(p.busy_until)}`), mk('small', '', `Trùng với: ${who}`));
    const q = mk('label');
    q.innerHTML = '<input type="radio" name="conflictMode" value="queue">';
    q.append(` Xếp sau – dự kiến phát ${fmtTime(p.expected_start)} → ${U.duration ? fmtTime(p.expected_end) : '?'}`);
    box.appendChild(q);
    if (isNow) {
      const r = mk('label');
      r.innerHTML = '<input type="radio" name="conflictMode" value="replace">';
      r.append(' Thay thế ngay (dừng video sự cố đang phát)');
      box.appendChild(r);
    }
    const sel = box.querySelector(`input[value=${isNow ? prev : 'queue'}]`) || box.querySelector('input[value=queue]');
    sel.checked = true;
    box.hidden = false;
  } catch (e) {
    if (e.status !== 401) { box.hidden = false; box.textContent = 'Không kiểm tra được lịch: ' + e.message; }
  }
}

function startValue() {
  const s = $a('uStart');
  return s.dataset.auto === '1' ? '' : s.value;     // để trống = "bây giờ" theo giờ server
}

/* ---------- Upload (XHR để có thanh tiến trình) ---------- */
function doUpload() {
  if (U.uploading) return;
  const file = $a('uFile').files[0];
  const err = $a('uErr');
  err.textContent = '';
  if (!$a('uCam').value) { err.textContent = 'Chọn camera.'; return; }
  if (!file) { err.textContent = 'Chọn file video .mp4.'; return; }
  if (!/\.mp4$/i.test(file.name)) { err.textContent = 'Chỉ nhận file .mp4'; return; }
  if (needsSchedule() && $a('uStart').dataset.auto !== '1' && new Date($a('uStart').value) < new Date(Date.now() - 60000)) {
    err.textContent = 'Không được chọn thời điểm trong quá khứ.'; return;
  }
  const fd = new FormData();
  fd.append('file', file);
  fd.append('camera_id', $a('uCam').value);
  fd.append('kind', currentKind());
  fd.append('library_only', $a('uLibOnly').checked ? 'true' : 'false');
  if (needsSchedule()) {
    fd.append('start_at', startValue());
    const m = document.querySelector('input[name=conflictMode]:checked');
    fd.append('mode', $a('uConflict').dataset.busy === '1' && m ? m.value : 'queue');
  }
  const prog = $a('uProgress');
  const bar = prog.querySelector('.bar');
  const label = prog.querySelector('span');
  prog.hidden = false; bar.style.width = '0%'; label.textContent = 'Đang tải lên… 0%';
  U.uploading = true; $a('btnUpload').disabled = true;

  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/api/v1/admin/recordings');
  xhr.withCredentials = true;
  xhr.upload.onprogress = (e) => {
    if (!e.lengthComputable) return;
    const p = Math.round(e.loaded / e.total * 100);
    bar.style.width = p + '%'; label.textContent = `Đang tải lên… ${p}% (${fmtSize(e.loaded)} / ${fmtSize(e.total)})`;
  };
  xhr.onload = () => {
    U.uploading = false; $a('btnUpload').disabled = false;
    let data = null;
    try { data = JSON.parse(xhr.responseText); } catch (e) { /* */ }
    if (xhr.status === 401) { prog.hidden = true; if (A.onUnauthorized) A.onUnauthorized(); return; }
    if (xhr.status !== 200) {
      prog.hidden = true;
      err.textContent = (data && data.detail) || `Tải lên thất bại (${xhr.status})`;
      return;
    }
    label.textContent = 'Đã tải lên – máy chủ đang xử lý video…';
    setTimeout(() => { prog.hidden = true; }, 1500);
    const rec = data.recording;
    toast(`Đã tải lên ${rec.recording_id}` + (data.schedule_id ? ` · lịch ${data.schedule_id}` : '') + ' – đang xử lý…', 'success');
    $a('uFile').value = ''; $a('uFileInfo').hidden = true; $a('uConflict').hidden = true; U.duration = null;
    setStartNow();
    loadRecordings();
    if (typeof loadSchedules === 'function') loadSchedules();
  };
  xhr.onerror = () => {
    U.uploading = false; $a('btnUpload').disabled = false; prog.hidden = true;
    err.textContent = 'Mất kết nối máy chủ khi tải lên.';
  };
  xhr.send(fd);
}

/* ---------- Danh sách video + trạng thái xử lý ---------- */
const REC_STATUS = {
  processing: ['⏳ Đang xử lý', 'st-busy'], ready: ['✅ Sẵn sàng', 'st-done'], error: ['⚠ Lỗi', 'st-err'],
};

async function loadRecordings() {
  clearTimeout(U.recTimer);
  let recs = [];
  try { recs = await api('/recordings'); } catch (e) { if (e.status !== 401) toast('Không tải được thư viện: ' + e.message, 'error'); }
  renderRecordings(recs);
  // Còn video đang xử lý -> hỏi lại sau 1.5s để cập nhật "⏳ → ✅/⚠"
  const busy = recs.some((r) => r.status === 'processing');
  U.recTimer = setTimeout(loadRecordings, busy ? 1500 : 15000);
}

function renderRecordings(recs) {
  const list = $a('recList');
  recs = recs.slice(0, 6);                     // chỉ vài video mới nhất – đầy đủ ở tab "Thư viện video"
  $a('recCount').textContent = recs.length;
  list.innerHTML = '';
  if (!recs.length) { list.appendChild(mk('div', 'empty', 'Chưa có video nào.')); return; }
  recs.forEach((r) => {
    const item = mk('div', 'vitem');
    const info = mk('div', 'vinfo');
    const title = mk('b', '', `${r.recording_id} · ${r.file_name}`);
    title.appendChild(mk('span', 'kind-tag ' + r.kind, r.kind === 'idle' ? 'NỀN' : 'SỰ CỐ'));
    info.appendChild(title);
    info.appendChild(mk('div', 'vmeta', `${camName(r.camera_id)} · ${fmtDur(r.duration_seconds)} · ${r.width || '?'}x${r.height || '?'}`));
    const [label, cls] = REC_STATUS[r.status] || [r.status, 'st-none'];
    info.appendChild(mk('div', 'vstatus ' + cls, label));
    if (r.notes && r.notes.length) {
      const ul = mk('ul', 'rec-notes');
      r.notes.forEach((n) => ul.appendChild(mk('li', n.level, n.message)));
      info.appendChild(ul);
    }
    item.appendChild(info);
    list.appendChild(item);
  });
}
