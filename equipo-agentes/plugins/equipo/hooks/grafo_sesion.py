"""Hook SessionStart del plugin: avisa que el RAG está disponible y refresca el índice.

Localiza el repositorio del grafo con GRAFO_HOME, ~/.grafo-home (lo escribe setup.ps1)
o, si el plugin se usa in situ, subiendo desde este archivo. Nunca falla la sesión.
Si la sesión ya está dentro del repositorio del grafo, no hace nada (su
.claude/settings.json ya ejecuta el hook).
"""
import os
import subprocess
import sys
from pathlib import Path


def localizar():
    candidatos = [os.environ.get("GRAFO_HOME")]
    try:
        candidatos.append((Path.home() / ".grafo-home").read_text(encoding="utf-8").strip())
    except OSError:
        pass
    candidatos.append(str(Path(__file__).resolve().parents[4]))
    for c in candidatos:
        if c and (Path(c) / "tools" / "grafo.py").is_file():
            return Path(c)
    return None


def main():
    home = localizar()
    if home is None:
        return
    proyecto = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()).resolve()
    if proyecto == home.resolve() or home.resolve() in proyecto.parents:
        return
    subprocess.run([sys.executable, str(home / "tools" / "grafo.py"), "hook-sesion"], timeout=20, check=False)


try:
    main()
except Exception:  # noqa: BLE001
    pass
