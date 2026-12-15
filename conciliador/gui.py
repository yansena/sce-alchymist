"""Janela do Conciliador (tkinter + tkinterdnd2), com a identidade visual da Alchymist Group."""
from __future__ import annotations

import argparse
import copy
import logging
import logging.handlers
import os
import queue
import re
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
TONS = {"info": ("#DCE6F5", NAVY), "erro": ("#F5D7DC", "#8E1F30"), "aviso": ("#F7EBCF", "#7A5314")}
OPCOES = [("credito", "Crédito"), ("debito", "Débito"), ("pix", "Pix"), ("todas", "Todas")]
CARTOES = [("varejo", "Relatório de Vendas", "Varejo Fácil (.xls / .xlsx)"), ("safra", "Recebimento de Cartões", "Safra (.csv)"),
           ("extratos", "Extrato bancário", "PDF, OFX ou CSV · pode ser mais de um")]


_RE_CAMINHO = re.compile(r"[A-Za-z]:[\\/][^\s'\"<>|*?]*")
_LOG_ERRO = None


def _sem_caminhos(texto: str) -> str:
    """Troca caminhos completos (pasta do usuário, arquivos dele) só pelo nome do arquivo: o log não precisa deles para diagnosticar."""
    casa = os.path.expanduser("~")
    if casa and casa != "~":
        texto = texto.replace(casa, "~")
    return _RE_CAMINHO.sub(lambda m: re.split(r"[\\/]", m.group(0).rstrip("\\/"))[-1] or "?", texto)


def registrar_erro(texto: str) -> None:
    """Grava em erro.log (rotativo: 1 MB x 3 arquivos) sem caminhos completos. Nunca levanta: log é só diagnóstico."""
    global _LOG_ERRO
    try:
        alvo = os.path.join(config.pasta_app(), "erro.log")
        if _LOG_ERRO is None or _LOG_ERRO.baseFilename != os.path.abspath(alvo):
            h = logging.handlers.RotatingFileHandler(alvo, maxBytes=1_000_000, backupCount=3, encoding="utf-8", delay=True)
            h.setFormatter(logging.Formatter("%(message)s"))
            _LOG_ERRO = h
        reg = logging.LogRecord("conciliador", logging.ERROR, "", 0, f"\n--- {time.strftime('%d/%m/%Y %H:%M:%S')} v{__version__}\n{_sem_caminhos(texto)}", None, None)
        _LOG_ERRO.acquire()
        try:
            _LOG_ERRO.emit(reg)
        finally:
            _LOG_ERRO.release()
    except Exception:  # noqa: BLE001
        pass


class Botao(tk.Label):
    """Botão plano com cores da marca (o botão nativo do Windows não aceita cor)."""

    def __init__(self, master, texto, comando, cor=NAVY, cor_texto=BRANCO, hover="#2B4C85", fonte=None, padx=18, pady=8):
        try:
            fundo = master.cget("bg")
        except tk.TclError:
            fundo = CREME
        # takefocus + anel de foco: o botão é alcançável por Tab e acionado por Enter/Espaço
        super().__init__(master, text=texto, bg=cor, fg=cor_texto, font=fonte or (MONO, 10, "bold"), padx=padx, pady=pady, cursor="hand2",
                         takefocus=1, highlightthickness=2, highlightbackground=fundo, highlightcolor=OURO)
        self.cor, self.cor_texto, self.hover, self.comando, self.ativo = cor, cor_texto, hover, comando, True
        self.bind("<Enter>", lambda e: self.ativo and self.config(bg=self.hover))
        self.bind("<Leave>", lambda e: self.config(bg=self.cor if self.ativo else "#B9B3A8"))
        self.bind("<Button-1>", lambda e: self.ativo and self.comando())
        self.bind("<Return>", self._acionar)
        self.bind("<space>", self._acionar)
        self.bind("<FocusIn>", lambda e: self.ativo and self.config(bg=self.hover))
        self.bind("<FocusOut>", lambda e: self.config(bg=self.cor if self.ativo else "#B9B3A8"))

    def _acionar(self, _evento=None):
        if self.ativo:
            self.comando()
        return "break"

    def estilo(self, cor, cor_texto, hover=None):
        self.cor, self.cor_texto = cor, cor_texto
        self.hover = hover or self.hover
        self.config(bg=cor if self.ativo else "#B9B3A8", fg=cor_texto)

    def definir_ativo(self, ativo: bool):
        self.ativo = ativo
        self.config(bg=self.cor if ativo else "#B9B3A8", cursor="hand2" if ativo else "arrow", takefocus=1 if ativo else 0)


class App(_Base):
    def __init__(self, cfg: dict, inst: dict | None = None, arquivos_iniciais: list[str] | None = None, opcao: str = "todas",
                 avisos_extra: list[str] | None = None):
        super().__init__()
        self.cfg = cfg
        self.sess = servico.Sessao()
        self.opcao = opcao
        self.pasta_saida = servico.pasta_saida()
        self.saida: servico.Saida | None = None
        self._rodando = False
        self._lendo = 0  # lotes de arquivos ainda na fila/em leitura (a Sessao não é thread-safe: um único leitor por vez)
        self._leituras: queue.Queue = queue.Queue()
        self._leitor: threading.Thread | None = None
        self._aviso_fixo, self._nivel_fixo = "", "info"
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
        self._definir_aviso_fixo(inst or {}, list(getattr(cfg, "avisos", []) or []), list(avisos_extra or []))
        self.after(100, self._verificar)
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
        self._botoes_edicao: list[Botao] = []  # botões que mexem nos arquivos carregados: travam durante leitura/processamento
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
            sel = Botao(botoes, "Selecionar…", self.selecionar, cor=CREME, cor_texto=NAVY, hover=FUNDO_ESC,
                        fonte=(CORPO, 9, "bold"), padx=12, pady=5)
            sel.pack(side="left")
            rem = Botao(botoes, "Remover todos" if chave == "extratos" else "Remover", lambda k=chave: self.remover(k), cor=BRANCO, cor_texto=VINHO, hover=CREME,
                        fonte=(CORPO, 9), padx=10, pady=5)
            rem.pack(side="left", padx=(6, 0))
            self._botoes_edicao += [sel, rem]
            status = tk.Label(card, text="Aguardando arquivo…", bg=BRANCO, fg=MUDO, font=(CORPO, 10), anchor="nw", justify="left", wraplength=250)
            status.pack(fill="both", expand=True, padx=14, pady=(8, 4))
            lista = None
            if chave == "extratos":
                lista = tk.Frame(card, bg=BRANCO)  # um botão "Remover <extrato>" por arquivo carregado (ver atualizar)
                lista.pack(side="bottom", fill="x", padx=14, pady=(0, 4))
            self.cartoes[chave] = {"frame": card, "topo": topo, "status": status, "lista": lista}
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
        self.rodape_lbl = tk.Label(rod, bg=CREME, fg=MUDO, font=(MONO, 8), anchor="w")
        self.rodape_lbl.pack(side="left")
        self.btn_pasta = Botao(rod, "Alterar pasta dos resultados…", self.escolher_pasta_saida, cor=CREME, cor_texto=NAVY, hover=FUNDO_ESC,
                               fonte=(CORPO, 8, "bold"), padx=8, pady=2)
        self.btn_pasta.pack(side="right")
        self._texto_rodape()

    def _texto_rodape(self):
        self.rodape_lbl.config(text=f"Conciliador v{__version__}  ·  Resultados em {self.pasta_saida}")

    def escolher_pasta_saida(self):
        if self._rodando:
            self.aviso("Aguarde o processamento terminar para alterar a pasta dos resultados.", "aviso")
            return
        pasta = filedialog.askdirectory(title="Escolher a pasta dos resultados", initialdir=self.pasta_saida, mustexist=False)
        if not pasta:
            return  # cancelou: mantém a pasta atual
        try:
            self.pasta_saida = servico.pasta_saida(os.path.normpath(pasta))
        except servico.SaidaInvalida as e:
            self.aviso(str(e), "erro")
            return
        self._texto_rodape()
        self._mostrar_aviso_fixo()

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

    def _definir_aviso_fixo(self, inst: dict, avisos_cfg: list[str], avisos_extra: list[str] | None = None):
        """Avisos que valem para a sessão inteira (instalação, config.json inválido, flags ignoradas): voltam sempre que o aviso é "limpo"."""
        partes, nivel = [], "info"
        for m in inst.get("msgs", []):
            partes.append(m)
            if inst.get("acao") == "erro":
                nivel = "erro"
        if avisos_cfg:
            nivel = "erro"
            partes.append("Problema no config.json (usei o padrão nos itens inválidos):")
            partes.extend(f"• {m}" for m in avisos_cfg[:5])
            if len(avisos_cfg) > 5:
                partes.append(f"• … e mais {len(avisos_cfg) - 5} aviso(s). Corrija o config.json e abra o programa de novo.")
        for m in avisos_extra or []:
            partes.append(m)
            nivel = "erro" if nivel == "erro" else "aviso"
        self._aviso_fixo, self._nivel_fixo = "\n".join(partes), nivel
        self._mostrar_aviso_fixo()

    def _mostrar_aviso_fixo(self):
        self.aviso(self._aviso_fixo, self._nivel_fixo)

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
            if chave == "extratos":
                self._lista_extratos(alvo["lista"], list(self.sess.extratos))
        self.btn_proc.definir_ativo(self.sess.pronto and not self._rodando and not self._lendo)
        livre = not (self._rodando or self._lendo)
        pasta = getattr(self, "btn_pasta", None)  # o rodapé é montado depois da entrada
        for b in self._botoes_edicao + ([pasta] if pasta else []) + [w for w in self.cartoes["extratos"]["lista"].winfo_children() if isinstance(w, Botao)]:
            b.definir_ativo(livre)
        nova = getattr(self, "_btn_nova", None)
        if nova is not None and nova.winfo_exists():
            nova.definir_ativo(livre)

    def _lista_extratos(self, quadro: tk.Frame, arqs: list[str]):
        atuais = getattr(quadro, "_arqs", None)
        if atuais == arqs:
            return
        quadro._arqs = list(arqs)  # type: ignore[attr-defined]
        for w in quadro.winfo_children():
            w.destroy()
        if len(arqs) < 2:
            return  # com um só extrato, o "Remover todos" já resolve
        for p in arqs:
            nome = os.path.basename(p)
            nome = nome if len(nome) <= 30 else nome[:27] + "…"
            Botao(quadro, f"✕ Remover {nome}", lambda c=p: self.remover_extrato(c), cor=BRANCO, cor_texto=VINHO, hover=CREME,
                  fonte=(CORPO, 8), padx=4, pady=1).pack(anchor="w")
        if DND:
            self._dnd_recursivo(quadro)

    # ------------------------------------------------------------------ arquivos
    def ao_soltar(self, caminhos):
        """Lê os arquivos numa thread de trabalho (planilhas grandes levam dezenas de segundos): a janela não congela."""
        caminhos = [p for p in caminhos if not os.path.isdir(p)]
        if not caminhos:
            return
        if self._rodando:
            self.aviso("Aguarde o processamento terminar antes de carregar novos arquivos.", "aviso")
            return
        if self.pag_resultado.winfo_ismapped():  # soltou arquivos na tela de resultado: volta à entrada sem perder o que já está carregado
            self._mostrar_entrada()
        self._lendo += 1
        self.config(cursor="watch")
        self.atualizar()
        self.aviso("", "info")
        self.status(f"Lendo {len(caminhos)} arquivo(s)… arquivos grandes podem demorar um pouco.")
        self.progresso.pack(fill="x", pady=(6, 0))
        self.progresso.start(12)
        self._leituras.put(caminhos)
        if self._leitor is None or not self._leitor.is_alive():
            self._leitor = threading.Thread(target=self._ler_lotes, daemon=True)
            self._leitor.start()

    def _ler_lotes(self):
        """Único leitor: serializa todo acesso de escrita à Sessao (que não é thread-safe), um lote por vez."""
        while True:
            caminhos = self._leituras.get()  # bloqueia; a thread é daemon e morre com a janela
            oks, erros, subs = 0, [], []
            try:
                for p in caminhos:
                    nome = os.path.basename(p)
                    self.fila.put(("log", f"Lendo {nome}…"))
                    try:
                        a = self.sess.adicionar(p)
                    except BaseException as e:  # noqa: BLE001 — um arquivo ruim não pode travar a fila nem a barra
                        registrar_erro(traceback.format_exc())
                        erros.append(f"Não consegui ler {nome}: {e or type(e).__name__}.")
                        continue
                    if a.ok:
                        oks += 1
                        if a.substituiu:
                            subs.append(f"{a.texto}. {a.detalhe}".strip())
                    else:
                        erros.append(f"{a.texto}. {a.detalhe}".strip())
            finally:
                self.fila.put(("leu", oks, erros, subs))

    def _leu(self, oks: int, erros: list[str], substituicoes: list[str] | None = None):
        self._lendo = max(self._lendo - 1, 0)
        if not self._lendo:
            self.config(cursor="")
            if not self._rodando:
                self.progresso.stop()
                self.progresso.pack_forget()
        self.atualizar()
        if erros:
            self.aviso("  |  ".join(erros), "erro")
            self.status("")
        elif oks:
            self._mostrar_aviso_fixo()
            if substituicoes:  # um novo Varejo/Safra tomou o lugar do anterior: o usuário precisa saber
                self.aviso("  |  ".join(substituicoes), "aviso")
            if self._lendo:
                return
            if self.sess.pronto:
                self.status("Tudo carregado. Clique em PROCESSAR CONCILIAÇÃO.")
            else:
                faltam = [n for k, n, _ in CARTOES if not (self.sess.extratos if k == "extratos" else getattr(self.sess, k))]
                self.status("Faltam: " + ", ".join(faltam))
        elif not self._lendo:
            self.status("")

    def selecionar(self):
        caminhos = filedialog.askopenfilenames(title="Selecionar arquivo", filetypes=[("Arquivos aceitos", "*.xls *.xlsx *.csv *.pdf *.ofx *.txt"), ("Todos", "*.*")])
        if caminhos:
            self.ao_soltar(list(caminhos))

    def _ocupado(self, acao: str = "remover") -> bool:
        """True (com aviso) enquanto há leitura ou processamento: a Sessao e o cache de leituras não suportam mudar no meio."""
        if self._rodando:
            self.aviso(f"Aguarde o processamento terminar para {acao}.", "aviso")
        elif self._lendo:
            self.aviso(f"Aguarde a leitura dos arquivos terminar para {acao}.", "aviso")
        return bool(self._rodando or self._lendo)

    def remover(self, chave: str):
        if self._ocupado():
            return
        self.sess.remover(chave)
        self.atualizar()
        self._mostrar_aviso_fixo()

    def remover_extrato(self, caminho: str):
        if self._ocupado():
            return
        self.sess.remover_extrato(caminho)
        self.atualizar()
        self._mostrar_aviso_fixo()

    # ------------------------------------------------------------------ processamento
    def processar(self):
        if not self.sess.pronto or self._rodando or self._lendo:
            return
        self._rodando = True
        self.atualizar()
        self.aviso("", "info")
        self.progresso.pack(fill="x", pady=(6, 0))
        self.progresso.start(12)
        self.status("Processando…")
        arqs, opcao = self.sess.arquivos(), self.opcao

        pasta = self.pasta_saida

        def trabalho():
            # SEMPRE entrega um desfecho na fila (finally), mesmo para BaseException: senão a barra ficaria presa para sempre
            msg = ("erro", "falha interna inesperada", "")
            try:
                msg = ("ok", servico.processar(opcao, arqs, self.cfg, pasta, log=lambda m: self.fila.put(("log", m))))
            except BaseException as e:  # noqa: BLE001 — qualquer falha vira mensagem na tela
                msg = ("erro", f"{e or type(e).__name__}", traceback.format_exc())
            finally:
                self.fila.put(msg)

        threading.Thread(target=trabalho, daemon=True).start()

    def _verificar(self):
        """Laço permanente (100 ms) que entrega à interface o que as threads de trabalho colocaram na fila."""
        try:
            while True:
                msg = self.fila.get_nowait()
                if msg[0] == "log":
                    self.status(msg[1])
                elif msg[0] == "leu":
                    self._leu(msg[1], msg[2], msg[3] if len(msg) > 3 else [])
                else:
                    self._terminou(msg)
        except queue.Empty:
            pass
        except Exception:  # noqa: BLE001 — erro ao tratar uma mensagem não pode matar o laço
            self.report_callback_exception(*sys.exc_info())
        self.after(100, self._verificar)

    def _terminou(self, msg):
        if not self._lendo:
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
        if DND:
            self._dnd_recursivo(self.pag_resultado)  # widgets criados depois do construtor também recebem arquivos soltos
        self.atualizar()

    def _registrar_erro(self, texto: str):
        registrar_erro(texto)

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
                   ("Não localizado", brl(t["nl"]), "sem crédito no banco", VINHO),
                   ("A verificar", brl(t["ver"]), "sem extrato ou fora do prazo", OURO),
                   ("Estornos / ajustes", brl(t.get("est", 0.0)), "fora de confirmado e falha", MUDO)]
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
        self._btn_nova = Botao(barra, "NOVA CONCILIAÇÃO", self.nova, cor=OURO, hover="#A07533")
        self._btn_nova.pack(side="right")

    def abrir(self, caminho: str):
        try:
            os.startfile(caminho)  # type: ignore[attr-defined]  (Windows)
        except (AttributeError, OSError) as e:
            self.aviso(f"Não consegui abrir {caminho}: {e}", "erro")

    def nova(self):
        if self._ocupado("iniciar uma nova conciliação"):
            return
        self.sess.limpar()
        self.saida = None
        self._mostrar_entrada()
        self.status("")
        self._mostrar_aviso_fixo()
        self.atualizar()

    def _mostrar_entrada(self):
        self.pag_resultado.pack_forget()
        self.pag_entrada.pack(fill="both", expand=True)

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
            limite_leitura = time.time() + 180
            while self._lendo and time.time() < limite_leitura:
                self.update()
                time.sleep(0.05)
            self.update()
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
    extras: list[str] = []
    if (a.autoteste or a.captura) and os.environ.get("CONCILIADOR_CI") != "1":
        # as flags gravam em caminho arbitrário: só valem no ambiente de CI (ID-006)
        motivo = "--autoteste/--captura são de diagnóstico (CI) e foram ignoradas."
        if sys.stderr:
            print(motivo, file=sys.stderr)
        registrar_erro(motivo)
        extras.append(motivo)
        a.autoteste = a.captura = None
    try:
        cfg = config.carregar()
    except Exception as e:  # noqa: BLE001 — a janela abre mesmo assim, com o padrão, e MOSTRA o problema
        cfg = config.Config(copy.deepcopy(config.PADRAO), avisos=[f"config.json inválido ({e}); usei as configurações padrão."])
    inst = instalador.garantir(gui=True)
    app = App(cfg, inst, None if a.autoteste else a.arquivos, a.opcao, avisos_extra=extras)
    if a.autoteste:
        codigo = app.autoteste(a.arquivos, a.autoteste, a.captura)
        app.destroy()
        return codigo
    app.mainloop()
    return 0
