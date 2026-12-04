"""降级草稿。

模型超时、返回非法结构或时钟异常时，客户仍然要收到一条能看懂的答复，
而不是空草稿或 500。降级草稿只说三件事：收到、人工在跟、要客户确认一件事。
不含价格、不含交期、不含任何承诺，避免在降级路径上产生新的合规问题。
"""

from __future__ import annotations

FALLBACK_DRAFTS: dict[str, str] = {
    "de": (
        "Vielen Dank für Ihre Anfrage. Ihre Nachricht ist bei uns eingegangen und wird "
        "gerade von einem Menschen bearbeitet, weil unser automatischer Entwurf zurzeit "
        "nicht verfügbar ist. Bitte nennen Sie uns den Bestimmungshafen, damit wir das "
        "Angebot für das angefragte Modell zusammenstellen können.\n"
        "Mit freundlichen Grüßen, SYN-SALES, Eva Synthetic, desk@example.com."
    ),
    "en": (
        "Thank you for your inquiry. Your message reached us and a colleague is handling it "
        "manually, because our automatic drafting service is temporarily unavailable. "
        "Please confirm the destination port so we can prepare the quotation for the model "
        "you asked about.\n"
        "Kind regards, SYN-SALES, Eva Synthetic, desk@example.com."
    ),
    "es": (
        "Gracias por su consulta. Hemos recibido su mensaje y un compañero lo está "
        "tramitando manualmente porque nuestro servicio automático de borradores no está "
        "disponible en este momento. Confírmenos el puerto de destino para poder preparar "
        "la cotización del modelo solicitado.\n"
        "Saludos, SYN-SALES, Eva Synthetic, desk@example.com."
    ),
    "pt": (
        "Obrigado pela sua consulta. Recebemos a sua mensagem e um colega está a tratar "
        "manualmente, porque o nosso serviço automático de rascunhos não está disponível "
        "neste momento. Confirme o porto de destino para prepararmos a cotação do modelo "
        "solicitado.\n"
        "Com os melhores cumprimentos, SYN-SALES, Eva Synthetic, desk@example.com."
    ),
    "fr": (
        "Merci pour votre demande. Votre message nous est bien parvenu et un collègue le "
        "traite manuellement, notre service de brouillon automatique étant momentanément "
        "indisponible. Merci de confirmer le port de destination afin de préparer le devis "
        "du modèle demandé.\n"
        "Cordialement, SYN-SALES, Eva Synthetic, desk@example.com."
    ),
    "ja": (
        "お問い合わせありがとうございます。自動下書き機能が現在ご利用いただけないため、"
        "担当者が手動で、確認しております。ご依頼いただいたモデルのお見積りを作成するため、"
        "仕向港をご教示ください。\n"
        "よろしくお願いいたします。SYN-SALES, Eva Synthetic, desk@example.com。"
    ),
    "ko": (
        "문의해 주셔서 감사합니다. 자동 초안 서비스가 현재 사용할 수 없어 담당자가 직접 "
        "확인하고 있습니다. 요청하신 모델의 견적을 준비하려면 도착항을 알려 주십시오.\n"
        "감사합니다. SYN-SALES, Eva Synthetic, desk@example.com."
    ),
    "ar": (
        "شكرا لاستفسارك. وصلتنا رسالتك ويتابعها زميل يدويا لأن خدمة إعداد المسودة "
        "التلقائية غير متاحة حاليا. نرجو تأكيد ميناء الوصول حتى نتمكن من إعداد عرض "
        "السعر للطراز المطلوب.\n"
        "مع التحية، SYN-SALES، Eva Synthetic، desk@example.com."
    ),
    "ru": (
        "Спасибо за запрос. Ваше сообщение получено, и коллега ведёт его вручную, так как "
        "сервис автоматических черновиков сейчас недоступен. Уточните, пожалуйста, порт "
        "назначения, чтобы мы подготовили предложение по запрошенной модели.\n"
        "С уважением, SYN-SALES, Eva Synthetic, desk@example.com."
    ),
    "tr": (
        "Talebiniz için teşekkür ederim. Mesajınız bize ulaştı ve otomatik taslak hizmeti "
        "şu anda kullanılamadığı için bir meslektaşımız manuel olarak ilgileniyor. İstediğiniz "
        "model için teklif hazırlayabilmemiz adına varış limanını teyit eder misiniz?\n"
        "Saygılarımızla, SYN-SALES, Eva Synthetic, desk@example.com."
    ),
    "vi": (
        "Cảm ơn quý khách đã liên hệ. Tin nhắn của quý khách đã được nhận và một nhân viên "
        "đang xử lý thủ công vì dịch vụ soạn thảo tự động hiện không khả dụng. Vui lòng xác nhận "
        "cảng đến để chúng tôi có thể chuẩn bị báo giá cho mã sản phẩm quý khách hỏi.\n"
        "Trân trọng, SYN-SALES, Eva Synthetic, desk@example.com."
    ),
    "th": (
        "ขอบคุณสำหรับการติดต่อ ข้อความของคุณได้รับแล้วและเจ้าหน้าที่กำลังดำเนินการด้วยตนเอง "
        "เนื่องจากระบบร่างอัตโนมัติใช้งานไม่ได้ในขณะนี้ กรุณายืนยันท่าเรือปลายทางเพื่อให้เรา "
        "จัดทำใบเสนอราคาสำหรับรุ่นที่คุณสอบถาม\n"
        "ด้วยความเคารพ SYN-SALES, Eva Synthetic, desk@example.com"
    ),
}


def fallback_draft(language: str) -> str:
    """按语言取兜底草稿；没有对应语言就用英文。"""
    base = (language or "en").split("-")[0].lower()
    return FALLBACK_DRAFTS.get(base, FALLBACK_DRAFTS["en"])
