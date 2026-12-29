"""Simulador de Detective Conan Card Game (proyecto de fans, no oficial).

Uso:
    python app.py                 abre el tablero
    python app.py --prueba N      juega N partidas automáticas para comprobar el motor
"""
import random
import sys
from pathlib import Path

# Compilado con Nuitka: se comporta como un programa empaquetado (rutas junto al .exe, actualizaciones)
if "__compiled__" in globals():
    sys.frozen = True


def carpeta_base() -> Path:
    """Junto al .exe cuando está empaquetado; junto a este archivo si no."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def prueba(n: int):
    from core import acciones as A
    from core.cartas import Catalogo, Mazo
    from core.reglas import nueva_partida
    base = carpeta_base() / "datos"
    cat = Catalogo.cargar(base / "cartas_demo.json")
    m0 = Mazo.cargar(base / "mazos" / "demo_azul.json")
    m1 = Mazo.cargar(base / "mazos" / "demo_rojo.json")
    for s in range(n):
        m = nueva_partida(cat, m0, m1, semilla=s)
        r = random.Random(s)
        while m.p.ganador is None:
            leg = m.legales()
            res = [a for a in leg if isinstance(a, A.ResolverCaso)]
            m.aplicar(res[0] if res else r.choice(leg))
        print(f"Partida {s + 1}: {m.p.turno} turnos · gana el jugador {m.p.ganador + 1} ({m.p.motivo})")


def comprobar() -> int:
    """Arranque sin ventana visible para comprobar un ejecutable recién compilado: carga la interfaz,
    los textos, el catálogo de demostración y juega una partida corta. Devuelve 0 si todo va bien."""
    import os
    import tempfile
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ["SIMULADOR_SIN_INTRO"] = "1"
    prueba(2)
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication
    from core.rutas import Rutas
    from gui.ventana import Ventana
    app = QApplication(sys.argv)
    v = Ventana(Rutas(carpeta_base(), Path(tempfile.mkdtemp(prefix="simconan_"))))
    v.show()
    QTimer.singleShot(1500, app.quit)
    app.exec()
    v.close()
    print("COMPROBACION_OK", flush=True)
    os._exit(0)          # sin esperar a los hilos de red (actualizaciones, traducciones)


def main():
    if len(sys.argv) >= 3 and sys.argv[1] == "--prueba":
        prueba(int(sys.argv[2]))
        return
    if len(sys.argv) >= 2 and sys.argv[1] == "--comprobar":
        sys.exit(comprobar())
    from PySide6.QtWidgets import QApplication
    from gui.ventana import Ventana
    if sys.platform == "win32":
        try:   # para que la barra de tareas muestre el logo de la app y no el de Python
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SimuladorConan.FanSim")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    from PySide6.QtGui import QIcon
    from core.rutas import carpeta_programa
    logo = carpeta_programa() / "recursos" / "logo.png"
    if logo.exists():
        app.setWindowIcon(QIcon(str(logo)))
    from gui.tema import QSS
    app.setStyleSheet(QSS)
    from core.rutas import rutas
    v = Ventana(rutas())
    v.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
