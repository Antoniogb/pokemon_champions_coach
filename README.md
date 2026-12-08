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

- **Contra uno**: quién mueve antes, y las dos direcciones del daño a la vez
  —lo que le haces y lo que te hace— porque en dobles una sin la otra no se
  lee. El rival sale con su set
  más jugado, y si quieres otro lo editas ahí mismo (objeto, habilidad,
  naturaleza, SP y movimientos).
- **Contra el meta**: un ataque tuyo contra los doce más jugados de golpe,
  con barra y porcentaje. Es la pregunta de verdad al montar equipo: no
  "cuánto le hago a este" sino "a cuántos los tumbo con esto".

El panel dice siempre con qué set ha calculado y qué no está modelado.

Debajo del equipo hay **seis pestañas**: Editor, Daño, Guía, Team preview,
Velocidades e Informes. Son herramientas distintas sobre el mismo equipo y
solo se pinta la que miras, así que no hay que bajar media página para
encontrar nada. Pulsar un Pokémon del equipo te lleva al editor.

La **guía** dice cómo se usa el equipo. Uno por uno: a qué puedes meterlo, qué
le entra (con el x4 pegado al tipo, que no es lo mismo), a qué pega fuerte con
los ataques que lleva puestos y de qué roles va. Y **de dos en dos**, que es
como se juega en dobles: qué debilidades del otro tapa cada uno, cuáles
comparten —lo que hunde una pareja— y cuánto se juegan juntos de verdad según
los datos de uso. Sabe de tipos, de Velocidad y de roles; **no sabe de
secuencias**: el plan lo pones tú.

En el **team preview** pones los seis del rival una vez y preguntas tres
cosas, en sus propias sub-pestañas:

- **Rejilla** · cuáles cuatro llevar, con la rejilla entera de los seis
  contra los seis (verde si ganas el cruce, rojo si lo pierdes) y el detalle
  de cada casilla al pasar el ratón. Encima, **por dónde salir**: las parejas
  de salida ordenadas por lo que cubren menos lo que las hunde.
- **Daño** · un ataque tuyo contra los seis suyos, o con qué te pega más
  fuerte cada uno de ellos. Es la misma tabla del modo meta, pero contra su
  equipo: aquí ya sabes a quién te enfrentas.
- **Velocidades** · tu equipo y sus seis en la misma lista, con Viento Afín,
  parálisis, subidas y Espacio Raro.

Cuenta golpes y Velocidad: **no simula el combate**, así que sirve para
descartar lo que no funciona, no para decidir por ti.

La **tabla de velocidades**: tu equipo y el meta en la misma lista
—no en dos— porque la pregunta es a quién le ganas y por cuánto. Con Viento
Afín, Pañuelo, parálisis, subidas y Espacio Raro, y los empates marcados,
que un empate es una moneda al aire.

Escucha solo en local: es de un usuario y no tiene login. Las imágenes vienen
de Showdown; sin red, se ven los nombres.

### En el móvil, sin servidor

La página es una PWA: se instala en la pantalla de inicio y se abre como una
app —icono, pantalla completa, sin barra de direcciones—, igual en Android
que en iPhone y iPad. Y no necesita backend: **Python entero corre dentro del
navegador**.

```bash
uv run python -m champions_coach build-static
```

Eso deja en `dist/` un sitio de ficheros sueltos, unos 9 MB, que se sube a
cualquier alojamiento estático. Hay un workflow en `.github/workflows` que lo
publica en GitHub Pages; solo hay que poner "Source: GitHub Actions" una vez
en los ajustes del repo. Para probarlo en local:

```bash
python -m http.server 8000 --directory dist
```

Lo que **no** hay es una segunda implementación. La página estática carga
`api.py` en Pyodide y le habla ASGI directamente (`web/navegador.py`), así
que el cálculo es el mismo código que sirve uvicorn. Lo único que cambia es
el cable: `static/estatico.js` intercepta los `fetch("/api/...")` de
`app.js` y se los pasa a la app montada en el navegador. `app.js` no sabe en
cuál de los dos mundos está.

Por eso los endpoints son `async def`. En Pyodide no hay hilos, y un endpoint
`def` normal Starlette lo manda a uno. Está explicado en `api.py`.

La versión de Pyodide va fijada en `estatico.js`. La rama 314 todavía no trae
los paquetes —se cae al cargar `sqlite3`—, así que hasta que los tenga, ahí no
se toca.

La primera carga baja unos 20 MB de Python y tarda unos segundos; el service
worker lo guarda y a partir de ahí abre sin red. El modo sin conexión **solo
se activa en HTTPS o en localhost**: abriendo por IP el navegador no deja
registrar un service worker. La caché nunca se adelanta a la red para el
código de la página, y los sprites, que no cambian, sí se guardan.

Los iconos salen de `static/icon.svg`.

#### Actualizar los datos

Los datos del sitio publicado son los que tenía el repo de datos el día del
despliegue. El workflow vuelve a hacer `pull` cada lunes, así que las
estadísticas de uso y los deltas nuevos entran solos; también se puede
lanzar a mano desde el móvil, en Actions → *Publicar en Pages* → *Run
workflow*.

El botón **Actualizar datos** de la cabecera hace lo otro: tira lo que el
service worker tiene guardado —el esqueleto y los 8,6 MB de código y BD— y
recarga. No vuelve a bajar Python, que son 20 MB y no cambian al desplegar.
No lanza el despliegue: eso pediría un token, y en un sitio público el token
sería público.

La cabecera avisa cuando la regulación de `config.toml` ya no está vigente
(`valid_until`). Quien lo decide es `/api/health`, no la página: la
comparación de fechas vive solo en `regulation.expired_on`.

Una regulación nueva no es una actualización de datos: hay que copiar
`regulations/M-C.toml` con el id nuevo, ponerle `previous` y cambiar
`regulation` en `config.toml`. Tres líneas, ningún código (RNF-05).

Lo que resuelve `previous` es el desfase: una regulación entra en vigor en
el juego antes de que `vbbjandrade/pokemon-champions-data` publique su
delta, y de ahí sale el roster. Durante esos días `pull` construye con el
roster de la anterior en vez de fallar —fallar dejaría el sitio sin
desplegar, y en silencio— y lo deja escrito en la tabla `meta` de la BD.
`/api/health` lo compara con la regulación de `config.toml` y la cabecera
lo dice: *"Regulación M-D · roster todavía de M-C"*. El día que publiquen
el delta, el rebuild de los lunes lo coge solo y la coletilla desaparece
sin que haya que tocar nada.

### Con servidor, en el PC

```bash
uv run python -m champions_coach web --host 0.0.0.0
```

Es lo cómodo para desarrollar: no hay que reconstruir nada y los estáticos se
leen del disco en cada petición.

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

- **Movimientos, habilidades, objetos, learnsets y stats**:
  [pokemon-champions-data](https://github.com/vbbjandrade/pokemon-champions-data)
  ([original](https://github.com/otterlyclueless/pokemon-champions-data)), bajo
  [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Su `LICENSE` empieza
  literalmente por "Creative Commons Attribution 4.0 International"; el detector
  de GitHub dice `NOASSERTION`, que es cosa suya, no del repositorio. CC BY pide
  citar al autor **al distribuir**, y este proyecto distribuye: la página de
  GitHub Pages sirve una BD construida con esos datos. Por eso la atribución
  está en el pie de la página, no solo aquí.
- **Qué es legal en cada regulación**: el mod `champions` de
  [Pokémon Showdown](https://github.com/smogon/pokemon-showdown) (MIT). De ahí
  salen el roster y los objetos prohibidos de cada formato.
- **Estadísticas de uso**: [estadísticas de Smogon](https://www.smogon.com/stats/).
  El formato se deriva de la regulación activa, no está escrito a mano.
- **Sprites**: los sirve `play.pokemonshowdown.com`; no se copian aquí.

Proyecto personal sin ánimo de lucro, sin relación con Nintendo, Game Freak ni
The Pokémon Company.

La base de datos generada **no se versiona**: se regenera con un comando.
