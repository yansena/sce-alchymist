from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field


@dataclass
class LinhaVF:
    data: dt.date
    codigo: str
    formato: str
    total: float
    n_vendas: float
    categoria: str | None = None


@dataclass
class Transacao:
    linha: int
    data_venda: dt.date
    data_pagto: dt.date
    nsu: str
    produto: str
    modalidade: str
    categoria: str | None
    bruto: float
    taxa_pct: float
    liquido: float
    conta: str
    duplicada: bool = False
    status_pagto: str = ""


@dataclass
class Lancamento:
    data: dt.date
    hora: str
    descricao: str
    valor: float
    saldo: float | None
    arquivo: str
    banco: str = ""
    conta: str = ""
    categoria: str | None = None
    status: str = ""
    obs: str = ""


@dataclass
class Extrato:
    arquivo: str
    banco: str
    conta: str
    inicio: dt.date | None
    fim: dt.date | None
    lancamentos: list[Lancamento] = field(default_factory=list)
    formato: str = ""
