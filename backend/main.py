from datetime import date
import logging
import os
from typing import Annotated, Any, BinaryIO
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware
from dotenv import load_dotenv
from psycopg2 import Error as PostgresError

from .auth import OIDCClient, OIDCSettings, require_user, session_user
from .service import consultas_services
from .service.folha_processos_services import BuscaAmbigua, buscar as buscar_pdf

load_dotenv()

FRONTEND_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "frontend"))
TEMPLATES_PATH = os.path.join(os.path.dirname(__file__), "templates")
router = APIRouter()
logger = logging.getLogger(__name__)


def create_app(
    settings: OIDCSettings | None = None,
    oidc_client: OIDCClient | None = None,
) -> FastAPI:
    settings = settings or OIDCSettings.from_env()
    application = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    application.state.oidc_settings = settings
    application.state.oidc_client = oidc_client or OIDCClient(settings)
    application.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie="fp_session",
        max_age=settings.session_max_age,
        same_site="lax",
        https_only=settings.cookie_secure,
    )
    application.mount(
        "/static", StaticFiles(directory=FRONTEND_PATH), name="frontend-static"
    )
    application.include_router(router)
    return application


@router.get("/healthz", include_in_schema=False)
async def healthz():
    return {"status": "ok"}


@router.get("/", include_in_schema=False)
async def index(request: Request):
    if request.app.state.oidc_settings.enabled and session_user(request) is None:
        return RedirectResponse("/login", status_code=302)
    return FileResponse(os.path.join(FRONTEND_PATH, "index.html"))


@router.get("/login", include_in_schema=False)
async def login(request: Request, return_to: str = Query(default="/")):
    if not request.app.state.oidc_settings.enabled:
        return RedirectResponse("/", status_code=302)
    return request.app.state.oidc_client.start_login(request, return_to)


@router.get("/auth/callback", include_in_schema=False)
async def auth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error:
        raise HTTPException(401, "Login cancelado ou recusado pelo provedor.")
    if not code or not state:
        raise HTTPException(400, "Resposta OIDC incompleta.")
    return_to = await request.app.state.oidc_client.finish_login(request, code, state)
    return RedirectResponse(return_to, status_code=302)


@router.get("/logout", include_in_schema=False)
async def logout(request: Request):
    if not request.app.state.oidc_settings.enabled:
        request.session.clear()
        return RedirectResponse("/", status_code=302)
    return request.app.state.oidc_client.logout_response(request)


@router.get("/api/me", include_in_schema=False)
async def current_user(user: dict[str, Any] = Depends(require_user)):
    return user


@router.get("/tempo-economizado", include_in_schema=False)
async def tempo_economizado(request: Request):
    try:
        await require_user(request)
    except HTTPException as exc:
        if exc.status_code == 401:
            return RedirectResponse("/login?return_to=/tempo-economizado", status_code=302)
        raise
    return FileResponse(
        os.path.join(TEMPLATES_PATH, "tempo-economizado.html"),
        headers={"Cache-Control": "no-store"},
    )


@router.get("/api/consultas/resumo", include_in_schema=False)
def resumo_consultas(
    response: Response,
    _user: dict[str, Any] = Depends(require_user),
    periodo: consultas_services.Periodo = consultas_services.Periodo.TRINTA_DIAS,
    data_inicio: date | None = None,
    data_fim: date | None = None,
):
    try:
        consultas_services.validar_datas(periodo, data_inicio, data_fim)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    try:
        resumo = consultas_services.resumir_consultas(periodo, data_inicio, data_fim)
    except PostgresError as exc:
        logger.exception("Falha ao consultar o resumo do painel.")
        raise HTTPException(503, "Resumo de consultas indisponível.") from exc
    response.headers["Cache-Control"] = "no-store"
    return resumo


class PDFResponse(StreamingResponse):
    def __init__(self, file: BinaryIO, filename: str):
        self.file = file
        encoded = quote(filename)
        disposition = (
            f'inline; filename="{filename}"' if filename == encoded
            else f"inline; filename*=utf-8''{encoded}"
        )
        super().__init__(
            iter(lambda: file.read(1024 * 1024), b""),
            media_type="application/pdf",
            headers={
                "Content-Disposition": disposition,
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self.file.close()


def _registrar_resultado(id_consulta: UUID | None, resultado: str) -> None:
    if id_consulta is None:
        return
    try:
        consultas_services.registrar_consulta(id_consulta, resultado)
    except PostgresError:
        logger.exception("Falha ao registrar a consulta no painel.")


@router.get("/buscar/{serial:path}", include_in_schema=False)
def buscar(
    serial: str,
    _user: dict[str, Any] = Depends(require_user),
    id_consulta: Annotated[UUID | None, Header(alias="X-Consulta-Id")] = None,
):
    try:
        resultado = buscar_pdf(serial)
    except BuscaAmbigua as exc:
        _registrar_resultado(id_consulta, "erro")
        raise HTTPException(
            409,
            "Este código identifica folhas diferentes como OP e serial. "
            "Informe a OF ou o código do produto.",
        ) from exc
    except PostgresError as exc:
        _registrar_resultado(id_consulta, "erro")
        logger.exception("Falha ao buscar a folha de processo.")
        raise HTTPException(500, "Erro ao buscar a folha de processo.") from exc

    if not resultado:
        _registrar_resultado(id_consulta, "nao_encontrada")
        raise HTTPException(
            status_code=404,
            detail="Essa folha de processo não está no sistema! Favor, informar Engenharia Industrial."
        )

    caminho_pdf = resultado["caminho"]

    try:
        file = open(caminho_pdf, "rb") if caminho_pdf else None
    except (FileNotFoundError, NotADirectoryError):
        file = None
    except OSError as exc:
        _registrar_resultado(id_consulta, "erro")
        raise HTTPException(500, "Erro ao ler o arquivo PDF.") from exc

    if file is None:
        _registrar_resultado(id_consulta, "nao_encontrada")
        raise HTTPException(
            status_code=404,
            detail="Arquivo PDF não encontrado no caminho informado."
        )

    try:
        _registrar_resultado(id_consulta, "localizada")
        return PDFResponse(file, os.path.basename(caminho_pdf))
    except BaseException:
        file.close()
        raise


app = create_app()
