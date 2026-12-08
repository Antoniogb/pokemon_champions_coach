"""Las tablas de `effects.py`, cotejadas contra la BD de verdad.

Los multiplicadores están escritos a mano porque los efectos son código del
motor, no datos. Lo que sí se puede comprobar es que **el objeto o la
habilidad existan** y que **su descripción oficial siga diciendo lo que dice
nuestra tabla**. Es la misma idea que `test_real_db.py` hace con la tabla de
tipos y el vocabulario de roles: lo escrito a mano se contrasta con lo que
trae el dataset, no se deja a la buena memoria de nadie.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from champions_coach.db import SqliteDex
from champions_coach.effects import (
    BAYAS_RESISTENCIA,
    CHILAN,
    HABILIDADES_ATAQUE,
    HABILIDADES_DEFENSA,
    OBJETOS_ATAQUE,
    OBJETOS_DEFENSA,
    SIN_COTEJO,
    STAB_EXTRA,
    TIPO_DE_OBJETO,
    Efecto,
    quiza_afecta_al_dano,
)
from champions_coach.typechart import TYPES

RAIZ = Path(__file__).resolve().parents[1]
DB = RAIZ / "data" / "champions.sqlite"

pytestmark = pytest.mark.skipif(
    not DB.is_file(), reason="no hay BD: genérala con `python -m champions_coach.ingest.pull`"
)


@pytest.fixture(scope="module")
def dex() -> Iterator[SqliteDex]:
    with SqliteDex(DB) as d:
        yield d


def descripciones(dex: SqliteDex, tabla: str) -> dict[str, str]:
    consulta = f"SELECT id, short_desc FROM {tabla}"
    return {str(f[0]): str(f[1] or "") for f in dex._conn.execute(consulta)}


OBJETOS: list[tuple[str, Efecto]] = [*OBJETOS_ATAQUE.items(), *OBJETOS_DEFENSA.items()]
HABILIDADES: list[tuple[str, Efecto]] = [
    *HABILIDADES_ATAQUE.items(),
    *HABILIDADES_DEFENSA.items(),
]


@pytest.mark.parametrize("identificador, efecto", OBJETOS)
def test_los_objetos_de_la_tabla_existen_y_dicen_lo_que_creemos(
    dex: SqliteDex, identificador: str, efecto: Efecto
) -> None:
    textos = descripciones(dex, "items")
    assert identificador in textos, f"{identificador} no existe en Champions"
    assert efecto.evidencia.lower() in textos[identificador].lower(), (
        f"{identificador} ya no dice {efecto.evidencia!r}: {textos[identificador]!r}. "
        f"Si el efecto ha cambiado, el x{efecto.mult} de la tabla ha caducado."
    )


@pytest.mark.parametrize("identificador, efecto", HABILIDADES)
def test_las_habilidades_de_la_tabla_existen_y_dicen_lo_que_creemos(
    dex: SqliteDex, identificador: str, efecto: Efecto
) -> None:
    textos = descripciones(dex, "abilities")
    assert identificador in textos, f"{identificador} no existe en Champions"
    if not efecto.evidencia:
        assert identificador in SIN_COTEJO, (
            f"{identificador} se ha quedado sin evidencia y no está en SIN_COTEJO. "
            f"La BD dice: {textos[identificador]!r}"
        )
        return
    assert efecto.evidencia.lower() in textos[identificador].lower(), (
        f"{identificador} ya no dice {efecto.evidencia!r}: {textos[identificador]!r}"
    )


def test_los_que_no_se_cotejan_son_exactamente_los_que_no_tienen_evidencia() -> None:
    """Que la excusa y el hueco vayan siempre juntos.

    Sin esto, `SIN_COTEJO` se convierte en el cajón donde acaba todo lo que
    da guerra: basta con vaciar la evidencia y apuntar el id para que el
    multiplicador deje de comprobarse sin que nadie se entere.
    """
    sin_evidencia = {i for i, e in [*OBJETOS, *HABILIDADES] if not e.evidencia}
    assert sin_evidencia == SIN_COTEJO


def test_los_objetos_de_tipo_existen_y_su_tipo_tambien(dex: SqliteDex) -> None:
    conocidos = dex.known_ids("items")
    for identificador, tipo in TIPO_DE_OBJETO.items():
        assert identificador in conocidos, identificador
        assert tipo in TYPES, f"{identificador} apunta a un tipo que no existe: {tipo}"


def test_hay_una_baya_de_resistencia_por_tipo(dex: SqliteDex) -> None:
    """Las 17 de la tabla, más Chilan para Normal: una por cada tipo."""
    conocidos = dex.known_ids("items")
    for identificador in (*BAYAS_RESISTENCIA, CHILAN):
        assert identificador in conocidos, identificador
    cubiertos = set(BAYAS_RESISTENCIA.values()) | {"normal"}
    assert cubiertos == set(TYPES), f"faltan tipos: {set(TYPES) - cubiertos}"


def test_adaptabilidad_sigue_siendo_un_stab_de_2(dex: SqliteDex) -> None:
    textos = descripciones(dex, "abilities")
    for identificador, valor in STAB_EXTRA.items():
        assert identificador in textos
        assert str(int(valor)) in textos[identificador], textos[identificador]


def test_la_heuristica_de_avisos_distingue_lo_que_toca_el_dano(dex: SqliteDex) -> None:
    """Debe cazar lo que cambia el golpe y dejar pasar lo que no.

    No es exacta —no puede serlo sin clasificar 300 habilidades a mano— pero
    si fallara en estos casos evidentes es que no sirve para nada.
    """
    textos = descripciones(dex, "abilities")
    assert quiza_afecta_al_dano(textos["intimidate"])
    assert quiza_afecta_al_dano(textos["toughclaws"])
    assert quiza_afecta_al_dano(textos["levitate"])
    assert not quiza_afecta_al_dano(textos["speedboost"])
    assert not quiza_afecta_al_dano(textos["chlorophyll"])
