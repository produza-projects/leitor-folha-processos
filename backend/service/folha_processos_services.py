import re
from contextlib import closing

from backend.db.connection import get_connection
from psycopg2.extras import RealDictCursor


CODIGO_PRODUTO_PATTERN = re.compile(r"\d{4}\.\d{6}", flags=re.ASCII)
ORDEM_PRODUCAO_PATTERN = re.compile(r"(?:[0-9]{11}|[0-9]{5}[A-Z][0-9]{5}|(?:ITB|TIX)[0-9]{8})")


class BuscaAmbigua(Exception):
    pass

BUSCA_POR_PRODUTO_QUERY = """
        SELECT c.id as id_caminhno,
               c.cod_produto,
               NULL as ordem_fabricacao,
               c.caminho
        FROM caminhos c
        WHERE c.cod_produto = %s
    """

BUSCA_POR_OF_QUERY = """
        SELECT c.id as id_caminhno, c.cod_produto, o.ordem_fabricacao, c.caminho
        FROM caminhos c
        LEFT JOIN ordens_fabricacao o
        ON o.caminho_id = c.id
        WHERE o.ordem_fabricacao = %s
    """

BUSCA_POR_OP_QUERY = """
        SELECT c.id as id_caminhno, c.cod_produto, NULL as ordem_fabricacao, c.caminho
        FROM ordens_producao p
        JOIN caminhos c ON c.id = p.caminho_id
        WHERE p.ordem_producao = %s
    """


def buscar(identificador: str):
    identificador = identificador.strip()
    prefixo_of = identificador[:7]
    eh_produto = CODIGO_PRODUTO_PATTERN.fullmatch(identificador) is not None
    pode_ser_op = ORDEM_PRODUCAO_PATTERN.fullmatch(identificador) is not None
    pode_ser_of = prefixo_of.isascii() and prefixo_of.isdecimal()
    if not (eh_produto or pode_ser_op or pode_ser_of):
        return None

    with closing(get_connection()) as conn, conn, conn.cursor(cursor_factory=RealDictCursor) as cursor:
        if eh_produto:
            cursor.execute(BUSCA_POR_PRODUTO_QUERY, (identificador,))
            return cursor.fetchone()

        por_op = por_of = None
        if pode_ser_op:
            cursor.execute(BUSCA_POR_OP_QUERY, (identificador,))
            por_op = cursor.fetchone()
        if pode_ser_of:
            cursor.execute(BUSCA_POR_OF_QUERY, (prefixo_of,))
            por_of = cursor.fetchone()

        if por_op and por_of:
            mesmo_produto = por_op["id_caminhno"] == por_of["id_caminhno"]
            mesmo_pdf = bool(por_op["caminho"]) and por_op["caminho"] == por_of["caminho"]
            if not (mesmo_produto or mesmo_pdf):
                raise BuscaAmbigua()

        return por_op or por_of
