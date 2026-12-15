"""Camada de serviço compartilhada pelo console (cli.py) e pela janela (gui.py): sem print e sem Tk."""
from __future__ import annotations

import copy
import datetime as dt
import os
import re
import threading
from dataclasses import dataclass, field
from collections import OrderedDict
from typing import Callable, TypedDict

from . import config, engine as E, limites, pendencias, report
from .limites import ArquivoRecusado
from .models import LinhaIgnorada
from .parsers import leitura
from .parsers.extrato import ler_extrato
from .parsers.safra import eh_safra, faltando, ler_safra, parece_safra
from .parsers.varejo import eh_varejo, ler_varejo
from .util import fmt_data

NOMES_TIPO = {"varejo": "Relatório de Vendas (Varejo Fácil)", "safra": "Recebimento de Cartões (Safra)", "extratos": "Extrato(s) bancário(s)"}


_RX_TOKEN = re.compile(r'"([^"]+)"|\'([^\']+)\'|(\S+)')


def _juntar_sem_aspas(entrada: str, tokens: list[re.Match]) -> list[str]:
    """Tokens sem aspas separados por espaço: se a junção de vários tokens consecutivos é um caminho que EXISTE, é um caminho só
    (ex.: C:\\Meus Docs\\vendas.xls colado sem aspas). Prefere sempre a junção mais longa que exista; senão cada token é um caminho."""
    saida: list[str] = []
    i = 0
    while i < len(tokens):
        achou = None
        for j in range(min(len(tokens), i + 12), i + 1, -1):  # do maior (até 12 tokens) para o menor (2 tokens)
            cand = entrada[tokens[i].start():tokens[j - 1].end()]
            if os.path.exists(cand):
                achou = (cand, j)
                break
        if achou:
            saida.append(achou[0])
            i = achou[1]
        else:
            saida.append(tokens[i].group(0))
            i += 1
    return saida


def separar_caminhos(entrada: str) -> list[str]:
    """Texto colado/arrastado no cmd -> lista de caminhos ("a b.csv" "c.pdf" ou c:\\x.csv c:\\y.pdf).
    Caminho sem aspas com espaço é reconhecido quando o texto (ou um trecho dele) é um caminho existente."""
    entrada = entrada.strip().lstrip("&").strip()
    saida: list[str] = []
    corrida: list[re.Match] = []  # tokens consecutivos sem aspas
    for m in _RX_TOKEN.finditer(entrada):
        if m.group(3) is not None:
            corrida.append(m)
            continue
        saida += _juntar_sem_aspas(entrada, corrida)
        corrida = []
        saida.append(m.group(1) or m.group(2))
    saida += _juntar_sem_aspas(entrada, corrida)
    return saida


# ----------------------------------------------------------------------------------- leitura com cache
# O mesmo arquivo é aberto para reconhecer o tipo, descrever e processar: o resultado da leitura é guardado por versão do arquivo
# (caminho, mtime, tamanho) e reaproveitado. Quem vai ALTERAR os objetos (conciliar) recebe uma cópia.
_LEITURAS: OrderedDict = OrderedDict()
_LOCK = threading.RLock()  # _LEITURAS é tocado pela thread de processar e pela GUI (esquecer_arquivo/remover); a leitura em si roda FORA do lock
_MAX_LEITURAS = 8
_LEITORES = {"varejo": ler_varejo, "safra": ler_safra}


def limpar_cache() -> None:
    with _LOCK:
        _LEITURAS.clear()
    leitura.limpar_cache()


def esquecer_arquivo(caminho: str) -> None:
    """Descarta do cache (resultado e leitura bruta) as versões deste arquivo."""
    p = os.path.abspath(caminho)
    with _LOCK:
        for k in [k for k in _LEITURAS if k[0] == p]:
            del _LEITURAS[k]
    leitura.esquecer(p)


def _lido(tipo: str, caminho: str):
    """(dados, linhas_ignoradas) do arquivo, lido uma única vez por versão. Compartilhado: não altere o retorno."""
    st = os.stat(caminho)
    k = (os.path.abspath(caminho), st.st_mtime_ns, st.st_size, tipo)
    with _LOCK:
        achado = _LEITURAS.get(k)
        if achado is not None:
            _LEITURAS.move_to_end(k)
            return achado
    if tipo == "extrato":  # leitura (lenta) fora do lock: esquecer_arquivo/remover da GUI não ficam bloqueados
        e = ler_extrato(caminho)
        novo = (e, list(e.ignoradas))
    else:
        ign: list[LinhaIgnorada] = []
        novo = (_LEITORES[tipo](caminho, ignoradas=ign), ign)
    with _LOCK:
        _LEITURAS[k] = novo
        _LEITURAS.move_to_end(k)
        while len(_LEITURAS) > _MAX_LEITURAS:
            _LEITURAS.popitem(last=False)
    return novo


def _lido_ou_erro(tipo: str, caminho: str):
    """Leitura para PROCESSAR: erros viram ValueError em português (nunca traceback/inglês de biblioteca)."""
    try:
        return _lido(tipo, caminho)
    except ValueError:  # inclui ArquivoRecusado e as mensagens já em português dos parsers
        raise
    except OSError as e:
        raise ValueError(f"Não consegui abrir {os.path.basename(caminho)}: {e.strerror or e}") from e
    except Exception as e:  # noqa: BLE001 — biblioteca de terceiros com erro em inglês
        raise ValueError(f"Não consegui ler {os.path.basename(caminho)}: o arquivo está corrompido ou em formato inesperado ({type(e).__name__}).") from e


def detectar_tipo(caminho: str) -> str | None:
    """'varejo', 'safra', 'extrato' ou None. Levanta ArquivoRecusado se o arquivo excede os limites de segurança."""
    limites.checar_tamanho(caminho)
    ext = os.path.splitext(caminho)[1].lower()
    if ext in (".pdf", ".ofx", ".qfx"):  # só é extrato se de fato der para ler (PDF/OFX corrompido: "não reconheci")
        return "extrato" if _e_extrato(caminho) else None
    if ext in (".xls", ".xlsx", ".xlsm") and eh_varejo(caminho):
        return "varejo"
    if eh_safra(caminho):
        return "safra"
    if ext in (".csv", ".txt", ".xls", ".xlsx") and _e_extrato(caminho):
        return "extrato"
    return None


def _e_extrato(caminho: str) -> bool:
    try:
        return bool(_lido("extrato", caminho)[0].lancamentos)
    except ArquivoRecusado:
        raise
    except Exception:
        return False


def motivo_nao_reconhecido(caminho: str) -> str:
    ext = os.path.splitext(caminho)[1].lower()
    if ext in (".pdf", ".ofx", ".qfx"):
        try:
            ler_extrato(caminho)
            motivo = "sem lançamentos"
        except Exception as e:  # noqa: BLE001
            motivo = str(e) if isinstance(e, ValueError) else type(e).__name__
        return f"O arquivo {ext[1:].upper()} está corrompido ou não é um extrato bancário que eu saiba ler ({motivo})."
    try:
        if parece_safra(caminho):
            return "Parece o relatório do Safra, mas faltam as colunas: " + ", ".join(faltando(caminho))
    except ArquivoRecusado as e:
        return str(e)
    return "Não é o relatório do Varejo Fácil, do Safra nem um extrato bancário que eu saiba ler."


def descrever(tipo: str, caminho: str) -> str:
    """Resumo curto do arquivo, para mostrar ao usuário depois de reconhecido."""
    try:
        if tipo == "varejo":
            linhas, ign = _lido("varejo", caminho)
            texto = f"{len({l.data for l in linhas})} dias · {fmt_data(min(l.data for l in linhas))} a {fmt_data(max(l.data for l in linhas))}"
        elif tipo == "safra":
            t, ign = _lido("safra", caminho)
            texto = f"{len(t)} transações · pagamentos {fmt_data(min(x.data_pagto for x in t))} a {fmt_data(max(x.data_pagto for x in t))}"
        else:
            e, ign = _lido("extrato", caminho)
            texto = f"{len(e.lancamentos)} lançamentos · conta {e.conta or '?'} · {fmt_data(e.inicio)} a {fmt_data(e.fim)}"
        return texto + (f" · {len(ign)} linha(s) ilegível(is) serão ignoradas" if ign else "")
    except Exception as ex:  # o arquivo foi reconhecido, mas o resumo falhou: o processamento mostrará o erro real
        return f"({ex})"


class Arquivos(TypedDict):
    """Forma de Sessao.arquivos() (e do dicionário aceito por processar)."""
    varejo: str | None
    safra: str | None
    extratos: list[str]


@dataclass
class Aviso:
    ok: bool
    texto: str
    tipo: str | None = None
    detalhe: str = ""
    substituiu: str | None = None  # caminho do arquivo anterior quando um novo Varejo/Safra tomou o lugar dele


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
        try:
            t = detectar_tipo(p)
        except ArquivoRecusado as e:
            return Aviso(False, f"Arquivo recusado: {nome}", detalhe=str(e))
        except OSError as e:
            return Aviso(False, f"Não consegui abrir o arquivo {nome}", detalhe=str(e.strerror or e))
        if t is None:
            return Aviso(False, f"Não reconheci o arquivo {nome}", detalhe=motivo_nao_reconhecido(p))
        self.resumos[p] = descrever(t, p)
        if t == "extrato":
            if p not in self.extratos:
                self.extratos.append(p)
            return Aviso(True, f"Extrato bancário: {nome}", "extratos", self.resumos[p])
        anterior = self.varejo if t == "varejo" else self.safra
        if t == "varejo":
            self.varejo = p
        else:
            self.safra = p
        aviso = Aviso(True, f"{NOMES_TIPO[t]}: {nome}", t, self.resumos[p])
        if anterior and anterior != p:  # só um por tipo: o novo substitui o antigo, e o usuário precisa saber
            self.resumos.pop(anterior, None)
            aviso.substituiu = anterior
            aviso.detalhe += f" · substituiu o arquivo anterior ({os.path.basename(anterior)})"
        return aviso

    def remover(self, tipo: str, caminho: str | None = None) -> None:
        """Remove da sessão E limpa resumo e cache de leitura (igual a remover_extrato, também para varejo/safra)."""
        if tipo == "extratos":
            if caminho is None:
                for p in list(self.extratos):
                    self.remover_extrato(p)
            else:
                self.remover_extrato(caminho)
        elif tipo == "varejo" and self.varejo:
            p, self.varejo = self.varejo, None
            self.resumos.pop(p, None)
            esquecer_arquivo(p)
        elif tipo == "safra" and self.safra:
            p, self.safra = self.safra, None
            self.resumos.pop(p, None)
            esquecer_arquivo(p)

    def remover_extrato(self, caminho: str) -> None:
        """Remove só este extrato da sessão (caminho comparado normalizado) e limpa o cache dele. Ignora se não existir."""
        p = os.path.abspath(os.path.expanduser(caminho))
        if p in self.extratos:
            self.extratos.remove(p)
        self.resumos.pop(p, None)
        esquecer_arquivo(p)

    def limpar(self) -> None:
        self.varejo = self.safra = None
        self.extratos = []
        self.resumos = {}

    @property
    def pronto(self) -> bool:
        return bool(self.varejo and self.safra and self.extratos)

    def arquivos(self) -> Arquivos:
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
    alertas: list[str] = field(default_factory=list)  # já inclui avisos de config e linhas ilegíveis (texto pronto para exibir)
    totais: dict = field(default_factory=dict)
    linhas_ignoradas: list[LinhaIgnorada] = field(default_factory=list)  # (arquivo, linha, motivo, origem) lidas e descartadas COM aviso
    avisos_config: list[str] = field(default_factory=list)  # problemas encontrados no config.json (já corrigidos com o padrão)


class SaidaInvalida(ValueError):
    """A pasta de saída pedida pelo usuário (--saida) não pode ser usada."""


def pasta_saida(arg: str | None = None) -> str:
    """Pasta dos relatórios. Com `arg` (--saida) NÃO há alternativa silenciosa: se não der para gravar, levanta SaidaInvalida."""
    base = arg or os.path.join(config.pasta_app(), "Resultados")
    try:
        os.makedirs(base, exist_ok=True)
        teste = os.path.join(base, ".w")
        open(teste, "w").close()
        os.remove(teste)
        return base
    except OSError as e:
        if arg:
            raise SaidaInvalida(f"Não consigo gravar na pasta de saída informada em --saida ({arg}): {e.strerror or e}. "
                                "Informe uma pasta existente e com permissão de escrita.") from e
        alt = os.path.join(os.path.expanduser("~"), "Documents", "Conciliador")
        os.makedirs(alt, exist_ok=True)
        return alt


def processar(opcao: str, arqs: dict, cfg: dict, saida: str, log: Callable[[str], None] = lambda m: None) -> Saida:
    """Lê, concilia e gera os relatórios. Qualquer falha esperada sai como ValueError com mensagem em português."""
    try:
        os.makedirs(saida, exist_ok=True)
    except OSError as e:
        raise SaidaInvalida(f"Não consegui criar a pasta de saída {saida}: {e.strerror or e}") from e
    log("Lendo arquivos...")
    vf, ign_vf = copy.deepcopy(_lido_ou_erro("varejo", arqs["varejo"]))
    trans, ign_sa = copy.deepcopy(_lido_ou_erro("safra", arqs["safra"]))
    extratos = []
    for p in arqs["extratos"]:
        e = copy.deepcopy(_lido_ou_erro("extrato", p)[0])
        extratos.append(e)
        log(f"Extrato {os.path.basename(p)}: {len(e.lancamentos)} lançamentos, conta {e.conta or '?'}, {fmt_data(e.inicio)} a {fmt_data(e.fim)} [{e.formato}]")
    log(f"Varejo Fácil: {len(vf)} linhas | Safra: {len(trans)} transações")
    n_ign = len(ign_vf) + len(ign_sa) + sum(len(e.ignoradas) for e in extratos)
    if n_ign:
        log(f"Atenção: {n_ign} linha(s) ilegível(is) ignorada(s) (veja a aba 'Qualidade dos dados').")
    log("Cruzando dados...")
    try:
        res = E.conciliar(opcao, vf, trans, extratos, cfg, ignoradas=ign_vf + ign_sa)
        nome = f"Conciliacao_{opcao}_{dt.datetime.now():%Y%m%d_%H%M%S}.xlsx"
        caminho = os.path.join(saida, nome)
        log("Gerando o relatório em Excel...")
        stats = report.gerar(res, caminho, {"Varejo Fácil": os.path.basename(arqs["varejo"]), "Safra": os.path.basename(arqs["safra"]),
                                            "Extratos": ", ".join(os.path.basename(x) for x in arqs["extratos"])}, extratos)
        out = Saida(res, stats, caminho, None, titulo=report.titulo_resumo(stats), totais=report.totais(stats),
                    alertas=res.alertas + [f"{E.NOMES[c]}: {a}" for c, rc in res.categorias.items() for a in rc.alertas],
                    linhas_ignoradas=list(res.linhas_ignoradas), avisos_config=list(res.avisos_config))
        if pendencias.multiplos_dias(res):
            dados = pendencias.coletar(res)
            if pendencias.tem_pendencia(dados):
                out.pendencias = os.path.join(saida, nome.replace("Conciliacao_", "Pendencias_"))
                pendencias.gerar(res, out.pendencias, dados)
                out.pend_dias = len(dados["venda"])
                out.pend_furos = sum(1 for v in dados["vendas"] if v.tipo == "FURO")
                out.pend_creditos = len(dados["creditos"])
            else:
                out.pend_sem_nada = True
    except PermissionError as e:
        raise ValueError(f"Não consegui gravar o relatório em {saida}: {e.strerror or e}. Feche o arquivo se estiver aberto no Excel.") from e
    except OSError as e:
        raise ValueError(f"Não consegui gravar o relatório em {saida}: {e.strerror or e}") from e
    log("Concluído.")
    return out
