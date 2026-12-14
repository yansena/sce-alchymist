"""Identidade visual dos relatórios Excel (Alchymist Group): paleta, cabeçalho com logo, tabelas e cartões."""
from __future__ import annotations

import datetime as dt
import math
import os
import sys

# paleta do relatório "Caixa do Grupo": azul-marinho, vinho, dourado e creme
NAVY, VINHO, OURO, CREME = "#1F3A68", "#A8283B", "#B8863F", "#F4EFE6"
TINTA, MUDO, LINHA, ZEBRA, BRANCO = "#222222", "#6B6B6B", "#D9D3C7", "#FAF7F1", "#FFFFFF"
SERIF, MONO, CORPO = "Georgia", "Consolas", "Calibri"
MOEDA = '#,##0.00;[Color 9]-#,##0.00'
EMPRESA = "Alchymist Group"

# (fundo, texto) por situação — tons da mesma paleta
_AZUL, _OURO, _VINHO, _CINZA = ("#DCE6F5", NAVY), ("#F7EBCF", "#7A5314"), ("#F5D7DC", "#8E1F30"), ("#E8E4DC", "#5A5A5A")
STATUS = {
    "OK": _AZUL,
    "PAGO EM OUTRA DATA": _OURO, "SÓ NA OPERADORA": _OURO, "SEM REGISTRO NA OPERADORA": _OURO, "RECEBIMENTO ZERADO": _OURO,
    "PARCIAL (parte a receber)": _OURO,
    "DIVERGENTE": _VINHO, "SÓ NO VAREJO FÁCIL": _VINHO, "VALOR DIVERGENTE": _VINHO, "NÃO LOCALIZADO NO BANCO": _VINHO,
    "NÃO CONFIRMADO NO BANCO": _VINHO, "FURO": _VINHO,
    "FORA DO PERÍODO DO SAFRA": _CINZA, "FORA DO PERÍODO DO VAREJO FÁCIL": _CINZA, "CONTA SEM EXTRATO": _CINZA,
    "FORA DO PERÍODO DO EXTRATO": _CINZA, "A RECEBER (fora do extrato)": _CINZA, "NÃO CLASSIFICADO": _CINZA, "SAÍDA": _CINZA,
    "Não verificável": _CINZA,
}


def asset(nome: str) -> str | None:
    bases = [os.path.join(getattr(sys, "_MEIPASS", ""), "conciliador", "assets"), os.path.join(os.path.dirname(__file__), "assets")]
    for b in bases:
        p = os.path.join(b, nome)
        if os.path.isfile(p):
            return p
    return None


class Tema:
    def __init__(self, wb, titulo_doc: str):
        self.wb = wb
        self._c: dict = {}
        wb.set_properties({"title": titulo_doc, "author": EMPRESA, "company": EMPRESA, "subject": "Conciliação de vendas",
                           "comments": "Gerado automaticamente pelo Conciliador"})
        self.logo, self.marca, self.marca_tela = asset("logo.png"), asset("marca_dagua.png"), asset("marca_dagua_tela.png")

    def f(self, **p):
        base = {"font_name": CORPO, "font_size": 10, "font_color": TINTA, "valign": "vcenter"}
        base.update(p)
        k = tuple(sorted(base.items()))
        if k not in self._c:
            self._c[k] = self.wb.add_format(base)
        return self._c[k]

    # ------------------------------------------------------------------ cabeçalho / impressão
    def cabecalho(self, ws, ncols: int, subtitulo: str, meta: str, cor_aba: str = NAVY) -> None:
        ws.hide_gridlines(2)
        ws.set_tab_color(cor_aba)
        for r, h in enumerate((26, 18, 18, 6)):
            ws.set_row(r, h)
        ult = max(ncols - 1, 2)
        ws.merge_range(0, 1, 0, ult, "ALCHYMIST GROUP", self.f(font_name=SERIF, font_size=16, bold=True, font_color=NAVY, valign="bottom"))
        ws.merge_range(1, 1, 1, ult, subtitulo.upper(), self.f(font_name=MONO, font_size=9, bold=True, font_color=OURO))
        ws.merge_range(2, 1, 2, ult, meta, self.f(font_name=MONO, font_size=8, font_color=MUDO))
        for c in range(ncols):
            ws.write_blank(3, c, None, self.f(bottom=2, bottom_color=OURO))
        if self.logo:
            ws.insert_image(0, 0, self.logo, {"x_scale": 0.2, "y_scale": 0.2, "x_offset": 6, "y_offset": 3, "object_position": 3})

    def impressao(self, ws, linha_cab: int | None = None) -> None:
        ws.set_landscape()
        ws.set_paper(9)
        ws.fit_to_pages(1, 0)
        ws.set_margins(left=0.4, right=0.4, top=1.1, bottom=0.7)
        if linha_cab is not None:
            ws.repeat_rows(linha_cab)
        if self.marca:  # marca d'água: logo clareado no cabeçalho de impressão (aparece no PDF/impressão e no modo Layout de Página)
            ws.set_header("&C&G", {"image_center": self.marca, "margin": 0.3})
        ws.set_footer(f'&L&"{MONO},Regular"&8{EMPRESA} · Conciliação de vendas · Confidencial&R&"{MONO},Regular"&8Página &P de &N')

    # ------------------------------------------------------------------ tabela
    def tabela(self, ws, r0: int, cab: list[str], tipos: str, rows: list[list], larg: dict | None = None) -> int:
        """tipos: uma letra por coluna — t texto, d data, m moeda, i inteiro, p número 0,00, s status, n texto longo."""
        hdr = self.f(font_name=MONO, font_size=9, bold=True, font_color=BRANCO, bg_color=NAVY, text_wrap=True, border=1, border_color=NAVY)
        ws.set_row(r0, 32)
        for j, h in enumerate(cab):
            ws.write(r0, j, h.upper(), hdr)
        larguras = [max(len(h) * 0.95, 8) for h in cab]
        for i, row in enumerate(rows):
            zebra = ZEBRA if i % 2 else BRANCO
            for j, v in enumerate(row):
                t = tipos[j]
                base = {"bg_color": zebra, "bottom": 1, "bottom_color": LINHA}
                if v is None or v == "":
                    ws.write_blank(r0 + 1 + i, j, None, self.f(**base))
                    continue
                if t == "d" and isinstance(v, (dt.date, dt.datetime)):
                    ws.write_datetime(r0 + 1 + i, j, v, self.f(num_format="dd/mm/yyyy", align="center", **base))
                    larguras[j] = max(larguras[j], 12)
                elif t == "m":
                    ws.write_number(r0 + 1 + i, j, float(v), self.f(num_format=MOEDA, **base))
                    larguras[j] = max(larguras[j], len(f"{abs(float(v)):,.2f}") + 3)
                elif t == "p":
                    ws.write_number(r0 + 1 + i, j, float(v), self.f(num_format="0.00", **base))
                elif t == "i":
                    ws.write_number(r0 + 1 + i, j, int(v), self.f(num_format="0", align="center", **base))
                elif t == "s":
                    bg, fg = STATUS.get(str(v), ("", TINTA))
                    ws.write_string(r0 + 1 + i, j, str(v), self.f(indent=1, **{**base, **({"bg_color": bg, "font_color": fg, "bold": True} if bg else {})}))
                    larguras[j] = max(larguras[j], min(len(str(v)) * 0.95 + 4, 36))
                elif t == "n":
                    ws.write_string(r0 + 1 + i, j, str(v), self.f(text_wrap=True, font_size=9, indent=1, **base))
                    larguras[j] = max(larguras[j], min(len(str(v)) * 0.8, 60))
                else:
                    ws.write_string(r0 + 1 + i, j, str(v), self.f(indent=1, **base))
                    larguras[j] = max(larguras[j], min(len(str(v)) * 0.95 + 2, 45))
        for j, w in enumerate(larguras):
            ws.set_column(j, j, max(w + 2, 12 if j == 0 else 10) if not (larg and j in larg) else larg[j])
        ws.freeze_panes(r0 + 1, 0)
        if rows:
            ws.autofilter(r0, 0, r0 + len(rows), len(cab) - 1)
        else:
            ws.merge_range(r0 + 1, 0, r0 + 1, len(cab) - 1, "Nenhum registro.", self.f(italic=True, font_color=MUDO, align="center"))
        return r0 + len(rows) + 1

    def aba_tabela(self, nome: str, subtitulo: str, meta: str, cab: list[str], tipos: str, rows: list[list], cor_aba: str = OURO):
        ws = self.wb.add_worksheet(nome)
        self.cabecalho(ws, len(cab), subtitulo, meta, cor_aba)
        self.tabela(ws, 4, cab, tipos, rows)
        self.impressao(ws, 4)
        ws.set_row(4, 32)
        return ws

    # ------------------------------------------------------------------ página de resumo
    def resumo(self, nome: str, subtitulo: str, meta: str, titulo: str, cartoes: list[tuple], cab_ind: list[str],
               indicadores: list[tuple], topicos_titulo: str, topicos: list[str], blocos: list[tuple], rodape: str, cor_aba: str = NAVY):
        """cartoes: (rótulo, valor, legenda, cor) até 4 · indicadores: (rótulo, [valores], tipo 'm'|'i'|'t') · blocos: (título, [(rótulo, valor, tipo)])."""
        ws = self.wb.add_worksheet(nome)
        ws.set_column(0, 0, 13)
        ws.set_column(1, 8, 15)
        self.cabecalho(ws, 9, subtitulo, meta, cor_aba)
        if self.marca_tela:
            ws.insert_image(11, 3, self.marca_tela, {"x_scale": 0.42, "y_scale": 0.42, "x_offset": 30, "object_position": 3, "decorative": True})
        ws.set_row(5, 62)
        ws.merge_range(5, 1, 5, 8, titulo, self.f(font_name=SERIF, font_size=17, bold=True, font_color=NAVY, text_wrap=True, valign="top"))
        # cartões
        for k, (rot, val, leg, cor) in enumerate(cartoes[:4]):
            c1 = 1 + 2 * k
            ws.merge_range(7, c1, 7, c1 + 1, rot.upper(), self.f(font_name=MONO, font_size=8, bold=True, font_color=MUDO, bg_color=CREME,
                                                                    top=2, top_color=cor, left=5, left_color=BRANCO, text_wrap=True, indent=1))
            ws.merge_range(8, c1, 8, c1 + 1, val, self.f(font_name=SERIF, font_size=20, bold=True, font_color=cor, bg_color=CREME,
                                                          left=5, left_color=BRANCO, indent=1))
            ws.merge_range(9, c1, 9, c1 + 1, leg, self.f(font_size=8, font_color=MUDO, bg_color=CREME, left=5, left_color=BRANCO,
                                                          text_wrap=True, valign="top", indent=1))
        ws.set_row(7, 28)
        ws.set_row(8, 38)
        ws.set_row(9, 30)
        # indicadores
        r = 11
        ws.merge_range(r, 1, r, 8, "INDICADORES", self.f(font_name=MONO, font_size=9, bold=True, font_color=NAVY, bottom=2, bottom_color=NAVY))
        r += 1
        ws.merge_range(r, 1, r, 5, cab_ind[0].upper(), self.f(font_name=MONO, font_size=8, bold=True, font_color=BRANCO, bg_color=NAVY, indent=1))
        for j, h in enumerate(cab_ind[1:]):
            ws.write(r, 6 + j, h.upper(), self.f(font_name=MONO, font_size=8, bold=True, font_color=BRANCO, bg_color=NAVY, align="right"))
        for j in range(len(cab_ind) - 1, 3):
            ws.write_blank(r, 6 + j, None, self.f(bg_color=NAVY))
        for i, (rot, vals, tp) in enumerate(indicadores):
            r += 1
            z = ZEBRA if i % 2 else BRANCO
            ws.merge_range(r, 1, r, 5, rot, self.f(bg_color=z, bottom=1, bottom_color=LINHA, indent=1))
            for j in range(3):
                if j < len(vals):
                    v = vals[j]
                    if tp == "m":
                        ws.write_number(r, 6 + j, float(v), self.f(num_format=MOEDA, bg_color=z, bottom=1, bottom_color=LINHA))
                    elif tp == "i":
                        ws.write_number(r, 6 + j, int(v), self.f(num_format="0", bg_color=z, bottom=1, bottom_color=LINHA))
                    else:
                        ws.write(r, 6 + j, v, self.f(bg_color=z, bottom=1, bottom_color=LINHA, align="right"))
                else:
                    ws.write_blank(r, 6 + j, None, self.f(bg_color=z, bottom=1, bottom_color=LINHA))
        # tópicos
        r += 2
        ws.merge_range(r, 1, r, 8, topicos_titulo.upper(), self.f(font_name=MONO, font_size=9, bold=True, font_color=NAVY, bottom=2, bottom_color=NAVY))
        for t in topicos:
            r += 1
            ws.set_row(r, 15 * max(1, math.ceil(len(t) / 105)) + 3)
            ws.merge_range(r, 1, r, 8, "•  " + t, self.f(text_wrap=True, valign="top"))
        # blocos de listas
        for titulo_b, itens in blocos:
            r += 2
            ws.merge_range(r, 1, r, 8, titulo_b.upper(), self.f(font_name=MONO, font_size=9, bold=True, font_color=NAVY, bottom=2, bottom_color=NAVY))
            for i, (rot, val, tp) in enumerate(itens):
                r += 1
                z = ZEBRA if i % 2 else BRANCO
                ws.merge_range(r, 1, r, 5, rot, self.f(bg_color=z, bottom=1, bottom_color=LINHA, indent=1, font_size=9))
                if tp == "m":
                    ws.merge_range(r, 6, r, 8, float(val), self.f(num_format=MOEDA, bg_color=z, bottom=1, bottom_color=LINHA, font_size=9))
                else:
                    ws.merge_range(r, 6, r, 8, val, self.f(bg_color=z, bottom=1, bottom_color=LINHA, font_size=9, align="right"))
        r += 2
        ws.set_row(r, 30)
        ws.merge_range(r, 1, r, 8, rodape, self.f(font_size=8, italic=True, font_color=MUDO, text_wrap=True, valign="top",
                                                  top=1, top_color=OURO))
        self.impressao(ws)
        ws.set_first_sheet()
        ws.activate()
        return ws
