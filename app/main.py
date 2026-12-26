"""Puts the pieces together: REST API, MCP server and error handling."""

from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Route

from app.api import auth, chat, commerce, speech
from app.config import get_settings
from app.errors import TwiggyError
from app.mcp_server import McpEndpoint, build_mcp_server
from app.seed import seed

WEB_DIR = Path(__file__).resolve().parent.parent / "web"


def create_app() -> FastAPI:
    mcp_endpoint = McpEndpoint(build_mcp_server())

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Local SQLite sets itself up. For Postgres, run "python -m app.seed" once instead.
        if get_settings().sqlalchemy_url.startswith("sqlite"):
            seed()
        async with mcp_endpoint.manager.run():
            yield

    app = FastAPI(title="Twiggy Commerce API", version="1.0.0", lifespan=lifespan)

    @app.exception_handler(TwiggyError)
    def explain_refusal(_request: Request, exc: TwiggyError) -> JSONResponse:
        return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(auth.router)
    app.include_router(commerce.router)
    app.include_router(chat.router)
    app.include_router(speech.router)
    app.state.mcp = mcp_endpoint  # Genie talks to our MCP server through this
    # Both spellings, because a redirect would make some clients drop the token.
    app.router.routes.append(Route("/mcp", endpoint=mcp_endpoint))
    app.router.routes.append(Route("/mcp/", endpoint=mcp_endpoint))
    # The website. Last, so it only gets paths that nothing above has claimed.
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True))
    return app


app = create_app()
