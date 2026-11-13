"""Herramientas tipadas. Parte de RF-10.

Cada herramienta es un modelo Pydantic para los argumentos y una función que
los recibe ya validados. De ahí sale solo el esquema que se le pasa al LLM
(`model_json_schema()`), así que **la documentación que lee el modelo y la
validación que protege el código son el mismo sitio**: no se pueden
desincronizar.

Los errores de una herramienta **no rompen el bucle**: se le devuelven al
modelo como texto para que reaccione. Un argumento mal puesto es algo que el
modelo puede arreglar; una excepción que sube hasta arriba, no.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ValidationError


class ToolError(Exception):
    """Fallo al ejecutar una herramienta. Se le cuenta al modelo, no explota."""


@dataclass(frozen=True, slots=True)
class Tool:
    """Una herramienta que el modelo puede llamar."""

    name: str
    description: str
    args_model: type[BaseModel]
    run: Callable[[Any], Any]
    """Recibe una instancia de `args_model` y devuelve lo que sea serializable."""

    def schema(self) -> dict[str, Any]:
        """El esquema en el formato que esperan Ollama y compañía."""
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.args_model.model_json_schema(),
            },
        }

    def invoke(self, arguments: dict[str, Any]) -> str:
        """Valida los argumentos, ejecuta y devuelve el resultado como texto.

        Cualquier fallo sale como `ToolError` con un mensaje que el modelo
        pueda entender y corregir.
        """
        try:
            argumentos = self.args_model.model_validate(arguments)
        except ValidationError as exc:
            raise ToolError(
                f"los argumentos de {self.name} no son válidos: {_resumen_errores(exc)}"
            ) from exc
        try:
            resultado = self.run(argumentos)
        except ToolError:
            raise
        except Exception as exc:
            raise ToolError(f"{self.name} ha fallado: {exc}") from exc
        return _a_texto(resultado)


def _resumen_errores(exc: ValidationError) -> str:
    partes = []
    for error in exc.errors():
        sitio = ".".join(str(x) for x in error["loc"]) or "(raíz)"
        partes.append(f"{sitio}: {error['msg']}")
    return "; ".join(partes)


def _a_texto(resultado: Any) -> str:
    if isinstance(resultado, BaseModel):
        return resultado.model_dump_json(indent=None)
    if isinstance(resultado, str):
        return resultado
    return json.dumps(resultado, ensure_ascii=False, default=str)


class ToolRegistry:
    """Las herramientas disponibles en una conversación."""

    def __init__(self, tools: list[Tool] | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        for tool in tools or []:
            self.register(tool)

    def register(self, tool: Tool) -> None:
        if tool.name in self._tools:
            raise ValueError(f"ya hay una herramienta llamada {tool.name!r}")
        self._tools[tool.name] = tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> tuple[str, ...]:
        return tuple(self._tools)

    def schemas(self) -> list[dict[str, Any]]:
        return [tool.schema() for tool in self._tools.values()]

    def __len__(self) -> int:
        return len(self._tools)
