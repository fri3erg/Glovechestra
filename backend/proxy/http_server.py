"""http side of the telemetry: POST /samples and /metrics on port 8080."""

from fastapi import FastAPI, Request, Response
from fastapi.responses import PlainTextResponse

from backend.common.contract import ContractError
from backend.proxy.service import Proxy


def wire_size(request: Request, body: bytes) -> int:
    """bytes of the http request as sent: request line + headers + blank line + body.
    this is what makes http heavier than coap, so the comparison must count it."""
    line = f"{request.method} {request.url.path} HTTP/{request.scope.get('http_version', '1.1')}\r\n"
    headers = sum(len(k) + len(v) + 4 for k, v in request.scope["headers"])  # "k: v\r\n"
    return len(line) + headers + 2 + len(body)


def make_app(proxy: Proxy) -> FastAPI:
    app = FastAPI(title="glovechestra proxy")

    async def receive(kind: str, request: Request) -> Response:
        body = await request.body()
        try:
            proxy.on_telemetry(kind, body, protocol="http", wire_bytes=wire_size(request, body))
        except ContractError as e:
            return PlainTextResponse(str(e), status_code=400)
        return Response(status_code=204)

    @app.post("/samples")
    async def samples(request: Request) -> Response:
        return await receive("samples", request)

    @app.post("/metrics")
    async def metrics(request: Request) -> Response:
        return await receive("metrics", request)

    return app
