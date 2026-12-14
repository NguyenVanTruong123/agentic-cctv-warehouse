/* =========================================================
   QUẢN TRỊ – 8.6 Dòng thời gian: mỗi camera 1 thanh ngang theo ngày
   xám = video nền · xanh = video sự cố · tím = nguồn trực tiếp · nét đứt = lịch chờ · chấm đỏ = sự kiện
   ========================================================= */
const T = { timer: null };

function initTimeline() {
  $a('tDate').value = localInputValue(new Date()).slice(0, 10);
  ['tDate', 'tRange'].forEach((id) => $a(id).addEventListener('change', loadTimeline));
  $a('tRefresh').addEventListener('click', loadTimeline);
}

async function loadTimeline() {
  clearTimeout(T.timer);
  const day = $a('tDate').value;
  const data = await Promise.all(A.cameras.map(async (c) => {
    try { return await (await fetch(`/api/v1/cameras/${c.camera_id}/timeline?date=${day}`, { cache: 'no-store' })).json(); }
    catch (e) { return { camera_id: c.camera_id, segments: [], events: [], upcoming: [] }; }
  }));
  renderTimeline(day, data);
  const today = day === localInputValue(new Date()).slice(0, 10);
  if (today && !$a('timelineView').hidden) T.timer = setTimeout(loadTimeline, 10000);
}

function renderTimeline(day, data) {
  const body = $a('tBody');
  body.innerHTML = '';
  const dayStart = new Date(day + 'T00:00:00').getTime();
  const dayEnd = dayStart + 86400000;
  const now = Date.now();
  const t = (iso) => (iso ? new Date(iso).getTime() : null);
  // Khoảng hiển thị
  let lo = dayStart, hi = dayEnd;
  if ($a('tRange').value === 'auto') {
    const times = [];
    data.forEach((d) => {
      d.segments.forEach((s) => { times.push(t(s.started_at)); times.push(t(s.ended_at) || Math.min(now, dayEnd)); });
      d.events.forEach((e) => times.push(t(e.start_at)));
      (d.upcoming || []).forEach((u) => { times.push(t(u.expected_start)); times.push(t(u.expected_end)); });
    });
    const valid = times.filter((x) => x && x >= dayStart && x <= dayEnd);
    if (valid.length) {
      const a = Math.min(...valid), b = Math.max(...valid);
      const span = Math.max(b - a, 2 * 60000);                    // tối thiểu 2 phút, đặt dữ liệu ở giữa
      const mid = (a + b) / 2, pad = span * 0.04;
      lo = Math.max(dayStart, mid - span / 2 - pad); hi = Math.min(dayEnd, mid + span / 2 + pad);
    }
  }
  const pct = (ms) => ((Math.max(lo, Math.min(hi, ms)) - lo) / (hi - lo)) * 100;

  body.appendChild(axis(lo, hi));
  data.forEach((d) => {
    const row = mk('div', 'tl-row');
    const cam = A.cameras.find((c) => c.camera_id === d.camera_id);
    row.appendChild(mk('div', 'tl-label', d.camera_id));
    const bar = mk('div', 'tl-bar');
    bar.title = cam ? cam.name : '';
    d.segments.forEach((s) => {
      const a = t(s.started_at), b = t(s.ended_at) || Math.min(now, dayEnd);
      if (b < lo || a > hi) return;
      const seg = mk('div', 'tl-seg ' + (s.kind || 'idle'));
      seg.style.left = pct(a) + '%'; seg.style.width = Math.max(0.15, pct(b) - pct(a)) + '%';
      seg.title = `${s.kind === 'incident' ? 'Video sự cố' : s.kind === 'live' ? 'Nguồn trực tiếp' : 'Video nền'} ${s.recording_id}` +
        `${s.schedule_id ? ' (' + s.schedule_id + ')' : ''}: ${fmtTime(s.started_at)} → ${s.ended_at ? fmtTime(s.ended_at) : 'đang phát'}`;
      bar.appendChild(seg);
    });
    (d.upcoming || []).forEach((u) => {
      const a = t(u.expected_start), b = t(u.expected_end);
      if (!a || b < lo || a > hi) return;
      const seg = mk('div', 'tl-seg upcoming');
      seg.style.left = pct(a) + '%'; seg.style.width = Math.max(0.3, pct(b) - pct(a)) + '%';
      seg.title = `Lịch chờ ${u.schedule_id} (${u.recording_id}): dự kiến ${fmtTime(u.expected_start)} → ${fmtTime(u.expected_end)}`;
      bar.appendChild(seg);
    });
    if (now > lo && now < hi && dayStart <= now && now < dayEnd) {
      const nl = mk('div', 'tl-now'); nl.style.left = pct(now) + '%'; nl.title = 'Bây giờ'; bar.appendChild(nl);
    }
    d.events.forEach((e) => {
      const a = t(e.start_at);
      if (!a || a < lo || a > hi) return;
      const dot = mk('button', 'tl-dot' + (e.lifecycle_status === 'ONGOING' ? ' ongoing' : ''));
      dot.type = 'button';
      dot.style.left = pct(a) + '%';
      dot.title = `${e.event_id} · ${e.violation_name || e.violation_type} · ${e.severity} · ${fmtTime(e.start_at)} (${e.duration_seconds}s)` +
        (e.recording_id ? ' – bấm để xem lại' : ' – không có video');
      dot.addEventListener('click', () => replayEvent(e));
      bar.appendChild(dot);
    });
    if (!d.segments.length && !d.events.length) bar.appendChild(mk('span', 'tl-empty', 'Không có dữ liệu trong ngày'));
    row.appendChild(bar);
    row.appendChild(mk('div', 'tl-count', `${d.events.length} sự kiện`));
    body.appendChild(row);
  });
}

function axis(lo, hi) {
  const ax = mk('div', 'tl-row tl-axis');
  ax.appendChild(mk('div', 'tl-label', ''));
  const bar = mk('div', 'tl-bar tl-ticks');
  const span = hi - lo;
  const steps = [60e3, 5 * 60e3, 10 * 60e3, 30 * 60e3, 3600e3, 2 * 3600e3, 3 * 3600e3];
  const steps0 = [15e3, 30e3];
  const step = [...steps0, ...steps].find((s) => span / s <= 8) || 3 * 3600e3;
  for (let x = Math.ceil(lo / step) * step; x <= hi; x += step) {
    const label = fmtTime(new Date(x).toISOString());
    const tk = mk('span', 'tl-tick', step < 60e3 ? label.slice(0, 8) : label.slice(0, 5));
    tk.style.left = ((x - lo) / span) * 100 + '%';
    bar.appendChild(tk);
  }
  ax.appendChild(bar);
  ax.appendChild(mk('div', 'tl-count', ''));
  return ax;
}

async function replayEvent(e) {
  try {
    const res = await fetch(`/api/v1/events/${encodeURIComponent(e.event_id)}/playback`);
    const p = await res.json();
    if (!res.ok) throw new Error(p.detail);
    const wrap = mk('div');
    const v = document.createElement('video');
    v.src = p.url; v.controls = true; v.muted = true; v.className = 'dlg-video';
    v.addEventListener('loadedmetadata', () => { v.currentTime = p.seek_second; v.play().catch(() => {}); }, { once: true });
    wrap.append(v, mk('p', 'hint', `${e.event_id} · ${e.violation_name || e.violation_type} · ${e.severity} · bắt đầu ${fmtTime(e.start_at)} · ` +
      `kéo dài ${e.duration_seconds}s · video ${p.recording_id} từ giây ${Math.floor(p.seek_second)}`));
    if (e.evidence_image) {
      const img = document.createElement('img'); img.src = e.evidence_image; img.className = 'dlg-evidence'; img.alt = 'Ảnh bằng chứng';
      wrap.appendChild(img);
    }
    openDialog({ title: `⏪ Xem lại ${e.event_id}`, body: wrap, wide: true });
  } catch (err) { toast(`Không xem lại được ${e.event_id}: ${err.message}`, 'error'); }
}
