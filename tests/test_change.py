"""Tests de `check_change` (RF-15)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from champions_coach.change import Change, ChangeError, apply_change, check_change
from champions_coach.config import load_config
from champions_coach.db import SqliteDex
from champions_coach.meta import MetaStats
from champions_coach.models import StatTable, Team
from champions_coach.paste import parse_team
from champions_coach.regulation import Regulation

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


@pytest.fixture
def mundo() -> Iterator[tuple[Team, SqliteDex, MetaStats, Regulation]]:
    config = load_config(RAIZ / "config.toml")
    regulacion = config.active_regulation()
    with SqliteDex(DB) as dex, MetaStats(DB) as stats:
        equipo = parse_team(EQUIPO, regulation=regulacion.id).team
        yield equipo, dex, stats, regulacion


# --- Aplicar el cambio ----------------------------------------------------


def test_no_toca_el_equipo_original(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    """La condición de RF-15: probar sin comprometerse."""
    equipo, dex, _, _ = mundo
    antes = equipo.model_dump_json()
    nuevo = apply_change(equipo, Change(member=0, item="assaultvest"), dex)
    assert equipo.model_dump_json() == antes
    assert nuevo is not equipo
    assert nuevo.members[0].item == "assaultvest"


def test_cambiar_un_objeto(mundo: tuple[Team, SqliteDex, MetaStats, Regulation]) -> None:
    equipo, dex, _, _ = mundo
    nuevo = apply_change(equipo, Change(member=0, item="choicescarf"), dex)
    assert nuevo.members[0].item == "choicescarf"
    assert nuevo.members[0].moves == equipo.members[0].moves
    assert nuevo.members[1] == equipo.members[1]


def test_sustituir_la_especie_entera(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, _, _ = mundo
    nuevo = apply_change(equipo, Change(member=0, species="Incineroar"), dex)
    assert nuevo.members[0].species == "incineroar"


def test_la_especie_se_resuelve_por_su_nombre(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, _, _ = mundo
    nuevo = apply_change(equipo, Change(member=0, species="Mega Charizard Y"), dex)
    assert nuevo.members[0].species == "charizardmegay"


def test_anadir_y_quitar_movimientos(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, _, _ = mundo
    nuevo = apply_change(
        equipo, Change(member=0, add_moves=("swordsdance",), remove_moves=("dragonclaw",)), dex
    )
    assert "swordsdance" in nuevo.members[0].moves
    assert "dragonclaw" not in nuevo.members[0].moves


def test_no_se_duplica_un_movimiento_que_ya_esta(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, _, _ = mundo
    nuevo = apply_change(equipo, Change(member=0, add_moves=("protect",)), dex)
    assert nuevo.members[0].moves.count("protect") == 1


def test_cambiar_el_reparto(mundo: tuple[Team, SqliteDex, MetaStats, Regulation]) -> None:
    equipo, dex, _, _ = mundo
    nuevo = apply_change(equipo, Change(member=0, sp=StatTable(hp=32, spd=32, def_=2)), dex)
    assert nuevo.members[0].sp["hp"] == 32


def test_un_miembro_que_no_existe(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, _, _ = mundo
    with pytest.raises(ChangeError, match="no hay un miembro"):
        apply_change(equipo, Change(member=9, item="x"), dex)


def test_describe(mundo: tuple[Team, SqliteDex, MetaStats, Regulation]) -> None:
    cambio = Change(member=1, species="Incineroar", remove_moves=("ironhead",))
    assert "miembro 1" in cambio.describe()
    assert "Incineroar" in cambio.describe()
    assert "-ironhead" in cambio.describe()


# --- El diff --------------------------------------------------------------


def test_un_cambio_que_no_hace_nada_lo_dice(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    """Cambiar el objeto por otro no mueve ningún informe de tipos ni roles."""
    equipo, dex, stats, reg = mundo
    informe = check_change(equipo, Change(member=0, item="choicescarf"), dex, stats, reg, top=10)
    assert informe.is_neutral
    assert informe.verdict() == "no cambia nada medible"


def test_quitar_proteccion_rompe_un_rol(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, stats, reg = mundo
    cambio = Change(member=0, remove_moves=("protect",))
    informe = check_change(equipo, cambio, dex, stats, reg, top=10)
    # Kingambit sigue llevando Protección, así que el rol no se pierde del todo.
    assert informe.unchecked is not None
    cambio_total = Change(member=1, remove_moves=("protect",))
    sin_ninguna = apply_change(apply_change(equipo, cambio, dex), cambio_total, dex)
    informe2 = check_change(
        apply_change(equipo, cambio, dex), cambio_total, dex, stats, reg, top=10
    )
    assert any("Protección" in b for b in informe2.broken), informe2.broken
    assert sin_ninguna.members[1].moves.count("protect") == 0


def test_anadir_un_rol_que_faltaba_lo_cuenta_como_arreglo(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, stats, reg = mundo
    cambio = Change(member=0, add_moves=("tailwind",), remove_moves=("dragonclaw",))
    informe = check_change(equipo, cambio, dex, stats, reg, top=10)
    assert any("Control de velocidad" in f for f in informe.fixed), informe.fixed


def test_un_cambio_que_deja_el_equipo_ilegal(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    """Garchomp no aprende Viento Afín: la infracción va antes que nada."""
    equipo, dex, stats, reg = mundo
    informe = check_change(
        equipo, Change(member=0, add_moves=("tailwind",)), dex, stats, reg, top=10
    )
    assert informe.makes_illegal
    assert any("tailwind" in i for i in informe.illegal)
    assert informe.verdict() == "deja el equipo ilegal"


def test_repetir_especie_se_detecta(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, stats, reg = mundo
    informe = check_change(equipo, Change(member=1, species="Garchomp"), dex, stats, reg, top=10)
    assert any("garchomp" in i.lower() for i in informe.illegal), informe.illegal


def test_el_diff_mira_las_dos_direcciones(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    """Sustituir una especie entera suele arreglar y romper a la vez."""
    equipo, dex, stats, reg = mundo
    informe = check_change(
        equipo, Change(member=1, species="Pelipper", ability="drizzle"), dex, stats, reg, top=10
    )
    assert informe.fixed or informe.broken
    assert informe.change.startswith("miembro 1")


def test_el_veredicto_cubre_los_casos(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, stats, reg = mundo
    veredictos = {
        check_change(equipo, cambio, dex, stats, reg, top=10).verdict()
        for cambio in (
            Change(member=0, item="choicescarf"),
            Change(member=0, add_moves=("tailwind",)),
            Change(member=1, species="Pelipper", ability="drizzle"),
        )
    }
    assert "no cambia nada medible" in veredictos
    assert "deja el equipo ilegal" in veredictos


def test_los_objetos_ya_no_salen_sin_comprobar(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    """Esto antes comprobaba lo contrario, y tenía razón: no se miraban.

    Los objetos prohibidos salen ahora de la banlist de Showdown, la misma
    de la que sale el roster. M-D no prohíbe ninguno, así que proponer un
    Pañuelo Elección es legal y además está comprobado que lo es.
    """
    equipo, dex, stats, reg = mundo
    informe = check_change(equipo, Change(member=0, item="choicescarf"), dex, stats, reg, top=10)
    assert not any("lista de objetos" in u for u in informe.unchecked)
    assert not informe.illegal


# --- Sustituir una especie trae su propio set -----------------------------


def test_sustituir_la_especie_trae_el_set_mas_usado(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    """Sin esto, el agente le ponía a Salamence los movimientos de Kingambit.

    Cinco sustituciones seguidas salían ilegales y el modelo concluía que no
    había ninguna opción válida.
    """
    equipo, dex, stats, _ = mundo
    nuevo = apply_change(equipo, Change(member=1, species="Pelipper"), dex, stats)
    miembro = nuevo.members[1]
    assert miembro.species == "pelipper"
    assert miembro.moves, "tiene que traer sus propios movimientos"
    assert "kowtowcleave" not in miembro.moves, "no los del anterior"
    for movimiento in miembro.moves:
        assert dex.learns("pelipper", movimiento) is True, movimiento
    assert miembro.ability is not None
    assert miembro.sp.total > 0


def test_una_sustitucion_normal_ya_no_sale_ilegal(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, stats, reg = mundo
    informe = check_change(equipo, Change(member=1, species="Pelipper"), dex, stats, reg, top=10)
    assert not informe.makes_illegal, informe.illegal
    assert any("Control de velocidad" in f for f in informe.fixed), informe.fixed


def test_sin_estadisticas_la_sustitucion_se_queda_sin_movimientos(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    """Sin datos no se inventa un set: se queda vacío y legalidad lo dirá."""
    equipo, dex, _, _ = mundo
    nuevo = apply_change(equipo, Change(member=1, species="Pelipper"), dex, None)
    assert nuevo.members[1].moves == ()


def test_cambiar_solo_el_objeto_no_toca_los_movimientos(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, stats, _ = mundo
    nuevo = apply_change(equipo, Change(member=1, item="leftovers"), dex, stats)
    assert nuevo.members[1].moves == equipo.members[1].moves
    assert nuevo.members[1].ability == equipo.members[1].ability


# --- El set tiene cuatro huecos, no los que salgan ------------------------


def test_lo_pedido_manda_sobre_el_set_de_serie(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    """Sustituir + añadir movimientos daba siete y reventaba.

    Ahora lo pedido entra siempre y el set del meta rellena lo que quede.
    """
    equipo, dex, stats, _ = mundo
    cambio = Change(member=1, species="Pelipper", add_moves=("tailwind", "hurricane"))
    nuevo = apply_change(equipo, cambio, dex, stats)
    movimientos = nuevo.members[1].moves
    assert len(movimientos) == 4
    assert "tailwind" in movimientos
    assert "hurricane" in movimientos


def test_pedir_mas_de_cuatro_da_un_error_que_se_entiende(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    equipo, dex, stats, _ = mundo
    cambio = Change(
        member=1,
        species="Pelipper",
        add_moves=("tailwind", "hurricane", "wideguard", "weatherball", "protect"),
    )
    with pytest.raises(ChangeError, match="un set solo tiene 4"):
        apply_change(equipo, cambio, dex, stats)


def test_el_caso_exacto_que_fallo_con_el_modelo(
    mundo: tuple[Team, SqliteDex, MetaStats, Regulation],
) -> None:
    """Lo que pidió qwen3:8b: sustituir y arrastrar los movimientos del viejo."""
    equipo, dex, stats, reg = mundo
    cambio = Change(
        member=0,
        species="pelipper",
        ability="roughskin",
        remove_moves=("earthquake", "dragonclaw", "protect"),
        add_moves=("earthquake", "dragonclaw", "protect"),
    )
    informe = check_change(equipo, cambio, dex, stats, reg, top=8)
    assert informe.change
    assert len(apply_change(equipo, cambio, dex, stats).members[0].moves) <= 4
