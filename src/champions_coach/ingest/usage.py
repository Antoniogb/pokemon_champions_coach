"""Estadísticas de uso, desde las de Showdown que publica Smogon. RF-08.

Fuente: `https://www.smogon.com/stats/<AAAA-MM>/chaos/<formato>-<corte>.json`.
Son ficheros estáticos, públicos y mensuales. El formato de Champions VGC
existe de verdad: `gen9championsvgc2026regmc`.

El fichero *chaos* trae, por Pokémon: uso, habilidades, objetos, movimientos,
repartos, compañeros y *checks and counters*, todo con pesos. Es bastante
mejor que raspar una web, y evita la duda de ToS que había con Pikalytics.

> [!tip] Los repartos ya vienen en SP
> Smogon los publica como `Adamant:2/32/0/0/0/32`: seis valores de 0 a 32 que
> suman 66. Es decir, las estadísticas confirman el modelo de RF-05 sin que
> haya que convertir nada.

Denominador
-----------
Cada opción trae un peso, no un porcentaje. Para pasarlo a tasa se divide
entre **la suma de los pesos de las habilidades** de ese Pokémon, que es su
peso total (todo set tiene exactamente una habilidad). Con eso, una habilidad
o un objeto quedan en 0..1, y un movimiento también (cada set lo lleva una vez
como mucho), aunque los cuatro movimientos sumen ~4.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Final

from champions_coach.ids import to_id
from champions_coach.ingest.sources import TIMEOUT, USER_AGENT, SourceError

STATS_BASE: Final = "https://www.smogon.com/stats"
DEFAULT_FORMAT: Final = "gen9championsvgc2026regmc"
DEFAULT_CUTOFF: Final = 1630
MAX_MONTHS_BACK: Final = 12

OPTION_KINDS: Final = ("ability", "item", "move", "spread")

SPREAD_MIN_RATE: Final = 0.001
"""Repartos por debajo del 0,1 % no se guardan.

Son el 92 % de las filas y el 5 % del peso: 255 582 repartos frente a 18 947.
**Pero recortar no es lo mismo que no existir**: un reparto por debajo del
umbral sí se juega, solo que no lo tenemos. Por eso el umbral se guarda en la
BD y `meta_report` dice "no está entre los más usados", no "no se ha visto
nunca". Abilities, items y movimientos se guardan **enteros**.
"""

TEAMMATE_MIN_RATE: Final = 0.01
"""Compañeros por debajo del 1 % son ruido: aparecen en cualquier equipo."""

_KIND_BY_FIELD: Final[dict[str, str]] = {
    "Abilities": "ability",
    "Items": "item",
    "Moves": "move",
    "Spreads": "spread",
}


@dataclass(frozen=True, slots=True)
class UsageEntry:
    """Lo que sabemos de un Pokémon en el meta."""

    species_id: str
    name: str
    usage: float
    raw_count: int
    weight: float
    options: dict[str, dict[str, float]] = field(default_factory=dict)
    """`options[kind][valor] = tasa 0..1`."""

    teammates: dict[str, float] = field(default_factory=dict)
    counters: dict[str, tuple[float, float]] = field(default_factory=dict)
    """`counters[id] = (n, p)` tal y como los da Smogon."""


@dataclass(frozen=True, slots=True)
class UsageSnapshot:
    """Un mes de estadísticas."""

    month: str
    cutoff: int
    format_id: str
    battles: int
    entries: tuple[UsageEntry, ...]
    spread_min_rate: float = SPREAD_MIN_RATE
    """Umbral con el que se recortaron los repartos. Se guarda en la BD."""

    def ranked(self) -> list[UsageEntry]:
        return sorted(self.entries, key=lambda e: -e.usage)


def chaos_url(month: str, format_id: str, cutoff: int) -> str:
    return f"{STATS_BASE}/{month}/chaos/{format_id}-{cutoff}.json"


def months_back(reference: date, count: int = MAX_MONTHS_BACK) -> list[str]:
    """`AAAA-MM` desde `reference` hacia atrás.

    >>> months_back(date(2026, 1, 15), 3)
    ['2026-01', '2025-12', '2025-11']
    """
    meses = []
    anio, mes = reference.year, reference.month
    for _ in range(count):
        meses.append(f"{anio:04d}-{mes:02d}")
        mes -= 1
        if mes == 0:
            anio, mes = anio - 1, 12
    return meses


def _get_json(url: str) -> Any:
    peticion = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(peticion, timeout=TIMEOUT) as respuesta:
        return json.loads(respuesta.read().decode("utf-8"))


def fetch_latest(
    format_id: str = DEFAULT_FORMAT,
    cutoff: int = DEFAULT_CUTOFF,
    *,
    today: date | None = None,
    max_back: int = MAX_MONTHS_BACK,
) -> UsageSnapshot:
    """Baja el mes más reciente que exista.

    Smogon publica el mes a principios del siguiente, así que el mes en curso
    casi nunca está: se va hacia atrás hasta encontrar uno.
    """
    intentos: list[str] = []
    for mes in months_back(today or datetime.now(UTC).date(), max_back):
        url = chaos_url(mes, format_id, cutoff)
        try:
            crudo = _get_json(url)
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                intentos.append(mes)
                continue
            raise SourceError(f"{url} respondió {exc.code} {exc.reason}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise SourceError(f"no se ha podido descargar {url}: {exc}") from exc
        return parse_chaos(crudo, month=mes, cutoff=cutoff, format_id=format_id)
    raise SourceError(
        f"no hay estadísticas de {format_id} con corte {cutoff} en los últimos "
        f"{max_back} meses (probados: {', '.join(intentos)})"
    )


def fetch_latest_chain(
    format_ids: Sequence[str],
    cutoff: int = DEFAULT_CUTOFF,
    *,
    today: date | None = None,
    max_back: int = MAX_MONTHS_BACK,
) -> UsageSnapshot:
    """Lo más reciente del primer formato que tenga algo publicado.

    Los formatos vienen de la regulación activa hacia atrás. Cuando una
    regulación acaba de empezar, Smogon todavía no ha publicado nada suyo
    —publica por meses, a principios del siguiente— y lo único que hay son
    las de la anterior. Son peores, porque el roster ha cambiado, pero son
    las que hay: mejor eso que quedarse sin estadísticas, que es quedarse
    sin amenazas, sin candidatos y sin sets.

    Quien llame a esto mira luego `snapshot.format_id` para saber si le han
    dado el formato que pedía o uno de más atrás, y decirlo.
    """
    fallos: list[str] = []
    for format_id in format_ids:
        try:
            return fetch_latest(format_id, cutoff, today=today, max_back=max_back)
        except SourceError as exc:
            fallos.append(str(exc))
    raise SourceError(
        "no hay estadísticas de ninguno de los formatos probados: " + " | ".join(fallos)
    )


def parse_chaos(
    crudo: Any,
    *,
    month: str,
    cutoff: int,
    format_id: str,
    spread_min_rate: float = SPREAD_MIN_RATE,
    teammate_min_rate: float = TEAMMATE_MIN_RATE,
) -> UsageSnapshot:
    """Convierte el JSON *chaos* en un `UsageSnapshot`."""
    if not isinstance(crudo, dict) or "data" not in crudo:
        raise SourceError("el JSON de estadísticas no tiene `data`")
    datos = crudo["data"]
    if not isinstance(datos, dict) or not datos:
        raise SourceError("el JSON de estadísticas viene vacío")
    info = crudo.get("info") or {}

    entradas: list[UsageEntry] = []
    for nombre, valores in datos.items():
        if not isinstance(valores, dict):
            continue
        habilidades = valores.get("Abilities") or {}
        peso = float(sum(habilidades.values()))
        if peso <= 0:
            continue
        opciones: dict[str, dict[str, float]] = {}
        for campo, kind in _KIND_BY_FIELD.items():
            bruto = valores.get(campo) or {}
            minimo = spread_min_rate if kind == "spread" else 0.0
            opciones[kind] = {
                _normaliza(kind, clave): float(valor) / peso
                for clave, valor in bruto.items()
                if clave and float(valor) / peso > minimo
            }
        entradas.append(
            UsageEntry(
                species_id=to_id(nombre),
                name=str(nombre),
                usage=float(valores.get("usage") or 0.0),
                raw_count=int(valores.get("Raw count") or 0),
                weight=peso,
                options=opciones,
                teammates={
                    to_id(k): float(v) / peso
                    for k, v in (valores.get("Teammates") or {}).items()
                    if float(v) / peso > teammate_min_rate
                },
                counters={
                    to_id(k): (float(v.get("n", 0.0)), float(v.get("p", 0.0)))
                    for k, v in (valores.get("Checks and Counters") or {}).items()
                    if isinstance(v, dict)
                },
            )
        )

    return UsageSnapshot(
        month=month,
        cutoff=int(info.get("cutoff") or cutoff),
        format_id=str(info.get("metagame") or format_id),
        battles=int(info.get("number of battles") or 0),
        entries=tuple(entradas),
        spread_min_rate=spread_min_rate,
    )


def _normaliza(kind: str, valor: str) -> str:
    """Los repartos se dejan tal cual; lo demás pasa a identificador."""
    return valor if kind == "spread" else to_id(valor)
