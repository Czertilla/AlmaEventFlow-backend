from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates
from fastapi_users import exceptions, models, schemas
from fastapi_users.manager import BaseUserManager, UserManagerDependency

from core.config.settings import settings

templates = Jinja2Templates(directory="templates/user")


def login_url(query: str = "") -> str:
    return f"{settings.FRONTEND_URL.rstrip('/')}/auth/login{query}"


async def verification_page(
    request: Request,
    token: str,
    user_manager: BaseUserManager[models.UP, models.ID],
    login: str,
) -> HTMLResponse:
    try:
        await user_manager.verify(token, request)
        return templates.TemplateResponse(
            request,
            "verification_result.html",
            {"success": True, "login_url": login},
        )
    except exceptions.UserAlreadyVerified:
        return templates.TemplateResponse(
            request,
            "verification_result.html",
            {
                "success": False,
                "title": "Уже подтверждён",
                "message": "Ваш аккаунт уже был подтверждён ранее.",
            },
        )
    except (exceptions.InvalidVerifyToken, exceptions.UserNotExists):
        return templates.TemplateResponse(
            request,
            "verification_result.html",
            {
                "success": False,
            },
        )


def get_verify_router(
    get_user_manager: UserManagerDependency[models.UP, models.ID],
    user_schema: type[schemas.U],
):
    router = APIRouter(prefix="/v1")

    @router.get(
        "/verify/email",
        response_class=HTMLResponse,
        name="verify:verify",
    )
    async def verify(
        request: Request,
        token: str,
        user_manager: BaseUserManager[models.UP, models.ID] = Depends(get_user_manager),
    ) -> HTMLResponse:
        return await verification_page(request, token, user_manager, login_url())

    return router
