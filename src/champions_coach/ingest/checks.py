"""Sanity checks de la BD recién construida. RF-09.

Son la condición para sustituir la BD buena. Si alguno falla, la nueva se
queda donde está y la anterior sigue sirviendo: una BD vieja es mucho menos
peligrosa que una BD a medias.

Los umbrales son **rangos amplios a propósito**. No están para cuadrar un
número exacto, sino para cazar el desastre: el día que el repositorio cambie
de formato y la ingesta genere 3 especies en vez de 345.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class Thresholds:
    """Los umbrales, inyectables.

    Los valores por defecto son para el dataset de verdad (M-C resuelve a unas
    345 especies y 950 movimientos). Los tests usan otros más flojos: si no,
    no se podría probar la tubería con un repositorio de juguete.
    """

    min_species: int = 100
    max_species: int = 2000
    min_moves: int = 300
    min_types: int = 15
    min_natures: int = 20
    min_items: int = 50
    min_learnset_coverage: float = 0.99
    """Fracción de especies legales que tienen que traer al menos un movimiento."""


DEFAULT_THRESHOLDS = Thresholds()


@dataclass(frozen=True, slots=True)
class CheckResult:
    """Resultado de pasar los checks."""

    failures: tuple[str, ...] = ()
    stats: tuple[tuple[str, int], ...] = ()

    @property
    def ok(self) -> bool:
        return not self.failures


def _count(conexion: sqlite3.Connection, tabla: str) -> int:
    fila = conexion.execute(f"SELECT COUNT(*) FROM {tabla}").fetchone()
    return int(fila[0])


def run_checks(path: Path, thresholds: Thresholds = DEFAULT_THRESHOLDS) -> CheckResult:
    """Pasa todos los checks sobre la BD de `path`."""
    fallos: list[str] = []
    conexion = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        especies = _count(conexion, "species")
        movimientos = _count(conexion, "moves")
        objetos = _count(conexion, "items")
        habilidades = _count(conexion, "abilities")
        naturalezas = _count(conexion, "natures")
        aprendizajes = _count(conexion, "learnsets")
        tipos = int(
            conexion.execute("SELECT COUNT(DISTINCT attacking) FROM type_chart").fetchone()[0]
        )

        if not thresholds.min_species <= especies <= thresholds.max_species:
            fallos.append(
                f"{especies} especies: fuera del rango "
                f"[{thresholds.min_species}, {thresholds.max_species}]"
            )
        if movimientos < thresholds.min_moves:
            fallos.append(f"solo {movimientos} movimientos (mínimo {thresholds.min_moves})")
        if objetos < thresholds.min_items:
            fallos.append(f"solo {objetos} objetos (mínimo {thresholds.min_items})")
        if naturalezas < thresholds.min_natures:
            fallos.append(f"solo {naturalezas} naturalezas (mínimo {thresholds.min_natures})")
        if tipos < thresholds.min_types:
            fallos.append(
                f"la tabla de tipos solo tiene {tipos} atacantes (mínimo {thresholds.min_types})"
            )
        if habilidades == 0:
            fallos.append("no hay ninguna habilidad")

        fallos.extend(_check_campos_clave(conexion))
        fallos.extend(_check_learnsets(conexion, especies, aprendizajes, thresholds))
        fallos.extend(_check_referencias(conexion))
        fallos.extend(_check_meta(conexion))

        estadisticas = (
            ("especies", especies),
            ("movimientos", movimientos),
            ("learnsets", aprendizajes),
            ("habilidades", habilidades),
            ("objetos", objetos),
            ("naturalezas", naturalezas),
            ("tipos", tipos),
        )
    finally:
        conexion.close()
    return CheckResult(failures=tuple(fallos), stats=estadisticas)


def _check_campos_clave(conexion: sqlite3.Connection) -> list[str]:
    fallos = []
    sin_nombre = int(
        conexion.execute("SELECT COUNT(*) FROM species WHERE name IS NULL OR name = ''").fetchone()[
            0
        ]
    )
    if sin_nombre:
        fallos.append(f"{sin_nombre} especies sin nombre")
    sin_stats = int(
        conexion.execute("SELECT COUNT(*) FROM species WHERE hp <= 0 OR spe < 0").fetchone()[0]
    )
    if sin_stats:
        fallos.append(f"{sin_stats} especies con stats base imposibles")
    sin_tipo = int(
        conexion.execute(
            "SELECT COUNT(*) FROM species WHERE id NOT IN (SELECT species_id FROM species_types)"
        ).fetchone()[0]
    )
    if sin_tipo:
        fallos.append(f"{sin_tipo} especies sin tipo")
    sin_tipo_movimiento = int(
        conexion.execute("SELECT COUNT(*) FROM moves WHERE type IS NULL OR type = ''").fetchone()[0]
    )
    if sin_tipo_movimiento:
        fallos.append(f"{sin_tipo_movimiento} movimientos sin tipo")
    categorias = {
        fila[0] for fila in conexion.execute("SELECT DISTINCT category FROM moves").fetchall()
    }
    raras = categorias - {"physical", "special", "status"}
    if raras:
        fallos.append(f"categorías de movimiento desconocidas: {sorted(raras)}")
    return fallos


def _check_learnsets(
    conexion: sqlite3.Connection, especies: int, aprendizajes: int, thresholds: Thresholds
) -> list[str]:
    if especies == 0:
        return ["no hay especies"]
    if aprendizajes == 0:
        return ["no hay ningún learnset"]
    con_learnset = int(
        conexion.execute("SELECT COUNT(DISTINCT species_id) FROM learnsets").fetchone()[0]
    )
    cobertura = con_learnset / especies
    if cobertura < thresholds.min_learnset_coverage:
        return [
            f"solo el {cobertura:.1%} de las especies tiene learnset "
            f"(mínimo {thresholds.min_learnset_coverage:.0%})"
        ]
    return []


def _check_referencias(conexion: sqlite3.Connection) -> list[str]:
    fallos = []
    huerfanos = int(
        conexion.execute(
            "SELECT COUNT(*) FROM learnsets WHERE move_id NOT IN (SELECT id FROM moves)"
        ).fetchone()[0]
    )
    if huerfanos:
        fallos.append(f"{huerfanos} entradas de learnset apuntan a movimientos que no existen")
    tipos_sin_tabla = int(
        conexion.execute(
            "SELECT COUNT(*) FROM species_types "
            "WHERE type NOT IN (SELECT DISTINCT attacking FROM type_chart)"
        ).fetchone()[0]
    )
    if tipos_sin_tabla:
        fallos.append(f"{tipos_sin_tabla} tipos de especies no están en la tabla de efectividades")
    return fallos


def _check_meta(conexion: sqlite3.Connection) -> list[str]:
    claves = {fila[0] for fila in conexion.execute("SELECT key FROM meta").fetchall()}
    faltan = {"schema_version", "regulation", "built_at", "source"} - claves
    if faltan:
        return [f"faltan claves en meta: {sorted(faltan)}"]
    return []
