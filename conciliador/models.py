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
    liquido_parcela: float | None = None  # layout completo do Safra (líquido antes do gravame)
    negociacao: str = ""  # ex.: Gravamado
    banco: str = ""
    parcela: str = ""
    total_parcelas: int = 0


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
class LinhaIgnorada:
    """Linha de um arquivo de entrada que não pôde ser lida (valor/data ilegível). Nunca é descartada em silêncio:
    vai para o alerta do Resumo, para a aba 'Qualidade dos dados' e para o resumo da CLI/janela."""
    arquivo: str
    linha: int
    motivo: str
    origem: str = ""  # "Safra", "Varejo Fácil" ou "Extrato"

    def __str__(self) -> str:
        return f"{self.arquivo}, linha {self.linha}: {self.motivo}"


@dataclass
class Extrato:
    arquivo: str
    banco: str
    conta: str
    inicio: dt.date | None
    fim: dt.date | None
    lancamentos: list[Lancamento] = field(default_factory=list)
    formato: str = ""
    ignoradas: list[LinhaIgnorada] = field(default_factory=list)
