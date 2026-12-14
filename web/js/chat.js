/* =========================================================
   PHÂN TÍCH AI (chưa có backend thì chỉ báo trạng thái)
   ========================================================= */
function setBotStatus(text, cls = '') {
  el.botStatus.textContent = text;
  el.botStatus.className = 'chip ' + cls;
}

async function analyzeVideo(code) {
  const v = state.videos.find((x) => x.code === code);
  if (!v) return;
  if (!CONFIG.API_URL) {
    addMessage('system', `Chưa kết nối backend AI nên chưa thể phân tích video "${v.name}". Hãy cấu hình CONFIG.API_URL trong script.js.`);
    setBotStatus('Lỗi kết nối', 'error');
    toast('Backend AI chưa được kết nối.', 'warn');
    return;
  }
  // Móc nối backend: chỉ gửi khi người dùng chủ động bấm phân tích
  v.status = 'busy'; save(CONFIG.STORAGE_KEY, state.videos); renderLibrary();
  setBotStatus('Đang phân tích video', 'busy');
  try {
    const fd = new FormData();
    fd.append('meta', JSON.stringify(v));
    if (state.urls[code]) fd.append('file', await (await fetch(state.urls[code])).blob(), v.fileName);
    const res = await fetch(CONFIG.API_URL, { method: 'POST', body: fd });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const data = await res.json();             // dự kiến: {summary, events:[{id,time,type,level,status,evidenceUrl}]}
    v.status = 'done';
    addMessage('bot', data.summary || 'Đã phân tích xong.', { events: data.events || [], code });
    setBotStatus('Hoàn thành', 'done');
  } catch (err) {
    v.status = 'error';
    addMessage('system', 'Lỗi khi phân tích: ' + err.message);
    setBotStatus('Lỗi kết nối', 'error');
  }
  save(CONFIG.STORAGE_KEY, state.videos); renderLibrary();
}

/* =========================================================
   CHAT
   ========================================================= */
const ROLE_LABEL = { user: 'Quản lý', bot: 'AI', system: 'Hệ thống' };

function addMessage(role, text, opts = {}) {
  const m = { role, text, time: nowTime(), sim: !!opts.sim, events: opts.events || null, code: opts.code || null, noResult: !!opts.noResult };
  state.chat.push(m);
  save(CONFIG.CHAT_KEY, state.chat.map(({ events, ...rest }) => rest)); // không lưu dữ liệu sự kiện nặng
  
  if (opts.stream) {
    renderStreamingMessage(m, opts.onDone);
  } else {
    renderMessage(m);
    // Chỉ phát giọng đọc nếu là tin nhắn mới trực tiếp (non-streaming)
    if (m.role === 'bot' && opts.speak !== false && window.voiceManager && typeof window.voiceManager.speak === 'function') {
      window.voiceManager.speak(m.text);
    }
  }
}

function renderMessage(m) {
  const box = makeEl('div', 'msg ' + m.role + (m.events && m.events.some((e) => e.level === 'Cao') ? ' alert' : ''));
  const who = makeEl('div', 'who');
  who.appendChild(makeEl('span', '', ROLE_LABEL[m.role]));
  who.appendChild(makeEl('span', 'mono', m.time));
  if (m.sim) who.appendChild(makeEl('span', 'sim-tag', 'MÔ PHỎNG – KHÔNG PHẢI KẾT QUẢ AI THẬT'));
  const contentEl = makeEl('div', 'msg-text');
  contentEl.innerHTML = typeof formatMarkdown === 'function' ? formatMarkdown(m.text) : m.text;
  box.append(who, contentEl);
  if (m.noResult) box.appendChild(buildResultCard(null));
  (m.events || []).forEach((e) => box.appendChild(buildResultCard(e, m.code)));
  el.messages.appendChild(box);
  el.messages.scrollTop = el.messages.scrollHeight;
}

/* Hiệu ứng gõ chữ thời gian thực (Streaming Typewriter Effect như ChatGPT / Gemini) */
function renderStreamingMessage(m, onDone) {
  const box = makeEl('div', 'msg ' + m.role + (m.events && m.events.some((e) => e.level === 'Cao') ? ' alert' : ''));
  const who = makeEl('div', 'who');
  who.appendChild(makeEl('span', '', ROLE_LABEL[m.role]));
  who.appendChild(makeEl('span', 'mono', m.time));
  if (m.sim) who.appendChild(makeEl('span', 'sim-tag', 'MÔ PHỎNG'));

  const contentEl = makeEl('div', 'msg-text');
  contentEl.innerHTML = '<span class="typing-cursor">▌</span>';
  box.append(who, contentEl);
  el.messages.appendChild(box);
  el.messages.scrollTop = el.messages.scrollHeight;

  // Tách từ để tuôn chữ mượt mà
  const tokens = m.text.match(/\S+|\s+/g) || [m.text];
  let idx = 0;
  let accumulated = '';

  const timer = setInterval(() => {
    if (idx < tokens.length) {
      accumulated += tokens[idx];
      idx++;
      contentEl.innerHTML = typeof formatMarkdown === 'function'
        ? formatMarkdown(accumulated) + '<span class="typing-cursor">▌</span>'
        : accumulated;
      el.messages.scrollTop = el.messages.scrollHeight;
    } else {
      clearInterval(timer);
      contentEl.innerHTML = typeof formatMarkdown === 'function' ? formatMarkdown(m.text) : m.text;
      
      // Hiển thị thẻ bằng chứng sau khi AI gõ xong
      if (m.noResult) box.appendChild(buildResultCard(null));
      (m.events || []).forEach((e) => box.appendChild(buildResultCard(e, m.code)));
      el.messages.scrollTop = el.messages.scrollHeight;

      if (typeof onDone === 'function') onDone();

      // Phát giọng đọc tiếng Việt sau khi gõ xong toàn bộ
      if (m.role === 'bot' && window.voiceManager && typeof window.voiceManager.speak === 'function') {
        window.voiceManager.speak(m.text);
      }
    }
  }, 16);
}

/* Thẻ kết quả hiển thị bằng chứng vi phạm */
function buildResultCard(e, code) {
  const card = makeEl('div', 'result-card alert');
  if (!e) {
    card.appendChild(makeEl('div', 'evidence', 'CHƯA CÓ KẾT QUẢ PHÂN TÍCH'));
    return card;
  }
  const dl = makeEl('dl');
  const isResolved = (e.status === 'Đã xử lý' || e.status === 'RESOLVED');
  
  [['Mã sự kiện', e.id], 
   ['Video / camera', e.source || '—'], 
   ['Thời điểm', e.at || (typeof e.time === 'number' ? fmtDuration(e.time) + ` (giây thứ ${e.time})` : '—')],
   ['Loại vi phạm', e.type], 
   ['Mức cảnh báo', e.level]
  ].forEach(([k, v]) => { 
    dl.appendChild(makeEl('dt', '', k)); 
    dl.appendChild(makeEl('dd', '', v)); 
  });

  // 1. Hàng hiển thị Hiện trường (Lifecycle: ONGOING vs ENDED)
  const isEnded = (e.lifecycle_status === 'ENDED' || e.lifecycle_status === 'ĐÃ KẾT THÚC');
  const isBlock = /OBSTRUCTION/.test(e.source || '');   // chỉ lỗi vật cản mới nói "dọn"
  dl.appendChild(makeEl('dt', '', 'Hiện trường'));
  const lifeDd = makeEl('dd');
  const lifeBadge = makeEl('span', `badge ${isEnded ? 'badge-success' : 'badge-danger'}`, isEnded ? `🟢 ĐÃ KẾT THÚC${isBlock ? ' (Đã dọn vật cản)' : ''}` : `🔴 ĐANG DIỄN RA${isBlock ? ' (Chưa dọn)' : ''}`);
  lifeDd.appendChild(lifeBadge);
  dl.appendChild(lifeDd);

  // 2. Hàng hiển thị Xử lý vi phạm / Phạt hành chính (status: UNRESOLVED vs RESOLVED)
  dl.appendChild(makeEl('dt', '', 'Xử lý vi phạm'));
  const statusDd = makeEl('dd');
  const statusBadge = makeEl('span', `badge ${isResolved ? 'badge-success' : 'badge-warn'}`, isResolved ? '✓ ĐÃ XỬ LÝ (ĐÃ PHẠT)' : '⚠ CHƯA XỬ LÝ (CHƯA PHẠT)');
  statusBadge.style.marginRight = '8px';
  statusDd.appendChild(statusBadge);
  dl.appendChild(statusDd);

  card.appendChild(dl);

  if (e.evidenceUrl) {
    const img = makeEl('img');
    img.src = e.evidenceUrl;
    img.alt = 'Ảnh bằng chứng vi phạm';
    img.style.width = '100%';
    img.style.borderRadius = '4px';
    img.style.marginTop = '6px';
    img.style.cursor = 'zoom-in';
    img.title = 'Bấm để mở ảnh bằng chứng gốc';
    img.onclick = () => window.open(e.evidenceUrl, '_blank');
    card.appendChild(img);
  } else {
    card.appendChild(makeEl('div', 'evidence', 'Không có ảnh bằng chứng'));
  }

  // Hàng nút điều khiển
  const actionRow = makeEl('div', 'row');
  actionRow.style.marginTop = '10px';
  actionRow.style.display = 'flex';
  actionRow.style.gap = '8px';
  actionRow.style.flexWrap = 'wrap';

  // Nút tua video
  const bSeek = makeEl('button', 'btn btn-sm btn-primary', '▶ TUA VIDEO ĐẾN VI PHẠM');
  bSeek.type = 'button';
  bSeek.addEventListener('click', () => {
    let camCode = code || state.selectedCam;
    if (e.source) {
      const m = e.source.match(/CAM-\d+/i);
      if (m) camCode = m[0].toUpperCase();
    }
    seekTo(camCode, e.time, e.videoUrl);
  });
  actionRow.appendChild(bSeek);

  // Nút chuyển đổi trạng thái phạt 1-chạm
  const bToggle = makeEl('button', `btn btn-sm ${isResolved ? 'btn-danger' : 'btn-primary'}`, isResolved ? '↺ HỦY PHẠT (CHƯA XỬ LÝ)' : '✓ ĐÁNH DẤU ĐÃ XỬ LÝ (PHẠT)');
  bToggle.type = 'button';
  bToggle.addEventListener('click', async () => {
    bToggle.disabled = true;
    const nowResolved = (e.status === 'Đã xử lý' || e.status === 'RESOLVED');
    const targetStatus = nowResolved ? 'UNRESOLVED' : 'RESOLVED';
    try {
      const res = await authFetch(`/api/v1/events/${e.id}/status`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: targetStatus })
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      e.status = data.vi_status;
      const updatedResolved = (e.status === 'Đã xử lý');
      statusBadge.className = `badge ${updatedResolved ? 'badge-success' : 'badge-warn'}`;
      statusBadge.textContent = updatedResolved ? '✓ ĐÃ XỬ LÝ (ĐÃ PHẠT)' : '⚠ CHƯA XỬ LÝ (CHƯA PHẠT)';
      bToggle.className = `btn btn-sm ${updatedResolved ? 'btn-danger' : 'btn-primary'}`;
      bToggle.textContent = updatedResolved ? '↺ HỦY PHẠT (CHƯA XỬ LÝ)' : '✓ ĐÁNH DẤU ĐÃ XỬ LÝ (PHẠT)';
      toast(`Sự kiện ${e.id} đã cập nhật: ${e.status}`, 'success');
    } catch (err) {
      toast('Lỗi cập nhật trạng thái: ' + err.message, 'error');
    } finally {
      bToggle.disabled = false;
    }
  });
  actionRow.appendChild(bToggle);

  // Nút Yêu cầu giải tỏa khẩn cấp qua Email (Operational Dispatch)
  const bDispatch = makeEl('button', 'btn btn-sm btn-warning', '📧 YÊU CẦU GIẢI TỎA');
  bDispatch.type = 'button';
  bDispatch.title = 'Soạn email yêu cầu giải tỏa hiện trường gửi Tổ trưởng';
  bDispatch.addEventListener('click', async () => {
    bDispatch.disabled = true;
    try {
      toast('Đang soạn thảo email yêu cầu giải tỏa...', 'info');
      const res = await authFetch('/api/v1/dispatch/draft', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ event_id: e.id })
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const draftData = await res.json();
      renderDispatchPreviewCard(draftData);
    } catch (err) {
      toast('Lỗi tạo bản thảo email: ' + err.message, 'error');
    } finally {
      bDispatch.disabled = false;
    }
  });
  actionRow.appendChild(bDispatch);

  card.appendChild(actionRow);
  return card;
}


/* Hiển thị thẻ xác nhận bản thảo email trước khi gửi thật qua Gmail SMTP */
function renderDispatchPreviewCard(draft) {
  const box = makeEl('div', 'msg msg-assistant');
  box.style.border = '2px solid #f59e0b';
  box.style.background = '#181b20';
  box.style.borderRadius = '6px';
  box.style.padding = '14px';
  box.style.marginTop = '10px';

  const title = makeEl('div', '', '🚨 BẢN THẢO EMAIL YÊU CẦU GIẢI TỎA HIỆN TRƯỜNG');
  title.style.fontWeight = 'bold';
  title.style.color = '#f59e0b';
  title.style.marginBottom = '10px';
  title.style.fontSize = '14px';
  box.appendChild(title);

  const dl = makeEl('dl');
  dl.style.fontSize = '12.5px';
  dl.style.margin = '0 0 10px 0';
  [
    ['Người nhận', draft.recipient + ` (${draft.supervisor_name || 'Tổ trưởng'})`],
    ['Tiêu đề', draft.subject],
    ['Sự kiện', `${draft.event_id} (${draft.camera_id})`]
  ].forEach(([k, v]) => {
    dl.appendChild(makeEl('dt', '', k));
    dl.appendChild(makeEl('dd', '', v));
  });
  box.appendChild(dl);

  if (draft.evidence_url) {
    const img = makeEl('img');
    img.src = draft.evidence_url;
    img.style.maxWidth = '100%';
    img.style.maxHeight = '160px';
    img.style.objectFit = 'cover';
    img.style.borderRadius = '4px';
    img.style.border = '1px solid #ef4444';
    img.style.marginBottom = '10px';
    box.appendChild(img);
  }

  const promptText = makeEl('div', '', '👉 Quản đốc có xác nhận GỬI EMAIL THẬT đến địa chỉ trên không?');
  promptText.style.fontWeight = '600';
  promptText.style.marginBottom = '12px';
  promptText.style.color = '#e2e8f0';
  box.appendChild(promptText);

  const actRow = makeEl('div', 'row');
  actRow.style.gap = '8px';

  const bSend = makeEl('button', 'btn btn-sm btn-primary', '🚀 XÁC NHẬN GỬI THẬT (GMAIL SMTP)');
  const bCancel = makeEl('button', 'btn btn-sm btn-danger', '❌ HỦY BỎ');

  bSend.addEventListener('click', async () => {
    bSend.disabled = true;
    bCancel.disabled = true;
    bSend.textContent = '⏳ ĐANG KẾT NỐI GMAIL SMTP...';
    try {
      const res = await authFetch('/api/v1/dispatch/send', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ event_id: draft.event_id, recipient: draft.recipient })
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      promptText.innerHTML = `<span style="color: #10b981; font-weight: bold;">✅ ${data.message} (Lúc: ${data.sent_at})</span>`;
      actRow.remove();
      toast('Đã gửi email khẩn cấp thành công qua Gmail!', 'success');
    } catch (err) {
      toast('Lỗi gửi email: ' + err.message, 'error');
      bSend.disabled = false;
      bCancel.disabled = false;
      bSend.textContent = '🚀 THỬ GỬI LẠI';
    }
  });

  bCancel.addEventListener('click', () => {
    box.remove();
    toast('Đã hủy gửi email.', 'info');
  });

  actRow.appendChild(bSend);
  actRow.appendChild(bCancel);
  box.appendChild(actRow);

  el.messages.appendChild(box);
  el.messages.scrollTop = el.messages.scrollHeight;
}


/* Phản hồi mô phỏng – fallback khi không có backend */
function simulatedReply(text) {
  const t = text.toLowerCase();
  const vid = state.videos.find((v) => v.code === state.activeVideo);
  if (/bằng chứng|ảnh/.test(t)) {
    return { text: 'Đây chỉ là thẻ kết quả mẫu để kiểm tra giao diện.',
      events: [{ id: 'DEMO-001', source: vid ? vid.name : 'CAM-03', time: 6, type: 'Đi vào vùng cấm xe nâng', level: 'Cao', status: 'Chưa xử lý', evidenceUrl: '/storage/evidence/EVT-20261019-001.jpg' }], code: 'CAM-03' };
  }
  return { text: 'Tôi là Trợ Lý Giám Sát An Toàn Kho. Hãy hỏi tôi về tình hình vi phạm ở các camera.' };
}

window.sendCurrentChatMessage = function(msg) {
  if (msg && el.chatInput) el.chatInput.value = msg;
  sendMessage();
};

async function sendMessage() {
  const text = el.chatInput.value.trim();
  if (!text) return;
  el.chatInput.value = '';
  addMessage('user', text);
  setBotStatus('AI đang suy luận & tra cứu...', 'busy');
  el.btnSend.disabled = true;

  try {
    const res = await fetch(CONFIG.API_CHAT || '/api/v1/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        message: text,
        active_camera: state.selectedCam || 'CAM-03',
        thread_id: state.threadId || 'default_session'
      })
    });

    if (!res.ok) {
      const errData = await res.json().catch(() => ({}));
      throw new Error(errData.detail || `Lỗi máy chủ (${res.status})`);
    }

    const data = await res.json();
    setBotStatus('AI đang trả lời...', 'busy');

    // Tự động xác định camera mục tiêu từ response hoặc events
    let targetCam = data.active_camera;
    if (!targetCam && data.events && data.events.length > 0 && data.events[0].source) {
      const m = data.events[0].source.match(/CAM-\d+/i);
      if (m) targetCam = m[0].toUpperCase();
    }
    if (!targetCam) targetCam = state.selectedCam;

    const targetVid = (data.events && data.events[0]?.videoUrl) || data.video_url;
    let targetSec = null;
    if (typeof data.seek_second === 'number' && data.seek_second >= 0) {
      targetSec = data.seek_second;
    } else if (data.events && data.events.length > 0 && typeof data.events[0].time === 'number') {
      targetSec = data.events[0].time;
    }

    // TỰ ĐỘNG HÓA VỚI CCTV WEB PLAYER (Kích hoạt ngay khi AI tìm thấy kết quả)
    if (targetSec !== null && targetCam) {
      seekTo(targetCam, targetSec, targetVid);
    } else if (targetCam && targetCam !== state.selectedCam) {
      selectCamera(targetCam);
    }

    // Hiển thị tin nhắn trả lời từ LangGraph Agent với hiệu ứng Streaming
    addMessage('bot', data.reply, {
      sim: false,
      events: data.events,
      code: targetCam,
      stream: true,
      onDone: () => {
        setBotStatus('Hoàn thành', 'done');
        // Đảm bảo tua lại đúng thời điểm sau khi gõ xong tin nhắn
        if (targetSec !== null && targetCam) {
          seekTo(targetCam, targetSec, targetVid);
        }
      }
    });

  } catch (err) {
    console.warn('Lỗi gọi chat API backend, sử dụng mô phỏng fallback:', err);
    // Fallback neu Backend chua chay
    const r = simulatedReply(text);
    addMessage('bot', r.text + ` (Lưu ý: Không gọi được Backend API: ${err.message})`, {
      sim: true,
      events: r.events,
      code: r.code
    });
    setBotStatus('Lỗi kết nối', 'error');
  } finally {
    el.btnSend.disabled = false;
    setTimeout(() => setBotStatus('Sẵn sàng'), 3000);
  }
}

function clearChat() {
  if (!state.chat.length || !confirm('Xóa toàn bộ lịch sử chat và làm mới bộ nhớ AI?')) return;
  state.chat = []; save(CONFIG.CHAT_KEY, []);
  state.threadId = 'session_' + Date.now();
  save(CONFIG.THREAD_KEY, state.threadId);
  el.messages.innerHTML = '';
  addMessage('system', 'Đã xóa lịch sử chat và làm mới bộ nhớ phiên làm việc của AI.');
}

function initChat() {
  state.threadId = load(CONFIG.THREAD_KEY, null);
  if (!state.threadId) {
    state.threadId = 'session_' + Date.now();
    save(CONFIG.THREAD_KEY, state.threadId);
  }
  state.chat = load(CONFIG.CHAT_KEY, []);
  if (!state.chat.length) {
    addMessage('system', 'Chào bạn! Tôi là Trợ Lý Giám Sát An Toàn Kho Thông Minh (Smart Warehouse AI Agent). Bạn có thể hỏi tôi về các vi phạm an toàn, tra cứu quy định và yêu cầu tua video tới thời điểm vi phạm.');
  } else {
    state.chat.forEach(renderMessage);
  }
}
