"""Pruebas del protocolo bitácora -> grafo IDEA (hook, CLI y biblioteca).

Todo corre en carpetas temporales con un repo central y un remoto simulados;
no toca proyectos ni repos reales.

    python -m unittest discover -s tests -v
"""
import atexit
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent / "equipo-agentes" / "plugins" / "equipo"
# HOME falso: las pruebas no leen ni escriben el ~/.grafo-home ni el ~/.claude reales.
HOME_FALSO = tempfile.mkdtemp(prefix="grafo-home-")
atexit.register(shutil.rmtree, HOME_FALSO, ignore_errors=True)
CLI = PLUGIN / "scripts" / "grafo_cli.py"
HOOK = PLUGIN / "hooks" / "registrar_bitacora.py"
sys.path.insert(0, str(PLUGIN / "scripts"))
import grafo_lib as g  # noqa: E402

IDENT = {
    "GIT_AUTHOR_NAME": "Tester", "GIT_AUTHOR_EMAIL": "t@example.com",
    "GIT_COMMITTER_NAME": "Tester", "GIT_COMMITTER_EMAIL": "t@example.com",
}
CODIGO = (
    "X = 1\n\n\ndef a():\n    return 1\n\n\nclass K:\n"
    "    def m(self):\n        return 2\n\n    def n(self):\n        return 3\n"
)


def correr(script, args, cwd, entrada=None, repo=None):
    env = dict(os.environ, **IDENT, HOME=HOME_FALSO, USERPROFILE=HOME_FALSO)
    env.pop("GRAFO_HOME", None)
    if repo is not None:
        env["GRAFO_HOME"] = str(repo)
    return subprocess.run(
        [sys.executable, "-I", str(script), *args], cwd=str(cwd), input=entrada,
        capture_output=True, text=True, encoding="utf-8", env=env,
    )


def git(args, cwd):
    return subprocess.run(["git", *args], cwd=str(cwd), check=True, capture_output=True, text=True,
                          encoding="utf-8", env=dict(os.environ, **IDENT)).stdout


def crear_proyecto(base, nombre="mi proyecto"):
    p = Path(base) / nombre
    p.mkdir()
    (p / "app.py").write_text(CODIGO, encoding="utf-8")
    return p


def crear_central(base):
    remoto = Path(base) / "remoto.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(remoto)], check=True, capture_output=True)
    central = Path(base) / "central"
    central.mkdir()
    git(["init", "-b", "main"], central)
    (central / "tools").mkdir()
    (central / "tools" / "grafo.py").write_text("# marcador del repo del grafo\n", encoding="utf-8")
    (central / "projects").mkdir()
    (central / "projects" / "_template.md").write_text("plantilla\n", encoding="utf-8")
    (central / "projects" / "mi-proyecto.md").write_text("---\nname: mi proyecto\n---\n", encoding="utf-8")
    git(["add", "-A"], central)
    git(["commit", "-m", "init"], central)
    git(["remote", "add", "origin", str(remoto)], central)
    git(["push", "-u", "origin", "main"], central)
    return central, remoto


def evento(proyecto, herramienta="Edit", nuevo="return 3", sid="abc12345-ffff", archivo="app.py"):
    entrada = {"file_path": str(Path(proyecto) / archivo)}
    if herramienta == "Edit":
        entrada["new_string"] = nuevo
    return json.dumps({"tool_name": herramienta, "cwd": str(proyecto), "session_id": sid, "tool_input": entrada})


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = Path(self._tmp.name)


class TestFunciones(Base):
    def setUp(self):
        super().setUp()
        self.f = self.base / "app.py"
        self.f.write_text(CODIGO, encoding="utf-8")

    def test_edit_en_metodo(self):
        self.assertEqual(g.funciones_tocadas(self.f, "Edit", {"new_string": "return 3"}), ["K.n"])

    def test_edit_fuera_de_funciones(self):
        self.assertEqual(g.funciones_tocadas(self.f, "Edit", {"new_string": "X = 1"}), [])

    def test_write_lista_publicas(self):
        self.assertEqual(g.funciones_tocadas(self.f, "Write", {}), ["a", "K", "K.m", "K.n"])

    def test_multiedit(self):
        entrada = {"edits": [{"new_string": "return 1"}, {"new_string": "return 2"}]}
        self.assertEqual(g.funciones_tocadas(self.f, "MultiEdit", entrada), ["a", "K.m"])

    def test_sintaxis_invalida_y_no_python(self):
        self.f.write_text("def roto(:\n", encoding="utf-8")
        self.assertEqual(g.funciones_tocadas(self.f, "Write", {}), [])
        md = self.base / "x.md"
        md.write_text("# hola\n", encoding="utf-8")
        self.assertEqual(g.funciones_tocadas(md, "Write", {}), [])


class TestIniciar(Base):
    def test_simular_no_escribe(self):
        p = crear_proyecto(self.base)
        r = correr(CLI, ["iniciar", "--proyecto", str(p), "--simular"], p)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("se creará", r.stdout)
        self.assertFalse((p / ".claude").exists())
        self.assertFalse((p / "CLAUDE.md").exists())

    def test_crea_y_es_idempotente(self):
        p = crear_proyecto(self.base)
        (p / "AGENTS.md").write_text("reglas\n", encoding="utf-8")
        r = correr(CLI, ["iniciar", "--proyecto", str(p)], p)
        self.assertEqual(r.returncode, 0, r.stderr)
        d = p / ".claude" / "grafo"
        for nombre in (".gitignore", "bitacora.md", "proyecto.json"):
            self.assertTrue((d / nombre).is_file(), nombre)
        cm = (p / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(cm.startswith("@AGENTS.md"))
        self.assertEqual(cm.count(g.SNIPPET_MARCA), 1)
        r2 = correr(CLI, ["iniciar", "--proyecto", str(p)], p)
        self.assertNotIn("[creado]", r2.stdout)
        self.assertEqual((p / "CLAUDE.md").read_text(encoding="utf-8").count(g.SNIPPET_MARCA), 1)

    def test_no_repite_si_un_claude_md_superior_ya_las_tiene(self):
        (self.base / "CLAUDE.md").write_text(g.SNIPPET_MARCA + "\nlineas\n", encoding="utf-8")
        p = crear_proyecto(self.base)
        r = correr(CLI, ["iniciar", "--proyecto", str(p)], p)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("ya presentes", r.stdout)
        self.assertFalse((p / "CLAUDE.md").exists())

    def test_la_carpeta_queda_fuera_de_git(self):
        p = crear_proyecto(self.base)
        git(["init", "-b", "main"], p)
        correr(CLI, ["iniciar", "--proyecto", str(p), "--sin-claude-md"], p)
        self.assertEqual(git(["status", "--porcelain", "--", ".claude"], p).strip(), "")

    def test_slug_toma_el_del_nodo_existente(self):
        central, _ = crear_central(self.base)
        p = crear_proyecto(self.base, "mi proyecto")
        correr(CLI, ["iniciar", "--proyecto", str(p), "--sin-claude-md"], p, repo=central)
        self.assertEqual(json.loads((p / ".claude/grafo/proyecto.json").read_text(encoding="utf-8"))["slug"], "mi-proyecto")
        q = crear_proyecto(self.base, "Otro Proyecto")
        correr(CLI, ["iniciar", "--proyecto", str(q), "--sin-claude-md"], q, repo=central)
        self.assertEqual(json.loads((q / ".claude/grafo/proyecto.json").read_text(encoding="utf-8"))["slug"], "otro_proyecto")


class TestHook(Base):
    def setUp(self):
        super().setUp()
        self.p = crear_proyecto(self.base)
        correr(CLI, ["iniciar", "--proyecto", str(self.p), "--sin-claude-md"], self.p)
        self.bit = self.p / ".claude" / "grafo" / "bitacora.md"

    def test_anota_archivo_y_funcion(self):
        r = correr(HOOK, [], self.p, entrada=evento(self.p))
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        texto = self.bit.read_text(encoding="utf-8")
        self.assertIn("## Sesión", texto)
        self.assertIn("abc12345", texto)
        self.assertIn("- `app.py` · `K.n`", texto)

    def test_junta_funciones_del_mismo_archivo(self):
        correr(HOOK, [], self.p, entrada=evento(self.p, nuevo="return 3"))
        correr(HOOK, [], self.p, entrada=evento(self.p, nuevo="return 2"))
        texto = self.bit.read_text(encoding="utf-8")
        self.assertEqual(texto.count("- `app.py`"), 1)
        self.assertIn("`K.n`, `K.m`", texto)

    def test_write_y_otro_archivo_sin_funciones(self):
        (self.p / "notas.md").write_text("hola\n", encoding="utf-8")
        correr(HOOK, [], self.p, entrada=evento(self.p, herramienta="Write"))
        correr(HOOK, [], self.p, entrada=evento(self.p, herramienta="Write", archivo="notas.md"))
        texto = self.bit.read_text(encoding="utf-8")
        self.assertIn("`app.py` · `a`, `K`, `K.m`, `K.n`", texto)
        self.assertIn("- `notas.md`\n", texto)

    def test_proyecto_que_no_participa_no_se_toca(self):
        otro = crear_proyecto(self.base, "otro")
        r = correr(HOOK, [], otro, entrada=evento(otro))
        self.assertEqual(r.returncode, 0)
        self.assertFalse((otro / ".claude").exists())

    def test_nunca_falla(self):
        for entrada in ("", "no es json", "{}", json.dumps({"tool_name": "Edit", "tool_input": {}}),
                        json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}})):
            r = correr(HOOK, [], self.p, entrada=entrada)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), entrada)

    def test_ignora_su_propia_carpeta(self):
        (self.p / ".claude" / "grafo" / "x.py").write_text("def z():\n    pass\n", encoding="utf-8")
        antes = self.bit.read_text(encoding="utf-8")
        correr(HOOK, [], self.p, entrada=evento(self.p, herramienta="Write", archivo=".claude/grafo/x.py"))
        self.assertEqual(self.bit.read_text(encoding="utf-8"), antes)


class TestNotas(Base):
    def setUp(self):
        super().setUp()
        self.p = crear_proyecto(self.base)
        correr(CLI, ["iniciar", "--proyecto", str(self.p), "--sin-claude-md"], self.p)
        self.bit = self.p / ".claude" / "grafo" / "bitacora.md"

    def nota(self, *args):
        return correr(CLI, ["nota", "--proyecto", str(self.p), *args], self.p)

    def test_crea_sesion_manual_y_agrega(self):
        r = self.nota("reutilizable", "haversine_km(a, b) -> float | geo.py | distancia en km")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.nota("decisión", "se descarta pulp porque no se usa")
        texto = self.bit.read_text(encoding="utf-8")
        self.assertIn("· manual", texto)
        self.assertIn("- reutilizable: haversine_km", texto)
        self.assertIn("- decisión: se descarta pulp", texto)

    def test_se_suma_a_la_sesion_del_hook(self):
        correr(HOOK, [], self.p, entrada=evento(self.p))
        self.nota("advertencia", "el modelo asume semanas ISO")
        texto = self.bit.read_text(encoding="utf-8")
        self.assertNotIn("manual", texto)
        self.assertEqual(texto.count("## Sesión"), 1)

    def test_rechaza_secretos_y_tipos_invalidos(self):
        r = self.nota("reutilizable", "conexion password=SuperSecreta123 en la config")
        self.assertEqual(r.returncode, 1)
        self.assertIn("contraseña", r.stderr)
        self.assertEqual(self.nota("chisme", "algo").returncode, 1)
        self.assertEqual(self.nota("decisión", "x" * 700).returncode, 1)
        self.assertNotIn("SuperSecreta", self.bit.read_text(encoding="utf-8"))

    def test_sin_iniciar_pide_iniciar(self):
        otro = crear_proyecto(self.base, "sin-iniciar")
        r = correr(CLI, ["nota", "--proyecto", str(otro), "decisión", "algo"], otro)
        self.assertEqual(r.returncode, 1)
        self.assertIn("/iniciar-grafo", r.stderr)


class TestPublicar(Base):
    def setUp(self):
        super().setUp()
        self.central, self.remoto = crear_central(self.base)
        self.p = crear_proyecto(self.base)
        correr(CLI, ["iniciar", "--proyecto", str(self.p), "--sin-claude-md"], self.p, repo=self.central)
        correr(HOOK, [], self.p, entrada=evento(self.p))
        correr(CLI, ["nota", "--proyecto", str(self.p), "reutilizable", "k_n() -> int | app.py | devuelve 3"], self.p)
        self.d = self.p / ".claude" / "grafo"

    def cli(self, *args):
        return correr(CLI, [*args, "--proyecto", str(self.p)] if args[0] != "publicar" else
                      ["publicar", "--proyecto", str(self.p), *args[1:]], self.p, repo=self.central)

    def test_preparar_arma_el_borrador(self):
        r = self.cli("preparar")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        borrador = (self.d / "borrador-aporte.md").read_text(encoding="utf-8")
        self.assertIn("proyecto: mi-proyecto", borrador)
        self.assertIn("## Reutilizables\n- k_n() -> int", borrador)
        self.assertIn("## Actividad\n- `app.py` · `K.n`", borrador)

    def test_preparar_sin_contenido(self):
        self.d.joinpath("bitacora.md").write_text(g.encabezado("mi-proyecto"), encoding="utf-8")
        self.assertEqual(self.cli("preparar").returncode, 1)

    def test_preparar_detecta_secretos(self):
        with open(self.d / "bitacora.md", "a", encoding="utf-8") as f:
            f.write("- reutilizable: conecta con postgres://admin:clave123@servidor/db\n")
        r = self.cli("preparar")
        self.assertEqual(r.returncode, 2)
        self.assertIn("URL con usuario", r.stdout)
        self.assertEqual(self.cli("publicar", "--confirmar").returncode, 2)
        self.assertEqual(git(["branch", "--list", "grafo/*"], self.central).strip(), "")

    def test_publicar_exige_confirmacion(self):
        self.assertEqual(self.cli("publicar").returncode, 1)
        self.assertEqual(git(["branch", "--list", "grafo/*"], self.central).strip(), "")

    def test_publicar_de_punta_a_punta(self):
        r = self.cli("publicar", "--confirmar")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        ramas = git(["ls-remote", "--heads", str(self.remoto)], self.central)
        self.assertIn("refs/heads/grafo/mi-proyecto/", ramas)
        rama = [l.split("refs/heads/")[1] for l in ramas.splitlines() if "grafo/" in l][0]
        archivos = git(["ls-tree", "-r", "--name-only", "origin/" + rama], self.central).split()
        aporte = [a for a in archivos if a.startswith("grafos/mi-proyecto/bitacora/")]
        self.assertEqual(len(aporte), 1)
        self.assertIn("k_n() -> int", git(["show", "origin/%s:%s" % (rama, aporte[0])], self.central))
        # el repo central vuelve a main y queda limpio; main no cambió
        self.assertEqual(git(["branch", "--show-current"], self.central).strip(), "main")
        self.assertEqual(git(["status", "--porcelain"], self.central).strip(), "")
        self.assertNotIn("grafos/", git(["ls-tree", "-r", "--name-only", "main"], self.central))
        # la bitácora se archivó y empezó una nueva
        self.assertEqual(len(list((self.d / "archivo").glob("*.md"))), 1)
        self.assertEqual(g.sesiones(g.leer_bitacora(self.p)), [])
        self.assertEqual(g._leer_json(self.d / "actividad.json", None), {})
        self.assertEqual(self.cli("preparar").returncode, 1)

    def test_repo_central_con_cambios_aborta(self):
        (self.central / "sucio.txt").write_text("x", encoding="utf-8")
        r = self.cli("publicar", "--confirmar")
        self.assertEqual(r.returncode, 1)
        self.assertIn("cambios sin guardar", r.stderr)
        self.assertTrue(g.sesiones(g.leer_bitacora(self.p)))
        self.assertEqual(git(["branch", "--list", "grafo/*"], self.central).strip(), "")

    def test_fallo_de_red_no_pierde_la_bitacora(self):
        git(["remote", "set-url", "origin", str(self.base / "no-existe.git")], self.central)
        r = self.cli("publicar", "--confirmar")
        self.assertEqual(r.returncode, 1)
        self.assertNotIn("Traceback", r.stderr)
        self.assertTrue(g.sesiones(g.leer_bitacora(self.p)))
        self.assertEqual(git(["branch", "--show-current"], self.central).strip(), "main")
        self.assertFalse((self.d / "archivo").exists())

    def test_estado(self):
        r = self.cli("estado")
        self.assertIn("slug en el grafo: mi-proyecto", r.stdout)
        self.assertIn("sesiones sin publicar: 1", r.stdout)
        self.assertIn(str(self.central), r.stdout)


def leer(ruta):
    return Path(ruta).read_text(encoding="utf-8").replace("\r\n", "\n")


class TestConfiguracion(Base):
    """El repo del grafo se localiza como en grafo_sesion.py: GRAFO_HOME o ~/.grafo-home."""

    def setUp(self):
        super().setUp()
        self.central, _ = crear_central(self.base)
        self.p = crear_proyecto(self.base)
        self.home_file = Path(HOME_FALSO) / ".grafo-home"
        self.addCleanup(lambda: self.home_file.unlink() if self.home_file.exists() else None)

    def test_configurar_escribe_grafo_home(self):
        r = correr(CLI, ["configurar", "--repo", str(self.central)], self.p)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.home_file.read_text(encoding="utf-8").strip(), str(self.central.resolve()))

    def test_configurar_rechaza_lo_que_no_es_el_repo_del_grafo(self):
        r = correr(CLI, ["configurar", "--repo", str(self.p)], self.p)
        self.assertEqual(r.returncode, 1)
        self.assertIn("tools/grafo.py", r.stderr)
        self.assertFalse(self.home_file.exists())

    def test_lee_grafo_home_aunque_tenga_bom(self):
        # setup.ps1 puede escribirlo con BOM (Windows PowerShell 5.1).
        self.home_file.write_text(str(self.central), encoding="utf-8-sig")
        r = correr(CLI, ["estado", "--proyecto", str(self.p)], self.p)
        self.assertIn(str(self.central), r.stdout)

    def test_la_variable_de_entorno_tiene_prioridad(self):
        self.home_file.write_text(str(self.base / "otro-sitio"), encoding="utf-8")
        r = correr(CLI, ["estado", "--proyecto", str(self.p)], self.p, repo=self.central)
        self.assertIn(str(self.central), r.stdout)


class TestPaquete(unittest.TestCase):
    def test_hook_en_hooks_pendiente(self):
        datos = json.loads(leer(PLUGIN / "hooks" / "hooks.pendiente.json"))
        entradas = datos["hooks"]["PostToolUse"]
        mias = [e for e in entradas if "registrar_bitacora.py" in e["hooks"][0]["command"]]
        self.assertEqual(len(mias), 1)
        self.assertEqual(mias[0]["matcher"], "Edit|Write|MultiEdit")
        self.assertEqual(len(entradas), 2, "debe conservar el hook de formateo de Juan")
        self.assertIn("Stop", datos["hooks"], "debe conservar el hook de tests de Juan")
        # Hasta que se autorice, el hook de la bitácora no debe estar en el hooks.json activo.
        activo = leer(PLUGIN / "hooks" / "hooks.json")
        self.assertNotIn("registrar_bitacora", activo)
        self.assertIn("grafo_sesion.py", activo, "debe conservar el hook de sesión del RAG")

    def test_skills_nuevas(self):
        for nombre in ("iniciar-grafo", "bitacora", "publicar-grafo"):
            texto = leer(PLUGIN / "skills" / nombre / "SKILL.md")
            self.assertTrue(texto.startswith("---\nname: %s\n" % nombre), nombre)
            self.assertIn("description:", texto.split("---")[1])
        publicar = leer(PLUGIN / "skills" / "publicar-grafo" / "SKILL.md")
        self.assertIn("disable-model-invocation: true", publicar.split("---")[1])
        self.assertTrue(leer(PLUGIN / "skills" / "iniciar-grafo" / "CLAUDE.snippet.md").startswith(g.SNIPPET_MARCA))


if __name__ == "__main__":
    unittest.main()
