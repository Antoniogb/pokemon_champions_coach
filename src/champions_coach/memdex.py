"""Un `Dex` en memoria, construido a mano.

Implementa el protocolo de `dex.py` con diccionarios. Sirve para los tests y
para probar cosas sin BD, y de paso es la prueba de que el protocolo se puede
implementar sin SQLite: cuando llegue `db.py` (RF-09) será otra implementación
del mismo contrato, y nada de lo que hay por encima se entera.

Distingue las dos formas de "no sé":

* una especie que no está → `get_species` devuelve `None`;
* una especie **sin learnset cargado** → `learns` devuelve `None`, no `False`.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping

from champions_coach.models import Move, Species


class MemoryDex:
    """`Dex` de juguete, con los datos que le pases."""

    def __init__(
        self,
        species: Iterable[Species] = (),
        moves: Iterable[Move] = (),
        learnsets: Mapping[str, Iterable[str]] | None = None,
    ) -> None:
        self._species = {s.id: s for s in species}
        self._moves = {m.id: m for m in moves}
        self._learnsets = {k: frozenset(v) for k, v in (learnsets or {}).items()}

    def get_species(self, species_id: str) -> Species | None:
        return self._species.get(species_id)

    def knows_species(self, species_id: str) -> bool:
        return species_id in self._species

    def learns(self, species_id: str, move_id: str) -> bool | None:
        learnset = self._learnsets.get(species_id)
        if learnset is None:
            return None
        return move_id in learnset

    def get_move(self, move_id: str) -> Move | None:
        return self._moves.get(move_id)
