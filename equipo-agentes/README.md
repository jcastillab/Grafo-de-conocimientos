# Equipo de agentes — método portable e integración Claude Code

Este directorio separa el método general de las integraciones de plataforma.
Las instrucciones describen procedimientos; no contienen inventarios ni
supuestos sobre las carpetas de un usuario.

## Método portable

Lee [`FLUJO-PORTABLE.md`](FLUJO-PORTABLE.md) para aplicar el ciclo de trabajo
desde cualquier agente. En este repositorio, `../AGENTS.md` es el punto de
entrada para herramientas que reconocen ese formato. En otra herramienta,
indícale que lea ambos documentos y siga la plantilla de solicitud del flujo.

Los perfiles y skills bajo `plugins/equipo/` son guías procedimentales. Úsalos
solo cuando la tarea lo requiera y basa cualquier dato factual en el proyecto
seleccionado por la persona usuaria.

## Integración opcional: Claude Code

`plugins/equipo/` conserva los formatos propios de Claude Code: agentes, skills,
comandos y hooks. Esos mecanismos son opcionales; el método portable no depende
de que estén disponibles.

Para instalar el plugin en Claude Code:

Sustituye el marcador por la ruta local real de este directorio.

```powershell
claude plugin marketplace add <ruta-al-repositorio>\equipo-agentes
claude plugin install equipo@equipo-agentes
```

Reinicia Claude Code y comprueba que la interfaz muestre los agentes del plugin.

`plugins/equipo/hooks/hooks.json` activa un único hook `SessionStart`
(`grafo_sesion.py`): informa del RAG y refresca el índice en segundo plano; localiza
el repositorio con `GRAFO_HOME`, `~/.grafo-home` (lo escribe `setup.ps1`) o por
ruta relativa, y se silencia si la sesión ya está dentro del repo del grafo.

Los demás hooks (tests, formato y bitácora del grafo) siguen desactivados en `plugins/equipo/hooks/hooks.pendiente.json`.
Antes de activarlos, revisa qué ejecutan, confirma que están permitidos en el
entorno y sigue las instrucciones de esa configuración.

## Perfiles disponibles

| Perfil | Función procedimental |
|---|---|
| `escritor-tests` | Convierte criterios de aceptación en pruebas. |
| `documentador` | Documenta el comportamiento verificado del proyecto seleccionado. |
| `rigor-numerico-scout` | Audita modelos y optimizadores según evidencia del proyecto. |
| `project-scout` | Documenta una carpeta seleccionada sin importar datos externos. |
| `backend-fastapi`, `frontend-angular` | Implementan componentes según contratos y convenciones locales. |
| `auditor-seguridad` | Revisa riesgos de seguridad con evidencia. |
| `rag-explorador` | Responde preguntas sobre todos los repos con `grafo buscar` y citas verificadas. |
| `auditor-duplicados` | Triar y priorizar los duplicados/errores de `grafo verificar`. |

Los nombres son identificadores de la integración; cuando una plataforma no
permita registrar esos perfiles, el agente puede leer el archivo Markdown
correspondiente y seguirlo como una instrucción de rol.

## Bitácora del proyecto (opcional)

Cada proyecto puede llevar una bitácora local, `.claude/grafo/bitacora.md`, con lo que el
índice no sabe: para qué sirve lo reutilizable, qué se decidió y qué cuidado hay que tener.
El RAG (`grafo buscar`) responde *qué existe*; la bitácora aporta *para qué y con qué
cuidado*, y se comparte sin que cada persona tenga todos los repositorios. Al cerrar la
sesión se convierte en un aporte, `grafos/<proyecto>/bitacora/AAAA-MM-DD_HHMM_<autor>.md`,
en este repositorio, por rama y Pull Request.

| Comando | Para qué | Quién lo dispara |
|---|---|---|
| `/iniciar-grafo` | Una vez por proyecto: crea `.claude/grafo/` (fuera de git) y agrega 3 líneas al archivo de instrucciones del proyecto. | La persona. |
| `/bitacora` | Anota reutilizables, decisiones y advertencias. | El agente, guiado por esas 3 líneas; o la persona. |
| `/publicar-grafo` | Revisa secretos, crea rama + commit en este repositorio y la sube. Nunca fusiona. | Solo la persona. |

El hook `registrar_bitacora.py` (PostToolUse) anota solo, sin gastar tokens, qué archivos y
funciones tocó el agente. Solo escribe rutas y nombres, nunca contenido, y solo actúa en
proyectos que tienen `.claude/grafo/`. Está en `hooks.pendiente.json`; sin él todo funciona,
salvo que la sección "Actividad" de la bitácora queda vacía.

**Configuración.** Las herramientas localizan este repositorio igual que el hook de sesión:
`GRAFO_HOME`, `~/.grafo-home` (lo escribe `setup.ps1`, o
`python plugins/equipo/scripts/grafo_cli.py configurar --repo <ruta>`) o, con el plugin in
situ, por ruta relativa. Publicar necesita permiso de escritura en el remoto de este repositorio.

**Para empezar en otro equipo:** instalar el plugin (sección anterior), comprobar que
`GRAFO_HOME` o `~/.grafo-home` apuntan al clon, y ejecutar `/iniciar-grafo` en cada proyecto.
Opcional: pegar `plugins/equipo/skills/iniciar-grafo/CLAUDE.snippet.md` en el archivo de
instrucciones general de la carpeta que contiene los proyectos; así `/iniciar-grafo` no
repite las líneas en cada uno.

**Qué ejecuta** (para solicitar autorización, según `AUTORIZACION-SCRIPTS.md`; los hashes se
calculan sobre los archivos vigentes al pedirla):

| Archivo (bajo `plugins/equipo/`) | Qué hace | Cuándo corre | Red / escribe |
|---|---|---|---|
| `hooks/registrar_bitacora.py` | Anota archivo y nombres de funciones tocadas (usa `ast`; no ejecuta código). Siempre sale con código 0. | Hook PostToolUse, si se activa. | No / `.claude/grafo/` del proyecto |
| `scripts/grafo_lib.py` | Biblioteca: bitácora, detección de funciones, revisión de secretos, ayudas de git. | La importan el hook y la CLI. | No / nada por sí sola |
| `scripts/grafo_cli.py` | `iniciar`, `nota`, `preparar`, `publicar`, `configurar`, `estado`. Solo `publicar --confirmar` usa la red (`git fetch` y `git push` de una rama nueva) y nunca fusiona. | Las skills `/iniciar-grafo`, `/bitacora` y `/publicar-grafo`. | Solo `publicar --confirmar` / `.claude/grafo/`, `~/.grafo-home` y una rama en este repositorio |

**Límites y pendientes**

- La revisión de secretos antes de publicar es una heurística de mejor esfuerzo: no
  reemplaza la revisión del PR por una persona.
- El hook y la CLI usan el lanzador `py` (`py -I ...`). Si el equipo no lo tiene, cambia `py`
  por `python` en `hooks.pendiente.json`.
- Publicar archiva la bitácora en `.claude/grafo/archivo/` y empieza una nueva. Si el push
  falla, no se archiva y se puede reintentar.
- **Por acordar:** el indexador del RAG salta este repositorio, así que `grafo buscar` aún
  no encuentra los aportes de `grafos/`.
- Pruebas: `tests/test_grafo_bitacora.py` (`python -m unittest discover -s tests`). Están
  escritas, pero todavía no se han ejecutado: hay que correrlas en un equipo que permita
  leer los `.py` de este repositorio.
