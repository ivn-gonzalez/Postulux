"""
Postulux: app de escritorio para los postuladores (la interfaz está hecha en HTML en ui/).
Levanta un servidor local (127.0.0.1) y abre la interfaz con el navegador del sistema en modo --app.

    ./postulux.sh       -> crea el entorno la primera vez y abre la app
"""
import json
import queue
import subprocess
import sys

sys.dont_write_bytecode = True   # sin carpetas __pycache__ entre el código
import tempfile
import threading
import traceback
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

APP = Path(__file__).resolve().parent
sys.path.insert(0, str(APP))
sys.path.insert(0, str(APP.parent / "comun"))   # módulos compartidos
from motor_computrabajo import MotorComputrabajo  # noqa: E402
from motor_jobint import MotorBumeran, MotorZonaJobs  # noqa: E402
from motor_empleosit import MotorEmpleosIT  # noqa: E402
from motor_linkedin import MotorLinkedIn  # noqa: E402
from motor_todas import MotorTodas  # noqa: E402
import perfil  # noqa: E402
import sueldo_neto  # noqa: E402
import busquedas  # noqa: E402
import rutas  # noqa: E402
import datos_usuario  # noqa: E402
import descartes  # noqa: E402
import cuenta  # noqa: E402
import actualizar  # noqa: E402
import navegador  # noqa: E402

BOLSAS = {"computrabajo": MotorComputrabajo, "bumeran": MotorBumeran, "zonajobs": MotorZonaJobs,
          "empleosit": MotorEmpleosIT, "linkedin": MotorLinkedIn}   # las que tienen cuenta propia
MOTORES = {**BOLSAS, "todas": MotorTodas}
LOG = rutas.registros() / "errores.log"
# ponytail: una sola cola = un solo cliente SSE; con dos pestañas abiertas se reparten los eventos.
EVENTOS = queue.Queue()


def historial_formularios(plataforma):
    """De datos/<plataforma>/historial.json, los "postulado" que guardaron preguntas y respuestas
    (los que mandaste desde el formulario). Más nuevos primero."""
    archivo = rutas.datos_bolsa(plataforma) / "historial.json"
    if not archivo.exists():
        return []
    historial = json.loads(archivo.read_text(encoding="utf-8"))
    items = []
    for oid, h in historial.items():
        det = h.get("detalle") or {}
        if h.get("estado") != "postulado" or not isinstance(det, dict) or not det.get("preguntas"):
            continue
        preguntas = det.get("preguntas") or []
        respuestas = det.get("respuestas") or {}
        pares = [{"pregunta": (q or "").strip(), "respuesta": str(respuestas.get(str(i), ""))}
                 for i, q in enumerate(preguntas)]
        items.append({"id": oid, "titulo": h.get("titulo"), "empresa": h.get("empresa"), "url": h.get("url"),
                      "fecha": h.get("fecha") or "", "respuestas": pares})
    items.sort(key=lambda x: x["fecha"], reverse=True)
    return items


def redirigir_salida():
    """Todo lo que se imprime va a datos/registros/app.log, en UTF-8. Se pisa en cada corrida."""
    salida = open(rutas.registros() / "app.log", "w", encoding="utf-8", errors="replace", buffering=1)
    sys.stdout = sys.stderr = salida


class Api:
    """Lo que la interfaz puede llamar con POST /api/<método>.
    Los atributos con _ no se exponen a la interfaz."""

    def __init__(self):
        self._motor = None
        self._hilo = None
        self._navegador = None     # proceso del navegador en modo --app
        self._fin = threading.Event()
        self._reiniciar = False

    def iniciar(self, plataforma):
        if self._motor and getattr(self._motor, "solo_cuenta", False) and self._hilo:
            self._hilo.join(timeout=15)          # recién se vinculó la cuenta: el navegador se está cerrando
        if self._motor:
            return {"ok": False, "error": "Ya hay una plataforma en curso."}
        motor = MOTORES.get(plataforma)
        if not motor:
            return {"ok": False, "error": "Esa plataforma todavía no está en la app."}
        datos = perfil.cargar()
        faltan = [n for n, k in (("tu nombre", "nombre"), ("tu sueldo bruto", "sueldo"), ("tu zona", "zona")) if not datos.get(k)]
        if faltan:
            return {"ok": False, "error": f"Antes de empezar, completá {', '.join(faltan)} en Ajustes."}
        if plataforma == "todas":
            if not any(cuenta.leer(k)["vinculada"] for k in BOLSAS):
                return {"ok": False, "error": "Vinculá al menos una bolsa primero antes de correr en todas."}
        elif not cuenta.leer(plataforma)["vinculada"]:
            return {"ok": False, "error": f"Primero vinculá tu cuenta de {motor.nombre} (botón de cuenta, al lado de Empezar)."}
        self._motor = motor(self._emitir)
        self._hilo = threading.Thread(target=self._motor.correr, daemon=True)
        self._hilo.start()
        return {"ok": True, "nombre": motor.nombre}

    # ------------------------------------------------------------ cuentas
    def cuentas(self):
        """Estado de la cuenta de cada bolsa: {plataforma: {vinculada, mail, fecha}}."""
        return {p: cuenta.leer(p) for p in BOLSAS}

    def vincular(self, plataforma, reconectar=False):
        """Abre el navegador para iniciar sesión en la bolsa y anota la cuenta. Con reconectar, antes borra la
        sesión guardada (para cuando no entra o querés usar otra cuenta). Termina con el evento
        cuenta_ok o cuenta_error."""
        if self._motor:
            return {"ok": False, "error": "Ya hay una plataforma en curso."}
        motor = BOLSAS.get(plataforma)
        if not motor:
            return {"ok": False, "error": "Esa plataforma todavía no está en la app."}
        if reconectar and not cuenta.desvincular(plataforma):
            return {"ok": False, "error": "No pude borrar la sesión anterior: cerrá las ventanas del navegador de la app y probá de nuevo."}
        m = self._motor = motor(self._emitir, solo_cuenta=True)

        def correr():
            try:
                m.correr()
            finally:
                if self._motor is m:
                    self._motor = None
                    self._hilo = None
        self._hilo = threading.Thread(target=correr, daemon=True)
        self._hilo.start()
        return {"ok": True, "nombre": motor.nombre}

    def cerrar_sesion(self, plataforma):
        """Borra la sesión guardada de la bolsa (perfil del navegador). Historial, descartes y búsquedas quedan."""
        if self._motor:
            return {"ok": False, "error": "Volvé al menú antes de cerrar la sesión."}
        if plataforma not in BOLSAS:
            return {"ok": False, "error": "Esa plataforma todavía no está en la app."}
        if not cuenta.desvincular(plataforma):
            return {"ok": False, "error": "No pude borrar la sesión: cerrá las ventanas del navegador de la app y probá de nuevo."}
        return {"ok": True}

    def detener(self):
        """Corta la plataforma en curso (cierra su navegador) para volver al menú."""
        if self._motor:
            self._motor.cancelado = True
            self._hilo.join(timeout=25)
            if self._hilo.is_alive() and hasattr(self._motor, "perfil_dir"):
                print(f"[detener] {self._motor.plataforma} no cerró a tiempo: mato su Chrome")
                navegador.cerrar_perfil(self._motor.perfil_dir)   # los de Todas los cierra MotorTodas
            self._motor = None
            self._hilo = None
        return {"ok": True}

    def comando(self, nombre, datos=None):
        if self._motor:
            self._motor.enviar_comando(nombre, datos)

    def perfil(self):
        return perfil.cargar()

    def busqueda(self, plataforma):
        try:
            # también cuántos avisos descartaste (el menú dice "Los N avisos que descartaste se saltean solos")
            return {"ok": True, **busquedas.leer(plataforma), "descartados": len(descartes.Descartes(plataforma))}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def guardar_busqueda(self, plataforma, urls, inactivas=None):
        if self._motor:
            return {"ok": False, "error": "Volvé al menú antes de cambiar las búsquedas."}
        try:
            return busquedas.guardar(plataforma, urls, inactivas)
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def filtros(self, plataforma):
        """Categorías, provincias y ciudades para armar la búsqueda desde listas (None si no hay)."""
        try:
            f = busquedas.filtros(plataforma)
            return f and {**f, "remoto": busquedas.REMOTO}
        except Exception:
            return None

    def armar_busqueda(self, plataforma, datos):
        try:
            return busquedas.armar(plataforma, datos or {})
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def verificar_busqueda(self, plataforma, url):
        """Prueba en la web un link pegado a mano (Búsquedas > Guardar): tiene que traer avisos."""
        if self._motor:
            return {"ok": False, "error": "Volvé al menú antes de cambiar las búsquedas."}
        try:
            return busquedas.probar(plataforma, url)
        except Exception as e:
            return {"ok": False, "error": f"No pude probar el link: {e}"}

    def postulaciones_con_respuestas(self, plataforma):
        """Historial (tecla H): avisos con formulario a los que te postulaste respondiendo las preguntas."""
        try:
            return {"ok": True, "items": historial_formularios(plataforma)}
        except Exception as e:
            return {"ok": False, "error": str(e), "items": []}

    def neto(self, bruto):
        return sueldo_neto.calcular(bruto)

    def guardar_perfil(self, datos):
        try:
            # El nombre se cambia desde Ajustes (además de importar).
            return {"ok": True, **perfil.guardar(datos.get("sueldo"), datos.get("zona"), datos.get("nombre"))}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---- exportar / importar tus datos (nombre, sueldo, zona y avisos descartados)
    def exportar(self):
        """El navegador descarga el contenido con el nombre sugerido."""
        try:
            nombre = perfil.cargar()["nombre"]
            sugerido = f"Postulux - datos de {nombre}.json" if nombre else "Postulux - mis datos.json"
            with tempfile.TemporaryDirectory() as tmp:
                ruta = Path(tmp) / "datos.json"
                r = datos_usuario.exportar(str(ruta))
                texto = ruta.read_text(encoding="utf-8")
            return {**r, "archivo": sugerido, "contenido": texto}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def importar(self, contenido=None):
        """La interfaz manda el texto del archivo que elegiste (contenido)."""
        if self._motor:
            return {"ok": False, "error": "Volvé al menú antes de importar."}
        try:
            if not contenido:
                return {"ok": False, "cancelado": True}
            with tempfile.TemporaryDirectory() as tmp:
                ruta = Path(tmp) / "datos.json"
                ruta.write_text(contenido, encoding="utf-8")
                return datos_usuario.importar(str(ruta))
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": f"No se pudo importar: {e}"}

    def descartados(self):
        """Ajustes > Avisos descartados: {plataforma: [avisos]} de las bolsas que tienen alguno."""
        try:
            return {"ok": True, "bolsas": {p: descartes.listar(p) for p in rutas.PLATAFORMAS if len(descartes.Descartes(p))}}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def recuperar_descartados(self, plataforma, ids):
        if self._motor:
            return {"ok": False, "error": "Volvé al menú antes de recuperar avisos."}
        try:
            return {"ok": True, "recuperados": descartes.recuperar(plataforma, ids)}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def borrar_datos(self):
        """"Empezar de cero" (Ajustes). Solo desde el menú: con una plataforma corriendo, su navegador
        tiene abierta la sesión y no se podría borrar."""
        if self._motor:
            return {"ok": False, "error": "Volvé al menú antes de borrar los datos."}
        try:
            r = datos_usuario.borrar_todo()
            print(f"[borrar datos] borrados: {r['borrados']} | fallaron: {r['fallaron']}")
            return {**r, **perfil.cargar()}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    # ---- actualizaciones desde GitHub
    def buscar_actualizacion(self):
        try:
            return {"ok": True, **actualizar.buscar()}
        except Exception as e:
            print(f"[actualizar] {e}")
            return {"ok": False, "error": str(e)}

    def actualizar(self):
        if self._motor:
            return {"ok": False, "error": "Volvé al menú antes de actualizar."}
        try:
            return {"ok": True, **actualizar.actualizar()}
        except Exception as e:
            print(f"[actualizar] {e}")
            return {"ok": False, "error": str(e)}

    def reiniciar(self):
        """Abre la app de nuevo (ya actualizada) y cierra esta. main() relanza app.py recién cuando
        este navegador cerró (comparten perfil_app)."""
        self._reiniciar = True
        if self._navegador:
            self._navegador.terminate()
        self._fin.set()
        return {"ok": True}

    def abrir_url(self, url):
        if str(url).startswith("https://"):
            webbrowser.open(url)

    def _emitir(self, tipo, datos=None):
        if tipo == "fatal":
            LOG.write_text((datos or {}).get("texto", ""), encoding="utf-8")
        EVENTOS.put({"tipo": tipo, "datos": datos or {}})

    def _cerrar(self):
        if self._motor:
            self._motor.cancelado = True
            self._hilo.join(timeout=20)


class Manejador(SimpleHTTPRequestHandler):
    """Sirve ui/, los métodos de Api (POST /api/<método>) y los eventos (GET /events, SSE).
    Solo atiende pedidos con Host 127.0.0.1:<puerto> (corta el DNS rebinding) y los POST tienen que
    ser application/json (fuerza un preflight CORS que no respondemos: otra web no puede llamarlos)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(APP / "ui"), **kwargs)

    def log_message(self, formato, *args):
        pass

    def _local(self):
        return self.headers.get("Host") == f"127.0.0.1:{self.server.server_address[1]}"

    def _responder(self, codigo, cuerpo):
        datos = json.dumps(cuerpo, ensure_ascii=False, default=str).encode("utf-8")
        self.send_response(codigo)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(datos)))
        self.end_headers()
        self.wfile.write(datos)

    def do_GET(self):
        if not self._local():
            return self.send_error(403)
        if self.path != "/events":
            return super().do_GET()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            while True:
                try:
                    msg = EVENTOS.get(timeout=15)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")      # keepalive
                else:
                    self.wfile.write(f"data: {json.dumps(msg, ensure_ascii=False, default=str)}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        if not self._local() or not self.headers.get("Content-Type", "").startswith("application/json"):
            return self.send_error(403)
        nombre = self.path[len("/api/"):] if self.path.startswith("/api/") else ""
        metodo = getattr(self.server.api, nombre, None) if nombre and not nombre.startswith("_") else None
        if not callable(metodo):
            return self.send_error(404)
        try:
            largo = int(self.headers.get("Content-Length") or 0)
            args = json.loads(self.rfile.read(largo) or b"{}").get("args") or []
            self._responder(200, metodo(*args))
        except Exception as e:
            traceback.print_exc()
            self._responder(500, {"ok": False, "error": str(e)})


def servidor(api):
    """Servidor local en un puerto libre de 127.0.0.1."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    server.api = api
    return server


def main():
    redirigir_salida()
    api = Api()
    server = servidor(api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_address[1]}"
    binario = navegador.binario_linux()
    try:
        if binario:
            # --user-data-dir propio: si no, con Chrome/Brave ya abierto delega en esa instancia y el
            # proceso termina al instante (y la app se cerraría)
            api._navegador = subprocess.Popen([binario, f"--app={url}", f"--user-data-dir={rutas.DATOS / 'perfil_app'}",
                                               "--no-first-run", "--no-default-browser-check"])
            api._navegador.wait()
        else:
            print(f"No encontré Chromium/Chrome/Brave/Edge: abro {url} en el navegador por defecto (Ctrl+C para cerrar).")
            webbrowser.open(url)
            api._fin.wait()
    except KeyboardInterrupt:
        if api._navegador:
            api._navegador.terminate()
    finally:
        api._cerrar()
        server.shutdown()
    if api._reiniciar:
        if api._navegador:
            api._navegador.wait(10)
        subprocess.Popen([sys.executable, str(APP / "app.py")], cwd=str(APP))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        LOG.write_text(traceback.format_exc(), encoding="utf-8")
        raise
