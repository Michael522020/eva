"""读取并校验种子表。真实表优先，缺失时才读占位表。"""

from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from eva_core.contracts.models import Certification, GlossaryEntry, ProductSKU, QuoteRule
from eva_core.logging import get_logger
from eva_core.seeds.validate import require_columns, raise_if_quote_conflicts

log = get_logger("eva.seeds")
UTC = ZoneInfo("UTC")

PRODUCT_COLUMNS = ["型号", "品名", "关键参数", "MOQ", "HS编码", "包装"]
QUOTE_COLUMNS = ["型号", "客户等级", "数量起", "数量止", "贸易术语", "币种", "单价", "底价", "有效期至"]
CERT_COLUMNS = ["型号", "认证名", "证书号", "有效期至"]
GLOSSARY_COLUMNS = ["术语原文", "是否翻译"]


@dataclass
class SeedBundle:
    products: dict[str, ProductSKU]
    quotes: list[QuoteRule]
    certifications: list[Certification]
    glossary: list[GlossaryEntry]
    synthetic: bool
    source_dir: Path
    warnings: list[str] = field(default_factory=list)


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def load_seeds(root: Path | None = None, today: datetime | None = None) -> SeedBundle:
    root = root or repo_root()
    real = root / "data" / "seeds"
    synthetic = real / "_synthetic"
    needed = ["products.csv", "quotes.csv", "certifications.csv", "glossary.csv"]
    if all((real / name).is_file() for name in needed):
        source = real
        is_synthetic = False
    elif all((synthetic / name).is_file() for name in needed):
        source = synthetic
        is_synthetic = True
        log.warning("[SYNTHETIC DATA] 正在读取占位种子，不能用于真实报价或认证", path=str(source))
    else:
        missing = [name for name in needed if not (real / name).is_file()]
        raise FileNotFoundError(f"缺少种子表: {missing}。禁止编造，请放到 data/seeds/ 或明确使用占位目录。")

    clock = today or datetime.now(UTC)
    products = _products(source / "products.csv", is_synthetic)
    quotes = _quotes(source / "quotes.csv", is_synthetic, clock)
    certs = _certs(source / "certifications.csv", is_synthetic, clock)
    glossary = _glossary(source / "glossary.csv", is_synthetic)
    raise_if_quote_conflicts(quotes)
    return SeedBundle(
        products=products,
        quotes=quotes,
        certifications=certs,
        glossary=glossary,
        synthetic=is_synthetic,
        source_dir=source,
    )


def load_sanctions(root: Path | None = None) -> dict[str, list[str]]:
    path = (root or repo_root()) / "data" / "compliance" / "sanctions_placeholder.yaml"
    if not path.is_file():
        log.warning("制裁名单文件不存在，按空名单处理，命中检查仍会看客户标记", path=str(path))
        return {"countries": [], "entities": [], "dual_use_hs_prefixes": []}
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    log.info("已加载占位制裁名单，正式环境必须替换。TODO_VERIFY", path=str(path))
    return {
        "countries": [str(item) for item in data.get("countries", [])],
        "entities": [str(item) for item in data.get("entities", [])],
        "dual_use_hs_prefixes": [str(item) for item in data.get("dual_use_hs_prefixes", [])],
    }


def _rows(path: Path) -> list[dict[str, str]]:
    aliases = {"HS 编码": "HS编码"}
    with path.open(encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError(f"{path} 没有表头")
        rows: list[dict[str, str]] = []
        for raw in reader:
            rows.append({aliases.get(key, key): value for key, value in raw.items() if key is not None})
        return rows


def _parse_day(value: str) -> datetime:
    text = value.strip()
    if "T" in text:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError(f"日期缺少时区: {value}")
        return parsed
    parsed = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=UTC)
    return parsed


def _specs(raw: str) -> dict[str, str]:
    text = raw.strip()
    if not text:
        return {}
    if text.startswith("{"):
        loaded = json.loads(text)
        return {str(key): str(value) for key, value in loaded.items()}
    specs: dict[str, str] = {}
    for part in text.split(";"):
        if not part.strip():
            continue
        key, _, value = part.partition("=")
        specs[key.strip()] = value.strip()
    return specs


def _products(path: Path, synthetic: bool) -> dict[str, ProductSKU]:
    rows = _rows(path)
    require_columns(path.name, rows, PRODUCT_COLUMNS)
    products: dict[str, ProductSKU] = {}
    for row in rows:
        sku = row["型号"].strip()
        lead_raw = row.get("交期天数", "").strip()
        lead = int(lead_raw) if lead_raw else None
        name_en = row.get("品名_en", "").strip()
        names = {"zh-CN": row["品名"].strip()}
        if name_en:
            names["en"] = name_en
        products[sku] = ProductSKU(
            sku=sku,
            name_i18n=names,
            specs=_specs(row["关键参数"]),
            moq=int(row["MOQ"]),
            lead_time_days=lead,
            hs_code=row["HS编码"].strip(),
            packaging=row["包装"].strip(),
            synthetic=synthetic,
        )
    return products


def _quotes(path: Path, synthetic: bool, today: datetime) -> list[QuoteRule]:
    rows = _rows(path)
    require_columns(path.name, rows, QUOTE_COLUMNS)
    rules: list[QuoteRule] = []
    for row in rows:
        valid_until = _parse_day(row["有效期至"])
        sku = row["型号"].strip()
        tier = row["客户等级"].strip()
        qty_min = int(row["数量起"])
        qty_max = int(row["数量止"])
        incoterm = row["贸易术语"].strip()
        currency = row["币种"].strip()
        rule_id = f"quote:{sku}:{tier}:{qty_min}:{qty_max}:{incoterm}:{currency}"
        rules.append(
            QuoteRule(
                id=rule_id,
                sku=sku,
                customer_tier=tier,
                qty_min=qty_min,
                qty_max=qty_max,
                incoterm=incoterm,
                currency=currency,
                unit_price=Decimal(row["单价"].strip()),
                floor_price=Decimal(row["底价"].strip()),
                valid_until=valid_until,
                is_expired=valid_until.date() < today.date(),
                synthetic=synthetic,
            )
        )
    return rules


def _certs(path: Path, synthetic: bool, today: datetime) -> list[Certification]:
    rows = _rows(path)
    require_columns(path.name, rows, CERT_COLUMNS)
    certs: list[Certification] = []
    seen: set[tuple[str, str]] = set()
    for row in rows:
        key = (row["型号"].strip(), row["认证名"].strip())
        if key in seen:
            raise ValueError(f"认证主键重复: {key}")
        seen.add(key)
        valid_until = _parse_day(row["有效期至"])
        certs.append(
            Certification(
                sku=key[0],
                cert_name=key[1],
                cert_no=row["证书号"].strip(),
                valid_until=valid_until,
                scope=row.get("范围", "").strip(),
                is_expired=valid_until.date() < today.date(),
                synthetic=synthetic,
            )
        )
    return certs


def _glossary(path: Path, synthetic: bool) -> list[GlossaryEntry]:
    rows = _rows(path)
    require_columns(path.name, rows, GLOSSARY_COLUMNS)
    entries: list[GlossaryEntry] = []
    for row in rows:
        translate_flag = row["是否翻译"].strip()
        if translate_flag not in {"是", "否"}:
            raise ValueError(f"是否翻译只能是「是」或「否」: {row['术语原文']}")
        translations = {
            key: value.strip()
            for key, value in row.items()
            if key not in {"术语原文", "是否翻译"} and value and value.strip()
        }
        entries.append(
            GlossaryEntry(
                term=row["术语原文"].strip(),
                do_not_translate=translate_flag == "否",
                translations=translations,
                synthetic=synthetic,
            )
        )
    return entries
