"""Traducciones compartidas: capas (personal > servidor > propia) y cliente del servidor."""
import json
from pathlib import Path

from datos import servidor as S
from datos.traduccion import Traductor

PROG = Path(__file__).resolve().parent.parent / "datos"
CARTAS = [{"nombre": {"ja": "コナン"}, "rasgos_ja": ["探偵"], "texto": {"ja": "カードを1枚引く。"}}]


def _capa(base: Path, idioma: str, datos: dict, huella="h1"):
    (base / "traducciones").mkdir(parents=True, exist_ok=True)
    (base / "traducciones" / f"servidor_{idioma}.json").write_text(
        json.dumps(dict(datos, huella=huella), ensure_ascii=False), encoding="utf-8")


def test_capas_personal_servidor_y_propia(tmp_path):
    _capa(tmp_path, "es", {"nombres": {"コナン": "Conan (srv)"}, "rasgos": {}, "textos": {"カードを1枚引く。": "Roba 1 carta."}})
    tr = Traductor(tmp_path, "es", None, PROG)
    c = json.loads(json.dumps(CARTAS))
    tr.aplicar(c)
    assert c[0]["nombre"]["es"] == "Conan (srv)" and c[0]["texto"]["es"] == "Roba 1 carta."
    assert tr.pendiente(CARTAS) < len("探偵") + 1          # lo del servidor no hace falta traducirlo
    tr.corregir("textos", "カードを1枚引く。", "Roba una carta, colega.")
    _capa(tmp_path, "es", {"nombres": {}, "rasgos": {}, "textos": {"カードを1枚引く。": "Roba 1 carta (v2)."}}, "h2")
    tr = Traductor(tmp_path, "es", None, PROG)
    tr.aplicar(c)
    assert c[0]["texto"]["es"] == "Roba una carta, colega."     # la personal manda
    tr.restablecer("textos", "カードを1枚引く。")
    tr.aplicar(c)
    assert c[0]["texto"]["es"] == "Roba 1 carta (v2)."


def test_publicacion_incluye_correcciones_del_admin(tmp_path):
    (tmp_path / "traducciones").mkdir()
    (tmp_path / "traducciones" / "es.json").write_text(json.dumps({
        "nombres": {"コナン": "Conan"}, "rasgos": {}, "textos": {"カードを1枚引く。": "Roba 1 carta."},
        "manual": {"nombres": {}, "rasgos": {}, "textos": {"カードを1枚引く。": "Roba una carta."}}}), encoding="utf-8")
    pub = Traductor(tmp_path, "es", None, PROG).publicacion(CARTAS)
    assert pub["nombres"] == {"コナン": "Conan"} and pub["textos"] == {"カードを1枚引く。": "Roba una carta."}


def test_sincronizar_solo_descarga_lo_que_cambia(tmp_path, monkeypatch):
    remoto = {"es": {"huella": "A", "fecha": "2026-12-29"}}
    bajadas = []
    monkeypatch.setattr(S.ClienteServidor, "indice", lambda self: remoto)
    monkeypatch.setattr(S.ClienteServidor, "descargar",
                        lambda self, i: bajadas.append(i) or {"nombres": {}, "rasgos": {}, "textos": {"あ": "a"}})
    assert S.sincronizar(tmp_path, "https://ejemplo.org") == ["es"]
    assert S.sincronizar(tmp_path, "https://ejemplo.org") == []
    remoto["es"]["huella"] = "B"
    assert S.sincronizar(tmp_path, "https://ejemplo.org") == ["es"] and bajadas == ["es", "es"]
    assert S.cargar_capa(tmp_path, "es")["textos"] == {"あ": "a"}


def test_solo_https():
    import pytest
    with pytest.raises(S.ServidorError):
        S.ClienteServidor("http://ejemplo.org")
