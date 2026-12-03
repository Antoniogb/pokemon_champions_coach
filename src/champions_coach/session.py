"""Estado de una conversación. RF-16.

La decisión de fondo del diseño: **no se le manda el historial entero al
modelo**. En cada pregunta el código vuelve a ejecutar los informes sobre el
equipo actual y el LLM recibe *estado + pregunta*.

Tiene dos ventajas. Una, que el contexto no crece sin control, que con un 8B
importa. Y otra más de fondo: si el equipo cambió hace cuatro mensajes, un
historial te da la conversación sobre el equipo viejo, mientras que recalcular
te da la verdad de ahora. El historial sirve para saber de qué se estaba
hablando, no para saber cómo está el equipo.

El historial se guarda acotado: los últimos `MAX_MESSAGES` tal cual, y lo
anterior colapsado en una línea con los temas. El resumen se hace **contando
lo que pasó**, no pidiéndoselo al modelo: una llamada más, más lenta y menos
fiable, para algo que ya sabemos.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from champions_coach.advisor import POPULARITY_NAMES_ES, CandidateList, find_candidates
from champions_coach.change import Change, ChangeReport
from champions_coach.db import SqliteDex
from champions_coach.legality import LegalityReport, validate_team
from champions_coach.meta import MetaStats
from champions_coach.models import Team
from champions_coach.regulation import Regulation
from champions_coach.render import build_context, render_synergy
from champions_coach.report import TeamReport
from champions_coach.reports.meta import MetaReport, meta_report
from champions_coach.reports.roles import RoleReport, role_report
from champions_coach.reports.synergy import SynergyReport, synergy_report
from champions_coach.reports.types import TypeReport, type_report

MAX_MESSAGES = 8
"""Mensajes que se guardan tal cual antes de empezar a resumir."""

MAX_SUMMARY_TOPICS = 5

Role = Literal["user", "assistant"]

Intent = Literal["explain", "ask", "apply"]
"""Qué quiere el usuario. Decide si el agente usa herramientas o no."""

_EXPLAIN_PREFIXES = (
    "explica",
    "explicame",
    "explícame",
    "por que",
    "por qué",
    "porque ",
    "que significa",
    "qué significa",
    "a que te refieres",
    "a qué te refieres",
    "detalla",
    "amplia",
    "amplía",
)
_APPLY_PREFIXES = (
    "aplica",
    "aplicalo",
    "aplícalo",
    "hazlo",
    "adelante",
    "cambialo",
    "cámbialo",
    "ok aplica",
)


def classify(message: str) -> Intent:
    """Clasifica la intención por cómo empieza la frase.

    Es **deliberadamente tonto**: reglas sobre el texto, no otra llamada al
    modelo. Un router con LLM costaría una vuelta entera por mensaje y podría
    equivocarse de formas más raras. Esto se equivoca de formas predecibles, y
    el usuario siempre puede usar una orden explícita.

    >>> classify("Explícame el problema 2")
    'explain'
    >>> classify("aplica la opción C")
    'apply'
    >>> classify("¿y si meto Pelipper?")
    'ask'
    """
    limpio = message.strip().lower().lstrip("¿¡").strip()
    if limpio.startswith(_APPLY_PREFIXES):
        return "apply"
    if limpio.startswith(_EXPLAIN_PREFIXES):
        return "explain"
    return "ask"


@dataclass(frozen=True, slots=True)
class Message:
    role: Role
    content: str


MAX_ROLES_CON_CANDIDATOS = 4
MAX_CANDIDATOS = 4


@dataclass(slots=True)
class Reports:
    """Los cuatro informes de código, recalculados."""

    legality: LegalityReport
    types: TypeReport
    roles: RoleReport
    meta: MetaReport
    synergy: SynergyReport | None = None
    """Las parejas del equipo. Opcional para no romper a quien construya
    `Reports` a mano, pero `refresh` la calcula siempre."""

    candidates: tuple[CandidateList, ...] = ()
    """Candidatos **ya verificados** para los roles que faltan.

    Se calculan en código y se le ponen delante al modelo. Es la diferencia
    entre pedirle que no invente y quitarle el motivo para inventar: con
    `qwen3:8b`, pedírselo no funcionó ni una de tres veces.
    """

    def as_text(self, team: Team) -> str:
        partes = [build_context(team, self.legality, self.types, self.roles, self.meta)]
        if self.synergy is not None:
            partes.append(render_synergy(self.synergy))
        if self.candidates:
            partes.append(_candidatos_como_texto(self.candidates))
        return "\n".join(partes)


@dataclass(slots=True)
class SessionState:
    """Lo que la sesión recuerda."""

    team: Team
    regulation: Regulation
    reports: Reports | None = None
    last_report: TeamReport | None = None
    """El último informe del agente, para poder explicar "el problema 2"."""

    pending: tuple[Change, ChangeReport] | None = None
    """Un cambio propuesto a la espera de que el usuario lo confirme.

    Nunca se aplica solo: RNF-08 pide confirmación antes de tocar el equipo.
    """

    history: list[Message] = field(default_factory=list)
    older: list[str] = field(default_factory=list)
    """Temas de los mensajes que ya no caben tal cual."""

    def refresh(self, dex: SqliteDex, stats: MetaStats, *, top: int = 15) -> Reports:
        """Vuelve a calcular los informes sobre el equipo actual."""
        roles = role_report(self.team, dex=dex)
        candidatos = []
        for hueco in roles.missing[:MAX_ROLES_CON_CANDIDATOS]:
            try:
                candidatos.append(find_candidates(dex, stats, hueco, limit=MAX_CANDIDATOS))
            except ValueError:  # pragma: no cover - rol fuera del vocabulario
                continue
        self.reports = Reports(
            legality=validate_team(
                self.team,
                self.regulation,
                dex=dex,
                today=date.today(),
                roster_regulation=dex.roster_regulation(),
            ),
            types=type_report(self.team, dex),
            roles=roles,
            meta=meta_report(self.team, dex, stats, top=top),
            synergy=synergy_report(self.team, dex, stats, roles=roles),
            candidates=tuple(candidatos),
        )
        return self.reports

    def remember(self, role: Role, content: str) -> None:
        """Guarda un mensaje y recorta el historial si hace falta."""
        self.history.append(Message(role=role, content=content))
        while len(self.history) > MAX_MESSAGES:
            viejo = self.history.pop(0)
            if viejo.role == "user":
                self.older.append(_titular(viejo.content))

    def summary(self) -> str:
        """Una línea con los temas de lo que ya no cabe."""
        if not self.older:
            return ""
        temas = self.older[-MAX_SUMMARY_TOPICS:]
        extra = len(self.older) - len(temas)
        cola = f" (y {extra} más)" if extra > 0 else ""
        return f"Antes hablamos de: {'; '.join(temas)}{cola}."

    def apply_pending(self, dex: SqliteDex, stats: MetaStats) -> Change:
        """Aplica el cambio pendiente al equipo. Devuelve cuál era.

        `dex` y `stats` **no son opcionales**: sin ellos, `apply_change` no
        resuelve el nombre de la especie a su identificador ni le pone su set
        más usado. La primera versión los omitía, y confirmar un cambio
        dejaba en el equipo un "Pelipper" con P mayúscula y sin movimientos
        — un equipo roto, en silencio, justo al decir que sí.
        """
        if self.pending is None:
            raise ValueError("no hay ningún cambio pendiente de confirmar")
        cambio, _ = self.pending
        from champions_coach.change import apply_change

        self.team = apply_change(self.team, cambio, dex, stats)
        self.pending = None
        self.last_report = None
        self.reports = None
        return cambio

    def context(self, *, include_report: bool = True) -> str:
        """El estado, en texto, para el LLM. Esto sustituye al historial."""
        partes: list[str] = []
        resumen = self.summary()
        if resumen:
            partes.append(resumen)
        if self.reports is not None:
            partes.append(self.reports.as_text(self.team))
        if include_report and self.last_report is not None:
            partes.append(_informe_como_texto(self.last_report))
        if self.pending is not None:
            cambio, informe = self.pending
            partes.append(
                f"\nCAMBIO PENDIENTE DE CONFIRMAR\n-----------------------------\n"
                f"  {cambio.describe()}\n  veredicto: {informe.verdict()}"
            )
        return "\n".join(partes)


def _titular(texto: str) -> str:
    limpio = " ".join(texto.split())
    return limpio if len(limpio) <= 60 else limpio[:57] + "..."


def _informe_como_texto(informe: TeamReport) -> str:
    """El último informe del agente, numerado, para poder referirse a él."""
    lineas = ["\nÚLTIMO ANÁLISIS", "---------------", informe.summary]
    for numero, problema in enumerate(informe.problems, start=1):
        lineas.append(f"  Problema {numero}: {problema.title} ({problema.severity.value})")
        lineas.append(f"    {problema.why}")
        for letra, opcion in zip("ABC", problema.options, strict=False):
            lineas.append(f"    {letra}) {opcion.change} [{opcion.tier.value}]")
    return "\n".join(lineas)


def _candidatos_como_texto(listas: tuple[CandidateList, ...]) -> str:
    """Los candidatos verificados, para que el modelo no tenga que inventarse ninguno."""
    lineas = [
        "",
        "CANDIDATOS VERIFICADOS PARA LOS ROLES QUE FALTAN",
        "------------------------------------------------",
        "  Son legales en esta regulacion y se juegan asi de verdad.",
        "  NO nombres ningun Pokemon que no este en esta lista o en el equipo.",
    ]
    for lista in listas:
        lineas.append(f"  {lista.role_es}:")
        for candidato in lista.candidates:
            etiqueta = POPULARITY_NAMES_ES[candidato.popularity]
            lineas.append(f"    - {candidato.name} [{etiqueta}]: {candidato.why}")
    return "\n".join(lineas)
