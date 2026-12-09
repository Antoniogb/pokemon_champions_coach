"""Tests de la clasificación del meta y del informe (RF-08)."""

from __future__ import annotations

import sqlite3
import urllib.error
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from champions_coach.ingest import usage
from champions_coach.ingest.sources import SourceError
from champions_coach.ingest.usage import months_back, parse_chaos
from champions_coach.memdex import MemoryDex
from champions_coach.meta import (
    FRINGE_MAX,
    LOCKED_MIN,
    MetaStats,
    Tier,
    classify,
    formato_legible,
)
from champions_coach.models import Move, PokemonSet, Species, StatTable, Team
from champions_coach.reports.meta import meta_report
from tests.test_ingest import construir

# --- Clasificación --------------------------------------------------------


@pytest.mark.parametrize(
    ("tasa", "esperado"),
    [
        (1.0, Tier.LOCKED),
        (LOCKED_MIN, Tier.LOCKED),
        (0.79, Tier.CONTESTED),
        (0.5, Tier.CONTESTED),
        (FRINGE_MAX + 0.01, Tier.CONTESTED),
        (FRINGE_MAX, Tier.FRINGE),
        (0.001, Tier.FRINGE),
    ],
)
def test_classify(tasa: float, esperado: Tier) -> None:
    assert classify(tasa) is esperado


# --- Parseo del chaos -----------------------------------------------------


CHAOS = {
    "info": {
        "metagame": "gen9championsvgc2026regmc",
        "cutoff": 1630,
        "number of battles": 1000,
    },
    "data": {
        "Garchomp": {
            "usage": 0.20,
            "Raw count": 400,
            "Abilities": {"roughskin": 90.0, "sandveil": 10.0},
            "Items": {"lifeorb": 60.0, "choicescarf": 40.0},
            "Moves": {"earthquake": 100.0, "protect": 60.0, "dragonclaw": 5.0},
            "Spreads": {"Adamant:0/32/0/0/0/32": 80.0, "Jolly:4/28/0/0/2/32": 20.0},
            "Teammates": {"Incineroar": 40.0},
            "Checks and Counters": {"Incineroar": {"n": 10.0, "p": 0.5, "d": 0.01}},
        },
        "Incineroar": {
            "usage": 0.30,
            "Raw count": 600,
            "Abilities": {"intimidate": 100.0},
            "Items": {"assaultvest": 100.0},
            "Moves": {"fakeout": 95.0, "knockoff": 90.0},
            "Spreads": {"Careful:32/0/0/0/32/2": 100.0},
            "Teammates": {},
            "Checks and Counters": {},
        },
    },
}


def test_parse_chaos() -> None:
    snapshot = parse_chaos(CHAOS, month="2026-10", cutoff=1630, format_id="x")
    assert snapshot.battles == 1000
    assert snapshot.format_id == "gen9championsvgc2026regmc"
    garchomp = next(e for e in snapshot.entries if e.species_id == "garchomp")
    # El denominador es la suma de habilidades: 100.
    assert garchomp.options["ability"]["roughskin"] == pytest.approx(0.90)
    assert garchomp.options["move"]["earthquake"] == pytest.approx(1.00)
    assert garchomp.options["move"]["dragonclaw"] == pytest.approx(0.05)


def test_los_spreads_no_se_normalizan() -> None:
    """Un reparto es una cadena con formato, no un identificador."""
    snapshot = parse_chaos(CHAOS, month="2026-10", cutoff=1630, format_id="x")
    garchomp = next(e for e in snapshot.entries if e.species_id == "garchomp")
    assert "Adamant:0/32/0/0/0/32" in garchomp.options["spread"]


def test_el_orden_es_por_uso() -> None:
    snapshot = parse_chaos(CHAOS, month="2026-10", cutoff=1630, format_id="x")
    assert [e.species_id for e in snapshot.ranked()] == ["incineroar", "garchomp"]


def test_months_back() -> None:
    assert months_back(date(2026, 2, 5), 4) == ["2026-02", "2026-01", "2025-12", "2025-11"]


# --- BD con estadísticas --------------------------------------------------

ESPECIES = [
    Species(
        id="garchomp",
        name="Garchomp",
        types=("dragon", "ground"),
        base_stats=StatTable(hp=108, atk=130),
    ),
    Species(
        id="incineroar",
        name="Incineroar",
        types=("fire", "dark"),
        base_stats=StatTable(hp=95, atk=115),
    ),
]
MOVIMIENTOS = [
    Move(id="earthquake", name="Earthquake", type="ground", category="physical", power=100),
    Move(id="fakeout", name="Fake Out", type="normal", category="physical", power=40),
    Move(id="knockoff", name="Knock Off", type="dark", category="physical", power=65),
    Move(id="protect", name="Protect", type="normal", category="status"),
    Move(id="dragonclaw", name="Dragon Claw", type="dragon", category="physical", power=80),
    Move(id="icywind", name="Icy Wind", type="ice", category="special", power=55),
]
DEX = MemoryDex(species=ESPECIES, moves=MOVIMIENTOS)


@pytest.fixture
def bd_con_uso(tmp_path: Path) -> Path:
    """Una BD de juguete con las dos tablas de uso rellenas a mano."""
    ruta = construir(tmp_path)
    snapshot = parse_chaos(CHAOS, month="2026-10", cutoff=1630, format_id="x")
    conexion = sqlite3.connect(ruta)
    try:
        for posicion, entrada in enumerate(snapshot.ranked(), start=1):
            conexion.execute(
                "INSERT INTO usage (species_id, name, rank, usage, raw_count, weight) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    entrada.species_id,
                    entrada.name,
                    posicion,
                    entrada.usage,
                    entrada.raw_count,
                    entrada.weight,
                ),
            )
            for kind, valores in entrada.options.items():
                for valor, tasa in valores.items():
                    conexion.execute(
                        "INSERT INTO usage_options VALUES (?, ?, ?, ?)",
                        (entrada.species_id, kind, valor, tasa),
                    )
            for companero, tasa in entrada.teammates.items():
                conexion.execute(
                    "INSERT INTO usage_teammates VALUES (?, ?, ?)",
                    (entrada.species_id, companero, tasa),
                )
        conexion.executemany(
            "INSERT INTO meta VALUES (?, ?)",
            [
                ("usage_month", "2026-10"),
                ("usage_format", "gen9championsvgc2026regmc"),
                ("usage_cutoff", "1630"),
                ("usage_battles", "1000"),
            ],
        )
        conexion.commit()
    finally:
        conexion.close()
    return ruta


def equipo(*miembros: PokemonSet) -> Team:
    return Team(regulation="TEST", members=miembros)


# --- MetaStats ------------------------------------------------------------


def test_sin_estadisticas_no_esta_disponible(tmp_path: Path) -> None:
    with MetaStats(construir(tmp_path)) as stats:
        assert not stats.available
        assert stats.describe() == "sin estadísticas de uso"


def test_con_estadisticas(bd_con_uso: Path) -> None:
    with MetaStats(bd_con_uso) as stats:
        assert stats.available
        assert "2026-10" in stats.describe()
        assert "1630" in stats.describe()


def test_top(bd_con_uso: Path) -> None:
    with MetaStats(bd_con_uso) as stats:
        assert [e.species_id for e in stats.top(5)] == ["incineroar", "garchomp"]


def test_options_ordenadas_y_clasificadas(bd_con_uso: Path) -> None:
    with MetaStats(bd_con_uso) as stats:
        objetos = stats.options("garchomp", "item")
        assert [o.value for o in objetos] == ["lifeorb", "choicescarf"]
        assert all(o.tier is Tier.CONTESTED for o in objetos)

        habilidades = stats.options("garchomp", "ability")
        assert habilidades[0].value == "roughskin"
        assert habilidades[0].tier is Tier.LOCKED
        assert habilidades[1].tier is Tier.FRINGE


def test_rate_de_algo_que_no_se_ha_visto(bd_con_uso: Path) -> None:
    with MetaStats(bd_con_uso) as stats:
        assert stats.rate("garchomp", "move", "icywind") is None


def test_tipo_de_opcion_invalido(bd_con_uso: Path) -> None:
    with MetaStats(bd_con_uso) as stats, pytest.raises(ValueError, match="desconocido"):
        stats.options("garchomp", "inventado")


# --- meta_report ----------------------------------------------------------


def test_sin_estadisticas_el_informe_lo_dice(tmp_path: Path) -> None:
    with MetaStats(construir(tmp_path)) as stats:
        informe = meta_report(equipo(PokemonSet(species="garchomp")), DEX, stats)
    assert informe.members == ()
    assert any("no hay estadísticas" in m for m in informe.unchecked)


def test_encaje_de_un_set_tipico(bd_con_uso: Path) -> None:
    miembro = PokemonSet(
        species="garchomp",
        ability="roughskin",
        item="lifeorb",
        moves=("earthquake", "protect"),
        nature="adamant",
        sp=StatTable(atk=32, spe=32),
    )
    with MetaStats(bd_con_uso) as stats:
        informe = meta_report(equipo(miembro), DEX, stats)
    encaje = informe.members[0]
    assert encaje.rank == 2
    assert encaje.usage == pytest.approx(0.20)
    por_valor = {f.value: f for f in encaje.fits}
    assert por_valor["roughskin"].tier is Tier.LOCKED
    assert por_valor["lifeorb"].tier is Tier.CONTESTED
    assert por_valor["earthquake"].tier is Tier.LOCKED
    assert por_valor["Adamant:0/32/0/0/0/32"].tier is Tier.LOCKED


def test_una_opcion_que_no_se_ha_visto_nunca(bd_con_uso: Path) -> None:
    miembro = PokemonSet(species="garchomp", ability="roughskin", moves=("icywind",))
    with MetaStats(bd_con_uso) as stats:
        informe = meta_report(equipo(miembro), DEX, stats)
    sin_ver = {f.value for f in informe.members[0].unseen}
    assert "icywind" in sin_ver, "un movimiento que nadie juega no es lo mismo que uno raro"


def test_una_opcion_minoritaria_no_es_lo_mismo_que_inexistente(bd_con_uso: Path) -> None:
    miembro = PokemonSet(species="garchomp", ability="sandveil", moves=("dragonclaw",))
    with MetaStats(bd_con_uso) as stats:
        informe = meta_report(equipo(miembro), DEX, stats)
    encaje = informe.members[0]
    assert {f.value for f in encaje.fringe} == {"sandveil", "dragonclaw"}
    assert encaje.unseen == () or all(f.value != "sandveil" for f in encaje.unseen)


def test_un_pokemon_fuera_del_meta(bd_con_uso: Path) -> None:
    dex = MemoryDex(
        species=[
            *ESPECIES,
            Species(id="magikarp", name="Magikarp", types=("water",), base_stats=StatTable()),
        ],
        moves=MOVIMIENTOS,
    )
    with MetaStats(bd_con_uso) as stats:
        informe = meta_report(equipo(PokemonSet(species="magikarp")), dex, stats)
    assert informe.members[0].off_meta
    assert any("magikarp" in m for m in informe.unchecked)


# --- Amenazas -------------------------------------------------------------


def test_amenaza_a_la_que_no_le_pego(bd_con_uso: Path) -> None:
    """Un equipo sin nada súper eficaz contra Incineroar (fuego/siniestro)."""
    miembro = PokemonSet(species="garchomp", moves=("dragonclaw",))
    with MetaStats(bd_con_uso) as stats:
        informe = meta_report(equipo(miembro), DEX, stats)
    incineroar = next(t for t in informe.threats if t.species == "incineroar")
    assert not incineroar.can_hit
    assert "súper eficaz" in incineroar.reason


def test_amenaza_a_la_que_si_le_pego(bd_con_uso: Path) -> None:
    """Terremoto es súper eficaz contra Incineroar."""
    miembro = PokemonSet(species="garchomp", moves=("earthquake",))
    with MetaStats(bd_con_uso) as stats:
        informe = meta_report(equipo(miembro), DEX, stats)
    incineroar = next(t for t in informe.threats if t.species == "incineroar")
    assert incineroar.can_hit


def test_los_tipos_de_ataque_salen_de_los_movimientos_reales(bd_con_uso: Path) -> None:
    """Incineroar lleva Fake Out y Knock Off: normal y siniestro, no fuego."""
    with MetaStats(bd_con_uso) as stats:
        informe = meta_report(equipo(PokemonSet(species="garchomp")), DEX, stats)
    incineroar = next(t for t in informe.threats if t.species == "incineroar")
    assert set(incineroar.attacking_types) == {"normal", "dark"}


def test_unanswered_filtra(bd_con_uso: Path) -> None:
    miembro = PokemonSet(species="garchomp", moves=("earthquake",))
    with MetaStats(bd_con_uso) as stats:
        informe = meta_report(equipo(miembro), DEX, stats)
    assert all(not (t.can_hit and t.can_wall) for t in informe.unanswered)


def test_el_informe_dice_de_donde_salen_las_cifras(bd_con_uso: Path) -> None:
    """RF-08: toda cifra tiene que ser trazable a un registro de la BD."""
    with MetaStats(bd_con_uso) as stats:
        informe = meta_report(equipo(PokemonSet(species="garchomp")), DEX, stats)
    # El formato, como lo dice la gente: la traducción es reversible y el id
    # crudo sigue en `MetaStats.info()`, así que no se pierde la pista.
    assert "VGC 2026 Reg M-C" in informe.source
    assert "2026-10" in informe.source


# --- Recorte de repartos --------------------------------------------------


def test_los_repartos_raros_se_recortan() -> None:
    crudo = {
        "info": {"metagame": "x", "cutoff": 0, "number of battles": 1},
        "data": {
            "Garchomp": {
                "usage": 0.1,
                "Raw count": 1,
                "Abilities": {"roughskin": 1000.0},
                "Items": {"lifeorb": 1000.0},
                "Moves": {"earthquake": 1000.0},
                "Spreads": {"Adamant:0/32/0/0/0/32": 990.0, "Jolly:1/1/1/1/1/1": 1.0},
                "Teammates": {},
                "Checks and Counters": {},
            }
        },
    }
    snapshot = parse_chaos(crudo, month="m", cutoff=0, format_id="x", spread_min_rate=0.01)
    repartos = snapshot.entries[0].options["spread"]
    assert "Adamant:0/32/0/0/0/32" in repartos
    assert "Jolly:1/1/1/1/1/1" not in repartos, "el 0,1 % se recorta"
    # Lo que no son repartos se guarda entero.
    assert snapshot.entries[0].options["move"]["earthquake"] == pytest.approx(1.0)


def test_un_reparto_recortado_no_es_un_reparto_inexistente(bd_con_uso: Path) -> None:
    """La distinción que evita decir "nadie juega esto" cuando no lo sabemos."""
    import sqlite3 as sq

    conexion = sq.connect(bd_con_uso)
    try:
        conexion.execute("INSERT INTO meta VALUES ('usage_spread_min_rate', '0.01')")
        conexion.commit()
    finally:
        conexion.close()

    miembro = PokemonSet(
        species="garchomp", ability="roughskin", nature="serious", sp=StatTable(hp=1)
    )
    with MetaStats(bd_con_uso) as stats:
        assert stats.spread_threshold == 0.01
        informe = meta_report(equipo(miembro), DEX, stats)
    reparto = next(f for f in informe.members[0].fits if f.kind == "spread")
    assert reparto.rate is None
    assert reparto.below_threshold
    assert not reparto.unseen, "no se ha visto NO es lo mismo que no se ha guardado"


def test_sin_umbral_un_reparto_que_falta_si_es_inexistente(bd_con_uso: Path) -> None:
    miembro = PokemonSet(
        species="garchomp", ability="roughskin", nature="serious", sp=StatTable(hp=1)
    )
    with MetaStats(bd_con_uso) as stats:
        assert stats.spread_threshold == 0.0
        informe = meta_report(equipo(miembro), DEX, stats)
    reparto = next(f for f in informe.members[0].fits if f.kind == "spread")
    assert reparto.unseen


# --- Qué formato de estadísticas se pide ----------------------------------


def _chaos_404(url: str) -> Any:
    raise urllib.error.HTTPError(url, 404, "Not Found", None, None)  # type: ignore[arg-type]


def test_cae_al_formato_anterior_mientras_el_nuevo_no_existe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """M-D acaba de empezar: Smogon publica por meses y aún no tiene el suyo.

    Sin esto habría que elegir entre quedarse en M-C para siempre o quedarse
    sin estadísticas, que es quedarse sin amenazas, sin candidatos y sin sets.
    """
    pedidas: list[str] = []

    def falso(url: str) -> Any:
        pedidas.append(url)
        if "regmd" in url:
            return _chaos_404(url)
        return CHAOS

    monkeypatch.setattr(usage, "_get_json", falso)
    snapshot = usage.fetch_latest_chain(
        ["gen9championsvgc2026regmd", "gen9championsvgc2026regmc"],
        today=date(2026, 12, 3),
        max_back=2,
    )

    assert snapshot.format_id == "gen9championsvgc2026regmc"
    assert any("regmd" in u for u in pedidas), "la nueva se prueba primero"


def test_si_no_hay_de_ningun_formato_se_dice_cuales(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(usage, "_get_json", _chaos_404)
    with pytest.raises(SourceError, match="ninguno de los formatos"):
        usage.fetch_latest_chain(["unoquenoexiste", "otroquetampoco"], max_back=1)


def test_el_formato_crudo_se_lee_como_lo_dice_la_gente() -> None:
    """`gen9championsvgc2026regmc` es trazable pero ilegible, y es lo primero
    que se lee del informe. La traducción es reversible: no se pierde de
    dónde salen las cifras."""
    assert formato_legible("gen9championsvgc2026regmc") == "VGC 2026 Reg M-C"
    assert formato_legible("gen9championsvgc2026regh") == "VGC 2026 Reg H"


def test_un_formato_con_otra_forma_se_deja_como_esta() -> None:
    """Más feo, pero nunca mentira."""
    assert formato_legible("gen9vgc2024regg") == "gen9vgc2024regg"
    assert formato_legible("") == ""
