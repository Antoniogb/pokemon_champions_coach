"""El modo conversacional. RF-16.

`ChatSession.handle` recibe un mensaje y devuelve el texto a enseñar. **No
imprime ni lee nada**: toda la entrada y salida vive en la CLI. Así la
conversación entera se puede probar sin terminal y sin modelo.

Las tres respuestas de seguimiento que pedía el diseño:

| El usuario dice | Qué pasa |
|---|---|
| "Explícame el problema 2" | Solo explicación, **sin herramientas** |
| "¿Y si meto X en vez de Y?" | `check_change`, sin aplicar: queda pendiente |
| "Aplica la opción C" | Pide confirmación → aplica → vuelve a analizar |
"""

from __future__ import annotations

from collections.abc import Callable

from champions_coach.agent.backend import ChatBackend
from champions_coach.agent.coach_tools import SYSTEM_PROMPT, build_registry
from champions_coach.agent.loop import Agent, AgentLimits, AgentResult
from champions_coach.change import Change, ChangeReport
from champions_coach.db import SqliteDex
from champions_coach.meta import MetaStats
from champions_coach.render import (
    render_legality,
    render_meta,
    render_roles,
    render_team,
    render_types,
)
from champions_coach.session import SessionState, classify
from champions_coach.verify import find_impossible, find_invented, warning_text

AFIRMATIVOS = frozenset({"si", "sí", "s", "yes", "y", "vale", "ok", "adelante", "confirmo"})
NEGATIVOS = frozenset({"no", "n", "nada", "cancela", "cancelar", "mejor no"})

EXPLAIN_PROMPT = """\
Eres un asistente de equipos de Pokémon Champions (VGC dobles).

El usuario te pide que expliques algo del análisis que ya tienes delante.
NO tienes herramientas y NO las necesitas: explica con lo que hay en el
estado. Si para contestar te hiciera falta un dato que no está, dilo en vez
de suponerlo. Responde en español, de forma directa.
"""

AYUDA = """\
Órdenes:
  /equipo      enseña el equipo actual
  /informe     recalcula y enseña los informes (tipos, roles, meta, legalidad)
  /aplicar     aplica el cambio pendiente, si lo hay
  /ayuda       esto
  /salir       salir

Cualquier otra cosa es una pregunta para el agente. Por ejemplo:
  ¿y si cambio Kingambit por Pelipper?     -> lo comprueba, no lo aplica
  explícame por qué eso rompe la cobertura -> solo explica
  aplícalo                                  -> pide confirmación y lo aplica
"""


class ChatSession:
    """Una conversación sobre un equipo."""

    def __init__(
        self,
        state: SessionState,
        dex: SqliteDex,
        stats: MetaStats,
        backend: ChatBackend,
        *,
        limits: AgentLimits | None = None,
        top: int = 15,
    ) -> None:
        self.state = state
        self.dex = dex
        self.stats = stats
        self.backend = backend
        self.limits = limits or AgentLimits()
        self.top = top
        self.awaiting_confirmation = False
        self.last_result: AgentResult | None = None
        self.state.refresh(dex, stats, top=top)

    # --- Entrada principal ------------------------------------------------

    def handle(self, message: str) -> str:
        texto = message.strip()
        if not texto:
            return ""
        if self.awaiting_confirmation:
            return self._resolve_confirmation(texto)
        if texto.startswith("/"):
            return self._command(texto)
        intencion = classify(texto)
        if intencion == "apply":
            return self._ask_confirmation()
        self.state.remember("user", texto)
        respuesta = self._run_agent(texto, with_tools=intencion == "ask")
        self.state.remember("assistant", respuesta)
        return respuesta

    # --- Órdenes ----------------------------------------------------------

    def _command(self, texto: str) -> str:
        orden = texto.split()[0].lower()
        if orden in ("/ayuda", "/help"):
            return AYUDA
        if orden == "/equipo":
            return render_team(self.state.team)
        if orden == "/informe":
            informes = self.state.refresh(self.dex, self.stats, top=self.top)
            return "\n".join(
                [
                    render_team(self.state.team),
                    render_legality(informes.legality),
                    render_types(informes.types),
                    render_roles(informes.roles),
                    render_meta(informes.meta, self.state.team),
                ]
            )
        if orden == "/aplicar":
            return self._ask_confirmation()
        if orden in ("/salir", "/exit", "/quit"):
            return ""
        return f"No conozco la orden {orden}. Prueba /ayuda."

    # --- Confirmación -----------------------------------------------------

    def _ask_confirmation(self) -> str:
        if self.state.pending is None:
            return (
                "No hay ningún cambio propuesto todavía. Pregúntame algo como "
                "'¿y si cambio el miembro 1 por Pelipper?' y lo compruebo primero."
            )
        cambio, informe = self.state.pending
        self.awaiting_confirmation = True
        lineas: list[str] = []
        if informe.makes_illegal:
            # RF-15 pide decirlo "antes de nada", y eso quiere decir **arriba**,
            # no en una línea de veredicto que se lee después de tres párrafos.
            # El agente llegó a proponer un cambio ilegal y yo lo confirmé sin
            # verlo, que es exactamente el fallo que esto evita.
            lineas.append("¡OJO! Este cambio deja el equipo ILEGAL:")
            lineas.extend(f"  - {motivo}" for motivo in informe.illegal)
            lineas.append("")
        lineas.append(f"Voy a aplicar: {cambio.describe()}")
        lineas.append(f"Veredicto: {informe.verdict()}")
        if informe.broken:
            lineas.append("Empeora: " + "; ".join(informe.broken[:3]))
        lineas.append(
            "¿Seguro que lo aplico igualmente? [sí/no]"
            if informe.makes_illegal
            else "¿Lo aplico? [sí/no]"
        )
        return "\n".join(lineas)

    def _resolve_confirmation(self, texto: str) -> str:
        self.awaiting_confirmation = False
        limpio = texto.strip().lower().lstrip("¿¡").rstrip(".!")
        if limpio not in AFIRMATIVOS:
            if limpio not in NEGATIVOS:
                return "No te he entendido, así que no he tocado nada. El cambio sigue pendiente."
            self.state.pending = None
            return "Vale, lo dejo como está."
        cambio = self.state.apply_pending(self.dex, self.stats)
        self.state.refresh(self.dex, self.stats, top=self.top)
        return f"Aplicado: {cambio.describe()}.\nHe vuelto a analizar el equipo; mira /informe."

    # --- El agente --------------------------------------------------------

    def _run_agent(self, texto: str, *, with_tools: bool) -> str:
        if self.state.reports is None:
            self.state.refresh(self.dex, self.stats, top=self.top)
        contexto = self.state.context()
        if with_tools:
            registro = build_registry(
                self.dex,
                self.stats,
                regulation=self.state.regulation,
                team=self.state.team,
                on_check=self._remember_change,
            )
            prompt = SYSTEM_PROMPT
        else:
            registro = None
            prompt = EXPLAIN_PROMPT

        agente = Agent(self.backend, registro, system_prompt=prompt, limits=self.limits)
        resultado = agente.run(f"Estado actual:\n\n{contexto}\n\nPregunta: {texto}")
        self.last_result = resultado
        respuesta = resultado.content or ""
        if resultado.stopped_by_limit:
            respuesta += (
                "\n\n(me he quedado sin vueltas de herramientas; la respuesta puede estar a medias)"
            )
        # El prompt le pide que no invente; esto comprueba si lo ha hecho.
        respuesta += warning_text(
            find_invented(respuesta, self.dex, contexto),
            find_impossible(respuesta, self.dex),
        )
        return respuesta.strip()

    def _remember_change(self, change: Change, report: ChangeReport) -> None:
        """Lo último que se comprobó queda **propuesto**, no aplicado."""
        self.state.pending = (change, report)


ConfirmFn = Callable[[str], str]
