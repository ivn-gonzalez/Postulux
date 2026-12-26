"""
"Todas las bolsas": corre en paralelo (un hilo y un Chrome por bolsa) las bolsas vinculadas con alguna
búsqueda activa, y las muestra en una sola lista.

  - Aislamiento: todo gid/id que sale hacia la interfaz va como "<plataforma>:<gid>"; los comandos que
    vuelven se rutean por ese prefijo y le llegan a la bolsa sin él.
  - Un solo lock: cada evento actualiza el estado agregado y se emite dentro del lock, así el orden de
    los eventos es el mismo que el del estado (ningún hilo resucita un aviso que otro ya quitó).
  - Si una bolsa pide login (sesión vencida) o falla, se avisa y se corta solo esa; las demás siguen.
  - Al volver al menú cada bolsa tiene CIERRE_SEG para cerrar su Chrome; si no, se mata su proceso.
"""
import threading
import time
import traceback

import busquedas
import cuenta
import navegador
import rutas
from motor_computrabajo import Cancelado, MotorComputrabajo, cargar_postulador
from motor_jobint import MotorBumeran, MotorZonaJobs
from motor_empleosit import MotorEmpleosIT
from motor_linkedin import MotorLinkedIn

CLASES = [
    ("computrabajo", "Computrabajo", MotorComputrabajo),
    ("bumeran", "Bumeran", MotorBumeran),
    ("zonajobs", "ZonaJobs", MotorZonaJobs),
    ("empleosit", "EmpleosIT", MotorEmpleosIT),
    ("linkedin", "LinkedIn", MotorLinkedIn),
]
SIN_AUTO = {"linkedin"}
CIERRE_SEG = 20
NO_SUMAR = {"hechos", "total", "busqueda"}
DESCARTADOS = {"login_ok", "usuario", "busqueda", "busquedas", "busqueda_fin", "auto", "pausa", "cuenta_ok", "cuenta_error"}


def _pref(plat, v):
    return v if v is None or str(v).startswith(plat + ":") else f"{plat}:{v}"


class MotorTodas:
    plataforma = "todas"
    nombre = "Todas las bolsas"

    def __init__(self, emitir, solo_cuenta=False):
        self.emitir = emitir
        self.solo_cuenta = solo_cuenta
        self._cancelado = False
        self._lock = threading.Lock()
        self._motores = {}
        self._hilos = {}
        self._items = {}
        self._cuentas = {}
        self._totales = {}
        self._hechos = {}
        self._fase = {}          # plat -> sesion | leyendo | recorriendo | listo | error | vencida
        self._nombres = {}
        self._fin_lectura = set()   # bolsas que ya terminaron de leer (siguen vivas atendiendo decisiones)
        self._fin_emitido = False
        self._fallidas = set()
        self._auto = False
        self._pausado = False

    @property
    def cancelado(self):
        return self._cancelado

    @cancelado.setter
    def cancelado(self, valor):
        with self._lock:
            self._cancelado = bool(valor)
            motores = list(self._motores.values())
        for m in motores:
            m.cancelado = bool(valor)

    # ------------------------------------------------------------------ eventos de cada bolsa
    # Las barritas de cada bolsa (evento bolsas). Todo con el lock tomado.
    def _foto(self, plat):
        return self._fase.get(plat), self._hechos.get(plat), self._totales.get(plat)

    def _poner_fase(self, plat, fase):
        if self._fase.get(plat) not in ("error", "vencida"):      # esas dos no se pisan
            self._fase[plat] = fase

    def _emitir_bolsas(self):
        self.emitir("bolsas", {"items": [
            {"plat": p, "nombre": self._nombres[p], "fase": f,
             "hechos": self._hechos.get(p, 0), "total": self._totales.get(p, 0)} for p, f in self._fase.items()]})

    def _item(self, plat, nombre_bolsa, it):
        copia = dict(it)
        copia["gid"] = _pref(plat, copia.get("gid"))
        emp = copia.get("empresa") or ""
        if nombre_bolsa not in emp:
            copia["empresa"] = f"{emp} · {nombre_bolsa}".strip(" ·")
        return copia

    def _envolver_emitir(self, plat, nombre_bolsa):
        def emitir(tipo, datos=None):
            d = dict(datos or {})
            if tipo == "login":
                # sesión vencida: se corta solo esta bolsa (Cancelado lo atrapa su correr() y cierra su Chrome)
                with self._lock:
                    self._fallidas.add(plat)
                    self._poner_fase(plat, "vencida")
                    self._emitir_bolsas()
                    self.emitir("aviso", {"tipo": "error", "texto":
                                f"Se venció la sesión de {nombre_bolsa}: volvé a vincularla. Las demás bolsas siguen."})
                    self._ver_fin(plat)
                raise Cancelado()
            if tipo in DESCARTADOS:
                return
            with self._lock:
                antes = self._foto(plat)
                self._evento(plat, nombre_bolsa, tipo, d)
                if self._foto(plat) != antes:
                    self._emitir_bolsas()
        return emitir

    def _evento(self, plat, nombre_bolsa, tipo, d):
        """Con el lock tomado: actualiza el estado agregado y emite."""
        if tipo == "grupos":
            for gid in [g for g in self._items if g.startswith(plat + ":")]:
                del self._items[gid]
            for it in d.get("items") or []:
                it = self._item(plat, nombre_bolsa, it)
                self._items[it["gid"]] = it
            self.emitir("grupos", {"items": list(self._items.values())})
        elif tipo in ("grupo_nuevo", "grupo_act"):
            it = self._item(plat, nombre_bolsa, d)
            self._items[it["gid"]] = it
            self.emitir(tipo, it)
        elif tipo == "grupo_quitado":
            d["gid"] = _pref(plat, d.get("gid"))
            self._items.pop(d["gid"], None)
            self.emitir(tipo, d)
        elif tipo in ("detalle", "form", "form_error", "auto_en"):
            d["gid"] = _pref(plat, d.get("gid"))
            self.emitir(tipo, d)
        elif tipo == "deshecho":
            if isinstance(d.get("item"), dict):
                d["item"] = self._item(plat, nombre_bolsa, d["item"])
                self._items[d["item"]["gid"]] = d["item"]
            self.emitir(tipo, d)
        elif tipo == "recuperado":
            d["id"] = _pref(plat, d.get("id"))
            d["gid_deshacer"] = _pref(plat, d.get("gid_deshacer"))
            self.emitir(tipo, d)
        elif tipo == "listado":
            self._poner_fase(plat, "recorriendo")
            self._totales[plat] = int(d.get("total") or 0)
            self._hechos[plat] = int(d.get("retoma") or 0)
            self.emitir("listado", {"total": sum(self._totales.values()), "retoma": sum(self._hechos.values())})
        elif tipo == "progreso":
            self._poner_fase(plat, "recorriendo")
            self._hechos[plat] = int(d.get("hechos") or 0)
            self._totales[plat] = max(self._totales.get(plat, 0), int(d.get("total") or 0))
            self._cuentas[plat] = {k: v for k, v in d.items()
                                   if k not in NO_SUMAR and isinstance(v, (int, float)) and not isinstance(v, bool)}
            resumen = {}
            for c in self._cuentas.values():
                for k, v in c.items():
                    resumen[k] = resumen.get(k, 0) + v
            resumen["hechos"] = sum(self._hechos.values())
            resumen["total"] = max(1, sum(self._totales.values()))
            if d.get("ultimo"):
                resumen["ultimo"] = self._item(plat, nombre_bolsa, d["ultimo"])
            self.emitir("progreso", resumen)
        elif tipo == "fase1_fin":
            self._poner_fase(plat, "error" if d.get("fallo") else "listo")
            if d.get("fallo"):
                self._fallidas.add(plat)
            self._ver_fin(plat)
        elif tipo == "estado":
            self.emitir("estado", {"texto": f"[{nombre_bolsa}] {d.get('texto', '')}"})
        elif tipo == "leyendo":
            self._poner_fase(plat, "leyendo")
            self.emitir("estado", {"texto": f"[{nombre_bolsa}] Leyendo página {d.get('pagina', 1)} ({d.get('avisos', 0)} avisos)"})
        elif tipo == "aviso":
            self.emitir("aviso", {**d, "texto": f"[{nombre_bolsa}] {d.get('texto', '')}"})
        elif tipo == "fatal":
            self._poner_fase(plat, "error")
            self._fallidas.add(plat)
            try:
                with (rutas.registros() / "errores.log").open("a", encoding="utf-8") as f:
                    f.write(f"--- {nombre_bolsa}\n{d.get('texto', '')}\n")
            except OSError:
                pass
            self.emitir("aviso", {"tipo": "error", "texto": f"[{nombre_bolsa}] Falló y se cortó (las demás siguen). "
                                                             "El detalle quedó en errores.log."})
            self._ver_fin(plat)

    def _ver_fin(self, plat):
        """Con el lock tomado: plat terminó de leer (fase1_fin, fatal, sesión vencida o hilo cortado).
        Las bolsas siguen vivas atendiendo tus decisiones: el fin es cuando todas terminaron de leer."""
        self._fin_lectura.add(plat)
        if len(self._fin_lectura) == len(self._motores) and not self._fin_emitido and not self._cancelado:
            self._fin_emitido = True
            self.emitir("fase1_fin", {"fallo": bool(self._fallidas)})

    def _terminar(self, plat):
        """El hilo de una bolsa terminó (bien, mal o cancelada)."""
        with self._lock:
            if self._fase.get(plat) not in ("listo", "error", "vencida") and not self._cancelado:
                self._poner_fase(plat, "listo")
                self._emitir_bolsas()
            self._ver_fin(plat)

    def _correr_bolsa(self, plat, m):
        try:
            m.correr()
        except Exception:
            traceback.print_exc()
        finally:
            self._terminar(plat)

    # ------------------------------------------------------------------ flujo principal
    def _tiene_busquedas_activas(self, plat):
        try:
            mod = cargar_postulador(plat)
            return len(busquedas.lista(mod.cargar_json(mod.CONFIG_FILE, {}))) > 0
        except Exception:
            return False

    def correr(self):
        for plat, nom, cls in CLASES:
            if cuenta.leer(plat)["vinculada"] and self._tiene_busquedas_activas(plat):
                m = cls(self._envolver_emitir(plat, nom))
                with self._lock:
                    m.cancelado = self._cancelado
                    self._motores[plat] = m
                    self._nombres[plat] = nom
                    self._fase[plat] = "sesion"
        if self._cancelado:
            return
        if not self._motores:
            self.emitir("fatal", {"texto": "No hay bolsas vinculadas con búsquedas activas. "
                                           "Vinculá al menos una cuenta y cargá una búsqueda primero."})
            return
        self.emitir("estado", {"texto": f"Iniciando {len(self._motores)} bolsas en paralelo..."})
        with self._lock:
            self._emitir_bolsas()
        for plat, m in self._motores.items():
            self._hilos[plat] = threading.Thread(target=self._correr_bolsa, args=(plat, m), daemon=True)
            self._hilos[plat].start()
        while any(t.is_alive() for t in self._hilos.values()) and not self._cancelado:
            time.sleep(0.5)
        if self._cancelado:
            self._cerrar_todo()

    def _cerrar_todo(self):
        limite = time.time() + CIERRE_SEG
        for t in self._hilos.values():
            t.join(timeout=max(0, limite - time.time()))
        for plat, t in self._hilos.items():
            if t.is_alive():
                print(f"[todas] {plat} no cerró a tiempo: mato su Chrome")
                navegador.cerrar_perfil(self._motores[plat].perfil_dir)

    # ------------------------------------------------------------------ comandos de la interfaz
    def enviar_comando(self, nombre, datos=None):
        d = dict(datos or {})
        clave = "gid" if d.get("gid") else "id" if d.get("id") else None
        if clave and ":" in str(d[clave]):
            plat, real = str(d[clave]).split(":", 1)
            m = self._motores.get(plat)
            if not m:
                return
            if nombre == "deshacer":
                d.pop("gid")             # el gid solo elige la bolsa: cmd_deshacer() no recibe argumentos
            else:
                d[clave] = real
            m.enviar_comando(nombre, d)
            return
        if nombre == "auto":
            self._auto = bool(d.get("activo"))
            for plat, m in list(self._motores.items()):
                if plat not in SIN_AUTO:
                    m.enviar_comando(nombre, d)
            self.emitir("auto", {"activo": self._auto})
            return
        if nombre == "pausa":
            self._pausado = bool(d.get("pausado"))
            for m in list(self._motores.values()):
                m.enviar_comando(nombre, d)
            self.emitir("pausa", {"pausado": self._pausado})
            return
        if nombre == "cambiar_busqueda":
            self.emitir("aviso", {"tipo": "info", "texto": "En Todas las bolsas no se cambia de búsqueda."})
            return
        if nombre == "deshacer":
            self.emitir("aviso", {"tipo": "info", "texto": "No hay nada para deshacer."})
            return
        for m in list(self._motores.values()):
            m.enviar_comando(nombre, d)
