"""Tests de `validate_team` (RF-04)."""

from __future__ import annotations

from datetime import date

import pytest

from champions_coach.idioma import Nombres
from champions_coach.legality import LegalityReport, validate_team
from champions_coach.memdex import MemoryDex
from champions_coach.models import PokemonSet, Species, StatTable, Team
from champions_coach.paste import parse_team
from champions_coach.regulation import Clauses, ItemPolicy, Limits, Regulation, SpeciesPolicy


def especie(id_: str) -> Species:
    return Species(id=id_, name=id_.capitalize(), types=("normal",), base_stats=StatTable())


DEX = MemoryDex(
    species=[especie("garchomp"), especie("incineroar")],
    learnsets={
        "garchomp": {"earthquake", "dragonclaw", "protect", "swordsdance"},
        "incineroar": {"fakeout", "knockoff", "protect", "partingshot"},
    },
)


# --- Regulaciones de prueba ----------------------------------------------

ABIERTA = Regulation(
    id="TEST",
    name="Regulación de prueba",
    level=50,
    limits=Limits(),
    clauses=Clauses(species=True, item=True),
    species=SpeciesPolicy(mode="banned", loaded=True, entries=frozenset({"miraidon"})),
    items=ItemPolicy(loaded=True, banned=frozenset({"brightpowder"})),
)


def equipo(paste: str) -> Team:
    return parse_team(paste, regulation="TEST").team


LEGAL = """\
Garchomp @ Life Orb
Level: 50
EVs: 252 Atk / 252 Spe
Adamant Nature
- Earthquake
- Dragon Claw
- Protect
- Swords Dance

Incineroar @ Assault Vest
Level: 50
EVs: 252 HP / 252 SpD
Careful Nature
- Fake Out
- Knock Off
- Parting Shot"""


# --- Lo que se comprueba sin datos ---------------------------------------


def test_equipo_legal_no_tiene_infracciones() -> None:
    informe = validate_team(equipo(LEGAL), ABIERTA, dex=DEX)
    assert informe.violations == ()
    assert informe.is_legal
    assert informe.is_verified


def test_demasiados_sp_en_total() -> None:
    miembro = PokemonSet(
        species="garchomp", moves=("earthquake",), sp=StatTable(hp=32, atk=32, spe=32)
    )
    informe = validate_team(Team(regulation="TEST", members=(miembro,)), ABIERTA, dex=DEX)
    assert "sp_total" in informe.codes()
    assert "30 de más" in informe.violations[0].message


def test_demasiados_sp_en_una_stat() -> None:
    miembro = PokemonSet(species="garchomp", moves=("earthquake",), sp=StatTable(atk=40))
    informe = validate_team(Team(regulation="TEST", members=(miembro,)), ABIERTA, dex=DEX)
    assert "sp_stat" in informe.codes()


def test_nivel_equivocado() -> None:
    miembro = PokemonSet(species="garchomp", moves=("earthquake",), level=100)
    informe = validate_team(Team(regulation="TEST", members=(miembro,)), ABIERTA, dex=DEX)
    assert "level" in informe.codes()


def test_especie_repetida() -> None:
    informe = validate_team(equipo(f"{LEGAL}\n\nGarchomp\n- Earthquake"), ABIERTA, dex=DEX)
    assert "species_duplicated" in informe.codes()


def test_objeto_repetido() -> None:
    paste = "Garchomp @ Life Orb\n- Earthquake\n\nIncineroar @ Life Orb\n- Fake Out"
    informe = validate_team(equipo(paste), ABIERTA, dex=DEX)
    assert "item_duplicated" in informe.codes()


def test_sin_objeto_no_cuenta_como_repetido() -> None:
    paste = "Garchomp\n- Earthquake\n\nIncineroar\n- Fake Out"
    informe = validate_team(equipo(paste), ABIERTA, dex=DEX)
    assert "item_duplicated" not in informe.codes()


def test_sin_movimientos() -> None:
    informe = validate_team(equipo("Garchomp"), ABIERTA, dex=DEX)
    assert "moves_too_few" in informe.codes()


def test_movimiento_repetido() -> None:
    miembro = PokemonSet(species="garchomp", moves=("protect", "protect"))
    informe = validate_team(Team(regulation="TEST", members=(miembro,)), ABIERTA, dex=DEX)
    assert "move_duplicated" in informe.codes()


def test_demasiados_pokemon() -> None:
    """El modelo corta a 6, así que la infracción solo salta con un límite menor."""
    reg = ABIERTA.model_copy(update={"limits": Limits(team_size_max=2)})
    informe = validate_team(equipo(f"{LEGAL}\n\nDragonite\n- Extreme Speed"), reg, dex=DEX)
    assert "team_too_big" in informe.codes()


# --- Lo que necesita datos ------------------------------------------------


def test_especie_prohibida() -> None:
    dex = MemoryDex(species=[especie("miraidon")], learnsets={"miraidon": {"protect"}})
    miembro = PokemonSet(species="miraidon", moves=("protect",))
    informe = validate_team(Team(regulation="TEST", members=(miembro,)), ABIERTA, dex=dex)
    assert "species_banned" in informe.codes()


def test_especie_que_no_existe() -> None:
    miembro = PokemonSet(species="pikablu", moves=("protect",))
    informe = validate_team(Team(regulation="TEST", members=(miembro,)), ABIERTA, dex=DEX)
    assert "species_unknown" in informe.codes()


def test_si_el_roster_es_el_de_otra_regulacion_el_mensaje_lo_dice() -> None:
    """No es lo mismo "no existe" que "todavía no tengo sus datos".

    Mientras el repo de datos no publica el delta de la regulación nueva, la
    BD se construye con la anterior. Decir ahí que un Pokémon "no está en el
    roster de Champions" sería mentir: puede estar perfectamente y ser la BD
    la que va por detrás. Es el caso de Heatran los primeros días de M-D.
    """
    miembro = PokemonSet(species="pikablu", moves=("protect",))
    equipo_ = Team(regulation="TEST", members=(miembro,))

    informe = validate_team(equipo_, ABIERTA, dex=DEX, roster_regulation="M-C")
    mensaje = next(v.message for v in informe.violations if v.code == "species_unknown")
    assert "M-C" in mensaje
    assert "TEST" in mensaje, "tiene que decir que quizá sí entre en la activa"


def test_si_el_roster_es_el_de_la_activa_el_mensaje_no_se_complica() -> None:
    """Cuando coinciden no hay matiz que explicar: no está y punto."""
    miembro = PokemonSet(species="pikablu", moves=("protect",))
    equipo_ = Team(regulation="TEST", members=(miembro,))

    informe = validate_team(equipo_, ABIERTA, dex=DEX, roster_regulation="test")
    mensaje = next(v.message for v in informe.violations if v.code == "species_unknown")
    assert mensaje == "pikablu no está en el roster de Champions"


def test_movimiento_que_no_aprende() -> None:
    miembro = PokemonSet(species="garchomp", moves=("moonblast",))
    informe = validate_team(Team(regulation="TEST", members=(miembro,)), ABIERTA, dex=DEX)
    assert "move_not_learned" in informe.codes()
    assert "no aprende moonblast" in informe.violations[0].message


def test_objeto_prohibido() -> None:
    miembro = PokemonSet(species="garchomp", item="brightpowder", moves=("protect",))
    informe = validate_team(Team(regulation="TEST", members=(miembro,)), ABIERTA, dex=DEX)
    assert "item_banned" in informe.codes()


# --- Los objetos prohibidos vienen de los datos, como el roster ----------
#
# M-C prohíbe doce objetos (Chaleco Asalto, las Elección, Chaleco Fuerza...)
# y M-D no prohíbe ninguno. Eso lo sabe la fuente de la que se construyó la
# BD, no el TOML de la regulación, que los lleva los dos vacíos.

SIN_TOML = Regulation(
    id="TEST",
    name="Regulación sin lista de objetos escrita a mano",
    species=SpeciesPolicy(mode="banned", loaded=True, entries=frozenset()),
    items=ItemPolicy(loaded=False),
)


def _dex_con(prohibidos: frozenset[str] | None) -> MemoryDex:
    return MemoryDex(
        species=[especie("garchomp")],
        learnsets={"garchomp": {"protect"}},
        banned_items=prohibidos,
    )


def test_objeto_prohibido_segun_los_datos() -> None:
    miembro = PokemonSet(species="garchomp", item="assaultvest", moves=("protect",))
    informe = validate_team(
        Team(regulation="TEST", members=(miembro,)),
        SIN_TOML,
        dex=_dex_con(frozenset({"assaultvest"})),
    )
    assert "item_banned" in informe.codes()


def test_que_no_prohiba_ninguno_es_una_respuesta() -> None:
    """Vacío no es "no lo he mirado": M-D no prohíbe objetos y punto.

    Era el aviso que salía en todos los informes diciendo que los objetos no
    se habían comprobado, cuando la banlist de M-D está vacía.
    """
    miembro = PokemonSet(species="garchomp", item="assaultvest", moves=("protect",))
    informe = validate_team(
        Team(regulation="TEST", members=(miembro,)), SIN_TOML, dex=_dex_con(frozenset())
    )
    assert informe.violations == ()
    assert not any("lista de objetos" in m for m in informe.unchecked)


def test_sin_saber_que_prohibe_sigue_siendo_un_hueco() -> None:
    """Una BD vieja no sabe nada de objetos, y eso sí hay que decirlo."""
    miembro = PokemonSet(species="garchomp", item="assaultvest", moves=("protect",))
    informe = validate_team(
        Team(regulation="TEST", members=(miembro,)), SIN_TOML, dex=_dex_con(None)
    )
    assert any("lista de objetos" in m for m in informe.unchecked)


def test_el_toml_manda_sobre_los_datos() -> None:
    """Si alguien escribe la lista a mano, gana: es una decisión explícita."""
    miembro = PokemonSet(species="garchomp", item="brightpowder", moves=("protect",))
    informe = validate_team(
        Team(regulation="TEST", members=(miembro,)), ABIERTA, dex=_dex_con(frozenset())
    )
    assert "item_banned" in informe.codes()


# --- "No comprobado" no es "legal" ---------------------------------------


def test_sin_dex_no_se_da_por_bueno() -> None:
    informe = validate_team(equipo(LEGAL), ABIERTA, dex=None)
    assert informe.violations == ()
    assert informe.is_legal  # no hay nada malo a la vista...
    assert not informe.is_verified  # ...pero no está comprobado
    assert any("no hay BD cargada" in m for m in informe.unchecked)


def test_lista_de_especies_sin_cargar() -> None:
    """Sin lista en la regulación y con la BD construida con otra, no hay check.

    Las dos cosas a la vez: el fichero de la regulación no dice qué entra y
    el roster de la BD es el de la anterior. Ahí no queda nada que compruebe
    la legalidad de las especies, y hay que decirlo.
    """
    reg = ABIERTA.model_copy(update={"species": SpeciesPolicy(mode="allowed", loaded=False)})
    informe = validate_team(equipo(LEGAL), reg, dex=DEX, roster_regulation="m-c")
    assert "species_banned" not in informe.codes()
    assert any("lista de especies" in m for m in informe.unchecked)


def test_con_el_roster_bueno_no_hace_falta_la_lista() -> None:
    """Si la BD trae el roster de esta regulación, el roster es el check.

    Pasa desde que el roster sale de Showdown, que lo publica el día uno:
    la regulación sigue sin lista propia, pero ya no hay hueco que avisar.
    Avisarlo igualmente sería asustar en falso.
    """
    reg = ABIERTA.model_copy(update={"species": SpeciesPolicy(mode="allowed", loaded=False)})
    informe = validate_team(equipo(LEGAL), reg, dex=DEX)
    assert not any("lista de especies" in m for m in informe.unchecked)


def test_sin_learnset_se_apunta_una_sola_vez() -> None:
    dex = MemoryDex(species=[especie("garchomp")])  # sin learnsets
    informe = validate_team(equipo("Garchomp\n- Earthquake\n- Protect"), ABIERTA, dex=dex)
    assert "move_not_learned" not in informe.codes()
    pendientes = [m for m in informe.unchecked if "learnset de garchomp" in m]
    assert len(pendientes) == 1


def test_los_no_comprobados_no_se_repiten() -> None:
    informe = validate_team(equipo(LEGAL), ABIERTA, dex=None)
    assert len(informe.unchecked) == len(set(informe.unchecked))


# --- Regulación caducada --------------------------------------------------


def test_regulacion_caducada() -> None:
    reg = ABIERTA.model_copy(update={"valid_until": date(2026, 12, 2)})
    informe = validate_team(equipo(LEGAL), reg, dex=DEX, today=date(2026, 12, 3))
    assert any("caducó el 02/12/2026" in n for n in informe.notes)
    assert informe.violations == ()


def test_regulacion_vigente_no_avisa() -> None:
    reg = ABIERTA.model_copy(update={"valid_until": date(2026, 12, 2)})
    informe = validate_team(equipo(LEGAL), reg, dex=DEX, today=date(2026, 11, 13))
    assert informe.notes == ()


# --- Nunca explota --------------------------------------------------------


@pytest.mark.parametrize(
    "paste",
    [
        "Garchomp",
        "Garchomp\nSPs: 32 HP\n- Earthquake",
        "Pikablu @ Nosedeque\n- Nada",
    ],
)
def test_nunca_lanza_excepcion(paste: str) -> None:
    informe = validate_team(equipo(paste), ABIERTA, dex=DEX)
    assert isinstance(informe, LegalityReport)


# --- Nombres en los mensajes ----------------------------------------------
#
# Los mensajes se leen, así que no pueden llevar identificadores dentro.

NOMBRES = Nombres(
    species={"garchomp": "Colmilargo", "incineroar": "Incineroar"},
    moves={"knockoff": "Desarme", "earthquake": "Terremoto"},
    items={"brightpowder": "Polvo Brillo"},
)

NO_APRENDE = """\
Incineroar @ Sitrus Berry
Level: 50
- Earthquake"""


def test_sin_nombres_el_mensaje_lleva_identificadores() -> None:
    """Lo de siempre: sin nombres se escribe la clave, que es fea pero cierta."""
    informe = validate_team(equipo(NO_APRENDE), ABIERTA, dex=DEX)
    assert informe.violations[0].message == "incineroar no aprende earthquake"


def test_con_nombres_el_mensaje_se_lee() -> None:
    informe = validate_team(equipo(NO_APRENDE), ABIERTA, dex=DEX, names=NOMBRES)
    assert informe.violations[0].message == "Incineroar no aprende Terremoto"


def test_un_nombre_que_falta_se_queda_en_identificador() -> None:
    """La traducción es parcial a propósito: mejor medio mensaje que ninguno."""
    informe = validate_team(
        equipo(NO_APRENDE), ABIERTA, dex=DEX, names=Nombres(moves={"earthquake": "Terremoto"})
    )
    assert informe.violations[0].message == "incineroar no aprende Terremoto"


def test_el_mote_se_respeta() -> None:
    paste = "Pepe (Incineroar) @ Sitrus Berry\nLevel: 50\n- Earthquake"
    informe = validate_team(equipo(paste), ABIERTA, dex=DEX, names=NOMBRES)
    assert informe.violations[0].message.startswith("Pepe (Incineroar)")


def test_el_objeto_prohibido_tambien() -> None:
    paste = "Garchomp @ Bright Powder\nLevel: 50\n- Earthquake"
    informe = validate_team(equipo(paste), ABIERTA, dex=DEX, names=NOMBRES)
    mensajes = [v.message for v in informe.violations if v.code == "item_banned"]
    assert mensajes == ["Polvo Brillo no está permitido en la regulación TEST"]


def test_la_especie_prohibida_tambien() -> None:
    prohibe_garchomp = ABIERTA.model_copy(
        update={
            "species": SpeciesPolicy(mode="banned", loaded=True, entries=frozenset({"garchomp"}))
        }
    )
    paste = "Garchomp @ Life Orb\nLevel: 50\n- Earthquake"
    informe = validate_team(equipo(paste), prohibe_garchomp, dex=DEX, names=NOMBRES)
    mensajes = [v.message for v in informe.violations if v.code == "species_banned"]
    assert mensajes == ["Colmilargo no está permitido en la regulación TEST"]
