"""Recuperación: BM25 (FTS5) con identificadores separados, deduplicación y citas."""

import re
import sqlite3

from tools.rag.indice import partir_identificadores

VACIAS = {
    "el", "la", "los", "las", "un", "una", "de", "del", "en", "y", "o", "que", "se", "es", "por", "con",
    "para", "como", "donde", "cual", "cuales", "hay", "esta", "este", "the", "a", "of", "to", "and", "in",
}
PESOS = {"titulo": 6.0, "ident": 3.0, "texto": 1.0, "ruta": 1.5}  # orden de columnas del FTS


def _terminos(consulta):
    palabras = []
    for p in re.findall(r"[\w]+", partir_identificadores(consulta) + " " + consulta.lower()):
        if len(p) > 1 and p not in VACIAS and p not in palabras:
            palabras.append(p)
    return palabras[:16]


def _consulta_fts(terminos, modo):
    partes = [f'"{t}"*' if len(t) >= 3 else f'"{t}"' for t in terminos]
    return (" AND " if modo == "and" else " OR ").join(partes)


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
    filas = []
    # Primero exige todos los términos; si hay pocos resultados, relaja a OR.
    for modo in ("and", "or"):
        if len(filas) >= k and modo == "or":
            break
        try:
            nuevas = con.execute(sql, (*pesos, _consulta_fts(terminos, modo), *params, k * 6)).fetchall()
        except sqlite3.OperationalError:
            continue
        vistos = {f["id"] for f in filas}
        filas += [f for f in nuevas if f["id"] not in vistos]
        if modo == "and" and len(terminos) == 1:
            break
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
