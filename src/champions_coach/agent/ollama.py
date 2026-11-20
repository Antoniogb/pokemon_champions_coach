"""Backend contra un Ollama local. RF-10.

Habla con `POST /api/chat`, que acepta `tools` (esquemas de herramientas) y
`format` (un JSON Schema al que ceñir la respuesta). Sin dependencias: basta
`urllib`, porque es una petición a localhost.

> [!warning] Esto **no se ha probado contra un Ollama de verdad**
> En esta máquina no hay Ollama instalado. El bucle, el registro de
> herramientas y los reintentos están probados con un backend guionizado, y
> el parseo de la respuesta de Ollama también, pero **nadie ha visto todavía a
> un modelo de 8B usar estas herramientas**. Eso es lo siguiente, y es donde
> van a aparecer los problemas de verdad: modelos pequeños que inventan
> nombres de herramienta, que piden la misma en bucle o que devuelven JSON
> con comentarios.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Final

from champions_coach.agent.backend import BackendError, ChatResponse, ToolCall

DEFAULT_HOST: Final = "http://localhost:11434"
DEFAULT_MODEL: Final = "qwen3:8b"
DEFAULT_TIMEOUT: Final = 120.0
"""Un 8B en CPU/GPU modesta tarda. 120 s es un tope, no una expectativa."""


@dataclass(slots=True)
class OllamaBackend:
    """Un modelo servido por Ollama en la propia máquina."""

    model: str = DEFAULT_MODEL
    host: str = DEFAULT_HOST
    timeout: float = DEFAULT_TIMEOUT
    options: dict[str, Any] = field(default_factory=lambda: {"temperature": 0.0, "seed": 0})
    """Opciones de Ollama (`temperature`, `num_ctx`...).

    Temperatura **0 por defecto**: la misma pregunta sobre el mismo equipo
    tiene que dar la misma respuesta. Con la temperatura de serie, dos
    ejecuciones seguidas daban consejos distintos, y uno de ellos era malo:
    eso no es variedad, es una tirada de dados sobre tu equipo.
    """

    think: bool | None = None
    """Razonamiento en voz alta de los modelos que lo traen (qwen3 y similares).

    `None` deja el comportamiento por defecto del modelo. **Para este bucle
    interesa `False`**: con `qwen3:8b`, una pregunta que encadena dos
    herramientas pasó de responder a tardar más de 10 minutos, porque el
    modelo escribe páginas de razonamiento antes de cada llamada. Aquí el
    razonamiento que importa ya lo ha hecho el código: el modelo solo tiene
    que elegir herramienta y redactar.
    """

    @property
    def name(self) -> str:
        return f"ollama:{self.model}"

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        schema: dict[str, Any] | None = None,
    ) -> ChatResponse:
        cuerpo: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "stream": False,
        }
        if tools:
            cuerpo["tools"] = tools
        if schema is not None:
            cuerpo["format"] = schema
        if self.options:
            cuerpo["options"] = self.options
        if self.think is not None:
            cuerpo["think"] = self.think

        crudo = self._post("/api/chat", cuerpo)
        return parse_response(crudo)

    def available(self) -> bool:
        """¿Hay un Ollama escuchando? Para avisar antes de empezar."""
        try:
            self._get("/api/tags")
        except BackendError:
            return False
        return True

    def models(self) -> list[str]:
        datos = self._get("/api/tags")
        modelos = datos.get("models") if isinstance(datos, dict) else None
        if not isinstance(modelos, list):
            return []
        return [str(m.get("name", "")) for m in modelos if isinstance(m, dict)]

    # --- HTTP -------------------------------------------------------------

    def _post(self, ruta: str, cuerpo: dict[str, Any]) -> Any:
        peticion = urllib.request.Request(
            f"{self.host}{ruta}",
            data=json.dumps(cuerpo).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        return self._send(peticion)

    def _get(self, ruta: str) -> Any:
        return self._send(urllib.request.Request(f"{self.host}{ruta}"))

    def _send(self, peticion: urllib.request.Request) -> Any:
        try:
            with urllib.request.urlopen(peticion, timeout=self.timeout) as respuesta:
                return json.loads(respuesta.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise BackendError(
                f"Ollama respondió {exc.code}: {exc.read().decode('utf-8', 'replace')[:300]}"
            ) from exc
        except urllib.error.URLError as exc:
            raise BackendError(
                f"no hay Ollama en {self.host} ({exc.reason}). "
                "Arráncalo con `ollama serve` o instálalo."
            ) from exc
        except TimeoutError as exc:
            raise BackendError(f"Ollama no ha contestado en {self.timeout:.0f} s") from exc
        except json.JSONDecodeError as exc:
            raise BackendError(f"Ollama ha devuelto algo que no es JSON: {exc}") from exc


def parse_response(crudo: Any) -> ChatResponse:
    """Convierte la respuesta de `/api/chat` en un `ChatResponse`.

    Está aparte para poder probarla sin Ollama delante.

    >>> parse_response({"message": {"content": "hola"}}).content
    'hola'
    >>> r = parse_response({"message": {"tool_calls": [
    ...     {"function": {"name": "f", "arguments": {"x": 1}}}]}})
    >>> r.tool_calls[0].name, r.tool_calls[0].arguments
    ('f', {'x': 1})
    """
    if not isinstance(crudo, dict):
        raise BackendError(f"respuesta inesperada de Ollama: {type(crudo).__name__}")
    if "error" in crudo:
        raise BackendError(f"Ollama ha devuelto un error: {crudo['error']}")
    mensaje = crudo.get("message")
    if not isinstance(mensaje, dict):
        raise BackendError("la respuesta de Ollama no trae `message`")

    llamadas: list[ToolCall] = []
    for bruta in mensaje.get("tool_calls") or []:
        if not isinstance(bruta, dict):
            continue
        funcion = bruta.get("function")
        if not isinstance(funcion, dict) or not funcion.get("name"):
            continue
        llamadas.append(
            ToolCall(
                name=str(funcion["name"]),
                arguments=_argumentos(funcion.get("arguments")),
                call_id=str(bruta.get("id") or ""),
            )
        )
    return ChatResponse(content=str(mensaje.get("content") or ""), tool_calls=tuple(llamadas))


def _argumentos(brutos: Any) -> dict[str, Any]:
    """Ollama manda un objeto, pero algunos modelos sueltan una cadena JSON."""
    if isinstance(brutos, dict):
        return brutos
    if isinstance(brutos, str):
        try:
            cargado = json.loads(brutos)
        except json.JSONDecodeError:
            return {}
        return cargado if isinstance(cargado, dict) else {}
    return {}
