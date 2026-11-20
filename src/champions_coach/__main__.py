"""CLI.

Dos comandos:

* `analyze` — informes sobre un equipo. **Sin LLM**: es todo código, así que
  es instantáneo y da siempre lo mismo.
* `ask` — una pregunta al agente (RF-10).

El modo conversacional completo es RF-16.
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

from champions_coach import __version__
from champions_coach.agent.coach_tools import SYSTEM_PROMPT, build_registry
from champions_coach.agent.loop import Agent, AgentLimits
from champions_coach.agent.ollama import OllamaBackend
from champions_coach.chat import ChatSession
from champions_coach.config import ConfigError, load_config
from champions_coach.db import DatabaseError, SqliteDex
from champions_coach.legality import validate_team
from champions_coach.meta import MetaStats
from champions_coach.paste import PasteError, parse_team
from champions_coach.regulation import RegulationFileError
from champions_coach.render import (
    render_legality,
    render_meta,
    render_roles,
    render_team,
    render_types,
)
from champions_coach.reports.meta import meta_report
from champions_coach.reports.roles import role_report
from champions_coach.reports.types import type_report
from champions_coach.session import SessionState


def _salida_utf8() -> None:
    """Fuerza UTF-8 en la salida.

    La consola de Windows va en cp1252, así que un "Dragón" sale como
    "Drag?n". La traza del agente ya es ASCII por esto mismo, pero los
    informes y la respuesta del modelo van en español y ahí no hay forma de
    evitar los acentos.
    """
    for flujo in (sys.stdout, sys.stderr):
        reconfigure = getattr(flujo, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    _salida_utf8()
    parser = argparse.ArgumentParser(
        prog="champions-coach",
        description="Asistente para equipos de Pokémon Champions (VGC dobles).",
    )
    parser.add_argument("--version", action="store_true")
    parser.add_argument("--config", type=Path, default=Path("config.toml"))
    sub = parser.add_subparsers(dest="comando")

    analizar = sub.add_parser("analyze", help="analiza un equipo en formato Showdown, sin LLM")
    analizar.add_argument(
        "fichero",
        nargs="?",
        type=Path,
        help="fichero con el paste; si no se pasa, se lee de la entrada estándar",
    )
    analizar.add_argument("--top", type=int, default=15, help="cuántas amenazas mirar")

    charla = sub.add_parser("chat", help="conversación sobre un equipo (RF-16)")
    charla.add_argument(
        "fichero",
        nargs="?",
        type=Path,
        help="fichero con el paste; si no se pasa, se pide al arrancar",
    )
    charla.add_argument("--top", type=int, default=15)
    charla.add_argument("-v", "--verbose", action="store_true")

    web = sub.add_parser("web", help="la interfaz web (RF-23)")
    web.add_argument("--host", default="127.0.0.1", help="solo local por defecto")
    web.add_argument("--port", type=int, default=8000)
    web.add_argument("--reload", action="store_true")

    ask = sub.add_parser("ask", help="una pregunta al agente (RF-10)")
    ask.add_argument("pregunta", nargs="+")
    # Los valores por defecto salen de config.toml; estos flags solo lo pisan.
    ask.add_argument("--model", default=None)
    ask.add_argument("--host", default=None)
    ask.add_argument("--max-iterations", type=int, default=None)
    ask.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="enseña qué herramientas ha usado el modelo y con qué argumentos",
    )

    args = parser.parse_args(argv)
    if args.version:
        print(f"champions-coach {__version__}")
        return 0
    if args.comando == "analyze":
        return _analyze(args)
    if args.comando == "chat":
        return _chat(args)
    if args.comando == "web":
        return _web(args)
    if args.comando == "ask":
        return _ask(args)
    parser.print_help()
    return 0


# --- web ------------------------------------------------------------------


def _web(args: argparse.Namespace) -> int:
    """Levanta la web. Escucha solo en local: es de un usuario (RNF-08)."""
    import uvicorn

    print(f"Champions Coach en http://{args.host}:{args.port}  (Ctrl+C para parar)")
    uvicorn.run(
        "champions_coach.web.api:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        reload=args.reload,
        log_level="warning",
    )
    return 0


# --- chat -----------------------------------------------------------------


def _chat(args: argparse.Namespace) -> int:
    try:
        config = load_config(args.config)
        regulacion = config.active_regulation()
    except (ConfigError, RegulationFileError) as exc:
        print(f"error de configuración: {exc}", file=sys.stderr)
        return 2
    try:
        dex = SqliteDex(config.sqlite_path)
    except DatabaseError as exc:
        print(f"{exc}", file=sys.stderr)
        return 2

    modelo = config.agent.model
    backend = OllamaBackend(
        model=modelo,
        host=config.agent.host,
        timeout=config.agent.timeout,
        think=config.agent.think,
    )
    if not backend.available() or modelo not in backend.models():
        print(
            f"Necesito Ollama con el modelo {modelo!r} para conversar.\n  ollama pull {modelo}",
            file=sys.stderr,
        )
        dex.close()
        return 2

    try:
        resultado = parse_team(_leer_paste(args.fichero), regulation=regulacion.id)
    except PasteError as exc:
        print(f"\nNo he podido leer el equipo:\n{exc}", file=sys.stderr)
        dex.close()
        return 1

    stats = MetaStats(config.sqlite_path)
    sesion = ChatSession(
        SessionState(team=resultado.team, regulation=regulacion),
        dex,
        stats,
        backend,
        limits=AgentLimits(
            max_iterations=config.agent.max_iterations,
            max_json_retries=config.agent.max_json_retries,
        ),
        top=args.top,
    )
    try:
        print(render_team(resultado.team))
        for aviso in resultado.warnings:
            print(f"  (aviso) {aviso}")
        print(f"\n[{backend.name}] Escribe /ayuda para ver las órdenes, /salir para salir.\n")
        _repl(sesion, verbose=args.verbose)
    finally:
        stats.close()
        dex.close()
    return 0


def _repl(sesion: ChatSession, *, verbose: bool) -> None:
    while True:
        try:
            entrada = input("> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if entrada.lower() in ("/salir", "/exit", "/quit"):
            return
        if not entrada:
            continue
        respuesta = sesion.handle(entrada)
        if verbose and sesion.last_result is not None:
            traza = sesion.last_result.trace()
            if traza:
                print(traza)
        print(f"\n{respuesta}\n")


# --- analyze --------------------------------------------------------------


def _leer_paste(fichero: Path | None) -> str:
    if fichero is not None:
        try:
            return fichero.read_text(encoding="utf-8")
        except OSError as exc:
            raise PasteError(f"no se ha podido leer {fichero}: {exc}") from exc
    if sys.stdin.isatty():
        print("Pega el equipo y termina con Ctrl+Z y Enter (Windows) o Ctrl+D:\n")
    return sys.stdin.read()


def _analyze(args: argparse.Namespace) -> int:
    try:
        config = load_config(args.config)
        regulacion = config.active_regulation()
    except (ConfigError, RegulationFileError) as exc:
        print(f"error de configuración: {exc}", file=sys.stderr)
        return 2
    try:
        dex = SqliteDex(config.sqlite_path)
    except DatabaseError as exc:
        print(f"{exc}", file=sys.stderr)
        return 2

    stats = MetaStats(config.sqlite_path)
    try:
        resultado = parse_team(_leer_paste(args.fichero), regulation=regulacion.id)
    except PasteError as exc:
        print(f"\nNo he podido leer el equipo:\n{exc}", file=sys.stderr)
        stats.close()
        dex.close()
        return 1

    try:
        equipo = resultado.team
        print(render_team(equipo))
        if resultado.warnings:
            print("\n  Avisos al leer el paste:")
            for aviso in resultado.warnings:
                print(f"    - {aviso}")
        print(render_legality(validate_team(equipo, regulacion, dex=dex, today=date.today())))
        print(render_types(type_report(equipo, dex)))
        print(render_roles(role_report(equipo, dex=dex)))
        print(render_meta(meta_report(equipo, dex, stats, top=args.top), equipo))
        print()
    finally:
        stats.close()
        dex.close()
    return 0


# --- ask ------------------------------------------------------------------


def _ask(args: argparse.Namespace) -> int:
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        print(f"error de configuración: {exc}", file=sys.stderr)
        return 2
    try:
        dex = SqliteDex(config.sqlite_path)
    except DatabaseError as exc:
        print(f"{exc}", file=sys.stderr)
        return 2

    modelo = args.model or config.agent.model
    host = args.host or config.agent.host
    vueltas = args.max_iterations or config.agent.max_iterations
    backend = OllamaBackend(
        model=modelo, host=host, timeout=config.agent.timeout, think=config.agent.think
    )
    if not backend.available():
        print(
            f"No hay ningún Ollama escuchando en {host}.\n"
            "Instálalo desde https://ollama.com y arranca un modelo, por ejemplo:\n"
            f"  ollama pull {modelo}",
            file=sys.stderr,
        )
        dex.close()
        return 2
    if modelo not in backend.models():
        print(
            f"Ollama está, pero no tiene el modelo {modelo!r}.\n"
            f"Modelos disponibles: {', '.join(backend.models()) or 'ninguno'}\n"
            f"Bájalo con:  ollama pull {modelo}",
            file=sys.stderr,
        )
        dex.close()
        return 2

    stats = MetaStats(config.sqlite_path)
    try:
        agente = Agent(
            backend,
            build_registry(dex, stats),
            system_prompt=SYSTEM_PROMPT,
            limits=AgentLimits(
                max_iterations=vueltas,
                max_json_retries=config.agent.max_json_retries,
            ),
        )
        resultado = agente.run(" ".join(args.pregunta))
    finally:
        stats.close()
        dex.close()

    if args.verbose:
        print(f"[{backend.name}] {resultado.iterations} vueltas")
        print(resultado.trace())
        print()
    print(resultado.content)
    if resultado.stopped_by_limit:
        print(
            "\n(el agente se ha quedado sin vueltas; la respuesta puede estar a medias)",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
