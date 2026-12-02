# Grafo de conocimientos y RAG local

Indexa **todos los repositorios** de una carpeta base (cada subcarpeta directa es
un repositorio) y ofrece, con un solo comando:

- **Recuperación (RAG) con citas**: búsqueda BM25 sobre código (funciones/clases
  Python y TS/JS), documentación Markdown, esquemas de BD (SQLite, SQL, modelos
  SQLAlchemy, migraciones Alembic) y configuración.
- **Detección de problemas**: funciones redefinidas o duplicadas, funciones con
  el mismo nombre y distinta implementación, carpetas que son copia de otras,
  bases de datos y tablas duplicadas o con esquemas distintos, archivos pesados
  y zips redundantes, archivos con errores de sintaxis.
- **Visualización** `grafo.html` con relaciones solo por evidencia verificable.
- **Panel interactivo** `.grafo/panel.html` (un solo archivo, sin red): resumen, grafo
  arrastrable de repos, dependencias internas hasta nivel de función (importaciones y
  llamadas entre funciones Python; clic para enfocar, zoom con la rueda), mapa de archivos, hallazgos filtrables, búsqueda y esquemas de BD.
  Se regenera con `grafo actualizar`.

Solo biblioteca estándar de Python 3.9+ (con SQLite FTS5, incluido en python.org); la búsqueda semántica es un extra opcional.

## Uso en equipo

El grafo está pensado para que varias personas trabajen sobre los mismos repositorios:

1. **Misma estructura.** Cada integrante deja los repos como subcarpetas de una carpeta base y
   clona este repositorio junto a ellos (o dentro, con `grafo.config.json`). Luego ejecuta
   `setup.ps1` (Windows) o `grafo.sh` y después `grafo actualizar`.
2. **Configuración compartida por Git.** `grafo.config.json` (repos excluidos, sinónimos,
   ignorados) va al repositorio. El índice `.grafo/` es local y se regenera: no se sube.
3. **Panel para todos.** `grafo panel --copiar <carpeta>` deja un `index.html` autónomo que se
   puede servir desde una intranet, GitHub Pages o una unidad de red. `grafo panel --artifact
   <archivo>` genera la misma página lista para publicar como Artifact de Claude.
4. **Reparto de hallazgos.** En la pestaña *Hallazgos* cada duplicado puede marcarse como
   pendiente, en revisión, resuelto o descartado, con responsable y nota. Publicado como
   Artifact (con base de datos) el estado se comparte entre quienes tengan acceso; abierto como
   archivo local se guarda solo en ese navegador. La pestaña *Equipo* resume el avance.
5. **Agentes.** El plugin `equipo` instala el hook de sesión y los agentes `rag-explorador` y
   `auditor-duplicados`, de modo que cada sesión de Claude Code parte con el RAG actualizado.
6. **Control de calidad.** `grafo verificar --fallar-si-error` devuelve código 1 si hay errores
   y sirve como paso de CI o de revisión previa.

## Inicio rápido

```powershell
.\setup.ps1                      # comprueba Python e indexa la carpeta que contiene este repo
.\grafo.cmd actualizar           # un comando para refrescar todo (incremental)
.\grafo.cmd buscar "tabla de conteo por bloque"
.\grafo.cmd verificar            # duplicados y errores (detalle en .grafo/reporte.md)
```

En Linux/macOS usa `./grafo.sh` o `python3 tools/grafo.py`. Todo lo generado
vive en `.grafo/` (ignorado por Git y regenerable).

| Comando | Para qué |
|---|---|
| `grafo actualizar [--forzar] [--repo R] [--base RUTA] [--si-obsoleto MIN]` | Reescanea, detecta repos nuevos/eliminados, reindexa solo lo cambiado, regenera reporte y HTML |
| `grafo buscar "texto" [-k N] [--repo R] [--tipo codigo\|doc\|bd]` | Fragmentos relevantes con `repo/ruta:línea` |
| `grafo contexto "texto"` | Paquete de contexto listo para un prompt |
| `grafo simbolo nombre` / `grafo esquema [tabla]` | Dónde se define una función; tablas y columnas |
| `grafo verificar [--severidad error] [--json] [--fallar-si-error]` | Problemas detectados |
| `grafo embeddings instalar\|calcular\|estado` | Búsqueda semántica opcional (ver abajo) |
| `grafo evaluar [--casos f.json] [--minimo 0.8]` | Mide la calidad de recuperación (acierto@k, MRR) con tus propias preguntas |
| `grafo agregar <url-git>` | Clona un repo en la base y lo indexa |
| `grafo vigilar --cada 300` | Actualiza en bucle |
| `grafo estado` / `grafo repos` | Estado del índice y repos indexados |

## Añadir más repositorios

No hay lista que mantener: copia o clona el repo como subcarpeta de la carpeta
base y ejecuta `grafo actualizar` (o `grafo agregar <url>`). `grafo estado` avisa
de repos nuevos sin indexar y el hook de sesión (abajo) los refresca solo.
Ajustes en `grafo.config.json`: `base`, `excluir_repos`, `ignorar_dirs`,
`min_lineas_duplicado`, `funciones_ignoradas`, `min_minutos_actualizacion`.

## Llevarlo a otro PC

1. Copia o clona este repositorio junto a los demás repos (misma carpeta base) o
   en cualquier sitio y usa `--base`.
2. `.\setup.ps1 -Base "<carpeta-base>"`. Interruptores opcionales:
   `-Plugin` (registra el plugin de Claude Code), `-Path` (añade `grafo` al
   PATH de usuario), `-Programar` (tarea horaria `GrafoActualizar`).
3. Para Claude Code, abre la sesión en este repositorio (el hook de
   `.claude/settings.json` ya está) o instala el plugin con `-Plugin`.

El índice no se copia: se reconstruye en el equipo nuevo (la primera vez tarda
según el tamaño de los repos; las siguientes son incrementales).

## Integración con agentes

- **Hook `SessionStart`** (`.claude/settings.json` y plugin): informa que el RAG
  está disponible y lanza `actualizar` en segundo plano si el índice tiene más de
  `min_minutos_actualizacion` minutos. Nunca bloquea ni rompe la sesión. Para
  desactivarlo, elimina la entrada `hooks` de `.claude/settings.json`.
- **Agentes** `rag-explorador` y `auditor-duplicados`; **skills** `consultar-grafo`,
  `agregar-repositorio`, `auditar-duplicados`, `actualizar-grafo`, `ver-grafo`
  (en `equipo-agentes/plugins/equipo/`).
- Otras herramientas: basta con indicar que lean `AGENTS.md` y usen los comandos
  `grafo buscar` / `grafo contexto`.

### Búsqueda semántica (opcional)

Sin dependencias, la búsqueda es léxica (BM25). Con `grafo embeddings instalar`
(o `setup.ps1 -Embeddings`) se crea `.grafo/venv` con `fastembed` (ONNX, CPU),
se descarga el modelo `jinaai/jina-embeddings-v2-base-es` (bilingüe español/inglés,
~0,6 GB) y se calculan vectores de los fragmentos. Desde entonces `buscar`,
`contexto` y `evaluar` se re-ejecutan solos con ese Python y fusionan BM25 + vecinos
semánticos. El primer cálculo tarda ~15-20 min en CPU para ~12 000 fragmentos;
después `actualizar` solo embebe lo nuevo (el contenido idéntico se embebe una vez).
Si falla o no está instalado, todo sigue funcionando con BM25. Cambiar de modelo:
`grafo embeddings instalar --modelo <nombre-fastembed>`; `GRAFO_SIN_EMBEDDINGS=1`
lo desactiva en una ejecución. En una prueba con tus repos (24 preguntas
parafraseadas, sin palabras en común con el texto) el acierto@5 pasó de 0,63 (solo
BM25) a 0,83-0,88; con preguntas léxicas se mantiene en 0,95-1,0.

### Calidad de la recuperación

El ranking combina BM25 (título > ruta > texto), expansión de plurales y
sinónimos es/en (`sinonimos` en `grafo.config.json`, ampliable), fusión de
rangos entre «todos los términos» y «alguno», y penaliza tests y carpetas
`legacy`/`historico`/`entrega_*`. Para afinarlo con tus repos, guarda preguntas
en `.grafo/casos.json` (`[{"consulta": "...", "esperado": ["subcadena de ruta"]}]`)
y ejecuta `grafo evaluar`; con `--minimo` sirve como control de regresión.

Límites conocidos: sin el extra de embeddings la búsqueda es solo léxica; las BD se
inspeccionan en modo solo lectura (`immutable`), y los archivos pesados duplicados
se comparan por tamaño + muestreo de contenido (se indica en el reporte).

---

# Generador de visualización mínima (`tools/generar_grafo.py`)

Genera desde cero una visualización HTML de las subcarpetas de primer nivel de
una carpeta base. Cada subcarpeta se trata como un proyecto; no se inspecciona ni
modifica su contenido. Por defecto no carga fichas, relaciones ni datos de
ninguna otra ubicación.

## Uso

Requiere Python 3.9 o posterior y no necesita dependencias externas.

```powershell
python tools/generar_grafo.py "<carpeta-base>"
```

El HTML se guarda como `grafo.html` dentro de la carpeta base. Para escoger otra
ubicación:

```powershell
python tools/generar_grafo.py "<carpeta-base>" --output "<ruta-salida>\grafo.html"
```

Sin argumento de carpeta, se escanea la carpeta padre del repositorio. El propio
repositorio del generador se excluye del grafo cuando está dentro de la carpeta
base.

```text
python tools/generar_grafo.py --help
```

## Metadatos opcionales (explícitos)

Solo si se pasan `--projects-dir` o `--deps-dir`, el generador lee fichas
Markdown o JSON de esas rutas. No usa automáticamente `projects/` ni `deps/`
del repositorio, pues podrían pertenecer a otra carpeta base. Sin metadatos, los
nodos usan el nombre original de cada carpeta, estado `new` y no tienen
relaciones. El generador no inventa relaciones.

Cuando se solicitan fichas, se asocian por nombre normalizado (ignora
mayúsculas, espacios, guiones y acentos). Si varias carpetas coinciden, se
conservan como nodos separados y se distinguen por su nombre original.

Las vistas de dependencias internas permiten buscar módulos, resaltar sus
imports directos, acercar/alejar con la rueda y desplazarse arrastrando el
fondo. Las flechas indican la dirección del import; el tamaño del nodo refleja
sus conexiones y el color identifica el subpaquete.

El escaneo es superficial intencionadamente: cada subcarpeta directa es un
nodo, no se deducen relaciones automáticamente ni se recorren subcarpetas
recursivamente.

## Desarrollo con agentes

Las instrucciones del repositorio están en `AGENTS.md`. El flujo de trabajo
portable para otros agentes está en
[`equipo-agentes/FLUJO-PORTABLE.md`](equipo-agentes/FLUJO-PORTABLE.md).
