"""Conferência dos agregados da 017k em PostgreSQL isolado."""

import re
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.encoders import jsonable_encoder
from sqlalchemy import Connection, Engine, text
from sqlalchemy.orm import Session

from app.cadastros.dashboard import hoje
from app.ia import orcamento
from tests.conftest import novo_cliente
from tests.test_cadastro_api import cadastro as cadastro
from tests.test_cadastro_db import CNPJ_A
from tests.test_carteira_db import contexto, inserir_corretor
from tests.test_producao_api import entrar
from tests.test_producao_db import Pessoa, erro_sql
from tests.test_producao_db import equipe as equipe

URL = "/cadastros/dashboard"


def sql(conn: Connection, consulta: str, **params: Any) -> list[dict[str, Any]]:
    return [dict(row) for row in conn.execute(text(consulta), params).mappings()]


@pytest.fixture
def painel(cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]) -> UUID:
    pedido, par = cadastro
    gestor = equipe["gestor"]
    t = gestor.tenant
    t2 = equipe["gestor_t2"].tenant
    dia = hoje()
    with owner_engine.begin() as conn:
        sql(
            conn,
            """
            INSERT INTO eventos_portal (tenant_id, tipo, utm_source, dia, total) VALUES
              (:t, 'abriu_landing', 'google', :dia, 8),
              (:t, 'abriu_landing', NULL, :dia, 2),
              (:t, 'comecou_cadastro', 'google', :dia, 4),
              (:t, 'enviou_cadastro', 'google', :dia, 2),
              (:t2, 'abriu_landing', 'google', :dia, 999)
        RETURNING id
        """,
            t=t,
            t2=t2,
            dia=dia,
        )
        conn.execute(
            text("""
            UPDATE pedido_seguradoras
                 SET status = 'documentacao_incompleta', criado_em = now() - interval '2 hours'
               WHERE id = :par
        """),
            {"par": par},
        )
        sql(
            conn,
            """
            INSERT INTO pedido_historico (tenant_id, par_id, de, para, origem, criado_em) VALUES
              (:t, :par, NULL, 'pendente', 'portal', now() - interval '2 hours'),
              (:t, :par, 'pendente', 'pendente', 'interno', now() - interval '90 minutes'),
              (:t, :par, 'pendente', 'enviado', 'robo', now() - interval '1 hour'),
              (:t, :par, 'enviado', 'documentacao_incompleta', 'interno', now())
            RETURNING id
        """,
            t=t,
            par=par,
        )
        corretor = inserir_corretor(
            conn, t, equipe["comercial"].id, "100000001", etapa="ativo", susep="SUSEP-FICT"
        )
        comercial_t2 = Pessoa(owner_engine, t2, "comercial2@exemplo.test", "comercial")
        corretor_t2 = inserir_corretor(
            conn, t2, comercial_t2.id, "200000002", etapa="ativo", susep="SUSEP-FICT-2"
        )
        sql(
            conn,
            """
            INSERT INTO pedidos_cadastro (
                tenant_id, protocolo, cnpj, razao_social, origem, duplicado_de, corretor_id
            ) VALUES
              (:t, 'ABCDEF0001', :cnpj, 'Duplicada fictícia', 'portal', :p, :c),
              (:t2, 'ABCDEF0002', :cnpj, 'Outro tenant fictício', 'portal', NULL, :c2)
            RETURNING id
        """,
            t=t,
            t2=t2,
            cnpj=CNPJ_A,
            p=pedido,
            c=corretor,
            c2=corretor_t2,
        )
        sql(
            conn,
            """
            INSERT INTO pedido_seguradoras
                (tenant_id, pedido_id, seguradora, cnpj, status, criado_em)
            SELECT p.tenant_id, p.id, v.seg, p.cnpj, CAST(v.status AS status_pedido_seguradora),
                   now() - make_interval(days => v.idade)
              FROM pedidos_cadastro p
              JOIN (VALUES
                 ('ABCDEF0001', 'bradesco', 'concluido', 0),
                 ('ABCDEF0001', 'excelsior', 'recusado', 0),
                 ('ABCDEF0001', 'pottencial', 'pendente', 31),
                 ('ABCDEF0002', 'bradesco', 'concluido', 0)
              ) v(protocolo, seg, status, idade) USING (protocolo)
            RETURNING id
        """,
        )
        conn.execute(
            text("""
            INSERT INTO pedido_historico (tenant_id, par_id, de, para, origem, criado_em)
            SELECT tenant_id, id, 'em_analise', 'recusado', 'interno', atualizado_em
              FROM pedido_seguradoras WHERE status = 'recusado'
            """)
        )
        sql(
            conn,
            """
            INSERT INTO extracoes_documento
                (tenant_id, pedido_id, documento_id, situacao, modelo,
                 tokens_entrada, tokens_saida, custo)
            SELECT tenant_id, pedido_id, id, 'concluida', 'teste', 20, 5, 0.25
              FROM pedido_documentos WHERE pedido_id = :p
            RETURNING id
        """,
            p=pedido,
        )
        sql(
            conn,
            """
            INSERT INTO orcamento_ia (tenant_id, mes, teto) VALUES (:t, :mes, 2)
            RETURNING mes
        """,
            t=t,
            mes=dia.replace(day=1),
        )
        conn.execute(
            text("""
            INSERT INTO pedido_historico (tenant_id, par_id, de, para, origem)
            SELECT tenant_id, id, 'pendente', 'pendente', 'interno'
            FROM pedido_seguradoras WHERE seguradora = 'pottencial' AND tenant_id = :t
        """),
            {"t": t},
        )
    return corretor


def test_dashboard_confere_sql(
    painel: UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = equipe["gestor"]
    ate = hoje()
    de = ate - timedelta(days=29)
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        resposta = cliente.get(URL)
        assert resposta.status_code == 200, resposta.text
        dados = resposta.json()
        assert dados["filtros"] == {
            "de": de.isoformat(),
            "ate": ate.isoformat(),
            "seguradora": None,
            "origem": "todos",
            "dias_parado": 30,
        }
        portal = cliente.get(URL, params={"origem": "portal", "seguradora": "bradesco"}).json()
        assert portal["funil_portal"] == dados["funil_portal"]
        assert portal["pedidos"]["total"] == 1
        assert portal["por_status_seguradora"] == [
            {"seguradora": "bradesco", "status": "concluido", "total": 1}
        ]

        # A fonte só possui competência mensal. Venda publicada retira a corretora do cartão.
        assert dados["corretoras_sem_producao"] == {"total": 1, "dias_limite": 30}
        matriz = "/cadastros/acompanhamento"
        params = {"q": "duplicada"}
        assert cliente.get(matriz, params=params).json()["itens"][0]["sem_producao"] is True
        with owner_engine.begin() as conn:
            ativo = sql(
                conn,
                """
                INSERT INTO importacoes_producao (
                  tenant_id, fonte, referencia, situacao, importado_por, confirmado_em)
                VALUES (:t, 'premio_aceito_xls', :mes, 'ativo', :u, now()) RETURNING id
            """,
                t=gestor.tenant,
                mes=ate.replace(day=1),
                u=gestor.id,
            )[0]["id"]
            sql(
                conn,
                """
                INSERT INTO premio_aceito_corretor (
                   tenant_id, importacao_id, corretor_id, competencia, produto,
                   premio, parcelas, apolices)
                VALUES (:t, :i, :c, :mes, 'auto', 100, 1, 1) RETURNING linha
            """,
                t=gestor.tenant,
                i=ativo,
                c=painel,
                mes=ate.replace(day=1),
            )
        assert cliente.get(URL).json()["corretoras_sem_producao"]["total"] == 0
        assert cliente.get(matriz, params=params).json()["itens"][0]["sem_producao"] is False

    spec = Path(__file__).resolve().parents[2] / "docs/specs/017k-dashboard-cadastro.md"
    consultas = re.findall(r"```sql\n(.*?)\n```", spec.read_text(), re.S)
    with owner_engine.begin() as conn:
        contexto(conn, gestor.tenant, gestor.token)

        def referencia(indice: int) -> list[dict[str, Any]]:
            consulta = consultas[indice - 1]
            for filtro in ("origem", "seguradora"):
                consulta = consulta.replace(
                    f":{filtro} IS NULL", f"CAST(:{filtro} AS text) IS NULL"
                )
            if indice == 10:
                consulta = consulta.split(";", 1)[0].replace(
                    "sum(e.tokens)",
                    "sum(coalesce(e.tokens_entrada, 0) + coalesce(e.tokens_saida, 0))",
                )
            return sql(conn, consulta, de=de, ate=ate, origem=None, seguradora=None)

        utm, dias, pedidos, status, envio, etapas = (referencia(i) for i in range(1, 7))
        assert dados["funil_portal"] == {
            "por_dia": jsonable_encoder(dias),
            "por_utm": utm,
            "totais": {"abriu_landing": 10, "comecou_cadastro": 4, "enviou_cadastro": 2},
            "taxas": {
                "inicio_sobre_landing": 0.4,
                "envio_sobre_inicio": 0.5,
                "envio_sobre_landing": 0.2,
            },
        }
        assert dados["pedidos"] == pedidos[0] == {"total": 2, "novos": 1, "duplicados": 1}
        assert dados["por_status_seguradora"] == status
        assert envio[0].pop("seguradora") is None
        assert dados["tempo_ate_envio"] == {
            "geral": jsonable_encoder(envio[0]),
            "por_seguradora": jsonable_encoder(envio[1:]),
        }
        assert dados["tempo_ate_envio"]["geral"]["amostra"] == 1
        assert dados["tempo_por_etapa"] == jsonable_encoder(etapas)
        assert dados["tempo_por_etapa"][1]["media_horas"] == 1
        assert dados["pendencias_documento"] == referencia(8)
        assert dados["motivos_recusa"] == [
            {"motivo": "nao_informado", "seguradora": "excelsior", "total": 1}
        ]
        esperado_ia = jsonable_encoder(referencia(10))
        assert dados["custo_ia"]["periodo"] == {
            "por_dia_modelo": esperado_ia,
            "custo_total": 0.25,
            "extracoes": 1,
            "tokens_total": 25,
        }
        assert dados["custo_ia"]["mes_atual"] == {
            "custo": 0.25,
            "extracoes": 1,
            "teto_mensal": 2,
            "percentual": 12.5,
            "pedidos_sem_ia_por_teto": 0,
        }
        # D-F5-3 mede a última mudança, mesmo se um aviso recente alterou atualizado_em.
        antigo = sql(
            conn,
            """
            SELECT criado_em FROM pedido_seguradoras WHERE tenant_id = app_current_tenant()
              AND seguradora = 'pottencial'
        """,
        )[0]["criado_em"]
        assert dados["parados"] == {
            "dias_limite": 30,
            "total": 1,
            "itens": [
                {
                    "seguradora": "pottencial",
                    "status": "pendente",
                    "total": 1,
                    "mais_antigo_em": antigo.isoformat().replace("+00:00", "Z"),
                }
            ],
        }


def test_sem_producao_ignora_quem_so_tem_outra_seguradora(
    painel: UUID, owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            UPDATE pedido_seguradoras SET seguradora = 'axa'
             WHERE seguradora = 'bradesco' AND tenant_id = :t
        """),
            {"t": equipe["gestor"].tenant},
        )
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        assert cliente.get(URL).json()["corretoras_sem_producao"]["total"] == 0
        itens = cliente.get("/cadastros/acompanhamento", params={"q": "duplicada"}).json()["itens"]
        assert itens[0]["sem_producao"] is False


def test_dashboard_recortes(painel: UUID, app_engine: Engine, equipe: dict[str, Pessoa]) -> None:
    with novo_cliente() as cliente:
        for papel in ("administrativo", "comercial", "comercial_b"):
            entrar(cliente, equipe[papel])
            resposta = cliente.get(URL)
            assert resposta.status_code == 200, resposta.text
            dados = resposta.json()
            assert dados["pedidos"]["total"] == 2
            assert dados["custo_ia"] is None
            assert (dados["pendencias_documento"] is None) == (papel != "administrativo")
            # Inclui a corretora de comercial para comercial_b, mas exclui a do outro tenant.
            assert dados["corretoras_sem_producao"]["total"] == 1
        entrar(cliente, equipe["gestor_t2"])
        outro = cliente.get(URL).json()
        assert outro["funil_portal"]["totais"]["abriu_landing"] == 999
        assert outro["funil_portal"]["taxas"]["envio_sobre_inicio"] is None
        assert outro["pedidos"] == {"total": 1, "novos": 1, "duplicados": 0}
        assert outro["corretoras_sem_producao"]["total"] == 1
        assert outro["tempo_ate_envio"]["geral"]["media_horas"] is None
        assert outro["custo_ia"]["periodo"]["por_dia_modelo"] == []
    with app_engine.begin() as conn:
        comercial = equipe["comercial"]
        contexto(conn, comercial.tenant, comercial.token)
        assert (
            erro_sql(conn, "SELECT cadastro_dashboard_ia(current_date, current_date, 20)")
            == "42501"
        )


def test_filtros_invalidos(equipe: dict[str, Pessoa]) -> None:
    casos = [
        ({"de": "2024-01-01", "ate": "2025-02-10"}, "periodo"),
        ({"de": "2024-01-01", "ate": "2023-12-31"}, "periodo"),
        ({"de": "invalida"}, "periodo"),
        ({"dias_parado": "0"}, "dias_parado"),
        ({"seguradora": "ficticia"}, "seguradora"),
        ({"origem": "invalida"}, "origem"),
    ]
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        for filtros, campo in casos:
            resposta = cliente.get(URL, params=filtros)
            assert resposta.status_code == 422
            assert resposta.json() == {"detail": {"campo": campo}}


def test_recusar_exige_motivo_e_texto_de_outro(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    par = cadastro[1]
    url = f"/cadastros/pares/{par}/status"
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        assert cliente.post(url, json={"para": "em_analise"}).status_code == 200
        for campos in ({}, {"motivo_recusa": "outro"}, {"motivo_recusa": "desconhecido"}):
            assert cliente.post(url, json={"para": "recusado", **campos}).status_code == 422
        resposta = cliente.post(
            url,
            json={
                "para": "recusado",
                "motivo_recusa": "outro",
                "motivo_recusa_texto": "Teste fictício",
            },
        )
        assert resposta.status_code == 200
        dados = cliente.get(URL).json()
        assert dados["motivos_recusa"] == [
            {"motivo": "outro", "seguradora": "excelsior", "total": 1}
        ]
        assert "Teste fictício" not in resposta.text
    with owner_engine.connect() as conn:
        assert sql(
            conn,
            """
            SELECT motivo_recusa, motivo_recusa_texto FROM pedido_seguradoras WHERE id = :p
        """,
            p=par,
        ) == [{"motivo_recusa": "outro", "motivo_recusa_texto": "Teste fictício"}]


def test_aviso_nao_muda_periodo_da_recusa(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    par = cadastro[1]
    url = f"/cadastros/pares/{par}"
    agora = hoje()
    dia_recusa = agora - timedelta(days=2)
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        assert cliente.post(f"{url}/status", json={"para": "em_analise"}).status_code == 200
        assert (
            cliente.post(
                f"{url}/status", json={"para": "recusado", "motivo_recusa": "fora_do_perfil"}
            ).status_code
            == 200
        )
        with owner_engine.begin() as conn:
            conn.execute(
                text("""
                UPDATE pedido_historico
                   SET criado_em = (CAST(:dia AS date) + time '12:00')
                       AT TIME ZONE 'America/Sao_Paulo'
                 WHERE par_id = :par AND para = 'recusado'
                """),
                {"par": par, "dia": dia_recusa},
            )
        periodo = {"de": dia_recusa.isoformat(), "ate": dia_recusa.isoformat()}
        esperado = [{"motivo": "fora_do_perfil", "seguradora": "excelsior", "total": 1}]
        assert cliente.get(URL, params=periodo).json()["motivos_recusa"] == esperado
        aviso = cliente.post(f"{url}/aviso", json={"em": f"{agora.isoformat()}T12:00:00-03:00"})
        assert aviso.status_code == 200, aviso.text
        assert cliente.get(URL, params=periodo).json()["motivos_recusa"] == esperado
        periodo_aviso = {"de": agora.isoformat(), "ate": agora.isoformat()}
        assert cliente.get(URL, params=periodo_aviso).json()["motivos_recusa"] == []


@pytest.mark.parametrize(
    "campos",
    [
        {"motivo_recusa": "outro"},
        {"motivo_recusa_texto": "Teste fictício"},
        {"motivo_recusa": None},
    ],
)
def test_motivo_recusa_so_em_recusado(
    cadastro: tuple[UUID, UUID], equipe: dict[str, Pessoa], campos: dict[str, str | None]
) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        resposta = cliente.post(
            f"/cadastros/pares/{cadastro[1]}/status", json={"para": "em_analise", **campos}
        )
    assert resposta.status_code == 422
    assert resposta.json() == {"detail": {"campo": "motivo_recusa"}}


def test_motivo_recusa_rejeitado_pelo_banco(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
            CREATE FUNCTION teste_motivo_recusa() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'motivo de recusa inválido' USING ERRCODE = '22023';
            END;
            $$;
            CREATE TRIGGER teste_motivo_recusa BEFORE UPDATE OF status ON pedido_seguradoras
            FOR EACH ROW WHEN (NEW.status = 'recusado') EXECUTE FUNCTION teste_motivo_recusa();
        """)
        )
    try:
        url = f"/cadastros/pares/{cadastro[1]}/status"
        with novo_cliente() as cliente:
            entrar(cliente, equipe["administrativo"])
            assert cliente.post(url, json={"para": "em_analise"}).status_code == 200
            resposta = cliente.post(
                url, json={"para": "recusado", "motivo_recusa": "fora_do_perfil"}
            )
        assert resposta.status_code == 422
        assert resposta.json() == {"detail": {"campo": "motivo_recusa"}}
    finally:
        with owner_engine.begin() as conn:
            conn.execute(text("DROP TRIGGER teste_motivo_recusa ON pedido_seguradoras"))
            conn.execute(text("DROP FUNCTION teste_motivo_recusa()"))


def test_dashboard_importado_parados_e_pares_no_periodo(
    owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    gestor = equipe["gestor"]
    t = gestor.tenant
    ate = hoje()
    pedido_em = ate - timedelta(days=45)
    with owner_engine.begin() as conn:
        p_id = sql(
            conn,
            """
            INSERT INTO pedidos_cadastro (
                tenant_id, protocolo, cnpj, razao_social, origem, criado_em
            ) VALUES (
                :t, 'ABCDEF0009', '11222333000181', 'Importada Fictícia', 'importado',
                (CAST(:dia AS date) + time '10:00') AT TIME ZONE 'America/Sao_Paulo'
            ) RETURNING id, criado_em
        """,
            t=t,
            dia=pedido_em,
        )[0]
        pares = sql(
            conn,
            """
            INSERT INTO pedido_seguradoras (
                tenant_id, pedido_id, seguradora, cnpj, status, criado_em
            ) VALUES
              (:t, :p, 'bradesco', '11222333000181', 'solicitado', now()),
              (:t, :p, 'excelsior', '11222333000181', 'solicitado', now())
            RETURNING id, seguradora
        """,
            t=t,
            p=p_id["id"],
        )
        por_seg = {r["seguradora"]: r["id"] for r in pares}
        conn.execute(
            text("""
            INSERT INTO pedido_historico (tenant_id, par_id, para, origem, criado_em)
            SELECT :t, id, 'solicitado', 'importacao', now()
              FROM pedido_seguradoras WHERE pedido_id = :p
        """),
            {"t": t, "p": p_id["id"]},
        )

    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        # Nos últimos 30 dias: nem o pedido nem os pares importados há 45 dias entram no período.
        atual = cliente.get(URL).json()
        assert atual["pedidos"]["total"] == 0
        assert atual["por_status_seguradora"] == []
        # Parados conta desde a data do pedido (45d atrás), ignorando criado_em da importação.
        assert atual["parados"]["total"] == 2
        assert {i["seguradora"]: i["mais_antigo_em"] for i in atual["parados"]["itens"]} == {
            "bradesco": p_id["criado_em"].isoformat().replace("+00:00", "Z"),
            "excelsior": p_id["criado_em"].isoformat().replace("+00:00", "Z"),
        }
        # Matriz com dias_parado=30 coincide com Parados do dashboard.
        acomp = cliente.get("/cadastros/acompanhamento", params={"dias_parado": 30}).json()
        assert acomp["total"] == 1
        assert acomp["itens"][0]["pares"]["bradesco"]["dias_no_status"] >= 44

        # Período que inclui a data do pedido traz o pedido e os 2 pares.
        amplo = cliente.get(
            URL, params={"de": (ate - timedelta(days=50)).isoformat(), "ate": ate.isoformat()}
        ).json()
        assert amplo["pedidos"]["total"] == 1
        assert sum(item["total"] for item in amplo["por_status_seguradora"]) == 2

        # Aviso (de = para) não tira de Parados; primeira mudança no CRM zera o contador.
        assert (
            cliente.post(
                f"/cadastros/pares/{por_seg['bradesco']}/aviso",
                json={"em": f"{ate.isoformat()}T12:00:00-03:00"},
            ).status_code
            == 200
        )
        assert cliente.get(URL).json()["parados"]["total"] == 2
        assert (
            cliente.post(
                f"/cadastros/pares/{por_seg['bradesco']}/status", json={"para": "em_analise"}
            ).status_code
            == 200
        )
        depois = cliente.get(URL).json()
        assert depois["parados"]["total"] == 1
        assert [i["seguradora"] for i in depois["parados"]["itens"]] == ["excelsior"]


def test_painel_de_gasto_ignora_a_recuperacao(
    painel: UUID, equipe: dict[str, Pessoa], owner_engine: Engine
) -> None:
    gestor = equipe["gestor"]
    with novo_cliente() as cliente:
        entrar(cliente, gestor)
        antes = cliente.get(URL).json()
        with Session(owner_engine) as s, s.begin():
            assert orcamento.reservar(s, gestor.tenant, Decimal(5), Decimal(100), "recuperacao")
        resposta = cliente.get(URL)
        assert resposta.status_code == 200, resposta.text
        assert resposta.json() == antes
