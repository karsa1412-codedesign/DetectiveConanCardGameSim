"""Ejecución de habilidades y efectos (reglamento p. 14, 21-25).

El Motor hereda de esta clase. Aquí está una función por cada regla de efecto
(«_ef_<op>») y por cada cosa que un efecto puede hacer a una carta («_hacer_<accion>»),
además de:
  · las condiciones de los iconos y de las frases («_cumple»),
  · los filtros de cartas («_encaja»),
  · la cola de habilidades disparadas y la pila de ejecuciones («_procesar»),
  · el uso de 【宣言】 («_a_declarar») y las decisiones del jugador («_a_elegir»),
  · los efectos permanentes, recalculados tras cada paso («_recalcular»).

Cuando un paso necesita que alguien elija (objetivos, sí/no, una opción, aplicar algo a
mano), deja una Pendiente «efecto» con los datos para que la interfaz haga el foco en las
cartas válidas.
"""
from __future__ import annotations

from itertools import combinations

from . import acciones as A
from . import habilidades as H
from .cartas import EVENTO, PERSONAJE, PISTA_FALSA
from .estado import (ACTIVO, ATURDIDO, DORMIDO, HASTA_AURA, HASTA_CONTACTO, HASTA_TURNO, Carta, Disparo,
                     Ejecucion, Mod, Pendiente)

MAX_ESCENA = 5


class EfectosMixin:
    """Se mezcla con Motor (core/reglas.py)."""

    # ------------------------------------------------------------ consultas

    def habs(self, c: Carta) -> tuple:
        """Habilidades de una carta, incluidas las de los Eventos fijados a ella (p. 23)."""
        propias = () if c.marca("sin_habilidades") else H.habilidades(c.defn)
        fijadas = tuple(h for d in c.debajo if d.defn.tipo == EVENTO
                        for h in H.habilidades(d.defn) if h.fijada)
        dadas = []
        for k, m in enumerate(x for x in c.mods if x.campo == "hab"):
            h = H.habilidad_dada(m.valor)
            if h is not None:            # «「…」を与える»: copia con un número de línea propio
                h = H.copy_hab(h, 100 + k)
                dadas.append(h)
        return tuple(h for h in propias if not h.fijada) + fijadas + tuple(dadas)

    def hab(self, c: Carta, indice: int) -> H.Habilidad | None:
        for h in self.habs(c):
            if h.indice == indice:
                return h
        return None

    def tiene(self, c: Carta, clave: str) -> bool:
        return clave in self.claves(c)

    def valor_clave(self, c: Carta, clave: str) -> int:
        v = self.claves(c).get(clave, 0)
        return v if isinstance(v, int) and not isinstance(v, bool) else 0

    def claves(self, c: Carta) -> dict:
        """Palabras clave que tiene ahora la carta (impresas, condicionadas y dadas por efectos)."""
        habs = self.habs(c)
        if habs:
            out = {}
            for h in habs:
                if h.clase == H.CLAVE and self._cumple(h.condiciones, c.dueno, c, {}):
                    out.update(h.claves)
        else:
            out = dict(c.defn.palabras_clave)
        out.update(c.claves_extra())
        for m in c.mods:
            if m.campo.startswith("sin_clave:"):
                k = m.campo[10:]
                if k in out and not any(x.campo == "clave:" + k and x is not m and c.mods.index(x) > c.mods.index(m)
                                        for x in c.mods):
                    out.pop(k, None)
        return out

    def rasgos(self, c: Carta) -> list:
        quitados = {m.campo[10:] for m in c.mods if m.campo.startswith("sin_rasgo:")}
        extra = self.p.usos.get(("rasgo_todas", c.dueno), []) if c.defn.tipo == PERSONAJE else []
        return [r for r in list(c.defn.rasgos_ja) + list(c.defn.rasgos) if r not in quitados] + \
            c.rasgos_extra() + list(extra)

    def nombre_ja(self, c: Carta) -> str:
        return c.defn.nombre.get("ja") or c.defn.nombre_en("es")

    def nombres_de(self, c: Carta) -> list:
        out = [self.nombre_ja(c)] + [m.campo[6:] for m in c.mods if m.campo.startswith("alias:")]
        zona = None
        for h in H.habilidades(c.defn):
            if h.clase != H.CONTINUA:
                continue
            for op in h.continuas:
                if op["op"] == "alias_zonas":
                    zona = zona or self._zona_de(c)
                    if (zona != "escena") if op["zonas"] == "no_escena" else (zona in op["zonas"]):
                        out += op["nombres"]
        return out

    @staticmethod
    def _mismo_nombre(nombre: str, buscado: str) -> bool:
        return nombre == buscado or nombre.split("（")[0] == buscado

    def _zona_de(self, c: Carta) -> str:
        j = self.j(c.dueno)
        for nombre in ("escena", "mano", "descarte", "pruebas", "file", "mazo", "zona_companero"):
            if c in getattr(j, nombre):
                return nombre
        if c is j.caso:
            return "caso"
        if c is j.companero:
            return "companero"
        if self._portador(c) is not None:
            return "debajo"
        return "otra"

    def _reemplazo_fijada(self, d: Carta, portador: Carta) -> bool:
        """«…リムーブエリアに置かれるとき、代わりに<X>1枚にセットしてもよい»: se mueve a otro Personaje.
        Se aplica sola eligiendo el de más AP (casi siempre es lo que conviene)."""
        for h in H.habilidades(d.defn):
            if h.evento != "fijada_reemplazo":
                continue
            if not self._cumple(h.condiciones, d.dueno, d, {}):
                continue
            if h.limite is not None and self.p.usos.get((d.uid, h.indice), 0) >= h.limite:
                continue
            f = h.pasos[0]["filtro"]
            ops = [x for x in self.j(d.dueno).escena if x is not portador and self._encaja(x, f, d, d.dueno, {})]
            if not ops:
                continue
            x = max(ops, key=lambda y: y.ap)
            x.debajo.append(d)
            self.p.usos[(d.uid, h.indice)] = self.p.usos.get((d.uid, h.indice), 0) + 1
            self._log(f"{self.nombre(d)} pasa a {self.nombre(x)} en lugar de ir a la zona de retiradas.")
            return True
        return False

    def _descartar_debajo(self, j, c: Carta):
        """Lo que c tenía debajo va a la zona de retiradas (p. 23) y dispara
        «キャラにセットされていたこのイベントがリムーブエリアに置かれたとき»."""
        for d in c.debajo:
            if d.defn.tipo == EVENTO and self._reemplazo_fijada(d, c):
                continue
            d.limpiar()
            self.j(d.dueno).descarte.append(d)
            if d.defn.tipo == EVENTO:
                self._disparar(H.DISPARO, d, "fijada_retirada")
        c.debajo.clear()

    def _portador(self, c: Carta) -> Carta | None:
        """Carta en escena que tiene a c fijada debajo (セット / 重ねる)."""
        for j in self.p.jugadores:
            for x in j.escena:
                if c in x.debajo:
                    return x
        return None

    def _mr_revisar(self):
        """p. 26: una MR que deja la escena en el turno rival, por la vía que sea (retirada, a la mano,
        al mazo, debajo de otra carta…), llega a su destino y pasa enseguida a la zona de Compañero.
        Así, lo que se dispara al retirarla se dispara igual."""
        for j in self.p.jugadores:
            prev = self.p.usos.get(("mr_escena", j.idx))
            if prev is not None:
                c = self.p.carta(prev)
                forzada = self.p.usos.pop(("mr_forzada", c.uid), None)
                if c not in j.escena and c not in j.zona_companero and self.p.activo != j.idx and not forzada \
                        and self._zona_de(c) != "otra":
                    self._quitar_de_zona_ext(j, c)
                    c.limpiar()
                    j.zona_companero.append(c)
                    self._log(f"{self.nombre(c)} (MR) pasa a la zona de Compañero.")
            self.p.usos[("mr_escena", j.idx)] = next((x.uid for x in j.escena if x.defn.mr), None)

    def _quitar_de_zona_ext(self, j, c: Carta):
        """Como _quitar_de_zona, pero también saca cartas fijadas bajo un Personaje."""
        if self._zona_de(c) == "debajo":
            self._portador(c).debajo.remove(c)
        else:
            self._quitar_de_zona(j, c)

    # ------------------------------------------------------------ filtros (p. 22)

    def _encaja(self, c: Carta, f: dict, fuente: Carta | None, jugador: int, ctx: dict) -> bool:
        d = c.defn
        tipo = f.get("tipo", "carta")
        if tipo == "personaje" and d.tipo != PERSONAJE:
            return False
        if tipo == "evento" and d.tipo != EVENTO:
            return False
        if f.get("solo_fuente") and c is not fuente:
            return False
        if f.get("mismo_rasgo") and (fuente is None or c is fuente or
                                     not set(c.defn.rasgos) & set(fuente.defn.rasgos)):
            return False
        if "con_clase" in f:
            clase = {"現場リムーブ時": H.SALIDA, "登場時": H.ENTRADA, "ヒラメキ": H.INSPIRACION,
                     "変装時": H.ENTRADA_DISFRAZ, "疾風": H.RAFAGA}[f["con_clase"]]
            if not any(h.clase == clase for h in H.habilidades(c.defn)):
                return False
        if f.get("no_esta") and fuente is not None and c is fuente:
            return False
        nombre = self.nombre_ja(c)
        if f.get("nombre_declarado") and not self._mismo_nombre(nombre, ctx.get("nombre_declarado") or "\0"):
            return False
        if f.get("rasgo_declarado") and ctx.get("nombre_declarado") not in self.rasgos(c):
            return False
        if "o" in f:
            return any(self._encaja(c, x, fuente, jugador, ctx) for x in f["o"])
        if "nombres" in f or "rasgos" in f:
            ok_n = any(self._mismo_nombre(x, n) for n in f.get("nombres", []) for x in self.nombres_de(c))
            ok_r = any(r in self.rasgos(c) for r in f.get("rasgos", []))
            if not (ok_n or ok_r):
                return False
        if any(self._mismo_nombre(nombre, n) for n in f.get("no_nombres", [])):
            return False
        if "colores" in f and not set(f["colores"]) & set(d.colores):
            return False
        if "sin_colores" in f and not set(d.colores) - set(f["sin_colores"]):
            return False
        nivel = c.nivel
        if "estados" in f and c.estado not in f["estados"]:
            return False
        if f.get("accion_hecha") and not self.p.usos.get(("accion_hecha", c.uid)):
            return False
        if f.get("rafaga_hecha") and not self.p.usos.get(("rafaga_c", c.uid)):
            return False
        if f.get("vainilla") and any(h.clase not in (H.IRRUPCION, H.INSPIRACION, H.NUCLEO, H.INFO)
                                     for h in H.habilidades(d)):
            return False
        if "mr" in f and bool(d.mr) != f["mr"]:
            return False
        if "colores_min" in f and len(d.colores) < f["colores_min"]:
            return False
        if "lp_base" in f and d.lp != f["lp_base"]:
            return False
        if (f.get("ap_max_ultima") or f.get("nivel_min_ultima") or f.get("nombre_ultima")) and ctx is not None:
            ref = ctx.get("ultima") or (ctx.get("retiradas") or [None])[-1]
            if ref is None:
                return False
            x = self.p.carta(ref)
            if f.get("ap_max_ultima") and c.ap > x.ap:
                return False
            if f.get("nivel_min_ultima") and nivel < x.defn.nivel:
                return False
            if f.get("nombre_ultima") and (c is x or not self._mismo_nombre(self.nombre_ja(c), self.nombre_ja(x))):
                return False
        if f.get("ap_igual_esta") and (fuente is None or c is fuente or c.ap != fuente.ap):
            return False
        if "nivel_max" in f and nivel > f["nivel_max"]:
            return False
        if "nivel_min" in f and nivel < f["nivel_min"]:
            return False
        if "niveles" in f and nivel not in f["niveles"]:
            return False
        if f.get("nivel_max_file") and nivel > self.j(jugador).cartas_file:
            return False
        if f.get("nivel_descubiertas") and ctx is not None:
            if nivel not in {self.p.carta(u).defn.nivel for u in ctx.get("descubiertas", [])}:
                return False
        if f.get("nivel_max_suma") and ctx is not None:
            if nivel > sum(self.p.carta(u).defn.nivel for u in ctx.get("ultimas_suma", ctx.get("ultimas", []))):
                return False
        if "nivel_max_coste_mas" in f and ctx is not None:
            n = ctx.get("coste_n", 0) + sum(1 for x in self.j(jugador).escena
                                            if self._encaja(x, f["nivel_max_coste_mas"], fuente, jugador, ctx))
            if nivel > n:
                return False
        if "clave" in f and not self.tiene(c, f["clave"][0]):
            return False
        if f.get("en_accion") and c.uid not in self._en_accion():
            return False
        if f.get("nivel_max_ultima"):
            ref = ctx.get("ultima") or (ctx.get("retiradas") or [None])[-1]
            if ref is None or nivel > self.p.carta(ref).defn.nivel:
                return False
        if f.get("nivel_max_descubiertas") and nivel > sum(self.p.carta(u).defn.nivel
                                                            for u in ctx.get("descubiertas", [])):
            return False
        if "ap_max" in f and c.ap > f["ap_max"]:
            return False
        if "ap_min" in f and c.ap < f["ap_min"]:
            return False
        if f.get("ap_max_esta") and fuente is not None and c.ap > fuente.ap:
            return False
        if "lp" in f and c.lp != f["lp"]:
            return False
        if "lp_min" in f and c.lp < f["lp_min"]:
            return False
        if "lp_max" in f and c.lp > f["lp_max"]:
            return False
        if f.get("sin_debajo") and c.debajo:
            return False
        if f.get("con_debajo") and not c.debajo:
            return False
        if "icono" in f:
            clase = {"疾風": H.RAFAGA, "変装": H.DISFRAZ, "ヒラメキ": H.INSPIRACION}[f["icono"]]
            if not any(h.clase == clase for h in H.habilidades(d)) and not (
                    f["icono"] == "変装" and d.disfraz) and not (f["icono"] == "ヒラメキ" and d.inspiracion):
                return False
        if "estado" in f and c.estado != f["estado"]:
            return False
        if f.get("irrupcion") and not (d.irrupcion_ap is not None or
                                       any(h.clase == H.IRRUPCION for h in H.habilidades(d))):
            return False
        return True

    # ------------------------------------------------------------ condiciones (p. 24)

    def _cumple(self, conds, jugador: int, fuente: Carta | None, ctx: dict) -> bool:
        return all(self._cond(c, jugador, fuente, ctx) for c in conds or ())

    def _cond(self, c: tuple, jugador: int, fuente: Carta | None, ctx: dict) -> bool:
        p = self.p
        j = self.j(jugador)
        r = self.j(p.rival(jugador))
        tipo = c[0]
        if tipo == "companero_color":
            return set(c[1]) <= set(j.companero.defn.colores)
        if tipo == "caso_colores":
            return set(c[1]) <= set(j.caso.defn.colores)
        if tipo == "caso_rasgo":
            return c[1] in self.rasgos(j.caso) or c[1] in self.nombre_ja(j.caso)
        if tipo == "caso_solo_colores":
            return set(j.caso.defn.colores) <= set(c[1])
        if tipo == "vinculo":
            return any(self._mismo_nombre(n, c[1]) for x in j.escena for n in self.nombres_de(x))
        if tipo == "file":
            return j.cartas_file >= c[1]
        if tipo == "file_max":
            return j.cartas_file <= c[1]
        if tipo == "debajo":
            return fuente is not None and len(fuente.debajo) >= c[1]
        if tipo == "resolucion":
            return j.caso_resuelto == c[1]
        if tipo == "turno":
            return (p.activo == jugador) == (c[1] == "propio")
        if tipo in ("hay_en_escena", "no_hay_en_escena"):
            lado = j if c[1] == "propio" else r
            excluir = len(c) > 4 and c[4]
            n = sum(1 for x in lado.escena if self._encaja(x, c[2], fuente, jugador, ctx)
                    and not (excluir and x is fuente))
            minimo = c[3] if len(c) > 3 else 1
            return (n >= minimo) if tipo == "hay_en_escena" else n == 0
        if tipo == "pruebas":
            return len((j if c[1] == "propio" else r).pruebas) >= c[2]
        if tipo == "mano":
            return len(j.mano) >= c[1] if c[2] == "min" else len(j.mano) <= c[1]
        if tipo == "en_descarte":
            return sum(1 for x in j.descarte if self._encaja(x, c[1], fuente, jugador, ctx)) >= c[2]
        if tipo == "rastro":
            return j.rastro_descubierto == c[1]
        if tipo == "hecho":
            return bool(ctx.get("hecho"))
        if tipo == "no_hecho":
            return not ctx.get("hecho")
        if tipo == "esta_estado":
            return fuente is not None and fuente in self.j(fuente.dueno).escena and fuente.estado in c[1]
        if tipo == "esta_en_escena":
            return fuente is not None and fuente in self.j(fuente.dueno).escena
        if tipo == "esta_filtro":
            return fuente is not None and self._encaja(fuente, c[1], None, jugador, ctx)
        if tipo == "pruebas_total":
            return len(j.pruebas) + len(r.pruebas) >= c[1]
        if tipo == "escena_total":
            return len(j.escena) + len(r.escena) >= c[1]
        if tipo == "pruebas_max":
            return len(j.pruebas) <= c[1]
        if tipo == "pruebas_dif":
            return len(r.pruebas) - len(j.pruebas) >= c[1]
        if tipo == "mano_dif":
            return len(r.mano) >= len(j.mano)
        if tipo == "estado_en_escena":
            lado = j if c[1] == "propio" else r
            return sum(1 for x in lado.escena if x.estado in c[2]) >= c[3]
        if tipo == "ultima_filtro":
            u = ctx.get("ultima")
            return bool(ctx.get("hecho")) and u is not None and self._encaja(self.p.carta(u), c[1], fuente, jugador, ctx)
        if tipo == "ultima_estado":
            u = ctx.get("ultima")
            return u is not None and self.p.carta(u).estado == c[1]
        if tipo == "escena_total":
            return len(j.escena) + len(r.escena) >= c[1]
        if tipo == "esta_ap_min":
            return fuente is not None and fuente.ap >= c[1]
        if tipo == "debajo_total":
            return sum(len(x.debajo) for x in j.escena) >= c[1]
        if tipo == "hay_en_escena_ambos":
            return any(self._encaja(x, c[1], fuente, jugador, ctx) for x in j.escena + r.escena)
        if tipo == "caso_otro_color":
            return bool(set(j.caso.defn.colores) - set(c[1]))
        if tipo == "caso_nombre":
            return any(self._mismo_nombre(self.nombre_ja(j.caso), n) for n in c[1])
        if tipo == "pruebas_suma":
            return len(j.pruebas) + len(r.pruebas) >= c[1]
        if tipo in ("guardia_filtro", "ganador_contacto", "disfrazado_por"):
            u = ctx.get({"guardia_filtro": "guardia", "ganador_contacto": "ganador", "disfrazado_por": "disfraz"}[tipo])
            return u is not None and self._encaja(self.p.carta(u), c[1], fuente, jugador, ctx)
        if tipo == "objetivo_ap_menor":
            u = self.p.usos.get(("objetivo_accion",))
            return u is not None and fuente is not None and fuente.ap - self.p.carta(u).ap >= c[1]
        if tipo == "sin_entradas":
            return j.entradas_turno == 0
        if tipo == "rafaga_turno":
            return bool(self.p.usos.get(("rafaga", j.idx)))
        if tipo == "en_descarte_max":
            return sum(1 for x in j.descarte if self._encaja(x, c[1], fuente, jugador, ctx)) <= c[2]
        if tipo == "debajo_esta_n":
            return fuente is not None and sum(1 for x in fuente.debajo
                                              if self._encaja(x, c[1], fuente, jugador, ctx)) >= c[2]
        if tipo == "no_hay_rival":
            return not any(self._encaja(x, c[1], fuente, jugador, ctx) for x in r.escena)
        if tipo == "n_ultimas":
            return bool(ctx.get("hecho")) and len(ctx.get("ultimas", [])) >= c[1]
        if tipo == "accion_hecha_esta":
            return fuente is not None and bool(self.p.usos.get(("accion_hecha", fuente.uid)))
        if tipo == "en_pruebas":
            return sum(1 for x in j.pruebas if self._encaja(x, c[1], fuente, jugador, ctx)) >= c[2]
        if tipo == "reemplazada":
            u = ctx.get("reemplazada")
            return u is not None and self._encaja(self.p.carta(u), c[1], fuente, jugador, ctx)
        if tipo == "gano_contacto":
            return fuente is not None and bool(self.p.usos.get(("gano_contacto", fuente.uid))) \
                and fuente in self.j(fuente.dueno).escena
        if tipo == "rival_contacto":
            ct = self.p.contacto
            if ct is None or fuente is None or fuente.uid not in (ct.atacante, ct.defensor):
                return False
            otro = self.p.carta(ct.defensor if fuente.uid == ct.atacante else ct.atacante)
            return self._encaja(otro, c[1], fuente, jugador, ctx)
        if tipo == "nombres_presentes":
            zonas = list(j.escena) + (list(j.zona_companero) if c[2] else [])
            return all(any(self._mismo_nombre(n, x) for z in zonas for x in self.nombres_de(z)) for n in c[1])
        if tipo == "objetivo_accion":
            u = self.p.usos.get(("objetivo_accion",))
            return u is not None and self._encaja(self.p.carta(u), c[1], fuente, jugador, ctx)
        if tipo == "janken":
            return ctx.get("janken") == c[1]
        if tipo == "file_arriba_rival":
            return bool(r.file) and self._encaja(r.file[-1], c[1], fuente, jugador, ctx)
        if tipo == "en_zona_companero":
            return sum(1 for x in j.zona_companero if self._encaja(x, c[1], fuente, jugador, ctx)) >= c[2]
        if tipo == "por_contacto":
            return bool(ctx.get("por_contacto"))
        if tipo == "descubierta":
            return sum(1 for u in ctx.get("descubiertas", [])
                       if self._encaja(self.p.carta(u), c[1], fuente, jugador, ctx)) >= c[2]
        if tipo == "afectadas":
            return sum(1 for u in ctx.get("retiradas", []) if self._encaja(self.p.carta(u), c[1], fuente, jugador, ctx)) >= c[2]
        if tipo == "distintos":
            nombres = {self.nombre_ja(x) for x in j.escena if self._encaja(x, c[1], fuente, jugador, ctx)}
            return len(nombres) >= c[2]
        if tipo == "todos_escena":
            return bool(j.escena) and all(self._encaja(x, c[1], fuente, jugador, ctx) for x in j.escena)
        if tipo == "escena_max":
            return len(j.escena) <= c[1]
        if tipo == "mano_rival":
            return len(r.mano) >= c[1]
        if tipo == "hecho_nombre":
            u = ctx.get("ultima")
            return u is not None and self._encaja(p.carta(u), c[1], fuente, jugador, ctx)
        if tipo == "hecho_nivel":
            u = ctx.get("ultima")
            return u is not None and p.carta(u).nivel >= c[1]
        if tipo == "por_efecto":
            return fuente is not None and fuente.por_efecto
        if tipo == "revelada":
            u = ctx.get("revelada")
            return u is not None and self._encaja(p.carta(u), c[1], fuente, jugador, ctx)
        if tipo == "objetivo_irrupcion":
            u = ctx.get("objetivo")
            return u is not None and self._encaja(p.carta(u), c[1], fuente, jugador, ctx)
        return True   # condición que el intérprete no reconoce: no bloquea

    # ------------------------------------------------------------ disparos y cola (p. 22)

    def _disparar(self, clase: str, c: Carta, evento: str = "", ctx: dict | None = None,
                  opcional: bool = False):
        """Añade a la cola las habilidades de c de esa clase cuyas condiciones se cumplen."""
        for h in self.habs(c):
            if h.clase != clase or (evento and h.evento != evento):
                continue
            if not self._cumple(h.condiciones, c.dueno, c, ctx or {}):
                continue
            if h.limite is not None and self.p.usos.get((c.uid, h.indice), 0) >= h.limite:
                continue
            self.p.cola.append(Disparo(c.uid, h.indice, c.dueno, dict(ctx or {}), opcional))
            self._log(f"Se dispara una habilidad de {self.nombre(c)}.")

    def _emitir(self, evento: str, c: Carta | None, jugador: int | None = None):
        """Disparos genéricos («自分の現場にいる…がアクションしたとき» y similares): mira las
        habilidades de todas las cartas en juego cuyo sujeto encaje con lo que ha pasado."""
        if jugador is None and c is not None:
            jugador = c.dueno
        if evento == H.EV_FIN_ACCION:
            for k in [k for k in self.p.usos if k and k[0] == "bloqueo_accion"]:
                del self.p.usos[k]
        for r in list(self.p.usos.get(("retardados",), [])):
            x = self.p.carta(r["fuente"])
            if r["evento"] != evento:
                continue
            falso = Carta(-1, x.defn, r["jugador"]) if x.dueno != r["jugador"] else x
            if self._sujeto_encaja(r["sujeto"], falso, c, jugador):
                if r["una_vez"]:
                    self.p.usos[("retardados",)].remove(r)
                self.p.pila.insert(0, Ejecucion(x.uid, r["jugador"], list(r["pasos"]), self.nombre(x),
                                                ctx={"hecho": True, "ultima": c.uid if c else None}))
        portadores = []
        for j in self.p.jugadores:
            portadores += list(j.escena) + [j.caso] + list(j.zona_companero)
        if c is not None and c not in portadores:
            portadores.append(c)        # p. ej. un Personaje que acaba de salir de escena
        for x in portadores:
            for h in self.habs(x):
                if h.clase != H.DISPARO or h.evento != evento or h.sujeto is None:
                    continue
                if x in self.j(x.dueno).zona_companero and not h.zona_companero:
                    continue
                if not self._sujeto_encaja(h.sujeto, x, c, jugador):
                    continue
                if not self._cumple(h.condiciones, x.dueno, x, {}):
                    continue
                if h.limite is not None and self.p.usos.get((x.uid, h.indice), 0) >= h.limite:
                    continue
                ctx = {"provocador": c.uid, "ultima": c.uid} if c is not None else {}
                self.p.cola.append(Disparo(x.uid, h.indice, x.dueno, ctx))
                self._log(f"Se dispara una habilidad de {self.nombre(x)}.")

    def _sujeto_encaja(self, s: dict, x: Carta, c: Carta | None, jugador: int | None) -> bool:
        if s.get("dormido") and (c is None or c.estado != DORMIDO):
            return False
        if "lado_carta" in s or ("jugador" in s and s.get("esta")):
            if jugador != x.dueno or c is None:
                return False
            if s.get("esta"):
                return c is x
            if (c.dueno == x.dueno) != (s["lado_carta"] == "propio"):
                return False
            return self._encaja(c, s["filtro"], x, x.dueno, {})
        if s.get("jugador_contacto"):        # «…のコンタクト中に自分が【カットイン】を使用したとき»
            if jugador != x.dueno:
                return False
            en = self._en_accion()
            if s.get("esta") and x.uid in en:
                return True
            return "lado" in s and any(self.p.carta(u).dueno == x.dueno and
                                       self._encaja(self.p.carta(u), s["filtro"], x, x.dueno, {}) for u in en)
        if "jugador" in s:
            if (jugador == x.dueno) != (s["jugador"] == "propio"):
                return False
            return "filtro" not in s or (c is not None and self._encaja(c, s["filtro"], x, x.dueno, {}))
        if c is None:
            return False
        if s.get("esta") and c is x:
            return True
        if "lado" not in s:
            return False
        if (c.dueno == x.dueno) != (s["lado"] == "propio"):
            return False
        if s.get("excluir") and c is x:
            return False
        return self._encaja(c, s["filtro"], x, x.dueno, {})

    def _esperar(self, pend: Pendiente):
        """Deja una decisión básica para cuando se hayan resuelto los efectos pendientes."""
        if self.p.cola or self.p.pila:
            self.p.diferida = ("pendiente", pend)
        else:
            self.p.pendiente = pend

    def efectos_en_curso(self) -> bool:
        return bool(self.p.cola or self.p.pila)

    def _procesar(self):
        """Resuelve pasos hasta que alguien tenga que decidir o no quede nada."""
        p = self.p
        for _ in range(10_000):
            self._recalcular()
            if p.ganador is not None or p.pendiente is not None:
                return
            if p.pila:
                e = p.pila[-1]
                if e.i >= len(e.pasos):
                    p.pila.pop()
                    self._fin_ejecucion(e)
                    continue
                paso = e.pasos[e.i]
                e.i += 1
                fuente = p.carta(e.fuente)
                if not self._cumple(paso.get("si"), e.jugador, fuente, e.ctx):
                    continue
                fn = getattr(self, "_ef_" + paso["op"], None)
                if fn is None:
                    self._ef_manual(e, {"op": "manual", "texto": str(paso)})
                else:
                    fn(e, paso)
                    self._mr_revisar()
                continue
            if p.cola:
                # p. 22: primero las del jugador del turno
                d = next((x for x in p.cola if x.jugador == p.activo), p.cola[0])
                p.cola.remove(d)
                self._iniciar_disparo(d)
                continue
            if p.diferida:
                tipo, dato = p.diferida
                p.diferida = None
                if tipo == "pendiente":
                    p.pendiente = dato
                elif tipo == "fin_turno":
                    self._cerrar_turno()
                elif tipo == "resolver_contacto":
                    self._resolver_contacto()
                continue
            return

    def _iniciar_disparo(self, d: Disparo):
        c = self.p.carta(d.uid)
        h = self.hab(c, d.indice)
        if h is None:
            return
        if h.limite is not None:
            k = (c.uid, h.indice)
            if self.p.usos.get(k, 0) >= h.limite:
                return
            self.p.usos[k] = self.p.usos.get(k, 0) + 1
        pasos = list(h.pasos)
        if d.opcional:
            pasos = [{"op": "preguntar", "texto": "【ヒラメキ】"}] + [dict(x, si=list(x.get("si", [])) + [("hecho",)])
                                                                   for x in pasos]
        self._log(f"Se resuelve la habilidad de {self.nombre(c)}.")
        self.p.pila.append(Ejecucion(c.uid, d.jugador, pasos, self._titulo(c, h),
                                     ctx=dict(d.ctx, hecho=True, indice=h.indice)))

    def _titulo(self, c: Carta, h: H.Habilidad) -> str:
        return f"{self.nombre(c)} · {h.texto}"

    def _fin_ejecucion(self, e: Ejecucion):
        """Al terminar: las cartas vistas vuelven al mazo y el Evento usado va a su sitio."""
        j = self.j(e.jugador)
        for u in e.ctx.pop("vistas", []):
            j.mazo.append(self.p.carta(u))     # sin elegir: vuelven arriba en el mismo orden
        if e.ctx.get("reveladas"):
            self._ef_fin_revelar(e, {})
        ev = e.ctx.get("evento")
        if ev is not None:
            c = self.p.carta(ev)
            if not e.ctx.get("fijado"):
                c.limpiar()
                self.j(c.dueno).descarte.append(c)

    # ------------------------------------------------------------ elecciones

    def _pedir(self, e: Ejecucion, quien: int, datos: dict):
        datos = dict(datos, fuente=e.fuente, titulo=e.titulo, indice=e.ctx.get("indice"))
        self.p.pendiente = Pendiente("efecto", quien, datos)
        e.ctx["espera"] = datos

    def _a_elegir(self, a: A.Elegir):
        p = self.p
        pend = p.pendiente
        if not p.pila:
            raise self.Error("No hay ningún efecto en curso.")
        e = p.pila[-1]
        d = pend.datos
        modo = d["modo"]
        if modo == "elegir":
            uids = tuple(a.uids)
            if len(set(uids)) != len(uids) or any(u not in d["opciones"] for u in uids):
                raise self.Error("Esa carta no se puede elegir para este efecto.")
            if not d["min"] <= len(uids) <= d["max"]:
                raise self.Error(f"Elige entre {d['min']} y {d['max']} cartas.")
            if d.get("suma_nivel") is not None and sum(p.carta(u).defn.nivel for u in uids) > d["suma_nivel"]:
                raise self.Error(f"La suma de niveles no puede pasar de {d['suma_nivel']}.")
            if d.get("distintos") and not self._distintos_ok(d["distintos"], uids):
                raise self.Error("Las cartas elegidas deben ser distintas (nombre o nivel).")
            p.pendiente = None
            getattr(self, "_tras_" + d["tras"])(e, d, [p.carta(u) for u in uids])
        elif modo in ("si_no", "opcion", "manual", "numero", "nombre"):
            n = len(d.get("opciones", [])) or 2
            if modo in ("si_no", "manual"):
                n = 2
            if not 0 <= a.opcion < n:
                raise self.Error("Opción no válida.")
            p.pendiente = None
            getattr(self, "_tras_" + d["tras"])(e, d, a.opcion)
        self._procesar()

    def _distintos_ok(self, que: str, uids) -> bool:
        if que == "nivel":
            vals = [self.p.carta(u).defn.nivel for u in uids]
        else:
            vals = [self.nombre_ja(self.p.carta(u)) for u in uids]
        return len(set(vals)) == len(vals)

    def legales_efecto(self) -> list:
        d = self.p.pendiente.datos
        q = self.p.pendiente.jugador
        if d["modo"] == "elegir":
            ops, out = d["opciones"], []
            for n in range(d["min"], d["max"] + 1):
                combos = list(combinations(ops, n))
                if d.get("suma_nivel") is not None:
                    combos = [x for x in combos if sum(self.p.carta(u).defn.nivel for u in x) <= d["suma_nivel"]]
                if d.get("distintos"):
                    combos = [x for x in combos if self._distintos_ok(d["distintos"], x)]
                out += [A.Elegir(q, tuple(x)) for x in combos[:60]]
            return out
        if d["modo"] in ("si_no",):
            return [A.Elegir(q, (), 1), A.Elegir(q, (), 0)]
        if d["modo"] == "manual":
            return [A.Elegir(q, (), 1)]
        if d["modo"] == "nombre":
            return [A.Elegir(q, (), i) for i in self._nombres_probables(d)]
        return [A.Elegir(q, (), i) for i in range(len(d["opciones"]))]

    def _nombres_probables(self, d) -> list:
        """Para jugar sin interfaz (IA, pruebas): nombres de cartas del rival que están a la vista
        y algunos más; nunca mira cartas ocultas."""
        ops = d["opciones"]
        q = self.p.pendiente.jugador
        r = self.j(self.p.rival(q))
        vistos = []
        for c in r.escena + r.descarte + r.file:
            k = self.rasgos(c) if d.get("clase") == "rasgo" else [self.nombre_ja(c)]
            vistos += [x for x in k if x in ops]
        idx = [ops.index(x) for x in dict.fromkeys(vistos)][:20]
        return idx or list(range(min(10, len(ops))))

    # ------------------------------------------------------------ pasos (una función por regla)

    def _quien(self, e: Ejecucion, paso: dict) -> int:
        return self.p.rival(e.jugador) if paso.get("quien") == "rival" else e.jugador

    def _ef_manual(self, e: Ejecucion, paso: dict):
        """Lo que el intérprete no entiende: se muestra y el jugador lo aplica a mano."""
        self._pedir(e, e.jugador, {"modo": "manual", "texto": paso["texto"], "tras": "nada"})

    def _tras_nada(self, e, d, valor):
        pass

    def _ef_robar(self, e, paso):
        j = self.j(self._quien(e, paso))
        self._robar(j, paso["n"])
        self._log(f"Jugador {j.idx + 1} roba {paso['n']} carta(s).")

    def _ef_robar_fondo(self, e, paso):
        j = self.j(e.jugador)
        for _ in range(paso["n"]):
            if j.mazo:
                j.mano.append(j.mazo.pop(0))

    def _ef_robar_hasta(self, e, paso):
        j = self.j(e.jugador)
        e.ctx["robadas"] = max(0, paso["n"] - len(j.mano))
        if len(j.mano) < paso["n"]:
            self._robar(j, paso["n"] - len(j.mano))

    def _ef_todas(self, e, paso):
        lado = paso.get("lado", "ambos")
        fuente = self.p.carta(e.fuente)
        for j in self.p.jugadores:
            if lado == "propio" and j.idx != e.jugador or lado == "rival" and j.idx == e.jugador:
                continue
            for c in list(j.escena):
                if self._encaja(c, paso.get("filtro", {"tipo": "personaje"}), fuente, e.jugador, e.ctx):
                    self._hacer(e, paso, c)

    def _ef_file_a_mano(self, e, paso):
        j = self.j(e.jugador)
        for _ in range(min(paso["n"], len(j.file))):
            j.mano.append(j.file.pop())
        e.ctx["hecho"] = True

    def _ef_ganar_pruebas(self, e, paso):
        self._ganar_pruebas(self.j(self._quien(e, paso)), paso["n"])

    def _ef_moler(self, e, paso):
        j = self.j(self._quien(e, paso))
        paso = dict(paso, n=min(paso["n"], len(j.mazo)) if paso["n"] >= 999 else paso["n"])
        for _ in range(paso["n"]):
            c = self._sacar_mazo(j)
            if c is None:
                break
            c.limpiar()
            j.descarte.append(c)
            e.ctx.setdefault("retiradas", []).append(c.uid)
        self._log(f"Jugador {j.idx + 1} retira {paso['n']} carta(s) de arriba del mazo.")

    def _ef_barajar(self, e, paso):
        self.p.rng.shuffle(self.j(e.jugador).mazo)

    def _ef_companero(self, e, paso):
        c = self.j(self._quien(e, paso)).companero
        getattr(self, "_hacer_" + paso["accion"])(e, paso, c)

    def _ef_ganar(self, e, paso):
        self._fin(e.jugador, f"Efecto de {self.nombre(self.p.carta(e.fuente))}.")

    def _ef_ver_mano_rival(self, e, paso):
        r = self.j(self.p.rival(e.jugador))
        self._log("Mano del rival: " + ", ".join(self.nombre(c) for c in r.mano) if r.mano else "La mano rival está vacía.")

    def _ef_sin_pista(self, e, paso):
        self.j(e.jugador).sin_pista = True

    def _ef_preguntar(self, e, paso):
        self._pedir(e, e.jugador, {"modo": "si_no", "texto": paso.get("texto", ""), "tras": "preguntar",
                                   "inspiracion": paso.get("texto") == "【ヒラメキ】"})

    def _tras_preguntar(self, e, d, valor):
        e.ctx["hecho"] = bool(valor)

    def _ef_modo(self, e, paso):
        if paso.get("todas_si") and self._cond(paso["todas_si"], e.jugador, self.p.carta(e.fuente), e.ctx):
            e.pasos[e.i:e.i] = [x for o in paso["opciones"] for x in o["pasos"]]
            return
        e.ctx["modo_paso"] = paso
        self._pedir(e, e.jugador, {"modo": "opcion", "texto": "", "tras": "modo",
                                   "opciones": [o["texto"] for o in paso["opciones"]]})

    def _tras_modo(self, e, d, valor):
        paso = e.ctx.pop("modo_paso")
        e.pasos[e.i:e.i] = list(paso["opciones"][valor]["pasos"])

    # -- mano
    def _ef_descartar_mano(self, e, paso):
        q = self._quien(e, paso)
        j = self.j(q)
        f = paso.get("filtro")
        ops = [c for c in j.mano if f is None or self._encaja(c, f, None, q, e.ctx)]
        n = min(paso["n"], len(ops))
        e.ctx["hecho"] = n > 0 or paso["n"] == 0
        if n == 0:
            return
        if len(ops) == n:
            self._tras_descartar(e, {}, ops)
            return
        self._pedir(e, q, {"modo": "elegir", "opciones": [c.uid for c in ops], "min": n, "max": n,
                           "texto": f"Retira {n} carta(s) de la mano.", "tras": "descartar", "zona": "mano"})

    def _tras_descartar(self, e, d, cartas):
        for c in cartas:
            j = self.j(c.dueno)
            j.mano.remove(c)
            j.descarte.append(c)
            e.ctx.setdefault("retiradas", []).append(c.uid)
            self._log(f"Jugador {j.idx + 1} retira {self.nombre(c)} de la mano.")
        e.ctx["hecho"] = bool(cartas)

    # -- la propia carta
    def _preguntar_o(self, e, paso, uids):
        e.ctx["o_verbos"] = (paso, uids)
        self._pedir(e, e.jugador, {"modo": "opcion", "tras": "o_verbos", "texto": "",
                                   "opciones": [self._describir_verbo(v) for v in paso["opciones"]],
                                   "verbos": [v.get("accion") for v in paso["opciones"]], "cartas": list(uids)})

    def _ef_esta(self, e, paso):
        c = self.p.carta(e.fuente)
        if paso.get("accion") == "o":
            self._preguntar_o(e, paso, [c.uid])
            return
        self._hacer(e, paso, c)

    def _ef_ultima(self, e, paso):
        if paso.get("accion") == "o":
            uids = e.ctx.get("ultimas") or ([e.ctx["ultima"]] if e.ctx.get("ultima") is not None else [])
            if uids:
                self._preguntar_o(e, paso, uids)
            return
        for u in e.ctx.get("ultimas") or ([e.ctx["ultima"]] if e.ctx.get("ultima") is not None else []):
            self._hacer(e, paso, self.p.carta(u))

    def _ef_poner_debajo_esta(self, e, paso):
        c = self.p.carta(e.fuente)
        self._poner_debajo(self.j(e.jugador), c, paso["n"])

    def _ef_quitar_debajo_esta(self, e, paso):
        c = self.p.carta(e.fuente)
        j = self.j(c.dueno)
        for _ in range(min(paso["n"], len(c.debajo))):
            d = c.debajo.pop()
            d.limpiar()
            j.descarte.append(d)

    # -- costes
    def _ef_voltear_pruebas(self, e, paso):
        j = self.j(self._quien(e, paso))
        if paso.get("n_ctx"):
            paso = dict(paso, n=len(e.ctx.get("ultimas", [])) if e.ctx.get("hecho") else 0)
        abajo = [c for c in j.pruebas if not c.boca_arriba]
        if paso.get("o_mas") and len(abajo) > paso["n"]:
            ops = [str(k) for k in range(paso["n"], len(abajo) + 1)]
            self._pedir(e, e.jugador, {"modo": "opcion", "opciones": ops, "tras": "voltear",
                                       "texto": "¿Cuántas Pruebas pones boca arriba?"})
            e.ctx["voltear_min"] = paso["n"]
            return
        self._voltear(e, j, paso["n"])

    def _tras_voltear(self, e, d, valor):
        self._voltear(e, self.j(e.jugador), e.ctx.pop("voltear_min") + valor)

    def _voltear(self, e, j, n):
        hechas = 0
        for c in reversed(j.pruebas):
            if hechas >= n:
                break
            if not c.boca_arriba:
                c.boca_arriba = True
                hechas += 1
        e.ctx["coste_n"] = hechas
        self.p.usos[("volteadas", j.idx)] = [c.uid for c in j.pruebas if c.boca_arriba][-hechas:] if hechas else []
        self._log(f"Jugador {j.idx + 1} pone {hechas} Prueba(s) boca arriba.")

    def _ef_perder_pruebas_nivel(self, e, paso):
        j = self.j(e.jugador)
        for _ in range(min(self.nivel_caso(j), len(j.pruebas))):
            j.descarte.append(j.pruebas.pop())

    def _ef_perder_file(self, e, paso):
        j = self.j(e.jugador)
        for _ in range(min(paso["n"], len(j.file))):
            c = j.file.pop()
            j.descarte.append(c)

    # -- mirar / revelar el mazo
    def _ef_mirar(self, e, paso):
        j = self.j(e.jugador)
        vistas = []
        for _ in range(min(paso["n"], len(j.mazo))):
            vistas.append(j.mazo.pop())
        e.ctx["vistas"] = [c.uid for c in vistas]
        self._log(f"Jugador {j.idx + 1} mira las {len(vistas)} primeras cartas de su mazo.")

    def _ef_tomar_vistas(self, e, paso):
        vistas = [self.p.carta(u) for u in e.ctx.get("vistas", [])]
        ops = [c for c in vistas if self._encaja(c, paso["filtro"], None, e.jugador, e.ctx)]
        e.ctx["resto"] = paso.get("resto")
        e.ctx["tomar_destino"] = (paso.get("destino", "mano"), paso.get("dormido", False))
        maximo = min(paso["max"], len(ops))
        if maximo == 0:
            self._tras_tomar(e, {}, [])
            return
        self._pedir(e, e.jugador, {"modo": "elegir", "opciones": [c.uid for c in ops], "min": min(paso["min"], maximo),
                                   "max": maximo, "texto": "Elige qué cartas añades a la mano.",
                                   "tras": "tomar", "zona": "vistas",
                                   "vistas": [c.uid for c in vistas]})

    def _tras_tomar(self, e, d, cartas):
        j = self.j(e.jugador)
        destino, dormido = e.ctx.pop("tomar_destino", ("mano", False))
        vistas = [self.p.carta(u) for u in e.ctx.pop("vistas", [])]
        resto = [c for c in vistas if c not in cartas]
        for c in cartas:
            if destino == "entrar" and c.defn.tipo == PERSONAJE:
                self._entrar_por_efecto(e, c, dormido)
            else:
                j.mano.append(c)
                self._log(f"Jugador {j.idx + 1} añade {self.nombre(c)} a la mano.")
        if e.ctx.get("resto") is None:
            e.ctx["vistas"] = [c.uid for c in resto]    # un paso posterior dice qué hacer con ellas
        else:
            self._dejar_resto(j, resto, e.ctx["resto"])
            if e.ctx["resto"] == "descarte":
                e.ctx["ultimas_suma"] = [c.uid for c in resto]
        e.ctx["hecho"] = bool(cartas)
        e.ctx["ultima"] = cartas[-1].uid if cartas else None

    def _dejar_resto(self, j, cartas, destino):
        if destino == "descarte":
            j.descarte.extend(cartas)
        elif destino == "arriba":
            j.mazo.extend(reversed(cartas))
        else:
            for c in cartas:
                j.mazo.insert(0, c)

    def _ef_investigar(self, e, paso):
        """〚捜査X〛 (p. 25): el rival muestra X cartas de arriba de su mazo y las pone abajo;
        son las cartas «descubiertas» para el resto del efecto."""
        r = self.j(self.p.rival(e.jugador))
        vistas = [r.mazo.pop() for _ in range(min(paso["n"], len(r.mazo)))]
        for c in vistas:
            r.mazo.insert(0, c)
        e.ctx["descubiertas"] = [c.uid for c in vistas]
        self._log("Investigación: " + (", ".join(self.nombre(c) for c in vistas) or "no hay cartas") + ".")

    def _ef_declarar_nombre(self, e, paso):
        """«カード名を1つ指定する» / «〚特徴〛を1つ指定する»: el jugador elige de la lista."""
        if paso["clase"] == "lista":
            opciones = list(paso["lista"])
        else:
            opciones = list(self.p.nombres.get(paso["clase"], []))
        if not opciones:
            e.ctx["nombre_declarado"] = ""
            return
        e.ctx["nombres_opciones"] = opciones
        self._pedir(e, e.jugador, {"modo": "nombre", "opciones": opciones, "clase": paso["clase"],
                                   "texto": "", "tras": "nombre"})

    def _tras_nombre(self, e, d, valor):
        e.ctx["nombre_declarado"] = e.ctx.pop("nombres_opciones")[valor]
        self._log(f"Se nombra: {e.ctx['nombre_declarado']}.")

    def _ef_file_rival_cambio(self, e, paso):
        r = self.j(self.p.rival(e.jugador))
        for _ in range(min(paso["n"], len(r.file))):
            c = r.file.pop()
            c.limpiar()
            r.descarte.append(c)
            e.ctx.setdefault("retiradas", []).append(c.uid)
            self._log(f"Se retira {self.nombre(c)} del FILE del rival.")
        for _ in range(paso["m"]):
            c = self._sacar_mazo(r)
            if c is None:
                break
            c.limpiar()
            r.file.append(c)

    def _ef_por_cada(self, e, paso):
        """«…1枚につき、…»: copia los pasos multiplicando sus cantidades."""
        cuantas = len(self.candidatos(e, dict(paso, accion=""))) // max(1, paso["cada"])
        if cuantas <= 0:
            e.ctx["hecho"] = False
            return
        nuevos = []
        for x in paso["pasos"]:
            y = dict(x)
            if "n" in y:
                y["n"] = y["n"] * cuantas
            if "valor" in y:
                y["valor"] = y["valor"] * cuantas
            if "max" in y:
                y["max"] = y["max"] * cuantas
            nuevos.append(y)
        e.pasos[e.i:e.i] = nuevos

    def _ef_pruebas_a_mano(self, e, paso):
        j = self.j(e.jugador)
        n = min(paso["n"], len(j.pruebas))
        for _ in range(n):
            j.mano.append(j.pruebas.pop())
        e.ctx["hecho"] = n > 0

    def _ef_mano_a_pruebas(self, e, paso):
        j = self.j(e.jugador)
        n = min(paso["n"], len(j.mano))
        if n == 0:
            return
        self._pedir(e, e.jugador, {"modo": "elegir", "opciones": [c.uid for c in j.mano], "min": n, "max": n,
                                   "texto": "", "tras": "mano_a_pruebas", "zona": "mano"})

    def _tras_mano_a_pruebas(self, e, d, cartas):
        j = self.j(e.jugador)
        for c in cartas:
            j.mano.remove(c)
            c.limpiar()
            j.pruebas.append(c)
        self._log(f"Jugador {j.idx + 1} pone {len(cartas)} carta(s) de la mano como Prueba boca abajo.")

    def _ef_resto_vistas(self, e, paso):
        j = self.j(e.jugador)
        self._dejar_resto(j, [self.p.carta(u) for u in e.ctx.pop("vistas", [])], paso["destino"])

    def _ef_descartar_azar(self, e, paso):
        j = self.j(self._quien(e, paso))
        for _ in range(min(paso["n"], len(j.mano))):
            c = self.p.rng.choice(j.mano)
            j.mano.remove(c)
            j.descarte.append(c)
            e.ctx.setdefault("retiradas", []).append(c.uid)
            self._log(f"Jugador {j.idx + 1} retira al azar {self.nombre(c)} de la mano.")

    def _ef_descarte_a_mazo(self, e, paso):
        j = self.j(self._quien(e, paso))
        for c in j.descarte:
            c.limpiar()
            j.mazo.insert(0, c)
        j.descarte.clear()

    def _ef_bloquear(self, e, paso):
        clave = "bloqueo_accion" if paso.get("hasta") == "accion" else "bloqueo"
        for que in paso["que"]:
            self.p.usos[(clave, self.p.rival(e.jugador), que)] = 1

    def _ef_bloquear_propio(self, e, paso):
        self.p.usos[("bloqueo", e.jugador, paso["que"])] = 1

    def _ef_objetivo_accion(self, e, paso):
        u = self.p.usos.get(("objetivo_accion",))
        if u is None:
            return
        c = self.p.carta(u)
        if self._zona_de(c) == "escena":
            getattr(self, "_hacer_" + paso["accion"])(e, paso, c)

    def _hacer_varios(self, e, paso, c):
        for v in paso["verbos"]:
            getattr(self, "_hacer_" + v["accion"])(e, v, c)

    def _hacer_contacto_previo(self, e, paso, c):
        previas = e.ctx.get("ultimas_previas") or []
        if not previas or self.p.contacto is not None:
            return
        rival = self.p.carta(previas[0])
        if c in self.j(c.dueno).escena and rival in self.j(rival.dueno).escena:
            self._iniciar_contacto(c, rival)

    def _ef_revelar_mano(self, e, paso):
        j = self.j(e.jugador)
        ops = [c for c in j.mano if self._encaja(c, paso["filtro"], None, j.idx, e.ctx)]
        if len(ops) < paso["n"]:
            e.ctx["hecho"] = False
            return
        self._pedir(e, e.jugador, {"modo": "elegir", "opciones": [c.uid for c in ops], "min": paso["n"],
                                   "max": paso["n"], "texto": "", "tras": "revelar_mano", "zona": "mano"})

    def _tras_revelar_mano(self, e, d, cartas):
        self._log("Se muestra: " + ", ".join(self.nombre(c) for c in cartas))
        e.ctx["hecho"] = True
        e.ctx["ultima"] = cartas[-1].uid if cartas else None

    def _ef_revelar_hasta(self, e, paso):
        j = self.j(e.jugador)
        reveladas = e.ctx.setdefault("reveladas", [])
        while j.mazo:
            c = j.mazo.pop()
            if self._encaja(c, paso["filtro"], None, e.jugador, e.ctx):
                self._log(f"Jugador {j.idx + 1} revela {self.nombre(c)}.")
                e.ctx["hecho"], e.ctx["ultima"] = True, c.uid
                if paso["destino"] == "mano":
                    j.mano.append(c)
                else:
                    self._entrar_por_efecto(e, c)
                return
            reveladas.append(c.uid)
        e.ctx["hecho"] = False
        self._log("No sale ninguna carta que cumpla la condición.")

    def _ef_fin_revelar(self, e, paso):
        j = self.j(e.jugador)
        for u in e.ctx.pop("reveladas", []):
            j.mazo.insert(0, self.p.carta(u))
        self.p.rng.shuffle(j.mazo)

    def _ef_revelar(self, e, paso):
        j = self.j(self._quien(e, paso))
        if j.mazo:
            c = j.mazo[0] if paso.get("fondo") else j.mazo[-1]
            e.ctx["revelada"] = c.uid
            self._log(f"Jugador {j.idx + 1} revela {self.nombre(c)}.")

    def _ef_revelada_destino(self, e, paso):
        u = e.ctx.get("revelada")
        if u is None or (paso.get("otra") and e.ctx.get("revelada_movida")):
            return
        c = self.p.carta(u)
        j = self.j(c.dueno)
        if paso["destino"] == "arriba_o_fondo":
            e.ctx["arriba_o_fondo"] = [c.uid]
            self._pedir(e, e.jugador, {"modo": "opcion", "tras": "arriba_o_fondo", "texto": "", "cartas": list(e.ctx.get("arriba_o_fondo", [])),
                                       "opciones": ["Arriba del mazo", "Fondo del mazo"]})
            return
        if c not in j.mazo:
            return
        j.mazo.remove(c)
        {"mano": j.mano, "descarte": j.descarte}.get(paso["destino"], None)
        if paso["destino"] == "entrar":
            if c.defn.tipo != PERSONAJE:
                j.mazo.append(c)
                return
            self._entrar_por_efecto(e, c, paso.get("dormido", False))
        elif paso["destino"] == "fondo":
            j.mazo.insert(0, c)
        elif paso["destino"] == "mano":
            j.mano.append(c)
        elif paso["destino"] == "debajo_esta":
            yo = self.p.carta(e.fuente)
            if yo in self.j(yo.dueno).escena:
                c.limpiar()
                yo.debajo.append(c)
            else:
                j.mazo.append(c)
                return
        else:
            j.descarte.append(c)
        e.ctx["revelada_movida"] = True
        e.ctx["hecho"] = True

    # -- elegir cartas (con foco en la interfaz)
    def candidatos(self, e: Ejecucion, paso: dict) -> list[Carta]:
        zona, lado = paso["zona"]
        yo = e.jugador
        jugadores = {"propio": [yo], "rival": [self.p.rival(yo)], "ambos": [yo, self.p.rival(yo)]}[lado]
        fuente = self.p.carta(e.fuente)
        out = []
        for idx in jugadores:
            j = self.j(idx)
            if zona == "escena":
                cartas = j.escena
            elif zona == "pruebas":
                cartas = j.pruebas
            elif zona == "pruebas_arriba":
                cartas = [c for c in j.pruebas if c.boca_arriba]
            elif zona == "pruebas_abajo":
                cartas = [c for c in j.pruebas if not c.boca_arriba]
            elif zona == "debajo":
                cartas = [d for x in j.escena for d in x.debajo]
            elif zona == "debajo_esta":
                cartas = list(fuente.debajo) if idx == yo else []
            elif zona in ("accion", "contacto"):
                cartas = [x for x in j.escena if x.uid in self._en_accion()]
            elif zona == "descarte_companero":
                cartas = j.descarte + j.zona_companero
            elif zona == "mano_descarte":
                cartas = j.mano + j.descarte
            else:
                cartas = getattr(j, zona)
            for c in cartas:
                if idx != yo and c.marca("intocable"):
                    continue    # «相手の能力や効果によって選ばれない»
                if idx != yo and c.marca("intocable_evento") and fuente.defn.tipo == EVENTO:
                    continue
                if zona.startswith("pruebas") or zona in ("debajo", "debajo_esta") and paso["filtro"].get("tipo") == "carta" \
                        or self._encaja(c, paso["filtro"], fuente, yo, e.ctx):
                    if paso.get("accion") == "usar" and c.defn.tipo != EVENTO:
                        continue
                    if paso.get("accion") == "entrar" and c.defn.tipo != PERSONAJE:
                        continue
                    out.append(c)
        # «相手はイベントの効果によってこのキャラを選べる場合、必ず選ぶ»
        if fuente.defn.tipo == EVENTO:
            senuelos = [c for c in out if c.dueno != yo and c.marca("senuelo_evento")]
            if senuelos:
                out = [c for c in out if c.dueno == yo] + senuelos
        return out

    def _en_accion(self) -> set:
        """Personajes que participan en la Acción / Contacto en curso."""
        p = self.p
        out = set()
        if p.contacto is not None:
            out |= {p.contacto.atacante, p.contacto.defensor}
        if p.pendiente is not None and p.pendiente.tipo == "guardia":
            out.add(p.pendiente.datos.get("atacante"))
        if p.diferida and p.diferida[0] == "pendiente" and p.diferida[1] is not None:
            d = p.diferida[1].datos or {}
            out |= {d.get("atacante"), d.get("actor")}
        return {u for u in out if u is not None}

    def _ef_elegir(self, e, paso):
        if "max_por" in paso:          # «…と同じ数まで»
            mp = paso["max_por"]
            n = len(self.candidatos(e, {"zona": mp["zona"], "filtro": mp["filtro"], "accion": ""}))
            paso = dict(paso, max=n)
            paso.pop("max_por")
        ops = self.candidatos(e, paso)
        if "suma_nivel" in paso:
            lim = paso["suma_nivel"]
            e.ctx["suma_nivel"] = self._suma_ultimas(e) if lim == "ultimas" else lim
        else:
            e.ctx.pop("suma_nivel", None)
        e.ctx["distintos"] = paso["filtro"].get("distintos")
        maximo = min(paso["max"], len(ops))
        minimo = min(paso["min"], maximo)
        e.ctx["paso_elegir"] = paso
        if maximo == 0:
            e.ctx["hecho"] = False
            self._log("No hay ninguna carta válida para el efecto.")
            return
        if minimo == maximo == len(ops) and paso["zona"][1] != "ambos" and paso.get("accion") != "mod_o" \
                and "suma_nivel" not in paso and not paso["filtro"].get("distintos"):
            self._tras_elegir(e, {}, ops)    # no hay nada que decidir
            return
        detalle = {k: paso[k] for k in ("campo", "valor", "claves", "hasta", "tipo") if k in paso}
        detalle["tipo"] = paso["filtro"].get("tipo", "carta")
        self._pedir(e, e.jugador, {"modo": "elegir", "opciones": [c.uid for c in ops], "min": minimo,
                                   "max": maximo, "texto": "", "tras": "elegir", "zona": paso["zona"][0],
                                   "accion": paso.get("accion", ""), "detalle": detalle,
                                   "suma_nivel": e.ctx.get("suma_nivel"), "distintos": e.ctx.get("distintos")})

    def _tras_elegir(self, e, d, cartas):
        paso = e.ctx.pop("paso_elegir")
        if paso.get("accion") in ("recibir_ultimas", "contacto_previo"):
            e.ctx["ultimas_previas"] = list(e.ctx.get("ultimas", []))
        e.ctx["hecho"] = bool(cartas)
        e.ctx["ultima"] = cartas[-1].uid if cartas else None
        e.ctx["ultimas"] = [c.uid for c in cartas]
        if paso.get("accion") == "o" and cartas:
            e.ctx["o_verbos"] = (paso, [c.uid for c in cartas])
            self._pedir(e, e.jugador, {"modo": "opcion", "tras": "o_verbos", "texto": "",
                                       "opciones": [self._describir_verbo(v) for v in paso["opciones"]]})
            return
        if paso.get("accion") == "mod_o" and cartas:
            e.ctx["mod_o"] = (paso, [c.uid for c in cartas])
            self._pedir(e, e.jugador, {"modo": "opcion", "tras": "mod_o", "texto": "",
                                       "opciones": [f"{o['campo'].upper()} {o['valor']:+d}" for o in paso["opciones"]]})
            return
        for c in cartas:
            self._hacer(e, paso, c)
            for extra in paso.get("despues", []):
                self._hacer(e, extra, c)
        if e.ctx.get("arriba_o_fondo"):
            self._pedir(e, e.jugador, {"modo": "opcion", "tras": "arriba_o_fondo", "texto": "", "cartas": list(e.ctx.get("arriba_o_fondo", [])),
                                       "opciones": ["Arriba del mazo", "Fondo del mazo"]})

    def _describir_verbo(self, v: dict) -> str:
        nombres = {"dormir": "Dormirla", "aturdir": "Aturdirla", "activar": "Activarla", "retirar": "Retirarla",
                   "fondo_mazo": "Al fondo del mazo", "a_mano": "A la mano", "entrar": "Ponerla en escena"}
        if v["accion"] == "dar_claves":
            return "Darle " + ", ".join(v["claves"])
        if v["accion"] == "mod":
            return f"{v['campo'].upper()} {v['valor']:+d}"
        return nombres.get(v["accion"], v["accion"])

    def _tras_o_verbos(self, e, d, valor):
        paso, uids = e.ctx.pop("o_verbos")
        for u in uids:
            self._hacer(e, paso["opciones"][valor], self.p.carta(u))

    def _hacer_o(self, e, paso, c):
        pass   # se resuelve en _tras_elegir (pregunta cuál)

    def _ef_perder_pruebas(self, e, paso):
        j = self.j(self._quien(e, paso))
        for _ in range(min(paso["n"], len(j.pruebas))):
            c = j.pruebas.pop()
            c.limpiar()
            j.descarte.append(c)
            e.ctx.setdefault("retiradas", []).append(c.uid)

    def _tras_arriba_o_fondo(self, e, d, valor):
        for u in e.ctx.pop("arriba_o_fondo", []):
            c = self.p.carta(u)
            j = self.j(c.dueno)
            if self._zona_de(c) in ("otra", "caso", "companero"):
                continue
            self._quitar_de_zona_ext(j, c)
            c.limpiar()
            if valor == 0:
                j.mazo.append(c)
            else:
                j.mazo.insert(0, c)

    def _tras_mod_o(self, e, d, valor):
        paso, uids = e.ctx.pop("mod_o")
        o = paso["opciones"][valor]
        for u in uids:
            self._hacer(e, {"accion": "mod", "campo": o["campo"], "valor": o["valor"], "hasta": "turno"},
                        self.p.carta(u))

    # ------------------------------------------------------------ lo que se hace a una carta

    def _hacer(self, e: Ejecucion, paso: dict, c: Carta):
        fn = getattr(self, "_hacer_" + paso["accion"], None)
        if fn is None:
            self._ef_manual(e, {"texto": str(paso)})
            return
        fn(e, paso, c)

    def _inmune(self, e, c) -> bool:
        """«相手の能力や効果によってリムーブされず、スリープされず、スタンされない»."""
        if c.marca("inmune_rival") and self.p.carta(e.fuente).dueno != c.dueno:
            self._log(f"{self.nombre(c)} no se ve afectado por efectos del rival.")
            return True
        return False

    def _protegido(self, c, por_rival: bool) -> bool:
        """Evento fijado «…離れるとき、このイベントをリムーブし、そのキャラは…現場に残る»."""
        if not por_rival or not c.marca("protegido_fijada"):
            return False
        for d in c.debajo:
            if d.defn.tipo == EVENTO and any(op.get("marca") == "protegido_fijada"
                                             for h in H.habilidades(d.defn) if h.fijada for op in h.continuas):
                c.debajo.remove(d)
                d.limpiar()
                self.j(d.dueno).descarte.append(d)
                self._log(f"{self.nombre(d)} se retira y {self.nombre(c)} se queda en escena.")
                self._recalcular()
                return True
        return False

    def _hacer_dormir(self, e, paso, c):
        if self._inmune(e, c):
            return
        if c in self.j(c.dueno).escena and c.estado == ACTIVO:
            c.estado = DORMIDO
            self._log(f"{self.nombre(c)} se duerme.")

    def _hacer_aturdir(self, e, paso, c):
        if self._inmune(e, c):
            return
        if c in self.j(c.dueno).escena:
            c.estado = ATURDIDO
            self._log(f"{self.nombre(c)} queda aturdido.")

    def _hacer_activar(self, e, paso, c):
        if c in self.j(c.dueno).escena or c is self.j(c.dueno).companero:
            for _ in range(paso.get("veces", 1)):
                # p. 12: un Personaje aturdido que se activa pasa a dormido
                c.estado = DORMIDO if c.estado == ATURDIDO else ACTIVO
            self._log(f"{self.nombre(c)} pasa a {'dormido' if c.estado == DORMIDO else 'activo'}.")

    def _hacer_retirar(self, e, paso, c):
        j = self.j(c.dueno)
        fuente = self.p.carta(e.fuente)
        if self._zona_de(c) == "escena" and (self._inmune(e, c) or self._protegido(c, fuente.dueno != c.dueno)):
            return
        if c.marca("inmune_evento_rival") and fuente.defn.tipo == EVENTO and fuente.dueno != c.dueno:
            self._log(f"{self.nombre(c)} no puede ser retirado por Eventos del rival.")
            return
        if c in j.escena:
            self._retirar_de_escena(c)
            self._emitir(H.EV_RETIRA_EFECTO, c, e.jugador)
            return
        e.ctx.setdefault("retiradas", []).append(c.uid)
        if c in j.escena:
            self._retirar_de_escena(c)
            return
        zona = self._zona_de(c)
        if zona in ("mano", "pruebas", "zona_companero", "file", "mazo", "debajo"):
            self._quitar_de_zona_ext(j, c)
            c.limpiar()
            j.descarte.append(c)
            self._log(f"{self.nombre(c)} va a la zona de retiradas.")

    def _hacer_fondo_mazo(self, e, paso, c):
        j = self.j(c.dueno)
        zona = self._zona_de(c)
        if zona == "otra" or zona in ("caso", "companero"):
            return
        self._quitar_de_zona_ext(j, c)
        c.limpiar()
        j.mazo.insert(0, c)
        self._log(f"{self.nombre(c)} va al fondo del mazo.")

    def _hacer_a_mano(self, e, paso, c):
        j = self.j(c.dueno)
        zona = self._zona_de(c)
        if zona in ("otra", "caso", "companero", "mano"):
            return
        self._quitar_de_zona_ext(j, c)
        c.limpiar()
        j.mano.append(c)
        self._log(f"{self.nombre(c)} va a la mano de su dueño.")

    def _hacer_a_zona_companero(self, e, paso, c):
        j = self.j(c.dueno)
        if self._zona_de(c) in ("otra", "caso", "companero"):
            return
        self._quitar_de_zona_ext(j, c)
        c.limpiar()
        j.zona_companero.append(c)
        self._log(f"{self.nombre(c)} pasa a la zona de Compañero.")

    def _hacer_a_pruebas(self, e, paso, c):
        j = self.j(c.dueno)
        if self._zona_de(c) not in ("otra", "caso", "companero"):
            self._quitar_de_zona_ext(j, c)
        c.limpiar()
        c.boca_arriba = True
        j.pruebas.append(c)
        if e.ctx.get("evento") == c.uid:
            e.ctx["fijado"] = True     # ya no va a la zona de retiradas
        self._log(f"{self.nombre(c)} pasa a las Pruebas boca arriba.")

    def _hacer_entrar(self, e, paso, c):
        j = self.j(e.jugador)
        if c.dueno != j.idx or c.defn.tipo != PERSONAJE:
            return
        self._quitar_de_zona_ext(j, c)
        self._entrar_por_efecto(e, c, paso.get("dormido", False))

    def _hacer_usar(self, e, paso, c):
        """Usar un Evento de la mano gracias a un efecto (no cuenta como jugar de la mano)."""
        j = self.j(c.dueno)
        if c not in j.mano:
            return
        j.mano.remove(c)
        self._log(f"Jugador {j.idx + 1} usa el Evento {self.nombre(c)}.")
        self._usar_evento(j, c)

    def _hacer_mod(self, e, paso, c):
        valor = paso["valor"] * (e.ctx.get("coste_n", 0) if paso.get("por_coste") else 1)
        hasta = {"turno": HASTA_TURNO, "contacto": HASTA_CONTACTO}.get(paso.get("hasta"), HASTA_TURNO)
        if self._zona_de(c) not in ("escena", "companero"):
            return
        c.mods.append(Mod(paso["campo"], valor, hasta))
        self._log(f"{self.nombre(c)}: {paso['campo'].upper()} {valor:+d}.")

    def _hacer_dar_claves(self, e, paso, c):
        if self._zona_de(c) != "escena":
            return
        for k in paso.get("quitar", []):
            c.mods.append(Mod("sin_clave:" + k, 1, HASTA_TURNO))
        for k, v in paso["claves"].items():
            c.mods.append(Mod("clave:" + k, v, HASTA_TURNO))
        if paso.get("marca"):
            c.mods.append(Mod("marca:" + paso["marca"], 1, HASTA_TURNO))
        if paso.get("hab"):
            c.mods.append(Mod("hab", paso["hab"], HASTA_TURNO))
        self._log(f"{self.nombre(c)} gana: {', '.join(paso['claves'])}.")

    def _hacer_mover_debajo(self, e, paso, c):
        origen = self.p.carta(e.fuente)
        for _ in range(min(paso["n"], len(origen.debajo))):
            c.debajo.append(origen.debajo.pop())
        self._log(f"Se mueven cartas fijadas de {self.nombre(origen)} a {self.nombre(c)}.")

    def _hacer_lp_base(self, e, paso, c):
        if self._zona_de(c) == "escena":
            c.mods.append(Mod("lp", paso["valor"] - c.defn.lp, HASTA_TURNO))

    def _hacer_arriba_o_fondo(self, e, paso, c):
        e.ctx.setdefault("arriba_o_fondo", []).append(c.uid)

    def _ef_anular_prueba_accion(self, e, paso):
        """«相手はこのアクションによって証拠を得られない»: la Prueba que acaba de ganar el rival vuelve
        arriba de su mazo."""
        u = e.ctx.get("prueba_ganada")
        if u is None:
            return
        c = self.p.carta(u)
        r = self.j(c.dueno)
        if c in r.pruebas:
            r.pruebas.remove(c)
            r.mazo.append(c)
            self._log("El rival no gana la Prueba de esta Acción.")

    def _hacer_dar_hab(self, e, paso, c):
        if self._zona_de(c) != "escena":
            return
        hasta = f"fin_turno_de:{self.p.rival(e.jugador)}" if paso.get("hasta") == "turno_rival" else HASTA_TURNO
        c.mods.append(Mod("hab", paso["texto"], hasta))
        self._log(f"{self.nombre(c)} gana una habilidad hasta el fin del turno.")

    def _hacer_recibir_ultimas(self, e, paso, c):
        """Pone debajo de c las cartas elegidas en el paso anterior."""
        for u in e.ctx.get("ultimas_previas", []):
            x = self.p.carta(u)
            j = self.j(x.dueno)
            if x is c or self._zona_de(x) in ("otra", "caso", "companero"):
                continue
            if x in j.escena:
                j.escena.remove(x)
            else:
                self._quitar_de_zona_ext(j, x)
            x.limpiar()
            c.debajo.append(x)
        self._log(f"Se ponen cartas debajo de {self.nombre(c)}.")

    def _hacer_ap_base(self, e, paso, c):
        if self._zona_de(c) == "escena":
            c.mods.append(Mod("ap", paso["valor"] - c.defn.ap, HASTA_TURNO))

    def _ef_ap_objetivo(self, e, paso):
        u = e.ctx.get("objetivo")
        if u is None:
            return
        valor = paso["valor"]
        if paso.get("por_nivel"):
            ult = e.ctx.get("ultima")
            if ult is None or not e.ctx.get("hecho"):
                return
            valor *= self.p.carta(ult).defn.nivel
        c = self.p.carta(u)
        c.mods.append(Mod("ap", valor, HASTA_CONTACTO))
        self._log(f"{self.nombre(c)} AP +{valor}.")

    def _ef_activar_hirameki(self, e, paso):
        j = self.j(e.jugador)
        lista = [self.p.carta(u) for u in self.p.usos.get(("volteadas", e.jugador), [])]
        lista = [c for c in lista if c in j.pruebas and self._encaja(c, paso["filtro"], None, e.jugador, e.ctx)
                 and any(h.clase == H.INSPIRACION for h in H.habilidades(c.defn))]
        if paso.get("max") is not None:
            lista = lista[:paso["max"]]
        for c in lista:
            for h in H.habilidades(c.defn):
                if h.clase == H.INSPIRACION and h.pasos:
                    self.p.pila.append(Ejecucion(c.uid, e.jugador, list(h.pasos), self._titulo(c, h),
                                                 ctx={"hecho": True, "indice": h.indice}))
        e.ctx["hecho"] = bool(lista)

    def _ef_moler_hasta(self, e, paso):
        j = self.j(e.jugador)
        n = min(paso["n"], len(j.mazo))
        self._pedir(e, e.jugador, {"modo": "opcion", "tras": "moler_hasta", "texto": "",
                                   "opciones": [str(k) for k in range(n + 1)]})

    def _tras_moler_hasta(self, e, d, valor):
        j = self.j(e.jugador)
        for _ in range(min(valor, len(j.mazo))):
            j.descarte.append(j.mazo.pop())
        e.ctx["coste_n"] = valor
        e.ctx["hecho"] = valor > 0
        self._log(f"Jugador {j.idx + 1} pone {valor} carta(s) del mazo en la zona de retiradas.")

    def _ef_mirar_ordenar(self, e, paso):
        j = self.j(e.jugador)
        e.ctx["ordenar"] = [c.uid for c in j.mazo[-paso["n"]:]][::-1]
        self._siguiente_orden(e)

    def _siguiente_orden(self, e):
        if not e.ctx.get("ordenar"):
            return
        u = e.ctx["ordenar"][0]
        self._pedir(e, e.jugador, {"modo": "opcion", "tras": "ordenar", "cartas": [u],
                                   "texto": f"¿Dónde pones {self.nombre(self.p.carta(u))}?",
                                   "opciones": ["Arriba del mazo", "Fondo del mazo"]})

    def _tras_ordenar(self, e, d, valor):
        u = e.ctx["ordenar"].pop(0)
        c = self.p.carta(u)
        j = self.j(c.dueno)
        if c in j.mazo:
            j.mazo.remove(c)
            if valor == 0:
                j.mazo.append(c)
            else:
                j.mazo.insert(0, c)
        self._siguiente_orden(e)

    def _ef_robar_ultimas(self, e, paso):
        n = len(e.ctx.get("ultimas", [])) if e.ctx.get("hecho") else 0
        if n:
            self._robar(self.j(e.jugador), n)

    def _ef_sustituir(self, e, paso):
        si = self._cond(paso["cond"], e.jugador, self.p.carta(e.fuente), e.ctx)
        e.pasos[e.i:e.i] = list(paso["entonces"] if si else paso["sino"])

    def _ef_ultimas(self, e, paso):
        accion = paso.get("accion")
        for u in e.ctx.get("ultimas", []) if e.ctx.get("hecho", True) else []:
            c = self.p.carta(u)
            getattr(self, "_hacer_" + accion)(e, paso, c)

    def _suma_ultimas(self, e) -> int:
        return sum(self.p.carta(u).defn.nivel for u in e.ctx.get("ultimas", []))

    def _ef_moler_nivel(self, e, paso):
        u = e.ctx.get("ultima")
        if u is None or not e.ctx.get("hecho", True):
            return
        n = self.p.carta(u).defn.nivel
        j = self.j(e.jugador)
        for _ in range(min(n, len(j.mazo))):
            x = j.mazo.pop()
            j.descarte.append(x)
            e.ctx.setdefault("retiradas", []).append(x.uid)
        self._log(f"Jugador {j.idx + 1} retira {n} carta(s) de arriba del mazo.")

    def _ef_devolver_robadas(self, e, paso):
        n = e.ctx.get("robadas", 0)
        j = self.j(e.jugador)
        n = min(n, len(j.mano))
        if n <= 0:
            return
        self._pedir(e, e.jugador, {"modo": "elegir", "opciones": [c.uid for c in j.mano], "min": n, "max": n,
                                   "texto": "", "tras": "devolver_robadas", "zona": "mano"})

    def _tras_devolver_robadas(self, e, d, cartas):
        j = self.j(e.jugador)
        cartas = list(cartas)
        self.p.rng.shuffle(cartas)
        for c in cartas:
            if c in j.mano:
                j.mano.remove(c)
                j.mazo.insert(0, c)
        self._log(f"Jugador {j.idx + 1} pone {len(cartas)} carta(s) de la mano al fondo del mazo.")

    def _ef_pasar_debajo(self, e, paso):
        u = e.ctx.get("ultima")
        fuente = self.p.carta(e.fuente)
        if u is None or self._zona_de(fuente) != "escena":
            return
        destino = self.p.carta(u)
        mover = fuente.debajo[-paso["max"]:] if paso["max"] else []
        for d in list(mover):
            fuente.debajo.remove(d)
            destino.debajo.append(d)
        self._log(f"Se pasan {len(mover)} carta(s) de debajo de {self.nombre(fuente)} a {self.nombre(destino)}.")

    def _ef_entrar_ultimas(self, e, paso):
        cartas = [self.p.carta(u) for u in e.ctx.get("ultimas", [])] if e.ctx.get("hecho") else []
        cartas.sort(key=lambda c: -c.defn.ap)
        for k, c in enumerate(cartas):
            self._hacer_entrar(e, {"dormido": k > 0}, c)

    def _hacer_revelar(self, e, paso, c):
        e.ctx["coste_n"] = len(e.ctx.get("ultimas", []))
        self._log(f"Se revela {self.nombre(c)}.")

    def _hacer_a_companero(self, e, paso, c):
        j = self.j(c.dueno)
        if c in j.escena:
            j.escena.remove(c)
            self._descartar_debajo(j, c)
            c.limpiar()
            j.zona_companero.append(c)
            self._log(f"{self.nombre(c)} pasa a la zona de Compañero.")
            return
        self._hacer_a_zona_companero(e, paso, c)

    def _hacer_descartar_ajeno(self, e, paso, c):
        j = self.j(c.dueno)
        if c in j.mano:
            j.mano.remove(c)
            j.descarte.append(c)
            e.ctx.setdefault("retiradas", []).append(c.uid)
            self._log(f"Jugador {j.idx + 1} retira {self.nombre(c)} de la mano.")

    def _hacer_cambiar_rasgos(self, e, paso, c):
        if self._zona_de(c) != "escena":
            return
        for r in paso["quita"]:
            c.mods.append(Mod("sin_rasgo:" + r, 1, HASTA_AURA if paso.get("aura") else "siempre"))
        for r in paso["pone"]:
            c.mods.append(Mod("rasgo:" + r, 1, "siempre"))

    def _ef_rasgo_global(self, e, paso):
        self.p.usos.setdefault(("rasgo_todas", e.jugador), []).extend(paso["rasgos"])

    def _ef_fijada_a_companero(self, e, paso):
        portador = self.p.carta(e.fuente)
        for d in list(portador.debajo):
            if d.defn.tipo == EVENTO and any(p.get("op") == "fijada_a_companero"
                                             for h in H.habilidades(d.defn) for p in h.pasos):
                portador.debajo.remove(d)
                d.limpiar()
                self.j(d.dueno).zona_companero.append(d)
                e.ctx["hecho"] = True
                self._log(f"{self.nombre(d)} pasa a la zona de Compañero.")
                self._recalcular()
                return
        e.ctx["hecho"] = False

    def _ef_vista_destino(self, e, paso):
        j = self.j(e.jugador)
        vistas = [self.p.carta(u) for u in e.ctx.pop("vistas", [])]
        if not vistas:
            return
        if paso["destino"] == "fondo":
            for c in vistas:
                j.mazo.insert(0, c)
        else:
            j.descarte.extend(vistas)
        self._log(f"Jugador {j.idx + 1} mueve la carta vista.")

    def _ef_retirar_esta_fijada(self, e, paso):
        ev = self.p.carta(e.fuente)
        x = self._portador(ev)
        if x is not None:
            x.debajo.remove(ev)
            ev.limpiar()
            self.j(ev.dueno).descarte.append(ev)
            if ev.defn.tipo == EVENTO:
                self._disparar(H.DISPARO, ev, "fijada_retirada")

    def _ef_esta_bajo_ultima(self, e, paso):
        u = e.ctx.get("ultima")
        yo = self.p.carta(e.fuente)
        j = self.j(yo.dueno)
        if u is None or yo not in j.escena:
            return
        destino = self.p.carta(u)
        j.escena.remove(yo)
        debajo = list(yo.debajo)
        yo.debajo.clear()
        yo.limpiar()
        destino.debajo += [yo] + debajo
        self._log(f"{self.nombre(yo)} se pone debajo de {self.nombre(destino)}.")

    def _ef_hirameki_ultimas(self, e, paso):
        for u in e.ctx.get("ultimas", []) if e.ctx.get("hecho") else []:
            c = self.p.carta(u)
            for h in H.habilidades(c.defn):
                if h.clase == H.INSPIRACION and h.pasos:
                    self.p.pila.append(Ejecucion(c.uid, e.jugador, list(h.pasos), self._titulo(c, h),
                                                 ctx={"hecho": True, "indice": h.indice}))

    def _ef_salida_ultimas(self, e, paso):
        for u in e.ctx.get("retiradas", []) or e.ctx.get("ultimas", []):
            c = self.p.carta(u)
            for h in H.habilidades(c.defn):
                if h.clase == H.SALIDA and h.pasos:
                    self.p.pila.append(Ejecucion(c.uid, c.dueno, list(h.pasos), self._titulo(c, h),
                                                 ctx={"hecho": True, "indice": h.indice}))

    def _ef_modo_varios(self, e, paso):
        n = paso["n"]
        if n == "colores":
            n = len({col for c in self.j(e.jugador).escena for col in c.defn.colores})
        e.ctx["modo_varios"] = {"quedan": n, "opciones": list(range(len(paso["opciones"]))), "paso": paso}
        self._siguiente_modo(e)

    def _siguiente_modo(self, e):
        mv = e.ctx["modo_varios"]
        if mv["quedan"] <= 0 or not mv["opciones"]:
            return
        textos = [mv["paso"]["opciones"][i]["texto"] for i in mv["opciones"]] + ["No hacer más"]
        self._pedir(e, e.jugador, {"modo": "opcion", "texto": f"Elige (quedan {mv['quedan']})", "tras": "modo_varios",
                                   "opciones": textos})

    def _tras_modo_varios(self, e, d, valor):
        mv = e.ctx["modo_varios"]
        if valor >= len(mv["opciones"]):
            return
        i = mv["opciones"].pop(valor)
        mv["quedan"] -= 1
        # la opción se hace antes de la siguiente pregunta
        e.pasos[e.i:e.i] = list(mv["paso"]["opciones"][i]["pasos"]) + [{"op": "modo_seguir"}]

    def _ef_modo_seguir(self, e, paso):
        self._siguiente_modo(e)

    def _ef_janken(self, e, paso):
        gana = self.p.rng.random() < 0.5
        e.ctx["janken"] = gana
        self._log(f"Piedra, papel o tijera: gana el jugador {(e.jugador if gana else self.p.rival(e.jugador)) + 1}.")

    def _ef_descartar_hasta(self, e, paso):
        j = self.j(e.jugador)
        sobran = len(j.mano) - paso["n"]
        if sobran <= 0:
            e.ctx["hecho"] = False
            return
        if paso["n"] == 0:
            e.ctx["ultimas"] = [c.uid for c in j.mano]
            e.ctx["coste_n"] = len(j.mano)
            j.descarte.extend(j.mano)
            j.mano.clear()
            e.ctx["hecho"] = True
            return
        self._pedir(e, e.jugador, {"modo": "elegir", "opciones": [c.uid for c in j.mano], "min": sobran,
                                   "max": sobran, "texto": "", "tras": "descartar_hasta", "zona": "mano"})

    def _tras_descartar_hasta(self, e, d, cartas):
        j = self.j(e.jugador)
        for c in cartas:
            if c in j.mano:
                j.mano.remove(c)
                j.descarte.append(c)
        e.ctx["ultimas"] = [c.uid for c in cartas]
        e.ctx["coste_n"] = len(cartas)
        e.ctx["hecho"] = bool(cartas)

    def _hacer_arriba_mazo(self, e, paso, c):
        j = self.j(c.dueno)
        if self._zona_de(c) in ("otra", "caso", "companero"):
            return
        self._quitar_de_zona_ext(j, c)
        c.limpiar()
        j.mazo.append(c)
        self._log(f"{self.nombre(c)} va arriba del mazo.")

    def _ef_ver_file_rival(self, e, paso):
        r = self.j(self.p.rival(e.jugador))
        if r.file:
            self._log(f"Carta de arriba del FILE rival: {self.nombre(r.file[-1])}.")

    def _ef_rafaga_libre(self, e, paso):
        self.p.usos[("rafaga_libre", e.jugador)] = 1

    def _ef_anular_irrupcion(self, e, paso):
        info = self.p.usos.get(("ultima_irrupcion",))
        if not info:
            return
        uid, valor = info
        c = self.p.carta(uid)
        c.mods.append(Mod("ap", -valor, HASTA_CONTACTO))
        self.p.usos.pop(("ultima_irrupcion",), None)
        self._log("Se anula el efecto de la Irrupción.")

    def _ef_anular_prueba_deduccion(self, e, paso):
        info = self.p.usos.get(("ultima_deduccion",))
        if not info:
            return
        idx, uids = info
        j = self.j(idx)
        for u in uids:
            c = self.p.carta(u)
            if c in j.pruebas:
                j.pruebas.remove(c)
                j.mazo.append(c)
        self._log("Esta Deducción no da Pruebas.")

    def _ef_irrupcion_alt(self, e, paso):
        u = e.ctx.get("objetivo")
        info = self.p.usos.get(("ultima_irrupcion",))
        if u is None or not info:
            return
        c = self.p.carta(u)
        extra = paso["ap"] - info[1]
        c.mods.append(Mod("ap", extra, HASTA_CONTACTO))
        self._log(f"La Irrupción pasa a dar AP +{paso['ap']}.")

    def _ef_investigar_x(self, e, paso):
        n = len(self.candidatos(e, dict(paso, accion="")))
        self._ef_investigar(e, {"n": n})

    def _ef_retardado(self, e, paso):
        lista = self.p.usos.setdefault(("retardados",), [])
        lista.append({"jugador": e.jugador, "fuente": e.fuente, "evento": paso["evento"], "sujeto": paso["sujeto"],
                      "una_vez": paso["una_vez"], "pasos": paso["pasos"]})

    def _hacer_nada(self, e, paso, c):
        pass       # solo se elige; un paso posterior actúa sobre «そのキャラ»

    def _hacer_contacto_con(self, e, paso, c):
        """«このキャラとのコンタクトを発生させる»: Contacto entre esta carta y la elegida."""
        yo = self.p.carta(e.fuente)
        if yo not in self.j(yo.dueno).escena or c not in self.j(c.dueno).escena or self.p.contacto is not None:
            return
        self._iniciar_contacto(yo, c)

    def _ef_guardia_obligada(self, e, paso):
        self.p.usos[("guardia_obligada", self.p.rival(e.jugador))] = 1

    def _ef_ver_pruebas(self, e, paso):
        j = self.j(e.jugador)
        self._log("Pruebas de arriba: " + ", ".join(self.nombre(c) for c in j.pruebas[-paso["n"]:]))

    def _hacer_marcar(self, e, paso, c):
        if self._zona_de(c) != "escena":
            return
        if paso.get("hasta") == "contacto":
            c.mods.append(Mod("marca:" + paso["marca"], 1, HASTA_CONTACTO))
            return
        if paso.get("hasta") == "mientras":         # «このキャラが現場にいるかぎり»
            c.mods.append(Mod("marca:" + paso["marca"], 1, f"mientras:{e.fuente}"))
            self._log(f"{self.nombre(c)} recibe un efecto mientras {self.nombre(self.p.carta(e.fuente))} siga en escena.")
            return
        hasta = f"fin_turno_de:{self.p.rival(e.jugador)}" if paso.get("hasta") == "turno_rival" else HASTA_TURNO
        c.mods.append(Mod("marca:" + paso["marca"], 1, hasta))
        self._log(f"{self.nombre(c)} recibe un efecto.")

    def _hacer_boca_arriba(self, e, paso, c):
        c.boca_arriba = True

    def _hacer_boca_abajo(self, e, paso, c):
        c.boca_arriba = False

    def _hacer_debajo_esta(self, e, paso, c):
        destino = self.p.carta(e.fuente)
        j = self.j(c.dueno)
        if c is destino or self._zona_de(c) in ("otra", "caso", "companero"):
            return
        if c in j.escena:
            j.escena.remove(c)
            self._descartar_debajo(j, c)     # p. 23: lo que tenía debajo se retira
        else:
            self._quitar_de_zona_ext(j, c)
        c.limpiar()
        destino.debajo.append(c)
        self._log(f"{self.nombre(c)} queda debajo de {self.nombre(destino)}.")

    def _hacer_poner_debajo(self, e, paso, c):
        quien = self.p.rival(e.jugador) if paso.get("de") == "rival" else e.jugador
        self._poner_debajo(self.j(quien), c, paso["n"])

    def _poner_debajo(self, j, c, n):
        for _ in range(n):
            x = self._sacar_mazo(j)
            if x is None:
                break
            x.limpiar()
            c.debajo.append(x)
        self._log(f"Se fijan {n} carta(s) boca abajo en {self.nombre(c)}.")

    def _hacer_fijar_evento(self, e, paso, c):
        ev = self.p.carta(e.fuente)
        if ev.defn.tipo != EVENTO or self._zona_de(c) != "escena":
            return
        c.debajo.append(ev)
        e.ctx["fijado"] = True
        self._log(f"{self.nombre(ev)} queda fijado a {self.nombre(c)}.")

    def _hacer_mod_o(self, e, paso, c):
        pass   # se resuelve en _tras_elegir

    # ------------------------------------------------------------ entrar y usar por efecto

    def _entrar_por_efecto(self, e, c: Carta, dormido: bool = False):
        j = self.j(c.dueno)
        if len(j.escena) >= MAX_ESCENA:
            # p. 12: con la escena llena hay que retirar uno (Cambio)
            e.ctx["entrar_pendiente"] = (c.uid, dormido)
            self._pedir(e, j.idx, {"modo": "elegir", "opciones": [x.uid for x in j.escena], "min": 1, "max": 1,
                                   "texto": "Escena llena: elige el Personaje que sale (Cambio).",
                                   "tras": "cambio", "zona": "escena"})
            return
        self._colocar(j, c, dormido)

    def _tras_cambio(self, e, d, cartas):
        uid, dormido = e.ctx.pop("entrar_pendiente")
        self._retirar_de_escena(cartas[0])
        c = self.p.carta(uid)
        self._colocar(self.j(c.dueno), c, dormido)

    def _colocar(self, j, c: Carta, dormido: bool):
        c.limpiar()
        c.por_efecto = True
        if dormido:
            c.estado = DORMIDO
        self._poner_en_escena(j, c)

    def _usar_evento(self, j, c: Carta):
        """Resuelve el texto de un Evento; después va a la zona de retiradas (o queda fijado)."""
        pasos = []
        for h in self.habs(c):
            if h.clase == H.EVENTO_EFECTO:
                if self._cumple(h.condiciones, j.idx, c, {}):
                    pasos += list(h.pasos)
                else:
                    self._log("La condición del Evento no se cumple: no tiene efecto (p. 21).")
        self._emitir(H.EV_EVENTO, c, j.idx)
        if not H.habilidades(c.defn):
            texto = c.defn.texto_en("es")
            if texto:
                pasos.append({"op": "manual", "texto": texto})
        self.p.pila.append(Ejecucion(c.uid, j.idx, pasos, self.nombre(c) + " · " + (c.defn.texto.get("ja") or ""),
                                     ctx={"evento": c.uid, "hecho": True}))

    # ------------------------------------------------------------ 【宣言】 (p. 14)

    def declarables(self, j) -> list:
        """(carta, habilidad) que el jugador puede declarar ahora mismo."""
        p = self.p
        if p.fase != "principal" or p.pendiente or p.contacto or self.efectos_en_curso() or p.activo != j.idx:
            return []
        out = []
        fuentes = list(j.escena) + [j.caso] + list(j.zona_companero)
        for c in fuentes:
            for h in self.habs(c):
                if h.clase == H.DECLARAR and self._puede_declarar(j, c, h) is None:
                    out.append((c, h))
        return out

    def _puede_declarar(self, j, c: Carta, h) -> str | None:
        p = self.p
        if c in j.zona_companero and not h.zona_companero:
            return "Esa habilidad no se puede declarar desde la zona de Compañero."
        if c not in j.escena and c is not j.caso and c not in j.zona_companero:
            return "La carta no está en tu escena."
        if not self._cumple(h.condiciones, j.idx, c, {}):
            return "No se cumplen las condiciones de los iconos de la habilidad."
        if not self._cumple(h.declarable_si, j.idx, c, {}):
            return "No se cumple la condición para declararla."
        if h.limite is not None and p.usos.get((c.uid, h.indice), 0) >= h.limite:
            return "Ya has usado esta habilidad las veces permitidas este turno."
        if h.coste_dormir and (c not in j.escena or c.estado != ACTIVO):
            return "El coste pide dormir a este Personaje y no está activo (p. 14)."
        return self._coste_posible(j, c, h.coste)

    def _coste_posible(self, j, c: Carta, coste: list) -> str | None:
        """p. 14: el coste se paga entero o la habilidad no se puede usar."""
        for paso in coste:
            op = paso["op"]
            if op == "descartar_mano":
                f = paso.get("filtro")
                if sum(1 for x in j.mano if f is None or self._encaja(x, f, None, j.idx, {})) < paso["n"]:
                    return "No tienes suficientes cartas en la mano para el coste."
            elif op == "moler" and len(j.mazo) < paso["n"]:
                return "No tienes suficientes cartas en el mazo para el coste."
            elif op == "voltear_pruebas" and sum(1 for x in j.pruebas if not x.boca_arriba) < paso["n"]:
                return "No tienes suficientes Pruebas boca abajo para el coste."
            elif op == "perder_pruebas_nivel" and len(j.pruebas) < self.nivel_caso(j):
                return "No tienes suficientes Pruebas para el coste."
            elif op == "perder_file" and len(j.file) < paso["n"]:
                return "No tienes suficientes cartas en FILE para el coste."
            elif op == "quitar_debajo_esta" and len(c.debajo) < paso["n"]:
                return "No hay suficientes cartas fijadas para el coste."
            elif op == "esta" and c not in j.escena and paso.get("accion") in ("fondo_mazo", "retirar"):
                return "La carta debe estar en escena para pagar el coste."
            elif op == "elegir":
                e = Ejecucion(c.uid, j.idx, [])
                if len(self.candidatos(e, paso)) < paso["min"]:
                    return "No tienes suficientes Personajes para pagar el coste."
            elif op == "manual":
                pass     # coste que el jugador pagará a mano
        return None

    def _a_declarar(self, a: A.Declarar):
        j = self.j(a.jugador)
        c = self.p.carta(a.uid)
        h = self.hab(c, a.indice)
        if h is None or h.clase != H.DECLARAR:
            raise self.Error("Esa carta no tiene esa habilidad 【宣言】.")
        if self.p.pendiente or self.efectos_en_curso() or self.p.contacto:
            raise self.Error("No se puede declarar en medio de otro efecto o acción (p. 14).")
        err = self._puede_declarar(j, c, h)
        if err:
            raise self.Error(err)
        self.p.usos[(c.uid, h.indice)] = self.p.usos.get((c.uid, h.indice), 0) + 1
        self._log(f"Jugador {j.idx + 1} declara la habilidad de {self.nombre(c)}.")
        if h.coste_dormir:
            c.estado = DORMIDO
        self._emitir(H.EV_DECLARA, c)
        self.p.pila.append(Ejecucion(c.uid, j.idx, list(h.coste) + list(h.pasos), self._titulo(c, h),
                                     ctx={"hecho": True, "indice": h.indice}))

    # ------------------------------------------------------------ 【カットイン】

    def irrupcion_valida(self, j, c: Carta, mio: Carta) -> int | None:
        """AP que suma la Irrupción de c sobre mio, o None si no se puede usar."""
        habs = [h for h in H.habilidades(c.defn) if h.clase == H.IRRUPCION]
        if not habs and not c.defn.irrupcion_ap:
            # «自分の手札にある…は「【カットイン】AP+N」を持つ»
            for x in j.escena:
                for h in self.habs(x):
                    if h.clase != H.CONTINUA or not self._cumple(h.condiciones, j.idx, x, {}):
                        continue
                    for op in h.continuas:
                        if op["op"] == "irrupcion_mano" and self._encaja(c, op["filtro"], x, j.idx, {}):
                            return op["ap"]
            return None
        if not habs:
            return c.defn.irrupcion_ap
        validas = [h for h in habs if self._cumple(h.condiciones, j.idx, c, {})]
        if not validas:
            return None
        h = validas[0]
        if not h.irrupcion:
            return c.defn.irrupcion_ap
        solo = h.irrupcion.get("solo")
        if solo is not None and not self._encaja(mio, solo, None, j.idx, {}):
            return None
        alt = h.irrupcion.get("alt")
        if alt and alt[0] and self._encaja(mio, alt[0], None, j.idx, {}):
            return alt[1]
        return h.irrupcion["ap"]

    def _efecto_irrupcion(self, j, c: Carta, mio: Carta):
        self._emitir(H.EV_IRRUPCION, c, j.idx)
        for h in H.habilidades(c.defn):
            if h.clase == H.IRRUPCION and h.pasos:
                self.p.pila.append(Ejecucion(c.uid, j.idx, list(h.pasos), self._titulo(c, h),
                                             ctx={"hecho": True, "objetivo": mio.uid, "indice": h.indice}))

    # ------------------------------------------------------------ permanentes

    def _recalcular(self):
        """Efectos permanentes de las cartas en escena (se rehacen siempre desde cero)."""
        for j in self.p.jugadores:
            for c in j.escena + [j.companero]:
                if any(m.hasta == HASTA_AURA for m in c.mods):
                    c.mods = [m for m in c.mods if m.hasta != HASTA_AURA]
        for j in self.p.jugadores:
            for c in list(j.escena) + list(j.zona_companero):
                for h in self.habs(c):
                    if h.clase != H.CONTINUA or not self._cumple(h.condiciones, j.idx, c, {}):
                        continue
                    if c in j.zona_companero and not h.zona_companero:
                        continue
                    for op in h.continuas:
                        if not self._cumple(op.get("si"), j.idx, c, {}):
                            continue
                        self._aura(j, c, op)

    def _aura(self, j, c: Carta, op: dict):
        tipo = op["op"]
        if tipo == "mod_esta":
            veces = 1
            if op.get("por"):
                e = Ejecucion(c.uid, j.idx, [])
                veces = len(self.candidatos(e, dict(op["por"], accion=""))) // max(1, op["por"]["cada"])
            if veces:
                c.mods.append(Mod(op["campo"], op["valor"] * veces, HASTA_AURA))
        elif tipo == "claves_esta":
            for k, v in op["claves"].items():
                c.mods.append(Mod("clave:" + k, v, HASTA_AURA))
        elif tipo == "rasgos_esta":
            for r in op["rasgos"]:
                c.mods.append(Mod("rasgo:" + r, 1, HASTA_AURA))
        elif tipo == "mod_aura":
            lado = self.j(self.p.rival(j.idx)) if op.get("lado") == "rival" else j
            for x in lado.escena:
                if self._encaja(x, op["filtro"], c, j.idx, {}):
                    x.mods.append(Mod(op["campo"], op["valor"], HASTA_AURA))
        elif tipo == "marca_aura":
            lado = self.j(self.p.rival(j.idx)) if op.get("lado") == "rival" else j
            for x in lado.escena:
                if self._encaja(x, op["filtro"], c, j.idx, {}):
                    x.mods.append(Mod("marca:" + op["marca"], 1, HASTA_AURA))
        elif tipo == "rasgo_aura":
            for x in j.escena:
                if self._encaja(x, op["filtro"], c, j.idx, {}):
                    for r in op["rasgos"]:
                        x.mods.append(Mod("rasgo:" + r, 1, HASTA_AURA))
        elif tipo == "hab_aura":
            for x in j.escena:
                if self._encaja(x, op["filtro"], c, j.idx, {}):
                    x.mods.append(Mod("hab", op["texto"], HASTA_AURA))
        elif tipo == "marca_esta":
            c.mods.append(Mod("marca:" + op["marca"], 1, HASTA_AURA))
        elif tipo in ("solo_usar",):
            pass        # se consulta al jugar cartas (reglas._puede_jugar)
        elif tipo == "alias":
            for n in op["nombres"]:
                c.mods.append(Mod("alias:" + n, 1, HASTA_AURA))
        elif tipo in ("intocable", "objetivo_extra", "sin_accion_caso", "guardia_dormido", "provocar",
                      "sin_entrada_disfraz_rival", "sin_inspiracion_rival", "sin_prueba_reciclaje_rival",
                      "sin_irrupcion_rival", "entra_dormido", "inmune_evento_rival", "senuelo_evento",
                      "no_objetivo", "sin_accion", "sin_guardia"):
            c.mods.append(Mod("marca:" + tipo, 1, HASTA_AURA))

    def objetivos_extra(self, c: Carta) -> list:
        """Filtros de «このキャラは相手の現場にいる…を指定してアクションできる»."""
        out = []
        for h in self.habs(c):
            if h.clase == H.CONTINUA and self._cumple(h.condiciones, c.dueno, c, {}):
                out += [op["filtro"] for op in h.continuas if op["op"] == "objetivo_extra"]
        return out

    def entra_dormido(self, c: Carta) -> bool:
        return any(op["op"] == "entra_dormido" for h in self.habs(c) if h.clase == H.CONTINUA
                   for op in h.continuas)
