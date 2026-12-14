"""Arquivo de pendências: dias e vendas que não foram conciliados (gerado quando o período tem mais de um dia)."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict

from . import engine as E
from .util import brl

NAO_VERIFICAVEL = (E.SEM_EXTRATO, E.FORA)
PAGTO_COM_FURO = ("NÃO CONFIRMADO NO BANCO", "RECEBIMENTO ZERADO")


def multiplos_dias(res: E.Resultado) -> bool:
    """Mais de um dia de venda comparado ou mais de uma data de pagamento."""
    vendas = {d.data for rc in res.categorias.values() for d in rc.dias if d.status_venda not in E.SEM_COMPARACAO}
    pagtos = {g.data_pagto for rc in res.categorias.values() for g in rc.grupos}
    return len(vendas) > 1 or len(pagtos) > 1


def _onde_furo_venda(d: E.DiaVenda) -> str:
    partes = []
    if d.status_venda == E.V_SO_VF:
        partes.append("Varejo Fácil vendeu e o Safra não tem registro (venda não processada pela operadora?)")
    elif d.status_venda == E.V_SO_OP:
        partes.append("Safra processou e o Varejo Fácil não tem venda neste formato")
    elif d.status_venda == E.V_DIF:
        partes.append(f"Varejo Fácil {'maior' if d.dif_vf > 0 else 'menor'} que o Safra em {brl(abs(d.dif_vf))}"
                      + (" (venda sem processamento na operadora?)" if d.dif_vf > 0 else " (venda na operadora sem lançamento no Varejo Fácil?)"))
    if d.status_pagto == "NÃO CONFIRMADO NO BANCO":
        partes.append(f"Safra não confirmado no banco: {brl(d.nao_confirmado)}")
    elif d.status_pagto == "RECEBIMENTO ZERADO":
        partes.append(f"Recebimento zerado no Safra (bruto {brl(d.zerado)})")
    return "; ".join(partes)


def coletar(res: E.Resultado) -> dict:
    por_venda, por_pagto, vendas, creditos = [], [], [], []
    ok_dias = tot_dias = 0
    for cat, rc in res.categorias.items():
        n = E.NOMES[cat]
        for d in rc.dias:
            if d.status_venda in E.SEM_COMPARACAO:
                continue
            tot_dias += 1
            if d.status_venda in (E.V_DIF, E.V_SO_VF, E.V_SO_OP) or d.status_pagto in PAGTO_COM_FURO:
                por_venda.append([n, d.data, d.vf, d.safra_bruto, d.dif_vf, d.status_venda, d.safra_liquido, d.confirmado, d.nao_confirmado,
                                  d.a_receber, d.status_pagto, _onde_furo_venda(d)])
            else:
                ok_dias += 1
        pg = defaultdict(lambda: [0.0, 0.0, 0, 0])  # esperado, banco, lotes, lotes com pendência
        for g in rc.grupos:
            a = pg[g.data_pagto]
            a[0] += g.esperado
            a[2] += 1
            if g.status not in E.CONFIRMADOS:
                a[3] += 1
            else:
                a[1] += g.recebido
        for l in rc.lancamentos:
            if l.status == E.SEM_REG:
                pg[l.data][1] += l.valor
        for dia, (esp, ban, lotes, pend) in sorted(pg.items()):
            sem_reg = sum(l.valor for l in rc.lancamentos if l.data == dia and l.status == E.SEM_REG)
            if pend or sem_reg:
                por_pagto.append([n, dia, round(esp, 2), round(ban, 2), round(ban - esp, 2), lotes, pend, sem_reg,
                                  "Safra esperava e o banco não recebeu" if pend and not sem_reg else
                                  "Banco recebeu sem registro no Safra" if sem_reg and not pend else "Lotes sem pagamento e créditos sem registro"])
        for g in rc.grupos:
            if g.status in E.CONFIRMADOS:
                continue
            tipo = "Não verificável" if g.status in NAO_VERIFICAVEL else "FURO"
            for t in g.trans:
                vendas.append([n, t.data_venda, t.data_pagto, t.nsu, t.produto, t.modalidade, t.bruto, t.liquido, t.conta, g.status, tipo,
                               g.obs or ("lote " + brl(g.esperado))])
        for l in rc.lancamentos:
            if l.status == E.SEM_REG:
                creditos.append([n, l.data, l.hora, l.descricao, l.valor, l.arquivo])
    vendas.sort(key=lambda r: (r[10] != "FURO", r[0], r[1]))
    return dict(venda=por_venda, pagto=por_pagto, vendas=vendas, creditos=creditos, ok_dias=ok_dias, tot_dias=tot_dias)


def tem_pendencia(dados: dict) -> bool:
    return any(dados[k] for k in ("venda", "pagto", "vendas", "creditos"))


def gerar(res: E.Resultado, caminho: str, dados: dict | None = None) -> dict:
    import xlsxwriter

    from . import __version__
    from .estilo import NAVY, OURO, VINHO, Tema

    dados = dados or coletar(res)
    nome_op = "Todas as modalidades" if res.opcao == "todas" else E.NOMES[res.opcao]
    meta = f"Gerado em {dt.datetime.now():%d/%m/%Y %H:%M} · Conciliador v{__version__}"
    wb = xlsxwriter.Workbook(caminho)
    t = Tema(wb, f"Pendências da conciliação — {nome_op}")
    furos = [v for v in dados["vendas"] if v[10] == "FURO"]
    nv = [v for v in dados["vendas"] if v[10] != "FURO"]
    val_furos = sum(v[7] for v in furos)
    val_nv = sum(v[7] for v in nv)
    val_cred = sum(c[4] for c in dados["creditos"])
    if furos:
        titulo = f"{len(furos)} venda(s) do Safra, {brl(val_furos)}, não foram localizadas no banco."
    elif nv or dados["creditos"] or dados["venda"]:
        titulo = "Nenhuma venda deixou de ser paga, mas há pontos a verificar."
    else:
        titulo = "Nenhuma pendência encontrada."
    cartoes = [
        ("Vendas não localizadas", str(len(furos)), f"{brl(val_furos)} líquidos esperados e não recebidos no banco.", VINHO),
        ("Não verificáveis", str(len(nv)), f"{brl(val_nv)} em contas sem extrato ou fora do período do extrato.", OURO),
        ("Dias de venda com pendência", f"{len(dados['venda'])} de {dados['tot_dias']}", "Dias em que Varejo Fácil, Safra e banco não fecham.", NAVY),
        ("Créditos sem venda", str(len(dados["creditos"])), f"{brl(val_cred)} recebidos no banco sem registro no Safra.", NAVY),
    ]
    ind = [
        ("Dias de venda comparados (Varejo Fácil × Safra)", [dados["tot_dias"]], "i"),
        ("   dias com pendência (aba 'Por dia de venda')", [len(dados["venda"])], "i"),
        ("Datas de pagamento com pendência (aba 'Por dia de pagamento')", [len(dados["pagto"])], "i"),
        ("Vendas não localizadas no banco (aba 'Vendas não conciliadas')", [len(furos)], "i"),
        ("   valor líquido (R$)", [val_furos], "m"),
        ("Vendas não verificáveis", [len(nv)], "i"),
        ("   valor líquido (R$)", [val_nv], "m"),
        ("Créditos no banco sem registro no Safra (aba 'Créditos sem venda')", [len(dados["creditos"])], "i"),
        ("   valor (R$)", [val_cred], "m"),
    ]
    dicas = ["Por dia de venda: Varejo Fácil × Safra × banco, só os dias com furo, e a etapa em que ele está.",
             "Por dia de pagamento: o que o Safra esperava pagar em uma data × o que o banco recebeu.",
             "Vendas não conciliadas: cada venda do Safra sem pagamento no banco. FURO = o banco deveria ter recebido; "
             "Não verificável = falta o extrato da conta de recebimento (ou a data está fora do extrato): é falta de dado, não erro.",
             "Créditos sem venda: dinheiro que entrou no banco e o Safra não explica."]
    t.resumo("Resumo", f"Pendências da conciliação · {nome_op}", meta, titulo, cartoes, ["Indicador", "Total"], ind, "Como ler este arquivo", dicas, [],
             "Este arquivo lista somente o que não foi conciliado, para localizar onde está a falha da informação entre venda, operadora e banco.",
             cor_aba=VINHO)
    t.aba_tabela("Por dia de venda", "Pendências · por dia de venda", "Varejo Fácil × Safra × banco: só os dias com divergência.",
                 ["Modalidade", "Data da venda", "Varejo Fácil", "Safra (bruto)", "Diferença VF - Safra", "Status venda", "Safra (líquido)",
                  "Confirmado no banco", "Não confirmado", "A receber (fora do extrato)", "Status pagamento", "Onde está o furo"], "tdmmmsmmmmsn",
                 sorted(dados["venda"], key=lambda x: (x[1], x[0])), cor_aba=VINHO)
    t.aba_tabela("Por dia de pagamento", "Pendências · por data de pagamento", "O que o Safra esperava pagar × o que o banco recebeu.",
                 ["Modalidade", "Data de pagamento", "Safra esperava (líquido)", "Banco recebeu", "Diferença", "Lotes", "Lotes com pendência",
                  "Créditos sem registro (R$)", "Onde está o furo"], "tdmmmiimn", dados["pagto"], cor_aba=VINHO)
    t.aba_tabela("Vendas não conciliadas", "Pendências · vendas não conciliadas", "Cada venda do Safra que não encontrou pagamento no banco.",
                 ["Modalidade", "Data da venda", "Data de pagamento", "NSU", "Bandeira", "Tipo", "Bruto", "Líquido", "Conta", "Status",
                  "Tipo da pendência", "Detalhe"], "tddtttmmtssn", dados["vendas"], cor_aba=VINHO)
    t.aba_tabela("Créditos sem venda", "Pendências · créditos no banco sem venda", "Entradas no extrato que o relatório do Safra não explica.",
                 ["Modalidade", "Data", "Hora", "Descrição", "Valor", "Arquivo"], "tdttmt", dados["creditos"], cor_aba=VINHO)
    wb.close()
    return dados
