"""Ingesta de datos (RF-09).

Esto es lo **único** que sale a internet. El agente, en ejecución, solo lee la
SQLite que genera este paquete (RNF-07).

El flujo es `pull.py`: descargar → resolver la regulación → construir una BD
nueva aparte → pasarle los *sanity checks* → y solo entonces sustituir la BD
buena. Si algo falla por el camino, la BD anterior se queda como estaba.
"""
