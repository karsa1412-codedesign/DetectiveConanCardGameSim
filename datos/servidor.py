"""Traducciones compartidas desde el servidor del proyecto.

Capas, de más a menos prioridad, para cada texto japonés:
  1. correcciones personales del usuario (solo en su ordenador),
  2. traducción del servidor (la base común que publica el administrador),
  3. glosario y traducción automática local (solo el administrador traduce con DeepL).

En el servidor solo hay archivos estáticos:
  <url>/traducciones/indice.json      {"idiomas": {"es": {"huella": ..., "fecha": ...}}}
  <url>/traducciones/<idioma>.json    {"nombres": {ja: trad}, "rasgos": {...}, "textos": {...}}
y un script, <url>/publicar.php, que solo usa el administrador con su contraseña.
"""
from __future__ import annotations

import gzip
import json
import urllib.error
import urllib.request
from pathlib import Path

from core.version import VERSION

TIPOS = ("nombres", "rasgos", "textos")
TIEMPO = 30


class ServidorError(Exception):
    pass


def _ruta_capa(base_datos: Path, idioma: str) -> Path:
    return base_datos / "traducciones" / f"servidor_{idioma}.json"


def cargar_capa(base_datos: Path, idioma: str) -> dict:
    """La copia local de las traducciones del servidor (vacía si aún no se ha descargado)."""
    ruta = _ruta_capa(base_datos, idioma)
    vacia = {t: {} for t in TIPOS}
    if not ruta.exists():
        return vacia
    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return vacia
    return {t: d.get(t, {}) if isinstance(d.get(t), dict) else {} for t in TIPOS} | {"huella": d.get("huella")}


class ClienteServidor:
    def __init__(self, url: str):
        url = (url or "").strip().rstrip("/")
        local = url.startswith(("http://127.0.0.1", "http://localhost"))     # solo para pruebas
        if not (url.startswith("https://") or local):
            raise ServidorError("La dirección del servidor debe empezar por https://")
        self.url = url

    def _pedir(self, ruta: str, cuerpo: bytes | None = None, cabeceras: dict | None = None):
        h = {"User-Agent": f"SimuladorConan/{VERSION}", "Accept-Encoding": "gzip"}
        h.update(cabeceras or {})
        req = urllib.request.Request(self.url + ruta, data=cuerpo, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=TIEMPO) as r:
                datos = r.read()
                if r.headers.get("Content-Encoding", "").lower() == "gzip":
                    datos = gzip.decompress(datos)
                return datos
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode("utf-8")).get("error", "")
            except Exception:
                msg = ""
            raise ServidorError(f"El servidor respondió {e.code}{': ' + msg if msg else ''}") from e
        except OSError as e:
            raise ServidorError(f"No se pudo conectar con el servidor: {e}") from e

    def indice(self) -> dict:
        try:
            d = json.loads(self._pedir("/traducciones/indice.json").decode("utf-8"))
        except ServidorError as e:
            if "404" in str(e):
                return {}            # aún no se ha publicado nada
            raise
        except ValueError as e:
            raise ServidorError("El índice del servidor no es válido.") from e
        return d.get("idiomas", {}) if isinstance(d, dict) else {}

    def descargar(self, idioma: str) -> dict:
        try:
            d = json.loads(self._pedir(f"/traducciones/{idioma}.json").decode("utf-8"))
        except ValueError as e:
            raise ServidorError(f"Las traducciones de «{idioma}» del servidor no son válidas.") from e
        return {t: {k: v for k, v in (d.get(t) or {}).items() if isinstance(k, str) and isinstance(v, str)}
                for t in TIPOS}

    def publicar(self, idioma: str, datos: dict, clave: str, reemplazar: bool = False) -> dict:
        if not clave:
            raise ServidorError("Falta la contraseña de publicación (config.ini, [servidor] clave_publicar).")
        cuerpo = json.dumps({"idioma": idioma, "reemplazar": reemplazar, **{t: datos.get(t, {}) for t in TIPOS}},
                            ensure_ascii=False).encode("utf-8")
        r = self._pedir("/publicar.php", cuerpo, {"Content-Type": "application/json; charset=utf-8",
                                                  "Authorization": f"Bearer {clave}", "X-Clave": clave})
        try:
            return json.loads(r.decode("utf-8"))
        except ValueError as e:
            raise ServidorError("Respuesta inesperada del servidor al publicar.") from e


def sincronizar(base_datos: Path, url: str, idiomas=None) -> list[str]:
    """Descarga los idiomas que han cambiado en el servidor. Devuelve los idiomas actualizados."""
    cli = ClienteServidor(url)
    remotos = cli.indice()
    cambiados = []
    for idioma, info in remotos.items():
        if idiomas is not None and idioma not in idiomas:
            continue
        if not isinstance(info, dict) or not str(idioma).isalpha() or len(idioma) != 2:
            continue
        huella = info.get("huella")
        if huella and cargar_capa(base_datos, idioma).get("huella") == huella:
            continue
        capa = cli.descargar(idioma)
        capa["huella"] = huella
        capa["fecha"] = info.get("fecha")
        ruta = _ruta_capa(base_datos, idioma)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(capa, ensure_ascii=False), encoding="utf-8")
        tmp.replace(ruta)
        cambiados.append(idioma)
    return cambiados


def fecha_capa(base_datos: Path, idioma: str) -> str | None:
    ruta = _ruta_capa(base_datos, idioma)
    if not ruta.exists():
        return None
    try:
        return json.loads(ruta.read_text(encoding="utf-8")).get("fecha")
    except (OSError, ValueError):
        return None
