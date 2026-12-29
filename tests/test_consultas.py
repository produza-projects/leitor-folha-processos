import asyncio
from contextlib import closing
from datetime import date
import os
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg2
from psycopg2 import sql
import pytest

from backend.main import create_app
from backend.service import consultas_services as service
from backend.service import folha_processos_services
from test_auth import application_client as oidc_application_client, oidc_settings
from test_busca_pdf import application_client


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture
def banco_consultas(monkeypatch):
    dsn = os.getenv("TEST_CONSULTAS_DSN")
    if not dsn:
        pytest.skip("TEST_CONSULTAS_DSN deve apontar para um PostgreSQL de testes.")
    schema = "test_consultas_" + uuid4().hex
    migrations = Path(__file__).resolve().parents[1] / "database/migrations"

    def conectar(**kwargs):
        return psycopg2.connect(dsn, options=f"-c search_path={schema}", **kwargs)

    with closing(psycopg2.connect(dsn)) as admin:
        with admin, admin.cursor() as cursor:
            cursor.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            with closing(conectar()) as conn, conn, conn.cursor() as cursor:
                for migration in sorted(migrations.glob("*.up.sql")):
                    cursor.execute(migration.read_text(encoding="utf-8"))
            monkeypatch.setattr(service, "get_connection", conectar)
            yield conectar
        finally:
            with admin, admin.cursor() as cursor:
                cursor.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


@pytest.mark.parametrize(
    ("periodo", "inicio", "fim"),
    [
        (service.Periodo.SETE_DIAS, "2026-12-23", "2026-12-29"),
        (service.Periodo.TRINTA_DIAS, "2026-11-30", "2026-12-29"),
        (service.Periodo.TRES_MESES, "2026-09-01", "2026-11-30"),
        (service.Periodo.SEIS_MESES, "2026-06-01", "2026-11-30"),
        (service.Periodo.DOZE_MESES, "2025-12-01", "2026-11-30"),
    ],
)
def test_limites_em_dezembro(periodo, inicio, fim):
    assert service.limites_periodo(periodo, date(2026, 12, 29)) == (
        date.fromisoformat(inicio), date.fromisoformat(fim)
    )


def test_meses_completos_na_virada_do_ano_e_no_ano_bissexto():
    assert service.limites_periodo(service.Periodo.TRES_MESES, date(2026, 1, 1)) == (
        date(2025, 10, 1), date(2025, 12, 31)
    )
    assert service.limites_periodo(service.Periodo.TRES_MESES, date(2028, 3, 1)) == (
        date(2027, 12, 1), date(2028, 2, 29)
    )


@pytest.mark.anyio
@pytest.mark.parametrize("parametros", [
    {"periodo": "invalido"},
    {"periodo": "personalizado", "data_inicio": "2026-12-29"},
    {"periodo": "personalizado", "data_inicio": "2026-12-29", "data_fim": "2026-12-28"},
    {"periodo": "ultimos_7_dias", "data_inicio": "2026-12-23"},
])
async def test_resumo_rejeita_periodo_ou_datas_invalidas(parametros):
    with patch.object(service, "resumir_consultas") as resumir:
        async with application_client() as client:
            resposta = await client.get("/api/consultas/resumo", params=parametros)
    assert resposta.status_code == 422
    resumir.assert_not_called()


@pytest.mark.anyio
async def test_painel_e_registro_exigem_autenticacao():
    with patch.object(service, "registrar_consulta") as registrar:
        async with oidc_application_client(create_app(oidc_settings())) as client:
            pagina = await client.get("/tempo-economizado")
            resumo = await client.get("/api/consultas/resumo")
            busca = await client.get("/buscar/1234567", headers={"X-Consulta-Id": str(uuid4())})
    assert pagina.status_code == 302
    assert pagina.headers["location"] == "/login?return_to=/tempo-economizado"
    assert resumo.status_code == busca.status_code == 401
    registrar.assert_not_called()


@pytest.mark.anyio
async def test_registro_ignora_abertura_e_recarga_e_deduplica_no_postgres(banco_consultas, tmp_path):
    pdf = tmp_path / "folha.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    rota = "/buscar/1234567"
    cabecalho = {"X-Consulta-Id": str(uuid4())}
    with patch("backend.main.buscar_pdf", return_value={"caminho": str(pdf)}):
        async with application_client() as client:
            respostas = await asyncio.gather(
                client.get(rota, headers=cabecalho),
                client.get(rota, headers=cabecalho),
            )
            respostas.extend([await client.get(rota), await client.get(rota)])
            respostas.append(await client.get(rota, headers=cabecalho))
            assert all(resposta.status_code == 200 and resposta.content == b"%PDF-1.4" for resposta in respostas)
            antes = (await client.get("/api/consultas/resumo")).json()
            assert antes["totais"]["consultas_realizadas"] == 1
            await client.get(rota, headers={"X-Consulta-Id": str(uuid4())})
            depois = (await client.get("/api/consultas/resumo")).json()
    assert depois["periodo"] == "ultimos_30_dias"
    assert depois["totais"] == {
        "consultas_realizadas": 2, "folhas_localizadas": 2, "tempo_estimado_ms": 32480
    }


@pytest.mark.anyio
async def test_resumo_inclui_todo_o_dia_local_e_exclui_a_meia_noite_seguinte(banco_consultas):
    with closing(banco_consultas()) as conn, conn, conn.cursor() as cursor:
        cursor.executemany(
            "INSERT INTO consultas VALUES (%s, %s, %s)",
            [(str(uuid4()), instante, resultado) for instante, resultado in [
                ("2026-12-29 02:59:59+00", "localizada"),
                ("2026-12-29 03:00:00+00", "localizada"),
                *[("2026-12-29 15:00:00+00", "localizada")] * 8,
                ("2026-12-30 02:59:59+00", "localizada"),
                ("2026-12-29 15:00:00+00", "nao_encontrada"),
                ("2026-12-29 15:00:00+00", "erro"),
                ("2026-12-30 03:00:00+00", "localizada"),
            ]],
        )
    async with application_client() as client:
        resposta = await client.get("/api/consultas/resumo", params={
            "periodo": "personalizado", "data_inicio": "2026-12-29", "data_fim": "2026-12-29",
        })
    assert resposta.status_code == 200
    assert resposta.headers["cache-control"] == "no-store"
    resumo = resposta.json()
    assert resumo["dados_disponiveis_desde"] == "2026-12-28"
    assert resumo["totais"] == {"consultas_realizadas": 12, "folhas_localizadas": 10, "tempo_estimado_ms": 162400}
    assert resumo["serie"] == [{"data_inicio": "2026-12-29", "data_fim": "2026-12-29", "tempo_estimado_ms": 162400}]


@pytest.mark.anyio
async def test_serie_mensal_cobertura_parcial_e_periodo_vazio(banco_consultas, monkeypatch):
    limites = service.limites_periodo
    monkeypatch.setattr(service, "limites_periodo", lambda periodo, hoje: limites(periodo, date(2026, 12, 29)))
    async with application_client() as client:
        vazio = (await client.get("/api/consultas/resumo")).json()
        assert vazio["dados_disponiveis_desde"] is None
        assert vazio["serie"] == []

        with closing(banco_consultas()) as conn, conn, conn.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO consultas VALUES (%s, %s, 'localizada')",
                [(str(uuid4()), data) for data in ("2026-09-15", "2026-11-30", "2026-12-01")],
            )
        resposta = await client.get("/api/consultas/resumo?periodo=ultimos_12_meses_completos")

    resumo = resposta.json()
    assert resumo["data_inicio"] == "2025-12-01"
    assert resumo["data_fim"] == "2026-11-30"
    assert resumo["dados_disponiveis_desde"] == "2026-09-15"
    assert resumo["agrupamento"] == "mes"
    assert resumo["serie"] == [
        {"data_inicio": "2026-09-15", "data_fim": "2026-09-30", "tempo_estimado_ms": 16240},
        {"data_inicio": "2026-10-01", "data_fim": "2026-10-31", "tempo_estimado_ms": 0},
        {"data_inicio": "2026-11-01", "data_fim": "2026-11-30", "tempo_estimado_ms": 16240},
    ]
    assert resumo["totais"]["tempo_estimado_ms"] == sum(ponto["tempo_estimado_ms"] for ponto in resumo["serie"])


@pytest.mark.anyio
async def test_busca_por_op_of_produto_e_serial_preserva_pdf_e_contagem(
    banco_consultas, monkeypatch, tmp_path
):
    pdf = tmp_path / "folha.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    monkeypatch.setattr(folha_processos_services, "get_connection", banco_consultas)
    with closing(banco_consultas()) as conn, conn, conn.cursor() as cursor:
        cursor.execute(
            "INSERT INTO caminhos (cod_produto, caminho) VALUES (%s, %s) RETURNING id",
            ("5000.001936", str(pdf)),
        )
        caminho_id, = cursor.fetchone()
        cursor.execute("INSERT INTO ordens_fabricacao VALUES (%s, %s)", (2510003, caminho_id))
        cursor.executemany(
            "INSERT INTO ordens_producao VALUES (%s, %s)",
            [(op, caminho_id) for op in ("00995006002", "00995007002", "TIX07501001")],
        )
        cursor.execute("INSERT INTO caminhos (cod_produto, caminho) VALUES ('5000.002000', 'outro.pdf') RETURNING id")
        outro_id, = cursor.fetchone()
        cursor.execute("INSERT INTO ordens_producao VALUES (%s, %s)", ("25100031234", outro_id))

    async with application_client() as client:
        rotas = ("2510003", "5000.001936", "2510003/lote-2", "25100039999", "00995007002", "TIX07501001")
        for valor in rotas:
            resposta = await client.get(f"/buscar/{valor}")
            assert resposta.status_code == 200
            assert resposta.content == b"%PDF-1.4"
        assert (await client.get("/buscar/00995006003")).status_code == 404
        ambiguo = await client.get("/buscar/25100031234")
        assert ambiguo.status_code == 409
        assert "Informe a OF ou o código do produto" in ambiguo.json()["detail"]

        op = "/buscar/00995006002"
        resposta = await client.get(op, headers={"X-Consulta-Id": str(uuid4())})
        assert resposta.status_code == 200
        assert (await client.get(op)).status_code == 200
        resumo = (await client.get("/api/consultas/resumo")).json()
    assert resumo["totais"] == {
        "consultas_realizadas": 1, "folhas_localizadas": 1, "tempo_estimado_ms": 16240
    }
