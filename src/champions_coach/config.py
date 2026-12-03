"""Carga de `config.toml`. Lo que no es código configurable vive aquí.

Criterio de RF-04: *la regulación activa se define en configuración, no en el
código*. `load_config()` lee el TOML y `active_regulation()` devuelve ya la
`Regulation` cargada.
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict

from champions_coach.regulation import Regulation, load_regulation_by_id

CONFIG_FILENAME = "config.toml"


class ConfigError(ValueError):
    """`config.toml` no existe o no se puede interpretar."""


class DataPaths(BaseModel):
    model_config = ConfigDict(frozen=True)

    sqlite: str = "data/champions.sqlite"


class AgentConfig(BaseModel):
    """Qué modelo usa el agente (RF-10).

    Cambiar de modelo es cambiar esto, no código. El día que se quiera una API
    en vez de Ollama, lo que cambia es la clase de backend que se instancia,
    no el bucle.
    """

    model_config = ConfigDict(frozen=True)

    backend: str = "ollama"
    model: str = "qwen3:8b"
    host: str = "http://localhost:11434"
    timeout: float = 120.0
    think: bool | None = False
    """Razonamiento en voz alta. `False` por rendimiento: ver `agent/ollama.py`."""

    max_iterations: int = 8
    max_json_retries: int = 3


class Config(BaseModel):
    """Contenido de `config.toml`, con las rutas ya resueltas."""

    model_config = ConfigDict(frozen=True)

    regulation: str = "M-C"
    regulations_dir: str = "regulations"

    roster_source: Literal["deltas", "showdown"] = "deltas"
    """De dónde sale **quién es legal**.

    `deltas` es la cadena de `pokemon-champions-data`, que es exacta pero
    llega tarde: publica el delta de una regulación días después de que
    entre en vigor. `showdown` lo saca del mod `champions` de Pokémon
    Showdown, que está al día desde el primer día. Las stats, los objetos y
    las habilidades salen del master en los dos casos.
    """

    data: DataPaths = DataPaths()
    agent: AgentConfig = AgentConfig()

    root: Path = Path()
    """Carpeta desde la que se resuelven las rutas relativas."""

    @property
    def regulations_path(self) -> Path:
        return self.root / self.regulations_dir

    @property
    def sqlite_path(self) -> Path:
        return self.root / self.data.sqlite

    def active_regulation(self) -> Regulation:
        """Carga la regulación que dice `config.toml`."""
        return load_regulation_by_id(self.regulation, self.regulations_path)


def load_config(path: Path | None = None) -> Config:
    """Lee `config.toml`. Sin argumento, el del directorio actual."""
    ruta = path or Path(CONFIG_FILENAME)
    try:
        datos = tomllib.loads(ruta.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"no existe {ruta}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"el TOML de {ruta.name} no es válido: {exc}") from exc
    datos["root"] = ruta.parent
    try:
        return Config.model_validate(datos)
    except ValueError as exc:
        raise ConfigError(f"{ruta.name}: {exc}") from exc
