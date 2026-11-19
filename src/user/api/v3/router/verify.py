from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import HTMLResponse

from user.api.manager import UserManager
from user.api.v1.router.verify import login_url, verification_page
from user.api.v3.schema.verify import VerifyTokenRequestV3
from user.dependency.user import get_user_manager, get_user_service
from user.service.user import UserService

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/request-verify-token", status_code=status.HTTP_202_ACCEPTED)
async def request_verify_token(
    body: VerifyTokenRequestV3,
    service: UserService = Depends(get_user_service),
) -> None:
    """Sends the confirmation letter; the answer is the same for any address."""
    await service.request_verify_by_email(
        body.email, collective_id=body.collective_id
    )


@router.get("/verify/email", response_class=HTMLResponse)
async def verify_email(
    request: Request,
    token: str,
    collective: UUID | None = None,
    user_manager: UserManager = Depends(get_user_manager),
) -> HTMLResponse:
    """The page the letter opens: confirms the address and leads to sign-in."""
    query = f"?collective={collective}" if collective else ""
    return await verification_page(request, token, user_manager, login_url(query))
