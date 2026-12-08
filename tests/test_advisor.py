"""Tests del consejero (RF-12 y RF-13).

Se apoyan en la BD real, porque estas funciones *son* consultas sobre los
datos: probarlas con un roster de mentira comprobaría el SQL, no la regla.
Se saltan si no hay BD.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from champions_coach.advisor import (
    ANTI_SYNERGY_MAX,
    NICHE_MIN,
    Popularity,
    find_candidates,
    get_set_options,
    get_teammate_affinity,
    popularity,
    universal_moves,
)
from champions_coach.db import SqliteDex
from champions_coach.meta import MetaStats, Tier
from champions_coach.roles import load_roles
from champions_coach.typechart import effectiveness

DB = Path(__file__).resolve().parents[1] / "data" / "champions.sqlite"

pytestmark = pytest.mark.skipif(
    not DB.is_file(), reason="no hay BD: genérala con `python -m champions_coach.ingest.pull`"
)


@pytest.fixture
def datos() -> Iterator[tuple[SqliteDex, MetaStats]]:
    with SqliteDex(DB) as dex, MetaStats(DB) as stats:
        yield dex, stats


# --- Popularidad ----------------------------------------------------------


def test_popularity() -> None:
    assert popularity(0.35) is Popularity.COMUN
    assert popularity(0.02) is Popularity.MINORITARIO
    assert popularity(0.0001) is Popularity.RARO
    assert popularity(None) is Popularity.RARO


def test_sin_uso_es_raro() -> None:
    assert popularity(NICHE_MIN / 2) is Popularity.RARO


# --- Movimientos universales ---------------------------------------------


def test_protect_es_universal(datos: tuple[SqliteDex, MetaStats]) -> None:
    """El filtro que evita que "me falta protección" devuelva el roster entero."""
    dex, _ = datos
    universales = universal_moves(dex)
    assert "protect" in universales
    assert "ragepowder" not in universales, "Polvo Ira sí distingue a quien lo tiene"


# --- RF-12 find_candidates ------------------------------------------------


@pytest.mark.parametrize("rol", sorted(load_roles().roles))
def test_todos_los_roles_devuelven_algo(rol: str, datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    lista = find_candidates(dex, stats, rol, limit=4)
    assert lista.candidates, f"{rol} no devuelve ningún candidato"


@pytest.mark.parametrize("rol", sorted(load_roles().roles))
def test_siempre_hay_una_opcion_poco_vista(rol: str, datos: tuple[SqliteDex, MetaStats]) -> None:
    """La regla del diseño: al menos una opción no típica."""
    dex, stats = datos
    lista = find_candidates(dex, stats, rol, limit=4)
    assert lista.has_fringe or lista.unchecked, f"{rol}: ni opción rara ni explicación"


def test_solo_devuelve_especies_legales(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    for rol in load_roles().roles:
        for candidato in find_candidates(dex, stats, rol, limit=5).candidates:
            assert dex.knows_species(candidato.species_id), candidato.species_id


def test_cada_candidato_trae_el_dato_que_lo_justifica(
    datos: tuple[SqliteDex, MetaStats],
) -> None:
    dex, stats = datos
    for candidato in find_candidates(dex, stats, "redirection", limit=5).candidates:
        assert candidato.via, candidato.species_id
        assert candidato.why, candidato.species_id


def test_el_filtro_de_tipos(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    lista = find_candidates(dex, stats, "speed_control", types=("water",), limit=5)
    assert lista.candidates
    for candidato in lista.candidates:
        assert "water" in candidato.types, candidato.species_id


def test_el_filtro_de_debilidades(datos: tuple[SqliteDex, MetaStats]) -> None:
    """ "Que no sea débil a Tierra" es el ejemplo del propio requisito."""
    dex, stats = datos
    lista = find_candidates(dex, stats, "intimidate", not_weak_to=("ground",), limit=5)
    assert lista.candidates
    for candidato in lista.candidates:
        assert effectiveness("ground", candidato.types) < 2.0, candidato.species_id


def test_los_candidatos_van_de_mas_usado_a_menos(
    datos: tuple[SqliteDex, MetaStats],
) -> None:
    dex, stats = datos
    usos = [
        c.usage or 0.0
        for c in find_candidates(dex, stats, "speed_control", limit=4).candidates
        if c.popularity is not Popularity.RARO
    ]
    assert usos == sorted(usos, reverse=True)


def test_rol_desconocido(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    with pytest.raises(ValueError, match="rol desconocido"):
        find_candidates(dex, stats, "inventado")


def test_tipo_desconocido(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    with pytest.raises(ValueError, match="tipo desconocido"):
        find_candidates(dex, stats, "redirection", types=("luz",))


# --- RF-13 get_set_options ------------------------------------------------


def test_todo_lo_devuelto_es_aprendible(datos: tuple[SqliteDex, MetaStats]) -> None:
    """El criterio del requisito, sobre el top del meta entero."""
    dex, stats = datos
    for entrada in stats.top(25):
        opciones = get_set_options(dex, stats, entrada.species_id, limit=10)
        for opcion in opciones.of_kind("move"):
            assert dex.learns(opciones.species_id, opcion.value) is True, opcion.value


def test_todo_lo_devuelto_es_una_habilidad_de_la_especie(
    datos: tuple[SqliteDex, MetaStats],
) -> None:
    dex, stats = datos
    for entrada in stats.top(25):
        opciones = get_set_options(dex, stats, entrada.species_id, limit=10)
        especie = dex.get_species(opciones.species_id)
        assert especie is not None
        for opcion in opciones.of_kind("ability"):
            assert opcion.value in especie.abilities, opcion.value


def test_se_rechaza_lo_que_es_de_otra_forma(datos: tuple[SqliteDex, MetaStats]) -> None:
    """Toxtricity: Smogon agrega sus dos formas, y `minus` es de la Grave."""
    dex, stats = datos
    opciones = get_set_options(dex, stats, "Toxtricity", limit=6)
    assert any("minus" in r for r in opciones.rejected)
    assert all(o.value != "minus" for o in opciones.of_kind("ability"))


def test_los_objetos_no_se_rechazan_por_la_lista_incompleta(
    datos: tuple[SqliteDex, MetaStats],
) -> None:
    """Vidasfera no está en la lista del dataset y sí se juega.

    Filtrar por una lista incompleta escondería el 21 % de las elecciones de
    objeto del formato. Se devuelven con una reserva.
    """
    dex, stats = datos
    opciones = get_set_options(dex, stats, "Toxtricity", limit=6)
    objetos = [o.value for o in opciones.of_kind("item")]
    assert "lifeorb" in objetos
    assert any("lifeorb" in c for c in opciones.caveats)
    assert not any("lifeorb" in r for r in opciones.rejected)


def test_las_opciones_vienen_clasificadas(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    opciones = get_set_options(dex, stats, "Incineroar", limit=5)
    habilidades = opciones.of_kind("ability")
    assert habilidades[0].tier is Tier.LOCKED
    assert all(isinstance(o.tier, Tier) for o in opciones.options)


def test_acepta_el_nombre_para_mostrar(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    assert get_set_options(dex, stats, "Mega Charizard Y").species_id == "charizardmegay"


def test_especie_que_no_existe(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    with pytest.raises(ValueError, match="no está en el roster"):
        get_set_options(dex, stats, "Mewtwo")


def test_una_especie_legal_que_nadie_juega(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    sin_uso = sorted(dex.known_ids("species") - {e.species_id for e in stats.all_entries()})
    opciones = get_set_options(dex, stats, sin_uso[0])
    assert opciones.options == ()
    assert any("no aparece en las estadísticas" in r for r in opciones.rejected)


def test_el_resultado_dice_de_donde_sale(datos: tuple[SqliteDex, MetaStats]) -> None:
    """El formato va escrito como lo dice la gente, no con su id crudo.

    Sigue siendo trazable: `meta.formato_legible` es reversible y
    `MetaStats.info()` guarda el id tal cual para quien lo necesite.
    """
    dex, stats = datos
    assert "VGC 2026 Reg M-C" in get_set_options(dex, stats, "Garchomp").source


# --- RF-14 get_teammate_affinity ------------------------------------------


def test_la_afinidad_no_es_popularidad(datos: tuple[SqliteDex, MetaStats]) -> None:
    """El punto entero del requisito.

    Incineroar aparece con casi todo porque lo juega casi todo el mundo. Si
    la lista por afinidad fuera igual que la lista por uso, esto no serviría
    de nada.
    """
    dex, stats = datos
    lista = get_teammate_affinity(dex, stats, ("Pelipper",), limit=5)
    por_afinidad = [t.species_id for t in lista.teammates]
    por_uso = [t[0] for t in sorted(stats.teammates("pelipper", limit=5), key=lambda x: -x[1])]
    assert por_afinidad != por_uso


def test_encuentra_el_nucleo_de_lluvia(datos: tuple[SqliteDex, MetaStats]) -> None:
    """Pelipper pone lluvia; Archaludon y los Nado Rápido la aprovechan."""
    dex, stats = datos
    lista = get_teammate_affinity(dex, stats, ("Pelipper",), limit=6)
    ids = {t.species_id for t in lista.synergies()}
    assert "archaludon" in ids


def test_detecta_anti_sinergias(datos: tuple[SqliteDex, MetaStats]) -> None:
    """Encuentra parejas del top que salen juntas MENOS de lo esperable.

    Esto nombraba a Sneasler, que competía con Rillaboom por el mismo hueco.
    Dejó de cumplirse el día que la ingesta trajo las estadísticas de un mes
    nuevo, sin que cambiara una línea de código: lo que afirmaba no era cómo
    funciona `anti_synergies`, era cómo estaba el meta en octubre. Un test
    así solo avisa de que ha pasado un mes.

    Lo que se comprueba ahora es el mecanismo, que es lo que no depende del
    mes: que las encuentra y que todas están de verdad por debajo del
    umbral.
    """
    dex, stats = datos
    lista = get_teammate_affinity(dex, stats, ("Rillaboom",), limit=80)
    contrarios = lista.anti_synergies()
    assert contrarios, "con 80 candidatos tiene que salir alguna"
    for companero in contrarios:
        assert companero.affinity is not None
        assert companero.affinity <= ANTI_SYNERGY_MAX, companero.species_id


def test_el_nucleo_no_sale_entre_los_companeros(
    datos: tuple[SqliteDex, MetaStats],
) -> None:
    dex, stats = datos
    lista = get_teammate_affinity(dex, stats, ("Pelipper", "Archaludon"), limit=8)
    ids = {t.species_id for t in lista.teammates}
    assert "pelipper" not in ids
    assert "archaludon" not in ids


def test_un_nucleo_de_varios_avisa_de_que_es_aproximado(
    datos: tuple[SqliteDex, MetaStats],
) -> None:
    """Las estadísticas solo traen parejas, no tríos. Hay que decirlo."""
    dex, stats = datos
    lista = get_teammate_affinity(dex, stats, ("Pelipper", "Archaludon"))
    assert any("aproximada" in u for u in lista.unchecked)
    assert not any(
        "aproximada" in u for u in get_teammate_affinity(dex, stats, ("Pelipper",)).unchecked
    )


def test_con_poca_muestra_no_da_un_numero(datos: tuple[SqliteDex, MetaStats]) -> None:
    """El criterio del requisito, forzando el umbral."""
    dex, stats = datos
    lista = get_teammate_affinity(dex, stats, ("Farigiraf",), limit=4, min_sample=10**9)
    assert lista.teammates
    for companero in lista.teammates:
        assert companero.affinity is None
        assert "no doy un número" in companero.note
        assert companero.sample > 0, "pero sí se dice cuántos equipos había"


def test_siempre_dice_el_tamano_de_la_muestra(
    datos: tuple[SqliteDex, MetaStats],
) -> None:
    dex, stats = datos
    for companero in get_teammate_affinity(dex, stats, ("Pelipper",), limit=6).teammates:
        assert companero.sample > 0


def test_nucleo_vacio(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    with pytest.raises(ValueError, match="al menos un Pokémon"):
        get_teammate_affinity(dex, stats, ())


def test_un_nucleo_que_nadie_juega(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    sin_uso = sorted(dex.known_ids("species") - {e.species_id for e in stats.all_entries()})
    lista = get_teammate_affinity(dex, stats, (sin_uso[0],))
    assert lista.teammates == ()
    assert any("no aparece en las estadísticas" in u for u in lista.unchecked)


# --- Tipos en español (RNF-11) --------------------------------------------


def test_los_tipos_se_aceptan_en_espanol(datos: tuple[SqliteDex, MetaStats]) -> None:
    """El agente llamó con "agua" y se llevó tres "tipo desconocido".

    Es lo natural cuando se le pide responder en español; el error era mío por
    pedírselo y luego no aceptarlo.
    """
    dex, stats = datos
    en_ingles = find_candidates(dex, stats, "speed_control", types=("water",), limit=5)
    en_espanol = find_candidates(dex, stats, "speed_control", types=("Agua",), limit=5)
    assert [c.species_id for c in en_espanol.candidates] == [
        c.species_id for c in en_ingles.candidates
    ]
    assert en_espanol.candidates


def test_tipos_con_tilde(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    lista = find_candidates(dex, stats, "intimidate", not_weak_to=("Eléctrico",), limit=4)
    for candidato in lista.candidates:
        assert effectiveness("electric", candidato.types) < 2.0


def test_el_filtro_de_tipos_sigue_filtrando(datos: tuple[SqliteDex, MetaStats]) -> None:
    """Centinela: si el filtro se rompe, devolvería cosas que no son de ese tipo."""
    dex, stats = datos
    lista = find_candidates(dex, stats, "protection", types=("Fuego",), limit=6)
    assert lista.candidates
    for candidato in lista.candidates:
        assert "fire" in candidato.types, candidato.species_id


def test_un_tipo_inventado_dice_cuales_hay(datos: tuple[SqliteDex, MetaStats]) -> None:
    dex, stats = datos
    with pytest.raises(ValueError, match="Los que hay"):
        find_candidates(dex, stats, "redirection", types=("Luz",))


def test_la_herramienta_del_agente_devuelve_la_afinidad(
    datos: tuple[SqliteDex, MetaStats],
) -> None:
    """La herramienta funciona; lo que falla es que el 8B la elija.

    Llamada a mano devuelve lo correcto, así que el problema está en la
    selección de herramienta, no aquí.
    """
    from champions_coach.agent.coach_tools import build_registry

    dex, stats = datos
    herramienta = build_registry(dex, stats).get("get_teammate_affinity")
    assert herramienta is not None
    salida = herramienta.invoke({"core": ["Pelipper"], "limit": 3})
    assert "archaludon" in salida.lower() or "swampert" in salida.lower()
    assert "afinidad" in salida
