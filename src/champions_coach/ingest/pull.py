"""El script `pull`: un comando que deja la BD lista. RF-09.

    python -m champions_coach.ingest.pull

Orden de las cosas, que es lo que hace que sea seguro repetirlo:

1. Descargar **todo** lo que hace falta. Si algo falla, se corta aquí.
2. Resolver la regulación (master + cadena de deltas).
3. Construir una BD **nueva** en `data/snapshots/<reg>-<fecha>.sqlite`.
4. Pasarle los *sanity checks*.
5. Solo si pasan, sustituir `data/champions.sqlite`.

El snapshot se queda siempre, también si los checks fallan (renombrado a
`.rejected`), para poder mirar qué salió mal. Los anteriores no se borran.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from champions_coach.config import Config, ConfigError, load_config
from champions_coach.ingest.build import BuildError, build_database
from champions_coach.ingest.checks import DEFAULT_THRESHOLDS, Thresholds, run_checks
from champions_coach.ingest.resolve import ResolveError, resolve_regulation
from champions_coach.ingest.sources import (
    MECHANICS_FILES,
    HttpSource,
    LocalSource,
    Source,
    SourceError,
)
from champions_coach.ingest.usage import (
    DEFAULT_CUTOFF,
    DEFAULT_FORMAT,
    UsageSnapshot,
    fetch_latest,
)

SNAPSHOTS_DIRNAME = "snapshots"


class PullError(RuntimeError):
    """El `pull` no ha podido terminar. La BD anterior sigue intacta."""


def snapshot_path(directory: Path, regulation_id: str, today: datetime | None = None) -> Path:
    """`<dir>/<reg>-<fecha>.sqlite`, añadiendo un sufijo si ya existe."""
    fecha = (today or datetime.now(UTC)).strftime("%Y-%m-%d")
    base = directory / f"{regulation_id}-{fecha}.sqlite"
    if not base.exists():
        return base
    for intento in range(2, 100):
        candidato = directory / f"{regulation_id}-{fecha}-{intento}.sqlite"
        if not candidato.exists():
            return candidato
    raise PullError(f"demasiados snapshots de {regulation_id} con fecha {fecha}")


def pull(
    config: Config,
    source: Source,
    *,
    regulation_id: str | None = None,
    activate: bool = True,
    thresholds: Thresholds = DEFAULT_THRESHOLDS,
    usage: UsageSnapshot | None = None,
) -> tuple[Path, list[str]]:
    """Hace la ingesta entera. Devuelve el snapshot y las líneas del resumen."""
    regulacion = (regulation_id or config.regulation).lower()
    resumen: list[str] = []

    try:
        resuelta = resolve_regulation(source, regulacion)
        extras: dict[str, Any] = {
            nombre: source.fetch(ruta) for nombre, ruta in MECHANICS_FILES.items()
        }
    except (SourceError, ResolveError) as exc:
        raise PullError(f"no se ha podido leer la fuente: {exc}") from exc
    extras["source"] = source.describe()

    resumen.append(f"regulación {resuelta.regulation_id} ({' -> '.join(resuelta.chain)})")
    resumen.append(f"{len(resuelta.species)} especies legales, {len(resuelta.moves)} movimientos")

    if usage is not None:
        resumen.append(
            f"uso: {usage.format_id} {usage.month}, corte {usage.cutoff}, "
            f"{usage.battles} combates, {len(usage.entries)} Pokémon"
        )
    else:
        resumen.append("uso: sin estadísticas (meta_report no podrá decir nada)")

    destino = snapshot_path(config.sqlite_path.parent / SNAPSHOTS_DIRNAME, resuelta.regulation_id)
    try:
        build_database(resuelta, destino, extras, usage)
    except (BuildError, OSError) as exc:
        raise PullError(f"no se ha podido construir la BD: {exc}") from exc

    resultado = run_checks(destino, thresholds)
    for nombre, valor in resultado.stats:
        resumen.append(f"  {nombre}: {valor}")

    if not resultado.ok:
        rechazado = destino.with_suffix(".rejected.sqlite")
        destino.replace(rechazado)
        detalle = "\n".join(f"  - {f}" for f in resultado.failures)
        raise PullError(
            f"la BD nueva no pasa los sanity checks, así que NO se ha activado.\n{detalle}\n"
            f"La tienes en {rechazado} para mirarla. La anterior sigue en uso."
        )

    resumen.append(f"snapshot: {destino}")
    if activate:
        _activate(destino, config.sqlite_path)
        resumen.append(f"activada: {config.sqlite_path}")
    else:
        resumen.append("no activada (--no-activate)")
    return destino, resumen


def _activate(snapshot: Path, activa: Path) -> None:
    """Sustituye la BD activa de forma atómica, sin perder el snapshot.

    > [!warning] En Windows no se puede reemplazar un fichero que otro proceso
    > tenga abierto
    > Si la web o el chat están levantados, `os.replace` da un
    > `PermissionError` y la ingesta se queda a medias: el snapshot bueno
    > hecho y la BD vieja en su sitio. No es grave, pero el error de serie no
    > dice qué hacer, y lo que hay que hacer es cerrar la web.
    """
    activa.parent.mkdir(parents=True, exist_ok=True)
    temporal = activa.with_name(activa.name + ".nueva")
    shutil.copy2(snapshot, temporal)
    try:
        os.replace(temporal, activa)
    except PermissionError as exc:
        temporal.unlink(missing_ok=True)
        raise PullError(
            f"no he podido sustituir {activa}: alguien la tiene abierta.\n"
            "En Windows eso pasa si la web o el chat están levantados: ciérralos "
            "y repite el `pull`.\n"
            f"La BD nueva está lista en {snapshot}; la de antes sigue en uso."
        ) from exc


def main(argv: list[str] | None = None) -> int:
    # La consola de Windows va en cp1252 y el resumen lleva acentos.
    for flujo in (sys.stdout, sys.stderr):
        reconfigure = getattr(flujo, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(
        prog="champions-coach-pull",
        description="Descarga el dataset de Champions y genera la BD local.",
    )
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    parser.add_argument("--regulation", default=None, help="por defecto, la de config.toml")
    parser.add_argument(
        "--offline",
        type=Path,
        default=None,
        metavar="CARPETA",
        help="lee los JSON de una copia local del repositorio en vez de descargarlos",
    )
    parser.add_argument(
        "--no-activate",
        action="store_true",
        help="construye y comprueba, pero no sustituye la BD activa",
    )
    parser.add_argument(
        "--no-usage",
        action="store_true",
        help="no descargar las estadísticas de uso de Smogon (RF-08)",
    )
    parser.add_argument("--usage-format", default=DEFAULT_FORMAT)
    parser.add_argument("--usage-cutoff", type=int, default=DEFAULT_CUTOFF)
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"error de configuración: {exc}", file=sys.stderr)
        return 2

    origen: Source = LocalSource(args.offline) if args.offline else HttpSource()
    print(f"leyendo de {origen.describe()}")

    estadisticas: UsageSnapshot | None = None
    if not args.no_usage and not args.offline:
        print("descargando estadísticas de uso de Smogon...")
        try:
            estadisticas = fetch_latest(args.usage_format, args.usage_cutoff)
        except SourceError as exc:
            print(f"\npull ABORTADO: {exc}", file=sys.stderr)
            return 1
    elif args.offline:
        print("modo offline: no se descargan estadísticas de uso")

    try:
        _, resumen = pull(
            config,
            origen,
            regulation_id=args.regulation,
            activate=not args.no_activate,
            usage=estadisticas,
        )
    except PullError as exc:
        print(f"\npull ABORTADO:\n{exc}", file=sys.stderr)
        return 1

    print("\n".join(resumen))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
