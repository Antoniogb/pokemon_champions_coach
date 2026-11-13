"""Las herramientas del agente sobre los datos de Champions.

Son **pocas a propósito**. El diseño ya decidió no copiar las ~40 de
`champions-mcp`: un modelo de 8B se pierde. Estas tres sirven para probar el
bucle de punta a punta con datos reales; las del consejero (RF-12 a RF-15)
llegan después.

Ninguna calcula nada por su cuenta: leen de la BD y devuelven lo que hay. El
LLM razona sobre eso.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from champions_coach.agent.tools import Tool, ToolError, ToolRegistry
from champions_coach.db import SqliteDex
from champions_coach.ids import to_id
from champions_coach.meta import MetaStats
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


def build_registry(dex: SqliteDex, stats: MetaStats) -> ToolRegistry:
    """Monta el registro con las herramientas atadas a esta BD."""

    def get_pokemon(args: PokemonArgs) -> dict[str, object]:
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

    def get_meta_usage(args: TopArgs) -> list[dict[str, object]]:
        if not stats.available:
            raise ToolError(
                "esta base de datos no tiene estadísticas de uso; no puedo decir nada del meta"
            )
        return [
            {
                "puesto": e.rank,
                "nombre": e.name,
                "id": e.species_id,
                "uso": f"{e.usage:.1%}",
            }
            for e in stats.top(args.limit)
        ]

    def get_set_options(args: SetOptionsArgs) -> dict[str, object]:
        if not stats.available:
            raise ToolError("esta base de datos no tiene estadísticas de uso")
        species_id = dex.resolve_species(args.name) or to_id(args.name)
        if stats.entry(species_id) is None:
            raise ToolError(
                f"{args.name!r} no aparece en las estadísticas de este mes: "
                "o no es legal, o no lo juega nadie"
            )
        opciones = stats.options(species_id, args.kind, limit=args.limit)
        return {
            "pokemon": species_id,
            "tipo_de_opcion": args.kind,
            "opciones": [
                {"valor": o.value, "uso": f"{o.rate:.1%}", "categoria": o.tier.value}
                for o in opciones
            ],
            "fuente": stats.describe(),
        }

    return ToolRegistry(
        [
            Tool(
                name="get_pokemon",
                description=(
                    "Datos de un Pokémon en la regulación activa: tipos, stats base, "
                    "habilidades. Úsala siempre antes de hablar de un Pokémon concreto; "
                    "no te fíes de lo que recuerdes."
                ),
                args_model=PokemonArgs,
                run=get_pokemon,
            ),
            Tool(
                name="get_meta_usage",
                description=("Los Pokémon más usados del formato, por porcentaje de uso real."),
                args_model=TopArgs,
                run=get_meta_usage,
            ),
            Tool(
                name="get_set_options",
                description=(
                    "Habilidades, objetos, movimientos o repartos que se le ven a un "
                    "Pokémon, con su porcentaje y si son estándar, repartidos o poco "
                    "comunes."
                ),
                args_model=SetOptionsArgs,
                run=get_set_options,
            ),
        ]
    )


SYSTEM_PROMPT = """\
Eres un asistente para construir equipos de Pokémon Champions en VGC dobles.

Reglas que no se saltan:
- Usa SIEMPRE las herramientas para los datos. No te fíes de lo que recuerdes:
  Champions tiene su propio roster y su propio pool de movimientos, y lo que
  sabes de otros juegos aquí no vale.
- Nunca des una cifra que no venga de una herramienta.
- Solo recomiendas Pokémon, movimientos y objetos que las herramientas hayan
  confirmado que existen en esta regulación.
- Si no puedes comprobar algo, dilo claramente en vez de suponerlo.
- Responde en español. Los identificadores internos van en inglés.

Sobre cómo pedir herramientas:
- Si el argumento de una herramienta depende del resultado de otra, pide
  PRIMERO la una, espera el resultado, y solo entonces pide la otra. No
  adivines nunca un nombre para adelantar trabajo.
- Si el resultado que te llega no responde a lo que te han preguntado (por
  ejemplo, porque pediste el Pokémon equivocado), vuelve a llamar a la
  herramienta con los argumentos correctos en vez de contestar que no hay
  datos.
"""
