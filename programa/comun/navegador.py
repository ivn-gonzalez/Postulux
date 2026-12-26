"""
El navegador del sistema: el que usa Playwright y tu Chrome personal para vincular cuentas.

Vincular cuenta: iniciás sesión en tu Chrome (con tus contraseñas y Google) y la app copia sus cookies
al perfil de la bolsa (datos/<bolsa>/perfil_edge/). Chrome graba las cookies en disco cada ~30 s, así
que vincular() espera hasta que aparezcan.
"""
import functools
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
from pathlib import Path

LINUX = ("google-chrome-stable", "chromium", "brave", "microsoft-edge-stable")
CHROME = Path.home() / ".config" / "google-chrome"
SESION_DIAS = 7
# headless nuevo + user-agent real: probado sin sesión en los listados públicos (dic 2026). Si una bolsa
# empieza a dar 403 o pedir verificación, se la saca de acá y vuelve a la ventana minimizada.
OCULTAS = {"computrabajo", "bumeran", "zonajobs", "empleosit", "linkedin"}


def binario_linux():
    return next((r for r in map(shutil.which, LINUX) if r), None)


def kwargs_playwright(args=None):
    ruta = binario_linux()
    kw = {"ignore_default_args": ["--enable-automation"], "args": list(args or []) + ["--disable-blink-features=AutomationControlled"]}
    if ruta:
        kw["executable_path"] = ruta
    return kw


@functools.cache
def user_agent():
    """El de Chrome normal: el headless manda "HeadlessChrome" y con eso las bolsas devuelven 403."""
    ruta = binario_linux()
    salida = subprocess.run([ruta, "--version"], capture_output=True, text=True).stdout if ruta else ""
    m = re.search(r"(\d+)\.", salida)
    return ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
            f"Chrome/{m.group(1) if m else '140'}.0.0.0 Safari/537.36")


def lanzar(p, perfil_dir, plataforma):
    """El Chrome de un motor. En OCULTAS, headless (no se ve nada); si no, ventana fuera de la pantalla
    que ventana_edge minimiza."""
    if plataforma in OCULTAS:
        return p.chromium.launch_persistent_context(str(perfil_dir), headless=True, user_agent=user_agent(),
                                                    viewport={"width": 1200, "height": 800}, **kwargs_playwright())
    return p.chromium.launch_persistent_context(str(perfil_dir), headless=False, viewport={"width": 1200, "height": 800},
                                                **kwargs_playwright(["--window-position=-2400,0"]))


def abrir_en_chrome(url):
    binario = shutil.which("google-chrome-stable")
    if not binario:
        raise RuntimeError("Para vincular la cuenta hace falta Google Chrome (google-chrome-stable).")
    subprocess.Popen([binario, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def copiar_base(base, destino):
    """Copia Cookies con su -wal/-shm/-journal y la deja consistente: al abrirla, SQLite aplica el WAL
    o deshace un journal a medio escribir (Chrome escribe mientras la copiamos)."""
    copia = Path(destino) / base.name
    for sufijo in ("", "-wal", "-shm", "-journal"):
        origen = base.with_name(base.name + sufijo)
        if origen.exists():
            shutil.copyfile(origen, copia.with_name(copia.name + sufijo))
    con = sqlite3.connect(copia)
    try:
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.execute("SELECT count(*) FROM sqlite_master").fetchone()
    finally:
        con.close()
    return copia


def a_playwright(c, ahora=None):
    """http.cookiejar.Cookie (de browser_cookie3) -> dict para ctx.add_cookies, o None si no sirve."""
    if not c.name or c.value is None or not c.domain:
        return None
    ahora = ahora or time.time()
    if c.expires and c.expires <= ahora:
        return None
    secure = bool(c.secure)
    return {"name": c.name, "value": c.value, "domain": c.domain, "path": c.path or "/", "secure": secure,
            "httpOnly": c.has_nonstandard_attr("HTTPOnly"),
            # browser_cookie3 no lee la columna samesite: None es lo más permisivo (Playwright lo exige con secure)
            "sameSite": "None" if secure else "Lax",
            # ponytail: las de sesión pasan a durar SESION_DIAS para que queden grabadas en perfil_edge/;
            # si el servidor ya no las acepta, la próxima corrida pide login como siempre
            "expires": float(c.expires) if c.expires else ahora + SESION_DIAS * 86400}


def sincronizar_cookies(ctx, dominios, vistas=None):
    """Copia al contexto las cookies de esos dominios de todos los perfiles de tu Chrome (el perfil
    modificado más recientemente gana). Agrega de a una y solo las nuevas o cambiadas en Chrome
    (vistas: lo ya copiado antes, así no se pisa una cookie que el sitio renovó). -> cuántas agregó."""
    vistas = {} if vistas is None else vistas
    try:
        import browser_cookie3
    except ImportError:
        raise RuntimeError("Falta browser-cookie3: reinstalá con ./postulux.sh (borrá antes la carpeta .venv).")
    bases = sorted([*CHROME.glob("*/Cookies"), *CHROME.glob("*/Network/Cookies")], key=lambda b: b.stat().st_mtime)
    nuevas = {}
    for base in bases:
        try:
            with tempfile.TemporaryDirectory(prefix="postulux-cookies-") as tmp:
                copia = copiar_base(base, tmp)
                for dom in dominios:
                    for c in browser_cookie3.chrome(cookie_file=str(copia), domain_name=dom):
                        item = a_playwright(c)
                        if item:
                            nuevas[(item["name"], item["domain"], item["path"])] = item
        except Exception as e:
            print(f"[cookies] no pude leer {base}: {e}")
    actuales = {(c["name"], c["domain"], c["path"]): c["value"] for c in ctx.cookies()}
    agregadas, fallidas = 0, []
    for clave, item in nuevas.items():
        if item["value"] in (actuales.get(clave), vistas.get(clave)):
            continue
        vistas[clave] = item["value"]
        try:
            ctx.add_cookies([item])
            agregadas += 1
        except Exception:
            fallidas.append(item["name"])
    if fallidas:
        print(f"[cookies] Playwright rechazó: {', '.join(fallidas)}")
    return agregadas


def vincular(m, url_login, dominios, probar):
    """Vincular cuenta (solo_cuenta) con tu Chrome. probar() navega a una página con sesión y devuelve
    algo verdadero (la página, por ejemplo) si entró. Devuelve lo que dio probar()."""
    vistas = {}
    sincronizar_cookies(m.ctx, dominios, vistas)
    ok = probar()
    if ok:
        return ok
    m.emitir("login", {"externo": True})
    abrir_en_chrome(url_login)
    while True:
        m.atender()
        m.esperar_navegador(3)
        # sin cookies nuevas no se recarga nada: Chrome las graba cada ~30 s
        if sincronizar_cookies(m.ctx, dominios, vistas):
            ok = probar()
            if ok:
                m.emitir("login_ok", {})
                return ok


def cerrar_perfil(perfil_dir):
    """Mata el Chrome de Playwright que usa ese perfil."""
    # ponytail: último recurso cuando un motor no cerró a tiempo (pkill por --user-data-dir); si el
    # perfil cambia de lugar o Playwright cambia el flag, no encuentra nada y no pasa nada
    subprocess.run(["pkill", "-f", "--", f"--user-data-dir={re.escape(str(perfil_dir))}"],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
