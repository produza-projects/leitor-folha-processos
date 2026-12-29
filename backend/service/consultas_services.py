from contextlib import closing
from datetime import date, timedelta
from enum import StrEnum
from uuid import UUID

from backend.db.connection import get_connection


FUSO_OPERACAO = "America/Sao_Paulo"
ESTIMATIVA_POR_FOLHA_MS = 16_240
UM_DIA = timedelta(days=1)


class Periodo(StrEnum):
    SETE_DIAS = "ultimos_7_dias"
    TRINTA_DIAS = "ultimos_30_dias"
    TRES_MESES = "ultimos_3_meses_completos"
    SEIS_MESES = "ultimos_6_meses_completos"
    DOZE_MESES = "ultimos_12_meses_completos"
    PERSONALIZADO = "personalizado"


MESES_COMPLETOS = {
    Periodo.TRES_MESES: 3,
    Periodo.SEIS_MESES: 6,
    Periodo.DOZE_MESES: 12,
}


def registrar_consulta(id_consulta: UUID, resultado: str) -> None:
    with closing(get_connection(connect_timeout=3)) as conn, conn, conn.cursor() as cursor:
        cursor.execute("SET LOCAL statement_timeout = '2s'")
        cursor.execute(
            """
            INSERT INTO consultas (id_consulta, resultado)
            VALUES (%s, %s)
            ON CONFLICT (id_consulta) DO NOTHING
            """,
            (str(id_consulta), resultado),
        )


def validar_datas(periodo: Periodo, inicio: date | None, fim: date | None) -> None:
    if periodo != Periodo.PERSONALIZADO:
        if inicio is not None or fim is not None:
            raise ValueError("Informe datas apenas para o intervalo personalizado.")
        return
    if inicio is None or fim is None:
        raise ValueError("Informe a data inicial e a data final.")
    if inicio > fim:
        raise ValueError("A data final deve ser igual ou posterior à data inicial.")


def limites_periodo(periodo: Periodo, hoje: date) -> tuple[date, date]:
    if periodo in MESES_COMPLETOS:
        mes_absoluto = hoje.year * 12 + hoje.month - 1 - MESES_COMPLETOS[periodo]
        ano, mes = divmod(mes_absoluto, 12)
        return date(ano, mes + 1, 1), hoje.replace(day=1) - UM_DIA

    dias = 7 if periodo == Periodo.SETE_DIAS else 30
    return hoje - timedelta(days=dias - 1), hoje


def _blocos(periodo: Periodo, inicio: date, fim: date):
    total_dias = (fim - inicio).days + 1
    dias_por_bloco = 6 if periodo == Periodo.TRINTA_DIAS else (total_dias + 6) // 7
    while True:
        if periodo in MESES_COMPLETOS:
            proximo_mes = (inicio.replace(day=28) + timedelta(days=4)).replace(day=1)
            fim_bloco = min(fim, proximo_mes - UM_DIA)
        else:
            fim_bloco = inicio + timedelta(days=min(dias_por_bloco - 1, (fim - inicio).days))
        yield inicio, fim_bloco
        if fim_bloco == fim:
            break
        inicio = fim_bloco + UM_DIA


def resumir_consultas(periodo: Periodo, inicio: date | None, fim: date | None) -> dict:
    with closing(get_connection()) as conn, conn, conn.cursor() as cursor:
        if periodo != Periodo.PERSONALIZADO:
            cursor.execute("SELECT (CURRENT_TIMESTAMP AT TIME ZONE %s)::date", (FUSO_OPERACAO,))
            inicio, fim = limites_periodo(periodo, cursor.fetchone()[0])

        cursor.execute(
            """
            WITH cobertura AS (
                SELECT (MIN(registrada_em) AT TIME ZONE %(fuso)s)::date AS desde
                FROM consultas
            ), por_dia AS (
                SELECT (registrada_em AT TIME ZONE %(fuso)s)::date AS dia,
                       COUNT(*) AS realizadas,
                       COUNT(*) FILTER (WHERE resultado = 'localizada') AS localizadas
                FROM consultas
                WHERE registrada_em >= (%(inicio)s::timestamp AT TIME ZONE %(fuso)s)
                  AND registrada_em < ((%(fim)s::date + 1)::timestamp AT TIME ZONE %(fuso)s)
                GROUP BY 1
            )
            SELECT desde, dia, realizadas, localizadas
            FROM cobertura LEFT JOIN por_dia ON TRUE
            ORDER BY dia
            """,
            {"inicio": inicio, "fim": fim, "fuso": FUSO_OPERACAO},
        )
        linhas = cursor.fetchall()

    desde = linhas[0][0]
    dias = [(dia, realizadas, localizadas) for _, dia, realizadas, localizadas in linhas if dia]
    realizadas = sum(linha[1] for linha in dias)
    localizadas = sum(linha[2] for linha in dias)

    serie = []
    if desde is not None and desde <= fim:
        for comeco, termino in _blocos(periodo, inicio, fim):
            if termino < desde:
                continue
            folhas = sum(quantidade for dia, _, quantidade in dias if comeco <= dia <= termino)
            serie.append({
                "data_inicio": max(comeco, desde),
                "data_fim": termino,
                "tempo_estimado_ms": folhas * ESTIMATIVA_POR_FOLHA_MS,
            })

    return {
        "periodo": periodo,
        "data_inicio": inicio,
        "data_fim": fim,
        "dados_disponiveis_desde": desde,
        "agrupamento": "mes" if periodo in MESES_COMPLETOS else "dias",
        "estimativa_por_folha_ms": ESTIMATIVA_POR_FOLHA_MS,
        "totais": {
            "consultas_realizadas": realizadas,
            "folhas_localizadas": localizadas,
            "tempo_estimado_ms": localizadas * ESTIMATIVA_POR_FOLHA_MS,
        },
        "serie": serie,
    }
