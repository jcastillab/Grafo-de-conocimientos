"""Hook PostToolUse (Edit|Write|MultiEdit): anota en la bitácora del grafo qué archivo
y qué funciones tocó Claude Code.

Reglas:
- Solo actúa en proyectos con `.claude/grafo/` (los que corrieron /iniciar-grafo).
- Solo escribe rutas y nombres de funciones, nunca contenido.
- Nunca falla: cualquier error se ignora y termina con código 0 para no molestar el turno.

Se ejecuta con:  py -I "<plugin>/hooks/registrar_bitacora.py"   (JSON del hook por stdin)
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))


def main():
    try:
        import grafo_lib as g

        datos = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace") or "{}")
        herramienta = datos.get("tool_name", "")
        if herramienta not in ("Edit", "Write", "MultiEdit"):
            return
        entrada = datos.get("tool_input") or {}
        ruta = entrada.get("file_path")
        if not ruta:
            return
        ruta = Path(ruta)
        if not ruta.is_absolute():
            ruta = Path(datos.get("cwd") or ".") / ruta
        ruta = ruta.resolve()
        raiz = g.raiz_proyecto(ruta.parent)
        if raiz is None:
            return
        try:
            rel = ruta.relative_to(raiz).as_posix()
        except ValueError:
            return
        if rel.startswith(".claude/grafo/") or rel.startswith(".git/"):
            return
        funciones = g.funciones_tocadas(ruta, herramienta, entrada)
        g.registrar_actividad(raiz, g.id_corto(datos.get("session_id", "")), rel, funciones)
    except Exception:
        pass


if __name__ == "__main__":
    main()
    sys.exit(0)
