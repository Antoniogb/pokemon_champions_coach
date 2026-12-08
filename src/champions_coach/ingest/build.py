"""Construye la SQLite a partir de una regulación ya resuelta. RF-09.

Se escribe siempre en un fichero **nuevo**. Quien decide si ese fichero
sustituye a la BD buena es `pull.py`, y solo después de los *sanity checks*.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from champions_coach.ids import to_id
from champions_coach.ingest.resolve import ResolvedRegulation
from champions_coach.ingest.usage import UsageSnapshot

SCHEMA_VERSION: Final = 5
"""2: tablas de uso del meta (RF-08). 3: objetos ilegales, solo por el nombre.
4: `species.mega_of`, de qué forma sale cada Mega."""

SCHEMA: Final = """
PRAGMA journal_mode = DELETE;

CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE species (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    dex_number    INTEGER,
    form          TEXT,
    weight_kg     REAL,
    can_evolve    INTEGER NOT NULL DEFAULT 0,
    required_item TEXT,
    mega_of       TEXT REFERENCES species(id),
    hp            INTEGER NOT NULL,
    atk           INTEGER NOT NULL,
    defense       INTEGER NOT NULL,
    spa           INTEGER NOT NULL,
    spd           INTEGER NOT NULL,
    spe           INTEGER NOT NULL
);

CREATE TABLE species_types (
    species_id TEXT NOT NULL REFERENCES species(id),
    slot       INTEGER NOT NULL,
    type       TEXT NOT NULL,
    PRIMARY KEY (species_id, slot)
);

CREATE TABLE species_abilities (
    species_id TEXT NOT NULL REFERENCES species(id),
    slot       TEXT NOT NULL,
    ability_id TEXT NOT NULL,
    PRIMARY KEY (species_id, slot)
);

CREATE TABLE moves (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    type       TEXT NOT NULL,
    category   TEXT NOT NULL,
    power      INTEGER NOT NULL DEFAULT 0,
    accuracy   INTEGER,
    pp         INTEGER,
    priority   INTEGER NOT NULL DEFAULT 0,
    target     TEXT,
    short_desc TEXT
);

CREATE TABLE learnsets (
    species_id TEXT NOT NULL REFERENCES species(id),
    move_id    TEXT NOT NULL,
    PRIMARY KEY (species_id, move_id)
);

CREATE TABLE abilities (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    short_desc TEXT
);

CREATE TABLE items (
    id             TEXT PRIMARY KEY,
    name           TEXT NOT NULL,
    short_desc     TEXT,
    mega_stone_for TEXT,
    -- 0 = no esta en la lista de la regulacion. Se guarda igual porque su
    -- NOMBRE hace falta para exportar un paste legible.
    legal          INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE type_chart (
    attacking  TEXT NOT NULL,
    defending  TEXT NOT NULL,
    multiplier REAL NOT NULL,
    PRIMARY KEY (attacking, defending)
);

CREATE TABLE natures (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    increased   TEXT,
    decreased   TEXT,
    replaced_by TEXT
);

-- Uso del meta (RF-08). Puede estar vacío: la BD sirve igual sin estadísticas.
CREATE TABLE usage (
    species_id TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    rank       INTEGER NOT NULL,
    usage      REAL NOT NULL,
    raw_count  INTEGER NOT NULL DEFAULT 0,
    weight     REAL NOT NULL
);

CREATE TABLE usage_options (
    species_id TEXT NOT NULL,
    kind       TEXT NOT NULL,   -- ability | item | move | spread
    value      TEXT NOT NULL,
    rate       REAL NOT NULL,   -- 0..1 sobre el peso total de la especie
    PRIMARY KEY (species_id, kind, value)
);

CREATE TABLE usage_teammates (
    species_id  TEXT NOT NULL,
    teammate_id TEXT NOT NULL,
    rate        REAL NOT NULL,
    PRIMARY KEY (species_id, teammate_id)
);

CREATE TABLE usage_counters (
    species_id TEXT NOT NULL,
    counter_id TEXT NOT NULL,
    n          REAL NOT NULL,
    p          REAL NOT NULL,
    PRIMARY KEY (species_id, counter_id)
);

CREATE INDEX idx_learnsets_move ON learnsets(move_id);
CREATE INDEX idx_species_types_type ON species_types(type);
CREATE INDEX idx_usage_options_kind ON usage_options(kind, value);
"""

STAT_COLUMNS: Final[tuple[tuple[str, str], ...]] = (
    ("hp", "hp"),
    ("atk", "atk"),
    ("def", "defense"),
    ("spa", "spa"),
    ("spd", "spd"),
    ("spe", "spe"),
)


class BuildError(ValueError):
    """Los datos resueltos no se pueden volcar a la BD."""


def _int(valor: Any, por_defecto: int = 0) -> int:
    return int(valor) if isinstance(valor, int | float) else por_defecto


def build_database(
    resolved: ResolvedRegulation,
    target: Path,
    extras: dict[str, Any],
    usage: UsageSnapshot | None = None,
) -> None:
    """Escribe la BD en `target`, que **no** debe existir.

    `extras` trae `effectiveness` y `natures` tal y como vienen del dataset.
    `usage` es opcional: sin estadísticas la BD vale igual, solo que
    `meta_report` no podrá decir nada (y lo dirá).
    """
    if target.exists():
        raise BuildError(f"{target} ya existe: la ingesta siempre escribe en un fichero nuevo")
    target.parent.mkdir(parents=True, exist_ok=True)

    conexion = sqlite3.connect(target)
    try:
        conexion.executescript(SCHEMA)
        _insert_species(conexion, resolved)
        _insert_moves(conexion, resolved)
        _insert_abilities_items(conexion, resolved)
        _insert_type_chart(conexion, extras.get("effectiveness"))
        _insert_natures(conexion, extras.get("natures"))
        _insert_meta(conexion, resolved, extras)
        if usage is not None:
            _insert_usage(conexion, usage)
        conexion.commit()
    except Exception:
        conexion.close()
        target.unlink(missing_ok=True)
        raise
    finally:
        if conexion:
            conexion.close()


def _insert_species(conexion: sqlite3.Connection, resolved: ResolvedRegulation) -> None:
    filas = []
    tipos = []
    habilidades = []
    learnsets = []
    for species_id, datos in resolved.species.items():
        stats = datos.get("baseStats") or {}
        if not stats:
            raise BuildError(f"{species_id} no tiene baseStats")
        filas.append(
            (
                species_id,
                str(datos.get("name") or species_id),
                _int(datos.get("dexNumber")),
                datos.get("form"),
                float(datos["weightKg"])
                if isinstance(datos.get("weightKg"), int | float)
                else None,
                1 if datos.get("canEvolve") else 0,
                to_id(datos["requiredItem"]) if datos.get("requiredItem") else None,
                datos.get("megaOf"),
                *[_int(stats.get(clave)) for clave, _ in STAT_COLUMNS],
            )
        )
        for posicion, tipo in enumerate(datos.get("types") or []):
            tipos.append((species_id, posicion, to_id(str(tipo))))
        for ranura, ability in (datos.get("abilities") or {}).items():
            habilidades.append((species_id, str(ranura), to_id(str(ability))))
        for move_id in sorted(resolved.learnsets.get(species_id, frozenset())):
            learnsets.append((species_id, move_id))

    conexion.executemany(
        "INSERT INTO species (id, name, dex_number, form, weight_kg, can_evolve, "
        "required_item, mega_of, hp, atk, defense, spa, spd, spe) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        filas,
    )
    conexion.executemany("INSERT INTO species_types VALUES (?, ?, ?)", tipos)
    conexion.executemany("INSERT INTO species_abilities VALUES (?, ?, ?)", habilidades)
    conexion.executemany("INSERT INTO learnsets VALUES (?, ?)", learnsets)


def _insert_moves(conexion: sqlite3.Connection, resolved: ResolvedRegulation) -> None:
    filas = [
        (
            move_id,
            str(datos.get("name") or move_id),
            to_id(str(datos.get("type") or "")),
            str(datos.get("category") or "Status").lower(),
            _int(datos.get("power")),
            _int(datos.get("accuracy"), 0) or None,
            _int(datos.get("pp"), 0) or None,
            _int(datos.get("priority")),
            datos.get("target"),
            datos.get("shortDesc"),
        )
        for move_id, datos in resolved.moves.items()
    ]
    conexion.executemany(
        "INSERT INTO moves (id, name, type, category, power, accuracy, pp, priority, "
        "target, short_desc) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        filas,
    )


def _insert_abilities_items(conexion: sqlite3.Connection, resolved: ResolvedRegulation) -> None:
    conexion.executemany(
        "INSERT INTO abilities VALUES (?, ?, ?)",
        [
            (ability_id, str(datos.get("name") or ability_id), datos.get("shortDesc"))
            for ability_id, datos in resolved.abilities.items()
        ],
    )
    legales = set(resolved.items)
    todos = {**resolved.all_items, **resolved.items}
    filas = []
    for item_id, datos in todos.items():
        flags = datos.get("flags") or {}
        mega = flags.get("megaStone") if isinstance(flags, dict) else None
        para = ", ".join(sorted(mega)) if isinstance(mega, dict) and mega else None
        filas.append(
            (
                item_id,
                str(datos.get("name") or item_id),
                datos.get("shortDesc"),
                para,
                1 if item_id in legales else 0,
            )
        )
    conexion.executemany("INSERT INTO items VALUES (?, ?, ?, ?, ?)", filas)


def _insert_type_chart(conexion: sqlite3.Connection, effectiveness: Any) -> None:
    if not isinstance(effectiveness, dict):
        raise BuildError("falta effectiveness.json o no es un objeto")
    chart = effectiveness.get("chart")
    if not isinstance(chart, dict) or not chart:
        raise BuildError("effectiveness.json no trae `chart`")
    filas = [
        (to_id(atacante), to_id(defensor), float(multiplicador))
        for atacante, fila in chart.items()
        for defensor, multiplicador in fila.items()
    ]
    conexion.executemany("INSERT INTO type_chart VALUES (?, ?, ?)", filas)


def _insert_natures(conexion: sqlite3.Connection, natures: Any) -> None:
    if not isinstance(natures, dict) or not natures:
        raise BuildError("falta stat-alignments.json o no es un objeto")
    filas = [
        (
            to_id(nature_id),
            str(datos.get("name") or nature_id),
            datos.get("increasedStat"),
            datos.get("decreasedStat"),
            datos.get("replacedBy"),
        )
        for nature_id, datos in natures.items()
    ]
    conexion.executemany("INSERT INTO natures VALUES (?, ?, ?, ?, ?)", filas)


def _insert_usage(conexion: sqlite3.Connection, snapshot: UsageSnapshot) -> None:
    """Vuelca un mes de estadísticas. Solo lo que el roster reconoce.

    Las estadísticas pueden traer Pokémon de otra regulación (son de un mes
    entero). Guardar uso de algo que no es legal daría recomendaciones
    ilegales, así que se descarta y se cuenta.
    """
    legales = {str(fila[0]) for fila in conexion.execute("SELECT id FROM species")}
    filas: list[tuple[Any, ...]] = []
    opciones: list[tuple[Any, ...]] = []
    companeros: list[tuple[Any, ...]] = []
    counters: list[tuple[Any, ...]] = []
    descartados = 0
    for posicion, entrada in enumerate(snapshot.ranked(), start=1):
        if entrada.species_id not in legales:
            descartados += 1
            continue
        filas.append(
            (
                entrada.species_id,
                entrada.name,
                posicion,
                entrada.usage,
                entrada.raw_count,
                entrada.weight,
            )
        )
        for kind, valores in entrada.options.items():
            opciones.extend(
                (entrada.species_id, kind, valor, tasa) for valor, tasa in valores.items()
            )
        companeros.extend(
            (entrada.species_id, companero, tasa)
            for companero, tasa in entrada.teammates.items()
            if companero in legales
        )
        counters.extend(
            (entrada.species_id, counter, n, p)
            for counter, (n, p) in entrada.counters.items()
            if counter in legales
        )

    conexion.executemany("INSERT INTO usage VALUES (?, ?, ?, ?, ?, ?)", filas)
    conexion.executemany("INSERT INTO usage_options VALUES (?, ?, ?, ?)", opciones)
    conexion.executemany("INSERT INTO usage_teammates VALUES (?, ?, ?)", companeros)
    conexion.executemany("INSERT INTO usage_counters VALUES (?, ?, ?, ?)", counters)
    conexion.executemany(
        "INSERT INTO meta VALUES (?, ?)",
        [
            ("usage_month", snapshot.month),
            ("usage_format", snapshot.format_id),
            ("usage_cutoff", str(snapshot.cutoff)),
            ("usage_battles", str(snapshot.battles)),
            ("usage_species", str(len(filas))),
            ("usage_skipped", str(descartados)),
            ("usage_spread_min_rate", str(snapshot.spread_min_rate)),
        ],
    )


def _insert_meta(
    conexion: sqlite3.Connection, resolved: ResolvedRegulation, extras: dict[str, Any]
) -> None:
    conexion.executemany(
        "INSERT INTO meta VALUES (?, ?)",
        [
            ("schema_version", str(SCHEMA_VERSION)),
            ("regulation", resolved.regulation_id),
            ("regulation_name", resolved.name),
            ("chain", " -> ".join(resolved.chain)),
            ("built_at", datetime.now(UTC).isoformat(timespec="seconds")),
            ("source", str(extras.get("source", "desconocida"))),
            ("roster_source", resolved.roster_source),
            # Dos claves y no una: la lista de prohibidos vacía significa
            # "no prohibe ninguno" solo si se sabe de donde sale.
            ("item_rules_source", resolved.item_rules_source),
            ("banned_items", ",".join(sorted(resolved.banned_items))),
        ],
    )
