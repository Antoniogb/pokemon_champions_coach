"""Guía de uso del equipo: qué hace cada uno y qué parejas pegan (RF-26)."""

from __future__ import annotations

from typing import Any, cast

from champions_coach.memdex import MemoryDex
from champions_coach.models import Move, PokemonSet, Species, StatTable, Team
from champions_coach.render import render_synergy
from champions_coach.reports.synergy import PairSynergy, SynergyReport, synergy_report


def especie(id_: str, *tipos: str, spe: int = 80) -> Species:
    return Species(
        id=id_,
        name=id_.capitalize(),
        types=tipos,
        base_stats=StatTable(hp=80, atk=80, def_=80, spa=80, spd=80, spe=spe),
    )


DEX = MemoryDex(
    species=[
        especie("garchomp", "dragon", "ground", spe=102),
        especie("dragonite", "dragon", "flying", spe=80),
        especie("incineroar", "fire", "dark", spe=60),
        especie("amoonguss", "grass", "poison", spe=30),
    ],
    moves=[
        Move(id="earthquake", name="Earthquake", type="ground", category="physical", power=100),
        Move(id="flareblitz", name="Flare Blitz", type="fire", category="physical", power=120),
        Move(id="fakeout", name="Fake Out", type="normal", category="physical", power=40),
        Move(id="protect", name="Protect", type="normal", category="status"),
    ],
)


def equipo(*miembros: PokemonSet) -> Team:
    return Team(regulation="TEST", members=miembros)


def miembro(species: str, *moves: str) -> PokemonSet:
    return PokemonSet(species=species, moves=moves)


def ficha(informe: SynergyReport, species: str) -> Any:
    return next(m for m in informe.members if m.species == species)


def pareja(informe: SynergyReport, a: str, b: str) -> PairSynergy:
    return next(
        p
        for p in informe.pairs
        if {p.species_a, p.species_b} == {a, b}
    )


class UsoDeJuguete:
    """Lo justo de `MetaStats` que mira la guía: con quién se juega cada uno."""

    def __init__(self, tabla: dict[str, list[tuple[str, float]]]) -> None:
        self.tabla = tabla

    def teammates(self, species_id: str, limit: int = 10) -> list[tuple[str, float]]:
        return self.tabla.get(species_id, [])[:limit]


# --- Cada miembro, por separado -------------------------------------------


def test_dice_a_que_puede_entrar_y_a_que_es_inmune() -> None:
    informe = synergy_report(equipo(miembro("garchomp", "earthquake")), DEX)
    chomp = ficha(informe, "garchomp")
    # Tierra no recibe Eléctrico: la entrada más clara que hay.
    assert "electric" in chomp.immune_to
    assert "electric" in chomp.switch_into
    assert "ice" in chomp.weak_to
    # El x4 va aparte porque no es lo mismo: eso te mata de un golpe.
    assert chomp.quad_to == ("ice",)
    assert set(chomp.quad_to) <= set(chomp.weak_to)


def test_lo_que_amenaza_sale_de_los_ataques_que_lleva_de_verdad() -> None:
    """No de los que podría aprender: de los cuatro que tiene puestos."""
    con_terremoto = synergy_report(equipo(miembro("garchomp", "earthquake")), DEX)
    sin_nada = synergy_report(equipo(miembro("garchomp", "protect")), DEX)
    assert "steel" in ficha(con_terremoto, "garchomp").threatens
    assert ficha(sin_nada, "garchomp").threatens == ()


def test_los_roles_vienen_del_set() -> None:
    informe = synergy_report(equipo(miembro("incineroar", "fakeout", "flareblitz")), DEX)
    assert "fake_out" in ficha(informe, "incineroar").roles
    assert "Fake Out" in ficha(informe, "incineroar").roles_es


def test_el_orden_de_velocidad_va_de_mas_rapido_a_mas_lento() -> None:
    informe = synergy_report(
        equipo(miembro("amoonguss"), miembro("garchomp"), miembro("incineroar")), DEX
    )
    velocidades = {m.member: m.speed for m in informe.members}
    orden = [velocidades[i] for i in informe.speed_order]
    assert orden == sorted(orden, reverse=True)
    assert informe.speed_order[0] == 1, "Garchomp es el más rápido de los tres"


# --- Las parejas -----------------------------------------------------------


def test_uno_tapa_la_debilidad_del_otro() -> None:
    """Incineroar entra al Hielo que mata a Garchomp. Eso es una sinergia."""
    informe = synergy_report(
        equipo(miembro("garchomp", "earthquake"), miembro("incineroar", "flareblitz")), DEX
    )
    p = pareja(informe, "garchomp", "incineroar")
    assert "ice" in p.b_covers_a
    assert p.shared == ()


def test_compartir_debilidad_es_lo_que_hunde_una_pareja() -> None:
    informe = synergy_report(
        equipo(miembro("garchomp", "earthquake"), miembro("dragonite", "earthquake")), DEX
    )
    p = pareja(informe, "garchomp", "dragonite")
    assert set(p.shared) >= {"ice", "dragon", "fairy"}
    assert "ice" in p.shared_quad, "los dos reciben Hielo a x4"
    assert p.score < 0


def test_la_compartida_pesa_el_doble_que_la_tapada() -> None:
    """Dos dragones no son un núcleo por mucho que se tapen otra cosa."""
    informe = synergy_report(
        equipo(
            miembro("garchomp", "earthquake"),
            miembro("dragonite", "earthquake"),
            miembro("incineroar", "flareblitz"),
        ),
        DEX,
    )
    buena = pareja(informe, "garchomp", "incineroar")
    mala = pareja(informe, "garchomp", "dragonite")
    assert buena.score > mala.score
    assert mala.score == mala.covered - 2 * len(mala.shared)
    # El núcleo es siempre la primera, y los dos dragones nunca lo son.
    assert informe.core == (informe.pairs[0].a, informe.pairs[0].b)
    assert informe.core != (mala.a, mala.b)


def test_las_fragiles_son_las_que_comparten_debilidad() -> None:
    informe = synergy_report(
        equipo(
            miembro("garchomp", "earthquake"),
            miembro("dragonite", "earthquake"),
            miembro("incineroar", "flareblitz"),
        ),
        DEX,
    )
    assert informe.fragile == tuple(p for p in informe.pairs if p.shared)
    assert {"garchomp", "dragonite"} in [
        {p.species_a, p.species_b} for p in informe.fragile
    ]
    # Y la que no comparte nada se queda fuera, que es el punto.
    assert pareja(informe, "garchomp", "incineroar") not in informe.fragile


def test_se_cruzan_todas_las_parejas_una_sola_vez() -> None:
    informe = synergy_report(
        equipo(miembro("garchomp"), miembro("dragonite"), miembro("incineroar")), DEX
    )
    assert len(informe.pairs) == 3
    assert len({frozenset((p.a, p.b)) for p in informe.pairs}) == 3


def test_el_orden_de_las_parejas_no_baila() -> None:
    uno = equipo(miembro("garchomp"), miembro("dragonite"), miembro("incineroar"))
    primero = [(p.a, p.b) for p in synergy_report(uno, DEX).pairs]
    for _ in range(5):
        assert [(p.a, p.b) for p in synergy_report(uno, DEX).pairs] == primero


# --- Datos de uso ----------------------------------------------------------


def test_sin_datos_de_uso_no_se_inventa_cuanto_se_juegan_juntos() -> None:
    informe = synergy_report(
        equipo(miembro("garchomp"), miembro("incineroar")), DEX
    )
    assert pareja(informe, "garchomp", "incineroar").together is None


def test_cuanto_se_juegan_juntos_sale_de_los_datos_de_uso() -> None:
    uso = UsoDeJuguete({"garchomp": [("incineroar", 0.412)]})
    informe = synergy_report(
        equipo(miembro("garchomp"), miembro("incineroar")), DEX, cast(Any, uso)
    )
    assert pareja(informe, "garchomp", "incineroar").together == 0.412


def test_se_mira_en_las_dos_direcciones() -> None:
    """El dato es asimétrico: el raro lleva al popular, no al revés."""
    uso = UsoDeJuguete({"incineroar": [("garchomp", 0.125)]})
    informe = synergy_report(
        equipo(miembro("garchomp"), miembro("incineroar")), DEX, cast(Any, uso)
    )
    assert pareja(informe, "garchomp", "incineroar").together == 0.125


# --- Lo que no se puede mirar ---------------------------------------------


def test_un_pokemon_que_no_esta_en_la_bd_se_dice_y_se_deja_fuera() -> None:
    informe = synergy_report(
        equipo(miembro("garchomp"), miembro("pikablu"), miembro("incineroar")), DEX
    )
    assert [m.species for m in informe.members] == ["garchomp", "incineroar"]
    assert len(informe.pairs) == 1
    assert any("pikablu" in x for x in informe.unchecked)


def test_un_movimiento_desconocido_no_cuenta_para_lo_que_amenaza() -> None:
    informe = synergy_report(equipo(miembro("garchomp", "hiperrayo")), DEX)
    assert ficha(informe, "garchomp").threatens == ()
    assert any("hiperrayo" in x for x in informe.unchecked)


def test_con_un_solo_miembro_no_hay_parejas_ni_nucleo() -> None:
    informe = synergy_report(equipo(miembro("garchomp")), DEX)
    assert informe.pairs == ()
    assert informe.core is None
    assert len(informe.members) == 1


# --- El texto que ve el LLM (y que ve una persona) ------------------------
#
# `render.py` no tiene tests en el resto del proyecto, pero aquí sí: la tasa
# de "juntos" viene en 0-1 y escribí el render multiplicando por nada, así que
# decía "juntos el 0.4%" donde eran el 41 %. Un test barato tapa ese agujero.


def test_el_texto_dice_el_porcentaje_en_la_escala_correcta() -> None:
    uso = UsoDeJuguete({"garchomp": [("incineroar", 0.412)]})
    informe = synergy_report(
        equipo(miembro("garchomp", "earthquake"), miembro("incineroar", "flareblitz")),
        DEX,
        cast(Any, uso),
    )
    texto = render_synergy(informe)
    assert "41.2%" in texto
    assert "0.4%" not in texto


def test_el_texto_avisa_de_lo_que_no_hay_que_sacar_junto() -> None:
    informe = synergy_report(
        equipo(miembro("garchomp", "earthquake"), miembro("dragonite", "earthquake")), DEX
    )
    texto = render_synergy(informe)
    assert "No sacar juntos" in texto
    assert "Hielo" in texto
    assert "no de secuencias" in texto, "el aviso va siempre, no solo en la web"


def test_con_un_solo_miembro_el_texto_lo_dice_y_no_se_rompe() -> None:
    texto = render_synergy(synergy_report(equipo(miembro("garchomp")), DEX))
    assert "más de un Pokémon" in texto
