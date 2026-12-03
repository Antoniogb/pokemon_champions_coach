"""Tests del roster de Showdown (RF-09, `ingest/showdown.py`).

Con entradas de mentira escritas a mano, no con los ficheros de verdad: lo
que se prueba es **la regla de legalidad**, y esa se afirma mejor con unos
pocos casos elegidos que con 1361 reales donde no se ve cuál falla.

Cada caso de `FORMATS_DATA` es uno de los que costó acertar.
"""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

from champions_coach.ingest.resolve import ResolvedRegulation
from champions_coach.ingest.showdown import (
    DatosShowdown,
    aplicar,
    banlist,
    especies_legales,
    formato_de_uso,
    learnsets,
)
from champions_coach.ingest.sources import SourceError

FORMATS_DATA = '''export const FormatsData: import('x').Table = {
\tgarchomp: {
\t\ttier: "OU",
\t\tdoublesTier: "DOU",
\t},
\tpikachu: {
\t\ttier: "NFE",
\t\tnatDexTier: "NFE",
\t},
\tsquawkabillyblue: {
\t},
\tbulbasaur: {
\t\tisNonstandard: "Past",
\t\ttier: "Illegal",
\t},
\tarchaludon: {
\t\ttier: "OU",
\t\tdoublesTier: "DUber",
\t},
\taegislashblade: {
\t\ttier: "OU",
\t\tdoublesTier: "DOU",
\t},
\tmeowsticfmega: {
\t\ttier: "RU",
\t\tdoublesTier: "DOU",
\t},
\ttatsugiri: {
\t\ttier: "OU",
\t\tdoublesTier: "DOU",
\t},
\ttatsugiridroopy: {
\t\ttier: "OU",
\t\tdoublesTier: "DOU",
\t},
};
'''

LEARNSETS = '''export const Learnsets: import('x').Table = {
\tgarchomp: {
\t\tlearnset: {
\t\t\tearthquake: ["9M"],
\t\t\tprotect: ["9M"],
\t\t},
\t},
\ttatsugiri: {
\t\tlearnset: {
\t\t\tmuddywater: ["9M"],
\t\t},
\t},
};
'''

FORMATS = '''export const Formats: FormatList = [
\t{
\t\tname: "[Gen 9 Champions] VGC 2026 Reg M-C",
\t\tmod: 'champions',
\t\tgameType: 'doubles',
\t\truleset: ['Flat Rules', 'VGC Timer'],
\t\tbanlist: [
\t\t\t'Tatsugiri', 'Choice Band',
\t\t],
\t},
\t{
\t\tname: "[Gen 9 Champions] VGC 2026 Reg M-C (Bo3)",
\t\tmod: 'champions',
\t\truleset: ['Flat Rules', 'Best of = 3'],
\t\tbanlist: ['Tatsugiri', 'Choice Band'],
\t},
\t{
\t\tname: "[Gen 9 Champions] VGC 2026 Reg M-D",
\t\tmod: 'champions',
\t\tgameType: 'doubles',
\t\truleset: ['Flat Rules', 'VGC Timer'],
\t},
];
'''

POKEDEX: dict[str, Any] = {
    "garchomp": {"baseSpecies": None},
    "aegislashblade": {"battleOnly": "Aegislash"},
    "meowsticfmega": {"battleOnly": "Meowstic-F", "requiredItem": "Meowsticite"},
    "tatsugiri": {},
    "tatsugiridroopy": {"baseSpecies": "Tatsugiri"},
}


@pytest.fixture
def datos() -> DatosShowdown:
    return DatosShowdown(
        formats_data=FORMATS_DATA, learnsets=LEARNSETS, pokedex=POKEDEX, formats=FORMATS
    )


def legales(datos: DatosShowdown, regulacion: str = "m-d") -> frozenset[str]:
    return especies_legales(datos, regulacion, minimo=1)


def test_lo_normal_entra(datos: DatosShowdown) -> None:
    assert "garchomp" in legales(datos)


def test_sin_doubles_tier_no_quiere_decir_ilegal(datos: DatosShowdown) -> None:
    """Pikachu es NFE y no tiene `doublesTier`. Sigue siendo legal.

    Filtrar por `doublesTier == "DOU"` fue el primer intento y se llevaba por
    delante a Pikachu, a las Squawkabilly de colores y a Toxtricity-Grave.
    """
    todas = legales(datos)
    assert "pikachu" in todas
    assert "squawkabillyblue" in todas, "la entrada vacía tampoco es una baja"


def test_lo_que_no_es_de_esta_generacion_se_queda_fuera(datos: DatosShowdown) -> None:
    assert "bulbasaur" not in legales(datos)


def test_duber_no_es_una_prohibicion_del_vgc(datos: DatosShowdown) -> None:
    """`doublesTier: "DUber"` es la banlist del Doubles OU de Smogon.

    No tiene nada que ver con el VGC, y confundirlas costó tres especies que
    sí se juegan: Archaludon, Basculegion y Espathra.
    """
    assert "archaludon" in legales(datos)


def test_las_formas_de_combate_se_quedan_fuera(datos: DatosShowdown) -> None:
    assert "aegislashblade" not in legales(datos)


def test_pero_una_mega_si_entra_aunque_sea_battle_only(datos: DatosShowdown) -> None:
    """Toda Mega es `battleOnly`: aparece en combate desde su base.

    Lo que la distingue de Aegislash-Filo es que la Mega **se trae**, con su
    piedra. Sin este matiz se caían tres Megas que M-C sí tenía.
    """
    assert "meowsticfmega" in legales(datos)


def test_lo_que_prohibe_la_regulacion_se_queda_fuera(datos: DatosShowdown) -> None:
    """Aquí vive la diferencia entre una regulación y la siguiente."""
    assert "tatsugiri" in legales(datos, "m-d"), "M-D no prohíbe nada"
    assert "tatsugiri" not in legales(datos, "m-c")


def test_prohibida_la_base_caen_sus_formas(datos: DatosShowdown) -> None:
    """M-C prohíbe `Tatsugiri` a secas, no sus tres formas una a una."""
    assert "tatsugiridroopy" not in legales(datos, "m-c")


def test_la_banlist_tambien_trae_objetos(datos: DatosShowdown) -> None:
    """Se devuelven mezclados y ya los filtra quien los use."""
    assert banlist(datos, "m-c") == frozenset({"tatsugiri", "choiceband"})
    assert banlist(datos, "m-d") == frozenset(), "sin banlist es un resultado, no un fallo"


def test_una_regulacion_que_showdown_no_tiene_se_dice(datos: DatosShowdown) -> None:
    with pytest.raises(SourceError, match="no tiene formato VGC"):
        legales(datos, "m-z")


def test_si_salen_cuatro_especies_es_que_algo_se_ha_roto(datos: DatosShowdown) -> None:
    """El suelo de cordura: mejor fallar que construir una BD vacía."""
    with pytest.raises(SourceError, match="especies legales"):
        especies_legales(datos, "m-d")


def test_las_formas_heredan_el_learnset_de_su_base(datos: DatosShowdown) -> None:
    """Tatsugiri-Caída no tiene entrada propia: aprende lo de Tatsugiri."""
    aprende = learnsets(datos, frozenset({"garchomp", "tatsugiridroopy"}))
    assert aprende["tatsugiridroopy"] == frozenset({"muddywater"})
    assert aprende["garchomp"] == frozenset({"earthquake", "protect"})


def _resuelta() -> ResolvedRegulation:
    return ResolvedRegulation(
        regulation_id="m-c",
        name="Reg M-C",
        chain=("m-c",),
        species={"pikachu": {"name": "Pikachu"}},
        learnsets={"pikachu": frozenset({"thunderbolt"})},
        moves={"thunderbolt": {"name": "Thunderbolt"}},
        all_species={
            "garchomp": {"name": "Garchomp"},
            "pikachu": {"name": "Pikachu"},
            "squawkabillyblue": {"name": "Squawkabilly-Blue"},
            "meowsticfmega": {"name": "Meowstic-F-Mega"},
            "tatsugiri": {"name": "Tatsugiri"},
        },
        all_moves={
            "thunderbolt": {"name": "Thunderbolt"},
            "earthquake": {"name": "Earthquake"},
            "protect": {"name": "Protect"},
            "muddywater": {"name": "Muddy Water"},
        },
    )


def test_aplicar_cambia_el_roster_y_deja_dicho_de_donde_viene(datos: DatosShowdown) -> None:
    nueva = aplicar(_resuelta(), datos, "m-d", minimo=1)
    assert "garchomp" in nueva.species, "entra lo que Showdown da por legal"
    assert nueva.roster_source, "tiene que quedar constancia de la fuente"


def test_aplicar_hace_caso_a_la_regulacion_que_se_pide(datos: DatosShowdown) -> None:
    """No a la de `resuelta`, que es la vieja: por eso existe todo esto.

    `resuelta` viene de M-C porque el delta de M-D no está publicado. El
    roster que hay que montar es el de M-D de todas formas.
    """
    assert "tatsugiri" in aplicar(_resuelta(), datos, "m-d", minimo=1).species
    assert "tatsugiri" not in aplicar(_resuelta(), datos, "m-c", minimo=1).species


def test_aplicar_trae_los_movimientos_que_hagan_falta(datos: DatosShowdown) -> None:
    """Si entra Garchomp, entra Terremoto con él, sacado del master."""
    nueva = aplicar(_resuelta(), datos, "m-d", minimo=1)
    assert "earthquake" in nueva.moves
    assert "thunderbolt" in nueva.moves, "y no se pierde lo que ya estaba"


def test_una_especie_que_el_master_no_conoce_no_entra(datos: DatosShowdown) -> None:
    """El master manda sobre los datos: sin stats no entra, aunque sea legal.

    Es el caso del día que Showdown añada algo antes que el repo de datos.
    """
    resuelta = _resuelta()
    sin_garchomp = {k: v for k, v in resuelta.all_species.items() if k != "garchomp"}
    nueva = aplicar(replace(resuelta, all_species=sin_garchomp), datos, "m-d", minimo=1)
    assert "garchomp" not in nueva.species


# --- El formato de las estadísticas ---------------------------------------


def test_el_formato_de_uso_sale_del_nombre_de_verdad(datos: DatosShowdown) -> None:
    """`[Gen 9 Champions] VGC 2026 Reg M-D` → `gen9championsvgc2026regmd`.

    Es el ID con el que Smogon publica el uso. Se saca del nombre en vez de
    componerlo a mano para no llevar el año de la temporada escrito en el
    código, que es lo que se queda viejo sin que nadie se entere.
    """
    assert formato_de_uso(datos, "m-d") == "gen9championsvgc2026regmd"
    assert formato_de_uso(datos, "m-c") == "gen9championsvgc2026regmc"


def test_sin_formato_no_hay_id_de_uso(datos: DatosShowdown) -> None:
    with pytest.raises(SourceError, match="no tiene formato VGC"):
        formato_de_uso(datos, "m-z")


# --- Lo que el mod no dice no es que no exista -----------------------------


def test_si_el_mod_no_trae_learnset_se_usa_el_del_repo(datos: DatosShowdown) -> None:
    """Los ficheros de un mod son una capa encima del juego base.

    Lo que el mod no menciona lo hereda, y aquí no se descarga el base. Si
    "el mod no lo dice" se tomara por "no aprende nada", esa especie se
    queda muda y cualquier set suyo sale ilegal: parece que el prohibido es
    ella. Le pasaba a Floette-Eterna y a Mega Floette.
    """
    resuelta = replace(
        _resuelta(),
        all_species={**_resuelta().all_species, "floettemega": {"name": "Mega Floette"}},
        learnsets={"floettemega": frozenset({"thunderbolt"})},
    )
    nueva = aplicar(resuelta, _con_floette(), "m-d", minimo=1)

    assert nueva.learnsets["floettemega"] == frozenset({"thunderbolt"})


def test_el_learnset_de_showdown_manda_sobre_el_del_repo(datos: DatosShowdown) -> None:
    """El respaldo es un respaldo, no un empate: solo entra si no hay nada."""
    resuelta = replace(_resuelta(), learnsets={"garchomp": frozenset({"thunderbolt"})})
    nueva = aplicar(resuelta, datos, "m-d", minimo=1)

    assert nueva.learnsets["garchomp"] == frozenset({"earthquake", "protect"})


def _con_floette() -> DatosShowdown:
    """Como `datos`, más una Mega Floette que `learnsets.ts` no menciona."""
    return DatosShowdown(
        formats_data=FORMATS_DATA.replace(
            "};", '\tfloettemega: {\n\t\ttier: "UUBL",\n\t\tdoublesTier: "DOU",\n\t},\n};'
        ),
        learnsets=LEARNSETS,
        pokedex={
            **POKEDEX,
            "floettemega": {"baseSpecies": "Floette", "requiredItem": "Floettite"},
        },
        formats=FORMATS,
    )


# --- De qué forma sale cada Mega ------------------------------------------


def _con_megas() -> DatosShowdown:
    """`datos` más tres Megas: la normal, la de otra forma y una falsa."""
    return DatosShowdown(
        formats_data=FORMATS_DATA.replace(
            "};",
            '\tgarchompmega: {\n\t\tdoublesTier: "DOU",\n\t},\n'
            '\tfloettemega: {\n\t\tdoublesTier: "DOU",\n\t},\n'
            '\tfloetteeternal: {\n\t\tdoublesTier: "DOU",\n\t},\n};',
        ),
        learnsets=LEARNSETS,
        pokedex={
            **POKEDEX,
            "garchompmega": {"baseSpecies": "Garchomp", "requiredItem": "Garchompite"},
            "floettemega": {
                "baseSpecies": "Floette",
                "battleOnly": "Floette-Eternal",
                "requiredItem": "Floettite",
            },
            "floetteeternal": {"baseSpecies": "Floette"},
        },
        formats=FORMATS,
    )


def _megas(nueva: ResolvedRegulation) -> dict[str, str]:
    return {i: d["megaOf"] for i, d in nueva.species.items() if d.get("megaOf")}


def _resuelta_con_megas() -> ResolvedRegulation:
    base = _resuelta()
    return replace(
        base,
        all_species={
            **base.all_species,
            "garchompmega": {"name": "Mega Garchomp"},
            "floettemega": {"name": "Mega Floette"},
            "floetteeternal": {"name": "Floette-Eternal"},
        },
    )


def test_una_mega_sale_de_su_base() -> None:
    """Mega Garchomp sale de Garchomp, que es lo que dice `baseSpecies`."""
    nueva = aplicar(_resuelta_con_megas(), _con_megas(), "m-d", minimo=1)
    assert _megas(nueva)["garchompmega"] == "garchomp"


def test_una_mega_de_otra_forma_sale_de_esa_forma() -> None:
    """Mega Floette sale de Floette-**Eterna**, no de Floette.

    `baseSpecies` dice Floette, que es la familia; el que acierta es
    `battleOnly`. Sin este matiz el botón saldría en el Pokémon que no es.
    """
    nueva = aplicar(_resuelta_con_megas(), _con_megas(), "m-d", minimo=1)
    assert _megas(nueva)["floettemega"] == "floetteeternal"


def test_lo_que_no_lleva_piedra_no_es_una_mega() -> None:
    """Aegislash-Filo también aparece en combate, y no mega-evoluciona."""
    nueva = aplicar(_resuelta_con_megas(), _con_megas(), "m-d", minimo=1)
    assert "aegislashblade" not in _megas(nueva)
    assert "pikachu" not in _megas(nueva)


def test_si_la_base_no_esta_en_el_roster_no_se_apunta() -> None:
    """Es Mega Meowstic-F: existe, pero su base no se puede llevar.

    Dejar el vínculo apuntando a algo que no está pondría el botón en un
    Pokémon que no se puede elegir.
    """
    sin_floette = replace(
        _resuelta_con_megas(),
        all_species={
            k: v for k, v in _resuelta_con_megas().all_species.items() if k != "floetteeternal"
        },
    )
    nueva = aplicar(sin_floette, _con_megas(), "m-d", minimo=1)
    assert "floettemega" not in _megas(nueva)
