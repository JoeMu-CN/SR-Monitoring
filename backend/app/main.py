from pathlib import Path

from fastapi import FastAPI, HTTPException, Response, status
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.agent.router import router as agent_router
from app.agent.router import source_agent_router
from app.ai.router import router as ai_router
from app.auth.router import router as auth_router
from app.auth.security import ensure_bootstrap_admin
from app.config import RESEARCH_TRACK_ENABLED, validate_auth_config
from app.database import SessionLocal, engine
from app.market.insight_router import router as market_insight_router
from app.market.router import router as market_router
from app.notification.push_matrix_router import router as push_matrix_router
from app.notification.router import router as notification_router
from app.research.router import router as research_router
from app.risks.intelligence_router import router as intelligence_router
from app.risks.router import router as risks_router
from app.risks.workbench_router import router as workbench_router
from app.scheduler.health_router import router as monitoring_health_router
from app.signals.jobs import reconcile_interrupted_collection_jobs
from app.signals.router import router as signals_router
from app.suppliers.router import router as suppliers_router

app = FastAPI(
    title="供应商风险监控平台",
    version="0.1.0",
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)
app.include_router(suppliers_router)
app.include_router(signals_router)
app.include_router(ai_router)
app.include_router(risks_router)
app.include_router(agent_router)
app.include_router(source_agent_router)
app.include_router(workbench_router)
app.include_router(intelligence_router)
if RESEARCH_TRACK_ENABLED:
    app.include_router(research_router)
app.include_router(notification_router)
app.include_router(push_matrix_router)
app.include_router(market_router)
app.include_router(market_insight_router)
app.include_router(monitoring_health_router)
app.include_router(auth_router)


@app.on_event("startup")
def _bootstrap_admin_on_startup() -> None:
    # 仅当库内无用户且配置了引导变量时创建首位 platform_admin；否则为无操作。
    validate_auth_config()
    with SessionLocal() as session:
        ensure_bootstrap_admin(session)
    # 后台采集任务只存在于本进程线程池：重启后遗留的 queued/running 统一收尾，
    # 避免页面轮询永久停在“运行中”。
    reconcile_interrupted_collection_jobs()


def check_database() -> None:
    with engine.connect() as connection:
        connection.execute(text("SELECT 1"))


@app.get("/api/v1/system/health")
def health(response: Response) -> dict[str, str]:
    try:
        check_database()
    except Exception:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "degraded", "database": "unavailable"}
    return {"status": "ok", "database": "ok"}


static_dir = Path(__file__).resolve().parent / "static"
if static_dir.exists():
    assets_dir = static_dir / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

        candidate = (static_dir / path).resolve()
        if candidate.is_file() and static_dir in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(static_dir / "index.html")
