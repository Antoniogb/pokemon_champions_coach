"""`Dex` sobre la SQLite que genera el `pull`. Implementa el protocolo de `dex.py`.

Se abre **en solo lectura** (`mode=ro`): en ejecución nada escribe aquí, solo
la ingesta (RNF-08). Si el fichero no existe, sqlite3 falla en vez de crear uno
vacío, que es justo lo que queremos: mejor un error claro que un dex mudo.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Literal, Self, cast

from champions_coach.idioma import POR_DEFECTO, Idioma
from champions_coach.ids import to_id
from champions_coach.models import Move, Species, StatTable

CATEGORIES = ("physical", "special", "status")


class DatabaseError(RuntimeError):
    """La BD no existe o no tiene la forma esperada."""


class SqliteDex:
    """Acceso de solo lectura a la BD de Champions."""

    def __init__(self, path: Path) -> None:
        if not path.is_file():
            raise DatabaseError(
                f"no existe la base de datos {path}. Genérala con `python -m "
                "champions_coach.ingest.pull`"
            )
        self.path = path
        self._conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._species_cache: dict[str, Species | None] = {}
        self._move_cache: dict[str, Move | None] = {}
        self._names: dict[str, str] | None = None
        self._indices: dict[str, dict[str, str]] = {}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        self._conn.close()

    # --- Protocolo Dex ----------------------------------------------------

    def get_species(self, species_id: str) -> Species | None:
        if species_id not in self._species_cache:
            self._species_cache[species_id] = self._load_species(species_id)
        return self._species_cache[species_id]

    def knows_species(self, species_id: str) -> bool:
        return self.get_species(species_id) is not None

    def learns(self, species_id: str, move_id: str) -> bool | None:
        """`None` si ni siquiera conozco la especie: no es lo mismo que "no lo aprende"."""
        if not self.knows_species(species_id):
            return None
        fila = self._conn.execute(
            "SELECT 1 FROM learnsets WHERE species_id = ? AND move_id = ?",
            (species_id, move_id),
        ).fetchone()
        return fila is not None

    def get_move(self, move_id: str) -> Move | None:
        if move_id not in self._move_cache:
            self._move_cache[move_id] = self._load_move(move_id)
        return self._move_cache[move_id]

    # --- Extras que no están en el protocolo ------------------------------

    def all_species(self) -> Iterator[Species]:
        """Todo el roster legal. Lo necesita `StatBenchmarks.from_roster` (RF-07)."""
        for fila in self._conn.execute("SELECT id FROM species ORDER BY id"):
            especie = self.get_species(str(fila["id"]))
            if especie is not None:
                yield especie

    def resolve_species(self, name: str) -> str | None:
        """Identificador de una especie a partir de un nombre escrito a mano.

        Hace falta porque **el nombre para mostrar no siempre vuelve a su
        propio identificador**: el dataset llama `Mega Charizard Y` a lo que
        guarda como `charizardmegay`, y eso le pasa a 96 de las 345 especies,
        todas las Megas. Sin esto, buscar por el nombre que enseña la propia
        BD falla.

        Prueba el identificador directo y luego el índice de nombres. La
        búsqueda aproximada ("¿quisiste decir...?") es RF-03.
        """
        identificador = to_id(name)
        if not identificador:
            return None
        if self.knows_species(identificador):
            return identificador
        return self._name_index().get(identificador)

    def _name_index(self) -> dict[str, str]:
        if self._names is None:
            indice: dict[str, str] = {}
            for fila in self._conn.execute("SELECT id, name, name_es FROM species"):
                # El español primero y el inglés después, para que el inglés
                # gane si dos especies distintas comparten nombre traducido.
                if fila["name_es"]:
                    indice[to_id(str(fila["name_es"]))] = str(fila["id"])
                indice[to_id(str(fila["name"]))] = str(fila["id"])
            self._names = indice
        return self._names

    def display_names(self, table: str, idioma: Idioma = POR_DEFECTO) -> dict[str, str]:
        """identificador -> nombre para mostrar, de una tabla.

        Para las especies se prefiere el nombre que usa Smogon (el de la
        tabla `usage`) sobre el del dataset: `Charizard-Mega-Y` en vez de
        `Mega Charizard Y`. El primero vuelve a su propio identificador y el
        segundo no, y además es el que entienden las herramientas de fuera.

        Con `idioma='es'` sale el nombre en español de quien lo tenga. El
        `COALESCE` no es un apaño: lo normal es **no** tenerlo. De las 377
        especies del roster no cambia ninguna, porque en español los
        Pokémon se llaman igual salvo 21 en todo el juego. Sin nombre
        traducido se queda el inglés, que es lo correcto.
        """
        if table not in self.TABLES:
            raise DatabaseError(f"tabla desconocida: {table!r}")
        columna = "COALESCE(name_es, name)" if idioma == "es" else "name"
        nombres = {
            str(fila[0]): str(fila[1])
            for fila in self._conn.execute(f"SELECT id, {columna} FROM {table}")
        }
        if table == "species":
            nombres.update(
                {
                    str(fila[0]): str(fila[1])
                    for fila in self._conn.execute(f"SELECT species_id, {columna} FROM usage")
                }
            )
        return nombres

    def resolve_name(self, table: str, name: str) -> str | None:
        """Identificador de una cosa a partir de un nombre en cualquier idioma.

        Para que un paste escrito en español entre: `Rayo` tiene que llegar
        a `thunderbolt`. Prueba el identificador directo primero, así que
        un paste en inglés sigue costando una sola búsqueda.
        """
        if table not in self.TABLES:
            raise DatabaseError(f"tabla desconocida: {table!r}")
        identificador = to_id(name)
        if not identificador:
            return None
        indice = self._indices.get(table)
        if indice is None:
            indice = {}
            for fila in self._conn.execute(f"SELECT id, name, name_es FROM {table}"):
                if fila["name_es"]:
                    indice[to_id(str(fila["name_es"]))] = str(fila["id"])
                indice[to_id(str(fila["name"]))] = str(fila["id"])
                indice[str(fila["id"])] = str(fila["id"])
            self._indices[table] = indice
        return indice.get(identificador)

    def short_descs(self, table: str) -> dict[str, str]:
        """identificador -> descripción oficial, de objetos o habilidades.

        La calculadora de daño las usa para avisar de lo que no modela: en
        vez de decir "no sé qué hace rockyhelmet", enseña lo que dice el
        juego y que decida quien lee.
        """
        if table not in ("items", "abilities"):
            raise DatabaseError(f"esa tabla no tiene descripciones: {table!r}")
        return {
            str(fila[0]): str(fila[1] or "")
            for fila in self._conn.execute(f"SELECT id, short_desc FROM {table}")
        }

    def learnset_of(self, species_id: str) -> list[tuple[str]]:
        """Los movimientos que aprende una especie. Para el editor de la web."""
        return [
            (str(fila[0]),)
            for fila in self._conn.execute(
                "SELECT move_id FROM learnsets WHERE species_id = ?", (species_id,)
            )
        ]

    MOVE_DETAIL_COLUMNS = (
        "id",
        "name",
        "type",
        "category",
        "power",
        "accuracy",
        "pp",
        "priority",
        "target",
        "short_desc",
    )

    def learnset_details(self, species_id: str) -> list[dict[str, Any]]:
        """El learnset con la ficha entera de cada movimiento, de una consulta.

        `learnset_of` solo da los identificadores, y pedir luego cada
        movimiento era una consulta por movimiento. El selector de la web los
        pinta todos a la vez, así que los trae juntos.
        """
        columnas = ", ".join(f"m.{c}" for c in self.MOVE_DETAIL_COLUMNS)
        return [
            dict(fila)
            for fila in self._conn.execute(
                f"SELECT {columnas} FROM learnsets l JOIN moves m ON m.id = l.move_id "
                "WHERE l.species_id = ?",
                (species_id,),
            )
        ]

    def learners(self, move_id: str) -> tuple[str, ...]:
        """Qué especies aprenden ese movimiento, ordenadas por uso.

        La pregunta al revés de `learns`: no "¿este lo aprende?" sino "¿quién
        lo aprende?". Hace falta para buscar un Pokémon por lo que sabe hacer
        —«quiero uno con Sorpresa pero no sé cuál»— que es como se monta un
        equipo de verdad: primero el papel, después el nombre.

        El orden es el del uso en el meta y luego el alfabético, el mismo que
        el selector de especies, para que arriba salga lo que se juega.
        """
        return tuple(
            str(fila[0])
            for fila in self._conn.execute(
                "SELECT l.species_id FROM learnsets l "
                "LEFT JOIN usage u ON u.species_id = l.species_id "
                "JOIN species s ON s.id = l.species_id "
                "WHERE l.move_id = ? "
                "ORDER BY COALESCE(u.usage, -1) DESC, s.name",
                (move_id,),
            )
        )

    def move_learn_counts(self) -> dict[str, int]:
        """Cuántas especies legales aprenden cada movimiento.

        Sirve para saber qué movimientos son universales: Protección no
        distingue a nadie porque la aprende casi todo el roster.
        """
        return {
            str(fila[0]): int(fila[1])
            for fila in self._conn.execute(
                "SELECT move_id, COUNT(*) FROM learnsets GROUP BY move_id"
            )
        }

    def type_chart(self) -> dict[str, dict[str, float]]:
        """La tabla de efectividades tal y como la trae el dataset."""
        chart: dict[str, dict[str, float]] = {}
        for fila in self._conn.execute("SELECT attacking, defending, multiplier FROM type_chart"):
            chart.setdefault(str(fila["attacking"]), {})[str(fila["defending"])] = float(
                fila["multiplier"]
            )
        return chart

    def meta(self) -> dict[str, str]:
        """Qué regulación es esta BD, cuándo se construyó y de dónde salió."""
        return {
            str(fila["key"]): str(fila["value"])
            for fila in self._conn.execute("SELECT key, value FROM meta")
        }

    TABLES = ("species", "moves", "items", "abilities", "natures")

    def roster_source(self) -> str:
        """De dónde salió la lista de especies legales.

        Vacío cuando salió de la cadena de deltas del repo de datos, que es
        lo de siempre. Si no, la URL de la fuente (hoy, el mod `champions`
        de Showdown).
        """
        return self.meta().get("roster_source", "")

    def roster_regulation(self) -> str:
        """La regulación a la que corresponde de verdad el roster de esta BD.

        Vacío cuando no hay desfase que contar, que es lo normal. Hay desfase
        cuando la regulación activa todavía no tiene delta publicado y `pull`
        construyó con la anterior (ver `ingest/pull.py`): entonces esto dice
        cuál, para que la página y los mensajes de legalidad puedan decirlo.

        Con el roster de Showdown no hay desfase aunque la BD se haya
        construido sobre el delta anterior: Showdown publica el roster de la
        regulación en vigor sin esperar al repo de datos, y es ese el que
        está en la BD. Lo que se construyó sobre el delta viejo son los datos
        de cada especie, que no cambian de una regulación a otra.
        """
        if self.roster_source():
            return ""
        return self.meta().get("regulation", "")

    def banned_items(self) -> frozenset[str] | None:
        """Los objetos que la regulación prohíbe, o `None` si no se sabe.

        `None` y `frozenset()` son cosas distintas a propósito. M-D no
        prohíbe ningún objeto: eso es una respuesta, y el informe no tiene
        por qué apuntarla como pendiente. Una BD vieja, construida antes de
        que esto existiera, no sabe nada: eso sí es un hueco.
        """
        if not self.meta().get("item_rules_source", ""):
            return None
        crudo = self.meta().get("banned_items", "")
        return frozenset(i for i in crudo.split(",") if i)

    def count(self, table: str) -> int:
        if table not in (*self.TABLES, "learnsets"):
            raise DatabaseError(f"tabla desconocida: {table!r}")
        return int(self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

    def known_ids(self, table: str) -> frozenset[str]:
        """Todos los identificadores de una tabla.

        Sirve para cotejar las listas curadas a mano (el vocabulario de roles,
        las habilidades defensivas) contra lo que Champions tiene de verdad.
        """
        if table not in self.TABLES:
            raise DatabaseError(f"tabla desconocida: {table!r}")
        # Los objetos ilegales se guardan solo por su nombre (para exportar un
        # paste legible), así que aquí no cuentan como "conocidos".
        consulta = (
            "SELECT id FROM items WHERE legal = 1"
            if table == "items"
            else f"SELECT id FROM {table}"
        )
        return frozenset(str(fila[0]) for fila in self._conn.execute(consulta))

    # --- Carga ------------------------------------------------------------

    def _load_species(self, species_id: str) -> Species | None:
        fila: Any = self._conn.execute(
            "SELECT id, name, hp, atk, defense, spa, spd, spe, form, required_item, mega_of "
            "FROM species WHERE id = ?",
            (species_id,),
        ).fetchone()
        if fila is None:
            return None
        tipos = tuple(
            str(t["type"])
            for t in self._conn.execute(
                "SELECT type FROM species_types WHERE species_id = ? ORDER BY slot",
                (species_id,),
            )
        )
        habilidades = tuple(
            str(a["ability_id"])
            for a in self._conn.execute(
                "SELECT ability_id FROM species_abilities WHERE species_id = ? ORDER BY slot",
                (species_id,),
            )
        )
        return Species(
            id=str(fila["id"]),
            name=str(fila["name"]),
            types=tipos,
            base_stats=StatTable.model_validate(
                {
                    "hp": fila["hp"],
                    "atk": fila["atk"],
                    "def": fila["defense"],
                    "spa": fila["spa"],
                    "spd": fila["spd"],
                    "spe": fila["spe"],
                }
            ),
            abilities=habilidades,
            has_mega=bool(fila["form"] == "Mega"),
            required_item=fila["required_item"],
            mega_of=fila["mega_of"],
        )

    def _load_move(self, move_id: str) -> Move | None:
        fila: Any = self._conn.execute(
            "SELECT id, name, type, category, power, target FROM moves WHERE id = ?",
            (move_id,),
        ).fetchone()
        if fila is None:
            return None
        categoria = str(fila["category"]).lower()
        if categoria not in CATEGORIES:
            categoria = "status"
        return Move(
            id=str(fila["id"]),
            name=str(fila["name"]),
            type=str(fila["type"]),
            category=cast(Literal["physical", "special", "status"], categoria),
            power=int(fila["power"] or 0),
            target=str(fila["target"] or ""),
        )
