---
name: actualizar-grafo
description: Actualiza con un solo comando el índice, el reporte de problemas y la visualización del grafo de todos los repositorios de la carpeta base. Úsalo cuando pidan generar, regenerar o actualizar el grafo.
---

1. Ejecuta `grafo actualizar` (= `python tools/grafo.py actualizar` en el
   repositorio del grafo). Es incremental: solo reprocesa archivos nuevos o
   modificados y detecta por sí solo repos nuevos o eliminados. `--forzar`
   reindexa todo; `--repo R` limita a uno.
2. La carpeta base es `..` respecto al repo del grafo (`grafo.config.json`). Si
   está en otro sitio: `grafo actualizar --base "<ruta>"` (se recuerda en
   `.grafo/local.json`). Si no puedes identificarla con certeza, pregunta.
3. Resultados en `.grafo/`: `indice.sqlite` (RAG), `reporte.md` y
   `reporte.json` (duplicados y errores), `grafo.html` (visualización;
   relaciones solo con evidencia verificable: archivos o BD idénticos).
4. Informa repos, archivos y símbolos indexados, errores y avisos, y la ruta del
   HTML. No inventes relaciones ni cites repos que no estén en la base.
