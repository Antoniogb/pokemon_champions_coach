"""Tests de la API (RF-23).

La web pinta lo que devuelve esto, así que lo que se prueba aquí es el
contrato: que los informes salgan enteros y que un paste roto sea un 422 con
la línea, no un 500.
"""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

import pytest

warnings.filterwarnings("ignore", message=".*httpx.*")

from fastapi.testclient import TestClient  # noqa: E402

from champions_coach.change import most_used_set  # noqa: E402
from champions_coach.config import load_config  # noqa: E402
from champions_coach.meta import MetaStats  # noqa: E402
from champions_coach.natures import NATURES  # noqa: E402
from champions_coach.typechart import TYPE_NAMES_ES, TYPES  # noqa: E402
from champions_coach.web.api import get_app  # noqa: E402

RAIZ = Path(__file__).resolve().parents[1]
DB = RAIZ / "data" / "champions.sqlite"

pytestmark = pytest.mark.skipif(
    not DB.is_file(), reason="no hay BD: genérala con `python -m champions_coach.ingest.pull`"
)

EQUIPO = """\
Incineroar @ Sitrus Berry
Ability: Intimidate
Level: 50
EVs: 31 HP / 15 Def / 20 SpD
Sassy Nature
- Fake Out
- Parting Shot
- Flare Blitz
- Darkest Lariat

Garchomp @ Life Orb
Ability: Rough Skin
Level: 50
EVs: 2 HP / 32 Atk / 32 Spe
Jolly Nature
- Earthquake
- Dragon Claw
- Protect
- Stomping Tantrum"""


@pytest.fixture
def cliente() -> Iterator[TestClient]:
    with TestClient(get_app(load_config(RAIZ / "config.toml"))) as c:
        yield c


def test_health(cliente: TestClient) -> None:
    datos = cliente.get("/api/health").json()
    assert datos["regulation"] == load_config(RAIZ / "config.toml").regulation
    assert datos["species"] > 300
    assert datos["has_usage"]


def test_health_dice_hasta_cuando_vale_la_regulacion(cliente: TestClient) -> None:
    """Quien decide si ha caducado es el servidor, no la página.

    La página solo pinta el aviso. Si la comparación de fechas viviera
    también en JavaScript habría dos y acabarían discrepando.
    """
    regulacion = load_config(RAIZ / "config.toml").active_regulation()
    assert regulacion.valid_until is not None, "la regulación activa no tiene fecha"

    datos = cliente.get("/api/health").json()
    assert datos["valid_until"] == regulacion.valid_until.isoformat()
    assert datos["expired"] is (date.today() > regulacion.valid_until)


def test_health_dice_de_donde_sale_el_roster(cliente: TestClient) -> None:
    """Las reglas pueden ir por delante del roster, y hay que poder verlo.

    Pasa los días que van desde que sale una regulación hasta que el repo
    de datos publica su delta. Hay dos salidas y la página enseña la que
    toque: o `pull` construye con el delta anterior (y entonces
    `roster_regulation` dice con cuál), o tira del roster de Showdown, que
    sí está (y entonces lo dice `roster_source`). Lo que no vale es ninguna
    de las dos: sería enseñar un roster viejo bajo un nombre nuevo sin que
    se note.
    """
    datos = cliente.get("/api/health").json()
    if datos["roster_regulation"].lower() == datos["regulation"].lower():
        return  # el delta de la regulación activa ya está publicado
    assert datos["roster_regulation"] or datos["roster_source"], (
        "el roster no es el de la regulación activa y la app no dice por qué"
    )


def test_la_pagina_se_sirve(cliente: TestClient) -> None:
    respuesta = cliente.get("/")
    assert respuesta.status_code == 200
    assert "Champions Coach" in respuesta.text


def test_los_estaticos_se_sirven(cliente: TestClient) -> None:
    for ruta in ("/static/app.css", "/static/app.js"):
        assert cliente.get(ruta).status_code == 200


def test_analyze_devuelve_los_cuatro_informes(cliente: TestClient) -> None:
    datos = cliente.post("/api/analyze", json={"paste": EQUIPO, "top": 8}).json()
    for clave in ("team", "legality", "types", "roles", "meta", "candidates"):
        assert clave in datos, clave
    assert len(datos["team"]["members"]) == 2
    assert datos["regulation"] == load_config(RAIZ / "config.toml").regulation


def test_los_avisos_del_parser_llegan_a_la_web(cliente: TestClient) -> None:
    """El `EVs:` que en realidad son SP: el usuario tiene que verlo."""
    datos = cliente.post("/api/analyze", json={"paste": EQUIPO}).json()
    assert any("Stat Points" in a for a in datos["warnings"])


def test_los_candidatos_vienen_con_su_justificacion(cliente: TestClient) -> None:
    datos = cliente.post("/api/analyze", json={"paste": EQUIPO}).json()
    assert datos["candidates"]
    for lista in datos["candidates"]:
        for candidato in lista["candidates"]:
            assert candidato["why"]
            assert "**" not in candidato["why"], "la web lo pinta como texto, no markdown"


def test_lo_no_comprobado_viaja_en_el_json(cliente: TestClient) -> None:
    """ "Datos no disponibles" tiene que llegar a la web, no quedarse en la CLI.

    Con la BD de verdad ya no queda nada sin comprobar —el roster sale de
    Showdown y los objetos prohibidos también—, así que aquí lo que se
    comprueba es que el campo viaja y que hoy está vacío. Que un día deje de
    estarlo es justo lo que uno querría enterarse por un test. El mecanismo
    con un hueco de verdad se prueba en `test_legality.py`.
    """
    datos = cliente.post("/api/analyze", json={"paste": EQUIPO}).json()
    assert datos["legality"]["unchecked"] == []


def test_un_paste_roto_es_422_con_la_linea(cliente: TestClient) -> None:
    respuesta = cliente.post("/api/analyze", json={"paste": "Garchomp\nEVs: 252 Fue"})
    assert respuesta.status_code == 422
    detalle = respuesta.json()["detail"]
    assert detalle["linea"] == 2
    assert "stat desconocida" in detalle["mensaje"]


def test_un_paste_vacio_no_pasa_la_validacion(cliente: TestClient) -> None:
    assert cliente.post("/api/analyze", json={"paste": ""}).status_code == 422


def test_check_change(cliente: TestClient) -> None:
    respuesta = cliente.post(
        "/api/check-change",
        json={"paste": EQUIPO, "change": {"member": 1, "species": "Pelipper"}},
    )
    assert respuesta.status_code == 200
    informe = respuesta.json()
    assert informe["change"].startswith("miembro 1")
    assert "fixed" in informe
    assert "broken" in informe


def test_check_change_sobre_un_miembro_que_no_existe(cliente: TestClient) -> None:
    respuesta = cliente.post(
        "/api/check-change",
        json={"paste": EQUIPO, "change": {"member": 9, "item": "leftovers"}},
    )
    assert respuesta.status_code == 422
    assert "no hay un miembro" in respuesta.json()["detail"]


# --- El editor (RF-23) ----------------------------------------------------


def test_el_dex_trae_todo_lo_elegible(cliente: TestClient) -> None:
    datos = cliente.get("/api/dex").json()
    assert len(datos["species"]) > 300
    assert datos["items"]
    assert len(datos["natures"]) == 25
    assert datos["limits"]["sp_total"] == 66
    assert datos["limits"]["sp_stat"] == 32


def test_las_especies_vienen_ordenadas_por_uso(cliente: TestClient) -> None:
    especies = cliente.get("/api/dex").json()["species"]
    usos = [e["usage"] or 0.0 for e in especies]
    assert usos == sorted(usos, reverse=True)


def test_cada_especie_trae_su_sprite_y_sus_tipos(cliente: TestClient) -> None:
    for especie in cliente.get("/api/dex").json()["species"][:20]:
        assert especie["sprite"].startswith("https://play.pokemonshowdown.com/")
        assert especie["types_es"]
        assert especie["base_stats"]["hp"] > 0


def test_el_learnset_es_el_de_esa_especie(cliente: TestClient) -> None:
    """La garantía estructural: si no se puede elegir, no se puede equivocar."""
    movimientos = {m["id"] for m in cliente.get("/api/species/sneasler/options").json()["moves"]}
    assert "closecombat" in movimientos
    assert "earthquake" not in movimientos, "Sneasler no lo aprende"


def test_el_learnset_de_algo_que_no_existe(cliente: TestClient) -> None:
    assert cliente.get("/api/species/pikablu/options").status_code == 404


def test_analizar_un_equipo_del_editor(cliente: TestClient) -> None:
    equipo = {
        "regulation": "M-C",
        "members": [
            {
                "species": "garchomp",
                "ability": "roughskin",
                "nature": "jolly",
                "sp": {"hp": 2, "atk": 32, "spe": 32},
                "moves": ["earthquake", "protect"],
                "level": 50,
            }
        ],
    }
    datos = cliente.post("/api/analyze-team", json={"team": equipo}).json()
    assert datos["team"]["members"][0]["species"] == "garchomp"
    assert datos["roles"]["missing"]


def test_exportar_usa_nombres_para_mostrar(cliente: TestClient) -> None:
    """Vidasfera no está en la lista de objetos y aun así tiene que salir bien.

    Con `@ lifeorb`, VGC Multi Calc no importa nada (RF-02).
    """
    equipo = {
        "regulation": "M-C",
        "members": [
            {
                "species": "garchomp",
                "item": "lifeorb",
                "ability": "roughskin",
                "nature": "jolly",
                "sp": {"atk": 32},
                "moves": ["earthquake"],
                "level": 50,
            }
        ],
    }
    paste = cliente.post("/api/export", json={"team": equipo}).json()["paste"]
    assert paste.startswith("Garchomp @ Life Orb")
    assert "Ability: Rough Skin" in paste
    assert "- Earthquake" in paste


def test_la_formula_que_usa_la_web_reproduce_la_de_python(cliente: TestClient) -> None:
    """La web calcula la stat final en JavaScript para que el slider responda.

    Eso es duplicar la fórmula, que es justo lo que no queremos; el apaño es
    que las constantes salgan de `sp.py` y no estén escritas en el JS. Este
    test comprueba que con esas constantes se obtiene lo mismo.
    """
    from champions_coach.sp import hp_stat, other_stat

    f = cliente.get("/api/dex").json()["formula"]
    arriba_n, arriba_d = f["nature_up"]
    abajo_n, abajo_d = f["nature_down"]
    for base in (1, 40, 80, 130, 255):
        for puntos in (0, 1, 17, 32):
            assert base + f["hp_offset"] + puntos == hp_stat(base, puntos)
            bruto = base + f["stat_offset"] + puntos
            assert bruto == other_stat(base, puntos, 0)
            assert bruto * arriba_n // arriba_d == other_stat(base, puntos, 1)
            assert bruto * abajo_n // abajo_d == other_stat(base, puntos, -1)


def test_el_dex_trae_los_dieciocho_tipos(cliente: TestClient) -> None:
    """El filtro por tipo de la web se dibuja con esta lista, no con una suya.

    Si alguna especie tuviera un tipo que no está aquí, habría Pokémon
    imposibles de encontrar filtrando.
    """
    datos = cliente.get("/api/dex").json()
    tipos = datos["types"]
    assert [t["id"] for t in tipos] == list(TYPES)
    assert {t["name"] for t in tipos} == set(TYPE_NAMES_ES.values())

    conocidos = {t["id"] for t in tipos}
    for especie in datos["species"]:
        assert set(especie["types"]) <= conocidos, especie["id"]
        assert len(especie["types"]) == len(especie["types_es"])


def test_cada_movimiento_del_learnset_trae_su_tipo(cliente: TestClient) -> None:
    movimientos = cliente.get("/api/species/incineroar/options").json()["moves"]
    assert movimientos
    for m in movimientos:
        assert m["type"] in TYPES, m
        assert m["type_es"] == TYPE_NAMES_ES[m["type"]]
        assert m["category"] in ("physical", "special", "status")

    # El filtro por tipo del selector de movimientos se apoya en esto.
    siniestros = {m["name"] for m in movimientos if m["type"] == "dark"}
    assert "Darkest Lariat" in siniestros


def test_las_opciones_traen_el_uso_de_esa_especie(cliente: TestClient) -> None:
    """Lo que lleva la gente, para poder ordenar por ahí sin inventarse nada."""
    datos = cliente.get("/api/species/incineroar/options").json()

    assert datos["abilities"]["intimidate"] > 0.9, "casi todos llevan Intimidación"
    assert datos["items"]["sitrusberry"] > 0.5
    assert 0 < datos["spreads_seen"] <= 1

    # Las naturalezas salen de sumar los spreads `Adamant:31/0/...`.
    assert datos["natures"]
    assert set(datos["natures"]) <= set(NATURES), "alguna naturaleza no existe"
    assert abs(sum(datos["natures"].values()) - datos["spreads_seen"]) < 1e-6

    usados = [m for m in datos["moves"] if m["usage"]]
    assert usados == sorted(usados, key=lambda m: -m["usage"]), "de más llevado a menos"


def test_ordenar_por_uso_no_esconde_nada_legal(cliente: TestClient) -> None:
    """El orden es una ayuda, no un filtro: el learnset sigue entero.

    Es la misma idea que el resto del editor: si una opción es legal se
    ofrece, aunque no la juegue nadie; solo que más abajo.
    """
    movimientos = cliente.get("/api/species/incineroar/options").json()["moves"]
    sin_uso = [m["name"] for m in movimientos if m["usage"] is None]
    assert sin_uso, "alguno habrá que nadie lleve"
    assert "Flare Blitz" in {m["name"] for m in movimientos}


def test_el_dex_trae_las_tres_categorias(cliente: TestClient) -> None:
    categorias = cliente.get("/api/dex").json()["categories"]
    assert [c["id"] for c in categorias] == ["physical", "special", "status"]
    assert [c["name"] for c in categorias] == ["Físico", "Especial", "Estado"]


def test_cada_movimiento_trae_su_ficha_entera(cliente: TestClient) -> None:
    """El selector pinta una tabla, así que necesita la ficha, no solo el nombre."""
    movimientos = {
        m["name"]: m for m in cliente.get("/api/species/incineroar/options").json()["moves"]
    }

    llamarada = movimientos["Flare Blitz"]
    assert llamarada["power"] == 120
    assert llamarada["accuracy"] == 100
    assert llamarada["pp"] == 15
    assert llamarada["category_es"] == "Físico"
    assert llamarada["target_es"] == "1 adyacente"
    assert llamarada["short_desc"]

    # Un movimiento de estado tiene potencia 0, que no es "pega 0".
    assert movimientos["Protect"]["category"] == "status"
    assert movimientos["Protect"]["power"] == 0
    assert movimientos["Protect"]["priority"] > 0, "Protección va primero"

    # En dobles importa a cuántos pega: Gruñido le da a los dos rivales.
    assert movimientos["Snarl"]["target_es"] == "los 2 rivales"


def test_las_especies_traen_el_nombre_de_sus_habilidades(cliente: TestClient) -> None:
    especies = {e["id"]: e for e in cliente.get("/api/dex").json()["species"]}
    incineroar = especies["incineroar"]
    assert "intimidate" in incineroar["abilities"]
    assert "Intimidate" in incineroar["ability_names"]
    assert len(incineroar["abilities"]) == len(incineroar["ability_names"])


def test_el_dex_trae_todo_lo_que_la_pagina_espera(cliente: TestClient) -> None:
    """Contrato con `CAMPOS_DEX` de `app.js`.

    La página comprueba estos campos al arrancar y avisa si falta alguno,
    porque el servidor se puede quedar atrás (los estáticos se leen del disco
    y el Python no). Esta lista tiene que seguir a la de allí.
    """
    esperados = {
        "regulation",
        "species",
        "items",
        "natures",
        "types",
        "categories",
        "limits",
        "formula",
        "features",
    }
    assert esperados <= set(cliente.get("/api/dex").json())


def test_el_dex_declara_lo_que_la_api_sabe_hacer(cliente: TestClient) -> None:
    """Contrato con `CAPACIDADES` de `app.js`.

    Los campos de arriba solo pillan al servidor viejo cuando le falta algo
    en la respuesta. Un campo de **entrada** nuevo no se nota: Pydantic se
    traga lo que no conoce. Pasó con `rivals`: la página pedía los seis del
    rival y un servidor de antes contestaba con el meta, sin error ninguno.
    """
    declaradas = set(cliente.get("/api/dex").json()["features"])
    assert {"rivals", "preview-leads", "team-guide", "learners"} <= declaradas

    assert cliente.get("/api/learners/fakeout").status_code == 200

    # Y cada capacidad declarada tiene que ser verdad, no una promesa.
    equipo = {"regulation": "M-C", "members": [{"species": "garchomp"}]}
    assert cliente.post("/api/team-guide", json={"team": equipo}).status_code == 200

    preview = cliente.post(
        "/api/team-preview",
        json={"team": equipo, "rivals": ["kingambit"]},
    ).json()
    assert "leads" in preview

    velocidades = cliente.post(
        "/api/speeds", json={"team": equipo, "rivals": ["kingambit"], "top": 50}
    ).json()
    suyos = [f for f in velocidades["rows"] if not f["mine"]]
    assert [f["species"] for f in suyos] == ["kingambit"], "`rivals` manda sobre `top`"


def test_el_set_mas_usado_es_el_mismo_que_propone_el_consejero(cliente: TestClient) -> None:
    """El botón de la web no arma su propio set: llama al del núcleo.

    Si esto se separara, la web y el agente te dirían cosas distintas sobre
    el mismo Pokémon.
    """
    desde_la_api = cliente.get("/api/species/incineroar/common-set").json()

    config = load_config(RAIZ / "config.toml")
    with MetaStats(config.sqlite_path) as stats:
        del_nucleo = most_used_set("incineroar", stats).model_dump(mode="json", by_alias=True)

    assert desde_la_api == del_nucleo
    assert desde_la_api["moves"], "de Incineroar hay partidas de sobra"
    assert desde_la_api["ability"] == "intimidate"


def test_el_set_mas_usado_de_algo_que_no_existe(cliente: TestClient) -> None:
    assert cliente.get("/api/species/pikablu/common-set").status_code == 404


def test_el_cruce_calcula_las_dos_direcciones(cliente: TestClient) -> None:
    """En dobles importa igual lo que haces que lo que te hacen."""
    r = cliente.post(
        "/api/matchup",
        json={
            "member": {
                "species": "garchomp",
                "item": "lifeorb",
                "ability": "roughskin",
                "nature": "jolly",
                "sp": {"hp": 2, "atk": 32, "spe": 32},
                "moves": ["earthquake", "dragonclaw", "protect"],
            },
            "rival": "incineroar",
        },
    )
    assert r.status_code == 200
    datos = r.json()

    assert datos["rival_name"] == "Incineroar"
    assert datos["rival_has_stats"]
    assert datos["rival_summary"], "hay que decir con qué set se ha calculado"

    # Protección no hace daño, así que no aparece: de tres movimientos, dos golpes.
    assert {g["move"] for g in datos["outgoing"]} == {"earthquake", "dragonclaw"}
    assert datos["incoming"], "el rival también pega"

    # De lo que más quita a lo que menos, en las dos direcciones.
    for lado in ("outgoing", "incoming"):
        maximos = [g["max"] for g in datos[lado]]
        assert maximos == sorted(maximos, reverse=True)


def test_el_cruce_usa_el_set_mas_jugado_del_rival(cliente: TestClient) -> None:
    """El set del rival no lo manda la página: lo pone el núcleo.

    Si lo mandara, el número dependería de lo que alguien se imagine que
    lleva el rival, y dos personas verían cosas distintas.
    """
    cuerpo = {
        "member": {"species": "garchomp", "moves": ["earthquake"]},
        "rival": "incineroar",
    }
    datos = cliente.post("/api/matchup", json=cuerpo).json()
    config = load_config(RAIZ / "config.toml")
    with MetaStats(config.sqlite_path) as stats:
        esperado = most_used_set("incineroar", stats)
    assert datos["rival_set"] == esperado.model_dump(mode="json", by_alias=True)


def test_el_critico_pega_mas(cliente: TestClient) -> None:
    def maximo(**campo: object) -> int:
        datos = cliente.post(
            "/api/matchup",
            json={
                "member": {"species": "garchomp", "moves": ["earthquake"]},
                "rival": "incineroar",
                "field": campo,
            },
        ).json()
        return int(datos["outgoing"][0]["max"])

    assert maximo(critical=True) > maximo()


def _cruce(cliente: TestClient, **extra: object) -> dict[str, dict[str, int]]:
    """Los dos lados del cruce, por movimiento, para comparar números."""
    datos = cliente.post(
        "/api/matchup",
        json={
            "member": {
                "species": "garchomp",
                "moves": ["earthquake", "dracometeor"],
                "sp": {"atk": 32, "spa": 32},
            },
            "rival": "incineroar",
            **extra,
        },
    ).json()
    return {
        lado: {g["move"]: int(g["max"]) for g in datos[lado]} for lado in ("outgoing", "incoming")
    }


def test_intimidacion_baja_el_fisico_y_deja_el_especial(cliente: TestClient) -> None:
    """Un -1 en ataque es exactamente eso: ataque, no ataque especial.

    El motor ya sabía de etapas; lo que faltaba era que alguien se las pidiera.
    """
    normal = _cruce(cliente)["outgoing"]
    intimidado = _cruce(cliente, boosts={"atk": -1})["outgoing"]

    assert intimidado["earthquake"] < normal["earthquake"]
    assert intimidado["dracometeor"] == normal["dracometeor"]


def test_las_subidas_del_rival_son_del_rival(cliente: TestClient) -> None:
    """`rival_boosts` toca al otro Pokémon, le pegues tú o te pegue él."""
    normal = _cruce(cliente)
    con_defensa = _cruce(cliente, rival_boosts={"def": 2})

    assert con_defensa["outgoing"]["earthquake"] < normal["outgoing"]["earthquake"]
    assert con_defensa["incoming"] == normal["incoming"], "subirle la defensa no le da ataque"

    con_ataque = _cruce(cliente, rival_boosts={"atk": 2})["incoming"]
    assert any(con_ataque[m] > normal["incoming"][m] for m in con_ataque)


def test_el_estado_llega_hasta_el_calculo(cliente: TestClient) -> None:
    """La quemadura parte los físicos y deja en paz los especiales."""
    normal = _cruce(cliente)["outgoing"]
    quemado = _cruce(cliente, status="brn")["outgoing"]

    assert quemado["earthquake"] < normal["earthquake"]
    assert quemado["dracometeor"] == normal["dracometeor"]


def test_el_estado_del_rival_es_del_rival(cliente: TestClient) -> None:
    normal = _cruce(cliente)
    suyo = _cruce(cliente, rival_status="brn")

    assert suyo["outgoing"] == normal["outgoing"], "quemarle a él no te quema a ti"
    assert any(suyo["incoming"][m] < normal["incoming"][m] for m in suyo["incoming"])


def test_comandar_sube_las_cuatro_stats_a_la_vez(cliente: TestClient) -> None:
    """Dondozo con Tatsugiri al lado: +2 en todo, físico y especial."""
    normal = _cruce(cliente)["outgoing"]
    comandado = _cruce(cliente, boosts={"atk": 2, "def": 2, "spa": 2, "spd": 2})["outgoing"]

    assert comandado["earthquake"] > normal["earthquake"]
    assert comandado["dracometeor"] > normal["dracometeor"], "+2 también en el especial"


def test_el_inicio_lento_se_puede_apagar_desde_la_api(cliente: TestClient) -> None:
    def maximo(**extra: object) -> int:
        datos = cliente.post(
            "/api/matchup",
            json={
                "member": {
                    "species": "regigigas",
                    "ability": "slowstart",
                    "moves": ["bodyslam"],
                    "sp": {"atk": 32},
                },
                "rival": "incineroar",
                **extra,
            },
        ).json()
        return int(datos["outgoing"][0]["max"])

    assert maximo() < maximo(slow_start=False), "por defecto cuenta: son los 5 primeros turnos"


def test_un_estado_que_no_existe_se_rechaza(cliente: TestClient) -> None:
    r = cliente.post(
        "/api/matchup",
        json={
            "member": {"species": "garchomp", "moves": ["earthquake"]},
            "rival": "incineroar",
            "status": "maldito",
        },
    )
    assert r.status_code == 422


def test_una_etapa_imposible_se_rechaza(cliente: TestClient) -> None:
    """-6..+6 es todo lo que hay en el juego."""
    r = cliente.post(
        "/api/matchup",
        json={
            "member": {"species": "garchomp", "moves": ["earthquake"]},
            "rival": "incineroar",
            "boosts": {"atk": -7},
        },
    )
    assert r.status_code == 422


def test_las_subidas_tambien_valen_contra_el_meta(cliente: TestClient) -> None:
    """El panel es el mismo, así que los mandos tienen que valer en los dos modos."""

    def maximo(**extra: object) -> int:
        datos = cliente.post(
            "/api/meta-damage",
            json={
                "member": {"species": "garchomp", "moves": ["earthquake"], "sp": {"atk": 32}},
                "move": "earthquake",
                "top": 3,
                **extra,
            },
        ).json()
        return int(datos["targets"][0]["max"])

    assert maximo(boosts={"atk": -1}) < maximo()


def test_el_cruce_contra_alguien_que_no_existe(cliente: TestClient) -> None:
    r = cliente.post(
        "/api/matchup",
        json={"member": {"species": "garchomp", "moves": ["earthquake"]}, "rival": "pikablu"},
    )
    assert r.status_code == 404


def test_el_rival_puede_llevar_el_set_que_tu_le_pongas(cliente: TestClient) -> None:
    """El set del meta es el valor por defecto, no una imposición."""
    miembro = {"species": "garchomp", "moves": ["earthquake"], "sp": {"atk": 32}}

    del_meta = cliente.post("/api/matchup", json={"member": miembro, "rival": "incineroar"}).json()
    assert del_meta["using_meta_set"]

    tocho = {
        "species": "incineroar",
        "ability": "intimidate",
        "nature": "impish",
        "sp": {"hp": 32, "def": 32},
        "moves": ["flareblitz"],
    }
    a_medida = cliente.post(
        "/api/matchup",
        json={"member": miembro, "rival": "incineroar", "rival_set": tocho},
    ).json()

    assert not a_medida["using_meta_set"]
    assert a_medida["rival_set"]["sp"]["def"] == 32
    # Más Defensa, menos daño: el set que se manda es el que se usa.
    assert a_medida["outgoing"][0]["max"] < del_meta["outgoing"][0]["max"]


def test_el_set_del_rival_tiene_que_ser_de_esa_especie(cliente: TestClient) -> None:
    """Si no, calcularías los SP de uno con las stats base de otro."""
    r = cliente.post(
        "/api/matchup",
        json={
            "member": {"species": "garchomp", "moves": ["earthquake"]},
            "rival": "incineroar",
            "rival_set": {"species": "rillaboom"},
        },
    )
    assert r.status_code == 422


def test_un_ataque_contra_todo_el_meta(cliente: TestClient) -> None:
    datos = cliente.post(
        "/api/meta-damage",
        json={
            "member": {"species": "garchomp", "sp": {"atk": 32}, "moves": ["earthquake"]},
            "move": "earthquake",
            "top": 10,
        },
    ).json()

    assert datos["move_name"] == "Earthquake"
    assert len(datos["targets"]) <= 10
    assert all(t["sprite"].startswith("https://") for t in datos["targets"])

    # De lo que más se lleva a lo que menos: es el orden en que se mira.
    porcentajes = [t["max_percent"] for t in datos["targets"]]
    assert porcentajes == sorted(porcentajes, reverse=True)

    # Los que vuelan no reciben Terremoto, y eso tiene que verse.
    voladores = [t for t in datos["targets"] if "flying" in t["types"]]
    for t in voladores:
        assert t["immune"] and t["max"] == 0, t["name"]


def test_contra_el_meta_con_un_movimiento_de_estado(cliente: TestClient) -> None:
    r = cliente.post(
        "/api/meta-damage",
        json={
            "member": {"species": "garchomp", "moves": ["protect"]},
            "move": "protect",
        },
    )
    assert r.status_code == 422


def test_contra_el_meta_admite_pedir_muchos(cliente: TestClient) -> None:
    """Cien caben de sobra: el coste es lineal y chico (70 ms medidos)."""
    datos = cliente.post(
        "/api/meta-damage",
        json={
            "member": {"species": "garchomp", "sp": {"atk": 32}, "moves": ["earthquake"]},
            "move": "earthquake",
            "top": 300,
        },
    ).json()
    # No hay 300: solo tienen partidas los que las tienen, y eso es un dato.
    assert 100 < len(datos["targets"]) < 300
    assert all(t["usage"] is not None for t in datos["targets"])
    # La lista va por daño, no por uso, así que en la cola hay gente que casi
    # nadie lleva. Por eso la tabla enseña el % de uso: sin él no se sabe a
    # quién hacer caso.
    usos = [t["usage"] for t in datos["targets"]]
    assert min(usos) < 0.01, "la cola del meta es gente que casi nadie lleva"


def test_cuanto_te_pega_el_meta(cliente: TestClient) -> None:
    """La otra pregunta: no "¿a quién tumbo?" sino "¿quién me tumba?"."""
    datos = cliente.post(
        "/api/meta-damage",
        json={
            "member": {
                "species": "garchomp",
                "sp": {"hp": 2, "atk": 32, "spe": 32},
                "nature": "jolly",
                "moves": ["earthquake"],
            },
            "direction": "incoming",
            "top": 12,
        },
    ).json()

    assert datos["direction"] == "incoming"
    assert not datos["move"], "aquí el movimiento es de cada atacante, no uno global"
    assert datos["targets"]

    for t in datos["targets"]:
        # Cada fila dice con qué te pega: sin eso el número no se puede usar.
        assert t["move"] and t["move_name"] and t["move_type"]
        assert t["max"] > 0, "los que no hacen daño no salen"

    # Del que más te pega al que menos.
    maximos = [t["max_percent"] for t in datos["targets"]]
    assert maximos == sorted(maximos, reverse=True)


def test_el_meta_te_pega_con_lo_que_lleva_de_verdad(cliente: TestClient) -> None:
    """No con lo que podría aprender: eso pintaría un meta que no existe."""
    datos = cliente.post(
        "/api/meta-damage",
        json={
            "member": {"species": "garchomp", "moves": ["earthquake"]},
            "direction": "incoming",
            "top": 5,
        },
    ).json()

    config = load_config(RAIZ / "config.toml")
    with MetaStats(config.sqlite_path) as stats:
        for t in datos["targets"]:
            suyo = most_used_set(t["species"], stats)
            assert t["move"] in suyo.moves, f"{t['name']} no lleva {t['move']}"


def test_en_la_que_entra_no_hace_falta_movimiento(cliente: TestClient) -> None:
    """Y en la que sale sí: sin él no hay nada que calcular."""
    sin_movimiento = {
        "member": {"species": "garchomp", "moves": ["earthquake"]},
        "top": 3,
    }
    assert cliente.post("/api/meta-damage", json=sin_movimiento).status_code == 404
    entrante = {**sin_movimiento, "direction": "incoming"}
    assert cliente.post("/api/meta-damage", json=entrante).status_code == 200


def test_la_tabla_de_velocidades_mezcla_tu_equipo_con_el_meta(cliente: TestClient) -> None:
    """En la misma lista, no en dos: la pregunta es a quién le ganas."""
    datos = cliente.post(
        "/api/speeds",
        json={
            "team": {
                "regulation": "M-C",
                "members": [
                    {
                        "species": "garchomp",
                        "nature": "jolly",
                        "sp": {"hp": 2, "atk": 32, "spe": 32},
                        "moves": ["earthquake"],
                    }
                ],
            },
            "top": 10,
        },
    ).json()

    assert any(f["mine"] for f in datos["rows"])
    assert any(not f["mine"] for f in datos["rows"])

    velocidades = [f["speed"] for f in datos["rows"]]
    assert velocidades == sorted(velocidades, reverse=True)

    # Lo que lleve Pañuelo tiene que decir por qué va tan rápido.
    conpanuelo = [f for f in datos["rows"] if any("Pañuelo" in x for x in f["applied"])]
    for f in conpanuelo:
        assert f["speed"] > f["base_speed"]


def test_las_velocidades_contra_rivales_concretos(cliente: TestClient) -> None:
    """En el team preview la lista ya la has puesto tú: no vale el meta."""
    datos = cliente.post(
        "/api/speeds",
        json={
            "team": {
                "regulation": "M-C",
                "members": [{"species": "garchomp", "nature": "jolly", "sp": {"spe": 32}}],
            },
            "rivals": ["kingambit", "pelipper"],
            "top": 50,
        },
    ).json()

    suyos = [f["species"] for f in datos["rows"] if not f["mine"]]
    assert sorted(suyos) == ["kingambit", "pelipper"], "`top` se ignora si hay rivales"
    assert [f["species"] for f in datos["rows"] if f["mine"]] == ["garchomp"]

    velocidades = [f["speed"] for f in datos["rows"]]
    assert velocidades == sorted(velocidades, reverse=True)


def test_las_velocidades_con_un_rival_que_no_existe(cliente: TestClient) -> None:
    r = cliente.post(
        "/api/speeds",
        json={
            "team": {"regulation": "M-C", "members": [{"species": "garchomp"}]},
            "rivals": ["pikablu"],
        },
    )
    assert r.status_code == 404


def test_el_dano_contra_rivales_concretos(cliente: TestClient) -> None:
    datos = cliente.post(
        "/api/meta-damage",
        json={
            "member": {
                "species": "garchomp",
                "nature": "jolly",
                "sp": {"atk": 32, "spe": 32},
                "moves": ["earthquake"],
            },
            "move": "earthquake",
            "rivals": ["incineroar", "rillaboom"],
            "top": 100,
        },
    ).json()

    assert [t["species"] for t in datos["targets"]] == ["incineroar", "rillaboom"]


def test_el_dano_que_recibes_de_rivales_concretos(cliente: TestClient) -> None:
    """La otra dirección: con qué te pega más fuerte cada uno de los suyos."""
    datos = cliente.post(
        "/api/meta-damage",
        json={
            "member": {"species": "garchomp", "nature": "jolly", "moves": ["earthquake"]},
            "direction": "incoming",
            "rivals": ["incineroar"],
        },
    ).json()

    assert [t["species"] for t in datos["targets"]] == ["incineroar"]
    assert datos["targets"][0]["move_name"], "dice con qué te pega"


def test_el_espacio_raro_invierte_la_tabla(cliente: TestClient) -> None:
    equipo = {
        "regulation": "M-C",
        "members": [{"species": "garchomp", "nature": "jolly", "sp": {"spe": 32}}],
    }
    normal = cliente.post("/api/speeds", json={"team": equipo, "top": 8}).json()
    raro = cliente.post("/api/speeds", json={"team": equipo, "top": 8, "trick_room": True}).json()

    assert raro["trick_room"]
    assert [f["name"] for f in raro["rows"]] == [f["name"] for f in normal["rows"]][::-1]


def test_la_tabla_de_velocidades_solo_con_tu_equipo(cliente: TestClient) -> None:
    datos = cliente.post(
        "/api/speeds",
        json={
            "team": {
                "regulation": "M-C",
                "members": [{"species": "garchomp"}, {"species": "incineroar"}],
            },
            "top": 0,
        },
    ).json()
    assert len(datos["rows"]) == 2
    assert all(f["mine"] for f in datos["rows"])


def test_el_cruce_dice_quien_mueve_antes(cliente: TestClient) -> None:
    """En dobles da igual que le quites el 95 % si te tumba antes."""
    datos = cliente.post(
        "/api/matchup",
        json={
            "member": {
                "species": "garchomp",
                "nature": "jolly",
                "sp": {"hp": 2, "atk": 32, "spe": 32},
                "moves": ["earthquake"],
            },
            "rival": "incineroar",
        },
    ).json()

    v = datos["speed"]
    assert v["faster"] == "mine", "Garchomp con 32 en Velocidad le gana a Incineroar"
    assert v["difference"] == v["mine"]["speed"] - v["rival"]["speed"]


def test_el_clima_del_panel_cambia_quien_va_antes(cliente: TestClient) -> None:
    """Venusaur con Clorofila a pleno sol adelanta a un Garchomp rápido."""

    def cruce(clima: str) -> Any:
        return cliente.post(
            "/api/matchup",
            json={
                "member": {
                    "species": "garchomp",
                    "nature": "jolly",
                    "sp": {"spe": 32},
                    "moves": ["earthquake"],
                },
                "rival": "venusaur",
                "field": {"weather": clima},
            },
        ).json()["speed"]

    sin_sol = cruce("none")
    con_sol = cruce("sun")
    assert sin_sol["faster"] == "mine"
    assert con_sol["faster"] == "rival"
    assert con_sol["rival"]["speed"] == sin_sol["rival"]["speed"] * 2
    # Y deja de avisar de la habilidad, porque ya está en el número.
    assert sin_sol["rival"]["caveats"] and not con_sol["rival"]["caveats"]


def test_el_team_preview_dice_cuatro_y_ensena_la_rejilla(cliente: TestClient) -> None:
    """Los cuatro son un resumen de algo que se puede mirar: la rejilla."""
    datos = cliente.post(
        "/api/team-preview",
        json={
            "team": {
                "regulation": "M-C",
                "members": [
                    {
                        "species": "garchomp",
                        "nature": "jolly",
                        "sp": {"atk": 32, "spe": 32},
                        "moves": ["earthquake", "dragonclaw"],
                    },
                    {
                        "species": "incineroar",
                        "nature": "sassy",
                        "sp": {"hp": 31, "def": 15},
                        "moves": ["flareblitz", "darkestlariat"],
                    },
                ],
            },
            "rivals": ["rillaboom", "kingambit", "pelipper"],
        },
    ).json()

    assert len(datos["theirs"]) == 3
    assert len(datos["pairs"]) == 6, "dos míos por tres suyos"
    assert len(datos["mine"]) == 2

    # Con menos de cuatro, se llevan todos los que hay.
    assert len(datos["bring"]) == 2
    assert all(m["bring"] for m in datos["mine"])

    # El orden es por balance, y el balance cuadra con los veredictos.
    for fila in datos["mine"]:
        suyos = [p for p in datos["pairs"] if p["mine"] == fila["species"]]
        assert fila["wins"] == sum(1 for p in suyos if p["verdict"] == "gano")
        assert fila["losses"] == sum(1 for p in suyos if p["verdict"] == "pierdo")
        assert fila["score"] == fila["wins"] - fila["losses"]


def test_la_guia_del_equipo_trae_cada_uno_y_las_parejas(cliente: TestClient) -> None:
    datos = cliente.post(
        "/api/team-guide",
        json={
            "team": {
                "regulation": "M-C",
                "members": [
                    {
                        "species": "garchomp",
                        "nature": "jolly",
                        "sp": {"atk": 32, "spe": 32},
                        "moves": ["earthquake", "protect"],
                    },
                    {
                        "species": "incineroar",
                        "nature": "adamant",
                        "moves": ["fakeout", "flareblitz"],
                    },
                    {"species": "rillaboom", "nature": "adamant", "moves": ["woodhammer"]},
                ],
            }
        },
    ).json()

    assert [m["species"] for m in datos["members"]] == [
        "garchomp",
        "incineroar",
        "rillaboom",
    ]
    assert len(datos["pairs"]) == 3, "tres miembros son tres parejas"

    chomp = datos["members"][0]
    assert "electric" in chomp["immune_to"], "Tierra no recibe Eléctrico"
    assert "electric" in chomp["switch_into"]
    assert "ice" in chomp["weak_to"]
    assert "steel" in chomp["threatens"], "Terremoto pega fuerte al Acero"
    assert chomp["name"] and chomp["sprite"]
    assert "Fake Out" in datos["members"][1]["roles_es"]

    # El núcleo es la primera pareja, y la puntuación sale de las listas.
    primera = datos["pairs"][0]
    assert datos["core"] == [primera["a"], primera["b"]]
    for p in datos["pairs"]:
        tapadas = len(p["a_covers_b"]) + len(p["b_covers_a"])
        assert p["score"] == tapadas - 2 * len(p["shared"])
        assert set(p["shared_quad"]) <= set(p["shared"])

    # Y el orden de Velocidad cuadra con las velocidades de cada ficha.
    por_indice = {m["member"]: m["speed"] for m in datos["members"]}
    velocidades = [por_indice[i] for i in datos["speed_order"]]
    assert velocidades == sorted(velocidades, reverse=True)


def test_la_guia_dice_lo_que_no_ha_podido_mirar(cliente: TestClient) -> None:
    """Un equipo de uno: sin parejas, sin núcleo, y sin inventarse nada."""
    datos = cliente.post(
        "/api/team-guide",
        json={"team": {"regulation": "M-C", "members": [{"species": "garchomp"}]}},
    ).json()
    assert datos["pairs"] == []
    assert datos["core"] is None
    assert datos["missing_roles"], "un solo Pokémon no cubre todos los roles"


def test_la_guia_de_aperturas_cuadra_con_la_rejilla(cliente: TestClient) -> None:
    """Cada apertura tiene que poder comprobarse mirando los cruces."""
    datos = cliente.post(
        "/api/team-preview",
        json={
            "team": {
                "regulation": "M-C",
                "members": [
                    {"species": "garchomp", "nature": "jolly", "moves": ["earthquake"]},
                    {"species": "incineroar", "nature": "adamant", "moves": ["flareblitz"]},
                    {"species": "rillaboom", "nature": "adamant", "moves": ["woodhammer"]},
                ],
            },
            "rivals": ["kingambit", "pelipper"],
        },
    ).json()

    # Tres candidatos dan tres parejas, sin repetir ninguna.
    assert len(datos["leads"]) == 3
    assert len({tuple(a["pair"]) for a in datos["leads"]}) == 3

    cruces = {(p["mine"], p["theirs"]): p["verdict"] for p in datos["pairs"]}
    for apertura in datos["leads"]:
        uno, otro = apertura["pair"]
        for suyo in (s["id"] for s in datos["theirs"]):
            gana = {cruces[(uno, suyo)], cruces[(otro, suyo)]}
            assert (suyo in apertura["covered"]) == ("gano" in gana)
            assert (suyo in apertura["threats"]) == (gana == {"pierdo"})
        assert apertura["score"] == len(apertura["covered"]) - 2 * len(apertura["threats"])
        # El peligro es siempre un subconjunto de las amenazas.
        assert set(apertura["danger"]) <= set(apertura["threats"])

    # Y vienen de mejor a peor.
    assert [a["score"] for a in datos["leads"]] == sorted(
        (a["score"] for a in datos["leads"]), reverse=True
    )


def test_sin_dos_para_salir_no_hay_guia_de_aperturas(cliente: TestClient) -> None:
    datos = cliente.post(
        "/api/team-preview",
        json={
            "team": {"regulation": "M-C", "members": [{"species": "garchomp"}]},
            "rivals": ["kingambit"],
        },
    ).json()
    assert datos["leads"] == []


def test_el_team_preview_con_un_rival_que_no_existe(cliente: TestClient) -> None:
    r = cliente.post(
        "/api/team-preview",
        json={
            "team": {"regulation": "M-C", "members": [{"species": "garchomp"}]},
            "rivals": ["pikablu"],
        },
    )
    assert r.status_code == 404


def test_el_dex_dice_que_mega_va_con_que_base(cliente: TestClient) -> None:
    """Es lo que la página necesita para decidir si enseña el botón de Mega.

    Las dos cosas en la misma respuesta: de quién sale la Mega y con qué
    piedra. Sin las dos no se puede saber que Garchomp con Garchompita
    puede pasar a ser Mega Garchomp.
    """
    especies = {e["id"]: e for e in cliente.get("/api/dex").json()["species"]}
    mega = especies.get("garchompmega")
    assert mega is not None, "Mega Garchomp tendría que estar en el roster"
    assert mega["mega_of"] == "garchomp"
    assert mega["required_item"] == "garchompite"
    assert especies["garchomp"]["mega_of"] is None, "la base no sale de nadie"


def test_calcular_con_la_mega_no_la_vuelve_ilegal(cliente: TestClient) -> None:
    """La página manda la Mega en vez de la base al pulsar el botón.

    Con su habilidad, que es la de la Mega. Si eso saliera ilegal, pulsar
    el botón pondría el hueco en rojo sin que el equipo haya cambiado.
    """
    miembro = {
        "species": "garchompmega",
        "item": "garchompite",
        "ability": "sandforce",
        "nature": "adamant",
        "level": 50,
        "moves": ["earthquake", "protect"],
        "sp": {},
    }
    respuesta = cliente.post(
        "/api/analyze-team",
        json={"team": {"regulation": "M-D", "members": [miembro]}},
    )
    assert respuesta.status_code == 200
    assert respuesta.json()["legality"]["violations"] == []


# --- Idioma ---------------------------------------------------------------
#
# La BD de verdad, así que aquí sí se pueden escribir los nombres reales.

EQUIPO_EN_ESPANOL = """\
Incineroar @ Baya Zidra
Ability: Intimidación
Level: 50
EVs: 31 HP / 15 Def / 20 SpD
Grosera Nature
- Sorpresa
- Última Baza
- Envite Ígneo
- Golpe Oscuro"""


def test_el_dex_en_espanol(cliente: TestClient) -> None:
    datos = cliente.get("/api/dex?idioma=es").json()
    objetos = {o["id"]: o["name"] for o in datos["items"]}
    assert objetos["choicespecs"] == "Gafas Elección"
    naturalezas = {n["id"]: n["name"] for n in datos["natures"]}
    assert naturalezas["adamant"] == "Firme"


def test_el_dex_sin_idioma_sigue_en_ingles(cliente: TestClient) -> None:
    """El idioma por defecto es el inglés: lo que ya hacía antes."""
    datos = cliente.get("/api/dex").json()
    objetos = {o["id"]: o["name"] for o in datos["items"]}
    assert objetos["choicespecs"] == "Choice Specs"


def test_las_habilidades_de_una_especie_en_espanol(cliente: TestClient) -> None:
    datos = cliente.get("/api/dex?idioma=es").json()
    incineroar = next(e for e in datos["species"] if e["id"] == "incineroar")
    assert "Intimidación" in incineroar["ability_names"]


def test_el_sprite_sigue_pidiendose_en_ingles(cliente: TestClient) -> None:
    """Los ficheros de Showdown van por el nombre inglés: traducirlo deja la
    página sin imágenes, y es un fallo que no da error en ningún sitio."""
    en = cliente.get("/api/dex").json()["species"]
    es = cliente.get("/api/dex?idioma=es").json()["species"]
    por_id_en = {e["id"]: e["sprite"] for e in en}
    for especie in es:
        assert especie["sprite"] == por_id_en[especie["id"]]


def test_los_movimientos_de_una_especie_en_espanol(cliente: TestClient) -> None:
    datos = cliente.get("/api/species/incineroar/options?idioma=es").json()
    nombres = {m["id"]: m["name"] for m in datos["moves"]}
    assert nombres["fakeout"] == "Sorpresa"


def test_un_idioma_que_no_existe_no_es_un_500(cliente: TestClient) -> None:
    """FastAPI valida el Literal: 422, no una explosión."""
    assert cliente.get("/api/dex?idioma=klingon").status_code == 422


def test_un_paste_en_espanol_se_entiende(cliente: TestClient) -> None:
    datos = cliente.post("/api/analyze", json={"paste": EQUIPO_EN_ESPANOL}).json()
    miembro = datos["team"]["members"][0]
    assert miembro["species"] == "incineroar"
    assert miembro["item"] == "sitrusberry"
    assert miembro["ability"] == "intimidate"
    assert miembro["nature"] == "sassy"
    assert "fakeout" in miembro["moves"]


def test_el_paste_que_sale_va_siempre_en_ingles(cliente: TestClient) -> None:
    """Showdown no importa `Rayo`, y VGC Multi Calc tampoco. No es opcional."""
    equipo = cliente.post("/api/analyze", json={"paste": EQUIPO_EN_ESPANOL}).json()["team"]
    paste = cliente.post("/api/export", json={"team": equipo, "idioma": "es"}).json()["paste"]
    assert "Sitrus Berry" in paste
    assert "Intimidate" in paste
    assert "Fake Out" in paste
    assert "Baya Zidra" not in paste


def test_el_cruce_de_dano_en_espanol(cliente: TestClient) -> None:
    equipo = cliente.post("/api/analyze", json={"paste": EQUIPO}).json()["team"]
    cuerpo = {
        "member": equipo["members"][1],
        "rival": "incineroar",
        "idioma": "es",
    }
    datos = cliente.post("/api/matchup", json=cuerpo).json()
    nombres = [h["move_name"] for h in datos["outgoing"]]
    assert "Terremoto" in nombres


def test_los_avisos_de_legalidad_llevan_nombres(cliente: TestClient) -> None:
    """«incineroar no aprende knockoff» era un volcado de BD, no una frase."""
    paste = "Incineroar @ Sitrus Berry\nAbility: Intimidate\nLevel: 50\n- Knock Off"
    datos = cliente.post("/api/analyze", json={"paste": paste, "idioma": "es"}).json()
    mensajes = [v["message"] for v in datos["legality"]["violations"]]
    assert "Incineroar no aprende Desarme" in mensajes


def test_los_avisos_de_legalidad_siguen_el_idioma(cliente: TestClient) -> None:
    paste = "Incineroar @ Sitrus Berry\nAbility: Intimidate\nLevel: 50\n- Knock Off"
    datos = cliente.post("/api/analyze", json={"paste": paste, "idioma": "en"}).json()
    mensajes = [v["message"] for v in datos["legality"]["violations"]]
    assert "Incineroar no aprende Knock Off" in mensajes


def test_el_dex_trae_el_nombre_de_todos_los_movimientos(cliente: TestClient) -> None:
    """El editor los necesita para uno que la especie no aprenda."""
    datos = cliente.get("/api/dex?idioma=es").json()
    assert datos["move_names"]["knockoff"] == "Desarme"
    assert len(datos["move_names"]) > 400
    assert cliente.get("/api/dex").json()["move_names"]["knockoff"] == "Knock Off"


# --- Buscar un Pokémon por lo que sabe hacer -------------------------------


def test_quien_aprende_un_movimiento(cliente: TestClient) -> None:
    datos = cliente.get("/api/learners/fakeout").json()
    assert datos["move"] == "fakeout"
    assert datos["move_name"] == "Fake Out"
    assert "incineroar" in datos["species"]


def test_quien_lo_aprende_entiende_el_nombre_escrito(cliente: TestClient) -> None:
    """«Sorpresa», «Fake Out» y `fakeout` son la misma pregunta."""
    por_id = cliente.get("/api/learners/fakeout").json()["species"]
    for escrito in ("Fake Out", "Sorpresa", "sorpresa"):
        assert cliente.get(f"/api/learners/{escrito}").json()["species"] == por_id


def test_quien_lo_aprende_traduce_el_nombre(cliente: TestClient) -> None:
    datos = cliente.get("/api/learners/fakeout?idioma=es").json()
    assert datos["move"] == "fakeout"
    assert datos["move_name"] == "Sorpresa"


def test_quien_lo_aprende_de_un_movimiento_que_no_existe(cliente: TestClient) -> None:
    respuesta = cliente.get("/api/learners/supercañonazo")
    assert respuesta.status_code == 404


def test_quien_lo_aprende_manda_delante_lo_que_se_juega(cliente: TestClient) -> None:
    """Para elegir, lo primero que se ve tiene que ser lo que de verdad se usa."""
    especies = cliente.get("/api/learners/fakeout").json()["species"]
    usados = {e["id"]: e["usage"] or 0 for e in cliente.get("/api/dex").json()["species"]}
    primeros = [usados[e] for e in especies[:3]]
    assert primeros == sorted(primeros, reverse=True)
    assert primeros[0] > 0
