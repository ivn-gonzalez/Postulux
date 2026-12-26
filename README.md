# Postulux

Fork para Linux de [Postulá](https://github.com/matichiozza/Postula) (de Matichiozza). App de escritorio para **postularte a avisos de trabajo** en **Computrabajo**, **Bumeran**, **ZonaJobs**, **EmpleosIT** y **LinkedIn** (solo *Solicitud sencilla*), de a uno o en automático.

Elegís qué buscar, tocás **Empezar** y la app lee todos los avisos y te los deja ordenados para decidir. **Nada se envía sin que vos lo pidas.**

## Qué hace

- **Dos listas.** Los avisos *sin preguntas* y los *con preguntas*. En LinkedIn la primera se llama *Sin revisar*: se sabe si hay preguntas al tocar Postularme (si no hay, se envía; si hay, te las muestra).
- **Auto, apagado al empezar.** Si lo activás, se postula uno por uno, con pausas. Si no, te postulás vos de a uno. (En LinkedIn no hay Auto.)
- **No repetís postulaciones.** Al empezar lee las postulaciones de tu cuenta (también las que hiciste desde la web) y saltea esos avisos y sus republicaciones.
- **Formularios** con tu sueldo pretendido y tu zona precargados.
- **El aviso a la vista:** logo de la empresa, fecha de publicación, descripción ordenada y requisitos.
- **Barras de resumen:** nuevas postulaciones (con las respuestas que diste), repetidos y descartados (con opción de restaurarlos).
- **Orden por fecha** de publicación cuando termina de leer.
- **Búsquedas armadas desde listas:** categoría, subáreas, varias localidades, remoto y palabra clave. Podés tener varias y activarlas o desactivarlas.

El navegador trabaja minimizado (salvo para iniciar sesión).

| | Computrabajo | Bumeran | ZonaJobs | EmpleosIT | LinkedIn |
|---|:---:|:---:|:---:|:---:|:---:|
| Categorías | Sí | Sí, con subáreas | Sí, con subáreas | Varias categorías | Solo palabra clave |
| Separa con y sin preguntas al recorrer | Sí | Sí | Sí | Sí | No (al postularte) |
| Requisitos aparte | Sí | Sí | Sí | No | No |
| Auto | Sí | Sí | Sí | Sí | No |

LinkedIn busca con [JobSpy](https://github.com/speedyapply/JobSpy) (solo avisos con *Solicitud sencilla*) y se postula con tu sesión. Sus términos de uso no permiten automatizar postulaciones: usalo con moderación y bajo tu responsabilidad.

## Requisitos

- Linux (probado en Arch / CachyOS con KDE Plasma)
- Python 3.9 o superior
- Un navegador Chromium instalado: Google Chrome, Chromium, Brave o Microsoft Edge
- Conexión a internet

## Instalación

```bash
git clone https://github.com/ivn-gonzalez/Postulux.git
cd Postulux
./postulux.sh
```

La primera vez, `postulux.sh` crea `.venv/` e instala Playwright y JobSpy (no descarga navegadores: usa el del sistema). Después, cada vez que lo ejecutes abre la app.

Para actualizar: **Ajustes → Buscar actualizaciones** (hace `git pull` y reinicia la app); tus datos se conservan.

## La primera vez

1. Ejecutá **`./postulux.sh`**.
2. En **Ajustes** completá **nombre**, **sueldo bruto pretendido** y **zona de residencia** (son obligatorios).
3. Elegí la bolsa y tocá **Elegir qué buscar**.
4. Tocá el **botón de cuenta** → **Vincular cuenta**: se abre el navegador, iniciás sesión una vez y la app la recuerda. Desde ahí también podés reconectar o cerrar la sesión.
5. Tocá **Empezar en …**.

### Atajos durante el recorrido

| Tecla | Acción |
|---|---|
| `↑` `↓` | Moverse por la lista |
| `←` `→` | Cambiar entre las dos listas |
| `S` o `Enter` | Postularme al aviso elegido |
| `A` | Activar o desactivar Auto |
| `N` | Descartarlo para siempre (`Z` deshace) |
| `O` | Abrir el aviso en el navegador |
| `L` | Registro del recorrido |
| `P` | Pausar / seguir |
| `Esc` | Volver / cerrar |

## Antes de usarla

Automatizar postulaciones puede ir contra los términos de uso de estas bolsas. La app hace pausas entre envíos y tiene un máximo por corrida, pero usala con criterio y bajo tu responsabilidad. No esquiva captchas ni protecciones: si un sitio frena, se detiene.

## Tus datos

Todo queda **en tu computadora**, en `programa/datos/` (sesiones, historial, descartes y perfil). Esa carpeta no se sube nunca al repositorio. Desde **Ajustes** podés exportar e importar tus datos o empezar de cero.

## Estructura

```
postulux.sh           instala (la primera vez) y abre la app
programa/
  app/                servidor local, interfaz (HTML/CSS/JS) y motores de cada bolsa
  bolsas/             conexión con cada sitio y sus filtros
  comun/              búsquedas, perfil, descartes, cuentas, navegador, fechas, sueldo neto
  CONTEXTO.md         documentación técnica completa
```

---

Postulux, basado en [Postulá](https://github.com/matichiozza/Postula) de **Matichiozza**.
