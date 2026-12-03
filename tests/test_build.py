"""Tests del build sin servidor (`web/build.py`).

Lo que se prueba aquí son las reescrituras de rutas, que es donde está el
fallo fácil: en GitHub Pages el sitio cuelga de `/nombre-del-repo/` y
cualquier ruta absoluta se va al dominio entero. Y el manifest tiene además
su propia regla, porque sus rutas se resuelven contra él y no contra la
página.
"""

from __future__ import annotations

import json
from urllib.parse import urljoin

from champions_coach.web.build import ESTATICOS, _manifiesto, _sin_raiz

SITIO = "https://ejemplo.github.io/repo/"
"""Un sitio que cuelga de un subdirectorio, que es el caso que rompe."""


def test_sin_raiz_deja_las_rutas_relativas_a_la_pagina() -> None:
    html = '<link href="/static/app.css"><script src="/sw.js"></script>'
    arreglado = _sin_raiz(html)
    assert '"static/app.css"' in arreglado
    assert '"sw.js"' in arreglado
    assert "/static/" not in arreglado


def test_el_manifest_apunta_a_la_raiz_del_sitio_y_no_a_static() -> None:
    """`start_url` y `scope` se resuelven contra el manifest, que está en
    `static/`. Con `./` apuntaban a `<sitio>/static/`, que es un 404."""
    datos = json.loads(_manifiesto(_fuente()))
    manifest_url = urljoin(SITIO, "static/manifest.json")

    assert urljoin(manifest_url, datos["start_url"]) == SITIO
    assert urljoin(manifest_url, datos["scope"]) == SITIO


def test_los_iconos_del_manifest_caen_donde_estan() -> None:
    """Un icono roto no es estético: sin él Chrome no ofrece instalar."""
    datos = json.loads(_manifiesto(_fuente()))
    manifest_url = urljoin(SITIO, "static/manifest.json")

    assert datos["icons"], "el manifest se ha quedado sin iconos"
    for icono in datos["icons"]:
        resuelto = urljoin(manifest_url, icono["src"])
        assert resuelto.startswith(SITIO + "static/"), resuelto
        assert "static/static/" not in resuelto, resuelto


def _fuente() -> str:
    """El manifest de verdad, el del repo.

    A propósito, y no una copia inventada: si alguien le cambia una ruta,
    que lo cace esto y no el móvil.
    """
    return (ESTATICOS / "manifest.json").read_text(encoding="utf-8")
