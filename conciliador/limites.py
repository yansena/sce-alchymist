"""Limites de entrada (CA-SEG-02): recusa, com mensagem clara em português, arquivos que podem travar ou esgotar a memória."""
from __future__ import annotations

import ctypes
import math
import os
import threading
import zipfile

MAX_BYTES = 50 * 1024 * 1024  # tamanho máximo de qualquer arquivo de entrada
MAX_LINHAS = 200_000  # linhas por arquivo tabular (CSV/XLSX/XLS)
MAX_PAGINAS_PDF = 300
MAX_XLSX_DESCOMPRIMIDO = 200 * 1024 * 1024  # conteúdo descomprimido de um XLSX (zip bomb)
MAX_TAXA_COMPRESSAO = 100  # descomprimido / comprimido
MAX_SEGUNDOS_PDF = 60  # tempo máximo para extrair o texto de um PDF (PDF "bomba" de decompressão/objetos aninhados)


class ArquivoRecusado(ValueError):
    """Arquivo recusado por exceder um limite de segurança ou por não ser um arquivo seguro de ler."""


def _mb(n: float) -> str:
    mb = n / (1024 * 1024)
    return f"{mb:.0f} MB" if mb >= 10 else f"{mb:.1f} MB".replace(".", ",")


def _tamanho_acima(n: int) -> str:
    """Tamanho de um arquivo que EXCEDE o limite: 1 casa decimal arredondada para CIMA + bytes, para nunca parecer igual ao limite."""
    mb = math.ceil(n * 10 / (1024 * 1024)) / 10
    return f"{mb:.1f} MB".replace(".", ",") + f" ({n:,} bytes)".replace(",", ".")


def checar_tamanho(caminho: str) -> int:
    n = os.path.getsize(caminho)
    if n > MAX_BYTES:
        raise ArquivoRecusado(f"O arquivo {os.path.basename(caminho)} tem {_tamanho_acima(n)}, acima do limite de {_mb(MAX_BYTES)}. "
                              "Exporte um período menor e tente novamente.")
    return n


def checar_xlsx(caminho: str, dados: bytes | None = None) -> None:
    """Recusa XLSX com conteúdo descomprimido acima do limite ou taxa de compressão suspeita (zip bomb)."""
    import io

    nome = os.path.basename(caminho)
    try:
        with zipfile.ZipFile(io.BytesIO(dados) if dados is not None else caminho) as z:
            infos = z.infolist()
    except zipfile.BadZipFile as e:
        raise ArquivoRecusado(f"O arquivo {nome} está corrompido ou não é uma planilha Excel válida.") from e
    desc = sum(i.file_size for i in infos)
    comp = sum(i.compress_size for i in infos)
    if desc > MAX_XLSX_DESCOMPRIMIDO:
        raise ArquivoRecusado(f"A planilha {nome} ocuparia {_mb(desc)} descomprimida, acima do limite de {_mb(MAX_XLSX_DESCOMPRIMIDO)}.")
    if comp > 0 and desc / comp > MAX_TAXA_COMPRESSAO:
        raise ArquivoRecusado(f"A planilha {nome} tem taxa de compressão suspeita ({desc / comp:.0f}:1, limite {MAX_TAXA_COMPRESSAO}:1); "
                              "o arquivo pode ser malicioso ou estar corrompido.")


def erro_linhas(caminho: str) -> ArquivoRecusado:
    limite = f"{MAX_LINHAS:,}".replace(",", ".")
    return ArquivoRecusado(f"O arquivo {os.path.basename(caminho)} tem mais de {limite} linhas (limite do programa); exporte um período menor.")


class _Interrompido(BaseException):
    """Injetada na thread de trabalho quando estoura o tempo (BaseException: nenhum `except Exception` da biblioteca a engole)."""


def executar_com_limite(func, segundos: float, mensagem: str):
    """Roda `func()` numa thread e a INTERROMPE se passar de `segundos`. Levanta ArquivoRecusado(mensagem) no estouro; repassa qualquer
    erro da função.

    LIMITAÇÃO (documentada de propósito): Python NÃO tem como matar uma thread. A interrupção é uma exceção assíncrona
    (PyThreadState_SetAsyncExc), entregue quando a thread executa bytecode Python (caso do pdfminer). Se ela estiver presa dentro
    de código C longo, a exceção só chega quando ele devolver o controle: a thread (daemon) pode continuar viva em segundo plano.
    Por isso o resultado de uma execução ABANDONADA é descartado (a thread não grava nada nem guarda referência ao que produziu),
    para que um retorno tardio não segure memória nem sobrescreva coisa alguma. Um processo separado mataria de verdade, mas exigiria
    serializar o resultado e `multiprocessing` no executável congelado (PyInstaller); a thread foi mantida por simplicidade."""
    resultado: dict = {}
    abandonada = threading.Event()

    def alvo():
        try:
            valor = func()
            if not abandonada.is_set():
                resultado["valor"] = valor
        except _Interrompido:
            pass
        except BaseException as e:  # noqa: BLE001 — repassado ao chamador
            if not abandonada.is_set():
                resultado["erro"] = e

    th = threading.Thread(target=alvo, daemon=True)
    th.start()
    th.join(segundos)
    if th.is_alive():
        abandonada.set()  # a partir daqui qualquer retorno tardio da thread é descartado
        if th.is_alive():  # revalida: ela pode ter terminado entre o join e agora (ident reaproveitado = interromper outra thread)
            n = ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(th.ident), ctypes.py_object(_Interrompido))
            if n > 1:  # atingiu mais de uma thread: desfaz imediatamente
                ctypes.pythonapi.PyThreadState_SetAsyncExc(ctypes.c_ulong(th.ident), None)
        th.join(5)
        resultado.clear()
        raise ArquivoRecusado(mensagem)
    if "erro" in resultado:
        raise resultado["erro"]
    return resultado.get("valor")
