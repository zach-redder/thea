"""Human-in-the-loop: approve or deny a tool call that's waiting for Zach (ADR 0013)."""

from fastapi import APIRouter, HTTPException, status

from thea_agent.api.v1.schemas import ApprovalDecision, ApprovalResolved, PendingApprovalOut, PendingApprovals
from thea_agent.core.services import Services

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.post("/resolve")
async def resolve(decision: ApprovalDecision, services: Services) -> ApprovalResolved:
    control = services.control
    if await control.decide(decision.approval_id, "approved" if decision.approved else "denied"):
        return ApprovalResolved(
            approval_id=decision.approval_id, decision="approved" if decision.approved else "denied"
        )
    current = await control.decision(decision.approval_id)
    if current is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "no such approval (it may have expired)")
    raise HTTPException(status.HTTP_409_CONFLICT, f"already decided: {current}")


@router.get("/pending")
async def pending(services: Services) -> PendingApprovals:
    items = await services.control.pending_approvals()
    return PendingApprovals(
        items=[
            PendingApprovalOut(
                approval_id=a.id,
                session_id=a.session_id,
                tool=a.tool,
                summary=a.summary,
                arguments=a.arguments,
                expires_at=a.expires_at,
            )
            for a in items
        ]
    )
