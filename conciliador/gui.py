"""Janela do Conciliador (tkinter + tkinterdnd2), com a identidade visual da Alchymist Group."""
from __future__ import annotations

import argparse
import os
import queue
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import filedialog, ttk

from . import __version__, config, instalador, servico
from .estilo import BRANCO, CREME, LINHA, MUDO, NAVY, OURO, TINTA, VINHO, asset
from .util import brl

try:  # arrastar e soltar do Explorer; sem a biblioteca a janela continua funcionando com "Selecionar arquivo…"
    from tkinterdnd2 import DND_FILES, TkinterDnD

    _Base, DND = TkinterDnD.Tk, True
except Exception:  # pragma: no cover
    _Base, DND = tk.Tk, False

SERIF, MONO, CORPO = "Georgia", "Consolas", "Segoe UI"
FUNDO_ESC = "#EAE3D6"
TONS = {"info": ("#DCE6F5", NAVY), "ok": ("#DCE6F5", NAVY), "erro": ("#F5D7DC", "#8E1F30"), "aviso": ("#F7EBCF", "#7A5314")}
OPCOES = [("credito", "Crédito"), ("debito", "Débito"), ("pix", "Pix"), ("todas", "Todas")]
CARTOES = [("varejo", "Relatório de Vendas", "Varejo Fácil (.xls / .xlsx)"), ("safra", "Recebimento de Cartões", "Safra (.csv)"),
           ("extratos", "Extrato bancário", "PDF, OFX ou CSV · pode ser mais de um")]


class Botao(tk.Label):
    """Botão plano com cores da marca (o botão nativo do Windows não aceita cor)."""

    def __init__(self, master, texto, comando, cor=NAVY, cor_texto=BRANCO, hover="#2B4C85", fonte=None, padx=18, pady=8):
        super().__init__(master, text=texto, bg=cor, fg=cor_texto, font=fonte or (MONO, 10, "bold"), padx=padx, pady=pady, cursor="hand2")
        self.cor, self.cor_texto, self.hover, self.comando, self.ativo = cor, cor_texto, hover, comando, True
        self.bind("<Enter>", lambda e: self.ativo and self.config(bg=self.hover))
        self.bind("<Leave>", lambda e: self.config(bg=self.cor if self.ativo else "#B9B3A8"))
        self.bind("<Button-1>", lambda e: self.ativo and self.comando())

    def estilo(self, cor, cor_texto, hover=None):
        self.cor, self.cor_texto = cor, cor_texto
        self.hover = hover or self.hover
        self.config(bg=cor if self.ativo else "#B9B3A8", fg=cor_texto)

    def definir_ativo(self, ativo: bool):
        self.ativo = ativo
        self.config(bg=self.cor if ativo else "#B9B3A8", cursor="hand2" if ativo else "arrow")


class App(_Base):
    def __init__(self, cfg: dict, inst: dict | None = None, arquivos_iniciais: list[str] | None = None, opcao: str = "todas"):
        super().__init__()
        self.cfg = cfg
        self.sess = servico.Sessao()
        self.opcao = opcao
        self.pasta_saida = servico.pasta_saida()
        self.saida: servico.Saida | None = None
        self._rodando = False
        self.fila: queue.Queue = queue.Queue()
        self.title("Conciliador de Vendas · Alchymist Group")
        self.configure(bg=CREME)
        self.minsize(900, 660)
        w, h = 1000, 720
        self.geometry(f"{w}x{h}+{max((self.winfo_screenwidth() - w) // 2, 0)}+{max((self.winfo_screenheight() - h) // 3, 0)}")
        ico = asset("icone.ico")
        if ico and os.name == "nt":
            try:
                self.iconbitmap(ico)
            except tk.TclError:
                pass
        self._imagens = []
        self._estilo_ttk()
        self._cabecalho()
        self.aviso_lbl = tk.Label(self, text="", bg=CREME, fg=NAVY, font=(CORPO, 10), anchor="w", justify="left", wraplength=940, padx=28)
        self.aviso_lbl.pack(fill="x")
        self.corpo = tk.Frame(self, bg=CREME)
        self.corpo.pack(fill="both", expand=True, padx=28, pady=(6, 0))
        self.pag_entrada = tk.Frame(self.corpo, bg=CREME)
        self.pag_resultado = tk.Frame(self.corpo, bg=CREME)
        self._montar_entrada()
        self._rodape()
        self.pag_entrada.pack(fill="both", expand=True)
        self.inst = inst or {}
        if DND:
            self._dnd_recursivo(self)
        else:
            self.aviso("Arrastar e soltar indisponível nesta instalação: use o botão \"Selecionar arquivo…\".", "aviso")
        for m in (inst or {}).get("msgs", []):
            self.aviso(m, "erro" if inst.get("acao") == "erro" else "info")
        if arquivos_iniciais:
            self.ao_soltar(arquivos_iniciais)

    # ------------------------------------------------------------------ construção
    def _estilo_ttk(self):
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("Conc.Horizontal.TProgressbar", troughcolor=FUNDO_ESC, background=OURO, bordercolor=FUNDO_ESC, lightcolor=OURO, darkcolor=OURO)
        st.configure("Conc.Vertical.TScrollbar", troughcolor=CREME, background=LINHA, bordercolor=CREME, arrowcolor=MUDO)

    def _cabecalho(self):
        topo = tk.Frame(self, bg=BRANCO)
        topo.pack(fill="x")
        logo = asset("logo.png")
        if logo:
            try:
                img = tk.PhotoImage(file=logo).subsample(5, 5)
                self._imagens.append(img)
                tk.Label(topo, image=img, bg=BRANCO).pack(side="left", padx=(24, 14), pady=10)
            except tk.TclError:
                pass
        txt = tk.Frame(topo, bg=BRANCO)
        txt.pack(side="left", pady=10)
        tk.Label(txt, text="ALCHYMIST GROUP", bg=BRANCO, fg=NAVY, font=(SERIF, 20, "bold")).pack(anchor="w")
        tk.Label(txt, text="CONCILIAÇÃO DE VENDAS  ·  VAREJO FÁCIL × OPERADORA × BANCO", bg=BRANCO, fg=OURO, font=(MONO, 9, "bold")).pack(anchor="w")
        tk.Frame(self, bg=OURO, height=3).pack(fill="x")

    def _secao(self, pai, numero, texto):
        f = tk.Frame(pai, bg=CREME)
        f.pack(fill="x", pady=(14, 6))
        tk.Label(f, text=f"{numero}  ·  {texto.upper()}", bg=CREME, fg=NAVY, font=(MONO, 10, "bold")).pack(anchor="w")
        tk.Frame(f, bg=NAVY, height=2).pack(fill="x", pady=(3, 0))

    def _montar_entrada(self):
        pai = self.pag_entrada
        self._secao(pai, "1", "O que deseja conciliar?")
        linha = tk.Frame(pai, bg=CREME)
        linha.pack(fill="x")
        self.chips = {}
        for chave, rotulo in OPCOES:
            b = Botao(linha, rotulo, lambda k=chave: self.escolher(k), fonte=(CORPO, 11, "bold"), padx=26, pady=9)
            b.pack(side="left", padx=(0, 8))
            self.chips[chave] = b
        self._secao(pai, "2", "Arraste os arquivos para esta janela")
        grade = tk.Frame(pai, bg=CREME)
        grade.pack(fill="x")
        self.cartoes = {}
        for i, (chave, titulo, dica) in enumerate(CARTOES):
            grade.grid_columnconfigure(i, weight=1, uniform="cartao")
            card = tk.Frame(grade, bg=BRANCO, highlightbackground=LINHA, highlightthickness=1)
            card.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            topo = tk.Frame(card, bg=OURO, height=3)
            topo.pack(fill="x")
            tk.Label(card, text=titulo, bg=BRANCO, fg=NAVY, font=(SERIF, 12, "bold"), anchor="w").pack(fill="x", padx=14, pady=(10, 0))
            tk.Label(card, text=dica, bg=BRANCO, fg=MUDO, font=(CORPO, 9), anchor="w").pack(fill="x", padx=14)
            botoes = tk.Frame(card, bg=BRANCO)
            botoes.pack(side="bottom", fill="x", padx=14, pady=(0, 12))
            Botao(botoes, "Selecionar…", lambda k=chave: self.selecionar(k), cor=CREME, cor_texto=NAVY, hover=FUNDO_ESC,
                  fonte=(CORPO, 9, "bold"), padx=12, pady=5).pack(side="left")
            Botao(botoes, "Remover", lambda k=chave: self.remover(k), cor=BRANCO, cor_texto=VINHO, hover=CREME,
                  fonte=(CORPO, 9), padx=10, pady=5).pack(side="left", padx=(6, 0))
            status = tk.Label(card, text="Aguardando arquivo…", bg=BRANCO, fg=MUDO, font=(CORPO, 10), anchor="nw", justify="left", wraplength=250)
            status.pack(fill="both", expand=True, padx=14, pady=(8, 4))
            self.cartoes[chave] = {"frame": card, "topo": topo, "status": status}
        grade.grid_rowconfigure(0, minsize=176)
        self._secao(pai, "3", "Conciliar")
        acao = tk.Frame(pai, bg=CREME)
        acao.pack(fill="x")
        self.btn_proc = Botao(acao, "PROCESSAR CONCILIAÇÃO", self.processar, fonte=(MONO, 12, "bold"), padx=34, pady=12)
        self.btn_proc.pack(side="left")
        info = tk.Frame(acao, bg=CREME)
        info.pack(side="left", padx=18, fill="x", expand=True)
        self.status_lbl = tk.Label(info, text="", bg=CREME, fg=MUDO, font=(CORPO, 10), anchor="w", justify="left", wraplength=560)
        self.status_lbl.pack(fill="x")
        self.progresso = ttk.Progressbar(info, mode="indeterminate", style="Conc.Horizontal.TProgressbar", length=420)
        self.escolher(self.opcao)
        self.atualizar()

    def _rodape(self):
        rod = tk.Frame(self, bg=CREME)
        rod.pack(fill="x", side="bottom", padx=28, pady=(0, 10))
        tk.Frame(rod, bg=OURO, height=1).pack(fill="x", pady=(0, 6))
        tk.Label(rod, text=f"Conciliador v{__version__}  ·  Resultados em {self.pasta_saida}", bg=CREME, fg=MUDO, font=(MONO, 8), anchor="w").pack(side="left")
        tk.Label(rod, text="Alchymist Group · Confidencial", bg=CREME, fg=MUDO, font=(MONO, 8)).pack(side="right")

    def _dnd_recursivo(self, w):
        """Registra a janela e todos os widgets como alvo de soltar arquivos (o tkdnd só repassa ao pai se ele estiver registrado)."""
        try:
            w.drop_target_register(DND_FILES)
            w.dnd_bind("<<Drop>>", lambda e: self.ao_soltar(self.tk.splitlist(e.data)))
        except Exception:  # noqa: BLE001 — widget que não aceita alvo de soltar
            return
        for f in w.winfo_children():
            self._dnd_recursivo(f)

    # ------------------------------------------------------------------ estado da tela
    def aviso(self, texto: str, nivel: str = "info"):
        bg, fg = TONS[nivel]
        self.aviso_lbl.config(text=("  " + texto) if texto else "", bg=bg if texto else CREME, fg=fg, pady=6 if texto else 0)

    def status(self, texto: str):
        self.status_lbl.config(text=texto)

    def escolher(self, chave: str):
        self.opcao = chave
        for k, b in self.chips.items():
            if k == chave:
                b.estilo(NAVY, BRANCO, "#2B4C85")
            else:
                b.estilo(BRANCO, NAVY, CREME)
            b.config(highlightbackground=LINHA, highlightthickness=1)

    def atualizar(self):
        for chave, _, _ in CARTOES:
            alvo = self.cartoes[chave]
            if chave == "extratos":
                arqs = self.sess.extratos
                texto = "\n".join(f"✓ {os.path.basename(p)}\n   {self.sess.resumos.get(p, '')}" for p in arqs) if arqs else "Aguardando arquivo…"
                ok = bool(arqs)
            else:
                p = getattr(self.sess, chave)
                texto = f"✓ {os.path.basename(p)}\n{self.sess.resumos.get(p, '')}" if p else "Aguardando arquivo…"
                ok = bool(p)
            alvo["status"].config(text=texto, fg=NAVY if ok else MUDO)
            alvo["topo"].config(bg=NAVY if ok else OURO)
        self.btn_proc.definir_ativo(self.sess.pronto and not self._rodando)

    # ------------------------------------------------------------------ arquivos
    def ao_soltar(self, caminhos):
        self.config(cursor="watch")
        self.update_idletasks()
        erros, oks = [], 0
        for p in caminhos:
            if os.path.isdir(p):
                continue
            a = self.sess.adicionar(p)
            if a.ok:
                oks += 1
            else:
                erros.append(f"{a.texto}. {a.detalhe}".strip())
        self.config(cursor="")
        self.atualizar()
        if erros:
            self.aviso("  |  ".join(erros), "erro")
        elif oks:
            self.aviso("", "info")
            if self.sess.pronto:
                self.status("Tudo carregado. Clique em PROCESSAR CONCILIAÇÃO.")
            else:
                faltam = [n for k, n, _ in CARTOES if not (self.sess.extratos if k == "extratos" else getattr(self.sess, k))]
                self.status("Faltam: " + ", ".join(faltam))

    def selecionar(self, chave: str):
        caminhos = filedialog.askopenfilenames(title="Selecionar arquivo", filetypes=[("Arquivos aceitos", "*.xls *.xlsx *.csv *.pdf *.ofx *.txt"), ("Todos", "*.*")])
        if caminhos:
            self.ao_soltar(list(caminhos))

    def remover(self, chave: str):
        self.sess.remover(chave)
        self.atualizar()
        self.aviso("", "info")

    # ------------------------------------------------------------------ processamento
    def processar(self):
        if not self.sess.pronto or self._rodando:
            return
        self._rodando = True
        self.btn_proc.definir_ativo(False)
        self.aviso("", "info")
        self.progresso.pack(fill="x", pady=(6, 0))
        self.progresso.start(12)
        self.status("Processando…")
        arqs, opcao = self.sess.arquivos(), self.opcao

        def trabalho():
            try:
                self.fila.put(("ok", servico.processar(opcao, arqs, self.cfg, self.pasta_saida, log=lambda m: self.fila.put(("log", m)))))
            except Exception as e:  # noqa: BLE001 — qualquer falha vira mensagem na tela
                self.fila.put(("erro", f"{e}", traceback.format_exc()))

        threading.Thread(target=trabalho, daemon=True).start()
        self.after(100, self._verificar)

    def _verificar(self):
        try:
            while True:
                msg = self.fila.get_nowait()
                if msg[0] == "log":
                    self.status(msg[1])
                else:
                    self._terminou(msg)
                    return
        except queue.Empty:
            pass
        self.after(100, self._verificar)

    def _terminou(self, msg):
        self.progresso.stop()
        self.progresso.pack_forget()
        self._rodando = False
        if msg[0] == "erro":
            self._registrar_erro(msg[2])
            self.status("")
            self.atualizar()
            self.aviso(f"Não foi possível processar: {msg[1]}", "erro")
            return
        self.saida = msg[1]
        self._montar_resultado(self.saida)
        self.pag_entrada.pack_forget()
        self.pag_resultado.pack(fill="both", expand=True)
        self.atualizar()

    def _registrar_erro(self, texto: str):
        try:
            with open(os.path.join(config.pasta_app(), "erro.log"), "a", encoding="utf-8") as f:
                f.write(f"\n--- {time.strftime('%d/%m/%Y %H:%M:%S')} v{__version__}\n{texto}")
        except OSError:
            pass

    def report_callback_exception(self, exc, val, tb):  # erros inesperados da interface: registra e mostra, sem fechar o programa
        self._registrar_erro("".join(traceback.format_exception(exc, val, tb)))
        self.aviso(f"Erro inesperado: {val}. Detalhes em erro.log.", "erro")

    # ------------------------------------------------------------------ resultado
    def _montar_resultado(self, s: servico.Saida):
        for w in self.pag_resultado.winfo_children():
            w.destroy()
        pai = self.pag_resultado
        tk.Label(pai, text=s.titulo, bg=CREME, fg=NAVY, font=(SERIF, 16, "bold"), anchor="w", justify="left", wraplength=930).pack(fill="x", pady=(14, 10))
        t = s.totais
        cartoes = [("Esperado pelo Safra", brl(t["esp"]), f"{t['lotes']} lotes de pagamento", NAVY),
                   ("Confirmado no banco", brl(t["ok"]), f"{t['lotes_ok']} de {t['lotes']} lotes conferem", NAVY),
                   ("Não localizado", brl(t["nl"]), "esperado e sem crédito no banco", VINHO),
                   ("A verificar", brl(t["ver"]), "sem extrato ou fora do período", OURO)]
        grade = tk.Frame(pai, bg=CREME)
        grade.pack(fill="x")
        for i, (rot, val, leg, cor) in enumerate(cartoes):
            grade.grid_columnconfigure(i, weight=1, uniform="kpi")
            c = tk.Frame(grade, bg=BRANCO, highlightbackground=LINHA, highlightthickness=1)
            c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 8, 0))
            tk.Frame(c, bg=cor, height=3).pack(fill="x")
            tk.Label(c, text=rot.upper(), bg=BRANCO, fg=MUDO, font=(MONO, 8, "bold"), anchor="w").pack(fill="x", padx=12, pady=(8, 0))
            tk.Label(c, text=val, bg=BRANCO, fg=cor, font=(SERIF, 18, "bold"), anchor="w").pack(fill="x", padx=12)
            tk.Label(c, text=leg, bg=BRANCO, fg=MUDO, font=(CORPO, 9), anchor="w").pack(fill="x", padx=12, pady=(0, 10))
        tk.Label(pai, text="EM RESUMO", bg=CREME, fg=NAVY, font=(MONO, 10, "bold"), anchor="w").pack(fill="x", pady=(14, 2))
        tk.Frame(pai, bg=NAVY, height=2).pack(fill="x")
        caixa = tk.Frame(pai, bg=CREME)
        caixa.pack(fill="both", expand=True, pady=(4, 6))
        sb = ttk.Scrollbar(caixa, orient="vertical", style="Conc.Vertical.TScrollbar")
        txt = tk.Text(caixa, height=7, wrap="word", bg=CREME, fg=TINTA, relief="flat", font=(CORPO, 10), padx=2, pady=4, yscrollcommand=sb.set, borderwidth=0, highlightthickness=0)
        sb.config(command=txt.yview)
        sb.pack(side="right", fill="y")
        txt.pack(side="left", fill="both", expand=True)
        linhas = list(s.alertas) or ["Sem alertas."]
        if s.pendencias:
            linhas.append(f"Pendências: {s.pend_dias} dia(s) de venda com pendência, {s.pend_furos} venda(s) não localizada(s) no banco e "
                          f"{s.pend_creditos} crédito(s) no banco sem venda. Veja o arquivo de pendências.")
        elif s.pend_sem_nada:
            linhas.append("Período com mais de um dia e nenhuma pendência.")
        for ln in linhas:
            txt.insert("end", "•  " + ln + "\n")
        txt.config(state="disabled")
        barra = tk.Frame(pai, bg=CREME)
        barra.pack(fill="x", pady=(4, 8))
        Botao(barra, "ABRIR RELATÓRIO", lambda: self.abrir(s.relatorio)).pack(side="left")
        if s.pendencias:
            Botao(barra, "ABRIR PENDÊNCIAS", lambda: self.abrir(s.pendencias), cor=VINHO, hover="#8E1F30").pack(side="left", padx=(8, 0))
        pasta = Botao(barra, "ABRIR PASTA", lambda: self.abrir(os.path.dirname(s.relatorio)), cor=BRANCO, cor_texto=NAVY, hover=FUNDO_ESC)
        pasta.config(highlightbackground=NAVY, highlightthickness=1)
        pasta.pack(side="left", padx=(8, 0))
        Botao(barra, "NOVA CONCILIAÇÃO", self.nova, cor=OURO, hover="#A07533").pack(side="right")

    def abrir(self, caminho: str):
        try:
            os.startfile(caminho)  # type: ignore[attr-defined]  (Windows)
        except (AttributeError, OSError) as e:
            self.aviso(f"Não consegui abrir {caminho}: {e}", "erro")

    def nova(self):
        self.sess.limpar()
        self.saida = None
        self.pag_resultado.pack_forget()
        self.pag_entrada.pack(fill="both", expand=True)
        self.status("")
        self.aviso("", "info")
        self.atualizar()

    # ------------------------------------------------------------------ autoteste (CI)
    def autoteste(self, arquivos: list[str], log: str, captura: str | None) -> int:
        def reg(msg):
            with open(log, "a", encoding="utf-8") as f:
                f.write(msg + "\n")

        def tirar(nome):
            if not captura:
                return
            try:
                from PIL import ImageGrab

                self.update()
                self.lift()
                self.attributes("-topmost", True)
                self.update()
                x, y = self.winfo_rootx(), self.winfo_rooty()
                ImageGrab.grab(bbox=(x, y, x + self.winfo_width(), y + self.winfo_height())).save(f"{captura}_{nome}.png")
                reg(f"captura {nome}: ok")
            except Exception as e:  # noqa: BLE001 — a captura é só para conferência visual, não reprova o teste
                reg(f"captura {nome}: falhou ({e})")

        try:
            reg(f"versao={__version__} dnd={DND} pasta_saida={self.pasta_saida} instalacao={self.inst.get('acao')}")
            for m in self.inst.get("msgs", []):
                reg("instalador: " + m)
            self.update()
            self.ao_soltar(arquivos)
            reg(f"pronto={self.sess.pronto} extratos={len(self.sess.extratos)}")
            if not self.sess.pronto:
                reg("FALHA: arquivos não reconhecidos: " + self.aviso_lbl.cget("text"))
                return 1
            self.escolher("todas")
            tirar("entrada")
            self.processar()
            limite = time.time() + 180
            while self._rodando and time.time() < limite:
                self.update()
                time.sleep(0.05)
            self.update()
            if self.saida is None:
                reg("FALHA: processamento não concluiu: " + self.aviso_lbl.cget("text"))
                return 1
            reg(f"relatorio={self.saida.relatorio} existe={os.path.isfile(self.saida.relatorio)} pendencias={self.saida.pendencias}")
            tirar("resultado")
            if not os.path.isfile(self.saida.relatorio):
                return 1
            reg("AUTOTESTE OK")
            return 0
        except Exception:  # noqa: BLE001
            reg("FALHA: " + traceback.format_exc())
            return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="conciliador", description="Conciliador de Vendas (janela)")
    ap.add_argument("arquivos", nargs="*", help="arquivos já carregados ao abrir (também aceita soltar sobre o .exe)")
    ap.add_argument("--opcao", choices=["credito", "debito", "pix", "todas"], default="todas")
    ap.add_argument("--versao", action="store_true")
    ap.add_argument("--autoteste", metavar="ARQUIVO_LOG", help="(CI) processa os arquivos sem interação e grava o resultado no log")
    ap.add_argument("--captura", metavar="PREFIXO", help="(CI) com --autoteste: salva prints da janela")
    a = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if a.versao:
        if sys.stdout:
            print(__version__)
        return 0
    if os.name == "nt":  # texto nítido em telas com escala de 125%/150%
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:  # noqa: BLE001
            pass
    try:
        cfg = config.carregar()
    except Exception as e:  # noqa: BLE001
        cfg = config.carregar("/inexistente")
        print(f"config.json inválido: {e}", file=sys.stderr)
    inst = instalador.garantir(gui=True)
    app = App(cfg, inst, None if a.autoteste else a.arquivos, a.opcao)
    if a.autoteste:
        codigo = app.autoteste(a.arquivos, a.autoteste, a.captura)
        app.destroy()
        return codigo
    app.mainloop()
    return 0
