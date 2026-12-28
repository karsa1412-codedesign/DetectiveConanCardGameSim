"""Intérprete de habilidades: convierte el texto japonés oficial de cada carta en reglas.

Cada línea de texto es una habilidad (reglamento p. 14 y 21-25):
  · prefijo de iconos: tipo (【宣言】, 【登場時】, 【疾風】...), condiciones (【パートナー青】,
    【事件X】, 【絆X】, 【FILE5】, 【解決編】, 【自分ターン中】...), límite (【ターン1】) y el coste
    【スリープ】;
  · coste escrito antes de «：» (〚手札を1枚リムーブする〛...);
  · efecto: frases que se traducen a una lista de «pasos». Cada paso es una operación del motor
    (core/efectos.py) con una función propia. Lo que no se reconoce queda como paso «manual»:
    se muestra el texto y el jugador lo aplica con las herramientas del tablero.

El resultado no depende de la interfaz ni del idioma de la traducción: se calcula una vez por
carta y se guarda en caché.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import lru_cache

from .cartas import (ASALTO, ASALTO_CASO, ASALTO_PERSONAJE, BALA, EVENTO, PISTA_FALSA, RAPIDEZ,
                     CartaDef)

COLORES_JA = {"青": "azul", "赤": "rojo", "緑": "verde", "黄": "amarillo", "白": "blanco",
              "黒": "negro", "紫": "morado", "桃": "rosa"}
_ANCHO = str.maketrans("０１２３４５６７８９＋－", "0123456789+-")

# clases de habilidad
DECLARAR = "declarar"          # 【宣言】 (p. 14)
ENTRADA = "entrada"            # 【登場時】
RAFAGA = "rafaga"              # 【疾風】
SALIDA = "salida"              # 【現場リムーブ時】
ENTRADA_DISFRAZ = "entrada_disfraz"  # 【変装時】
INSPIRACION = "inspiracion"    # 【ヒラメキ】
IRRUPCION = "irrupcion"        # 【カットイン】
DISFRAZ = "disfraz"            # 【変装】 (lo gestiona el Contacto)
NUCLEO = "nucleo"              # 【事件解決】/【アシスト】 de los Compañeros (acciones básicas)
CASO_RESOLUCION = "caso_resolucion"  # «この事件が解決編になったとき»
DISPARO = "disparo"            # «このキャラが…したとき» y similares
EVENTO_EFECTO = "evento"       # texto principal de una carta de Evento
CLAVE = "clave"                # línea que solo da palabras clave (〚突撃〛...)
CONTINUA = "continua"          # efecto permanente que el motor calcula (AP, rasgos...)
INFO = "info"                  # permanente que aún no se calcula: se muestra como recordatorio

# momentos de los disparos genéricos
EV_DEDUCE = "deduce"
EV_ACCION = "accion"
EV_DEDUCE_O_ACCION = "deduce_o_accion"
EV_GANA_CONTACTO = "gana_contacto"
EV_GUARDIA = "guardia"
EV_FIN_TURNO = "fin_turno"
EV_CONTACTO = "contacto"
EV_ACCION_PERSONAJE = "accion_personaje"
EV_ACCION_CASO = "accion_caso"
EV_RIVAL_RETIRADO = "rival_retirado"
EV_CONTACTO_MAYOR = "contacto_mayor"
EV_ENTRA = "entra"                 # un Personaje entra en escena
EV_OBJETIVO = "objetivo"           # un Personaje es elegido como objetivo de una Acción
EV_PRUEBA_PERDIDA = "prueba_perdida"  # un jugador pierde una Prueba
EV_PISTA = "pista"                 # un jugador juega una carta con Siguiente pista
EV_DECLARA = "declara"             # un Personaje usa una habilidad 【宣言】
EV_DISFRAZ = "disfraz_usado"       # un Personaje entra con 【変装】
EV_FIN_ACCION = "fin_accion"       # termina la Acción de un Personaje
EV_FIN_TURNO_TODOS = "fin_turno_todos"  # al final de cualquier turno
EV_FIN_TURNO_RIVAL = "fin_turno_rival"  # al final del turno del rival
EV_INICIO_PRINCIPAL = "inicio_principal"  # al empezar la fase principal propia
EV_PISTA_FALSA = "pista_falsa_usada"    # un jugador usa 〚ミスリード〛
EV_RETIRA_EFECTO = "retira_efecto"  # un efecto de un jugador retira un Personaje de escena
EV_RETIRADO = "retirado"           # un Personaje sale de escena a la zona de retiradas
EV_PRUEBA_ACCION = "prueba_accion"  # gana una Prueba con Acción [Caso]
EV_PRUEBA = "prueba"               # un jugador gana una Prueba
EV_EVENTO = "evento_usado"         # un jugador usa un Evento
EV_IRRUPCION = "irrupcion_usada"   # un jugador usa una Irrupción

CLAVES_JA = [
    (r"〚突撃\s*［キャラ］〛", ASALTO_PERSONAJE), (r"〚突撃\s*［事件］〛", ASALTO_CASO),
    (r"〚突撃〛", ASALTO), (r"〚迅速〛", RAPIDEZ), (r"〚ブレット〛", BALA),
    (r"〚ミスリード\s*(\d+)〛", PISTA_FALSA),
]


@dataclass
class Habilidad:
    indice: int
    texto: str                    # línea original (japonés)
    clase: str
    evento: str = ""              # para DISPARO
    condiciones: list = field(default_factory=list)
    limite: int | None = None     # usos por turno
    coste_dormir: bool = False
    coste: list = field(default_factory=list)     # pasos de coste
    pasos: list = field(default_factory=list)     # pasos de efecto
    declarable_si: list = field(default_factory=list)
    zona_companero: bool = False  # «パートナーエリアでも宣言できる/発動する»
    claves: dict = field(default_factory=dict)    # CLAVE: {clave: valor}
    continuas: list = field(default_factory=list)  # CONTINUA: [paso]
    irrupcion: dict = field(default_factory=dict)  # IRRUPCION: {"ap", "alt": (nombre, ap), "solo": nombre}
    fijada: bool = False          # la tiene el Personaje al que está fijado este Evento
    sujeto: dict | None = None    # DISPARO genérico: quién provoca el disparo (ver _disparo_generico)

    @property
    def automatica(self) -> bool:
        """True si el motor sabe aplicar todo lo que dice."""
        if self.clase == INFO:
            return False
        return not any(p["op"] == "manual" for p in self.coste + self.pasos)

    @property
    def es_disparada(self) -> bool:
        return self.clase in (ENTRADA, RAFAGA, SALIDA, ENTRADA_DISFRAZ, INSPIRACION, CASO_RESOLUCION, DISPARO)


# ------------------------------------------------------------------ utilidades de texto

def _sin_espacios(t: str) -> str:
    return re.sub(r"(?<=[^\x00-\x7f])[ \u3000]+(?=[^\x00-\x7f])", "", t)


def normalizar(s: str) -> str:
    s = s.translate(_ANCHO).replace("レべル", "レベル").replace("〚 ", "〚")
    s = s.replace("【解決編】自分ターン中】", "【解決編】【自分ターン中】").replace("【【", "【")
    s = re.sub(r"（[^（）]*）", "", s)    # texto recordatorio
    s = re.sub(r"\([^()]*\)", "", s)
    return _sin_espacios(s.strip())


def _n(s: str | None, defecto: int = 1) -> int:
    return int(s) if s else defecto


def _nombres(s: str) -> list[str]:
    return re.findall(r"(?:〚(?:カード名)?|カード名)［([^］]*)］", s)


# ------------------------------------------------------------------ iconos

_ICONO_TIPO = {"宣言": DECLARAR, "登場時": ENTRADA, "疾風": RAFAGA, "現場リムーブ時": SALIDA,
               "変装時": ENTRADA_DISFRAZ, "ヒラメキ": INSPIRACION, "カットイン": IRRUPCION,
               "変装": DISFRAZ, "事件解決": NUCLEO, "アシスト": NUCLEO, "証拠隠滅": DECLARAR}


def _icono(txt: str, h: Habilidad) -> bool:
    """Interpreta un icono del prefijo. False si no es un icono de prefijo (p. ej. 【青】)."""
    t = txt.translate(_ANCHO)
    if t in _ICONO_TIPO:
        if h.clase in ("", NUCLEO) or t != "証拠隠滅":
            h.clase = _ICONO_TIPO[t]
        return True
    if t == "スリープ":
        h.coste_dormir = True
        return True
    m = re.fullmatch(r"ターン(\d+)", t)
    if m:
        h.limite = int(m.group(1))
        return True
    m = re.fullmatch(r"パートナー(.+)", t)
    if m:
        h.condiciones.append(("companero_color", [COLORES_JA.get(c, c) for c in m.group(1)]))
        return True
    m = re.fullmatch(r"事件(.+)", t)
    if m and t not in ("事件編",):
        partes = m.group(1).split("＆")
        if all(p in COLORES_JA for p in partes):
            h.condiciones.append(("caso_colores", [COLORES_JA[p] for p in partes]))
        else:
            h.condiciones.append(("caso_rasgo", m.group(1)))
        return True
    m = re.fullmatch(r"絆(.+)", t)
    if m:
        h.condiciones.append(("vinculo", m.group(1)))
        return True
    m = re.fullmatch(r"FILE(\d+)", t)
    if m:
        h.condiciones.append(("file", int(m.group(1))))
        return True
    m = re.fullmatch(r"(\d+)枚以上", t)
    if m:
        h.condiciones.append(("debajo", int(m.group(1))))
        return True
    simples = {"解決編": ("resolucion", True), "事件編": ("resolucion", False),
               "自分ターン中": ("turno", "propio"), "相手ターン中": ("turno", "rival")}
    if t in simples:
        h.condiciones.append(simples[t])
        return True
    return False


# ------------------------------------------------------------------ filtros de cartas

_FILTRO_TOKENS = [
    (r"このキャラ以外の", lambda m, f: f.__setitem__("no_esta", True)),
    (r"指定したカード名の", lambda m, f: f.__setitem__("nombre_declarado", True)),
    (r"指定した〚特徴〛の", lambda m, f: f.__setitem__("rasgo_declarado", True)),
    (r"このイベント以外の", lambda m, f: f.__setitem__("no_esta", True)),
    (r"レベル(\d+)以下の", lambda m, f: f.__setitem__("nivel_max", int(m.group(1)))),
    (r"レベル(\d+)以下で", lambda m, f: f.__setitem__("nivel_max", int(m.group(1)))),
    (r"レベル(\d+)以上の", lambda m, f: f.__setitem__("nivel_min", int(m.group(1)))),
    (r"レベル(\d+)か(\d+)の", lambda m, f: f.__setitem__("niveles", [int(m.group(1)), int(m.group(2))])),
    (r"レベル(\d+)の", lambda m, f: f.__setitem__("niveles", [int(m.group(1))])),
    (r"自分のFILEエリアの枚数以下のレベルの", lambda m, f: f.__setitem__("nivel_max_file", True)),
    (r"コンタクト中の", lambda m, f: f.__setitem__("en_accion", True)),
    (r"【カットイン】と【ヒラメキ】以外の元の能力を持たない", lambda m, f: f.__setitem__("vainilla", True)),
    (r"MR以外の", lambda m, f: f.__setitem__("mr", False)),
    (r"MRの", lambda m, f: f.__setitem__("mr", True)),
    (r"色を(\d+)つ以上持つ", lambda m, f: f.__setitem__("colores_min", int(m.group(1)))),
    (r"元のLPが(\d+)で", lambda m, f: f.__setitem__("lp_base", int(m.group(1)))),
    (r"(?:この【宣言】能力のコストによって(?:リムーブした|スタンさせた)|リムーブした|その|登場させた)(?:カード|キャラ)のレベル以下のレベルの",
     lambda m, f: f.__setitem__("nivel_max_ultima", True)),
    (r"この【宣言】能力のコストによってスタンさせたキャラのAP以下のAPの", lambda m, f: f.__setitem__("ap_max_ultima", True)),
    (r"(?:その|リムーブした)(?:カード|キャラ)のレベル以上のレベルの", lambda m, f: f.__setitem__("nivel_min_ultima", True)),
    (r"登場させたキャラと同じカード名の", lambda m, f: f.__setitem__("nombre_ultima", True)),
    (r"「【カットイン】AP\+」を持つ", lambda m, f: f.__setitem__("irrupcion", True)),
    (r"それぞれカード名の異なる", lambda m, f: f.__setitem__("distintos", "nombre")),
    (r"(?:で)?それぞれレベルの異なる", lambda m, f: f.__setitem__("distintos", "nivel")),
    (r"このターン中にアクション(?:［キャラ］)?していた", lambda m, f: f.__setitem__("accion_hecha", True)),
    (r"このターン中に【疾風】を発動していた", lambda m, f: f.__setitem__("rafaga_hecha", True)),
    (r"このキャラと同じAPの", lambda m, f: f.__setitem__("ap_igual_esta", True)),
    (r"発見されたカードのいずれかと同じレベルの", lambda m, f: f.__setitem__("nivel_descubiertas", True)),
    (r"(?:リムーブエリアに移した|重ねた)(?:カード|キャラ)のレベルの合計以下のレベルの",
     lambda m, f: f.__setitem__("nivel_max_suma", "ultimas")),
    (r"この【宣言】能力のコストによって公開した枚数と、自分の現場にいる(〚[^〛]*〛)のキャラの枚数の合計以下のレベルの",
     lambda m, f: f.__setitem__("nivel_max_coste_mas", filtro(m.group(1) + "のキャラ"))),
    (r"発見されたカードのレベルの合計以下のレベルの", lambda m, f: f.__setitem__("nivel_max_descubiertas", True)),
    (r"(?:その|リムーブした)カードのレベル以下のレベルの", lambda m, f: f.__setitem__("nivel_max_ultima", True)),
    (r"このキャラのAP以下のAPの", lambda m, f: f.__setitem__("ap_max_esta", True)),
    (r"AP(\d+)以下の", lambda m, f: f.__setitem__("ap_max", int(m.group(1)))),
    (r"AP(\d+)以上の", lambda m, f: f.__setitem__("ap_min", int(m.group(1)))),
    (r"LP(\d+)の", lambda m, f: f.__setitem__("lp", int(m.group(1)))),
    (r"LP(\d+)以下の", lambda m, f: f.__setitem__("lp_max", int(m.group(1)))),
    (r"コスト(\d+)以下の", lambda m, f: f.__setitem__("nivel_max", int(m.group(1)))),
    (r"【(疾風|変装|ヒラメキ)】を持つ", lambda m, f: f.__setitem__("icono", m.group(1))),
    (r"(〚[^〛]*〛)を持つ", lambda m, f: f.__setitem__("clave", list(_claves(m.group(1)))[:1] or ["?"])),
    (r"裏向きのカードがセットされていない", lambda m, f: f.__setitem__("sin_debajo", True)),
    (r"(?:裏向きの)?カードがセットされている", lambda m, f: f.__setitem__("con_debajo", True)),
    (r"LP(\d+)以上の", lambda m, f: f.__setitem__("lp_min", int(m.group(1)))),
    (r"(スリープ|アクティブ|スタン)状態か(スリープ|アクティブ|スタン)状態の",
     lambda m, f: f.__setitem__("estados", [_ESTADOS[m.group(1)], _ESTADOS[m.group(2)]])),
    (r"スリープ状態の", lambda m, f: f.__setitem__("estado", "dormido")),
    (r"アクティブ状態の", lambda m, f: f.__setitem__("estado", "activo")),
    (r"スタン状態の", lambda m, f: f.__setitem__("estado", "aturdido")),
    (r"【カットイン】を持つ", lambda m, f: f.__setitem__("irrupcion", True)),
    (r"【(現場リムーブ時|登場時|ヒラメキ|変装時|疾風)】を持つ", lambda m, f: f.__setitem__("con_clase", m.group(1))),
    (r"((?:【[青赤緑黄白黒紫桃]】か?)+)以外の色を持つ",
     lambda m, f: f.__setitem__("sin_colores", [COLORES_JA[c] for c in re.findall(r"【(.)】", m.group(1))])),
    (r"((?:【[青赤緑黄白黒紫桃]】か?)+)の",
     lambda m, f: f.__setitem__("colores", [COLORES_JA[c] for c in re.findall(r"【(.)】", m.group(1))])),
    (r"((?:〚特徴［[^］]*］〛|特徴［[^］]*］)(?:か(?:〚特徴［[^］]*］〛|特徴［[^］]*］))*)(?:の|か)",
     lambda m, f: f.__setitem__("rasgos", re.findall(r"［([^］]*)］", m.group(1)))),
    (r"((?:〚(?:カード名)?［[^］]*］〛|カード名［[^］]*］)(?:か(?:〚(?:カード名)?［[^］]*］〛|カード名［[^］]*］))*)以外の",
     lambda m, f: f.__setitem__("no_nombres", _nombres(m.group(1)))),
    (r"((?:〚(?:カード名)?［[^］]*］〛|カード名［[^］]*］)(?:か(?:〚(?:カード名)?［[^］]*］〛|カード名［[^］]*］|［[^］]*］))*)(?:の|か)?",
     lambda m, f: f.__setitem__("nombres", _nombres(m.group(1)))),
]
_ESTADOS = {"スリープ": "dormido", "アクティブ": "activo", "スタン": "aturdido"}
_NUCLEOS = [("のキャラ", "personaje"), ("キャラ", "personaje"), ("のイベント", "evento"),
            ("イベント", "evento"), ("のカード", "carta"), ("カード", "carta")]


def filtro(frase: str) -> dict | None:
    if "〛と〚［" in frase and not frase.endswith(("いる", "ある")):
        frase = frase.replace("〛と〚［", "〛か〚［")
    return _filtro(frase)


def _filtro(frase: str) -> dict | None:
    """«レベル6以下の〚カード名［毛利蘭］〛のキャラ» → {"nivel_max": 6, "nombres": [...], "tipo": ...}.
    None si queda algo sin entender."""
    f: dict = {}
    s = frase
    for _ in range(12):
        if not s:
            break
        for pat, fn in _FILTRO_TOKENS:
            m = re.match(pat, s)
            if m and m.end() > 0:
                fn(m, f)
                s = s[m.end():]
                break
        else:
            break
    for suf, tipo in _NUCLEOS:
        if s == suf:
            f["tipo"] = tipo
            return f
    if s == "" and "nombres" in f:
        f["tipo"] = "carta"     # solo el nombre: Personaje o Evento según la zona
        return f
    return _filtro_o(frase)


def _filtro_o(frase: str) -> dict | None:
    """«AのキャラかBキャラ» / «…［A］か…［B］»: vale cualquiera de las dos (filtro «o»)."""
    for i, ch in enumerate(frase):
        if ch != "か" or i == 0:
            continue
        izq, der = frase[:i], frase[i + 1:].lstrip("、")
        if not izq.endswith(("キャラ", "カード", "イベント", "］", "〛")):
            continue
        fi = filtro(izq) if izq.endswith(("キャラ", "カード", "イベント")) else filtro(izq + "のキャラ")
        fd = filtro(der)
        if fi is not None and fd is not None:
            tipo = fd.get("tipo", "carta")
            return {"o": [fi, fd], "tipo": tipo if fi.get("tipo") == tipo else "carta"}
    return None


# ------------------------------------------------------------------ zonas

_ZONAS = [
    ("自分の現場にいる", ("escena", "propio")), ("相手の現場にいる", ("escena", "rival")),
    ("自分か相手の現場にいる", ("escena", "ambos")), ("自分と相手の現場にいる", ("escena", "ambos")),
    ("自分のリムーブエリアにある", ("descarte", "propio")), ("相手のリムーブエリアにある", ("descarte", "rival")),
    ("自分のパートナーエリアにある", ("zona_companero", "propio")),
    ("自分の表向きの証拠", ("pruebas_arriba", "propio")), ("自分の裏向きの証拠", ("pruebas_abajo", "propio")),
    ("相手の表向きの証拠", ("pruebas_arriba", "rival")), ("相手の裏向きの証拠", ("pruebas_abajo", "rival")),
    ("自分の証拠", ("pruebas", "propio")), ("相手の証拠", ("pruebas", "rival")),
    ("手札から", ("mano", "propio")), ("自分の手札から", ("mano", "propio")),
    ("自分のFILEエリアにある", ("file", "propio")),
    ("アクション中の", ("accion", "ambos")), ("コンタクト中の", ("contacto", "ambos")),
    ("自分か相手の現場にいるキャラに裏向きでセットされている", ("debajo", "ambos")),
    ("自分か相手の現場にいるキャラにセットされている", ("debajo", "ambos")),
    ("相手のパートナーエリアにある", ("zona_companero", "rival")),
    ("自分のリムーブエリアかパートナーエリアにある", ("descarte_companero", "propio")),
    ("自分のパートナーエリアかリムーブエリアにある", ("descarte_companero", "propio")),
    ("自分の手札かリムーブエリアにある", ("mano_descarte", "propio")),
    ("自分の現場にいるキャラに裏向きでセットされている", ("debajo", "propio")),
    ("現場にいるキャラに裏向きでセットされている", ("debajo", "propio")),
    ("相手の現場にいるキャラにセットされている", ("debajo", "rival")),
    ("相手の現場にいるキャラに裏向きでセットされている", ("debajo", "rival")),
    ("現場にいるキャラにセットされている", ("debajo", "propio")),
    ("表向きの証拠", ("pruebas_arriba", "propio")), ("裏向きの証拠", ("pruebas_abajo", "propio")),
    ("自分の現場にいるキャラにセットされている", ("debajo", "propio")),
    ("キャラにセットされている", ("debajo", "ambos")),
    ("現場にいる", ("escena", "propio")),
    ("このキャラにセットされている", ("debajo_esta", "propio")),
    ("このキャラに裏向きでセットされている", ("debajo_esta", "propio")),
    ("このキャラの下に重なっている", ("debajo_esta", "propio")),
    ("パートナーエリアにある", ("zona_companero", "propio")),
]


def _zona(s: str):
    mejor = None
    for pre, z in _ZONAS:          # el prefijo más largo que encaje
        if s.startswith(pre) and (mejor is None or len(pre) > len(mejor[0])):
            mejor = (pre, z)
    if mejor:
        return mejor[1], s[len(mejor[0]):].lstrip("、")
    return ("escena", "ambos"), s


# ------------------------------------------------------------------ verbos de «選び、…»

_HASTA = r"(?:ターン終了時まで|相手のターン終了時まで)?"


# habilidades entre «「」» que se dan a una carta y que el motor sabe aplicar (como marca)
MARCAS = {
    "このキャラはオートフェイズにアクティブにならない。": "no_reactivar",
    "このキャラはオートフェイズにアクティブにならない": "no_reactivar",
    "このキャラは推理できない。": "sin_deduccion",
    "このキャラはコンタクトによってリムーブされない。": "no_retirable_contacto",
    "このキャラはガードできる場合、必ずガードする。": "debe_guardar",
    "このキャラはガードできる場合、必ずガードする": "debe_guardar",
    "このキャラは相手の現場にいるアクティブ状態のキャラを指定してアクションできる。": "objetivo_activos",
    "このキャラは相手の現場にいるアクティブ状態のキャラを指定してアクションできる": "objetivo_activos",
    "相手の現場にいるキャラがアクションするとき、このキャラを指定できる場合、必ず指定する。": "provocar",
    "このキャラはガードできない。": "sin_guardia",
    "このキャラはガードできない": "sin_guardia",
}


@lru_cache(maxsize=1024)
def habilidad_dada(texto: str):
    """Habilidad entre «「」» que un efecto da a una carta. None si no se puede aplicar sola."""
    h = interpretar_linea(texto, 100, "personaje")
    if h.clase in (INFO, "") or not (h.automatica or h.clase == CONTINUA and h.continuas):
        return None
    return h


def _verbo_multiple(v: str) -> list | None:
    """«ターン終了時までAP+1000し、〚突撃〛を与える» → [verbo, verbo] (comparten «hasta»)."""
    hasta = "ターン終了時まで" if v.startswith("ターン終了時まで") else ""
    for i, ch in enumerate(v):
        if ch != "、":
            continue
        izq, der = v[:i], v[i + 1:]
        for viejo, nuevo in _ENLACES:
            if izq.endswith(viejo):
                a = _verbo(izq[:-len(viejo)] + nuevo)
                b = _verbo(der) or (_verbo(hasta + der) if hasta and not der.startswith(hasta) else None)
                if a is not None and b is not None:
                    return [a, b]
                c = _verbo_multiple(der)
                if a is not None and c:
                    return [a] + c
    return None


def _verbo(v: str) -> dict | None:
    r = _verbo_simple(v)
    if r is not None:
        return r
    for pre in ("現場から", "リムーブエリアから"):
        if v.startswith(pre):
            return _verbo_simple(v[len(pre):])
    # «AするかBする» / «〚X〛か〚Y〛を与える»: el jugador elige cuál
    m = re.fullmatch(r"(ターン終了時まで)?(〚[^〛]*〛)か(〚[^〛]*〛)を与える", v)
    if m and _claves(m.group(2)) and _claves(m.group(3)):
        return {"accion": "o", "opciones": [{"accion": "dar_claves", "claves": _claves(m.group(2)), "hasta": "turno"},
                                            {"accion": "dar_claves", "claves": _claves(m.group(3)), "hasta": "turno"}]}
    for i in range(len(v)):
        if v.startswith("か、", i) and i > 0:
            a, b = _verbo(v[:i]), _verbo(v[i + 2:])
            if a is not None and b is not None:
                return {"accion": "o", "opciones": [a, b]}
    return _verbo_o(v)


def _verbo_o(v: str) -> dict | None:
    """«リムーブするかデッキの下に移す» → elegir verbo."""
    for i, ch in enumerate(v):
        if ch == "か" and i > 0 and v[i - 1] in "るす" and i + 1 < len(v):
            a, b = _verbo_simple(v[:i]), _verbo_simple(v[i + 1:])
            if a and b:
                return {"accion": "o", "opciones": [a, b]}
    return None


def _verbo_simple(v: str) -> dict | None:
    v = v.lstrip("、")
    if v.endswith(("を与える", "を持つ")):
        v = v.replace("〛と〚", "〛〚")
    hasta = "turno" if v.startswith(("ターン終了時まで", "相手のターン終了時まで")) else ""
    m = re.fullmatch(r"(相手の)?(?:ターン|アクション)終了時まで「([^」]+)」と「([^」]+)」を与える", v)
    if m:
        partes = [_verbo_simple(f"{m.group(1) or ''}ターン終了時まで「{q}」を与える") for q in (m.group(2), m.group(3))]
        if all(partes):
            return {"accion": "varios", "verbos": partes}
    m = re.fullmatch(r"(相手の)?(?:ターン|アクション)終了時まで「(.+)」を与える", v)
    if m and m.group(2) in MARCAS:
        return {"accion": "marcar", "marca": MARCAS[m.group(2)], "hasta": "turno_rival" if m.group(1) else "turno"}
    if m and habilidad_dada(m.group(2)) is not None:
        return {"accion": "dar_hab", "texto": m.group(2), "hasta": "turno_rival" if m.group(1) else "turno"}
    m = re.fullmatch(r"(?:ターン終了時まで)?((?:〚[^〛]*〛)+)と「(.+)」を与える", v)
    if m and m.group(2) in MARCAS and _claves(m.group(1)):
        return {"accion": "dar_claves", "claves": _claves(m.group(1)), "marca": MARCAS[m.group(2)], "hasta": "turno"}
    if m and _claves(m.group(1)) and habilidad_dada(m.group(2)) is not None:
        return {"accion": "dar_claves", "claves": _claves(m.group(1)), "hab": m.group(2), "hasta": "turno"}
    if v == "アクティブにし、さらにアクティブにする":
        return {"accion": "activar", "veces": 2}
    if v == "パートナーエリアに移す":
        return {"accion": "a_companero"}
    if v == "現場に登場させる":
        return {"accion": "entrar"}
    if v in ("手札に移す", "手札に戻す"):
        return {"accion": "a_mano"}
    if v in ("裏向きでこのキャラにセットする", "このキャラにセットする", "このキャラの下に重ねる"):
        return {"accion": "debajo_esta"}
    m = re.fullmatch(r"(?:ターン終了時まで)?元のLPを(\d+)にする", v)
    if m:
        return {"accion": "lp_base", "valor": int(m.group(1))}
    if v == "表向きのまま証拠として得る":
        return {"accion": "a_pruebas"}
    if v == "デッキの上に移す":
        return {"accion": "arriba_mazo"}
    if v in ("持ち主はそのカードを表向きで証拠として得る", "相手はそのカードを表向きのまま証拠として得る",
             "持ち主はそのカードを表向きのまま証拠として得る"):
        return {"accion": "a_pruebas"}
    m = re.fullmatch(r"(?:ターン終了時まで)?元のAPを(\d+)にする", v)
    if m:
        return {"accion": "ap_base", "valor": int(m.group(1))}
    if v in ("ターン終了時まで元の能力を無効にする",):
        return {"accion": "marcar", "marca": "sin_habilidades", "hasta": "turno"}
    if v == "このキャラとのコンタクトを発生させる":
        return {"accion": "contacto_con"}
    m = re.fullmatch(r"このキャラにセットされている裏向きのカードを(\d+)枚移す", v)
    if m:
        return {"accion": "mover_debajo", "n": int(m.group(1))}
    if v in ("デッキの上か下に移す", "デッキの上か下に置く"):
        return {"accion": "arriba_o_fondo"}
    m = re.fullmatch(r"(?:ターン終了時まで)?元のLPを(\d+)にする", v)
    if m:
        return {"accion": "lp_base", "valor": int(m.group(1))}
    m = re.fullmatch(r"アクション終了時まで(AP|LP)([+-])(\d+)する", v)
    if m:
        return {"accion": "mod", "campo": m.group(1).lower(), "hasta": "contacto",
                "valor": int(m.group(3)) * (1 if m.group(2) == "+" else -1)}
    m = re.fullmatch(r"(?:その|この)コンタクト中、(AP|LP)([+-])(\d+)する", v)
    if m:
        return {"accion": "mod", "campo": m.group(1).lower(), "hasta": "contacto",
                "valor": int(m.group(3)) * (1 if m.group(2) == "+" else -1)}
    simples = {
        "スリープさせる": {"accion": "dormir"}, "スタンさせる": {"accion": "aturdir"},
        "アクティブにする": {"accion": "activar"}, "リムーブする": {"accion": "retirar"},
        "デッキの下に移す": {"accion": "fondo_mazo"}, "手札に移す": {"accion": "a_mano"},
        "手札に加える": {"accion": "a_mano"}, "手札に加えてもよい": {"accion": "a_mano"},
        "登場させる": {"accion": "entrar"}, "スリープ状態で登場させる": {"accion": "entrar", "dormido": True},
        "パートナーエリアに移す": {"accion": "a_zona_companero"}, "表向きにする": {"accion": "boca_arriba"},
        "裏向きにする": {"accion": "boca_abajo"}, "このキャラの下に重ねる": {"accion": "debajo_esta"},
        "使用する": {"accion": "usar"}, "リムーブエリアに移す": {"accion": "retirar"},
    }
    if v in simples:
        return dict(simples[v])
    m = re.fullmatch(_HASTA + r"(AP|LP|レベル)([+-])(\d+)する", v)
    if m:
        campo = {"AP": "ap", "LP": "lp", "レベル": "nivel"}[m.group(1)]
        val = int(m.group(3)) * (1 if m.group(2) == "+" else -1)
        return {"accion": "mod", "campo": campo, "valor": val, "hasta": hasta or "turno"}
    m = re.fullmatch(_HASTA + r"(AP|LP)([+-])(\d+)するか、" + _HASTA + r"(AP|LP)([+-])(\d+)する", v)
    if m:
        return {"accion": "mod_o", "opciones": [
            {"campo": m.group(1).lower(), "valor": int(m.group(3)) * (1 if m.group(2) == "+" else -1)},
            {"campo": m.group(4).lower(), "valor": int(m.group(6)) * (1 if m.group(5) == "+" else -1)}]}
    m = re.fullmatch(_HASTA + r"((?:〚[^〛]*〛)+)を与える", v)
    if m:
        cl = _claves(m.group(1))
        if cl:
            return {"accion": "dar_claves", "claves": cl, "hasta": "turno"}
    m = re.fullmatch(r"この【宣言】能力のコストで表向きにした証拠1つにつき、ターン終了時まで(AP|LP)([+-])(\d+)する", v)
    if m:
        return {"accion": "mod", "campo": m.group(1).lower(), "hasta": "turno", "por_coste": True,
                "valor": int(m.group(3)) * (1 if m.group(2) == "+" else -1)}
    m = re.fullmatch(r"(自分の?|相手の?|持ち主の)?デッキのカードを上から(\d+)枚裏向きで(?:そのキャラに)?セットする", v)
    if m:
        de = {"相": "rival", "持": "dueno"}.get((m.group(1) or "自")[0], "propio")
        return {"accion": "poner_debajo", "n": int(m.group(2)), "de": de}
    return None


def _claves(s: str) -> dict:
    out = {}
    resto = s
    for pat, clave in CLAVES_JA:
        for m in re.finditer(pat, resto):
            out[clave] = int(m.group(1)) if m.groups() else True
        resto = re.sub(pat, "", resto)
    if re.sub(r"[、\s]", "", resto):
        return {}
    return out


# ------------------------------------------------------------------ condiciones en frases

def _condicion(s: str) -> tuple | None:
    """Texto antes de «場合» → condición evaluable por el motor."""
    c = _condicion_exacta(s)
    if c is None and s.endswith("の"):
        c = _condicion_exacta(s[:-1])
    return c


def _condicion_exacta(s: str) -> tuple | None:
    pats = [
        (r"自分の現場に(?:このキャラ以外の)?(.+?)が(?:(\d+)枚以上)?いる",
         lambda m: ("hay_en_escena", "propio", m.group(1), _n(m.group(2)), "このキャラ以外の" in m.group(0))),
        (r"相手の現場に(.+?)が(?:(\d+)枚以上)?いる",
         lambda m: ("hay_en_escena", "rival", m.group(1), _n(m.group(2)), False)),
        (r"自分の現場に(.+?)がいない", lambda m: ("no_hay_en_escena", "propio", m.group(1))),
        (r"自分の事件が解決編", lambda m: ("resolucion", True)),
        (r"自分の事件が事件編", lambda m: ("resolucion", False)),
        (r"相手の証拠が(\d+)つ以上ある", lambda m: ("pruebas", "rival", int(m.group(1)))),
        (r"自分の証拠が(\d+)つ以上ある", lambda m: ("pruebas", "propio", int(m.group(1)))),
        (r"自分の手札が(\d+)枚以上ある", lambda m: ("mano", int(m.group(1)), "min")),
        (r"自分の手札が(\d+)枚以下", lambda m: ("mano", int(m.group(1)), "max")),
        (r"自分のFILEエリアにあるカードが(\d+)枚以下", lambda m: ("file_max", int(m.group(1)))),
        (r"自分のFILEエリアにあるカードが(\d+)枚以上", lambda m: ("file", int(m.group(1)))),
        (r"自分のリムーブエリアに(.+?)が(\d+)枚以上ある", lambda m: ("en_descarte", m.group(1), int(m.group(2)))),
        (r"自分の事件が((?:【.】)+)以外の色を持たない",
         lambda m: ("caso_solo_colores", [COLORES_JA[c] for c in re.findall(r"【(.)】", m.group(1))])),
        (r"〚痕跡［未発見］〛", lambda m: ("rastro", False)),
        (r"〚痕跡［発見済み］〛", lambda m: ("rastro", True)),
        (r"カードを手札に加えた", lambda m: ("hecho",)),
        (r"そうしなかった", lambda m: ("no_hecho",)),
        (r"(?:自分が)?〚痕跡［発見済み］〛の?", lambda m: ("rastro", True)),
        (r"(?:自分が)?〚痕跡［未発見］〛の?", lambda m: ("rastro", False)),
        (r"自分の現場に(?:いる)?キャラが(\d+)枚以下の?", lambda m: ("escena_max", int(m.group(1)))),
        (r"相手のFILEエリアにある1番上のカードが(.+?)の?", lambda m: ("file_arriba_rival", filtro(m.group(1)))),
        (r"自分のパートナーエリアに(.+?)が(\d+)枚以上ある",
         lambda m: ("en_zona_companero", filtro(m.group(1)), int(m.group(2)))),
        (r"自分の現場にキャラが(\d+)枚もいない", lambda m: ("escena_max", int(m.group(1)) - 1)),
        (r"自分の現場に空きがある", lambda m: ("escena_max", 4)),
        (r"(?:このキャラが)?((?:スリープ|スタン|アクティブ)状態(?:か(?:スリープ|スタン|アクティブ)状態)*)(?:で現場にいる|の)?",
         lambda m: ("esta_estado", [{"スリープ": "dormido", "スタン": "aturdido", "アクティブ": "activo"}[x]
                                    for x in re.findall(r"(スリープ|スタン|アクティブ)", m.group(1))])),
        (r"このキャラが現場にいる", lambda m: ("esta_en_escena",)),
        (r"(?:カードを)?(?:リムーブ|セット)した", lambda m: ("hecho",)),
        (r"(?:キャラを)?登場させなかった|公開したカードを手札に加えなかった|カードを\d*枚も引かなかった",
         lambda m: ("no_hecho",)),
        (r"お互いの証拠が合わせて(\d+)つ以上ある", lambda m: ("pruebas_total", int(m.group(1)))),
        (r"お互いの現場にキャラが合わせて(\d+)枚以上いる", lambda m: ("escena_total", int(m.group(1)))),
        (r"自分の証拠が(\d+)つ以下の?", lambda m: ("pruebas_max", int(m.group(1)))),
        (r"相手の証拠が自分の証拠より(\d+)つ以上多い", lambda m: ("pruebas_dif", int(m.group(1)))),
        (r"相手の手札が自分の手札の枚数以上ある", lambda m: ("mano_dif", 0)),
        (r"(自分|相手)の現場に((?:スリープ|スタン|アクティブ)状態(?:か(?:スリープ|スタン|アクティブ)状態)*)のキャラが(?:合わせて)?(\d+)枚以上いる",
         lambda m: ("estado_en_escena", "propio" if m.group(1) == "自分" else "rival",
                    [{"スリープ": "dormido", "スタン": "aturdido", "アクティブ": "activo"}[x]
                     for x in re.findall(r"(スリープ|スタン|アクティブ)", m.group(2))], int(m.group(3)))),
        (r"(?:この効果|この【宣言】能力のコスト|これ)によって(.+?)が(?:(\d+)枚以上)?リムーブされた",
         lambda m: ("afectadas", filtro(m.group(1)), _n(m.group(2)))),
        (r"リムーブしたカードが(.+?)の", lambda m: ("afectadas", filtro(m.group(1)), 1)),
        (r"自分の現場にそれぞれカード名の異なる(.+?)が(\d+)枚以上いる",
         lambda m: ("distintos", filtro(m.group(1)), int(m.group(2)))),
        (r"自分の現場にいるすべてのキャラが(.+?)の", lambda m: ("todos_escena", filtro(m.group(1)))),
        (r"このキャラが(〚[^〛]*〛)の", lambda m: ("esta_filtro", filtro(m.group(1) + "の" + "キャラ"))),
        (r"自分のリムーブエリアに(.+?)が(?:合わせて)?(?:(\d+)枚以上)?ある",
         lambda m: ("en_descarte", m.group(1), _n(m.group(2)))),
        (r"相手の手札が(\d+)枚以上ある", lambda m: ("mano_rival", int(m.group(1)))),
        (r"(?:キャラを)?登場させた", lambda m: ("hecho",)),
        (r"重ねた", lambda m: ("hecho",)),
        (r"(〚[^〛]*〛)を登場させた", lambda m: ("hecho_nombre", filtro(m.group(1)) or {})),
        (r"レベル(\d+)以上のカードを手札に加えた", lambda m: ("hecho_nivel", int(m.group(1)))),
        (r"自分のキャラの能力によって登場した", lambda m: ("por_efecto",)),
        (r"自分の能力や効果によって登場した", lambda m: ("por_efecto",)),
        (r"(.+?)を登場させた", lambda m: ("ultima_filtro", filtro(m.group(1)))),
        (r"自分のパートナーエリアに(.+?)がある", lambda m: ("en_zona_companero", filtro(m.group(1)), 1)),
        (r"自分が勝った", lambda m: ("janken", True)),
        (r"(.+?)と入れ替わった", lambda m: ("reemplazada", filtro(m.group(1)))),
        (r"このキャラがAP(\d+)以上", lambda m: ("esta_ap_min", int(m.group(1)))),
        (r"このキャラにカードがセットされている", lambda m: ("debajo_esta_n", {"tipo": "carta"}, 1)),
        (r"自分の現場にいるキャラに裏向きでセットされているカードが合わせて(\d+)枚以上ある", lambda m: ("debajo_total", int(m.group(1)))),
        (r"自分か相手の現場に(.+?)がいる", lambda m: ("hay_en_escena_ambos", filtro(m.group(1)))),
        (r"自分の事件が((?:【.】)+)以外の色を持つ",
         lambda m: ("caso_otro_color", [COLORES_JA[c] for c in re.findall(r"【(.)】", m.group(1))])),
        (r"自分の事件が((?:〚(?:カード名)?［[^］]*］〛))で、手札から使用する", lambda m: ("caso_nombre", _nombres(m.group(1)))),
        (r"お互いの証拠が合わせて(\d+)つ以上", lambda m: ("pruebas_suma", int(m.group(1)))),
        (r"お互いの現場にキャラが合わせて(\d+)枚以上いる", lambda m: ("escena_total", int(m.group(1)))),
        (r"(?:公開した)?カードを手札に加えなかった", lambda m: ("no_hecho",)),
        (r"この【宣言】能力のコストによって(.+?)をリムーブした", lambda m: ("ultima_filtro", filtro(m.group(1)))),
        (r"この効果によって(?:相手が)?(.+?)をリムーブした", lambda m: ("afectadas", filtro(m.group(1)), 1)),
        (r"(イベント|キャラ|カード)がリムーブされた",
         lambda m: ("afectadas", {"tipo": {"イベント": "evento", "キャラ": "personaje"}.get(m.group(1), "carta")}, 1)),
        (r"この効果によってキャラが(\d+)枚登場した", lambda m: ("n_ultimas", int(m.group(1)))),
        (r"このターン中、自分の現場にキャラが登場していない", lambda m: ("sin_entradas",)),
        (r"このターン中、自分のキャラの【疾風】が発動していた", lambda m: ("rafaga_turno",)),
        (r"この効果によって(.+?)を公開した", lambda m: ("revelada", m.group(1))),
        (r"(.+?)をリムーブした", lambda m: ("ultima_filtro", filtro(m.group(1)))),
        (r"自分のリムーブエリアにある(.+?)が(\d+)枚以下", lambda m: ("en_descarte_max", filtro(m.group(1)), int(m.group(2)))),
        (r"自分の現場に(.+?)が合わせて(\d+)枚以上いる", lambda m: ("hay_en_escena", "propio", m.group(1), int(m.group(2)), False)),
        (r"このキャラに(.+?)が(\d+)枚以上セットされている", lambda m: ("debajo_esta_n", filtro(m.group(1)), int(m.group(2)))),
        (r"このキャラの下にカードが重なっている", lambda m: ("debajo_esta_n", {"tipo": "carta"}, 1)),
        (r"相手の現場に(.+?)がいない", lambda m: ("no_hay_rival", filtro(m.group(1)))),
        (r"(?:カードを)?(?:デッキの下に|手札に)?移した", lambda m: ("hecho",)),
        (r"(\d+)枚以上移した", lambda m: ("n_ultimas", int(m.group(1)))),
        (r"カードを手札に(\d+)枚加えた", lambda m: ("n_ultimas", int(m.group(1)))),
        (r"(.+?)を手札に加えた", lambda m: ("ultima_filtro", filtro(m.group(1)))),
        (r"この効果によって(.+?)をスリープさせた", lambda m: ("ultima_filtro", filtro(m.group(1)))),
        (r"このターン中にこのキャラがアクションしていた", lambda m: ("accion_hecha_esta",)),
        (r"自分の証拠に(.+?)が(\d+)枚以上ある", lambda m: ("en_pruebas", filtro(m.group(1)), int(m.group(2)))),
        (r"自分の現場にレベル(\d+)のそれぞれカード名の異なる(.+?)が(\d+)枚以上いる",
         lambda m: ("distintos", filtro(f"レベル{m.group(1)}の" + m.group(2)), int(m.group(3)))),
        (r"このターン中に相手の現場にいるキャラがこのキャラとのコンタクトによってリムーブされていて、このキャラが現場にいる",
         lambda m: ("gano_contacto",)),
        (r"そのキャラがレベル(\d+)以下", lambda m: ("objetivo_accion", {"tipo": "personaje", "nivel_max": int(m.group(1))})),
        (r"自分の現場((?:か|と)パートナーエリア)?に((?:〚(?:カード名)?［[^］]*］〛と?)+)がいる",
         lambda m: ("nombres_presentes", re.findall(r"［([^］]*)］", m.group(2)), bool(m.group(1)))),
        (r"(\d+)枚以上リムーブされた", lambda m: ("afectadas", {"tipo": "carta"}, int(m.group(1)))),
        (r"アクションで指定されていたのが(.+?)だった", lambda m: ("objetivo_accion", filtro(m.group(1)))),
        (r"自分が負けた", lambda m: ("janken", False)),
        (r"そのキャラが(スリープ|アクティブ|スタン)状態の",
         lambda m: ("ultima_estado", {"スリープ": "dormido", "スタン": "aturdido", "アクティブ": "activo"}[m.group(1)])),
        (r"レベル\d+以上のキャラの能力やレベル\d+以上のイベントの効果によって登場した", lambda m: ("por_efecto",)),
        (r"コンタクトによってリムーブされた", lambda m: ("por_contacto",)),
        (r"(.+?)が発見された", lambda m: ("descubierta", filtro(m.group(1)), 1)),
        (r"公開したカードが(.+?)の", lambda m: ("revelada", m.group(1))),
    ]
    for pat, fn in pats:
        m = re.fullmatch(pat, s)
        if m:
            c = fn(m)
            if c[0] in ("hay_en_escena", "no_hay_en_escena"):
                f = filtro(c[2])
                if f is None:
                    continue
                c = c[:2] + (f,) + c[3:]
            elif c[0] == "en_descarte":
                f = filtro(c[1])
                if f is None:
                    return None
                c = (c[0], f, c[2])
            if c[0] in ("afectadas", "distintos", "todos_escena", "esta_filtro", "descubierta",
                        "en_zona_companero", "file_arriba_rival", "ultima_filtro", "objetivo_accion",
                        "reemplazada", "debajo_esta_n", "no_hay_rival", "en_pruebas", "en_descarte_max",
                        "hay_en_escena_ambos") and c[1] is None:
                return None
            if c[0] == "revelada":
                f = filtro(c[1])
                if f is None:
                    return None
                c = ("revelada", f)
            return c
    return None


# ------------------------------------------------------------------ frases de efecto

def _frase(s: str) -> list[dict] | None:
    """Una frase (sin «。») → lista de pasos, o None si no se entiende."""
    s = s.strip()
    if not s:
        return []
    m = re.fullmatch(r"そうした場合、(.*)", s)
    if m:
        pasos = _frase(m.group(1))
        if pasos is None:
            return None
        for p in pasos:
            p.setdefault("si", []).append(("hecho",))
        return pasos
    m = re.fullmatch(r"(.+?)場合、(.*)", s)
    if m:
        cond = _condicion(m.group(1))
        if cond is not None:
            pasos = _frase(m.group(2))
            if pasos is None:
                return None
            for p in pasos:
                p.setdefault("si", []).append(cond)
            return pasos
    m = re.fullmatch(r"カードを手札に加え、(.+)", s)        # «(si) has añadido la carta, …»
    if m:
        pasos = _frase(m.group(1))
        if pasos is not None:
            return [dict(p, si=list(p.get("si", [])) + [("hecho",)]) for p in pasos]
    m = re.fullmatch(r"(.*?)レベルの合計が、?(\d+|リムーブしたカードのレベルの合計)以下になるように(.+)", s)
    if m:
        base = _frase(m.group(1) + m.group(3))
        if base and base[0].get("op") == "elegir":
            base[0]["suma_nivel"] = int(m.group(2)) if m.group(2).isdigit() else "ultimas"
            return base
    m = re.fullmatch(r"(自分の現場にいる.+?)と同じ数まで(相手の現場にいる.+?)を選び、(.+)", s)
    if m:
        (z1, l1), r1 = _zona(m.group(1))
        f1 = filtro(r1)
        base = _frase(m.group(2) + "を1枚まで選び、" + m.group(3))
        if f1 is not None and base and base[0].get("op") == "elegir":
            if f1.get("tipo") == "carta":
                f1["tipo"] = "personaje"
            base[0]["max_por"] = {"zona": (z1, l1), "filtro": f1}
            return base
    m = re.fullmatch(r"このターン中、(次に)?(.+?とき)、(.+)", s)      # disparo retardado
    if m:
        g = _disparo_generico(m.group(2) + "、")
        pasos = _frase(m.group(3))
        if g is not None and pasos:
            return [{"op": "retardado", "evento": g[0], "sujeto": g[1], "una_vez": bool(m.group(1)), "pasos": pasos}]
    # «<zona><filtro>1枚につき、<efecto>»: el efecto se multiplica por cuántas haya
    m = re.fullmatch(r"(.+?)(\d+)枚につき、(.+)", s)
    if m:
        (zona, lado), resto = _zona(m.group(1))
        f = filtro(resto)
        pasos = _frase(m.group(3))
        if f is not None and pasos:
            if f.get("tipo") == "carta" and zona == "escena":
                f["tipo"] = "personaje"
            return [{"op": "por_cada", "zona": (zona, lado), "filtro": f, "cada": int(m.group(2)), "pasos": pasos}]
    # opcional: «…してもよい» → pregunta sí/no y, si se acepta, el efecto
    if s.endswith("てもよい"):
        base = s[:-len("てもよい")]
        for viejo, nuevo in (("させ", "させる"), ("移し", "移す"), ("引い", "引く"), ("し", "する"),
                             ("え", "える"), ("け", "ける"), ("せ", "せる"), ("得", "得る")):
            if base.endswith(viejo):
                pasos = _frase(base[:-len(viejo)] + nuevo)
                if pasos:
                    return [{"op": "preguntar", "texto": s}] + [
                        dict(p, si=p.get("si", []) + [("hecho",)]) for p in pasos]
                return None
        return None
    for fn in _PATRONES:
        r = fn(s)
        if r is not None:
            return r
    return _compuesta(s)


# formas «…し、» → «…する» para partir frases con dos efectos seguidos
_ENLACES = (("させ", "させる"), ("移し", "移す"), ("引き", "引く"), ("置き", "置く"), ("戻し", "戻す"),
            ("加え", "加える"), ("与え", "与える"), ("見せ", "見せる"), ("得", "得る"), ("し", "する"))


def _compuesta(s: str, profundidad: int = 0):
    """«Aし、Bする» → pasos de A seguidos de los de B (si las dos partes se entienden)."""
    if profundidad > 3:
        return None
    for i, ch in enumerate(s):
        if ch != "、" or i == 0:
            continue
        izq, der = s[:i], s[i + 1:]
        for viejo, nuevo in _ENLACES:
            if izq.endswith(viejo):
                a = _frase(izq[:-len(viejo)] + nuevo)
                if a is None:
                    break
                b = _frase(der)
                if b is None:
                    break
                return a + b
    return None


def _p_simple(s: str):
    reglas = [
        (r"(?:自分は)?カードを(\d+)枚引く", lambda m: [{"op": "robar", "n": int(m.group(1))}]),
        (r"相手はカードを(\d+)枚引く", lambda m: [{"op": "robar", "n": int(m.group(1)), "quien": "rival"}]),
        (r"カードを(\d+)枚引き、手札を(\d+)枚リムーブする",
         lambda m: [{"op": "robar", "n": int(m.group(1))}, {"op": "descartar_mano", "n": int(m.group(2))}]),
        (r"(?:自分は)?手札を(\d+)枚リムーブする", lambda m: [{"op": "descartar_mano", "n": int(m.group(1))}]),
        (r"相手は手札を(\d+)枚ランダムにリムーブする",
         lambda m: [{"op": "descartar_azar", "n": int(m.group(1)), "quien": "rival"}]),
        (r"自分のリムーブエリアにあるすべてのカードをデッキの下に移す", lambda m: [{"op": "descarte_a_mazo"}]),
        (r"裏向きの証拠を(\d+)つ表向きにする", lambda m: [{"op": "voltear_pruebas", "n": int(m.group(1))}]),
        (r"自分のFILEエリアにあるカードを上から(\d+)枚リムーブする", lambda m: [{"op": "perder_file", "n": int(m.group(1))}]),
        (r"このターン中、相手は(【カットイン】|【変装】|【カットイン】と【変装】)を使用できない",
         lambda m: [{"op": "bloquear", "que": [x for x in ("irrupcion", "disfraz")
                                               if {"irrupcion": "カットイン", "disfraz": "変装"}[x] in m.group(1)]}]),
        (r"(相手|自分|自分か相手|自分と相手)の現場にいるすべての(.*?)キャラを(スリープさせる|リムーブする|スタンさせる|"
         r"デッキの下に移す|アクティブにする)",
         lambda m: _con_filtro((m.group(2) or "") + "キャラ", lambda f: [{
             "op": "todas", "lado": {"相手": "rival", "自分": "propio"}.get(m.group(1), "ambos"), "filtro": f,
             **_verbo(m.group(3))}])),
        (r"(相手|自分|自分か相手|自分と相手)の現場にいる(このキャラ以外の)?(.*?)のすべてのキャラを(.+)",
         lambda m: (lambda f, v: [{"op": "todas", "lado": {"相手": "rival", "自分": "propio"}.get(m.group(1), "ambos"),
                                   "filtro": dict(f, no_esta=bool(m.group(2))), **v}] if f and v else None)(
             filtro(m.group(3) + "のキャラ"), _verbo(m.group(4)))),
        (r"(?:この|その)キャラはこのコンタクトによって(?:は)?リムーブされない",
         lambda m: [{"op": "esta" if "この" in m.group(0)[:3] else "ultima", "accion": "marcar",
                     "marca": "no_retirable_contacto", "hasta": "contacto"}]),
        (r"相手はガードできる場合、必ずガードする", lambda m: [{"op": "guardia_obligada"}]),
        (r"自分の証拠を上から(\d+)つ見る", lambda m: [{"op": "ver_pruebas", "n": int(m.group(1))}]),
        (r"すべてのキャラを(スリープさせる|リムーブする|スタンさせる|デッキの下に移す)",
         lambda m: [{"op": "todas", "lado": "ambos", "filtro": {"tipo": "personaje"}, **_verbo(m.group(1))}]),
        (r"(?:自分の)?手札から(.+?)を(\d+)枚公開する",
         lambda m: _con_filtro(m.group(1), lambda f: [{"op": "revelar_mano", "filtro": f, "n": int(m.group(2))}])),
        (r"相手は手札を(\d+)枚リムーブする",
         lambda m: [{"op": "descartar_mano", "n": int(m.group(1)), "quien": "rival"}]),
        (r"手札から、?(.+?)を(\d+)枚リムーブする",
         lambda m: _con_filtro(m.group(1), lambda f: [{"op": "descartar_mano", "n": int(m.group(2)), "filtro": f}])),
        (r"(?:自分は)?証拠を(\d+)つ得る", lambda m: [{"op": "ganar_pruebas", "n": int(m.group(1))}]),
        (r"相手に証拠を(\d+)つ与える", lambda m: [{"op": "ganar_pruebas", "n": int(m.group(1)), "quien": "rival"}]),
        (r"自分のデッキのカードを上から(\d+)枚リムーブする", lambda m: [{"op": "moler", "n": int(m.group(1))}]),
        (r"相手のデッキのカードを上から(\d+)枚リムーブする",
         lambda m: [{"op": "moler", "n": int(m.group(1)), "quien": "rival"}]),
        (r"このキャラをスリープさせる", lambda m: [{"op": "esta", "accion": "dormir"}]),
        (r"このキャラをアクティブにする", lambda m: [{"op": "esta", "accion": "activar"}]),
        (r"このキャラを(?:現場から)?リムーブする", lambda m: [{"op": "esta", "accion": "retirar"}]),
        (r"自分の手札が(\d+)枚になるまでカードを引く", lambda m: [{"op": "robar_hasta", "n": int(m.group(1))}]),
        (r"すべてのキャラをスリープさせる", lambda m: [{"op": "todas", "accion": "dormir"}]),
        (r"自分のFILEエリアにあるカードを上から(\d+)枚手札に加える", lambda m: [{"op": "file_a_mano", "n": int(m.group(1))}]),
        (r"このキャラを(?:現場から)?デッキの下に移す", lambda m: [{"op": "esta", "accion": "fondo_mazo"}]),
        (r"このキャラはスリープ状態で登場する", lambda m: [{"op": "esta", "accion": "dormir"}]),
        (r"このキャラをスリープさせ、手札を(\d+)枚リムーブする",
         lambda m: [{"op": "esta", "accion": "dormir"}, {"op": "descartar_mano", "n": int(m.group(1))}]),
        (r"(?:ターン終了時まで)?このキャラを(AP|LP|レベル)([+-])(\d+)する",
         lambda m: [{"op": "esta", "accion": "mod", "campo": {"AP": "ap", "LP": "lp", "レベル": "nivel"}[m.group(1)],
                     "valor": int(m.group(3)) * (1 if m.group(2) == "+" else -1), "hasta": "turno"}]),
        (r"(?:ターン終了時まで)?このキャラは((?:〚[^〛]*〛)+)を持つ",
         lambda m: _con_claves(m.group(1), lambda cl: [{"op": "esta", "accion": "dar_claves", "claves": cl,
                                                         "hasta": "turno"}])),
        (r"ターン終了時までこのキャラを(AP)([+-])(\d+)し、((?:〚[^〛]*〛)+)を持つ",
         lambda m: _con_claves(m.group(4), lambda cl: [
             {"op": "esta", "accion": "mod", "campo": "ap",
              "valor": int(m.group(3)) * (1 if m.group(2) == "+" else -1), "hasta": "turno"},
             {"op": "esta", "accion": "dar_claves", "claves": cl, "hasta": "turno"}])),
        (r"自分のデッキのカードを上から(\d+)枚裏向きでこのキャラにセットする",
         lambda m: [{"op": "poner_debajo_esta", "n": int(m.group(1))}]),
        (r"(相手の)?ターン終了時までこのキャラは「相手の現場にいるキャラがアクションするとき、"
         r"このキャラを指定できる場合、必ず指定する。?」を持つ",
         lambda m: [{"op": "esta", "accion": "marcar", "marca": "provocar",
                     "hasta": "turno_rival" if m.group(1) else "turno"}]),
        (r"このカードを手札に加える", lambda m: [{"op": "esta", "accion": "a_mano"}]),
        (r"このカードをパートナーエリアに移す", lambda m: [{"op": "esta", "accion": "a_zona_companero"}]),
        (r"このカードを表向きのまま証拠として得る", lambda m: [{"op": "esta", "accion": "a_pruebas"}]),
        (r"相手はゲームに敗北する", lambda m: [{"op": "ganar"}]),
        (r"自分は?ゲームに勝利する", lambda m: [{"op": "ganar"}]),
        (r"デッキをシャッフルする", lambda m: [{"op": "barajar"}]),
        (r"相手は手札を公開する", lambda m: [{"op": "ver_mano_rival"}]),
        (r"このターン中、自分はネクストヒントできない", lambda m: [{"op": "sin_pista"}]),
        (r"このイベントを自分の現場にいる(.+?)(\d+)枚にセットする",
         lambda m: _con_filtro(m.group(1), lambda f: [{"op": "elegir", "zona": ("escena", "propio"), "filtro": f,
                                                       "max": int(m.group(2)), "min": int(m.group(2)),
                                                       "accion": "fijar_evento"}])),
        (r"自分のデッキのカードを下から(\d+)枚手札に加える", lambda m: [{"op": "robar_fondo", "n": int(m.group(1))}]),
        (r"自分のデッキのカードを上から(\d+)枚公開する", lambda m: [{"op": "revelar", "n": int(m.group(1))}]),
        (r"(スリープ状態で)?登場させる", lambda m: [{"op": "revelada_destino", "destino": "entrar",
                                                     "dormido": bool(m.group(1))}]),
        (r"公開したカードがそれ以外の場合、(スリープ状態で)?登場させる",
         lambda m: [{"op": "revelada_destino", "destino": "entrar", "otra": True, "dormido": bool(m.group(1))}]),
        (r"〚捜査\s*(\d+)〛する", lambda m: [{"op": "investigar", "n": int(m.group(1))}]),
        (r"相手はデッキのカードを上から(\d+)枚公開する", lambda m: [{"op": "revelar", "n": 1, "quien": "rival"}]),
        (r"そのカードをデッキの上か下に移す", lambda m: [{"op": "revelada_destino", "destino": "arriba_o_fondo"}]),
        (r"相手のFILEエリアにあるカードを上から(\d+)枚表向きにする", lambda m: [{"op": "ver_file_rival"}]),
        (r"このターン中、次に自分の現場に登場したキャラは【疾風】の条件を無視できる", lambda m: [{"op": "rafaga_libre"}]),
        (r"その【カットイン】の効果を無効にする", lambda m: [{"op": "anular_irrupcion"}]),
        (r"AP\+(\d+)", lambda m: [{"op": "ap_objetivo", "valor": int(m.group(1))}]),
        (r"相手とじゃんけんで勝敗を決める", lambda m: [{"op": "janken"}]),
        (r"この【宣言】能力のコストによってスタンさせたキャラに、((?:相手の)?ターン終了時まで「.+」を与える)",
         lambda m: [{"op": "ultima", **_verbo(m.group(1))}] if _verbo(m.group(1)) else None),
        (r"アクション終了時までそのキャラに「このキャラはコンタクトによってリムーブされない。」を与える",
         lambda m: [{"op": "ultima", "accion": "marcar", "marca": "no_retirable_contacto", "hasta": "contacto"}]),
        (r"裏向きでこのキャラにセットする", lambda m: [{"op": "revelada_destino", "destino": "debajo_esta"}]),
        (r"登場させたキャラをスリープさせる", lambda m: [{"op": "ultima", "accion": "dormir"}]),
        (r"登場させたキャラにターン終了時まで((?:〚[^〛]*〛)+)を与える",
         lambda m: [{"op": "ultima", "accion": "dar_claves", "claves": _claves(m.group(1)), "hasta": "turno"}]
         if _claves(m.group(1)) else None),
        (r"ターン終了時まで、自分のすべてのエリアにあるキャラは((?:〚特徴［[^］]*］〛)+)を持つ",
         lambda m: [{"op": "rasgo_global", "rasgos": re.findall(r"［([^］]*)］", m.group(1))}]),
        (r"このイベントをパートナーエリアに移す", lambda m: [{"op": "fijada_a_companero"}]),
        (r"(相手|自分)の現場にいる(.+?)すべてのキャラを(.+)",
         lambda m: (lambda f, v: [{"op": "todas", "lado": "rival" if m.group(1) == "相手" else "propio",
                                   "filtro": f, **v}] if f and v else None)(
             filtro(m.group(2) + "キャラ"), _verbo(m.group(3)))),
        (r"それを(デッキの1番下|リムーブエリア)に移す", lambda m: [{"op": "vista_destino",
                                                          "destino": "fondo" if "デッキ" in m.group(1) else "descarte"}]),
        (r"その中から(.+?)を(\d+)枚まで選び、相手はそれをリムーブする",
         lambda m: _con_filtro(m.group(1), lambda f: [{"op": "elegir", "zona": ("mano", "rival"), "filtro": f,
                                                       "max": int(m.group(2)), "min": 0, "accion": "descartar_ajeno"}])),
        (r"このイベントをそのキャラにセットする", lambda m: [{"op": "ultima", "accion": "fijar_evento"}]),
        (r"キャラにセットされているこのイベントをリムーブする", lambda m: [{"op": "retirar_esta_fijada"}]),
        (r"このキャラをそのキャラの下に重ねる", lambda m: [{"op": "esta_bajo_ultima"}]),
        (r"自分のデッキのカードを上から(\d+)枚裏向きでそのキャラにセットする",
         lambda m: [{"op": "ultima", "accion": "poner_debajo", "n": int(m.group(1)), "de": "propio"}]),
        (r"自分の現場にいる(.+?)を(\d+)枚まで選び、その【ヒラメキ】の効果を発動させる",
         lambda m: _con_filtro(m.group(1), lambda f: [
             {"op": "elegir", "zona": ("escena", "propio"), "filtro": dict(f, tipo="personaje"), "max": int(m.group(2)),
              "min": 0, "accion": "nada"}, {"op": "hirameki_ultimas"}])),
        (r"この効果によってリムーブしたカードの【現場リムーブ時】の効果を発動させる", lambda m: [{"op": "salida_ultimas"}]),
        (r"(?:このキャラは)?((?:〚特徴［[^］]*］〛と?|〚［[^］]*］〛と?)+)を失い、((?:〚特徴［[^］]*］〛)+)を持つ",
         lambda m: [{"op": "esta", "accion": "cambiar_rasgos", "quita": re.findall(r"［([^］]*)］", m.group(1)),
                     "pone": re.findall(r"［([^］]*)］", m.group(2))}]),
        (r"ターン終了時までこのキャラは(〚[^〛]*〛)を失い、((?:〚[^〛]*〛)+)を持つ",
         lambda m: [{"op": "esta", "accion": "dar_claves", "claves": _claves(m.group(2)), "hasta": "turno",
                     "quitar": list(_claves(m.group(1)))}] if _claves(m.group(2)) else None),
        (r"(スタン|スリープ)させる", lambda m: [{"op": "ultima", "accion": "aturdir" if m.group(1) == "スタン" else "dormir"}]),
        (r"(?:自分の)?FILEエリアにあるカードを上から(\d+)枚リムーブする", lambda m: [{"op": "perder_file", "n": int(m.group(1))}]),
        (r"デッキのカードを上から(\d+)枚リムーブする", lambda m: [{"op": "moler", "n": int(m.group(1))}]),
        (r"デッキのカードをすべてリムーブする", lambda m: [{"op": "moler", "n": 999}]),
        (r"自分の証拠をすべて表向きにする", lambda m: [{"op": "voltear_pruebas", "n": 999}]),
        (r"相手はゲームに敗北する", lambda m: [{"op": "ganar"}]),
        (r"ゲームに勝利する", lambda m: [{"op": "ganar"}]),
        (r"(自分|相手)のパートナーを(スリープさせる|アクティブにする|スタンさせる)",
         lambda m: [{"op": "companero", "quien": "rival" if m.group(1) == "相手" else "propio", **_verbo(m.group(2))}]),
        (r"ターン終了時まで((?:〚[^〛]*〛)+)を持つ",
         lambda m: [{"op": "esta", "accion": "dar_claves", "claves": _claves(m.group(1)), "hasta": "turno"}] if _claves(m.group(1)) else None),
        (r"((?:〚[^〛]*〛)+)を与える",
         lambda m: [{"op": "ultima", "accion": "dar_claves", "claves": _claves(m.group(1)), "hasta": "turno"}] if _claves(m.group(1)) else None),
        (r"登場させたキャラとこのキャラをアクティブにする",
         lambda m: [{"op": "ultima", "accion": "activar"}, {"op": "esta", "accion": "activar"}]),
        (r"手札からこのキャラを(スリープ状態で)?登場させる", lambda m: [{"op": "esta", "accion": "entrar", "dormido": bool(m.group(1))}]),
        (r"このキャラをリムーブエリアから(スリープ状態で)?登場させ(?:てカードを(\d+)枚引く)?",
         lambda m: [{"op": "esta", "accion": "entrar", "dormido": bool(m.group(1))}]
                   + ([{"op": "robar", "n": int(m.group(2))}] if m.group(2) else [])),
        (r"アクション終了時まで相手は【カットイン】を使用できない", lambda m: [{"op": "bloquear", "que": ["irrupcion"], "hasta": "accion"}]),
        (r"このターン中、自分はイベントを使用できない", lambda m: [{"op": "bloquear_propio", "que": "evento"}]),
        (r"指定したキャラをターン終了時までレベル-(\d+)する",
         lambda m: [{"op": "objetivo_accion", "accion": "mod", "campo": "nivel", "valor": -int(m.group(1)), "hasta": "turno"}]),
        (r"相手の現場にいるキャラを(\d+)枚まで選び、自分の現場にいるこのキャラ以外の(.*?)キャラ1枚とのコンタクトを発生させる",
         lambda m: _con_filtro(m.group(2) + "キャラ", lambda f: [
             {"op": "elegir", "zona": ("escena", "rival"), "filtro": {"tipo": "personaje"}, "max": int(m.group(1)),
              "min": 0, "accion": "nada"},
             {"op": "elegir", "zona": ("escena", "propio"), "filtro": dict(f, tipo="personaje", no_esta=True),
              "max": 1, "min": 1, "accion": "contacto_previo", "si": [("hecho",)]}])),
        (r"このキャラが現場にいるかぎり、選んだキャラはオートフェイズにアクティブにならない",
         lambda m: [{"op": "ultimas", "accion": "marcar", "marca": "no_reactivar", "hasta": "mientras"}]),
        (r"自分のデッキのカードを上から(?:リムーブしたキャラ|そのカード)のレベルと同じ枚数リムーブする",
         lambda m: [{"op": "moler_nivel"}]),
        (r"手札から、引いた枚数と同じ数のカードをシャッフルしてデッキの下に移す", lambda m: [{"op": "devolver_robadas"}]),
        (r"手札から(.+?)を好きな枚数リムーブし、リムーブした枚数と同じ枚数のカードを引く",
         lambda m: _con_filtro(m.group(1), lambda f: [
             {"op": "elegir", "zona": ("mano", "propio"), "filtro": f, "max": 99, "min": 0, "accion": "retirar"},
             {"op": "robar_ultimas"}])),
        (r"(?:リムーブした|移した)枚数と同じ(?:数|枚数)のカードを引く", lambda m: [{"op": "robar_ultimas"}]),
        (r"この効果によって表向きにした枚数と同じ数まで相手の裏向きの証拠を選び、表向きにする",
         lambda m: [{"op": "voltear_pruebas", "quien": "rival", "n_ctx": True}]),
        (r"(?:自分の)?手札が(\d+)枚になるまで手札をリムーブする", lambda m: [{"op": "descartar_hasta", "n": int(m.group(1))}]),
        (r"手札をすべてリムーブする", lambda m: [{"op": "descartar_hasta", "n": 0}]),
        (r"自分と相手はリムーブエリアにあるすべてのカードをデッキの下に移す",
         lambda m: [{"op": "descarte_a_mazo"}, {"op": "descarte_a_mazo", "quien": "rival"}]),
        (r"「?自分のリムーブエリアにあるすべてのカードをデッキの下に移す", lambda m: [{"op": "descarte_a_mazo"}]),
        (r"そのキャラがスリープ状態の場合、スタンさせる",
         lambda m: [{"op": "ultima", "accion": "aturdir", "si": [("ultima_estado", "dormido")]}]),
        (r"そのキャラがアクティブ状態の場合、スリープさせる",
         lambda m: [{"op": "ultima", "accion": "dormir", "si": [("ultima_estado", "activo")]}]),
        (r"リムーブしたカードのレベル1につき、AP\+(\d+)",
         lambda m: [{"op": "ap_objetivo", "valor": int(m.group(1)), "por_nivel": True}]),
        (r"(?:この効果|この【宣言】能力のコスト)によって【ヒラメキ】を持つ(.+?)が表向きになった場合、その【ヒラメキ】の効果を発動させる",
         lambda m: _con_filtro(m.group(1), lambda f: [{"op": "activar_hirameki", "filtro": f, "max": None}])),
        (r"この【宣言】能力のコストによって表向きになった【ヒラメキ】を持つ(.+?)を(\d+)枚まで選び、その【ヒラメキ】の効果を発動させる",
         lambda m: _con_filtro(m.group(1), lambda f: [{"op": "activar_hirameki", "filtro": f, "max": int(m.group(2))}])),
        (r"アクション終了時まで相手の【ヒラメキ】は発動しない", lambda m: [{"op": "bloquear", "que": ["inspiracion"]}]),
        (r"自分のデッキのカードを上から(\d+)枚までリムーブする", lambda m: [{"op": "moler_hasta", "n": int(m.group(1))}]),
        (r"自分のデッキのカードを下から(\d+)枚公開する", lambda m: [{"op": "revelar", "n": 1, "fondo": True}]),
        (r"自分のデッキのカードを上から(\d+)枚見て、好きな順番でデッキの上か下に移す",
         lambda m: [{"op": "mirar_ordenar", "n": int(m.group(1))}]),
        (r"手札からカードを(\d+)枚まで好きな順番でデッキの下に移し、デッキをシャッフルする",
         lambda m: [{"op": "elegir", "zona": ("mano", "propio"), "filtro": {"tipo": "carta"}, "max": int(m.group(1)),
                     "min": 0, "accion": "fondo_mazo"}, {"op": "barajar"}]),
        (r"移した枚数と同じ数のカードを引く", lambda m: [{"op": "robar_ultimas"}]),
        (r"この推理によって自分は証拠を得ない", lambda m: [{"op": "anular_prueba_deduccion"}]),
        (r"代わりにAP\+(\d+)", lambda m: [{"op": "irrupcion_alt", "ap": int(m.group(1))}]),
        (r"このキャラ以外のすべてのキャラを(リムーブする|スリープさせる|スタンさせる|デッキの下に移す)",
         lambda m: [{"op": "todas", "lado": "ambos", "filtro": {"tipo": "personaje", "no_esta": True},
                     **_verbo(m.group(1))}]),
        (r"自分の証拠を上から(\d+)つリムーブする", lambda m: [{"op": "perder_pruebas", "n": int(m.group(1))}]),
        (r"相手の証拠を上から(\d+)つリムーブする",
         lambda m: [{"op": "perder_pruebas", "n": int(m.group(1)), "quien": "rival"}]),
        (r"自分の現場にいるキャラを(\d+)枚まで選び、このキャラの下に重なっているカードを(\d+)枚までそのキャラの下に重ねる",
         lambda m: [{"op": "elegir", "zona": ("escena", "propio"), "filtro": {"tipo": "personaje", "no_esta": True},
                     "max": int(m.group(1)), "min": 0, "accion": "nada"},
                    {"op": "pasar_debajo", "max": int(m.group(2)), "si": [("hecho",)]}]),
        (r"その中から1枚を登場させ、残りをスリープ状態で登場させる", lambda m: [{"op": "entrar_ultimas"}]),
        (r"相手の証拠を上から(\d+)つ表向きにする",
         lambda m: [{"op": "voltear_pruebas", "n": int(m.group(1)), "quien": "rival"}]),
        (r"このキャラを表向きのまま証拠として得る", lambda m: [{"op": "esta", "accion": "a_pruebas"}]),
        (r"このキャラにセットされている(?:裏向きの)?カードを(\d+)枚リムーブする",
         lambda m: [{"op": "quitar_debajo_esta", "n": int(m.group(1))}]),
        (r"コンタクト中のすべてのキャラを(リムーブする|スリープさせる|スタンさせる)",
         lambda m: [{"op": "todas", "lado": "ambos", "filtro": {"tipo": "personaje", "en_accion": True},
                     **_verbo(m.group(1))}]),
        (r"相手はこのアクションによって証拠を得られない", lambda m: [{"op": "anular_prueba_accion"}]),
        (r"(キャラの)?カード名を1つ指定する",
         lambda m: [{"op": "declarar_nombre", "clase": "personaje" if m.group(1) else "nombre"}]),
        (r"〚特徴〛を1つ指定する", lambda m: [{"op": "declarar_nombre", "clase": "rasgo"}]),
        (r"((?:〚(?:カード名)?［[^］]*］〛か?)+)から1つ指定する",
         lambda m: [{"op": "declarar_nombre", "clase": "lista", "lista": _nombres(m.group(1))}]),
        (r"相手のFILEエリアにあるカードを上から(\d+)枚リムーブし、相手はデッキのカードを上から(\d+)枚"
         r"裏向きのままFILEエリアの上に置く",
         lambda m: [{"op": "file_rival_cambio", "n": int(m.group(1)), "m": int(m.group(2))}]),
        (r"自分の証拠を上から(\d+)つ手札に加える", lambda m: [{"op": "pruebas_a_mano", "n": int(m.group(1))}]),
        (r"手札からカードを(\d+)枚裏向きで証拠として得る", lambda m: [{"op": "mano_a_pruebas", "n": int(m.group(1))}]),
        (r"公開したカードがそれ以外の場合、(デッキの下に移す|手札に加える|リムーブする)",
         lambda m: [{"op": "revelada_destino", "destino": {"デッキの下に移す": "fondo", "手札に加える": "mano",
                                                           "リムーブする": "descarte"}[m.group(1)], "otra": True}]),
        (r"(?:それを)?手札に加える", lambda m: [{"op": "revelada_destino", "destino": "mano"}]),
    ]
    for pat, fn in reglas:
        m = re.fullmatch(pat, s)
        if m:
            return fn(m)
    return None


def _con_filtro(texto, fn):
    f = filtro(texto)
    return None if f is None else fn(f)


def _con_claves(texto, fn):
    cl = _claves(texto)
    return fn(cl) if cl else None


def _p_elegir_doble(s: str):
    """«AをN枚までと、BをN枚まで選び、<verbo>» → dos elecciones con el mismo verbo."""
    m = re.fullmatch(r"(.+?)を(\d+)枚まで(?:と|、)、?(.+?)を(\d+)枚まで選び、(.+)", s)
    if not m:
        return None
    a = _p_elegir(f"{m.group(1)}を{m.group(2)}枚まで選び、{m.group(5)}")
    b = _p_elegir(f"{m.group(3)}を{m.group(4)}枚まで選び、{m.group(5)}")
    return (a + b) if a and b else None


def _p_alternativa(s: str):
    """«Aするか、Bする» (a nivel de frase): el jugador elige una de las dos."""
    for i in range(len(s)):
        if s.startswith("か、", i) and i > 0:
            a, b = _frase(s[:i]), _frase(s[i + 2:])
            if a and b:
                return [{"op": "modo", "n": 1, "opciones": [{"texto": s[:i], "pasos": a},
                                                            {"texto": s[i + 2:], "pasos": b}]}]
    return None


def _p_elegir(s: str):
    """«<zona><filtro>をN枚(まで)選び、<verbo>»."""
    m = re.fullmatch(r"(.+?)を(\d+|好きな数)(?:枚|つ)?(まで)?選(?:び、(.+)|ぶ)", s)
    forzado = False
    if not m:
        # «自分の現場にいるレベル5以下のキャラを1枚リムーブする» (sin «選び»: elige exactamente N)
        m = re.fullmatch(r"(.+?)を(?:合わせて)?(\d+)(?:枚|つ)(まで)?(.+)", s)
        if not m or not m.group(1).startswith(tuple(p for p, _ in _ZONAS if not p.startswith("手札"))):
            return None
        forzado = True
    (zona, lado), resto = _zona(m.group(1))
    n = 99 if m.group(2) == "好きな数" else int(m.group(2))
    verbo = m.group(4) if m.group(4) is not None else "選ぶ"
    if verbo == "選ぶ":
        v0 = {"accion": "nada"}
    else:
        v0 = None
    if zona == "debajo" and resto in ("カード", ""):
        resto = "カード"
    if zona.startswith("pruebas"):
        f = {"tipo": "carta"} if resto == "" else filtro(resto)
    else:
        f = filtro(resto)
    if f is None:
        return None
    extra = []
    # «…選び、自分のデッキのカードを上からN枚裏向きでセットし、ターン終了時までAP+Nする»
    mm = re.fullmatch(r"(自分のデッキのカードを上から\d+枚裏向きでセット)し、(.+)", verbo)
    if mm:
        v1, v2 = _verbo(mm.group(1) + "する"), _verbo(mm.group(2))
        if v1 is None or v2 is None:
            return None
        v = v1
        extra = [v2]
    else:
        v = v0 or _verbo(verbo)
        if v is None:
            varios = _verbo_multiple(verbo)
            if varios:
                v, extra = varios[0], varios[1:]
    mm = re.fullmatch(r"(自分の現場にいる.+?)(\d+)枚(?:の下に重ねる|にセットする)", verbo)
    if mm and v is None:
        (z2, l2), r2 = _zona(mm.group(1))
        f2 = filtro(r2)
        if f2 is not None:
            if f2.get("tipo") == "carta":
                f2["tipo"] = "personaje"
            return [{"op": "elegir", "zona": (zona, lado), "filtro": f, "max": n,
                     "min": 0 if m.group(3) else n, "accion": "nada"},
                    {"op": "elegir", "zona": (z2, l2), "filtro": f2, "max": int(mm.group(2)),
                     "min": int(mm.group(2)), "accion": "recibir_ultimas", "si": [("hecho",)]}]
    if v is None:
        return None
    if f.get("tipo") == "carta" and zona == "escena":
        f["tipo"] = "personaje"
    paso = {"op": "elegir", "zona": (zona, lado), "filtro": f, "max": n,
            "min": 0 if (m.group(3) or m.group(2) == "好きな数") else n, **v}
    if extra:
        paso["despues"] = extra
    return [paso]


def _p_mano(s: str):
    """«手札から<filtro>をN枚(まで)登場させる/使用する»."""
    m = re.fullmatch(r"(?:自分の)?手札から(.+?)を(\d+)枚(まで)?(登場させる|スリープ状態で登場させる|使用する|パートナーエリアに移す)", s)
    if not m:
        return None
    f = filtro(m.group(1))
    if f is None:
        return None
    acc = {"登場させる": "entrar", "スリープ状態で登場させる": "entrar", "使用する": "usar",
           "パートナーエリアに移す": "a_companero"}[m.group(4)]
    p = {"op": "elegir", "zona": ("mano", "propio"), "filtro": f, "max": int(m.group(2)),
         "min": 0 if m.group(3) else int(m.group(2)), "accion": acc}
    if "スリープ" in m.group(4):
        p["dormido"] = True
    return [p]


def _p_mirar(s: str):
    """«自分のデッキのカードを上からN枚見る» y lo que se hace con ellas."""
    m = re.fullmatch(r"自分のデッキのカードを上から(\d+)枚見る", s)
    if m:
        return [{"op": "mirar", "n": int(m.group(1))}]
    m = re.fullmatch(r"その中から(.+?)を(\d+)枚(まで)?(?:公開して)?手札に加え、残りを(好きな順番でデッキの下に移す|"
                     r"リムーブエリアに移す|デッキの下に移す)", s)
    if m:
        f = filtro(m.group(1))
        if f is None:
            return None
        return [{"op": "tomar_vistas", "filtro": f, "max": int(m.group(2)), "min": 0 if m.group(3) else 1,
                 "resto": "descarte" if "リムーブ" in m.group(4) else "fondo"}]
    m = re.fullmatch(r"その中から(.+?)を(\d+)枚(まで)?(?:公開して)?(手札に加える|登場させる|スリープ状態で登場させる)", s)
    if m:
        f = filtro(m.group(1))
        if f is None:
            return None
        acc = "mano" if "手札" in m.group(4) else "entrar"
        return [{"op": "tomar_vistas", "filtro": f, "max": int(m.group(2)), "min": 0 if m.group(3) else 1,
                 "resto": None, "destino": acc, "dormido": "スリープ" in m.group(4)}]
    m = re.fullmatch(r"残りを(好きな順番でデッキの下に移す|リムーブエリアに移す|デッキの下に移す|"
                     r"シャッフルしてデッキの下に移す|好きな順番でデッキの上に戻す|デッキの上に戻す)", s)
    if m:
        destino = {"リムーブエリアに移す": "descarte"}.get(m.group(1), "arriba" if "上" in m.group(1) else "fondo")
        return [{"op": "resto_vistas", "destino": destino}]
    m = re.fullmatch(r"自分のデッキのカードを上から(.+?)が出るまで1枚ずつ公開し、それを(手札に加える|登場させる)", s)
    if m:
        f = filtro(m.group(1))
        if f is None:
            return None
        return [{"op": "revelar_hasta", "filtro": f, "destino": "mano" if "手札" in m.group(2) else "escena"}]
    if s == "残りの公開したカードをデッキの下に移し、デッキをシャッフルする":
        return [{"op": "fin_revelar"}]
    return None


_PATRONES = [_p_simple, _p_elegir, _p_mano, _p_mirar, lambda s: _p_contacto(s), lambda s: _p_esta(s),
             _p_elegir_doble, _p_alternativa]


def frases(texto: str) -> list[str]:
    """Parte en frases por «。», sin cortar lo que va entre «」»."""
    out, actual, nivel = [], "", 0
    for ch in texto:
        nivel += (ch == "「") - (ch == "」")
        if ch == "。" and nivel <= 0:
            if actual.strip():
                out.append(actual.strip())
            actual = ""
        else:
            actual += ch
    if actual.strip():
        out.append(actual.strip())
    return out


def _efecto(texto: str) -> list[dict]:
    """Texto de efecto completo → pasos (lo no entendido, como paso manual)."""
    pasos: list[dict] = []
    m = re.search(r"(?:^|。)([^。]+?)場合、以下を順に行う。((?:「[^」]+」)+)$", texto)
    if m and _condicion(m.group(1)) is not None:
        pasos_q = [x for q in re.findall(r"「([^」]+)」", m.group(2)) for x in _efecto(q)]
        antes = texto[:m.start(1)]
        return (_efecto(antes) if antes.strip("。") else []) + [
            {"op": "sustituir", "cond": _condicion(m.group(1)), "entonces": pasos_q, "sino": []}]
    m = re.search(r"〚捜査X〛する。Xは(.+?)の数に等しい。?", texto)
    if m:
        (zona, lado), resto = _zona(m.group(1))
        f = filtro(resto)
        if f is not None:
            if f.get("tipo") == "carta" and zona == "escena":
                f["tipo"] = "personaje"
            return [{"op": "investigar_x", "zona": (zona, lado), "filtro": f}] + _efecto(texto[m.end():])
    i = texto.find("以下から")
    if i > 0 and re.match(r"以下から\d+つ選んで行う", texto[i:]):
        previo = texto[:i].rstrip("、")
        if previo.endswith("場合"):
            cabeza, _, cola = previo.rpartition("。")
            cond = _condicion(cola[:-2])
            resto = _efecto(texto[i:])
            if cond is not None and resto and resto[-1].get("op") == "modo":
                resto[-1]["si"] = resto[-1].get("si", []) + [cond]
                return (_efecto(cabeza + "。") if cabeza else []) + resto
        for viejo, nuevo in _ENLACES:
            if previo.endswith(viejo):
                previo = previo[:-len(viejo)] + nuevo
                break
        return _efecto(previo) + _efecto(texto[i:])
    m = re.match(r"以下から(?:(\d+)つまで|、自分の現場にいるキャラが持つ色の数まで)選んで行う。?(.*)", texto, re.S)
    if m:
        ramas = [r.strip() for r in re.split(r"・", re.sub(r"[(（]上から順に行う[)）]", "", m.group(2))) if r.strip()]
        opciones = [{"texto": r, "pasos": _efecto(r)} for r in ramas]
        return [{"op": "modo_varios", "n": int(m.group(1)) if m.group(1) else "colores", "opciones": opciones}]
    m = re.match(r"以下から(\d+)つ選んで行う。?(?:(.+?)場合、代わりに(?:\d+)つとも行う。?)?(.*)", texto, re.S)
    if m:
        ramas = [r.strip() for r in re.split(r"・", re.sub(r"[(（]上から順に行う[)）]", "", m.group(3))) if r.strip()]
        opciones = []
        for r in ramas:
            mf = re.match(r"【FILE(\d+)】", r)
            sub = _efecto(r[mf.end():] if mf else r)
            if mf:
                sub = [{"op": "sustituir", "cond": ("file", int(mf.group(1))), "entonces": sub, "sino": []}]
            opciones.append({"texto": r, "pasos": sub})
        paso = {"op": "modo", "n": int(m.group(1)), "opciones": opciones}
        if m.group(2):
            g2 = m.group(2)
            if g2.endswith("てもよい。そうした"):          # «Xしてもよい。そうした場合、代わりに3つとも行う»
                previo = _frase(g2[:-len("。そうした")])
                if previo:
                    paso["todas_si"] = ("hecho",)
                    return previo + [paso]
                return [{"op": "manual", "texto": texto}]
            cond = _condicion(g2)
            if cond is None:
                return [{"op": "manual", "texto": texto}]
            paso["todas_si"] = cond          # «…場合、代わりに2つとも行う»
        return [paso]
    grupos: list[list[dict]] = []
    for frase in frases(texto):
        sust = _sustitucion(frase.strip().rstrip("。"), grupos[-1] if grupos else None)
        if sust is not None:
            grupos[-1] = sust
            continue
        r = _frase(frase)
        grupos.append([{"op": "manual", "texto": frase.strip() + "。"}] if r is None else r)
    for g in grupos:
        pasos += g
    return pasos


def _sustitucion(s: str, previo: list[dict] | None) -> list[dict] | None:
    """«<cond>場合、代わりに<Y>»: si se cumple, Y sustituye al efecto de la frase anterior."""
    if not previo or any(p.get("op") == "manual" for p in previo):
        return None
    m = re.fullmatch(r"(.+?)場合、代わりに(.+)", s)
    if not m:
        return None
    cond = _condicion(m.group(1))
    if cond is None:
        return None
    y = m.group(2)
    if y.startswith("そのキャラを") and len(previo) == 1 and previo[0].get("op") == "elegir":
        # «…選び、スタンさせる。…場合、代わりにそのキャラをリムーブする»: cambia solo el verbo
        v = _verbo(y[len("そのキャラを"):])
        if v is None:
            return None
        base = dict(previo[0])
        normal = {k: base[k] for k in base if k not in ("op", "zona", "filtro", "max", "min", "si")}
        base = {k: base[k] for k in ("op", "zona", "filtro", "max", "min") if k in base}
        base["accion"] = "nada"
        return [base, {"op": "sustituir", "cond": cond, "entonces": [{"op": "ultimas", **v}],
                       "sino": [{"op": "ultimas", **normal}]}]
    pasos_y = _frase(y)
    if not pasos_y:
        return None
    return [{"op": "sustituir", "cond": cond, "entonces": pasos_y, "sino": previo}]


def _bloques(texto: str) -> list[str]:
    """«〚A〛〚B〚C〛〛» → ["A", "B〚C〛"] (respeta los 〚〛 anidados)."""
    out, nivel, actual = [], 0, ""
    for ch in texto:
        if ch == "〚":
            nivel += 1
            if nivel == 1:
                actual = ""
                continue
        elif ch == "〛":
            nivel -= 1
            if nivel == 0:
                out.append(actual)
                continue
        if nivel >= 1:
            actual += ch
    return out


def _coste(texto: str) -> list[dict]:
    """Coste de un 【宣言】 (texto entre 〚〛 antes de «：»)."""
    pasos = []
    for parte in _bloques(texto) or ([texto] if texto else []):
        parte = parte.strip()
        if not parte:
            continue
        reglas = [
            (r"手札を(\d+)枚リムーブする", lambda m: {"op": "descartar_mano", "n": int(m.group(1))}),
            (r"手札から、?(.+?)を(\d+)枚リムーブする",
             lambda m: (lambda f: f and {"op": "descartar_mano", "n": int(m.group(2)), "filtro": f})(filtro(m.group(1)))),
            (r"デッキのカードを上から(\d+)枚リムーブする", lambda m: {"op": "moler", "n": int(m.group(1)), "exacto": True}),
            (r"このキャラか、(.+?の)キャラを(\d+)枚デッキの下に移す",
             lambda m: (lambda f: f and {"op": "elegir", "zona": ("escena", "propio"),
                                         "filtro": {"o": [{"tipo": "personaje", "solo_fuente": True},
                                                          dict(f, tipo="personaje")], "tipo": "personaje"},
                                         "min": int(m.group(2)), "max": int(m.group(2)), "accion": "fondo_mazo"})(
                 filtro(m.group(1) + "キャラ"))),
            (r"リムーブエリアにある(.+?)を(\d+)枚デッキの下に移す",
             lambda m: (lambda f: f and {"op": "elegir", "zona": ("descarte", "propio"), "filtro": f,
                                         "min": int(m.group(2)), "max": int(m.group(2)),
                                         "accion": "fondo_mazo"})(filtro(m.group(1)))),
            (r"このキャラか、(このキャラと同じ特徴を持つ|.+?の)キャラを(\d+)枚スリープさせる",
             lambda m: (lambda f: f and {"op": "elegir", "zona": ("escena", "propio"),
                                         "filtro": {"o": [{"tipo": "personaje", "solo_fuente": True, "estado": "activo"},
                                                          dict(f, tipo="personaje", estado="activo")],
                                                    "tipo": "personaje"},
                                         "min": int(m.group(2)), "max": int(m.group(2)), "accion": "dormir"})(
                 {"mismo_rasgo": True} if m.group(1).startswith("このキャラと") else filtro(m.group(1) + "キャラ"))),
            (r"((?:レベル\d+以上の|アクティブ状態の)?.+?)を(\d+)枚(スリープ|スタン)させる",
             lambda m: (lambda f: f and {"op": "elegir", "zona": ("escena", "propio"),
                                         "filtro": dict(f, tipo="personaje", estado=f.get("estado", "activo")),
                                         "min": int(m.group(2)), "max": int(m.group(2)),
                                         "accion": "dormir" if m.group(3) == "スリープ" else "aturdir"})(filtro(m.group(1)))),
            (r"このキャラ以外のキャラを(\d+)枚リムーブエリアに移す",
             lambda m: {"op": "elegir", "zona": ("escena", "propio"), "filtro": {"tipo": "personaje", "no_esta": True},
                        "min": int(m.group(1)), "max": int(m.group(1)), "accion": "retirar"}),
            (r"手札から(.+?)を好きな枚数公開する",
             lambda m: (lambda f: f and {"op": "elegir", "zona": ("mano", "propio"), "filtro": f, "min": 0, "max": 99,
                                         "accion": "revelar"})(filtro(m.group(1)))),
            (r"リムーブエリアに移す", lambda m: {"op": "esta", "accion": "retirar"}),
            (r"パートナーエリアに移す", lambda m: {"op": "esta", "accion": "a_companero"}),
            (r"ターン終了時までLP-(\d+)する",
             lambda m: {"op": "esta", "accion": "mod", "campo": "lp", "valor": -int(m.group(1)), "hasta": "turno"}),
            (r"リムーブエリアにある(.+?)を(\d+)枚好きな順番でデッキの下に移す",
             lambda m: (lambda f: f and {"op": "elegir", "zona": ("descarte", "propio"), "filtro": f,
                                         "min": int(m.group(2)), "max": int(m.group(2)),
                                         "accion": "fondo_mazo"})(filtro(m.group(1)))),
            (r"(?:自分の)?現場にいる(.+?)をリムーブする",
             lambda m: (lambda f: f and {"op": "elegir", "zona": ("escena", "propio"),
                                         "filtro": dict(f, tipo="personaje"), "min": 1, "max": 1,
                                         "accion": "retirar"})(filtro(m.group(1)))),
            (r"裏向きの証拠を(\d+)つ表向きにする", lambda m: {"op": "voltear_pruebas", "n": int(m.group(1))}),
            (r"裏向きの証拠を(\d+)つ以上表向きにする",
             lambda m: {"op": "voltear_pruebas", "n": int(m.group(1)), "o_mas": True}),
            (r"デッキの下に移す", lambda m: {"op": "esta", "accion": "fondo_mazo"}),
            (r"リムーブエリアに移す", lambda m: {"op": "esta", "accion": "retirar"}),
            (r"このキャラ以外の(.*?)キャラを(\d+)枚スリープさせる",
             lambda m: (lambda f: f and {"op": "elegir", "zona": ("escena", "propio"),
                                         "filtro": dict(f, no_esta=True, estado="activo"), "min": int(m.group(2)),
                                         "max": int(m.group(2)), "accion": "dormir"})(
                 filtro((m.group(1) or "") + "キャラ") if m.group(1) else {"tipo": "personaje"})),
            (r"(?:自分の)?現場にいる(.*?)キャラを(\d+)枚(リムーブする|デッキの下に移す)",
             lambda m: (lambda f: f and {"op": "elegir", "zona": ("escena", "propio"), "filtro": f,
                                         "min": int(m.group(2)), "max": int(m.group(2)),
                                         "accion": "retirar" if "リムーブ" in m.group(3) else "fondo_mazo"})(
                 filtro((m.group(1) or "") + "キャラ") if m.group(1) else {"tipo": "personaje"})),
            (r"(?:自分の)?リムーブエリアにある(.*?)を(\d+)枚デッキの下に移す",
             lambda m: (lambda f: f and {"op": "elegir", "zona": ("descarte", "propio"), "filtro": f,
                                         "min": int(m.group(2)), "max": int(m.group(2)), "accion": "fondo_mazo"})(
                 filtro(m.group(1)))),
            (r"証拠を事件レベルの数だけリムーブする", lambda m: {"op": "perder_pruebas_nivel"}),
            (r"(?:自分の)?FILEエリアにあるカードを上から(\d+)枚リムーブする",
             lambda m: {"op": "perder_file", "n": int(m.group(1))}),
            (r"このキャラに裏向きでセットされているカードを(\d+)枚リムーブする",
             lambda m: {"op": "quitar_debajo_esta", "n": int(m.group(1))}),
        ]
        for pat, fn in reglas:
            m = re.fullmatch(pat, parte.translate(_ANCHO))
            if m:
                r = fn(m)
                if r:
                    pasos.append(r)
                    break
        else:
            r = _frase(parte.translate(_ANCHO))      # el coste también puede ser un efecto normal
            if r and all(p.get("op") != "manual" for p in r):
                for p in r:
                    if p.get("op") == "elegir":
                        p["min"] = p["max"]          # un coste se paga entero
                pasos += r
                continue
            partido = _coste_partido(parte)
            pasos += partido if partido else [{"op": "manual", "texto": parte}]
    return pasos


def _coste_partido(parte: str) -> list | None:
    """«Aさせ、B» / «Aし、B» / «A移し、B» → coste A + coste B."""
    m = re.fullmatch(r"手札から(.+?)を(\d+)枚公開し、自分の現場にいる(.+?)(\d+)枚の下に重ねる", parte)
    if m and filtro(m.group(1)) is not None and filtro(m.group(3)) is not None:
        f2 = filtro(m.group(3))
        f2["tipo"] = "personaje"
        return [{"op": "elegir", "zona": ("mano", "propio"), "filtro": filtro(m.group(1)), "min": int(m.group(2)),
                 "max": int(m.group(2)), "accion": "nada"},
                {"op": "elegir", "zona": ("escena", "propio"), "filtro": f2, "min": int(m.group(4)),
                 "max": int(m.group(4)), "accion": "recibir_ultimas"}]
    for i, ch in enumerate(parte):
        if ch != "、" or i == 0:
            continue
        izq, der = parte[:i], parte[i + 1:]
        for viejo, nuevo in (("させ", "させる"), ("移し", "移す"), ("し", "する")):
            if izq.endswith(viejo):
                a = _coste(izq[:-len(viejo)] + nuevo)
                b = _coste(der)
                if all(p.get("op") != "manual" for p in a + b):
                    return a + b
                break
    return None


# ------------------------------------------------------------------ línea completa

_DISPAROS = [
    (r"このキャラが推理かアクションしたとき、", EV_DEDUCE_O_ACCION),
    (r"このキャラが推理したとき、", EV_DEDUCE),
    (r"このキャラがアクションしたとき、", EV_ACCION),
    (r"相手の現場にいるキャラがこのキャラとのコンタクトによってリムーブされたとき、", EV_GANA_CONTACTO),
    (r"このキャラが指定されたアクションをガードしたとき、", EV_GUARDIA),
    (r"自分のターン終了時、", EV_FIN_TURNO),
    (r"相手のターン終了時、", EV_FIN_TURNO_RIVAL),
    (r"自分のターンのメインフェイズ開始時、", EV_INICIO_PRINCIPAL),
    (r"(?:自分か相手の)?ターン終了時、", EV_FIN_TURNO_TODOS),
    (r"このキャラがアクション［キャラ］したとき、", EV_ACCION_PERSONAJE),
    (r"このキャラがアクション［事件］したとき、", EV_ACCION_CASO),
    (r"このキャラがコンタクトしたとき、", EV_CONTACTO),
    (r"このキャラがガードしたとき、", EV_GUARDIA),
    (r"このイベントがセットされているキャラがコンタクトしたとき、", EV_CONTACTO),
    (r"このキャラが、このキャラよりAPの高いキャラとコンタクトしたとき、", EV_CONTACTO_MAYOR),
    (r"相手の現場にいるキャラがコンタクトによってリムーブされたとき、", EV_RIVAL_RETIRADO),
]


_VERBOS_EV = {"推理かアクション": EV_DEDUCE_O_ACCION, "推理": EV_DEDUCE, "アクション［キャラ］": EV_ACCION_PERSONAJE,
              "アクション［事件］": EV_ACCION_CASO, "アクション": EV_ACCION, "コンタクト": EV_CONTACTO}


def _sujeto(s: str) -> dict | None:
    """«このキャラか自分の現場にいる【赤】のキャラ» → {"esta": True, "lado": "propio", "filtro": {...}}."""
    out: dict = {}
    s = s.replace("にいる、", "にいる")
    if s == "このキャラ":
        return {"esta": True}
    m = re.fullmatch(r"このキャラか(.+)", s)
    if m:
        out["esta"] = True
        s = m.group(1)
    m = re.fullmatch(r"(自分|相手)の現場にいる(このキャラ以外の)?(.+)", s)
    if m:
        f = filtro(m.group(3))
        if f is None:
            return None
        out.update(lado="propio" if m.group(1) == "自分" else "rival", filtro=f, excluir=bool(m.group(2)))
        return out
    return None


def _disparo_especial(texto: str):
    """Disparos con una condición sobre la otra carta → (evento, condición, resto)."""
    m = re.match(r"このキャラのアクションが(.+?)によってガードされたとき、(.*)", texto, re.S)
    if m and filtro(m.group(1)) is not None:
        return "guardado", ("guardia_filtro", filtro(m.group(1))), m.group(2), None
    m = re.match(r"相手の現場にいるキャラが自分の現場にいる(.+?)とのコンタクトによってリムーブされたとき、(.*)", texto, re.S)
    if m and filtro(m.group(1)) is not None:
        return EV_RIVAL_RETIRADO, ("ganador_contacto", filtro(m.group(1))), m.group(2), None
    m = re.match(r"このキャラが、このキャラよりAPが(\d+)以上低いキャラを指定してアクションしたとき、(.*)", texto, re.S)
    if m:
        return EV_ACCION_PERSONAJE, ("objetivo_ap_menor", int(m.group(1))), m.group(2), None
    m = re.match(r"相手が【変装】を使用したとき、(.*)", texto, re.S)
    if m:
        return EV_DISFRAZ, None, m.group(1), {"jugador": "rival"}
    m = re.match(r"(.+?)が【変装】によってこのキャラと入れ替わったとき、(.*)", texto, re.S)
    if m and filtro(m.group(1)) is not None:
        return "reemplazado", ("disfrazado_por", filtro(m.group(1))), m.group(2), None
    return None


def _disparo_contacto_filtro(texto: str):
    m = re.match(r"このキャラが(.+?)とコンタクトしたとき、(.*)", texto, re.S)
    if m:
        f = filtro(m.group(1))
        if f is not None:
            return f, m.group(2)
    return None


def _disparo_generico(texto: str):
    """«<sujeto>が<algo>したとき、» → (evento, sujeto, resto) o None."""
    m = re.match(r"(.+?)が(推理かアクション|推理|アクション［キャラ］|アクション［事件］|アクション|コンタクト)したとき、(.*)",
                 texto, re.S)
    if m:
        suj = _sujeto(m.group(1))
        if suj is not None:
            return _VERBOS_EV[m.group(2)], suj, m.group(3)
    m = re.match(r"(自分|相手)の現場に(このキャラ以外の)?(.+?)が登場したとき、(.*)", texto, re.S)
    if m and filtro(m.group(3)) is not None:
        f = filtro(m.group(3))
        if f.get("tipo") == "carta":
            f["tipo"] = "personaje"
        return EV_ENTRA, {"lado": "propio" if m.group(1) == "自分" else "rival", "filtro": f,
                          "excluir": bool(m.group(2))}, m.group(4)
    m = re.match(r"(自分|相手)が〚ミスリード〛したとき、(.*)", texto, re.S)
    if m:
        return EV_PISTA_FALSA, {"jugador": "propio" if m.group(1) == "自分" else "rival"}, m.group(2)
    m = re.match(r"自分がネクストヒントで(.+?)を使用したとき、(.*)", texto, re.S)
    if m and filtro(m.group(1)) is not None:
        return EV_PISTA, {"jugador": "propio", "filtro": filtro(m.group(1))}, m.group(2)
    m = re.match(r"(このキャラか)?(.+?)が自分の現場に登場したとき、(.*)", texto, re.S)
    if m:
        f = filtro(m.group(2))
        if f is not None:
            return EV_ENTRA, {"esta": bool(m.group(1)), "lado": "propio", "filtro": f}, m.group(3)
    m = re.match(r"(.+?)がリムーブされたとき、(.*)", texto, re.S)
    if m:
        suj = _sujeto(m.group(1))
        if suj is not None and suj != {"esta": True}:
            return EV_RETIRADO, suj, m.group(2)
    m = re.match(r"(このキャラ|自分の現場にいる(.+?))のアクション［事件］によって証拠を得たとき、(.*)", texto, re.S)
    if m:
        suj = {"esta": True} if m.group(1) == "このキャラ" else _sujeto(m.group(1))
        if suj is not None:
            return EV_PRUEBA_ACCION, suj, m.group(3)
    m = re.match(r"相手の現場にいるキャラが(このキャラ|自分の現場にいる(.+?))を指定してアクションしたとき、(.*)", texto, re.S)
    if m:
        suj = {"esta": True} if m.group(1) == "このキャラ" else _sujeto(m.group(1))
        if suj is not None:
            return EV_OBJETIVO, suj, m.group(3)
    m = re.match(r"自分の能力や効果によって相手の現場にいる(.+?)をリムーブしたとき、(.*)", texto, re.S)
    if m and filtro(m.group(1)) is not None:
        return EV_RETIRA_EFECTO, {"jugador": "propio", "lado_carta": "rival", "filtro": filtro(m.group(1))}, m.group(2)
    m = re.match(r"(自分の現場にいるこのキャラ|自分の現場にいる(.+?))が自分の能力や効果によってリムーブされたとき、(.*)",
                 texto, re.S)
    if m:
        if m.group(2) is None:
            return EV_RETIRA_EFECTO, {"jugador": "propio", "esta": True}, m.group(3)
        f = filtro(m.group(2))
        if f is not None:
            return EV_RETIRA_EFECTO, {"jugador": "propio", "lado_carta": "propio", "filtro": f}, m.group(3)
    m = re.match(r"(.+?)がガードしたとき、(.*)", texto, re.S)
    if m:
        suj = _sujeto(m.group(1))
        if suj is not None and suj != {"esta": True}:
            return EV_GUARDIA, suj, m.group(2)
    m = re.match(r"このキャラがスリープ状態で登場したとき、(.*)", texto, re.S)
    if m:
        return EV_ENTRA, {"esta": True, "dormido": True}, m.group(1)
    m = re.match(r"(自分|相手)の証拠がリムーブされたとき、(.*)", texto, re.S)
    if m:
        return EV_PRUEBA_PERDIDA, {"jugador": "propio" if m.group(1) == "自分" else "rival"}, m.group(2)
    m = re.match(r"自分がネクストヒントで手札を使用したとき、(.*)", texto, re.S)
    if m:
        return EV_PISTA, {"jugador": "propio"}, m.group(1)
    m = re.match(r"(.+?)が【宣言】能力を使用したとき、(.*)", texto, re.S)
    if m:
        suj = _sujeto(m.group(1))
        if suj is not None:
            return EV_DECLARA, suj, m.group(2)
    m = re.match(r"(このキャラ以外の)?キャラが【変装】したとき、(.*)", texto, re.S)
    if m:
        return EV_DISFRAZ, {"lado": "propio", "filtro": {"tipo": "personaje"}, "excluir": bool(m.group(1))}, m.group(2)
    m = re.match(r"このキャラのアクション終了時、(.*)", texto, re.S)
    if m:
        return EV_FIN_ACCION, {"esta": True}, m.group(1)
    m = re.match(r"(このキャラ|自分の現場にいる(.+?))のコンタクト中に自分が【カットイン】を使用したとき、(.*)", texto, re.S)
    if m:
        suj = {"esta": True} if m.group(1) == "このキャラ" else _sujeto(m.group(1))
        if suj is not None:
            return EV_IRRUPCION, dict(suj, jugador_contacto=True), m.group(3)
    m = re.match(r"(自分|相手)が証拠を得たとき、(.*)", texto, re.S)
    if m:
        return EV_PRUEBA, {"jugador": "propio" if m.group(1) == "自分" else "rival"}, m.group(2)
    m = re.match(r"(自分|相手)が(.+?)を使用したとき、(.*)", texto, re.S)
    if m:
        quien = "propio" if m.group(1) == "自分" else "rival"
        if m.group(2) == "【カットイン】":
            return EV_IRRUPCION, {"jugador": quien}, m.group(3)
        f = filtro(m.group(2))
        if f is not None and f.get("tipo") == "evento":
            return EV_EVENTO, {"jugador": quien, "filtro": f}, m.group(3)
    return None


def interpretar_linea(linea: str, indice: int, tipo_carta: str) -> Habilidad:
    h = Habilidad(indice, linea, "")
    t = linea.strip()
    # Casos que cambian el «事件解決» del Compañero por «証拠隠滅»: ganar igualmente al Resolver
    # con las Pruebas necesarias; el motor lo trata como la Resolución normal (p. 14).
    if "はデッキに何枚でも入れることができる" in t:
        h.clase = NUCLEO          # regla de construcción de mazos: la aplica el editor de mazos
        return h
    if tipo_carta == "caso" and ("【事件解決】能力を以下の能力に書き換える" in t or "【証拠隠滅】" in t):
        h.clase = NUCLEO
        return h
    while True:
        m = re.match(r"【([^】]*)】", t)
        if not m or not _icono(m.group(1), h):
            break
        t = t[m.end():]
    cuerpo = t
    if h.clase == NUCLEO:
        return h
    if h.clase == DISFRAZ:
        return h
    if h.clase == IRRUPCION:
        return _irrupcion(h, normalizar(cuerpo))
    # coste de 【宣言】: «〚…〛：» o solo «：»
    if h.clase == DECLARAR:
        m = re.match(r"^((?:〚[^〛]*(?:〚[^〛]*〛[^〛]*)*〛)*)：", cuerpo)
        if m:
            h.coste = _coste(m.group(1))
            cuerpo = cuerpo[m.end():]
    texto = normalizar(cuerpo)
    # notas de uso al final
    for pat, fn in [
        (r"この(?:能力|【宣言】能力)は(?:現場でも)?パートナーエリアでも(?:宣言できる|発動する|有効になる|使用できる)。?",
         lambda m: setattr(h, "zona_companero", True)),
        (r"この能力は(.+?)場合に宣言できる。?",
         lambda m: h.declarable_si.append(_condicion(m.group(1)) or ("desconocida", m.group(1)))),
    ]:
        mm = re.search(pat, texto)
        if mm:
            fn(mm)
            texto = (texto[:mm.start()] + texto[mm.end():]).strip()
    if not h.clase:
        if re.match(r"この事件が解決編(?:になった|に移行した)とき、", texto):
            h.clase = CASO_RESOLUCION
            texto = re.sub(r"^この事件が解決編(?:になった|に移行した)とき、", "", texto)
        else:
            for pat, ev in _DISPAROS:
                if texto.startswith(pat.replace("\\", "")) or re.match(pat, texto):
                    h.clase, h.evento = DISPARO, ev
                    texto = re.sub("^" + pat, "", texto)
                    break
            else:
                esp = _disparo_especial(texto)
                g = _disparo_generico(texto) if esp is None else None
                cf = _disparo_contacto_filtro(texto) if g is None and esp is None else None
                if esp is not None:
                    h.clase, h.evento, texto = DISPARO, esp[0], esp[2]
                    if esp[1] is not None:
                        h.condiciones = h.condiciones + [esp[1]]
                    if esp[3] is not None:
                        h.sujeto = esp[3]
                elif g is not None:
                    h.clase, h.evento, h.sujeto, texto = DISPARO, g[0], g[1], g[2]
                elif cf is not None:
                    h.clase, h.evento, texto = DISPARO, EV_CONTACTO, cf[1]
                    h.condiciones = h.condiciones + [("rival_contacto", cf[0])]
    if not h.clase:
        cl = _claves(texto) if texto else {}
        if cl:
            h.clase, h.claves = CLAVE, cl
            return h
        m = re.fullmatch(r"このイベントがセットされているキャラは((?:〚[^〛]*〛)+)を持つ。?", texto)
        if m and tipo_carta == EVENTO and _claves(m.group(1)):
            h.clase, h.claves, h.fijada = CLAVE, _claves(m.group(1)), True
            return h
        m = re.fullmatch(r"このイベントがセットされている(.+?の)?キャラは「(.+)」を持つ。?", texto)
        if m and tipo_carta == EVENTO:
            interna = interpretar_linea(m.group(2), indice, "personaje")
            interna.texto, interna.condiciones = linea, h.condiciones + interna.condiciones
            if m.group(1):
                interna.condiciones = interna.condiciones + [("esta_filtro", filtro(m.group(1) + "キャラ"))]
            interna.fijada = True
            return interna
        if tipo_carta == EVENTO and re.fullmatch(
                r"このイベントがセットされているキャラが相手の能力や効果、コンタクトによって現場から離れるとき、"
                r"このイベントをリムーブし、そのキャラは現場から離れる代わりに現場に残る。?", texto):
            h.clase, h.continuas, h.fijada = CONTINUA, [{"op": "marca_esta", "marca": "protegido_fijada"}], True
            return h
        if tipo_carta == EVENTO and re.fullmatch(
                r"このイベントがセットされているキャラは、相手の能力や効果によってリムーブされず、スリープされず、スタンされない。?", texto):
            h.clase, h.continuas, h.fijada = CONTINUA, [{"op": "marca_esta", "marca": "inmune_rival"}], True
            return h
        m = re.fullmatch(r"キャラにセットされているこのイベントがリムーブエリアに置かれるとき、代わりに(?:自分の現場にいる)?(.+?)1枚にセットしてもよい。?", texto)
        if m and tipo_carta == EVENTO and filtro(m.group(1)) is not None:
            f = filtro(m.group(1))
            f["tipo"] = "personaje"
            h.clase, h.evento, h.pasos = DISPARO, "fijada_reemplazo", [{"op": "nada", "filtro": f}]
            return h
        m = re.fullmatch(r"キャラにセットされていたこのイベントがリムーブエリアに置かれたとき、(.+)", texto)
        if m and tipo_carta == EVENTO:
            h.clase, h.evento, h.pasos = DISPARO, "fijada_retirada", _efecto(m.group(1))
            return h
        if tipo_carta == EVENTO and "手札にあるこのイベント" in texto:
            cont = _continua(texto)
            if cont is not None:
                h.clase, h.continuas = CONTINUA, cont
                return h
        if tipo_carta == EVENTO:
            h.clase = EVENTO_EFECTO
            # «このイベントは…場合に使用できる»: condición para poder jugarla
            m = re.search(r"(?:^|(?<=。))このイベントは(.+?)場合に使用できる。?", texto)
            if m:
                conds = [_condicion(x) for x in re.split(r"で、", m.group(1))]
                h.declarable_si = [c if c is not None else ("desconocida", m.group(1)) for c in conds]
                texto = texto[:m.start()] + texto[m.end():]
        else:
            cont = _continua(texto)
            if cont is not None:
                h.clase, h.continuas = CONTINUA, cont
            else:
                h.clase = INFO
            return h
    # «【1枚以上】AP+1000、〚突撃［キャラ］〛» y similares: claves/ajustes condicionados
    if h.clase in ("",):
        return h
    h.pasos = _efecto(texto)
    # 【宣言】 de los Compañeros / Casos: el coste «スリープ» se aplica a la propia carta
    return h


def _continua(texto: str) -> list | None:
    """Efectos permanentes sencillos que el motor recalcula siempre."""
    out = []
    texto = texto.rstrip("。")
    enteras = {   # frases que llevan «、» dentro y no se pueden partir
        "手札から使用する場合、このキャラは事件カードの色を無視できる": {"op": "ignora_color"},
        "このキャラは事件カードの色を無視できる": {"op": "ignora_color"},
        "ネクストヒントで手札から使用する場合、このキャラは事件カードの色を無視できる": {"op": "ignora_color"},
        "相手はイベントの効果によってこのキャラを選べる場合、必ず選ぶ": {"op": "senuelo_evento"},
        "相手の現場にいるキャラがアクションするとき、このキャラを指定できる場合、必ず指定する": {"op": "provocar"},
    }
    if texto in enteras:
        return [enteras[texto]]
    m = re.fullmatch(r"現場にいるこのキャラは((?:〚(?:カード名)?［[^］]*］〛)+)としても扱(?:う|い、((?:〚特徴［[^］]*］〛)+)を持つ)",
                     texto)
    if m:
        out = [{"op": "alias", "nombres": _nombres(m.group(1))}]
        if m.group(2):
            out.append({"op": "rasgos_esta", "rasgos": re.findall(r"［([^］]*)］", m.group(2))})
        return out
    m = re.fullmatch(r"自分は(.+?)以外のキャラを手札から使用できない", texto)
    if m and filtro(m.group(1) + "のキャラ") is not None:
        return [{"op": "solo_usar", "filtro": filtro(m.group(1) + "のキャラ")}]
    simples = {
        "このキャラはオートフェイズにアクティブにならない": [{"op": "marca_esta", "marca": "no_reactivar"}],
        "このキャラは推理できず、アクションできず、ガードできない": [
            {"op": "marca_esta", "marca": "sin_deduccion"}, {"op": "sin_accion"}, {"op": "sin_guardia"}],
        "自分は【事件解決】できない": [{"op": "marca_esta", "marca": "sin_resolver"}],
        "このキャラのコンタクト中、自分は【カットイン】を使用できない": [{"op": "marca_esta", "marca": "sin_irrupcion_propia"}],
        "現場にいるこのキャラは相手のイベントの効果によってリムーブされない": [{"op": "inmune_evento_rival"}],
        "このキャラは「このキャラはスリープ状態でもガードできる。」を持つ": [{"op": "guardia_dormido"}],
    }
    if texto in simples:
        return simples[texto]
    m = re.fullmatch(r"(デッキかリムーブエリアにある|現場以外のエリアにある)このキャラは((?:〚(?:カード名)?［[^］]*］〛)+)としても扱う", texto)
    if m:
        return [{"op": "alias_zonas", "nombres": _nombres(m.group(2)),
                 "zonas": ["mazo", "descarte"] if m.group(1).startswith("デッキ") else "no_escena"}]
    m = re.fullmatch(r"このキャラはすべてのエリアで((?:〚(?:カード名)?［[^］]*］〛)+)としても扱う", texto)
    if m:
        return [{"op": "alias", "nombres": _nombres(m.group(1))},
                {"op": "alias_zonas", "nombres": _nombres(m.group(1)), "zonas": "no_escena"}]
    m = re.fullmatch(r"(?:お互いの証拠が合わせて(\d+)つ以上で、)?(?:手札から使用する場合、)?手札にあるこの(?:イベント|キャラ)はレベル-(\d+)される", texto)
    if m:
        op = {"op": "nivel_mano", "valor": -int(m.group(2))}
        if m.group(1):
            op["si"] = [("pruebas_suma", int(m.group(1)))]
        return [op]
    m = re.fullmatch(r"手札にあるこのキャラはレベル(\d+)になる", texto)
    if m:
        return [{"op": "nivel_mano_fijo", "valor": int(m.group(1))}]
    m = re.fullmatch(r"手札にあるこのキャラは、自分の現場にいる(.+?)1枚につき、レベル-(\d+)される", texto)
    if m and filtro(m.group(1)) is not None:
        f = filtro(m.group(1))
        if f.get("tipo") == "carta":
            f["tipo"] = "personaje"
        return [{"op": "nivel_mano", "valor": -int(m.group(2)), "por": f}]
    m = re.fullmatch(r"自分の現場にいる(このキャラ以外の)?すべてのキャラをAP\+(\d+)する", texto)
    if m:
        return [{"op": "mod_aura", "filtro": {"tipo": "personaje", "no_esta": bool(m.group(1))}, "campo": "ap",
                 "valor": int(m.group(2))}]
    m = re.fullmatch(r"自分の手札にある(.+?)をレベル-(\d+)する", texto)
    if m and filtro(m.group(1)) is not None:
        return [{"op": "nivel_mano_aura", "filtro": filtro(m.group(1)), "valor": -int(m.group(2))}]
    m = re.fullmatch(r"自分の手札にある(.+?)は「【カットイン】AP\+(\d+)」を持つ", texto)
    if m and filtro(m.group(1)) is not None:
        return [{"op": "irrupcion_mano", "filtro": filtro(m.group(1)), "ap": int(m.group(2))}]
    m = re.fullmatch(r"自分の現場にいる(.+?)は、?相手の(能力や効果|イベントの効果)によって選ばれない", texto)
    if m and filtro(m.group(1)) is not None:
        f = filtro(m.group(1))
        if f.get("tipo") == "carta":
            f["tipo"] = "personaje"
        return [{"op": "marca_aura", "marca": "intocable" if m.group(2) == "能力や効果" else "intocable_evento",
                 "filtro": f}]
    m = re.fullmatch(r"自分の現場にいる(.+?)は((?:〚特徴［[^］]*］〛)+)を持つ", texto)
    if m and filtro(m.group(1)) is not None:
        return [{"op": "rasgo_aura", "filtro": filtro(m.group(1)), "rasgos": re.findall(r"［([^］]*)］", m.group(2))}]
    m = re.fullmatch(r"自分の現場にいる(このキャラ以外の)?(.+?)に「(.+)」を与える", texto)
    if m and filtro(m.group(2)) is not None and habilidad_dada(m.group(3)) is not None:
        f = dict(filtro(m.group(2)), no_esta=bool(m.group(1)))
        return [{"op": "hab_aura", "filtro": f, "texto": m.group(3)}]
    m = re.fullmatch(r"自分の表向きの証拠1つにつき、このキャラをAP\+(\d+)する", texto)
    if m:
        return [{"op": "mod_esta", "campo": "ap", "valor": int(m.group(1)),
                 "por": {"zona": ("pruebas_arriba", "propio"), "filtro": {"tipo": "carta"}, "cada": 1}}]
    m = re.fullmatch(r"現場にいるこのキャラをレベル\+(\d+)し、AP\+(\d+)する", texto)
    if m:
        return [{"op": "mod_esta", "campo": "nivel", "valor": int(m.group(1))},
                {"op": "mod_esta", "campo": "ap", "valor": int(m.group(2))}]
    m = re.fullmatch(r"このキャラは「(.+)」を持つ", texto)
    if m and _continua(m.group(1)) is not None:
        return _continua(m.group(1))
    if texto == "相手は【ヒラメキ】を発動できない":
        return [{"op": "sin_inspiracion_rival"}]
    if texto == "相手はリフレッシュによって証拠を得られない":
        return [{"op": "sin_prueba_reciclaje_rival"}]
    texto = re.sub(r"(\d+)し、", r"\1、", texto)          # «レベル+1し、AP+1000し、…»
    m = re.fullmatch(r"(.+?)場合、(.+)", texto)
    if m:
        cond = _condicion(m.group(1))
        if cond is not None:
            resto = _continua(m.group(2))
            if resto is None:
                return None
            return [dict(r, si=list(r.get("si", [])) + [cond]) for r in resto]
    m = re.fullmatch(r"(.+?)(\d+)枚につき、このキャラを(AP|LP)([+-])(\d+)する", texto)
    if m:
        (zona, lado), resto = _zona(m.group(1))
        f = filtro(resto)
        if f is None:
            return None
        if f.get("tipo") == "carta" and zona == "escena":
            f["tipo"] = "personaje"
        return [{"op": "mod_esta", "campo": m.group(3).lower(),
                 "valor": int(m.group(5)) * (1 if m.group(4) == "+" else -1),
                 "por": {"zona": (zona, lado), "filtro": f, "cada": int(m.group(2))}}]
    partes = [p for p in re.split(r"、|。", texto) if p]
    for p in partes:
        m = re.fullmatch(r"(AP|LP)([+-])(\d+)", p)
        if m:
            out.append({"op": "mod_esta", "campo": m.group(1).lower(),
                        "valor": int(m.group(3)) * (1 if m.group(2) == "+" else -1)})
            continue
        m = re.fullmatch(r"このキャラ(?:を|は)(AP|LP|レベル)([+-])(\d+)(?:する)?", p)
        if m:
            out.append({"op": "mod_esta", "campo": {"AP": "ap", "LP": "lp", "レベル": "nivel"}[m.group(1)],
                        "valor": int(m.group(3)) * (1 if m.group(2) == "+" else -1)})
            continue
        m = re.fullmatch(r"(?:このキャラは)?((?:〚[^〛]*〛)+)を持つ", p)
        if m and _claves(m.group(1)):
            out.append({"op": "claves_esta", "claves": _claves(m.group(1))})
            continue
        m = re.fullmatch(r"(自分|相手)の現場にいる(.+?)を(AP|LP|レベル)([+-])(\d+)する", p)
        if m:
            f = filtro(m.group(2))
            if f is None:
                return None
            out.append({"op": "mod_aura", "filtro": f, "lado": "propio" if m.group(1) == "自分" else "rival",
                        "campo": {"AP": "ap", "LP": "lp", "レベル": "nivel"}[m.group(3)],
                        "valor": int(m.group(5)) * (1 if m.group(4) == "+" else -1)})
            continue
        cl = _claves(p)
        if cl:
            out.append({"op": "claves_esta", "claves": cl})
            continue
        m = re.fullmatch(r"現場にいるこのキャラを(レベル|AP|LP)([+-])(\d+)する", p)
        if m:
            out.append({"op": "mod_esta", "campo": {"レベル": "nivel", "AP": "ap", "LP": "lp"}[m.group(1)],
                        "valor": int(m.group(3)) * (1 if m.group(2) == "+" else -1)})
            continue
        m = re.fullmatch(r"自分の現場にいる(.+?)を(AP|LP)([+-])(\d+)する", p)
        if m:
            f = filtro(m.group(1))
            if f is None:
                return None
            out.append({"op": "mod_aura", "filtro": f, "campo": m.group(2).lower(),
                        "valor": int(m.group(4)) * (1 if m.group(3) == "+" else -1)})
            continue
        m = re.fullmatch(r"自分の現場に(.+?)が(?:(\d+)枚以上)?いる場合、このキャラを(AP|LP)([+-])(\d+)する", p)
        if m:
            c = _condicion(f"自分の現場に{m.group(1)}が{(m.group(2) + '枚以上') if m.group(2) else ''}いる")
            if c is None:
                return None
            out.append({"op": "mod_esta", "campo": m.group(3).lower(), "si": [c],
                        "valor": int(m.group(5)) * (1 if m.group(4) == "+" else -1)})
            continue
        m = re.fullmatch(r"自分の現場に(.+?)が(?:(\d+)枚以上)?いる場合、このキャラは((?:〚[^〛]*〛)+)を持つ", p)
        if m:
            c = _condicion(f"自分の現場に{m.group(1)}が{(m.group(2) + '枚以上') if m.group(2) else ''}いる")
            cl = _claves(m.group(3))
            if c is None or not cl:
                return None
            out.append({"op": "claves_esta", "claves": cl, "si": [c]})
            continue
        m = re.fullmatch(r"現場にいるこのキャラは((?:〚特徴［[^］]*］〛)+)を持つ", p)
        if m:
            out.append({"op": "rasgos_esta", "rasgos": re.findall(r"［([^］]*)］", m.group(1))})
            continue
        if re.fullmatch(r"(?:ネクストヒントで)?手札から使用する場合、このキャラは事件カードの色を無視できる", p):
            out.append({"op": "ignora_color"})
            continue
        if p == "相手のキャラの【変装時】は発動しない":
            out.append({"op": "sin_entrada_disfraz_rival"})
            continue
        if p in ("このキャラは相手のイベントの効果によってリムーブされない",):
            out.append({"op": "inmune_evento_rival"})
            continue
        if p in ("相手はイベントの効果によってこのキャラを選べる場合、必ず選ぶ",):
            out.append({"op": "senuelo_evento"})
            continue
        if p in ("相手の現場にいるキャラはこのキャラを指定してアクションできない",):
            out.append({"op": "no_objetivo"})
            continue
        if p in ("このキャラはアクションできず", "このキャラはアクションできない"):
            out.append({"op": "sin_accion"})
            continue
        if p in ("ガードできない", "このキャラはガードできない"):
            out.append({"op": "sin_guardia"})
            continue
        m = re.fullmatch(r"相手は自分の現場にいる(.+?)を指定してアクションできない", p)
        if m and filtro(m.group(1)) is not None:
            out.append({"op": "marca_aura", "marca": "no_objetivo", "lado": "propio", "filtro": filtro(m.group(1))})
            continue
        m = re.fullmatch(r"相手の現場にいる(.+?)はオートフェイズにアクティブにならない", p)
        if m and filtro(m.group(1)) is not None:
            out.append({"op": "marca_aura", "marca": "no_reactivar", "lado": "rival", "filtro": filtro(m.group(1))})
            continue
        m = re.fullmatch(r"(.+?)(\d+)枚につき、このキャラを(AP|LP)([+-])(\d+)する", p)
        if m:
            (zona, lado), resto = _zona(m.group(1))
            f = filtro(resto)
            if f is None:
                return None
            out.append({"op": "mod_esta", "campo": m.group(3).lower(),
                        "valor": int(m.group(5)) * (1 if m.group(4) == "+" else -1),
                        "por": {"zona": (zona, lado), "filtro": f, "cada": int(m.group(2))}})
            continue
        m = re.fullmatch(r"このキャラは相手の現場にいる(.+?)を指定してアクションできる", p)
        if m:
            f = filtro(m.group(1))
            if f is None:
                return None
            out.append({"op": "objetivo_extra", "filtro": f})
            continue
        if p == "このキャラは事件を指定してアクションできない":
            out.append({"op": "sin_accion_caso"})
            continue
        if p == "このキャラはスリープ状態でもガードできる":
            out.append({"op": "guardia_dormido"})
            continue
        if p == "このキャラはスリープ状態で登場する":
            out.append({"op": "entra_dormido"})
            continue
        if p == "相手の能力や効果によって選ばれない":
            out.append({"op": "intocable"})
            continue
        m = re.fullmatch(r"手札にあるこのイベントはレベル-(\d+)される", p)
        if m:
            out.append({"op": "nivel_mano", "valor": -int(m.group(1))})
            continue
        if p == "相手は【カットイン】を使用できない":
            out.append({"op": "sin_irrupcion_rival"})
            continue
        return None
    return out or None


def _irrupcion(h: Habilidad, texto: str) -> Habilidad:
    """«AP+2000»; «AP+1000、<efecto>»; «NAMEに【カットイン】する場合、AP+3000»;
    «AP+1000、NAMEに【カットイン】する場合、代わりにAP+2000»."""
    m = re.fullmatch(r"(.+?)に【カットイン】する場合、AP\+(\d+)", texto)
    if m:
        f = filtro(m.group(1))
        h.irrupcion = {"ap": int(m.group(2)), "solo": f}
        return h
    m = re.match(r"AP\+(\d+)", texto)
    if not m:
        # Irrupción cuyo efecto no es AP (p. ej. «カードを2枚引き、…»): suma 0 y aplica su texto
        h.irrupcion = {"ap": 0}
        h.pasos = _efecto(texto)
        return h
    h.irrupcion = {"ap": int(m.group(1))}
    resto = texto[m.end():].lstrip("、")
    mm = re.fullmatch(r"(.+?)に【カットイン】(?:する|した)場合、代わりにAP\+(\d+)", resto)
    if mm:
        h.irrupcion["alt"] = (filtro(mm.group(1)), int(mm.group(2)))
        return h
    mm = re.fullmatch(r"(.+?)に【カットイン】した場合、(.+?)。?", resto)
    if mm:
        f = filtro(mm.group(1))
        pasos = _frase(mm.group(2))
        if f is not None and pasos is not None:
            for p in pasos:
                p.setdefault("si", []).append(("objetivo_irrupcion", f))
            h.pasos = pasos
            return h
    if resto:
        h.pasos = _efecto(resto)
    return h


def _p_esta(s: str):
    """«(ターン終了時まで)このキャラを<verbo>» / «そのキャラ…» con cualquier verbo conocido."""
    m = re.fullmatch(r"((?:相手の)?ターン終了時まで|アクション終了時まで|(?:その|この)コンタクト中、)?(この|その)キャラ(?:を|に|は)(.+)", s)
    if not m:
        return None
    hasta = m.group(1) or ""
    resto = m.group(3)
    if hasta.endswith("コンタクト中、"):
        hasta = "アクション終了時まで"        # dura lo que el Contacto
    v = _verbo(hasta + resto) or _verbo(resto)
    if v is None:
        mm = re.fullmatch(r"「(.+)」を(?:持つ|与える)", resto)
        if mm and mm.group(1) in MARCAS:
            v = {"accion": "marcar", "marca": MARCAS[mm.group(1)],
                 "hasta": "turno_rival" if hasta.startswith("相手") else "turno"}
        elif mm and habilidad_dada(mm.group(1)) is not None:
            v = {"accion": "dar_hab", "texto": mm.group(1),
                 "hasta": "turno_rival" if hasta.startswith("相手") else "turno"}
    if v is None:
        varios = _verbo_multiple(hasta + resto)
        if not varios:
            return None
        op = "esta" if m.group(2) == "この" else "ultima"
        return [{"op": op, **x} for x in varios]
    return [{"op": "esta" if m.group(2) == "この" else "ultima", **v}]


def _p_contacto(s: str):
    """Efectos que duran el Contacto y los que se refieren a «そのキャラ»."""
    m = re.fullmatch(r"(?:その|この)コンタクト中、このキャラを(AP)([+-])(\d+)する", s)
    if m:
        return [{"op": "esta", "accion": "mod", "campo": "ap", "hasta": "contacto",
                 "valor": int(m.group(3)) * (1 if m.group(2) == "+" else -1)}]
    m = re.fullmatch(r"ガードしたキャラをアクティブにし、ターン終了時までAP([+-])(\d+)する", s)
    if m:
        return [{"op": "esta", "accion": "activar"},
                {"op": "esta", "accion": "mod", "campo": "ap", "hasta": "turno",
                 "valor": int(m.group(2)) * (1 if m.group(1) == "+" else -1)}]
    m = re.fullmatch(r"ターン終了時までそのキャラ(?:に|を)(.+)", s)
    if m:
        v = _verbo("ターン終了時まで" + m.group(1))
        if v:
            return [{"op": "ultima", **v}]
    return None


@lru_cache(maxsize=4096)
def _interpretar_texto(texto: str, tipo: str) -> tuple:
    lineas: list[str] = []
    for l in texto.splitlines():
        l = l.strip().replace("【解決編】自分ターン中】", "【解決編】【自分ターン中】").replace("【【", "【")
        if not l:
            continue
        if lineas and (l.lstrip().startswith(("・", "(上から", "（上から"))):
            lineas[-1] += l.strip()        # opciones de «以下から1つ選んで行う»
        elif lineas and "【カットイン】" in lineas[-1] and re.match(r"(【[^】]*】)+AP[＋+]", l) \
                and "【カットイン】" not in l:
            lineas.append("【カットイン】" + l)  # segunda variante de la Irrupción (otro turno)
        else:
            lineas.append(l)
    out = []
    for l in lineas:
        m = re.fullmatch(r"(.*このイベントがセットされている.*?キャラは)((?:〚[^〛]*〛(?:（[^）]*）)?)|「[^」]+」)と「(.+)」を持つ。?", l)
        if m and tipo == "evento":
            out += [m.group(1) + m.group(2) + "を持つ。", m.group(1) + "「" + m.group(3) + "」を持つ。"]
        else:
            out.append(l)
    return tuple(interpretar_linea(l, i, tipo) for i, l in enumerate(out))


def habilidades(defn: CartaDef) -> tuple:
    """Habilidades de una carta, a partir de su texto japonés (vacío si no lo tiene)."""
    ja = defn.texto.get("ja") or ""
    if not ja:
        return ()
    return _interpretar_texto(ja, defn.tipo)


def cobertura(defs: list) -> dict:
    """Cuántas líneas de habilidad se aplican de forma automática."""
    tot = auto = 0
    por_clase: dict = {}
    for d in defs:
        for h in habilidades(d):
            if h.clase in (NUCLEO, DISFRAZ):
                continue
            tot += 1
            ok = h.automatica
            auto += ok
            a, b = por_clase.get(h.clase, (0, 0))
            por_clase[h.clase] = (a + ok, b + 1)
    return {"total": tot, "automaticas": auto, "por_clase": por_clase}


def copy_hab(h: Habilidad, indice: int) -> Habilidad:
    import copy as _copy
    n = _copy.copy(h)
    n.indice = indice
    return n
