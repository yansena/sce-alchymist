"""Arquivo de pendências: dias e vendas que não foram conciliados (gerado quando o período tem mais de um dia)."""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from typing import NamedTuple

from . import engine as E
from .util import brl, centavos, reais, soma_reais

NAO_VERIFICAVEL = (E.SEM_EXTRATO, E.FORA)
PAGTO_COM_FURO = ("NÃO CONFIRMADO NO BANCO", "RECEBIMENTO ZERADO")
TIPO_FURO, TIPO_ESTORNO, TIPO_NAO_VERIFICAVEL = "FURO", "ESTORNO", "Não verificável"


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
    if d.estorno:
        partes.append(f"Estorno/ajuste no Safra: {brl(d.estorno)} (não é falta de pagamento; confira a origem)")
    return "; ".join(partes)


class PendVenda(NamedTuple):
    """Aba 'Por dia de venda' (uma linha por dia com furo)."""
    modalidade: str
    data: dt.date
    vf: float
    safra_bruto: float
    dif: float
    status_venda: str
    safra_liquido: float
    confirmado: float
    nao_confirmado: float
    a_receber: float
    status_pagto: str
    onde: str


class PendPagto(NamedTuple):
    """Aba 'Por dia de pagamento'. `banco` = o que o banco pagou aos lotes da data (confirmados E divergentes);
    `sem_registro` = créditos da data que nenhum lote explica (NÃO entram em `banco`)."""
    modalidade: str
    data: dt.date
    esperado: float
    banco: float
    dif: float
    lotes: int
    pendentes: int
    sem_registro: float
    onde: str


class PendVendaNaoConciliada(NamedTuple):
    """Aba 'Vendas não conciliadas' (uma linha por transação do Safra)."""
    modalidade: str
    data_venda: dt.date
    data_pagto: dt.date
    nsu: str
    produto: str
    tipo_modalidade: str
    bruto: float
    liquido: float
    conta: str
    status: str
    tipo: str
    detalhe: str


class PendCredito(NamedTuple):
    """Aba 'Créditos sem venda'."""
    modalidade: str
    data: dt.date
    hora: str
    descricao: str
    valor: float
    arquivo: str


def _onde_furo_pagto(pend: int, sem_reg: float, divergentes: int) -> str:
    partes = []
    if pend - divergentes > 0:
        partes.append("Safra esperava e o banco não recebeu")
    if divergentes:
        partes.append("Banco pagou valor diferente do esperado")
    if sem_reg:
        partes.append("Banco recebeu créditos sem registro no Safra")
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
            # dia com estorno/ajuste NÃO conta como dia OK: entra na aba "Por dia de venda" (a origem está em "Onde está o furo")
            if d.status_venda in (E.V_DIF, E.V_SO_VF, E.V_SO_OP) or d.status_pagto in PAGTO_COM_FURO or d.estorno:
                por_venda.append(PendVenda(n, d.data, d.vf, d.safra_bruto, d.dif_vf, d.status_venda, d.safra_liquido, d.confirmado,
                                           d.nao_confirmado, d.a_receber, d.status_pagto, _onde_furo_venda(d)))
            else:
                ok_dias += 1
        pg: dict[dt.date, dict] = defaultdict(lambda: {"esperado": 0, "banco": 0, "lotes": 0, "pend": 0, "diverg": 0, "sem_reg": 0})
        for g in rc.grupos:
            a = pg[g.data_pagto]
            if g.status == E.ESTORNO:  # não é crédito esperado no banco: fora de 'esperado', 'lotes' e 'pendentes' (aparece em "Vendas não conciliadas")
                continue
            a["esperado"] += centavos(g.esperado)
            a["lotes"] += 1
            if g.status not in E.CONFIRMADOS:
                a["pend"] += 1
            if g.status == E.DIVERGENTE:
                a["diverg"] += 1
            if g.lancs:  # o banco pagou algo a este lote (confirmado ou valor divergente)
                a["banco"] += centavos(g.recebido)
        for l in rc.lancamentos:
            if l.status == E.SEM_REG:  # crédito sem lote: só na coluna própria, nunca em 'banco recebeu'
                pg[l.data]["sem_reg"] += centavos(l.valor)
        for dia, a in sorted(pg.items()):
            if a["pend"] or a["sem_reg"]:
                por_pagto.append(PendPagto(n, dia, reais(a["esperado"]), reais(a["banco"]), reais(a["banco"] - a["esperado"]), a["lotes"], a["pend"],
                                           reais(a["sem_reg"]), _onde_furo_pagto(a["pend"], a["sem_reg"], a["diverg"])))
        for g in rc.grupos:
            if g.status in E.CONFIRMADOS:
                continue
            tipo = TIPO_ESTORNO if g.status == E.ESTORNO else TIPO_NAO_VERIFICAVEL if g.status in NAO_VERIFICAVEL else TIPO_FURO
            for t in g.trans:
                vendas.append(PendVendaNaoConciliada(n, t.data_venda, t.data_pagto, t.nsu, t.produto, t.modalidade, t.bruto, t.liquido, t.conta,
                                                     g.status, tipo, g.obs or ("lote " + brl(g.esperado))))
        for l in rc.lancamentos:
            if l.status == E.SEM_REG:
                creditos.append(PendCredito(n, l.data, l.hora, l.descricao, l.valor, l.arquivo))
    vendas.sort(key=lambda r: ((TIPO_FURO, TIPO_ESTORNO, TIPO_NAO_VERIFICAVEL).index(r.tipo), r.modalidade, r.data_venda))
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
    wb = xlsxwriter.Workbook(caminho, {"strings_to_formulas": False, "strings_to_urls": False})  # texto de entrada nunca vira fórmula/link
    t = Tema(wb, f"Pendências da conciliação — {nome_op}")
    furos = [v for v in dados["vendas"] if v.tipo == TIPO_FURO]
    est = [v for v in dados["vendas"] if v.tipo == TIPO_ESTORNO]
    nv = [v for v in dados["vendas"] if v.tipo == TIPO_NAO_VERIFICAVEL]
    val_est = soma_reais(v.liquido for v in est)
    val_furos = soma_reais(v.liquido for v in furos)
    val_nv = soma_reais(v.liquido for v in nv)
    val_cred = soma_reais(c.valor for c in dados["creditos"])
    pag_esperado = soma_reais(p.esperado for p in dados["pagto"])
    pag_banco = soma_reais(p.banco for p in dados["pagto"])
    if furos:
        titulo = f"{len(furos)} venda(s) do Safra, {brl(val_furos)}, não foram localizadas no banco."
        if est:
            titulo += f" Além disso, {brl(val_est)} em estornos/ajustes (à parte, não são falta de pagamento)."
    elif est or nv or dados["creditos"] or dados["venda"]:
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
        ("Estornos / ajustes, líquido negativo (aba 'Vendas não conciliadas', tipo ESTORNO)", [len(est)], "i"),
        ("   valor líquido (R$)", [val_est], "m"),
        ("Vendas não verificáveis", [len(nv)], "i"),
        ("   valor líquido (R$)", [val_nv], "m"),
        ("Créditos no banco sem registro no Safra (aba 'Créditos sem venda')", [len(dados["creditos"])], "i"),
        ("   valor (R$)", [val_cred], "m"),
        ("Safra esperava nas datas com pendência (R$)", [pag_esperado], "m"),
        ("Banco recebeu nessas datas (R$)", [pag_banco], "m"),
        ("Créditos no banco sem registro (R$)", [val_cred], "m"),
    ]
    dicas = ["Por dia de venda: Varejo Fácil × Safra × banco, só os dias com furo, e a etapa em que ele está.",
             "Por dia de pagamento: o que o Safra esperava pagar em uma data × o que o banco recebeu.",
             "Vendas não conciliadas: cada venda do Safra sem pagamento no banco. FURO = o banco deveria ter recebido; "
             "ESTORNO = valor líquido negativo no Safra (estorno/ajuste): total à parte, não é falta de pagamento nem entra no valor dos furos; "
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
