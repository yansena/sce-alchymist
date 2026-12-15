"""Leitura bruta de arquivos de entrada com limites de segurança e cache (o mesmo arquivo é aberto para detectar o tipo,
descrever e processar: lê-se UMA vez por versão do arquivo)."""
from __future__ import annotations

import csv
import io
import os
import threading
from collections import OrderedDict

from .. import limites
from ..limites import ArquivoRecusado

_CACHE: OrderedDict = OrderedDict()  # chave (caminho, mtime, tamanho) -> {"bytes": ..., "xlsx": ..., "peso": int}
_LOCK = threading.RLock()  # o cache é tocado pela thread de processar e pela GUI (esquecer/remover): toda leitura/escrita passa por aqui
_MAX_ENTRADAS = 6
_MAX_MEMORIA_CACHE = 150 * 1024 * 1024  # memória ESTIMADA (bytes + células parseadas), não o tamanho em disco
_BYTES_POR_CELULA = 80  # estimativa conservadora de uma célula de tupla (objeto str/float + ponteiro)


def _chave(caminho: str) -> tuple:
    st = os.stat(caminho)
    return (os.path.abspath(caminho), st.st_mtime_ns, st.st_size)


def _peso_abas(abas: list[list[tuple]]) -> int:
    return sum(len(r) for aba in abas for r in aba) * _BYTES_POR_CELULA + sum(len(aba) for aba in abas) * 64


def _peso(e: dict) -> int:
    return len(e.get("bytes", b"")) + sum(_peso_abas(e[k]) for k in ("xlsx", "xls") if k in e)


def _aparar() -> None:
    """Chamar com _LOCK. Mantém no máximo _MAX_ENTRADAS e _MAX_MEMORIA_CACHE (estimada); descarta as mais antigas."""
    while len(_CACHE) > _MAX_ENTRADAS or (len(_CACHE) > 1 and sum(_peso(x) for x in _CACHE.values()) > _MAX_MEMORIA_CACHE):
        _CACHE.popitem(last=False)
    if len(_CACHE) == 1 and _peso(next(iter(_CACHE.values()))) > _MAX_MEMORIA_CACHE:
        _CACHE.clear()  # uma única leitura maior que o orçamento: não vale guardar (o chamador segue com a cópia local)


def _obter(caminho: str, campo: str):
    with _LOCK:
        e = _CACHE.get(_chave(caminho))
        if e is not None and campo in e:
            _CACHE.move_to_end(_chave(caminho))
            return e[campo]
    return None


def _guardar(caminho: str, campo: str, valor):
    k = _chave(caminho)
    with _LOCK:
        e = _CACHE.get(k)
        if e is None:
            for velha in [x for x in _CACHE if x[0] == k[0]]:  # versão antiga do mesmo arquivo
                del _CACHE[velha]
            e = _CACHE[k] = {}
        e[campo] = valor
        _CACHE.move_to_end(k)
        _aparar()
    return valor


def limpar_cache() -> None:
    with _LOCK:
        _CACHE.clear()


def esquecer(caminho: str) -> None:
    """Remove do cache as leituras deste arquivo (qualquer versão)."""
    p = os.path.abspath(caminho)
    with _LOCK:
        for k in [k for k in _CACHE if k[0] == p]:
            del _CACHE[k]


def ler_bytes(caminho: str) -> bytes:
    """Conteúdo do arquivo (recusa acima de limites.MAX_BYTES)."""
    limites.checar_tamanho(caminho)
    dados = _obter(caminho, "bytes")
    if dados is None:
        with open(caminho, "rb") as f:
            dados = f.read()
        _guardar(caminho, "bytes", dados)
    return dados


def abas_xlsx(caminho: str) -> list[list[tuple]]:
    """Todas as abas de um XLSX/XLSM como listas de tuplas (valores, não fórmulas)."""
    dados = ler_bytes(caminho)
    abas = _obter(caminho, "xlsx")
    if abas is None:
        abas = _guardar(caminho, "xlsx", _ler_abas_xlsx(caminho, dados))
    return abas


def _ler_abas_xlsx(caminho: str, dados: bytes) -> list[list[tuple]]:
    nome = os.path.basename(caminho)
    limites.checar_xlsx(caminho, dados)
    import openpyxl

    if openpyxl.DEFUSEDXML is not True:  # defusedxml ausente (ou desligada por OPENPYXL_DEFUSEDXML): não é seguro abrir XML de terceiros
        raise ArquivoRecusado("A biblioteca de segurança 'defusedxml' não está ativa: por segurança, não abro planilhas Excel.")
    abas: list[list[tuple]] = []
    total = 0
    try:
        wb = openpyxl.load_workbook(io.BytesIO(dados), read_only=True, data_only=True)
        try:
            for ws in wb.worksheets:
                ws.reset_dimensions()  # exports com <dimension ref="A1"> errado: em read_only o openpyxl confiaria nele e leria só 1 célula
                linhas: list[tuple] = []
                for n, r in enumerate(ws.iter_rows(values_only=True), start=1):
                    if n > 1_100_000:
                        raise limites.erro_linhas(caminho)
                    if any(c is not None and c != "" for c in r):
                        total += 1
                        if total > limites.MAX_LINHAS:
                            raise limites.erro_linhas(caminho)
                    linhas.append(tuple(r))
                abas.append(linhas)
        finally:
            wb.close()
    except ArquivoRecusado:
        raise
    except Exception as ex:  # XML malicioso (entidades), zip corrompido, planilha ilegível
        raise ArquivoRecusado(f"Não consegui abrir {nome} como planilha Excel: o arquivo está corrompido ou contém "
                              f"construções XML não permitidas ({type(ex).__name__}).") from ex
    return abas


def abas_xls(caminho: str) -> list[list[tuple]]:
    """Todas as abas de um .xls antigo (xlrd)."""
    dados = ler_bytes(caminho)
    abas = _obter(caminho, "xls")
    if abas is None:
        try:
            import xlrd
        except ImportError as ex:  # pragma: no cover
            raise ValueError("Arquivo .xls antigo: biblioteca xlrd não disponível. Salve como .xlsx.") from ex
        try:
            wb = xlrd.open_workbook(file_contents=dados)
            abas = []
            total = 0
            for ws in wb.sheets():
                total += ws.nrows
                if total > limites.MAX_LINHAS:
                    raise limites.erro_linhas(caminho)
                abas.append([tuple(ws.row_values(i)) for i in range(ws.nrows)])
        except ArquivoRecusado:
            raise
        except Exception as ex:
            raise ArquivoRecusado(f"Não consegui abrir {os.path.basename(caminho)} como planilha Excel antiga ({type(ex).__name__}).") from ex
        _guardar(caminho, "xls", abas)
    return abas


def linhas_csv(txt: str, delim: str, caminho: str) -> list[list[str]]:
    """csv.reader com teto de linhas e de tamanho de campo."""
    saida: list[list[str]] = []
    try:
        for r in csv.reader(io.StringIO(txt), delimiter=delim):
            saida.append(r)
            if len(saida) > limites.MAX_LINHAS:
                raise limites.erro_linhas(caminho)
    except csv.Error as ex:
        raise ArquivoRecusado(f"O arquivo {os.path.basename(caminho)} tem um campo gigante ou formato inválido ({ex}).") from ex
    return saida
