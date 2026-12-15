"""HTTP client for member merge-confirmation reads and explicit disputes."""

from __future__ import annotations

import json
import hashlib
import re
import urllib.request
from typing import Any

from akbs_member_ops.knowledge.member import require_member_alias
from akbs_member_ops.http_client import (
    HttpErrorKind,
    failure_result,
    invalid_success_response,
    request_json,
)
from akbs_member_ops.knowledge_search.config import member_merge_confirmations_url


def member_request_headers() -> dict[str, str]:
    return {
        "Accept": "application/json",
        "X-AKBS-User": require_member_alias(),
    }


# Merge review only displays local hints. Report uploads intentionally keep
# field-level diagnostics in the shared HTTP client.
_MERGE_HINTS = {
    "confirmation_not_found": "未找到这次确认，请刷新列表后使用最新确认单编号。",
    "confirmation_member_mismatch": "该确认单不属于当前成员，请核对当前成员配置。",
    "confirmation_not_pending": "这次确认已处理或替换，请刷新列表查看最新结果。",
    "dispute_reason_required": "请填写异议理由或成员评估后再提交。",
    "dispute_idempotency_conflict": "这次确认已提交过不同内容的异议，请刷新查看处理进展。",
    "target_case_hash_conflict": "目标知识已变化，请等待管理员重新核对。",
    "target_implementation_hash_conflict": "目标技术实现已变化，请等待管理员重新核对。",
    "confirmation_not_actionable": "这次确认暂不能操作，请刷新状态，等待前一条完成或管理员复核。",
    "merge_comparison_unavailable": "目标知识或比较依据不完整，请刷新；仍失败时联系管理员。",
    "curation_confirmation_rejected": "这次确认未通过校验，请刷新；仍失败时联系管理员。",
}


def merge_api_error(exc: BaseException) -> str:
    failure = failure_result(exc)
    status, code, kind = failure.status_code, failure.code, failure.kind
    origin = f"HTTP {status}" if status else "client"
    if not status and code == "transport_unavailable":
        origin = "transport"
        hint = "网络连接中断或超时。若已提交异议，请先刷新列表核对结果。"
    elif not status and code == "invalid_success_response":
        hint = "确认单响应未通过校验，请刷新列表核对最新状态。"
    elif not status:
        hint = "无法完成确认单请求，请检查本地成员配置。"
    elif status >= 500:
        hint = "确认服务暂不可用，请稍后刷新列表核对状态。"
    elif status == 429:
        hint = "请求过于频繁，请稍后再试。"
    elif status in (401, 403):
        hint = "当前身份或权限无法访问确认单，请核对成员配置。"
    elif status == 404 and code == "not_found":
        hint = _MERGE_HINTS["confirmation_not_found"]
    elif code in _MERGE_HINTS:
        kind = HttpErrorKind.BUSINESS
        hint = _MERGE_HINTS[code]
    elif not failure.request_id:
        hint = "确认单响应格式异常，请刷新列表。若仍失败，请联系管理员。"
    else:
        hint = "确认单请求未完成，请刷新列表。若仍失败，请将错误码和请求号提供给管理员。"

    fields = [origin, f"code={code}", f"kind={kind.value}"]
    if failure.request_id:
        fields.append(f"request_id={failure.request_id}")
    if failure.legacy_fallback:
        fields.append("legacy_fallback=true")
    return f"{hint}（{' '.join(fields)}）"


def _validate_typed_confirmation(
    payload: dict[str, Any], *, confirmation_id: str, member_alias: str
) -> None:
    context = payload.get("member_agent_context")
    context = context if isinstance(context, dict) else {}
    typed_actions = {"add_implementation", "attach_evidence"}
    identity = context.get("confirmation_identity")
    proposal = context.get("proposal")
    identity_action = identity.get("action") if isinstance(identity, dict) else None
    proposal_action = proposal.get("decision") if isinstance(proposal, dict) else None
    if (
        context.get("schema") != "akbs-member-curation-guidance/v2"
        and payload.get("curation_action") not in typed_actions
        and context.get("action") not in typed_actions
        and identity_action not in typed_actions
        and proposal_action not in typed_actions
    ):
        return  # Closed historical merge reads retain their existing shape.

    def reject() -> None:
        raise invalid_success_response("typed merge confirmation identity is inconsistent")

    target = payload.get("target_knowledge") or context.get("target_case")
    if (
        context.get("schema") != "akbs-member-curation-guidance/v2"
        or not isinstance(identity, dict)
        or not isinstance(proposal, dict)
        or not isinstance(target, dict)
    ):
        reject()
    action = context.get("action")
    returned_id = identity.get("confirmation_id")
    if (
        action not in typed_actions
        or identity.get("action") != action
        or proposal.get("decision") != action
        or payload.get("curation_action", action) != action
        or not isinstance(returned_id, str) or not returned_id
        or (confirmation_id and returned_id != confirmation_id)
        or payload.get("confirmation_id", returned_id) != returned_id
        or identity.get("member_alias") != member_alias
        or ("package_key" in payload and payload["package_key"] != identity.get("package_key"))
        or ("patch_package_id" in payload and payload["patch_package_id"] != proposal.get("patch_package_id"))
    ):
        reject()
    artifact_id = context.get("decision_artifact_id")
    decision_hash = context.get("decision_sha256")
    if (
        not isinstance(artifact_id, str) or not artifact_id.strip()
        or not isinstance(decision_hash, str)
        or not re.fullmatch(r"[0-9a-f]{64}", decision_hash)
    ):
        reject()
    actual_decision_hash = hashlib.sha256(json.dumps(
        proposal, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")).hexdigest()
    if actual_decision_hash != decision_hash:
        reject()
    case_id = identity.get("target_case_id")
    case_hash = target.get("content_hash")
    expected_case_hash = proposal.get("target_case_content_hash")
    if (
        not isinstance(case_id, str) or not case_id
        or target.get("case_id") != case_id
        or proposal.get("target_case_id") != case_id
        or not isinstance(case_hash, str) or not re.fullmatch(r"[0-9a-f]{64}", case_hash)
        or not isinstance(expected_case_hash, str)
        or not re.fullmatch(r"[0-9a-f]{64}", expected_case_hash)
    ):
        reject()
    context_target = context.get("target_case")
    if isinstance(context_target, dict) and any(
        context_target.get(key) != target.get(key) for key in ("case_id", "content_hash")
    ):
        reject()
    if isinstance(context_target, dict):
        context_impl = context_target.get("implementation")
        target_impl = target.get("implementation")
        if bool(context_impl) != bool(target_impl):
            reject()
        if context_impl and (
            not isinstance(context_impl, dict) or not isinstance(target_impl, dict)
            or any(context_impl.get(key) != target_impl.get(key)
                   for key in ("implementation_id", "case_id", "content_hash"))
        ):
            reject()
    # Expected and current hashes remain separate. A stale target is meaningful
    # readonly review context, not permission to silently switch the proposal.
    implementation_id = identity.get("target_implementation_id")
    if action == "attach_evidence":
        implementation = target.get("implementation")
        expected_hash = proposal.get("target_implementation_content_hash")
        if (
            not isinstance(implementation_id, str) or not implementation_id
            or proposal.get("target_implementation_id") != implementation_id
            or not isinstance(implementation, dict)
            or implementation.get("implementation_id") != implementation_id
            or implementation.get("case_id") != case_id
            or not isinstance(implementation.get("content_hash"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", implementation["content_hash"])
            or not isinstance(expected_hash, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_hash)
        ):
            reject()
    elif implementation_id:
        reject()  # add_implementation proposes a new implementation, not an old target.
    agent_context = payload.get("agent_context")
    record = agent_context.get("confirmation_record") if isinstance(agent_context, dict) else None
    if isinstance(record, dict) and (
        record.get("confirmation_id") != returned_id
        or record.get("decision_artifact_id") != artifact_id
        or record.get("decision_sha256") != decision_hash
    ):
        reject()


def fetch_merge_confirmation_payload(
    confirmation_id: str = "",
    action: str = "",
    *,
    timeout: float = 3.0,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    if page < 1 or not 1 <= page_size <= 100:
        raise ValueError("confirmation list requires page >= 1 and page_size between 1 and 100")
    headers = member_request_headers()
    request = urllib.request.Request(
        (
            member_merge_confirmations_url(page=page, page_size=page_size)
            if not confirmation_id
            else member_merge_confirmations_url(confirmation_id, action)
        ),
        headers=headers,
        method="GET",
    )
    payload = request_json(request, timeout=timeout)
    returned_id = str(payload.get("confirmation_id") or "").strip()
    if confirmation_id and returned_id and returned_id != confirmation_id:
        raise invalid_success_response("merge confirmation response identity mismatch")
    items = payload.get("items")
    if not confirmation_id and isinstance(items, list):
        for item in items:
            if isinstance(item, dict):
                _validate_typed_confirmation(
                    item, confirmation_id="", member_alias=headers["X-AKBS-User"]
                )
    else:
        _validate_typed_confirmation(
            payload, confirmation_id=confirmation_id, member_alias=headers["X-AKBS-User"]
        )
    return payload


def post_merge_dispute(
    confirmation_id: str,
    *,
    reason: str,
    member_assessment: str,
    evidence_refs: list[str],
    agent_notes: dict[str, Any],
    timeout: float = 3.0,
) -> dict[str, Any]:
    # The server persists one reason, not separate assessment/evidence fields.
    # Keep the user's complete text together; internal agent notes are not an
    # objection from the member and must not be folded into that reason.
    if not reason.strip() and not member_assessment.strip():
        raise ValueError("a dispute reason or member assessment is required")
    parts = [reason] if reason.strip() else []
    if member_assessment.strip():
        parts.append("成员评估：\n" + member_assessment)
    if evidence_refs:
        parts.append("证据引用：\n" + "\n".join(evidence_refs))
    payload = {"reason": "\n\n".join(parts)}
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = member_request_headers()
    headers["Content-Type"] = "application/json"
    request = urllib.request.Request(
        member_merge_confirmations_url(confirmation_id, "dispute"),
        data=data,
        headers=headers,
        method="POST",
    )
    result = request_json(request, timeout=timeout)
    returned_id = str(result.get("confirmation_id") or "").strip()
    if returned_id and returned_id != confirmation_id:
        raise invalid_success_response("merge dispute response confirmation identity mismatch")
    return result
