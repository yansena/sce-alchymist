import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
sys.path.insert(0, os.path.dirname(__file__))

import amostra  # noqa: E402


@pytest.fixture
def cenario(tmp_path):
    return amostra.gerar(str(tmp_path), pdf=True)
