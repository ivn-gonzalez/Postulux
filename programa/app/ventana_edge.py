"""
Esconder el navegador de los motores que no corren headless (los que no están en navegador.OCULTAS).

Nace fuera de la pantalla y se minimiza por CDP. En Wayland nativo la posición se ignora, pero el
minimizado sí funciona. El login nunca usa esta ventana: se hace en tu Chrome (navegador.vincular).
"""
import navegador


def esconder(m, page):
    if m.plataforma in navegador.OCULTAS:
        return
    try:
        cdp = m.ctx.new_cdp_session(page)
        wid = cdp.send("Browser.getWindowForTarget")["windowId"]
        # un cambio de posición solo se acepta con la ventana en estado normal
        cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal"}})
        cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"left": -2400, "top": 0}})
        cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "minimized"}})
        cdp.detach()
    except Exception as e:
        print(f"[ventana] no pude esconder el navegador: {e}")
