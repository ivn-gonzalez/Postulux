"""
Qué navegador usa Playwright: el primero del sistema que haya.
Así no hace falta descargar Chromium con `playwright install`.
"""
import shutil

LINUX = ("google-chrome-stable", "chromium", "brave", "microsoft-edge-stable")


def binario_linux():
    return next((r for r in map(shutil.which, LINUX) if r), None)


def kwargs_playwright():
    """-> argumentos para launch_persistent_context ({} = el Chromium propio de Playwright)."""
    ruta = binario_linux()
    return {"executable_path": ruta} if ruta else {}
