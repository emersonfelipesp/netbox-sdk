"""Path classification for the maintained netbox-openbao secret boundary."""

from __future__ import annotations

import re
from urllib.parse import unquote, urlsplit

_OPENBAO_PREFIX = ("api", "plugins", "openbao")
_SECRET_WRITE_COLLECTIONS = {"auth-material", "clusters", "credentials", "engines"}
_MATERIAL_RESPONSE_CLUSTER_SUFFIXES = (
    re.compile(r"^(?:[^/]+)/access-resources/execute$"),
    re.compile(r"^(?:[^/]+)/auth-approle/[^/]+/[^/]+/(?:role-id|secret-id|secret-id-accessor)$"),
    re.compile(r"^(?:[^/]+)/auth-login/[^/]+$"),
    re.compile(r"^(?:[^/]+)/auth-mfa/totp/[^/]+/self(?:/reset)?$"),
    re.compile(r"^(?:[^/]+)/auth-mfa/validate$"),
    re.compile(r"^(?:[^/]+)/auth-oidc/[^/]+/(?:poll|start)$"),
    re.compile(r"^(?:[^/]+)/auth-tokens/[^/]+$"),
    re.compile(r"^(?:[^/]+)/initialize$"),
    re.compile(r"^(?:[^/]+)/final-resources/operate$"),
    re.compile(r"^(?:[^/]+)/raft/snapshot$"),
    re.compile(r"^(?:[^/]+)/secret-engine-journeys/execute$"),
    re.compile(r"^(?:[^/]+)/secret-operations/execute$"),
)
_SECRET_WRITE_ACTIONS = (
    re.compile(r"^credentials/(?:resolve-automation|quick-add-ssh)$"),
    re.compile(r"^credentials/[^/]+/(?:rotate|stage)$"),
    re.compile(r"^clusters/[^/]+/(?:initialize|unseal)$"),
    re.compile(r"^clusters/[^/]+/raft/(?:join|snapshot/restore(?:-force)?)$"),
    *_MATERIAL_RESPONSE_CLUSTER_SUFFIXES,
)
_DESTRUCTIVE_COLLECTIONS = {
    "assignments",
    "auth-material",
    "credentials",
    "engines",
    "policies",
    "ssh-public-keys",
}


def normalize_path_for_material_classification(path: str) -> str:
    """Decode and canonicalize a path without applying request-dispatch policy."""
    split = urlsplit(path)
    decoded = unquote(split.path).replace("\\", "/")
    parts: list[str] = []
    for part in decoded.split("/"):
        if not part or part == ".":
            continue
        if part == "..":
            if parts:
                parts.pop()
            continue
        parts.append(part.casefold())
    return "/" + "/".join(parts)


def _openbao_parts(path: str) -> tuple[str, ...]:
    normalized = normalize_path_for_material_classification(path)
    parts = tuple(part for part in normalized.split("/") if part)
    return parts if parts[:3] == _OPENBAO_PREFIX else ()


def is_openbao_material_response_path(path: str) -> bool:
    """Return whether a response can contain OpenBao secret material."""
    parts = _openbao_parts(path)
    if len(parts) < 4:
        return False
    resource = parts[3]
    if resource == "credentials":
        return (len(parts) == 5 and parts[4] == "resolve-automation") or (
            len(parts) == 6 and parts[5] == "reveal"
        )
    if resource == "assignments":
        return len(parts) == 6 and parts[5] == "reveal-credential"
    if resource != "clusters":
        return False
    suffix = "/".join(parts[4:])
    return any(pattern.fullmatch(suffix) for pattern in _MATERIAL_RESPONSE_CLUSTER_SUFFIXES)


def is_openbao_secret_write_path(path: str, method: str) -> bool:
    """Return whether a write may carry write-only OpenBao secret fields."""
    if method.upper() not in {"POST", "PUT", "PATCH"}:
        return False
    parts = _openbao_parts(path)
    if len(parts) < 4:
        return False
    if parts[3] in _SECRET_WRITE_COLLECTIONS and len(parts) in {4, 5}:
        return True
    suffix = "/".join(parts[3:])
    return any(pattern.fullmatch(suffix) for pattern in _SECRET_WRITE_ACTIONS)


def _is_openbao_protected_destructive_path(path: str, method: str) -> bool:
    parts = _openbao_parts(path)
    if len(parts) < 4:
        return False
    if method.upper() == "DELETE":
        return parts[3] in _DESTRUCTIVE_COLLECTIONS or parts[3] == "clusters"
    suffix = "/".join(parts[3:])
    return method.upper() == "POST" and (
        re.fullmatch(r"credentials/[^/]+/discard", suffix) is not None
        or re.fullmatch(r"clusters/[^/]+/(?:seal|raft/remove-peer|secret-engines/disable)", suffix)
        is not None
    )


def refuse_generic_openbao_material_path(path: str, method: str = "GET") -> None:
    """Reject secret responses and secret writes outside the dedicated surface."""
    if (
        is_openbao_material_response_path(path)
        or is_openbao_secret_write_path(path, method)
        or _is_openbao_protected_destructive_path(path, method)
    ):
        raise ValueError(
            "OpenBao secret or protected routes are unavailable through generic dispatch; "
            "use `nbx openbao` instead."
        )


__all__ = [
    "is_openbao_material_response_path",
    "is_openbao_secret_write_path",
    "normalize_path_for_material_classification",
    "refuse_generic_openbao_material_path",
]
