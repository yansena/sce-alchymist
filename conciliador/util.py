from __future__ import annotations

import datetime as dt
import math
import re
import unicodedata


def sem_acentos(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(s)) if unicodedata.category(c) != "Mn")


def norm(s) -> str:
    """minúsculas, sem acentos, só letras/números (para comparar cabeçalhos)."""
    return re.sub(r"[^a-z0-9]", "", sem_acentos(s or "").lower())


def centavos(v: float) -> int:
    """Valor em reais -> centavos inteiros. ÚNICO ponto de arredondamento monetário: toda comparação com tolerância
    e todo total gravado passam por aqui (evita 0,05000000000001 > 0,05 e 89.55000000000001 nos relatórios)."""
    return int(round(float(v) * 100))


def reais(c: int) -> float:
    return c / 100


def soma_reais(valores) -> float:
    """Soma em centavos inteiros (sem acumular erro de ponto flutuante) devolvida em reais."""
    return reais(sum(centavos(v) for v in valores))


def parse_valor(v, ponto_decimal: bool = False) -> float | None:
    """Converte '1.260,93', 'R$ 12,5', '-R$ 3,00', '(12,00)', '1,234.56', 1260.93 em float. None se vazio.

    Levanta ValueError se houver texto mas não for um número legível ('abc', '.', '1.2.3').
    Regras (um só lugar decide, usado por Safra, Varejo, extratos CSV/XLSX/PDF e OFX):
    - vírgula E ponto: o ÚLTIMO separador é o decimal ('1.234,56' pt-BR; '1,234.56' formato US);
    - só ponto: grupos de exatamente 3 dígitos depois do ponto ('1.260', 'R$ 1.234', '1.234.567') são MILHAR; senão decimal ('12.5');
    - só vírgula: uma vírgula é decimal ('10,5'); várias só valem como milhar ('1,234,567');
    - ponto_decimal=True (OFX, que é sempre ponto decimal): '1.260' é 1,26 e a vírgula só é decimal se não houver ponto.
    """
    if v is None:
        return None
    if isinstance(v, bool):
        raise ValueError(f"valor inválido: {v!r}")
    if isinstance(v, (int, float)):
        x = float(v)
        if not math.isfinite(x):
            raise ValueError(f"valor inválido: {v!r}")
        return x
    bruto = str(v).strip()
    if not bruto:
        return None
    neg = bruto.startswith("-") or bruto.endswith("-") or (bruto.startswith("(") and bruto.endswith(")")) or bool(re.match(r"^R\$\s*-", bruto))
    if not re.fullmatch(r"[\s\d,.\-+()]*", re.sub(r"R\$", "", bruto, flags=re.I)):  # letras/notação científica ('1e3') nunca são descartadas em silêncio
        raise ValueError(f"valor ilegível: {bruto!r}")
    s = re.sub(r"[^\d,.]", "", bruto)
    if not any(c.isdigit() for c in s):
        raise ValueError(f"valor ilegível: {bruto!r}")
    try:
        x = float(_normalizar_numero(s, ponto_decimal))
    except ValueError:
        raise ValueError(f"valor ilegível: {bruto!r}") from None
    return -x if neg else x


def _normalizar_numero(s: str, ponto_decimal: bool) -> str:
    n_v, n_p = s.count(","), s.count(".")
    if n_v and n_p:
        dec = "," if s.rfind(",") > s.rfind(".") else "."
        mil = "." if dec == "," else ","
        inteira, _, frac = s.rpartition(dec)
        if mil in frac or not frac.isdigit() or not _grupos_de_milhar(inteira, mil):
            raise ValueError(s)
        return inteira.replace(mil, "") + "." + frac
    if n_v:
        if n_v == 1:
            inteira, frac = s.split(",")
            if not frac.isdigit() or (inteira and not inteira.isdigit()):
                raise ValueError(s)
            return (inteira or "0") + "." + frac
        if not _grupos_de_milhar(s, ","):
            raise ValueError(s)
        return s.replace(",", "")
    if n_p:
        if n_p == 1:
            inteira, frac = s.split(".")
            if not frac.isdigit() or (inteira and not inteira.isdigit()):
                raise ValueError(s)
            milhar = len(frac) == 3 and 1 <= len(inteira) <= 3 and inteira != "0" and not ponto_decimal
            return inteira + frac if milhar else (inteira or "0") + "." + frac
        if ponto_decimal or not _grupos_de_milhar(s, "."):
            raise ValueError(s)
        return s.replace(".", "")
    return s


def _grupos_de_milhar(s: str, sep: str) -> bool:
    """'1.234.567' (1 a 3 dígitos, depois grupos de exatamente 3)."""
    g = s.split(sep)
    return bool(g[0]) and g[0].isdigit() and len(g[0]) <= 3 and all(len(x) == 3 and x.isdigit() for x in g[1:])


def parse_data(v) -> dt.date | None:
    """None se vazio ou em formato não reconhecido; ValueError se o formato é de data mas ela não existe (ex.: 31/02/2026)."""
    if v is None or v == "":
        return None
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    s = str(v).strip()
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{2,4})", s)
    if m:
        d, mo, a = int(m[1]), int(m[2]), int(m[3])
        if a < 100:
            a += 2000
        return _data(a, mo, d, s)
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return _data(int(m[1]), int(m[2]), int(m[3]), s)
    m = re.match(r"^(\d{4})(\d{2})(\d{2})", s)
    if m:
        return _data(int(m[1]), int(m[2]), int(m[3]), s)
    return None


def _data(a: int, mo: int, d: int, original: str) -> dt.date:
    try:
        return dt.date(a, mo, d)
    except ValueError:
        raise ValueError(f"data inválida: {original!r}") from None


class CampoIlegivel(ValueError):
    """Campo obrigatório de uma linha ausente ou ilegível (a linha é ignorada e REGISTRADA, nunca descartada em silêncio)."""


def exigir_data(valor, rotulo: str) -> dt.date:
    try:
        d = parse_data(valor)
    except ValueError as e:
        raise CampoIlegivel(f"{rotulo} {e}") from None
    if d is None:
        raise CampoIlegivel(f"{rotulo} ausente ou ilegível ({str(valor)!r})" if valor not in (None, "") else f"{rotulo} ausente")
    return d


def exigir_valor(valor, rotulo: str, ponto_decimal: bool = False) -> float:
    try:
        x = parse_valor(valor, ponto_decimal)
    except ValueError:
        raise CampoIlegivel(f"{rotulo} ilegível ({str(valor)!r})") from None
    if x is None:
        raise CampoIlegivel(f"{rotulo} ausente")
    return x


def so_digitos(s) -> str:
    return re.sub(r"\D", "", str(s or "")).lstrip("0")


def conta_compativel(a, b) -> bool:
    """Contas do Safra ('23184', '6000023184') x extrato ('600002318-4').
    Iguais após normalizar (só dígitos, sem zeros à esquerda). Única exceção, do layout real: o Safra às vezes informa a conta SEM o prefixo
    da agência do extrato ('23184' x '6000023184'); então vale o sufixo, mas só se o prefixo que sobra tiver >= 4 dígitos (agência/zeros).
    Assim '23184' NÃO casa com '123184' (outra conta). Conta curta/desconhecida (< 4 dígitos) nunca casa aqui; quem decide
    'não restringir' é engine._conta_confere."""
    da, db = so_digitos(a), so_digitos(b)
    if len(da) < 4 or len(db) < 4:
        return False
    if da == db:
        return True
    curta, longa = sorted((da, db), key=len)
    return longa.endswith(curta) and len(longa) - len(curta) >= 4


def brl(v: float) -> str:
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if v < 0 else "") + "R$ " + s


def fmt_data(d: dt.date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else ""
