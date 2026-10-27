"""国家到默认时区与默认语言。多时区国家取商业枢纽，并在注释标明。"""

from __future__ import annotations

# 多时区国家只取一个默认值。TODO_VERIFY 客户所在地区。
COUNTRY_TIMEZONE: dict[str, str] = {
    "DE": "Europe/Berlin",
    "US": "America/New_York",
    "GB": "Europe/London",
    "FR": "Europe/Paris",
    "IT": "Europe/Rome",
    "ES": "Europe/Madrid",
    "BR": "America/Sao_Paulo",
    "MX": "America/Mexico_City",
    "RU": "Europe/Moscow",
    "AE": "Asia/Dubai",
    "SA": "Asia/Riyadh",
    "IN": "Asia/Kolkata",
    "JP": "Asia/Tokyo",
    "KR": "Asia/Seoul",
    "TR": "Europe/Istanbul",
    "VN": "Asia/Ho_Chi_Minh",
    "TH": "Asia/Bangkok",
    "ID": "Asia/Jakarta",
    "NG": "Africa/Lagos",
    "ZA": "Africa/Johannesburg",
    "PL": "Europe/Warsaw",
    "NL": "Europe/Amsterdam",
    "AU": "Australia/Sydney",
    "CA": "America/Toronto",
    "CN": "Asia/Shanghai",
    "HK": "Asia/Hong_Kong",
    "TW": "Asia/Taipei",
    "SG": "Asia/Singapore",
    "UA": "Europe/Kyiv",
}

COUNTRY_LANGUAGE: dict[str, str] = {
    "DE": "de",
    "US": "en",
    "GB": "en",
    "FR": "fr",
    "IT": "it",
    "ES": "es",
    "BR": "pt-BR",
    "MX": "es",
    "RU": "ru",
    "AE": "ar",
    "SA": "ar",
    "IN": "en",
    "JP": "ja",
    "KR": "ko",
    "TR": "tr",
    "VN": "vi",
    "TH": "th",
    "ID": "id",
    "NG": "en",
    "ZA": "en",
    "PL": "pl",
    "NL": "nl",
    "AU": "en",
    "CA": "en",
    "HK": "zh-Hant",
    "TW": "zh-Hant",
    "MO": "zh-Hant",
    "SG": "en",
    "CN": "zh-Hans",
    "UA": "uk",
}


def timezone_for(country_code: str | None) -> str:
    if not country_code:
        return "UTC"
    return COUNTRY_TIMEZONE.get(country_code.upper(), "UTC")


def language_for_country(country_code: str | None) -> str | None:
    if not country_code:
        return None
    return COUNTRY_LANGUAGE.get(country_code.upper())
