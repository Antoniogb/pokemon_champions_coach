"""El informe que produce el agente. RF-11.

Esta es **la salida** del sistema: lo que el LLM tiene que rellenar y lo que la
futura web pintará sin tocar nada del agente. Por eso es un modelo Pydantic y
no texto libre: a un modelo pequeño le cuesta menos respetar un esquema que un
formato, y validar es la única forma de que "2-3 opciones, al menos una poco
común" sea una regla de verdad y no una intención del prompt.

Las reglas que se validan, no se piden:

* entre 2 y 3 opciones por problema;
* al menos una marcada como *fringe*;
* no se repite la misma opción dentro de un problema.

Si el modelo no las cumple, `model_validate_json` falla y el bucle le devuelve
el error para que lo corrija (RF-10). Es preferible a aceptar un informe que
incumple el requisito y que nadie vuelve a mirar.

Idioma: el texto va en español, los identificadores en inglés (RNF-11).
"""

from __future__ import annotations

from enum import StrEnum
from typing import Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from champions_coach.meta import Tier

MIN_OPCIONES = 2
MAX_OPCIONES = 3


class Severity(StrEnum):
    """Gravedad de un problema. Ordena la sección."""

    ALTA = "alta"
    MEDIA = "media"
    BAJA = "baja"


SEVERITY_ORDER = {Severity.ALTA: 0, Severity.MEDIA: 1, Severity.BAJA: 2}


class Option(BaseModel):
    """Una forma de arreglar un problema."""

    model_config = ConfigDict(frozen=True)

    change: str = Field(description="Qué cambiar, en una frase")
    tier: Tier = Field(description="Cómo de habitual es en el meta")
    why: str = Field(description="Por qué ayuda, con el dato que lo respalda")
    tradeoff: str = Field(default="", description="Qué empeora con este cambio")

    @property
    def is_fringe(self) -> bool:
        return self.tier is Tier.FRINGE


class Problem(BaseModel):
    """Un problema del equipo, con sus opciones."""

    model_config = ConfigDict(frozen=True)

    title: str = Field(description="El problema en pocas palabras")
    severity: Severity
    why: str = Field(description="Por qué es un problema, citando datos")
    options: tuple[Option, ...] = Field(description=f"Entre {MIN_OPCIONES} y {MAX_OPCIONES}")

    @model_validator(mode="after")
    def _reglas(self) -> Self:
        if not MIN_OPCIONES <= len(self.options) <= MAX_OPCIONES:
            raise ValueError(
                f"'{self.title}' tiene {len(self.options)} opciones; "
                f"tienen que ser entre {MIN_OPCIONES} y {MAX_OPCIONES}"
            )
        if not any(o.is_fringe for o in self.options):
            raise ValueError(
                f"'{self.title}' no trae ninguna opción poco común (tier 'fringe'); "
                "hace falta al menos una"
            )
        if all(o.is_fringe for o in self.options):
            # Con la regla anterior sola, qwen3:8b marcaba *las quince* opciones
            # como 'fringe' y cumplía. La regla del diseño es "al menos una NO
            # típica", lo que da por hecho que las otras sí lo son: una lista de
            # rarezas no es una recomendación, es una lluvia de ideas.
            raise ValueError(
                f"'{self.title}' marca TODAS las opciones como poco comunes. "
                "Al menos una tiene que ser habitual ('locked' o 'contested'): "
                "la opción rara es la alternativa, no la norma"
            )
        cambios = [o.change.strip().lower() for o in self.options]
        if len(set(cambios)) != len(cambios):
            raise ValueError(f"'{self.title}' repite una opción")
        return self


class SetAdjustment(BaseModel):
    """Un retoque pequeño: un movimiento, un objeto, unos SP."""

    model_config = ConfigDict(frozen=True)

    member: str = Field(description="Identificador del Pokémon, en inglés")
    change: str
    why: str


class TeamReport(BaseModel):
    """El informe completo. La estructura es la de §6 del diseño."""

    model_config = ConfigDict(frozen=True)

    summary: str = Field(description="Dos o tres frases: qué equipo es y su mayor problema")
    strengths: tuple[str, ...] = Field(default=(), description="Puntos fuertes")
    problems: tuple[Problem, ...] = Field(default=(), description="Ordenados por gravedad")
    set_adjustments: tuple[SetAdjustment, ...] = ()
    unavailable: tuple[str, ...] = Field(
        default=(),
        description="Lo que no se ha podido comprobar. Nunca se inventa en su lugar.",
    )

    @model_validator(mode="after")
    def _orden(self) -> Self:
        gravedades = [SEVERITY_ORDER[p.severity] for p in self.problems]
        if gravedades != sorted(gravedades):
            raise ValueError("los problemas tienen que ir de más grave a menos")
        return self

    def by_severity(self, severity: Severity) -> tuple[Problem, ...]:
        return tuple(p for p in self.problems if p.severity is severity)

    @property
    def fringe_options(self) -> tuple[Option, ...]:
        return tuple(o for p in self.problems for o in p.options if o.is_fringe)
