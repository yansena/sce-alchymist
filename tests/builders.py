"""Construtores de objetos de domínio para testes de caracterização (sem passar por arquivos)."""
import datetime as dt

from conciliador import engine as E
from conciliador.config import carregar
from conciliador.models import Extrato, Lancamento, LinhaVF, Transacao

CFG = carregar("/inexistente")


def d(dia, mes=10):
    return dt.date(2026, mes, dia)


def cfg(**kw):
    c = carregar("/inexistente")
    c.update(kw)
    return c


def tx(venda, pagto, bruto, liq, nsu="1", categoria="debito", taxa=0.0, conta="6000023184", produto="Visa", modalidade="Débito"):
    return Transacao(1, d(venda), d(pagto), nsu, produto, modalidade, categoria, bruto, taxa, liq, conta)


def lanc(dia, valor, desc="Cred Liquid Cart Debito"):
    return Lancamento(d(dia), "", desc, valor, None, "ext.csv")


def vf(dia, total, codigo="004", formato="VISA DEBITO"):
    return LinhaVF(d(dia), codigo, formato, total, 1.0)


def extrato(lancs, conta="", inicio=None, fim=None):
    return Extrato("ext.csv", "", conta, inicio, fim, lancs, "CSV/XLSX")


def grupo(dia, esperado, categoria="debito", conta="6000023184"):
    return E.Grupo(categoria, d(dia), "Visa", "Débito", [tx(dia, dia, esperado, esperado)], esperado, {conta})
