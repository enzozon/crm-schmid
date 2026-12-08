"""Spec 017f (F2b2): POST /publico/pedidos e link "completar" — regras 3–6 e 14, D7 e D8.

Só dados fictícios (CNPJ gerado, e-mail @exemplo.com). O siteverify é substituído; nada sai
para a rede.
"""

import hashlib
import json
import os
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.main import app
from app.publico import rotas, seguranca
from app.publico.pedido import PedidoEntrada, campo_invalido, uniao
from tests.conftest import criar_inquilino

PORTAL = os.environ["PORTAL_ORIGIN"]
CNPJ = "11222333000181"  # fictício, dígitos válidos
CNPJ_B = "11444777000161"  # fictício, dígitos válidos
ITENS = ["termo", "ia_anthropic", "envio_seguradoras", "exclusao_12_meses"]
TURNSTILE = {"X-Turnstile-Token": "token-ficticio"}
REQUISITOS = {
    "excelsior": {
        "campos": ["susep", "email"],
        "documentos": [{"tipo": "contrato_social", "max": 1}],
    },
    "bradesco": {"campos": ["whatsapp"], "documentos": [{"tipo": "contrato_social", "max": 3}]},
    "mapfre": {"campos": [], "documentos": []},
}


@pytest.fixture(autouse=True)
def zera_limites() -> None:
    for limite in rotas.LIMITES.values():
        limite.limpar()


@pytest.fixture
def siteverify(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, str]]:
    chamadas: list[dict[str, str]] = []

    def falso(dados: dict[str, str]) -> dict[str, Any]:
        chamadas.append(dados)
        return {"success": dados["response"] == "token-ficticio"}

    monkeypatch.setattr(seguranca, "_siteverify", falso)
    return chamadas


@pytest.fixture
def portal(siteverify: list[dict[str, str]]) -> TestClient:
    return TestClient(app, headers={"Origin": PORTAL, **TURNSTILE})


@pytest.fixture
def tenant(owner_engine: Engine, publico_engine: Engine, limpa_auth: None) -> uuid.UUID:
    tenant = criar_inquilino(owner_engine, "Portal")
    with owner_engine.begin() as conn:
        conn.execute(text("INSERT INTO portal_inquilino (tenant_id) VALUES (:t)"), {"t": tenant})
        for seguradora, req in REQUISITOS.items():
            conn.execute(
                text(
                    "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos)"
                    " VALUES (:t, :s, CAST(:r AS jsonb))"
                ),
                {"t": tenant, "s": seguradora, "r": json.dumps(req)},
            )
    return tenant


def pedido(
    cnpj: str = CNPJ, seguradoras: tuple[str, ...] = ("excelsior", "bradesco"), **mudar: Any
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "cnpj": cnpj,
        "razao_social": "Corretora Ficticia Ltda",
        "susep": "SUSEP-FICT",
        "cep": "01001000",
        "cidade": "Cidade Ficticia",
        "uf": "ES",
        "email": "contato@exemplo.com",
        "whatsapp": "27900000000",
        "simples": True,
        "aliquota_iss": 2,
        "seguradoras": list(seguradoras),
        "bancario": {"pix_tipo": "email", "pix_chave": "pix@exemplo.com"},
        "aceite": {
            "termo_versao": "2026-12-08",
            "itens": ITENS,
            "texto_sha256": "ab" * 32,
            "seguradoras_ciencia": list(seguradoras),
        },
    }
    d.update(mudar)
    return d


def _pares(owner_engine: Engine) -> list[tuple[str, str, str | None]]:
    """(protocolo, seguradora, duplicado_de) de cada par."""
    with owner_engine.connect() as conn:
        return [
            (r.protocolo, r.seguradora, r.duplicado_de)
            for r in conn.execute(
                text(
                    "SELECT c.protocolo, s.seguradora, c.duplicado_de::text"
                    " FROM pedido_seguradoras s JOIN pedidos_cadastro c ON c.id = s.pedido_id"
                    " ORDER BY s.criado_em, s.seguradora"
                )
            )
        ]


def _contar(owner_engine: Engine, tabela: str) -> int:
    with owner_engine.connect() as conn:
        return int(conn.execute(text(f"SELECT count(*) FROM {tabela}")).scalar_one())


# --- regra 6: união dos requisitos (sem banco) ---


def test_uniao_vale_o_mais_exigente() -> None:
    linhas = [{"seguradora": s, "requisitos": r} for s, r in REQUISITOS.items()]
    linhas.append({"seguradora": "zurich", "requisitos": {"campos": ["campo_novo", "foco"]}})
    campos, docs = uniao(linhas, ["excelsior", "bradesco"])
    assert campos == ["email", "susep", "whatsapp"]
    assert docs == [{"tipo": "contrato_social", "max": 3}]
    # campo que o formulário não conhece é ignorado; documento como texto vale max 1
    assert uniao(linhas, ["zurich"]) == (["foco"], [])
    assert uniao([{"seguradora": "a", "requisitos": {"documentos": ["rg"]}}], ["a"])[1] == [
        {"tipo": "rg", "max": 1}
    ]


def test_campo_invalido_exigido_e_d7() -> None:
    base = PedidoEntrada.model_validate(pedido())
    assert campo_invalido(base, ["email", "susep"]) is None
    assert campo_invalido(base.model_copy(update={"susep": "  "}), ["susep"]) == "susep"
    assert campo_invalido(base.model_copy(update={"foco": []}), ["foco"]) == "foco"
    # D7: ISS só com Simples = sim; exigido e sem Simples, não é cobrado
    sem_simples = base.model_copy(update={"simples": False, "aliquota_iss": None})
    assert campo_invalido(sem_simples, ["aliquota_iss"]) is None
    assert campo_invalido(base.model_copy(update={"simples": False}), []) == "aliquota_iss"


# --- criação ---


def test_pedido_cria_pares_token_so_hash_e_versao(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    r = portal.post("/publico/pedidos", json=pedido())
    assert r.status_code == 201, r.text
    corpo = r.json()
    assert set(corpo) == {"protocolo", "token"}
    assert len(corpo["token"]) == 43
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert CNPJ not in r.text and "exemplo.com" not in r.text
    assert [(p, s) for p, s, _ in _pares(owner_engine)] == [
        (corpo["protocolo"], "bradesco"),
        (corpo["protocolo"], "excelsior"),
    ]
    with owner_engine.connect() as conn:
        linha = conn.execute(
            text(
                "SELECT token_hash, requisitos_versao, token_expira_em > now() + interval '29 days'"
                " AS trinta FROM pedidos_cadastro"
            )
        ).one()
        historico = conn.execute(text("SELECT origem, para FROM pedido_historico")).all()
    assert bytes(linha.token_hash) == hashlib.sha256(corpo["token"].encode()).digest()
    assert linha.requisitos_versao == {"excelsior": 1, "bradesco": 1}  # regra 6
    assert linha.trinta
    assert sorted(historico) == [("portal", "pendente"), ("portal", "pendente")]


def test_reenvio_mesma_resposta_sem_par_novo_nada_antigo_muda(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    """Regras 3 e 4: duplicado só internamente; resposta do mesmo formato."""
    primeiro = portal.post("/publico/pedidos", json=pedido()).json()
    with owner_engine.connect() as conn:
        antes = conn.execute(text("SELECT * FROM pedido_dados_bancarios")).all()
    segundo = portal.post(
        "/publico/pedidos",
        json=pedido(
            seguradoras=("excelsior", "mapfre"),
            email="outro@exemplo.com",
            bancario={"banco_codigo": "001", "agencia": "1", "conta": "2", "digito": "3"},
        ),
    )
    assert segundo.status_code == 201
    assert set(segundo.json()) == {"protocolo", "token"}
    assert segundo.json()["protocolo"] != primeiro["protocolo"]
    pares = _pares(owner_engine)
    assert [(s, d is not None) for _, s, d in pares] == [
        ("bradesco", False),
        ("excelsior", False),
        ("mapfre", True),  # só a seguradora sem par ativo ganha par
    ]
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT * FROM pedido_dados_bancarios")).all()[:1] == antes
        assert (
            conn.execute(
                text("SELECT email FROM pedidos_cadastro WHERE protocolo = :p"),
                {"p": primeiro["protocolo"]},
            ).scalar_one()
            == "contato@exemplo.com"
        )


@pytest.mark.parametrize(
    ("mudar", "campo"),
    [
        ({"susep": None}, "susep"),  # exigido pela Excelsior (regra 6)
        ({"whatsapp": ""}, "whatsapp"),  # exigido pela Bradesco
        ({"simples": False}, "aliquota_iss"),  # D7
        ({"seguradoras": ["excelsior", "zurich"]}, "seguradoras"),  # sem configuração
        ({"cnpj": "11222333000182"}, "cnpj"),
        ({"bancario": {"pix_tipo": "cpf"}}, "bancario"),
        ({"email": "sem-arroba"}, "email"),
        ({"aceite": {"termo_versao": "v", "itens": ITENS[:3], "texto_sha256": "ab" * 32,
                     "seguradoras_ciencia": ["bradesco", "excelsior"]}}, "aceite.itens"),
        ({"aceite": {"termo_versao": "v", "itens": ITENS, "texto_sha256": "ab" * 32,
                     "seguradoras_ciencia": ["bradesco"]}}, "aceite.seguradoras_ciencia"),
        ({"cpf_socio": "12345678909"}, "corpo"),
    ],
)  # fmt: skip
def test_pedido_invalido_422_so_campo_nada_gravado(
    portal: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    mudar: dict[str, Any],
    campo: str,
) -> None:
    r = portal.post("/publico/pedidos", json=pedido(**mudar))
    assert r.status_code == 422
    assert r.json() == {"detail": {"campo": campo}}
    assert "12345678909" not in r.text and "sem-arroba" not in r.text
    assert _contar(owner_engine, "pedidos_cadastro") == 0


def test_pedido_exige_turnstile_e_origem(
    tenant: uuid.UUID, owner_engine: Engine, siteverify: list[dict[str, str]]
) -> None:
    sem_token = TestClient(app, headers={"Origin": PORTAL})
    assert sem_token.post("/publico/pedidos", json=pedido()).status_code == 403
    invalido = TestClient(app, headers={"Origin": PORTAL, "X-Turnstile-Token": "x"})
    assert invalido.post("/publico/pedidos", json=pedido()).status_code == 403
    outra_origem = TestClient(app, headers={"Origin": "https://evil.example", **TURNSTILE})
    assert outra_origem.post("/publico/pedidos", json=pedido()).status_code == 403
    assert _contar(owner_engine, "pedidos_cadastro") == 0


def test_pedido_turnstile_com_action_pedido(
    tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    vistos: list[str] = []

    def validar(_req: object, acao: str, _ip: str) -> None:
        vistos.append(acao)

    monkeypatch.setattr(rotas, "validar_turnstile", validar)
    TestClient(app, headers={"Origin": PORTAL}).post("/publico/pedidos", json=pedido())
    assert vistos == ["pedido"]


def test_pedido_limite_por_cnpj(portal: TestClient, tenant: uuid.UUID) -> None:
    codigos = [portal.post("/publico/pedidos", json=pedido()).status_code for _ in range(4)]
    assert codigos == [201, 201, 201, 429]
    assert portal.post("/publico/pedidos", json=pedido(cnpj=CNPJ_B)).status_code == 201


def test_pedido_503_sem_tenant(
    portal: TestClient, publico_engine: Engine, limpa_auth: None
) -> None:
    assert portal.post("/publico/pedidos", json=pedido()).status_code == 503


# --- link "completar" (regra 5, D8) ---


def _criar(portal: TestClient, **kw: Any) -> str:
    r = portal.post("/publico/pedidos", json=pedido(**kw))
    assert r.status_code == 201
    token: str = r.json()["token"]
    return token


def _completar(
    token: str, seguradoras: list[str], ciencia: list[str] | None = None
) -> dict[str, Any]:
    return {
        "token": token,
        "seguradoras": seguradoras,
        "aceite": {
            "termo_versao": "2026-12-08",
            "itens": ITENS,
            "texto_sha256": "cd" * 32,
            "seguradoras_ciencia": seguradoras if ciencia is None else ciencia,
        },
    }


def test_completar_ler_validade_e_documentos(portal: TestClient, tenant: uuid.UUID) -> None:
    token = _criar(portal)
    r = portal.post("/publico/completar/ler", json={"token": token})
    assert r.status_code == 200
    assert set(r.json()) == {"expira_em", "documentos"}
    assert r.json()["documentos"] == [{"tipo": "contrato_social", "max": 3}]
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    errado = portal.post("/publico/completar/ler", json={"token": "A" * 43})
    assert errado.json() == {"detail": {"campo": "token"}}
    assert portal.post("/publico/completar/ler", json={"token": "curto"}).status_code == 422


def test_completar_ler_atualiza_so_documentos_das_seguradoras_do_pedido(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE seguradora_config"
                " SET requisitos = jsonb_set(requisitos, '{documentos}', CAST(:d AS jsonb))"
                " WHERE seguradora = 'bradesco'"
            ),
            {"d": json.dumps([{"tipo": "contrato_social", "max": 3}, "cartao_cnpj"])},
        )
    token = _criar(portal, seguradoras=("excelsior",))

    def consultar() -> Any:
        resposta = portal.post("/publico/completar/ler", json={"token": token})
        assert resposta.status_code == 200
        return resposta.json()["documentos"]

    assert consultar() == [{"tipo": "contrato_social", "max": 1}]
    resposta = portal.post("/publico/completar", json=_completar(token, ["bradesco"]))
    assert resposta.status_code == 204
    assert consultar() == [{"tipo": "cartao_cnpj", "max": 1}, {"tipo": "contrato_social", "max": 3}]


def test_completar_token_revogado_ou_expirado(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    token = _criar(portal)
    for ajuste in ("token_revogado_em = now()", "token_expira_em = now() - interval '1 s'"):
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "UPDATE pedidos_cadastro SET token_revogado_em = NULL,"
                    " token_expira_em = now() + interval '1 day'"
                )
            )
            conn.execute(text(f"UPDATE pedidos_cadastro SET {ajuste}"))
        assert portal.post("/publico/completar/ler", json={"token": token}).status_code == 422
        r = portal.post("/publico/completar", json=_completar(token, ["mapfre"]))
        assert r.json() == {"detail": {"campo": "token"}}
    assert len(_pares(owner_engine)) == 2


def test_completar_adiciona_so_seguradora_nova_com_aceite(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    token = _criar(portal, seguradoras=("excelsior",))
    r = portal.post("/publico/completar", json=_completar(token, ["excelsior", "mapfre"]))
    assert r.status_code == 204
    assert r.headers["cache-control"] == "no-store"
    assert [s for _, s, _ in _pares(owner_engine)] == ["excelsior", "mapfre"]
    with owner_engine.connect() as conn:
        aceites = (
            conn.execute(text("SELECT seguradoras_ciencia FROM pedido_aceites ORDER BY aceito_em"))
            .scalars()
            .all()
        )
        versoes = conn.execute(text("SELECT requisitos_versao FROM pedidos_cadastro")).scalar_one()
        obs = conn.execute(
            text("SELECT origem, observacao FROM pedido_historico ORDER BY id DESC LIMIT 1")
        ).one()
    assert aceites == [["excelsior"], ["excelsior", "mapfre"]]
    assert versoes == {"excelsior": 1, "mapfre": 1}
    assert tuple(obs) == ("portal", "completar")
    # repetir não cria par duplicado e responde igual
    assert portal.post("/publico/completar", json=_completar(token, ["mapfre"])).status_code == 204
    assert len(_pares(owner_engine)) == 2


def test_completar_respeita_par_ativo_de_outro_pedido(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    _criar(portal, seguradoras=("mapfre",))
    token = _criar(portal, seguradoras=("excelsior",))
    assert portal.post("/publico/completar", json=_completar(token, ["mapfre"])).status_code == 204
    assert [s for _, s, _ in _pares(owner_engine)].count("mapfre") == 1


def test_completar_exige_ciencia_e_turnstile(
    tenant: uuid.UUID, owner_engine: Engine, portal: TestClient
) -> None:
    token = _criar(portal, seguradoras=("excelsior",))
    r = portal.post("/publico/completar", json=_completar(token, ["mapfre"], ciencia=[]))
    assert r.json() == {"detail": {"campo": "aceite.seguradoras_ciencia"}}
    sem_captcha = TestClient(app, headers={"Origin": PORTAL})
    assert (
        sem_captcha.post("/publico/completar", json=_completar(token, ["mapfre"])).status_code
        == 403
    )
    assert len(_pares(owner_engine)) == 1
    assert _contar(owner_engine, "pedido_aceites") == 1
