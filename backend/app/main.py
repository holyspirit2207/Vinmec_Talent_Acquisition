"""FastAPI application entry point."""

from fastapi import FastAPI

from .config import Settings, get_settings


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="Recruitment Dossier API", version="0.1.0")
    app.state.settings = settings or get_settings()

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
