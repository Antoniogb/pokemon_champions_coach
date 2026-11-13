"""El agente: bucle a mano, sin framework. RF-10.

El objetivo no es solo que funcione, es **entender qué hace un framework por
debajo** (RNF-13). Son cuatro piezas:

* `backend.py` — el contrato con el modelo.
* `tools.py` — herramientas tipadas con Pydantic, y su esquema para el LLM.
* `loop.py` — el bucle: pedir, ejecutar, devolver, repetir, con límites.
* `ollama.py` — el backend de verdad, contra un modelo local.
"""
