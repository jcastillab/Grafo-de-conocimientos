"""Panel interactivo autónomo (.grafo/panel.html): un solo HTML sin dependencias
externas con resumen, grafo de repos, hallazgos, búsqueda y esquemas de BD."""

import ast
import json
import re
import warnings
from collections import Counter, defaultdict
from pathlib import Path

from tools.analizar_dependencias import extract_edges, module_id_for
from tools.rag.analisis import relaciones_repos
from tools.rag.config import DATOS

PLANTILLA = Path(__file__).with_name("panel.html")
MAX_UBICACIONES = 8
# Métodos tan genéricos que resolverlos por nombre inventaría relaciones.
GENERICOS = {"get", "set", "items", "keys", "values", "append", "extend", "add", "update", "pop", "join", "split",
             "strip", "format", "read", "write", "close", "open", "run", "copy", "clear", "remove", "insert", "sort",
             "lower", "upper", "replace", "encode", "decode", "start", "stop", "send", "load", "dump", "loads", "dumps",
             "main", "init", "exists", "mkdir", "count", "index", "find", "reset", "build", "create", "delete", "save"}


def _prefijo(a, b):
    n = 0
    for x, y in zip(a.split("/")[:-1], b.split("/")[:-1]):
        if x != y:
            break
        n += 1
    return n


def _llamadas(arbol):
    """[(linea, nombre, es_self)] de cada llamada a función o método del módulo."""
    out = []
    for n in ast.walk(arbol):
        if isinstance(n, ast.Call):
            f = n.func
            if isinstance(f, ast.Name):
                out.append((n.lineno, f.id, False))
            elif isinstance(f, ast.Attribute):
                out.append((n.lineno, f.attr, isinstance(f.value, ast.Name) and f.value.id in ("self", "cls")))
    return out


def dependencias_repo(con, repo, carpeta):
    """Archivos, funciones, importaciones entre módulos y llamadas entre funciones (solo Python).

    Una llamada se registra únicamente si el destino se resuelve sin ambigüedad: mismo archivo,
    o la definición más cercana en el árbol de carpetas, o la única en el repo."""
    archivos = [dict(a) for a in con.execute("select id, ruta from archivos where repo=? and ext='.py' and error is null order by ruta", (repo,))]
    if not archivos:
        return None
    idx = {a["id"]: i for i, a in enumerate(archivos)}
    simbolos = [dict(r) for r in con.execute(
        "select archivo_id, nombre, calificado, linea, n_lineas, tipo from simbolos where repo=? and tipo in ('funcion','metodo','clase') "
        "and archivo_id in (select id from archivos where repo=? and ext='.py') order by archivo_id, linea", (repo, repo))]
    fns = [[idx[x["archivo_id"]], x["calificado"], x["linea"], x["n_lineas"], x["tipo"][0]] for x in simbolos]
    por_nombre = defaultdict(list)
    por_archivo = defaultdict(list)
    for i, x in enumerate(simbolos):
        if x["tipo"] != "clase":
            por_nombre[x["nombre"]].append(i)
        por_archivo[x["archivo_id"]].append(i)
    registro = {}
    for a in archivos:
        f = carpeta / a["ruta"]
        mid = module_id_for(f, carpeta)
        registro[mid] = {"id": mid, "path": a["ruta"], "subpaquete": mid.split(".")[0], "loc": 0, "shim": False,
                         "is_package": f.name == "__init__.py", "file": f}
    ruta_a_idx = {a["ruta"]: i for i, a in enumerate(archivos)}
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        imp = sorted({(ruta_a_idx[registro[a]["path"]], ruta_a_idx[registro[b]["path"]]) for a, b in extract_edges(registro, None, [])})
        llamadas = set()
        for a in archivos:
            try:
                arbol = ast.parse((carpeta / a["ruta"]).read_text(encoding="utf-8-sig", errors="replace"))
            except (SyntaxError, ValueError, OSError):
                continue
            propios = [i for i in por_archivo[a["id"]] if simbolos[i]["tipo"] != "clase"]
            for linea, nombre, es_self in _llamadas(arbol):
                dentro = [i for i in propios if simbolos[i]["linea"] <= linea < simbolos[i]["linea"] + max(1, simbolos[i]["n_lineas"] or 1)]
                if not dentro:
                    continue
                origen = max(dentro, key=lambda i: simbolos[i]["linea"])
                cand = por_nombre.get(nombre)
                if not cand or (not es_self and nombre in GENERICOS) or nombre.startswith("__"):
                    continue
                locales = [i for i in cand if simbolos[i]["archivo_id"] == a["id"]]
                if locales:
                    clase = simbolos[origen]["calificado"].rsplit(".", 1)[0] if "." in simbolos[origen]["calificado"] else None
                    mejores = [i for i in locales if clase and simbolos[i]["calificado"] == f"{clase}.{nombre}"] or locales
                    destino = mejores[0] if len(mejores) == 1 else None
                else:
                    if len(cand) > 1 and (es_self or nombre in GENERICOS):
                        continue
                    pref = [(_prefijo(a["ruta"], archivos[idx[simbolos[i]["archivo_id"]]]["ruta"]), i) for i in cand]
                    mejor = max(p for p, _ in pref)
                    top = [i for p, i in pref if p == mejor]
                    destino = top[0] if len(top) == 1 else None
                if destino is not None and destino != origen:
                    llamadas.add((origen, destino))
    return {"files": [a["ruta"] for a in archivos], "fns": fns, "imp": [list(e) for e in imp], "calls": sorted(map(list, llamadas))}


def datos(con, hallazgos, meta):
    repos = [dict(r) for r in con.execute("select nombre, ruta, rama, remoto, n_indexados from repos order by nombre collate nocase")]
    indice = {r["nombre"]: i for i, r in enumerate(repos)}
    for r in repos:
        n = r["nombre"]
        r["simbolos"] = con.execute("select count(*) from simbolos where repo=?", (n,)).fetchone()[0]
        r["bds"] = con.execute("select count(distinct archivo_id) from bd where repo=?", (n,)).fetchone()[0]
        r["tablas"] = con.execute("select count(*) from bd where repo=?", (n,)).fetchone()[0]
        r["bytes"] = con.execute("select coalesce(sum(tam),0) from archivos where repo=?", (n,)).fetchone()[0]
        r["tipos"] = {t: c for t, c in con.execute("select tipo, count(*) from archivos where repo=? group by 1", (n,))}
        r["exts"] = dict(Counter({e: c for e, c in con.execute(
            "select ext, count(*) from archivos where repo=? and tipo in ('codigo','script') group by 1", (n,))}).most_common(8))
        r["hallazgos"] = Counter(h["severidad"] for h in hallazgos if any(u["repo"] == n for u in h["ubicaciones"]))
    relaciones = [{"a": indice[a], "b": indice[b], **ev} for (a, b), ev in relaciones_repos(con).items()
                  if a in indice and b in indice and (ev["codigo"] >= 3 or ev["bd"] or ev["pesado"])]
    carpetas = defaultdict(lambda: [0, 0])
    for a in con.execute("select repo, ruta, tam from archivos"):
        partes = a["ruta"].split("/")
        clave = (a["repo"], partes[0] if len(partes) > 1 else "(raíz)")
        carpetas[clave][0] += 1
        carpetas[clave][1] += a["tam"] or 0
    mapa = [[indice[r], c, n, b] for (r, c), (n, b) in carpetas.items() if r in indice]
    hall = [{"id": h["id"], "c": h["categoria"], "s": h["severidad"], "t": h["titulo"], "d": h["detalle"],
             "b": h.get("bytes", 0), "n": len(h["ubicaciones"]),
             "u": [[indice.get(u["repo"], -1), u["ruta"]] + ([u["linea"]] if u.get("linea") else [])
                   for u in h["ubicaciones"][:MAX_UBICACIONES]]} for h in hallazgos]
    chunks = [[indice.get(r["repo"], -1), r["ruta"], r["linea"] or 0, r["tipo"], r["titulo"]]
              for r in con.execute("select repo, ruta, linea, tipo, titulo from chunks order by repo, ruta, linea")]
    tablas = defaultdict(lambda: {"cols": "", "filas": 0, "donde": []})
    for b in con.execute("select repo, ruta, tabla, columnas, filas, origen from bd"):
        t = tablas[(b["tabla"], b["columnas"])]
        t["cols"], t["filas"] = b["columnas"], max(t["filas"], b["filas"] or 0)
        t["donde"].append([indice.get(b["repo"], -1), b["ruta"], b["origen"]])
    bd = [{"t": k[0], "c": v["cols"], "f": v["filas"], "n": len(v["donde"]), "d": v["donde"][:6]} for k, v in tablas.items()]
    deps = {}
    for r in repos:
        d = dependencias_repo(con, r["nombre"], Path(r["ruta"]))
        if d:
            deps[indice[r["nombre"]]] = d
    for r in repos:
        r.pop("ruta", None)  # ruta absoluta: no hace falta en el HTML
    return {"meta": meta, "repos": repos, "deps": deps, "relaciones": relaciones, "mapa": mapa, "hallazgos": hall,
            "chunks": chunks, "bd": bd}


AJUSTES_ARTIFACT = """
<meta name="claude:viewport-fit-sides" content="cover">
<style>
body{padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
header{top:env(safe-area-inset-top,0px);margin:0 calc(-1 * max(16px,env(safe-area-inset-left,0px)));padding-left:max(16px,env(safe-area-inset-left,0px));padding-right:max(16px,env(safe-area-inset-right,0px))}
main{padding-left:0;padding-right:0}
</style>
"""


def como_artifact(html):
    """Convierte panel.html en una página para publicar como Artifact: el visor añade el esqueleto
    del documento, así que solo se conservan el título, los estilos y el cuerpo."""
    titulo = re.search(r"<title>.*?</title>", html, re.S).group(0)
    estilos = re.search(r"<style>.*?</style>", html, re.S).group(0)
    cuerpo = re.search(r"<body>(.*)</body>", html, re.S).group(1)
    return titulo + AJUSTES_ARTIFACT + estilos + "\n" + cuerpo


def generar(con, hallazgos, meta, log=print, artifact=None):
    cuerpo = json.dumps(datos(con, hallazgos, meta), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    salida = DATOS / "panel.html"
    html = PLANTILLA.read_text(encoding="utf-8").replace("/*DATOS*/null", cuerpo)
    salida.write_text(html, encoding="utf-8")
    log(f"Panel: {salida}")
    if artifact:
        destino = Path(artifact)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_text(como_artifact(html), encoding="utf-8")
        log(f"Página para artifact: {destino}")
    return salida
