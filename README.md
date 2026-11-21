# pokemon_champions_coach

Agente de IA que analiza y mejora equipos competitivos de **Pokémon Champions**
(VGC dobles). Proyecto personal, y de paso un ejercicio para entender cómo
funciona un agente por dentro: el bucle está escrito a mano, sin framework.

> **Principio rector:** el código calcula, el LLM razona y explica.
> El modelo no inventa cifras — las pide a una herramienta.

El diseño y los requisitos están en la bóveda de Obsidian, en `../obsidian`:
`teambuilder-agente-diseno` y `teambuilder-requisitos`.

---

## Puesta en marcha

Hace falta [uv](https://docs.astral.sh/uv/). Lo demás lo gestiona él.

```bash
uv sync
```

### 1. Generar la base de datos

Todo lo que sale a internet pasa por aquí. En ejecución, el agente **solo lee
la SQLite**.

```bash
uv run python -m champions_coach.ingest.pull
```

Descarga el roster de Champions y las estadísticas de uso, resuelve la
regulación activa, construye una BD nueva, le pasa unos *sanity checks* y solo
entonces sustituye la anterior. Si algo falla, la BD que tenías sigue intacta.

Para la regulación M-C deja unas 345 especies, 510 movimientos y un snapshot de
uso de ~1,6 millones de combates, en unos 9 MB.

```bash
uv run python -m champions_coach.ingest.pull --no-usage   # solo el roster
```

### 2. Un modelo local

```bash
ollama pull qwen3:8b
```

### 3. Usarlo

Analizar un equipo, sin modelo de por medio (instantáneo):

```bash
uv run python -m champions_coach analyze examples/equipo-meta.txt
```

La interfaz web (lo más cómodo para iterar):

```bash
uv run python -m champions_coach web
```

Abre <http://127.0.0.1:8000>. Puedes montar el equipo ahí mismo —seis huecos
con sprite, y el editor solo te deja elegir movimientos que esa especie
aprende— o importar un paste. El análisis se recalcula al tocar cualquier cosa.

Cada hueco trae su **panel de daño**, con dos vistas:

- **Contra uno**: las dos direcciones a la vez —lo que le haces y lo que te
  hace— porque en dobles una sin la otra no se lee. El rival sale con su set
  más jugado, y si quieres otro lo editas ahí mismo (objeto, habilidad,
  naturaleza, SP y movimientos).
- **Contra el meta**: un ataque tuyo contra los doce más jugados de golpe,
  con barra y porcentaje. Es la pregunta de verdad al montar equipo: no
  "cuánto le hago a este" sino "a cuántos los tumbo con esto".

El panel dice siempre con qué set ha calculado y qué no está modelado.

Escucha solo en local: es de un usuario y no tiene login. Las imágenes vienen
de Showdown; sin red, se ven los nombres.

Cuánto daño hace un golpe (RF-18):

```bash
uv run python -m champions_coach calc garchomp@lifeorb earthquake incineroar
```

```
Garchomp Earthquake contra Incineroar: 151-179 (88.8 - 105.2 %) - lo tumba de un golpe el 31.2 % de las veces
  cuenta con: pega a varios x0.75, STAB x1.5, eficacia x2, Vida Esfera x1.3
```

El atacante y el defensor se escriben `especie@objeto:naturaleza`, y lo que
no digas va por defecto (sin SP, naturaleza neutra, la primera habilidad).
Admite `--clima`, `--pantalla`, `--critico` e `--individual`; sin eso calcula
en **dobles**, que es lo que se juega.

Dice siempre dos cosas: con qué ha contado y **qué objeto o habilidad podría
estar cambiando el número sin estar modelado**. Un número a secas no sirve si
no sabes qué se ha dejado fuera.

Conversar sobre un equipo:

```bash
uv run python -m champions_coach chat examples/equipo-meta.txt
```

Dentro: `/informe` recalcula, `/equipo` enseña el equipo, `/aplicar` aplica el
cambio pendiente. Y en lenguaje normal: *¿y si cambio el miembro 1 por
Pelipper?* lo comprueba sin aplicarlo, *aplícalo* pide confirmación, y
*explícame por qué* responde sin usar herramientas.

Una pregunta suelta:

```bash
uv run python -m champions_coach ask "¿qué objetos se le ven a Sneasler?" --verbose
```

Con `--verbose` se ve qué herramientas ha usado el modelo y con qué argumentos.

---

## Qué hay hecho

| Pieza | Qué hace |
|---|---|
| `paste.py` | Importa y exporta equipos en formato Showdown |
| `sp.py` | Stat Points ↔ EVs y stats finales a nivel 50 |
| `legality.py` | Legalidad en la regulación activa |
| `reports/types.py` | Debilidades, resistencias y cobertura ofensiva |
| `reports/roles.py` | Roles cubiertos y huecos |
| `reports/meta.py` | Encaje con el meta y amenazas sin respuesta |
| `ingest/` | La ingesta de datos |
| `agent/` | El bucle del agente |
| `web/` | La API y la página que la pinta |
| `verify.py` | Comprueba que el modelo no se ha inventado nada |

Falta el consejero (las herramientas que proponen cambios), el modo
conversacional y el servicio de cálculo de daño.

---

## Desarrollo

```bash
uv run python -m pytest
```

```bash
uv run ruff check . && uv run ruff format --check .
```

```bash
uv run python -m mypy
```

### Windows: las herramientas se invocan como módulo a propósito

Con **Smart App Control** encendido, Windows bloquea los ejecutables sin
firmar y da un `os error 4551` que no explica nada. En el entorno del
proyecto no están firmados ni `mypy.exe` ni `pytest.exe`, que son lanzadores
que genera el instalador; `python.exe` y `ruff.exe` sí. Por eso todo lo que
se puede se llama con `python -m`: así no se lanza ningún `.exe` intermedio.

> [!warning] El Python que descarga `uv` tampoco está firmado
> Si el entorno se crea con `uv venv`, su `python.exe` es un *trampolín* de
> uv de 46 KB sin firmar, y Smart App Control acaba bloqueándolo: deja de
> arrancar el proyecto entero, no solo las herramientas. Pasó el 20-11-2026.
>
> La salida es crear el entorno con el `venv` de la biblioteca estándar de un
> Python firmado (el instalador de python.org lo está, por la Python Software
> Foundation), porque entonces el `python.exe` de dentro es una **copia** del
> de verdad y hereda su firma:
>
> ```bash
> winget install --id Python.Python.3.12 --exact --scope user
> "$LOCALAPPDATA/Programs/Python/Python312/python.exe" -m venv .venv
> .venv/Scripts/python.exe -m pip install -e . pytest ruff mypy httpx
> ```
>
> Después, `uv run` sigue funcionando: reutiliza ese entorno y no lo
> reconstruye. Comprobar con `Get-AuthenticodeSignature .venv/Scripts/python.exe`,
> que tiene que decir `Valid`.

Los tests de `tests/test_real_db.py` se saltan si no hay BD. Cuando la hay,
cotejan contra los datos reales las cosas que están escritas a mano: la tabla
de tipos, el vocabulario de roles y la lista de habilidades defensivas. **Al
cambiar de regulación, son los que avisan de lo que ha dejado de existir.**

---

## Configuración

`config.toml` define la regulación activa, las rutas y el modelo. Cambiar de
regulación es añadir un fichero en `regulations/` y tocar una línea; cambiar de
modelo es tocar la sección `[agent]`. Ninguna de las dos cosas toca código.

---

## Datos y atribución

- **Roster, movimientos, habilidades, objetos y learnsets**:
  [pokemon-champions-data](https://github.com/vbbjandrade/pokemon-champions-data)
  ([original](https://github.com/otterlyclueless/pokemon-champions-data)).
  ⚠️ El repositorio declara `NOASSERTION` en GitHub, **no** CC BY 4.0. Para uso
  personal no cambia nada; antes de publicar algo con estos datos, hay que leer
  su `LICENSE`.
- **Estadísticas de uso**: [estadísticas de Smogon](https://www.smogon.com/stats/),
  formato `gen9championsvgc2026regmc`. Ficheros estáticos y públicos.

La base de datos generada **no se versiona**: se regenera con un comando.
