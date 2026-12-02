"""Detección de problemas sobre el índice: funciones, BDs, archivos y zips duplicados."""

import json
import os
from collections import Counter, defaultdict
from itertools import combinations

SEVERIDADES = {"error": 0, "aviso": 1, "info": 2}
DECO_PERMITIDAS = ("setter", "getter", "deleter", "overload", "register", "singledispatch")


def _loc(r, linea=None):
    d = {"repo": r["repo"], "ruta": r["ruta"]}
    if linea or ("linea" in r.keys() and r["linea"]):
        d["linea"] = linea or r["linea"]
    return d


def _hallazgo(categoria, severidad, titulo, ubicaciones, detalle="", bytes_=0):
    return {"categoria": categoria, "severidad": severidad, "titulo": titulo,
            "detalle": detalle, "ubicaciones": ubicaciones, "bytes": bytes_}


def _fmt_bytes(n):
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024


def funciones_duplicadas(con, cfg):
    h = []
    minimo = cfg["min_lineas_duplicado"]
    ignoradas = {n.lower() for n in cfg["funciones_ignoradas"]}
    filas = con.execute(
        "select s.*, a.es_test from simbolos s join archivos a on a.id=s.archivo_id "
        "where s.tipo in ('funcion','metodo','clase') and s.n_lineas>=?", (minimo,)).fetchall()

    # 1) Redefinición en el mismo archivo y ámbito (error real: la segunda pisa a la primera)
    por_arch = defaultdict(list)
    for s in filas:
        if s["directo"] and s["ruta"].endswith(".py") and not any(x in (s["deco"] or "") for x in DECO_PERMITIDAS):
            por_arch[(s["repo"], s["ruta"], s["calificado"])].append(s)
    for (_, _, cal), grupo in por_arch.items():
        if len(grupo) > 1:
            h.append(_hallazgo(
                "funcion-redefinida", "error", f"`{cal}` se define {len(grupo)} veces en el mismo archivo",
                [_loc(s) for s in grupo], "La última definición reemplaza a las anteriores."))

    # 2) Copias exactas (mismo cuerpo) en archivos distintos
    por_hash = defaultdict(list)
    for s in filas:
        por_hash[s["hash"]].append(s)
    carpeta = lambda s: (s["repo"], s["ruta"].split("/")[0])  # noqa: E731
    totales = Counter(carpeta(s) for s in filas)
    pares = Counter()
    for grupo in por_hash.values():
        dirs = sorted({carpeta(s) for s in grupo})
        for par in combinations(dirs, 2):
            pares[par] += 1
    marcados = {}
    for (a, b), n in pares.items():
        fraccion = n / max(1, min(totales[a], totales[b]))
        if n >= 20 and fraccion >= 0.4:
            marcados[(a, b)] = (n, fraccion)
            h.append(_hallazgo(
                "carpeta-duplicada", "aviso" if a[0] == b[0] else "info",
                f"`{a[0]}/{a[1]}` y `{b[0]}/{b[1]}` comparten {n} funciones/clases idénticas ({fraccion:.0%} de la carpeta menor)",
                [{"repo": a[0], "ruta": a[1]}, {"repo": b[0], "ruta": b[1]}],
                "Probable copia de un árbol (versión anterior, entrega empaquetada o copia de trabajo). "
                "Los duplicados individuales de este par se marcan como informativos."))
    for hash_, grupo in por_hash.items():
        archivos = {(s["repo"], s["ruta"]) for s in grupo}
        if len(archivos) < 2 or all(s["es_test"] for s in grupo):
            continue
        nombres = sorted({s["calificado"] for s in grupo})
        repos = sorted({s["repo"] for s in grupo})
        misma_repo = len(repos) == 1
        dirs_g = sorted({carpeta(x) for x in grupo})
        cubierto = all(par in marcados for par in combinations(dirs_g, 2)) and len(dirs_g) > 1
        if len(nombres) == 1 and nombres[0].split(".")[-1].lower() in ignoradas:
            continue
        titulo = (f"`{nombres[0]}` copiada idéntica en {len(archivos)} archivos"
                  if len(nombres) == 1 else f"Cuerpo idéntico bajo nombres distintos: {', '.join('`'+n+'`' for n in nombres[:4])}")
        h.append(_hallazgo(
            "funcion-duplicada", "aviso" if (misma_repo and not cubierto) else "info", titulo,
            [_loc(s) for s in grupo],
            f"{grupo[0]['n_lineas']} líneas. " + ("Duplicada dentro del mismo repositorio: candidata a refactor."
                                                  if misma_repo else f"Entre repositorios ({', '.join(repos)}): probable copia de código.")))

    # 3) Mismo nombre, implementación distinta (posible divergencia)
    por_nombre = defaultdict(list)
    for s in filas:
        if s["es_test"] or s["nombre"].startswith("__") or s["nombre"].lower() in ignoradas or s["nombre"].startswith("test"):
            continue
        por_nombre[(s["tipo"] == "clase", s["calificado"])].append(s)
    for (_, cal), grupo in por_nombre.items():
        archivos = {(s["repo"], s["ruta"]) for s in grupo}
        hashes = {s["hash"] for s in grupo}
        if len(archivos) < 2 or len(hashes) < 2:
            continue
        repos = sorted({s["repo"] for s in grupo})
        dirs_g = sorted({carpeta(x) for x in grupo})
        cubierto = len(dirs_g) > 1 and all(par in marcados for par in combinations(dirs_g, 2))
        h.append(_hallazgo(
            "funcion-divergente", "aviso" if len(repos) == 1 and not cubierto else "info",
            f"`{cal}` existe con {len(hashes)} implementaciones distintas en {len(archivos)} archivos",
            [_loc(s) for s in grupo[:12]],
            "Mismo nombre y distinto cuerpo: verifica si es intencional o una copia que divergió."
            + (f" Repos: {', '.join(repos)}." if len(repos) > 1 else "")))
    return h


def bds_duplicadas(con):
    h = []
    # Archivos sqlite idénticos
    grupos = defaultdict(list)
    for a in con.execute("select * from archivos where ext in ('.sqlite','.sqlite3','.db') and esquema is not null"):
        grupos[(a["tam"], a["huella"])].append(a)
    for (tam, _), g in grupos.items():
        if len(g) > 1:
            parcial = g[0]["huella"].startswith("~")
            h.append(_hallazgo(
                "bd-duplicada", "aviso", f"Base de datos idéntica en {len(g)} ubicaciones ({_fmt_bytes(tam)} c/u)",
                [_loc(a) for a in g],
                "Coincidencia por tamaño + muestreo de contenido." if parcial else "Contenido idéntico.",
                tam * (len(g) - 1)))
    # Misma estructura, contenido distinto (familias de corridas/snapshots)
    familias = defaultdict(list)
    for a in con.execute("select * from archivos where esquema is not null"):
        familias[a["esquema"]].append(a)
    for esquema, g in familias.items():
        distintos = {(a["tam"], a["huella"]) for a in g}
        if len(distintos) > 1:
            tablas = [r["tabla"] for r in con.execute("select tabla from bd where archivo_id=? order by tabla", (g[0]["id"],))]
            h.append(_hallazgo(
                "bd-misma-estructura", "info", f"{len(g)} BDs con la misma estructura ({len(tablas)} tablas: {', '.join(tablas[:5])}{'…' if len(tablas) > 5 else ''})",
                [_loc(a) for a in g[:10]],
                "Normal si son corridas/snapshots; si son copias de trabajo, conviene centralizar la BD.",
                0))
    # Misma tabla con columnas distintas en BDs distintas
    por_tabla = defaultdict(lambda: defaultdict(list))
    for r in con.execute("select * from bd where origen='sqlite'"):
        por_tabla[r["tabla"]][r["firma"]].append(r)
    for tabla, firmas in por_tabla.items():
        if len(firmas) > 1:
            ubic = [_loc(g[0]) for g in firmas.values()]
            h.append(_hallazgo(
                "tabla-esquema-distinto", "aviso", f"Tabla `{tabla}` con {len(firmas)} esquemas distintos entre BDs",
                ubic, " | ".join(f"{len(g)} BD: {g[0]['columnas'][:80]}" for g in firmas.values())))
    # Misma tabla definida en varios modelos/SQL (no cuenta modelo+migración)
    for origen in ("modelo", "sql"):
        defs = defaultdict(list)
        for r in con.execute("select * from bd where origen=?", (origen,)):
            defs[r["tabla"].lower()].append(r)
        for tabla, g in defs.items():
            if len({(r["repo"], r["ruta"]) for r in g}) > 1:
                iguales = len({r["firma"] for r in g}) == 1
                repos = {r["repo"] for r in g}
                h.append(_hallazgo(
                    "tabla-definida-varias-veces", "aviso" if len(repos) == 1 else "info",
                    f"Tabla `{tabla}` definida en {len(g)} {origen}s" + (" (columnas idénticas)" if iguales else " (columnas distintas)"),
                    [_loc(r) for r in g]))
    return h


def archivos_duplicados(con):
    h = []
    for tipo, sev, min_tam in (("texto", "info", 400), ("pesado", "aviso", 1_000_000)):
        cond = "tipo in ('codigo','doc','conf','script','sql')" if tipo == "texto" else "tipo='pesado' and esquema is null and ext!='.zip'"
        grupos = defaultdict(list)
        for a in con.execute(f"select * from archivos where {cond} and tam>=? and huella is not null", (min_tam,)):
            grupos[(a["tam"], a["huella"])].append(a)
        for (tam, _), g in grupos.items():
            if len(g) < 2:
                continue
            repos = sorted({a["repo"] for a in g})
            h.append(_hallazgo(
                "archivo-duplicado" if tipo == "texto" else "activo-pesado-duplicado", sev,
                f"{os.path.basename(g[0]['ruta'])}: {len(g)} copias ({_fmt_bytes(tam)} c/u)",
                [_loc(a) for a in g[:12]],
                f"Repos: {', '.join(repos)}." + (" Huella parcial (tamaño + muestreo)." if g[0]["huella"].startswith("~") else ""),
                tam * (len(g) - 1)))
    return h


def zips_redundantes(con):
    h = []
    conocidos = defaultdict(set)
    for a in con.execute("select repo, ruta, tam from archivos where ext in ('.py','.sqlite','.sqlite3','.db','.sql','.md','.pt','.joblib','.ts')"):
        conocidos[(os.path.basename(a["ruta"]).lower(), a["tam"])].add(a["repo"])
    for z in con.execute("select * from archivos where ext='.zip'"):
        entradas = con.execute("select nombre, tam from zips where archivo_id=?", (z["id"],)).fetchall()
        if len(entradas) < 3:
            continue
        coinc, repos = 0, Counter()
        for e in entradas:
            r = conocidos.get((os.path.basename(e["nombre"]).lower(), e["tam"]))
            if r:
                coinc += 1
                repos.update(r)
        pct = coinc / len(entradas)
        if pct >= 0.3:
            h.append(_hallazgo(
                "zip-redundante", "info",
                f"{os.path.basename(z['ruta'])} ({_fmt_bytes(z['tam'])}) duplica {pct:.0%} de su contenido ya presente suelto",
                [_loc(z)], f"{coinc}/{len(entradas)} archivos relevantes coinciden (nombre+tamaño). Repos con coincidencias: "
                + ", ".join(f"{r} ({n})" for r, n in repos.most_common(3)) + ".",
                z["tam"]))
    return h


def errores_sintaxis(con):
    return [_hallazgo("archivo-ilegible", "error" if a["error"].startswith("sintaxis") else "info",
                      f"{a['ruta']}: {a['error']}", [_loc(a)])
            for a in con.execute("select * from archivos where error is not null")]


def relaciones_repos(con):
    """Evidencia verificable de relación entre repos: archivos y BDs idénticos, zips."""
    comparten = defaultdict(lambda: {"codigo": 0, "bd": 0, "zip": 0, "pesado": 0})
    grupos = defaultdict(set)
    for a in con.execute("select repo, tam, huella, tipo, esquema from archivos where huella is not null and tam>=200 and tipo!='conf'"):
        grupos[(a["tam"], a["huella"], a["tipo"], a["esquema"] is not None)].add(a["repo"])
    for (_, _, tipo, es_bd), repos in grupos.items():
        for a, b in combinations(sorted(repos), 2):
            clave = "bd" if es_bd else ("codigo" if tipo in ("codigo", "doc", "script", "sql") else "pesado")
            comparten[(a, b)][clave] += 1
    return comparten


def analizar(con, cfg):
    h = []
    h += errores_sintaxis(con)
    h += funciones_duplicadas(con, cfg)
    h += bds_duplicadas(con)
    h += archivos_duplicados(con)
    h += zips_redundantes(con)
    h.sort(key=lambda x: (SEVERIDADES[x["severidad"]], x["categoria"], -x["bytes"], -len(x["ubicaciones"])))
    for i, x in enumerate(h, 1):
        x["id"] = i
    return h


TITULOS = {
    "funcion-redefinida": "Funciones redefinidas en el mismo archivo",
    "carpeta-duplicada": "Carpetas que son copia una de otra",
    "funcion-duplicada": "Funciones duplicadas (cuerpo idéntico)",
    "funcion-divergente": "Funciones con el mismo nombre y distinta implementación",
    "bd-duplicada": "Bases de datos duplicadas",
    "bd-misma-estructura": "Bases de datos con la misma estructura",
    "tabla-esquema-distinto": "Tablas con esquema distinto entre BDs",
    "tabla-definida-varias-veces": "Tablas definidas varias veces",
    "archivo-duplicado": "Archivos de texto duplicados",
    "activo-pesado-duplicado": "Archivos pesados duplicados (modelos, datos, vídeo)",
    "zip-redundante": "Zips que duplican contenido suelto",
    "archivo-ilegible": "Archivos que no se pudieron analizar",
}


def resumen(hallazgos):
    c = Counter((x["severidad"]) for x in hallazgos)
    return {"error": c["error"], "aviso": c["aviso"], "info": c["info"], "total": len(hallazgos)}


def a_markdown(hallazgos, meta, max_por_categoria=15):
    r = resumen(hallazgos)
    desperdicio = sum(x["bytes"] for x in hallazgos if x["categoria"] in ("bd-duplicada", "activo-pesado-duplicado", "zip-redundante"))
    out = [
        "# Reporte de verificación del grafo", "",
        f"- Base: `{meta.get('base', '')}`",
        f"- Generado: {meta.get('fecha', '')}",
        f"- Hallazgos: **{r['error']} errores**, {r['aviso']} avisos, {r['info']} informativos",
        f"- Espacio potencialmente recuperable (BDs/activos/zips duplicados): {_fmt_bytes(desperdicio)}", "",
        "Severidad: **error** = probable bug; **aviso** = conviene revisar; **info** = contexto (copias entre repos, snapshots).", "",
    ]
    por_cat = defaultdict(list)
    for x in hallazgos:
        por_cat[x["categoria"]].append(x)
    orden = sorted(por_cat, key=lambda c: (min(SEVERIDADES[x["severidad"]] for x in por_cat[c]), c))
    out += ["| Categoría | Severidad máx. | Hallazgos |", "|---|---|---|"]
    for c in orden:
        sev = min((x["severidad"] for x in por_cat[c]), key=lambda s: SEVERIDADES[s])
        out.append(f"| {TITULOS.get(c, c)} | {sev} | {len(por_cat[c])} |")
    for c in orden:
        lista = por_cat[c]
        out += ["", f"## {TITULOS.get(c, c)} ({len(lista)})", ""]
        for x in lista[:max_por_categoria]:
            extra = f" — {_fmt_bytes(x['bytes'])} recuperables" if x["bytes"] else ""
            out.append(f"- **[{x['severidad']}] #{x['id']}** {x['titulo']}{extra}")
            if x["detalle"]:
                out.append(f"  - {x['detalle']}")
            for u in x["ubicaciones"][:6]:
                out.append(f"  - `{u['repo']}/{u['ruta']}`" + (f":{u['linea']}" if u.get("linea") else ""))
            if len(x["ubicaciones"]) > 6:
                out.append(f"  - … y {len(x['ubicaciones']) - 6} más")
        if len(lista) > max_por_categoria:
            out.append(f"\n_… {len(lista) - max_por_categoria} hallazgos más en `reporte.json`._")
    return "\n".join(out) + "\n"
