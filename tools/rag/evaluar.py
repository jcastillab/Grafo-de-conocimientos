"""Evalúa la calidad de la recuperación con casos {consulta, esperado:[subcadenas de ruta]}."""

import json

from tools.rag.busqueda import buscar


def evaluar(con, casos, k=5):
    filas, aciertos, mrr = [], 0, 0.0
    for caso in casos:
        res = buscar(con, caso["consulta"], k=k, repo=caso.get("repo"))
        pos = next((i for i, r in enumerate(res, 1)
                    if any(e.lower() in (f"{r['repo']}/{r['ruta']} {r['titulo']} " + " ".join(r["tambien_en"])).lower()
                           for e in caso["esperado"])), None)
        aciertos += pos is not None
        mrr += 1 / pos if pos else 0
        filas.append((caso["consulta"], pos, [f"{r['repo']}/{r['ruta']}" for r in res[:3]]))
    n = max(1, len(casos))
    return {"casos": len(casos), f"acierto@{k}": round(aciertos / n, 3), "mrr": round(mrr / n, 3), "detalle": filas}


def cargar(ruta):
    return json.loads(open(ruta, encoding="utf-8").read())
