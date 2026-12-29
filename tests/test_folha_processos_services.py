from unittest.mock import patch

import pytest
from psycopg2.extras import RealDictCursor

from backend.service.folha_processos_services import BuscaAmbigua, buscar


class RecordingCursor:
    def __init__(self, *results):
        self.results = iter(results)
        self.calls = []
        self.query = None
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def execute(self, query, params):
        self.query = " ".join(query.split())
        self.params = params
        self.calls.append((self.query, params))

    def fetchone(self):
        return next(self.results)


class RecordingConnection:
    def __init__(self, *results):
        self.recording_cursor = RecordingCursor(*results)
        self.cursor_factory = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return None

    def cursor(self, cursor_factory=None):
        self.cursor_factory = cursor_factory
        return self.recording_cursor

    def close(self):
        pass


def executar_busca(identificador, *results):
    connection = RecordingConnection(*results)
    with patch(
        "backend.service.folha_processos_services.get_connection",
        return_value=connection,
    ):
        retorno = buscar(identificador)
    return retorno, connection


@pytest.mark.parametrize("codigo_produto", ["5000.001622", "5001.009867"])
def test_busca_codigo_produto_por_igualdade_exata(codigo_produto):
    result = {
        "id_caminhno": 10,
        "cod_produto": codigo_produto,
        "ordem_fabricacao": None,
        "caminho": "/mnt/boro_documentacao_geral/folha.pdf",
    }

    retorno, connection = executar_busca(codigo_produto, result)

    query = connection.recording_cursor.query
    assert "FROM caminhos c" in query
    assert "WHERE c.cod_produto = %s" in query
    assert "JOIN ordens_fabricacao" not in query
    assert " LIKE " not in query.upper()
    assert connection.recording_cursor.params == (codigo_produto,)
    assert connection.cursor_factory is RealDictCursor
    assert retorno == result


@pytest.mark.parametrize(
    ("identificador", "ordem_esperada"),
    [
        ("2619006", "2619006"),
        ("261900612345", "2619006"),
        ("5000001622", "5000001"),
        ("2510003/lote-2", "2510003"),
    ],
)
def test_valor_que_nao_e_codigo_produto_segue_fluxo_de_of(
    identificador, ordem_esperada
):
    result = {
        "id_caminhno": 20,
        "cod_produto": "5000.001622",
        "ordem_fabricacao": int(ordem_esperada) if ordem_esperada.isdigit() else None,
        "caminho": "/mnt/boro_documentacao_geral/folha.pdf",
    }

    retorno, connection = executar_busca(identificador, result)

    query = connection.recording_cursor.query
    assert "LEFT JOIN ordens_fabricacao o" in query
    assert "WHERE o.ordem_fabricacao = %s" in query
    assert connection.recording_cursor.params == (ordem_esperada,)
    assert retorno == result


def test_codigo_produto_inexistente_retorna_none():
    retorno, connection = executar_busca("5000.999999", None)

    assert connection.recording_cursor.params == ("5000.999999",)
    assert retorno is None


@pytest.mark.parametrize("op", ["10128J01001", "ITB00101001", "TIX07501001"])
def test_op_alfanumerica_busca_pelo_codigo_completo(op):
    result = {"id_caminhno": 12, "caminho": "folha.pdf"}
    retorno, connection = executar_busca(op, result)
    [(query, params)] = connection.recording_cursor.calls
    assert "WHERE p.ordem_producao = %s" in query
    assert params == (op,)
    assert retorno == result


def test_op_numerica_preserva_zeros_e_tambem_verifica_of():
    result = {"id_caminhno": 12, "caminho": "folha.pdf"}
    retorno, connection = executar_busca("00995006002", result, None)
    assert [params for _, params in connection.recording_cursor.calls] == [
        ("00995006002",), ("0099500",)
    ]
    assert retorno == result


def test_serial_numerico_de_onze_digitos_segue_para_of_quando_op_nao_existe():
    result = {"id_caminhno": 12, "caminho": "folha.pdf"}
    retorno, _ = executar_busca("26190061234", None, result)
    assert retorno == result


def test_op_e_of_do_mesmo_pdf_retornam_uma_folha():
    op = {"id_caminhno": 12, "caminho": "folha.pdf"}
    of = {"id_caminhno": 13, "caminho": "folha.pdf"}
    retorno, _ = executar_busca("26190061234", op, of)
    assert retorno == op


def test_op_e_of_de_pdfs_diferentes_geram_ambiguidade():
    with pytest.raises(BuscaAmbigua):
        executar_busca(
            "26190061234",
            {"id_caminhno": 12, "caminho": "folha-op.pdf"},
            {"id_caminhno": 13, "caminho": "folha-of.pdf"},
        )
