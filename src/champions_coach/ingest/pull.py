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
from champions_coach.ingest import showdown
from champions_coach.ingest.build import BuildError, build_database
from champions_coach.ingest.checks import DEFAULT_THRESHOLDS, Thresholds, run_checks
from champions_coach.ingest.nombres import NombresError, NombresEs
from champions_coach.ingest.nombres import descargar as descargar_nombres
from champions_coach.ingest.resolve import (
    ResolvedRegulation,
    ResolveError,
    resolve_regulation,
)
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
    fetch_latest_chain,
)
from champions_coach.regulation import RegulationFileError, load_regulation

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


def _anterior(regulaciones: Path, regulacion_id: str) -> str | None:
    """De qué regulación cuelga esta, según su fichero TOML.

    Busca sin mirar mayúsculas, y no por gusto: aquí los ids llegan en
    minúscula porque así son las rutas del repo de datos (`m-d`), y los
    ficheros se llaman `M-D.toml`. En Windows es lo mismo y no se nota; en
    el Linux del workflow no lo es, y el fallo sería exactamente el que este
    respaldo viene a evitar —el pull cayéndose y el sitio sin desplegar—
    pero solo en producción y sin que ningún test local lo viera.
    """
    buscado = regulacion_id.lower()
    for fichero in sorted(regulaciones.glob("*.toml")):
        if fichero.stem.lower() == buscado:
            try:
                return load_regulation(fichero).previous
            except RegulationFileError:
                return None
    return None


def _resolver(
    source: Source, regulaciones: Path, regulacion_id: str, resumen: list[str]
) -> ResolvedRegulation:
    """Resuelve la regulación pedida; si su delta aún no existe, la anterior.

    El caso es real y se repite cada pocos meses: la regulación nueva entra
    en vigor en el juego antes de que el repo de datos publique su delta.
    Durante esos días hay tres cosas que se pueden hacer y solo una es
    buena. Fallar deja el sitio sin desplegar, y encima en silencio: lo que
    hay publicado se queda como está. Fingir que el roster es el nuevo sería
    mentir sobre qué Pokémon se pueden usar. Lo que se hace es construir con
    el roster más nuevo que sí exista **y dejar constancia**: la BD guarda en
    su tabla `meta` con qué regulación se construyó de verdad, y
    `/api/health` la compara con la de `config.toml` para que la app lo diga.

    `ResolveError` no entra aquí a propósito: eso no es un delta que todavía
    no está, es un delta roto, y eso sí hay que mirarlo.
    """
    visitados: set[str] = set()
    actual: str | None = regulacion_id
    fallo: SourceError | None = None
    while actual is not None and actual not in visitados:
        visitados.add(actual)
        try:
            return resolve_regulation(source, actual)
        except SourceError as exc:
            fallo = exc
            anterior = _anterior(regulaciones, actual)
            if anterior is None:
                break
            resumen.append(
                f"AVISO: {actual} no está publicada todavía en el repo de datos; "
                f"construyo con el roster de {anterior}"
            )
            actual = anterior.lower()
    assert fallo is not None
    raise fallo


def _formatos_de_uso(
    config: Config,
    datos: showdown.DatosShowdown | None,
    pedido: str | None = None,
) -> list[str]:
    """Los formatos de estadísticas a probar, de la activa hacia atrás.

    Smogon publica el uso por formato y por mes, y el formato lleva dentro
    la regulación: `gen9championsvgc2026regmd`. Si eso se queda escrito a
    mano en el código, el día que salgan las estadísticas de la regulación
    nueva nadie se entera y la app sigue enseñando las de la vieja para
    siempre. Así que se pregunta: la activa primero y, detrás, la cadena de
    `previous`, para los días en que la nueva todavía no tiene mes
    publicado.

    Sin datos de Showdown —modo offline, o `roster_source = "deltas"`— no
    hay de dónde sacar el nombre del formato y se queda el de siempre.
    """
    if pedido is not None:
        return [pedido]
    if datos is None:
        return [DEFAULT_FORMAT]
    formatos: list[str] = []
    visitados: set[str] = set()
    actual: str | None = config.regulation
    while actual is not None and actual.lower() not in visitados:
        visitados.add(actual.lower())
        try:
            formatos.append(showdown.formato_de_uso(datos, actual))
        except SourceError:
            break
        actual = _anterior(config.regulations_path, actual)
    return formatos or [DEFAULT_FORMAT]


def _con_showdown(
    resuelta: ResolvedRegulation,
    datos: showdown.DatosShowdown | None,
    regulacion_id: str,
    resumen: list[str],
) -> ResolvedRegulation:
    """Cambia el roster por el de Showdown y cuenta la diferencia.

    Se dice en el resumen cuántas entran y cuántas salen, no solo el total:
    un roster que encoge de 345 a 20 también da "un número", y lo que avisa
    de que algo va mal es ver el movimiento.

    Si Showdown no se deja —no hay red, todavía no tiene el formato de esa
    regulación, o han cambiado el formato de sus ficheros— se sigue con el
    roster de los deltas en vez de abortar. Es peor roster, pero es el de
    antes y la BD queda diciendo que es el de antes, así que la página lo
    cuenta sola. Dejar el despliegue semanal sin construir sería peor.
    """
    antes = set(resuelta.species)
    try:
        nueva = showdown.aplicar(
            resuelta, datos if datos is not None else showdown.descargar(), regulacion_id
        )
    except SourceError as exc:
        resumen.append(f"AVISO: no se ha podido usar el roster de Showdown ({exc})")
        resumen.append("  sigo con el roster de la cadena de deltas")
        return resuelta
    ahora = set(nueva.species)
    resumen.append(
        f"roster de Showdown: {len(ahora)} especies "
        f"(+{len(ahora - antes)} / -{len(antes - ahora)} respecto a la cadena de deltas)"
    )
    if antes - ahora:
        resumen.append(f"  salen: {', '.join(sorted(antes - ahora))}")
    # Una especie legal sin movimientos no se ve como un fallo: se ve como
    # un Pokémon al que todo lo que le pongas sale ilegal, que es peor,
    # porque parece que el prohibido es él. Así que se dice en voz alta.
    mudas = sorted(i for i in nueva.species if not nueva.learnsets.get(i))
    if mudas:
        resumen.append(
            f"  AVISO: sin learnset, todos sus sets saldrán ilegales: {', '.join(mudas)}"
        )
    resumen.append(f"  objetos prohibidos: {', '.join(sorted(nueva.banned_items)) or 'ninguno'}")
    # La banlist mezcla especies y objetos. Hoy no trae otra cosa, pero si un
    # día prohíben un movimiento se iría a la basura sin que nadie se entere,
    # que es justo lo que llevaba pasando con los objetos.
    raros = showdown.sin_clasificar(
        datos if datos is not None else showdown.descargar(), regulacion_id, resuelta.all_items
    )
    if raros:
        resumen.append(
            f"  AVISO: en la banlist hay algo que no es ni especie ni objeto y no se "
            f"está comprobando: {', '.join(sorted(raros))}"
        )
    return nueva


def pull(
    config: Config,
    source: Source,
    *,
    regulation_id: str | None = None,
    activate: bool = True,
    thresholds: Thresholds = DEFAULT_THRESHOLDS,
    usage: UsageSnapshot | None = None,
    datos_showdown: showdown.DatosShowdown | None = None,
    nombres: NombresEs | None = None,
) -> tuple[Path, list[str]]:
    """Hace la ingesta entera. Devuelve el snapshot y las líneas del resumen."""
    regulacion = (regulation_id or config.regulation).lower()
    resumen: list[str] = []

    try:
        resuelta = _resolver(source, config.regulations_path, regulacion, resumen)
        if config.roster_source == "showdown":
            resuelta = _con_showdown(resuelta, datos_showdown, regulacion, resumen)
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

    if nombres is not None:
        resumen.append(
            f"español: {len(nombres.moves)} movimientos, {len(nombres.abilities)} "
            f"habilidades, {len(nombres.items)} objetos, de {nombres.fuente}"
        )
    else:
        resumen.append("español: sin nombres (la app se queda en inglés)")

    destino = snapshot_path(config.sqlite_path.parent / SNAPSHOTS_DIRNAME, resuelta.regulation_id)
    try:
        build_database(resuelta, destino, extras, usage, nombres)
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
        "--roster",
        choices=("deltas", "showdown"),
        default=None,
        help="de dónde sale quién es legal; por defecto, lo que diga config.toml",
    )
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
    parser.add_argument(
        "--usage-format",
        default=None,
        help="formato de las estadísticas; por defecto, el de la regulación activa",
    )
    parser.add_argument("--usage-cutoff", type=int, default=DEFAULT_CUTOFF)
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"error de configuración: {exc}", file=sys.stderr)
        return 2
    if args.roster is not None:
        config = config.model_copy(update={"roster_source": args.roster})

    origen: Source = LocalSource(args.offline) if args.offline else HttpSource()
    print(f"leyendo de {origen.describe()}")

    datos_showdown: showdown.DatosShowdown | None = None
    if config.roster_source == "showdown" and not args.offline:
        print("descargando el roster de Showdown...")
        try:
            datos_showdown = showdown.descargar()
        except SourceError as exc:
            print(f"AVISO: no se ha podido bajar el roster de Showdown ({exc})")

    estadisticas: UsageSnapshot | None = None
    if not args.no_usage and not args.offline:
        formatos = _formatos_de_uso(config, datos_showdown, args.usage_format)
        print(f"descargando estadísticas de uso de Smogon ({formatos[0]})...")
        try:
            estadisticas = fetch_latest_chain(formatos, args.usage_cutoff)
        except SourceError as exc:
            print(f"\npull ABORTADO: {exc}", file=sys.stderr)
            return 1
        if estadisticas.format_id != formatos[0]:
            print(
                f"AVISO: Smogon todavía no publica {formatos[0]}; "
                f"uso las de {estadisticas.format_id}, que son de otro roster"
            )
    elif args.offline:
        print("modo offline: no se descargan estadísticas de uso")

    # Los nombres en español son cosméticos: si PokéAPI se cae, la BD se
    # construye igual y la app se queda en inglés. No merece tirar un pull.
    nombres_es: NombresEs | None = None
    if not args.offline:
        print("descargando los nombres en español de PokéAPI...")
        try:
            nombres_es = descargar_nombres()
        except NombresError as exc:
            print(f"AVISO: sin nombres en español, la app se queda en inglés ({exc})")
    else:
        print("modo offline: no se descargan los nombres en español")

    try:
        _, resumen = pull(
            config,
            origen,
            regulation_id=args.regulation,
            activate=not args.no_activate,
            usage=estadisticas,
            datos_showdown=datos_showdown,
            nombres=nombres_es,
        )
    except PullError as exc:
        print(f"\npull ABORTADO:\n{exc}", file=sys.stderr)
        return 1

    print("\n".join(resumen))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
