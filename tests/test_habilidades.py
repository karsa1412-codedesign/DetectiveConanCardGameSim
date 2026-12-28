"""Habilidades: intérprete del texto (japonés) y su aplicación en el motor.

Las cartas son inventadas para la prueba (nombres y textos propios, con la gramática de
las cartas oficiales), así no hace falta incluir datos oficiales en el repositorio.
"""
import pytest

from core import acciones as A
from core import habilidades as H
from core.cartas import Catalogo, CartaDef, Mazo
from core.estado import ACTIVO, DORMIDO
from core.reglas import ReglaError, nueva_partida


def carta(cid, tipo="personaje", nombre=None, nivel=1, ap=1000, lp=1, rasgos=(), texto="", colores=("azul",),
          caso=(5, 6), mr=False):
    return CartaDef.desde_dict({
        "id": cid, "nombre": {"ja": nombre or cid, "es": nombre or cid}, "tipo": tipo, "colores": list(colores),
        "nivel": nivel, "ap": ap, "lp": lp, "rasgos_ja": list(rasgos), "texto": {"ja": texto},
        "nivel_caso": list(caso), "mr": mr})


ESPECIALES = [
    # 【宣言】【スリープ】 que retira a otro Personaje (el fallo que se comunicó)
    carta("X01", nombre="探偵アルファ", nivel=4, ap=6000, rasgos=["警察"],
          texto="【宣言】【スリープ】：AP5000以下のキャラを1枚まで選び、リムーブする。"),
    carta("X02", nombre="探偵ベータ", nivel=2, ap=2000, rasgos=["警察"],
          texto="【登場時】カードを2枚引き、手札を2枚リムーブする。"),
    carta("X03", nombre="探偵ガンマ", nivel=3, ap=3000,
          texto="【疾風】キャラを1枚まで選び、スリープさせる。"),
    carta("X04", nombre="探偵デルタ", nivel=2, ap=3000, lp=0,
          texto="【パートナー青】〚突撃〛（登場したターンからすぐにアクションできる）"),
    carta("X05", nombre="探偵イプシロン", nivel=2, ap=3000,
          texto="【宣言】【ターン1】〚手札を1枚リムーブする〛：ターン終了時までこのキャラをAP＋1000し、〚突撃〛を持つ。"),
    carta("X06", nombre="謎の手紙", tipo="evento", nivel=1,
          texto="カードを1枚引く。キャラを1枚まで選び、スリープさせる。"),
    carta("X07", nombre="探偵ゼータ", nivel=1, ap=1000,
          texto="【ヒラメキ】（証拠からリムーブされるときに発動する）カードを2枚引く。"),
    carta("X08", nombre="探偵エータ", nivel=1, ap=1000,
          texto="【登場時】空に虹をかける。"),   # frase inventada que el intérprete no conoce
    carta("X10", nombre="囮の刑事", nivel=2, ap=5000,
          texto="【宣言】【スリープ】：相手のターン終了時までこのキャラは「相手の現場にいるキャラがアクションするとき、"
                "このキャラを指定できる場合、必ず指定する。」を持つ。"),
    carta("X09", nombre="探偵シータ", nivel=3, ap=4000,
          texto="【宣言】【スリープ】：AP5000以下のキャラを1枚まで選び、リムーブする。"
                "この能力は自分の現場に〚特徴［警察］〛のキャラが2枚以上いる場合に宣言できる。"),
]
ESPECIALES += [
    # dos efectos en una frase («…し、…»)
    carta("Z01", nombre="探偵カッパ", nivel=1, ap=1000,
          texto="【登場時】カードを1枚引き、ターン終了時までこのキャラをAP＋2000する。"),
    # disparo genérico: otro Personaje propio hace Acción
    carta("Z02", nombre="探偵ラムダ", nivel=1, ap=1000, rasgos=["警察"],
          texto="【ターン1】自分の現場にいる〚特徴［警察］〛のキャラがアクションしたとき、カードを1枚引く。"),
    # 〚捜査〛 y condición sobre lo descubierto
    carta("Z03", nombre="探偵ミュー", nivel=1, ap=1000,
          texto="【登場時】〚捜査2〛する。レベル1以上のカードが発見された場合、カードを1枚引く。"),
    # Evento con condición para usarse
    carta("Z04", nombre="謎の暗号", tipo="evento", nivel=1,
          texto="このイベントは自分の事件が解決編の場合に使用できる。カードを2枚引く。"),
    # retirar cartas fijadas bajo un Personaje
    carta("Z05", nombre="探偵ニュー", nivel=1, ap=1000,
          texto="【登場時】自分か相手の現場にいるキャラに裏向きでセットされているカードを1枚まで選び、リムーブする。"),
]
ESPECIALES += [
    carta("Z06", nombre="名探偵オメガ", nivel=1, ap=1000,
          texto="【登場時】カード名を1つ指定し、自分のデッキのカードを上から3枚見る。その中から指定したカード名のカードを"
                "1枚まで公開して手札に加え、残りを好きな順番でデッキの下に移す。"),
]
ESPECIALES += [
    carta("Z07", nombre="探偵クシー", nivel=1, ap=1000,
          texto="【カットイン】カードを2枚引き、手札を1枚リムーブする。"),
    carta("Z08", nombre="探偵オミクロン", nivel=1, ap=1000,
          texto="自分の能力や効果によって相手の現場にいるキャラをリムーブしたとき、カードを1枚引く。"),
    carta("Z09", nombre="探偵パイ", nivel=1, ap=1000, texto="現場にいるこのキャラは〚カード名［探偵アルファ］〛としても扱う。"),
]
ESPECIALES += [
    carta("Z10", nombre="探偵ロー", nivel=1, ap=1000,
          texto="【登場時】自分の現場にいるキャラを1枚まで選び、ターン終了時まで「このキャラがアクションしたとき、カードを1枚引く。」を与える。"),
    carta("Z11", nombre="探偵シグマ", nivel=1, ap=1000,
          texto="【登場時】キャラを1枚まで選び、スリープさせるか、ターン終了時までAP+1000する。"),
    carta("Z12", nombre="探偵タウ", nivel=1, ap=1000,
          texto="自分のターンのメインフェイズ開始時、カードを1枚引く。"),
]
ESPECIALES += [
    # filtro «A か B»
    carta("Z13", nombre="探偵ウプシロン", nivel=1, ap=1000,
          texto="【登場時】〚特徴［警察］〛のキャラか〚特徴［怪盗］〛のキャラを1枚まで選び、スリープさせる。"),
    # Evento fijado que hace algo al irse a la zona de retiradas
    carta("Z14", nombre="謎の鍵", tipo="evento", nivel=1,
          texto="キャラにセットされていたこのイベントがリムーブエリアに置かれたとき、カードを1枚引く。"),
    # descartar hasta quedarse con N
    carta("Z15", nombre="探偵ファイ", nivel=1, ap=1000, texto="【登場時】手札が2枚になるまで手札をリムーブする。"),
    # «…と同じ数まで»
    carta("Z16", nombre="探偵カイ", nivel=1, ap=1000, rasgos=["空手家"],
          texto="【登場時】自分の現場にいる〚特徴［空手家］〛のキャラと同じ数まで相手の現場にいるキャラを選び、スリープさせる。"),
]
ESPECIALES += [
    # sustitución: «…場合、代わりに…»
    carta("Z17", nombre="探偵プサイ", nivel=1, ap=1000,
          texto="【登場時】相手の現場にいるキャラを1枚まで選び、スタンさせる。自分の現場にキャラが2枚以上いる場合、"
                "代わりにそのキャラをリムーブする。"),
    # suma de niveles
    carta("Z18", nombre="探偵オメガ二", nivel=1, ap=1000,
          texto="【登場時】レベルの合計が3以下になるようにキャラを2枚まで選び、スタンさせる。"),
]
ESPECIALES += [
    # Evento fijado que protege a su Personaje
    carta("Z19", nombre="謎の盾", tipo="evento", nivel=1,
          texto="このイベントがセットされているキャラが相手の能力や効果、コンタクトによって現場から離れるとき、"
                "このイベントをリムーブし、そのキャラは現場から離れる代わりに現場に残る。"),
    # «mientras esta carta siga en escena»
    carta("Z20", nombre="探偵ゼータ二", nivel=1, ap=1000,
          texto="【登場時】キャラを1枚まで選び、スリープさせる。このキャラが現場にいるかぎり、選んだキャラはオートフェイズにアクティブにならない。"),
    # elegir cartas de nombre distinto
    carta("Z21", nombre="探偵イータ二", nivel=1, ap=1000,
          texto="【登場時】自分のリムーブエリアにある、それぞれカード名の異なるキャラを2枚まで選び、手札に加える。"),
]
ESPECIALES += [
    # nivel en mano reducido por cada Personaje
    carta("Z22", nombre="探偵カッパ二", nivel=4, ap=4000, rasgos=["警察"],
          texto="手札にあるこのキャラは、自分の現場にいる〚特徴［警察］〛のキャラ1枚につき、レベル－1される。"),
    # elegir verbo «AするかB»
    carta("Z23", nombre="探偵ラムダ二", nivel=1, ap=1000,
          texto="【登場時】相手の現場にいるキャラを1枚まで選び、リムーブするかデッキの下に移す。"),
    # alias fuera de escena
    carta("Z24", nombre="探偵ミュー二", nivel=1, ap=1000,
          texto="現場以外のエリアにあるこのキャラは〚カード名［探偵アルファ］〛としても扱う。"),
]
ESPECIALES += [
    # MR (p. 26)
    carta("M01", nombre="名探偵MR一", nivel=1, ap=1000, mr=True,
          texto="【宣言】【スリープ】：カードを1枚引く。"),
    carta("M02", nombre="名探偵MR二", nivel=1, ap=1000, mr=True,
          texto="【宣言】【ターン1】：カードを1枚引く。この能力はパートナーエリアでも宣言できる。"),
    carta("M03", nombre="名探偵MR三", nivel=1, ap=1000, mr=True,
          texto="【現場リムーブ時】カードを1枚引く。"),
]
RELLENO = [carta(f"R{i:02d}", nombre=f"助手{i}", nivel=1, ap=1000 + 100 * i) for i in range(1, 15)]
COMP_AZUL = carta("PA", tipo="companero", nombre="相棒青", lp=1)
COMP_ROJO = carta("PR", tipo="companero", nombre="相棒赤", lp=1, colores=("rojo",))
CASO = carta("CS", tipo="caso", nombre="事件ファイル", colores=("azul", "rojo"),
             texto="この事件が解決編になったとき、自分は手札を1枚リムーブする。")
CAT = Catalogo(ESPECIALES + RELLENO + [COMP_AZUL, COMP_ROJO, CASO])


def mazo(comp="PA"):
    cartas = {d.id: 3 for d in RELLENO[:13]}
    cartas["R14"] = 1
    return Mazo("prueba", comp, "CS", cartas)


def partida(comp0="PA"):
    m = nueva_partida(CAT, mazo(comp0), mazo(), semilla=5, primero=0)
    m.aplicar(A.Mulligan(0, ()))
    m.aplicar(A.Mulligan(1, ()))
    return m


def dar(m, jugador, cid, zona="mano"):
    """Mete una carta de prueba en la zona indicada."""
    from core.estado import Carta
    uid = max(m.p._uids) + 1
    c = Carta(uid, CAT[cid], jugador)
    m.p.registrar(c)
    j = m.j(jugador)
    if zona == "escena":
        c.turno_entrada = -5
        j.escena.append(c)
    else:
        getattr(j, zona).append(c)
    return c


# ------------------------------------------------------------------ intérprete

def test_interpreta_tipos_costes_y_objetivos():
    h = H.habilidades(CAT["X01"])[0]
    assert h.clase == H.DECLARAR and h.coste_dormir and h.automatica
    p = h.pasos[0]
    assert p["op"] == "elegir" and p["accion"] == "retirar" and p["filtro"]["ap_max"] == 5000
    assert (p["min"], p["max"]) == (0, 1)
    h = H.habilidades(CAT["X05"])[0]
    assert h.limite == 1 and h.coste == [{"op": "descartar_mano", "n": 1}]
    assert H.habilidades(CAT["X04"])[0].clase == H.CLAVE
    assert H.habilidades(CAT["X04"])[0].condiciones == [("companero_color", ["azul"])]
    assert H.habilidades(CAT["X09"])[0].declarable_si[0][0] == "hay_en_escena"
    assert H.habilidades(CASO)[0].clase == H.CASO_RESOLUCION


def test_lo_que_no_entiende_queda_como_paso_manual():
    h = H.habilidades(CAT["X08"])[0]
    assert h.clase == H.ENTRADA and not h.automatica
    assert h.pasos[0]["op"] == "manual"


def test_modos_y_opcionales():
    d = carta("Y1", texto="【登場時】以下から1つ選んで行う。\n・カードを1枚引く。\n・キャラを1枚まで選び、スリープさせる。")
    h = H.habilidades(d)[0]
    assert h.pasos[0]["op"] == "modo" and len(h.pasos[0]["opciones"]) == 2
    d = carta("Y2", texto="【登場時】このキャラをスリープさせてもよい。そうした場合、カードを2枚引く。")
    pasos = H.habilidades(d)[0].pasos
    assert pasos[0]["op"] == "preguntar" and ("hecho",) in pasos[-1]["si"]


# ------------------------------------------------------------------ motor

def test_declarar_con_coste_dormir_el_turno_de_entrada_y_elegir_objetivo():
    m = partida()
    rival = dar(m, 1, "R05", "escena")        # AP 1500
    c = dar(m, 0, "X01")
    m.j(0).file += [m.j(0).mazo.pop() for _ in range(4)]
    m.aplicar(A.JugarCarta(0, c.uid))
    decl = [a for a in m.legales() if isinstance(a, A.Declarar)]
    assert decl == [A.Declarar(0, c.uid, 0)]          # recién llegado, pero 【宣言】 sí se puede
    m.aplicar(decl[0])
    assert c.estado == DORMIDO                          # coste pagado
    pend = m.p.pendiente
    assert pend.tipo == "efecto" and rival.uid in pend.datos["opciones"]
    assert c.uid not in pend.datos["opciones"]          # AP 6000 no cumple «AP5000以下»
    m.aplicar(A.Elegir(0, (rival.uid,)))
    assert rival not in m.j(1).escena and rival in m.j(1).descarte
    assert not any(isinstance(a, A.Declarar) for a in m.legales())   # ya está dormido


def test_no_se_puede_declarar_dormido_si_el_coste_es_dormir():
    m = partida()
    c = dar(m, 0, "X01", "escena")
    c.estado = DORMIDO
    with pytest.raises(ReglaError):
        m.aplicar(A.Declarar(0, c.uid, 0))


def test_condicion_para_declarar():
    m = partida()
    c = dar(m, 0, "X09", "escena")
    assert not any(isinstance(a, A.Declarar) for a in m.legales())
    dar(m, 0, "X01", "escena")
    dar(m, 0, "X02", "escena")                          # ya hay 2 「警察」
    assert A.Declarar(0, c.uid, 0) in m.legales()


def test_entrada_roba_y_descarta_eligiendo():
    m = partida()
    c = dar(m, 0, "X02")
    m.j(0).file += [m.j(0).mazo.pop() for _ in range(2)]
    mano = len(m.j(0).mano)
    m.aplicar(A.JugarCarta(0, c.uid))
    pend = m.p.pendiente
    assert pend.tipo == "efecto" and pend.datos["tras"] == "descartar"
    assert len(m.j(0).mano) == mano - 1 + 2
    with pytest.raises(ReglaError):
        m.aplicar(A.Elegir(0, tuple(pend.datos["opciones"][:1])))   # hay que elegir 2
    m.aplicar(A.Elegir(0, tuple(pend.datos["opciones"][:2])))
    assert len(m.j(0).mano) == mano - 1 and m.p.pendiente is None


def test_rafaga_solo_el_primero_del_turno():
    m = partida()
    a, b = dar(m, 0, "X03"), dar(m, 0, "X03")
    m.j(0).file += [m.j(0).mazo.pop() for _ in range(4)]
    m.aplicar(A.JugarCarta(0, a.uid))
    assert m.p.pendiente and m.p.pendiente.datos["modo"] == "elegir"
    m.aplicar(A.Elegir(0, ()))
    m.aplicar(A.SiguientePista(0))
    m.aplicar(A.JugarCarta(0, b.uid))
    assert m.p.pendiente is None                        # el segundo no dispara 【疾風】


def test_clave_condicionada_al_color_del_companero():
    m = partida("PA")
    c = dar(m, 0, "X04", "escena")
    c.turno_entrada = m.p.turno
    dar(m, 1, "R01", "pruebas")
    assert m.tiene(c, "asalto") and A.Atacar(0, c.uid, None) in m.legales()
    m2 = partida("PR")
    c2 = dar(m2, 0, "X04", "escena")
    c2.turno_entrada = m2.p.turno
    assert not m2.tiene(c2, "asalto")


def test_limite_por_turno_y_coste_de_mano():
    m = partida()
    c = dar(m, 0, "X05", "escena")
    m.j(0).mano.clear()
    assert not any(isinstance(a, A.Declarar) for a in m.legales())   # sin cartas para el coste
    dar(m, 0, "R01")
    dar(m, 0, "R02")
    m.aplicar(A.Declarar(0, c.uid, 0))
    m.aplicar(A.Elegir(0, (m.p.pendiente.datos["opciones"][0],)))
    assert c.ap == 4000 and m.tiene(c, "asalto")
    assert not any(isinstance(a, A.Declarar) for a in m.legales())   # 【ターン1】
    m.aplicar(A.FinTurno(0))
    assert c.ap == 3000 and not m.tiene(c, "asalto")


def test_evento_aplica_su_texto_y_va_a_retiradas():
    m = partida()
    ev = dar(m, 0, "X06")
    rival = dar(m, 1, "R03", "escena")
    m.j(0).file.append(m.j(0).mazo.pop())
    mano = len(m.j(0).mano)
    m.aplicar(A.JugarCarta(0, ev.uid))
    assert len(m.j(0).mano) == mano       # −1 jugada +1 robada
    m.aplicar(A.Elegir(0, (rival.uid,)))
    assert rival.estado == DORMIDO and ev in m.j(0).descarte


def test_paso_manual_y_hecho():
    m = partida()
    c = dar(m, 0, "X08")
    m.j(0).file.append(m.j(0).mazo.pop())
    m.aplicar(A.JugarCarta(0, c.uid))
    pend = m.p.pendiente
    assert pend.datos["modo"] == "manual"
    m.aplicar(A.Manual(0, "robar"))                  # las herramientas manuales siguen disponibles
    m.aplicar(A.Elegir(0, (), 1))
    assert m.p.pendiente is None and A.FinTurno(0) in m.legales()


def test_caso_en_resolucion_dispara_su_habilidad():
    m = partida()
    j = m.j(0)
    j.file += [j.mazo.pop() for _ in range(6)]
    m.aplicar(A.Asistir(0))
    assert j.caso_resuelto
    pend = m.p.pendiente
    assert pend.tipo == "efecto" and pend.datos["tras"] == "descartar"


def test_inspiracion_opcional_al_perder_una_prueba():
    m = partida()
    at = dar(m, 0, "R10", "escena")
    insp = dar(m, 1, "X07", "pruebas")
    m.j(1).escena.clear()
    mano = len(m.j(1).mano)
    m.aplicar(A.Atacar(0, at.uid, None))
    pend = m.p.pendiente
    assert pend.jugador == 1 and pend.datos["modo"] == "si_no" and pend.datos.get("inspiracion")
    m.aplicar(A.Elegir(1, (), 1))
    assert len(m.j(1).mano) == mano + 2 and insp in m.j(1).descarte


def test_partidas_aleatorias_con_habilidades_no_se_cuelgan():
    import random
    for semilla in range(8):
        m = partida()
        r = random.Random(semilla)
        for cid in ("X01", "X02", "X03", "X05", "X06", "X08", "X09"):
            dar(m, 0, cid)
            dar(m, 1, cid)
        for _ in range(400):
            if m.p.ganador is not None:
                break
            legales = m.legales()
            assert legales
            m.aplicar(r.choice(legales))


def test_provocar_obliga_a_elegirlo_hasta_el_fin_del_turno_rival():
    m = partida()
    se = dar(m, 0, "X10", "escena")
    m.aplicar(A.Declarar(0, se.uid, 0))
    assert se.estado == DORMIDO and se.marca("provocar")
    m.aplicar(A.FinTurno(0))
    at = dar(m, 1, "R12", "escena")
    otro = dar(m, 0, "R01", "escena")
    otro.estado = DORMIDO
    dar(m, 0, "R02", "pruebas")
    ataques = [a for a in m.legales() if isinstance(a, A.Atacar) and a.atacante == at.uid]
    assert ataques == [A.Atacar(1, at.uid, se.uid)]
    with pytest.raises(ReglaError):
        m.aplicar(A.Atacar(1, at.uid, None))
    m.aplicar(A.FinTurno(1))
    assert not se.marca("provocar")


def test_frase_compuesta_y_disparo_generico():
    h = H.habilidades(CAT["Z01"])[0]
    assert h.automatica and [p["op"] for p in h.pasos] == ["robar", "esta"]
    h = H.habilidades(CAT["Z02"])[0]
    assert h.clase == H.DISPARO and h.evento == H.EV_ACCION and h.sujeto["lado"] == "propio"
    m = partida()
    dar(m, 0, "Z02", "escena")
    at = dar(m, 0, "X02", "escena")               # rasgo 警察
    dar(m, 1, "R01", "pruebas")
    m.j(1).escena.clear()
    mano = len(m.j(0).mano)
    m.aplicar(A.Atacar(0, at.uid, None))
    assert len(m.j(0).mano) == mano + 1            # robó por la Acción de otro Personaje 警察


def test_investigar_y_condicion_sobre_lo_descubierto():
    m = partida()
    c = dar(m, 0, "Z03")
    m.j(0).file.append(m.j(0).mazo.pop())
    arriba = [x.uid for x in m.j(1).mazo[-2:]]
    mano = len(m.j(0).mano)
    m.aplicar(A.JugarCarta(0, c.uid))
    assert [x.uid for x in m.j(1).mazo[:2]] == list(reversed(arriba)) or set(
        x.uid for x in m.j(1).mazo[:2]) == set(arriba)   # las investigadas van abajo
    assert len(m.j(0).mano) == mano       # −1 jugada +1 robada (todas las cartas son de nivel ≥ 1)


def test_evento_con_condicion_de_uso():
    m = partida()
    ev = dar(m, 0, "Z04")
    m.j(0).file.append(m.j(0).mazo.pop())
    assert not any(isinstance(a, A.JugarCarta) and a.uid == ev.uid for a in m.legales())
    m.j(0).caso_resuelto = True
    assert any(isinstance(a, A.JugarCarta) and a.uid == ev.uid for a in m.legales())


def test_retirar_carta_fijada_bajo_un_personaje():
    m = partida()
    rival = dar(m, 1, "R03", "escena")
    fijada = m.j(1).mazo.pop()
    rival.debajo.append(fijada)
    c = dar(m, 0, "Z05")
    m.j(0).file.append(m.j(0).mazo.pop())
    m.aplicar(A.JugarCarta(0, c.uid))
    assert m.p.pendiente.datos["opciones"] == [fijada.uid]
    m.aplicar(A.Elegir(0, (fijada.uid,)))
    assert not rival.debajo and fijada in m.j(1).descarte


def test_nombrar_una_carta_y_aplicar_el_efecto_con_ese_nombre():
    m = partida()
    c = dar(m, 0, "Z06")
    m.j(0).file.append(m.j(0).mazo.pop())
    arriba = m.j(0).mazo[-1]
    m.aplicar(A.JugarCarta(0, c.uid))
    pend = m.p.pendiente
    assert pend.datos["modo"] == "nombre" and arriba.defn.nombre["ja"] in pend.datos["opciones"]
    m.aplicar(A.Elegir(0, (), pend.datos["opciones"].index(arriba.defn.nombre["ja"])))
    pend = m.p.pendiente
    assert pend.datos["modo"] == "elegir" and arriba.uid in pend.datos["opciones"]
    assert all(m.p.carta(u).defn.nombre["ja"] == arriba.defn.nombre["ja"] for u in pend.datos["opciones"])
    m.aplicar(A.Elegir(0, (arriba.uid,)))
    assert arriba in m.j(0).mano


def test_hasta_n_permite_no_elegir_y_opcional_pregunta():
    m = partida()
    c = dar(m, 0, "X03")            # 【疾風】キャラを1枚まで選び、スリープさせる
    rival = dar(m, 1, "R02", "escena")
    m.j(0).file += [m.j(0).mazo.pop() for _ in range(2)]
    m.aplicar(A.JugarCarta(0, c.uid))
    assert m.p.pendiente.datos["min"] == 0
    m.aplicar(A.Elegir(0, ()))       # «まで»: elegir ninguna es válido
    assert rival.estado == ACTIVO and m.p.pendiente is None


def test_irrupcion_con_efecto_en_lugar_de_ap():
    h = H.habilidades(CAT["Z07"])[0]
    assert h.clase == H.IRRUPCION and h.irrupcion["ap"] == 0 and h.automatica
    m = partida()
    at = dar(m, 0, "R10", "escena")
    df = dar(m, 1, "R11", "escena")
    df.estado = DORMIDO
    insp = dar(m, 1, "Z07")
    m.aplicar(A.Atacar(0, at.uid, df.uid))
    while m.p.pendiente and m.p.pendiente.tipo == "contacto" and m.p.pendiente.jugador == 0:
        m.aplicar(A.Contactar(0, None))
    assert A.Contactar(1, insp.uid, "irrupcion") in m.legales()


def test_disparo_al_retirar_con_un_efecto_propio_y_alias_de_nombre():
    m = partida()
    dar(m, 0, "Z08", "escena")
    rival = dar(m, 1, "R05", "escena")
    c = dar(m, 0, "X01", "escena")
    mano = len(m.j(0).mano)
    m.aplicar(A.Declarar(0, c.uid, 0))
    m.aplicar(A.Elegir(0, (rival.uid,)))
    assert rival in m.j(1).descarte and len(m.j(0).mano) == mano + 1
    m2 = partida()
    p = dar(m2, 0, "Z09", "escena")
    m2._recalcular()
    assert m2._encaja(p, {"nombres": ["探偵アルファ"], "tipo": "personaje"}, None, 0, {})


def test_habilidad_dada_a_otra_carta_se_dispara_y_caduca():
    m = partida()
    at = dar(m, 0, "R10", "escena")
    c = dar(m, 0, "Z10")
    m.j(0).file.append(m.j(0).mazo.pop())
    m.aplicar(A.JugarCarta(0, c.uid))
    m.aplicar(A.Elegir(0, (at.uid,)))
    dar(m, 1, "R01", "pruebas")
    m.j(1).escena.clear()
    mano = len(m.j(0).mano)
    m.aplicar(A.Atacar(0, at.uid, None))
    assert len(m.j(0).mano) == mano + 1
    m.aplicar(A.FinTurno(0))
    assert not any(x.campo == "hab" for x in at.mods)


def test_elegir_entre_dos_efectos_y_disparo_al_empezar_la_fase_principal():
    m = partida()
    rival = dar(m, 1, "R02", "escena")
    c = dar(m, 0, "Z11")
    m.j(0).file.append(m.j(0).mazo.pop())
    m.aplicar(A.JugarCarta(0, c.uid))
    m.aplicar(A.Elegir(0, (rival.uid,)))
    assert m.p.pendiente.datos["modo"] == "opcion" and len(m.p.pendiente.datos["opciones"]) == 2
    m.aplicar(A.Elegir(0, (), 0))
    assert rival.estado == DORMIDO
    m2 = partida()
    dar(m2, 1, "Z12", "escena")
    m2.aplicar(A.FinTurno(0))
    while m2.p.pendiente is not None and m2.p.pendiente.tipo == "efecto":
        m2.aplicar(m2.legales()[0])
    assert any("Se dispara una habilidad" in l for l in m2.p.log[-12:])


def test_filtro_o_y_mismo_numero_que():
    m = partida()
    poli = dar(m, 1, "X02", "escena")
    otro = dar(m, 1, "R01", "escena")
    c = dar(m, 0, "Z13")
    m.j(0).file.append(m.j(0).mazo.pop())
    m.aplicar(A.JugarCarta(0, c.uid))
    assert set(m.p.pendiente.datos["opciones"]) == {poli.uid}
    m2 = partida()
    for _ in range(3):
        dar(m2, 1, "R01", "escena")
    k = dar(m2, 0, "Z16")
    m2.j(0).file.append(m2.j(0).mazo.pop())
    m2.aplicar(A.JugarCarta(0, k.uid))
    assert m2.p.pendiente.datos["max"] == 1      # solo él mismo es 空手家


def test_evento_fijado_dispara_al_retirarse_y_descartar_hasta_n():
    m = partida()
    pj = dar(m, 0, "R01", "escena")
    ev = dar(m, 0, "Z14")
    m.j(0).mano.remove(ev)
    pj.debajo.append(ev)
    mano = len(m.j(0).mano)
    m._retirar_de_escena(pj)
    while m.p.cola or m.p.pila:
        m._procesar()
        if m.p.pendiente is not None:
            break
    assert ev in m.j(0).descarte and len(m.j(0).mano) == mano + 1
    m2 = partida()
    c = dar(m2, 0, "Z15")
    m2.j(0).file.append(m2.j(0).mazo.pop())
    m2.aplicar(A.JugarCarta(0, c.uid))
    d = m2.p.pendiente.datos
    assert d["min"] == d["max"] == len(m2.j(0).mano) - 2
    m2.aplicar(A.Elegir(0, tuple(d["opciones"][:d["min"]])))
    assert len(m2.j(0).mano) == 2


def test_sustitucion_y_suma_de_niveles():
    m = partida()
    rival = dar(m, 1, "R01", "escena")
    c = dar(m, 0, "Z17")
    m.j(0).file.append(m.j(0).mazo.pop())
    m.aplicar(A.JugarCarta(0, c.uid))
    m.aplicar(A.Elegir(0, (rival.uid,)))
    assert rival in m.j(1).escena and rival.estado != ACTIVO      # solo él en escena: se aturde
    m2 = partida()
    dar(m2, 0, "R02", "escena")
    rival2 = dar(m2, 1, "R01", "escena")
    c2 = dar(m2, 0, "Z17")
    m2.j(0).file.append(m2.j(0).mazo.pop())
    m2.aplicar(A.JugarCarta(0, c2.uid))
    m2.aplicar(A.Elegir(0, (rival2.uid,)))
    assert rival2 not in m2.j(1).escena                           # 2 en escena: se retira en su lugar
    m3 = partida()
    a = dar(m3, 1, "X03", "escena")      # nivel 3
    b = dar(m3, 1, "R01", "escena")      # nivel 1
    c3 = dar(m3, 0, "Z18")
    m3.j(0).file.append(m3.j(0).mazo.pop())
    m3.aplicar(A.JugarCarta(0, c3.uid))
    with pytest.raises(ReglaError):
        m3.aplicar(A.Elegir(0, (a.uid, b.uid)))
    assert all(sum(m3.p.carta(u).nivel for u in x.uids) <= 3 for x in m3.legales())


def test_evento_fijado_protege_y_efecto_mientras_siga_en_escena():
    m = partida()
    pj = dar(m, 1, "R01", "escena")
    escudo = dar(m, 1, "Z19")
    m.j(1).mano.remove(escudo)
    pj.debajo.append(escudo)
    m._recalcular()
    c = dar(m, 0, "X01", "escena")          # 【宣言】【スリープ】: retira AP5000 o menos
    m.aplicar(A.Declarar(0, c.uid, 0))
    m.aplicar(A.Elegir(0, (pj.uid,)))
    assert pj in m.j(1).escena and escudo in m.j(1).descarte
    m2 = partida()
    rival = dar(m2, 1, "R01", "escena")
    z = dar(m2, 0, "Z20")
    m2.j(0).file.append(m2.j(0).mazo.pop())
    m2.aplicar(A.JugarCarta(0, z.uid))
    m2.aplicar(A.Elegir(0, (rival.uid,)))
    assert m2._marca_vigente(rival, "no_reactivar")
    m2._retirar_de_escena(z)
    assert not m2._marca_vigente(rival, "no_reactivar")


def test_elegir_cartas_con_nombres_distintos():
    m = partida()
    a = dar(m, 0, "R01", "descarte")
    b = dar(m, 0, "R01", "descarte")
    c = dar(m, 0, "R02", "descarte")
    z = dar(m, 0, "Z21")
    m.j(0).file.append(m.j(0).mazo.pop())
    m.aplicar(A.JugarCarta(0, z.uid))
    with pytest.raises(ReglaError):
        m.aplicar(A.Elegir(0, (a.uid, b.uid)))
    m.aplicar(A.Elegir(0, (a.uid, c.uid)))
    assert a in m.j(0).mano and c in m.j(0).mano


def test_nivel_en_mano_verbo_a_elegir_y_alias_fuera_de_escena():
    m = partida()
    c = dar(m, 0, "Z22")
    limite = 3
    assert m._puede_jugar(m.j(0), c, limite) is not None          # nivel 4 > 3
    dar(m, 0, "X02", "escena")                                     # un 〚警察〛 en escena
    assert m._puede_jugar(m.j(0), c, limite) is None or "Nivel" not in m._puede_jugar(m.j(0), c, limite)
    m2 = partida()
    rival = dar(m2, 1, "R01", "escena")
    z = dar(m2, 0, "Z23")
    m2.j(0).file.append(m2.j(0).mazo.pop())
    m2.aplicar(A.JugarCarta(0, z.uid))
    m2.aplicar(A.Elegir(0, (rival.uid,)))
    assert m2.p.pendiente.datos["modo"] == "opcion"
    m2.aplicar(A.Elegir(0, (), 1))                                 # «デッキの下に移す»
    assert rival in m2.j(1).mazo and m2.j(1).mazo[0] is rival
    m3 = partida()
    x = dar(m3, 0, "Z24")
    assert "探偵アルファ" in m3.nombres_de(x)
    m3.j(0).mano.remove(x)
    x.turno_entrada = -5
    m3.j(0).escena.append(x)
    assert "探偵アルファ" not in m3.nombres_de(x)


def test_mr_va_a_la_zona_de_companero_en_turno_rival_por_cualquier_via():
    m = partida()
    mr = dar(m, 1, "M03", "escena")
    mano = len(m.j(1).mano)
    c = dar(m, 0, "X01", "escena")            # turno del jugador 1 (índice 0): retira AP5000 o menos
    m.aplicar(A.Declarar(0, c.uid, 0))
    m.aplicar(A.Elegir(0, (mr.uid,)))
    while m.p.pendiente is not None and m.p.pendiente.tipo == "efecto":
        m.aplicar(m.legales()[0])
    assert mr in m.j(1).zona_companero and mr not in m.j(1).descarte
    assert len(m.j(1).mano) == mano + 1        # su 【現場リムーブ時】 se dispara igual
    m2 = partida()
    mr2 = dar(m2, 1, "M01", "escena")
    z = dar(m2, 0, "Z23")
    m2.j(0).file.append(m2.j(0).mazo.pop())
    m2.aplicar(A.JugarCarta(0, z.uid))
    m2.aplicar(A.Elegir(0, (mr2.uid,)))
    m2.aplicar(A.Elegir(0, (), 1))             # al fondo del mazo…
    assert mr2 in m2.j(1).zona_companero and mr2 not in m2.j(1).mazo   # …pero pasa a Compañero


def test_mr_en_turno_propio_nueva_mr_y_habilidades_desde_companero():
    m = partida()
    mr = dar(m, 0, "M01", "escena")
    m._retirar_de_escena(mr)                   # en su propio turno va a la zona de retiradas
    assert mr in m.j(0).descarte
    m2 = partida()
    vieja = dar(m2, 0, "M01", "zona_companero")
    nueva = dar(m2, 0, "M02")
    m2.j(0).file.append(m2.j(0).mazo.pop())
    m2.aplicar(A.JugarCarta(0, nueva.uid))
    assert vieja in m2.j(0).descarte           # la MR anterior se retira
    m3 = partida()
    sin = dar(m3, 0, "M01", "zona_companero")
    con = dar(m3, 0, "M02", "zona_companero")
    assert m3._puede_declarar(m3.j(0), sin, H.habilidades(sin.defn)[0]) is not None
    assert m3._puede_declarar(m3.j(0), con, H.habilidades(con.defn)[0]) is None
