"""Camada de serviço compartilhada pelo console (cli.py) e pela janela (gui.py): sem print e sem Tk."""
from __future__ import annotations

import datetime as dt
import os
import re
from dataclasses import dataclass, field
from typing import Callable

from . import config, engine as E, pendencias, report
from .parsers.extrato import eh_extrato, ler_extrato
from .parsers.safra import eh_safra, faltando, ler_safra, parece_safra
from .parsers.varejo import eh_varejo, ler_varejo
from .util import fmt_data

NOMES_TIPO = {"varejo": "Relatório de Vendas (Varejo Fácil)", "safra": "Recebimento de Cartões (Safra)", "extratos": "Extrato(s) bancário(s)"}


def separar_caminhos(entrada: str) -> list[str]:
    """Texto colado/arrastado no cmd -> lista de caminhos ("a b.csv" "c.pdf" ou c:\\x.csv c:\\y.pdf)."""
    entrada = entrada.strip().lstrip("&").strip()
    achados = re.findall(r'"([^"]+)"|\'([^\']+)\'|(\S+)', entrada)
    return [a or b or d for a, b, d in achados]


def detectar_tipo(caminho: str) -> str | None:
    ext = os.path.splitext(caminho)[1].lower()
    if ext in (".pdf", ".ofx", ".qfx"):
        return "extrato"
    if ext in (".xls", ".xlsx", ".xlsm") and eh_varejo(caminho):
        return "varejo"
    if eh_safra(caminho):
        return "safra"
    if ext in (".csv", ".txt", ".xls", ".xlsx") and eh_extrato(caminho):
        return "extrato"
    return None


def motivo_nao_reconhecido(caminho: str) -> str:
    if parece_safra(caminho):
        return "Parece o relatório do Safra, mas faltam as colunas: " + ", ".join(faltando(caminho))
    return "Não é o relatório do Varejo Fácil, do Safra nem um extrato bancário que eu saiba ler."


def descrever(tipo: str, caminho: str) -> str:
    """Resumo curto do arquivo, para mostrar ao usuário depois de reconhecido."""
    try:
        if tipo == "varejo":
            linhas = ler_varejo(caminho)
            return f"{len({l.data for l in linhas})} dias · {fmt_data(min(l.data for l in linhas))} a {fmt_data(max(l.data for l in linhas))}"
        if tipo == "safra":
            t = ler_safra(caminho)
            return f"{len(t)} transações · pagamentos {fmt_data(min(x.data_pagto for x in t))} a {fmt_data(max(x.data_pagto for x in t))}"
        e = ler_extrato(caminho)
        return f"{len(e.lancamentos)} lançamentos · conta {e.conta or '?'} · {fmt_data(e.inicio)} a {fmt_data(e.fim)}"
    except Exception as ex:  # o arquivo foi reconhecido, mas o resumo falhou: o processamento mostrará o erro real
        return f"({ex})"


@dataclass
class Aviso:
    ok: bool
    texto: str
    tipo: str | None = None
    detalhe: str = ""


@dataclass
class Sessao:
    """Arquivos carregados: um do Varejo Fácil, um do Safra e quantos extratos forem necessários."""
    varejo: str | None = None
    safra: str | None = None
    extratos: list[str] = field(default_factory=list)
    resumos: dict = field(default_factory=dict)

    def adicionar(self, caminho: str) -> Aviso:
        p = os.path.abspath(os.path.expanduser(caminho))
        if not os.path.isfile(p):
            return Aviso(False, f"Arquivo não encontrado: {p}")
        nome = os.path.basename(p)
        t = detectar_tipo(p)
        if t is None:
            return Aviso(False, f"Não reconheci o arquivo {nome}", detalhe=motivo_nao_reconhecido(p))
        self.resumos[p] = descrever(t, p)
        if t == "extrato":
            if p not in self.extratos:
                self.extratos.append(p)
            return Aviso(True, f"Extrato bancário: {nome}", "extratos", self.resumos[p])
        setattr(self, t, p)
        return Aviso(True, f"{NOMES_TIPO[t]}: {nome}", t, self.resumos[p])

    def remover(self, tipo: str, caminho: str | None = None) -> None:
        if tipo == "extratos":
            if caminho in self.extratos:
                self.extratos.remove(caminho)
            elif caminho is None:
                self.extratos.clear()
        else:
            setattr(self, tipo, None)

    def limpar(self) -> None:
        self.varejo = self.safra = None
        self.extratos = []
        self.resumos = {}

    @property
    def pronto(self) -> bool:
        return bool(self.varejo and self.safra and self.extratos)

    def arquivos(self) -> dict:
        return {"varejo": self.varejo, "safra": self.safra, "extratos": list(self.extratos)}


@dataclass
class Saida:
    res: E.Resultado
    stats: dict
    relatorio: str
    pendencias: str | None
    pend_dias: int = 0
    pend_furos: int = 0
    pend_creditos: int = 0
    pend_sem_nada: bool = False  # período com mais de um dia e nenhuma pendência
    titulo: str = ""
    alertas: list[str] = field(default_factory=list)
    totais: dict = field(default_factory=dict)


def pasta_saida(arg: str | None = None) -> str:
    base = arg or os.path.join(config.pasta_app(), "Resultados")
    try:
        os.makedirs(base, exist_ok=True)
        teste = os.path.join(base, ".w")
        open(teste, "w").close()
        os.remove(teste)
        return base
    except OSError:
        alt = os.path.join(os.path.expanduser("~"), "Documents", "Conciliador")
        os.makedirs(alt, exist_ok=True)
        return alt


def processar(opcao: str, arqs: dict, cfg: dict, saida: str, log: Callable[[str], None] = lambda m: None) -> Saida:
    os.makedirs(saida, exist_ok=True)
    log("Lendo arquivos...")
    vf = ler_varejo(arqs["varejo"])
    trans = ler_safra(arqs["safra"])
    extratos = []
    for p in arqs["extratos"]:
        e = ler_extrato(p)
        extratos.append(e)
        log(f"Extrato {os.path.basename(p)}: {len(e.lancamentos)} lançamentos, conta {e.conta or '?'}, {fmt_data(e.inicio)} a {fmt_data(e.fim)} [{e.formato}]")
    log(f"Varejo Fácil: {len(vf)} linhas | Safra: {len(trans)} transações")
    log("Cruzando dados...")
    res = E.conciliar(opcao, vf, trans, extratos, cfg)
    nome = f"Conciliacao_{opcao}_{dt.datetime.now():%Y%m%d_%H%M%S}.xlsx"
    caminho = os.path.join(saida, nome)
    log("Gerando o relatório em Excel...")
    stats = report.gerar(res, caminho, {"Varejo Fácil": os.path.basename(arqs["varejo"]), "Safra": os.path.basename(arqs["safra"]),
                                        "Extratos": ", ".join(os.path.basename(x) for x in arqs["extratos"])}, extratos)
    out = Saida(res, stats, caminho, None, titulo=report.titulo_resumo(stats), totais=report.totais(stats),
                alertas=res.alertas + [f"{E.NOMES[c]}: {a}" for c, rc in res.categorias.items() for a in rc.alertas])
    if pendencias.multiplos_dias(res):
        dados = pendencias.coletar(res)
        if pendencias.tem_pendencia(dados):
            out.pendencias = os.path.join(saida, nome.replace("Conciliacao_", "Pendencias_"))
            pendencias.gerar(res, out.pendencias, dados)
            out.pend_dias = len(dados["venda"])
            out.pend_furos = sum(1 for v in dados["vendas"] if v[10] == "FURO")
            out.pend_creditos = len(dados["creditos"])
        else:
            out.pend_sem_nada = True
    log("Concluído.")
    return out
