"""El contrato con los datos del juego.

`validate_team` y los informes necesitan saber cosas del roster (¿existe esta
especie?, ¿aprende este movimiento?). Esos datos salen de la SQLite que genera
el script `pull` (RF-09), que todavía no existe.

Para no quedarnos bloqueados, aquí se define el **protocolo** que tendrá que
cumplir `db.py` cuando llegue. Mientras tanto, cualquier objeto con estos
métodos sirve: un diccionario de prueba en los tests, o `None` para decir "no
tengo datos".

Las respuestas `None` son deliberadas y significan **"no lo sé"**, que no es lo
mismo que `False`. Quien pregunta tiene que distinguir "este Pokémon no aprende
ese movimiento" de "no tengo el learnset", porque lo segundo va a la sección
"Datos no disponibles" del informe y lo primero es una infracción.
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from champions_coach.models import Move, Species


@runtime_checkable
class Dex(Protocol):
    """Acceso de solo lectura a los datos del juego."""

    def get_species(self, species_id: str) -> Species | None:
        """Datos de la especie, o `None` si no está en el roster."""
        ...

    def knows_species(self, species_id: str) -> bool:
        """¿Tengo datos de esta especie? Distingue "no existe" de "no la tengo"."""
        ...

    def resolve_species(self, name: str) -> str | None:
        """El identificador de una especie a partir de un nombre escrito.

        Hace falta porque **el nombre para mostrar no siempre vuelve a su
        propio identificador**: `Mega Floette` se guarda como
        `floettemega`, y eso le pasa a todas las Megas. Devuelve `None` si
        no hay nada que se le parezca.
        """
        ...

    def resolve_name(self, table: str, name: str) -> str | None:
        """El identificador de una cosa a partir de un nombre escrito.

        Igual que `resolve_species` pero para movimientos, objetos,
        habilidades y naturalezas, y **en cualquiera de los dos idiomas**:
        un paste con `- Rayo` tiene que acabar en `thunderbolt` o el
        equipo entra con un movimiento que no existe. `None` si no hay
        nada que se le parezca.
        """
        ...

    def learns(self, species_id: str, move_id: str) -> bool | None:
        """¿Aprende esa especie ese movimiento? `None` si no hay learnset."""
        ...

    def get_move(self, move_id: str) -> Move | None:
        """Datos del movimiento, o `None` si no lo tengo."""
        ...

    def banned_items(self) -> frozenset[str] | None:
        """Los objetos prohibidos por la regulación, o `None` si no se sabe.

        Viene con los datos y no del fichero de la regulación por el mismo
        motivo que el roster: quien sabe qué prohíbe M-C es la fuente desde
        la que se construyó la BD, no un TOML escrito a mano.
        """
        ...
