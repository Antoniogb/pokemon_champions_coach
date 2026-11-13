"""El bucle del agente, a mano. RF-10.

    pedir al modelo -> ¿quiere herramientas? -> ejecutarlas -> devolverle el
    resultado -> repetir -> cuando conteste texto, terminar

Y si se le pide salida estructurada, una vuelta más contra el esquema, con
reintentos **pasándole el error de validación** para que lo corrija.

Eso es todo lo que hace un framework de agentes. Escribirlo es el objetivo de
aprendizaje de RNF-13, y de paso deja los límites a la vista en vez de
escondidos en una librería:

* `max_iterations` — cuántas vueltas de herramientas como mucho. Sin esto, un
  modelo pequeño se queda pidiendo la misma herramienta para siempre.
* `max_json_retries` — cuántas veces se le deja corregir un JSON inválido.
* El *timeout* por petición vive en el backend.

Nada de esto lanza excepciones hacia arriba por culpa del modelo: un bucle que
se agota o un JSON que no valida son **resultados**, con su traza, no errores
de programa. Los errores de programa son que no haya modelo.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ValidationError

from champions_coach.agent.backend import ChatBackend, ChatResponse
from champions_coach.agent.tools import ToolError, ToolRegistry

MAX_ITERATIONS = 8
MAX_JSON_RETRIES = 3

StepKind = Literal["model", "tool", "tool_error", "schema_error", "limit"]

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class Step:
    """Una cosa que ha pasado. Es lo que enseña `--verbose` (RF-10)."""

    kind: StepKind
    name: str = ""
    detail: str = ""

    def line(self) -> str:
        """Una línea de traza.

        Los marcadores son **ASCII a propósito**. La consola de Windows usa
        cp1252 por defecto y `print` revienta con un `UnicodeEncodeError` al
        toparse con una flecha o una cruz: `--verbose` dejaría de funcionar
        justo en la máquina donde se va a usar esto.
        """
        if self.kind == "tool":
            return f"  -> {self.name}({self.detail})"
        if self.kind == "tool_error":
            return f"  !! {self.name}: {self.detail}"
        if self.kind == "schema_error":
            return f"  !! la salida no valida: {self.detail}"
        if self.kind == "limit":
            return f"  ** {self.detail}"
        return f"  .  {self.name} {self.detail}".rstrip()


@dataclass(frozen=True, slots=True)
class AgentLimits:
    """Los topes, juntos y con nombre."""

    max_iterations: int = MAX_ITERATIONS
    max_json_retries: int = MAX_JSON_RETRIES


@dataclass(slots=True)
class AgentResult:
    """Lo que devuelve una ejecución."""

    content: str = ""
    output: BaseModel | None = None
    steps: list[Step] = field(default_factory=list)
    iterations: int = 0
    stopped_by_limit: bool = False
    schema_failed: bool = False

    @property
    def ok(self) -> bool:
        return not self.stopped_by_limit and not self.schema_failed

    def trace(self) -> str:
        """La traza para `--verbose`."""
        return "\n".join(paso.line() for paso in self.steps)

    def tools_used(self) -> tuple[str, ...]:
        return tuple(p.name for p in self.steps if p.kind == "tool")


class Agent:
    """El bucle. No sabe de Pokémon: solo de mensajes y herramientas."""

    def __init__(
        self,
        backend: ChatBackend,
        registry: ToolRegistry | None = None,
        *,
        system_prompt: str = "",
        limits: AgentLimits | None = None,
    ) -> None:
        self.backend = backend
        self.registry = registry or ToolRegistry()
        self.system_prompt = system_prompt
        self.limits = limits or AgentLimits()

    def run(self, user_message: str, output_model: type[T] | None = None) -> AgentResult:
        """Una conversación de principio a fin."""
        mensajes: list[dict[str, Any]] = []
        if self.system_prompt:
            mensajes.append({"role": "system", "content": self.system_prompt})
        mensajes.append({"role": "user", "content": user_message})

        resultado = AgentResult()
        respuesta = self._tool_loop(mensajes, resultado)
        resultado.content = respuesta.content

        if output_model is not None:
            self._structured(mensajes, resultado, output_model)
        return resultado

    # --- Las dos mitades --------------------------------------------------

    def _tool_loop(self, mensajes: list[dict[str, Any]], resultado: AgentResult) -> ChatResponse:
        esquemas = self.registry.schemas() or None
        respuesta = ChatResponse()
        for vuelta in range(self.limits.max_iterations):
            resultado.iterations = vuelta + 1
            respuesta = self.backend.chat(mensajes, tools=esquemas)
            if not respuesta.wants_tools:
                resultado.steps.append(Step(kind="model", name=self.backend.name))
                return respuesta
            mensajes.append(
                {
                    "role": "assistant",
                    "content": respuesta.content,
                    "tool_calls": [
                        {"function": {"name": t.name, "arguments": t.arguments}}
                        for t in respuesta.tool_calls
                    ],
                }
            )
            for llamada in respuesta.tool_calls:
                mensajes.append(self._run_tool(llamada.name, llamada.arguments, resultado))
        resultado.stopped_by_limit = True
        resultado.steps.append(
            Step(
                kind="limit",
                detail=(
                    f"se han agotado las {self.limits.max_iterations} vueltas de "
                    "herramientas sin que el modelo diera una respuesta"
                ),
            )
        )
        return respuesta

    def _run_tool(
        self, nombre: str, argumentos: dict[str, Any], resultado: AgentResult
    ) -> dict[str, Any]:
        herramienta = self.registry.get(nombre)
        if herramienta is None:
            disponibles = ", ".join(self.registry.names()) or "ninguna"
            aviso = f"no existe la herramienta {nombre!r}. Disponibles: {disponibles}"
            resultado.steps.append(Step(kind="tool_error", name=nombre, detail=aviso))
            return {"role": "tool", "name": nombre, "content": aviso}
        try:
            salida = herramienta.invoke(argumentos)
        except ToolError as exc:
            resultado.steps.append(Step(kind="tool_error", name=nombre, detail=str(exc)))
            return {"role": "tool", "name": nombre, "content": str(exc)}
        resultado.steps.append(Step(kind="tool", name=nombre, detail=_resumen_args(argumentos)))
        return {"role": "tool", "name": nombre, "content": salida}

    def _structured(
        self, mensajes: list[dict[str, Any]], resultado: AgentResult, modelo: type[T]
    ) -> None:
        esquema = modelo.model_json_schema()
        mensajes.append(
            {
                "role": "user",
                "content": (
                    "Devuelve ahora la respuesta en JSON, siguiendo exactamente el "
                    "esquema indicado. Solo el JSON."
                ),
            }
        )
        for intento in range(self.limits.max_json_retries):
            respuesta = self.backend.chat(mensajes, schema=esquema)
            try:
                resultado.output = modelo.model_validate_json(respuesta.content)
            except (ValidationError, ValueError) as exc:
                detalle = str(exc).splitlines()[0]
                resultado.steps.append(Step(kind="schema_error", detail=detalle))
                mensajes.append({"role": "assistant", "content": respuesta.content})
                mensajes.append(
                    {
                        "role": "user",
                        "content": (
                            f"Ese JSON no valida: {exc}. Corrígelo y devuelve solo el "
                            "JSON corregido."
                        ),
                    }
                )
                continue
            resultado.content = respuesta.content
            resultado.steps.append(
                Step(
                    kind="model",
                    name=self.backend.name,
                    detail=f"JSON válido (intento {intento + 1})",
                )
            )
            return
        resultado.schema_failed = True
        resultado.steps.append(
            Step(
                kind="limit",
                detail=(
                    f"el modelo no ha dado un JSON válido en {self.limits.max_json_retries} "
                    "intentos"
                ),
            )
        )


def _resumen_args(argumentos: dict[str, Any]) -> str:
    try:
        texto = json.dumps(argumentos, ensure_ascii=False, default=str)
    except (TypeError, ValueError):  # pragma: no cover
        texto = str(argumentos)
    return texto if len(texto) <= 120 else texto[:117] + "..."
