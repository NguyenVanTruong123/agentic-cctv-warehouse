/* =========================================================
   QUẢN TRỊ – gọi API + tiện ích dùng chung
   Đăng nhập bằng cookie HttpOnly do server đặt -> fetch cùng origin tự gửi kèm.
   ========================================================= */
const A = {
  cameras: [],          // [{camera_id, name, frame_size, state, mode, ...}]
  onUnauthorized: null, // main.js gán: hiện màn hình đăng nhập
};

class ApiError extends Error {
  constructor(status, detail) { super(detail); this.status = status; }
}

async function api(path, { method = 'GET', body, form } = {}) {
  const opts = { method, credentials: 'same-origin', headers: {} };
  if (form) opts.body = form;
  else if (body !== undefined) { opts.body = JSON.stringify(body); opts.headers['Content-Type'] = 'application/json'; }
  const res = await fetch('/api/v1/admin' + path, opts);
  let data = null;
  try { data = await res.json(); } catch (e) { /* không có body */ }
  if (res.status === 401 && path !== '/login') {
    if (A.onUnauthorized) A.onUnauthorized();
  }
  if (!res.ok) throw new ApiError(res.status, (data && data.detail) || `Lỗi máy chủ (${res.status})`);
  return data;
}

/* ---------- DOM & định dạng ---------- */
const $a = (id) => document.getElementById(id);
function mk(tag, cls, text) {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text !== undefined && text !== null) n.textContent = text;
  return n;
}
const pad2 = (n) => String(n).padStart(2, '0');
function fmtTime(iso, withDate) {
  if (!iso) return '—';
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  const t = `${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
  const today = new Date().toDateString() === d.toDateString();
  return (withDate || !today) ? `${t} ${pad2(d.getDate())}/${pad2(d.getMonth() + 1)}` : t;
}
function fmtDur(s) {
  if (s == null || !isFinite(s)) return '—';
  s = Math.round(s);
  return s >= 60 ? `${Math.floor(s / 60)}'${pad2(s % 60)}"` : `${s}s`;
}
function fmtSize(b) { return b < 1048576 ? (b / 1024).toFixed(0) + ' KB' : (b / 1048576).toFixed(1) + ' MB'; }
/* Giá trị cho <input type=datetime-local> theo giờ máy */
function localInputValue(d) {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}`;
}
function camName(id) {
  const c = A.cameras.find((x) => x.camera_id === id);
  return c ? `${id} – ${c.name || ''}` : id;
}

/* ---------- Hộp thoại dùng chung: trả Promise với value của nút được bấm (null = đóng) ---------- */
let dlgResolve = null;
function openDialog({ title, body, buttons = [{ label: 'Đóng', value: null }], wide = false }) {
  if (dlgResolve) dlgResolve(null);
  const box = $a('dlg');
  $a('dlgTitle').textContent = title;
  const b = $a('dlgBody');
  b.innerHTML = '';
  if (typeof body === 'string') b.appendChild(mk('p', 'dlg-text', body));
  else if (body) b.appendChild(body);
  const foot = $a('dlgFoot');
  foot.innerHTML = '';
  box.querySelector('.dlg').classList.toggle('wide', wide);
  return new Promise((resolve) => {
    dlgResolve = resolve;
    buttons.forEach((btn) => {
      const el = mk('button', 'btn ' + (btn.cls || ''), btn.label);
      el.type = 'button';
      el.addEventListener('click', async () => {
        if (btn.validate) { const ok = await btn.validate(); if (!ok) return; }
        closeDialog(btn.value);
      });
      foot.appendChild(el);
    });
    box.hidden = false;
    const first = b.querySelector('input,select,textarea') || foot.querySelector('.btn-primary');
    if (first) first.focus();
  });
}
function closeDialog(value = null) {
  $a('dlg').hidden = true;
  const v = $a('dlgBody').querySelector('video');
  if (v) v.pause();
  if (dlgResolve) { const r = dlgResolve; dlgResolve = null; r(value); }
}
document.addEventListener('DOMContentLoaded', () => {
  $a('dlgClose').addEventListener('click', () => closeDialog(null));
  $a('dlg').addEventListener('mousedown', (e) => { if (e.target.id === 'dlg') closeDialog(null); });
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$a('dlg').hidden) closeDialog(null); });
});

/* Hỏi khi camera đang bận: trả 'queue' | 'replace' | null (hủy). Không bận -> 'queue' ngay */
async function askConflict(cameraId, startAt, duration) {
  const p = await api('/schedules/preview', { method: 'POST', body: { camera_id: cameraId, start_at: startAt || '', duration_seconds: duration || 0 } });
  if (!p.busy) return 'queue';
  const isNow = new Date(p.requested_start) <= new Date(Date.now() + 5000);
  const body = mk('div');
  body.append(mk('p', 'dlg-text', `${cameraId} đang bận tới ${fmtTime(p.busy_until)} (${p.conflicts.map((c) => c.recording_id).join(', ')}).`),
    mk('p', 'hint', `Xếp sau: dự kiến phát ${fmtTime(p.expected_start)} → ${fmtTime(p.expected_end)}.`));
  const buttons = [{ label: 'Hủy', value: null }];
  if (isNow) buttons.push({ label: 'Thay thế ngay', cls: 'btn-danger', value: 'replace' });
  buttons.push({ label: `Xếp sau (${fmtTime(p.expected_start)})`, cls: 'btn-primary', value: 'queue' });
  return openDialog({ title: '⚠ Camera đang bận', body, buttons });
}

function toast(msg, type = 'info') {
  const t = mk('div', 'toast ' + type, msg);
  $a('toasts').appendChild(t);
  setTimeout(() => t.remove(), 4500);
}
