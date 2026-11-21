/* =========================================================
   QUẢN TRỊ – khởi động: đăng nhập / đăng xuất, cập nhật realtime qua SSE
   ========================================================= */
let appStarted = false;
let adminES = null;

const TAB_VIEWS = { upload: 'appView', library: 'libraryView', cameras: 'camerasView', zones: 'zonesView',
  violations: 'violationsView', timeline: 'timelineView' };
let currentTab = 'upload';

async function showTab(tab) {
  if (currentTab === 'zones' && tab !== 'zones' && Z.dirty && !(await confirmDiscard())) return;
  if (currentTab === 'zones' && tab !== 'zones') Z.dirty = false;
  currentTab = tab;
  Object.entries(TAB_VIEWS).forEach(([t, id]) => { $a(id).hidden = t !== tab; });
  document.querySelectorAll('#tabBar button').forEach((b) => {
    b.classList.toggle('active', b.dataset.tab === tab);
    b.setAttribute('aria-selected', b.dataset.tab === tab);
  });
  if (tab === 'library') loadLibrary();
  if (tab === 'cameras') loadCameras();
  if (tab === 'zones' && !Z.cam) loadZoneEditor(A.cameras[0] && A.cameras[0].camera_id);
  if (tab === 'zones' && Z.cam) drawZones();
  if (tab === 'violations') loadViolations();
  if (tab === 'timeline') loadTimeline();
  try { localStorage.setItem('admin_tab', tab); } catch (e) { /* */ }
}

function showLogin(msg) {
  Object.values(TAB_VIEWS).forEach((id) => { $a(id).hidden = true; });
  $a('tabBar').hidden = true;
  $a('btnLogout').hidden = true;
  $a('loginView').hidden = false;
  $a('loginErr').textContent = msg || '';
  $a('loginPassword').focus();
}

async function showApp() {
  $a('loginView').hidden = true;
  $a('tabBar').hidden = false;
  $a('btnLogout').hidden = false;
  if (!appStarted) {
    appStarted = true;
    initUpload();
    initSchedules();
    initLibrary();
    initCameras();
    initZones();
    initViolations();
    initTimeline();
    connectAdminSSE();
    document.querySelectorAll('#tabBar button').forEach((b) => b.addEventListener('click', () => showTab(b.dataset.tab)));
  }
  let tab = 'upload';
  try { tab = localStorage.getItem('admin_tab') || 'upload'; } catch (e) { /* */ }
  await loadCameras();
  showTab(TAB_VIEWS[tab] ? tab : 'upload');
  loadRecordings();
  loadSchedules();
}

/* Dùng chung luồng SSE của hệ thống: camera đổi nguồn / có sự kiện -> làm mới bảng ngay */
function connectAdminSSE() {
  adminES = new EventSource('/api/v1/alerts/stream');
  let t = null;
  const refresh = () => {
    clearTimeout(t);
    t = setTimeout(() => {
      loadCameras(); loadSchedules();
      if (currentTab === 'library') loadLibrary();
      if (currentTab === 'timeline') loadTimeline();
    }, 300);
  };
  ['SOURCE_CHANGED', 'CAMERA_OFFLINE', 'CAMERA_ONLINE', 'EVENT_STARTED', 'EVENT_ENDED']
    .forEach((type) => adminES.addEventListener(type, refresh));
}

async function adminInit() {
  A.onUnauthorized = () => showLogin('Phiên đăng nhập đã hết hạn, vui lòng đăng nhập lại.');
  setInterval(() => { $a('clock').textContent = new Date().toTimeString().slice(0, 8); }, 1000);

  $a('loginForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    const btn = $a('btnLogin');
    btn.disabled = true;
    $a('loginErr').textContent = '';
    try {
      await api('/login', { method: 'POST', body: { password: $a('loginPassword').value } });
      $a('loginPassword').value = '';
      await showApp();
    } catch (err) {
      $a('loginErr').textContent = err.message;
    } finally { btn.disabled = false; }
  });
  $a('btnLogout').addEventListener('click', async () => {
    try { await api('/logout', { method: 'POST' }); } catch (e) { /* */ }
    showLogin('Đã đăng xuất.');
  });

  try { await api('/me'); await showApp(); } catch (e) { showLogin(''); }
}
adminInit();
