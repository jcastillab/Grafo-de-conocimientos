import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "tools" / "grafo.py"

COPIA = '''
def normalizar_nombre(texto):
    """Quita espacios y pasa a minúsculas."""
    limpio = texto.strip()
    limpio = limpio.lower()
    return limpio
'''


def crear_bd(ruta, columnas):
    con = sqlite3.connect(ruta)
    con.execute(f"create table cliente ({columnas})")
    con.execute("insert into cliente values (1, 'x')")
    con.commit()
    con.close()


class RagTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / "base"
        self.datos = Path(self.tmp.name) / "datos"
        for nombre in ("alfa", "beta"):
            (self.base / nombre).mkdir(parents=True)
        (self.base / "alfa" / "util.py").write_text(COPIA, encoding="utf-8")
        (self.base / "beta" / "helpers.py").write_text(COPIA, encoding="utf-8")
        (self.base / "alfa" / "doble.py").write_text(
            "def pagar(x):\n    a = x\n    b = a\n    return b\n\n\ndef pagar(x):\n    a = x * 2\n    b = a\n    return b\n",
            encoding="utf-8")
        (self.base / "alfa" / "README.md").write_text(
            "# Alfa\n\n## Facturación\nEl módulo de facturación emite recibos mensuales.\n", encoding="utf-8")
        crear_bd(self.base / "alfa" / "datos.sqlite", "id integer, nombre text")
        crear_bd(self.base / "beta" / "copia.sqlite", "id integer, nombre text")
        self.env = {**os.environ, "GRAFO_DATOS": str(self.datos), "GRAFO_BASE": str(self.base)}

    def tearDown(self):
        self.tmp.cleanup()

    def grafo(self, *args, esperado=0):
        r = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                           encoding="utf-8", env=self.env)
        self.assertEqual(r.returncode, esperado, r.stderr + r.stdout)
        return r.stdout

    def test_actualizar_detecta_duplicados_y_errores(self):
        self.grafo("actualizar", "--sin-html", "--silencioso")
        h = json.loads(self.grafo("verificar", "--json"))
        categorias = {x["categoria"] for x in h}
        self.assertIn("funcion-redefinida", categorias)
        self.assertIn("funcion-duplicada", categorias)
        self.assertIn("bd-duplicada", categorias)
        self.grafo("verificar", "--fallar-si-error", esperado=1)

    def test_buscar_cita_archivo_y_linea(self):
        self.grafo("actualizar", "--sin-html", "--silencioso")
        salida = self.grafo("buscar", "facturación recibos")
        self.assertIn("alfa/README.md", salida)
        self.assertIn("recibos", salida)
        self.assertIn("alfa/util.py", self.grafo("simbolo", "normalizar_nombre"))
        self.assertIn("cliente", self.grafo("esquema"))

    def test_repo_nuevo_se_detecta_sin_configuracion(self):
        self.grafo("actualizar", "--sin-html", "--silencioso")
        (self.base / "gamma").mkdir()
        (self.base / "gamma" / "m.py").write_text("def calcular_iva(total):\n    return total * 0.19\n", encoding="utf-8")
        self.assertIn("gamma", self.grafo("estado"))
        self.grafo("actualizar", "--sin-html", "--silencioso")
        self.assertIn("gamma/m.py", self.grafo("buscar", "calcular_iva"))
        self.assertIn("gamma", self.grafo("repos"))

    def test_actualizacion_incremental_y_borrado(self):
        self.grafo("actualizar", "--sin-html", "--silencioso")
        (self.base / "alfa" / "util.py").unlink()
        self.grafo("actualizar", "--sin-html", "--silencioso")
        self.assertNotIn("alfa/util.py", self.grafo("buscar", "normalizar_nombre"))

    def test_genera_html_con_repos(self):
        self.grafo("actualizar", "--silencioso")
        html = (self.datos / "grafo.html").read_text(encoding="utf-8")
        self.assertIn("alfa", html)
        self.assertIn("beta", html)


if __name__ == "__main__":
    unittest.main()
