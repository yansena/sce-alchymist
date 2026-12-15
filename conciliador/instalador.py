"""Auto-instalação: Documentos\\Conciliador (+ Resultados), cópia do .exe e atalho na Área de Trabalho."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Callable

from . import __version__

NOME_EXE = "conciliador.exe"
NOME_PASTA = "Conciliador"
MARCA = "instalado.json"


def _no_windows_instalavel() -> bool:
    return os.name == "nt" and bool(getattr(sys, "frozen", False))


def pasta_documentos() -> str:
    """Pasta 'Documentos' real do usuário (respeita OneDrive/redirecionamento)."""
    if os.name == "nt":
        try:
            import ctypes
            import uuid
            from ctypes import wintypes

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

            u = uuid.UUID("FDD39AD0-238F-46AF-ADB4-6C85480369C7")  # FOLDERID_Documents
            g = GUID(u.time_low, u.time_mid, u.time_hi_version, (ctypes.c_ubyte * 8).from_buffer_copy(u.bytes[8:]))
            ptr = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(ptr)) == 0:
                caminho = ptr.value
                ctypes.windll.ole32.CoTaskMemFree(ptr)
                if caminho:
                    return caminho
        except Exception:
            pass
    return os.path.join(os.path.expanduser("~"), "Documents")


def pasta_base() -> str:
    """Pasta de trabalho do programa (config.json e Resultados)."""
    if os.environ.get("CONCILIADOR_HOME"):
        return os.environ["CONCILIADOR_HOME"]
    if _no_windows_instalavel():
        return os.path.join(pasta_documentos(), NOME_PASTA)
    return os.getcwd()  # desenvolvimento / Linux


def _versao(v) -> tuple | None:
    """'1.2.3' -> (1, 2, 3); None se não for uma versão válida (nunca assume '0': versão desconhecida não pode virar downgrade)."""
    try:
        partes = tuple(int(x) for x in str(v).strip().split("."))
        return partes or None
    except ValueError:
        return None


def _versao_instalada(base: str) -> str | None:
    try:
        with open(os.path.join(base, MARCA), encoding="utf-8") as f:
            dados = json.load(f)
        return dados.get("versao") if isinstance(dados, dict) else None
    except (OSError, ValueError):
        return None


def _powershell() -> str:
    """Caminho ABSOLUTO do Windows PowerShell (não confia no PATH, que poderia apontar para um powershell.exe plantado)."""
    raiz = os.environ.get("SystemRoot") or os.environ.get("windir") or r"C:\Windows"
    return os.path.join(raiz, "System32", "WindowsPowerShell", "v1.0", "powershell.exe")


def criar_atalho_windows(exe: str, base: str) -> str:
    """Cria 'Conciliador.lnk' na Área de Trabalho (via PowerShell). Devolve o caminho do atalho."""
    ps = ("$d=[Environment]::GetFolderPath('Desktop');New-Item -ItemType Directory -Force $d | Out-Null;"
          "$l=Join-Path $d 'Conciliador.lnk';$s=(New-Object -ComObject WScript.Shell).CreateShortcut($l);"
          "$s.TargetPath=$env:CONC_EXE;$s.WorkingDirectory=$env:CONC_DIR;$s.IconLocation=$env:CONC_EXE;"
          "$s.Description='Conciliador de Vendas';$s.Save();Write-Output $l")
    r = subprocess.run([_powershell(), "-NoProfile", "-NonInteractive", "-Command", ps],
                       env={**os.environ, "CONC_EXE": exe, "CONC_DIR": base}, capture_output=True, text=True, timeout=60,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "falha ao criar o atalho").strip())
    return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else ""


def _mesmo_arquivo(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def gravar_exemplo(base: str) -> str:
    """(Re)grava config.exemplo.json com o config.PADRAO da versão instalada, na instalação E nas atualizações (o exemplo nunca fica
    defasado). NUNCA toca no config.json do usuário: só o arquivo de exemplo, que é nosso."""
    from .config import PADRAO

    exemplo = os.path.join(base, "config.exemplo.json")
    tmp = exemplo + ".novo"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(PADRAO, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, exemplo)
    return exemplo


def instalar(origem: str, base: str, criar_atalho: Callable[[str, str], str] | None = None, versao: str = __version__) -> dict:
    """Garante base\\Resultados e base\\conciliador.exe. Retorna {'acao': primeira|atualizada|ok|erro, 'msgs': [...]}."""
    exe_dest = os.path.join(base, NOME_EXE)
    msgs: list[str] = []
    if os.path.exists(exe_dest) and _mesmo_arquivo(origem, exe_dest):
        os.makedirs(os.path.join(base, "Resultados"), exist_ok=True)
        return {"acao": "ok", "msgs": msgs, "base": base}
    primeira = not os.path.isfile(exe_dest)
    if not primeira:
        instalada, nova = _versao(_versao_instalada(base)), _versao(versao)
        if instalada is None or nova is None:
            # versão instalada desconhecida (marca ausente/corrompida): NÃO sobrescreve, para nunca rebaixar um exe mais novo
            os.makedirs(os.path.join(base, "Resultados"), exist_ok=True)
            msgs.append(f"Não consegui confirmar a versão instalada em {base} ({MARCA} ausente ou ilegível); mantive o {NOME_EXE} existente para não "
                        f"rebaixar a versão. Para atualizar, apague {exe_dest} e abra este programa novamente.")
            return {"acao": "ok", "msgs": msgs, "base": base}
        if nova <= instalada:
            os.makedirs(os.path.join(base, "Resultados"), exist_ok=True)
            return {"acao": "ok", "msgs": msgs, "base": base}
    try:
        os.makedirs(os.path.join(base, "Resultados"), exist_ok=True)
        tmp = exe_dest + ".novo"
        shutil.copy2(origem, tmp)
        os.replace(tmp, exe_dest)
        with open(os.path.join(base, MARCA), "w", encoding="utf-8") as f:
            json.dump({"versao": versao}, f)
        gravar_exemplo(base)
    except OSError as e:
        return {"acao": "erro", "msgs": [f"Não consegui instalar em {base}: {e}"], "base": base}
    msgs.append(f"{'Primeira execução: instalado' if primeira else 'Atualizado'} em {base}")
    msgs.append(f"Relatórios serão gravados em {os.path.join(base, 'Resultados')}")
    if primeira and criar_atalho:
        try:
            lnk = criar_atalho(exe_dest, base)
            msgs.append(f"Atalho criado na Área de Trabalho: {lnk}" if lnk else "Atalho criado na Área de Trabalho.")
        except Exception as e:  # sem atalho a instalação continua válida
            msgs.append(f"Não consegui criar o atalho na Área de Trabalho: {e}")
    return {"acao": "primeira" if primeira else "atualizada", "msgs": msgs, "base": base}


def garantir(gui: bool = False) -> dict:
    """Chamada na abertura da janela (conciliador.exe): só age no .exe do Windows. O console nunca se instala,
    para não sobrescrever o conciliador.exe da janela."""
    if not gui or not _no_windows_instalavel() or os.environ.get("CONCILIADOR_HOME"):
        return {"acao": "ignorada", "msgs": [], "base": pasta_base()}
    return instalar(sys.executable, pasta_base(), criar_atalho_windows)
