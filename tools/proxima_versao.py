"""Calcula a próxima versão (semântica) a partir da última tag e das labels do PR mergeado.

breaking -> major · feature -> minor · fix/docs/chore -> patch · sem tag anterior -> 1.0.0
Uso: python tools/proxima_versao.py --ultima v1.0.1 --labels feature,docs
"""
import argparse
import re
import sys

LABELS_VALIDAS = ("feature", "fix", "docs", "chore", "breaking")


def proxima(ultima: str, labels: list[str]) -> str:
    labels = [l.strip().lower() for l in labels if l.strip()]
    if not any(l in LABELS_VALIDAS for l in labels):
        raise ValueError("PR sem label de tipo (" + ", ".join(LABELS_VALIDAS) + ")")
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", (ultima or "").strip())
    if not m:
        return "1.0.0"
    major, minor, patch = (int(x) for x in m.groups())
    if "breaking" in labels:
        return f"{major + 1}.0.0"
    if "feature" in labels:
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ultima", default="")
    ap.add_argument("--labels", default="")
    a = ap.parse_args()
    try:
        print(proxima(a.ultima, a.labels.split(",")))
    except ValueError as e:
        print(e, file=sys.stderr)
        sys.exit(1)
