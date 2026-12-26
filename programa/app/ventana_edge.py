"""
Mostrar / esconder el navegador que usan los motores.

Corre siempre con ventana normal (headless no sirve en estas bolsas). Para que el usuario no lo vea, se
manda fuera de la pantalla y se minimiza por CDP; cuando hay que iniciar sesión, se vuelve a mostrar.
En Wayland nativo la posición se ignora, pero el minimizado sí funciona.
"""


def ventana(m, page, mostrar_ventana):
    """Lo que usan los motores: mostrar el navegador para iniciar sesión, o esconderlo."""
    try:
        cdp = m.ctx.new_cdp_session(page)
        wid = cdp.send("Browser.getWindowForTarget")["windowId"]
        # un cambio de posición solo se acepta con la ventana en estado normal
        cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal"}})
        if mostrar_ventana:
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {
                "left": 80, "top": 40, "width": 1220, "height": 900}})
            page.bring_to_front()
        else:
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"left": -2400, "top": 0}})
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "minimized"}})
        cdp.detach()
    except Exception as e:
        print(f"[ventana] no pude {'mostrar' if mostrar_ventana else 'esconder'} el navegador: {e}")
