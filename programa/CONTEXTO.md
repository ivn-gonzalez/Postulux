# Postulux: App de escritorio para postulaciones laborales (Port Linux)

Documento de referencia técnica para desarrollo con IA.
- **Proyecto:** Postulux (fork multiplataforma / Linux de [Postulá](https://github.com) por Matichiozza).
- **Entorno objetivo:** solo Linux (Arch Linux / CachyOS, KDE Plasma Wayland).
- **Principios de ingeniería:** **KISS** (Keep It Simple, Stupid) y **YAGNI** (You Aren't Gonna Need It). Cero dependencias de sistema innecesarias, cero descarga de navegadores extra.
- **Stack:** Python 3.9+, Playwright (usando binario del sistema), librería estándar HTTP/SSE, `python-jobspy`, HTML/CSS/JS vanilla.

---

## 1. Reglas de Desarrollo y Seguridad (No negociables)

1. **Idioma:** Español rioplatense en UI, mensajes y comentarios de código.
2. **Nunca postularse a avisos reales en pruebas:** Usar motores simulados, archivos locales (`file:///`) o sesiones reales en solo lectura bloqueando envíos (`ctx.route`) y escribiendo en carpetas temporales.
3. **Solo Linux:** no se mantiene compatibilidad con Windows ni con `upstream` (sin ramas por SO). Los cambios de Postulá se traen a mano, no con `git merge`.
4. **Privacidad:** La carpeta `programa/datos/` (sesiones, tokens, perfil, historial) **nunca** se sube al repositorio.
5. **Decisiones de negocio fijas:**
   - Los descartes son exclusivamente locales (`datos/<bolsa>/descartes.json`). Nunca usar funciones web de "ocultar aviso".
   - En ZonaJobs, `omitir_duplicados_de_bumeran` queda en `false`.
   - No agregar atajos de teclado nuevos.

---

## 2. Arquitectura KISS / YAGNI

**No se usa `pywebview` ni toolkits gráficos (`webkit2gtk`, `gtk`, `qt`)** ni se descarga Chromium vía Playwright:

1. **Setup y Lanzador Único (`./postulux.sh`):**
   - Script Bash en la raíz del proyecto que actúa como instalador y lanzador.
   - Si no existe `.venv/`, lo crea e instala únicamente `playwright`, `python-jobspy` y `browser-cookie3` (sin `pywebview` y sin ejecutar `playwright install`).
   - Ejecuta `python programa/app/app.py`.
2. **UI Nativa vía Navegador (`--app`) + Servidor Estándar (`app/app.py`):**
   - `app.py` levanta un `ThreadingHTTPServer` en `127.0.0.1:0` (puerto libre) usando solo la librería estándar de Python.
   - Sirve `app/ui/`, expone los métodos de `Api` mediante `POST /api/<metodo>` y transmite eventos hacia el frontend vía Server-Sent Events (`GET /events`).
   - Abre la UI lanzando el navegador del sistema con `--app=http://127.0.0.1:<puerto>` y `--user-data-dir=datos/perfil_app` (perfil propio: si no, con el navegador ya abierto el proceso delega y termina al instante). Al cerrar esa ventana/proceso, se detiene el servidor y se cierran los motores activos.
   - Seguridad: solo atiende `Host: 127.0.0.1:<puerto>` y los POST exigen `Content-Type: application/json`.
3. **API en Frontend (`app/ui/app.js`):**
   - `api().<metodo>(...args)` es un `Proxy` que lo traduce a `fetch('/api/<metodo>')`; un `EventSource('/events')` reenvía los eventos a `window.app.evento(...)`.
   - Exportar descarga un Blob; importar usa `<input type="file">` y manda el texto a `api().importar(texto)`.
4. **Reutilización del Navegador del Sistema (`comun/navegador.py`):**
   - Detecta con `shutil.which` el ejecutable disponible (`google-chrome-stable`, `chromium`, `brave`, `microsoft-edge-stable`) y pasa `executable_path=<ruta>` a `launch_persistent_context`.
5. **Chrome de los motores oculto (`navegador.lanzar`, v1.3.9):**
   - Las bolsas de `navegador.OCULTAS` corren en headless nuevo (Chrome ≥ 132) con `user_agent=navegador.user_agent()`, que es el de Chrome normal: el 403 de antes venía del `HeadlessChrome` del user-agent. Probado sin sesión en los listados públicos de las 5 bolsas (dic 2026). No se ve ninguna ventana ni pestaña.
   - Una bolsa fuera de `OCULTAS` vuelve al modo viejo: ventana normal con `--window-position=-2400,0`, que `ventana_edge.esconder()` minimiza por CDP (en Wayland la posición se ignora, el minimizado funciona). Si una bolsa empieza a dar 403 o a pedir verificación, se la saca de `OCULTAS`.
   - El login nunca usa el Chrome del motor: sesión vencida o "Vincular cuenta" pasan siempre por `navegador.vincular` (tu Chrome personal, punto 7).
6. **Actualizaciones (`comun/actualizar.py`):** `git fetch` + `git pull --ff-only` desde `ivn-gonzalez/Postulux`; sin `.git`, ZIP con `urllib` copiado encima sin `datos/` ni `.venv/`.
7. **Vinculación con Chrome personal (`navegador.vincular`, v1.3.8):** "Vincular cuenta" (`solo_cuenta=True`) y la sesión vencida al empezar (v1.3.9) primero copian las cookies de tu Chrome (si ya tenés sesión ahí, entra sin pedir nada); si no alcanza, abre el login en tu Chrome y copia sus cookies al perfil de la bolsa (`datos/<bolsa>/perfil_edge/`). Una sola función para los 4 motores; cada motor solo pasa `probar()` (navegar a una página con sesión y decir si entró).
   - `sincronizar_cookies`: recorre `~/.config/google-chrome/*/Cookies` y `*/Network/Cookies` (el perfil modificado más recientemente gana). Copia `Cookies` + `-wal`/`-shm`/`-journal` a un temporal y la abre con `sqlite3` (`PRAGMA wal_checkpoint(TRUNCATE)`) antes de pasarla a `browser_cookie3`: leer la base viva en `mode=ro`/`immutable` daba una foto vieja.
   - Normaliza `domain` (punto inicial = subdominios), `path`, `secure`, `httpOnly`, `sameSite` (`None` si es secure, si no `Lax`) y `expires`. Las de sesión pasan a durar 7 días para que queden grabadas en `perfil_edge/`. Las vencidas se descartan.
   - `ctx.add_cookies([item])` de a una (en bloque, una inválida tiraba todas) y solo las nuevas o cambiadas en Chrome, así no se pisa una cookie que el sitio renovó.
   - Chrome graba las cookies en disco cada ~30 s: el bucle espera y solo recarga la página de prueba cuando llegaron cookies nuevas.
   - `x-session-jwt` (Bumeran/ZonaJobs) no es una cookie: vive en `localStorage` y el servidor lo regenera desde `token_auth_postulante`.
8. **Todas las bolsas (`app/motor_todas.py`, v1.3.8):** un hilo y un Chrome por cada bolsa vinculada con búsquedas activas.
   - Todo `gid`/`id` hacia la interfaz va como `<bolsa>:<gid>`. Los comandos (`detalle`, `abrir_form`, `enviar`, `descartar`, `recuperar`, `deshacer`) se rutean por ese prefijo y le llegan a la bolsa sin él (en `deshacer`, la interfaz manda el `gid` del último descarte solo para elegir la bolsa).
   - Un solo `threading.Lock`: cada evento actualiza ítems, progreso (`hechos/total`) y contadores, y se emite dentro del lock (el orden de los eventos es el del estado).
   - Barra por bolsa (v1.3.9): evento `bolsas {items: [{plat, nombre, fase, hechos, total}]}`, emitido dentro del lock solo cuando cambia algo. Fases: `sesion` → `leyendo` → `recorriendo` → `listo`; `error` y `vencida` no se pisan. La interfaz lo pinta en `#r-bolsas`, debajo de la cabecera.
   - Sesión vencida en una bolsa (`login`): aviso y `Cancelado` en ese hilo; las demás siguen. `fatal` de una bolsa: aviso + `errores.log`. `fase1_fin` se emite una vez (v1.4.0), cuando todas **terminaron de leer**: cada bolsa entra a `_fin_lectura` con su `fase1_fin`, su `fatal`, su `login` o al cortarse su hilo, siempre bajo `self._lock` (`_fin_emitido` evita duplicados). No se espera a que terminen los hilos: después de leer, cada bolsa queda viva en `quedar_atendiendo()` atendiendo tus decisiones.
   - `auto` solo va a las bolsas con Auto (no LinkedIn). `pausa` y `auto` los confirma Todas con un solo evento. No se cambia de búsqueda.
   - Al volver al menú cada bolsa tiene 20 s para cerrar su Chrome; si no, `navegador.cerrar_perfil` mata el proceso por `--user-data-dir` (lo mismo hace `Api.detener` con un motor individual a los 25 s).
9. **Lista "Para decidir" guardada (`recorrido.py`, v1.4.0):** `datos/<bolsa>/pendientes.json` = `{"fecha": epoch, "grupos": [[avisos del grupo] en el orden de m.orden]}`.
   - Abrir la app no scrapea: todo arranca con Empezar. `cargar_pendientes` corre después del login y de "Mis postulaciones", restaura los grupos tal cual (sin reagrupar ni reordenar) y los emite de una; prende `m._cache_lista`.
   - Filtro común (al cargar y al guardar): fuera lo que esté en `m.desc`, lo que tenga en el historial un estado distinto de `con_preguntas`, lo de búsquedas que ya no están activas y los títulos con palabras excluidas.
   - En `recorrer()`, un aviso que ya está en la lista guardada se actualiza con lo recién leído (`grupo_act` si cambió) y no pasa por `procesar`: no se vuelve a consultar la web (en Computrabajo, ahorra un `/candidate/kq` por aviso).
   - `guardar_pendientes`: al final de `recorrer()` y en el `finally` de `correr()`, solo si `_cache_lista` (un login fallido no pisa la lista buena). Escritura atómica (`.tmp` + `os.replace`). Más de 7 días (`PENDIENTES_DIAS`) o JSON roto: se borra y se sigue sin lista.
   - Hilos: los comandos de la interfaz se encolan y corren en el hilo del motor (`atender()`), el mismo que recorre y guarda; nadie toca `grupos`/`orden` en paralelo.

---

## 3. Estructura de Archivos

```text
Postulux/
├─ postulux.sh               Setup + lanzador único
└─ programa/
   ├─ CONTEXTO.md            Este documento
   ├─ app/                   app.py (API + servidor HTTP/SSE), recorrido.py, motor_*.py (motor_todas.py: todas las bolsas), ventana_edge.py, recursos/, ui/
   ├─ bolsas/<bolsa>/        postulador.py (lógica/API de cada sitio), filtros.json, actualizar_filtros.py
   ├─ comun/                 rutas, navegador, busquedas, descartes, perfil, cuenta, fechas, datos_usuario, sueldo_neto, actualizar
   └─ datos/                 Datos personales (ignorado en git): perfil.json y <bolsa>/{config,cuenta,descartes,historial}.json + perfil_edge/
```

### Flujo General
- **Recorrido (`app/recorrido.py`):** Lee búsquedas activas y clasifica avisos en *Sin preguntas* y *Con preguntas* (en LinkedIn: *Sin revisar*). **No postula solo** salvo que el usuario active el interruptor `Auto` (`A`), que avanza con pausas aleatorias.
- **Sincronización inicial:** Al iniciar cada motor lee las postulaciones previas de la cuenta (`ya_postulado`) para no duplicar envíos ni republicaciones (`es_repetido`: misma empresa + código `Ref.` o similitud Jaccard ≥ 0.85 en palabras del título).
- **Precarga de formularios (`comun/perfil.py` & `sueldo_neto.py`):** Autocompleta preguntas abiertas de zona y salario (detecta si pide bruto o neto/en mano, calculando aportes SIPA 17% + Ganancias 4ta categoría a 13 sueldos).

---

## 4. Detalles Técnicos por Bolsa (No romper)

| Bolsa | Motor | Mecanismo Interno | Advertencias Críticas |
| :--- | :--- | :--- | :--- |
| **Computrabajo** (`https://computrabajo.com`) | `motor_computrabajo.py` | HTML + ASP.NET MVC (`#btnKiller`, `KillerQuestions[i]`). | Headless viejo daba 403 (user-agent `HeadlessChrome`); con `navegador.lanzar` anda. Abrir `/apply/` postula automáticamente sin confirmar. Para detectar preguntas sin postular, hacer `ctx.request.get("/candidate/kq?oi=<ID>", max_redirects=0)` (200 = preguntas, 302 = sin preguntas; **nunca seguir el 302**). |
| **Bumeran** (`bumeran.com.ar`) | `motor_jobint.py` | API JSON interna (`searchV2`, `fichaAvisoNormalizada`, `postularV2` → `respuestas`). | Headless viejo daba 403 (Cloudflare); con `navegador.lanzar` anda. Todas las llamadas van por `fetch()` dentro de la página con `x-site-id: BMAR` y `x-session-jwt`. Máximo 250 postulaciones históricas devuelve la API. |
| **ZonaJobs** (`zonajobs.com.ar`) | `motor_jobint.py` | Misma API Jobint que Bumeran (`x-site-id: ZJAR`). | Comparte listado con Bumeran; filtrar solo `portal == "zonajobs"`. |
| **EmpleosIT** (`empleosit.com.ar`) | `motor_empleosit.py` | SmartJobBoard (PHP/jQuery, `form#applyForm`, `QuestionAnswer[]`). | Timeout alto (`90000 ms`). Detecta preguntas leyendo `/apply-now/?listing_id=<ID>&ajaxRelocate=1` con `fetch`. |
| **LinkedIn** (`linkedin.com`) | `motor_linkedin.py` | Búsqueda pública con `JobSpy` en segundo plano (`easy_apply=True`) + UI web. | **Sin modo Auto.** No pre-clasifica preguntas (van a *Sin revisar*). Frena ante cualquier captcha/checkpoint. |

---

## 5. Lecciones Técnicas de Playwright

- **Esperas:** Usar siempre `page.wait_for_timeout(ms)` y nunca `time.sleep()`, ya que en Playwright sync `page.url` y `ctx.pages` no se actualizan si no se cede control al loop de Playwright.
- **Navegación:** Lanzar siempre con `navegador.lanzar` (headless nuevo + user-agent real en `OCULTAS`; si no, ventana minimizada). Nunca headless con el user-agent `HeadlessChrome`: los portales devuelven 403.
- **Redirecciones:** `ctx.route` **no** intercepta redirecciones 302 del servidor; usar `ctx.request.get(..., max_redirects=0)` cuando haya que inspeccionar destinos.
