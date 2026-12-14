/* Trang nhật ký Agent: số liệu hôm nay + từng việc đã làm (GET /api/v1/agent/journal). */
function cell(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text ?? '';
  return node;
}

async function refresh() {
  try {
    const res = await fetch('/api/v1/agent/journal');
    if (!res.ok) return;
    const { stats, actions } = await res.json();
    const c = stats.counts;
    const speed = stats.avg_seconds_to_propose;
    const figures = [
      ['Vi phạm phát hiện', c['Phát hiện'] || 0],
      ['Đề xuất đã soạn', c['Đề xuất'] || 0],
      ['Giây để ra đề xuất', speed ?? '—'],
      ['Người duyệt gửi', c['Duyệt và gửi email'] || 0],
      ['Bỏ qua', c['Bỏ qua đề xuất'] || 0],
      ['Lần theo dõi lại', c['Theo dõi'] || 0],
    ];
    document.getElementById('cards').replaceChildren(...figures.map(([label, value]) => {
      const card = document.createElement('div');
      card.className = 'card';
      card.append(cell('b', value), cell('span', label));
      return card;
    }));
    document.getElementById('rows').replaceChildren(...actions.map((a) => {
      const row = document.createElement('tr');
      row.append(...[a.ts.replace('T', ' '), a.actor, a.action, a.camera_id, a.event_id, a.detail].map((v) => cell('td', v)));
      return row;
    }));
  } catch (e) {
    console.warn('Không tải được nhật ký:', e);
  }
}
refresh();
setInterval(refresh, 5000);
