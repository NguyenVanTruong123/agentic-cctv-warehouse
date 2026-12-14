/* =========================================================
   CAMERA
   ========================================================= */
async function initCameras() {
  try {
    const res = await fetch(CONFIG.API_CAMERAS);
    if (res.ok) {
      const data = await res.json();
      if (Array.isArray(data) && data.length > 0) {
        state.cameras = data;
        state.selectedCam = data[0].id;
        renderCameras();
        renderStage();
        if (typeof initLive === 'function') initLive();   // camera ảo (live.js) – tắt thì web giữ như cũ
        return;
      }
    }
  } catch (err) {
    console.warn("Khong the tai camera tu backend, dung fallback:", err);
  }

  // Fallback mac dinh cho he thong
  state.cameras = [
    {
      id: 'CAM-03',
      name: 'CAM-03 - Camera Cửa Kho Số 3 - Dock Bốc Dỡ',
      location: 'Nhà Kho Thông Minh - Khu Vực Cửa Số 3',
      live: true,
      videoUrl: '/storage/cctv_videos/dock_boc_do_preview.mp4'
    }
  ];
  state.selectedCam = state.cameras[0].id;
  renderCameras();
  renderStage();
}

function renderCameras() {
  el.camList.innerHTML = '';
  state.cameras.forEach((cam) => {
    const info = typeof liveCamInfo === 'function' ? liveCamInfo(cam.id) : null;   // camera ảo (live.js)
    const on = info ? !info.down : cam.live;
    const b = makeEl('button', 'btn cam-btn' + (on ? ' on' : '') + (cam.id === state.selectedCam ? ' selected' : '')
      + (info && info.alarm ? ' alarm' : '') + (info && info.down ? ' down' : ''));
    b.type = 'button';
    b.appendChild(makeEl('span', 'dot'));
    const box = makeEl('span');
    box.appendChild(document.createTextNode(cam.name.split(' - ')[1] ? cam.id + ': ' + cam.name.split(' - ')[1] : cam.name));
    box.appendChild(makeEl('small', '', info ? info.text : (cam.live ? 'Đang trực tiếp (ACTIVE)' : 'Ngoại tuyến (OFFLINE)')));
    b.appendChild(box);
    if (info && info.count) {
      const badge = makeEl('span', 'cam-badge', String(info.count));
      badge.title = `${info.count} sự kiện đang diễn ra`;
      b.appendChild(badge);
    }
    b.addEventListener('click', () => selectCamera(cam.id));
    el.camList.appendChild(b);
  });
  // Cập nhật dropdown camera trong form
  el.fCam.innerHTML = '';
  state.cameras.forEach((c) => el.fCam.add(new Option(c.name, c.id)));
  el.fCam.add(new Option('Camera khác', 'OTHER'));
}

function selectCamera(id) {
  state.selectedCam = id;
  state.activeVideo = null;
  if (typeof LIVE !== 'undefined') {
    LIVE.playback = null;                                       // chọn camera = quay về LIVE
    el.stage.classList.toggle('alarm', typeof ongoingCount === 'function' && ongoingCount(id) > 0);
  }
  renderCameras();
  renderStage();
  if (typeof renderLibrary === 'function') renderLibrary();
}

function addSampleCamera() {
  const n = state.cameras.length + 1;
  const cam = { id: `CAM ${pad(n)}`, name: `CAM ${pad(n)} - Camera mẫu`, live: false };
  state.cameras.push(cam);
  save(CONFIG.CAM_KEY, state.cameras);
  selectCamera(cam.id);
  toast(`Đã thêm ${cam.name} (chưa kết nối nguồn).`, 'success');
}
