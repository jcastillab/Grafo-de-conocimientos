"""Embeddings opcionales (fastembed + numpy en .grafo/venv) para búsqueda semántica.

Sin esas dependencias todo sigue funcionando con BM25. Los vectores se guardan en
la tabla `vec` del índice (float32 normalizado) y se comparan por producto
escalar; para decenas de miles de fragmentos es instantáneo, sin base vectorial.
"""

import os
import subprocess
import sys
import time

from tools.rag.config import DATOS, RAIZ

MODELO_DEFECTO = "jinaai/jina-embeddings-v2-base-es"
MAX_CARACTERES = 700
_cache = {"modelo": None, "nombre": None, "matriz": None, "ids": None, "n": None}


def python_venv():
    return DATOS / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def disponible():
    try:
        import numpy  # noqa: F401
        import fastembed  # noqa: F401
        return True
    except ImportError:
        return False


def nombre_modelo(cfg):
    return os.environ.get("GRAFO_MODELO_EMBEDDINGS") or (cfg.get("embeddings") or {}).get("modelo") or MODELO_DEFECTO


def _modelo(nombre):
    if _cache["nombre"] != nombre:
        from fastembed import TextEmbedding
        carpeta = os.environ.get("GRAFO_MODELOS") or str(DATOS / "modelos")
        os.makedirs(carpeta, exist_ok=True)
        _cache.update(modelo=TextEmbedding(model_name=nombre, cache_dir=carpeta), nombre=nombre, matriz=None)
    return _cache["modelo"]


def asegurar_tabla(con):
    con.execute("create table if not exists vec(chunk_id integer primary key, v blob)")


def texto_chunk(titulo, texto):
    return (titulo + "\n" + texto)[:MAX_CARACTERES]


def indexar(con, cfg, log=lambda *_: None, limite=None):
    """Embebe los fragmentos que aún no tienen vector. Devuelve cuántos únicos embebió."""
    import numpy as np
    nombre = nombre_modelo(cfg)
    asegurar_tabla(con)
    previo = con.execute("select v from meta where k='modelo_embeddings'").fetchone()
    if previo and previo["v"] != nombre:
        log(f"  embeddings: cambia el modelo ({previo['v']} -> {nombre}); se recalculan todos")
        con.execute("delete from vec")
    pendientes = con.execute(
        "select c.id, c.hash, c.titulo, c.texto from chunks c left join vec v on v.chunk_id=c.id where v.chunk_id is null").fetchall()
    if not pendientes:
        con.execute("insert or replace into meta values('modelo_embeddings', ?)", (nombre,))
        con.commit()
        return 0
    # Un solo vector por contenido idéntico (copias entre repos, corridas de BD).
    por_hash = {}
    for p in pendientes:
        por_hash.setdefault(p["hash"], []).append(p)
    # Reaprovecha vectores de contenido idéntico ya calculado.
    existentes = {r["hash"]: r["v"] for r in con.execute(
        "select c.hash, v.v from vec v join chunks c on c.id=v.chunk_id") if r["hash"] in por_hash}
    nuevos = [h for h in por_hash if h not in existentes]
    if limite:
        nuevos = nuevos[:limite]
    log(f"  embeddings: {len(nuevos)} fragmentos únicos por calcular (modelo {nombre})")
    modelo = _modelo(nombre)
    inicio, hecho = time.time(), 0
    for i in range(0, len(nuevos), 256):
        lote = nuevos[i:i + 256]
        textos = [texto_chunk(por_hash[h][0]["titulo"], por_hash[h][0]["texto"]) for h in lote]
        vectores = list(modelo.passage_embed(textos, batch_size=32)) if hasattr(modelo, "passage_embed") else list(modelo.embed(textos))
        for h, v in zip(lote, vectores):
            v = np.asarray(v, dtype="float32")
            v /= (np.linalg.norm(v) or 1.0)
            existentes[h] = v.tobytes()
        hecho += len(lote)
        if (i // 256) % 5 == 0:
            log(f"    {hecho}/{len(nuevos)} ({hecho / max(1e-9, time.time() - inicio):.0f}/s)")
        con.executemany("insert or replace into vec(chunk_id, v) values(?,?)",
                        [(p["id"], existentes[h]) for h in lote for p in por_hash[h]])
        con.commit()
    for h, v in existentes.items():
        if h in por_hash and h not in nuevos:
            con.executemany("insert or replace into vec(chunk_id, v) values(?,?)", [(p["id"], v) for p in por_hash[h]])
    con.execute("insert or replace into meta values('modelo_embeddings', ?)", (nombre,))
    con.commit()
    _cache["matriz"] = None
    return len(nuevos)


def _matriz(con):
    import numpy as np
    n = con.execute("select count(*) from vec").fetchone()[0]
    if _cache["matriz"] is not None and _cache["n"] == n:
        return _cache["ids"], _cache["matriz"]
    filas = con.execute("select chunk_id, v from vec").fetchall()
    if not filas:
        return None, None
    ids = np.fromiter((f["chunk_id"] for f in filas), dtype="int64", count=len(filas))
    matriz = np.vstack([np.frombuffer(f["v"], dtype="float32") for f in filas])
    _cache.update(ids=ids, matriz=matriz, n=n)
    return ids, matriz


def similares(con, cfg, consulta, k=60):
    """[(chunk_id, similitud)] por coseno, o [] si no hay vectores/dependencias."""
    if not disponible():
        return []
    try:
        asegurar_tabla(con)
        ids, matriz = _matriz(con)
        if matriz is None:
            return []
        import numpy as np
        modelo = _modelo(nombre_modelo(cfg))
        q = list(modelo.query_embed([consulta]))[0] if hasattr(modelo, "query_embed") else list(modelo.embed([consulta]))[0]
        q = np.asarray(q, dtype="float32")
        q /= (np.linalg.norm(q) or 1.0)
        if matriz.shape[1] != q.shape[0]:
            return []
        puntajes = matriz @ q
        top = np.argpartition(-puntajes, min(k, len(puntajes) - 1))[:k]
        top = top[np.argsort(-puntajes[top])]
        return [(int(ids[i]), float(puntajes[i])) for i in top]
    except Exception as e:  # noqa: BLE001  (la búsqueda léxica debe sobrevivir)
        print(f"aviso: embeddings no disponibles: {e}", file=sys.stderr)
        return []


def instalar(cfg, log=print):
    """Crea .grafo/venv, instala fastembed y descarga el modelo. Devuelve el python del venv."""
    py = python_venv()
    if not py.is_file():
        log(f"Creando entorno en {py.parent.parent} …")
        subprocess.run([sys.executable, "-m", "venv", str(py.parent.parent)], check=True)
    log("Instalando fastembed (onnxruntime + numpy) …")
    subprocess.run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", "fastembed"], check=True)
    log(f"Descargando el modelo {nombre_modelo(cfg)} …")
    subprocess.run([str(py), "-c",
                    "import sys; sys.path.insert(0, sys.argv[1]);"
                    "from tools.rag.vectores import _modelo; list(_modelo(sys.argv[2]).embed(['prueba']))",
                    str(RAIZ), nombre_modelo(cfg)], check=True)
    return py
