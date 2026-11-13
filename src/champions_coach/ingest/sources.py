"""De dónde salen los datos. RF-09.

Fuente única por ahora: el repositorio `pokemon-champions-data`, que publica
JSON ya construidos. Son ficheros estáticos en `raw.githubusercontent.com`, así
que no hay API ni límites de peticiones que respetar — son ocho GET.

> [!warning] Licencia
> El repositorio original declara `NOASSERTION` en GitHub, **no CC BY 4.0**
> como suponía el diseño. Hay que leer su `LICENSE` antes de publicar nada
> que use estos datos. Para uso personal no cambia nada; para una web, sí.

`LocalSource` lee los mismos ficheros de una carpeta, que es lo que usan los
tests y lo que permite repetir un `pull` sin volver a descargar.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Protocol

REPO: Final = "vbbjandrade/pokemon-champions-data"
BRANCH: Final = "main"
BASE_URL: Final = f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"

USER_AGENT: Final = "champions-coach/0.1 (ingesta personal)"
TIMEOUT: Final = 30.0

MASTER_FILES: Final[dict[str, str]] = {
    "roster": "data/master/roster.json",
    "moves": "data/master/moves.json",
    "abilities": "data/master/abilities.json",
    "items": "data/master/items.json",
}
MECHANICS_FILES: Final[dict[str, str]] = {
    "effectiveness": "data/mechanics/effectiveness.json",
    "natures": "data/mechanics/stat-alignments.json",
}


def delta_path(regulation_id: str) -> str:
    """Ruta del delta de una regulación dentro del repositorio."""
    return f"data/regulations/{regulation_id.lower()}/delta.json"


class SourceError(RuntimeError):
    """No se ha podido traer un fichero de la fuente.

    Se lanza **antes** de tocar nada: si una fuente falla, el `pull` para y la
    BD anterior se queda intacta.
    """


class Source(Protocol):
    """De dónde se leen los ficheros del dataset."""

    def fetch(self, path: str) -> Any:
        """Devuelve el JSON ya parseado del fichero `path` del repositorio."""
        ...

    def describe(self) -> str:
        """Una línea para dejar en `meta`, para saber de dónde salió la BD."""
        ...


@dataclass(frozen=True, slots=True)
class HttpSource:
    """Descarga de `raw.githubusercontent.com`."""

    base_url: str = BASE_URL

    def fetch(self, path: str) -> Any:
        url = f"{self.base_url}/{path}"
        peticion = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(peticion, timeout=TIMEOUT) as respuesta:
                crudo = respuesta.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            raise SourceError(f"{url} respondió {exc.code} {exc.reason}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise SourceError(f"no se ha podido descargar {url}: {exc}") from exc
        try:
            return json.loads(crudo)
        except json.JSONDecodeError as exc:
            raise SourceError(f"{url} no devolvió JSON válido: {exc}") from exc

    def describe(self) -> str:
        return self.base_url


@dataclass(frozen=True, slots=True)
class LocalSource:
    """Lee los ficheros de una carpeta, con la misma estructura del repositorio.

    Sirve para los tests y para repetir un `pull` sin volver a descargar.
    """

    root: Path

    def fetch(self, path: str) -> Any:
        fichero = self.root / path
        try:
            crudo = fichero.read_text(encoding="utf-8")
        except FileNotFoundError as exc:
            raise SourceError(f"no existe {fichero}") from exc
        try:
            return json.loads(crudo)
        except json.JSONDecodeError as exc:
            raise SourceError(f"{fichero} no es JSON válido: {exc}") from exc

    def describe(self) -> str:
        return f"local:{self.root}"
