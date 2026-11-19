from fastapi import FastAPI


def include_routers(app: FastAPI, prefix: str) -> None:
    from user.api.v3.router.verify import router as verify_router

    app.include_router(verify_router, prefix=f"{prefix}/v3")
