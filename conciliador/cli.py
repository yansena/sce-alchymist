"""Interface de linha de comando (cmd) do conciliador."""
from __future__ import annotations

import argparse
import datetime as dt
import os
import re
import sys

from . import __version__, config, engine as E, instalador, pendencias, report
from .parsers.extrato import eh_extrato, ler_extrato
from .parsers.safra import eh_safra, faltando, ler_safra, parece_safra
from .parsers.varejo import eh_varejo, ler_varejo
from .util import brl, fmt_data

OPCOES = {"1": "credito", "2": "debito", "3": "pix", "4": "todas"}
ROTULO = {"credito": "CRÉDITO", "debito": "DÉBITO", "pix": "PIX", "todas": "TODAS (crédito + débito + pix)"}
_COR = sys.stdout.isatty()


def _ansi() -> None:
    global _COR
    if os.name == "nt":
        try:
            import ctypes

            k = ctypes.windll.kernel32
            k.SetConsoleMode(k.GetStdHandle(-11), 7)
        except Exception:
            _COR = False


def c(txt: str, cor: str) -> str:
    cores = {"verde": "32", "vermelho": "31", "amarelo": "33", "azul": "36", "negrito": "1"}
    return f"\033[{cores[cor]}m{txt}\033[0m" if _COR else txt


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


def escolher_opcao() -> str:
    print(c("\nO que você deseja processar/cruzar?", "negrito"))
    print("   [1] Crédito\n   [2] Débito\n   [3] Pix\n   [4] Todas as opções")
    while True:
        r = input("\nDigite o número da opção: ").strip()
        if r in OPCOES:
            return OPCOES[r]
        print(c("Opção inválida. Digite 1, 2, 3 ou 4.", "vermelho"))


def coletar(caminhos_iniciais: list[str], direto: bool = False) -> dict:
    slots = {"varejo": None, "safra": None, "extratos": []}
    nomes = {"varejo": "Relatório de Vendas (Varejo Fácil)", "safra": "Recebimento de Cartões (Safra)", "extratos": "Extrato(s) bancário(s)"}

    def receber(caminhos: list[str]) -> None:
        for p in caminhos:
            p = os.path.abspath(os.path.expanduser(p))
            if not os.path.isfile(p):
                print(c(f"  [X] Arquivo não encontrado: {p}", "vermelho"))
                continue
            t = detectar_tipo(p)
            if t is None:
                print(c(f"  [X] Não reconheci o arquivo: {os.path.basename(p)}", "vermelho"))
                if parece_safra(p):
                    print(c("      Parece o relatório do Safra, mas faltam as colunas: " + ", ".join(faltando(p)), "amarelo"))
            elif t == "extrato":
                if p not in slots["extratos"]:
                    slots["extratos"].append(p)
                print(c(f"  [OK] Extrato bancário: {os.path.basename(p)}", "verde"))
            else:
                slots[t] = p
                print(c(f"  [OK] {nomes[t]}: {os.path.basename(p)}", "verde"))

    def painel() -> None:
        print()
        for k in ("varejo", "safra", "extratos"):
            v = slots[k]
            ok = bool(v)
            val = ", ".join(os.path.basename(x) for x in v) if k == "extratos" else (os.path.basename(v) if v else "aguardando...")
            print(f"   [{'X' if ok else ' '}] {nomes[k]}: {val}")

    receber(caminhos_iniciais)
    if direto and slots["varejo"] and slots["safra"] and slots["extratos"]:
        return slots
    while True:
        painel()
        pronto = slots["varejo"] and slots["safra"] and slots["extratos"]
        if pronto:
            msg = "\nPressione ENTER para PROCESSAR (ou arraste mais um extrato / digite R para recomeçar): "
        else:
            msg = "\nARRASTE os arquivos para esta janela e pressione ENTER: "
        try:
            r = input(msg)
        except EOFError:
            r = ""
        if not r.strip():
            if pronto:
                return slots
            print(c("  Ainda faltam arquivos.", "amarelo"))
            continue
        if r.strip().lower() == "r":
            slots.update(varejo=None, safra=None, extratos=[])
            continue
        receber(separar_caminhos(r))


def _rotulo_status(n: int, total: int) -> str:
    return f"{n}/{total}"


def resumo_console(res: E.Resultado, stats: dict) -> None:
    print(c("\n" + "=" * 70, "azul"))
    print(c(f" RESULTADO — {ROTULO[res.opcao]}", "negrito"))
    print(c("=" * 70, "azul"))
    for cat, rc in res.categorias.items():
        s = stats[cat]
        print(c(f"\n {E.NOMES[cat].upper()}", "negrito"))
        print(f"  Vendas (Varejo Fácil x Safra): {s['dias'] - s['dias_div']} de {s['dias']} dias conferem"
              + (c(f"  ({s['dias_div']} com divergência)", "amarelo") if s["dias_div"] else ""))
        print(f"  Líquido esperado (Safra)     : {brl(s['esperado']):>16}")
        print(f"  Confirmado no banco          : {c(brl(s['ok']), 'verde'):>16}   ({s['grupos_ok']} de {s['grupos']} lotes)")
        if s["nao_loc"]:
            print(f"  NÃO localizado no banco      : {c(brl(s['nao_loc']), 'vermelho'):>16}")
        if s["sem_extrato"]:
            print(f"  Sem extrato / fora do período: {c(brl(s['sem_extrato']), 'amarelo'):>16}")
        if s["zerado"]:
            print(f"  Recebimento ZERADO (bruto)   : {c(brl(s['zerado']), 'amarelo'):>16}")
        if s["banco_extra"]:
            print(f"  Banco sem registro na operad.: {c(brl(s['banco_extra']), 'amarelo'):>16}   ({s['lanc_extra']} lançamentos)")
        for a in rc.alertas:
            print(c(f"  ! {a}", "amarelo"))
    if res.alertas:
        print(c("\n ALERTAS GERAIS", "negrito"))
        for a in res.alertas:
            print(c(f"  ! {a}", "amarelo"))


def pasta_saida(arg: str | None) -> str:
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


def processar(opcao: str, arqs: dict, cfg: dict, saida: str) -> str:
    print(c("\nLendo arquivos...", "azul"))
    vf = ler_varejo(arqs["varejo"])
    trans = ler_safra(arqs["safra"])
    extratos = []
    for p in arqs["extratos"]:
        e = ler_extrato(p)
        extratos.append(e)
        print(f"  Extrato {os.path.basename(p)}: {len(e.lancamentos)} lançamentos, conta {e.conta or '?'}, {fmt_data(e.inicio)} a {fmt_data(e.fim)} [{e.formato}]")
    print(f"  Varejo Fácil: {len(vf)} linhas | Safra: {len(trans)} transações")
    print(c("Cruzando dados...", "azul"))
    res = E.conciliar(opcao, vf, trans, extratos, cfg)
    nome = f"Conciliacao_{opcao}_{dt.datetime.now():%Y%m%d_%H%M%S}.xlsx"
    caminho = os.path.join(saida, nome)
    stats = report.gerar(res, caminho, {"Varejo Fácil": os.path.basename(arqs["varejo"]), "Safra": os.path.basename(arqs["safra"]),
                                        "Extratos": ", ".join(os.path.basename(x) for x in arqs["extratos"])}, extratos)
    resumo_console(res, stats)
    print(c(f"\nRelatório completo: {caminho}", "verde"))
    if pendencias.multiplos_dias(res):
        dados = pendencias.coletar(res)
        if pendencias.tem_pendencia(dados):
            pend = os.path.join(saida, nome.replace("Conciliacao_", "Pendencias_"))
            pendencias.gerar(res, pend, dados)
            furos = sum(1 for v in dados["vendas"] if v[10] == "FURO")
            print(c(f"Pendências (onde está o furo): {pend}", "amarelo"))
            print(f"  {len(dados['venda'])} dia(s) de venda com pendência, {furos} venda(s) não localizada(s) no banco, "
                  f"{len(dados['creditos'])} crédito(s) no banco sem venda.")
        else:
            print(c("Período com mais de um dia e nenhuma pendência: nada a exportar.", "verde"))
    return caminho


def main(argv: list[str] | None = None) -> int:
    for f in (sys.stdout, sys.stderr):
        try:
            f.reconfigure(errors="replace")
        except Exception:
            pass
    _ansi()
    ap = argparse.ArgumentParser(prog="conciliador", description="Conciliação Varejo Fácil x Safra x Banco")
    ap.add_argument("arquivos", nargs="*", help="arquivos (também aceita arrastar sobre o .exe)")
    ap.add_argument("--opcao", choices=["credito", "debito", "pix", "todas"])
    ap.add_argument("--saida", help="pasta dos relatórios (padrão: Resultados ao lado do programa)")
    ap.add_argument("--config", help="caminho de um config.json")
    ap.add_argument("--sem-pausa", action="store_true", help="não pergunta nada no final")
    ap.add_argument("--versao", action="store_true")
    ap.add_argument("--sem-instalar", action="store_true", help="não copia o programa para Documentos\\Conciliador nem cria atalho")
    a = ap.parse_args(argv)
    if a.versao:
        print(__version__)
        return 0
    inst = {"acao": "ignorada", "msgs": []} if a.sem_instalar else instalador.garantir()
    try:
        cfg = config.carregar(a.config)
    except Exception as e:
        print(c(f"config.json inválido: {e}", "vermelho"))
        return 2
    print(c(f"\n=== CONCILIADOR DE VENDAS v{__version__} ===", "negrito"))
    print("Varejo Fácil  x  Operadora (Safra)  x  Extrato bancário")
    for m in inst["msgs"]:
        print(c(m, "amarelo" if inst["acao"] == "erro" else "verde"))
    if inst["acao"] == "primeira":
        print("Nas próximas vezes, abra o programa pelo atalho 'Conciliador' da Área de Trabalho.")
    interativo = not a.sem_pausa
    saida = pasta_saida(a.saida)
    try:
        while True:
            opcao = a.opcao or escolher_opcao()
            arqs = coletar(a.arquivos, direto=a.sem_pausa)
            try:
                processar(opcao, arqs, cfg, saida)
            except Exception as e:  # erro de arquivo/layout: mostra e permite tentar de novo
                print(c(f"\nNão foi possível processar: {e}", "vermelho"))
                if not interativo or a.arquivos:
                    return 1
            if not interativo or a.arquivos or a.opcao:
                return 0
            r = input("\nProcessar outra conciliação? (S/N): ").strip().lower()
            if r not in ("s", "sim"):
                return 0
    except (KeyboardInterrupt, EOFError):
        print("\nEncerrado.")
        return 130
    finally:
        if interativo and getattr(sys, "frozen", False) and sys.stdin.isatty():
            try:
                input("\nPressione ENTER para fechar...")
            except EOFError:
                pass
