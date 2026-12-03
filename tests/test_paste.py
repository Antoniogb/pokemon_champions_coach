"""Tests del parser y del exportador de pastes (RF-01, RF-02)."""

from __future__ import annotations

from typing import Literal

import pytest

from champions_coach.memdex import MemoryDex
from champions_coach.models import PokemonSet, Species, StatTable
from champions_coach.paste import (
    ExportNames,
    PasteError,
    export_set,
    export_team,
    parse_team,
)
from champions_coach.sp import ev_to_sp

REG = "M-C"

# --- Pastes de ejemplo ----------------------------------------------------

COMPLETO = """\
Pelusa (Flutter Mane) (F) @ Choice Specs
Ability: Protosynthesis
Level: 50
EVs: 252 SpA / 4 SpD / 252 Spe
Timid Nature
- Moonblast
- Shadow Ball
- Protect
- Icy Wind"""

MINIMO = "Garchomp"

CON_GENERO_SIN_MOTE = """\
Incineroar (M) @ Assault Vest
Ability: Intimidate
EVs: 252 HP / 4 Atk / 252 SpD
Careful Nature
- Fake Out
- Knock Off"""

MEGA = """\
Gardevoir-Mega @ Gardevoirite
Ability: Pixilate
Modest Nature
- Hyper Voice"""

CON_SP = """\
Amoonguss @ Sitrus Berry
Ability: Regenerator
SPs: 32 HP / 32 SpD / 2 Def
Relaxed Nature
- Spore
- Rage Powder"""

EQUIPO_DE_DOS = f"{COMPLETO}\n\n{CON_GENERO_SIN_MOTE}"


# --- RF-01: importar ------------------------------------------------------


def test_paste_completo() -> None:
    miembro = parse_team(COMPLETO, regulation=REG).team.members[0]
    assert miembro.species == "fluttermane"
    assert miembro.nickname == "Pelusa"
    assert miembro.gender == "F"
    assert miembro.item == "choicespecs"
    assert miembro.ability == "protosynthesis"
    assert miembro.nature == "timid"
    assert miembro.level == 50
    assert miembro.moves == ("moonblast", "shadowball", "protect", "icywind")
    assert miembro.sp["spa"] == ev_to_sp(252) == 32
    assert miembro.sp["spd"] == ev_to_sp(4) == 1


def test_paste_minimo() -> None:
    """Solo la especie: todo lo demás son valores por defecto."""
    miembro = parse_team(MINIMO, regulation=REG).team.members[0]
    assert miembro.species == "garchomp"
    assert miembro.item is None
    assert miembro.moves == ()
    assert miembro.sp.total == 0
    assert miembro.nature == "serious"


def test_genero_sin_mote_no_se_confunde_con_la_especie() -> None:
    """`Incineroar (M)` es la especie con género, no un mote llamado Incineroar."""
    miembro = parse_team(CON_GENERO_SIN_MOTE, regulation=REG).team.members[0]
    assert miembro.species == "incineroar"
    assert miembro.nickname is None
    assert miembro.gender == "M"


def test_mega() -> None:
    miembro = parse_team(MEGA, regulation=REG).team.members[0]
    assert miembro.species == "gardevoirmega"
    assert miembro.item == "gardevoirite"


def test_stat_points_explicitos() -> None:
    """Si el paste ya viene en SP, se respetan tal cual (RF-01)."""
    miembro = parse_team(CON_SP, regulation=REG).team.members[0]
    assert miembro.sp["hp"] == 32
    assert miembro.sp["spd"] == 32
    assert miembro.sp["def"] == 2
    assert miembro.sp.total == 66


def test_equipo_de_varios() -> None:
    equipo = parse_team(EQUIPO_DE_DOS, regulation=REG).team
    assert len(equipo) == 2
    assert [m.species for m in equipo.members] == ["fluttermane", "incineroar"]


def test_lineas_en_blanco_de_sobra() -> None:
    texto = f"\n\n{COMPLETO}\n\n\n\n{MINIMO}\n\n"
    assert len(parse_team(texto, regulation=REG).team) == 2


def test_los_ev_se_redondean_hacia_abajo() -> None:
    """Un paste con EVs raros no infla la stat."""
    miembro = parse_team("Garchomp\nEVs: 11 Atk / 252 Spe", regulation=REG).team.members[0]
    assert miembro.sp["atk"] == 1
    assert miembro.sp["spe"] == 32


# --- `EVs:` con números que en realidad son SP ----------------------------


def test_un_paste_de_showdown_de_champions_trae_sp_bajo_la_etiqueta_evs() -> None:
    """Lo que de verdad escribe Showdown en Champions.

    Si esto se convirtiera con `ev_to_sp`, 32 PS se quedarían en 4 en
    silencio. Las estadísticas de Smogon publican los repartos exactamente
    así: `Careful:32/0/14/0/20/0`.
    """
    paste = "Incineroar\nEVs: 32 HP / 14 Def / 20 SpD\nCareful Nature\n- Fake Out"
    resultado = parse_team(paste, regulation=REG)
    miembro = resultado.team.members[0]
    assert miembro.sp["hp"] == 32
    assert miembro.sp["def"] == 14
    assert miembro.sp["spd"] == 20
    assert miembro.sp.total == 66
    assert any("Stat Points" in aviso for aviso in resultado.warnings)


def test_un_paste_con_ev_de_verdad_si_se_convierte() -> None:
    """252/252/4 no puede ser SP: pasa de 32 por stat y de 66 en total."""
    paste = "Garchomp\nEVs: 252 Atk / 252 Spe / 4 HP\nAdamant Nature\n- Earthquake"
    resultado = parse_team(paste, regulation=REG)
    miembro = resultado.team.members[0]
    assert miembro.sp["atk"] == 32
    assert miembro.sp["spe"] == 32
    assert miembro.sp["hp"] == 1
    assert not any("Stat Points" in aviso for aviso in resultado.warnings)


def test_el_limite_esta_en_el_contenido_no_en_la_etiqueta() -> None:
    """33 en una stat ya no cabe como SP, así que son EVs."""
    bajo = parse_team("Garchomp\nEVs: 32 Atk", regulation=REG).team.members[0]
    alto = parse_team("Garchomp\nEVs: 33 Atk", regulation=REG).team.members[0]
    assert bajo.sp["atk"] == 32
    assert alto.sp["atk"] == ev_to_sp(33)


def test_un_total_de_mas_de_66_tambien_delata_que_son_ev() -> None:
    paste = "Garchomp\nEVs: 30 Atk / 30 Spe / 30 HP"
    miembro = parse_team(paste, regulation=REG).team.members[0]
    assert miembro.sp.total < 90, "90 SP no es legal, así que eran EVs"


def test_la_ambiguedad_irreducible_se_avisa() -> None:
    """`EVs: 4 HP` encaja en las dos lecturas. Se lee como SP y se dice."""
    resultado = parse_team("Garchomp\nEVs: 4 HP", regulation=REG)
    assert resultado.team.members[0].sp["hp"] == 4
    assert any("Stat Points" in aviso for aviso in resultado.warnings)


# --- Avisos ---------------------------------------------------------------


def test_los_ivs_se_ignoran_con_aviso() -> None:
    resultado = parse_team("Garchomp\nIVs: 0 Atk", regulation=REG)
    assert resultado.team.members[0].sp.total == 0
    assert any("IVs" in aviso for aviso in resultado.warnings)


def test_tera_type_se_ignora_con_aviso() -> None:
    resultado = parse_team("Garchomp\nTera Type: Fire", regulation=REG)
    assert any("Teracristal" in aviso for aviso in resultado.warnings)


def test_lo_cosmetico_no_genera_aviso() -> None:
    resultado = parse_team("Garchomp\nShiny: Yes\nHappiness: 160", regulation=REG)
    assert resultado.warnings == ()


def test_linea_desconocida_genera_aviso_pero_no_falla() -> None:
    resultado = parse_team("Garchomp\nEsto no es nada", regulation=REG)
    assert len(resultado.team) == 1
    assert any("no sé qué es" in aviso for aviso in resultado.warnings)


# --- Errores: siempre con línea, nunca traceback --------------------------


def test_paste_vacio() -> None:
    with pytest.raises(PasteError, match="vacío"):
        parse_team("   \n\n  ", regulation=REG)


def test_mas_de_seis() -> None:
    with pytest.raises(PasteError) as exc:
        parse_team("\n\n".join(["Garchomp"] * 7), regulation=REG)
    assert "como mucho 6" in exc.value.message
    assert exc.value.line_number == 13


def test_naturaleza_desconocida() -> None:
    with pytest.raises(PasteError) as exc:
        parse_team("Garchomp\nValiente Nature", regulation=REG)
    assert exc.value.line_number == 2
    assert "naturaleza desconocida" in exc.value.message.lower()


def test_stat_desconocida() -> None:
    with pytest.raises(PasteError) as exc:
        parse_team("Garchomp\nEVs: 252 Fue", regulation=REG)
    assert exc.value.line_number == 2
    assert "stat desconocida" in exc.value.message


def test_ev_no_numerico() -> None:
    with pytest.raises(PasteError) as exc:
        parse_team("Garchomp\nEVs: muchos Atk", regulation=REG)
    assert "no es un número" in exc.value.message


def test_spread_mal_escrito() -> None:
    with pytest.raises(PasteError, match="esperaba algo como"):
        parse_team("Garchomp\nEVs: 252Atk", regulation=REG)


def test_stat_repetida() -> None:
    with pytest.raises(PasteError, match="dos veces"):
        parse_team("Garchomp\nEVs: 252 Atk / 4 Atk", regulation=REG)


def test_sp_por_encima_del_maximo_por_stat() -> None:
    with pytest.raises(PasteError, match="máximo por stat"):
        parse_team("Garchomp\nSPs: 40 Atk", regulation=REG)


def test_demasiados_movimientos() -> None:
    texto = "Garchomp\n- a\n- b\n- c\n- d\n- e"
    with pytest.raises(PasteError) as exc:
        parse_team(texto, regulation=REG)
    assert exc.value.line_number == 6


def test_guion_sin_movimiento() -> None:
    with pytest.raises(PasteError, match="guion sin movimiento"):
        parse_team("Garchomp\n- ", regulation=REG)


def test_nivel_invalido() -> None:
    with pytest.raises(PasteError, match="nivel inválido"):
        parse_team("Garchomp\nLevel: cincuenta", regulation=REG)


def test_el_error_lleva_la_linea_en_el_texto() -> None:
    """El mensaje que verá el usuario tiene número y contenido de la línea."""
    with pytest.raises(PasteError) as exc:
        parse_team("Garchomp\nEVs: 252 Fue", regulation=REG)
    texto = str(exc.value)
    assert "Línea 2" in texto
    assert "EVs: 252 Fue" in texto


# --- RF-02: exportar ------------------------------------------------------


def test_export_set() -> None:
    miembro = parse_team(COMPLETO, regulation=REG).team.members[0]
    assert export_set(miembro, stats="ev") == (
        "Pelusa (fluttermane) (F) @ choicespecs\n"
        "Ability: protosynthesis\n"
        "Level: 50\n"
        "EVs: 252 SpA / 4 SpD / 252 Spe\n"
        "Timid Nature\n"
        "- moonblast\n"
        "- shadowball\n"
        "- protect\n"
        "- icywind"
    )


def test_export_por_defecto_son_stat_points_bajo_la_etiqueta_evs() -> None:
    """Lo que escribe Showdown en Champions, comprobado en su propio codigo.

    `usesStatPoints = format.includes('champions')` deja `supportsEVs` en
    falso: tope 32 por stat, 66 en total, y viven en el campo `evs`.
    """
    miembro = parse_team(CON_SP, regulation=REG).team.members[0]
    salida = export_set(miembro)
    assert "EVs: 32 HP / 2 Def / 32 SpD" in salida
    assert "SPs:" not in salida, "esa etiqueta no la lee nadie"


def test_la_conversion_a_ev_de_verdad_sigue_disponible() -> None:
    """Para el servicio de calculo (RF-18), que si espera EVs de la saga."""
    miembro = parse_team(CON_SP, regulation=REG).team.members[0]
    assert "EVs: 252 HP / 12 Def / 252 SpD" in export_set(miembro, stats="ev")


def test_la_conversion_a_ev_puede_pasarse_del_tope_de_la_saga() -> None:
    """Y por eso no vale para pegar en Showdown: 66 SP no caben en 508 EVs."""
    miembro = parse_team(CON_SP, regulation=REG).team.members[0]
    linea = next(x for x in export_set(miembro, stats="ev").splitlines() if x.startswith("EVs:"))
    total = sum(int(t.split()[0]) for t in linea.removeprefix("EVs:").split("/"))
    assert total > 508, "el presupuesto de Champions no cabe en el de la saga"


def test_export_omite_las_stats_a_cero() -> None:
    miembro = parse_team(MINIMO, regulation=REG).team.members[0]
    assert "EVs" not in export_set(miembro)


@pytest.mark.parametrize(
    "texto", [COMPLETO, MINIMO, CON_GENERO_SIN_MOTE, MEGA, CON_SP, EQUIPO_DE_DOS]
)
@pytest.mark.parametrize("stats", ["ev", "sp"])
def test_ida_y_vuelta(texto: str, stats: Literal["ev", "sp"]) -> None:
    """RF-02: exportar y volver a importar da el mismo equipo.

    La comparación es sobre el `Team`, no sobre el texto: el paste exportado
    usa identificadores (`fluttermane`) donde el original tenía nombres para
    leer (`Flutter Mane`), y los EVs se han normalizado a SP.
    """
    original = parse_team(texto, regulation=REG).team
    ida_y_vuelta = parse_team(export_team(original, stats=stats), regulation=REG).team
    assert ida_y_vuelta == original


# --- Nombres para mostrar (RF-02) -----------------------------------------


def test_sin_nombres_se_escriben_los_identificadores() -> None:
    miembro = parse_team(COMPLETO, regulation=REG).team.members[0]
    assert "fluttermane" in export_set(miembro)


def test_con_nombres_el_paste_es_legible() -> None:
    """Con identificadores, VGC Multi Calc no importa nada. Probado a mano."""
    nombres = ExportNames(
        species={"fluttermane": "Flutter Mane"},
        moves={"moonblast": "Moonblast", "icywind": "Icy Wind"},
        items={"choicespecs": "Choice Specs"},
        abilities={"protosynthesis": "Protosynthesis"},
    )
    salida = export_set(parse_team(COMPLETO, regulation=REG).team.members[0], names=nombres)
    assert "Pelusa (Flutter Mane) (F) @ Choice Specs" in salida
    assert "Ability: Protosynthesis" in salida
    assert "- Icy Wind" in salida
    assert "fluttermane" not in salida


def test_lo_que_no_tenga_nombre_se_queda_con_su_id() -> None:
    nombres = ExportNames(species={"fluttermane": "Flutter Mane"})
    salida = export_set(parse_team(COMPLETO, regulation=REG).team.members[0], names=nombres)
    assert "Flutter Mane" in salida
    assert "choicespecs" in salida


def test_la_ida_y_vuelta_aguanta_con_nombres() -> None:
    """El paste bonito tiene que volver a parsearse igual."""
    nombres = ExportNames(
        species={"fluttermane": "Flutter Mane"},
        moves={
            "moonblast": "Moonblast",
            "shadowball": "Shadow Ball",
            "protect": "Protect",
            "icywind": "Icy Wind",
        },
        items={"choicespecs": "Choice Specs"},
        abilities={"protosynthesis": "Protosynthesis"},
    )
    original = parse_team(COMPLETO, regulation=REG).team
    vuelta = parse_team(export_team(original, names=nombres), regulation=REG).team
    assert vuelta == original


# --- Las Megas, que no vuelven de su propio nombre -------------------------

FLOETTE = Species(
    id="floettemega",
    name="Mega Floette",
    types=("fairy",),
    base_stats=StatTable(hp=74, atk=65, def_=98, spa=130, spd=128, spe=75),
    abilities=("flowerveil",),
)


def test_una_mega_vuelve_de_su_nombre_para_mostrar() -> None:
    """`Mega Floette` da `megafloette`, y la BD la guarda como `floettemega`.

    Le pasa a las 96 Megas. Sin el dex delante, un paste escrito por la
    propia app no se podía volver a leer: salían todas como si no
    estuvieran en el roster, que es justo lo contrario de lo que pasaba.
    """
    dex = MemoryDex(species=[FLOETTE])
    equipo = parse_team("Mega Floette @ Floettite", regulation=REG, dex=dex).team

    assert equipo.members[0].species == "floettemega"


def test_el_nombre_de_showdown_tambien_vale() -> None:
    """Un paste de verdad escribe `Floette-Mega`, y ese ya era el id."""
    dex = MemoryDex(species=[FLOETTE])
    equipo = parse_team("Floette-Mega @ Floettite", regulation=REG, dex=dex).team

    assert equipo.members[0].species == "floettemega"


def test_lo_que_el_dex_no_conoce_se_queda_como_estaba() -> None:
    """Que lo cuente la legalidad, que es quien sabe decirlo bien."""
    equipo = parse_team("Noexiste @ Leftovers", regulation=REG, dex=MemoryDex()).team

    assert equipo.members[0].species == "noexiste"


def test_la_ida_y_vuelta_de_una_mega() -> None:
    """Exportar y volver a importar es lo que hacen `Copiar` e `Importar`."""
    dex = MemoryDex(species=[FLOETTE])
    nombres = ExportNames(species={"floettemega": "Mega Floette"})
    fuera = export_set(PokemonSet(species="floettemega"), names=nombres)

    assert parse_team(fuera, regulation=REG, dex=dex).team.members[0].species == "floettemega"
