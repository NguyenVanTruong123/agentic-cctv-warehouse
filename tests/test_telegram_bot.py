"""Bot Telegram: gửi đề xuất kèm nút, chỉ chủ bot bấm được, đồng bộ khi đã duyệt ở web. Không gọi mạng thật."""
import smtplib

from src.agent import telegram_bot as tg
from src.services.email_service import EmailService
from src.services import alert_bus

OWNER = "42"
BRIEF = {"brief_id": "b1", "event_id": "EVT-KHONG-CO-ANH", "camera_id": "CAM-04", "violation_name": "Thieu ao",
         "priority": "CAO", "assessment": "a", "recommended_action": "r", "email_subject": "s",
         "steps": [{"label": "Tra lịch sử tái phạm"}], "status": "PENDING"}


class FakeTelegram:
    def __init__(self):
        self.calls = []
        self.next_id = 100

    def __call__(self, method, data=None, files=None, timeout=None):
        self.calls.append((method, data))
        self.next_id += 1
        return {"message_id": self.next_id}

    def methods(self):
        return [m for m, _ in self.calls]


def make_bot(actions=None, chat_id=OWNER):
    http = FakeTelegram()
    bot = tg.TelegramBot(token="t", chat_id=chat_id, bus=alert_bus.AlertBus(), http=http, actions=actions or {})
    return bot, http


def press(bot, data, user=OWNER):
    bot.handle_update({"callback_query": {"id": "q", "data": data, "from": {"id": int(user)},
                                          "message": {"message_id": 101}}})


def test_gui_de_xuat_kem_nut_duyet():
    bot, http = make_bot()
    bot.notify(BRIEF)
    method, data = http.calls[0]
    assert method == "sendMessage" and "Thieu ao" in data["text"]           # không có ảnh -> gửi chữ
    buttons = data["reply_markup"]["inline_keyboard"][0]
    assert [b["callback_data"] for b in buttons] == ["approve:b1", "dismiss:b1"]
    bot.notify(BRIEF)                                                         # không gửi trùng
    assert http.methods() == ["sendMessage"]


def test_nguoi_la_bam_nut_bi_tu_choi():
    called = []
    bot, http = make_bot({"approve": lambda b, actor: called.append(b) or {"recipient": "x"}})
    press(bot, "approve:b1", user="999")
    assert called == [] and http.calls[0][1]["text"] == "Bạn không có quyền."


def test_chu_bot_bam_duyet_thi_chay_thao_tac_va_an_nut():
    called = []
    bot, http = make_bot({"approve": lambda b, actor: called.append((b, actor)) or {"recipient": "to@x"}})
    press(bot, "approve:b1")
    assert called == [("b1", tg.ACTOR)]
    assert "editMessageReplyMarkup" in http.methods()
    assert "to@x" in http.calls[-1][1]["text"]


def test_thao_tac_loi_thi_bao_lai_va_giu_nut():
    def fail(brief_id, actor):
        raise RuntimeError("SMTP hong")
    bot, http = make_bot({"approve": fail})
    press(bot, "approve:b1")
    assert "SMTP hong" in http.calls[-1][1]["text"] and "editMessageReplyMarkup" not in http.methods()


def test_chua_co_ma_chat_thi_bao_ma_cho_nguoi_dung():
    bot, http = make_bot(chat_id="")
    bot.handle_update({"message": {"chat": {"id": 777}, "from": {"id": 777}, "text": "/start"}})
    assert "TELEGRAM_CHAT_ID=777" in http.calls[0][1]["text"]
    bot.notify(BRIEF)                                                         # chưa có mã -> không gửi gì
    assert len(http.calls) == 1


def test_duyet_o_web_thi_nut_tren_dien_thoai_bien_mat_va_co_tin_theo_doi():
    bot, http = make_bot()
    bot.notify(BRIEF)
    bot.notify({**BRIEF, "status": "SENT", "followup": {"state": "CLOSE", "text": "Hết vi phạm", "done": False}})
    assert http.methods() == ["sendMessage", "editMessageReplyMarkup", "sendMessage"]
    assert http.calls[-1][1]["reply_markup"]["inline_keyboard"][0][0]["callback_data"] == "close:b1"


def test_khong_co_token_thi_khong_bat():
    bot = tg.TelegramBot(token="", chat_id="", bus=alert_bus.AlertBus(), http=FakeTelegram())
    bot._from_env = False
    bot.start()
    assert bot._executor is None


def test_email_sai_mat_khau_thi_bao_ro_nguyen_nhan(monkeypatch):
    class FakeSMTP:
        def __init__(self, *a, **k): pass
        def starttls(self): pass
        def ehlo(self): pass
        def auth_plain(self, challenge=None): return ""
        def auth(self, mech, func): raise smtplib.SMTPAuthenticationError(535, b"BadCredentials")

    service = EmailService()
    service.sender_email, service.app_password = "a@gmail.com", "x"
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    res = service.send_email("b@gmail.com", "s", "<p>x</p>")
    assert not res["success"] and "SMTP_APP_PASSWORD" in res["error"]


def test_email_loi_ao_bao_ho_khong_noi_ve_vat_can():
    draft = EmailService().compose_dispatch_email(
        event={"event_id": "E1", "camera_id": "CAM-04", "violation_type": "UNIFORM_PPE_VIOLATION",
               "violation_name": "Không mặc đồ bảo hộ", "status": "UNRESOLVED"}, recipient="b@gmail.com")
    text = draft["subject"] + draft["body_text"] + draft["body_html"]
    assert "Không mặc đồ bảo hộ" in text and "vật cản" not in text and "GIẢI TỎA" not in text


def test_tin_dai_van_gon_va_giu_dong_cuoi():
    text = tg.caption({**BRIEF, "assessment": "Câu một dài. " * 200, "recommended_action": "Làm ngay " * 100})
    assert len(text) < 800 and text.endswith("Email soạn sẵn: s")


def test_anh_dang_ghi_do_thi_khong_gui_anh_hong(tmp_path):
    img = tmp_path / "e.jpg"
    img.write_bytes(b"\xff\xd8 nua chung")
    assert tg.read_jpeg(img, tries=2, wait=0) is None
    img.write_bytes(b"\xff\xd8 du \xff\xd9")
    assert tg.read_jpeg(img, tries=1) == b"\xff\xd8 du \xff\xd9"
