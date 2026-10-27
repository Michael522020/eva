"""Webhook、人审队列、看板和紧急停止。"""

from __future__ import annotations

import json
from datetime import datetime
from difflib import unified_diff
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from eva_core.agent.run import load_sample
from eva_core.agent.runtime import make_deps, run_message
from eva_core.channels.alibaba import AlibabaAdapter
from eva_core.config import load_settings
from eva_core.contracts.models import ReviewFeedback
from eva_core.ingest.dedupe import build_dedupe
from eva_core.logging import configure_logging
from eva_core.seeds.load import repo_root

UTC = ZoneInfo("UTC")
configure_logging()
settings = load_settings()
deps = make_deps(settings)
app = FastAPI(title="Eva 询盘应答")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:3000", "http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)
app.state.deps = deps
app.state.dedupe = build_dedupe(settings.redis_url)
app.state.started_at = datetime.now(UTC)


class ReviewBody(BaseModel):
    reviewer: str = "当前业务员"
    draft_final: str | None = None
    reject_reason: str | None = None


class KillBody(BaseModel):
    enabled: bool = True
    language: str | None = None
    country: str | None = None
    sales: str | None = None


@app.on_event("startup")
def preload_samples() -> None:
    sample_dir = repo_root() / "docs" / "inbound_samples"
    if not sample_dir.is_dir():
        return
    for path in sorted(sample_dir.glob("*.json")):
        message = load_sample(path, settings)
        if message.message_id in deps.repo.decisions:
            continue
        run_message(message, deps)


@app.get("/healthz")
def healthz() -> dict[str, object]:
    return {
        "status": "ok",
        "synthetic_data": settings.synthetic_data,
        "auto_send_enabled": settings.auto_send_enabled and not settings.force_auto_send_off() and not deps.kill_switch.global_off,
    }


@app.post("/webhooks/alibaba")
async def alibaba_webhook(request: Request) -> dict[str, object]:
    raw = await request.body()
    adapter = AlibabaAdapter(settings)
    if not adapter.verify_signature(raw, request.headers.get("x-signature")):
        raise HTTPException(status_code=401, detail="签名无效")
    payload = json.loads(raw)
    message = adapter.parse(payload)
    if not app.state.dedupe.claim_message(message.message_id):
        return {"duplicate": True}
    thread = message.channel_thread_id or ""
    if thread and not app.state.dedupe.acquire_thread(thread):
        return {"duplicate": True}
    try:
        decision = run_message(message, deps)
    finally:
        if thread:
            app.state.dedupe.release_thread(thread)
    return json.loads(decision.model_dump_json())


@app.get("/api/review/queue")
def review_queue() -> dict[str, object]:
    items = []
    for decision in deps.repo.decisions.values():
        message = deps.repo.messages.get(decision.message_id, {})
        items.append(
            {
                "message_id": decision.message_id,
                "action": decision.action.value,
                "language": decision.language,
                "tier": decision.tier.value if decision.tier else "",
                "score_reasons": decision.score_reasons,
                "draft_text": decision.draft_text,
                "confidence": decision.confidence,
                "citations": [item.model_dump() for item in decision.citations],
                "missing_info": decision.missing_info,
                "risk_flags": decision.risk_flags,
                "localize_trace": decision.localize_trace,
                "model_name": decision.model_name,
                "prompt_version": decision.prompt_version,
                "reason": decision.reason,
                "sender": message.get("sender", {}),
                "body_text": message.get("body_text", ""),
                "received_at": message.get("received_at", ""),
                "channel": message.get("channel", ""),
                "synthetic": decision.synthetic,
            }
        )
    return {"items": items}


@app.get("/api/citations/{source_id:path}")
def citation_detail(source_id: str) -> dict[str, object]:
    for rule in deps.bundle.quotes:
        if rule.id == source_id:
            return {"kind": "quote", "record": json.loads(rule.model_dump_json())}
    for cert in deps.bundle.certifications:
        cert_id = f"cert:{cert.sku}:{cert.cert_name}"
        if cert_id == source_id:
            return {"kind": "cert", "record": json.loads(cert.model_dump_json())}
    if source_id.startswith("sku:"):
        sku = source_id.split(":", 1)[1]
        product = deps.bundle.products.get(sku)
        if product:
            return {"kind": "sku", "record": json.loads(product.model_dump_json())}
    raise HTTPException(status_code=404, detail="找不到引用")


@app.post("/api/review/{message_id}/{action}")
def review_action(message_id: str, action: str, body: ReviewBody) -> dict[str, object]:
    allowed = {"accept", "edit", "regenerate", "escalate", "spam"}
    if action not in allowed:
        raise HTTPException(status_code=400, detail="不支持的动作")
    decision = deps.repo.decisions.get(message_id)
    if decision is None:
        raise HTTPException(status_code=404, detail="找不到草稿")
    final = body.draft_final if action == "edit" else decision.draft_text
    diff = ""
    if action == "edit" and body.draft_final is not None:
        diff = "\n".join(
            unified_diff(decision.draft_text.splitlines(), body.draft_final.splitlines(), lineterm="")
        )
    item = deps.repo.add_feedback(
        ReviewFeedback(
            message_id=message_id,
            reviewer=body.reviewer,
            action=action,  # type: ignore[arg-type]
            draft_original=decision.draft_text,
            draft_final=final,
            edit_diff=diff or None,
            reject_reason=body.reject_reason,
            language=decision.language,
            intent=decision.intent.value if decision.intent else "price",
            prompt_version=decision.prompt_version,
            created_at=datetime.now(UTC),
        )
    )
    if action == "spam":
        decision.action = decision.action
    return {"ok": True, "feedback_id": item.id, "channel": "占位渠道，已写入本地记录，未连接真实邮箱"}


@app.post("/api/review/archive-d")
def archive_d() -> dict[str, int]:
    count = 0
    for decision in deps.repo.decisions.values():
        if decision.tier and decision.tier.value == "D" and decision.action.value != "reject":
            count += 1
    return {"archived": count}


@app.get("/api/dashboard")
def dashboard() -> dict[str, object]:
    feedback = deps.repo.feedback
    accepts = sum(1 for item in feedback if item.action == "accept")
    edits = sum(1 for item in feedback if item.action == "edit")
    edit_rate = (edits / (accepts + edits)) if (accepts + edits) else None
    reasons: dict[str, int] = {}
    for item in feedback:
        if item.reject_reason:
            reasons[item.reject_reason] = reasons.get(item.reject_reason, 0) + 1
    top = sorted(reasons.items(), key=lambda pair: pair[1], reverse=True)[:3]
    return {
        "synthetic": settings.synthetic_data,
        "auto_send_enabled": False if settings.force_auto_send_off() or deps.kill_switch.global_off else settings.auto_send_enabled,
        "queue_size": len(deps.repo.decisions),
        "guard_events": len(deps.repo.guard_events),
        "edit_rate": edit_rate,
        "reject_reason_top3": [{"reason": name, "count": count} for name, count in top],
        "targets": {
            "首次响应时长P50": "< 3 分钟",
            "买家回复率": "55%",
            "人工修改率": "< 30%",
            "Guard误放行": "0",
            "Guard误拦率": "< 8%",
            "语言误判率": "< 1%",
        },
        "note": "占位数据没有真实买家回复，回复率和耗时不下算成达标。",
    }


@app.get("/api/audit/guard-events")
def audit() -> dict[str, object]:
    return {
        "items": [
            {
                "message_id": event.message_id,
                "flag": event.flag,
                "detail": event.detail,
                "prompt_version": event.prompt_version,
                "model": event.model,
                "created_at": event.created_at.isoformat(),
            }
            for event in deps.repo.guard_events
        ]
    }


@app.post("/api/admin/kill-switch")
def kill_switch(body: KillBody) -> dict[str, object]:
    switch = deps.kill_switch
    switch.global_off = body.enabled and not body.language and not body.country and not body.sales
    if body.language:
        if body.enabled:
            switch.languages.add(body.language)
        else:
            switch.languages.discard(body.language)
    if body.country:
        if body.enabled:
            switch.countries.add(body.country)
        else:
            switch.countries.discard(body.country)
    if body.sales:
        if body.enabled:
            switch.sales.add(body.sales)
        else:
            switch.sales.discard(body.sales)
    if body.enabled and not body.language and not body.country and not body.sales:
        switch.global_off = True
    if not body.enabled and not body.language and not body.country and not body.sales:
        switch.global_off = False
    return {
        "global_off": switch.global_off,
        "languages": sorted(switch.languages),
        "countries": sorted(switch.countries),
    }


@app.get("/api/admin/kill-switch")
def kill_switch_state() -> dict[str, object]:
    switch = deps.kill_switch
    return {"global_off": switch.global_off, "languages": sorted(switch.languages), "countries": sorted(switch.countries)}
