/* =========================================================
   ĐĂNG NHẬP QUẢN ĐỐC
   Gửi email / đổi trạng thái sự kiện cần đăng nhập (cùng mật khẩu ADMIN_PASSWORD với /admin.html).
   authFetch() = fetch(), gặp 401 thì mở hộp đăng nhập rồi gọi lại 1 lần.
   ========================================================= */
let loginPending = null;

function openLogin() {
  if (loginPending) return loginPending;
  loginPending = new Promise((resolve) => {
    const back = document.createElement('div');
    back.className = 'modal-backdrop';
    back.innerHTML = `
      <form class="modal" style="max-width:360px" role="dialog" aria-modal="true" aria-label="Đăng nhập quản đốc">
        <div class="modal-head"><h2>Đăng nhập quản đốc</h2></div>
        <div style="padding:16px;display:grid;gap:10px">
          <input type="password" autocomplete="current-password" placeholder="Mật khẩu quản trị" aria-label="Mật khẩu quản trị" required>
          <div role="alert" style="color:#ff4d4f;min-height:1.2em"></div>
          <div style="display:flex;gap:8px;justify-content:flex-end">
            <button type="button" class="btn btn-sm">Hủy</button>
            <button type="submit" class="btn btn-sm btn-primary">Đăng nhập</button>
          </div>
        </div>
      </form>`;
    const form = back.querySelector('form');
    const input = back.querySelector('input');
    const error = back.querySelector('[role="alert"]');
    const done = (ok) => { back.remove(); loginPending = null; resolve(ok); };
    back.querySelector('button[type="button"]').addEventListener('click', () => done(false));
    form.addEventListener('submit', async (ev) => {
      ev.preventDefault();
      try {
        const res = await fetch('/api/v1/admin/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ password: input.value }),
        });
        if (res.ok) { toast('Đã đăng nhập quản đốc.', 'success'); done(true); return; }
        const body = await res.json().catch(() => ({}));
        error.textContent = body.detail || 'Đăng nhập thất bại';
      } catch (e) {
        error.textContent = 'Không kết nối được máy chủ';
      }
    });
    document.body.appendChild(back);
    input.focus();
  });
  return loginPending;
}

async function authFetch(url, options) {
  const res = await fetch(url, options);
  if (res.status !== 401 || !(await openLogin())) return res;
  return fetch(url, options);
}
