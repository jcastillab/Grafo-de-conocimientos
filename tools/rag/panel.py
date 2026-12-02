"""Panel interactivo autónomo (.grafo/panel.html): un solo HTML sin dependencias
externas con resumen, grafo de repos, hallazgos, búsqueda y esquemas de BD."""

import json
from collections import Counter, defaultdict
from pathlib import Path

from tools.rag.analisis import relaciones_repos
from tools.rag.config import DATOS

PLANTILLA = Path(__file__).with_name("panel.html")
MAX_UBICACIONES = 8


def datos(con, hallazgos, meta):
    repos = [dict(r) for r in con.execute("select nombre, rama, remoto, n_indexados from repos order by nombre collate nocase")]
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
    return {"meta": meta, "repos": repos, "relaciones": relaciones, "mapa": mapa, "hallazgos": hall,
            "chunks": chunks, "bd": bd}


def generar(con, hallazgos, meta, log=print):
    cuerpo = json.dumps(datos(con, hallazgos, meta), ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    salida = DATOS / "panel.html"
    salida.write_text(PLANTILLA.read_text(encoding="utf-8").replace("/*DATOS*/null", cuerpo), encoding="utf-8")
    log(f"Panel: {salida}")
    return salida
