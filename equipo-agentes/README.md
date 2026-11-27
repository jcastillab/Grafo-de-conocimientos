<img src="plugins/equipo/skills/estilo-documentacion/img/logo_sunshine_bouquet.png" alt="Sunshine Bouquet" width="240">

# Equipo de agentes — plugin `equipo`

> **Para quién es:** para quien desarrolla en los proyectos de `C:\Source` con Claude Code.
> **Qué hace:** pone a trabajar un equipo de agentes con un mismo método en todos los proyectos: tests primero, revisión independiente, documentación al día y commit.
>
> Última revisión: 2026-10-23.

---

## 0. ¿Qué es esto?

Un plugin de Claude Code con tres cosas:

1. **Un método de trabajo** (`/desarrollar`): cada cambio pasa por plan → tests que fallan → implementación → revisión en paralelo → documentación → commit.
2. **Un equipo** de agentes especializados que el método llama solos.
3. **Guardarraíles** (hooks) que no dejan terminar con tests rojos y formatean el código.

Vive en un repo propio para que funcione **en cualquier proyecto y en cualquier worktree** (lo que está en `C:\Source\.claude` deja de verse en cuanto un proyecto tiene su propio git).

### El equipo

| Agente | Qué hace |
|---|---|
| `escritor-tests` | Escribe los tests desde los criterios de aceptación y confirma que fallan por la razón correcta. Solo toca `tests/`. |
| `documentador` | Manuales de usuario/administrador con el estilo de Conteo Rosas: paso a paso, paleta Sunshine, capturas con marcas numeradas. |
| `rigor-numerico-scout` | Audita baseline, leakage, métrica, reproducibilidad (solo lee). |
| `project-scout` | Mantiene el nodo del proyecto en el grafo de conocimiento. |

Además usa los integrados `Explore`, `Plan` y la skill `code-review`.

### Las skills

| Skill | Para qué |
|---|---|
| `/desarrollar <tarea>` | El ciclo completo de una tarea. |
| `/preparar-proyecto <carpeta>` | Incorpora un proyecto: git, `.gitignore`, `AGENTS.md` + `CLAUDE.md`, deps de desarrollo, permisos, commit inicial. |
| `/documentar <proyecto> [usuario\|admin\|readme]` | Manuales vía el `documentador`. |
| `/revisar-rigor-matematico` | Auditoría de rigor. |
| `/nuevo-proyecto`, `/actualizar-grafo`, `/ver-grafo`, `/profundizar-proyecto` | Grafo de conocimiento de `C:\Source`. |
| `/iniciar-grafo`, `/bitacora`, `/publicar-grafo` | Bitácora de cada proyecto y aporte al grafo del área (sección 5). |
| `protocolo-matematico`, `estilo-documentacion` | Conocimiento de referencia que precargan los agentes. |

---

## 1. Instalar (una vez por PC)

```powershell
claude plugin marketplace add C:\Source\equipo-agentes
claude plugin install equipo@equipo-agentes
```

Reinicia Claude Code. ✅ **Listo cuando** `/agents` muestra `escritor-tests` y `documentador`.

> 💡 **Tip:** el plugin se lee directo de esta carpeta: lo que edites aplica en la siguiente sesión (o con `/reload-plugins`), sin reinstalar.

## 2. Activar los hooks (cuando estén autorizados)

Los hooks son scripts `.ps1` y el antivirus corporativo bloquea los `.ps1` nuevos (ni siquiera deja leerlos). Por eso vienen **desactivados**: `plugins/equipo/hooks/hooks.pendiente.json`.

1. Pide autorización para `plugins/equipo/hooks/verificar-tests.ps1` y `plugins/equipo/hooks/formatear.ps1`
   y, para la bitácora del grafo (sección 5), `plugins/equipo/hooks/registrar_bitacora.py` y
   `plugins/equipo/scripts/grafo_lib.py` / `grafo_cli.py` (lista completa en `AUTORIZACION-SCRIPTS.md`).
2. Renombra `hooks.pendiente.json` → `hooks.json`.
3. Abre una sesión nueva (o `/reload-plugins`).

✅ **Listo cuando** un turno con un test roto no puede terminar y Claude dice *"Los tests fallan (pytest exit 1)…"*.

> ⚠️ **Cuidado:** si activas los hooks sin autorización, verás un error de hook en cada turno.

## 3. Trabajar en un proyecto

1. Abre la sesión **con la carpeta del proyecto** como directorio de trabajo (no `C:\Source`).
2. Si el proyecto no tiene git ni `AGENTS.md`: `/preparar-proyecto`.
3. Cada tarea: `/desarrollar <qué quieres>`.
4. Manuales: `/documentar <proyecto> usuario`.

## 4. Compartir con otra persona

Pásale esta carpeta (o súbela a un repo git). Ella hace el paso 1 con su ruta. Las skills del grafo asumen `C:\Source`; el resto funciona en cualquier carpeta.

## 5. Bitácora del grafo de conocimiento

> Añadido el 2026-11-27. Las herramientas están escritas y revisadas a mano, pero **las pruebas
> (`tests/test_grafo_bitacora.py`) todavía no se han podido ejecutar**: ver "Bloqueo del antivirus".
> Protocolo completo y mapa mental: artifact «Protocolo de grafos IDEA».

Cada proyecto lleva una bitácora local, `.claude/grafo/bitacora.md`, con lo relevante para el grafo
del área: funciones reutilizables, decisiones y advertencias. Al cerrar la sesión se convierte en un
aporte, `grafos/<proyecto>/bitacora/AAAA-MM-DD_HHMM_<autor>.md`, en el repo central, por rama y Pull Request.

| Comando | Para qué | Quién lo dispara |
|---|---|---|
| `/iniciar-grafo` | Una vez por proyecto: crea `.claude/grafo/` (fuera de git) y agrega 3 líneas al `CLAUDE.md`. | La persona, o `/preparar-proyecto`. |
| `/bitacora` | Anota reutilizables, decisiones y advertencias. | El agente, guiado por las 3 líneas del `CLAUDE.md`; o la persona. |
| `/publicar-grafo` | Revisa secretos, crea rama + commit en el repo central y la sube. Nunca fusiona. | Solo la persona. |

El hook `registrar_bitacora.py` (PostToolUse) anota solo, sin gastar tokens, qué archivos y funciones
tocó Claude. Solo escribe rutas y nombres, nunca contenido, y solo actúa en proyectos que tienen
`.claude/grafo/`. Hasta que esté autorizado vive en `hooks/hooks.pendiente.json`, junto a los de Juan.
Sin el hook todo funciona igual, salvo que la sección "Actividad" de la bitácora queda vacía.

### Cómo pasarlo a un compañero

1. **Acceso al repo.** Que sea colaborador de `Grafo-de-conocimientos` con permiso de escritura, porque
   `/publicar-grafo` sube una rama. Si prefiere no dar escritura, que trabaje desde un fork y apunte
   su clon del repo central a ese fork.
2. **Clonar** el repo. Si se clona en `C:\Source\.knowledge-graph`, no hay nada que configurar. En
   otra ruta, `/iniciar-grafo` la pide y la guarda en `~/.claude/idea-grafo.json` (o la variable de
   entorno `IDEA_GRAFO_REPO`).
3. **Instalar el plugin** (sección 1) apuntando a la carpeta `equipo-agentes` del clon.
4. **Autorizar los scripts** y activar los hooks (sección 2).
5. **En cada proyecto:** `/iniciar-grafo` una sola vez.
6. **Opcional, para toda la carpeta de proyectos:** pegar `skills/iniciar-grafo/CLAUDE.snippet.md` en
   el `CLAUDE.md` general (`C:\Source\CLAUDE.md`). Así el agente de cualquier proyecto sugiere la
   bitácora sin editar proyecto por proyecto, y `/iniciar-grafo` no repite las líneas.

### ¿Hace falta una plantilla de carpetas para los proyectos nuevos?

No. La única carpeta es `.claude/grafo/` y la crea el comando, de forma idempotente (se puede repetir sin
dañar nada). Para un proyecto nuevo el flujo es `/nuevo-proyecto` → `/preparar-proyecto`, que ahora
termina llamando a `/iniciar-grafo`.

### Límites que conviene conocer

- La revisión de secretos antes de publicar es una heurística de mejor esfuerzo: no reemplaza la
  revisión del PR por una persona.
- El hook y la CLI usan el lanzador `py` (`py -I ...`). Si un equipo no lo tiene, cambia `py` por
  `python` en `hooks.pendiente.json`.
- Publicar archiva la bitácora en `.claude/grafo/archivo/` y empieza una nueva. Si el push falla, no se
  archiva y se puede reintentar.
- El extractor de funciones de todo el código es un trabajo aparte (Juan). Esta bitácora aporta lo que el
  extractor no sabe: para qué sirve cada cosa y qué decisiones se tomaron.

### Bloqueo del antivirus

En un PC sin `C:\Source`, Python (el global y el de venvs) recibió *Permission denied* al leer
**cualquier** `.py` de este clon, incluidos `tools/*.py`, y `Get-FileHash` también falló, mientras que
un `.py` de otro proyecto de la misma persona se leyó sin problema. Es el mismo bloqueo que describe
`AUTORIZACION-SCRIPTS.md`. Hasta que se autorice, los scripts de la bitácora y sus pruebas no se pueden
ejecutar en esos equipos. Las pruebas se corren con:

```powershell
py -m unittest discover -s equipo-agentes/tests -v
```
