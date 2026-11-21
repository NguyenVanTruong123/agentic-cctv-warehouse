/* =========================================================
   QUẢN TRỊ – 11.2 Bảng mức độ vi phạm & phân cấp cảnh báo (violations.json)
   ========================================================= */
const SOUND_VI = [['repeat', 'Lặp tới khi bấm "Đã biết"'], ['once', '1 lần'], ['none', 'Không']];

function initViolations() {
  $a('vAdd').addEventListener('click', addViolation);
}

async function loadViolations() {
  let rows = [];
  try { rows = await api('/violations'); } catch (e) { if (e.status !== 401) toast(e.message, 'error'); return; }
  const body = $a('vBody');
  body.innerHTML = '';
  rows.forEach((v) => body.appendChild(violationRow(v)));
}

function violationRow(v) {
  const tr = mk('tr');
  const name = textInput(v.name);
  const sev = selectInput(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'].map((s) => [s, s]), v.severity);
  const esc = numInput(v.escalate_after_seconds ?? '', 1, 'không');
  const popup = document.createElement('input'); popup.type = 'checkbox'; popup.checked = !!v.popup;
  const sound = selectInput(SOUND_VI, v.sound);
  const color = document.createElement('input'); color.type = 'color'; color.value = (v.color_code || '#EF4444').toLowerCase();
  const save = mk('button', 'btn btn-sm btn-primary', 'Lưu');
  save.type = 'button';
  save.disabled = true;
  [name, sev, esc, popup, sound, color].forEach((i) => i.addEventListener('input', () => { save.disabled = false; tr.classList.add('dirty'); }));
  sev.addEventListener('change', () => {
    // Gợi ý theo bảng 11.2 khi đổi mức độ (vẫn sửa tay được)
    const d = { CRITICAL: [30, true, 'repeat'], HIGH: [120, true, 'once'], MEDIUM: [300, false, 'none'], LOW: ['', false, 'none'] }[sev.value];
    esc.value = d[0]; popup.checked = d[1]; sound.value = d[2];
  });
  save.addEventListener('click', async () => {
    save.disabled = true;
    try {
      const r = await api(`/violations/${v.violation_type}`, { method: 'PUT', body: {
        name: name.value, severity: sev.value, escalate_after_seconds: esc.value, popup: popup.checked,
        sound: sound.value, color_code: color.value } });
      toast(`Đã lưu ${v.violation_type} – camera đã áp dụng ngưỡng mới`, 'success');
      tr.classList.remove('dirty');
      Object.assign(v, r.violation);
    } catch (e) { toast(e.message, 'error'); save.disabled = false; }
  });
  const code = mk('td', 'mono', v.violation_type);
  const sw = mk('span', 'sev-dot'); sw.style.background = v.color_code;
  code.prepend(sw);
  tr.appendChild(code);
  [name, sev, esc, popup, sound, color, save].forEach((el) => { const td = mk('td'); td.appendChild(el); tr.appendChild(td); });
  return tr;
}

async function addViolation() {
  const f = { code: textInput('', 'VD FORKLIFT_SPEEDING'), name: textInput(''),
    severity: selectInput(['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'].map((s) => [s, s]), 'HIGH'),
    description: textInput(''), penalty: textInput('') };
  const form = mk('div', 'form-grid');
  form.append(field('Mã loại vi phạm *', f.code), field('Tên *', f.name), field('Mức độ', f.severity),
    field('Mô tả', f.description, null, 'span2'), field('Hình thức xử lý', f.penalty, null, 'span2'));
  const err = mk('small', 'err span2', '');
  form.appendChild(err);
  const ok = await openDialog({ title: 'Thêm loại vi phạm', body: form, wide: true, buttons: [{ label: 'Hủy', value: null }, {
    label: 'Thêm', cls: 'btn-primary', value: 'ok',
    validate: async () => {
      try {
        await api('/violations', { method: 'POST', body: { violation_type: f.code.value.trim().toUpperCase(), name: f.name.value,
          severity: f.severity.value, description: f.description.value, penalty: f.penalty.value } });
        return true;
      } catch (e) { err.textContent = e.message; return false; }
    } }] });
  if (ok) { toast('Đã thêm loại vi phạm', 'success'); Z.opts = null; C.options = null; loadViolations(); }
}
