---
name: iniciar-grafo
description: Inscribe el proyecto actual en el grafo de conocimiento IDEA - crea .claude/grafo/ con la bitácora (fuera de git) y agrega las 3 líneas al CLAUDE.md. Una sola vez por proyecto. Úsalo cuando el usuario pida "iniciar la bitácora/el grafo" de un proyecto, o cuando el CLAUDE.md lo indique y la carpeta no exista.
argument-hint: [carpeta del proyecto; por defecto la actual]
---

Herramienta: `scripts/grafo_cli.py` del plugin `equipo` (desde esta skill: `../../scripts/grafo_cli.py`).
Solo usa la biblioteca estándar: sirve el Python del proyecto o `py -I`.
Proyecto: `$ARGUMENTS` (si no se indicó, la carpeta de trabajo actual; confírmala si parece
una carpeta que contiene varios proyectos).

1. **Estado.** `py -I <cli> estado --proyecto <carpeta>`. Dice si el proyecto ya participa y si el
   repo central del grafo está configurado.
2. **Repo del grafo.** Si dice `NO configurado`, pregunta al usuario dónde tiene el clon del repo
   del grafo (la carpeta con `tools/grafo.py`). Con su aprobación, guárdalo:
   `py -I <cli> configurar --repo "<ruta>"`. (Escribe `~/.grafo-home`, el mismo archivo que usa
   `setup.ps1` y el hook de sesión; alternativa: variable de entorno `GRAFO_HOME`.)
3. **Simulación.** `py -I <cli> iniciar --proyecto <carpeta> --simular`. Muéstrale al usuario la
   lista de lo que se va a crear y pide su OK. No escribas nada antes.
4. **Crear.** Repite sin `--simular`. Crea `.claude/grafo/` (con su propio `.gitignore`, así que
   nunca entra a git), `bitacora.md`, `proyecto.json` y agrega las líneas de
   `CLAUDE.snippet.md` al `CLAUDE.md` del proyecto, salvo que un `CLAUDE.md` superior ya las tenga.
5. **Cierre.** Confirma con `estado`. Explica en tres líneas: el hook anota solo (si el plugin
   tiene los hooks activos), `/bitacora` agrega lo reutilizable y las decisiones, `/publicar-grafo`
   lo manda al repo central por rama y PR. Si `estado` no muestra actividad del hook después de
   editar archivos, dile que el hook no está activo y remítelo al README del plugin.
