"""Relatório Excel da conciliação (layout corporativo Alchymist Group)."""
from __future__ import annotations

import datetime as dt

import xlsxwriter

from . import engine as E
from .estilo import NAVY, OURO, VINHO, Tema
from .models import Extrato
from .util import brl, centavos, fmt_data, reais, soma_reais


def indicadores(res: E.Resultado) -> dict:
    stats = {}
    for c, rc in res.categorias.items():
        gs = rc.grupos
        stats[c] = {
            "esperado": soma_reais(g.esperado for g in gs),
            "ok": soma_reais(g.esperado for g in gs if g.status in E.CONFIRMADOS),
            "nao_loc": soma_reais(g.esperado for g in gs if g.status in (E.NAO_LOC, E.DIVERGENTE)),
            "sem_extrato": soma_reais(g.esperado for g in gs if g.status in (E.SEM_EXTRATO, E.FORA)),
            "estorno": soma_reais(g.esperado for g in gs if g.status == E.ESTORNO),  # negativo; balde próprio (nem confirmado nem furo)
            "zerado": soma_reais(g.bruto for g in gs if g.status == E.ZERADO),
            "banco_extra": soma_reais(l.valor for l in rc.lancamentos if l.status == E.SEM_REG),
            "dias_div": sum(1 for d in rc.dias if d.status_venda in (E.V_DIF, E.V_SO_VF, E.V_SO_OP)),
            "dias": sum(1 for d in rc.dias if d.status_venda not in E.SEM_COMPARACAO),
            "grupos_ok": sum(1 for g in gs if g.status in E.CONFIRMADOS), "grupos": len(gs),
            "lanc_extra": sum(1 for l in rc.lancamentos if l.status == E.SEM_REG),
        }
    return stats


def totais(stats: dict) -> dict:
    """Soma dos indicadores de todas as modalidades processadas."""
    return {"esp": soma_reais(s["esperado"] for s in stats.values()), "ok": soma_reais(s["ok"] for s in stats.values()),
            "nl": soma_reais(s["nao_loc"] for s in stats.values()), "ver": soma_reais(s["sem_extrato"] for s in stats.values()),
            "est": soma_reais(s["estorno"] for s in stats.values()),
            "lotes_ok": sum(s["grupos_ok"] for s in stats.values()), "lotes": sum(s["grupos"] for s in stats.values())}


def titulo_resumo(stats: dict) -> str:
    t = totais(stats)
    ok, nl, ver, est, esp = t["ok"], t["nl"], t["ver"], t["est"], t["esp"]
    tem_est = abs(est) >= 0.005
    a_receber = reais(centavos(esp) - centavos(est))  # sem estornos: base do percentual de confirmação
    if a_receber <= 0:
        if tem_est:
            return f"Não há recebimentos do Safra para conferir neste período; há {brl(est)} em estornos/ajustes."
        return "Não há recebimentos do Safra para conferir neste período."
    pct = ok / a_receber * 100
    if nl < 0.005 and ver < 0.005 and not tem_est:
        return f"Todos os {brl(esp)} esperados do Safra foram confirmados no banco."
    # o esperado é o MESMO do cartão "Esperado pelo Safra" e do indicador (já com os estornos)
    frase = f"Dos {brl(esp)} esperados do Safra" + (f" (já com {brl(est)} de estornos/ajustes)" if tem_est else "")
    frase += f", {brl(ok)} ({pct:.0f}%) foram confirmados no banco"
    if nl >= 0.005:
        frase += f"; {brl(nl)} não foram localizados"
    if ver >= 0.005:
        frase += f"; {brl(ver)} aguardam o extrato da conta correta"
    if tem_est:
        frase += "; os estornos/ajustes não contam como confirmados nem como falha"
    return frase + "."


def gerar(res: E.Resultado, caminho: str, arquivos: dict, extratos: list[Extrato]) -> dict:
    from . import __version__

    stats = indicadores(res)
    nome_op = "Todas as modalidades" if res.opcao == "todas" else E.NOMES[res.opcao]
    ini, fim = res.periodo_extrato
    meta = f"Extratos de {fmt_data(ini)} a {fmt_data(fim)} · gerado em {dt.datetime.now():%d/%m/%Y %H:%M} · Conciliador v{__version__}"
    # texto vindo dos arquivos de entrada (nomes de arquivo, descrições, NSU...) NUNCA pode virar fórmula (injeção) nem link
    wb = xlsxwriter.Workbook(caminho, {"strings_to_formulas": False, "strings_to_urls": False})
    t = Tema(wb, f"Conciliação de vendas — {nome_op}")
    cats = list(res.categorias)
    tot = totais(stats)
    esp, ok, nl, ver, est, lotes_ok, lotes = tot["esp"], tot["ok"], tot["nl"], tot["ver"], tot["est"], tot["lotes_ok"], tot["lotes"]
    cartoes = [
        ("Esperado pelo Safra", brl(esp), "Líquido a receber, conforme o relatório da operadora." + (f" Já inclui {brl(est)} de estornos/ajustes." if abs(est) >= 0.005 else ""), NAVY),
        ("Confirmado no banco", brl(ok), f"{lotes_ok} de {lotes} lotes de pagamento conferem com o extrato.", NAVY),
        ("Não localizado", brl(nl), "Esperado pelo Safra e sem crédito correspondente no banco.", VINHO),
        ("A verificar", brl(ver), "Conta sem extrato enviado ou data fora do período do extrato.", OURO),
    ]
    ind = [
        ("Dias de venda comparados (Varejo Fácil × Safra)", [stats[c]["dias"] for c in cats], "i"),
        ("   dias com divergência de valor", [stats[c]["dias_div"] for c in cats], "i"),
        ("Líquido esperado do Safra (R$)", [stats[c]["esperado"] for c in cats], "m"),
        ("   confirmado no banco (R$)", [stats[c]["ok"] for c in cats], "m"),
        ("   não localizado / valor divergente no banco (R$)", [stats[c]["nao_loc"] for c in cats], "m"),
        ("   conta sem extrato / fora do período do extrato (R$)", [stats[c]["sem_extrato"] for c in cats], "m"),
        ("   estornos / ajustes, líquido negativo (R$)", [stats[c]["estorno"] for c in cats], "m"),
        ("Venda bruta com recebimento zerado no Safra (R$)", [stats[c]["zerado"] for c in cats], "m"),
        ("Créditos no banco sem registro na operadora (R$)", [stats[c]["banco_extra"] for c in cats], "m"),
        ("Lotes de pagamento conferidos", [f'{stats[c]["grupos_ok"]} de {stats[c]["grupos"]}' for c in cats], "t"),
    ]
    alertas = res.alertas + [f"{E.NOMES[c]}: {a}" for c, rc in res.categorias.items() for a in rc.alertas]
    blocos = [
        ("Arquivos processados", [(k, v, "t") for k, v in arquivos.items()]),
        ("Formatos do Varejo Fácil considerados", [(E.NOMES[c], ", ".join(v), "t") for c, v in res.formatos_considerados.items()]),
        ("Outros formatos do Varejo Fácil, que não entram nesta conciliação (total no período)", [(f"{cod} - {nome}", tot, "m") for cod, nome, tot in res.formatos_ignorados]),
        ("Parâmetros usados nesta conciliação", [(rot, val, "t") for rot, val in res.parametros]),
    ]
    t.resumo("Resumo", f"Conciliação de vendas · {nome_op}", meta, titulo_resumo(stats), cartoes, ["Indicador"] + [E.NOMES[c] for c in cats], ind,
             "Em resumo", alertas or ["Sem alertas."], blocos,
             "Conciliação = confronto entre as vendas (Varejo Fácil), os recebimentos informados pela operadora (Safra) e os créditos do extrato bancário. "
             "Não é lançamento contábil nem apuração de resultado.")

    rows = [[E.NOMES[d.categoria], d.data, d.vf, d.safra_bruto, d.dif_vf, d.status_venda, d.qtd, d.safra_liquido, d.confirmado, d.nao_confirmado,
             d.a_receber, d.zerado, d.estorno, d.status_pagto] for rc in res.categorias.values() for d in rc.dias]
    t.aba_tabela("Vendas por dia", "Vendas por dia · Varejo Fácil × Safra × Banco", "Cada linha é um dia de venda; o pagamento é confirmado pelo extrato.",
                 ["Modalidade", "Data da venda", "Varejo Fácil", "Safra (bruto)", "Diferença VF - Safra", "Status venda", "Qtd Safra", "Safra (líquido)",
                  "Confirmado no banco", "Não confirmado", "A receber (fora do extrato)", "Bruto c/ recebimento zerado", "Estorno / ajuste", "Status pagamento"],
                 "tdmmmsimmmmmms", rows)

    rows = []
    for rc in res.categorias.values():
        for g in rc.grupos:
            l = g.lancs[0] if g.lancs else None
            rows.append([E.NOMES[g.categoria], g.data_pagto, g.produto, g.modalidade, ", ".join(sorted(g.contas)), g.n, g.bruto, g.esperado,
                         l.data if l else None, (l.hora if l else ""), g.recebido if g.lancs else None, g.dif if g.lancs else None, g.status, g.obs])
    t.aba_tabela("Pagamentos Safra x Banco", "Pagamentos · Safra × Extrato bancário", "Um lote = data de pagamento × bandeira × tipo, como o banco lança.",
                 ["Modalidade", "Data pagto (Safra)", "Bandeira", "Tipo", "Conta Safra", "Qtd", "Bruto", "Líquido esperado", "Data no banco", "Hora",
                  "Valor no banco", "Diferença", "Status", "Observação"], "tdttt" + "imm" + "dtmmsn", rows)

    rows = []
    for rc in res.categorias.values():
        for l in sorted(rc.lancamentos, key=lambda x: (x.data, x.hora)):
            rows.append([E.NOMES[rc.categoria], l.data, l.hora, l.descricao, l.valor, l.status, l.arquivo])
    for l in sorted(res.outros_lancamentos, key=lambda x: (x.data, x.hora)):
        rows.append(["(fora da conciliação)", l.data, l.hora, l.descricao, l.valor, l.status, l.arquivo])
    t.aba_tabela("Extrato", "Lançamentos do extrato bancário", "Créditos classificados por modalidade; saídas e demais lançamentos ficam fora da conciliação.",
                 ["Modalidade", "Data", "Hora", "Descrição", "Valor", "Status", "Arquivo"], "tdttmst", rows)

    rows = []
    for rc in res.categorias.values():
        n = E.NOMES[rc.categoria]
        for d in rc.dias:
            if d.status_venda in (E.V_DIF, E.V_SO_VF, E.V_SO_OP):
                rows.append([n, "Venda x Operadora", d.data, d.status_venda, d.dif_vf, f"VF {brl(d.vf)} x Safra {brl(d.safra_bruto)}"])
        for g in rc.grupos:
            if g.status not in E.CONFIRMADOS:
                rows.append([n, "Operadora x Banco", g.data_pagto, g.status, reais(centavos(g.esperado) - centavos(g.recebido if g.lancs else 0)),
                             f"{g.produto} {g.modalidade} ({g.n} transações) {g.obs}".strip()])
        for l in rc.lancamentos:
            if l.status == E.SEM_REG:
                rows.append([n, "Banco sem operadora", l.data, l.status, l.valor, f"{l.descricao} {l.hora}".strip()])
    rows.sort(key=lambda x: (x[0], x[2]))
    t.aba_tabela("Divergências", "Divergências", "Tudo o que não fechou, em uma lista única.",
                 ["Modalidade", "Etapa", "Data", "Status", "Valor em aberto (R$)", "Detalhe"], "ttdsmn", rows, cor_aba=VINHO)

    rows = [[E.NOMES.get(tr.categoria, "?"), tr.data_venda, tr.data_pagto, tr.nsu, tr.produto, tr.modalidade, tr.bruto, tr.taxa_pct, tr.liquido,
             tr.conta, tr.negociacao, tr.status_pagto, tr.linha] for tr in res.transacoes if tr.categoria in res.categorias]
    t.aba_tabela("Transações Safra", "Transações do Safra", "Uma linha por transação do relatório da operadora, com o status do pagamento no banco.",
                 ["Modalidade", "Data venda", "Data pagto", "NSU", "Bandeira", "Tipo", "Bruto", "Taxa %", "Líquido", "Conta", "Negociação",
                  "Status do pagamento", "Linha no CSV"], "tddtttmpmttsi", rows)

    arq_safra = arquivos.get("Safra", "")
    rows = [["Linha duplicada (removida)", arq_safra, tr.linha, tr.data_venda, tr.nsu, f"{tr.produto} {tr.modalidade}", tr.bruto, tr.liquido,
             "Mesma venda (mesmo NSU e valores) repetida no relatório; só uma foi considerada."] for tr in res.duplicadas]
    rows += [["Líquido ≠ bruto - taxa", arq_safra, tr.linha, tr.data_venda, tr.nsu, f"{tr.produto} {tr.modalidade} taxa {tr.taxa_pct}%", tr.bruto,
              tr.liquido, "O líquido recebido não bate com bruto menos a taxa informada."] for tr in res.anomalias_taxa]
    rows += [["NSU em notação científica", arq_safra, tr.linha, tr.data_venda, tr.nsu, f"{tr.produto} {tr.modalidade}", tr.bruto, tr.liquido,
              "O Excel truncou o NSU (perdeu dígitos); ele não foi usado para casar nem para detectar duplicidade."]
             for tr in res.transacoes if tr.categoria in res.categorias and E.nsu_cientifico(tr.nsu)]
    rows += [[f"Linha ilegível ignorada ({i.origem or 'arquivo'})", i.arquivo, i.linha, None, "", "", None, None, i.motivo] for i in res.linhas_ignoradas]
    t.aba_tabela("Qualidade dos dados", "Qualidade dos dados", "Linhas dos arquivos de entrada que exigem atenção (duplicadas, ilegíveis, NSU truncado...).",
                 ["Tipo", "Arquivo", "Linha", "Data venda", "NSU", "Produto", "Bruto", "Líquido", "Detalhe"], "ttidttmmn", rows, cor_aba="#6B6B6B")
    wb.close()
    return stats
