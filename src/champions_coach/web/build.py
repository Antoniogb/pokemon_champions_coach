"""Construye la versión sin servidor: una carpeta de ficheros sueltos.

Lo que sale de aquí se sube tal cual a cualquier alojamiento estático
—GitHub Pages, por ejemplo— y funciona sin backend: Python entero corre en
el navegador, con el mismo `api.py` que levanta uvicorn.

No hay transpilado ni empaquetado de JavaScript. Se copian los ficheros, se
mete el paquete en un zip y se arreglan las rutas absolutas, que es lo único
que cambia cuando el sitio no cuelga de la raíz del dominio.
"""

from __future__ import annotations

import shutil
import zipfile
from datetime import UTC, datetime
from pathlib import Path

from champions_coach.config import Config

ESTATICOS = Path(__file__).parent / "static"

# Lo que no tiene sentido llevarse al navegador: `agent` habla con Ollama e
# `ingest` sale a internet, y ninguna de las dos cosas pasa en el móvil.
FUERA = {"agent", "ingest"}

COPIAR = {".py", ".json"}
"""Del paquete solo viaja el código. Los estáticos van por su lado."""


def _paquete(destino: Path, raiz: Path, config: Config) -> int:
    """El código y la configuración, en un zip que Pyodide descomprime."""
    fuente = Path(__file__).resolve().parents[1]
    with zipfile.ZipFile(destino, "w", zipfile.ZIP_DEFLATED) as zf:
        contados = 0
        for ruta in fuente.rglob("*"):
            relativa = ruta.relative_to(fuente.parent)
            if not ruta.is_file() or ruta.suffix not in COPIAR:
                continue
            if "__pycache__" in relativa.parts or relativa.parts[1] in FUERA:
                continue
            zf.write(ruta, "paquete/" + relativa.as_posix())
            contados += 1
        # `load_config` lee esto del disco, así que tiene que estar ahí.
        zf.write(raiz / "config.toml", "datos/config.toml")
        for regulacion in (raiz / config.regulations_dir).glob("*.toml"):
            zf.write(regulacion, f"datos/{config.regulations_dir}/{regulacion.name}")
    return contados


def _sin_raiz(texto: str) -> str:
    """`/static/app.css` -> `static/app.css`.

    En un servidor propio la raíz es la raíz. En GitHub Pages el sitio cuelga
    de `/nombre-del-repo/`, y cualquier ruta que empiece por `/` se va al
    dominio entero y da 404. Con rutas relativas da igual dónde se suba.
    """
    return texto.replace('"/static/', '"static/').replace('"/sw.js"', '"sw.js"')


def _manifiesto(texto: str) -> str:
    """Las rutas del manifest son relativas **al manifest**, no a la página.

    Esta es la trampa del fichero y cuesta verla, porque las dos cosas se
    llaman "ruta relativa" y no son la misma: `index.html` está en la raíz
    del sitio y `manifest.json` cuelga de `static/`, así que lo que vale
    para uno no vale para el otro.

    Pasándole `_sin_raiz` como al HTML, que es lo que se hacía antes, salía
    esto en GitHub Pages:

    * `start_url: "./"` -> `<sitio>/static/`, que es un 404.
    * `"static/icon-192.png"` -> `<sitio>/static/static/icon-192.png`, otro.

    Y el icono roto no es un detalle estético: Chrome pide un icono que
    cargue de verdad para ofrecer "Instalar aplicación", así que el efecto
    visible era que en Android no salía la opción de instalar.
    """
    return (
        # El manifest ya vive en `static/`: los iconos son hermanos suyos.
        texto.replace('"/static/', '"')
        .replace('"start_url": "/"', '"start_url": "../"')
        .replace('"scope": "/"', '"scope": "../"')
    )


def construir(raiz: Path, config: Config, destino: Path) -> Path:
    """Deja en `destino` el sitio entero. Devuelve la carpeta."""
    if destino.exists():
        shutil.rmtree(destino)
    destino.mkdir(parents=True)

    shutil.copytree(ESTATICOS, destino / "static")

    # El HTML, con las rutas arregladas y el cable cambiado.
    html = _sin_raiz((ESTATICOS / "index.html").read_text(encoding="utf-8"))
    html = html.replace(
        '<script src="static/combo.js"></script>',
        '<script src="static/estatico.js"></script>\n'
        '<script src="static/combo.js"></script>',
    )
    (destino / "index.html").write_text(html, encoding="utf-8")
    (destino / "static" / "index.html").unlink()

    # El manifest también lleva rutas absolutas, pero con otra regla: ver
    # `_manifiesto`.
    manifiesto = _manifiesto((ESTATICOS / "manifest.json").read_text(encoding="utf-8"))
    (destino / "static" / "manifest.json").write_text(manifiesto, encoding="utf-8")

    # El service worker, con una versión nueva para que la caché anterior
    # no se quede pegada al desplegar.
    sello = datetime.now(UTC).strftime("%Y%m%d%H%M")
    sw = (ESTATICOS / "sw.js").read_text(encoding="utf-8")
    sw = sw.replace('const VERSION = "v1";', f'const VERSION = "{sello}";')
    sw = sw.replace('const SIN_SERVIDOR = false;', 'const SIN_SERVIDOR = true;')
    (destino / "sw.js").write_text(_sin_raiz(sw), encoding="utf-8")
    (destino / "static" / "sw.js").unlink()

    modulos = _paquete(destino / "app.zip", raiz, config)
    shutil.copy(config.sqlite_path, destino / "champions.sqlite")

    # GitHub Pages se salta las carpetas que empiezan por guion bajo y mete
    # Jekyll de por medio. Esto lo apaga.
    (destino / ".nojekyll").write_text("", encoding="utf-8")

    _resumen(destino, modulos)
    return destino


def _resumen(destino: Path, modulos: int) -> None:
    total = sum(f.stat().st_size for f in destino.rglob("*") if f.is_file())
    print(f"{destino}")
    print(f"  {modulos} módulos de Python en app.zip")
    for nombre in ("app.zip", "champions.sqlite"):
        print(f"  {nombre}: {(destino / nombre).stat().st_size / 1048576:.1f} MB")
    print(f"  total: {total / 1048576:.1f} MB")
