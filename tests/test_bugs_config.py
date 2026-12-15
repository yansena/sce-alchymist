"""Regressão CA-CFG-06/07: validação do config.json (avisos em vez de falha silenciosa ou travamento)."""
import json

import pytest

from conciliador.config import PADRAO, ConfigInvalida, carregar


def _cfg(tmp_path, conteudo):
    p = tmp_path / "config.json"
    p.write_text(conteudo if isinstance(conteudo, str) else json.dumps(conteudo), encoding="utf-8")
    return carregar(str(p)), str(p)


def test_config_valido_sem_avisos_e_com_origem(tmp_path):
    c, p = _cfg(tmp_path, {"janela_dias_pagamento": 7})
    assert c.avisos == [] and c["janela_dias_pagamento"] == 7 and p in c.origem
    assert carregar("/inexistente").origem == "padrão" and carregar("/inexistente").avisos == []


def test_json_invalido_usa_padrao_e_avisa(tmp_path):
    c, p = _cfg(tmp_path, "{ruim")
    assert c == PADRAO and c.avisos and "config.json" in c.avisos[0] and "padrão" in c.avisos[0]


def test_json_que_nao_e_objeto(tmp_path):
    c, _ = _cfg(tmp_path, "[1,2]")
    assert c == PADRAO and c.avisos


def test_config_explicito_inexistente_levanta_erro_claro(tmp_path):
    with pytest.raises(ConfigInvalida) as ei:
        carregar(str(tmp_path / "nao_existe.json"), obrigatorio=True)
    assert "não encontrado" in str(ei.value)


def test_chave_com_typo_gera_aviso_sugerindo_a_correta(tmp_path):
    c, _ = _cfg(tmp_path, {"tolerancia_pagamnto": 1})
    assert any("tolerancia_pagamnto" in a and "tolerancia_pagamento" in a for a in c.avisos)
    assert c["tolerancia_pagamento"] == PADRAO["tolerancia_pagamento"] and "tolerancia_pagamnto" not in c


@pytest.mark.parametrize("chave,valor", [("tolerancia_venda_dia", -1), ("tolerancia_pagamento", "abc"), ("tolerancia_taxa", 9999),
                                         ("tolerancia_por_transacao", None), ("janela_dias_pagamento", -3), ("janela_dias_pagamento", 2.5),
                                         ("lacuna_cobertura_dias", 5000), ("remover_duplicados", "sim"), ("tolerancia_venda_dia", True)])
def test_valores_invalidos_voltam_ao_padrao_com_aviso(tmp_path, chave, valor):
    c, _ = _cfg(tmp_path, {chave: valor, "janela_dias_pagamento" if chave != "janela_dias_pagamento" else "lacuna_cobertura_dias": 4})
    assert c[chave] == PADRAO[chave] and any(chave in a for a in c.avisos)


def test_formatos_vf_tipo_errado(tmp_path):
    c, _ = _cfg(tmp_path, {"formatos_vf": "004"})
    assert c["formatos_vf"] == PADRAO["formatos_vf"] and any("formatos_vf" in a for a in c.avisos)
    c, _ = _cfg(tmp_path, {"formatos_vf": {"credito": "005"}})
    assert c["formatos_vf"]["credito"] == PADRAO["formatos_vf"]["credito"] and c.avisos


def test_codigos_de_formato_sao_normalizados_para_tres_digitos(tmp_path):
    c, _ = _cfg(tmp_path, {"formatos_vf": {"pix": [99, "98", " 012 "]}})
    assert c["formatos_vf"]["pix"] == ["099", "098", "012"] and not c.avisos


def test_codigo_duplicado_entre_categorias_avisa(tmp_path):
    c, _ = _cfg(tmp_path, {"formatos_vf": {"pix": ["004"]}})
    assert any("004" in a and "mais de uma" in a for a in c.avisos)


def test_codigo_nao_numerico_e_ignorado_com_aviso(tmp_path):
    c, _ = _cfg(tmp_path, {"formatos_vf": {"pix": ["abc", "012"]}})
    assert c["formatos_vf"]["pix"] == ["012"] and any("abc" in a for a in c.avisos)


def test_categoria_desconhecida_em_formatos_vf(tmp_path):
    c, _ = _cfg(tmp_path, {"formatos_vf": {"boleto": ["001"]}})
    assert "boleto" not in c["formatos_vf"] and any("boleto" in a for a in c.avisos)


def test_regex_invalida_ou_longa_usa_padrao(tmp_path):
    c, _ = _cfg(tmp_path, {"extrato_regex": {"debito": "(", "credito": "a" * 500}})
    assert c["extrato_regex"] == PADRAO["extrato_regex"] and len(c.avisos) == 2


def test_regex_com_quantificador_aninhado_e_recusada(tmp_path):
    c, _ = _cfg(tmp_path, {"extrato_regex": {"pix": "(a+)+$"}})
    assert c["extrato_regex"]["pix"] == PADRAO["extrato_regex"]["pix"] and c.avisos


def test_utf8_bom_continua_funcionando(tmp_path):
    p = tmp_path / "config.json"
    p.write_bytes(b"\xef\xbb\xbf" + b'{"janela_dias_pagamento": 9}')
    assert carregar(str(p))["janela_dias_pagamento"] == 9
