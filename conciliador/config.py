"""Configuração. Para ajustar, crie um 'config.json' em Documentos\\Conciliador com apenas as chaves a alterar."""
from __future__ import annotations

import copy
import json
import os
import sys

PADRAO = {
    # Formatos de pagamento do Varejo Fácil (pelo código de 3 dígitos) que entram em cada conciliação.
    # Fora daqui (dinheiro, cortesia, vouchers, AMEX, Diners, Hipercard...) fica de fora e é listado no relatório.
    "formatos_vf": {
        "credito": ["005", "007", "010", "032", "064"],  # Visa, Master, Elo, Pré-pago Elo crédito, TEF crédito
        "debito": ["004", "006", "011", "030", "033", "065"],  # Visa, Master, Elo, Pré-pago, TEF débito
        "pix": ["012", "063"],  # Pix, Pix TEF
    },
    # Como reconhecer os lançamentos do extrato (regex, sem diferenciar maiúsculas/acentos)
    "extrato_regex": {
        "credito": r"(liquid|liq\.?|cart|adquir).*cred",
        "debito": r"(liquid|liq\.?|cart|adquir).*deb",
        "pix": r"\bpix\b",
    },
    "tolerancia_venda_dia": 0.05,  # R$ - Varejo Fácil x Safra (total do dia)
    "tolerancia_pagamento": 0.05,  # R$ - mínimo aceito entre Safra x lançamento do banco
    "tolerancia_por_transacao": 0.01,  # R$ - arredondamento acumulado por transação do lote
    "tolerancia_taxa": 0.02,  # R$ - líquido = bruto*(1-taxa%) por transação
    "janela_dias_pagamento": 5,  # procura pagamento em outra data até N dias
    "lacuna_cobertura_dias": 3,  # dias sem dado no Safra que ainda contam como "dentro do período"
    "remover_duplicados": True,  # linhas 100% idênticas no relatório do Safra
}


def pasta_app() -> str:
    """Pasta de trabalho (Documentos\\Conciliador no .exe instalado; pasta atual em desenvolvimento)."""
    from .instalador import pasta_base

    return pasta_base()


def carregar(caminho: str | None = None) -> dict:
    cfg = copy.deepcopy(PADRAO)
    caminho = caminho or os.path.join(pasta_app(), "config.json")
    if os.path.isfile(caminho):
        with open(caminho, encoding="utf-8-sig") as f:
            usr = json.load(f)
        for k, v in usr.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg
