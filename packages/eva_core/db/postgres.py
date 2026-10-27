"""把种子写入 PostgreSQL。连接失败时把异常抛给调用方，不静默放过。"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from eva_core.logging import get_logger
from eva_core.seeds.load import SeedBundle

log = get_logger("eva.postgres")


class Cursor(Protocol):
    def execute(self, query: str, params: tuple[Any, ...] | None = None) -> object: ...

    def close(self) -> None: ...


class Connection(Protocol):
    def cursor(self) -> Cursor: ...

    def commit(self) -> None: ...

    def close(self) -> None: ...


def schema_sql() -> str:
    path = Path(__file__).with_name("schema.sql")
    return path.read_text(encoding="utf-8")


def apply_schema(conn: Connection) -> None:
    cursor = conn.cursor()
    try:
        cursor.execute(schema_sql())
    finally:
        cursor.close()
    conn.commit()


def import_bundle(conn: Connection, bundle: SeedBundle) -> None:
    if bundle.synthetic:
        log.warning("[SYNTHETIC DATA] 占位种子写入数据库，只可用于联调")
    apply_schema(conn)
    cursor = conn.cursor()
    try:
        for product in bundle.products.values():
            cursor.execute(
                "INSERT INTO products (sku, payload) VALUES (%s, %s) ON CONFLICT (sku) DO UPDATE SET payload = EXCLUDED.payload",
                (product.sku, product.model_dump_json()),
            )
        for rule in bundle.quotes:
            cursor.execute(
                """
                INSERT INTO quote_rules
                  (id, sku, customer_tier, qty_min, qty_max, incoterm, currency, unit_price, floor_price, valid_until, is_expired)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET unit_price = EXCLUDED.unit_price, is_expired = EXCLUDED.is_expired
                """,
                (
                    rule.id,
                    rule.sku,
                    rule.customer_tier,
                    rule.qty_min,
                    rule.qty_max,
                    rule.incoterm,
                    rule.currency,
                    rule.unit_price,
                    rule.floor_price,
                    rule.valid_until,
                    rule.is_expired,
                ),
            )
        for cert in bundle.certifications:
            cursor.execute(
                """
                INSERT INTO certifications (sku, cert_name, cert_no, valid_until, is_expired)
                VALUES (%s, %s, %s, %s, %s)
                ON CONFLICT (sku, cert_name) DO UPDATE SET cert_no = EXCLUDED.cert_no, is_expired = EXCLUDED.is_expired
                """,
                (cert.sku, cert.cert_name, cert.cert_no, cert.valid_until, cert.is_expired),
            )
    finally:
        cursor.close()
    conn.commit()


def connect(database_url: str) -> Connection:
    import psycopg

    return psycopg.connect(database_url, connect_timeout=3)
