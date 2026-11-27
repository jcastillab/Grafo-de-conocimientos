---
name: bitacora
description: Registra en la bitácora del proyecto (.claude/grafo/bitacora.md) lo relevante para el grafo de conocimiento del área - funciones reutilizables, decisiones y advertencias. Úsalo al terminar una tarea que creó algo que otros proyectos podrían reutilizar o tomó una decisión que otros deberían conocer, o cuando el usuario pida "anotar en la bitácora".
---

Herramienta: `../../scripts/grafo_cli.py` (desde esta skill). Se llama con `py -I <cli> nota ...`.

1. **Verifica** que el proyecto participa: `py -I <cli> estado`. Si dice que no, sugiere
   `/iniciar-grafo` y termina.
2. **Revisa** qué se hizo en la sesión (la conversación y `git diff --stat`). El hook ya anota
   archivos y funciones tocadas; tú aportas lo que el hook no puede saber: el *para qué*.
3. **Decide qué vale la pena**, con criterio estricto (como máximo 5 notas por llamada; si no hay
   nada que cumpla, no escribas nada):
   - `reutilizable`: función o clase **pública** que otro proyecto del área podría usar sin
     arrastrar rutas, datos ni configuración locales. Formato:
     `nombre(parámetros) -> retorno | archivo | qué hace en una frase; efectos (archivos, red, GPU)`.
   - `decisión`: qué se decidió y por qué, en una frase (ej. por qué se retiró un modelo).
   - `advertencia`: trampa, límite o supuesto que sorprendería a otra persona.
4. **Escribe** cada nota con
   `py -I <cli> nota reutilizable "haversine_km(lat1, lon1, lat2, lon2) -> float | app/services/distancia.py | distancia en km entre dos coordenadas; sin IO"`.
   El tipo es `reutilizable`, `decisión` o `advertencia`.
5. **Nunca** incluyas datos, filas de Excel, credenciales, tokens ni rutas a carpetas de clientes.
   Si la CLI rechaza una nota por parecer un secreto, reescríbela sin ese dato; no la fuerces.
6. **Cierra** en una línea: cuántas notas anotaste y de qué tipo. No publiques: eso lo decide la
   persona con `/publicar-grafo`.
