"""Tests de la calculadora de daño (RF-18).

> [!tip] Los números de `test_contra_vgc_multicalc` no me los he inventado
> Están sacados **uno a uno de VGC Multi Calc el 21-11-2026**, que soporta
> Champions, poniendo allí exactamente el mismo escenario y copiando su
> resultado. Es la única comprobación que vale para esto: la fórmula se puede
> implementar mal de maneras que parecen razonables, y un test que yo me
> invente la confirmaría igual de contento.
>
> Si alguno de estos empieza a fallar, lo que ha cambiado es nuestra cadena
> de multiplicadores, no el test.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from champions_coach.damage import (
    Campo,
    Combatiente,
    DamageResult,
    a_escala,
    calculate,
    encadena,
    poke_round,
)
from champions_coach.db import SqliteDex
from champions_coach.models import PokemonSet, StatTable

RAIZ = Path(__file__).resolve().parents[1]
DB = RAIZ / "data" / "champions.sqlite"

pytestmark = pytest.mark.skipif(
    not DB.is_file(), reason="no hay BD: genérala con `python -m champions_coach.ingest.pull`"
)


@pytest.fixture(scope="module")
def dex() -> Iterator[SqliteDex]:
    with SqliteDex(DB) as d:
        yield d


Ajustes = dict[str, object]
"""Lo que lleva un `PokemonSet` en estos tests: especie, naturaleza, objeto..."""


def monta(dex: SqliteDex, **ajustes: object) -> Combatiente:
    species = str(ajustes.pop("species"))
    sp = ajustes.pop("sp", None)
    conjunto = PokemonSet(
        species=species,
        sp=StatTable.model_validate(sp) if sp else StatTable(),
        **ajustes,
    )
    especie = dex.get_species(species)
    assert especie is not None
    return Combatiente(set=conjunto, species=especie)


# --- Aritmética del juego -------------------------------------------------


def test_el_redondeo_es_a_la_mitad_hacia_abajo() -> None:
    """No es el redondeo normal: 2.5 baja a 2, no sube a 3."""
    assert poke_round(2.5) == 2
    assert poke_round(2.51) == 3
    assert poke_round(3.5) == 3


def test_encadenar_multiplicadores_no_es_multiplicarlos() -> None:
    """Por esto se trabaja en 4096-avos y no en decimales.

    Encadenar x1.3 y x1.5 como hace el juego no da lo mismo que multiplicar
    1.3 * 1.5 en coma flotante, y la diferencia es un punto de daño, que es
    justo lo que decide si algo aguanta el golpe.
    """
    cadena = encadena(a_escala(1.3), a_escala(1.5))
    assert cadena == 7988  # 1.3 * 1.5 encadenado como el juego
    assert cadena != a_escala(1.3 * 1.5)


# --- Contraste contra una calculadora que sí soporta Champions ------------

CASOS = [
    pytest.param(
        dict(species="garchomp", nature="serious", item="choicescarf", ability="roughskin"),
        dict(species="dragonite", nature="modest", ability="multiscale", sp={"hp": 2}),
        "dragonclaw",
        {},
        (58, 70),
        id="base + STAB + supereficaz + Multiescamas",
    ),
    pytest.param(
        dict(species="dragonite", nature="modest", ability="multiscale", sp={"spa": 32}),
        dict(species="garchomp", nature="serious", item="choicescarf", ability="roughskin"),
        "hurricane",
        {},
        (99, 117),
        id="especial con naturaleza subida",
    ),
    pytest.param(
        dict(species="dragonite", nature="modest", ability="multiscale", sp={"spa": 32}),
        dict(species="garchomp", nature="serious", item="choicescarf", ability="roughskin"),
        "hurricane",
        {"critico": True},
        (148, 175),
        id="crítico",
    ),
    pytest.param(
        dict(species="dragonite", nature="modest", ability="multiscale", sp={"spa": 32}),
        dict(species="garchomp", nature="serious", item="choicescarf", ability="roughskin"),
        "hurricane",
        {"pantalla": "lightscreen"},
        (66, 78),
        id="Pantalla Luz en dobles (x0.667, no x0.5)",
    ),
    pytest.param(
        dict(species="garchomp", nature="serious", item="choicescarf", ability="roughskin"),
        dict(species="dragonite", nature="modest", ability="multiscale", sp={"hp": 2}),
        "rockslide",
        {},
        (28, 34),
        id="movimiento que reparte: x0.75",
    ),
]


@pytest.mark.parametrize("set_at, set_df, movimiento, opciones, esperado", CASOS)
def test_contra_vgc_multicalc(
    dex: SqliteDex,
    set_at: dict[str, object],
    set_df: dict[str, object],
    movimiento: str,
    opciones: dict[str, object],
    esperado: tuple[int, int],
) -> None:
    critico = bool(opciones.pop("critico", False))
    campo = Campo(dobles=True, **opciones)  # type: ignore[arg-type]
    mov = dex.get_move(movimiento)
    assert mov is not None
    r = calculate(monta(dex, **set_at), monta(dex, **set_df), mov, campo, critico=critico)
    assert (r.min, r.max) == esperado


def test_el_porcentaje_se_corta_como_en_las_calculadoras(dex: SqliteDex) -> None:
    """70 de 168 es 41.666 %, y ahí todo el mundo escribe 41.6."""
    mov = dex.get_move("dragonclaw")
    assert mov is not None
    r = calculate(
        monta(dex, species="garchomp", nature="serious"),
        monta(dex, species="dragonite", nature="modest", ability="multiscale", sp={"hp": 2}),
        mov,
        Campo(dobles=True),
    )
    assert r.hp == 168
    assert r.max == 70
    assert r.max_percent == 41.6


# --- Inmunidades y casos límite -------------------------------------------


def test_lo_que_no_le_entra_se_dice_claro(dex: SqliteDex) -> None:
    mov = dex.get_move("earthquake")
    assert mov is not None
    r = calculate(
        monta(dex, species="garchomp"),
        monta(dex, species="dragonite", ability="multiscale"),
        mov,
    )
    assert r.immune
    assert r.rolls == ()
    assert "inmune" in r.describe()


def test_una_habilidad_puede_dar_la_inmunidad(dex: SqliteDex) -> None:
    """Levitación no está en los tipos: la pone `typechart`, no `damage`."""
    mov = dex.get_move("earthquake")
    assert mov is not None
    r = calculate(
        monta(dex, species="garchomp"),
        monta(dex, species="rotomwash", ability="levitate"),
        mov,
    )
    assert r.immune
    assert "levitate" in r.applied[0]


def test_un_movimiento_de_estado_no_hace_dano(dex: SqliteDex) -> None:
    mov = dex.get_move("protect")
    assert mov is not None
    r = calculate(monta(dex, species="garchomp"), monta(dex, species="incineroar"), mov)
    assert r.rolls == ()
    assert r.golpes_para_tumbar == 0


# --- La mitad honesta -----------------------------------------------------


def test_avisa_de_lo_que_no_sabe_calcular(dex: SqliteDex) -> None:
    """Un objeto sin modelar sale en `unmodelled`, no se calla."""
    mov = dex.get_move("dragonclaw")
    assert mov is not None
    r = calculate(
        monta(dex, species="garchomp", item="rockyhelmet"),
        monta(dex, species="incineroar", ability="intimidate"),
        mov,
        descripciones={
            "rockyhelmet": "Holder's attacker loses 1/6 max HP on contact.",
            "intimidate": "On switch-in, this Pokemon lowers the Attack of opponents by 1 stage.",
        },
    )
    assert any("rockyhelmet" in a for a in r.unmodelled)
    assert any("intimidate" in a for a in r.unmodelled)


def test_lo_que_no_toca_el_dano_no_molesta(dex: SqliteDex) -> None:
    """Regenerador no cambia el golpe, así que no sale en los avisos."""
    mov = dex.get_move("dragonclaw")
    assert mov is not None
    r = calculate(
        monta(dex, species="garchomp", ability="regenerator"),
        monta(dex, species="incineroar"),
        mov,
        descripciones={
            "regenerator": "This Pokemon restores 1/3 of its maximum HP when it switches out."
        },
    )
    assert r.unmodelled == ()


def test_multiescamas_avisa_de_que_solo_vale_el_primer_golpe(dex: SqliteDex) -> None:
    """Aquí es donde discrepábamos de VGC Multi Calc, y tenían razón ellos.

    Decíamos "hacen falta 3 golpes" contando Multiescamas en los tres. Como
    se cae en cuanto recibe el primero, ellos dicen 2. El número se queda,
    pero deja de callarse el motivo.
    """
    mov = dex.get_move("dragonclaw")
    assert mov is not None
    r = calculate(
        monta(dex, species="garchomp", nature="serious"),
        monta(dex, species="dragonite", nature="modest", ability="multiscale", sp={"hp": 2}),
        mov,
        Campo(dobles=True),
    )
    assert r.solo_primer_golpe
    assert "solo vale para el primero" in r.resumen_ko


# --- Las piezas sueltas ---------------------------------------------------


def test_los_dieciseis_valores_van_de_menos_a_mas(dex: SqliteDex) -> None:
    mov = dex.get_move("dragonclaw")
    assert mov is not None
    r = calculate(monta(dex, species="garchomp"), monta(dex, species="incineroar"), mov)
    assert len(r.rolls) == 16
    assert r.rolls == tuple(sorted(r.rolls))
    assert r.min == r.rolls[0] and r.max == r.rolls[-1]


def test_el_sol_sube_el_fuego_y_hunde_el_agua(dex: SqliteDex) -> None:
    mov = dex.get_move("flamethrower")
    assert mov is not None
    atacante = monta(dex, species="incineroar")
    defensor = monta(dex, species="garchomp")
    normal = calculate(atacante, defensor, mov, Campo())
    con_sol = calculate(atacante, defensor, mov, Campo(clima="sun"))
    con_lluvia = calculate(atacante, defensor, mov, Campo(clima="rain"))
    assert con_sol.max > normal.max > con_lluvia.max


def test_el_resultado_vacio_no_revienta() -> None:
    """`DamageResult` sin tiradas: todo a cero y sin excepciones."""
    r = DamageResult((), 100, ())
    assert (r.min, r.max, r.golpes_para_tumbar, r.probabilidad_ohko) == (0, 0, 0, 0.0)
    assert r.min_percent == 0.0
