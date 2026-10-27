"""语言识别与回复语言决策。巴西样本不得判成西班牙语。"""

from __future__ import annotations

import re
from functools import lru_cache

from eva_core.identity.timezones import language_for_country
from eva_core.logging import get_logger

log = get_logger("eva.lang")

FEATURE_WORDS: dict[str, tuple[str, ...]] = {
    "de": ("und", "für", "sie", "anfrage", "stück", "lieferung", "nicht"),
    "pt": ("você", "preço", "prazo", "obrigado", "não", "peças", "pagamento"),
    "es": ("usted", "precio", "plazo", "gracias", "entrega", "necesito"),
    "en": ("the", "and", "please", "quote", "delivery", "thank"),
    "fr": ("vous", "bonjour", "livraison", "prix", "merci"),
    "ja": ("です", "ます", "お願い", "御社"),
    "ko": ("습니다", "니다", "안녕하세요"),
    "ru": ("добрый", "цена", "поставка", "пожалуйста"),
    "uk": ("дякую", "будь ласка", "ціна"),
    "tr": ("merhaba", "fiyat", "teslim", "lütfen"),
    "ar": ("السلام", "السعر", "التسليم"),
    "vi": ("giá", "giao", "vui lòng"),
    "th": ("ราคา", "จัดส่ง", "ขอบคุณ"),
    "hi": ("कीमत", "नमस्ते"),
}

WORD_RE = re.compile(r"\w+", re.UNICODE)
ARABIC_RE = re.compile(r"[\u0600-\u06FF]")
HANGUL_RE = re.compile(r"[\uac00-\ud7af]")
KANA_RE = re.compile(r"[\u3040-\u30ff]")
CYRILLIC_RE = re.compile(r"[\u0400-\u04FF]")
THAI_RE = re.compile(r"[\u0e00-\u0e7f]")
DEVANAGARI_RE = re.compile(r"[\u0900-\u097f]")
HAN_RE = re.compile(r"[\u4e00-\u9fff]")
UK_ONLY = re.compile(r"[їєґІі]")
TRADITIONAL_HINT = re.compile(r"[國門電價體臺萬東車]")


@lru_cache(maxsize=1)
def _detector() -> object:
    from lingua import Language, LanguageDetectorBuilder

    languages = [
        Language.ENGLISH,
        Language.GERMAN,
        Language.PORTUGUESE,
        Language.SPANISH,
        Language.FRENCH,
        Language.ITALIAN,
        Language.DUTCH,
        Language.POLISH,
        Language.ARABIC,
        Language.JAPANESE,
        Language.KOREAN,
        Language.RUSSIAN,
        Language.UKRAINIAN,
        Language.TURKISH,
        Language.VIETNAMESE,
        Language.THAI,
        Language.CHINESE,
        Language.HINDI,
        Language.INDONESIAN,
    ]
    return LanguageDetectorBuilder.from_languages(*languages).build()


def count_words(text: str) -> int:
    return len(WORD_RE.findall(text))


def _feature_language(text: str) -> tuple[str | None, dict[str, int]]:
    lowered = text.lower()
    scores: dict[str, int] = {}
    for lang, words in FEATURE_WORDS.items():
        total = 0
        for word in words:
            if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", lowered):
                total += 1
        scores[lang] = total
    best = max(scores, key=scores.get)
    if scores[best] == 0:
        return None, scores
    return best, scores


def _script_language(text: str) -> str | None:
    if UK_ONLY.search(text):
        return "uk"
    if HANGUL_RE.search(text):
        return "ko"
    if KANA_RE.search(text) or (HAN_RE.search(text) and re.search(r"[\u3040-\u30ff]", text)):
        return "ja"
    if THAI_RE.search(text):
        return "th"
    if DEVANAGARI_RE.search(text):
        return "hi"
    if ARABIC_RE.search(text):
        return "ar"
    if CYRILLIC_RE.search(text):
        return "ru"
    if HAN_RE.search(text):
        return "zh-Hant" if TRADITIONAL_HINT.search(text) else "zh-Hans"
    return None


def _lingua(text: str) -> tuple[str | None, float]:
    try:
        detector = _detector()
        values = detector.compute_language_confidence_values(text)
    except Exception as exc:
        log.warning("lingua 识别失败，改用特征词", error=type(exc).__name__)
        return None, 0.0
    if not values:
        return None, 0.0
    top = values[0]
    code = top.language.iso_code_639_1.name.lower()
    return code, float(top.value)


def secondary_languages(text: str, primary: str | None) -> list[str]:
    found: list[str] = []
    if ARABIC_RE.search(text) and re.search(r"[A-Za-z]", text):
        found.extend(["ar", "en"])
    if DEVANAGARI_RE.search(text) and re.search(r"[A-Za-z]", text):
        found.extend(["hi", "en"])
    result = [item for item in found if item != (primary or "").split("-")[0]]
    return list(dict.fromkeys(result))


def detect_language(text: str, country_code: str | None = None) -> tuple[str | None, float]:
    """返回 (语言码, 置信度)。短于 5 个词时不判断。"""
    words = count_words(text)
    if words < 5:
        return None, 0.0
    script = _script_language(text)
    feature, scores = _feature_language(text)
    lingua_code, confidence = (None, 0.0)
    if words > 20:
        lingua_code, confidence = _lingua(text)
        if confidence < 0.7:
            lingua_code = feature or script or lingua_code
            confidence = 0.65 if lingua_code else confidence
    else:
        lingua_code = feature or script
        confidence = 0.8 if lingua_code else 0.0
    language = _disambiguate(lingua_code or feature or script, scores, country_code, text)
    return language, confidence if language else 0.0


def _disambiguate(
    language: str | None,
    scores: dict[str, int],
    country_code: str | None,
    text: str,
) -> str | None:
    country = (country_code or "").upper()
    pt_score = scores.get("pt", 0)
    es_score = scores.get("es", 0)
    if language in {"zh", "zh-Hans", "zh-Hant"}:
        if country in {"HK", "TW", "MO"}:
            return "zh-Hant"
        return "zh-Hant" if language == "zh-Hant" else "zh-Hans"
    if language == "uk" or UK_ONLY.search(text):
        return "uk"
    if country == "BR" and language == "es":
        return "pt-BR"
    if language == "pt" or (language in {"es", "pt", None} and pt_score > es_score):
        return "pt-BR" if country == "BR" else "pt"
    return language


def resolve_reply_language(
    *,
    language_pref: str | None,
    detected_language: str | None,
    detected_confidence: float,
    word_count: int,
    country_code: str | None,
) -> tuple[str, bool]:
    """按固定优先级决定回复语言。第二个返回值表示是否要更新客户语言偏好。"""
    del detected_confidence
    if word_count < 5:
        if language_pref:
            return language_pref, False
        return language_for_country(country_code) or "en", False
    if language_pref:
        if detected_language and detected_language != language_pref and word_count > 30:
            return detected_language, True
        return language_pref, False
    if detected_language:
        return detected_language, False
    return language_for_country(country_code) or "en", False
