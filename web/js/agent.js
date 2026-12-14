/* =========================================================
   AGENT TRỰC CA – thẻ đề xuất Agent tự gửi khi có vi phạm
   Nhận qua SSE (live.js): AGENT_WORKING, AGENT_BRIEF. Mở trang: GET /api/v1/agent/briefs.
   Mọi chữ do LLM sinh ra được gán bằng textContent (không innerHTML).
   ========================================================= */
const AGENT_CARDS = new Map();     // event_id/trigger -> phần tử thẻ

function agentCardFor(key) {
  let card = AGENT_CARDS.get(key);
  if (!card) {
    card = makeEl('div', 'msg bot alert');
    AGENT_CARDS.set(key, card);
    el.messages.appendChild(card);
  }
  card.innerHTML = '';
  return card;
}

function showAgentWorking(a) {
  const card = agentCardFor(`${a.event_id}|${a.trigger}`);
  card.appendChild(makeEl('div', 'who', '🤖 AGENT TRỰC CA'));
  card.appendChild(makeEl('div', 'msg-text', `Phát hiện "${a.violation_name}" tại ${a.camera_id}. Đang tự điều tra…`));
  el.messages.scrollTop = el.messages.scrollHeight;
}

function showAgentBrief(b) {
  const card = agentCardFor(`${b.event_id}|${b.trigger}`);
  const block = (text, style) => { const d = makeEl('div', 'msg-text', text); d.style.cssText = style || ''; card.appendChild(d); return d; };
  card.appendChild(makeEl('div', 'who', `🤖 AGENT TRỰC CA · ${b.trigger === 'EVENT_ESCALATED' ? 'LEO THANG' : 'VI PHẠM MỚI'}`));
  block(`[${b.priority}] ${b.violation_name} · ${b.camera_id} · ${b.event_id}`, 'font-weight:700');
  block(b.assessment);
  block(`👉 ${b.recommended_action}`, 'margin-top:4px');

  const steps = makeEl('details');
  steps.open = true;
  steps.style.marginTop = '8px';
  steps.appendChild(makeEl('summary', '', `Agent đã tự làm ${b.steps.length} bước${b.source === 'rules' ? ' (LLM không phản hồi, dùng luật dự phòng)' : ''}`));
  b.steps.forEach((s, i) => steps.appendChild(makeEl('div', 'msg-text', `${i + 1}. ${s.label}: ${s.result}`)));
  card.appendChild(steps);

  const mail = makeEl('details');
  mail.style.marginTop = '8px';
  mail.appendChild(makeEl('summary', '', `📧 Bản thảo email: ${b.email_subject}`));
  const body = makeEl('textarea');
  body.value = b.email_body;
  body.rows = 7;
  body.setAttribute('aria-label', 'Nội dung email, có thể sửa trước khi gửi');
  body.style.cssText = 'width:100%;margin-top:6px;background:var(--panel);color:inherit';
  mail.appendChild(body);
  card.appendChild(mail);

  renderFollowup(card, b);

  const row = makeEl('div', 'row');
  row.style.cssText = 'display:flex;gap:8px;margin-top:10px;flex-wrap:wrap';
  card.appendChild(row);
  const finish = (text) => { row.remove(); body.readOnly = true; block(text, 'margin-top:8px;font-weight:700'); };
  if (b.status !== 'PENDING') { finish(b.status === 'SENT' ? '✅ Đã duyệt và gửi email' : 'Đã bỏ qua'); return; }

  const act = async (action, payload, done) => {
    row.querySelectorAll('button').forEach((x) => { x.disabled = true; });
    try {
      const res = await authFetch(`/api/v1/agent/briefs/${b.brief_id}/${action}`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'HTTP ' + res.status);
      finish(done(data));
    } catch (e) {
      toast(`Không thực hiện được: ${e.message}`, 'error');
      row.querySelectorAll('button').forEach((x) => { x.disabled = false; });
    }
  };
  const approve = makeEl('button', 'btn btn-sm btn-primary', '✓ Duyệt và gửi email');
  approve.type = 'button';
  approve.addEventListener('click', () => act('approve', { email_body: body.value },
    (d) => `✅ Đã gửi tới ${d.recipient}. Sự kiện chuyển sang "Đang xử lý".`));
  const dismiss = makeEl('button', 'btn btn-sm', 'Bỏ qua');
  dismiss.type = 'button';
  dismiss.addEventListener('click', () => act('dismiss', {}, () => 'Đã bỏ qua đề xuất này.'));
  row.append(approve, dismiss);
  el.messages.scrollTop = el.messages.scrollHeight;
}

/* Agent quay lại kiểm tra sau cảnh báo: đề xuất đóng sự kiện hoặc leo thang */
function renderFollowup(card, b) {
  const f = b.followup;
  if (!f) return;
  const box = makeEl('div', 'msg-text');
  box.style.cssText = 'margin-top:8px;padding:8px;border:1px dashed var(--muted);border-radius:4px';
  box.appendChild(makeEl('div', '', `🔁 Agent đã quay lại kiểm tra: ${f.text}`));
  if (f.done) {
    box.appendChild(makeEl('div', '', '✅ Đã thực hiện'));
  } else {
    const close = f.state === 'CLOSE';
    const btn = makeEl('button', 'btn btn-sm btn-warning', close ? '✓ Đóng sự kiện' : '⚠ Gửi email leo thang');
    btn.type = 'button';
    btn.style.marginTop = '6px';
    btn.addEventListener('click', async () => {
      btn.disabled = true;
      try {
        const res = await authFetch(`/api/v1/agent/briefs/${b.brief_id}/${close ? 'close' : 'escalate'}`, { method: 'POST' });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(data.detail || 'HTTP ' + res.status);
        btn.replaceWith(makeEl('div', '', close ? '✅ Đã đóng sự kiện (Đã xử lý)' : `✅ Đã báo lên ${data.recipient}`));
      } catch (e) {
        toast(`Không thực hiện được: ${e.message}`, 'error');
        btn.disabled = false;
      }
    });
    box.appendChild(btn);
  }
  card.appendChild(box);
  el.messages.scrollTop = el.messages.scrollHeight;
}

/* Báo cáo giao ca: Agent tổng hợp, quản đốc sửa rồi mới gửi */
async function openShiftReport(btn) {
  btn.disabled = true;
  toast('Agent đang tổng hợp báo cáo giao ca…', 'success');
  try {
    const res = await fetch('/api/v1/agent/shift-report', { method: 'POST' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const report = await res.json();
    const card = makeEl('div', 'msg bot');
    card.appendChild(makeEl('div', 'who', '📋 AGENT · BÁO CÁO GIAO CA'));
    const body = makeEl('textarea');
    body.value = report.body;
    body.rows = 16;
    body.style.cssText = 'width:100%;background:var(--panel);color:inherit';
    body.setAttribute('aria-label', 'Nội dung báo cáo giao ca, có thể sửa trước khi gửi');
    const send = makeEl('button', 'btn btn-sm btn-primary', '✓ Duyệt và gửi quản đốc');
    send.type = 'button';
    send.style.marginTop = '8px';
    send.addEventListener('click', async () => {
      send.disabled = true;
      try {
        const r = await authFetch('/api/v1/agent/shift-report/send', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ subject: report.subject, body: body.value }),
        });
        const data = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(data.detail || 'HTTP ' + r.status);
        send.replaceWith(makeEl('div', 'msg-text', `✅ Đã gửi tới ${data.recipient}`));
      } catch (e) {
        toast(`Không gửi được: ${e.message}`, 'error');
        send.disabled = false;
      }
    });
    const word = makeEl('button', 'btn btn-sm', '⬇ Tải file Word');
    word.type = 'button';
    word.style.cssText = 'margin-top:8px;margin-left:8px';
    word.addEventListener('click', () => downloadReport(word, body.value, report.date));
    card.append(body, send, word);
    el.messages.appendChild(card);
    card.scrollIntoView({ block: 'nearest' });
  } catch (e) {
    toast(`Không lập được báo cáo: ${e.message}`, 'error');
  } finally {
    btn.disabled = false;
  }
}

async function downloadReport(btn, body, date) {
  btn.disabled = true;
  try {
    const res = await fetch('/api/v1/agent/shift-report/docx', {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ body, date }),
    });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const link = makeEl('a');
    link.href = URL.createObjectURL(await res.blob());
    link.download = `bao_cao_giao_ca_${date}.docx`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 10000);
  } catch (e) {
    toast(`Không tải được file: ${e.message}`, 'error');
  } finally {
    btn.disabled = false;
  }
}

async function loadAgentBriefs() {
  try {
    const res = await fetch('/api/v1/agent/briefs');
    if (res.ok) (await res.json()).forEach(showAgentBrief);
  } catch (e) {
    console.warn('Không tải được đề xuất của Agent:', e);
  }
}
window.addEventListener('load', loadAgentBriefs);
