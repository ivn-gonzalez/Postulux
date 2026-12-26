# Postulux: App de escritorio para postulaciones laborales (Port Linux)

Documento de referencia técnica para desarrollo con IA.
- **Proyecto:** Postulux (fork multiplataforma / Linux de [Postulá](https://github.com) por Matichiozza).
- **Entorno objetivo:** Linux (Arch Linux / CachyOS) manteniendo compatibilidad retroactiva con Windows.
- **Stack:** Python 3.9+, Playwright, pywebview, python-jobspy, HTML/CSS/JS vanilla.

---

## 1. Reglas de Desarrollo y Seguridad (No negociables)

1. **Idioma:** Español rioplatense en UI, mensajes y comentarios de código.
2. **Nunca postularse a avisos reales en pruebas:** Usar motores simulados, archivos locales (`file:///`) o sesiones reales en solo lectura bloqueando envíos (`ctx.route`) y escribiendo en carpetas temporales.
3. **No romper compatibilidad con `upstream`:** Toda adaptación a Linux debe hacerse detectando el SO (`sys.platform == "win32"` vs `"linux"`), evitando eliminar lógica de Windows innecesariamente para facilitar futuros `git merge upstream-main`.
4. **Privacidad:** La carpeta `programa/datos/` (sesiones, tokens, perfil, historial) **nunca** se sube al repositorio.
5. **Decisiones de negocio fijas:**
   - Los descartes son exclusivamente locales (`datos/<bolsa>/descartes.json`). Nunca usar funciones web de "ocultar aviso".
   - En ZonaJobs, `omitir_duplicados_de_bumeran` queda en `false`.
   - No agregar atajos de teclado nuevos.

---

## 2. Arquitectura y Estructura

```text
Postulux/
└─ programa/
   ├─ CONTEXTO.md            Este documento
   ├─ app/                   app.py (API pywebview), recorrido.py, motor_*.py, ventana_edge.py, recursos/, ui/
   ├─ bolsas/<bolsa>/        postulador.py (lógica/API de cada sitio), filtros.json, actualizar_filtros.py
   ├─ comun/                 rutas, busquedas, descartes, perfil, cuenta, fechas, datos_usuario, sueldo_neto, actualizar
   └─ datos/                 Datos personales (ignorado en git): perfil.json y <bolsa>/{config,cuenta,descartes,historial}.json + perfil_edge/
```

### Flujo General
- **Recorrido (`app/recorrido.py`):** Lee búsquedas activas y clasifica avisos en *Sin preguntas* y *Con preguntas* (en LinkedIn: *Sin revisar*). **No postula solo** salvo que el usuario active el interruptor `Auto` (`A`), que avanza con pausas aleatorias.
- **Sincronización inicial:** Al iniciar cada motor lee las postulaciones previas de la cuenta (`ya_postulado`) para no duplicar envíos ni republicaciones (`es_repetido`: misma empresa + código `Ref.` o similitud Jaccard ≥ 0.85 en palabras del título).
- **Precarga de formularios (`comun/perfil.py` & `sueldo_neto.py`):** Autocompleta preguntas abiertas de zona y salario (detecta si pide bruto o neto/en mano, calculando aportes SIPA 17% + Ganancias 4ta categoría a 13 sueldos).

---

## 3. Adaptaciones Específicas para Linux (CachyOS / Arch)

1. **Gestión de Ventanas (`app/ventana_edge.py`):**
   - `ctypes.windll.user32` (`ShowWindow`) es exclusivo de Windows. En Linux delegar el ocultamiento/minimización en CDP (`Browser.setWindowBounds` con `left: -2400` o `windowState: "minimized"`).
2. **Ventana Principal (`app/app.py`):**
   - Proteger `SetCurrentProcessExplicitAppUserModelID` bajo `sys.platform == "win32"`.
   - Usar `app/recursos/logo.png` como ícono en Linux (`logo.ico` solo en Windows).
   - El reinicio de la app debe usar `[sys.executable, str(APP / "app.py")]` en lugar de `Postulá.exe`.
3. **Navegador (`launch_persistent_context`):**
   - En Linux reemplazar `channel="msedge"` por detección automática del binario instalado (`chromium`, `google-chrome-stable`, `brave`, `microsoft-edge-stable`) o el Chromium integrado de Playwright.
4. **Actualizador (`comun/actualizar.py`):**
   - Reemplazar la dependencia de `powershell.exe` y `Setup.exe` por verificación/actualización vía Git o descarga estándar en Python.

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
