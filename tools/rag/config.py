"""Configuración portable: grafo.config.json (versionado) + .grafo/local.json (por equipo)."""

import json
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
DATOS = Path(os.environ.get("GRAFO_DATOS") or RAIZ / ".grafo")
VERSION_INDICE = "3"

DEFECTO = {
    # Carpeta que contiene los repositorios. Relativa a este repositorio.
    "base": "..",
    "excluir_repos": [],
    "ignorar_dirs": [
        ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "env", "__pycache__",
        ".pytest_cache", ".mypy_cache", ".ruff_cache", ".tox", ".cache", "site-packages",
        "dist", "build", ".angular", ".next", ".nuxt", "coverage", "htmlcov", ".idea",
        ".vscode", ".grafo",
    ],
    "max_bytes_texto": 1_000_000,
    "max_modulos_vista": 350,
    "min_lineas_duplicado": 4,
    "funciones_ignoradas": [
        "main", "run", "setup", "teardown", "setUp", "tearDown", "get", "post", "put",
        "delete", "index", "handler", "build", "create", "update", "load", "save",
        "parse_args", "ngOnInit", "ngOnDestroy", "constructor", "render", "app",
    ],
    "min_minutos_actualizacion": 60,
}


def _leer(ruta):
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def cargar(base=None):
    cfg = dict(DEFECTO)
    cfg.update(_leer(RAIZ / "grafo.config.json"))
    cfg.update(_leer(DATOS / "local.json"))
    elegida = base or os.environ.get("GRAFO_BASE") or cfg["base"]
    ruta = Path(elegida)
    if not ruta.is_absolute():
        ruta = RAIZ / ruta
    cfg["base_abs"] = ruta.resolve()
    return cfg


def guardar_base_local(base):
    DATOS.mkdir(exist_ok=True)
    datos = _leer(DATOS / "local.json")
    datos["base"] = str(Path(base).resolve())
    (DATOS / "local.json").write_text(json.dumps(datos, indent=2, ensure_ascii=False), encoding="utf-8")
