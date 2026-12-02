"""Recuperación: BM25 (FTS5) con identificadores separados, deduplicación y citas."""

import os
import re
import sqlite3

from tools.rag import vectores
from tools.rag.indice import es_ruta_test, partir_identificadores

VACIAS = {
    "el", "la", "los", "las", "un", "una", "de", "del", "en", "y", "o", "que", "se", "es", "por", "con",
    "para", "como", "donde", "cual", "cuales", "hay", "esta", "este", "the", "a", "of", "to", "and", "in",
}
PESOS = {"titulo": 10.0, "ident": 1.0, "texto": 0.5, "ruta": 4.0}  # orden de columnas del FTS (afinado con `grafo evaluar`)


def _terminos(consulta):
    palabras = []
    for p in re.findall(r"[\w]+", partir_identificadores(consulta) + " " + consulta.lower()):
        if len(p) > 1 and p not in VACIAS and p not in palabras:
            palabras.append(p)
    return palabras[:16]


def _variantes(t):
    """Singular/plural y sufijos habituales del español."""
    v = {t}
    if t.endswith("ciones"):
        v.add(t[:-6] + "cion")
    elif t.endswith("es") and len(t) > 4:
        v.add(t[:-2])
    if t.endswith("s") and len(t) > 3:
        v.add(t[:-1])
    if t.endswith("cion") and len(t) > 6:
        v.add(t[:-4])
    return v


def _sinonimos():
    try:
        from tools.rag import config
        grupos = config.cargar()["sinonimos"]
    except Exception:  # noqa: BLE001
        grupos = []
    indice = {}
    for g in grupos:
        for t in g:
            if " " not in t:
                indice.setdefault(t.lower(), set()).update(x for x in g if " " not in x)
    return indice


def _grupos(terminos):
    sin = _sinonimos()
    grupos = []
    for t in terminos:
        alt = set()
        for v in _variantes(t):
            alt.add(v)
            alt |= sin.get(v, set())
        grupos.append(sorted(alt))
    return grupos


def _consulta_fts(terminos, modo):
    partes = []
    for alt in _grupos(terminos):
        formas = [f'"{a}"*' if len(a) >= 3 else f'"{a}"' for a in alt]
        partes.append("(" + " OR ".join(formas) + ")")
    return (" AND " if modo == "and" else " OR ").join(partes)


PENALIZAR = re.compile(r"(^|/)(legacy|historico|anterior|backup|old|deprecated)[^/]*/|interfaz_anterior|frontend_anterior|entrega_", re.I)


def _factor(ruta):
    f = 1.0
    if es_ruta_test(ruta):
        f *= 0.6
    if PENALIZAR.search(ruta):
        f *= 0.75
    return f


INTENCION_BD = re.compile(r"(tablas?|columnas?|esquema|schema|base de datos|bd|sqlite|table|database)", re.I)


def buscar(con, consulta, k=8, repo=None, tipo=None):
    """BM25 sobre el índice. Si la pregunta trata de tablas/BD, reserva sitio para esquemas."""
    if not tipo and INTENCION_BD.search(consulta):
        bd = _buscar(con, consulta, 3, repo, "bd")
        resto = _buscar(con, consulta, k + 3, repo, None)
        vistos = {(r["repo"], r["ruta"], r["linea"], r["titulo"]) for r in bd}
        return (bd + [r for r in resto if (r["repo"], r["ruta"], r["linea"], r["titulo"]) not in vistos])[:k]
    return _buscar(con, consulta, k, repo, tipo)


def _buscar(con, consulta, k, repo, tipo):
    terminos = _terminos(consulta)
    if not terminos:
        return []
    filtros, params = "", []
    if repo:
        filtros += " and c.repo = ? collate nocase"
        params.append(repo)
    if tipo:
        filtros += " and c.tipo = ?"
        params.append(tipo)
    sql = ("select c.*, bm25(fts, ?, ?, ?, ?) as puntaje from fts join chunks c on c.id = fts.rowid "
           f"where fts match ?{filtros} order by puntaje limit ?")
    pesos = (PESOS["titulo"], PESOS["ident"], PESOS["texto"], PESOS["ruta"])
    # Fusión de rangos (RRF): lo que cumple TODOS los términos (AND) sube, pero lo que
    # solo cumple algunos (OR) sigue pudiendo aparecer si es muy específico.
    rrf, por_id = {}, {}
    for modo in ("and", "or"):
        try:
            nuevas = con.execute(sql, (*pesos, _consulta_fts(terminos, modo), *params, k * 6)).fetchall()
        except sqlite3.OperationalError:
            continue
        nuevas = sorted(nuevas, key=lambda f: f["puntaje"] * _factor(f["ruta"]))
        for rango, f in enumerate(nuevas):
            por_id[f["id"]] = f
            rrf[f["id"]] = rrf.get(f["id"], 0.0) + 1.0 / (30 + rango)
        if len(terminos) == 1:
            break
    # Semántica (opcional): los vecinos por embeddings entran en la misma fusión.
    if not os.environ.get("GRAFO_SIN_EMBEDDINGS"):
        try:
            from tools.rag import config
            cfg = config.cargar()
        except Exception:  # noqa: BLE001
            cfg = {}
        peso = float(os.environ.get("GRAFO_PESO_EMBEDDINGS") or (cfg.get("embeddings") or {}).get("peso", 1.5))
        vecinos = vectores.similares(con, cfg, consulta, k=k * 8)
        if vecinos:
            por_sim = {i: sc for i, sc in vecinos}
            marcas = ",".join("?" * len(por_sim))
            extra = ""
            ps = list(por_sim)
            if repo:
                extra += " and repo = ? collate nocase"
                ps.append(repo)
            if tipo:
                extra += " and tipo = ?"
                ps.append(tipo)
            filas_v = {f["id"]: f for f in con.execute(f"select *, 0.0 as puntaje from chunks where id in ({marcas}){extra}", ps)}
            ordenados = sorted(filas_v, key=lambda i: -por_sim[i] * _factor(filas_v[i]["ruta"]))
            for rango, i in enumerate(ordenados):
                por_id.setdefault(i, filas_v[i])
                rrf[i] = rrf.get(i, 0.0) + peso / (30 + rango)
    filas = [por_id[i] for i in sorted(rrf, key=lambda i: -rrf[i])]
    # Deduplicar por contenido idéntico (copias entre repos o corridas) y citar dónde más aparece.
    grupos, orden = {}, []
    for f in filas:
        if f["hash"] in grupos:
            grupos[f["hash"]]["tambien"].append(f"{f['repo']}/{f['ruta']}")
            continue
        grupos[f["hash"]] = {"fila": f, "tambien": []}
        orden.append(f["hash"])
    resultados = []
    for h in orden[:k]:
        f, tambien = grupos[h]["fila"], grupos[h]["tambien"]
        resultados.append({
            "repo": f["repo"], "ruta": f["ruta"], "linea": f["linea"], "tipo": f["tipo"],
            "titulo": f["titulo"], "texto": f["texto"], "puntaje": round(-f["puntaje"], 3),
            "tambien_en": tambien[:5], "n_copias": len(tambien),
        })
    return resultados


def formatear(resultados, max_texto=700):
    if not resultados:
        return "Sin resultados. Prueba otros términos, quita filtros o ejecuta `actualizar`."
    out = []
    for i, r in enumerate(resultados, 1):
        cita = f"{r['repo']}/{r['ruta']}:{r['linea']}"
        out.append(f"[{i}] ({r['tipo']}) {r['titulo']}\n    {cita}")
        texto = r["texto"].strip()
        if len(texto) > max_texto:
            texto = texto[:max_texto].rstrip() + " …"
        out.append("    " + texto.replace("\n", "\n    "))
        if r["n_copias"]:
            out.append(f"    (contenido idéntico también en {r['n_copias']} lugar(es): {', '.join(r['tambien_en'][:3])})")
    return "\n".join(out)


def contexto(con, consulta, k=6, max_chars=6000, repo=None):
    """Paquete de contexto listo para pegar en un prompt, con citas verificables."""
    out, usado = [f"# Contexto recuperado para: {consulta}", ""], 0
    for i, r in enumerate(buscar(con, consulta, k=k, repo=repo), 1):
        bloque = f"## [{i}] {r['titulo']}\nFuente: `{r['repo']}/{r['ruta']}:{r['linea']}` ({r['tipo']})\n\n{r['texto'][:1500]}\n"
        if r["n_copias"]:
            bloque += f"\n_Copia idéntica también en: {', '.join(r['tambien_en'][:3])}_\n"
        if usado + len(bloque) > max_chars and i > 1:
            break
        out.append(bloque)
        usado += len(bloque)
    return "\n".join(out)


def simbolo(con, nombre):
    filas = con.execute(
        "select repo, ruta, linea, tipo, calificado, firma, n_lineas, hash from simbolos "
        "where nombre = ? collate nocase or calificado = ? collate nocase order by repo, ruta", (nombre, nombre)).fetchall()
    return [dict(f) for f in filas]


def esquema(con, tabla=None):
    if tabla:
        filas = con.execute(
            "select repo, ruta, origen, tabla, columnas, filas from bd where tabla = ? collate nocase order by repo, ruta", (tabla,)).fetchall()
    else:
        filas = con.execute(
            "select tabla, count(*) as n, count(distinct firma) as variantes, group_concat(distinct repo) as repos "
            "from bd group by tabla collate nocase order by n desc").fetchall()
    return [dict(f) for f in filas]
