"""Las herramientas del agente sobre los datos de Champions.

Son **pocas a propósito**. El diseño ya decidió no copiar las ~40 de
`champions-mcp`: un modelo de 8B se pierde.

Ninguna calcula nada por su cuenta ni inventa: leen de la BD, verifican y
devuelven lo que hay, con el dato que lo justifica. El LLM elige entre lo que
se le ofrece.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from pydantic import BaseModel, Field

from champions_coach.advisor import (
    POPULARITY_NAMES_ES,
    describe_types,
    find_candidates,
    get_set_options,
    get_teammate_affinity,
)
from champions_coach.agent.tools import Tool, ToolError, ToolRegistry
from champions_coach.change import Change, ChangeError, ChangeReport, check_change
from champions_coach.db import SqliteDex
from champions_coach.meta import TIER_NAMES_ES, MetaStats
from champions_coach.models import Team
from champions_coach.regulation import Regulation
from champions_coach.roles import load_roles
from champions_coach.typechart import TYPE_NAMES_ES

MAX_LIMIT = 30


class PokemonArgs(BaseModel):
    """Argumentos de `get_pokemon`."""

    name: str = Field(description="Nombre del Pokémon, en inglés o español")


class TopArgs(BaseModel):
    """Argumentos de `get_meta_usage`."""

    limit: int = Field(default=10, ge=1, le=MAX_LIMIT, description="Cuántos devolver")


class SetOptionsArgs(BaseModel):
    """Argumentos de `get_set_options`."""

    name: str = Field(description="Nombre del Pokémon")
    kind: Literal["ability", "item", "move", "spread"] = Field(description="Qué parte del set")
    limit: int = Field(default=6, ge=1, le=MAX_LIMIT)


class CandidatesArgs(BaseModel):
    """Argumentos de `find_candidates`."""

    role: str = Field(description="Rol que hay que cubrir, de la lista del vocabulario")
    types: list[str] = Field(
        default_factory=list, description="Tipos deseados, en inglés o en español"
    )
    not_weak_to: list[str] = Field(
        default_factory=list, description="Tipos a los que NO debe ser débil"
    )
    limit: int = Field(default=5, ge=1, le=10)


class AffinityArgs(BaseModel):
    """Argumentos de `get_teammate_affinity`."""

    core: list[str] = Field(
        description="Uno o varios Pokémon del equipo con los que buscar compañeros"
    )
    limit: int = Field(default=6, ge=1, le=15)


class CheckChangeArgs(BaseModel):
    """Argumentos de `check_change`."""

    member: int = Field(ge=0, description="Índice del miembro a cambiar, empezando en 0")
    species: str | None = Field(default=None, description="Sustituirlo por esta especie")
    item: str | None = None
    ability: str | None = None
    add_moves: list[str] = Field(default_factory=list)
    remove_moves: list[str] = Field(default_factory=list)


def build_registry(
    dex: SqliteDex,
    stats: MetaStats,
    *,
    regulation: Regulation | None = None,
    team: Team | None = None,
    on_check: Callable[[Change, ChangeReport], None] | None = None,
) -> ToolRegistry:
    """Monta el registro con las herramientas atadas a esta BD.

    `check_change` (RF-15) solo se registra si hay un equipo del que hablar.

    `on_check` recibe cada cambio comprobado: es lo que permite que "¿y si
    meto X?" deje el cambio **propuesto** para que luego "aplícalo" sepa de
    qué se hablaba (RF-16). Comprobar nunca aplica.
    """
    vocabulario = load_roles()
    roles_disponibles = ", ".join(sorted(vocabulario.roles))

    def tool_get_pokemon(args: PokemonArgs) -> dict[str, object]:
        species_id = dex.resolve_species(args.name)
        especie = dex.get_species(species_id) if species_id else None
        if especie is None:
            raise ToolError(
                f"{args.name!r} no está en el roster de esta regulación. "
                "Comprueba el nombre o puede que no sea legal."
            )
        return {
            "id": especie.id,
            "nombre": especie.name,
            "tipos": [TYPE_NAMES_ES.get(t, t) for t in especie.types],
            "stats_base": especie.base_stats.model_dump(by_alias=True),
            "habilidades": list(especie.abilities),
            "es_mega": especie.has_mega,
        }

    def tool_get_meta_usage(args: TopArgs) -> list[dict[str, object]]:
        if not stats.available:
            raise ToolError("esta base de datos no tiene estadísticas de uso")
        return [
            {"puesto": e.rank, "nombre": e.name, "id": e.species_id, "uso": f"{e.usage:.1%}"}
            for e in stats.top(args.limit)
        ]

    def tool_get_set_options(args: SetOptionsArgs) -> dict[str, object]:
        try:
            opciones = get_set_options(dex, stats, args.name, kinds=(args.kind,), limit=args.limit)
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        if not opciones.options:
            raise ToolError(
                f"no tengo opciones de {args.kind} para {args.name}: "
                + (opciones.rejected[0] if opciones.rejected else "sin datos")
            )
        return {
            "pokemon": opciones.species_id,
            "tipo_de_opcion": args.kind,
            "opciones": [
                {
                    "valor": o.value,
                    "uso": f"{o.rate:.1%}",
                    "categoria": TIER_NAMES_ES[o.tier],
                }
                for o in opciones.options
            ],
            "con_reservas": list(opciones.caveats),
            "descartado_por_no_ser_de_esta_especie": list(opciones.rejected),
            "fuente": opciones.source,
        }

    def tool_find_candidates(args: CandidatesArgs) -> dict[str, object]:
        try:
            lista = find_candidates(
                dex,
                stats,
                args.role,
                types=tuple(args.types),
                not_weak_to=tuple(args.not_weak_to),
                limit=args.limit,
                catalog=vocabulario,
            )
        except ValueError as exc:
            raise ToolError(str(exc)) from exc
        if not lista.candidates:
            raise ToolError(
                f"ningún Pokémon legal cubre '{args.role}' con esas restricciones. "
                "Prueba a quitar alguna."
            )
        return {
            "rol": lista.role_es,
            "candidatos": [
                {
                    "id": c.species_id,
                    "nombre": c.name,
                    "tipos": describe_types(c.types),
                    "popularidad": POPULARITY_NAMES_ES[c.popularity],
                    "por_que": c.why,
                }
                for c in lista.candidates
            ],
            "no_comprobado": list(lista.unchecked),
        }

    def tool_get_teammate_affinity(args: AffinityArgs) -> dict[str, object]:
        if not args.core:
            raise ToolError("dime al menos un Pokémon del núcleo")
        lista = get_teammate_affinity(dex, stats, tuple(args.core), limit=args.limit)
        if not lista.teammates:
            raise ToolError(
                "no tengo compañeros para ese núcleo: "
                + (lista.unchecked[0] if lista.unchecked else "sin datos")
            )
        return {
            "nucleo": list(lista.core),
            "companeros": [
                {
                    "nombre": t.name,
                    "id": t.species_id,
                    "juntos": f"{t.together:.1%}",
                    "uso_global": f"{t.usage:.1%}",
                    "afinidad": (f"x{t.affinity:.1f}" if t.affinity is not None else "sin muestra"),
                    "equipos_vistos": t.sample,
                    "nota": t.note,
                }
                for t in lista.teammates
            ],
            "no_comprobado": list(lista.unchecked),
            "fuente": lista.source,
        }

    def tool_check_change(args: CheckChangeArgs) -> dict[str, object]:
        if team is None or regulation is None:
            raise ToolError(
                "no hay ningún equipo cargado en esta conversación, así que no puedo "
                "probar cambios sobre él"
            )
        cambio = Change(
            member=args.member,
            species=args.species,
            item=args.item,
            ability=args.ability,
            add_moves=tuple(args.add_moves),
            remove_moves=tuple(args.remove_moves),
        )
        try:
            informe = check_change(team, cambio, dex, stats, regulation)
        except ChangeError as exc:
            raise ToolError(str(exc)) from exc
        if on_check is not None:
            on_check(cambio, informe)
        return {
            "cambio": informe.change,
            "veredicto": informe.verdict(),
            "deja_el_equipo_ilegal": list(informe.illegal),
            "arregla": list(informe.fixed),
            "rompe": list(informe.broken),
            "no_comprobado": list(informe.unchecked),
        }

    herramientas = [
        Tool(
            name="get_pokemon",
            description=(
                "Datos de un Pokémon en la regulación activa: tipos, stats base, "
                "habilidades. Úsala siempre antes de hablar de un Pokémon concreto."
            ),
            args_model=PokemonArgs,
            run=tool_get_pokemon,
        ),
        Tool(
            name="get_meta_usage",
            description="Los Pokémon más usados del formato, por porcentaje de uso real.",
            args_model=TopArgs,
            run=tool_get_meta_usage,
        ),
        Tool(
            name="get_set_options",
            description=(
                "Habilidades, objetos, movimientos o repartos que se le ven a un Pokémon, "
                "con su porcentaje y si son estándar, repartidos o poco comunes. "
                "Todo lo que devuelve está comprobado: la especie lo aprende o lo tiene."
            ),
            args_model=SetOptionsArgs,
            run=tool_get_set_options,
        ),
        Tool(
            name="find_candidates",
            description=(
                "Pokémon legales que cubren un rol que te falta, con el dato que lo "
                "justifica. Incluye siempre alguna opción poco vista. "
                f"Roles: {roles_disponibles}. "
                "Necesita un rol de esa lista: si la pregunta no va de un rol que "
                "falta, esta NO es la herramienta. "
                "Úsala antes de recomendar un Pokémon: es la única forma de no "
                "proponer algo que no existe en Champions."
            ),
            args_model=CandidatesArgs,
            run=tool_find_candidates,
        ),
        Tool(
            name="get_teammate_affinity",
            description=(
                "Para cuando preguntan CON QUÉ VA BIEN un Pokémon que ya se juega: "
                "afinidad, sinergia, compañeros, 'con qué se suele ver'. Devuelve los "
                "que aparecen con él MÁS de lo esperable por su popularidad, no los "
                "más usados: Incineroar sale con casi todo porque lo juega casi todo "
                "el mundo. Una afinidad por debajo de 1 significa que compiten por el "
                "mismo hueco. No necesita ningún rol: solo el Pokémon del núcleo."
            ),
            args_model=AffinityArgs,
            run=tool_get_teammate_affinity,
        ),
    ]
    if team is not None and regulation is not None:
        herramientas.append(
            Tool(
                name="check_change",
                description=(
                    "Prueba un cambio en el equipo SIN aplicarlo y te dice qué arregla y "
                    "qué rompe, además de si deja el equipo ilegal. Úsala antes de "
                    "recomendar un cambio: es la diferencia entre 'esto debería ayudar' "
                    "y 'esto ayuda'."
                ),
                args_model=CheckChangeArgs,
                run=tool_check_change,
            )
        )
    return ToolRegistry(herramientas)


SYSTEM_PROMPT = """\
Eres un asistente para construir equipos de Pokémon Champions en VGC dobles.

Reglas que no se saltan:
- Usa SIEMPRE las herramientas para los datos. No te fíes de lo que recuerdes:
  Champions tiene su propio roster y su propio pool de movimientos, y lo que
  sabes de otros juegos aquí no vale.
- Nunca des una cifra que no venga de una herramienta.
- NO recomiendes ningún Pokémon, movimiento, objeto ni habilidad que no te
  haya devuelto una herramienta en esta conversación. Si quieres proponer algo
  para cubrir un hueco, llama antes a `find_candidates`.
- Si no puedes comprobar algo, dilo claramente en vez de suponerlo.
- Responde en español. Los identificadores internos van en inglés.

Sobre cómo pedir herramientas:
- Si el argumento de una herramienta depende del resultado de otra, pide
  PRIMERO la una, espera el resultado, y solo entonces pide la otra. No
  adivines nunca un nombre para adelantar trabajo.
- Si el resultado que te llega no responde a lo que te han preguntado, vuelve
  a llamar a la herramienta con los argumentos correctos en vez de contestar
  que no hay datos.
"""
