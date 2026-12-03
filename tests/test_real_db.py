"""Comprobaciones contra la BD de verdad, si está.

Estos tests son los que convierten los datos escritos a mano en datos
**verificados**: la tabla de tipos de `typechart.py`, el vocabulario de roles
y la lista de habilidades defensivas se cotejan aquí contra lo que el dataset
dice de verdad.

Se saltan si no hay BD, porque `data/` no está en git: hay que generarla con

    python -m champions_coach.ingest.pull

Cuando cambie la regulación, estos son los tests que avisan de lo que ha
dejado de existir.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from champions_coach.db import SqliteDex
from champions_coach.ingest.checks import DEFAULT_THRESHOLDS, run_checks
from champions_coach.roles import load_roles, validate_catalog
from champions_coach.typechart import CHART, DEFENSIVE_ABILITIES, TYPES

DB = Path(__file__).resolve().parents[1] / "data" / "champions.sqlite"

pytestmark = pytest.mark.skipif(
    not DB.is_file(), reason="no hay BD: genérala con `python -m champions_coach.ingest.pull`"
)


@pytest.fixture
def dex() -> Iterator[SqliteDex]:
    with SqliteDex(DB) as d:
        yield d


# --- La BD en sí ----------------------------------------------------------


def test_la_bd_pasa_sus_propios_checks() -> None:
    resultado = run_checks(DB, DEFAULT_THRESHOLDS)
    assert resultado.ok, resultado.failures


def test_la_bd_sabe_de_donde_viene(dex: SqliteDex) -> None:
    meta = dex.meta()
    assert meta["regulation"]
    assert "->" in meta["chain"], "la cadena de deltas tiene que quedar registrada"
    assert meta["source"].startswith(("http", "local:"))


def test_hay_megas(dex: SqliteDex) -> None:
    """En Champions las Megas son legales y son una parte gorda del roster."""
    assert sum(1 for e in dex.all_species() if e.has_mega) > 10


def test_cada_mega_sabe_de_quien_sale(dex: SqliteDex) -> None:
    """Es lo que mira el boton de Mega: sin esto no sabe que ofrecer.

    Se permite que alguna se quede sin base, porque hay Megas de formas
    que Champions no deja llevar (Mega Meowstic-F sale de Meowstic-F, que
    no esta en el roster). Lo que no se permite es que sea la mayoria.
    """
    megas = [e for e in dex.all_species() if e.has_mega]
    con_base = [e for e in megas if e.mega_of]
    assert len(con_base) > len(megas) - 5, f"{len(megas) - len(con_base)} Megas sin base"


def test_la_base_de_una_mega_esta_en_el_roster(dex: SqliteDex) -> None:
    """Si no estuviera, el boton saldria para algo que no se puede elegir."""
    for especie in dex.all_species():
        if especie.mega_of:
            assert dex.knows_species(especie.mega_of), f"{especie.id} -> {especie.mega_of}"


def test_una_mega_lleva_su_piedra(dex: SqliteDex) -> None:
    """La otra mitad de la condicion del boton."""
    garchomp = dex.get_species("garchompmega")
    assert garchomp is not None
    assert garchomp.mega_of == "garchomp"
    assert garchomp.required_item == "garchompite"


def test_una_mega_aprende_lo_mismo_que_su_base(dex: SqliteDex) -> None:
    """De esto depende que calcular con la Mega no invente ilegalidades.

    La pagina cambia la especie del hueco por la de su Mega para calcular.
    Si los learnsets no coincidieran, un movimiento legal podria salir
    ilegal al pulsar el boton, que es lo contrario de lo que se quiere.
    """
    distintos = [
        e.id
        for e in dex.all_species()
        if e.mega_of and dex.learnset_of(e.id) != dex.learnset_of(e.mega_of)
    ]
    assert not distintos, f"estas Megas no aprenden lo de su base: {distintos[:5]}"


# --- La tabla de tipos escrita a mano -------------------------------------


def test_mi_tabla_de_tipos_coincide_con_la_del_dataset(dex: SqliteDex) -> None:
    """Las 324 casillas, una a una. Esto es lo que valida `typechart.py`."""
    real = dex.type_chart()
    discrepancias = [
        (atacante, defensor, CHART[atacante].get(defensor, 1.0), real[atacante][defensor])
        for atacante in TYPES
        for defensor in TYPES
        if CHART[atacante].get(defensor, 1.0) != real[atacante][defensor]
    ]
    assert not discrepancias, f"{len(discrepancias)} casillas distintas: {discrepancias[:5]}"


def test_el_dataset_no_trae_tipos_que_yo_no_tenga(dex: SqliteDex) -> None:
    """Salvo Stellar, que existe en la tabla pero no lo usa ninguna especie legal."""
    sobran = set(dex.type_chart()) - set(TYPES)
    assert sobran <= {"stellar"}, sobran
    assert not [e.id for e in dex.all_species() if "stellar" in e.types]


# --- Las listas curadas a mano --------------------------------------------


def test_el_vocabulario_de_roles_no_tiene_movimientos_muertos(dex: SqliteDex) -> None:
    desconocidos = validate_catalog(load_roles(), dex)
    assert not desconocidos, (
        f"{len(desconocidos)} movimientos del vocabulario no existen en esta regulación: "
        f"{desconocidos}"
    )


def test_el_vocabulario_de_roles_no_tiene_habilidades_ni_objetos_muertos(dex: SqliteDex) -> None:
    catalogo = load_roles()
    habilidades = {a for rol in catalogo.roles.values() for a in rol.abilities}
    objetos = {i for rol in catalogo.roles.values() for i in rol.items}
    assert not habilidades - dex.known_ids("abilities")
    assert not objetos - dex.known_ids("items")


def test_las_habilidades_defensivas_existen(dex: SqliteDex) -> None:
    assert not set(DEFENSIVE_ABILITIES) - dex.known_ids("abilities")


# --- Un par de cosas concretas que debería saber --------------------------


def test_garchomp(dex: SqliteDex) -> None:
    garchomp = dex.get_species("garchomp")
    assert garchomp is not None
    assert garchomp.types == ("dragon", "ground")
    assert garchomp.base_stats["hp"] == 108
    assert dex.learns("garchomp", "earthquake") is True
    assert dex.learns("garchomp", "moonblast") is False


def test_un_movimiento_cualquiera(dex: SqliteDex) -> None:
    protect = dex.get_move("protect")
    assert protect is not None
    assert not protect.is_damaging
    assert protect.type == "normal"


# --- Estadísticas de uso (RF-08) ------------------------------------------


def test_hay_estadisticas_de_uso() -> None:
    from champions_coach.meta import MetaStats

    with MetaStats(DB) as stats:
        assert stats.available, "la BD se generó sin estadísticas: `pull` sin --no-usage"
        info = stats.info()
        assert info["format"].startswith("gen9champions")
        assert int(info["battles"]) > 1000


def test_el_top_del_meta_es_legal() -> None:
    """Nada del top puede faltar del roster: daría recomendaciones ilegales."""
    from champions_coach.meta import MetaStats

    with MetaStats(DB) as stats, SqliteDex(DB) as dex:
        for entrada in stats.top(50):
            assert dex.knows_species(entrada.species_id), entrada.species_id


def test_los_repartos_del_meta_son_sp_validos() -> None:
    """Confirma RF-05 con datos reales: 0..32 por stat y 66 en total."""
    from champions_coach.meta import MetaStats
    from champions_coach.sp import SP_STAT_MAX, SP_TOTAL_MAX

    with MetaStats(DB) as stats:
        mirados = 0
        for entrada in stats.top(15):
            for opcion in stats.options(entrada.species_id, "spread", limit=5):
                _, _, puntos = opcion.value.partition(":")
                valores = [int(x) for x in puntos.split("/")]
                assert len(valores) == 6, opcion.value
                assert max(valores) <= SP_STAT_MAX, opcion.value
                assert sum(valores) <= SP_TOTAL_MAX, opcion.value
                mirados += 1
    assert mirados > 20


def test_las_opciones_que_no_son_repartos_estan_enteras() -> None:
    """Solo los repartos se recortan; habilidades, objetos y movimientos no."""
    from champions_coach.meta import MetaStats

    with MetaStats(DB) as stats:
        assert stats.spread_threshold > 0
        habilidades = stats.options("incineroar", "ability")
        assert sum(o.rate for o in habilidades) == pytest.approx(1.0, abs=0.01)


def test_los_movimientos_del_meta_existen_en_el_roster() -> None:
    from champions_coach.meta import MetaStats

    with MetaStats(DB) as stats, SqliteDex(DB) as dex:
        for entrada in stats.top(20):
            for opcion in stats.options(entrada.species_id, "move", limit=10):
                assert dex.get_move(opcion.value) is not None, opcion.value


def test_el_nombre_para_mostrar_no_siempre_vuelve_a_su_id(dex: SqliteDex) -> None:
    """Documenta el problema que obliga a tener `resolve_species`.

    El dataset llama "Mega Charizard Y" a lo que guarda como `charizardmegay`.
    Le pasa a todas las Megas. Si algún día dejara de pasar, este test falla y
    se puede simplificar.
    """
    from champions_coach.ids import to_id

    especies = list(dex.all_species())
    malos = [e for e in especies if to_id(e.name) != e.id]
    assert malos, "si esto deja de fallar, `resolve_species` puede simplificarse"
    assert all(e.has_mega or "-" in e.name or " " in e.name for e in malos)


def test_resolve_species_pilla_los_nombres_para_mostrar(dex: SqliteDex) -> None:
    for especie in dex.all_species():
        assert dex.resolve_species(especie.name) == especie.id, especie.name
        assert dex.resolve_species(especie.id) == especie.id


def test_los_nombres_de_smogon_si_vuelven_a_su_id() -> None:
    """Por eso el equipo de ejemplo se genera con los nombres de Smogon."""
    from champions_coach.ids import to_id
    from champions_coach.meta import MetaStats

    with MetaStats(DB) as stats:
        malos = [e for e in stats.all_entries() if to_id(e.name) != e.species_id]
    assert malos == []


def test_los_nombres_para_mostrar_vienen_de_smogon(dex: SqliteDex) -> None:
    """Para la Mega queremos `Charizard-Mega-Y`, no `Mega Charizard Y`.

    El primero es el que entienden Showdown y VGC Multi Calc, y además
    vuelve a su propio identificador.
    """
    nombres = dex.display_names("species")
    assert nombres["charizardmegay"] == "Charizard-Mega-Y"
    assert nombres["garchomp"] == "Garchomp"
