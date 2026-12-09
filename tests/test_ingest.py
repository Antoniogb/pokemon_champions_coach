"""Tests de la ingesta (RF-09), con un repositorio de mentira en disco."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest

from champions_coach.config import Config
from champions_coach.ingest.build import BuildError, build_database
from champions_coach.ingest.checks import Thresholds, run_checks
from champions_coach.ingest.nombres import NombresEs
from champions_coach.ingest.pull import PullError, _formatos_de_uso, pull, snapshot_path
from champions_coach.ingest.resolve import ResolveError, load_chain, resolve_regulation
from champions_coach.ingest.showdown import DatosShowdown
from champions_coach.ingest.sources import LocalSource, SourceError
from champions_coach.ingest.usage import DEFAULT_FORMAT

# --- Repositorio de mentira ----------------------------------------------


def especie(nombre: str, *tipos: str, **stats: int) -> dict[str, Any]:
    base = {"hp": 80, "atk": 80, "def": 80, "spa": 80, "spd": 80, "spe": 80}
    base.update(stats)
    return {
        "dexNumber": 1,
        "name": nombre.capitalize(),
        "types": list(tipos),
        "form": None,
        "abilities": {"0": "intimidate"},
        "weightKg": 10.0,
        "requiredItem": None,
        "canEvolve": False,
        "genders": ["M", "F"],
        "baseStats": base,
    }


def movimiento(nombre: str, tipo: str, categoria: str, power: int = 80) -> dict[str, Any]:
    return {
        "name": nombre.capitalize(),
        "type": tipo,
        "category": categoria,
        "power": power,
        "accuracy": 100,
        "pp": 10,
        "priority": 0,
        "target": "normal",
        "shortDesc": "",
        "flags": {},
    }


TIPOS = ["Dragon", "Ground", "Ice", "Fire", "Dark", "Normal", "Water", "Grass", "Electric"]


def escribir_repo(raiz: Path, deltas: dict[str, dict[str, Any]]) -> Path:
    """Crea un repositorio mínimo con la estructura de pokemon-champions-data."""
    (raiz / "data/master").mkdir(parents=True, exist_ok=True)
    (raiz / "data/mechanics").mkdir(parents=True, exist_ok=True)

    roster = {
        "garchomp": especie("garchomp", "Dragon", "Ground", hp=108, atk=130, spe=102),
        "incineroar": especie("incineroar", "Fire", "Dark"),
        "pikachu": especie("pikachu", "Electric"),
        "magikarp": especie("magikarp", "Water"),
    }
    moves = {
        "earthquake": movimiento("earthquake", "Ground", "Physical", 100),
        "protect": movimiento("protect", "Normal", "Status", 0),
        "fakeout": movimiento("fakeout", "Normal", "Physical", 40),
        "splash": movimiento("splash", "Normal", "Status", 0),
    }
    _escribir(raiz / "data/master/roster.json", roster)
    _escribir(raiz / "data/master/moves.json", moves)
    _escribir(raiz / "data/master/abilities.json", {"intimidate": {"name": "Intimidate"}})
    _escribir(
        raiz / "data/master/items.json",
        {
            "lifeorb": {"name": "Life Orb", "flags": {}},
            "abomasite": {"name": "Abomasite", "flags": {"megaStone": {"Abomasnow": "x"}}},
        }
        | {f"relleno{i}": {"name": f"Relleno {i}", "flags": {}} for i in range(60)},
    )
    _escribir(
        raiz / "data/mechanics/effectiveness.json",
        {
            "types": TIPOS,
            "chart": {a: {d: 1.0 for d in TIPOS} for a in TIPOS},
            "legend": {},
        },
    )
    _escribir(
        raiz / "data/mechanics/stat-alignments.json",
        {
            f"nat{i}": {"name": f"Nat {i}", "increasedStat": "atk", "decreasedStat": "spa"}
            for i in range(25)
        },
    )
    for identificador, delta in deltas.items():
        carpeta = raiz / "data/regulations" / identificador
        carpeta.mkdir(parents=True, exist_ok=True)
        _escribir(carpeta / "delta.json", delta)
    return raiz


def _escribir(path: Path, contenido: Any) -> None:
    path.write_text(json.dumps(contenido, ensure_ascii=False), encoding="utf-8")


def delta(
    identificador: str,
    anterior: str | None,
    *,
    roster: dict[str, Any] | None = None,
    learnsets: dict[str, Any] | None = None,
    moves: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "id": identificador,
        "regulationName": f"Reg {identificador.upper()}",
        "previousRegulationId": anterior,
        "overrides": {
            "roster": roster or {},
            "learnsets": learnsets or {},
            "moves": moves or {},
            "abilities": {},
            "items": {},
        },
    }


FLOJOS = Thresholds(min_species=1, min_moves=1, min_types=1, min_natures=1, min_items=1)

APRENDE_TODO = {"moves": {"earthquake": True, "protect": True, "fakeout": True, "splash": True}}


def repo_estandar(raiz: Path) -> Path:
    """Dos regulaciones encadenadas, como m-a -> m-b."""
    return escribir_repo(
        raiz,
        {
            "r1": delta(
                "r1",
                None,
                # Igual que m-a: parte del master ENTERO y da de baja lo que no entra.
                roster={"magikarp": None},
                learnsets={
                    "garchomp": APRENDE_TODO,
                    "incineroar": APRENDE_TODO,
                    "pikachu": APRENDE_TODO,
                },
            ),
            "r2": delta(
                "r2",
                "r1",
                roster={"pikachu": None, "garchomp": {"baseStats": {"spe": 120}}},
                learnsets={"garchomp": {"moves": {"splash": False}}},
            ),
        },
    )


# --- Resolver -------------------------------------------------------------


def test_la_cadena_se_recorre_del_mas_antiguo_al_mas_nuevo(tmp_path: Path) -> None:
    fuente = LocalSource(repo_estandar(tmp_path))
    cadena = load_chain(fuente, "r2")
    assert [d["id"] for d in cadena] == ["r1", "r2"]


def test_el_delta_raiz_parte_del_master_entero(tmp_path: Path) -> None:
    """La trampa de m-a: sus entradas son BAJAS, no altas."""
    fuente = LocalSource(repo_estandar(tmp_path))
    resuelta = resolve_regulation(fuente, "r1")
    # El master tiene 4; r1 da de baja a magikarp -> quedan 3.
    assert set(resuelta.species) == {"garchomp", "incineroar", "pikachu"}


def test_las_bajas_se_acumulan(tmp_path: Path) -> None:
    fuente = LocalSource(repo_estandar(tmp_path))
    resuelta = resolve_regulation(fuente, "r2")
    assert set(resuelta.species) == {"garchomp", "incineroar"}


def test_los_overrides_de_stats_se_mezclan(tmp_path: Path) -> None:
    fuente = LocalSource(repo_estandar(tmp_path))
    resuelta = resolve_regulation(fuente, "r2")
    stats = resuelta.species["garchomp"]["baseStats"]
    assert stats["spe"] == 120  # sustituido por r2
    assert stats["hp"] == 108  # viene del master, no se pierde


def test_los_learnsets_suman_y_restan(tmp_path: Path) -> None:
    fuente = LocalSource(repo_estandar(tmp_path))
    r1 = resolve_regulation(fuente, "r1")
    r2 = resolve_regulation(fuente, "r2")
    assert "splash" in r1.learnsets["garchomp"]
    assert "splash" not in r2.learnsets["garchomp"]
    assert "earthquake" in r2.learnsets["garchomp"]


def test_no_se_guardan_learnsets_de_especies_ilegales(tmp_path: Path) -> None:
    fuente = LocalSource(repo_estandar(tmp_path))
    resuelta = resolve_regulation(fuente, "r2")
    assert "pikachu" not in resuelta.learnsets


def test_ciclo_en_la_cadena(tmp_path: Path) -> None:
    raiz = escribir_repo(tmp_path, {"a": delta("a", "b"), "b": delta("b", "a")})
    with pytest.raises(ResolveError, match="ciclo"):
        resolve_regulation(LocalSource(raiz), "a")


def test_fichero_que_falta(tmp_path: Path) -> None:
    raiz = escribir_repo(tmp_path, {"r1": delta("r1", None)})
    with pytest.raises(SourceError, match="no existe"):
        resolve_regulation(LocalSource(raiz), "no-existe")


def test_delta_con_forma_rara(tmp_path: Path) -> None:
    raiz = escribir_repo(tmp_path, {"r1": delta("r1", None)})
    (raiz / "data/regulations/r1/delta.json").write_text('{"id": "r1"}', encoding="utf-8")
    with pytest.raises(ResolveError, match="forma esperada"):
        resolve_regulation(LocalSource(raiz), "r1")


# --- Construcción ---------------------------------------------------------


NOMBRES_ES = NombresEs(
    moves={"earthquake": "Terremoto", "protect": "Proteccion"},
    abilities={"intimidate": "Intimidacion"},
    items={"lifeorb": "Vidasfera"},
    natures={"nat0": "Natilla"},
    # El dex de todas las especies del fixture es 1. Se traduce solo garchomp
    # para poder comprobar que lo que no tiene traduccion se queda en ingles.
    species={1: "Colmilargo"},
    species_en={1: "Garchomp"},
    fuente="fixture",
)
"""Nombres en espanol de juguete, para los tests que miran el idioma."""


def construir(
    tmp_path: Path, destino: Path | None = None, nombres: NombresEs | None = None
) -> Path:
    fuente = LocalSource(repo_estandar(tmp_path / "repo"))
    resuelta = resolve_regulation(fuente, "r2")
    extras = {
        "effectiveness": fuente.fetch("data/mechanics/effectiveness.json"),
        "natures": fuente.fetch("data/mechanics/stat-alignments.json"),
        "source": fuente.describe(),
    }
    ruta = destino or (tmp_path / "out.sqlite")
    build_database(resuelta, ruta, extras, nombres=nombres)
    return ruta


def test_se_construye_la_bd(tmp_path: Path) -> None:
    ruta = construir(tmp_path)
    assert ruta.is_file()
    conexion = sqlite3.connect(ruta)
    try:
        assert conexion.execute("SELECT COUNT(*) FROM species").fetchone()[0] == 2
        assert conexion.execute("SELECT COUNT(*) FROM moves").fetchone()[0] == 4
        fila = conexion.execute("SELECT value FROM meta WHERE key = 'regulation'").fetchone()
        assert fila[0] == "r2"
    finally:
        conexion.close()


def test_los_tipos_se_normalizan_a_minusculas(tmp_path: Path) -> None:
    conexion = sqlite3.connect(construir(tmp_path))
    try:
        tipos = {
            f[0]
            for f in conexion.execute(
                "SELECT type FROM species_types WHERE species_id = 'garchomp'"
            )
        }
        assert tipos == {"dragon", "ground"}
    finally:
        conexion.close()


def test_no_se_sobrescribe_una_bd_existente(tmp_path: Path) -> None:
    ruta = construir(tmp_path)
    with pytest.raises(BuildError, match="ya existe"):
        construir(tmp_path, destino=ruta)


# --- Sanity checks --------------------------------------------------------


def test_una_bd_buena_pasa_los_checks(tmp_path: Path) -> None:
    resultado = run_checks(construir(tmp_path), FLOJOS)
    assert resultado.ok, resultado.failures
    assert dict(resultado.stats)["especies"] == 2


def test_los_checks_cazan_un_learnset_roto(tmp_path: Path) -> None:
    ruta = construir(tmp_path)
    conexion = sqlite3.connect(ruta)
    try:
        conexion.execute("INSERT INTO learnsets VALUES ('garchomp', 'movimientoinventado')")
        conexion.commit()
    finally:
        conexion.close()
    resultado = run_checks(ruta, FLOJOS)
    assert not resultado.ok
    assert any("no existen" in f for f in resultado.failures)


def test_los_checks_cazan_una_bd_sin_especies(tmp_path: Path) -> None:
    ruta = construir(tmp_path)
    conexion = sqlite3.connect(ruta)
    try:
        conexion.execute("DELETE FROM species")
        conexion.commit()
    finally:
        conexion.close()
    resultado = run_checks(ruta, FLOJOS)
    assert not resultado.ok


# --- El pull entero -------------------------------------------------------


def config_en(tmp_path: Path) -> Config:
    return Config(regulation="r2", regulations_dir="regulations", root=tmp_path)


def test_el_pull_deja_la_bd_activa(tmp_path: Path) -> None:
    fuente = LocalSource(repo_estandar(tmp_path / "repo"))
    config = config_en(tmp_path)
    snapshot, resumen = pull(config, fuente, thresholds=FLOJOS)
    assert snapshot.is_file()
    assert config.sqlite_path.is_file()
    assert any("activada" in linea for linea in resumen)


def test_el_pull_guarda_el_snapshot_aparte(tmp_path: Path) -> None:
    fuente = LocalSource(repo_estandar(tmp_path / "repo"))
    config = config_en(tmp_path)
    primero, _ = pull(config, fuente, thresholds=FLOJOS)
    segundo, _ = pull(config, fuente, thresholds=FLOJOS)
    assert primero != segundo
    assert primero.is_file(), "el snapshot anterior no se borra"


def test_no_activar(tmp_path: Path) -> None:
    fuente = LocalSource(repo_estandar(tmp_path / "repo"))
    config = config_en(tmp_path)
    pull(config, fuente, activate=False, thresholds=FLOJOS)
    assert not config.sqlite_path.exists()


def test_si_falla_la_fuente_no_se_toca_nada(tmp_path: Path) -> None:
    config = config_en(tmp_path)
    config.sqlite_path.parent.mkdir(parents=True)
    config.sqlite_path.write_text("BD ANTERIOR", encoding="utf-8")
    fuente = LocalSource(tmp_path / "repo-que-no-existe")
    with pytest.raises(PullError, match="no se ha podido leer la fuente"):
        pull(config, fuente, thresholds=FLOJOS)
    assert config.sqlite_path.read_text(encoding="utf-8") == "BD ANTERIOR"


def test_si_fallan_los_checks_no_se_activa(tmp_path: Path) -> None:
    """Un repositorio que resuelve a cero especies: no debe sustituir nada."""
    raiz = escribir_repo(
        tmp_path / "repo",
        {
            "r1": delta(
                "r1",
                None,
                roster={k: None for k in ("garchomp", "incineroar", "pikachu", "magikarp")},
            )
        },
    )
    config = Config(regulation="r1", root=tmp_path)
    config.sqlite_path.parent.mkdir(parents=True)
    config.sqlite_path.write_text("BD ANTERIOR", encoding="utf-8")

    with pytest.raises(PullError, match="sanity checks"):
        pull(config, LocalSource(raiz), thresholds=FLOJOS)

    assert config.sqlite_path.read_text(encoding="utf-8") == "BD ANTERIOR"
    rechazados = list((config.sqlite_path.parent / "snapshots").glob("*.rejected.sqlite"))
    assert len(rechazados) == 1, "el rechazado se guarda para poder mirarlo"


def test_nombre_del_snapshot_no_pisa(tmp_path: Path) -> None:
    carpeta = tmp_path / "snapshots"
    carpeta.mkdir()
    primero = snapshot_path(carpeta, "m-c")
    primero.touch()
    segundo = snapshot_path(carpeta, "m-c")
    assert primero != segundo
    assert segundo.name.endswith("-2.sqlite")


# --- Regulación nueva sin delta publicado ---------------------------------


def _regulacion_toml(directorio: Path, nombre: str, identificador: str, previa: str) -> None:
    """Un fichero de regulación mínimo, con `previous`."""
    directorio.mkdir(parents=True, exist_ok=True)
    (directorio / f"{nombre}.toml").write_text(
        f'id = "{identificador}"\nname = "Reg {identificador}"\nprevious = "{previa}"\n',
        encoding="utf-8",
    )


def test_el_pull_tira_de_la_anterior_si_la_nueva_no_esta_publicada(tmp_path: Path) -> None:
    """Una regulación entra en vigor antes de que publiquen su delta.

    Caerse ahí sería lo peor de los dos mundos: el sitio se queda sin
    desplegar y, como lo publicado sigue en pie, no se nota.
    """
    fuente = LocalSource(repo_estandar(tmp_path / "repo"))  # solo trae r1 y r2
    _regulacion_toml(tmp_path / "regulations", "r3", "r3", "r2")
    config = Config(regulation="r3", regulations_dir="regulations", root=tmp_path)

    snapshot, resumen = pull(config, fuente, thresholds=FLOJOS)

    assert any("r3" in linea and "r2" in linea for linea in resumen), resumen
    assert snapshot.is_file()
    with sqlite3.connect(snapshot) as conexion:
        meta = dict(conexion.execute("SELECT key, value FROM meta"))
    assert meta["regulation"] == "r2", "la BD tiene que decir con qué se construyó"


def test_el_respaldo_encuentra_el_toml_aunque_cambien_las_mayusculas(tmp_path: Path) -> None:
    """`pull` baja el id a minúsculas; los ficheros se llaman `M-D.toml`.

    En Windows da igual. En el Linux del workflow no, y sin esto el respaldo
    no se activaría justo donde hace falta.
    """
    fuente = LocalSource(repo_estandar(tmp_path / "repo"))
    _regulacion_toml(tmp_path / "regulations", "R3", "R3", "R2")
    config = Config(regulation="R3", regulations_dir="regulations", root=tmp_path)

    _, resumen = pull(config, fuente, thresholds=FLOJOS)

    assert any("r2" in linea.lower() for linea in resumen), resumen


def test_si_no_hay_de_donde_tirar_el_pull_falla(tmp_path: Path) -> None:
    """Sin `previous` no hay respaldo posible, y eso sí es un error."""
    fuente = LocalSource(repo_estandar(tmp_path / "repo"))
    (tmp_path / "regulations").mkdir(parents=True, exist_ok=True)
    (tmp_path / "regulations" / "r9.toml").write_text(
        'id = "r9"\nname = "Reg r9"\n', encoding="utf-8"
    )
    config = Config(regulation="r9", regulations_dir="regulations", root=tmp_path)

    with pytest.raises(PullError):
        pull(config, fuente, thresholds=FLOJOS)


# --- La cadena de formatos de estadísticas --------------------------------

FORMATOS_FALSOS = (
    "export const Formats: FormatList = [\n"
    '\t{\n\t\tname: "[Gen 9 Champions] VGC 2026 Reg R3",\n'
    "\t\tmod: 'champions',\n\t},\n"
    '\t{\n\t\tname: "[Gen 9 Champions] VGC 2026 Reg R2",\n'
    "\t\tmod: 'champions',\n\t},\n];\n"
)


def _datos_falsos() -> DatosShowdown:
    return DatosShowdown(formats_data="", learnsets="", pokedex={}, formats=FORMATOS_FALSOS)


def test_los_formatos_de_uso_van_de_la_activa_hacia_atras(tmp_path: Path) -> None:
    """Primero el de la regulación activa; detrás, la cadena de `previous`.

    El de delante es el que se quiere. Los de detrás son para los días en
    que Smogon todavía no ha publicado ningún mes del nuevo.
    """
    _regulacion_toml(tmp_path / "regulations", "r3", "r3", "r2")
    (tmp_path / "regulations" / "r2.toml").write_text(
        'id = "r2"\nname = "Reg r2"\n', encoding="utf-8"
    )
    config = Config(regulation="r3", regulations_dir="regulations", root=tmp_path)

    assert _formatos_de_uso(config, _datos_falsos()) == [
        "gen9championsvgc2026regr3",
        "gen9championsvgc2026regr2",
    ]


def test_un_formato_puesto_a_mano_manda(tmp_path: Path) -> None:
    config = Config(regulation="r3", regulations_dir="regulations", root=tmp_path)
    assert _formatos_de_uso(config, _datos_falsos(), "elquesea") == ["elquesea"]


def test_sin_showdown_se_queda_el_de_siempre(tmp_path: Path) -> None:
    """Modo offline o `roster_source = "deltas"`: no hay de dónde sacarlo."""
    config = Config(regulation="r3", regulations_dir="regulations", root=tmp_path)
    assert _formatos_de_uso(config, None) == [DEFAULT_FORMAT]
