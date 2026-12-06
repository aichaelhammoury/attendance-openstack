"""Erreurs au format RFC 7807 (application/problem+json), comme le demande le contrat T04."""

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

ERROR_BASE = "https://presence.ensa.local/errors/"


class ProblemError(Exception):
    """À lever dans une route : devient une réponse RFC 7807."""

    def __init__(
        self,
        status: int,
        title: str,
        detail: str | None = None,
        slug: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(title)
        self.status, self.title, self.detail = status, title, detail
        self.slug, self.headers = slug, headers


def problem_response(
    request: Request,
    status: int,
    title: str,
    detail: str | None = None,
    slug: str | None = None,
    errors: list[dict] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict = {
        "type": ERROR_BASE + (slug or str(status)),
        "title": title,
        "status": status,
        "instance": request.url.path,
    }
    if detail:
        body["detail"] = detail
    if errors:
        body["errors"] = errors
    return JSONResponse(body, status_code=status, media_type="application/problem+json", headers=headers)


def install_problem_handlers(app: FastAPI) -> None:
    """Toutes les erreurs du service sortent au format RFC 7807."""

    @app.exception_handler(ProblemError)
    async def _problem(request: Request, exc: ProblemError) -> JSONResponse:
        return problem_response(request, exc.status, exc.title, exc.detail, exc.slug, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI renvoie 422 par défaut ; le contrat T04 attend 400 pour une requête mal formée.
        errors = [
            {"field": ".".join(str(part) for part in err["loc"][1:]), "message": err["msg"]}
            for err in exc.errors()
        ]
        detail = "Le corps de la requête est incorrect."
        return problem_response(request, 400, "Requête invalide", detail, "bad-request", errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        # Garde les en-têtes (ex. « WWW-Authenticate: Bearer » sur un 401 du middleware)
        headers = getattr(exc, "headers", None)
        return problem_response(request, exc.status_code, str(exc.detail), headers=headers)
