"""Team preview: qué cuatro llevar (RF-21).

Todo con Pokémon y movimientos de juguete, para que el veredicto dependa
solo de la regla que se está probando y no de cómo esté el meta ese mes.
"""

from __future__ import annotations

from champions_coach.memdex import MemoryDex
from champions_coach.models import Move, PokemonSet, Species, StatTable
from champions_coach.preview import Cruce, lead_guide, team_preview

PEGON = Species(
    id="pegon",
    name="Pegón",
    types=("normal",),
    base_stats=StatTable(hp=100, atk=200, def_=50, spa=50, spd=50, spe=120),
    abilities=("pressure",),
)
MURO = Species(
    id="muro",
    name="Muro",
    types=("normal",),
    base_stats=StatTable(hp=200, atk=50, def_=200, spa=50, spd=200, spe=50),
    abilities=("pressure",),
)
LENTO_PEGON = Species(
    id="lentopegon",
    name="Lento Pegón",
    types=("normal",),
    base_stats=StatTable(hp=100, atk=200, def_=50, spa=50, spd=50, spe=20),
    abilities=("pressure",),
)

PORRAZO = Move(id="porrazo", name="Porrazo", type="normal", category="physical", power=120)
CARICIA = Move(id="caricia", name="Caricia", type="normal", category="physical", power=10)
GRITO = Move(id="grito", name="Grito", type="normal", category="status", power=0)

DEX = MemoryDex(
    species=[PEGON, MURO, LENTO_PEGON],
    moves=[PORRAZO, CARICIA, GRITO],
)


def equipo(especie: Species, *movimientos: str) -> tuple[PokemonSet, Species]:
    return (PokemonSet(species=especie.id, moves=movimientos), especie)


def test_el_que_pega_mas_fuerte_gana_el_cruce() -> None:
    informe = team_preview([equipo(PEGON, "porrazo")], [equipo(MURO, "caricia")], DEX)
    assert informe.pairs[0].verdict == "gano"
    assert informe.ranking[0].wins == 1


def test_el_que_no_hace_nada_pierde() -> None:
    informe = team_preview([equipo(MURO, "caricia")], [equipo(PEGON, "porrazo")], DEX)
    assert informe.pairs[0].verdict == "pierdo"


def test_con_los_mismos_golpes_gana_quien_mueve_antes() -> None:
    """Dos iguales salvo la Velocidad: decide ella, y se nota."""
    rapido = team_preview([equipo(PEGON, "porrazo")], [equipo(LENTO_PEGON, "porrazo")], DEX)
    lento = team_preview([equipo(LENTO_PEGON, "porrazo")], [equipo(PEGON, "porrazo")], DEX)
    assert rapido.pairs[0].verdict == "gano"
    assert lento.pairs[0].verdict == "pierdo"
    assert rapido.pairs[0].i_move_first is True


def test_si_empatais_en_todo_el_cruce_es_justo() -> None:
    informe = team_preview([equipo(PEGON, "porrazo")], [equipo(PEGON, "porrazo")], DEX)
    assert informe.pairs[0].verdict == "justo"
    assert informe.pairs[0].i_move_first is None


def test_un_golpe_flojo_tumba_igual_solo_que_tarde() -> None:
    """`hits == 0` significa "no le tumba **nunca**", no "le hace poco".

    Lo di por supuesto al revés escribiendo esto: una caricia a un muro hace
    el 1,4 %, que son 92 golpes, no cero.
    """
    informe = team_preview([equipo(MURO, "caricia")], [equipo(PEGON, "porrazo")], DEX)
    golpe = informe.pairs[0].outgoing
    assert golpe is not None and golpe.hits > 1


def test_si_nadie_tumba_a_nadie_es_justo() -> None:
    """El caso de verdad es la inmunidad: ahí sí no hay golpes que valgan."""
    fantasma = Species(
        id="fantasma",
        name="Fantasma",
        types=("ghost",),
        base_stats=StatTable(hp=100, atk=100, def_=100, spa=100, spd=100, spe=100),
        abilities=("pressure",),
    )
    dex = MemoryDex(species=[fantasma], moves=[PORRAZO])
    informe = team_preview([equipo(fantasma, "porrazo")], [equipo(fantasma, "porrazo")], dex)
    cruce = informe.pairs[0]
    assert cruce.outgoing is not None and cruce.outgoing.hits == 0
    assert cruce.verdict == "justo"


def test_los_movimientos_de_estado_no_cuentan_como_golpe() -> None:
    informe = team_preview([equipo(PEGON, "grito")], [equipo(MURO, "caricia")], DEX)
    assert informe.pairs[0].outgoing is None


def test_se_cruzan_todos_contra_todos() -> None:
    mios = [equipo(PEGON, "porrazo"), equipo(MURO, "caricia")]
    suyos = [equipo(PEGON, "porrazo"), equipo(MURO, "caricia"), equipo(LENTO_PEGON, "porrazo")]
    informe = team_preview(mios, suyos, DEX)
    assert len(informe.pairs) == 6
    assert {p.mine for p in informe.pairs} == {"pegon", "muro"}


def test_el_orden_pone_delante_al_que_mejor_le_va() -> None:
    mios = [equipo(MURO, "caricia"), equipo(PEGON, "porrazo")]
    suyos = [equipo(MURO, "caricia"), equipo(LENTO_PEGON, "porrazo")]
    informe = team_preview(mios, suyos, DEX)
    assert informe.ranking[0].species == "pegon"
    assert informe.ranking[0].score > informe.ranking[1].score


def test_la_sugerencia_son_los_mejor_parados() -> None:
    mios = [equipo(MURO, "caricia"), equipo(PEGON, "porrazo"), equipo(LENTO_PEGON, "porrazo")]
    suyos = [equipo(MURO, "caricia"), equipo(PEGON, "porrazo")]
    informe = team_preview(mios, suyos, DEX, bring=2)
    assert len(informe.bring) == 2
    assert informe.bring == tuple(p.species for p in informe.ranking[:2])


def aperturas(mios, suyos, candidatos=None):  # type: ignore[no-untyped-def]
    """Atajo: el informe entero y, de él, la guía de aperturas."""
    informe = team_preview(mios, suyos, DEX)
    if candidatos is None:
        return informe.leads
    return lead_guide(informe.pairs, candidatos)


def test_cubre_al_rival_si_le_gana_cualquiera_de_los_dos() -> None:
    """Sales de dos en dos: basta con que uno de ellos responda."""
    mios = [equipo(MURO, "caricia"), equipo(PEGON, "porrazo")]
    guia = aperturas(mios, [equipo(MURO, "caricia")], ["muro", "pegon"])
    assert guia[0].covered == ("muro",)


def test_la_amenaza_es_la_que_gana_a_los_dos() -> None:
    """Un rival que solo gana a uno no amenaza la apertura: para eso vas dos."""
    mios = [equipo(MURO, "caricia"), equipo(LENTO_PEGON, "porrazo")]
    guia = aperturas(mios, [equipo(PEGON, "porrazo")], ["muro", "lentopegon"])
    assert guia[0].threats == ("pegon",)

    medios = [equipo(MURO, "caricia"), equipo(PEGON, "porrazo")]
    otra = aperturas(medios, [equipo(PEGON, "porrazo")], ["muro", "pegon"])
    assert otra[0].threats == ()


def test_el_peligro_es_la_amenaza_que_ademas_mueve_antes() -> None:
    """Ganar a los dos yendo delante es perder la partida en el turno uno."""
    mios = [equipo(MURO, "caricia"), equipo(LENTO_PEGON, "porrazo")]
    apertura = aperturas(mios, [equipo(PEGON, "porrazo")], ["muro", "lentopegon"])[0]
    assert apertura.outsped == ("pegon",)
    assert apertura.danger == ("pegon",)


def cruce(mio: str, suyo: str, veredicto: str, mi_vel: int, su_vel: int) -> Cruce:
    """Un cruce a mano: aquí solo importan el veredicto y las Velocidades."""
    return Cruce(
        mine=mio,
        theirs=suyo,
        outgoing=None,
        incoming=None,
        my_speed=mi_vel,
        their_speed=su_vel,
        verdict=veredicto,  # type: ignore[arg-type]
    )


def test_una_amenaza_lenta_no_es_un_peligro_de_salida() -> None:
    """Que te gane a los dos duele menos si puedes pegar tú primero."""
    guia = lead_guide(
        [
            cruce("a", "x", "pierdo", 150, 100),
            cruce("b", "x", "pierdo", 140, 100),
        ],
        ["a", "b"],
    )
    assert guia[0].threats == ("x",)
    assert guia[0].outsped == ()
    assert guia[0].danger == ()


def test_empatar_en_velocidad_no_es_ir_ni_delante_ni_detras() -> None:
    """Un empate es una moneda al aire; no cuenta para ninguno de los dos lados."""
    guia = lead_guide(
        [
            cruce("a", "x", "justo", 100, 100),
            cruce("b", "x", "justo", 100, 100),
        ],
        ["a", "b"],
    )
    assert guia[0].faster == ()
    assert guia[0].outsped == ()


def test_la_amenaza_pesa_mas_que_la_cobertura() -> None:
    """Dos cubiertos no compensan a uno que se lleva a los dos por delante."""
    mios = [equipo(PEGON, "porrazo"), equipo(MURO, "caricia"), equipo(LENTO_PEGON, "porrazo")]
    suyos = [equipo(MURO, "caricia"), equipo(LENTO_PEGON, "porrazo"), equipo(PEGON, "porrazo")]
    guia = aperturas(mios, suyos, ["pegon", "muro", "lentopegon"])
    por_pareja = {a.pair: a for a in guia}
    floja = por_pareja[("muro", "lentopegon")]
    assert floja.threats  # Pegón se lleva a los dos.
    assert floja.score < por_pareja[("pegon", "muro")].score
    assert guia[0].score >= guia[-1].score


def test_con_menos_de_dos_candidatos_no_hay_guia() -> None:
    mios = [equipo(PEGON, "porrazo")]
    assert aperturas(mios, [equipo(MURO, "caricia")]) == ()


def test_una_pareja_no_sale_dos_veces() -> None:
    mios = [equipo(PEGON, "porrazo"), equipo(MURO, "caricia")]
    guia = aperturas(mios, [equipo(MURO, "caricia")], ["pegon", "muro", "pegon"])
    assert [a.pair for a in guia] == [("pegon", "muro")]


def test_la_guia_sale_de_los_cuatro_que_llevas() -> None:
    """Sin pedirle nada: el informe ya trae las parejas de su propia sugerencia."""
    mios = [equipo(PEGON, "porrazo"), equipo(MURO, "caricia"), equipo(LENTO_PEGON, "porrazo")]
    informe = team_preview(mios, [equipo(MURO, "caricia")], DEX, bring=2)
    assert len(informe.leads) == 1
    assert set(informe.leads[0].pair) == set(informe.bring)


def test_el_orden_de_las_aperturas_es_el_mismo_siempre() -> None:
    mios = [equipo(PEGON, "porrazo"), equipo(MURO, "caricia"), equipo(LENTO_PEGON, "porrazo")]
    suyos = [equipo(MURO, "caricia"), equipo(PEGON, "porrazo")]
    primero = [a.pair for a in team_preview(mios, suyos, DEX).leads]
    for _ in range(5):
        assert [a.pair for a in team_preview(mios, suyos, DEX).leads] == primero


def test_el_orden_es_el_mismo_siempre() -> None:
    """Dos empatados no pueden salir hoy en un orden y mañana en otro.

    Si la sugerencia bailara entre recargas, no se podría confiar en ella.
    """
    mios = [equipo(PEGON, "porrazo"), equipo(PEGON, "porrazo")]
    suyos = [equipo(MURO, "caricia")]
    primero = team_preview(mios, suyos, DEX).bring
    for _ in range(5):
        assert team_preview(mios, suyos, DEX).bring == primero
