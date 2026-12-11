"""Motor de conciliação: Varejo Fácil x Safra (por dia de venda) e Safra x Banco (por data de pagamento)."""
from __future__ import annotations

import copy
import datetime as dt
import re
from collections import defaultdict
from dataclasses import dataclass, field
from itertools import combinations

from .models import Extrato, Lancamento, LinhaVF, Transacao
from .parsers.safra import remover_complementares
from .util import brl, conta_compativel, fmt_data, sem_acentos

CATEGORIAS = ("credito", "debito", "pix")
NOMES = {"credito": "Crédito", "debito": "Débito", "pix": "Pix"}

# status de pagamento (Safra x Banco)
OK = "OK"
OUTRA_DATA = "PAGO EM OUTRA DATA"
DIVERGENTE = "VALOR DIVERGENTE"
NAO_LOC = "NÃO LOCALIZADO NO BANCO"
SEM_REG = "SEM REGISTRO NA OPERADORA"
SEM_EXTRATO = "CONTA SEM EXTRATO"
FORA = "FORA DO PERÍODO DO EXTRATO"
ZERADO = "RECEBIMENTO ZERADO"
CONFIRMADOS = (OK, OUTRA_DATA)

# status de venda (Varejo Fácil x Safra)
V_OK = "OK"
V_DIF = "DIVERGENTE"
V_SO_VF = "SÓ NO VAREJO FÁCIL"
V_SO_OP = "SÓ NA OPERADORA"
V_FORA = "FORA DO PERÍODO DO SAFRA"
V_FORA_VF = "FORA DO PERÍODO DO VAREJO FÁCIL"
SEM_COMPARACAO = (V_FORA, V_FORA_VF)


@dataclass
class Grupo:
    categoria: str
    data_pagto: dt.date
    produto: str
    modalidade: str
    trans: list[Transacao]
    esperado: float
    contas: set
    status: str = ""
    lancs: list[Lancamento] = field(default_factory=list)
    recebido: float = 0.0
    obs: str = ""

    @property
    def n(self) -> int:
        return len(self.trans)

    @property
    def bruto(self) -> float:
        return round(sum(t.bruto for t in self.trans), 2)

    @property
    def dif(self) -> float:
        return round(self.recebido - self.esperado, 2)


@dataclass
class DiaVenda:
    categoria: str
    data: dt.date
    vf: float
    safra_bruto: float
    safra_liquido: float
    qtd: int
    status_venda: str
    confirmado: float = 0.0
    nao_confirmado: float = 0.0
    a_receber: float = 0.0
    zerado: float = 0.0  # venda bruta cujo valor recebido veio zerado no Safra
    status_pagto: str = ""

    @property
    def dif_vf(self) -> float:
        return round(self.vf - self.safra_bruto, 2)


@dataclass
class ResultadoCategoria:
    categoria: str
    dias: list[DiaVenda]
    grupos: list[Grupo]
    lancamentos: list[Lancamento]
    modo_pix: str = ""
    alertas: list[str] = field(default_factory=list)


@dataclass
class Resultado:
    opcao: str
    categorias: dict[str, ResultadoCategoria]
    transacoes: list[Transacao]
    duplicadas: list[Transacao]
    anomalias_taxa: list[Transacao]
    alertas: list[str]
    formatos_ignorados: list[tuple[str, str, float]]
    formatos_considerados: dict[str, list[str]]
    outros_lancamentos: list[Lancamento]
    periodo_extrato: tuple[dt.date | None, dt.date | None]


# ===================================================================================== preparação
def mapear_vf(linhas: list[LinhaVF], cfg: dict) -> None:
    por_codigo = {c: cat for cat, codigos in cfg["formatos_vf"].items() for c in codigos}
    for l in linhas:
        l.categoria = por_codigo.get(l.codigo)


def remover_duplicados(trans: list[Transacao]) -> tuple[list[Transacao], list[Transacao]]:
    vistos: set = set()
    boas, dups = [], []
    for t in trans:
        k = (t.data_venda, t.data_pagto, t.nsu, t.produto, t.modalidade, t.parcela, t.bruto, t.taxa_pct, t.liquido, t.conta)
        if k in vistos:
            t.duplicada = True
            dups.append(t)
        else:
            vistos.add(k)
            boas.append(t)
    return boas, dups


def classificar_lancamentos(extratos: list[Extrato], cfg: dict) -> tuple[dict[str, list[Lancamento]], list[Lancamento]]:
    rx = {c: re.compile(sem_acentos(p), re.I) for c, p in cfg["extrato_regex"].items()}
    por_cat: dict[str, list[Lancamento]] = {c: [] for c in CATEGORIAS}
    outros: list[Lancamento] = []
    for e in extratos:
        for l in e.lancamentos:
            l = copy.copy(l)
            desc = sem_acentos(l.descricao)
            cat = None
            if l.valor > 0:
                cat = next((c for c in CATEGORIAS if rx[c].search(desc)), None)
            if cat:
                l.categoria = cat
                por_cat[cat].append(l)
            else:
                l.status = "NÃO CLASSIFICADO" if l.valor > 0 else "SAÍDA"
                outros.append(l)
    return por_cat, outros


# ===================================================================================== casamento
def _tol(gs: list[Grupo], cfg: dict) -> float:
    return max(cfg["tolerancia_pagamento"], cfg["tolerancia_por_transacao"] * sum(g.n for g in gs))


def _anexar(g: Grupo, ls: list[Lancamento], status: str, obs: str = "") -> None:
    g.lancs, g.status, g.obs = ls, status, obs
    g.recebido = round(sum(l.valor for l in ls), 2)
    for l in ls:
        l.status = status


def casar(grupos: list[Grupo], lancs: list[Lancamento], cfg: dict, combinar: bool = True) -> None:
    """Associa grupos esperados (Safra) a lançamentos do banco. Altera grupos/lançamentos in-place."""
    livres = lambda: [l for l in lancs if l.status == ""]  # noqa: E731
    ativos = [g for g in grupos if g.status == ""]
    # 1) mesma data e valor
    for g in sorted(ativos, key=lambda g: -g.esperado):
        cand = [l for l in livres() if l.data == g.data_pagto and abs(l.valor - g.esperado) <= _tol([g], cfg)]
        if cand:
            _anexar(g, [min(cand, key=lambda l: abs(l.valor - g.esperado))], OK)
    # 2) mesma data: um lançamento paga vários lotes, ou um lote é pago em vários lançamentos
    if combinar:
        datas = {g.data_pagto for g in grupos if g.status == ""}
        for d in sorted(datas):
            ug = [g for g in grupos if g.status == "" and g.data_pagto == d]
            ul = [l for l in livres() if l.data == d]
            if len(ug) > 12 or len(ul) > 12:
                continue
            for l in sorted(ul, key=lambda x: -x.valor):
                for r in (2, 3):
                    achou = next((c for c in combinations([g for g in ug if g.status == ""], r)
                                  if abs(sum(g.esperado for g in c) - l.valor) <= _tol(list(c), cfg)), None)
                    if achou:
                        l.status = OK
                        for g in achou:
                            g.lancs, g.status, g.recebido = [l], OK, g.esperado
                            g.obs = "pago junto com outros lotes no mesmo lançamento"
                        break
            for g in [g for g in ug if g.status == ""]:
                ul = [l for l in livres() if l.data == d]
                for r in (2, 3):
                    achou = next((c for c in combinations(ul, r) if abs(sum(l.valor for l in c) - g.esperado) <= _tol([g], cfg)), None)
                    if achou:
                        _anexar(g, list(achou), OK, "pago em mais de um lançamento")
                        for l in achou:
                            l.status = OK
                        break
    # 3) outra data (até N dias)
    jan = cfg["janela_dias_pagamento"]
    for g in sorted([g for g in grupos if g.status == ""], key=lambda g: -g.esperado):
        cand = [l for l in livres() if 0 < abs((l.data - g.data_pagto).days) <= jan and abs(l.valor - g.esperado) <= _tol([g], cfg)]
        if cand:
            l = min(cand, key=lambda l: (abs((l.data - g.data_pagto).days), abs(l.valor - g.esperado)))
            dias = (l.data - g.data_pagto).days
            _anexar(g, [l], OUTRA_DATA, f"pago em {fmt_data(l.data)} ({dias:+d} dia(s))")
            l.status = OUTRA_DATA
    # 4) mesmo dia, sobrou um lote e um lançamento: valor diferente
    for d in {g.data_pagto for g in grupos if g.status == ""}:
        ug = [g for g in grupos if g.status == "" and g.data_pagto == d]
        ul = [l for l in livres() if l.data == d]
        if len(ug) == 1 and len(ul) == 1:
            _anexar(ug[0], [ul[0]], DIVERGENTE, f"banco {brl(ul[0].valor)} x operadora {brl(ug[0].esperado)}")
            ul[0].status = DIVERGENTE
    for g in grupos:
        if g.status == "":
            g.status = NAO_LOC
    for l in lancs:
        if l.status == "":
            l.status = SEM_REG


# ===================================================================================== grupos
def grupos_cartao(trans: list[Transacao], categoria: str) -> list[Grupo]:
    d: dict = defaultdict(list)
    for t in trans:
        d[(t.data_pagto, t.produto, t.modalidade, t.conta)].append(t)
    return [Grupo(categoria, k[0], k[1], k[2], ts, round(sum(t.liquido for t in ts), 2), {t.conta for t in ts})
            for k, ts in sorted(d.items())]


def grupos_pix(trans: list[Transacao], modo: str) -> list[Grupo]:
    if modo == "dia":
        d: dict = defaultdict(list)
        for t in trans:
            d[t.data_pagto].append(t)
        return [Grupo("pix", k, "Pix", "Pix (total do dia)", ts, round(sum(t.liquido for t in ts), 2), {t.conta for t in ts})
                for k, ts in sorted(d.items())]
    return [Grupo("pix", t.data_pagto, "Pix", "Pix", [t], t.bruto if modo == "individual_bruto" else t.liquido, {t.conta})
            for t in trans]


MODOS_PIX = {"individual_liquido": "cada Pix lançado pelo valor líquido", "individual_bruto": "cada Pix lançado pelo valor bruto",
             "dia": "Pix somados por dia"}


# ===================================================================================== motor
def _cobertura(datas: set[dt.date], lacuna: int) -> list[tuple[dt.date, dt.date]]:
    ds = sorted(datas)
    faixas: list[list[dt.date]] = []
    for d in ds:
        if faixas and (d - faixas[-1][1]).days <= lacuna + 1:
            faixas[-1][1] = d
        else:
            faixas.append([d, d])
    return [(a, b) for a, b in faixas]


def conciliar(opcao: str, vf: list[LinhaVF], trans_brutas: list[Transacao], extratos: list[Extrato], cfg: dict) -> Resultado:
    cats = list(CATEGORIAS) if opcao == "todas" else [opcao]
    mapear_vf(vf, cfg)
    trans_brutas, n_compl = remover_complementares(trans_brutas)
    if cfg["remover_duplicados"]:
        trans, dups = remover_duplicados(trans_brutas)
    else:
        trans, dups = list(trans_brutas), []
    alertas: list[str] = []
    grav = [t for t in trans if t.negociacao.lower().startswith("gravad") and t.categoria in cats]
    if grav:
        alertas.append(f"Safra: {len(grav)} parcela(s) com gravame, {brl(sum(t.liquido for t in grav))} pagos na conta do gravame "
                       f"({', '.join(sorted({t.conta for t in grav}))}); a parte livre vem em outra linha/conta do mesmo NSU.")
    parc = [t for t in trans if t.total_parcelas > 1 and t.categoria in cats]
    if parc:
        alertas.append(f"Safra: {len(parc)} parcela(s) de vendas parceladas — a comparação por dia de venda só enxerga as parcelas pagas no período.")
    dups_sel = [t for t in dups if t.categoria in cats]
    if dups_sel:
        alertas.append(f"Safra: {len(dups_sel)} linha(s) 100% idênticas removidas (somavam {brl(sum(t.liquido for t in dups_sel))} líquidos).")
    nsu_ci = [t for t in trans if t.categoria in cats and re.fullmatch(r"\d[.,]\d+E\+\d+", t.nsu, re.I)]
    if nsu_ci:
        alertas.append(f"Safra: {len(nsu_ci)} NSU em notação científica (Excel truncou o número) — NSU não foi usado para casar.")
    sem_cat = [t for t in trans if t.categoria is None]
    if sem_cat:
        alertas.append(f"Safra: {len(sem_cat)} transação(ões) com modalidade desconhecida ignoradas ({', '.join(sorted({t.modalidade for t in sem_cat}))}).")

    # taxas
    anomalias = []
    zerados = [t for t in trans if t.categoria in cats and t.liquido < 0.005 and t.bruto > cfg["tolerancia_taxa"]]
    if zerados:
        por_conta = sorted({t.conta for t in zerados})
        alertas.append(f"Safra: {len(zerados)} transação(ões) com valor recebido ZERADO (venda bruta de {brl(sum(t.bruto for t in zerados))}; "
                       f"conta {', '.join(por_conta)}) — confirmar se é gravame/cessão do recebível.")
    ids_zero = {id(t) for t in zerados}
    for c in cats:
        ts = [t for t in trans if t.categoria == c and id(t) not in ids_zero]
        if c == "pix":
            tarifas = defaultdict(int)
            for t in ts:
                tarifas[round(t.bruto - t.liquido, 2)] += 1
            if tarifas:
                moda, qtd = max(tarifas.items(), key=lambda kv: kv[1])
                if qtd / len(ts) >= 0.9:
                    anomalias += [t for t in ts if abs(round(t.bruto - t.liquido, 2) - moda) > cfg["tolerancia_taxa"]]
                    pct = ts[0].taxa_pct
                    if all(t.liquido_parcela is None for t in ts) and abs(moda - ts[0].bruto * pct / 100) > cfg["tolerancia_taxa"] and len({t.taxa_pct for t in ts}) == 1:
                        alertas.append(f"Pix: o desconto real é fixo de {brl(moda)} por transação, mas o relatório informa taxa de {pct}% (fica só como aviso).")
                else:
                    anomalias += ts
        else:
            anomalias += [t for t in ts if t.bruto > 0 and abs(round(t.bruto * (1 - t.taxa_pct / 100), 2)
                                                               - (t.liquido_parcela if t.liquido_parcela is not None else t.liquido)) > cfg["tolerancia_taxa"]]
    if anomalias:
        alertas.append(f"Safra: {len(anomalias)} transação(ões) com líquido diferente do bruto menos a taxa informada.")

    # extratos
    por_cat, outros = classificar_lancamentos(extratos, cfg)
    contas_ext = [e.conta for e in extratos if e.conta]
    ini = min((e.inicio for e in extratos if e.inicio), default=None)
    fim = max((e.fim for e in extratos if e.fim), default=None)

    res: dict[str, ResultadoCategoria] = {}
    for c in cats:
        ts = [t for t in trans if t.categoria == c]
        al: list[str] = []
        lancs = por_cat[c]
        modo = ""
        if not ts:
            al.append("Sem transações desta modalidade no relatório do Safra.")
        if not lancs:
            al.append("Nenhum lançamento deste tipo foi reconhecido nos extratos informados "
                      "(confira se o extrato é do banco que recebe esta modalidade).")

        def preparar(grupos: list[Grupo]) -> None:
            for g in grupos:
                if g.esperado < 0.005:
                    g.status, g.obs = ZERADO, f"venda bruta {brl(g.bruto)} com valor recebido zerado"
                elif contas_ext and not all(any(conta_compativel(ct, ce) for ce in contas_ext) for ct in g.contas):
                    g.status, g.obs = SEM_EXTRATO, "conta de recebimento: " + ", ".join(sorted(g.contas))
                elif (ini and g.data_pagto < ini) or (fim and g.data_pagto > fim):
                    g.status, g.obs = FORA, f"extrato cobre {fmt_data(ini)} a {fmt_data(fim)}"

        if c == "pix":
            melhor = None
            for m in MODOS_PIX:
                gs, ls = grupos_pix(ts, m), [copy.copy(l) for l in lancs]
                preparar(gs)
                casar(gs, ls, cfg, combinar=(m == "dia"))
                avaliados = [g for g in gs if g.status not in (SEM_EXTRATO, FORA)]
                total = sum(g.esperado for g in avaliados) or 1.0
                score = sum(g.esperado for g in avaliados if g.status in CONFIRMADOS) / total
                if melhor is None or score > melhor[0] + 1e-9:
                    melhor = (score, m, gs, ls)
            _, modo, grupos, lancs = melhor if melhor else (0, "individual_liquido", [], [])
            if ts and any(g.status in CONFIRMADOS for g in grupos):
                al.append(f"Pix: o extrato foi conciliado com {MODOS_PIX[modo]}.")
        else:
            grupos = grupos_cartao(ts, c)
            lancs = [copy.copy(l) for l in lancs]
            preparar(grupos)
            casar(grupos, lancs, cfg)

        for g in grupos:
            for t in g.trans:
                t.status_pagto = g.status
        if grupos and all(g.status == SEM_EXTRATO for g in grupos):
            al.append("Nenhum extrato informado cobre a conta de recebimento ("
                      + ", ".join(sorted({x for g in grupos for x in g.contas})) + ") — envie o extrato do banco correto.")
        elif any(g.status == SEM_EXTRATO for g in grupos):
            al.append("Parte dos recebimentos cai em conta sem extrato: "
                      + ", ".join(sorted({x for g in grupos if g.status == SEM_EXTRATO for x in g.contas})) + ".")

        # ---- por dia de venda
        vf_dia: dict[dt.date, float] = defaultdict(float)
        for l in vf:
            if l.categoria == c:
                vf_dia[l.data] += l.total
        sa_dia: dict[dt.date, list[Transacao]] = defaultdict(list)
        for t in ts:
            sa_dia[t.data_venda].append(t)
        faixas = _cobertura(set(sa_dia), cfg["lacuna_cobertura_dias"])
        vf_ini, vf_fim = min(l.data for l in vf), max(l.data for l in vf)
        dias = []
        for d in sorted(set(vf_dia) | set(sa_dia)):
            v = round(vf_dia.get(d, 0.0), 2)
            tt = sa_dia.get(d, [])
            sb = round(sum(t.bruto for t in tt), 2)
            sl = round(sum(t.liquido for t in tt), 2)
            if d < vf_ini or d > vf_fim:
                sv = V_FORA_VF
            elif not tt and not any(a <= d <= b for a, b in faixas):
                sv = V_FORA
            elif not tt:
                sv = V_SO_VF
            elif v == 0:
                sv = V_SO_OP
            else:
                sv = V_OK if abs(v - sb) <= cfg["tolerancia_venda_dia"] else V_DIF
            dia = DiaVenda(c, d, v, sb, sl, len(tt), sv)
            for t in tt:
                if t.status_pagto == ZERADO:
                    dia.zerado += t.bruto
                elif t.status_pagto in CONFIRMADOS:
                    dia.confirmado += t.liquido
                elif t.status_pagto == FORA:
                    dia.a_receber += t.liquido
                else:
                    dia.nao_confirmado += t.liquido
            dia.confirmado, dia.nao_confirmado, dia.a_receber, dia.zerado = (round(x, 2) for x in (dia.confirmado, dia.nao_confirmado, dia.a_receber, dia.zerado))
            if not tt:
                dia.status_pagto = ""
            elif dia.nao_confirmado > cfg["tolerancia_pagamento"]:
                dia.status_pagto = "NÃO CONFIRMADO NO BANCO"
            elif dia.zerado > 0:
                dia.status_pagto = "RECEBIMENTO ZERADO"
            elif dia.a_receber > 0:
                dia.status_pagto = "A RECEBER (fora do extrato)" if dia.confirmado == 0 else "PARCIAL (parte a receber)"
            else:
                dia.status_pagto = "OK"
            dias.append(dia)
        razoes = sorted(d.vf / d.safra_bruto for d in dias if d.status_venda not in SEM_COMPARACAO and d.vf > 0 and d.safra_bruto > 0)
        if len(razoes) >= 5 and razoes[len(razoes) // 2] >= 3:
            al.append(f"O Varejo Fácil vende em média {razoes[len(razoes) // 2]:.0f}x o que o Safra recebeu: o relatório do Varejo Fácil parece conter "
                      "mais de uma loja/unidade. Exporte-o filtrado pela unidade do Safra, senão todos os dias vão divergir.")
        sem = [l for l in lancs if l.status == SEM_REG]
        if sem:
            al.append(f"{len(sem)} lançamento(s) no banco ({brl(sum(l.valor for l in sem))}) sem registro na operadora, de {fmt_data(min(l.data for l in sem))} "
                      f"a {fmt_data(max(l.data for l in sem))}. Se forem de vendas anteriores ao período do relatório do Safra (ou de outra operadora), ignore.")
        res[c] = ResultadoCategoria(c, dias, grupos, lancs, modo, al)

    considerados = {c: sorted(cfg["formatos_vf"].get(c, [])) for c in cats}
    cods = {x for c in cats for x in considerados[c]}
    ign: dict[tuple[str, str], float] = defaultdict(float)
    for l in vf:
        if l.codigo not in cods:
            ign[(l.codigo, l.formato)] += l.total
    return Resultado(opcao, res, trans, dups, anomalias, alertas,
                     sorted((k[0], k[1], round(v, 2)) for k, v in ign.items()), considerados, outros, (ini, fim))
