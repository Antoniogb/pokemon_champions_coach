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

Escucha solo en local: es de un usuario y no tiene login. Las imágenes vienen
de Showdown; sin red, se ven los nombres.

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
uv run pytest
```

```bash
uv run ruff check . && uv run ruff format --check .
```

```bash
uv run python -m mypy
```

> En Windows, `mypy.exe` puede estar bloqueado por el Control de aplicaciones
> (error 4551). Invocándolo como módulo funciona, que es como está arriba.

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
