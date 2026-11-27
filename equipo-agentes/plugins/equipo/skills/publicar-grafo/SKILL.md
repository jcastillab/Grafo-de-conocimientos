---
name: publicar-grafo
description: Convierte la bitácora del proyecto en un aporte al grafo de conocimiento del área - crea una rama y un commit en el repo central, la sube y deja listo el Pull Request para revisión. Solo cuando el usuario lo pide.
disable-model-invocation: true
---

Herramienta: `../../scripts/grafo_cli.py` (desde esta skill). Se llama con `py -I <cli> ...`.

Esta skill sube una rama a un repo compartido: **no hagas el paso 4 sin un sí explícito del usuario**.

1. **Estado.** `py -I <cli> estado`. Debe decir que el proyecto participa y que el repo central
   está configurado (si no: `/iniciar-grafo` o `configurar --repo <ruta>`).
2. **Borrador.** `py -I <cli> preparar`. Escribe `.claude/grafo/borrador-aporte.md`.
   - Código 1: no hay nada que publicar; dilo y termina.
   - Código 2: hay posibles secretos o datos sensibles. Muéstrale las líneas señaladas, ofrece
     corregir la bitácora y repite `preparar`. No avances mientras haya hallazgos.
3. **Revisión.** Lee el borrador y resúmeselo al usuario (reutilizables, decisiones, advertencias,
   archivos tocados). Si algo está mal o sobra, edita `.claude/grafo/bitacora.md` y repite `preparar`.
4. **Confirmación y publicación.** Pregunta: *"¿Creo la rama `grafo/<proyecto>/...` en el repo
   central, hago commit y la subo a origin?"*. Solo con un sí:
   `py -I <cli> publicar --confirmar` (agrega `--pr` si el usuario quiere que se abra el PR y `gh`
   está instalado; si no, la CLI imprime el enlace para abrirlo en GitHub).
5. **Cierre.** Informa la rama, el archivo creado (`grafos/<slug>/bitacora/...`) y el enlace del PR.
   Recuerda que un curador revisa y fusiona: **nunca fusiones tú el PR**. Si el push falló (suele
   ser falta de permisos de escritura en el repo), explica el motivo; la bitácora no se archiva
   hasta que la subida funcione, así que se puede reintentar.
