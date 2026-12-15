"""Interface de linha de comando (cmd) do conciliador."""
from __future__ import annotations

import argparse
import os
import sys

from . import __version__, config, engine as E, servico
from .servico import Arquivos as Slots, detectar_tipo, pasta_saida, separar_caminhos  # noqa: F401  (reexportados: testes e uso externo)
from .util import brl


class EntradaIncompleta(Exception):
    """Faltam arquivos e não há como pedi-los ao usuário (modo direto ou entrada encerrada): sai com erro em vez de ficar em laço."""


OPCOES = {"1": "credito", "2": "debito", "3": "pix", "4": "todas"}
ROTULO = {"credito": "CRÉDITO", "debito": "DÉBITO", "pix": "PIX", "todas": "TODAS (crédito + débito + pix)"}
_COR = sys.stdout.isatty()
_VT = 0x0004  # ENABLE_VIRTUAL_TERMINAL_PROCESSING


def _ansi() -> None:
    """Liga as cores ANSI no console do Windows ACRESCENTANDO o bit de terminal virtual ao modo atual (não o sobrescreve)."""
    global _COR
    if os.name != "nt":
        return
    try:
        import ctypes

        k = ctypes.windll.kernel32
        k.GetStdHandle.restype = ctypes.c_void_p
        h = k.GetStdHandle(-11)
        modo = ctypes.c_uint32()
        if not k.GetConsoleMode(ctypes.c_void_p(h), ctypes.byref(modo)) or not k.SetConsoleMode(ctypes.c_void_p(h), modo.value | _VT):
            _COR = False
    except Exception:
        _COR = False


def c(txt: str, cor: str) -> str:
    cores = {"verde": "32", "vermelho": "31", "amarelo": "33", "azul": "36", "negrito": "1"}
    return f"\033[{cores[cor]}m{txt}\033[0m" if _COR else txt


def escolher_opcao() -> str:
    print(c("\nO que você deseja processar/cruzar?", "negrito"))
    print("   [1] Crédito\n   [2] Débito\n   [3] Pix\n   [4] Todas as opções")
    while True:
        r = input("\nDigite o número da opção: ").strip()
        if r in OPCOES:
            return OPCOES[r]
        print(c("Opção inválida. Digite 1, 2, 3 ou 4.", "vermelho"))


def _mostrar_aviso(a: servico.Aviso) -> None:
    if not a.ok:
        print(c(f"  [X] {a.texto}", "vermelho"))
        if a.detalhe:
            print(c("      " + a.detalhe, "amarelo"))
        return
    print(c(f"  [OK] {a.texto}", "verde"))
    if a.substituiu:
        print(c(f"      Substituiu o arquivo anterior: {os.path.basename(a.substituiu)}", "amarelo"))


def coletar(caminhos_iniciais: list[str], direto: bool = False) -> Slots:
    """Recebe e classifica os arquivos com servico.Sessao (a mesma regra da janela) e pergunta o que faltar."""
    sess = servico.Sessao()

    def receber(caminhos: list[str]) -> None:
        for p in caminhos:
            _mostrar_aviso(sess.adicionar(p))

    def painel() -> None:
        print()
        for k in ("varejo", "safra"):
            v = getattr(sess, k)
            val = os.path.basename(v) if v else "aguardando..."
            print(f" [{'X' if v else ' '}] {servico.NOMES_TIPO[k]}: {val}")
        val_ext = ", ".join(os.path.basename(x) for x in sess.extratos) if sess.extratos else "aguardando..."
        print(f"   [{'X' if sess.extratos else ' '}] {servico.NOMES_TIPO['extratos']}: {val_ext}")

    def faltam() -> list[str]:
        arqs = sess.arquivos()
        return [servico.NOMES_TIPO[k] for k in ("varejo", "safra", "extratos") if not arqs[k]]

    receber(caminhos_iniciais)
    if direto and not faltam():
        return sess.arquivos()
    if direto:  # sem perguntar nada: faltou arquivo -> erro (nunca laço)
        raise EntradaIncompleta("Faltam arquivos para processar: " + "; ".join(faltam()) + ".")
    while True:
        painel()
        pronto = sess.pronto
        if pronto:
            msg = "\nPressione ENTER para PROCESSAR (ou arraste mais um extrato / digite R para recomeçar): "
        else:
            msg = "\nARRASTE os arquivos para esta janela e pressione ENTER: "
        try:
            r = input(msg)
        except EOFError:
            if pronto:  # entrada encerrada com tudo carregado: processa
                return sess.arquivos()
            raise EntradaIncompleta("Faltam arquivos para processar: " + "; ".join(faltam()) + ". A entrada foi encerrada sem recebê-los.") from None
        if not r.strip():
            if pronto:
                return sess.arquivos()
            print(c("  Ainda faltam arquivos.", "amarelo"))
            continue
        if r.strip().lower() == "r":
            sess.limpar()
            continue
        receber(separar_caminhos(r))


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
        est = brl(s["estorno"])  # balde próprio, sempre visível: não é confirmado nem falha
        print(f"  Estornos / ajustes (negativo): {c(est, 'amarelo') if s['estorno'] else est:>16}   (fora de confirmado e de não localizado)")
        if s["zerado"]:
            print(f"  Recebimento ZERADO (bruto)   : {c(brl(s['zerado']), 'amarelo'):>16}")
        if s["banco_extra"]:
            print(f"  Banco sem registro na operad.: {c(brl(s['banco_extra']), 'amarelo'):>16}   ({s['lanc_extra']} lançamentos)")
        for a in rc.alertas:
            print(c(f"  ! {a}", "amarelo"))
    gerais = [a for a in res.alertas if not a.startswith("Configuração:")]  # avisos de config já foram mostrados na abertura
    if gerais:
        print(c("\n ALERTAS GERAIS", "negrito"))
        for a in gerais:
            print(c(f"  ! {a}", "amarelo"))


def _log_console(m: str) -> None:
    if m not in ("Lendo arquivos...", "Concluído."):
        print("  " + m)


def processar(opcao: str, arqs: dict, cfg: dict, saida: str) -> str:
    print(c("\nLendo arquivos...", "azul"))
    out = servico.processar(opcao, arqs, cfg, saida, log=_log_console)
    resumo_console(out.res, out.stats)
    if out.linhas_ignoradas:
        print(c(f"\n LINHAS ILEGÍVEIS IGNORADAS: {len(out.linhas_ignoradas)} (não entram na conciliação)", "negrito"))
        for i in out.linhas_ignoradas[:10]:
            print(c(f"  ! {i}", "amarelo"))
        if len(out.linhas_ignoradas) > 10:
            print(c(f"  ... e mais {len(out.linhas_ignoradas) - 10} (lista completa na aba 'Qualidade dos dados')", "amarelo"))
    print(c(f"\nRelatório completo: {out.relatorio}", "verde"))
    if out.pendencias:
        print(c(f"Pendências (onde está o furo): {out.pendencias}", "amarelo"))
        print(f"  {out.pend_dias} dia(s) de venda com pendência, {out.pend_furos} venda(s) não localizada(s) no banco, "
              f"{out.pend_creditos} crédito(s) no banco sem venda.")
    elif out.pend_sem_nada:
        print(c("Período com mais de um dia e nenhuma pendência: nada a exportar.", "verde"))
    return out.relatorio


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
    ap.add_argument("--sem-instalar", action="store_true", help="(sem efeito: o console nunca se instala)")
    a = ap.parse_args(argv)
    if a.versao:
        print(__version__)
        return 0
    inst = {"acao": "ignorada", "msgs": []}  # só a janela (conciliador.exe) se auto-instala
    try:
        cfg = config.carregar(a.config, obrigatorio=bool(a.config))
    except config.ConfigInvalida as e:
        print(c(f"Erro: {e}", "vermelho"))
        return 2
    print(c(f"\n=== CONCILIADOR DE VENDAS v{__version__} ===", "negrito"))
    print("Varejo Fácil  x  Operadora (Safra)  x  Extrato bancário")
    for m in inst["msgs"]:
        print(c(m, "amarelo" if inst["acao"] == "erro" else "verde"))
    if inst["acao"] == "primeira":
        print("Nas próximas vezes, abra o programa pelo atalho 'Conciliador' da Área de Trabalho.")
    for aviso in cfg.avisos:
        print(c(f"  ! Configuração: {aviso}", "amarelo"))
    interativo = not a.sem_pausa
    try:
        saida = servico.pasta_saida(a.saida)
    except servico.SaidaInvalida as e:
        print(c(f"Erro: {e}", "vermelho"))
        return 2
    try:
        while True:
            opcao = a.opcao or escolher_opcao()
            try:
                arqs = coletar(a.arquivos, direto=a.sem_pausa)
            except EntradaIncompleta as e:
                print(c(f"\n{e}", "vermelho"))
                return 2
            try:
                processar(opcao, arqs, cfg, saida)
            except Exception as e:  # erro de arquivo/layout: mostra e permite tentar de novo
                texto = str(e) if isinstance(e, ValueError) else f"Erro inesperado ({type(e).__name__}: {e})"
                print(c(f"\nNão foi possível processar: {texto}", "vermelho"))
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
