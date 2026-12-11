from __future__ import annotations

import datetime as dt
import re
import unicodedata


def sem_acentos(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(s)) if unicodedata.category(c) != "Mn")


def norm(s) -> str:
    """minúsculas, sem acentos, só letras/números (para comparar cabeçalhos)."""
    return re.sub(r"[^a-z0-9]", "", sem_acentos(s or "").lower())


def parse_valor(v) -> float | None:
    """Converte '1.260,93', 'R$ 12,5', '-R$ 3,00', 1260.93 em float. None se vazio."""
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip()
    if not s:
        return None
    neg = s.startswith("-") or s.startswith("(") or s.endswith("-")
    s = re.sub(r"[^\d,.]", "", s)
    if not s:
        return None
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    elif s.count(".") > 1:
        s = s.replace(".", "")
    x = float(s)
    return -x if neg else x


def parse_data(v) -> dt.date | None:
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
        return dt.date(a, mo, d)
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r"^(\d{4})(\d{2})(\d{2})", s)
    if m:
        return dt.date(int(m[1]), int(m[2]), int(m[3]))
    return None


def so_digitos(s) -> str:
    return re.sub(r"\D", "", str(s or "")).lstrip("0")


def conta_compativel(a, b) -> bool:
    """Contas do Safra ('23184', '6000023184') x extrato ('600002318-4')."""
    da, db = so_digitos(a), so_digitos(b)
    if len(da) < 4 or len(db) < 4:
        return False
    return da.endswith(db) or db.endswith(da)


def brl(v: float) -> str:
    s = f"{abs(v):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return ("-" if v < 0 else "") + "R$ " + s


def fmt_data(d: dt.date | None) -> str:
    return d.strftime("%d/%m/%Y") if d else ""
