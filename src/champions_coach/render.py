"""Los informes, en texto para la terminal.

Esto es solo presentación: no decide nada ni calcula nada. Cuando llegue el
informe JSON de RF-11, la web pintará lo mismo sin tocar los informes.

Todo lo que se imprime aquí sale de un informe; si un informe no lo sabe,
aquí no aparece. Y lo que esté en `unchecked` se imprime **siempre**: es la
diferencia entre "no hay problemas" y "no lo he mirado".
"""

from __future__ import annotations

from champions_coach.legality import LegalityReport
from champions_coach.meta import Tier
from champions_coach.models import Team
from champions_coach.reports.meta import MetaReport
from champions_coach.reports.roles import RoleReport
from champions_coach.reports.types import TypeReport

ANCHO = 72
COMPARTIDA_MIN = 2
MAX_LISTA = 8


def titulo(texto: str) -> str:
    return f"\n{texto}\n{'-' * min(len(texto), ANCHO)}"


def render_team(team: Team) -> str:
    lineas = [titulo(f"EQUIPO ({len(team)} Pokémon, regulación {team.regulation})")]
    for indice, miembro in enumerate(team.members, start=1):
        partes = [f"{indice}. {miembro.species}"]
        if miembro.item:
            partes.append(f"@ {miembro.item}")
        if miembro.ability:
            partes.append(f"[{miembro.ability}]")
        partes.append(f"{miembro.nature}, {miembro.sp.total} SP")
        lineas.append("  " + " ".join(partes))
        if miembro.moves:
            lineas.append("     " + ", ".join(miembro.moves))
    return "\n".join(lineas)


def render_legality(informe: LegalityReport) -> str:
    lineas = [titulo("LEGALIDAD")]
    if informe.violations:
        for v in informe.violations:
            lineas.append(f"  [X] {v.message}")
    else:
        lineas.append("  Sin infracciones conocidas.")
    lineas.extend(_pendientes(informe.unchecked))
    for nota in informe.notes:
        lineas.append(f"  (!) {nota}")
    if informe.is_verified:
        lineas.append("  Comprobado del todo.")
    return "\n".join(lineas)


def render_types(informe: TypeReport) -> str:
    lineas = [titulo("TIPOS")]
    compartidas = informe.shared_weaknesses(COMPARTIDA_MIN)
    if compartidas:
        lineas.append("  Debilidades compartidas:")
        for exposicion in compartidas[:MAX_LISTA]:
            detalle = f"    {exposicion.type_es}: {exposicion.count} miembros"
            if exposicion.quad:
                detalle += f"  (x4: {', '.join(exposicion.quad)})"
            lineas.append(detalle)
    else:
        lineas.append("  Ninguna debilidad la comparten dos o más miembros.")

    inmunidades = [e for e in informe.resistances if e.immune]
    if inmunidades:
        lineas.append("  Inmunidades:")
        for exposicion in inmunidades[:MAX_LISTA]:
            lineas.append(f"    {exposicion.type_es}: {', '.join(exposicion.immune)}")

    if informe.uncovered:
        nombres = [c.type_es for c in informe.coverage if not c.covered]
        lineas.append(f"  Sin cobertura ofensiva ({len(nombres)}):")
        lineas.append("    " + ", ".join(nombres))
    else:
        lineas.append("  Cubres ofensivamente los 18 tipos.")
    lineas.extend(_pendientes(informe.unchecked))
    return "\n".join(lineas)


def render_roles(informe: RoleReport) -> str:
    lineas = [titulo("ROLES")]
    cubiertos = [c for c in informe.coverage if c.covered]
    if cubiertos:
        for cobertura in cubiertos:
            quienes = ", ".join(h.species for h in cobertura.members)
            lineas.append(f"  [ok] {cobertura.name_es}: {quienes}")
    faltan = informe.gaps
    if faltan:
        lineas.append("  Te falta:")
        for hueco in faltan:
            lineas.append(f"    - {hueco.name_es}: {hueco.description}")
    else:
        lineas.append("  Cubres todos los roles del vocabulario.")
    lineas.extend(_pendientes(informe.unchecked))
    return "\n".join(lineas)


def render_meta(informe: MetaReport, team: Team) -> str:
    lineas = [titulo("META")]
    if informe.source:
        lineas.append(f"  Fuente: {informe.source}")
    for encaje in informe.members:
        nombre = team.members[encaje.member].species
        if encaje.off_meta:
            lineas.append(f"  {nombre}: no aparece en las estadísticas")
            continue
        lineas.append(f"  {nombre} — puesto {encaje.rank}, {encaje.usage:.1%} de uso")
        raras = [f for f in encaje.fits if f.tier is Tier.FRINGE]
        if raras:
            lineas.append(
                "     poco común: "
                + ", ".join(f"{f.value} ({f.rate:.1%})" for f in raras if f.rate is not None)
            )
        sin_ver = [f.value for f in encaje.unseen]
        if sin_ver:
            lineas.append("     NO se ve nunca: " + ", ".join(sin_ver))
        recortados = [f.value for f in encaje.fits if f.below_threshold]
        if recortados:
            lineas.append("     fuera de los repartos guardados: " + ", ".join(recortados))

    sin_respuesta = informe.unanswered
    if sin_respuesta:
        lineas.append("  Amenazas sin respuesta clara:")
        for amenaza in sin_respuesta[:MAX_LISTA]:
            lineas.append(f"    {amenaza.rank}. {amenaza.name} ({amenaza.usage:.1%})")
            lineas.append(f"       {amenaza.reason}")
    elif informe.threats:
        lineas.append("  Tienes respuesta para todo el top analizado.")
    lineas.extend(_pendientes(informe.unchecked))
    return "\n".join(lineas)


def _pendientes(mensajes: tuple[str, ...]) -> list[str]:
    """Lo no comprobado se imprime siempre. Es la mitad honesta del informe."""
    if not mensajes:
        return []
    lineas = ["  Datos no disponibles:"]
    lineas.extend(f"    - {m}" for m in mensajes)
    return lineas
