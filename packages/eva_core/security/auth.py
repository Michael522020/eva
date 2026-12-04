"""接口鉴权。默认拒绝，权限点与 `docs/API.md` §1.3 一致。

三条硬规则（对应 `docs/CONTRACT.md` §8）：
- A-01 所有业务接口默认拒绝，没带凭据一律 401，不存在「默认放行」。
- A-02 接入端点用渠道签名，不走账号鉴权，签名与账号是两套机制。
- A-07 越权返回 403 并记审计，不用 404 掩盖资源是否存在。

凭据只从环境变量注入（A-05）。令牌到角色的映射由部署方在 `EVA_API_TOKENS` 里给，
格式是 JSON：{"<token>": "<role>"}。没有配置就是没人能通过，这是刻意的默认拒绝。
"""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from enum import Enum
from typing import Mapping

from eva_core.logging import get_logger

log = get_logger("eva.auth")


class Role(str, Enum):
    """五种角色，与权限点表一一对应。"""

    sales_rep = "sales_rep"
    sales_manager = "sales_manager"
    compliance = "compliance"
    admin = "admin"
    auditor = "auditor"


class Permission(str, Enum):
    """权限点。命名与 API 契约一致。"""

    inbound_write = "eva:inbound:write"
    review_read = "eva:review:read"
    review_write = "eva:review:write"
    dashboard_read = "eva:dashboard:read"
    audit_read = "eva:audit:read"
    guard_config = "eva:guard:config"
    eval_run = "eva:eval:run"
    admin_kill = "eva:admin:kill"
    channel_manage = "eva:channel:manage"
    config_write = "eva:config:write"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.sales_rep: frozenset({Permission.review_read, Permission.review_write}),
    Role.sales_manager: frozenset(
        {
            Permission.review_read,
            Permission.review_write,
            Permission.dashboard_read,
            Permission.audit_read,
        }
    ),
    Role.compliance: frozenset(
        {
            Permission.review_read,
            Permission.dashboard_read,
            Permission.audit_read,
            Permission.guard_config,
            Permission.admin_kill,
        }
    ),
    Role.admin: frozenset(Permission),
    Role.auditor: frozenset({Permission.audit_read}),
}


class AuthError(Exception):
    """鉴权失败基类。"""

    status_code = 401
    code = 40101

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


class UnauthenticatedError(AuthError):
    """没带凭据或凭据无效。"""

    status_code = 401
    code = 40101


class PermissionDeniedError(AuthError):
    """凭据有效但权限点不够。"""

    status_code = 403
    code = 40301


@dataclass(frozen=True)
class Principal:
    """一次请求的身份。"""

    subject: str
    role: Role
    permissions: frozenset[Permission]

    def has(self, permission: Permission) -> bool:
        return permission in self.permissions


def authenticate(header: str | None, tokens: Mapping[str, str]) -> Principal:
    """校验 Authorization 头，返回身份。

    没有凭据、没有匹配到令牌、角色配置非法，一律 401。
    """
    if not header:
        raise UnauthenticatedError("缺少凭据")
    parts = header.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        raise UnauthenticatedError("凭据格式不正确")
    presented = parts[1].strip()
    if not presented:
        raise UnauthenticatedError("凭据为空")
    role_name = _match_token(presented, tokens)
    if role_name is None:
        raise UnauthenticatedError("凭据无效")
    try:
        role = Role(role_name)
    except ValueError as exc:
        log.warning("令牌配置了未知角色", role=role_name)
        raise UnauthenticatedError("角色配置无效") from exc
    return Principal(subject=f"role:{role.value}", role=role, permissions=ROLE_PERMISSIONS[role])


def require_permission(principal: Principal, permission: Permission) -> None:
    """权限点不足就抛 403（不是 404，避免泄露资源存在性）。"""
    if not principal.has(permission):
        log.warning(
            "越权访问被拒绝",
            subject=principal.subject,
            role=principal.role.value,
            permission=permission.value,
        )
        raise PermissionDeniedError(f"缺少权限点 {permission.value}")


def _match_token(presented: str, tokens: Mapping[str, str]) -> str | None:
    """常量时间比较，避免按前缀试探令牌。"""
    for token, role_name in tokens.items():
        if hmac.compare_digest(token, presented):
            return role_name
    return None
