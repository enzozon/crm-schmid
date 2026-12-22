"""Spec 017f (F2b2): POST /publico/pedidos e link "completar" — regras 3–6 e 14, D7 e D8.

Só dados fictícios (CNPJ gerado, e-mail @exemplo.com). O siteverify é substituído; nada sai
para a rede.
"""

import hashlib
import json
import os
import threading
import time
import uuid
from typing import Any

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from app.main import app
from app.publico import cnpj as consulta_cnpj
from app.publico import rotas, seguranca
from app.publico.aceite import TERMO_VERSAO, sha256_aceite
from app.publico.config import get_publico_settings
from app.publico.db import get_publico_engine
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


def aceite(ciencia: list[str] | tuple[str, ...], **mudar: Any) -> dict[str, Any]:
    """Aceite com versão e hash do texto canônico (o nome exibido é o da tabela seguradoras)."""
    return {
        "termo_versao": TERMO_VERSAO,
        "itens": ITENS,
        "texto_sha256": sha256_aceite(s.capitalize() for s in ciencia),
        "seguradoras_ciencia": list(ciencia),
        **mudar,
    }


CONTA = {"banco_codigo": "341", "agencia": "0001", "conta": "12345", "digito": "6"}


def gerar_cpf(base: str) -> str:
    """9 dígitos fictícios + os 2 verificadores."""
    digitos = [int(c) for c in base]
    for _ in range(2):
        soma = sum(d * p for d, p in zip(digitos, range(len(digitos) + 1, 1, -1), strict=True))
        digitos.append(soma * 10 % 11 % 10)
    return "".join(map(str, digitos))


def socio(n: int = 1, **mudar: Any) -> dict[str, Any]:
    """Sócio fictício (spec 026); o 1º é o responsável com SUSEP."""
    d: dict[str, Any] = {
        "tipo": "com_susep" if n == 1 else "sem_susep",
        "responsavel": n == 1,
        "cpf": gerar_cpf(f"{n:03d}456789"),
        "nome": f"Socio Ficticio {n}",
        "nascimento": "1980-05-20",
        "rg": f"{n}234567",
        "rg_orgao": "SSP",
        "rg_uf": "ES",
        "rg_emissao": "2000-01-10",
        "quota": 5000,
        "celular": "27900000000",
        "email": f"socio{n}@exemplo.com",
        "cep": "29000000",
        "logradouro": "Rua Ficticia",
        "numero": "10",
        "bairro": "Centro",
        "cidade": "Cidade Ficticia",
        "uf": "ES",
        "susep": "SUSEP-PF-FICT" if n == 1 else None,
    }
    d.update(mudar)
    return d


COMPLEMENTO: dict[str, Any] = {
    "socios": [socio(1), socio(2)],
    "retem_inss": False,
    "outra_corretora": False,
}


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
        "bancario": CONTA,
        "aceite": aceite(seguradoras),
        **COMPLEMENTO,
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


def _conferir_hashes_gravados(owner_engine: Engine, ciencias: list[list[str]]) -> None:
    with owner_engine.connect() as conn:
        aceites = conn.execute(
            text("SELECT seguradoras_ciencia, texto_sha256 FROM pedido_aceites ORDER BY aceito_em")
        ).all()
    assert [r.seguradoras_ciencia for r in aceites] == ciencias
    for r in aceites:
        assert bytes(r.texto_sha256).hex() == sha256_aceite(
            codigo.capitalize() for codigo in r.seguradoras_ciencia
        )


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
    _conferir_hashes_gravados(owner_engine, [["excelsior", "bradesco"]])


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
        ({"bancario": {"pix_tipo": "cpf"}}, "banco_codigo"),  # só PIX: falta a conta
        ({"bancario": {**CONTA, "pix_tipo": "email", "pix_chave": "p@exemplo.com"}}, "corpo"),
        ({"bancario": {"pix_tipo": "email", "pix_chave": "p@exemplo.com"}}, "banco_codigo"),
        ({"bancario": {"banco_codigo": "341", "agencia": "1", "conta": "2"}}, "digito"),
        ({"bancario": {**CONTA, "conta": " "}}, "conta"),
        ({"bancario": {}}, "banco_codigo"),
        ({"email": "sem-arroba"}, "email"),
        ({"aceite": aceite(["bradesco", "excelsior"], itens=ITENS[:3])}, "aceite.itens"),
        ({"aceite": aceite(["bradesco"])}, "aceite.seguradoras_ciencia"),
        # regra 14: versão e hash têm de ser os do texto do servidor
        ({"aceite": aceite(["excelsior", "bradesco"], termo_versao="2026-01-01")}, "aceite"),
        ({"aceite": aceite(["excelsior", "bradesco"], texto_sha256="ab" * 32)}, "aceite"),
        ({"aceite": aceite(["bradesco", "excelsior"], texto_sha256=sha256_aceite(
            ["Excelsior", "Bradesco"]))}, "aceite"),  # Ciência fora da ordem exibida
        ({"aceite": aceite(["excelsior", "zurich"])}, "aceite.seguradoras_ciencia"),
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
        "aceite": aceite(seguradoras if ciencia is None else ciencia),
    }


def test_completar_ler_validade_e_documentos(portal: TestClient, tenant: uuid.UUID) -> None:
    token = _criar(portal)
    r = portal.post("/publico/completar/ler", json={"token": token})
    assert r.status_code == 200
    assert set(r.json()) == {
        "expira_em",
        "documentos",
        "socios",
        "faltam_dados",
        "socios_susep",
        "perguntas",
        "equipe",
    }
    assert (r.json()["socios"], r.json()["faltam_dados"], r.json()["socios_susep"]) == (
        2,
        False,
        [1],
    )
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    errado = portal.post("/publico/completar/ler", json={"token": "A" * 43})
    assert errado.json() == {"detail": {"campo": "token"}}
    assert portal.post("/publico/completar/ler", json={"token": "curto"}).status_code == 422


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
    r = portal.post("/publico/completar", json=_completar(token, ["mapfre", "excelsior"]))
    assert r.status_code == 204
    assert r.headers["cache-control"] == "no-store"
    assert [s for _, s, _ in _pares(owner_engine)] == ["excelsior", "mapfre"]
    with owner_engine.connect() as conn:
        versoes = conn.execute(text("SELECT requisitos_versao FROM pedidos_cadastro")).scalar_one()
        obs = conn.execute(
            text("SELECT origem, observacao FROM pedido_historico ORDER BY id DESC LIMIT 1")
        ).one()
    _conferir_hashes_gravados(owner_engine, [["excelsior"], ["mapfre", "excelsior"]])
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


# --- revisão do PR #132 ---


def test_aceite_hash_fixo_igual_ao_do_portal() -> None:
    """O mesmo hash está em portal/src/lib/cadastro.test.ts: os dois textos são idênticos."""
    assert sha256_aceite(["Excelsior", "Bradesco"]) == HASH_PORTAL


HASH_PORTAL = "77e74c43ea8e60b917823e9db91c16e3fbaa6269141fbe6ef6dc002abd16a7a9"


def test_completar_recusa_aceite_fora_do_texto_do_servidor(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine
) -> None:
    token = _criar(portal, seguradoras=("excelsior",))
    corpo = _completar(token, ["mapfre"])
    for mudar in ({"texto_sha256": "cd" * 32}, {"termo_versao": "2026-01-01"}):
        errado = {**corpo, "aceite": {**corpo["aceite"], **mudar}}
        r = portal.post("/publico/completar", json=errado)
        assert r.json() == {"detail": {"campo": "aceite"}}
    assert len(_pares(owner_engine)) == 1


def test_matriz_mudou_entre_validar_e_gravar_503_nada_gravado(
    portal: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regra 6: a versão gravada é a validada; se a matriz mudou no meio, nada é gravado."""
    original = rotas._requisitos

    def e_muda(db: Any) -> list[dict[str, object]]:
        linhas = original(db)
        with owner_engine.begin() as conn:  # outra transação confirma uma matriz nova
            conn.execute(text("UPDATE seguradora_config SET versao = versao + 1"))
        return linhas

    monkeypatch.setattr(rotas, "_requisitos", e_muda)
    r = portal.post("/publico/pedidos", json=pedido())
    assert r.status_code == 503 and r.headers["retry-after"] == "1"
    assert _contar(owner_engine, "pedidos_cadastro") == 0
    monkeypatch.setattr(rotas, "_requisitos", original)
    assert portal.post("/publico/pedidos", json=pedido()).status_code == 201
    with owner_engine.connect() as conn:
        versoes = conn.execute(text("SELECT requisitos_versao FROM pedidos_cadastro")).scalar_one()
    assert versoes == {"excelsior": 2, "bradesco": 2}


@pytest.mark.parametrize("expirar", [False, True], ids=["revogacao", "expiracao"])
def test_complemento_revalida_token_apos_esperar_a_linha(
    portal: TestClient, tenant: uuid.UUID, owner_engine: Engine, expirar: bool
) -> None:
    """O token pode ser revogado ou expirar enquanto o complemento aguarda a linha."""
    token = _criar(portal, seguradoras=("excelsior",))
    if expirar:
        with owner_engine.begin() as conn:
            conn.execute(
                text("UPDATE pedidos_cadastro SET token_expira_em = now() + interval '3 s'")
            )
    respostas: list[Any] = []
    conn = owner_engine.connect()
    try:
        transacao = conn.begin()
        if expirar:
            conn.execute(text("SELECT id FROM pedidos_cadastro FOR UPDATE"))
        else:
            conn.execute(text("UPDATE pedidos_cadastro SET token_revogado_em = now()"))
        outra = threading.Thread(
            target=lambda: respostas.append(
                portal.post("/publico/completar", json=_completar(token, ["mapfre"]))
            )
        )
        bloqueador = conn.execute(text("SELECT pg_backend_pid()")).scalar_one()
        espera = text(
            "SELECT EXISTS (SELECT 1 FROM pg_locks"
            " WHERE NOT granted AND :bloqueador = ANY(pg_blocking_pids(pid)))"
        )
        outra.start()
        for _ in range(100):  # até o complemento esperar pela linha travada
            with owner_engine.connect() as olhar:
                if olhar.execute(espera, {"bloqueador": bloqueador}).scalar_one():
                    break
            time.sleep(0.05)
        else:
            pytest.fail("o complemento não esperou pela linha do pedido")
        if expirar:
            segundos = conn.execute(
                text(
                    "SELECT extract(epoch FROM token_expira_em - clock_timestamp())"
                    " FROM pedidos_cadastro"
                )
            ).scalar_one()
            assert segundos > 0
            conn.execute(text("SELECT pg_sleep(:tempo)"), {"tempo": float(segundos) + 0.05})
        transacao.commit()
    finally:
        conn.close()
    outra.join(10)
    assert respostas[0].status_code == 422
    assert respostas[0].json() == {"detail": {"campo": "token"}}
    assert len(_pares(owner_engine)) == 1
    assert _contar(owner_engine, "pedido_aceites") == 1


def test_privacidade_em_toda_resposta_do_publico(
    portal: TestClient, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    """no-store e no-referrer também em 422, 403, 429, 503, 413, 404 e no preflight."""
    respostas = [
        portal.post("/publico/completar/ler", json={"token": "curto"}),  # 422 do parser
        portal.post("/publico/completar/ler", json={"token": "A" * 43}),  # 422 do banco
        TestClient(app).post("/publico/completar/ler", json={"token": "A" * 43}),  # 403
        portal.post("/publico/pedidos", content=b"x" * 17000),  # 413
        portal.get("/publico/nada"),  # 404
        portal.options(
            "/publico/pedidos",
            headers={"Access-Control-Request-Method": "POST"},
        ),  # preflight
    ]
    for _ in range(20):
        portal.post("/publico/completar/ler", json={"token": "A" * 43})
    respostas.append(portal.post("/publico/completar/ler", json={"token": "A" * 43}))  # 429
    monkeypatch.setattr(rotas, "_requisitos", _indisponivel)
    respostas.append(portal.post("/publico/pedidos", json=pedido()))  # 503
    assert [r.status_code for r in respostas] == [422, 422, 403, 413, 404, 200, 429, 503]
    for r in respostas:
        assert r.headers["cache-control"] == "no-store"
        assert r.headers["referrer-policy"] == "no-referrer"


def _indisponivel(_db: Any) -> list[dict[str, object]]:
    raise HTTPException(503, detail="portal_indisponivel")


def test_completar_turnstile_producao_exige_action_e_hostname(
    tenant: uuid.UUID,
    owner_engine: Engine,
    portal: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token = _criar(portal, seguradoras=("excelsior",))
    resposta: dict[str, Any] = {}
    monkeypatch.setattr(seguranca, "_siteverify", lambda _d: {"success": True, **resposta})
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("TURNSTILE_SECRET_KEY", "segredo-ficticio")
    get_publico_settings.cache_clear()
    try:
        cliente = TestClient(app, headers={"Origin": "https://tschmid.com.br", **TURNSTILE})
        for hostname, action in (
            ("tschmid.com.br", "pedido"),
            ("tschmid.com.br", None),
            ("outro.exemplo.test", "completar"),
        ):
            resposta.update(hostname=hostname, action=action)
            r = cliente.post("/publico/completar", json=_completar(token, ["mapfre"]))
            assert r.status_code == 403
        assert len(_pares(owner_engine)) == 1
        resposta.update(hostname="hero.tschmid.com.br", action="completar")
        r = cliente.post("/publico/completar", json=_completar(token, ["mapfre"]))
        assert r.status_code == 204
    finally:
        monkeypatch.undo()
        get_publico_settings.cache_clear()
    assert len(_pares(owner_engine)) == 2


@pytest.mark.parametrize(
    ("susep", "detalhe"),
    [
        (
            ("FICT-1", "CANCELADO"),
            {"campo": "cnpj", "codigo": "susep_inativa", "situacao": "CANCELADO"},
        ),
        (
            ("FICT-1", "SUSPENSO"),
            {"campo": "cnpj", "codigo": "susep_inativa", "situacao": "SUSPENSO"},
        ),
        (None, {"campo": "cnpj", "codigo": "susep_nao_encontrada"}),
    ],
)
def test_susep_inativa_ou_ausente_422_nada_gravado(
    portal: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    susep: object,
    detalhe: dict[str, str],
) -> None:
    monkeypatch.setattr(consulta_cnpj, "situacao_susep", lambda _c: susep)
    r = portal.post("/publico/pedidos", json=pedido())
    assert r.status_code == 422
    assert r.json() == {"detail": detalhe}
    assert CNPJ not in r.text and "FICT-1" not in r.text
    assert _contar(owner_engine, "pedidos_cadastro") == 0


@pytest.mark.parametrize(
    ("susep", "revisar"),
    [
        (("FICT-1", "ATIVA"), False),
        (("FICT-1", "Ativo"), False),  # caixa e acento normalizados na comparação
        (("FICT-1", "ativa"), False),
        ("indisponivel", True),
    ],
)
def test_susep_ativa_ou_indisponivel_passa(
    portal: TestClient,
    tenant: uuid.UUID,
    owner_engine: Engine,
    monkeypatch: pytest.MonkeyPatch,
    susep: object,
    revisar: bool,
) -> None:
    """SUSEP fora do ar não barra: o pedido sai marcado para a equipe conferir."""
    consultados: list[str] = []

    def falsa(cnpj: str) -> object:
        # a consulta (até 5 s) não segura conexão do banco
        engine = get_publico_engine()
        assert engine is not None and engine.pool.checkedout() == 0  # type: ignore[attr-defined]
        consultados.append(cnpj)
        return susep

    monkeypatch.setattr(consulta_cnpj, "situacao_susep", falsa)
    r = portal.post("/publico/pedidos", json=pedido())
    assert r.status_code == 201, r.text
    assert consultados == [CNPJ]
    with owner_engine.connect() as conn:
        falhou = conn.execute(text("SELECT autopreenchimento_falhou FROM pedidos_cadastro")).one()
    assert falhou[0] is revisar


def test_uniao_ignora_comprovante_de_endereco() -> None:
    """A inscrição municipal serve de comprovante: o requisito da configuração é descartado."""
    linhas = [
        {
            "seguradora": "excelsior",
            "requisitos": {
                "documentos": ["comprovante_endereco", {"tipo": "contrato_social", "max": 10}]
            },
        }
    ]
    _campos, documentos = uniao(linhas, ["excelsior"])
    assert documentos == [{"tipo": "contrato_social", "max": 10}]
