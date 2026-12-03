"""Tabla de velocidades (RF-19).

Lo que importa aquí no es el número suelto —eso ya lo prueba `test_sp.py`—
sino **el orden y los empates**, que es lo que se mira en una tabla así.
"""

from __future__ import annotations

import pytest

from champions_coach.models import PokemonSet, Species, StatTable
from champions_coach.speeds import (
    HABILIDADES_DE_VELOCIDAD,
    SpeedOptions,
    final_speed,
    speed_caveats,
    speed_table,
)

RAPIDO = Species(
    id="rapido",
    name="Rápido",
    types=("normal",),
    base_stats=StatTable(hp=100, atk=100, spa=100, spd=100, spe=120),
    abilities=("pressure",),
)
LENTO = Species(
    id="lento",
    name="Lento",
    types=("normal",),
    base_stats=StatTable(hp=100, atk=100, spa=100, spd=100, spe=50),
    abilities=("pressure",),
)


def set_de(especie: Species, **kwargs: object) -> PokemonSet:
    return PokemonSet(species=especie.id, **kwargs)


def test_la_velocidad_base_es_la_del_set() -> None:
    """Sin nada que la toque, es la stat y punto: base + 20 a nivel 50."""
    velocidad, aplicado = final_speed(set_de(RAPIDO), RAPIDO)
    assert velocidad == 140
    assert aplicado == ()


def test_el_panuelo_multiplica_por_uno_y_medio() -> None:
    velocidad, aplicado = final_speed(set_de(RAPIDO, item="choicescarf"), RAPIDO)
    assert velocidad == 210
    assert any("Pañuelo" in x for x in aplicado)


def test_el_viento_afin_dobla() -> None:
    velocidad, _ = final_speed(set_de(RAPIDO), RAPIDO, tailwind=True)
    assert velocidad == 280


def test_la_paralisis_parte_por_la_mitad() -> None:
    velocidad, _ = final_speed(set_de(RAPIDO), RAPIDO, paralysed=True)
    assert velocidad == 70


def test_el_panuelo_y_el_viento_afin_se_encadenan() -> None:
    """Y se encadenan como el juego, no multiplicando decimales sueltos."""
    velocidad, aplicado = final_speed(set_de(RAPIDO, item="choicescarf"), RAPIDO, tailwind=True)
    assert velocidad == 420
    assert len(aplicado) == 2


def test_las_subidas_de_velocidad_se_aplican_antes() -> None:
    velocidad, _ = final_speed(set_de(RAPIDO), RAPIDO, stage=1)
    assert velocidad == 210  # 140 * 3/2


def test_la_tabla_ordena_de_mas_rapido_a_mas_lento() -> None:
    tabla = speed_table(
        [(set_de(LENTO), LENTO)],
        [(set_de(RAPIDO), RAPIDO, 0.5)],
    )
    assert [linea.name for linea in tabla] == ["Rápido", "Lento"]
    assert [linea.mine for linea in tabla] == [False, True]


def test_el_espacio_raro_da_la_vuelta_a_la_lista() -> None:
    """No cambia ninguna Velocidad: cambia quién mueve antes."""
    normal = speed_table([(set_de(LENTO), LENTO)], [(set_de(RAPIDO), RAPIDO, None)])
    raro = speed_table(
        [(set_de(LENTO), LENTO)],
        [(set_de(RAPIDO), RAPIDO, None)],
        SpeedOptions(trick_room=True),
    )
    assert [x.name for x in raro] == list(reversed([x.name for x in normal]))
    assert [x.speed for x in raro] == list(reversed([x.speed for x in normal]))


def test_los_empates_se_marcan_aunque_se_llamen_igual() -> None:
    """El empate que más importa ver es contra tu mismo Pokémon del meta.

    Agrupando por nombre, ese se perdía: cada uno "empataba consigo mismo" y
    se filtraba. Se agrupa por posición.
    """
    tabla = speed_table(
        [(set_de(RAPIDO), RAPIDO)],
        [(set_de(RAPIDO), RAPIDO, 0.3)],
    )
    assert len(tabla) == 2
    for linea in tabla:
        assert linea.tied_with == ("Rápido",)


def test_sin_empate_no_se_dice_nada() -> None:
    tabla = speed_table([(set_de(LENTO), LENTO)], [(set_de(RAPIDO), RAPIDO, None)])
    assert all(linea.tied_with == () for linea in tabla)


def test_los_modificadores_son_tuyos_no_del_rival() -> None:
    """El Viento Afín es de tu lado: al rival no se le aplica."""
    tabla = speed_table(
        [(set_de(LENTO), LENTO)],
        [(set_de(LENTO), LENTO, None)],
        SpeedOptions(tailwind=True),
    )
    mio = next(x for x in tabla if x.mine)
    suyo = next(x for x in tabla if not x.mine)
    assert mio.speed == suyo.speed * 2


def test_las_habilidades_de_velocidad_se_avisan_pero_no_se_aplican() -> None:
    """Clorofila necesita sol, e inventarse el sol sería decidir por el otro."""
    con_clorofila = Species(
        id="planta",
        name="Planta",
        types=("grass",),
        base_stats=StatTable(hp=100, atk=100, spa=100, spd=100, spe=100),
        abilities=("chlorophyll",),
    )
    tabla = speed_table([], [(set_de(con_clorofila, ability="chlorophyll"), con_clorofila, None)])
    linea = tabla[0]
    assert linea.speed == 120, "la velocidad va sin tocar"
    assert linea.caveats and "sol" in linea.caveats[0]


def test_el_catalogo_de_avisos_no_se_queda_corto() -> None:
    """Las que doblan por clima tienen que estar: son las que más confunden."""
    for identificador in ("swiftswim", "chlorophyll", "sandrush", "unburden"):
        assert identificador in HABILIDADES_DE_VELOCIDAD


def test_un_nombre_para_mostrar_distinto_del_dataset() -> None:
    """El dataset dice `Mega Absol` y Smogon `Absol-Mega` (ver `db.py`)."""
    tabla = speed_table([(set_de(RAPIDO), RAPIDO)], [], names={"rapido": "Rápido-Mega"})
    assert tabla[0].name == "Rápido-Mega"


@pytest.mark.parametrize("etapa, esperado", [(-1, 93), (0, 140), (2, 280), (6, 560)])
def test_las_etapas_siguen_la_tabla_de_la_saga(etapa: int, esperado: int) -> None:
    velocidad, _ = final_speed(set_de(RAPIDO), RAPIDO, stage=etapa)
    assert velocidad == esperado


def test_el_clima_enciende_las_habilidades_que_dependen_de_el() -> None:
    """Clorofila sí se aplica si hay sol: el clima es un dato, no una suposición."""
    con_clorofila = Species(
        id="planta",
        name="Planta",
        types=("grass",),
        base_stats=StatTable(hp=100, atk=100, spa=100, spd=100, spe=100),
        abilities=("chlorophyll",),
    )
    conjunto = set_de(con_clorofila, ability="chlorophyll")

    sin_sol, _ = final_speed(conjunto, con_clorofila)
    con_sol, aplicado = final_speed(conjunto, con_clorofila, weather="sun")
    con_lluvia, _ = final_speed(conjunto, con_clorofila, weather="rain")

    assert con_sol == sin_sol * 2
    assert con_lluvia == sin_sol, "la lluvia no hace nada a Clorofila"
    assert any("chlorophyll" in x for x in aplicado)


def test_lo_que_ya_se_ha_aplicado_no_se_avisa() -> None:
    """Avisar de algo que ya está en el número confunde más que ayuda."""
    con_clorofila = Species(
        id="planta",
        name="Planta",
        types=("grass",),
        base_stats=StatTable(hp=100, atk=100, spa=100, spd=100, spe=100),
        abilities=("chlorophyll",),
    )
    conjunto = set_de(con_clorofila, ability="chlorophyll")
    assert speed_caveats(conjunto) != ()
    assert speed_caveats(conjunto, "sun") == ()


def test_impulso_sigue_siendo_un_aviso_haga_el_clima_que_haga() -> None:
    """Depende de haber perdido el objeto, y eso no lo sabe nadie aquí."""
    con_impulso = Species(
        id="suelto",
        name="Suelto",
        types=("normal",),
        base_stats=StatTable(hp=100, atk=100, spa=100, spd=100, spe=100),
        abilities=("unburden",),
    )
    conjunto = set_de(con_impulso, ability="unburden")
    for clima in ("none", "sun", "rain", "sand", "snow"):
        assert speed_caveats(conjunto, clima) != ()
