"""Ponto de entrada do executável (PyInstaller)."""
import sys

from conciliador.cli import main

if __name__ == "__main__":
    sys.exit(main())
