"""Indexador incremental: recorre los repositorios de la carpeta base y llena un
índice SQLite (símbolos, documentos, esquemas de BD, zips) con búsqueda FTS5.

Solo biblioteca estándar. No ejecuta código de los repositorios (solo ast/regex).
"""

import ast
import hashlib
import json
import os
import re
import sqlite3
import sys
import time
import warnings
import zipfile
from collections import Counter
from pathlib import Path

from tools.rag.config import DATOS, RAIZ, VERSION_INDICE

EXT_CODIGO = {".py", ".ts", ".tsx", ".js", ".jsx", ".mjs"}
EXT_DOC = {".md", ".markdown", ".rst"}
EXT_CONF = {".yaml", ".yml", ".toml", ".ini", ".cfg"}
EXT_SCRIPT = {".bat", ".cmd", ".ps1", ".sh"}
EXT_PESADO = {
    ".sqlite", ".sqlite3", ".db", ".pt", ".pth", ".onnx", ".joblib", ".pkl", ".h5",
    ".parquet", ".xlsx", ".zip", ".mp4", ".7z", ".exe", ".pptx", ".docx", ".pdf",
}
EXT_BD = {".sqlite", ".sqlite3", ".db"}
NOMBRE_CONF = re.compile(r"^(package\.json|requirements.*\.txt|pyproject\.toml|dockerfile|makefile)$", re.I)
NOMBRE_DOC_TXT = re.compile(r"(readme|leeme|guia|notas|changelog|cambiar|instruc|manifest)", re.I)
MARCADORES = {".git", "package.json", "pyproject.toml", "requirements.txt", "angular.json", "alembic.ini", "setup.py"}
EXT_ZIP_UTILES = {".py", ".sqlite", ".sqlite3", ".db", ".sql", ".md", ".pt", ".joblib", ".ts"}

SCHEMA = """
create table if not exists meta(k text primary key, v text);
create table if not exists repos(nombre text primary key, ruta text, remoto text, rama text,
    resumen text, n_indexados integer, actualizado real);
create table if not exists archivos(id integer primary key, repo text, ruta text, componente text,
    ext text, tipo text, tam integer, mtime integer, huella text, esquema text,
    es_test integer default 0, error text, unique(repo, ruta));
create index if not exists ix_arch_huella on archivos(huella);
create table if not exists simbolos(id integer primary key, archivo_id integer, repo text, ruta text,
    tipo text, nombre text, calificado text, linea integer, n_lineas integer, firma text,
    hash text, directo integer, deco text);
create index if not exists ix_sim_hash on simbolos(hash);
create index if not exists ix_sim_cal on simbolos(calificado);
create index if not exists ix_sim_nombre on simbolos(nombre);
create table if not exists bd(id integer primary key, archivo_id integer, repo text, ruta text,
    origen text, tabla text, columnas text, filas integer, firma text, linea integer);
create index if not exists ix_bd_tabla on bd(tabla);
create table if not exists chunks(id integer primary key, archivo_id integer, repo text, ruta text,
    linea integer, tipo text, titulo text, texto text, hash text);
create index if not exists ix_chunks_arch on chunks(archivo_id);
create virtual table if not exists fts using fts5(titulo, ident, texto, ruta,
    tokenize='unicode61 remove_diacritics 2');
create table if not exists zips(archivo_id integer, nombre text, tam integer);
"""


def abrir(solo_lectura=False):
    DATOS.mkdir(exist_ok=True)
    archivo = DATOS / "indice.sqlite"
    con = sqlite3.connect(str(archivo))
    con.row_factory = sqlite3.Row
    version = None
    try:
        version = con.execute("select v from meta where k='version'").fetchone()
        version = version["v"] if version else None
    except sqlite3.DatabaseError:
        pass
    if version != VERSION_INDICE:
        if solo_lectura:
            return con
        con.close()
        archivo.unlink(missing_ok=True)
        con = sqlite3.connect(str(archivo))
        con.row_factory = sqlite3.Row
        con.executescript(SCHEMA)
        con.execute("insert or replace into meta values('version', ?)", (VERSION_INDICE,))
        con.commit()
    return con


def sha(texto):
    return hashlib.sha1(texto.encode("utf-8", "replace")).hexdigest()


def huella_archivo(ruta, tam):
    """Hash completo si es pequeño; si no, muestreo (inicio, medio, final) + tamaño."""
    h = hashlib.sha1(str(tam).encode())
    try:
        with open(ruta, "rb") as f:
            if tam <= 2_000_000:
                h.update(f.read())
                return h.hexdigest()
            bloque = 262_144
            for pos in (0, max(0, tam // 2 - bloque // 2), max(0, tam - bloque)):
                f.seek(pos)
                h.update(f.read(bloque))
        return "~" + h.hexdigest()  # prefijo ~ = huella parcial
    except OSError:
        return None


def partir_identificadores(texto):
    texto = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", texto)
    return re.sub(r"[_\W]+", " ", texto).lower().strip()


def clasificar(nombre, ext):
    if ext in EXT_CODIGO:
        return "codigo"
    if ext in EXT_DOC:
        return "doc"
    if ext == ".sql":
        return "sql"
    if ext in EXT_CONF or NOMBRE_CONF.match(nombre):
        return "conf"
    if ext in EXT_SCRIPT:
        return "script"
    if ext == ".txt" and NOMBRE_DOC_TXT.search(nombre):
        return "doc"
    if ext in EXT_PESADO:
        return "pesado"
    return None


def es_ruta_test(ruta):
    r = "/" + ruta.lower()
    return "/tests/" in r or "/test/" in r or "/__tests__/" in r or "/test_" in r or r.endswith(("_test.py", ".spec.ts", ".test.ts", ".test.js"))


# ----------------------------------------------------------------- Python

class _Visitante:
    def __init__(self, lineas):
        self.lineas = lineas
        self.simbolos = []
        self.tablas = []

    def _doc_y_cuerpo(self, nodo):
        cuerpo = list(nodo.body)
        if cuerpo and isinstance(cuerpo[0], ast.Expr) and isinstance(getattr(cuerpo[0], "value", None), ast.Constant) \
                and isinstance(cuerpo[0].value.value, str):
            cuerpo = cuerpo[1:]
        return ast.get_docstring(nodo) or "", cuerpo

    def recorrer(self, nodo, prefijo="", directo=True):
        for hijo in ast.iter_child_nodes(nodo):
            if isinstance(hijo, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                self._simbolo(hijo, prefijo, directo, nodo)
            elif isinstance(hijo, (ast.If, ast.Try, ast.With, ast.For, ast.While)):
                self.recorrer(hijo, prefijo, False)

    def _simbolo(self, n, prefijo, directo, padre):
        es_clase = isinstance(n, ast.ClassDef)
        doc, cuerpo = self._doc_y_cuerpo(n)
        calificado = prefijo + n.name
        fin = getattr(n, "end_lineno", n.lineno)
        try:
            args = "" if es_clase else ast.unparse(n.args)
            deco = "; ".join(ast.unparse(d) for d in n.decorator_list)
        except Exception:  # noqa: BLE001
            args, deco = "", ""
        bases = ""
        if es_clase and n.bases:
            try:
                bases = "(" + ", ".join(ast.unparse(b) for b in n.bases) + ")"
            except Exception:  # noqa: BLE001
                pass
        if es_clase:
            tipo, firma = "clase", f"class {n.name}{bases}"
        else:
            tipo = "metodo" if prefijo else "funcion"
            pre = "async def" if isinstance(n, ast.AsyncFunctionDef) else "def"
            firma = f"{pre} {n.name}({args})"
        cuerpo_dump = ast.dump(ast.Module(body=cuerpo, type_ignores=[])) if cuerpo else ""
        h = sha(("c" if es_clase else "f") + args + cuerpo_dump)
        inicio = min([n.lineno] + [d.lineno for d in n.decorator_list])
        fragmento = "\n".join(self.lineas[n.lineno - 1:min(fin, n.lineno + 24)])[:1600]
        self.simbolos.append({
            "tipo": tipo, "nombre": n.name, "calificado": calificado, "linea": inicio,
            "n_lineas": fin - inicio + 1, "firma": firma, "hash": h, "directo": int(directo),
            "deco": deco, "doc": doc, "fragmento": fragmento,
        })
        if es_clase:
            self._modelo(n, inicio)
            self.recorrer(n, calificado + ".", True)

    def _modelo(self, clase, linea):
        tabla, columnas = None, []
        for s in clase.body:
            if isinstance(s, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "__tablename__" for t in s.targets):
                if isinstance(s.value, ast.Constant) and isinstance(s.value.value, str):
                    tabla = s.value.value
            targets = []
            valor = None
            if isinstance(s, ast.Assign):
                targets, valor = [t for t in s.targets if isinstance(t, ast.Name)], s.value
            elif isinstance(s, ast.AnnAssign) and isinstance(s.target, ast.Name):
                targets, valor = [s.target], s.value
            if isinstance(valor, ast.Call):
                f = valor.func
                nombre_f = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
                if nombre_f in {"Column", "mapped_column"}:
                    columnas += [t.id for t in targets]
        if tabla:
            self.tablas.append({"origen": "modelo", "tabla": tabla, "columnas": columnas, "linea": linea})


def _migraciones(arbol):
    tablas = []
    for n in ast.walk(arbol):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "create_table" and n.args \
                and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str):
            cols = []
            for a in n.args[1:]:
                if isinstance(a, ast.Call) and getattr(a.func, "attr", getattr(a.func, "id", "")) == "Column" \
                        and a.args and isinstance(a.args[0], ast.Constant):
                    cols.append(str(a.args[0].value))
            tablas.append({"origen": "migracion", "tabla": n.args[0].value, "columnas": cols, "linea": n.lineno})
    return tablas


def analizar_python(texto):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        arbol = ast.parse(texto)
    v = _Visitante(texto.splitlines())
    v.recorrer(arbol)
    doc_modulo = ast.get_docstring(arbol) or ""
    return v.simbolos, v.tablas + _migraciones(arbol), doc_modulo


# --------------------------------------------------------------- TS / JS

RE_TS = [
    ("clase", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:abstract\s+)?class\s+(\w+)")),
    ("funcion", re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?function\s*\*?\s*(\w+)")),
    ("funcion", re.compile(r"^\s*(?:export\s+)?(?:const|let)\s+(\w+)\s*(?::[^=]+)?=\s*(?:async\s*)?(?:\([^)]*\)|\w+)\s*(?::[^=]+)?=>")),
    ("tipo", re.compile(r"^\s*(?:export\s+)?interface\s+(\w+)")),
    ("tipo", re.compile(r"^\s*(?:export\s+)?type\s+(\w+)\s*=")),
    ("metodo", re.compile(r"^\s{2,}(?:(?:public|private|protected|static|async|override|readonly)\s+)*(?!if\b|for\b|while\b|switch\b|catch\b|constructor\b|function\b|return\b)(\w+)\s*\([^)]*\)\s*(?::\s*[^{;=]+)?\{\s*$")),
]


def analizar_ts(texto):
    lineas = texto.splitlines()
    simbolos = []
    for i, linea in enumerate(lineas):
        for tipo, rx in RE_TS:
            m = rx.match(linea)
            if not m:
                continue
            nombre = m.group(1)
            fin, saldo, visto = i, 0, False
            for j in range(i, min(len(lineas), i + 200)):
                saldo += lineas[j].count("{") - lineas[j].count("}")
                visto = visto or "{" in lineas[j]
                fin = j
                if visto and saldo <= 0:
                    break
            cuerpo = "\n".join(lineas[i:fin + 1])
            norm = re.sub(r"//.*|/\*.*?\*/|\s+", "", cuerpo, flags=re.S)
            simbolos.append({
                "tipo": tipo, "nombre": nombre, "calificado": nombre, "linea": i + 1,
                "n_lineas": fin - i + 1, "firma": linea.strip()[:160], "hash": sha(norm), "directo": 1,
                "deco": "", "doc": "", "fragmento": cuerpo[:1600],
            })
            break
    return simbolos


# ------------------------------------------------------------------ SQL

RE_CREATE = re.compile(r"create\s+table\s+(?:if\s+not\s+exists\s+)?[`\"\[]?([\w.]+)[`\"\]]?\s*\((.*?)\)\s*;", re.I | re.S)
PALABRAS_RESTRICCION = {"primary", "foreign", "unique", "constraint", "check", "key", "index"}


def analizar_sql(texto):
    tablas = []
    for m in RE_CREATE.finditer(texto):
        cols = []
        nivel, actual = 0, ""
        for ch in m.group(2) + ",":
            if ch == "(":
                nivel += 1
            elif ch == ")":
                nivel -= 1
            if ch == "," and nivel == 0:
                tok = actual.strip().split()
                if tok and tok[0].strip("`\"[]").lower() not in PALABRAS_RESTRICCION:
                    cols.append(tok[0].strip("`\"[]"))
                actual = ""
            else:
                actual += ch
        tablas.append({"origen": "sql", "tabla": m.group(1), "columnas": cols,
                       "linea": texto[:m.start()].count("\n") + 1})
    return tablas


# ---------------------------------------------------------------- SQLite

def inspeccionar_sqlite(ruta, limite_seg=6.0):
    """Devuelve lista de tablas [(nombre, [(col, tipo)], filas)] o None si no es SQLite."""
    try:
        with open(ruta, "rb") as f:
            if f.read(16) != b"SQLite format 3\x00":
                return None
    except OSError:
        return None
    uri = "file:" + str(Path(ruta).resolve()).replace("\\", "/").replace("?", "%3f").replace("#", "%23") + "?mode=ro&immutable=1"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=2)
    except sqlite3.DatabaseError:
        return None
    resultado = []
    try:
        inicio = time.time()
        for (nombre,) in con.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%' order by name").fetchall():
            cols = [(c[1], c[2]) for c in con.execute(f'pragma table_info("{nombre}")')]
            filas = None
            if time.time() - inicio < limite_seg:
                try:
                    filas = con.execute(f'select count(*) from "{nombre}"').fetchone()[0]
                except sqlite3.DatabaseError:
                    filas = None
            resultado.append((nombre, cols, filas))
    except sqlite3.DatabaseError:
        return resultado or None
    finally:
        con.close()
    return resultado


# -------------------------------------------------------------- Markdown

def trozos_markdown(texto, max_chars=1800):
    pila, bloque, ini, salida = [], [], 1, []

    def cerrar(fin_linea):
        cuerpo = "\n".join(bloque).strip()
        if cuerpo:
            salida.append((ini, " > ".join(t for _, t in pila) or "(inicio)", cuerpo))

    for n, linea in enumerate(texto.splitlines(), 1):
        m = re.match(r"^(#{1,6})\s+(.*)", linea)
        if m:
            cerrar(n)
            nivel = len(m.group(1))
            while pila and pila[-1][0] >= nivel:
                pila.pop()
            pila.append((nivel, m.group(2).strip()))
            bloque, ini = [], n
        else:
            bloque.append(linea)
            if sum(len(x) + 1 for x in bloque) > max_chars and not linea.strip():
                cerrar(n)
                bloque, ini = [], n + 1
    cerrar(0)
    return salida


# ------------------------------------------------------------ Orquestador

def datos_git(carpeta):
    info = {"remoto": None, "rama": None}
    git = carpeta / ".git"
    try:
        if git.is_file():  # worktree/submódulo
            return info
        head = (git / "HEAD").read_text(encoding="utf-8").strip()
        info["rama"] = head.split("/")[-1] if head.startswith("ref:") else head[:10]
        m = re.search(r'\[remote "origin"\][^\[]*?url\s*=\s*(\S+)', (git / "config").read_text(encoding="utf-8"), re.S)
        info["remoto"] = re.sub(r"//[^/@\s]*@", "//", m.group(1)) if m else None  # sin credenciales
    except OSError:
        pass
    return info


def descubrir_repos(cfg):
    base = cfg["base_abs"]
    excluidos = {x.lower() for x in cfg["excluir_repos"]}
    repos = []
    for d in sorted(base.iterdir(), key=lambda p: p.name.casefold()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        if d.resolve() == RAIZ.resolve() or d.name.lower() in excluidos:
            continue
        repos.append(d)
    return repos


def _borrar_archivo(con, archivo_id):
    if con.execute("select 1 from sqlite_master where name='vec'").fetchone():
        con.execute("delete from vec where chunk_id in (select id from chunks where archivo_id=?)", (archivo_id,))
    con.execute("delete from fts where rowid in (select id from chunks where archivo_id=?)", (archivo_id,))
    for tabla in ("chunks", "simbolos", "bd", "zips"):
        con.execute(f"delete from {tabla} where archivo_id=?", (archivo_id,))


def _chunk(con, aid, repo, ruta, linea, tipo, titulo, texto):
    texto = texto.strip()
    if not titulo and not texto:
        return
    cur = con.execute(
        "insert into chunks(archivo_id,repo,ruta,linea,tipo,titulo,texto,hash) values(?,?,?,?,?,?,?,?)",
        (aid, repo, ruta, linea, tipo, titulo, texto, sha(tipo + titulo + texto)))
    ident = partir_identificadores(titulo + " " + ruta + " " + texto[:400])
    con.execute("insert into fts(rowid,titulo,ident,texto,ruta) values(?,?,?,?,?)",
                (cur.lastrowid, titulo, ident, texto, ruta))


def _leer_texto(ruta, max_bytes):
    try:
        if os.path.getsize(ruta) > max_bytes:
            return None
        texto = Path(ruta).read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None
    if str(ruta).lower().endswith((".js", ".mjs")) and max((len(l) for l in texto.splitlines()), default=0) > 2000:
        return ""  # bundle minificado: no es código fuente que indexar
    return texto


def _insertar_bd(con, aid, repo, ruta, origen, tabla, columnas, filas=None, linea=None):
    firma = sha(tabla.lower() + "|" + ",".join(sorted(c.lower() for c in columnas)))
    con.execute("insert into bd(archivo_id,repo,ruta,origen,tabla,columnas,filas,firma,linea) values(?,?,?,?,?,?,?,?,?)",
                (aid, repo, ruta, origen, tabla, ",".join(columnas), filas, firma, linea))
    if origen != "sqlite":
        _chunk(con, aid, repo, ruta, linea or 1, "bd", f"tabla {tabla} ({origen})", "columnas: " + ", ".join(columnas))


def procesar_archivo(con, cfg, aid, repo, ruta_rel, ruta_abs, tipo, ext, tam):
    """Rellena símbolos/chunks/bd de un archivo nuevo o modificado. Devuelve (esquema, error)."""
    esquema, error = None, None
    if tipo == "codigo":
        texto = _leer_texto(ruta_abs, cfg["max_bytes_texto"])
        if not texto:
            return None, None  # demasiado grande, ilegible o minificado: se omite en silencio
        if ext == ".py":
            try:
                simbolos, tablas, doc_modulo = analizar_python(texto)
            except (SyntaxError, ValueError, RecursionError) as e:
                return None, f"sintaxis: {e}"
            doc_mod = doc_modulo
        else:
            simbolos, tablas, doc_mod = analizar_ts(texto), [], ""
        nombres = ", ".join(s["calificado"] for s in simbolos[:60])
        _chunk(con, aid, repo, ruta_rel, 1, "modulo", f"módulo {ruta_rel}",
               (doc_mod + chr(10) if doc_mod else "") + (f"define: {nombres}" if nombres else ""))
        for s in simbolos:
            con.execute(
                "insert into simbolos(archivo_id,repo,ruta,tipo,nombre,calificado,linea,n_lineas,firma,hash,directo,deco) values(?,?,?,?,?,?,?,?,?,?,?,?)",
                (aid, repo, ruta_rel, s["tipo"], s["nombre"], s["calificado"], s["linea"], s["n_lineas"],
                 s["firma"], s["hash"], s["directo"], s["deco"]))
            cuerpo = (s["deco"] + "\n" if s["deco"] else "") + s["firma"] + ("\n" + s["doc"] if s["doc"] else "") + "\n" + s["fragmento"]
            _chunk(con, aid, repo, ruta_rel, s["linea"], "codigo", f'{s["tipo"]} {s["calificado"]}', cuerpo)
        for t in tablas:
            _insertar_bd(con, aid, repo, ruta_rel, t["origen"], t["tabla"], t["columnas"], None, t["linea"])
    elif tipo == "doc":
        texto = _leer_texto(ruta_abs, cfg["max_bytes_texto"])
        if texto is not None:
            for linea, titulo, cuerpo in trozos_markdown(texto):
                _chunk(con, aid, repo, ruta_rel, linea, "doc", f"{Path(ruta_rel).name} · {titulo}", cuerpo)
    elif tipo == "sql":
        texto = _leer_texto(ruta_abs, cfg["max_bytes_texto"])
        if texto is not None:
            for t in analizar_sql(texto):
                _insertar_bd(con, aid, repo, ruta_rel, "sql", t["tabla"], t["columnas"], None, t["linea"])
            _chunk(con, aid, repo, ruta_rel, 1, "sql", f"sql {Path(ruta_rel).name}", texto[:1500])
    elif tipo in ("conf", "script"):
        texto = _leer_texto(ruta_abs, 200_000)
        if texto is not None:
            _chunk(con, aid, repo, ruta_rel, 1, tipo, f"{tipo} {Path(ruta_rel).name}", texto[:1500])
    elif tipo == "pesado":
        if ext in EXT_BD:
            tablas = inspeccionar_sqlite(ruta_abs)
            if tablas is not None:
                esquema = sha(json.dumps([(n, sorted(c for c, _ in cols)) for n, cols, _ in tablas]))
                for nombre, cols, filas in tablas:
                    _insertar_bd(con, aid, repo, ruta_rel, "sqlite", nombre, [c for c, _ in cols], filas)
                    _chunk(con, aid, repo, ruta_rel, 1, "bd", f"tabla {nombre} (sqlite)",
                           "columnas: " + ", ".join(f"{c} {t}" for c, t in cols))
        elif ext == ".zip":
            try:
                with zipfile.ZipFile(ruta_abs) as z:
                    util = [(i.filename, i.file_size) for i in z.infolist()
                            if not i.is_dir() and os.path.splitext(i.filename)[1].lower() in EXT_ZIP_UTILES]
                    todos = len(z.infolist())
                con.executemany("insert into zips(archivo_id,nombre,tam) values(?,?,?)", [(aid, n, t) for n, t in util])
                _chunk(con, aid, repo, ruta_rel, 1, "zip", f"zip {Path(ruta_rel).name}", f"{todos} entradas")
            except (zipfile.BadZipFile, OSError, NotImplementedError) as e:
                error = f"zip ilegible: {e}"
    return esquema, error


def recorrer_repo(carpeta, ignorar):
    for r, dirs, archivos in os.walk(carpeta):
        marcado = bool(MARCADORES & (set(dirs) | set(archivos)))
        dirs[:] = [d for d in dirs if d.lower() not in ignorar and not d.endswith(".egg-info")]
        yield r, archivos, marcado


def indexar_repo(con, cfg, carpeta, forzar, log):
    repo = carpeta.name
    ignorar = {d.lower() for d in cfg["ignorar_dirs"]}
    previos = {r["ruta"]: r for r in con.execute("select * from archivos where repo=?", (repo,))}
    vistos, otros, componentes = set(), Counter(), {}
    nuevos = cambiados = 0
    for r, nombres, marcado in recorrer_repo(carpeta, ignorar):
        rel_dir = os.path.relpath(r, carpeta).replace("\\", "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        if marcado and rel_dir.count("/") < 4:
            componentes[rel_dir] = True
        for nombre in nombres:
            ext = os.path.splitext(nombre)[1].lower()
            tipo = clasificar(nombre, ext)
            if tipo is None:
                otros[ext or "(sin ext)"] += 1
                continue
            ruta_abs = os.path.join(r, nombre)
            ruta_rel = (rel_dir + "/" + nombre) if rel_dir else nombre
            try:
                st = os.stat(ruta_abs)
            except OSError:
                continue
            vistos.add(ruta_rel)
            previo = previos.get(ruta_rel)
            mtime = int(st.st_mtime)
            if previo and not forzar and previo["tam"] == st.st_size and previo["mtime"] == mtime:
                continue
            if previo:
                _borrar_archivo(con, previo["id"])
                con.execute("delete from archivos where id=?", (previo["id"],))
                cambiados += 1
            else:
                nuevos += 1
            cur = con.execute(
                "insert into archivos(repo,ruta,ext,tipo,tam,mtime,huella,es_test) values(?,?,?,?,?,?,?,?)",
                (repo, ruta_rel, ext, tipo, st.st_size, mtime, huella_archivo(ruta_abs, st.st_size), int(es_ruta_test(ruta_rel))))
            aid = cur.lastrowid
            esquema, error = procesar_archivo(con, cfg, aid, repo, ruta_rel, ruta_abs, tipo, ext, st.st_size)
            con.execute("update archivos set esquema=?, error=? where id=?", (esquema, error, aid))
    eliminados = 0
    for ruta_rel, previo in previos.items():
        if ruta_rel not in vistos:
            _borrar_archivo(con, previo["id"])
            con.execute("delete from archivos where id=?", (previo["id"],))
            eliminados += 1
    # componente = directorio marcador más profundo que contiene al archivo
    comps = sorted(componentes, key=len, reverse=True)
    for aid, ruta in con.execute("select id, ruta from archivos where repo=?", (repo,)).fetchall():
        comp = next((c for c in comps if c == "" or ruta.startswith(c + "/")), "")
        con.execute("update archivos set componente=? where id=?", (comp, aid))
    n = con.execute("select count(*) from archivos where repo=?", (repo,)).fetchone()[0]
    g = datos_git(carpeta)
    con.execute("insert or replace into repos values(?,?,?,?,?,?,?)",
                (repo, str(carpeta), g["remoto"], g["rama"], json.dumps(dict(otros.most_common(15))), n, time.time()))
    con.commit()
    log(f"  {repo}: +{nuevos} nuevos, ~{cambiados} modificados, -{eliminados} eliminados ({n} indexados)")
    return nuevos + cambiados + eliminados


def actualizar(cfg, forzar=False, solo=None, log=lambda *_: None):
    base = cfg["base_abs"]
    if not base.is_dir():
        raise SystemExit(f"No existe la carpeta base: {base}")
    con = abrir()
    repos = descubrir_repos(cfg)
    if solo:
        repos = [r for r in repos if r.name.lower() in {s.lower() for s in solo}]
    log(f"Base: {base} ({len(repos)} repositorios)")
    cambios = 0
    for carpeta in repos:
        cambios += indexar_repo(con, cfg, carpeta, forzar, log)
    # repos que ya no existen
    if not solo:
        existentes = {r.name for r in repos}
        for (nombre,) in con.execute("select nombre from repos").fetchall():
            if nombre not in existentes:
                for (aid,) in con.execute("select id from archivos where repo=?", (nombre,)).fetchall():
                    _borrar_archivo(con, aid)
                con.execute("delete from archivos where repo=?", (nombre,))
                con.execute("delete from repos where nombre=?", (nombre,))
                log(f"  {nombre}: ya no existe, eliminado del índice")
                cambios += 1
    con.execute("insert or replace into meta values('base', ?)", (str(base),))
    con.execute("insert or replace into meta values('ultima_actualizacion', ?)", (str(time.time()),))
    con.commit()
    return con, cambios
