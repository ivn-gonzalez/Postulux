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
   - Si no existe `.venv/`, lo crea e instala únicamente `playwright` y `python-jobspy` (sin `pywebview` y sin ejecutar `playwright install`).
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
5. **Ventanas de Scraping (`app/ventana_edge.py`):**
   - Se esconden solo por CDP (`Browser.setWindowBounds` con `left: -2400` y `windowState: "minimized"`). En Wayland nativo la posición se ignora; el minimizado funciona.
6. **Actualizaciones (`comun/actualizar.py`):** `git fetch` + `git pull --ff-only` desde `ivn-gonzalez/Postulux`; sin `.git`, ZIP con `urllib` copiado encima sin `datos/` ni `.venv/`.

---

## 3. Estructura de Archivos

```text
Postulux/
├─ postulux.sh               Setup + lanzador único
└─ programa/
   ├─ CONTEXTO.md            Este documento
   ├─ app/                   app.py (API + servidor HTTP/SSE), recorrido.py, motor_*.py, ventana_edge.py, recursos/, ui/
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
| **Computrabajo** (`https://computrabajo.com`) | `motor_computrabajo.py` | HTML + ASP.NET MVC (`#btnKiller`, `KillerQuestions[i]`). | **Headless da 403.** Abrir `/apply/` postula automáticamente sin confirmar. Para detectar preguntas sin postular, hacer `ctx.request.get("/candidate/kq?oi=<ID>", max_redirects=0)` (200 = preguntas, 302 = sin preguntas; **nunca seguir el 302**). |
| **Bumeran** (`bumeran.com.ar`) | `motor_jobint.py` | API JSON interna (`searchV2`, `fichaAvisoNormalizada`, `postularV2` → `respuestas`). | **Headless da 403.** Todas las llamadas van por `fetch()` dentro de la página con `x-site-id: BMAR` y `x-session-jwt`. Máximo 250 postulaciones históricas devuelve la API. |
| **ZonaJobs** (`zonajobs.com.ar`) | `motor_jobint.py` | Misma API Jobint que Bumeran (`x-site-id: ZJAR`). | Comparte listado con Bumeran; filtrar solo `portal == "zonajobs"`. |
| **EmpleosIT** (`empleosit.com.ar`) | `motor_empleosit.py` | SmartJobBoard (PHP/jQuery, `form#applyForm`, `QuestionAnswer[]`). | Timeout alto (`90000 ms`). Detecta preguntas leyendo `/apply-now/?listing_id=<ID>&ajaxRelocate=1` con `fetch`. |
| **LinkedIn** (`linkedin.com`) | `motor_linkedin.py` | Búsqueda pública con `JobSpy` en segundo plano (`easy_apply=True`) + UI web. | **Sin modo Auto.** No pre-clasifica preguntas (van a *Sin revisar*). Frena ante cualquier captcha/checkpoint. |

---

## 5. Lecciones Técnicas de Playwright

- **Esperas:** Usar siempre `page.wait_for_timeout(ms)` y nunca `time.sleep()`, ya que en Playwright sync `page.url` y `ctx.pages` no se actualizan si no se cede control al loop de Playwright.
- **Navegación:** Usar ventana normal (`headless=False`) posicionada fuera de pantalla (`--window-position=-2400,0`) para evitar bloqueos WAF/403 de los portales.
- **Redirecciones:** `ctx.route` **no** intercepta redirecciones 302 del servidor; usar `ctx.request.get(..., max_redirects=0)` cuando haya que inspeccionar destinos.
