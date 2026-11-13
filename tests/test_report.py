"""Tests del informe del agente y su render (RF-11)."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from champions_coach.meta import Tier
from champions_coach.render import render_markdown
from champions_coach.report import Option, Problem, SetAdjustment, Severity, TeamReport


def opcion(cambio: str, tier: Tier = Tier.LOCKED, tradeoff: str = "") -> Option:
    return Option(change=cambio, tier=tier, why="porque sí, con datos", tradeoff=tradeoff)


def problema(
    titulo: str = "Débil a Tierra",
    severity: Severity = Severity.ALTA,
    opciones: tuple[Option, ...] | None = None,
) -> Problem:
    return Problem(
        title=titulo,
        severity=severity,
        why="cuatro miembros lo reciben súper eficaz",
        options=opciones or (opcion("Meter un Volador"), opcion("Meter a X", Tier.FRINGE)),
    )


INFORME = TeamReport(
    summary="Equipo ofensivo con un agujero grande.",
    strengths=("Mucho Fake Out",),
    problems=(problema(), problema("Sin control de velocidad", Severity.MEDIA)),
    set_adjustments=(
        SetAdjustment(member="garchomp", change="Cambia Garra Dragón por Tajo Umbrío", why="x"),
    ),
    unavailable=("no hay lista de objetos de la regulación",),
)


# --- Las reglas se validan, no se piden ----------------------------------


def test_un_problema_necesita_al_menos_una_opcion_poco_comun() -> None:
    """La regla del diseño: 2-3 opciones, al menos una fringe."""
    with pytest.raises(ValidationError, match="poco común"):
        problema(opciones=(opcion("A"), opcion("B")))


def test_una_sola_opcion_no_vale() -> None:
    with pytest.raises(ValidationError, match="entre 2 y 3"):
        problema(opciones=(opcion("A", Tier.FRINGE),))


def test_cuatro_opciones_tampoco() -> None:
    with pytest.raises(ValidationError, match="entre 2 y 3"):
        problema(
            opciones=(
                opcion("A"),
                opcion("B"),
                opcion("C"),
                opcion("D", Tier.FRINGE),
            )
        )


def test_no_se_repite_la_misma_opcion() -> None:
    with pytest.raises(ValidationError, match="repite"):
        problema(opciones=(opcion("Meter un Volador"), opcion("meter un volador", Tier.FRINGE)))


def test_los_problemas_van_de_mas_grave_a_menos() -> None:
    with pytest.raises(ValidationError, match="más grave a menos"):
        TeamReport(
            summary="x",
            problems=(problema("Leve", Severity.BAJA), problema("Grave", Severity.ALTA)),
        )


def test_un_informe_valido_pasa() -> None:
    assert INFORME.problems[0].severity is Severity.ALTA
    assert len(INFORME.fringe_options) == 2


def test_se_valida_desde_json() -> None:
    """Es como llega de verdad: texto del modelo."""
    crudo = INFORME.model_dump_json()
    assert TeamReport.model_validate_json(crudo) == INFORME


def test_un_json_que_incumple_la_regla_se_rechaza() -> None:
    crudo = json.loads(INFORME.model_dump_json())
    for opt in crudo["problems"][0]["options"]:
        opt["tier"] = "locked"
    with pytest.raises(ValidationError, match="poco común"):
        TeamReport.model_validate_json(json.dumps(crudo))


# --- El esquema que ve el modelo -----------------------------------------


def test_el_esquema_describe_los_campos() -> None:
    """El LLM solo tiene el esquema: los `description` son su documentación."""
    esquema = TeamReport.model_json_schema()
    assert esquema["properties"]["summary"]["description"]
    assert esquema["properties"]["unavailable"]["description"]


def test_el_esquema_restringe_los_tiers() -> None:
    esquema = TeamReport.model_json_schema()
    tiers = esquema["$defs"]["Tier"]["enum"]
    assert set(tiers) == {"locked", "contested", "fringe"}


# --- Render ---------------------------------------------------------------


def test_el_markdown_tiene_las_secciones_del_diseno() -> None:
    markdown = render_markdown(INFORME)
    for seccion in (
        "## Resumen",
        "## Puntos fuertes",
        "## Problemas detectados",
        "## Ajustes de sets",
        "## Datos no disponibles",
    ):
        assert seccion in markdown


def test_los_problemas_van_numerados() -> None:
    markdown = render_markdown(INFORME)
    assert "### 1. Débil a Tierra" in markdown
    assert "### 2. Sin control de velocidad" in markdown


def test_las_opciones_llevan_letra_y_etiqueta() -> None:
    markdown = render_markdown(INFORME)
    assert "**A)** Meter un Volador" in markdown
    assert "poco común" in markdown


ANDAMIAJE = """
    Resumen Puntos fuertes Problemas detectados Gravedad Opciones
    Ajustes de sets Datos no disponibles A cambio
    alta media baja estándar repartido poco común
    Nada todo lo que se afirma arriba está comprobado
    A B C 1 2 3
"""
"""Lo único que el render puede poner de su parte: encabezados y etiquetas."""


def _palabras(texto: str) -> set[str]:
    limpio = "".join(c if c.isalnum() or c.isspace() else " " for c in texto)
    return {p.lower() for p in limpio.split() if p}


def _todas_las_cadenas(valor: object) -> list[str]:
    """Todas las cadenas del informe, a cualquier profundidad."""
    if isinstance(valor, str):
        return [valor]
    if isinstance(valor, dict):
        return [s for v in valor.values() for s in _todas_las_cadenas(v)]
    if isinstance(valor, list | tuple):
        return [s for v in valor for s in _todas_las_cadenas(v)]
    return []


def test_el_render_no_anade_informacion() -> None:
    """RF-11: el markdown no puede decir nada que no esté en el JSON.

    Se comprueba por palabras: cada palabra del markdown tiene que venir del
    informe o del andamiaje fijo. Si alguien mete en el render un "parece
    que" o un consejo de cosecha propia, este test lo caza.
    """
    markdown = render_markdown(INFORME)
    del_informe = _palabras(" ".join(_todas_las_cadenas(INFORME.model_dump(mode="json"))))
    sobrantes = _palabras(markdown) - del_informe - _palabras(ANDAMIAJE)
    assert not sobrantes, f"el render se ha inventado palabras: {sorted(sobrantes)}"


def test_el_test_anterior_caza_un_render_mentiroso() -> None:
    """Comprobación del comprobador: si el render inventa, tiene que saltar."""
    markdown = render_markdown(INFORME) + "\nY yo que tú metería un Landorus."
    del_informe = _palabras(" ".join(_todas_las_cadenas(INFORME.model_dump(mode="json"))))
    sobrantes = _palabras(markdown) - del_informe - _palabras(ANDAMIAJE)
    assert "landorus" in sobrantes


def test_sin_datos_no_disponibles_se_dice_explicitamente() -> None:
    informe = TeamReport(summary="todo bien")
    assert "todo lo que se afirma arriba está comprobado" in render_markdown(informe)


def test_un_informe_minimo_se_renderiza() -> None:
    markdown = render_markdown(TeamReport(summary="corto"))
    assert markdown.startswith("## Resumen")
    assert "## Problemas" not in markdown


def test_no_valen_todas_las_opciones_poco_comunes() -> None:
    """El hueco que qwen3:8b encontró: marcarlo todo 'fringe' y cumplir.

    La regla del diseño es "al menos una NO típica", lo que da por hecho que
    las demás sí lo son.
    """
    with pytest.raises(ValidationError, match="TODAS las opciones"):
        problema(
            opciones=(
                opcion("Meter a X", Tier.FRINGE),
                opcion("Meter a Y", Tier.FRINGE),
            )
        )


def test_una_habitual_y_una_rara_si_vale() -> None:
    assert problema(opciones=(opcion("Lo normal", Tier.LOCKED), opcion("Lo raro", Tier.FRINGE)))


def test_contested_cuenta_como_habitual() -> None:
    assert problema(
        opciones=(opcion("Lo repartido", Tier.CONTESTED), opcion("Lo raro", Tier.FRINGE))
    )
