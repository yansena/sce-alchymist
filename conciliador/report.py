"""Gera o relatório Excel da conciliação."""
from __future__ import annotations

import datetime as dt

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from . import engine as E
from .models import Extrato
from .util import fmt_data

MOEDA = '#,##0.00;[Red]-#,##0.00'
VERDE, AMARELO, VERMELHO, CINZA, AZUL = "C6EFCE", "FFEB9C", "FFC7CE", "E7E6E6", "1F3864"
COR_STATUS = {
    E.OK: VERDE, E.V_OK: VERDE, "OK": VERDE,
    E.OUTRA_DATA: AMARELO, E.V_DIF: VERMELHO, E.V_SO_VF: VERMELHO, E.V_SO_OP: AMARELO, E.V_FORA: CINZA, E.V_FORA_VF: CINZA,
    E.DIVERGENTE: VERMELHO, E.NAO_LOC: VERMELHO, E.SEM_REG: AMARELO, E.SEM_EXTRATO: CINZA, E.FORA: CINZA,
    E.ZERADO: AMARELO, "NÃO CONFIRMADO NO BANCO": VERMELHO, "RECEBIMENTO ZERADO": AMARELO,
    "A RECEBER (fora do extrato)": CINZA, "PARCIAL (parte a receber)": AMARELO, "NÃO CLASSIFICADO": CINZA, "SAÍDA": CINZA,
}


def _tabela(ws, linha: int, cab: list[str], rows: list[list], moedas: set[int] = frozenset(), datas: set[int] = frozenset(),
            col_status: int | None = None) -> int:
    for j, h in enumerate(cab, 1):
        c = ws.cell(linha, j, h)
        c.font, c.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor=AZUL)
        c.alignment = Alignment(wrap_text=True, vertical="center")
    for i, r in enumerate(rows, linha + 1):
        for j, v in enumerate(r, 1):
            c = ws.cell(i, j, v)
            if j - 1 in moedas:
                c.number_format = MOEDA
            if j - 1 in datas:
                c.number_format = "DD/MM/YYYY"
        if col_status is not None and r[col_status] in COR_STATUS:
            ws.cell(i, col_status + 1).fill = PatternFill("solid", fgColor=COR_STATUS[r[col_status]])
    return linha + len(rows) + 1


def _largura(ws, maximo: int = 60) -> None:
    for col in ws.columns:
        tam = max((len(str(c.value)) if c.value is not None and not isinstance(c.value, (dt.date, float)) else 12) for c in col)
        ws.column_dimensions[get_column_letter(col[0].column)].width = min(max(tam + 2, 10), maximo)


def _aba_tabela(wb, nome, cab, rows, **kw):
    ws = wb.create_sheet(nome)
    _tabela(ws, 1, cab, rows, **kw)
    ws.freeze_panes = "A2"
    if rows:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cab))}{len(rows) + 1}"
    _largura(ws)
    ws.row_dimensions[1].height = 30
    return ws


def gerar(res: E.Resultado, caminho: str, arquivos: dict, extratos: list[Extrato]) -> dict:
    wb = Workbook()
    ws = wb.active
    ws.title = "Resumo"
    titulo = ws.cell(1, 1, f"Conciliação de vendas — {'Todas as modalidades' if res.opcao == 'todas' else E.NOMES[res.opcao]}")
    titulo.font = Font(bold=True, size=14)
    ws.cell(2, 1, f"Gerado em {dt.datetime.now():%d/%m/%Y %H:%M}")
    r = 4
    ws.cell(r, 1, "Arquivos").font = Font(bold=True)
    for k, v in arquivos.items():
        r += 1
        ws.cell(r, 1, k)
        ws.cell(r, 2, v)
    ini, fim = res.periodo_extrato
    r += 1
    ws.cell(r, 1, "Período dos extratos")
    ws.cell(r, 2, f"{fmt_data(ini)} a {fmt_data(fim)}")
    r += 2

    stats = {}
    for c, rc in res.categorias.items():
        gs = rc.grupos
        s = {
            "esperado": sum(g.esperado for g in gs),
            "ok": sum(g.esperado for g in gs if g.status in E.CONFIRMADOS),
            "nao_loc": sum(g.esperado for g in gs if g.status in (E.NAO_LOC, E.DIVERGENTE)),
            "sem_extrato": sum(g.esperado for g in gs if g.status in (E.SEM_EXTRATO, E.FORA)),
            "zerado": sum(g.bruto for g in gs if g.status == E.ZERADO),
            "banco_extra": sum(l.valor for l in rc.lancamentos if l.status == E.SEM_REG),
            "dias_div": sum(1 for d in rc.dias if d.status_venda in (E.V_DIF, E.V_SO_VF, E.V_SO_OP)),
            "dias": sum(1 for d in rc.dias if d.status_venda not in E.SEM_COMPARACAO),
            "grupos_ok": sum(1 for g in gs if g.status in E.CONFIRMADOS), "grupos": len(gs),
            "lanc_extra": sum(1 for l in rc.lancamentos if l.status == E.SEM_REG),
        }
        stats[c] = s
    cab = ["Indicador"] + [E.NOMES[c] for c in res.categorias]
    linhas = [
        ["Dias de venda comparados (Varejo Fácil x Safra)"] + [stats[c]["dias"] for c in res.categorias],
        ["  dias com divergência de valor"] + [stats[c]["dias_div"] for c in res.categorias],
        ["Líquido esperado do Safra (R$)"] + [stats[c]["esperado"] for c in res.categorias],
        ["  confirmado no banco (R$)"] + [stats[c]["ok"] for c in res.categorias],
        ["  NÃO localizado / valor divergente no banco (R$)"] + [stats[c]["nao_loc"] for c in res.categorias],
        ["  conta sem extrato / fora do período do extrato (R$)"] + [stats[c]["sem_extrato"] for c in res.categorias],
        ["Venda bruta com recebimento zerado no Safra (R$)"] + [stats[c]["zerado"] for c in res.categorias],
        ["Créditos no banco sem registro na operadora (R$)"] + [stats[c]["banco_extra"] for c in res.categorias],
        ["Lotes de pagamento conferidos"] + [f'{stats[c]["grupos_ok"]} de {stats[c]["grupos"]}' for c in res.categorias],
    ]
    r = _tabela(ws, r, cab, linhas, moedas=set()) + 1
    for i in range(r - len(linhas) - 1, r - 1):
        for j in range(2, len(cab) + 1):
            if isinstance(ws.cell(i, j).value, float):
                ws.cell(i, j).number_format = MOEDA
    ws.cell(r, 1, "Alertas").font = Font(bold=True)
    for a in res.alertas + [f"{E.NOMES[c]}: {a}" for c, rc in res.categorias.items() for a in rc.alertas]:
        r += 1
        ws.cell(r, 1, "• " + a)
    r += 2
    ws.cell(r, 1, "Formatos do Varejo Fácil considerados").font = Font(bold=True)
    for c, cods in res.formatos_considerados.items():
        r += 1
        ws.cell(r, 1, E.NOMES[c])
        ws.cell(r, 2, ", ".join(cods))
    r += 2
    ws.cell(r, 1, "Formatos do Varejo Fácil FORA da conciliação (total no período)").font = Font(bold=True)
    for cod, nome, tot in res.formatos_ignorados:
        r += 1
        ws.cell(r, 1, f"{cod} - {nome}")
        ws.cell(r, 2, tot).number_format = MOEDA
    ws.column_dimensions["A"].width = 62
    for col in "BCD":
        ws.column_dimensions[col].width = 22

    # Vendas por dia
    rows = []
    for rc in res.categorias.values():
        for d in rc.dias:
            rows.append([E.NOMES[d.categoria], d.data, d.vf, d.safra_bruto, d.dif_vf, d.status_venda, d.qtd, d.safra_liquido,
                         d.confirmado, d.nao_confirmado, d.a_receber, d.zerado, d.status_pagto])
    _aba_tabela(wb, "Vendas por dia",
                ["Modalidade", "Data da venda", "Varejo Fácil", "Safra (bruto)", "Diferença VF - Safra", "Status venda", "Qtd Safra",
                 "Safra (líquido)", "Confirmado no banco", "Não confirmado", "A receber (fora do extrato)", "Bruto c/ recebimento zerado",
                 "Status pagamento"], rows, moedas={2, 3, 4, 7, 8, 9, 10, 11}, datas={1}, col_status=5)
    ws2 = wb["Vendas por dia"]
    for i in range(2, len(rows) + 2):
        v = ws2.cell(i, 13).value
        if v in COR_STATUS:
            ws2.cell(i, 13).fill = PatternFill("solid", fgColor=COR_STATUS[v])

    # Pagamentos
    rows = []
    for rc in res.categorias.values():
        for g in rc.grupos:
            l = g.lancs[0] if g.lancs else None
            rows.append([E.NOMES[g.categoria], g.data_pagto, g.produto, g.modalidade, ", ".join(sorted(g.contas)), g.n, g.bruto, g.esperado,
                         l.data if l else None, (l.hora if l else ""), g.recebido if g.lancs else None, g.dif if g.lancs else None, g.status, g.obs])
    _aba_tabela(wb, "Pagamentos Safra x Banco",
                ["Modalidade", "Data pagto (Safra)", "Bandeira", "Tipo", "Conta Safra", "Qtd", "Bruto", "Líquido esperado", "Data no banco",
                 "Hora", "Valor no banco", "Diferença", "Status", "Observação"], rows, moedas={6, 7, 10, 11}, datas={1, 8}, col_status=12)

    # Lançamentos do banco
    rows = []
    for rc in res.categorias.values():
        for l in sorted(rc.lancamentos, key=lambda x: (x.data, x.hora)):
            rows.append([E.NOMES[rc.categoria], l.data, l.hora, l.descricao, l.valor, l.status, l.arquivo])
    for l in sorted(res.outros_lancamentos, key=lambda x: (x.data, x.hora)):
        rows.append(["(fora da conciliação)", l.data, l.hora, l.descricao, l.valor, l.status, l.arquivo])
    _aba_tabela(wb, "Extrato", ["Modalidade", "Data", "Hora", "Descrição", "Valor", "Status", "Arquivo"], rows, moedas={4}, datas={1}, col_status=5)

    # Divergências
    rows = []
    for rc in res.categorias.values():
        n = E.NOMES[rc.categoria]
        for d in rc.dias:
            if d.status_venda in (E.V_DIF, E.V_SO_VF, E.V_SO_OP):
                rows.append([n, "Venda x Operadora", d.data, d.status_venda, d.dif_vf, f"VF {d.vf:,.2f} x Safra {d.safra_bruto:,.2f}"])
        for g in rc.grupos:
            if g.status not in E.CONFIRMADOS:
                rows.append([n, "Operadora x Banco", g.data_pagto, g.status, g.esperado - (g.recebido if g.lancs else 0),
                             f"{g.produto} {g.modalidade} ({g.n} transações) {g.obs}".strip()])
        for l in rc.lancamentos:
            if l.status == E.SEM_REG:
                rows.append([n, "Banco sem operadora", l.data, l.status, -l.valor, f"{l.descricao} {l.hora}"])
    rows.sort(key=lambda x: (x[0], x[2]))
    _aba_tabela(wb, "Divergências", ["Modalidade", "Etapa", "Data", "Status", "Valor em aberto (R$)", "Detalhe"], rows, moedas={4}, datas={2}, col_status=3)

    # Transações Safra
    rows = [[E.NOMES.get(t.categoria, "?"), t.data_venda, t.data_pagto, t.nsu, t.produto, t.modalidade, t.bruto, t.taxa_pct, t.liquido, t.conta,
             t.status_pagto, t.linha] for t in res.transacoes if t.categoria in res.categorias]
    _aba_tabela(wb, "Transações Safra", ["Modalidade", "Data venda", "Data pagto", "NSU", "Bandeira", "Tipo", "Bruto", "Taxa %", "Líquido", "Conta",
                                         "Status do pagamento", "Linha no CSV"], rows, moedas={6, 8}, datas={1, 2}, col_status=10)

    # Qualidade
    rows = []
    for t in res.duplicadas:
        rows.append(["Linha duplicada (removida)", t.linha, t.data_venda, t.nsu, f"{t.produto} {t.modalidade}", t.bruto, t.liquido])
    for t in res.anomalias_taxa:
        rows.append(["Líquido ≠ bruto - taxa", t.linha, t.data_venda, t.nsu, f"{t.produto} {t.modalidade} taxa {t.taxa_pct}%", t.bruto, t.liquido])
    _aba_tabela(wb, "Qualidade dos dados", ["Tipo", "Linha no CSV", "Data venda", "NSU", "Produto", "Bruto", "Líquido"], rows, moedas={5, 6}, datas={2})
    wb.save(caminho)
    return stats
