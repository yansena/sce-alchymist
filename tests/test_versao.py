import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(__file__)), "tools"))
from proxima_versao import proxima  # noqa: E402


@pytest.mark.parametrize("ultima,labels,esperado", [
    ("v1.0.1", ["fix"], "1.0.2"),
    ("v1.0.1", ["docs"], "1.0.2"),
    ("v1.0.1", ["chore"], "1.0.2"),
    ("v1.0.1", ["feature"], "1.1.0"),
    ("v1.4.9", ["feature", "docs"], "1.5.0"),
    ("v1.4.9", ["breaking"], "2.0.0"),
    ("v1.4.9", ["breaking", "feature"], "2.0.0"),
    ("v1.0.1", ["Feature"], "1.1.0"),          # maiúsculas não importam
    ("", ["feature"], "1.0.0"),                 # sem tag anterior
    ("v1.0.1", ["feature", "bug-qualquer"], "1.1.0"),
])
def test_proxima_versao(ultima, labels, esperado):
    assert proxima(ultima, labels) == esperado


def test_sem_label_de_tipo_falha():
    with pytest.raises(ValueError):
        proxima("v1.0.1", ["enhancement"])
    with pytest.raises(ValueError):
        proxima("v1.0.1", [])
