"""CLI del protocolo bitácora -> grafo IDEA. Solo stdlib.

Uso:  py -I grafo_cli.py <comando> [opciones]

  estado      [--proyecto DIR]            Si el proyecto participa, repo central y pendientes.
  configurar  --repo RUTA                 Guarda en ~/.grafo-home la ruta del clon del repo del grafo.
  iniciar     [--proyecto DIR] [--simular] [--sin-claude-md]
                                          Crea .claude/grafo/ (bitácora) y agrega las líneas al CLAUDE.md.
  nota        TIPO TEXTO...               TIPO = reutilizable | decisión | advertencia.
  preparar    [--proyecto DIR]            Arma el borrador del aporte y revisa secretos.
  publicar    --confirmar [--pr]          Rama + commit + push al repo central (nunca fusiona).

Códigos de salida: 0 ok, 1 error o nada que hacer, 2 posibles secretos en el aporte.
"""
import argparse
import json
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import grafo_lib as g  # noqa: E402

SNIPPET = Path(__file__).resolve().parent.parent / "skills" / "iniciar-grafo" / "CLAUDE.snippet.md"


def salir(msg, codigo=1):
    print(msg, file=sys.stderr)
    sys.exit(codigo)


def _raiz_o_salir(proyecto):
    raiz = g.raiz_proyecto(Path(proyecto))
    if raiz is None:
        salir("Este proyecto no participa todavía (falta .claude/grafo/). Ejecuta /iniciar-grafo primero.")
    return raiz


# ------------------------------------------------------------------- estado
def cmd_estado(a):
    raiz = g.raiz_proyecto(Path(a.proyecto))
    repo = g.ruta_repo_central()
    if raiz is None:
        print("Proyecto: NO participa (falta .claude/grafo/). Usa /iniciar-grafo.")
    else:
        texto = g.leer_bitacora(raiz)
        actividad = g._leer_json(raiz / g.CARPETA / "actividad.json", {})
        ultimas = [v.get("ultima", "") for v in actividad.values() if isinstance(v, dict)]
        print("Proyecto: %s" % raiz)
        print("  slug en el grafo: %s" % g.slug_guardado(raiz))
        print("  sesiones sin publicar: %d" % len(g.sesiones(texto)))
        print("  última actividad del hook: %s" % (max(ultimas) if ultimas else "ninguna (si editaste archivos, el hook no está activo)"))
    print("Repo central: %s" % (repo if repo else "NO configurado (define GRAFO_HOME o usa: configurar --repo <ruta del clon>)"))
    return 0


def cmd_configurar(a):
    p = Path(a.repo)
    if not g._es_repo_central(p):
        salir("%s no parece el repo del grafo (debe ser un clon de git que contenga tools/grafo.py)." % p)
    g.guardar_grafo_home(p)
    print("Guardado en %s: %s" % (g.ruta_grafo_home(), p.resolve()))
    return 0


# ------------------------------------------------------------------ iniciar
def cmd_iniciar(a):
    carpeta = Path(a.proyecto).resolve()
    if not carpeta.is_dir():
        salir("No existe la carpeta %s" % carpeta)
    repo = g.ruta_repo_central()
    slug = g.slug_proyecto(carpeta, repo)
    d = carpeta / g.CARPETA
    pasos = []  # (ya existe, descripción, acción)

    def paso(ya, desc, fn):
        pasos.append((ya, desc, fn))

    paso(d.is_dir(), "carpeta %s" % g.CARPETA.as_posix(), lambda: d.mkdir(parents=True, exist_ok=True))
    gi = d / ".gitignore"
    paso(gi.is_file(), "%s/.gitignore (la bitácora nunca se versiona en el proyecto)" % g.CARPETA.as_posix(),
         lambda: g.escribir_atomico(gi, "*\n"))
    bit = d / "bitacora.md"
    paso(bit.is_file(), "%s/bitacora.md" % g.CARPETA.as_posix(), lambda: g.escribir_atomico(bit, g.encabezado(slug)))
    pj = d / "proyecto.json"
    paso(pj.is_file(), "%s/proyecto.json (slug en el grafo: %s)" % (g.CARPETA.as_posix(), slug),
         lambda: g.escribir_atomico(pj, json.dumps({"slug": slug}, ensure_ascii=False) + "\n"))
    if not a.sin_claude_md:
        donde = g.marca_en_ancestros(carpeta)
        if donde:
            pasos.append((True, "líneas del grafo ya presentes en %s" % donde, None))
        else:
            cm = carpeta / "CLAUDE.md"
            paso(False, "agregar las líneas del grafo a %s" % cm,
                 lambda: g.agregar_snippet(cm, SNIPPET.read_text(encoding="utf-8")))
    for ya, desc, fn in pasos:
        if ya:
            print("  [ya está]   %s" % desc)
        elif a.simular:
            print("  [se creará] %s" % desc)
        else:
            fn()
            print("  [creado]    %s" % desc)
    if repo is None:
        print("Aviso: el repo central no está configurado; el slug usa la regla por defecto. "
              "Luego: configurar --repo <ruta del clon>")
    if a.simular:
        print("(simulación: no se escribió nada)")
    return 0


# --------------------------------------------------------------------- nota
def cmd_nota(a):
    raiz = _raiz_o_salir(a.proyecto)
    try:
        etiqueta = g.agregar_nota(raiz, a.tipo, " ".join(a.texto))
    except ValueError as e:
        salir(str(e))
    print("Anotado (%s) en %s" % (etiqueta, raiz / g.CARPETA / "bitacora.md"))
    return 0


# ------------------------------------------------------------------ preparar
def _construir(raiz, ahora):
    texto = g.leer_bitacora(raiz)
    notas, actividad, n = g.extraer_aporte(texto)
    slug = g.slug_guardado(raiz)
    commit, rama = g.info_git_proyecto(raiz)
    autor = g.autor_git(raiz)
    aporte = g.construir_aporte(slug, autor, commit, rama, notas, actividad, n, ahora.strftime("%Y-%m-%d"))
    return {
        "slug": slug, "autor": autor, "aporte": aporte, "notas": notas, "actividad": actividad,
        "sesiones": n, "hallazgos": g.buscar_secretos(aporte),
        "vacio": not any(notas.values()) and not actividad,
    }


def cmd_preparar(a):
    raiz = _raiz_o_salir(a.proyecto)
    r = _construir(raiz, datetime.now())
    if r["vacio"]:
        print("Nada que publicar: la bitácora no tiene notas ni actividad.")
        return 1
    borrador = raiz / g.CARPETA / "borrador-aporte.md"
    g.escribir_atomico(borrador, r["aporte"])
    n = r["notas"]
    print("Borrador: %s" % borrador)
    print("  proyecto: %s | sesiones: %d | archivos tocados: %d" % (r["slug"], r["sesiones"], len(r["actividad"])))
    print("  reutilizables: %d | decisiones: %d | advertencias: %d" % (
        len(n["reutilizable"]), len(n["decisión"]), len(n["advertencia"])))
    if r["hallazgos"]:
        print("POSIBLES SECRETOS O DATOS SENSIBLES (corrige la bitácora antes de publicar):")
        for h in r["hallazgos"]:
            print("  línea %d · %s · %s" % (h["linea"], h["etiqueta"], h["vista"]))
        return 2
    print("Sin hallazgos de secretos (revisión automática de mejor esfuerzo).")
    return 0


# ------------------------------------------------------------------ publicar
def _rama_base(repo):
    r = g.git(["symbolic-ref", "--short", "refs/remotes/origin/HEAD"], repo)
    if r.returncode == 0 and r.stdout.strip().startswith("origin/"):
        return r.stdout.strip()[len("origin/"):]
    for cand in ("main", "master"):
        if g.git(["rev-parse", "--verify", "origin/%s" % cand], repo).returncode == 0:
            return cand
    return "main"


def cmd_publicar(a):
    if not a.confirmar:
        salir("Publicar sube una rama al repo central. Revisa el borrador con 'preparar' y repite con --confirmar.")
    raiz = _raiz_o_salir(a.proyecto)
    repo = g.ruta_repo_central()
    if repo is None:
        salir("No encuentro el repo del grafo. Define GRAFO_HOME o ejecuta: configurar --repo <ruta del clon>")
    ahora = datetime.now()
    r = _construir(raiz, ahora)
    if r["vacio"]:
        salir("Nada que publicar: la bitácora no tiene notas ni actividad.")
    if r["hallazgos"]:
        salir("Hay posibles secretos en la bitácora; ejecuta 'preparar' y corrígelos.", 2)
    if g.git(["status", "--porcelain"], repo).stdout.strip():
        salir("El repo central tiene cambios sin guardar (%s). Límpialo o guárdalos y vuelve a intentar." % repo)
    slug = r["slug"]
    original = g.git(["branch", "--show-current"], repo).stdout.strip()
    original_sha = g.git(["rev-parse", "HEAD"], repo).stdout.strip()
    try:
        g.git(["fetch", "origin"], repo, check=True)
    except RuntimeError as e:
        salir("No pude contactar el remoto del repo central: %s\nLa bitácora no se tocó; puedes reintentar." % e)
    base = _rama_base(repo)
    rama = "grafo/%s/%s" % (slug, ahora.strftime("%Y-%m-%d-%H%M%S"))
    autor_slug = "".join(c if c.isalnum() else "-" for c in r["autor"].lower()).strip("-") or "anonimo"
    rel = "grafos/%s/bitacora/%s_%s.md" % (slug, ahora.strftime("%Y-%m-%d_%H%M"), autor_slug)
    try:
        g.git(["switch", "-c", rama, "origin/%s" % base], repo, check=True)
    except RuntimeError as e:
        salir("No pude crear la rama de trabajo en el repo central: %s" % e)
    error = None
    try:
        g.escribir_atomico(repo / rel, r["aporte"])
        g.git(["add", "--", rel], repo, check=True)
        g.git(["commit", "-m", "grafo(%s): aporte de bitácora %s" % (slug, ahora.strftime("%Y-%m-%d"))], repo, check=True)
        p = g.git(["push", "-u", "origin", rama], repo)
        if p.returncode != 0:
            error = (p.stderr or p.stdout).strip()
    except RuntimeError as e:
        error = str(e)
    finally:
        # Vuelve a donde estaba el repo central (rama o HEAD suelto).
        g.git(["switch", original] if original else ["switch", "--detach", original_sha], repo)
    if error:
        print("No se pudo subir la rama. El commit quedó en el repo central, rama local: %s" % rama, file=sys.stderr)
        print("Motivo: %s" % error, file=sys.stderr)
        print("Si es un tema de permisos, pide acceso de escritura a Juan o súbela desde un fork. "
              "La bitácora NO se archivó, así que puedes reintentar.", file=sys.stderr)
        return 1
    destino = g.archivar_bitacora(raiz, ahora)
    print("Rama subida: %s (base %s)" % (rama, base))
    print("Archivo: %s" % rel)
    print("Bitácora archivada en: %s (empieza una nueva)" % destino)
    url = g.url_comparar(repo, base, rama)
    if a.pr and shutil.which("gh"):
        res = subprocess.run(
            ["gh", "pr", "create", "--base", base, "--head", rama,
             "--title", "grafo(%s): aporte de bitácora %s" % (slug, ahora.strftime("%Y-%m-%d")),
             "--body", "Aporte generado con /publicar-grafo. Revisar que solo contenga metadatos."],
            cwd=str(repo), capture_output=True, text=True, encoding="utf-8", errors="replace")
        print((res.stdout or res.stderr).strip())
    elif url:
        print("Abre el PR aquí: %s" % url)
    print("Un curador debe revisar y fusionar. No fusiones tú el PR.")
    return 0


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def con_proyecto(p):
        p.add_argument("--proyecto", default=".", help="Carpeta del proyecto (por defecto la actual).")
        return p

    con_proyecto(sub.add_parser("estado")).set_defaults(fn=cmd_estado)
    p = sub.add_parser("configurar")
    p.add_argument("--repo", required=True)
    p.set_defaults(fn=cmd_configurar)
    p = con_proyecto(sub.add_parser("iniciar"))
    p.add_argument("--simular", action="store_true")
    p.add_argument("--sin-claude-md", action="store_true")
    p.set_defaults(fn=cmd_iniciar)
    p = con_proyecto(sub.add_parser("nota"))
    p.add_argument("tipo")
    p.add_argument("texto", nargs="+")
    p.set_defaults(fn=cmd_nota)
    con_proyecto(sub.add_parser("preparar")).set_defaults(fn=cmd_preparar)
    p = con_proyecto(sub.add_parser("publicar"))
    p.add_argument("--confirmar", action="store_true")
    p.add_argument("--pr", action="store_true")
    p.set_defaults(fn=cmd_publicar)
    a = ap.parse_args()
    sys.exit(a.fn(a))


if __name__ == "__main__":
    main()
