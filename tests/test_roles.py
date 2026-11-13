"""Tests del vocabulario de roles y del informe (RF-07)."""

from __future__ import annotations

from pathlib import Path

import pytest

from champions_coach.memdex import MemoryDex
from champions_coach.models import Move, PokemonSet, Species, StatTable, Team
from champions_coach.reports.roles import RoleCoverage, RoleReport, role_report
from champions_coach.roles import (
    HIGH,
    LOW,
    MEDIUM,
    RoleCatalog,
    RolesFileError,
    StatBenchmarks,
    load_roles,
    validate_catalog,
)

CATALOGO = load_roles()

ROLES_OBLIGATORIOS = (
    "fake_out",
    "speed_control",
    "redirection",
    "intimidate",
    "weather",
    "terrain",
    "protection",
    "support",
    "pivot",
)


def equipo(*miembros: PokemonSet) -> Team:
    return Team(regulation="TEST", members=miembros)


def miembro(
    species: str, *moves: str, ability: str | None = None, item: str | None = None
) -> PokemonSet:
    return PokemonSet(species=species, moves=moves, ability=ability, item=item)


def rol(informe: RoleReport, nombre: str) -> RoleCoverage | None:
    return next((c for c in informe.coverage if c.role == nombre), None)


# --- Vocabulario ----------------------------------------------------------


def test_el_vocabulario_trae_los_roles_que_pide_el_requisito() -> None:
    assert set(CATALOGO.roles) == set(ROLES_OBLIGATORIOS)


def test_todos_los_roles_tienen_nombre_en_espanol() -> None:
    for nombre, definicion in CATALOGO.roles.items():
        assert definicion.name_es, nombre
        assert definicion.description, nombre


def test_todos_los_roles_se_activan_con_algo() -> None:
    """Un rol sin movimientos, ni habilidades, ni objetos no se detectaría nunca."""
    for nombre, definicion in CATALOGO.roles.items():
        assert definicion.all_ids(), nombre


def test_los_identificadores_estan_normalizados() -> None:
    """Todo en minúsculas y sin espacios, como los IDs de Showdown."""
    for definicion in CATALOGO.roles.values():
        for identificador in definicion.all_ids():
            assert identificador.isalnum(), identificador
            assert identificador.islower(), identificador


def test_json_invalido(tmp_path: Path) -> None:
    fichero = tmp_path / "roles.json"
    fichero.write_text("{esto no es json", encoding="utf-8")
    with pytest.raises(RolesFileError, match="no es válido"):
        load_roles(fichero)


def test_fichero_que_no_existe(tmp_path: Path) -> None:
    with pytest.raises(RolesFileError, match="no existe"):
        load_roles(tmp_path / "nope.json")


def test_validate_catalog_canta_los_movimientos_que_la_bd_no_conoce() -> None:
    """La red de seguridad: el vocabulario está escrito a mano."""
    dex = MemoryDex(moves=[Move(id="protect", name="Protect", type="normal", category="status")])
    desconocidos = validate_catalog(CATALOGO, dex)
    assert "fake_out: fakeout" in desconocidos
    assert "protection: protect" not in desconocidos
    assert "protection: detect" in desconocidos  # ese sí falta


def test_validate_catalog_no_canta_nada_si_la_bd_lo_tiene_todo() -> None:
    todos = {m for r in CATALOGO.roles.values() for m in r.moves}
    dex = MemoryDex(moves=[Move(id=m, name=m, type="normal", category="status") for m in todos])
    assert validate_catalog(CATALOGO, dex) == ()


# --- Detección de roles ---------------------------------------------------


def test_detecta_por_movimiento() -> None:
    informe = role_report(equipo(miembro("incineroar", "fakeout", "knockoff")))
    fake_out = rol(informe, "fake_out")
    assert fake_out is not None
    assert fake_out.covered
    assert fake_out.members[0].via == ("fakeout",)


def test_detecta_por_habilidad() -> None:
    informe = role_report(equipo(miembro("incineroar", "knockoff", ability="intimidate")))
    intimidacion = rol(informe, "intimidate")
    assert intimidacion is not None
    assert intimidacion.members[0].via == ("intimidate",)


def test_detecta_por_objeto() -> None:
    """Con un vocabulario propio: en M-C ningún rol se define por un objeto.

    Light Clay y Room Service, que serían los candidatos obvios, no existen en
    Champions. El mecanismo sigue estando y hay que probarlo.
    """
    catalogo = RoleCatalog.model_validate(
        {"roles": {"screens": {"name_es": "Pantallas", "items": ["lightclay"]}}}
    )
    informe = role_report(
        equipo(miembro("grimmsnarl", "reflect", item="lightclay")), catalog=catalogo
    )
    pantallas = rol(informe, "screens")
    assert pantallas is not None
    assert pantallas.members[0].via == ("lightclay",)


def test_un_movimiento_puede_activar_dos_roles() -> None:
    """Viento Afín es control de velocidad y también apoyo."""
    informe = role_report(equipo(miembro("tornadus", "tailwind")))
    assert "speed_control" in informe.covered_roles()
    assert "support" in informe.covered_roles()


def test_varios_miembros_cubren_el_mismo_rol() -> None:
    informe = role_report(equipo(miembro("incineroar", "protect"), miembro("amoonguss", "protect")))
    proteccion = rol(informe, "protection")
    assert proteccion is not None
    assert proteccion.count == 2


# --- Huecos ---------------------------------------------------------------


def test_equipo_sin_nada_no_cubre_ningun_rol() -> None:
    informe = role_report(equipo(miembro("garchomp", "earthquake", "dragonclaw")))
    assert set(informe.missing) == set(ROLES_OBLIGATORIOS)
    assert informe.covered_roles() == ()


def test_los_huecos_vienen_con_su_nombre() -> None:
    informe = role_report(equipo(miembro("garchomp", "earthquake")))
    assert "Fake Out" in informe.missing_names()
    assert "Control de velocidad" in informe.missing_names()


def test_cubrir_un_rol_lo_saca_de_los_huecos() -> None:
    informe = role_report(equipo(miembro("incineroar", "fakeout")))
    assert "fake_out" not in informe.missing
    assert "Fake Out" not in informe.missing_names()


def test_la_cobertura_lista_todos_los_roles_aunque_falten() -> None:
    informe = role_report(equipo(miembro("garchomp", "earthquake")))
    assert len(informe.coverage) == len(ROLES_OBLIGATORIOS)
    assert len(informe.gaps) == len(ROLES_OBLIGATORIOS)


def test_se_puede_pasar_un_vocabulario_propio() -> None:
    catalogo = RoleCatalog.model_validate(
        {"roles": {"inventado": {"name_es": "Inventado", "moves": ["earthquake"]}}}
    )
    informe = role_report(equipo(miembro("garchomp", "earthquake")), catalog=catalogo)
    assert informe.covered_roles() == ("inventado",)


# --- Etiquetas de stats ---------------------------------------------------

ROSTER = [
    Species(
        id=f"mon{i}",
        name=f"Mon {i}",
        types=("normal",),
        base_stats=StatTable(hp=i * 10, atk=i * 10, spa=i * 10, spe=i * 10),
        # `def` y `spd` se quedan a 0 a propósito: no se usan en estos tests.
    )
    for i in range(1, 11)
]
BENCHMARKS = StatBenchmarks.from_roster(ROSTER)
DEX = MemoryDex(species=ROSTER)


def test_sin_umbrales_no_se_etiqueta_y_se_dice() -> None:
    informe = role_report(equipo(miembro("mon1", "protect")), dex=DEX)
    assert informe.stat_labels == ()
    assert any("umbrales del roster" in m for m in informe.unchecked)


def test_sin_bd_no_se_etiqueta_y_se_dice() -> None:
    informe = role_report(equipo(miembro("mon1", "protect")), benchmarks=BENCHMARKS)
    assert informe.stat_labels == ()
    assert any("no hay BD" in m for m in informe.unchecked)


def test_etiquetas_relativas_al_roster() -> None:
    informe = role_report(
        equipo(miembro("mon1"), miembro("mon5"), miembro("mon10")),
        dex=DEX,
        benchmarks=BENCHMARKS,
    )
    bajo, medio, alto = informe.stat_labels
    assert bajo.labels["spe"] == LOW
    assert medio.labels["spe"] == MEDIUM
    assert alto.labels["spe"] == HIGH
    assert alto.fast
    assert bajo.slow
    assert not alto.slow


def test_especie_sin_datos_no_se_etiqueta_pero_se_dice() -> None:
    informe = role_report(equipo(miembro("pikablu")), dex=DEX, benchmarks=BENCHMARKS)
    assert informe.stat_labels == ()
    assert any("pikablu" in m for m in informe.unchecked)


def test_muro() -> None:
    roster = [
        Species(
            id=f"m{i}",
            name=f"M{i}",
            types=("normal",),
            base_stats=StatTable.model_validate({"hp": i * 10, "def": i * 10, "spd": i * 10}),
        )
        for i in range(1, 11)
    ]
    informe = role_report(
        equipo(miembro("m10"), miembro("m1")),
        dex=MemoryDex(species=roster),
        benchmarks=StatBenchmarks.from_roster(roster),
    )
    gordo, flaco = informe.stat_labels
    assert gordo.bulky
    assert not flaco.bulky


def test_roster_vacio() -> None:
    with pytest.raises(ValueError, match="vacío"):
        StatBenchmarks.from_roster([])


def test_el_tamano_de_la_muestra_se_guarda() -> None:
    """Para poder decir en el informe sobre cuántos Pokémon se compara."""
    assert BENCHMARKS.sample_size == 10
