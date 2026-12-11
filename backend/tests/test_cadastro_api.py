"""Critérios da spec 017b via HTTP com dados e sessões de teste."""

import json
import logging
from datetime import datetime
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text

from tests.conftest import novo_cliente
from tests.test_cadastro_db import CNPJ_A, REQUISITOS, cnpj_ficticio
from tests.test_carteira_db import inserir_corretor
from tests.test_logs import Captura
from tests.test_logs import logs as logs
from tests.test_producao_api import entrar
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe

BASE = "/cadastros"
EMAIL = "contato-ficticio@exemplo.test"
FONE = "(11) 90000-0123"
CONTA = "conta-ficticia-0123"
PIX = "chave-pix-ficticia-0123"


@pytest.fixture
def cadastro(owner_engine: Engine, equipe: dict[str, Pessoa]) -> tuple[UUID, UUID]:
    tenant = equipe["gestor"].tenant
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO pedidos_cadastro
                    (tenant_id, protocolo, cnpj, razao_social, origem, email, telefone, token_hash)
                VALUES (:t, 'ABCDEF0000', :cnpj, 'Corretora Fictícia Alfa', 'importado',
                        :email, :fone, decode(repeat('aa', 32), 'hex'))
            """),
            {"t": tenant, "cnpj": CNPJ_A, "email": EMAIL, "fone": FONE},
        )
        pedido, par = conn.execute(
            text("""
                INSERT INTO pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj)
                SELECT tenant_id, id, 'excelsior', cnpj FROM pedidos_cadastro
                WHERE tenant_id = :t RETURNING pedido_id, id
            """),
            {"t": tenant},
        ).one()
        conn.execute(
            text("""
                INSERT INTO pedido_dados_bancarios
                    (tenant_id, pedido_id, banco_codigo, agencia, conta, digito,
                     pix_tipo, pix_chave)
                VALUES (:t, :p, '000', '0000', :conta, '0', 'aleatoria', :pix)
            """),
            {"t": tenant, "p": pedido, "conta": CONTA, "pix": PIX},
        )
        conn.execute(
            text("""
                INSERT INTO pedido_aceites
                    (tenant_id, pedido_id, termo_versao, itens, texto_sha256, seguradoras_ciencia)
                VALUES (:t, :p, '1', ARRAY['termo'], decode(repeat('bb', 32), 'hex'),
                        ARRAY['excelsior'])
            """),
            {"t": tenant, "p": pedido},
        )
        conn.execute(
            text("""
                INSERT INTO pedido_documentos
                    (tenant_id, pedido_id, tipo, storage_chave, mime, tamanho, sha256)
                VALUES (:t, :p, 'contrato_social', 'objeto-ficticio',
                        'application/pdf', 10, decode(repeat('cc', 32), 'hex'))
            """),
            {"t": tenant, "p": pedido},
        )
        conn.execute(
            text("""
                INSERT INTO seguradora_config (tenant_id, seguradora, valores_fixos)
                VALUES (:t, 'excelsior', '{"teste": true}')
            """),
            {"t": tenant},
        )
    return pedido, par


def test_lista_filtros_paginacao_e_resumo(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
                WITH novos AS (
                    INSERT INTO pedidos_cadastro (tenant_id, protocolo, cnpj, razao_social, origem)
                    VALUES (:t, :protocolo, :cnpj, 'Fictícia Beta', 'importado')
                    RETURNING tenant_id, id, cnpj
                )
                INSERT INTO pedido_seguradoras (tenant_id, pedido_id, seguradora, cnpj)
                SELECT tenant_id, id, 'bradesco', cnpj FROM novos
            """),
            [
                {
                    "t": equipe["gestor"].tenant,
                    "protocolo": f"{i:010X}",
                    "cnpj": cnpj_ficticio(f"111111{i:06d}"),
                }
                for i in range(51)
            ],
        )
        conn.execute(
            text("UPDATE pedido_seguradoras SET atualizado_em = '2026-12-01T12:00:00Z'"),
        )
    with novo_cliente() as cliente:
        assert cliente.get(f"{BASE}/pares").status_code == 401
        entrar(cliente, equipe["comercial"])
        pagina1 = cliente.get(f"{BASE}/pares").json()
        pagina2 = cliente.get(f"{BASE}/pares", params={"pagina": 2}).json()
        assert pagina1["total"] == pagina2["total"] == 52
        assert len(pagina1["itens"]) == 50
        assert len(pagina2["itens"]) == 2
        assert {x["par_id"] for x in pagina1["itens"]}.isdisjoint(
            x["par_id"] for x in pagina2["itens"]
        )
        assert cliente.get(f"{BASE}/pares", params={"pagina": 3}).json() == {
            "itens": [],
            "total": 52,
        }
        for busca in (CNPJ_A[:2] + "." + CNPJ_A[2:], "fictícia alfa", "abcdef0000"):
            filtrado = cliente.get(
                f"{BASE}/pares",
                params={
                    "status": "pendente",
                    "seguradora": "excelsior",
                    "desde": "2026-12-01",
                    "ate": "2026-12-01",
                    "q": busca,
                },
            ).json()
            assert filtrado["total"] == 1
            assert filtrado["itens"][0]["par_id"] == str(cadastro[1])
        for filtro in ({"status": "cancelado"}, {"desde": "2026-12-02"}, {"ate": "2026-11-30"}):
            assert cliente.get(f"{BASE}/pares", params=filtro).json() == {"itens": [], "total": 0}
        assert cliente.get(f"{BASE}/resumo").json() == [
            {"seguradora": "bradesco", "status": "pendente", "total": 51},
            {"seguradora": "excelsior", "status": "pendente", "total": 1},
        ]


def test_detalhe_bancarios_auditoria_e_isolamento(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    pedido = f"{BASE}/pedidos/{cadastro[0]}"
    with novo_cliente() as cliente:
        entrar(cliente, equipe["comercial"])
        detalhe = cliente.get(pedido)
        assert detalhe.status_code == 200
        assert "token_hash" not in detalhe.json()
        assert detalhe.json()["aceite"] is None
        assert detalhe.json()["documentos"] is None
        proibido = cliente.get(f"{pedido}/bancarios")
        assert proibido.status_code == 403
        entrar(cliente, equipe["administrativo"])
        detalhe = cliente.get(pedido)
        assert detalhe.headers["cache-control"] == "no-store"
        assert detalhe.json()["aceite"]["texto_sha256"] == "bb" * 32
        for papel in ("administrativo", "gestor"):
            entrar(cliente, equipe[papel])
            documentos = cliente.get(pedido).json()["documentos"]
            assert len(documentos) == 1
            documento = documentos[0]
            assert documento["tipo"] == "contrato_social"
            assert documento["mime"] == "application/pdf"
            assert documento["tamanho"] == 10
            assert documento["sha256"] == "cc" * 32
            assert "storage_chave" not in documento
        entrar(cliente, equipe["administrativo"])
        banco = cliente.get(f"{pedido}/bancarios")
        assert banco.status_code == 200
        assert banco.headers["cache-control"] == "no-store"
        assert banco.json()["conta"] == CONTA
        assert banco.json()["pix_chave"] == PIX
        entrar(cliente, equipe["gestor_t2"])
        for sufixo in ("", "/bancarios"):
            fora = cliente.get(pedido + sufixo)
            ausente = cliente.get(f"{BASE}/pedidos/{uuid4()}{sufixo}")
            assert fora.status_code == ausente.status_code == 404
            assert fora.json() == ausente.json() == proibido.json()
        assert cliente.get(f"{BASE}/pares").json()["total"] == 0
    with owner_engine.connect() as conn:
        assert (
            conn.execute(
                text(
                    "SELECT usuario_id FROM auditoria_cadastro"
                    " WHERE pedido_id = :p AND acao = 'ler_bancarios'"
                ),
                {"p": cadastro[0]},
            ).scalar_one()
            == equipe["administrativo"].id
        )


def test_status_aviso_e_csrf(cadastro: tuple[UUID, UUID], equipe: dict[str, Pessoa]) -> None:
    par = f"{BASE}/pares/{cadastro[1]}"
    with novo_cliente() as cliente:
        entrar(cliente, equipe["comercial"])
        assert cliente.post(f"{par}/status", json={"para": "em_analise"}).status_code == 403
        entrar(cliente, equipe["administrativo"])
        solicitacao = cliente.build_request("POST", f"{par}/status", json={"para": "em_analise"})
        del solicitacao.headers["X-Requested-With"]
        assert cliente.send(solicitacao).status_code == 403
        invalido = cliente.post(f"{par}/status", json={"para": "concluido"})
        assert invalido.status_code == 409
        assert invalido.json() == {"codigo": "transicao_invalida"}
        valido = cliente.post(f"{par}/status", json={"para": "em_analise", "observacao": "Teste"})
        assert valido.status_code == 200
        assert valido.json()["par"]["status"] == "em_analise"
        assert valido.json()["historico"]["de"] == "pendente"
        assert valido.json()["historico"]["observacao"] == "Teste"
        aviso = cliente.post(f"{par}/aviso", json={"em": "2026-12-02T12:00:00Z"})
        assert aviso.status_code == 200
        assert datetime.fromisoformat(
            aviso.json()["corretor_avisado_em"]
        ) == datetime.fromisoformat("2026-12-02T12:00:00Z")
        detalhe = cliente.get(f"{BASE}/pedidos/{cadastro[0]}").json()
        assert len(detalhe["pares"][0]["historico"]) == 2
        entrar(cliente, equipe["gestor_t2"])
        for destino in ("enviado", "em_analise"):
            assert cliente.post(f"{par}/status", json={"para": destino}).status_code == 404
        assert cliente.post(f"{par}/aviso", json={"em": "2026-12-02T12:00:00Z"}).status_code == 404


def test_config_permissoes_e_versao(cadastro: tuple[UUID, UUID], equipe: dict[str, Pessoa]) -> None:
    rota = f"{BASE}/config"
    dados = {"valores_fixos": {"novo": True}, "requisitos": REQUISITOS}
    with novo_cliente() as cliente:
        for papel in ("administrativo", "comercial"):
            entrar(cliente, equipe[papel])
            assert "valores_fixos" not in cliente.get(rota).json()[0]
            proibido = cliente.put(f"{rota}/excelsior", json=dados)
            assert proibido.status_code == 403
        par = f"{BASE}/pares/{cadastro[1]}"
        assert cliente.post(f"{par}/aviso", json={"em": "2026-12-02T12:00:00Z"}).status_code == 403
        entrar(cliente, equipe["gestor"])
        ausente = cliente.put(f"{rota}/inexistente", json=dados)
        assert ausente.status_code == 404
        assert ausente.json() == proibido.json()
        assert cliente.get(rota).json()[0]["valores_fixos"] == {"teste": True}
        assert cliente.put(f"{rota}/excelsior", json=dados).json() == {"versao": 2}
        assert cliente.get(rota).json()[0]["versao"] == 2


def test_habilitar_seguradora_sem_robo(
    cadastro: tuple[UUID, UUID], equipe: dict[str, Pessoa]
) -> None:
    """#232: qualquer seguradora da tabela é habilitável; sem robô, nada automático."""
    rota = f"{BASE}/config"
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        r = cliente.put(f"{rota}/metlife", json={"valores_fixos": {}, "requisitos": REQUISITOS})
        assert r.json() == {"versao": 1}
        metlife = next(c for c in cliente.get(rota).json() if c["seguradora"] == "metlife")
        assert metlife["requisitos"] == REQUISITOS
        assert (metlife["disparo_automatico"], metlife["envio_real_ativo"]) == (False, False)


def test_corretor_sem_acesso(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    comercial = equipe["comercial"]
    with owner_engine.begin() as conn:
        corretor_id = inserir_corretor(conn, comercial.tenant, comercial.id, "100000001")
    corretor = Pessoa(
        owner_engine, comercial.tenant, "corretor@exemplo.test", "corretor", corretor_id
    )
    pedido = f"{BASE}/pedidos/{cadastro[0]}"
    par = f"{BASE}/pares/{cadastro[1]}"
    with novo_cliente() as cliente:
        entrar(cliente, corretor)
        for rota in (
            f"{BASE}/pares",
            pedido,
            f"{pedido}/bancarios",
            f"{BASE}/resumo",
            f"{BASE}/config",
        ):
            assert cliente.get(rota).status_code == 403
        assert cliente.post(f"{par}/status", json={"para": "em_analise"}).status_code == 403
        assert cliente.post(f"{par}/aviso", json={"em": "2026-12-02T12:00:00Z"}).status_code == 403
        assert (
            cliente.put(
                f"{BASE}/config/excelsior", json={"valores_fixos": {}, "requisitos": REQUISITOS}
            ).status_code
            == 403
        )


def test_logs_e_respostas_422_sem_dados_sensiveis(
    cadastro: tuple[UUID, UUID], equipe: dict[str, Pessoa], logs: Captura
) -> None:
    pedido = f"{BASE}/pedidos/{cadastro[0]}"
    par = f"{BASE}/pares/{cadastro[1]}"
    marcadores = (EMAIL, FONE, CONTA, PIX)
    valor = " ".join(marcadores)
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        leituras = [
            cliente.get(pedido),
            cliente.get(f"{BASE}/pares", params={"q": valor}),
            cliente.get(f"{pedido}/bancarios"),
        ]
        assert all(resposta.status_code == 200 for resposta in leituras)
        respostas = [
            cliente.post(f"{par}/status", json={"para": "em_analise", "extra": valor}),
            cliente.post(f"{par}/aviso", json={"em": "2026-12-02T12:00:00Z", "extra": valor}),
            cliente.put(
                f"{BASE}/config/excelsior",
                json={"valores_fixos": {}, "requisitos": REQUISITOS, "envio_real_ativo": valor},
            ),
        ]
        for resposta in respostas:
            assert resposta.status_code == 422
            assert resposta.json()["detail"][0]["type"] == "extra_forbidden"
            assert all(marcador not in resposta.text for marcador in marcadores)
    acessos = {
        linha["request_id"]: linha["status"]
        for linha in logs.linhas()
        if linha["logger"] == "app.acesso"
    }
    for resposta in leituras + respostas:
        assert acessos[resposta.headers["X-Request-ID"]] == resposta.status_code
    assert all(marcador not in logs.texto for marcador in marcadores)


def test_mascara_chaves_bancarias(logs: Captura) -> None:
    logging.getLogger("app.teste").info(
        "Teste bancário",
        extra={"conta": CONTA, "agencia": "1234", "digito": "9", "pix_chave": PIX},
    )
    linha = logs.linhas()[-1]
    assert all(linha[chave] == "[omitido]" for chave in ("conta", "agencia", "digito", "pix_chave"))


@pytest.mark.parametrize("sufixo", ["status", "aviso"])
@pytest.mark.parametrize("observacao", ["a" * 2001, "texto\x00fictício"])
def test_observacao_invalida(
    cadastro: tuple[UUID, UUID], equipe: dict[str, Pessoa], sufixo: str, observacao: str
) -> None:
    dados = {"para": "em_analise"} if sufixo == "status" else {"em": "2026-12-02T12:00:00Z"}
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        resposta = cliente.post(
            f"{BASE}/pares/{cadastro[1]}/{sufixo}", json={**dados, "observacao": observacao}
        )
    assert resposta.status_code == 422


@pytest.mark.parametrize("valor", ['"fictício\\u0000"', '{"aninhado": [NaN]}'])
def test_config_json_invalido(
    cadastro: tuple[UUID, UUID], equipe: dict[str, Pessoa], valor: str
) -> None:
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        resposta = cliente.put(
            f"{BASE}/config/excelsior",
            content='{"valores_fixos": {"teste": '
            + valor
            + '}, "requisitos": '
            + json.dumps(REQUISITOS)
            + "}",
            headers={"Content-Type": "application/json"},
        )
    assert resposta.status_code == 422
    if "NaN" in valor:
        assert resposta.json()["detail"] == {"campo": "valores_fixos"}
