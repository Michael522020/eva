"""Webhook、人审队列、看板和紧急停止。

鉴权分两套，按 `docs/CONTRACT.md` §8 分开，不混用：
- 接入端点 `/webhooks/*` 用渠道签名（A-02），不查账号。
- 业务端点 `/api/*` 用 Bearer 凭据 + 权限点（A-01），默认拒绝。

错误口径：载荷不合法一律 4xx（400/413/422），不把 500 抛给外部；
鉴权失败一律留审计，越权用 403 而不是 404（A-07）。
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from difflib import unified_diff
from typing import Annotated, Any
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from eva_core.agent.run import load_sample
from eva_core.agent.runtime import make_deps, run_message
from eva_core.channels.alibaba import AlibabaAdapter
from eva_core.config import load_settings
from eva_core.contracts.models import Action, InboundMessage, ReviewFeedback
from eva_core.ingest.dedupe import build_dedupe
from eva_core.logging import configure_logging, get_logger
from eva_core.queue.gate import GateRejected
from eva_core.queue.peak import PeakDetector
from eva_core.queue.worker import QueueWorker
from eva_core.security.auth import (
    AuthError,
    Permission,
    Principal,
    Role,
    authenticate,
    require_permission,
)
from eva_core.seeds.load import repo_root

UTC = ZoneInfo("UTC")
log = get_logger("eva.api")
# 单条询盘正文上限。超过直接 413，不让大包把内存打满。
MAX_BODY_BYTES = 1024 * 1024
# 打回理由缺省值。固定枚举里的「其他」，保证反馈分布仍然可统计。
DEFAULT_REJECT_REASON = "其他"
# 列表类接口的返回上限。契约 R-02：查询必须分页，不能一次拉全量。
# 看板和审阅队列都要翻页，否则"落库"只是把内存问题挪到了数据库查询里。
REVIEW_QUEUE_LIMIT = 200
GUARD_EVENT_LIMIT = 500
FEEDBACK_DASHBOARD_LIMIT = 1000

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
# 峰值判定与异步队列（契约 Q-01~Q-06）。
app.state.peak = PeakDetector(settings.peak_threshold_per_minute)
# worker 在 lifespan 里创建：处理函数 _process_queued 定义在下方，
# 模块顶层就构造会撞上"名字还没定义"。
app.state.worker = None


@dataclass
class QueuedMessage:
    """队列里的一件。

    带着线程锁走：worker 处理完才释放，保证同一会话的件按顺序处理。
    """

    message: InboundMessage
    thread_id: str = ""


def _process_queued(item: QueuedMessage) -> None:
    """worker 的处理函数：跑一条询盘，处理完释放线程锁。"""
    try:
        run_message(item.message, deps)
    finally:
        if item.thread_id:
            app.state.dedupe.release_thread(item.thread_id)


class ReviewBody(BaseModel):
    reviewer: str = "当前业务员"
    draft_final: str | None = None
    reject_reason: str | None = None


class KillBody(BaseModel):
    enabled: bool = True
    language: str | None = None
    country: str | None = None
    sales: str | None = None


class ArchiveBody(BaseModel):
    tier: str = "D"


class WebhookPayload(BaseModel):
    """阿里国际站载荷。字段缺失或类型不对一律 422，不进业务链路。"""

    model_config = ConfigDict(extra="allow")

    inquiry_id: str = Field(min_length=1)
    content: str = Field(min_length=1)
    thread_id: str | None = None
    sent_time: str | None = None
    buyer_name: str | None = None
    buyer_email: str | None = None
    buyer_company: str | None = None
    buyer_country: str | None = None
    buyer_phone: str | None = None
    subject: str | None = None
    synthetic: bool = False

    @model_validator(mode="before")
    @classmethod
    def _alias(cls, data: object) -> object:
        """兼容 message_id / body 两个历史别名。"""
        if not isinstance(data, dict):
            return data
        payload = dict(data)
        if not payload.get("inquiry_id") and payload.get("message_id"):
            payload["inquiry_id"] = payload["message_id"]
        if not payload.get("content") and payload.get("body"):
            payload["content"] = payload["body"]
        return payload


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """启动与关停。

    worker 必须在 yield 之前启动、在 finally 里关停：
    不关停的话，进程退出时队列里未处理的件直接消失——
    那些件渠道已经收到 202，以为处理了。
    """
    if deps.queue is not None:
        app.state.worker = QueueWorker(
            deps.queue,
            _process_queued,
            count=settings.queue_workers,
        )
        app.state.worker.start()

    # 预跑样本默认关闭（D-19）：假件混进真实待审队列会让运维分不清。
    # 演示环境显式设 EVA_PRELOAD_SAMPLES=true 打开。
    if settings.preload_samples:
        sample_dir = repo_root() / "docs" / "inbound_samples"
        if sample_dir.is_dir():
            for path in sorted(sample_dir.glob("*.json")):
                message = load_sample(path, settings)
                if deps.repo.get_decision(message.message_id) is not None:
                    continue
                run_message(message, deps)

    try:
        yield
    finally:
        if app.state.worker is not None:
            app.state.worker.stop(timeout=5.0)


# lifespan 定义在 app 构造之后（它依赖 _process_queued），所以后置挂载。
# 走 router.lifespan_context 而不是重新构造 app，避免动其他已注册的中间件。
app.router.lifespan_context = lifespan


@app.middleware("http")
async def reject_oversized_body(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """正文超限直接 413。先看 Content-Length，避免把大包读进内存。"""
    raw_length = request.headers.get("content-length")
    if raw_length and raw_length.isdigit() and int(raw_length) > MAX_BODY_BYTES:
        return JSONResponse(status_code=413, content={"detail": "请求体过大"})
    return await call_next(request)


@app.exception_handler(Exception)
async def unhandled_error(request: Request, exc: Exception) -> JSONResponse:
    """兜底异常处理：只回通用文案，堆栈进日志不进响应体。"""
    log.error("接口内部异常", path=request.url.path, error=type(exc).__name__)
    return JSONResponse(status_code=500, content={"detail": "内部错误"})


def _audit(
    request: Request,
    principal: Principal | None,
    permission: Permission,
    status: int,
    detail: str,
) -> None:
    """鉴权失败也要留痕：谁、何时、想干什么、被拒了。"""
    entry = {
        "at": datetime.now(UTC).isoformat(),
        "subject": principal.subject if principal else "anonymous",
        "role": principal.role.value if principal else "",
        "method": request.method,
        "path": request.url.path,
        "permission": permission.value,
        "status": status,
        "detail": detail,
    }
    deps.repo.record_access(entry)
    log.warning("接口访问被拒绝", **entry)


def _principal(permission: Permission) -> Callable[..., Principal]:
    """生成权限依赖：先验凭据，再查权限点。默认拒绝，没有例外分支。"""

    def dependency(
        request: Request,
        authorization: Annotated[str | None, Header()] = None,
    ) -> Principal:
        try:
            principal = authenticate(authorization, settings.eva_api_tokens)
        except AuthError as exc:
            _audit(request, None, permission, exc.status_code, exc.message)
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        try:
            require_permission(principal, permission)
        except AuthError as exc:
            _audit(request, principal, permission, exc.status_code, exc.message)
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return principal

    return dependency


@app.get("/healthz")
def healthz() -> dict[str, object]:
    return {
        "status": "ok",
        "synthetic_data": settings.synthetic_data,
        "auto_send_enabled": settings.auto_send_enabled and not settings.force_auto_send_off() and not deps.kill_switch.global_off,
        "repository": settings.repository_backend,
        "backpressure": _backpressure_stats(),
    }


def _backpressure_stats() -> dict[str, object]:
    """背压指标。被拒绝的件数非零就必须告警——那代表有件没进系统。"""
    stats: dict[str, object] = {"peak": app.state.peak.stats()}
    if deps.queue is not None:
        stats["queue"] = deps.queue.stats()
    if deps.gate is not None:
        stats["gate"] = deps.gate.stats()
    if app.state.worker is not None:
        stats["worker"] = app.state.worker.stats()
    return stats


@app.post("/webhooks/alibaba")
async def alibaba_webhook(request: Request, payload: WebhookPayload) -> Response:
    """接入端点：验签用渠道密钥，不查账号（A-02）。

    响应语义是**混合模式**（`docs/API.md` §7.2 与 §2.1 的落地口径）：

    - 正常期：同步处理，返回 HTTP 200 与决策本体；
    - 峰值期（超阈值）或并发闸门已满：转入有界队列，返回 HTTP 202 与 `message_id`；
    - 队列也满：返回 HTTP 429 与 `Retry-After`，**不丢件**（由渠道重投）。

    正常期保持同步返回，是为了不破坏已在跑的调用方——
    现有集成方都按"POST 完就拿到 decision"写的。
    """
    raw = await request.body()
    if len(raw) > MAX_BODY_BYTES:
        raise HTTPException(status_code=413, detail="请求体过大")
    adapter = AlibabaAdapter(settings)
    signature = request.headers.get("x-signature") or request.headers.get("x-alibaba-signature")
    if not adapter.verify_signature(raw, signature):
        raise HTTPException(status_code=401, detail="签名无效")
    message = adapter.parse(payload.model_dump(mode="json"))
    if not app.state.dedupe.claim_message(message.message_id):
        return JSONResponse(status_code=200, content={"duplicate": True})
    thread = message.channel_thread_id or ""
    if thread and not app.state.dedupe.acquire_thread(thread):
        return JSONResponse(status_code=200, content={"duplicate": True})

    # 峰值期不硬扛：直接转异步队列。
    # 同步处理要占住并发名额，名额满了就该让路，而不是让请求方干等。
    if app.state.peak.should_defer():
        return _enqueue(message, thread)

    gate = deps.gate
    try:
        if gate is None:
            decision = run_message(message, deps)
        else:
            try:
                with gate.slot():
                    decision = run_message(message, deps)
            except GateRejected as exc:
                # 并发已满：转异步，不丢件
                log.warning("并发已满，转入异步队列", message_id=message.message_id)
                return _enqueue(message, thread, retry_after=exc.wait_seconds)
    except Exception as exc:
        log.error("询盘处理失败", message_id=message.message_id, error=type(exc).__name__)
        # 处理失败要放开线程锁，否则这个会话的后续消息会被永久挡住
        if thread:
            app.state.dedupe.release_thread(thread)
        raise HTTPException(status_code=500, detail="处理失败") from exc
    if thread:
        app.state.dedupe.release_thread(thread)
    return JSONResponse(status_code=200, content=json.loads(decision.model_dump_json()))


def _enqueue(message: Any, thread: str = "", retry_after: float | None = None) -> Response:
    """把询盘转入有界队列。

    队列满时返回 429 并带 `Retry-After`，让渠道稍后重投。
    绝不静默丢弃——丢了就再也回不来了。

    线程锁随件一起进队列，由 worker 处理完再释放。
    提前释放会让同一会话的下一条消息与本条并发处理，
    顺序乱了，草稿可能基于旧上下文生成。
    """
    queue_ = deps.queue
    if queue_ is None:
        if thread:
            app.state.dedupe.release_thread(thread)
        raise HTTPException(status_code=503, detail="处理队列未就绪")
    if not queue_.submit(QueuedMessage(message=message, thread_id=thread)):
        log.error("队列已满，请求被拒绝", message_id=message.message_id)
        # 队列满 → 件没进去，线程锁必须在这里还回去，
        # 否则渠道重投时会被自己的线程锁挡住，永远进不来。
        if thread:
            app.state.dedupe.release_thread(thread)
        headers = {"Retry-After": str(max(1, int(retry_after or 5)))}
        return JSONResponse(
            status_code=429,
            content={"detail": "处理队列已满，请稍后重试", "message_id": message.message_id},
            headers=headers,
        )
    return JSONResponse(
        status_code=202,
        content={"accepted": True, "message_id": message.message_id},
    )


@app.get("/api/review/queue")
def review_queue(principal: Principal = Depends(_principal(Permission.review_read))) -> dict[str, object]:
    items = []
    for decision in deps.repo.list_decisions(limit=REVIEW_QUEUE_LIMIT):
        message = deps.repo.get_message(decision.message_id) or {}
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
def citation_detail(
    source_id: str,
    principal: Principal = Depends(_principal(Permission.review_read)),
) -> dict[str, object]:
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
def review_action(
    message_id: str,
    action: str,
    body: ReviewBody,
    principal: Principal = Depends(_principal(Permission.review_write)),
) -> dict[str, object]:
    allowed = {"accept", "edit", "regenerate", "escalate", "spam"}
    if action not in allowed:
        raise HTTPException(status_code=400, detail="不支持的动作")
    decision = deps.repo.get_decision(message_id)
    if decision is None:
        raise HTTPException(status_code=404, detail="找不到草稿")
    final = body.draft_final if action == "edit" else decision.draft_text
    diff = ""
    if action == "edit" and body.draft_final is not None:
        diff = "\n".join(
            unified_diff(decision.draft_text.splitlines(), body.draft_final.splitlines(), lineterm="")
        )
    reason = body.reject_reason
    if action in {"escalate", "spam"} and not reason:
        reason = DEFAULT_REJECT_REASON
    if action == "spam":
        # 标记垃圾必须真的拦住：动作改成 reject，并留痕。
        # 必须在写库之前改，改完再落库——否则库里存的还是旧动作。
        decision.action = Action.reject
        decision.risk_flags = list(decision.risk_flags) + ["spam_marked"]
        decision.reason = f"{decision.reason}；已标记为垃圾".strip("；")
    try:
        item = deps.repo.apply_feedback(
            ReviewFeedback(
                message_id=message_id,
                reviewer=body.reviewer,
                action=action,  # type: ignore[arg-type]
                draft_original=decision.draft_text,
                draft_final=final,
                edit_diff=diff or None,
                reject_reason=reason,
                language=decision.language,
                intent=decision.intent.value if decision.intent else "price",
                prompt_version=decision.prompt_version,
                created_at=datetime.now(UTC),
            ),
            decision=decision,
        )
    except ValidationError as exc:
        raise HTTPException(status_code=400, detail="打回理由不在固定枚举内") from exc
    return {"ok": True, "feedback_id": item.id, "channel": "占位渠道，已写入本地记录，未连接真实邮箱"}


@app.post("/api/review/archive-d")
def archive_d(
    body: ArchiveBody | None = None,
    principal: Principal = Depends(_principal(Permission.review_write)),
) -> dict[str, int]:
    """批量归档：真的把件移出队列，不是只统计一个数字。"""
    tier = (body.tier if body else "D") or "D"
    archived = 0
    for decision in deps.repo.list_decisions(limit=REVIEW_QUEUE_LIMIT):
        if decision.tier and decision.tier.value == tier and decision.action.value != "reject":
            deps.repo.archive_decision(decision.message_id, decision)
            archived += 1
    return {"archived": archived}


@app.get("/api/dashboard")
def dashboard(principal: Principal = Depends(_principal(Permission.dashboard_read))) -> dict[str, object]:
    feedback = deps.repo.list_feedback(limit=FEEDBACK_DASHBOARD_LIMIT)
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
        "queue_size": deps.repo.count_decisions(only_pending=True),
        "guard_events": deps.repo.count_guard_events(),
        "edit_rate": edit_rate,
        "reject_reason_top3": [{"reason": name, "count": count} for name, count in top],
        "backpressure": _backpressure_stats(),
        "targets": _dashboard_targets(edit_rate),
        "note": "占位数据没有真实买家回复，回复率和耗时不下算成达标。",
    }


def _dashboard_targets(edit_rate: float | None) -> dict[str, dict[str, object]]:
    """看板验收指标：target 是 PRD 验收目标，actual 是当前实测。

    `actual` 为 None 表示**没有数据源**，不是「实测为零」——
    PRD.md 用户旅程表「看盘」行明确要求「指标未采集到时显式显示数据不足，不用 0 冒充」。

    只有「人工修改率」有真实数据源（list_feedback 的 accept/edit 计数）。
    其余四项缺数据源，原因见 docs/实施计划.md §9.6.2：
    - 首次响应时长：ReplyDecision 无时间戳，save_outbound 在生产代码中从未被调用
    - Guard 误放行 / 误拦率：需人工标注事件
    - 语言误判率：需人工纠正语言的事件

    「买家回复率」已整体移除：它是竞品（OKKI）口径，PRD.md 竞品分析一节已判定
    「借用竞品口径而非自证口径的错误」，留着会被文档门禁判为残留。
    """
    return {
        "首次响应时长P50": {"target": "< 3 分钟", "actual": None},
        "人工修改率": {"target": "< 30%", "actual": edit_rate},
        "Guard误放行": {"target": "0", "actual": None},
        "Guard误拦率": {"target": "< 8%", "actual": None},
        "语言误判率": {"target": "< 1%", "actual": None},
    }


@app.get("/api/audit/guard-events")
def audit(principal: Principal = Depends(_principal(Permission.audit_read))) -> dict[str, object]:
    items = []
    for event in deps.repo.list_guard_events(limit=GUARD_EVENT_LIMIT):
        entry = {
            "message_id": event.message_id,
            "flag": event.flag,
            "prompt_version": event.prompt_version,
            "model": event.model,
            "created_at": event.created_at.isoformat(),
        }
        # 只读审计角色看不到客户原文片段，字段由服务端裁剪（A-03）
        if principal.role != Role.auditor:
            entry["detail"] = event.detail
        items.append(entry)
    return {"items": items}


@app.post("/api/admin/kill-switch")
def kill_switch(
    body: KillBody,
    principal: Principal = Depends(_principal(Permission.admin_kill)),
) -> dict[str, object]:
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
def kill_switch_state(principal: Principal = Depends(_principal(Permission.admin_kill))) -> dict[str, object]:
    switch = deps.kill_switch
    return {"global_off": switch.global_off, "languages": sorted(switch.languages), "countries": sorted(switch.countries)}
