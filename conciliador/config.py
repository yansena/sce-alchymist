"""Configuração. Para ajustar, crie um 'config.json' em Documentos\\Conciliador com apenas as chaves a alterar."""
from __future__ import annotations

import copy
import difflib
import json
import math
import os
import re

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
        # sem '.*' aberto (ReDoS): no máximo 80 caracteres entre a marca da adquirente e 'cred'/'deb'
        "credito": r"(liquid|liq\.?|cart|adquir)[^\n]{0,80}?cred",
        "debito": r"(liquid|liq\.?|cart|adquir)[^\n]{0,80}?deb",
        "pix": r"\bpix\b",
    },
    "tolerancia_venda_dia": 0.05,  # R$ - Varejo Fácil x Safra (total do dia)
    "tolerancia_pagamento": 0.05,  # R$ - mínimo aceito entre Safra x lançamento do banco
    "tolerancia_por_transacao": 0.01,  # R$ - arredondamento acumulado por transação do lote
    "tolerancia_taxa": 0.02,  # R$ - líquido = bruto*(1-taxa%) por transação
    "faixa_divergente": 0.10,  # fração (0,10 = 10%) - lote x crédito do mesmo dia só viram VALOR DIVERGENTE se diferirem até isso do maior valor
    "janela_dias_pagamento": 5,  # procura pagamento em outra data até N dias
    "lacuna_cobertura_dias": 3,  # dias sem dado no Safra que ainda contam como "dentro do período"
    "remover_duplicados": True,  # linhas 100% idênticas no relatório do Safra
}


def pasta_app() -> str:
    """Pasta de trabalho (Documentos\\Conciliador no .exe instalado; pasta atual em desenvolvimento)."""
    from .instalador import pasta_base

    return pasta_base()


class ConfigInvalida(ValueError):
    """--config aponta para um arquivo que não existe (erro explícito do usuário, não cai no padrão em silêncio)."""


class Config(dict):
    """Dicionário de configuração + diagnóstico: `avisos` (problemas achados no arquivo, já corrigidos com o padrão)
    e `origem` ('padrão' ou o arquivo usado). CLI e janela exibem os avisos; o relatório mostra a origem."""

    avisos: list
    origem: str

    def __init__(self, *args, avisos=None, origem: str = "padrão", **kw):
        super().__init__(*args, **kw)
        self.avisos = list(avisos or [])
        self.origem = origem


MAX_REGEX = 200
_LIMITES = {  # chave: (mínimo, máximo) em R$
    "tolerancia_venda_dia": (0, 100), "tolerancia_pagamento": (0, 100), "tolerancia_por_transacao": (0, 5), "tolerancia_taxa": (0, 5)}
_FRACOES = {"faixa_divergente": (0.0, 0.5)}  # 0 < x <= 0,5 (exclusivo em 0)
_LIMITES_INT = {"janela_dias_pagamento": (0, 60), "lacuna_cobertura_dias": (0, 31)}
_ANINHADO = re.compile(r"\([^)]*[+*][^)]*\)[+*{]")  # (a+)+ , (.*)* : explosão exponencial de backtracking


def _numero(v, lo, hi, inteiro: bool) -> bool:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return False
    if inteiro and float(v) != int(v):
        return False
    return lo <= v <= hi


def _validar(usr: dict, nome: str) -> tuple[dict, list[str]]:
    """Aplica `usr` sobre o padrão, devolvendo (config, avisos). Valor inválido volta ao padrão DAQUELA chave, com aviso."""
    cfg = copy.deepcopy(PADRAO)
    avisos: list[str] = []

    def aviso(chave, valor, esperado):
        avisos.append(f"{nome}: '{chave}' = {valor!r} é inválido ({esperado}); usando o padrão ({PADRAO[chave]!r}).")

    for k, v in usr.items():
        if k not in PADRAO:
            sug = difflib.get_close_matches(k, PADRAO, n=1, cutoff=0.6)
            avisos.append(f"{nome}: chave desconhecida '{k}' ignorada" + (f" (você quis dizer '{sug[0]}'?)." if sug else "."))
        elif k in _LIMITES:
            lo, hi = _LIMITES[k]
            if _numero(v, lo, hi, False):
                cfg[k] = float(v)
            else:
                aviso(k, v, f"esperado número entre {lo} e {hi}")
        elif k in _FRACOES:
            lo, hi = _FRACOES[k]
            if _numero(v, lo, hi, False) and v > lo:
                cfg[k] = float(v)
            else:
                aviso(k, v, f"esperado número maior que {lo} e até {hi} (ex.: 0.10 = 10%)")
        elif k in _LIMITES_INT:
            lo, hi = _LIMITES_INT[k]
            if _numero(v, lo, hi, True):
                cfg[k] = int(v)
            else:
                aviso(k, v, f"esperado número inteiro entre {lo} e {hi}")
        elif k == "remover_duplicados":
            if isinstance(v, bool):
                cfg[k] = v
            else:
                aviso(k, v, "esperado true ou false")
        elif k == "formatos_vf":
            _validar_formatos(v, cfg, avisos, nome)
        elif k == "extrato_regex":
            _validar_regex(v, cfg, avisos, nome)
    _avisar_codigos_duplicados(cfg["formatos_vf"], avisos, nome)
    return cfg, avisos


def _validar_formatos(v, cfg: dict, avisos: list, nome: str) -> None:
    if not isinstance(v, dict):
        avisos.append(f"{nome}: 'formatos_vf' deve ser um objeto com credito/debito/pix (recebido {v!r}); usando o padrão.")
        return
    for cat, codigos in v.items():
        if cat not in PADRAO["formatos_vf"]:
            avisos.append(f"{nome}: categoria desconhecida '{cat}' em 'formatos_vf' ignorada (use credito, debito ou pix).")
            continue
        if not isinstance(codigos, list):
            avisos.append(f"{nome}: 'formatos_vf.{cat}' deve ser uma lista de códigos (recebido {codigos!r}); usando o padrão.")
            continue
        limpos: list[str] = []
        for c in codigos:
            t = str(c).strip() if isinstance(c, (int, str)) and not isinstance(c, bool) else ""
            if re.fullmatch(r"\d{1,3}", t):
                limpos.append(t.zfill(3))  # 5 -> "005": o Varejo Fácil usa sempre 3 dígitos
            else:
                avisos.append(f"{nome}: código {c!r} em 'formatos_vf.{cat}' ignorado (use até 3 dígitos, ex.: \"005\").")
        cfg["formatos_vf"][cat] = limpos


def _avisar_codigos_duplicados(formatos: dict, avisos: list, nome: str) -> None:
    onde: dict[str, list[str]] = {}
    for cat, codigos in formatos.items():
        for c in codigos:
            onde.setdefault(c, []).append(cat)
    for c, cats in sorted(onde.items()):
        if len(set(cats)) > 1:
            avisos.append(f"{nome}: o código {c} está em mais de uma categoria de 'formatos_vf' ({', '.join(cats)}); vale a última ({cats[-1]}).")


def _validar_regex(v, cfg: dict, avisos: list, nome: str) -> None:
    from .util import sem_acentos

    if not isinstance(v, dict):
        avisos.append(f"{nome}: 'extrato_regex' deve ser um objeto com credito/debito/pix (recebido {v!r}); usando o padrão.")
        return
    for cat, rx in v.items():
        if cat not in PADRAO["extrato_regex"]:
            avisos.append(f"{nome}: categoria desconhecida '{cat}' em 'extrato_regex' ignorada (use credito, debito ou pix).")
            continue
        motivo = None
        if not isinstance(rx, str) or not rx.strip():
            motivo = "esperado um texto (expressão regular)"
        elif len(rx) > MAX_REGEX:
            motivo = f"expressão com {len(rx)} caracteres (máximo {MAX_REGEX})"
        elif _ANINHADO.search(rx):
            motivo = "quantificadores aninhados, ex.: (a+)+ (podem travar o programa)"
        else:
            try:
                re.compile(sem_acentos(rx), re.I)
            except re.error as e:
                motivo = f"expressão regular inválida ({e})"
        if motivo:
            avisos.append(f"{nome}: 'extrato_regex.{cat}' = {rx!r} é inválido: {motivo}; usando o padrão.")
        else:
            cfg["extrato_regex"][cat] = rx


def carregar(caminho: str | None = None, obrigatorio: bool = False) -> Config:
    """Carrega o config.json sobre o padrão. Problemas NÃO levantam exceção nem passam em silêncio: voltam em `.avisos`
    (e o valor problemático usa o padrão). Só levanta ConfigInvalida se `obrigatorio` e o arquivo não existe (--config)."""
    caminho = caminho or os.path.join(pasta_app(), "config.json")
    nome = os.path.basename(caminho) or "config.json"
    if not os.path.isfile(caminho):
        if obrigatorio:
            raise ConfigInvalida(f"Arquivo de configuração não encontrado: {caminho}")
        return Config(copy.deepcopy(PADRAO))
    try:
        with open(caminho, encoding="utf-8-sig") as f:
            usr = json.load(f)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        motivo = f"JSON inválido na linha {e.lineno}, coluna {e.colno}: {e.msg}" if isinstance(e, json.JSONDecodeError) else f"não consegui ler o arquivo ({e})"
        return Config(copy.deepcopy(PADRAO), avisos=[f"{nome}: {motivo}. Usando os valores padrão."], origem="padrão (arquivo inválido: " + caminho + ")")
    if not isinstance(usr, dict):
        return Config(copy.deepcopy(PADRAO), avisos=[f"{nome}: o conteúdo deve ser um objeto JSON ({{...}}), não {type(usr).__name__}. Usando os valores padrão."],
                      origem="padrão (arquivo inválido: " + caminho + ")")
    cfg, avisos = _validar(usr, nome)
    return Config(cfg, avisos=avisos, origem=f"arquivo {caminho}")


_ROTULOS_CAT = {"credito": "Crédito", "debito": "Débito", "pix": "Pix"}


def parametros_efetivos(cfg: dict) -> list[tuple[str, str]]:
    """(rótulo, valor) dos parâmetros usados na execução, para constar do relatório (CA-REL-07/CFG-07)."""
    def r(v):
        return f"{v:.2f}".replace(".", ",")

    itens = [("Origem da configuração", getattr(cfg, "origem", "padrão") or "padrão"),
             ("Tolerância Varejo Fácil × Safra, por dia (R$)", r(cfg["tolerancia_venda_dia"])),
             ("Tolerância Safra × banco, por pagamento (R$)", r(cfg["tolerancia_pagamento"])),
             ("Tolerância por transação do lote (R$)", r(cfg["tolerancia_por_transacao"])),
             ("Tolerância do líquido = bruto − taxa (R$)", r(cfg["tolerancia_taxa"])),
             ("Faixa máxima para VALOR DIVERGENTE (% do maior valor)", f"{cfg['faixa_divergente'] * 100:g}%".replace(".", ",")),
             ("Janela para pagamento em outra data (dias)", str(cfg["janela_dias_pagamento"])),
             ("Lacuna que ainda conta como dentro do período do Safra (dias)", str(cfg["lacuna_cobertura_dias"])),
             ("Remover linhas 100% idênticas com NSU", "sim" if cfg["remover_duplicados"] else "não")]
    for c, rx in cfg["extrato_regex"].items():
        itens.append((f"Reconhecimento no extrato · {_ROTULOS_CAT.get(c, c)}", rx))
    return itens
