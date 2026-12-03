"""Los informes, en texto para la terminal.

Esto es solo presentación: no decide nada ni calcula nada. Cuando llegue el
informe JSON de RF-11, la web pintará lo mismo sin tocar los informes.

Todo lo que se imprime aquí sale de un informe; si un informe no lo sabe,
aquí no aparece. Y lo que esté en `unchecked` se imprime **siempre**: es la
diferencia entre "no hay problemas" y "no lo he mirado".
"""

from __future__ import annotations

from champions_coach.legality import LegalityReport
from champions_coach.meta import TIER_NAMES_ES, Tier
from champions_coach.models import Team
from champions_coach.report import TeamReport
from champions_coach.reports.meta import MetaReport
from champions_coach.reports.roles import RoleReport
from champions_coach.reports.synergy import PairSynergy, SynergyReport
from champions_coach.reports.types import TypeReport
from champions_coach.typechart import TYPE_NAMES_ES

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


MAX_PAREJAS = 6
"""Cuántas parejas imprimir. Con seis miembros hay quince, y no caben todas."""


def _tipos_es(tipos: tuple[str, ...]) -> str:
    return ", ".join(TYPE_NAMES_ES.get(t, t) for t in tipos)


def render_synergy(informe: SynergyReport) -> str:
    """Las parejas del equipo, que es como se juega. RF-26.

    Se imprimen las mejores y **todas** las que comparten debilidad: lo malo
    no se recorta, porque es justo lo que hay que saber antes de sacar dos
    juntos.
    """
    lineas = [titulo("SINERGIAS (parejas)")]
    if not informe.pairs:
        lineas.append("  Hace falta más de un Pokémon para hablar de parejas.")
        lineas.extend(_pendientes(informe.unchecked))
        return "\n".join(lineas)

    por_indice = {m.member: m.species for m in informe.members}

    def quienes(pareja: PairSynergy) -> str:
        return f"{por_indice.get(pareja.a, pareja.species_a)} + " + por_indice.get(
            pareja.b, pareja.species_b
        )

    if informe.core is not None:
        a, b = informe.core
        lineas.append(f"  Núcleo: {por_indice.get(a, a)} + {por_indice.get(b, b)}")

    lineas.append("  Parejas, de mejor a peor parada:")
    for pareja in informe.pairs[:MAX_PAREJAS]:
        tapa = pareja.covered
        detalle = f"    {quienes(pareja)}: se tapan {tapa} debilidad(es)"
        if pareja.shared:
            detalle += f", comparten {_tipos_es(pareja.shared)}"
        if pareja.together is not None:
            # La tasa viene en 0-1, como todo lo que sale de las tablas de uso.
            detalle += f", juntos el {pareja.together * 100:.1f}% de las veces"
        lineas.append(detalle)

    if informe.fragile:
        lineas.append("  No sacar juntos (comparten debilidad):")
        for pareja in informe.fragile:
            aviso = f"    {quienes(pareja)}: {_tipos_es(pareja.shared)}"
            if pareja.shared_quad:
                aviso += f"  (x4: {_tipos_es(pareja.shared_quad)})"
            lineas.append(aviso)

    orden = [por_indice.get(i, str(i)) for i in informe.speed_order]
    if orden:
        lineas.append(f"  Velocidad, de más a menos: {' > '.join(orden)}")

    lineas.append(
        "  (!) Esto sabe de tipos y Velocidad, no de secuencias: no entiende "
        "proteger para colocar algo, ni sacrificar uno por otro."
    )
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


def build_context(
    team: Team,
    legalidad: LegalityReport,
    tipos: TypeReport,
    roles: RoleReport,
    meta: MetaReport,
) -> str:
    """Los informes de código, en texto, para dárselos al LLM. RF-11.

    Es **el mismo texto que ve una persona**. Tiene su gracia: si el informe
    previo es tan confuso que el modelo no lo entiende, probablemente a ti
    tampoco te servía, y se arregla una sola vez para los dos.

    El LLM recibe esto ya calculado y no vuelve a tocar los números: solo
    tiene que ordenar, elegir y explicar.
    """
    return "\n".join(
        [
            render_team(team),
            render_legality(legalidad),
            render_types(tipos),
            render_roles(roles),
            render_meta(meta, team),
        ]
    )


def render_markdown(informe: TeamReport) -> str:
    """El informe del agente en markdown. RF-11.

    **No añade nada.** Cada línea sale de un campo del `TeamReport`: si el
    modelo no lo dijo, aquí no aparece. Lo único que pone de su parte son los
    encabezados y las etiquetas fijas, y por eso hay un test que comprueba que
    todo el texto variable del markdown está en el JSON.
    """
    partes = ["## Resumen", "", informe.summary]

    if informe.strengths:
        partes += ["", "## Puntos fuertes", ""]
        partes += [f"- {fuerte}" for fuerte in informe.strengths]

    if informe.problems:
        partes += ["", "## Problemas detectados"]
        for numero, problema in enumerate(informe.problems, start=1):
            partes += [
                "",
                f"### {numero}. {problema.title}",
                "",
                f"**Gravedad:** {problema.severity.value}",
                "",
                problema.why,
                "",
                "**Opciones:**",
                "",
            ]
            for letra, opcion in zip("ABC", problema.options, strict=False):
                etiqueta = TIER_NAMES_ES[opcion.tier]
                partes.append(f"- **{letra})** {opcion.change} — _{etiqueta}_")
                partes.append(f"  {opcion.why}")
                if opcion.tradeoff:
                    partes.append(f"  A cambio: {opcion.tradeoff}")

    if informe.set_adjustments:
        partes += ["", "## Ajustes de sets", ""]
        for ajuste in informe.set_adjustments:
            partes.append(f"- **{ajuste.member}**: {ajuste.change} — {ajuste.why}")

    partes += ["", "## Datos no disponibles", ""]
    if informe.unavailable:
        partes += [f"- {dato}" for dato in informe.unavailable]
    else:
        partes.append("Nada: todo lo que se afirma arriba está comprobado.")

    return "\n".join(partes).strip() + "\n"


def _pendientes(mensajes: tuple[str, ...]) -> list[str]:
    """Lo no comprobado se imprime siempre. Es la mitad honesta del informe."""
    if not mensajes:
        return []
    lineas = ["  Datos no disponibles:"]
    lineas.extend(f"    - {m}" for m in mensajes)
    return lineas
