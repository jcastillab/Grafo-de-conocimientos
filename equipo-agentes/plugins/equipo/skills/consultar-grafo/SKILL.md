---
name: consultar-grafo
description: Recupera conocimiento de todos los repositorios indexados (código, docs, tablas de BD) con citas. Úsalo cuando pregunten "dónde está…", "cómo funciona…", "qué tabla/función…" sobre cualquier proyecto de la carpeta base, antes de usar Glob/Grep a ciegas.
---

Requisito: el índice existe (`grafo estado`). Si no, ejecuta `grafo actualizar`.
`grafo` = `python <repo-grafo>/tools/grafo.py` (también `grafo.cmd` / `grafo.sh`).

| Necesidad | Comando |
|---|---|
| Fragmentos relevantes con cita | `grafo buscar "consulta" [-k 8] [--repo R] [--tipo codigo/doc/bd]` |
| Contexto listo para razonar | `grafo contexto "consulta" [--max-chars 6000]` |
| Dónde se define algo | `grafo simbolo nombre` |
| Tablas y columnas | `grafo esquema [tabla]` |
| Qué repos hay | `grafo repos` |

Reglas:

1. Redacta la consulta con términos del dominio y de los identificadores (el
   índice separa `snake_case` y `camelCase`). Si falla, reformula; no te rindas
   tras una sola búsqueda.
2. Toda afirmación debe citar `repo/ruta:línea` y haberse verificado leyendo ese
   archivo; el índice puede ir por detrás del disco.
3. Si el resultado indica "contenido idéntico también en…", hay copias: nombra
   la canónica y avisa del resto.
4. Si falta un repositorio reciente, `grafo actualizar` lo detecta solo (no hay
   que registrarlo).
