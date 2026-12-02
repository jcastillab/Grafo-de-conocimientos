"""Grafo de conocimientos + RAG local sobre todos los repositorios de una carpeta base.

Comandos (todo con la biblioteca estándar de Python 3.9+):

  actualizar   Re-escanea la carpeta base (detecta repos nuevos), actualiza el índice,
               el reporte de problemas y grafo.html.      grafo actualizar
  verificar    Muestra los problemas detectados (duplicados, errores).
  buscar       Recupera fragmentos relevantes con cita.   grafo buscar "tabla conteo"
  contexto     Igual, pero como paquete de contexto para un prompt.
  simbolo      Dónde se define una función/clase.
  esquema      Tablas de BD conocidas (o columnas de una tabla).
  repos        Repositorios indexados.
  agregar      Clona un repo (URL git) en la carpeta base y lo indexa.
  vigilar      Actualiza en bucle cada N segundos.
  estado       Resumen del índice.
  hook-sesion  Uso interno de hooks: resumen breve + actualización en segundo plano.

Los datos generados viven en .grafo/ (no se versiona; se regenera con `actualizar`).
"""

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from tools.rag import config  # noqa: E402

USAN_EMBEDDINGS = {"actualizar", "buscar", "contexto", "evaluar", "embeddings", "agregar", "vigilar"}


def _reejecutar_en_venv():
    """Si existe .grafo/venv (embeddings instalados), ejecuta el comando con su Python."""
    if os.environ.get("GRAFO_EN_VENV") or len(sys.argv) < 2 or sys.argv[1] not in USAN_EMBEDDINGS:
        return
    if sys.argv[1] == "embeddings" and len(sys.argv) > 2 and sys.argv[2] == "instalar":
        return
    py = config.DATOS / "venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if py.is_file() and Path(sys.executable).resolve() != py.resolve():
        r = subprocess.run([str(py), str(Path(__file__).resolve()), *sys.argv[1:]], env={**os.environ, "GRAFO_EN_VENV": "1"})
        sys.exit(r.returncode)


_reejecutar_en_venv()
from tools.rag import analisis, busqueda, evaluar, indice, panel, vectores, vista  # noqa: E402

for flujo in (sys.stdout, sys.stderr):
    try:
        flujo.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass


def _log(silencioso):
    return (lambda *a: None) if silencioso else (lambda *a: print(*a, file=sys.stderr))


def _meta(con, clave, defecto=None):
    try:
        f = con.execute("select v from meta where k=?", (clave,)).fetchone()
    except Exception:  # noqa: BLE001
        return defecto
    return f["v"] if f else defecto


def _edad_minutos(con):
    t = _meta(con, "ultima_actualizacion")
    return (time.time() - float(t)) / 60 if t else None


def _con_indice(requerido=True):
    con = indice.abrir(solo_lectura=True)
    if _meta(con, "ultima_actualizacion") is None:
        if requerido:
            sys.exit("El índice está vacío. Ejecuta primero: grafo actualizar")
    return con


def cmd_actualizar(args):
    cfg = config.cargar(args.base)
    if args.base:
        config.guardar_base_local(args.base)
    log = _log(args.silencioso)
    if args.si_obsoleto is not None:
        con = indice.abrir(solo_lectura=True)
        edad = _edad_minutos(con)
        con.close()
        if edad is not None and edad < args.si_obsoleto:
            log(f"Índice reciente ({edad:.0f} min); nada que hacer.")
            return 0
    inicio = time.time()
    con, cambios = indice.actualizar(cfg, forzar=args.forzar, solo=args.repo, log=log)
    if not args.sin_embeddings and vectores.disponible() and os.environ.get("GRAFO_SIN_EMBEDDINGS") is None:
        try:
            vectores.indexar(con, cfg, log=log)
        except Exception as e:  # noqa: BLE001
            print(f"aviso: embeddings omitidos: {e}", file=sys.stderr)
    hallazgos = analisis.analizar(con, cfg)
    meta = {"base": str(cfg["base_abs"]), "fecha": datetime.now().strftime("%Y-%m-%d %H:%M")}
    config.DATOS.mkdir(exist_ok=True)
    (config.DATOS / "reporte.json").write_text(json.dumps({"meta": meta, "hallazgos": hallazgos}, ensure_ascii=False), encoding="utf-8")
    (config.DATOS / "reporte.md").write_text(analisis.a_markdown(hallazgos, meta), encoding="utf-8")
    resumen = analisis.resumen(hallazgos)
    salida = None
    if not args.sin_html:
        try:
            salida = vista.generar(con, cfg, log=log)
        except Exception as e:  # noqa: BLE001
            print(f"aviso: no se pudo generar grafo.html: {e}", file=sys.stderr)
        try:
            panel.generar(con, hallazgos, meta, log=log)
        except Exception as e:  # noqa: BLE001
            print(f"aviso: no se pudo generar panel.html: {e}", file=sys.stderr)
    nrepos = con.execute("select count(*) from repos").fetchone()[0]
    narch = con.execute("select count(*) from archivos").fetchone()[0]
    nsim = con.execute("select count(*) from simbolos").fetchone()[0]
    print(f"OK en {time.time() - inicio:.0f}s: {nrepos} repos, {narch} archivos, {nsim} símbolos, {cambios} cambios.")
    print(f"Problemas: {resumen['error']} errores, {resumen['aviso']} avisos, {resumen['info']} informativos "
          f"-> {config.DATOS / 'reporte.md'}")
    if salida:
        print(f"Grafo: {salida}")
    return 0


def cmd_panel(args):
    """Regenera el panel desde el índice y el reporte existentes (sin reindexar)."""
    ruta = config.DATOS / "reporte.json"
    if not ruta.is_file():
        sys.exit("No hay reporte. Ejecuta: grafo actualizar")
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    con = indice.abrir(solo_lectura=True)
    salida = panel.generar(con, datos["hallazgos"], datos["meta"], artifact=args.artifact)
    if args.copiar:
        destino = Path(args.copiar)
        destino.mkdir(parents=True, exist_ok=True)
        (destino / "index.html").write_bytes(salida.read_bytes())
        print(f"Copia para compartir: {destino / 'index.html'}")
    return 0


def cmd_verificar(args):
    ruta = config.DATOS / "reporte.json"
    if not ruta.is_file():
        sys.exit("No hay reporte. Ejecuta: grafo actualizar")
    datos = json.loads(ruta.read_text(encoding="utf-8"))
    h = [x for x in datos["hallazgos"]
         if (not args.severidad or x["severidad"] in args.severidad)
         and (not args.categoria or x["categoria"] in args.categoria)]
    if args.json:
        print(json.dumps(h, ensure_ascii=False, indent=2))
    else:
        print(analisis.a_markdown(h, datos["meta"], max_por_categoria=args.max))
    return 1 if args.fallar_si_error and any(x["severidad"] == "error" for x in h) else 0


def cmd_buscar(args):
    con = _con_indice()
    r = busqueda.buscar(con, " ".join(args.consulta), k=args.k, repo=args.repo, tipo=args.tipo)
    print(json.dumps(r, ensure_ascii=False, indent=2) if args.json else busqueda.formatear(r))
    return 0


def cmd_contexto(args):
    con = _con_indice()
    print(busqueda.contexto(con, " ".join(args.consulta), k=args.k, max_chars=args.max_chars, repo=args.repo))
    return 0


def cmd_simbolo(args):
    filas = busqueda.simbolo(_con_indice(), args.nombre)
    if args.json:
        print(json.dumps(filas, ensure_ascii=False, indent=2))
    for f in filas if not args.json else []:
        print(f"{f['repo']}/{f['ruta']}:{f['linea']}  {f['tipo']} {f['calificado']}  [{f['n_lineas']} líneas] {f['firma']}")
    if not filas:
        print("Sin definiciones con ese nombre.")
    return 0


def cmd_esquema(args):
    filas = busqueda.esquema(_con_indice(), args.tabla)
    if args.json:
        print(json.dumps(filas, ensure_ascii=False, indent=2))
    elif args.tabla:
        for f in filas:
            print(f"{f['repo']}/{f['ruta']}  ({f['origen']}, filas={f['filas']})\n    {f['columnas']}")
    else:
        for f in filas:
            print(f"{f['tabla']:<40} {f['n']:>4} definiciones, {f['variantes']} variante(s)  [{f['repos']}]")
    return 0


def cmd_evaluar(args):
    ruta = Path(args.casos) if args.casos else config.DATOS / "casos.json"
    if not ruta.is_file():
        sys.exit(f"No existe {ruta}. Formato: [{{\"consulta\": \"...\", \"esperado\": [\"subcadena de ruta\"]}}]")
    r = evaluar.evaluar(_con_indice(), evaluar.cargar(ruta), k=args.k)
    for consulta, pos, top in r["detalle"]:
        print(f"{'OK ' if pos else 'FALLA'} {('#%d' % pos) if pos else '  '}  {consulta}" + ("" if pos else f"   -> {top}"))
    print(f"casos={r['casos']} acierto@{args.k}={r[f'acierto@{args.k}']} mrr={r['mrr']}")
    return 0 if r[f"acierto@{args.k}"] >= args.minimo else 1


def cmd_embeddings(args):
    cfg = config.cargar()
    if args.accion == "instalar":
        if args.modelo:
            datos = json.loads((config.RAIZ / "grafo.config.json").read_text(encoding="utf-8")) if (config.RAIZ / "grafo.config.json").is_file() else {}
            datos.setdefault("embeddings", {})["modelo"] = args.modelo
            (config.RAIZ / "grafo.config.json").write_text(json.dumps(datos, indent=2, ensure_ascii=False) + chr(10), encoding="utf-8")
            cfg = config.cargar()
        py = vectores.instalar(cfg, log=lambda *a: print(*a, file=sys.stderr))
        return subprocess.run([str(py), str(Path(__file__).resolve()), "embeddings", "calcular"],
                              env={**os.environ, "GRAFO_EN_VENV": "1"}).returncode
    if not vectores.disponible():
        print("Embeddings no instalados. Ejecuta: grafo embeddings instalar")
        return 0 if args.accion == "estado" else 1
    con = indice.abrir()
    if args.accion == "calcular":
        n = vectores.indexar(con, cfg, log=_log(False))
        print(f"Vectores listos ({n} fragmentos únicos nuevos).")
    vectores.asegurar_tabla(con)
    print(f"Modelo: {vectores.nombre_modelo(cfg)} · vectores: {con.execute('select count(*) from vec').fetchone()[0]} "
          f"de {con.execute('select count(*) from chunks').fetchone()[0]} fragmentos")
    return 0


def cmd_repos(args):
    con = _con_indice()
    for r in con.execute("select * from repos order by nombre collate nocase"):
        print(f"{r['nombre']:<28} {r['n_indexados']:>6} archivos  rama={r['rama'] or '-':<14} remoto={r['remoto'] or '-'}")
    return 0


def cmd_estado(args):
    con = _con_indice(requerido=False)
    edad = _edad_minutos(con)
    if edad is None:
        print("Sin índice. Ejecuta: grafo actualizar")
        return 0
    cfg = config.cargar()
    conocidos = {r["nombre"] for r in con.execute("select nombre from repos")}
    en_disco = {d.name for d in indice.descubrir_repos(cfg)}
    print(f"Base: {_meta(con, 'base')}\nÚltima actualización: hace {edad:.0f} min")
    if en_disco - conocidos:
        print("Repos nuevos sin indexar: " + ", ".join(sorted(en_disco - conocidos)) + "  -> grafo actualizar")
    if conocidos - en_disco:
        print("Repos eliminados aún en el índice: " + ", ".join(sorted(conocidos - en_disco)))
    ruta = config.DATOS / "reporte.json"
    if ruta.is_file():
        print("Problemas:", analisis.resumen(json.loads(ruta.read_text(encoding="utf-8"))["hallazgos"]))
    return 0


def cmd_agregar(args):
    cfg = config.cargar(args.base)
    fuente = args.fuente
    base = cfg["base_abs"]
    if "://" in fuente or fuente.startswith("git@") or fuente.endswith(".git"):
        nombre = args.nombre or fuente.rstrip("/").split("/")[-1].removesuffix(".git")
        destino = base / nombre
        if destino.exists():
            sys.exit(f"Ya existe {destino}. Elige otro --nombre o actualiza con: grafo actualizar")
        print(f"Clonando {fuente} -> {destino}", file=sys.stderr)
        r = subprocess.run(["git", "clone", fuente, str(destino)])
        if r.returncode != 0:
            return r.returncode
    else:
        ruta = Path(fuente).resolve()
        if not ruta.is_dir():
            sys.exit(f"No existe la carpeta: {ruta}")
        if ruta.parent != base:
            sys.exit(f"{ruta} no está directamente dentro de la base ({base}). Muévela o cópiala allí; "
                     "no se crean enlaces ni copias automáticamente.")
    return cmd_actualizar(argparse.Namespace(base=args.base, forzar=False, si_obsoleto=None, sin_html=False,
                                             silencioso=False, repo=None, sin_embeddings=False))


def cmd_vigilar(args):
    print(f"Vigilando cada {args.cada}s (Ctrl+C para salir).", file=sys.stderr)
    try:
        while True:
            cmd_actualizar(argparse.Namespace(base=args.base, forzar=False, si_obsoleto=None, sin_html=False,
                                              silencioso=True, repo=None, sin_embeddings=False))
            time.sleep(args.cada)
    except KeyboardInterrupt:
        return 0


def cmd_hook_sesion(args):
    """Salida breve (se inyecta como contexto) y actualización en segundo plano si hace falta."""
    try:
        cfg = config.cargar()
        con = indice.abrir(solo_lectura=True)
        edad = _edad_minutos(con)
        minimo = cfg["min_minutos_actualizacion"]
        bloqueo = config.DATOS / "actualizar.lock"
        en_curso = bloqueo.is_file() and time.time() - bloqueo.stat().st_mtime < 7200
        lanzado = False
        if (edad is None or edad >= minimo) and not en_curso and cfg["base_abs"].is_dir():
            config.DATOS.mkdir(exist_ok=True)
            bloqueo.write_text(str(os.getpid()), encoding="utf-8")
            comando = [sys.executable, str(Path(__file__).resolve()), "actualizar", "--silencioso", "--liberar-bloqueo"]
            kw = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "stdin": subprocess.DEVNULL}
            if os.name == "nt":
                kw["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
            else:
                kw["start_new_session"] = True
            subprocess.Popen(comando, **kw)
            lanzado = True
        if edad is None:
            print("[grafo] Índice aún no creado; se genera en segundo plano. Consulta con `grafo buscar` en unos minutos.")
            return 0
        resumen = ""
        ruta = config.DATOS / "reporte.json"
        if ruta.is_file():
            r = analisis.resumen(json.loads(ruta.read_text(encoding="utf-8"))["hallazgos"])
            resumen = f" Problemas detectados: {r['error']} errores, {r['aviso']} avisos (grafo verificar)."
        nrepos = con.execute("select count(*) from repos").fetchone()[0]
        extra = " Actualizando en segundo plano." if lanzado else ""
        print(f"[grafo] RAG disponible: {nrepos} repos indexados (hace {edad:.0f} min). "
              f"Usa `grafo buscar \"…\"` / `grafo contexto \"…\"` antes de explorar a ciegas.{resumen}{extra}")
    except Exception as e:  # noqa: BLE001  (un hook nunca debe romper la sesión)
        print(f"[grafo] no disponible: {e}")
    return 0


def main():
    p = argparse.ArgumentParser(prog="grafo", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("actualizar", help="reescanea e indexa todos los repos")
    a.add_argument("--base", help="carpeta que contiene los repositorios (se recuerda en .grafo/local.json)")
    a.add_argument("--forzar", action="store_true", help="reindexa todo, ignorando la caché de mtime")
    a.add_argument("--repo", action="append", help="solo este repo (repetible)")
    a.add_argument("--si-obsoleto", type=float, metavar="MIN", help="no hace nada si el índice tiene menos de MIN minutos")
    a.add_argument("--sin-html", action="store_true")
    a.add_argument("--sin-embeddings", action="store_true", help="no calcula vectores semánticos")
    a.add_argument("--silencioso", action="store_true")
    a.add_argument("--liberar-bloqueo", action="store_true", help=argparse.SUPPRESS)
    a.set_defaults(fn=cmd_actualizar)

    pn = sub.add_parser("panel", help="regenera el panel interactivo (.grafo/panel.html) sin reindexar")
    pn.add_argument("--copiar", metavar="CARPETA", help="copia el panel como index.html para compartirlo (intranet, Pages, unidad de red)")
    pn.add_argument("--artifact", metavar="ARCHIVO", help="escribe además la página lista para publicar como Artifact")
    pn.set_defaults(fn=cmd_panel)
    v = sub.add_parser("verificar", help="muestra duplicados y errores")
    v.add_argument("--severidad", action="append", choices=["error", "aviso", "info"])
    v.add_argument("--categoria", action="append")
    v.add_argument("--max", type=int, default=15, help="máx. hallazgos por categoría")
    v.add_argument("--json", action="store_true")
    v.add_argument("--fallar-si-error", action="store_true")
    v.set_defaults(fn=cmd_verificar)

    for nombre, fn, ayuda in (("buscar", cmd_buscar, "búsqueda con citas"), ("contexto", cmd_contexto, "paquete de contexto")):
        b = sub.add_parser(nombre, help=ayuda)
        b.add_argument("consulta", nargs="+")
        b.add_argument("-k", type=int, default=8 if nombre == "buscar" else 6)
        b.add_argument("--repo")
        if nombre == "buscar":
            b.add_argument("--tipo", choices=["codigo", "doc", "bd", "sql", "conf", "script", "modulo", "zip"])
            b.add_argument("--json", action="store_true")
        else:
            b.add_argument("--max-chars", type=int, default=6000)
        b.set_defaults(fn=fn)

    s = sub.add_parser("simbolo", help="dónde se define una función o clase")
    s.add_argument("nombre")
    s.add_argument("--json", action="store_true")
    s.set_defaults(fn=cmd_simbolo)

    e = sub.add_parser("esquema", help="tablas de BD conocidas")
    e.add_argument("tabla", nargs="?")
    e.add_argument("--json", action="store_true")
    e.set_defaults(fn=cmd_esquema)

    ev = sub.add_parser("evaluar", help="mide la calidad de recuperación con casos propios")
    ev.add_argument("--casos", help="JSON de casos (predeterminado: .grafo/casos.json)")
    ev.add_argument("-k", type=int, default=5)
    ev.add_argument("--minimo", type=float, default=0.0, help="acierto@k mínimo; si no se alcanza, sale con 1")
    ev.set_defaults(fn=cmd_evaluar)

    em = sub.add_parser("embeddings", help="búsqueda semántica opcional")
    em.add_argument("accion", choices=["instalar", "calcular", "estado"])
    em.add_argument("--modelo", help="modelo de fastembed (se guarda en grafo.config.json)")
    em.set_defaults(fn=cmd_embeddings)

    sub.add_parser("repos", help="repos indexados").set_defaults(fn=cmd_repos)
    sub.add_parser("estado", help="estado del índice").set_defaults(fn=cmd_estado)

    g = sub.add_parser("agregar", help="clona un repo (URL) o registra una carpeta ya presente en la base")
    g.add_argument("fuente")
    g.add_argument("--nombre")
    g.add_argument("--base")
    g.set_defaults(fn=cmd_agregar)

    w = sub.add_parser("vigilar", help="actualiza en bucle")
    w.add_argument("--cada", type=int, default=300)
    w.add_argument("--base")
    w.set_defaults(fn=cmd_vigilar)

    sub.add_parser("hook-sesion", help="uso interno (hook SessionStart)").set_defaults(fn=cmd_hook_sesion)

    args = p.parse_args()
    try:
        codigo = args.fn(args)
    finally:
        if getattr(args, "liberar_bloqueo", False):
            (config.DATOS / "actualizar.lock").unlink(missing_ok=True)
    sys.exit(codigo or 0)


if __name__ == "__main__":
    main()
