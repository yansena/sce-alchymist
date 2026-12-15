"""Motor de conciliação: Varejo Fácil x Safra (por dia de venda) e Safra x Banco (por data de pagamento)."""
from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from fractions import Fraction
from itertools import combinations

from .models import Extrato, Lancamento, LinhaIgnorada, LinhaVF, Transacao
from .parsers.safra import remover_complementares
from .config import parametros_efetivos
from .util import brl, centavos, conta_compativel, fmt_data, reais, sem_acentos, so_digitos, soma_reais

MAX_DESC_REGEX = 300  # descrição do extrato: só os primeiros caracteres entram em regex (ReDoS)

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
ESTORNO = "ESTORNO / VALOR NEGATIVO"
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
        return soma_reais(t.bruto for t in self.trans)

    @property
    def dif(self) -> float:
        return reais(centavos(self.recebido) - centavos(self.esperado))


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
    estorno: float = 0.0  # líquido NEGATIVO (estorno/ajuste) do dia: balde próprio, nem confirmado nem furo
    status_pagto: str = ""

    @property
    def dif_vf(self) -> float:
        return reais(centavos(self.vf) - centavos(self.safra_bruto))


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
    linhas_ignoradas: list[LinhaIgnorada] = field(default_factory=list)  # lidas dos arquivos e descartadas COM registro
    avisos_config: list[str] = field(default_factory=list)
    parametros: list[tuple[str, str]] = field(default_factory=list)  # parâmetros efetivos (tolerâncias, janela, regex, origem do config)


# ===================================================================================== preparação
def mapear_vf(linhas: list[LinhaVF], cfg: dict) -> None:
    por_codigo = {c: cat for cat, codigos in cfg["formatos_vf"].items() for c in codigos}
    for l in linhas:
        l.categoria = por_codigo.get(l.codigo)


def nsu_cientifico(nsu: str) -> bool:
    """NSU que o Excel transformou em notação científica ('8,69966E+11'): perdeu dígitos, não identifica a venda."""
    return bool(re.fullmatch(r"\d(?:[.,]\d+)?E\+?\d+", (nsu or "").strip(), re.I))


def nsu_identifica(nsu: str) -> bool:
    return bool((nsu or "").strip()) and not nsu_cientifico(nsu)


def _chave_linha(t: Transacao) -> tuple:
    return (t.data_venda, t.data_pagto, t.nsu, t.produto, t.modalidade, t.parcela, t.bruto, t.taxa_pct, t.liquido, t.conta)


def remover_duplicados(trans: list[Transacao]) -> tuple[list[Transacao], list[Transacao]]:
    """Remove linhas 100% idênticas, mas SÓ quando há NSU que identifique a venda: sem NSU (ou com NSU truncado pelo Excel)
    duas linhas iguais podem ser duas vendas de verdade (ex.: 3 cafés de R$ 5,00) e nunca são removidas automaticamente."""
    vistos: set = set()
    boas, dups = [], []
    for t in trans:
        k = _chave_linha(t)
        if nsu_identifica(t.nsu) and k in vistos:
            t.duplicada = True
            dups.append(t)
        else:
            if nsu_identifica(t.nsu):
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
            desc = sem_acentos(l.descricao[:MAX_DESC_REGEX])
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
MAX_COMBINACAO = 12  # acima disso (lotes ou lançamentos livres no dia) a etapa de combinação não é tentada (explosão combinatória)


def _tol(gs: list[Grupo], cfg: dict) -> int:
    """Tolerância do lote em CENTAVOS inteiros."""
    return max(centavos(cfg["tolerancia_pagamento"]), centavos(cfg["tolerancia_por_transacao"]) * sum(g.n for g in gs))


def _dif(a: float, b: float) -> int:
    """|a - b| em centavos inteiros (a diferença exatamente igual à tolerância é aceita, sem erro de ponto flutuante)."""
    return abs(centavos(a) - centavos(b))


def _anexar(g: Grupo, ls: list[Lancamento], status: str, obs: str = "") -> None:
    g.lancs, g.status, g.obs = ls, status, obs
    g.recebido = soma_reais(l.valor for l in ls)
    for l in ls:
        l.status = status


def _contas_conhecidas(contas) -> list[str]:
    """Contas com dígitos suficientes (>= 4) para comparar; vazia/curta é 'desconhecida' e nunca restringe nem é citada em alertas."""
    return [c for c in contas if len(so_digitos(c)) >= 4]


def _conta_confere(contas: set, l: Lancamento) -> bool:
    """Um lançamento só paga um lote da MESMA conta: se o lote (Safra) e o lançamento têm conta conhecida e diferente, não casam.
    Conta desconhecida (CSV/XLSX não informam) ou curta demais para comparar não restringe."""
    conhecidas = _contas_conhecidas(contas)
    if not conhecidas or len(so_digitos(l.conta)) < 4:
        return True
    return any(conta_compativel(c, l.conta) for c in conhecidas)


def _livres(lancs: list[Lancamento]) -> list[Lancamento]:
    return [l for l in lancs if l.status == ""]


def _esperado_desc(g: Grupo) -> float:
    return -g.esperado


def _valor_desc(l: Lancamento) -> float:
    return -l.valor


def _mais_proximo(cands: list[Lancamento], esperado: float) -> Lancamento:
    return min(cands, key=lambda l: _dif(l.valor, esperado))


def _casar_mesma_data_e_valor(grupos: list[Grupo], lancs: list[Lancamento], cfg: dict) -> None:
    for g in sorted([g for g in grupos if g.status == ""], key=_esperado_desc):
        tol = _tol([g], cfg)
        cand = [l for l in _livres(lancs) if l.data == g.data_pagto and _conta_confere(g.contas, l) and _dif(l.valor, g.esperado) <= tol]
        if cand:
            _anexar(g, [_mais_proximo(cand, g.esperado)], OK)


def _um_lancamento_paga_varios_lotes(ug: list[Grupo], ul: list[Lancamento], cfg: dict) -> None:
    for l in sorted(ul, key=_valor_desc):
        for r in (2, 3):
            livres = [g for g in ug if g.status == "" and _conta_confere(g.contas, l)]
            achou = next((c for c in combinations(livres, r)
                          if abs(sum(centavos(g.esperado) for g in c) - centavos(l.valor)) <= _tol(list(c), cfg)), None)
            if achou:
                l.status = OK
                for g in achou:
                    g.lancs, g.status, g.recebido = [l], OK, g.esperado
                    g.obs = "pago junto com outros lotes no mesmo lançamento"
                break


def _um_lote_pago_em_varios_lancamentos(ug: list[Grupo], data: dt.date, lancs: list[Lancamento], cfg: dict) -> None:
    for g in [g for g in ug if g.status == ""]:
        ul = [l for l in _livres(lancs) if l.data == data and _conta_confere(g.contas, l)]
        for r in (2, 3):
            achou = next((c for c in combinations(ul, r)
                          if abs(sum(centavos(l.valor) for l in c) - centavos(g.esperado)) <= _tol([g], cfg)), None)
            if achou:
                _anexar(g, list(achou), OK, "pago em mais de um lançamento")
                break


def _casar_combinacoes(grupos: list[Grupo], lancs: list[Lancamento], cfg: dict, avisos: list[str]) -> None:
    """Mesma data: um lançamento paga vários lotes, ou um lote é pago em vários lançamentos. Pula (COM aviso) o dia com muitos itens."""
    for d in sorted({g.data_pagto for g in grupos if g.status == ""}):
        ug = [g for g in grupos if g.status == "" and g.data_pagto == d]
        ul = [l for l in _livres(lancs) if l.data == d]
        if len(ug) > MAX_COMBINACAO or len(ul) > MAX_COMBINACAO:
            if ug and ul:
                avisos.append(f"{fmt_data(d)}: combinação de lotes e lançamentos NÃO tentada ({len(ug)} lotes e {len(ul)} lançamentos livres no dia; "
                              f"o limite é {MAX_COMBINACAO}). Confira esse dia manualmente.")
            continue
        _um_lancamento_paga_varios_lotes(ug, ul, cfg)
        _um_lote_pago_em_varios_lancamentos(ug, d, lancs, cfg)


def _chave_outra_data(g: Grupo, l: Lancamento) -> tuple:
    return (abs((l.data - g.data_pagto).days), _dif(l.valor, g.esperado))


def _mais_proximo_em_data(g: Grupo, cands: list[Lancamento]) -> Lancamento:
    return min(cands, key=lambda l: _chave_outra_data(g, l))


def _casar_outra_data(grupos: list[Grupo], lancs: list[Lancamento], cfg: dict) -> None:
    jan = cfg["janela_dias_pagamento"]
    for g in sorted([g for g in grupos if g.status == ""], key=_esperado_desc):
        tol = _tol([g], cfg)
        cand = [l for l in _livres(lancs) if 0 < abs((l.data - g.data_pagto).days) <= jan and _conta_confere(g.contas, l)
                and _dif(l.valor, g.esperado) <= tol]
        if cand:
            l = _mais_proximo_em_data(g, cand)
            dias = (l.data - g.data_pagto).days
            _anexar(g, [l], OUTRA_DATA, f"pago em {fmt_data(l.data)} ({dias:+d} dia(s))")
            l.status = OUTRA_DATA


def _casar_divergentes(grupos: list[Grupo], lancs: list[Lancamento], faixa: float) -> None:
    """Mesmo dia, sobraram lotes e lançamentos com valor diferente: pareia o lançamento de valor mais próximo (VALOR DIVERGENTE).
    SEMPRE só dentro de `faixa` (cfg["faixa_divergente"], fração do MAIOR dos dois valores), inclusive 1 lote x 1 lançamento:
    créditos sem relação (ex.: R$ 10 x R$ 5.000) ficam NÃO LOCALIZADO / SEM REGISTRO."""
    faixa_cent = Fraction(str(faixa))
    for d in sorted({g.data_pagto for g in grupos if g.status == ""}):
        ug = [g for g in grupos if g.status == "" and g.data_pagto == d]
        ul = [l for l in _livres(lancs) if l.data == d]
        pares: list[tuple[int, int, int]] = []
        for ig, g in enumerate(ug):
            for il, l in enumerate(ul):
                if not _conta_confere(g.contas, l):
                    continue
                dif = _dif(l.valor, g.esperado)
                if dif <= faixa_cent * max(centavos(l.valor), centavos(g.esperado)):
                    pares.append((dif, ig, il))
        usados_g: set[int] = set()
        usados_l: set[int] = set()
        for _, ig, il in sorted(pares):
            if ig in usados_g or il in usados_l:
                continue
            usados_g.add(ig)
            usados_l.add(il)
            g, l = ug[ig], ul[il]
            _anexar(g, [l], DIVERGENTE, f"banco {brl(l.valor)} x operadora {brl(g.esperado)}")


def casar(grupos: list[Grupo], lancs: list[Lancamento], cfg: dict, combinar: bool = True, avisos: list[str] | None = None) -> None:
    """Associa grupos esperados (Safra) a lançamentos do banco. Altera grupos/lançamentos in-place.
    `avisos` (opcional) recebe observações do casamento (ex.: combinação não tentada por excesso de itens no dia)."""
    avisos = avisos if avisos is not None else []
    _casar_mesma_data_e_valor(grupos, lancs, cfg)
    if combinar:
        _casar_combinacoes(grupos, lancs, cfg, avisos)
    _casar_outra_data(grupos, lancs, cfg)
    _casar_divergentes(grupos, lancs, cfg["faixa_divergente"])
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
    return [Grupo(categoria, k[0], k[1], k[2], ts, soma_reais(t.liquido for t in ts), {t.conta for t in ts})
            for k, ts in sorted(d.items())]


def grupos_pix(trans: list[Transacao], modo: str) -> list[Grupo]:
    if modo == "dia":
        d: dict = defaultdict(list)
        for t in trans:
            d[t.data_pagto].append(t)
        return [Grupo("pix", k, "Pix", "Pix (total do dia)", ts, soma_reais(t.liquido for t in ts), {t.conta for t in ts})
                for k, ts in sorted(d.items())]
    return [Grupo("pix", t.data_pagto, "Pix", "Pix", [t], t.bruto if modo == "individual_bruto" else t.liquido, {t.conta})
            for t in trans]


MODOS_PIX = {"individual_liquido": "cada Pix lançado pelo valor líquido", "individual_bruto": "cada Pix lançado pelo valor bruto",
             "dia": "Pix somados por dia"}


# ===================================================================================== apoio ao motor
def _cobertura(datas: set[dt.date], lacuna: int) -> list[tuple[dt.date, dt.date]]:
    ds = sorted(datas)
    faixas: list[list[dt.date]] = []
    for d in ds:
        if faixas and (d - faixas[-1][1]).days <= lacuna + 1:
            faixas[-1][1] = d
        else:
            faixas.append([d, d])
    return [(a, b) for a, b in faixas]


def _chave_lanc(l: Lancamento) -> tuple:
    return (l.data, l.hora, l.descricao, centavos(l.valor), l.saldo)


def _consolidar_extratos(extratos: list[Extrato]) -> tuple[list[Extrato], list[str]]:
    """Extratos com períodos que se cruzam repetem lançamentos: o mesmo crédito não pode confirmar dois lotes.
    - mesma conta (número conhecido): lançamentos repetidos no período comum são desconsiderados (fica o do 1º arquivo);
    - conta desconhecida (CSV/XLSX): só descarta se o conteúdo do período comum for idêntico (cópia do mesmo extrato);
    senão apenas alerta. Devolve (extratos ajustados, alertas)."""
    alertas: list[str] = []
    sem_conta = [e.arquivo for e in extratos if not e.conta]
    if sem_conta:
        alertas.append(f"Extrato(s) sem número de conta ({', '.join(sem_conta)}): CSV/XLSX não informam a conta, então a verificação de que o "
                       "recebimento caiu na conta certa não é feita para eles.")
    if len(extratos) > 1:
        for e in extratos:
            if not (e.inicio and e.fim):
                alertas.append(f"Extrato {e.arquivo}: não foi possível identificar o período (data inicial/final). A verificação de lançamentos repetidos "
                               "entre extratos NÃO foi feita para ele: se cruzar com outro extrato, créditos repetidos aparecerão como 'sem registro na operadora'.")
    out = [dataclasses.replace(e, lancamentos=list(e.lancamentos)) for e in extratos]
    for j in range(len(out)):
        for i in range(j):
            a, b = out[i], out[j]
            if not (a.inicio and a.fim and b.inicio and b.fim):
                continue
            ini, fim = max(a.inicio, b.inicio), min(a.fim, b.fim)
            if ini > fim:
                continue
            ca = Counter(_chave_lanc(l) for l in a.lancamentos if ini <= l.data <= fim)
            cb = Counter(_chave_lanc(l) for l in b.lancamentos if ini <= l.data <= fim)
            mesma_conta = bool(a.conta and b.conta and conta_compativel(a.conta, b.conta))
            ambas_conhecidas_e_diferentes = bool(a.conta and b.conta and not mesma_conta)
            if ambas_conhecidas_e_diferentes:
                continue  # contas diferentes: períodos iguais são normais
            periodo = f"{fmt_data(ini)} a {fmt_data(fim)}"
            if mesma_conta or (ca == cb and ca):
                restantes = Counter(ca)
                mantidos, repetidos = [], 0
                for l in b.lancamentos:
                    k = _chave_lanc(l)
                    if ini <= l.data <= fim and restantes[k] > 0:
                        restantes[k] -= 1
                        repetidos += 1
                    else:
                        mantidos.append(l)
                b.lancamentos = mantidos
                quem = f"são da mesma conta ({a.conta})" if mesma_conta else "têm o mesmo conteúdo no período comum (parecem o mesmo extrato)"
                alertas.append(f"Extratos {a.arquivo} e {b.arquivo} {quem} e seus períodos se cruzam ({periodo}): {repetidos} lançamento(s) "
                               f"repetido(s) de {b.arquivo} foram desconsiderados para não contar o mesmo crédito duas vezes.")
            elif ca or cb:
                alertas.append(f"Os períodos dos extratos {a.arquivo} e {b.arquivo} se cruzam ({periodo}) e não há número de conta para saber se são a "
                               "mesma conta: se forem, créditos repetidos aparecerão como 'sem registro na operadora'.")
    return out, alertas


def _periodos_cobertos(extratos: list[Extrato], contas: set) -> list[tuple[dt.date, dt.date]]:
    """Períodos de extrato que valem para um grupo recebido nas `contas` do Safra: extratos da mesma conta (ou sem conta informada)."""
    conhecidas = _contas_conhecidas(contas)  # lote sem conta conhecida (vazia/curta) não restringe: vale qualquer extrato
    return [(e.inicio, e.fim) for e in extratos if e.inicio and e.fim and (not e.conta or not conhecidas or any(conta_compativel(ct, e.conta) for ct in conhecidas))]


def _alerta_linhas_ignoradas(ignoradas: list[LinhaIgnorada]) -> list[str]:
    por: dict[tuple[str, str], list[LinhaIgnorada]] = defaultdict(list)
    for i in ignoradas:
        por[(i.origem or "Arquivo", i.arquivo)].append(i)
    return [f"{origem}: {len(ls)} linha(s) ilegível(is) ignorada(s) em {arq} (ex.: linha {ls[0].linha}: {ls[0].motivo}). "
            "Os valores dessas linhas NÃO entram na conciliação; veja a aba 'Qualidade dos dados'." for (origem, arq), ls in sorted(por.items())]


# ---------------------------------------------------------------------------------- alertas e anomalias do Safra
def transacoes_zeradas(trans: list[Transacao], cats: list[str], tol_taxa: int) -> list[Transacao]:
    """Venda bruta com valor recebido exatamente zero (gravame/cessão do recebível)."""
    return [t for t in trans if t.categoria in cats and centavos(t.liquido) == 0 and centavos(t.bruto) > tol_taxa]


def transacoes_estorno(trans: list[Transacao], cats: list[str]) -> list[Transacao]:
    """Valor líquido NEGATIVO no Safra (estorno/chargeback/ajuste): não é recebimento zerado e nunca vira crédito no banco."""
    return [t for t in trans if t.categoria in cats and centavos(t.liquido) < 0]


def gerar_alertas_safra(trans: list[Transacao], dups: list[Transacao], cats: list[str], cfg: dict, tol_taxa: int) -> list[str]:
    """Alertas sobre a qualidade do relatório do Safra (gravame, parcelas, duplicadas, NSU, modalidade, zerados e estornos)."""
    alertas: list[str] = []
    grav = [t for t in trans if t.negociacao.lower().startswith("gravad") and t.categoria in cats]
    if grav:
        alertas.append(f"Safra: {len(grav)} parcela(s) com gravame, {brl(soma_reais(t.liquido for t in grav))} pagos na conta do gravame "
                       f"({', '.join(sorted({t.conta for t in grav}))}); a parte livre vem em outra linha/conta do mesmo NSU.")
    parc = [t for t in trans if t.total_parcelas > 1 and t.categoria in cats]
    if parc:
        alertas.append(f"Safra: {len(parc)} parcela(s) de vendas parceladas — a comparação por dia de venda só enxerga as parcelas pagas no período.")
    dups_sel = [t for t in dups if t.categoria in cats]
    if dups_sel:
        alertas.append(f"Safra: {len(dups_sel)} linha(s) 100% idênticas removidas (somavam {brl(soma_reais(t.liquido for t in dups_sel))} líquidos).")
    sem_id = Counter(_chave_linha(t) for t in trans if t.categoria in cats and not nsu_identifica(t.nsu))
    n_sem_id = sum(c - 1 for c in sem_id.values())
    if cfg["remover_duplicados"] and n_sem_id:
        alertas.append(f"Safra: {n_sem_id} linha(s) 100% idênticas sem NSU (ou com NSU truncado pelo Excel) foram MANTIDAS: sem identificador não há "
                       "como saber se são vendas distintas ou duplicidade. Confira no relatório do Safra.")
    nsu_ci = [t for t in trans if t.categoria in cats and nsu_cientifico(t.nsu)]
    if nsu_ci:
        alertas.append(f"Safra: {len(nsu_ci)} NSU em notação científica (Excel truncou o número) — NSU não foi usado para casar.")
    sem_cat = [t for t in trans if t.categoria is None]
    if sem_cat:
        alertas.append(f"Safra: {len(sem_cat)} transação(ões) com modalidade desconhecida ignoradas ({', '.join(sorted({t.modalidade for t in sem_cat}))}).")
    zerados = transacoes_zeradas(trans, cats, tol_taxa)
    if zerados:
        alertas.append(f"Safra: {len(zerados)} transação(ões) com valor recebido ZERADO (venda bruta de {brl(soma_reais(t.bruto for t in zerados))}; "
                       f"conta {', '.join(sorted({t.conta for t in zerados}))}) — confirmar se é gravame/cessão do recebível.")
    estornos = transacoes_estorno(trans, cats)
    if estornos:
        alertas.append(f"Safra: {len(estornos)} transação(ões) com valor líquido NEGATIVO (estorno/ajuste), somando {brl(soma_reais(t.liquido for t in estornos))}. "
                       "Não são recebimentos zerados nem aparecem como crédito no banco: confira manualmente.")
    return alertas


def moda_tarifa_pix(ts: list[Transacao]) -> tuple[int, int]:
    """(tarifa mais frequente em centavos = bruto - líquido, quantas transações a têm). (0, 0) sem transações."""
    tarifas: Counter = Counter(centavos(t.bruto) - centavos(t.liquido) for t in ts)
    if not tarifas:
        return 0, 0
    return max(tarifas.items(), key=lambda kv: (kv[1], -abs(kv[0])))


def _anomalia_cartao(t: Transacao, tol_taxa: int) -> bool:
    liq = t.liquido_parcela if t.liquido_parcela is not None else t.liquido
    return t.bruto > 0 and abs(centavos(t.bruto * (1 - t.taxa_pct / 100)) - centavos(liq)) > tol_taxa


def _taxa_pix_diverge_do_informado(ts: list[Transacao], tol_taxa: int) -> bool:
    """A maioria dos Pix tem desconto real diferente do % informado (taxa fixa de fato): decide pela MAIORIA, não pela 1ª transação."""
    if any(t.liquido_parcela is not None for t in ts) or len({t.taxa_pct for t in ts}) != 1:
        return False
    divergentes = sum(1 for t in ts if abs((centavos(t.bruto) - centavos(t.liquido)) - centavos(t.bruto * t.taxa_pct / 100)) > tol_taxa)
    return divergentes * 2 > len(ts)


def detectar_anomalias_taxa(trans: list[Transacao], cats: list[str], excluir: set[int], tol_taxa: int) -> tuple[list[Transacao], list[str]]:
    """Transações cujo líquido não bate com bruto - taxa (cartão) ou fogem da tarifa dominante (Pix). `excluir`: ids (id()) de
    transações já tratadas à parte (zeradas/estornos). Devolve (anomalias, alertas de taxa)."""
    anomalias: list[Transacao] = []
    alertas: list[str] = []
    for c in cats:
        ts = [t for t in trans if t.categoria == c and id(t) not in excluir]
        if c != "pix":
            anomalias += [t for t in ts if _anomalia_cartao(t, tol_taxa)]
            continue
        if not ts:
            continue
        moda, qtd = moda_tarifa_pix(ts)
        if qtd / len(ts) >= 0.9:
            anomalias += [t for t in ts if abs(centavos(t.bruto) - centavos(t.liquido) - moda) > tol_taxa]
            if _taxa_pix_diverge_do_informado(ts, tol_taxa):
                pct = Counter(t.taxa_pct for t in ts).most_common(1)[0][0]
                alertas.append(f"Pix: o desconto real é fixo de {brl(reais(moda))} por transação, mas o relatório informa taxa de {pct}% (fica só como aviso).")
        else:
            anomalias += ts
    if anomalias:
        alertas.append(f"Safra: {len(anomalias)} transação(ões) com líquido diferente do bruto menos a taxa informada.")
    return anomalias, alertas


# ---------------------------------------------------------------------------------- preparação de grupos e modo do Pix
def preparar_grupos(grupos: list[Grupo], extratos: list[Extrato], contas_ext: list[str]) -> None:
    """Marca os lotes que NÃO podem ser conferidos no banco (zerado, estorno, conta sem extrato, fora do período do extrato)."""
    for g in grupos:
        esperado = centavos(g.esperado)
        if esperado == 0:
            g.status, g.obs = ZERADO, f"venda bruta {brl(g.bruto)} com valor recebido zerado"
        elif esperado < 0:
            g.status, g.obs = ESTORNO, f"valor líquido negativo ({brl(g.esperado)}): estorno/ajuste, não é crédito esperado no banco"
        elif contas_ext and (conhecidas := _contas_conhecidas(g.contas)) and not all(any(conta_compativel(ct, ce) for ce in contas_ext) for ct in conhecidas):
            g.status, g.obs = SEM_EXTRATO, "conta de recebimento: " + ", ".join(sorted(conhecidas))
        else:  # período coberto POR CONTA (não a união de todos os extratos)
            periodos = _periodos_cobertos(extratos, g.contas)
            if periodos and not any(a <= g.data_pagto <= b for a, b in periodos):
                g.status = FORA
                g.obs = "extrato cobre " + "; ".join(sorted({f"{fmt_data(a)} a {fmt_data(b)}" for a, b in periodos}))


def _pontuar_modo_pix(gs: list[Grupo]) -> float:
    avaliados = [g for g in gs if g.status not in (SEM_EXTRATO, FORA, ESTORNO)]
    total = sum(g.esperado for g in avaliados) or 1.0
    return sum(g.esperado for g in avaliados if g.status in CONFIRMADOS) / total


def escolher_modo_pix(ts: list[Transacao], lancs: list[Lancamento], extratos: list[Extrato], contas_ext: list[str],
                      cfg: dict) -> tuple[str, list[Grupo], list[Lancamento], list[str]]:
    """Testa os modos de lançamento do Pix e fica com o que confirma mais valor. Devolve (modo, grupos, lançamentos casados, avisos do casamento)."""
    melhor: tuple | None = None
    for m in MODOS_PIX:
        gs, ls, avisos = grupos_pix(ts, m), [copy.copy(l) for l in lancs], []
        preparar_grupos(gs, extratos, contas_ext)
        casar(gs, ls, cfg, combinar=(m == "dia"), avisos=avisos)
        score = _pontuar_modo_pix(gs)
        if melhor is None or score > melhor[0] + 1e-9:
            melhor = (score, m, gs, ls, avisos)
    assert melhor is not None
    return melhor[1], melhor[2], melhor[3], melhor[4]


# ---------------------------------------------------------------------------------- por dia de venda
def status_venda(v: float, tt: list[Transacao], d: dt.date, vf_ini: dt.date | None, vf_fim: dt.date | None,
                 faixas: list[tuple[dt.date, dt.date]], tol_venda: int) -> str:
    """Varejo Fácil x Safra no dia: `v` = total do VF, `tt` = transações do Safra vendidas no dia."""
    if vf_ini and vf_fim and (d < vf_ini or d > vf_fim):
        return V_FORA_VF
    if not tt and not any(a <= d <= b for a, b in faixas):
        return V_FORA
    if not tt:
        return V_SO_VF
    if centavos(v) == 0:
        return V_SO_OP
    sb = soma_reais(t.bruto for t in tt)
    return V_OK if abs(centavos(v) - centavos(sb)) <= tol_venda else V_DIF


def _totais_pagamento_dia(tt: list[Transacao]) -> dict[str, int]:
    """Centavos do dia por situação do pagamento no banco."""
    tot = {"conf": 0, "nao_conf": 0, "a_rec": 0, "zer": 0, "estorno": 0}
    for t in tt:
        if t.status_pagto == ZERADO:
            tot["zer"] += centavos(t.bruto)
        elif t.status_pagto == ESTORNO:
            tot["estorno"] += centavos(t.liquido)
        elif t.status_pagto in CONFIRMADOS:
            tot["conf"] += centavos(t.liquido)
        elif t.status_pagto == FORA:
            tot["a_rec"] += centavos(t.liquido)
        else:
            tot["nao_conf"] += centavos(t.liquido)
    return tot


def status_pagamento_dia(tot: dict[str, int], tem_transacoes: bool, tol_pag: int) -> str:
    if not tem_transacoes:
        return ""
    if tot["nao_conf"] > tol_pag:
        return "NÃO CONFIRMADO NO BANCO"
    if tot["zer"] > 0:
        return "RECEBIMENTO ZERADO"
    if tot["estorno"] < 0:
        return ESTORNO
    if tot["a_rec"] > 0:
        return "A RECEBER (fora do extrato)" if tot["conf"] == 0 else "PARCIAL (parte a receber)"
    return "OK"


def agregar_por_dia(c: str, vf: list[LinhaVF], ts: list[Transacao], cfg: dict, vf_ini: dt.date | None, vf_fim: dt.date | None) -> list[DiaVenda]:
    """Uma linha por dia de venda da categoria `c`, comparando Varejo Fácil x Safra e a situação do pagamento (ts já com status_pagto)."""
    vf_dia: dict[dt.date, list[float]] = defaultdict(list)
    for l in vf:
        if l.categoria == c:
            vf_dia[l.data].append(l.total)
    sa_dia: dict[dt.date, list[Transacao]] = defaultdict(list)
    for t in ts:
        sa_dia[t.data_venda].append(t)
    faixas = _cobertura(set(sa_dia), cfg["lacuna_cobertura_dias"])
    tol_venda, tol_pag = centavos(cfg["tolerancia_venda_dia"]), centavos(cfg["tolerancia_pagamento"])
    dias = []
    for d in sorted(set(vf_dia) | set(sa_dia)):
        v = soma_reais(vf_dia.get(d, []))
        tt = sa_dia.get(d, [])
        dia = DiaVenda(c, d, v, soma_reais(t.bruto for t in tt), soma_reais(t.liquido for t in tt), len(tt),
                       status_venda(v, tt, d, vf_ini, vf_fim, faixas, tol_venda))
        tot = _totais_pagamento_dia(tt)
        dia.confirmado, dia.nao_confirmado, dia.a_receber, dia.zerado = (reais(tot["conf"]), reais(tot["nao_conf"]), reais(tot["a_rec"]), reais(tot["zer"]))
        dia.estorno = reais(tot["estorno"])
        dia.status_pagto = status_pagamento_dia(tot, bool(tt), tol_pag)
        dias.append(dia)
    return dias


def alerta_multiplas_lojas(dias: list[DiaVenda]) -> list[str]:
    """O VF vender várias vezes o que o Safra recebeu indica relatório com mais de uma loja (mediana dos dias comparáveis; vale com qualquer nº de dias)."""
    razoes = sorted(d.vf / d.safra_bruto for d in dias if d.status_venda not in SEM_COMPARACAO and d.vf > 0 and d.safra_bruto > 0)
    if razoes and razoes[len(razoes) // 2] >= 3:
        return [f"O Varejo Fácil vende em média {razoes[len(razoes) // 2]:.0f}x o que o Safra recebeu: o relatório do Varejo Fácil parece conter "
                "mais de uma loja/unidade. Exporte-o filtrado pela unidade do Safra, senão todos os dias vão divergir."]
    return []


def alertas_periodo_dias(dias: list[DiaVenda]) -> list[str]:
    fora_safra = [d for d in dias if d.status_venda == V_FORA]
    fora_vf = [d for d in dias if d.status_venda == V_FORA_VF]
    al = []
    if fora_safra:
        al.append(f"{len(fora_safra)} dia(s) de venda do Varejo Fácil fora do período coberto pelo Safra ({fmt_data(fora_safra[0].data)} a "
                  f"{fmt_data(fora_safra[-1].data)}): não foram comparados e não contam como divergência.")
    if fora_vf:
        al.append(f"{len(fora_vf)} dia(s) do Safra fora do período do relatório do Varejo Fácil ({fmt_data(fora_vf[0].data)} a "
                  f"{fmt_data(fora_vf[-1].data)}): não foram comparados e não contam como divergência.")
    return al


def alertas_conta_extrato(grupos: list[Grupo]) -> list[str]:
    if grupos and all(g.status == SEM_EXTRATO for g in grupos):
        return ["Nenhum extrato informado cobre a conta de recebimento ("
                + ", ".join(sorted({x for g in grupos for x in _contas_conhecidas(g.contas)})) + ") — envie o extrato do banco correto."]
    if any(g.status == SEM_EXTRATO for g in grupos):
        return ["Parte dos recebimentos cai em conta sem extrato: "
                + ", ".join(sorted({x for g in grupos if g.status == SEM_EXTRATO for x in _contas_conhecidas(g.contas)})) + "."]
    return []


def alerta_sem_registro(lancs: list[Lancamento]) -> list[str]:
    sem = [l for l in lancs if l.status == SEM_REG]
    if not sem:
        return []
    return [f"{len(sem)} lançamento(s) no banco ({brl(soma_reais(l.valor for l in sem))}) sem registro na operadora, de {fmt_data(min(l.data for l in sem))} "
            f"a {fmt_data(max(l.data for l in sem))}. Se forem de vendas anteriores ao período do relatório do Safra (ou de outra operadora), ignore."]


# ===================================================================================== motor
def _conciliar_categoria(c: str, trans: list[Transacao], vf: list[LinhaVF], lancs_cat: list[Lancamento], extratos: list[Extrato],
                         contas_ext: list[str], cfg: dict, vf_ini: dt.date | None, vf_fim: dt.date | None) -> ResultadoCategoria:
    ts = [t for t in trans if t.categoria == c]
    al: list[str] = []
    modo = ""
    if not ts:
        al.append("Sem transações desta modalidade no relatório do Safra.")
    if not lancs_cat:
        al.append("Nenhum lançamento deste tipo foi reconhecido nos extratos informados "
                  "(confira se o extrato é do banco que recebe esta modalidade).")
    avisos_casamento: list[str] = []
    if c == "pix":
        modo, grupos, lancs, avisos_casamento = escolher_modo_pix(ts, lancs_cat, extratos, contas_ext, cfg)
        if ts and any(g.status in CONFIRMADOS for g in grupos):
            al.append(f"Pix: o extrato foi conciliado com {MODOS_PIX[modo]}.")
    else:
        grupos = grupos_cartao(ts, c)
        lancs = [copy.copy(l) for l in lancs_cat]
        preparar_grupos(grupos, extratos, contas_ext)
        casar(grupos, lancs, cfg, avisos=avisos_casamento)
    al += avisos_casamento
    for g in grupos:
        for t in g.trans:
            t.status_pagto = g.status
    al += alertas_conta_extrato(grupos)
    dias = agregar_por_dia(c, vf, ts, cfg, vf_ini, vf_fim)
    al += alerta_multiplas_lojas(dias)
    al += alertas_periodo_dias(dias)
    al += alerta_sem_registro(lancs)
    return ResultadoCategoria(c, dias, grupos, lancs, modo, al)


def conciliar(opcao: str, vf: list[LinhaVF], trans_brutas: list[Transacao], extratos: list[Extrato], cfg: dict,
              ignoradas: list[LinhaIgnorada] | None = None) -> Resultado:
    """`ignoradas`: linhas do Varejo Fácil/Safra lidas e descartadas (as dos extratos vêm em Extrato.ignoradas).
    As entradas (`vf`, `trans_brutas`) NÃO são alteradas: o motor trabalha em cópias rasas; o Resultado traz as cópias com status."""
    cats = list(CATEGORIAS) if opcao == "todas" else [opcao]
    vf = [copy.copy(l) for l in vf]
    trans_brutas = [copy.copy(t) for t in trans_brutas]
    mapear_vf(vf, cfg)
    trans_brutas, _ = remover_complementares(trans_brutas)
    if cfg["remover_duplicados"]:
        trans, dups = remover_duplicados(trans_brutas)
    else:
        trans, dups = list(trans_brutas), []
    todas_ignoradas = list(ignoradas or []) + [i for e in extratos for i in e.ignoradas]
    avisos_config = list(getattr(cfg, "avisos", []) or [])
    alertas: list[str] = [f"Configuração: {a}" for a in avisos_config]
    alertas += _alerta_linhas_ignoradas(todas_ignoradas)
    if not vf:
        alertas.append("O relatório do Varejo Fácil não tem nenhuma venda: todos os dias aparecem como 'só na operadora'.")
    tol_taxa = centavos(cfg["tolerancia_taxa"])
    alertas += gerar_alertas_safra(trans, dups, cats, cfg, tol_taxa)
    tratadas = {id(t) for t in transacoes_zeradas(trans, cats, tol_taxa) + transacoes_estorno(trans, cats)}
    anomalias, alertas_taxa = detectar_anomalias_taxa(trans, cats, tratadas, tol_taxa)
    alertas += alertas_taxa

    extratos, alertas_ext = _consolidar_extratos(extratos)
    alertas += alertas_ext
    por_cat, outros = classificar_lancamentos(extratos, cfg)
    contas_ext = [e.conta for e in extratos if e.conta]
    ini = min((e.inicio for e in extratos if e.inicio), default=None)
    fim = max((e.fim for e in extratos if e.fim), default=None)
    vf_ini, vf_fim = (min(l.data for l in vf), max(l.data for l in vf)) if vf else (None, None)

    res = {c: _conciliar_categoria(c, trans, vf, por_cat[c], extratos, contas_ext, cfg, vf_ini, vf_fim) for c in cats}

    considerados = {c: sorted(cfg["formatos_vf"].get(c, [])) for c in cats}
    cods = {x for c in cats for x in considerados[c]}
    ign: dict[tuple[str, str], int] = defaultdict(int)
    for l in vf:
        if l.codigo not in cods:
            ign[(l.codigo, l.formato)] += centavos(l.total)
    return Resultado(opcao, res, trans, dups, anomalias, alertas,
                     sorted((k[0], k[1], reais(v)) for k, v in ign.items()), considerados, outros, (ini, fim),
                     todas_ignoradas, avisos_config, parametros_efetivos(cfg))
