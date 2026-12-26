"""
Actualizar la app desde su repositorio de GitHub.

  buscar()     compara la versión instalada (const VERSION de app/ui/app.js) con la publicada en main.
  actualizar() trae la versión publicada encima de esta carpeta.

Si la carpeta es un clon de git se usa `git pull --ff-only`; si no, se baja el ZIP con urllib y se copia
encima. Los datos del usuario (programa/datos/) y el entorno (.venv/) no se tocan.
"""
import re
import shutil
import subprocess
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = "ivn-gonzalez/Postulux"
URL_VERSION = f"https://raw.githubusercontent.com/{REPO}/main/programa/app/ui/app.js"
URL_ZIP = f"https://codeload.github.com/{REPO}/zip/refs/heads/main"
RAIZ = Path(__file__).resolve().parent.parent.parent        # la carpeta de la app (postulux.sh y programa/)
GIT = (RAIZ / ".git").exists()


def descargar(url, destino, segundos=300):
    try:
        pedido = urllib.request.Request(url, headers={"User-Agent": "Postulux", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(pedido, timeout=segundos) as r, open(destino, "wb") as f:
            shutil.copyfileobj(r, f)
    except OSError as e:
        print("[actualizar]", e)
        raise RuntimeError("No pude conectarme con GitHub. Revisá tu conexión y probá de nuevo.")


def git(*args, segundos=120):
    try:
        r = subprocess.run(["git", *args], cwd=RAIZ, capture_output=True, text=True, timeout=segundos)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RuntimeError(f"No pude ejecutar git ({e}).")
    if r.returncode:
        print("[actualizar]", r.stderr[:600])
        raise RuntimeError(f"Falló «git {args[0]}»: {r.stderr.strip()[:300] or 'sin detalle'}")
    return r.stdout


def version_texto(texto):
    m = re.search(r"const VERSION = '(\d+(?:\.\d+)*)'", texto)
    if not m:
        raise RuntimeError("No encontré el número de versión.")
    return m.group(1)


def version_de(app_js):
    return version_texto(Path(app_js).read_text(encoding="utf-8", errors="replace"))


def mas_nueva(a, b):
    """¿La versión a es más nueva que la b? ("1.2.10" > "1.2.9")."""
    partes = lambda v: [int(x) for x in v.split(".")]
    x, y = partes(a), partes(b)
    largo = max(len(x), len(y))
    return x + [0] * (largo - len(x)) > y + [0] * (largo - len(y))


def instalada():
    return version_de(RAIZ / "programa" / "app" / "ui" / "app.js")


def publicada():
    if GIT:
        git("fetch", "origin", "main")
        return version_texto(git("show", "origin/main:programa/app/ui/app.js"))
    with tempfile.TemporaryDirectory(prefix="postulux-version-") as tmp:
        archivo = Path(tmp) / "app.js"
        descargar(URL_VERSION, archivo, 90)
        return version_de(archivo)


def buscar():
    """-> {"actual", "publicada", "hay"}"""
    nueva = publicada()
    actual = instalada()
    return {"actual": actual, "publicada": nueva, "hay": mas_nueva(nueva, actual)}


def actualizar():
    """Descarga e instala la versión publicada. -> {"version"}. Después hay que reiniciar la app."""
    actual = instalada()
    if GIT:
        nueva = publicada()
        if not mas_nueva(nueva, actual):
            raise RuntimeError(f"Lo publicado ({nueva}) no es más nuevo que lo que tenés ({actual}).")
        git("pull", "--ff-only", "origin", "main", segundos=300)
        return {"version": nueva}
    with tempfile.TemporaryDirectory(prefix="postulux-actualizar-", ignore_cleanup_errors=True) as tmp:
        paquete = Path(tmp) / "postulux.zip"
        descargar(URL_ZIP, paquete)
        with zipfile.ZipFile(paquete) as z:
            z.extractall(Path(tmp) / "nuevo")               # extractall no deja salir de la carpeta
        carpetas = [d for d in (Path(tmp) / "nuevo").iterdir() if d.is_dir()]
        origen = carpetas[0] if len(carpetas) == 1 else Path(tmp) / "nuevo"
        if not (origen / "programa" / "app" / "app.py").exists():
            raise RuntimeError("La descarga está incompleta: no se cambió nada.")
        if (origen / "programa" / "datos").exists():
            raise RuntimeError("La descarga trae una carpeta de datos que no debería: no se cambió nada.")
        nueva = version_de(origen / "programa" / "app" / "ui" / "app.js")
        if not mas_nueva(nueva, actual):
            raise RuntimeError(f"Lo publicado ({nueva}) no es más nuevo que lo que tenés ({actual}).")
        shutil.copytree(origen, RAIZ, dirs_exist_ok=True, ignore=shutil.ignore_patterns("datos", ".venv"))
    return {"version": nueva}
