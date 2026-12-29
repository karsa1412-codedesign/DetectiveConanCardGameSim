"""Compila el programa con Nuitka (código Python → C → ejecutable nativo) y deja el resultado en
dist/SimuladorConan/, que es lo que empaqueta el instalador (instalador/SimuladorConan.iss).

    python herramientas/compilar.py

Con Nuitka el código no viaja como Python dentro del instalador, sino compilado: mucho más
difícil de leer que con PyInstaller.
"""
import os
import shutil
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
SALIDA = RAIZ / "build_nuitka"
DESTINO = RAIZ / "dist" / "SimuladorConan"



def compilar() -> int:
    sys.path.insert(0, str(RAIZ))
    from core.version import VERSION
    exe = "SimuladorConan.exe" if sys.platform == "win32" else "SimuladorConan"
    cmd = [sys.executable, "-m", "nuitka", "--standalone", "--assume-yes-for-downloads",
           "--enable-plugin=pyside6",
           # solo lo que usa la app: así pesa menos
           "--include-qt-plugins=imageformats,platforms,styles",
           "--nofollow-import-to=pytest,tests,_pytest,PyInstaller,nuitka",
           "--include-package=core,datos,gui",
           f"--output-dir={SALIDA}", f"--output-filename={exe}",
           "--company-name=SimuladorConan (fan)", "--product-name=SimuladorConan",
           f"--file-version={VERSION.split('-')[0]}", f"--product-version={VERSION.split('-')[0]}",
           "--file-description=Simulador de cartas (proyecto de fans, no oficial)",
           "--copyright=Todos los derechos reservados",
           "app.py"]
    if sys.platform == "win32":
        cmd[3:3] = ["--windows-console-mode=disable"]
        if os.environ.get("CI"):
            cmd.insert(3, "--msvc=latest")   # en GitHub; en casa Nuitka usa o descarga un compilador
        icono = RAIZ / "instalador" / "icono.ico"
        if icono.exists():
            cmd.insert(3, f"--windows-icon-from-ico={icono}")
    print(" ".join(cmd), flush=True)
    r = subprocess.run(cmd, cwd=RAIZ)
    if r.returncode != 0:
        return r.returncode
    dist = SALIDA / "app.dist"
    if DESTINO.exists():
        shutil.rmtree(DESTINO)
    shutil.copytree(dist, DESTINO)
    # datos de serie, textos y recursos junto al .exe (sin código fuente ni datos de quien compila)
    for carpeta in ("datos", "idiomas", "recursos"):
        shutil.copytree(RAIZ / carpeta, DESTINO / carpeta, dirs_exist_ok=True,
                        ignore=shutil.ignore_patterns("__pycache__", "*.py", "*.pyc", "cartas.json",
                                                      "traducciones", "*.tmp"))
    fuentes = [p for p in DESTINO.rglob("*.py")]
    if fuentes:
        print("AVISO: hay archivos .py en la salida:", fuentes[:5])
        return 2
    print(f"Listo: {DESTINO}")
    return 0


if __name__ == "__main__":
    sys.exit(compilar())
