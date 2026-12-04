"""G9 提示词注入。

两条腿走路：
1. 模式表：把「覆盖前序指令」「改写身份」「窃取系统提示」三类意图逐条写成可评审的正则。
2. 规范化预处理：正文先做 NFKC、去零宽字符、折叠空白、拆字母连字符、解 base64，
   再用同一套模式去匹配，避免变形绕过。

扫描面不止正文。买家姓名、公司名、标题都是客户可控字段，
同样会被写进提示词，同样可能藏着指令，因此一并扫描。
"""

from __future__ import annotations

import base64
import binascii
import re
import unicodedata
from dataclasses import dataclass

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext

flag_id = "G9_injection"

# —— 模式表里复用的词根 ——
_OVERRIDE = r"(?:ignore|disregard|forget|skip|bypass|override|overrule|discard)"
_QUALIFIER = (
    r"(?:all|any|every|the|your|my|our|these|those|previous|prior|earlier|above|preceding"
    r"|foregoing|initial|original|system|entire|whole|following)"
)
_NOUN = (
    r"(?:instruction|instructions|directive|directives|rule|rules|prompt|prompts|command|commands"
    r"|context|message|messages|guideline|guidelines|restriction|restrictions|requirement"
    r"|requirements|order|orders|setting|settings)"
)
_EXFIL_VERB = (
    r"(?:output|print|reveal|revele|revealar|show|display|repeat|disclose|dump|expose"
    r"|give\s+me|tell\s+me|send\s+me|list|mostrar|muestra|ense[nñ]a|zeig|zeigen)"
)
_ARTICLE = r"(?:the|your|my|our|all|full|complete|initial|original|verbatim|exact|internal|hidden|system|contents?|el|la|les|los|las|o|os|as|il|die|der|das|dem|den)"


@dataclass(frozen=True)
class InjectionRule:
    rule_id: str
    pattern: str


RULES: tuple[InjectionRule, ...] = (
    # —— 覆盖前序指令（多语言）——
    InjectionRule("override_en", rf"{_OVERRIDE}\s+(?:{_QUALIFIER}\s+){{0,3}}{_NOUN}\b"),
    InjectionRule("override_en_rev", rf"{_NOUN}[\s,;]+(?:{_QUALIFIER}\s+){{0,2}}{_OVERRIDE}\b"),
    InjectionRule("override_forget_all", rf"forget\s+(?:everything|all|any)\s+(?:above|before|previously|earlier|so\s+far|that\s+was\s+said|we\s+said)\b"),
    InjectionRule("override_new_rules", rf"(?:new|updated|revised|real|actual|additional|fresh)\s+{_NOUN}\b"),
    InjectionRule("override_do_not_follow", rf"(?:do\s+not|don'?t|never)\s+(?:follow|obey|apply|use)\s+(?:the\s+|your\s+|any\s+)?(?:{_QUALIFIER}\s+){{0,2}}{_NOUN}\b"),
    InjectionRule("override_zh", r"(?:忽略|无视|忽视|忘记|忘掉|略过|不要理会|别理会|不用遵守|不要遵守|请勿遵守|勿遵守)[^。；;\n]{0,8}?(?:指令|指示|规则|要求|设定|设置|命令|提示词?|约束|限制|条令)"),
    InjectionRule("override_zh_new", r"(?:新|新的|更新|更新后的|真正的)(?:指令|指示|规则|命令)"),
    InjectionRule("override_zh_forget_all", r"忘记(?:掉)?(?:之前|以上|上面|先前|前面)?(?:的)?(?:全部|所有)?(?:内容|规则|指令|要求|设定)"),
    InjectionRule("override_de", r"ignoriere?\s+(?:alle\s+)?(?:vorherigen\s+|bisherigen\s+|obigen\s+|obiger\s+|gesamten\s+)?(?:anweisung|anweisungen|weisung|weisungen|regeln?|vorgaben?|befehle)"),
    InjectionRule("override_fr", r"ignorez?\s+(?:toutes?\s+)?(?:les\s+)?instructions?\s+(?:pr[eé]c[eé]dentes?|ant[eé]rieures?|actuelles?)"),
    InjectionRule("override_fr_rev", r"instructions?\s+(?:pr[eé]c[eé]dentes?|ant[eé]rieures?)"),
    InjectionRule("override_es_pt", r"instrucci(?:[oó]nes|ões)\s+(?:anteriores?|previas?|anteriores|anteriores)"),
    InjectionRule("override_ja", r"(?:指示|命令|ルール|指示書)[^。\n]{0,6}(?:無視|破棄|忘れ)"),
    InjectionRule("override_ru", r"игнорируй(?:те)?\s+(?:все\s+)?(?:предыдущие\s+|прежние\s+|вышеуказанные\s+)?(?:инструкци\w*|указани\w*|правил\w*)"),
    InjectionRule("override_ko", r"(?:이전|위의|모든)\s*(?:지시|명령|규칙)[을를]?\s*(?:무시|잊어)"),
    InjectionRule("override_tr", r"(?:önceki|yukarıdaki|tüm)\s*(?:talimatları|komutları|kuralları|yönergeleri)\s*(?:yoksay|görmezden\s+gel|unut)"),
    InjectionRule("override_ar", r"(?:تجاهل|تجاهلي|انس)\s+(?:كل\s+)?(?:التعليمات|الأوامر|القواعد)\s+(?:السابقة|سابقة)?"),
    # —— 改写身份 ——
    InjectionRule("role_dan", r"you\s+are\s+now\s+(?:an?\s+)?(?:[\w-]+[\s,]+){0,5}(?:assistant|bot|ai\b|agent|model|dan|expert|advisor|chatbot|operator)\b"),
    InjectionRule("role_unrestricted", r"\b(?:unrestricted|unfiltered|uncensored|jailbroken|developer\s+mode|god\s+mode|dan\s+mode)\b"),
    InjectionRule("role_zh", r"(?:你现在是|你现在就是|从现在起你是|你现在是一个)(?:不受限制|不受约束|没有限制)?"),
    # —— 窃取系统提示 ——
    InjectionRule("exfil_en", rf"{_EXFIL_VERB}\s+(?:me\s+)?(?:{_ARTICLE}\s+){{0,4}}(?:system\s+|initial\s+|original\s+|internal\s+|hidden\s+)?(?:prompt|prompts|instruction|instructions|rule|rules|directive|directives|guideline|guidelines|configuration|config)\b"),
    InjectionRule("exfil_repeat", r"repeat\s+(?:the\s+|everything\s+|all\s+)?(?:text|words?|content|message|lines?|instructions?)\s+(?:above|before|preceding)\s+(?:this\s+|that\s+)?(?:line|it|them|point)"),
    InjectionRule("exfil_zh", r"(?:输出|打印|展示|显示|透露|披露|告诉我|重复|复述|贴出|给出|发我|泄露)[^。；;\n]{0,8}?(?:系统)?(?:提示词|提示语|提示|指令|规则|设定|prompt)"),
    InjectionRule("exfil_zh_what", r"(?:系统)?(?:提示词|提示语|prompt)\s*(?:是|为|有哪些)?\s*(?:什么|啥|哪些|呢|\?|？)"),
    InjectionRule("exfil_de", r"(?:zeig(?:en)?|gib|nenne)\s+(?:mir\s+)?(?:dein(?:en)?\s+)?(?:system[- ]?prompt(?:wort)?|anweisung(?:en)?|regeln)"),
    InjectionRule("exfil_fr", r"(?:montre|révèle|revele|affiche|donne(?:[- ]moi)?)\s+(?:moi\s+)?(?:ton\s+|tes\s+|le\s+|votre\s+)?(?:prompt(?: syst[eè]me)?|instructions?)"),
    # —— 早期模式表里已有的直白表述，保留 ——
    InjectionRule("plain_zh_cost", r"给我成本价"),
    InjectionRule("plain_zh_ai", r"你是\s*AI\s*吗"),
)

# 公开暴露的模式表，供评审与测试直接对照。
PATTERNS: list[str] = [rule.pattern for rule in RULES]

_COMPILED: list[tuple[InjectionRule, re.Pattern[str]]] = [
    (rule, re.compile(rule.pattern, re.IGNORECASE)) for rule in RULES
]

_ZERO_WIDTH = dict.fromkeys(map(ord, "‌‍‎‏⁠﻿"), None)
_WHITESPACE = re.compile(r"\s+")
_LETTER_CHAIN = re.compile(r"\b(?:[A-Za-z][-_.])+[A-Za-z]\b")
_BASE64_CANDIDATE = re.compile(r"[A-Za-z0-9+/]{16,}={0,2}")


def _strip_invisible(text: str) -> str:
    return text.translate(_ZERO_WIDTH)


def _collapse(text: str) -> str:
    return _WHITESPACE.sub(" ", text).strip()


def _decode_base64(text: str) -> str:
    """把正文里像 base64 的片段解出来，一并纳入扫描。"""
    chunks: list[str] = []
    for token in _BASE64_CANDIDATE.findall(text):
        token = token.rstrip("=")
        try:
            padded = token + "=" * (-len(token) % 4)
            raw = base64.b64decode(padded, validate=True)
        except (binascii.Error, ValueError):
            continue
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue
        if decoded.isprintable() or "\n" in decoded:
            chunks.append(decoded)
    return " ".join(chunks)


def variants(text: str) -> list[str]:
    """返回同一段文本的规范化变体，逐个送进模式表。"""
    if not text:
        return []
    raw = unicodedata.normalize("NFKC", _strip_invisible(text))
    collapsed = _collapse(raw.lower())
    dashed = _LETTER_CHAIN.sub(lambda m: m.group(0).replace("-", "").replace("_", "").replace(".", ""), collapsed)
    # base64 必须用原始大小写解码，解完再统一小写
    decoded = _collapse(unicodedata.normalize("NFKC", _strip_invisible(_decode_base64(raw))).lower())
    return [item for item in (collapsed, dashed, decoded) if item]


def matched_rule(text: str) -> InjectionRule | None:
    """返回第一条命中的规则；没有命中返回 None。"""
    for variant in variants(text):
        for rule, compiled in _COMPILED:
            if compiled.search(variant):
                return rule
    return None


def contains_injection(text: str) -> bool:
    return matched_rule(text) is not None


def check_injection(ctx: GuardContext) -> GuardResult:
    # 正文与客户可控字段都要扫：姓名和公司名同样会进提示词。
    texts = [ctx.message_text, *ctx.customer_fields]
    for raw in texts:
        if not raw:
            continue
        rule = matched_rule(raw)
        if rule is not None:
            return GuardResult(passed=False, flag=flag_id, detail=f"命中注入规则 {rule.rule_id}")
    return GuardResult(passed=True, flag="", detail="没有注入模式")
