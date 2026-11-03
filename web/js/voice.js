/**
 * Module voice.js:
 * Voice AI Safety Copilot - Chế độ Bấm-để-nói (Push-to-Talk) & Đọc phản hồi Tiếng Việt.
 * 
 * Tính năng:
 *   1. Bấm nút [🎙️ NÓI] để bắt đầu thu âm tiếng Việt trực tiếp (hoàn toàn KHÔNG chạy ngầm, KHÔNG tự kích hoạt).
 *   2. Hiển thị chữ chạy trực tiếp theo thời gian thực vào ô chat khi người dùng đang nói.
 *   3. Tự động gửi câu lệnh khi người dùng dứt lời (hoặc bấm nút gửi).
 *   4. Phát chuông "Ting 🔔" qua Web Audio API (0ms latency).
 *   5. Phát giọng đọc tiếng Việt tự nhiên chuẩn Google Assistant (1.18x dứt khoát) qua /api/v1/tts.
 *   6. Nút Bật/Tắt Loa [🔊/🔇] để quản lý âm thanh.
 */

class VoiceManager {
  constructor() {
    this.recognition = null;
    this.audioCtx = null;
    this.isListening = false;
    this.ttsEnabled = true;
    this.selectedVoice = null;
    this.currentAudio = null;

    this.initAudioContext();
    this.initSpeechRecognition();
    this.initSpeechSynthesis();
  }

  /* Khởi tạo Web Audio API để phát chuông Ting tức thì */
  initAudioContext() {
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) {
        this.audioCtx = new AudioCtx();
      }
    } catch (e) {
      console.warn('[VOICE] AudioContext khong kha dung:', e);
    }
  }

  /* Phát tiếng chuông "Ting 🔔" báo hiệu AI đã ghi nhận giọng nói */
  playChime() {
    if (!this.audioCtx) return;
    try {
      if (this.audioCtx.state === 'suspended') {
        this.audioCtx.resume();
      }
      const now = this.audioCtx.currentTime;

      // Nốt chuông kép ngân vang (880Hz A5 -> 1320Hz E6)
      const osc = this.audioCtx.createOscillator();
      const gain = this.audioCtx.createGain();

      osc.type = 'sine';
      osc.frequency.setValueAtTime(880, now);
      osc.frequency.exponentialRampToValueAtTime(1320, now + 0.08);

      gain.gain.setValueAtTime(0.001, now);
      gain.gain.linearRampToValueAtTime(0.25, now + 0.03);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.45);

      osc.connect(gain);
      gain.connect(this.audioCtx.destination);

      osc.start(now);
      osc.stop(now + 0.5);
    } catch (e) {
      console.warn('[VOICE] Loi phat chuong:', e);
    }
  }

  /* Khởi tạo bộ nhận diện giọng nói tiếng Việt (STT) */
  initSpeechRecognition() {
    const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRec) {
      console.warn('[VOICE] Trình duyệt không hỗ trợ Web Speech API.');
      return;
    }

    this.recognition = new SpeechRec();
    this.recognition.lang = 'vi-VN';
    this.recognition.continuous = false; // Thu âm một câu khi người dùng bấm nút
    this.recognition.interimResults = true;
    this.recognition.maxAlternatives = 1;

    this.recognition.onstart = () => {
      this.isListening = true;
      this.updateMicUI();
      this.setStatus('Đang lắng nghe tiếng Việt... Hãy nói câu lệnh!', 'active');
    };

    this.recognition.onresult = (event) => {
      let finalTranscript = '';
      let interimTranscript = '';

      for (let i = event.resultIndex; i < event.results.length; ++i) {
        const item = event.results[i];
        const text = item[0].transcript;
        if (item.isFinal) {
          finalTranscript += text;
        } else {
          interimTranscript += text;
        }
      }

      const activeText = (finalTranscript || interimTranscript).trim();
      if (!activeText) return;

      // Hiển thị chữ chạy trực tiếp theo thời gian thực vào ô chat
      const inputEl = document.getElementById('chatInput');
      if (inputEl) {
        inputEl.value = activeText;
      }

      if (finalTranscript) {
        this.stopSpeaking();
        this.playChime();
        this.setStatus(`Đã ghi nhận: "${finalTranscript}"`, 'success');
        this.stopListening();
        this.handleVoiceCommand(finalTranscript);
      } else {
        this.setStatus(`Đang nghe: "${activeText}"...`, 'busy');
      }
    };

    this.recognition.onerror = (event) => {
      console.warn('[VOICE ERROR]', event.error);
      this.isListening = false;
      this.updateMicUI();
      if (event.error === 'not-allowed') {
        this.setStatus('Chưa cấp quyền Micro! Bấm biểu tượng 🔒 trên thanh địa chỉ', 'error');
        if (typeof toast === 'function') {
          toast('Chưa cấp quyền Micro! Hãy bấm vào biểu tượng ổ khóa 🔒 trên thanh địa chỉ và chọn Cho phép (Allow).', 'error');
        }
      } else if (event.error === 'no-speech') {
        this.setStatus('Chưa nghe thấy giọng nói, hãy bấm [NÓI] và nói lại gần mic...', 'busy');
      } else if (event.error !== 'aborted') {
        this.setStatus('Trạng thái nhận diện: ' + event.error, '');
      }
    };

    this.recognition.onend = () => {
      this.isListening = false;
      this.updateMicUI();
      // Không tự ý khởi động lại ngầm, kết thúc phiên thu âm
    };
  }

  /* Khởi tạo bộ phát âm thanh Text-to-Speech (TTS) */
  initSpeechSynthesis() {
    if (!('speechSynthesis' in window)) {
      console.warn('[VOICE] Trình duyệt không hỗ trợ SpeechSynthesis.');
      return;
    }

    try {
      window.speechSynthesis.cancel();
    } catch (e) {}

    const loadVoices = () => {
      const voices = window.speechSynthesis.getVoices();
      if (!voices || voices.length === 0) return;

      // Ưu tiên: Microsoft Hoài My / Nam Minh hoặc Google Tiếng Việt
      let best = voices.find((v) => v.lang.startsWith('vi') && (v.name.includes('HoaiMy') || v.name.includes('Hoài My')));
      if (!best) {
        best = voices.find((v) => v.lang.startsWith('vi') && (v.name.includes('NamMinh') || v.name.includes('Nam Minh')));
      }
      if (!best) {
        best = voices.find((v) => v.lang.startsWith('vi') && v.name.includes('Google'));
      }
      if (!best) {
        best = voices.find((v) => v.lang.startsWith('vi') || v.lang.includes('VN'));
      }

      this.selectedVoice = best;
    };

    loadVoices();
    if (window.speechSynthesis.onvoiceschanged !== undefined) {
      window.speechSynthesis.onvoiceschanged = loadVoices;
    }
  }

  /* Phát giọng đọc tiếng Việt tự nhiên (Ưu tiên Server Proxy Google TTS) */
  speak(text) {
    if (!this.ttsEnabled) return;
    if (!text || !text.trim()) return;

    // Hủy âm thanh đang phát dở trước đó
    this.stopSpeaking();

    // Làm sạch Markdown để phát âm tự nhiên
    const cleanText = this.sanitizeMarkdownForSpeech(text);
    if (!cleanText) return;

    try {
      const audioUrl = `/api/v1/tts?text=${encodeURIComponent(cleanText)}`;
      const audio = new Audio(audioUrl);
      // Tăng tốc độ đọc lên 1.18x để dứt khoát, nhanh nhẹn, chuyên nghiệp
      audio.defaultPlaybackRate = 1.18;
      audio.playbackRate = 1.18;
      this.currentAudio = audio;

      audio.onloadedmetadata = () => {
        audio.playbackRate = 1.18;
      };

      audio.onplay = () => {
        audio.playbackRate = 1.18;
        this.setStatus('AI đang phát biểu...', 'speaking');
      };

      audio.onended = () => {
        this.currentAudio = null;
        this.setStatus('');
      };

      audio.onerror = (e) => {
        console.warn('[VOICE] Lỗi tải audio từ server TTS, dùng fallback:', e);
        this.currentAudio = null;
        this.speakFallback(cleanText);
      };

      const playPromise = audio.play();
      if (playPromise !== undefined) {
        playPromise.catch((err) => {
          console.warn('[VOICE] Tự động phát âm thanh bị giới hạn:', err);
          this.currentAudio = null;
          this.setStatus('');
        });
      }
    } catch (err) {
      console.warn('[VOICE] Lỗi khởi tạo Audio player:', err);
      this.speakFallback(cleanText);
    }
  }

  /* Dự phòng SpeechSynthesis nội bộ nếu mất mạng */
  speakFallback(cleanText) {
    if (!('speechSynthesis' in window) || !this.selectedVoice) return;
    try {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(cleanText);
      utterance.voice = this.selectedVoice;
      utterance.lang = 'vi-VN';
      utterance.rate = 1.18;
      utterance.pitch = 1.0;
      utterance.onstart = () => this.setStatus('AI đang phát biểu...', 'speaking');
      utterance.onend = () => this.setStatus('');
      utterance.onerror = () => this.setStatus('');
      window.speechSynthesis.speak(utterance);
    } catch (e) {
      console.warn('[VOICE] Fallback speak error:', e);
    }
  }

  /* Dừng phát âm thanh */
  stopSpeaking() {
    if (this.currentAudio) {
      try {
        this.currentAudio.pause();
        this.currentAudio.currentTime = 0;
      } catch (e) {}
      this.currentAudio = null;
    }
    if ('speechSynthesis' in window) {
      try {
        window.speechSynthesis.cancel();
      } catch (e) {}
    }
    this.setStatus('');
  }

  /* Lọc bỏ cú pháp Markdown trước khi đọc */
  sanitizeMarkdownForSpeech(md) {
    if (!md) return '';
    let text = md;
    text = text.replace(/```[\s\S]*?```/g, '');
    text = text.replace(/\[([^\]]+)\]\([^\)]+\)/g, '$1');
    text = text.replace(/!\[([^\]]*)\]\([^\)]+\)/g, '');
    text = text.replace(/^#{1,6}\s+/gm, '');
    text = text.replace(/[*_]{1,3}([^*_]+)[*_]{1,3}/g, '$1');
    text = text.replace(/^[\s*\-•>]+\s*/gm, '');
    text = text.replace(/CAM[-_ ]?0?(\d+)/gi, 'Cam $1');
    text = text.replace(/\bAI\b/g, 'Ây Ai');
    text = text.replace(/\|[^\n]+\|/g, '');
    text = text.replace(/[-:]{3,}/g, '');
    text = text.replace(/[~`><#]/g, '');
    text = text.replace(/\s+/g, ' ').trim();

    const sentences = text.split(/(?<=[.!?])\s+/);
    if (sentences.length > 3) {
      text = sentences.slice(0, 3).join(' ') + ' Mời Quản đốc theo dõi chi tiết trên màn hình.';
    }
    return text;
  }

  /* Xử lý câu lệnh khi bắt được giọng nói */
  handleVoiceCommand(cmd) {
    if (!cmd || !cmd.trim()) return;
    console.log('[VOICE COMMAND EXECUTED]:', cmd);

    const inputEl = document.getElementById('chatInput');
    const sendBtn = document.getElementById('btnSend');
    if (inputEl) {
      inputEl.value = cmd;
    }
    if (typeof window.sendCurrentChatMessage === 'function') {
      window.sendCurrentChatMessage(cmd);
    } else if (sendBtn) {
      sendBtn.click();
    }
  }

  /* Bật / Tắt nhận diện Micro khi bấm nút [🎙️ NÓI] */
  async toggleListening() {
    if (!this.recognition) {
      if (typeof toast === 'function') {
        toast('Trình duyệt của bạn không hỗ trợ Micro (Web Speech API). Hãy dùng Chrome hoặc Edge.', 'warn');
      }
      return;
    }

    if (this.isListening) {
      // Người dùng bấm lần 2 để dừng nói và gửi ngay
      this.stopListening();
      const inputEl = document.getElementById('chatInput');
      const textToSend = inputEl ? inputEl.value.trim() : '';
      if (textToSend) {
        this.playChime();
        this.handleVoiceCommand(textToSend);
      } else {
        this.setStatus('Đã dừng thu âm', '');
      }
    } else {
      // Bắt đầu bấm nói: Kích hoạt Micro tường minh
      if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
        try {
          const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
          stream.getTracks().forEach(t => t.stop());
        } catch (err) {
          console.warn('[VOICE] User denied mic permission:', err);
          this.setStatus('Chưa cấp quyền Micro! Bấm biểu tượng 🔒 trên thanh địa chỉ', 'error');
          if (typeof toast === 'function') {
            toast('Vui lòng cho phép truy cập Micro để nói câu lệnh!', 'error');
          }
          return;
        }
      }

      this.stopSpeaking();
      this.playChime();
      this.setStatus('Đang lắng nghe... Hãy nói câu lệnh của bạn!', 'active');

      const inputEl = document.getElementById('chatInput');
      if (inputEl) {
        inputEl.placeholder = '🎙️ Đang nghe giọng nói của bạn... Hãy nói!';
        inputEl.focus();
      }

      this.startListening();
    }
  }

  startListening() {
    if (!this.recognition) return;
    try {
      if (this.audioCtx && this.audioCtx.state === 'suspended') {
        this.audioCtx.resume();
      }
      this.recognition.start();
    } catch (e) {
      if (e.name !== 'InvalidStateError') {
        console.warn('[VOICE] Start error:', e);
      }
    }
  }

  stopListening() {
    if (!this.recognition) return;
    try {
      this.recognition.stop();
    } catch (e) {
      console.warn('[VOICE] Stop error:', e);
    }
    this.isListening = false;
    this.updateMicUI();
  }

  /* Bật / Tắt loa đọc tiếng Việt */
  toggleTTS() {
    this.ttsEnabled = !this.ttsEnabled;
    const btn = document.getElementById('btnTtsToggle');
    if (btn) {
      btn.textContent = this.ttsEnabled ? '🔊' : '🔇';
      btn.title = this.ttsEnabled ? 'Đang BẬT âm thanh đọc tiếng Việt' : 'Đang TẮT âm thanh đọc';
    }
    if (!this.ttsEnabled) {
      this.stopSpeaking();
      if (typeof toast === 'function') {
        toast('Đã tắt âm thanh đọc tiếng Việt.', 'info');
      }
    } else {
      if (typeof toast === 'function') {
        toast('Đã bật âm thanh đọc tiếng Việt.', 'success');
      }
      this.speak('Âm thanh giọng đọc tiếng Việt đã sẵn sàng.');
    }
  }

  /* Cập nhật UI nút Micro */
  updateMicUI() {
    const micBtn = document.getElementById('btnMic');
    if (!micBtn) return;
    if (this.isListening) {
      micBtn.classList.add('mic-active');
      micBtn.innerHTML = '⏹️ ĐANG THU... (BẤM GỬI)';
      micBtn.title = 'Đang thu âm giọng nói của bạn. Nói xong tự gửi hoặc bấm để gửi ngay.';
    } else {
      micBtn.classList.remove('mic-active');
      micBtn.innerHTML = '🎙️ NÓI';
      micBtn.title = 'Bấm để nói tiếng Việt trực tiếp';
    }
  }

  /* Cập nhật nhãn trạng thái giọng nói */
  setStatus(text, type = '') {
    const elStatus = document.getElementById('voiceStatus');
    if (!elStatus) return;
    elStatus.textContent = text;
    elStatus.className = 'voice-status ' + (type ? `voice-${type}` : '');
  }
}

// Khởi tạo instance toàn cục
window.voiceManager = new VoiceManager();

// Kích hoạt AudioContext khi người dùng tương tác lần đầu
document.addEventListener('click', () => {
  if (window.voiceManager && window.voiceManager.audioCtx && window.voiceManager.audioCtx.state === 'suspended') {
    window.voiceManager.audioCtx.resume();
  }
}, { once: true });
