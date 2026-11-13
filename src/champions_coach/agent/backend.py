"""El contrato con el LLM. Parte de RF-10.

Todo lo que el bucle necesita saber de un modelo cabe aquí: mándale mensajes y
unas herramientas, y devuelve o texto o llamadas a herramientas.

Por eso cambiar de modelo —otro Ollama, o una API— es cambiar **configuración
y una clase**, no la lógica (RNF-06). El bucle de `loop.py` no sabe si por
debajo hay Ollama, Claude o un backend de mentira escrito para los tests.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class ToolCall:
    """Una llamada a herramienta pedida por el modelo."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    call_id: str = ""


@dataclass(frozen=True, slots=True)
class ChatResponse:
    """Lo que contesta el modelo: o texto, o llamadas a herramientas."""

    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()

    @property
    def wants_tools(self) -> bool:
        return bool(self.tool_calls)


class BackendError(RuntimeError):
    """El modelo no está disponible o ha contestado algo que no se entiende."""


class ChatBackend(Protocol):
    """Lo mínimo que tiene que saber hacer un modelo para este bucle."""

    @property
    def name(self) -> str:
        """Qué modelo es, para las trazas."""
        ...

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        schema: dict[str, Any] | None = None,
    ) -> ChatResponse:
        """Una vuelta de conversación.

        `tools` son los esquemas de las herramientas disponibles. `schema` es
        un JSON Schema al que la respuesta tiene que ceñirse (el `format=` de
        Ollama): se usa para la salida estructurada del final.
        """
        ...
