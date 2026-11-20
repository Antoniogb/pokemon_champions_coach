"""Tests del estado de sesión y del modo conversacional (RF-16).

La conversación se prueba entera **sin terminal y sin modelo**: `handle`
devuelve texto y el backend es un guion. Por eso se puede comprobar el flujo
de confirmación, que con un modelo real sería casi imposible de fijar.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from champions_coach.agent.backend import ChatResponse, ToolCall
from champions_coach.chat import ChatSession
from champions_coach.config import load_config
from champions_coach.db import SqliteDex
from champions_coach.meta import MetaStats, Tier
from champions_coach.paste import parse_team
from champions_coach.report import Option, Problem, Severity, TeamReport
from champions_coach.session import MAX_MESSAGES, SessionState, classify

RAIZ = Path(__file__).resolve().parents[1]
DB = RAIZ / "data" / "champions.sqlite"

pytestmark = pytest.mark.skipif(
    not DB.is_file(), reason="no hay BD: genérala con `python -m champions_coach.ingest.pull`"
)

EQUIPO = """\
Garchomp @ Life Orb
Ability: Rough Skin
EVs: 32 Atk / 32 Spe / 2 HP
Jolly Nature
- Earthquake
- Dragon Claw
- Protect

Kingambit @ Chople Berry
Ability: Defiant
EVs: 32 HP / 32 Atk / 2 SpD
Adamant Nature
- Kowtow Cleave
- Sucker Punch
- Iron Head
- Protect"""


class Guion:
    """Backend de mentira: devuelve lo que se le ponga."""

    def __init__(self, respuestas: list[ChatResponse] | None = None) -> None:
        self.respuestas = list(respuestas or [])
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
        self.calls.append({"messages": list(messages), "tools": tools})
        if self.respuestas:
            return self.respuestas.pop(0)
        return ChatResponse(content="vale")


@pytest.fixture
def sesion() -> Iterator[tuple[ChatSession, Guion]]:
    config = load_config(RAIZ / "config.toml")
    regulacion = config.active_regulation()
    with SqliteDex(DB) as dex, MetaStats(DB) as stats:
        equipo = parse_team(EQUIPO, regulation=regulacion.id).team
        backend = Guion()
        yield (
            ChatSession(
                SessionState(team=equipo, regulation=regulacion), dex, stats, backend, top=8
            ),
            backend,
        )


# --- Clasificación de intención ------------------------------------------


@pytest.mark.parametrize(
    ("mensaje", "esperado"),
    [
        ("Explícame el problema 2", "explain"),
        ("explicame por que", "explain"),
        ("¿Por qué eso rompe la cobertura?", "explain"),
        ("Aplica la opción C", "apply"),
        ("aplícalo", "apply"),
        ("adelante", "apply"),
        ("¿y si meto Pelipper en vez de Kingambit?", "ask"),
        ("qué me falta", "ask"),
    ],
)
def test_classify(mensaje: str, esperado: str) -> None:
    assert classify(mensaje) == esperado


# --- Estado ---------------------------------------------------------------


def test_los_informes_se_recalculan_sobre_el_equipo_actual(
    sesion: tuple[ChatSession, Guion],
) -> None:
    """La decisión de RF-16: estado recalculado, no historial."""
    chat, _ = sesion
    assert chat.state.reports is not None
    antes = chat.state.reports
    chat.state.refresh(chat.dex, chat.stats, top=8)
    assert chat.state.reports is not antes


def test_el_historial_se_acota(sesion: tuple[ChatSession, Guion]) -> None:
    chat, _ = sesion
    for i in range(MAX_MESSAGES * 2):
        chat.state.remember("user", f"mensaje {i}")
    assert len(chat.state.history) <= MAX_MESSAGES
    assert chat.state.older


def test_lo_viejo_se_resume_en_temas(sesion: tuple[ChatSession, Guion]) -> None:
    chat, _ = sesion
    for i in range(MAX_MESSAGES + 3):
        chat.state.remember("user", f"pregunta numero {i}")
    resumen = chat.state.summary()
    assert "Antes hablamos de" in resumen
    assert "pregunta numero 0" in resumen


def test_sin_historial_no_hay_resumen(sesion: tuple[ChatSession, Guion]) -> None:
    chat, _ = sesion
    assert chat.state.summary() == ""


def test_el_contexto_lleva_los_informes(sesion: tuple[ChatSession, Guion]) -> None:
    chat, _ = sesion
    contexto = chat.state.context()
    assert "LEGALIDAD" in contexto
    assert "TIPOS" in contexto
    assert "garchomp" in contexto


# --- Órdenes --------------------------------------------------------------


def test_ayuda(sesion: tuple[ChatSession, Guion]) -> None:
    assert "/informe" in sesion[0].handle("/ayuda")


def test_equipo(sesion: tuple[ChatSession, Guion]) -> None:
    assert "garchomp" in sesion[0].handle("/equipo")


def test_informe(sesion: tuple[ChatSession, Guion]) -> None:
    salida = sesion[0].handle("/informe")
    assert "ROLES" in salida
    assert "META" in salida


def test_orden_desconocida(sesion: tuple[ChatSession, Guion]) -> None:
    assert "No conozco la orden" in sesion[0].handle("/inventada")


def test_mensaje_vacio(sesion: tuple[ChatSession, Guion]) -> None:
    assert sesion[0].handle("   ") == ""


# --- "Explícame el problema 2": sin herramientas --------------------------


def test_explicar_no_usa_herramientas(sesion: tuple[ChatSession, Guion]) -> None:
    """El criterio del requisito, comprobado sobre lo que recibe el modelo."""
    chat, backend = sesion
    chat.handle("Explícame el problema 2")
    assert backend.calls[-1]["tools"] is None


def test_preguntar_si_usa_herramientas(sesion: tuple[ChatSession, Guion]) -> None:
    chat, backend = sesion
    chat.handle("¿qué me falta?")
    nombres = {t["function"]["name"] for t in backend.calls[-1]["tools"]}
    assert "find_candidates" in nombres
    assert "check_change" in nombres, "con equipo cargado, check_change tiene que estar"


def test_al_explicar_se_le_pasa_el_ultimo_analisis(
    sesion: tuple[ChatSession, Guion],
) -> None:
    chat, backend = sesion
    chat.state.last_report = TeamReport(
        summary="resumen",
        problems=(
            Problem(
                title="Débil a Tierra",
                severity=Severity.ALTA,
                why="cuatro miembros",
                options=(
                    Option(change="Meter un Volador", tier=Tier.LOCKED, why="x"),
                    Option(change="Meter a Y", tier=Tier.FRINGE, why="y"),
                ),
            ),
        ),
    )
    chat.handle("Explícame el problema 1")
    contenido = backend.calls[-1]["messages"][-1]["content"]
    assert "Problema 1: Débil a Tierra" in contenido
    assert "A) Meter un Volador" in contenido


# --- "¿Y si meto X?": comprueba, no aplica --------------------------------


def test_comprobar_no_aplica(sesion: tuple[ChatSession, Guion]) -> None:
    """El criterio del requisito: `check_change`, sin aplicar."""
    chat, backend = sesion
    antes = chat.state.team.model_dump_json()
    backend.respuestas = [
        ChatResponse(
            tool_calls=(
                ToolCall(name="check_change", arguments={"member": 1, "species": "Pelipper"}),
            )
        ),
        ChatResponse(content="lo he mirado"),
    ]
    chat.handle("¿y si cambio el miembro 1 por Pelipper?")
    assert chat.state.team.model_dump_json() == antes, "no se puede tocar el equipo"
    assert chat.state.pending is not None, "pero sí queda propuesto"
    assert chat.state.pending[0].species == "Pelipper"


# --- "Aplica la opción C": confirmar, aplicar, re-analizar ----------------


def test_aplicar_sin_nada_propuesto(sesion: tuple[ChatSession, Guion]) -> None:
    assert "No hay ningún cambio propuesto" in sesion[0].handle("aplícalo")


def _proponer(chat: ChatSession, backend: Guion) -> None:
    backend.respuestas = [
        ChatResponse(
            tool_calls=(
                ToolCall(name="check_change", arguments={"member": 1, "species": "Pelipper"}),
            )
        ),
        ChatResponse(content="mirado"),
    ]
    chat.handle("¿y si cambio el miembro 1 por Pelipper?")


def test_aplicar_pide_confirmacion(sesion: tuple[ChatSession, Guion]) -> None:
    chat, backend = sesion
    _proponer(chat, backend)
    salida = chat.handle("aplícalo")
    assert "¿Lo aplico?" in salida
    assert chat.awaiting_confirmation
    assert chat.state.team.members[1].species == "kingambit", "todavía sin tocar"


def test_confirmar_aplica_y_reanaliza(sesion: tuple[ChatSession, Guion]) -> None:
    chat, backend = sesion
    _proponer(chat, backend)
    chat.handle("aplícalo")
    salida = chat.handle("sí")
    assert chat.state.team.members[1].species == "pelipper"
    assert chat.state.pending is None
    assert chat.state.reports is not None, "se ha vuelto a analizar"
    assert "Aplicado" in salida


def test_decir_que_no_lo_deja_como_estaba(sesion: tuple[ChatSession, Guion]) -> None:
    chat, backend = sesion
    _proponer(chat, backend)
    chat.handle("aplícalo")
    salida = chat.handle("no")
    assert chat.state.team.members[1].species == "kingambit"
    assert chat.state.pending is None
    assert "lo dejo como está" in salida


def test_una_respuesta_ambigua_no_toca_nada(sesion: tuple[ChatSession, Guion]) -> None:
    """Ante la duda, no se aplica: tocar el equipo es irreversible para el usuario."""
    chat, backend = sesion
    _proponer(chat, backend)
    chat.handle("aplícalo")
    salida = chat.handle("bueno no sé")
    assert chat.state.team.members[1].species == "kingambit"
    assert chat.state.pending is not None, "sigue pendiente"
    assert "no he tocado nada" in salida


def test_aplicar_tambien_por_orden(sesion: tuple[ChatSession, Guion]) -> None:
    chat, backend = sesion
    _proponer(chat, backend)
    assert "¿Lo aplico?" in chat.handle("/aplicar")


def test_al_aplicar_se_olvida_el_analisis_viejo(sesion: tuple[ChatSession, Guion]) -> None:
    """El análisis era de otro equipo: mantenerlo sería mentir."""
    chat, backend = sesion
    chat.state.last_report = TeamReport(summary="de antes")
    _proponer(chat, backend)
    chat.handle("aplícalo")
    chat.handle("sí")
    assert chat.state.last_report is None


def test_al_confirmar_la_especie_queda_con_su_id_y_su_set(
    sesion: tuple[ChatSession, Guion],
) -> None:
    """El fallo que destapó este test: aplicar sin la BD dejaba el equipo roto.

    Sin `dex`, la especie se quedaba como "Pelipper" en vez de `pelipper`, y
    sin `stats` se quedaba sin movimientos. Un equipo inservible, en silencio,
    justo al decir que sí.
    """
    chat, backend = sesion
    _proponer(chat, backend)
    chat.handle("aplícalo")
    chat.handle("sí")
    miembro = chat.state.team.members[1]
    assert miembro.species == "pelipper", "identificador, no el nombre tal cual"
    assert miembro.moves, "y con su set, no vacío"
    for movimiento in miembro.moves:
        assert chat.dex.learns("pelipper", movimiento) is True, movimiento


def test_un_cambio_ilegal_se_avisa_arriba_del_todo(
    sesion: tuple[ChatSession, Guion],
) -> None:
    """RF-15 dice "antes de nada", y eso significa arriba, no en el veredicto.

    Con el modelo real propuse un cambio ilegal, lo confirmé sin verlo y me
    quedé con un Pelipper con Piel Tosca y Ataque Aéreo.
    """
    chat, backend = sesion
    backend.respuestas = [
        ChatResponse(
            tool_calls=(
                ToolCall(
                    name="check_change",
                    arguments={
                        "member": 0,
                        "species": "pelipper",
                        "ability": "roughskin",
                        "add_moves": ["skyattack"],
                    },
                ),
            )
        ),
        ChatResponse(content="mirado"),
    ]
    chat.handle("¿y si cambio el miembro 0 por Pelipper con Piel Tosca?")
    assert chat.state.pending is not None
    assert chat.state.pending[1].makes_illegal

    salida = chat.handle("aplícalo")
    primera = salida.splitlines()[0]
    assert "ILEGAL" in primera, f"el aviso tiene que ir primero, no en: {primera!r}"
    assert "seguro" in salida.lower()


# --- Candidatos verificados en el contexto --------------------------------


def test_el_contexto_trae_candidatos_para_los_huecos(
    sesion: tuple[ChatSession, Guion],
) -> None:
    """Quitarle el motivo para inventar, no pedirle que no invente.

    Con `qwen3:8b`, pedírselo no funcionó ni una de tres veces: contestó sin
    llamar a ninguna herramienta y recomendó nueve Pokémon, siete de ellos
    ilegales.
    """
    chat, _ = sesion
    assert chat.state.reports is not None
    assert chat.state.reports.candidates, "hay roles sin cubrir: tiene que haber candidatos"
    contexto = chat.state.context()
    assert "CANDIDATOS VERIFICADOS" in contexto
    for lista in chat.state.reports.candidates:
        for candidato in lista.candidates:
            assert chat.dex.knows_species(candidato.species_id)
            assert candidato.name in contexto


def test_el_aviso_de_invencion_se_pega_a_la_respuesta(
    sesion: tuple[ChatSession, Guion],
) -> None:
    chat, backend = sesion
    backend.respuestas = [ChatResponse(content="Mete **Porygon2**, va genial.")]
    salida = chat.handle("¿qué meto?")
    assert "Porygon2" in salida
    assert "No existe en esta regulación" in salida
