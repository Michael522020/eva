from eva_core.db.postgres import apply_schema, import_bundle, schema_sql
from eva_core.seeds.load import load_seeds
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo


class FakeCursor:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, query: str, params: tuple[object, ...] | None = None) -> None:
        self.statements.append(query)
        self.params = params

    def close(self) -> None:
        return None


class FakeConnection:
    def __init__(self) -> None:
        self.cursor_obj = FakeCursor()
        self.committed = False

    def cursor(self) -> FakeCursor:
        return self.cursor_obj

    def commit(self) -> None:
        self.committed = True

    def close(self) -> None:
        return None


def test_schema_contains_required_tables() -> None:
    sql = schema_sql()
    for name in ("quote_rules", "certifications", "guard_events", "review_feedback", "few_shot_pool", "kb_replies"):
        assert name in sql


def test_import_bundle_writes_rows() -> None:
    root = Path(__file__).resolve().parents[1]
    bundle = load_seeds(root, today=datetime(2026, 10, 27, tzinfo=ZoneInfo("UTC")))
    conn = FakeConnection()
    import_bundle(conn, bundle)
    apply_schema(conn)
    joined = "\n".join(conn.cursor_obj.statements)
    assert "INSERT INTO quote_rules" in joined
    assert "INSERT INTO products" in joined
    assert conn.committed is True
