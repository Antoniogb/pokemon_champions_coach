"""Tests del informe de tipos (RF-06)."""

from __future__ import annotations

from champions_coach.memdex import MemoryDex
from champions_coach.models import Move, PokemonSet, Species, StatTable, Team
from champions_coach.reports.types import (
    OffensiveCoverage,
    TypeExposure,
    TypeReport,
    type_report,
)
from champions_coach.typechart import TYPES


def especie(id_: str, *tipos: str) -> Species:
    return Species(id=id_, name=id_.capitalize(), types=tipos, base_stats=StatTable())


DEX = MemoryDex(
    species=[
        especie("garchomp", "dragon", "ground"),
        especie("dragonite", "dragon", "flying"),
        especie("amoonguss", "grass", "poison"),
        especie("incineroar", "fire", "dark"),
        especie("fluttermane", "ghost", "fairy"),
        especie("rotomwash", "electric", "water"),
        especie("ironhands", "fighting", "electric"),
    ],
    moves=[
        Move(id="earthquake", name="Earthquake", type="ground", category="physical", power=100),
        Move(id="icywind", name="Icy Wind", type="ice", category="special", power=55),
        Move(id="moonblast", name="Moonblast", type="fairy", category="special", power=95),
        Move(id="knockoff", name="Knock Off", type="dark", category="physical", power=65),
        Move(id="flareblitz", name="Flare Blitz", type="fire", category="physical", power=120),
        Move(id="drainpunch", name="Drain Punch", type="fighting", category="physical", power=75),
        Move(id="protect", name="Protect", type="normal", category="status"),
        Move(id="spore", name="Spore", type="grass", category="status"),
    ],
)


def equipo(*miembros: PokemonSet) -> Team:
    return Team(regulation="TEST", members=miembros)


def miembro(species: str, *moves: str, ability: str | None = None) -> PokemonSet:
    return PokemonSet(species=species, moves=moves, ability=ability)


def debilidad(informe: TypeReport, tipo: str) -> TypeExposure | None:
    return next((e for e in informe.weaknesses if e.type == tipo), None)


def resistencia(informe: TypeReport, tipo: str) -> TypeExposure | None:
    return next((e for e in informe.resistances if e.type == tipo), None)


def cobertura(informe: TypeReport, tipo: str) -> OffensiveCoverage | None:
    return next((c for c in informe.coverage if c.type == tipo), None)


# --- Debilidades ----------------------------------------------------------


def test_debilidad_compartida() -> None:
    informe = type_report(equipo(miembro("garchomp"), miembro("dragonite")), DEX)
    hielo = debilidad(informe, "ice")
    assert hielo is not None
    assert hielo.count == 2
    assert hielo.worst == 4.0


def test_marca_las_debilidades_x4() -> None:
    informe = type_report(equipo(miembro("garchomp"), miembro("amoonguss")), DEX)
    hielo = debilidad(informe, "ice")
    assert hielo is not None
    assert hielo.quad == ("garchomp",)  # amoonguss la recibe x2, no x4


def test_las_debilidades_van_de_mas_grave_a_menos() -> None:
    informe = type_report(
        equipo(miembro("garchomp"), miembro("dragonite"), miembro("amoonguss")), DEX
    )
    cuentas = [e.count for e in informe.weaknesses]
    assert cuentas == sorted(cuentas, reverse=True)
    assert informe.weaknesses[0].type == "ice"  # la comparten los tres


def test_shared_weaknesses_filtra_por_minimo() -> None:
    informe = type_report(equipo(miembro("garchomp"), miembro("amoonguss")), DEX)
    assert all(e.count >= 2 for e in informe.shared_weaknesses(2))
    assert {e.type for e in informe.shared_weaknesses(2)} <= {e.type for e in informe.weaknesses}


# --- Habilidades ----------------------------------------------------------


def test_la_habilidad_cambia_lo_que_entra() -> None:
    """Rotom-Wash es x2 a Tierra, pero con Levitación es inmune."""
    sin_habilidad = type_report(equipo(miembro("rotomwash")), DEX)
    assert debilidad(sin_habilidad, "ground") is not None

    con_levitate = type_report(equipo(miembro("rotomwash", ability="levitate")), DEX)
    assert debilidad(con_levitate, "ground") is None
    tierra = resistencia(con_levitate, "ground")
    assert tierra is not None
    assert tierra.immune == ("rotomwash",)


# --- Resistencias ---------------------------------------------------------


def test_las_inmunidades_cuentan_como_resistencia() -> None:
    informe = type_report(equipo(miembro("garchomp")), DEX)
    electrico = resistencia(informe, "electric")
    assert electrico is not None
    assert electrico.worst == 0.0
    assert electrico.immune == ("garchomp",)


def test_un_tipo_neutro_no_sale_en_ninguna_lista() -> None:
    informe = type_report(equipo(miembro("garchomp")), DEX)
    assert debilidad(informe, "grass") is None
    assert resistencia(informe, "grass") is None


# --- Cobertura ofensiva ---------------------------------------------------


def test_cobertura() -> None:
    informe = type_report(equipo(miembro("garchomp", "earthquake")), DEX)
    acero = cobertura(informe, "steel")
    assert acero is not None
    assert acero.covered
    assert acero.members == (0,)
    assert acero.moves == ("earthquake",)


def test_tipos_sin_cubrir() -> None:
    informe = type_report(equipo(miembro("garchomp", "earthquake")), DEX)
    # Terremoto pega súper eficaz a 5 tipos; los otros 13 quedan sin cubrir.
    assert set(informe.uncovered) == set(TYPES) - {"fire", "electric", "poison", "rock", "steel"}


def test_los_movimientos_de_estado_no_cubren() -> None:
    informe = type_report(equipo(miembro("amoonguss", "spore", "protect")), DEX)
    assert set(informe.uncovered) == set(TYPES)


def test_sin_movimientos_no_se_cubre_nada() -> None:
    informe = type_report(equipo(miembro("garchomp")), DEX)
    assert set(informe.uncovered) == set(TYPES)


def test_varios_miembros_cubren_el_mismo_tipo() -> None:
    informe = type_report(
        equipo(miembro("garchomp", "earthquake"), miembro("ironhands", "drainpunch")), DEX
    )
    acero = cobertura(informe, "steel")
    assert acero is not None
    assert acero.members == (0, 1)
    assert set(acero.moves) == {"earthquake", "drainpunch"}


# --- Datos que faltan -----------------------------------------------------


def test_especie_desconocida_no_entra_pero_se_dice() -> None:
    informe = type_report(equipo(miembro("garchomp"), miembro("pikablu")), DEX)
    assert any("pikablu" in m for m in informe.unchecked)
    hielo = debilidad(informe, "ice")
    assert hielo is not None
    assert hielo.count == 1  # solo garchomp


def test_movimiento_desconocido_no_cuenta_pero_se_dice() -> None:
    informe = type_report(equipo(miembro("garchomp", "earthquake", "inventado")), DEX)
    assert any("inventado" in m for m in informe.unchecked)
    acero = cobertura(informe, "steel")
    assert acero is not None
    assert acero.moves == ("earthquake",)


def test_tipo_desconocido_en_la_especie() -> None:
    dex = MemoryDex(species=[especie("cosa", "luz")])
    informe = type_report(equipo(miembro("cosa")), dex)
    assert informe.weaknesses == ()
    assert any("no reconozco" in m for m in informe.unchecked)


def test_no_se_repiten_los_avisos() -> None:
    informe = type_report(
        equipo(miembro("garchomp", "inventado"), miembro("dragonite", "inventado")), DEX
    )
    assert len(informe.unchecked) == len(set(informe.unchecked))


def test_equipo_entero_sin_datos() -> None:
    informe = type_report(equipo(miembro("pikablu")), MemoryDex())
    assert informe.weaknesses == ()
    assert informe.resistances == ()
    assert set(informe.uncovered) == set(TYPES)
    assert informe.unchecked
