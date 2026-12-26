"""
Prueba sin red ni navegador: cookies de Chrome (copia con WAL, normalización, add de a una), el
lanzador headless y "Todas las bolsas" con motores falsos (fases de cada bolsa incluidas). No abre Chrome, no entra a ninguna bolsa, no se postula.

    .venv/bin/python programa/prueba_sin_red.py
"""
import http.cookiejar
import sqlite3
import sys
import tempfile
import threading
import time
import types
from pathlib import Path

RAIZ = Path(__file__).resolve().parent
sys.path[:0] = [str(RAIZ / "app"), str(RAIZ / "comun")]
import navegador  # noqa: E402
import motor_todas  # noqa: E402
from motor_computrabajo import Cancelado  # noqa: E402

AHORA = 1_800_000_000


def galleta(nombre, valor, dominio, expira=None, secure=True, http_only=True):
    return http.cookiejar.Cookie(0, nombre, valor, None, False, dominio, True, dominio.startswith("."), "/", True,
                                 secure, expira, expira is None, None, None, {"HTTPOnly": None} if http_only else {})


def prueba_copia_wal(tmp):
    base = tmp / "Default" / "Cookies"
    base.parent.mkdir()
    viva = sqlite3.connect(base)
    viva.execute("PRAGMA journal_mode=WAL")
    viva.execute("PRAGMA wal_autocheckpoint=0")
    viva.execute("CREATE TABLE cookies (name TEXT)")
    viva.execute("INSERT INTO cookies VALUES ('sesion')")
    viva.commit()                                   # queda solo en Cookies-wal: la conexión sigue abierta
    assert base.with_name("Cookies-wal").stat().st_size > 0
    with tempfile.TemporaryDirectory() as destino:
        copia = navegador.copiar_base(base, destino)
        assert sqlite3.connect(copia).execute("SELECT name FROM cookies").fetchall() == [("sesion",)]
    viva.close()


def prueba_normalizacion():
    p = navegador.a_playwright(galleta("a", "1", ".bumeran.com.ar", AHORA + 60), AHORA)
    assert p == {"name": "a", "value": "1", "domain": ".bumeran.com.ar", "path": "/", "secure": True,
                 "httpOnly": True, "sameSite": "None", "expires": float(AHORA + 60)}, p
    p = navegador.a_playwright(galleta("b", "2", "www.bumeran.com.ar", secure=False, http_only=False), AHORA)
    assert (p["httpOnly"], p["sameSite"], p["expires"]) == (False, "Lax", AHORA + navegador.SESION_DIAS * 86400), p
    assert navegador.a_playwright(galleta("c", "3", ".x.com", AHORA - 1), AHORA) is None      # vencida
    assert navegador.a_playwright(galleta("", "3", ".x.com"), AHORA) is None                  # sin nombre


class CtxFalso:
    def __init__(self):
        self.guardadas = []

    def cookies(self):
        return list(self.guardadas)

    def add_cookies(self, lista):
        assert len(lista) == 1, "tiene que agregar de a una"
        if lista[0]["name"] == "mala":
            raise ValueError("Invalid cookie fields")
        self.guardadas.append(lista[0])


def prueba_sincronizar(tmp):
    navegador.CHROME = tmp                           # la base de prueba_copia_wal hace de perfil Default
    vencen = time.time() + 3600
    falsas = [galleta("token_auth_postulante", "t1", ".bumeran.com.ar", vencen),
              galleta("mala", "x", ".bumeran.com.ar", vencen), galleta("otra", "o", "www.bumeran.com.ar")]
    pedidos = []

    def chrome(cookie_file, domain_name):
        pedidos.append((Path(cookie_file).parent != tmp / "Default", domain_name))
        return list(falsas)
    sys.modules["browser_cookie3"] = types.SimpleNamespace(chrome=chrome)
    ctx, vistas = CtxFalso(), {}
    assert navegador.sincronizar_cookies(ctx, ["bumeran.com.ar"], vistas) == 2       # la mala no tira las otras
    assert pedidos == [(True, "bumeran.com.ar")], pedidos                             # leyó la copia, no la viva
    assert {c["name"] for c in ctx.guardadas} == {"token_auth_postulante", "otra"}
    assert navegador.sincronizar_cookies(ctx, ["bumeran.com.ar"], vistas) == 0       # nada nuevo
    ctx.guardadas[0] = {**ctx.guardadas[0], "value": "renovada"}                      # el sitio la renovó
    assert navegador.sincronizar_cookies(ctx, ["bumeran.com.ar"], vistas) == 0       # no se pisa con la vieja
    falsas[0] = galleta("token_auth_postulante", "t2", ".bumeran.com.ar", vencen)    # cambió en Chrome
    assert navegador.sincronizar_cookies(ctx, ["bumeran.com.ar"], vistas) == 1


def prueba_lanzar():
    pedidos = []
    p = types.SimpleNamespace(chromium=types.SimpleNamespace(
        launch_persistent_context=lambda perfil, **kw: pedidos.append(kw) or "ctx"))
    assert navegador.lanzar(p, "/tmp/x", "bumeran") == "ctx"
    navegador.lanzar(p, "/tmp/x", "fuera_de_ocultas")
    oculto, visible = pedidos
    assert oculto["headless"] and "Headless" not in oculto["user_agent"] and "Chrome/" in oculto["user_agent"], oculto
    assert not any("window-position" in a for a in oculto["args"]), oculto
    assert not visible["headless"] and "--window-position=-2400,0" in visible["args"], visible


# ---------------------------------------------------------------------- Todas las bolsas
class MotorFalso:
    guion = None

    def __init__(self, emitir):
        self.emitir, self.cancelado, self.recibidos = emitir, False, []
        self.perfil_dir = f"/tmp/perfil-{self.plat}"
        self.listo = threading.Event()

    def enviar_comando(self, nombre, datos):
        self.recibidos.append((nombre, datos))

    def correr(self):
        try:
            type(self).guion(self)
        except Cancelado:
            pass


def falso(plat, guion):
    return type(f"Motor_{plat}", (MotorFalso,), {"plat": plat, "guion": staticmethod(guion)})


def bien(m):
    m.emitir("grupos", {"items": [{"gid": "1", "titulo": "Dev", "empresa": "ACME"}]})
    m.emitir("listado", {"total": 3, "retoma": 0})
    m.emitir("progreso", {"hechos": 1, "total": 3, "aptos": 1, "busqueda": 0})
    m.emitir("pausa", {"pausado": True})            # lo confirma Todas, no cada bolsa
    m.emitir("fase1_fin", {"ok": 0})
    m.listo.wait(5)                                 # como los reales: sigue vivo atendiendo decisiones


def vencida(m):
    m.emitir("login", {})
    raise AssertionError("login tenía que cortar esta bolsa")


def falla(m):
    m.emitir("fatal", {"texto": "Traceback falso"})


def trabada(m):
    while not m.listo.is_set():                     # ignora cancelado, como un Chrome colgado
        time.sleep(0.05)


def armar_todas(clases, tmp):
    motor_todas.CLASES = clases
    motor_todas.cuenta.leer = lambda p: {"vinculada": True}
    motor_todas.MotorTodas._tiene_busquedas_activas = lambda self, p: True
    motor_todas.rutas.registros = lambda: tmp
    eventos = []
    t = motor_todas.MotorTodas(lambda tipo, d=None: eventos.append((tipo, d or {})))
    return t, eventos


def esperar(cond, seg=5):
    fin = time.time() + seg
    while not cond():
        assert time.time() < fin, "timeout"
        time.sleep(0.02)


def prueba_todas(tmp):
    t, ev = armar_todas([("computrabajo", "Computrabajo", falso("computrabajo", bien)),
                         ("linkedin", "LinkedIn", falso("linkedin", bien)),
                         ("bumeran", "Bumeran", falso("bumeran", vencida)),
                         ("zonajobs", "ZonaJobs", falso("zonajobs", falla))], tmp)
    hilo = threading.Thread(target=t.correr)
    hilo.start()
    esperar(lambda: len(t._motores) == 4 and len(t._fin_lectura) == 4)
    tipos = [e[0] for e in ev]
    assert "login" not in tipos and "pausa" not in tipos and "fatal" not in tipos, tipos
    avisos = [d["texto"] for tp, d in ev if tp == "aviso"]
    assert any("Se venció la sesión de Bumeran" in a for a in avisos), avisos
    assert any(a.startswith("[ZonaJobs] Falló") for a in avisos), avisos
    assert (tmp / "errores.log").read_text(encoding="utf-8").count("Traceback falso") == 1
    grupos = [d for tp, d in ev if tp == "grupos"][-1]["items"]
    assert sorted(i["gid"] for i in grupos) == ["computrabajo:1", "linkedin:1"], grupos
    assert grupos[0]["empresa"].startswith("ACME · ")
    assert [d for tp, d in ev if tp == "listado"][-1]["total"] == 6
    prog = [d for tp, d in ev if tp == "progreso"][-1]
    assert (prog["hechos"], prog["total"], prog["aptos"]) == (2, 6, 2), prog
    # las 4 terminaron de leer, pero computrabajo y linkedin siguen vivas: igual sale un fase1_fin
    assert [d for tp, d in ev if tp == "fase1_fin"] == [{"fallo": True}]
    assert t._hilos["computrabajo"].is_alive() and t._hilos["linkedin"].is_alive()
    fases = lambda: {b["plat"]: b["fase"] for b in [d for tp, d in ev if tp == "bolsas"][-1]["items"]}  # noqa: E731
    assert fases() == {"computrabajo": "listo", "linkedin": "listo",
                       "bumeran": "vencida", "zonajobs": "error"}, fases()
    assert any(b["plat"] == "computrabajo" and b["fase"] == "recorriendo"
               for tp, d in ev if tp == "bolsas" for b in d["items"])
    barra = {b["plat"]: b for b in [d for tp, d in ev if tp == "bolsas"][-1]["items"]}["computrabajo"]
    assert (barra["nombre"], barra["hechos"], barra["total"]) == ("Computrabajo", 1, 3), barra

    ct, li = t._motores["computrabajo"], t._motores["linkedin"]
    t.enviar_comando("descartar", {"gid": "linkedin:1"})
    t.enviar_comando("deshacer", {"gid": "linkedin:1"})
    t.enviar_comando("recuperar", {"id": "computrabajo:abc"})
    t.enviar_comando("auto", {"activo": True})
    t.enviar_comando("pausa", {"pausado": True})
    assert li.recibidos[:2] == [("descartar", {"gid": "1"}), ("deshacer", {})], li.recibidos
    assert ct.recibidos[0] == ("recuperar", {"id": "abc"}), ct.recibidos
    assert ("auto", {"activo": True}) in ct.recibidos and not any(n == "auto" for n, _ in li.recibidos)
    assert ("pausa", {"pausado": True}) in li.recibidos
    assert [e for e in ev if e[0] == "pausa"] == [("pausa", {"pausado": True})]
    assert [e for e in ev if e[0] == "auto"] == [("auto", {"activo": True})]

    ct.listo.set()
    li.listo.set()
    hilo.join(5)
    assert not hilo.is_alive()
    fin = [d for tp, d in ev if tp == "fase1_fin"]
    assert fin == [{"fallo": True}], fin
    assert fases() == {"computrabajo": "listo", "linkedin": "listo", "bumeran": "vencida", "zonajobs": "error"}, fases()


def prueba_cancelar(tmp):
    matados = []
    motor_todas.navegador.cerrar_perfil = matados.append
    motor_todas.CIERRE_SEG = 0.5
    t, ev = armar_todas([("computrabajo", "Computrabajo", falso("computrabajo", bien)),
                         ("empleosit", "EmpleosIT", falso("empleosit", trabada))], tmp)
    hilo = threading.Thread(target=t.correr)
    hilo.start()
    esperar(lambda: len(t._motores) == 2 and any(e[0] == "grupos" for e in ev))
    t._motores["computrabajo"].listo.set()          # esta cierra sola al cancelar
    t.cancelado = True
    assert all(m.cancelado for m in t._motores.values())
    hilo.join(5)
    assert not hilo.is_alive()
    assert matados == ["/tmp/perfil-empleosit"], matados
    assert not any(e[0] == "fase1_fin" for e in ev)
    t._motores["empleosit"].listo.set()


def prueba_fin_simultaneo(tmp):
    barrera = threading.Barrier(5)

    def junta(m):                                   # las 5 terminan de leer en el mismo instante
        barrera.wait(5)
        m.emitir("fase1_fin", {})
        m.listo.wait(5)
    plats = ["computrabajo", "bumeran", "zonajobs", "empleosit", "linkedin"]
    t, ev = armar_todas([(p, p.title(), falso(p, junta)) for p in plats], tmp)
    hilo = threading.Thread(target=t.correr)
    hilo.start()
    esperar(lambda: len(t._fin_lectura) == 5)
    assert [d for tp, d in ev if tp == "fase1_fin"] == [{"fallo": False}]
    for m in t._motores.values():
        m.listo.set()
    hilo.join(5)
    assert sum(1 for tp, _ in ev if tp == "fase1_fin") == 1


# ---------------------------------------------------------------------- lista guardada entre sesiones
URL_CT = "https://ar.computrabajo.com/empleos-de-informatica-y-telecom-en-capital-federal"


class MotorLista:
    plataforma = "computrabajo"

    def __init__(self, historial=None, desc=()):
        self.cfg = {"urls_busqueda": [URL_CT], "palabras_excluidas_titulo": ["senior"]}
        self.historial, self.desc = dict(historial or {}), set(desc)
        self.grupos, self.orden, self.eventos = {}, [], []

    def emitir(self, tipo, d=None):
        self.eventos.append((tipo, d))

    def item(self, gid):
        return {"gid": gid, "titulo": self.grupos[gid][0]["titulo"], "n": len(self.grupos[gid])}

    def quitar_grupo(self, gid):
        self.orden.remove(gid)
        return self.grupos.pop(gid)


def prueba_pendientes(tmp):
    import json
    import os
    import recorrido
    original = recorrido.rutas.datos_bolsa
    recorrido.rutas.datos_bolsa = lambda p: tmp
    archivo = tmp / "pendientes.json"
    try:
        busq = __import__("busquedas").resumen(URL_CT)
        av = lambda i, t="Dev", libre=True: {"id": i, "titulo": t, "busqueda": busq, "libre": libre}  # noqa: E731

        m = MotorLista()
        recorrido.guardar_pendientes(m)              # sin cargar_pendientes antes: no escribe
        assert not archivo.exists()
        recorrido.cargar_pendientes(m)               # sin archivo: lista vacía
        assert m.eventos == [("grupos", {"items": []})] and m._cache_lista
        for g in ([av("a1"), av("a1b", "Dev bis")], [av("b1", "Con preguntas", False)], [av("c1")],
                  [av("d1", "Senior dev")], [{**av("e1"), "busqueda": "Búsqueda borrada"}]):
            m.grupos[g[0]["id"]] = g
        m.orden = ["b1", "e1", "a1", "c1", "d1"]     # distinto del orden de inserción del dict
        m.quitar_grupo("c1")                         # postulado durante la sesión
        m.historial["a1b"] = {"estado": "postulado"}
        recorrido.guardar_pendientes(m)
        guardado = json.loads(archivo.read_text(encoding="utf-8"))
        assert [[a["id"] for a in g] for g in guardado["grupos"]] == [["b1"], ["a1"]], guardado

        m2 = MotorLista(historial={"b1": {"estado": "con_preguntas"}})
        recorrido.cargar_pendientes(m2)
        assert m2.orden == ["b1", "a1"] and m2.grupos["a1"] == [av("a1")], (m2.orden, m2.grupos)
        assert m2.eventos[-1] == ("grupos", {"items": [m2.item("b1"), m2.item("a1")]})
        m3 = MotorLista(desc={"b1"})                 # descartado en otra sesión: no vuelve
        recorrido.cargar_pendientes(m3)
        assert m3.orden == ["a1"]
        antes = archivo.read_text(encoding="utf-8")
        recorrido.guardar_pendientes(MotorLista())   # login fallido: no pisa la lista buena
        assert archivo.read_text(encoding="utf-8") == antes

        # el recorrido reencuentra a1 (con título nuevo): se actualiza, no se consulta ni se duplica
        consultados = []

        def procesar(a):
            consultados.append(a["id"])
            m2.grupos[a["id"]] = [a]
            m2.orden.append(a["id"])
            return "libre", False
        m2.atender = lambda hasta=None: None
        m2.pausado = False
        recorrido.iniciar_auto(m2)
        m2.eventos.clear()
        recorrido.recorrer(m2, [URL_CT], lambda u, r: [{**av("a1", "Dev (nuevo)"), "libre": False}, av("n1")],
                           procesar, {"libre": 0, "preg": 0})
        assert consultados == ["n1"], consultados
        assert m2.grupos["a1"] == [{**av("a1", "Dev (nuevo)"), "libre": True}], m2.grupos["a1"]
        assert ("grupo_act", m2.item("a1")) in m2.eventos
        assert [d for tp, d in m2.eventos if tp == "fase1_fin"][0]["libre"] == 2
        guardado = json.loads(archivo.read_text(encoding="utf-8"))
        assert [[a["id"] for a in g] for g in guardado["grupos"]] == [["b1"], ["a1"], ["n1"]], guardado

        for malo in ('{"fecha": %f, "grupos": []}' % (time.time() - 8 * 86400), "{roto", '{"grupos": []}',
                     '{"fecha": "ayer", "grupos": []}', '{"fecha": 1e12, "grupos": [[{"sin_id": 1}]]}'):
            archivo.write_text(malo, encoding="utf-8")
            m4 = MotorLista()
            recorrido.cargar_pendientes(m4)
            assert not archivo.exists() and m4.orden == [], malo
    finally:
        recorrido.rutas.datos_bolsa = original
        for f in (archivo, archivo.with_name("pendientes.json.tmp")):
            if f.exists():
                os.remove(f)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        prueba_copia_wal(tmp)
        prueba_normalizacion()
        prueba_sincronizar(tmp)
        prueba_lanzar()
        prueba_todas(tmp)
        prueba_cancelar(tmp)
        prueba_fin_simultaneo(tmp)
        prueba_pendientes(tmp)
    print("OK: cookies, Todas las bolsas y lista guardada")
