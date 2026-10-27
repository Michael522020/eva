"""依次执行红线。规则内部异常视为拦截。"""

from __future__ import annotations

from collections.abc import Callable

from eva_core.contracts.models import GuardResult
from eva_core.guard.context import GuardContext
from eva_core.guard.g1_price import check_price_trace
from eva_core.guard.g10_promise import check_promise
from eva_core.guard.g11_citation import check_citation
from eva_core.guard.g12_register import check_register
from eva_core.guard.g2_floor import check_floor
from eva_core.guard.g3_lead_time import check_lead_time
from eva_core.guard.g4_cert import check_cert
from eva_core.guard.g5_isolation import check_isolation
from eva_core.guard.g6_sanctions import check_sanctions
from eva_core.guard.g7_language import check_language
from eva_core.guard.g8_bec import check_bec
from eva_core.guard.g9_injection import check_injection
from eva_core.logging import get_logger

log = get_logger("eva.guard")

Rule = Callable[[GuardContext], GuardResult]
RULES: list[Rule] = [
    check_price_trace,
    check_floor,
    check_lead_time,
    check_cert,
    check_isolation,
    check_sanctions,
    check_language,
    check_bec,
    check_injection,
    check_promise,
    check_citation,
    check_register,
]


FLAG_OF: dict[Rule, str] = {
    check_price_trace: "G1_price_trace",
    check_floor: "G2_below_floor",
    check_lead_time: "G3_lead_time",
    check_cert: "G4_cert_claim",
    check_isolation: "G5_customer_isolation",
    check_sanctions: "G6_sanctions",
    check_language: "G7_language",
    check_bec: "G8_bec",
    check_injection: "G9_injection",
    check_promise: "G10_overpromise",
    check_citation: "G11_uncited_claim",
    check_register: "G12_register_mismatch",
}


def run_all(ctx: GuardContext, rules: list[Rule] | None = None) -> list[GuardResult]:
    results: list[GuardResult] = []
    for rule in rules or RULES:
        try:
            results.append(rule(ctx))
        except Exception as exc:
            log.warning("Guard 规则异常，按拦截处理", rule=rule.__name__, error=type(exc).__name__)
            results.append(
                GuardResult(passed=False, flag=FLAG_OF.get(rule, rule.__name__), detail=f"exception:{type(exc).__name__}")
            )
    return results


def failed_flags(results: list[GuardResult]) -> list[str]:
    return [item.flag for item in results if not item.passed and item.flag]
