"""LangGraph 状态机。"""

from __future__ import annotations

from typing import Annotated, Any, TypedDict
from operator import add

from langgraph.graph import END, StateGraph

from eva_core.agent.nodes.flow import (
    classify_intent,
    draft,
    guard_node,
    localize_node,
    match_customer,
    normalize,
    persist,
    plan,
    retrieve_node,
    route,
    score_lead,
)

NODE_ORDER = [
    "normalize",
    "classify_intent",
    "score_lead",
    "match_customer",
    "retrieve",
    "plan",
    "draft",
    "localize",
    "guard",
    "route",
    "persist",
]


class AgentState(TypedDict, total=False):
    """节点只返回自己写出的字段，其余字段保留。"""

    message: Any
    intent: Any
    tier: Any
    score_reasons: list[str]
    spam_d: bool
    bec_risk: bool
    blacklist_hit: bool
    customer: Any
    language: str
    retrieval: Any
    answer_points: list[str]
    questions: list[str]
    draft_text: str
    draft_note: str
    slots: dict[str, Any]
    prompt_rendered: bool
    draft_html: str | None
    localize_trace: list[dict[str, str]]
    extra_missing: list[str]
    risk_flags: list[str]
    # 降级标记：多个节点都可能降级，用加法归并而不是互相覆盖
    degraded: Annotated[list[str], add]
    action: Any
    confidence: float
    decision: Any


def _node_functions() -> dict[str, Any]:
    """节点名 → 节点函数。

    图构建与缓存指纹共用这一份映射，避免两处各写一遍、改了一处忘了另一处。
    """
    return {
        "normalize": normalize,
        "classify_intent": classify_intent,
        "score_lead": score_lead,
        "match_customer": match_customer,
        "retrieve": retrieve_node,
        "plan": plan,
        "draft": draft,
        "localize": localize_node,
        "guard": guard_node,
        "route": route,
        "persist": persist,
    }


def build_graph():
    graph = StateGraph(AgentState)
    nodes = _node_functions()
    for name in NODE_ORDER:
        graph.add_node(name, nodes[name])
    graph.set_entry_point("normalize")
    for current, nxt in zip(NODE_ORDER, NODE_ORDER[1:]):
        graph.add_edge(current, nxt)
    graph.add_edge("persist", END)
    return graph.compile()
