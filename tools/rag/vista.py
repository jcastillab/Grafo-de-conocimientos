"""Construye fichas y dependencias desde el índice y genera grafo.html con
tools/generar_grafo.py. Las relaciones salen solo de evidencia verificable
(archivos/BD idénticos, zips); no se infieren por nombres parecidos."""

import json
import os
import re
import subprocess
import sys
import warnings
from collections import Counter
from pathlib import Path

from tools.analizar_dependencias import extract_edges, module_id_for
from tools.rag.analisis import relaciones_repos
from tools.rag.config import DATOS, RAIZ

LENGUAJES = {".py": "Python", ".ts": "TypeScript", ".tsx": "TypeScript", ".js": "JavaScript",
             ".mjs": "JavaScript", ".jsx": "JavaScript", ".sql": "SQL", ".ps1": "PowerShell", ".bat": "Batch"}


def _limpio(texto):
    return re.sub(r"\s+", " ", texto).replace("---", "-").strip()


def _dependencias(con, repo, carpeta, tope):
    registro = {}
    for a in con.execute("select ruta, ext from archivos where repo=? and ext='.py' and error is null", (repo,)):
        archivo = carpeta / a["ruta"]
        mid = module_id_for(archivo, carpeta)
        partes = mid.split(".")
        registro[mid] = {"id": mid, "path": a["ruta"], "subpaquete": partes[0] if len(partes) > 1 else "_root",
                         "loc": 0, "shim": False, "is_package": archivo.name == "__init__.py", "file": archivo}
    if len(registro) < 2:
        return None
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # SyntaxWarning de repos ajenos
        aristas = sorted(extract_edges(registro, None, []))
    grado = Counter()
    for a, b in aristas:
        grado[a] += 1
        grado[b] += 1
    elegidos = {m for m, _ in grado.most_common(tope)}
    # Si un único directorio contiene casi todo, usa el segundo nivel como subpaquete.
    tops = Counter(m["subpaquete"] for m in registro.values())
    if tops and tops.most_common(1)[0][1] >= 0.9 * len(registro):
        for m in registro.values():
            p = m["id"].split(".")
            m["subpaquete"] = p[1] if len(p) > 2 else p[0]
    modulos = []
    for mid in sorted(elegidos):
        info = registro[mid]
        try:
            loc = len(info["file"].read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            loc = 0
        modulos.append({k: v for k, v in info.items() if k not in ("file", "is_package")} | {"loc": loc})
    return {"package_root": str(carpeta), "modules": modulos,
            "edges": [{"from": a, "to": b} for a, b in aristas if a in elegidos and b in elegidos]}


def _proposito(carpeta):
    for nombre in ("README.md", "readme.md", "LEEME.txt", "README.txt"):
        f = carpeta / nombre
        if f.is_file():
            try:
                lineas = [l.strip() for l in f.read_text(encoding="utf-8", errors="replace").splitlines()[:40]]
            except OSError:
                continue
            parrafo = [l for l in lineas if l and not l.startswith(("#", "!", "[", "|", "```", "<"))]
            if parrafo:
                return _limpio(" ".join(parrafo[:3]))[:400]
    return ""


def generar(con, cfg, log=print):
    base = cfg["base_abs"]
    carpeta_fichas, carpeta_deps = DATOS / "projects", DATOS / "deps"
    for c in (carpeta_fichas, carpeta_deps):
        c.mkdir(parents=True, exist_ok=True)
        for viejo in c.glob("*"):
            viejo.unlink()
    relaciones = relaciones_repos(con)
    repos = [dict(r) for r in con.execute("select * from repos order by nombre collate nocase")]
    for r in repos:
        nombre = r["nombre"]
        carpeta = Path(r["ruta"])
        exts = Counter(a["ext"] for a in con.execute("select ext from archivos where repo=? and tipo='codigo'", (nombre,)))
        stack = sorted({LENGUAJES[e] for e in exts if e in LENGUAJES}, key=lambda s: -sum(v for e, v in exts.items() if LENGUAJES.get(e) == s))
        bds = con.execute("select count(*) from archivos where repo=? and esquema is not null", (nombre,)).fetchone()[0]
        simbolos = con.execute("select count(*) from simbolos where repo=?", (nombre,)).fetchone()[0]
        comps = [c[0] for c in con.execute("select distinct componente from archivos where repo=? and componente!='' order by 1 limit 12", (nombre,))]
        rels = []
        for (a, b), ev in relaciones.items():
            if nombre not in (a, b):
                continue
            otro = b if a == nombre else a
            if a != nombre:
                continue  # cada relación se dibuja una sola vez
            partes = []
            if ev["codigo"]:
                partes.append(f"{ev['codigo']} archivos de código/docs idénticos")
            if ev["bd"]:
                partes.append(f"{ev['bd']} BD idénticas")
            if ev["pesado"]:
                partes.append(f"{ev['pesado']} activos pesados idénticos")
            if partes and (ev["codigo"] >= 3 or ev["bd"] or ev["pesado"]):
                rels.append((otro, "comparte archivos", "; ".join(partes)))
        md = ["---", f"name: {nombre}", f"status: {'active' if r['n_indexados'] else 'empty'}",
              f"stack: [{', '.join(stack)}]",
              f"tags: [{', '.join(t for t in ([r['rama']] if r['rama'] else []) if t)}]"]
        if rels:
            md.append("relationships:")
            for otro, tipo, ev in rels:
                md += [f"  - project: {otro}", f"    tipo: {tipo}", f"    evidencia: {_limpio(ev)}"]
        md += ["---", "", "## Propósito", _proposito(carpeta) or "(sin README)", "", "## Puntos de entrada",
               "\n".join(f"- {c}" for c in comps) or "- (raíz)", "", "## Notas",
               f"{r['n_indexados']} archivos indexados · {simbolos} símbolos · {bds} BD SQLite"
               + (f" · remoto: {r['remoto']}" if r["remoto"] else "")]
        (carpeta_fichas / f"{nombre}.md").write_text("\n".join(md) + "\n", encoding="utf-8")
        deps = _dependencias(con, nombre, carpeta, cfg["max_modulos_vista"])
        if deps:
            (carpeta_deps / f"{nombre}.json").write_text(json.dumps(deps, ensure_ascii=False), encoding="utf-8")
    salida = DATOS / "grafo.html"
    cmd = [sys.executable, str(RAIZ / "tools" / "generar_grafo.py"), str(base), "--output", str(salida),
           "--projects-dir", str(carpeta_fichas), "--deps-dir", str(carpeta_deps)]
    res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or res.stdout.strip())
    log(res.stdout.strip())
    return salida
