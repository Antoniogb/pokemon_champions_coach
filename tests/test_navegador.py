"""El puente ASGI que usa la versión sin servidor.

Lo que se prueba aquí no es el cálculo —de eso ya hay tests— sino que
hablarle a la app a mano dé exactamente lo mismo que hablarle por HTTP. Si
esto se rompe, la versión del móvil se rompe en silencio.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from champions_coach.config import load_config
from champions_coach.web.navegador import Navegador

RAIZ = Path(__file__).resolve().parents[1]
DB = RAIZ / "data" / "champions.sqlite"

pytestmark = pytest.mark.skipif(
    not DB.is_file(), reason="no hay BD: genérala con `python -m champions_coach.ingest.pull`"
)


@pytest.fixture
def navegador() -> Navegador:
    return Navegador(RAIZ / "config.toml")


@pytest.mark.anyio
async def test_health(navegador: Navegador) -> None:
    estado, datos = await navegador.pedir_json("GET", "/api/health")
    assert estado == 200
    assert datos["regulation"] == load_config(RAIZ / "config.toml").regulation
    assert datos["species"] > 300


@pytest.mark.anyio
async def test_dex(navegador: Navegador) -> None:
    estado, datos = await navegador.pedir_json("GET", "/api/dex")
    assert estado == 200
    assert len(datos["species"]) > 300


@pytest.mark.anyio
async def test_post_con_cuerpo(navegador: Navegador) -> None:
    paste = "Garchomp @ Life Orb\nAbility: Rough Skin\nEVs: 4 HP\n- Earthquake\n"
    estado, datos = await navegador.pedir_json(
        "POST", "/api/analyze", json.dumps({"paste": paste})
    )
    assert estado == 200
    assert datos["team"]["members"][0]["species"] == "garchomp"


@pytest.mark.anyio
async def test_un_paste_roto_sigue_siendo_422(navegador: Navegador) -> None:
    """Los errores tienen que llegar igual que por HTTP, no como excepción."""
    estado, datos = await navegador.pedir_json(
        "POST", "/api/analyze", json.dumps({"paste": "Garchomp\nEVs: 252 Fue"})
    )
    assert estado == 422
    # Y con el detalle entero: la página pinta la línea del fallo.
    assert datos["detail"]["linea"] == 2


@pytest.mark.anyio
async def test_una_ruta_que_no_existe_es_404(navegador: Navegador) -> None:
    estado, _ = await navegador.pedir("GET", "/api/no-existe")
    assert estado == 404
