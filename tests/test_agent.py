"""Tests del bucle del agente (RF-10), con un backend guionizado.

No hace falta un modelo: el backend de mentira devuelve las respuestas que se
le pongan, en orden. Así se puede probar exactamente lo que cuesta probar con
un modelo de verdad — que pida una herramienta que no existe, que se quede en
bucle, que devuelva un JSON roto tres veces seguidas.
"""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import BaseModel, Field

from champions_coach.agent.backend import BackendError, ChatResponse, ToolCall
from champions_coach.agent.loop import Agent, AgentLimits
from champions_coach.agent.ollama import OllamaBackend, parse_response
from champions_coach.agent.tools import Tool, ToolError, ToolRegistry


class ScriptedBackend:
    """Devuelve respuestas de un guion y apunta lo que le han mandado."""

    def __init__(self, guion: list[ChatResponse]) -> None:
        self.guion = list(guion)
        self.calls: list[dict[str, Any]] = []

    @property
    def name(self) -> str:
        return "guion"

    def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        tools: list[dict[str, Any]] | None = None,
        schema: dict[str, Any] | None = None,
    ) -> ChatResponse:
        self.calls.append({"messages": list(messages), "tools": tools, "schema": schema})
        if not self.guion:
            return ChatResponse(content="(fin del guion)")
        return self.guion.pop(0)


# --- Herramientas de prueba ----------------------------------------------


class SumaArgs(BaseModel):
    a: int
    b: int = Field(default=0)


def suma(args: SumaArgs) -> str:
    return str(args.a + args.b)


def explota(args: SumaArgs) -> str:
    raise RuntimeError("se ha roto por dentro")


HERRAMIENTA = Tool(name="suma", description="Suma dos números", args_model=SumaArgs, run=suma)


def registro() -> ToolRegistry:
    return ToolRegistry([HERRAMIENTA])


# --- Registro y esquemas --------------------------------------------------


def test_el_esquema_sale_del_modelo_pydantic() -> None:
    esquema = HERRAMIENTA.schema()
    assert esquema["function"]["name"] == "suma"
    propiedades = esquema["function"]["parameters"]["properties"]
    assert set(propiedades) == {"a", "b"}
    assert esquema["function"]["parameters"]["required"] == ["a"]


def test_no_se_puede_registrar_dos_veces() -> None:
    reg = registro()
    with pytest.raises(ValueError, match="ya hay una herramienta"):
        reg.register(HERRAMIENTA)


def test_invoke_valida_los_argumentos() -> None:
    assert HERRAMIENTA.invoke({"a": 2, "b": 3}) == "5"


def test_argumentos_invalidos_dan_tool_error() -> None:
    with pytest.raises(ToolError, match="no son válidos"):
        HERRAMIENTA.invoke({"a": "hola"})


def test_una_herramienta_que_explota_se_envuelve() -> None:
    rota = Tool(name="rota", description="", args_model=SumaArgs, run=explota)
    with pytest.raises(ToolError, match="se ha roto por dentro"):
        rota.invoke({"a": 1})


# --- El bucle -------------------------------------------------------------


def test_respuesta_directa_sin_herramientas() -> None:
    backend = ScriptedBackend([ChatResponse(content="hola")])
    resultado = Agent(backend, registro()).run("qué tal")
    assert resultado.content == "hola"
    assert resultado.iterations == 1
    assert resultado.tools_used() == ()
    assert resultado.ok


def test_una_vuelta_de_herramienta() -> None:
    backend = ScriptedBackend(
        [
            ChatResponse(tool_calls=(ToolCall(name="suma", arguments={"a": 2, "b": 3}),)),
            ChatResponse(content="son 5"),
        ]
    )
    resultado = Agent(backend, registro()).run("cuánto es 2+3")
    assert resultado.content == "son 5"
    assert resultado.tools_used() == ("suma",)
    assert resultado.iterations == 2


def test_el_resultado_de_la_herramienta_llega_al_modelo() -> None:
    backend = ScriptedBackend(
        [
            ChatResponse(tool_calls=(ToolCall(name="suma", arguments={"a": 2, "b": 3}),)),
            ChatResponse(content="son 5"),
        ]
    )
    Agent(backend, registro()).run("cuánto es 2+3")
    segunda = backend.calls[1]["messages"]
    mensajes_tool = [m for m in segunda if m["role"] == "tool"]
    assert mensajes_tool[0]["content"] == "5"


def test_varias_herramientas_en_una_vuelta() -> None:
    backend = ScriptedBackend(
        [
            ChatResponse(
                tool_calls=(
                    ToolCall(name="suma", arguments={"a": 1}),
                    ToolCall(name="suma", arguments={"a": 10}),
                )
            ),
            ChatResponse(content="listo"),
        ]
    )
    resultado = Agent(backend, registro()).run("dos cosas")
    assert resultado.tools_used() == ("suma", "suma")


def test_una_herramienta_que_no_existe_no_rompe_el_bucle() -> None:
    """El modelo se inventa un nombre: se le dice cuáles hay y sigue."""
    backend = ScriptedBackend(
        [
            ChatResponse(tool_calls=(ToolCall(name="inventada", arguments={}),)),
            ChatResponse(content="vale, perdón"),
        ]
    )
    resultado = Agent(backend, registro()).run("usa algo")
    assert resultado.content == "vale, perdón"
    assert any(p.kind == "tool_error" for p in resultado.steps)
    contenido = backend.calls[1]["messages"][-1]["content"]
    assert "suma" in contenido, "hay que decirle qué herramientas tiene"


def test_un_error_de_argumentos_vuelve_al_modelo() -> None:
    backend = ScriptedBackend(
        [
            ChatResponse(tool_calls=(ToolCall(name="suma", arguments={"a": "x"}),)),
            ChatResponse(content="ya"),
        ]
    )
    resultado = Agent(backend, registro()).run("suma mal")
    assert any(p.kind == "tool_error" for p in resultado.steps)
    assert "no son válidos" in backend.calls[1]["messages"][-1]["content"]


def test_el_limite_de_vueltas_corta_el_bucle() -> None:
    """Un modelo que pide herramientas para siempre. Pasa, y hay que pararlo."""
    backend = ScriptedBackend(
        [ChatResponse(tool_calls=(ToolCall(name="suma", arguments={"a": 1}),))] * 50
    )
    resultado = Agent(backend, registro(), limits=AgentLimits(max_iterations=3)).run("bucle")
    assert resultado.stopped_by_limit
    assert not resultado.ok
    assert resultado.iterations == 3
    assert len(resultado.tools_used()) == 3


def test_las_herramientas_se_le_pasan_al_modelo() -> None:
    backend = ScriptedBackend([ChatResponse(content="ok")])
    Agent(backend, registro()).run("hola")
    assert backend.calls[0]["tools"][0]["function"]["name"] == "suma"


def test_sin_herramientas_no_se_manda_el_campo() -> None:
    backend = ScriptedBackend([ChatResponse(content="ok")])
    Agent(backend).run("hola")
    assert backend.calls[0]["tools"] is None


def test_el_system_prompt_va_el_primero() -> None:
    backend = ScriptedBackend([ChatResponse(content="ok")])
    Agent(backend, system_prompt="sé breve").run("hola")
    mensajes = backend.calls[0]["messages"]
    assert mensajes[0] == {"role": "system", "content": "sé breve"}
    assert mensajes[1]["role"] == "user"


# --- Salida estructurada --------------------------------------------------


class Respuesta(BaseModel):
    resumen: str
    puntuacion: int


def test_salida_estructurada() -> None:
    backend = ScriptedBackend(
        [
            ChatResponse(content="te cuento"),
            ChatResponse(content='{"resumen": "bien", "puntuacion": 7}'),
        ]
    )
    resultado = Agent(backend, registro()).run("analiza", output_model=Respuesta)
    assert isinstance(resultado.output, Respuesta)
    assert resultado.output.puntuacion == 7
    assert resultado.ok


def test_el_esquema_se_le_pasa_al_modelo() -> None:
    backend = ScriptedBackend(
        [ChatResponse(content="x"), ChatResponse(content='{"resumen": "a", "puntuacion": 1}')]
    )
    Agent(backend).run("algo", output_model=Respuesta)
    esquema = backend.calls[-1]["schema"]
    assert set(esquema["properties"]) == {"resumen", "puntuacion"}


def test_un_json_roto_se_reintenta_con_el_error_delante() -> None:
    backend = ScriptedBackend(
        [
            ChatResponse(content="te cuento"),
            ChatResponse(content="{esto no es json"),
            ChatResponse(content='{"resumen": "bien", "puntuacion": 7}'),
        ]
    )
    resultado = Agent(backend, registro()).run("analiza", output_model=Respuesta)
    assert resultado.ok
    assert resultado.output is not None
    assert any(p.kind == "schema_error" for p in resultado.steps)
    reintento = backend.calls[-1]["messages"][-1]["content"]
    assert "no valida" in reintento, "al modelo hay que darle el error, no repetir la orden"


def test_un_json_que_falta_un_campo_tambien_se_reintenta() -> None:
    backend = ScriptedBackend(
        [
            ChatResponse(content="x"),
            ChatResponse(content='{"resumen": "falta la nota"}'),
            ChatResponse(content='{"resumen": "ya", "puntuacion": 3}'),
        ]
    )
    resultado = Agent(backend).run("algo", output_model=Respuesta)
    assert resultado.ok
    assert resultado.output is not None


def test_se_rinde_tras_los_reintentos() -> None:
    backend = ScriptedBackend([ChatResponse(content="x"), *[ChatResponse(content="{roto")] * 10])
    resultado = Agent(backend, limits=AgentLimits(max_json_retries=2)).run(
        "algo", output_model=Respuesta
    )
    assert resultado.schema_failed
    assert not resultado.ok
    assert resultado.output is None
    assert sum(1 for p in resultado.steps if p.kind == "schema_error") == 2


# --- Traza (el `--verbose` de RF-10) --------------------------------------


def test_la_traza_dice_que_herramientas_y_con_que_argumentos() -> None:
    backend = ScriptedBackend(
        [
            ChatResponse(tool_calls=(ToolCall(name="suma", arguments={"a": 2, "b": 3}),)),
            ChatResponse(content="son 5"),
        ]
    )
    traza = Agent(backend, registro()).run("cuánto es").trace()
    assert "suma" in traza
    assert '"a": 2' in traza


# --- Parseo de la respuesta de Ollama -------------------------------------


def test_parse_texto() -> None:
    assert parse_response({"message": {"content": "hola"}}).content == "hola"


def test_parse_tool_call() -> None:
    crudo = {
        "message": {
            "content": "",
            "tool_calls": [{"function": {"name": "suma", "arguments": {"a": 1}}}],
        }
    }
    respuesta = parse_response(crudo)
    assert respuesta.wants_tools
    assert respuesta.tool_calls[0].name == "suma"
    assert respuesta.tool_calls[0].arguments == {"a": 1}


def test_parse_argumentos_como_cadena() -> None:
    """Algunos modelos mandan los argumentos como JSON en una cadena."""
    crudo = {"message": {"tool_calls": [{"function": {"name": "suma", "arguments": '{"a": 1}'}}]}}
    assert parse_response(crudo).tool_calls[0].arguments == {"a": 1}


def test_parse_argumentos_ilegibles_no_explotan() -> None:
    crudo = {"message": {"tool_calls": [{"function": {"name": "suma", "arguments": "{{{"}}]}}
    assert parse_response(crudo).tool_calls[0].arguments == {}


def test_parse_error_de_ollama() -> None:
    with pytest.raises(BackendError, match="ha devuelto un error"):
        parse_response({"error": "model not found"})


def test_parse_respuesta_rara() -> None:
    with pytest.raises(BackendError, match="no trae `message`"):
        parse_response({"algo": "otro"})


def test_ollama_sin_servidor_da_un_error_que_se_entiende() -> None:
    """Puerto cerrado a propósito: el mensaje tiene que decir qué hacer."""
    backend = OllamaBackend(host="http://localhost:1", timeout=2.0)
    assert not backend.available()
    with pytest.raises(BackendError, match="no hay Ollama"):
        backend.chat([{"role": "user", "content": "hola"}])


def test_el_nombre_del_backend_incluye_el_modelo() -> None:
    assert OllamaBackend(model="qwen3:8b").name == "ollama:qwen3:8b"


def test_la_traza_es_ascii() -> None:
    """La consola de Windows es cp1252: una flecha en la traza rompe --verbose."""
    backend = ScriptedBackend(
        [
            ChatResponse(tool_calls=(ToolCall(name="suma", arguments={"a": 1}),)),
            ChatResponse(tool_calls=(ToolCall(name="nope", arguments={}),)),
            ChatResponse(content="ya"),
        ]
    )
    resultado = Agent(backend, registro(), limits=AgentLimits(max_iterations=2)).run("x")
    traza = resultado.trace()
    assert traza
    traza.encode("cp1252")  # no debe lanzar
