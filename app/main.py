from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="MultiWAN", version="0.0.1")

    @app.get("/healthz")
    def health() -> dict[str, str]:
        """Process liveness only, independent of WAN state."""
        return {"status": "ok"}

    return app


def create_demo_app() -> FastAPI:
    from app.demo import build
    return build()
