"""Hablar con la app sin que haya servidor.

Dentro del navegador (Pyodide) no hay uvicorn ni sockets, pero la app de
FastAPI sigue siendo una aplicación ASGI: una función que recibe un `scope`,
un `receive` y un `send`. Aquí se la llama a mano.

Lo que se gana es que **no hay una segunda implementación**. La página
estática ejecuta `api.py` tal cual, con sus rutas, su validación y sus
modelos. Si un cálculo cambia, cambia en los dos sitios porque solo hay uno.

Por eso los endpoints son `async def`: ver el comentario en `api.py`.
"""

from __future__ import annotations

import json
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

from champions_coach.config import load_config
from champions_coach.web.api import get_app

__all__ = ["Navegador"]


class Navegador:
    """La app montada una vez, lista para recibir peticiones."""

    def __init__(self, config: Path | str = "config.toml") -> None:
        self._app = get_app(load_config(Path(config)))

    async def pedir(
        self, metodo: str, ruta: str, cuerpo: str | None = None
    ) -> tuple[int, str]:
        """Una petición HTTP sin HTTP. Devuelve `(estado, cuerpo)`.

        `ruta` va completa, con su query si la lleva: `/api/dex?top=12`.
        `cuerpo` es el JSON ya serializado, tal cual lo mandaría `fetch`.
        """
        datos = (cuerpo or "").encode("utf-8")
        camino, _, query = ruta.partition("?")
        scope: dict[str, Any] = {
            "type": "http",
            "asgi": {"version": "3.0", "spec_version": "2.3"},
            "http_version": "1.1",
            "method": metodo.upper(),
            "scheme": "http",
            "path": camino,
            "raw_path": camino.encode("utf-8"),
            "query_string": query.encode("utf-8"),
            "root_path": "",
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(datos)).encode("ascii")),
            ],
            "client": ("127.0.0.1", 0),
            "server": ("localhost", 80),
        }

        estado = 500
        trozos: list[bytes] = []
        entregado = False

        async def receive() -> dict[str, Any]:
            nonlocal entregado
            if not entregado:
                entregado = True
                return {"type": "http.request", "body": datos, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(mensaje: MutableMapping[str, Any]) -> None:
            nonlocal estado
            if mensaje["type"] == "http.response.start":
                estado = int(mensaje["status"])
            elif mensaje["type"] == "http.response.body":
                trozos.append(mensaje.get("body", b""))

        await self._app(scope, receive, send)
        return estado, b"".join(trozos).decode("utf-8")

    async def pedir_json(
        self, metodo: str, ruta: str, cuerpo: str | None = None
    ) -> tuple[int, Any]:
        """Lo mismo, pero con el cuerpo ya parseado. Para los tests."""
        estado, texto = await self.pedir(metodo, ruta, cuerpo)
        return estado, json.loads(texto) if texto else None
