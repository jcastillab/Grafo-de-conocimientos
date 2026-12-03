"""Biblioteca compartida del protocolo bitácora -> grafo IDEA. Solo stdlib.

La usan el hook (hooks/registrar_bitacora.py) y la CLI (scripts/grafo_cli.py).

Decisiones de diseño (ver README del plugin, sección "Bitácora del grafo"):
- Un proyecto participa solo si tiene la carpeta `.claude/grafo/` (la crea
  `/iniciar-grafo`). En cualquier otro proyecto el hook no hace nada.
- Esa carpeta nunca se versiona en el proyecto (lleva su propio .gitignore).
- El hook solo escribe rutas y nombres de funciones, nunca contenido de código.
- Publicar consume la bitácora: se archiva localmente y empieza una nueva.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
from datetime import datetime
from pathlib import Path

CARPETA = Path(".claude") / "grafo"
SNIPPET_MARCA = "<!-- grafo-idea -->"
MAX_BYTES = 1_000_000
MAX_NOTA = 600
ETIQUETA_TIPO = {
    "reutilizable": "reutilizable",
    "decision": "decisión",
    "decisión": "decisión",
    "advertencia": "advertencia",
}
INI_ACT = "<!-- actividad:{sid} -->"
FIN_ACT = "<!-- /actividad -->"
RE_SESION = re.compile(r"^## Sesión (\d{4}-\d{2}-\d{2}) · (\S+)[ \t]*$", re.M)
RE_NOTA = re.compile(r"^- (reutilizable|decisión|advertencia): (.+)$", re.M)

PATRONES_SECRETOS = [
    (re.compile(r"AKIA[0-9A-Z]{16}"), "clave de AWS"),
    (re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"), "token de GitHub"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "llave privada"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}"), "token bearer"),
    (re.compile(r"(?i)[a-z][a-z0-9+.\-]*://[^\s:@/]+:[^\s@/]+@"), "URL con usuario y contraseña"),
    (re.compile(r"(?i)\b(?:password|passwd|pwd|contraseña|clave)\b\s*[:=]\s*\S+"), "contraseña"),
    (re.compile(r"(?i)\b(?:api[_-]?key|secret|token)\b\s*[:=]\s*\S{6,}"), "clave o token"),
    (re.compile(r"(?i)(?:[a-z]:\\|/home/|/users/)\S*(?:datos|data|clientes|raw|recepcion)\S*"), "ruta a carpeta de datos"),
]


# ---------------------------------------------------------------- utilidades
def _leer_json(ruta, defecto):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


def escribir_atomico(ruta, texto):
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(texto)
    os.replace(tmp, ruta)


def id_corto(session_id):
    return re.sub(r"[^A-Za-z0-9]", "", session_id or "")[:8] or "sinid"


def git(args, cwd, check=False):
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")
    r = subprocess.run(
        ["git", *args], cwd=str(cwd), capture_output=True, text=True,
        encoding="utf-8", errors="replace", env=env,
    )
    if check and r.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), (r.stderr or r.stdout).strip()))
    return r


# ----------------------------------------------------------- proyecto y config
def raiz_proyecto(desde):
    """Sube desde `desde` hasta hallar una carpeta con `.claude/grafo/`."""
    actual = Path(desde).resolve()
    for d in [actual, *actual.parents]:
        if (d / CARPETA).is_dir():
            return d
    return None


def normalizar(nombre):
    return re.sub(r"[\s_\-]+", "", nombre.lower())


def slug_regla(nombre):
    """Regla de project-scout: minúsculas, espacios -> '_', guiones se conservan."""
    return nombre.strip().lower().replace(" ", "_")


def slug_proyecto(carpeta, repo=None):
    """Si el repo central ya tiene un nodo para esta carpeta, usa su nombre de archivo."""
    nombre = Path(carpeta).resolve().name
    if repo is not None:
        buscado = normalizar(nombre)
        for md in sorted((Path(repo) / "projects").glob("*.md")):
            if md.stem.startswith("_"):
                continue
            candidatos = {normalizar(md.stem)}
            m = re.search(r"^name:\s*(.+)$", md.read_text(encoding="utf-8", errors="replace"), re.M)
            if m:
                candidatos.add(normalizar(m.group(1).strip().strip("\"'")))
            if buscado in candidatos:
                return md.stem
    return slug_regla(nombre)


def slug_guardado(raiz):
    datos = _leer_json(Path(raiz) / CARPETA / "proyecto.json", {})
    return datos.get("slug") or slug_regla(Path(raiz).name)


def ruta_grafo_home():
    """Archivo donde `setup.ps1` (o `grafo_cli.py configurar`) recuerda dónde está el repo del grafo."""
    return Path.home() / ".grafo-home"


def _es_repo_central(p):
    """El repo del grafo: un clon de git que contiene tools/grafo.py (mismo criterio que grafo_sesion.py)."""
    return (p / ".git").exists() and (p / "tools" / "grafo.py").is_file()


def ruta_repo_central():
    """Localiza el repo del grafo como el hook de sesión: GRAFO_HOME, ~/.grafo-home o,
    con el plugin in situ, por ruta relativa."""
    crudos = [os.environ.get("GRAFO_HOME")]
    try:
        # utf-8-sig: setup.ps1 puede escribir el archivo con BOM (Windows PowerShell 5.1).
        crudos.append(ruta_grafo_home().read_text(encoding="utf-8-sig").strip())
    except OSError:
        pass
    try:
        crudos.append(str(Path(__file__).resolve().parents[4]))
    except IndexError:
        pass
    candidatos = [Path(x) for x in crudos if x]
    for c in candidatos:
        try:
            if _es_repo_central(c):
                return c
        except OSError:
            continue
    return None


def guardar_grafo_home(repo):
    """Recuerda la ruta del repo del grafo en ~/.grafo-home (el mismo archivo que escribe setup.ps1)."""
    escribir_atomico(ruta_grafo_home(), str(Path(repo).resolve()) + "\n")


def marca_en_ancestros(carpeta):
    """Devuelve el CLAUDE.md (de la carpeta, sus padres o del usuario) que ya trae las líneas del grafo."""
    carpeta = Path(carpeta).resolve()
    for d in [carpeta, *carpeta.parents, Path.home() / ".claude"]:
        f = d / "CLAUDE.md"
        try:
            if f.is_file() and SNIPPET_MARCA in f.read_text(encoding="utf-8", errors="replace"):
                return f
        except OSError:
            continue
    return None


def agregar_snippet(claude_md, snippet):
    claude_md = Path(claude_md)
    snippet = snippet.strip("\n") + "\n"
    if claude_md.is_file():
        previo = claude_md.read_text(encoding="utf-8", errors="replace").rstrip("\n")
        escribir_atomico(claude_md, previo + "\n\n" + snippet)
    else:
        cabecera = "@AGENTS.md\n\n" if (claude_md.parent / "AGENTS.md").is_file() else ""
        escribir_atomico(claude_md, cabecera + snippet)


# ------------------------------------------------------------------- secretos
def buscar_secretos(texto):
    """Heurística de mejor esfuerzo: no sustituye la revisión humana del PR."""
    hallazgos = []
    for n, linea in enumerate(texto.splitlines(), 1):
        for patron, etiqueta in PATRONES_SECRETOS:
            m = patron.search(linea)
            if m:
                vista = (linea[:m.start()] + "***" + linea[m.end():]).strip()
                hallazgos.append({"linea": n, "etiqueta": etiqueta, "vista": vista[:90]})
                break
    return hallazgos


# ------------------------------------------------------------------- bitácora
def encabezado(proyecto):
    return (
        "# Bitácora del grafo · %s\n\n"
        "> Se llena mientras trabajas con Claude Code: el hook anota archivos y funciones tocadas\n"
        "> y `/bitacora` agrega notas. `/publicar-grafo` la convierte en un aporte al grafo del área.\n"
        "> No escribas aquí datos, credenciales ni rutas de clientes.\n" % proyecto
    )


def leer_bitacora(raiz):
    f = Path(raiz) / CARPETA / "bitacora.md"
    try:
        return f.read_text(encoding="utf-8")
    except OSError:
        return ""


def _asegurar_sesion(texto, sid, fecha):
    titulo = "## Sesión %s · %s" % (fecha, sid)
    if re.search(r"^%s[ \t]*$" % re.escape(titulo), texto, re.M):
        return texto
    bloque = "\n%s\n\n### Actividad (automático)\n%s\n%s\n\n### Notas\n" % (
        titulo, INI_ACT.format(sid=sid), FIN_ACT)
    return texto.rstrip("\n") + "\n" + bloque


def _bloque_actividad(sid, archivos):
    lineas = [INI_ACT.format(sid=sid)]
    for rel, funcs in archivos.items():
        if funcs:
            visibles = funcs[:12]
            extra = len(funcs) - len(visibles)
            fs = ", ".join("`%s`" % f for f in visibles) + (" y %d más" % extra if extra else "")
            lineas.append("- `%s` · %s" % (rel, fs))
        else:
            lineas.append("- `%s`" % rel)
    lineas.append(FIN_ACT)
    return "\n".join(lineas)


def _reemplazar_bloque(texto, sid, archivos):
    patron = re.compile(re.escape(INI_ACT.format(sid=sid)) + r".*?" + re.escape(FIN_ACT), re.S)
    nuevo = _bloque_actividad(sid, archivos)
    if patron.search(texto):
        return patron.sub(lambda m: nuevo, texto, count=1)
    return texto


def registrar_actividad(raiz, sid, rel, funciones, ahora=None):
    ahora = ahora or datetime.now()
    d = Path(raiz) / CARPETA
    ruta_estado = d / "actividad.json"
    estado = _leer_json(ruta_estado, {})
    ses = estado.setdefault(sid, {"fecha": ahora.strftime("%Y-%m-%d"), "archivos": {}})
    previo = ses["archivos"].get(rel, [])
    ses["archivos"][rel] = previo + [f for f in funciones if f not in previo]
    ses["ultima"] = ahora.isoformat(timespec="seconds")
    escribir_atomico(ruta_estado, json.dumps(estado, ensure_ascii=False, indent=1) + "\n")
    texto = leer_bitacora(raiz) or encabezado(slug_guardado(raiz))
    texto = _asegurar_sesion(texto, sid, ses["fecha"])
    texto = _reemplazar_bloque(texto, sid, ses["archivos"])
    escribir_atomico(d / "bitacora.md", texto)


def agregar_nota(raiz, tipo, texto_nota, ahora=None):
    ahora = ahora or datetime.now()
    etiqueta = ETIQUETA_TIPO.get((tipo or "").lower())
    if etiqueta is None:
        raise ValueError("Tipo de nota inválido: usa reutilizable, decisión o advertencia.")
    limpio = " ".join((texto_nota or "").split())
    if not limpio:
        raise ValueError("La nota está vacía.")
    if len(limpio) > MAX_NOTA:
        raise ValueError("La nota tiene %d caracteres; el máximo es %d. Resúmela." % (len(limpio), MAX_NOTA))
    hallazgos = buscar_secretos("- %s: %s" % (etiqueta, limpio))
    if hallazgos:
        raise ValueError("La nota parece contener %s. Reescríbela sin ese dato." % hallazgos[0]["etiqueta"])
    texto = leer_bitacora(raiz) or encabezado(slug_guardado(raiz))
    hoy = ahora.strftime("%Y-%m-%d")
    ses = list(RE_SESION.finditer(texto))
    if not ses or ses[-1].group(1) != hoy:
        texto = _asegurar_sesion(texto, "manual", hoy)
    elif "### Notas" not in texto[ses[-1].end():]:
        texto = texto.rstrip("\n") + "\n\n### Notas\n"
    texto = texto.rstrip("\n") + "\n- %s: %s\n" % (etiqueta, limpio)
    escribir_atomico(Path(raiz) / CARPETA / "bitacora.md", texto)
    return etiqueta


# ----------------------------------------------------------- funciones (AST)
def _definiciones(arbol):
    """[(nombre cualificado, línea inicial, línea final)] de funciones, clases y métodos."""
    out = []

    def inicio(n):
        return min([n.lineno] + [d.lineno for d in n.decorator_list])

    def visitar(cuerpo, prefijo):
        for n in cuerpo:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out.append((prefijo + n.name, inicio(n), n.end_lineno or n.lineno))
            elif isinstance(n, ast.ClassDef):
                out.append((prefijo + n.name, inicio(n), n.end_lineno or n.lineno))
                visitar(n.body, prefijo + n.name + ".")
            elif isinstance(n, (ast.If, ast.With, ast.AsyncWith)):
                visitar(n.body, prefijo)
                if isinstance(n, ast.If):
                    visitar(n.orelse, prefijo)
            elif isinstance(n, ast.Try):
                visitar(n.body, prefijo)
                for h in n.handlers:
                    visitar(h.body, prefijo)

    visitar(arbol.body, "")
    return out


def funciones_tocadas(ruta, herramienta, entrada):
    """Nombres de funciones/clases tocadas por un Edit/Write/MultiEdit. Nunca devuelve código."""
    ruta = Path(ruta)
    try:
        if ruta.suffix != ".py" or not ruta.is_file() or ruta.stat().st_size > MAX_BYTES:
            return []
        texto = ruta.read_text(encoding="utf-8", errors="replace")
        arbol = ast.parse(texto)
    except (OSError, SyntaxError, ValueError):
        return []
    defs = _definiciones(arbol)
    if herramienta == "Write":
        return [q for q, _, _ in defs if not q.split(".")[-1].startswith("_")][:30]
    if herramienta == "MultiEdit":
        trozos = [e.get("new_string") for e in entrada.get("edits", []) if isinstance(e, dict)]
    else:
        trozos = [entrada.get("new_string")]
    lineas = set()
    for t in trozos:
        if not t:
            continue
        pos, veces = 0, 0
        while veces < 20:
            i = texto.find(t, pos)
            if i < 0:
                break
            a = texto.count("\n", 0, i) + 1
            lineas.update(range(a, a + t.count("\n") + 1))
            pos = i + max(1, len(t))
            veces += 1
    res = []
    for ln in sorted(lineas):
        cubren = [(f - i, q) for q, i, f in defs if i <= ln <= f]
        if cubren:
            q = min(cubren)[1]
            if q not in res:
                res.append(q)
    return res


# -------------------------------------------------------------------- aporte
def sesiones(texto):
    ms = list(RE_SESION.finditer(texto))
    out = []
    for i, m in enumerate(ms):
        fin = ms[i + 1].start() if i + 1 < len(ms) else len(texto)
        out.append({"fecha": m.group(1), "sid": m.group(2), "cuerpo": texto[m.end():fin]})
    return out


def extraer_aporte(texto):
    """(notas por tipo, actividad {archivo: [funciones]}, n.º de sesiones)."""
    notas = {"reutilizable": [], "decisión": [], "advertencia": []}
    actividad = {}
    ses = sesiones(texto)
    for s in ses:
        cuerpo = s["cuerpo"]
        i = cuerpo.find("### Notas")
        for tipo, t in RE_NOTA.findall(cuerpo[i:] if i >= 0 else ""):
            if t not in notas[tipo]:
                notas[tipo].append(t)
        m = re.search(r"<!-- actividad:\S+ -->(.*?)<!-- /actividad -->", cuerpo, re.S)
        if m:
            for linea in m.group(1).splitlines():
                mm = re.match(r"- `([^`]+)`(?: · (.*))?$", linea.strip())
                if mm:
                    prev = actividad.setdefault(mm.group(1), [])
                    prev.extend(f for f in re.findall(r"`([^`]+)`", mm.group(2) or "") if f not in prev)
    return notas, actividad, len(ses)


def construir_aporte(slug, autor, commit, rama, notas, actividad, n_sesiones, fecha):
    out = [
        "---",
        "proyecto: %s" % slug,
        "fecha: %s" % fecha,
        "autor: %s" % autor,
        "commit_proyecto: %s" % commit,
        "rama_proyecto: %s" % rama,
        "sesiones: %d" % n_sesiones,
        "reutilizables: %d" % len(notas["reutilizable"]),
        "---",
        "",
        "# Aporte de bitácora · %s · %s" % (slug, fecha),
    ]
    for titulo, clave in (("Reutilizables", "reutilizable"), ("Decisiones", "decisión"), ("Advertencias", "advertencia")):
        if notas[clave]:
            out += ["", "## " + titulo] + ["- %s" % n for n in notas[clave]]
    if actividad:
        out += ["", "## Actividad"]
        for rel, funcs in actividad.items():
            out.append("- `%s`" % rel + (" · " + ", ".join("`%s`" % f for f in funcs) if funcs else ""))
    return "\n".join(out) + "\n"


def autor_git(carpeta):
    r = git(["config", "user.name"], carpeta)
    return (r.stdout.strip() if r.returncode == 0 else "") or os.environ.get("USERNAME") or "anonimo"


def info_git_proyecto(carpeta):
    c = git(["rev-parse", "--short", "HEAD"], carpeta)
    b = git(["branch", "--show-current"], carpeta)
    return (c.stdout.strip() if c.returncode == 0 and c.stdout.strip() else "sin-git",
            b.stdout.strip() if b.returncode == 0 and b.stdout.strip() else "-")


def archivar_bitacora(raiz, ahora):
    """Guarda la bitácora publicada en .claude/grafo/archivo/ y empieza una nueva."""
    d = Path(raiz) / CARPETA
    destino = d / "archivo" / ("%s.md" % ahora.strftime("%Y-%m-%d_%H%M%S"))
    escribir_atomico(destino, leer_bitacora(raiz))
    escribir_atomico(d / "bitacora.md", encabezado(slug_guardado(raiz)))
    escribir_atomico(d / "actividad.json", "{}\n")
    return destino


def url_comparar(repo, base, rama):
    r = git(["remote", "get-url", "origin"], repo)
    url = r.stdout.strip()
    m = re.match(r"(?:https?://github\.com/|git@github\.com:)([^/]+/[^/]+?)(?:\.git)?/?$", url)
    return "https://github.com/%s/compare/%s...%s?expand=1" % (m.group(1), base, rama) if m else None
