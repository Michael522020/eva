"""目标语言草稿。每种语言直接写，不从英语翻译。"""

from __future__ import annotations

from typing import Any


def build_draft(language: str, channel: str, slots: dict[str, Any]) -> str:
    if channel == "whatsapp":
        return _whatsapp(language, slots)
    builders = {
        "de": _german,
        "en": _english,
        "es": _spanish,
        "pt-BR": _portuguese,
        "pt": _portuguese,
        "fr": _french,
        "ja": _japanese,
        "ko": _korean,
        "ar": _arabic,
        "ru": _russian,
        "tr": _turkish,
        "vi": _vietnamese,
        "th": _thai,
    }
    builder = builders.get(language, _english)
    return builder(slots).strip()


def _facts(slots: dict[str, Any]) -> str:
    if slots.get("unit_price"):
        return f"{slots['unit_price']} {slots['currency']} {slots['incoterm']}"
    return ""


def _german(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = (
        f"Der Stückpreis gemäß der zitierten Preiszeile beträgt {price}."
        if price
        else "Zu diesem Modell liegt in der Preistabelle keine passende gültige Zeile vor, deshalb nenne ich keinen Preis."
    )
    certs = slots.get("certs") or []
    cert_line = (
        "Es liegen folgende noch gültige Zertifikate vor: " + ", ".join(f"{item['name']} {item['no']}" for item in certs) + "."
        if certs
        else "Zu den angefragten Zertifikaten liegt kein gültiger Datensatz vor."
    )
    spec_line = "Die technischen Angaben aus dem Datensatz lauten: " + ", ".join(
        f"{key} {value}" for key, value in slots.get("specs", {}).items()
    ) + "."
    return "\n".join(
        [
            f"Sehr geehrte Damen und Herren, Sie haben das Modell {slots['sku']} mit einer konkreten Menge angefragt, und genau diese Anfrage beantworte ich hier.",
            price_line,
            f"Die Mindestbestellmenge beträgt {slots['moq']} Stück.",
            f"Die im Produktdatensatz hinterlegte Richtzeit beträgt {slots['lead_time_days']} Tage und bleibt an diese Quelle gebunden.",
            f"Die Verpackung im Datensatz ist {slots['packaging']}.",
            f"Die HS-Kodierung im Datensatz lautet {slots['hs_code']}.",
            cert_line,
            spec_line,
            "Für den deutschen Markt ist das Datenblatt die richtige Anlage, nicht eine allgemeine Broschüre.",
            "Bitte bestätigen Sie als einzigen nächsten Schritt den Bestimmungshafen.",
            "Mit freundlichen Grüßen, SYN-SALES, Eva Synthetic, desk@example.com. Die Gültigkeit folgt ausschließlich der zitierten Preiszeile.",
        ]
    )


def _english(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = (
        f"The unit price on the cited quote row is {price}."
        if price
        else "There is no matching valid quote row for this model, so I will not state a price."
    )
    certs = slots.get("certs") or []
    cert_line = (
        "The valid certificates on file are " + ", ".join(f"{item['name']} {item['no']}" for item in certs) + "."
        if certs
        else "There is no valid certificate record for the certification you asked about."
    )
    specs = ", ".join(f"{key} {value}" for key, value in slots.get("specs", {}).items())
    return "\n".join(
        [
            f"Hello {slots.get('given_name') or 'there'}, you asked about model {slots['sku']} with a stated quantity, and this note answers that request.",
            price_line,
            f"The MOQ on the product record is {slots['moq']}.",
            f"The lead time stored on the product record is {slots['lead_time_days']} days.",
            f"Packaging on the product record is {slots['packaging']}.",
            f"The HS code on the product record is {slots['hs_code']}.",
            cert_line,
            f"The stored specifications are {specs}.",
            "The useful next document is the datasheet for this model.",
            "Please confirm the destination port. That is the only next step I am asking for.",
            "SYN-SALES, Eva Synthetic, desk@example.com. This note is valid only for the cited quote row.",
        ]
    )


def _portuguese(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = (
        f"O preço na linha citada é {price}."
        if price
        else "Não há linha de preço válida para este modelo, então não informo valor."
    )
    return "\n".join(
        [
            f"Prezado(a), obrigado pela mensagem sobre o modelo {slots['sku']}.",
            price_line,
            f"O MOQ no cadastro é {slots['moq']}.",
            f"O prazo no cadastro é {slots['lead_time_days']} dias.",
            "Confirma o porto de destino? Este é o único próximo passo.",
            "SYN-SALES, Eva Synthetic, desk@example.com.",
        ]
    )


def _spanish(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = (
        f"El precio de la fila citada es {price}."
        if price
        else "No hay una fila de precio válida, así que no indico un importe."
    )
    return "\n".join(
        [
            f"Estimado, usted consultó el modelo {slots['sku']} y respondo solo ese punto.",
            price_line,
            f"El MOQ del registro es {slots['moq']}.",
            f"El plazo guardado en el registro es {slots['lead_time_days']} días.",
            "Por favor confirme el puerto de destino. Es el único siguiente paso.",
            "SYN-SALES, Eva Synthetic, desk@example.com.",
        ]
    )


def _french(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = f"Le prix de la ligne citée est {price}." if price else "Aucune ligne de prix valide, donc pas de montant."
    return "\n".join(
        [
            f"Bonjour, vous avez demandé le modèle {slots['sku']}.",
            price_line,
            f"Le MOQ enregistré est {slots['moq']}.",
            "Merci de confirmer le port de destination.",
            "SYN-SALES, Eva Synthetic, desk@example.com.",
        ]
    )


def _japanese(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = f"引用した価格行の単価は {price} でございます。" if price else "有効な価格行がないため、金額は記載いたしません。"
    return "\n".join(
        [
            f"{slots['sku']} のお問い合わせを確認いたしました。",
            price_line,
            f"MOQ は {slots['moq']} でございます。",
            f"記録上の納期は {slots['lead_time_days']} 日でございます。製造側との確認をお願いいたします。",
            "次の一步として、仕向港のみご確認いただけますでしょうか。",
            "SYN-SALES Eva Synthetic desk@example.com",
        ]
    )


def _korean(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = f"인용한 가격행의 단가는 {price} 입니다." if price else "유효한 가격행이 없어 금액을 적지 않습니다."
    return "\n".join(
        [
            f"{slots['sku']} 문의 잘 받았습니다.",
            price_line,
            f"MOQ 는 {slots['moq']} 입니다.",
            "다음 단계로 도착항만 확인해 주십시오.",
            "SYN-SALES Eva Synthetic desk@example.com",
        ]
    )


def _arabic(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = f"سعر السطر المذكور هو {price}." if price else "لا يوجد سعر صالح، لذلك لا أذكر مبلغا."
    return "\n".join(
        [
            f"السيد الكريم، استلمنا استفساركم عن الطراز {slots['sku']}.",
            price_line,
            f"الحد الأدنى للطلب في السجل هو {slots['moq']}.",
            "الخطوة التالية الوحيدة هي تأكيد ميناء الوصول.",
            "SYN-SALES Eva Synthetic desk@example.com",
        ]
    )


def _russian(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = f"Цена по указанной строке составляет {price}." if price else "Подходящей действующей цены нет, поэтому сумму не указываю."
    return "\n".join(
        [
            f"Здравствуйте. Вы запросили модель {slots['sku']}.",
            price_line,
            f"Минимальная партия в карточке составляет {slots['moq']}.",
            "Подтвердите, пожалуйста, порт назначения. Это единственный следующий шаг.",
            "SYN-SALES Eva Synthetic desk@example.com",
        ]
    )


def _turkish(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = f"Kayıtlı satırdaki fiyat {price}." if price else "Geçerli fiyat satırı yok, bu yüzden tutar yazmıyorum."
    return "\n".join(
        [
            f"Sayın yetkili, {slots['sku']} modeli için talebinizi okudum.",
            price_line,
            "İstanbul yazımını İngilizce I ile değiştirmeyiz.",
            "Lütfen sadece varış limanını teyit edin.",
            "SYN-SALES Eva Synthetic desk@example.com",
        ]
    )


def _vietnamese(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = f"Giá trên dòng đã trích là {price}." if price else "Không có dòng giá hợp lệ nên tôi không nêu số tiền."
    return "\n".join(
        [
            f"Chào anh chị, chúng tôi đã đọc yêu cầu về mã {slots['sku']}.",
            price_line,
            "Vui lòng xác nhận cảng đến. Đây là bước tiếp theo duy nhất.",
            "SYN-SALES Eva Synthetic desk@example.com",
        ]
    )


def _thai(slots: dict[str, Any]) -> str:
    price = _facts(slots)
    price_line = f"ราคาตามแถวที่อ้างอิงคือ {price}" if price else "ไม่มีแถวราคาที่ใช้ได้ จึงไม่ระบุจำนวนเงิน"
    return "\n".join(
        [
            f"ได้รับคำถามเรื่องรุ่น {slots['sku']} แล้ว",
            price_line,
            "กรุณายืนยันท่าเรือปลายทางเพียงอย่างเดียว",
            "SYN-SALES Eva Synthetic desk@example.com",
        ]
    )


def _whatsapp(language: str, slots: dict[str, Any]) -> str:
    if language.startswith("pt"):
        price = _facts(slots)
        price_line = f"O preço é {price}." if price else "Não há preço válido nesta faixa."
        return "\n".join(
            [
                f"Olá, obrigado pela mensagem sobre {slots['sku']}.",
                price_line,
                f"O prazo no cadastro é {slots['lead_time_days']} dias e o MOQ é {slots['moq']}.",
                "Você confirma o porto de destino?",
                "SYN-SALES, Eva Synthetic.",
            ]
        )
    return build_draft(language, "email", slots)


def expansion_lines(language: str, slots: dict[str, Any]) -> list[str]:
    pairs = [(str(key), str(value)) for key, value in slots.get("specs", {}).items()]
    pairs.append(("MOQ", str(slots.get("moq"))))
    pairs.append(("HS", str(slots.get("hs_code"))))
    pairs.append(("packaging", str(slots.get("packaging"))))
    templates = {
        "de": [
            "Im zitierten Datensatz steht {key} auf {value} für das Modell {sku}, ohne Ableitung aus einem anderen Modell.",
            "Für die technische Prüfung bleibt {key} bei {value}, und diese Zeile stammt nur aus dem Produktdatensatz {sku}.",
            "Die Unterlage führt {key} weiterhin als {value} beim Modell {sku} und ersetzt damit keine fehlende Angabe.",
        ],
        "en": [
            "The cited product record lists {key} as {value} for model {sku}, and this value is not taken from another model.",
            "For technical review, {key} stays {value} on model {sku} because that pair is stored on the product row.",
        ],
        "es": [
            "El registro citado indica {key} con el valor {value} para el modelo {sku}, sin usar otro modelo.",
            "Para la revisión técnica, {key} permanece en {value} según la ficha del modelo {sku}.",
        ],
        "ja": [
            "引用したデータ表では {sku} の {key} は {value} でございます。ほかの型番からは取りません。",
            "技術確認のため、{sku} の {key} は {value} のままお願いいたします。",
        ],
    }
    chosen = templates.get(language, templates.get(language.split("-")[0], []))
    lines: list[str] = []
    for template in chosen:
        for key, value in pairs:
            lines.append(template.format(key=key, value=value, sku=slots.get("sku")))
    return lines
