"""Spec 017m: editar dados do pedido de cadastro no CRM (dados fictícios)."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from threading import Barrier, BrokenBarrierError
from typing import Any
from uuid import UUID, uuid4

import pytest
from sqlalchemy import Engine, text

from app.cadastros import rotas
from app.publico import cep as consulta_cep
from tests.conftest import novo_cliente
from tests.test_cadastro_api import CONTA, EMAIL, PIX
from tests.test_cadastro_api import cadastro as cadastro
from tests.test_cadastro_db import CNPJ_A
from tests.test_carteira_db import inserir_corretor
from tests.test_expurgo import _envelhecer, _vence
from tests.test_logs import Captura
from tests.test_logs import logs as logs
from tests.test_producao_api import entrar
from tests.test_producao_db import Pessoa
from tests.test_producao_db import equipe as equipe

BASE = "/cadastros/pedidos"
NOVO_EMAIL = "novo-ficticio@exemplo.test"
NOVA_CONTA = "98765"
PIX_UUID = "123e4567-e89b-12d3-a456-426614174000"
ENDERECO = {
    "cep": "01001-000",
    "logradouro": "Praça Fictícia",
    "numero": "100",
    "bairro": "Centro",
    "cidade": "São Paulo",
    "uf": "sp",
}
BANCO = {"banco_codigo": "001", "agencia": "1234", "conta": NOVA_CONTA, "digito": "7"}


def pedido_db(owner_engine: Engine, pedido: UUID) -> dict[str, Any]:
    with owner_engine.connect() as conn:
        return dict(
            conn.execute(text("SELECT * FROM pedidos_cadastro WHERE id = :p"), {"p": pedido})
            .mappings()
            .one()
        )


def auditoria(owner_engine: Engine, pedido: UUID) -> list[tuple[str, list[str] | None, UUID]]:
    with owner_engine.connect() as conn:
        return [
            (linha.acao, linha.campos, linha.usuario_id)
            for linha in conn.execute(
                text(
                    "SELECT acao, campos, usuario_id FROM auditoria_cadastro"
                    " WHERE pedido_id = :p AND acao LIKE 'editar_%' ORDER BY id"
                ),
                {"p": pedido},
            )
        ]


def test_edita_endereco_contato_e_audita_so_nomes(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    pedido = cadastro[0]
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        resposta = cliente.patch(
            f"{BASE}/{pedido}",
            json=ENDERECO | {"email": NOVO_EMAIL, "telefone": "(11) 3000-0000", "complemento": ""},
        )
        assert resposta.status_code == 200, resposta.text
        assert resposta.json() == {
            "campos_alterados": sorted([*ENDERECO, "email", "telefone"]),
        }
        # mesma edição de novo: nada muda e nada é auditado
        igual = cliente.patch(f"{BASE}/{pedido}", json={"email": NOVO_EMAIL})
        assert igual.json() == {"campos_alterados": []}
        detalhe = cliente.get(f"{BASE}/{pedido}").json()
    assert detalhe["cep"] == "01001000"
    assert detalhe["uf"] == "SP"
    assert detalhe["email"] == NOVO_EMAIL
    assert detalhe["complemento"] is None
    assert detalhe["cnpj"] == CNPJ_A
    registros = auditoria(owner_engine, pedido)
    assert len(registros) == 1
    acao, campos, usuario = registros[0]
    assert (acao, usuario) == ("editar_pedido", equipe["administrativo"].id)
    assert campos == sorted([*ENDERECO, "email", "telefone"])
    assert all(valor not in str(registros) for valor in (NOVO_EMAIL, "01001", "Centro"))


def test_simples_e_iss(cadastro: tuple[UUID, UUID], equipe: dict[str, Pessoa]) -> None:
    rota = f"{BASE}/{cadastro[0]}"
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        sem_simples = cliente.patch(rota, json={"aliquota_iss": 2})
        assert sem_simples.status_code == 422
        assert sem_simples.json() == {"detail": {"campo": "aliquota_iss"}}
        ok = cliente.patch(rota, json={"simples": True, "aliquota_iss": 2.5})
        assert ok.json() == {"campos_alterados": ["aliquota_iss", "simples"]}
        # tirar o Simples com ISS gravado viola o D7
        assert cliente.patch(rota, json={"simples": False}).status_code == 422
        limpo = cliente.patch(rota, json={"simples": False, "aliquota_iss": None})
        assert limpo.json() == {"campos_alterados": ["aliquota_iss", "simples"]}


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("cep", "1234"),
        ("cep", "01001-00a"),
        ("uf", "S"),
        ("email", "sem-arroba.test"),
        ("telefone", "123"),
        ("whatsapp", "(11) 9abc"),
        ("numero", "x" * 201),
    ],
)
def test_validacao_igual_ao_portal(
    cadastro: tuple[UUID, UUID],
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    campo: str,
    valor: str,
) -> None:
    antes = pedido_db(owner_engine, cadastro[0])
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        resposta = cliente.patch(f"{BASE}/{cadastro[0]}", json={"cep": "01001000", campo: valor})
    assert resposta.status_code == 422
    assert valor not in resposta.text
    if campo != "numero":  # o limite de tamanho é do pydantic
        assert resposta.json() == {"detail": {"campo": campo}}
    assert pedido_db(owner_engine, cadastro[0]) == antes
    assert auditoria(owner_engine, cadastro[0]) == []


@pytest.mark.parametrize("travado", ["cnpj", "razao_social", "origem"])
def test_cnpj_e_razao_social_travados(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa], travado: str
) -> None:
    antes = pedido_db(owner_engine, cadastro[0])
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        resposta = cliente.patch(
            f"{BASE}/{cadastro[0]}", json={"numero": "1", travado: "Outra Fictícia"}
        )
    assert resposta.status_code == 422
    assert pedido_db(owner_engine, cadastro[0]) == antes


def test_permissoes_por_papel_e_tenant(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    pedido = cadastro[0]
    comercial = equipe["comercial"]
    with owner_engine.begin() as conn:
        corretor_id = inserir_corretor(conn, comercial.tenant, comercial.id, "100000001")
    corretor = Pessoa(
        owner_engine, comercial.tenant, "corretor@exemplo.test", "corretor", corretor_id
    )
    antes = pedido_db(owner_engine, pedido)
    with novo_cliente() as cliente:
        for pessoa in (comercial, corretor):
            entrar(cliente, pessoa)
            assert cliente.patch(f"{BASE}/{pedido}", json={"numero": "1"}).status_code == 403
            assert cliente.put(f"{BASE}/{pedido}/bancarios", json=BANCO).status_code == 403
            assert (
                cliente.patch(f"{BASE}/{pedido}/bancarios", json={"conta": NOVA_CONTA}).status_code
                == 403
            )
            assert cliente.get(f"{BASE}/{pedido}/bancarios/mascarados").status_code == 403
            assert cliente.get("/cadastros/cep/01001000").status_code == 403
        entrar(cliente, equipe["gestor_t2"])
        for alvo in (pedido, uuid4()):
            assert cliente.patch(f"{BASE}/{alvo}", json={"numero": "1"}).status_code == 404
            assert cliente.put(f"{BASE}/{alvo}/bancarios", json=BANCO).status_code == 404
            assert (
                cliente.patch(f"{BASE}/{alvo}/bancarios", json={"conta": NOVA_CONTA}).status_code
                == 404
            )
            assert cliente.get(f"{BASE}/{alvo}/bancarios/mascarados").status_code == 404
    assert pedido_db(owner_engine, pedido) == antes
    assert auditoria(owner_engine, pedido) == []


def test_bancarios_mascarados_troca_e_auditoria(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa], logs: Captura
) -> None:
    pedido = cadastro[0]
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        mascarado = cliente.get(f"{BASE}/{pedido}/bancarios/mascarados")
        assert mascarado.status_code == 200
        assert mascarado.json() == {
            "banco_codigo": "000",
            "agencia": "•••00",
            "conta": "•••23",
            "digito": "•••",
            "pix_tipo": "aleatoria",
            "pix_chave": "•••23",
            "agencia_digito": None,
        }
        assert CONTA not in mascarado.text and PIX not in mascarado.text
        incompleto = cliente.put(
            f"{BASE}/{pedido}/bancarios", json={"banco_codigo": "001", "agencia": "1"}
        )
        assert incompleto.status_code == 422
        assert [e["loc"] for e in incompleto.json()["detail"]] == [
            ["body", "conta"],
            ["body", "digito"],
        ]
        pix = cliente.put(
            f"{BASE}/{pedido}/bancarios", json={"pix_tipo": "aleatoria", "pix_chave": PIX_UUID}
        )
        assert pix.status_code == 422
        troca = cliente.put(f"{BASE}/{pedido}/bancarios", json=BANCO)
        assert troca.status_code == 200, troca.text
        assert troca.json()["campos_alterados"] == [
            "agencia",
            "banco_codigo",
            "conta",
            "digito",
            "pix_chave",
            "pix_tipo",
        ]
    with owner_engine.connect() as conn:
        banco = conn.execute(
            text("SELECT * FROM pedido_dados_bancarios WHERE pedido_id = :p"), {"p": pedido}
        ).one()
    assert (banco.banco_codigo, banco.pix_tipo, banco.pix_chave) == ("001", None, None)
    registros = auditoria(owner_engine, pedido)
    assert [r[0] for r in registros] == ["editar_bancarios"]
    assert all(v not in str(registros) for v in (NOVA_CONTA, PIX_UUID, "1234"))
    assert all(v not in logs.texto for v in (NOVA_CONTA, PIX_UUID, CONTA, PIX, EMAIL))


def test_edita_so_a_conta_preservando_os_outros_dados(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa], logs: Captura
) -> None:
    pedido = cadastro[0]
    url = f"{BASE}/{pedido}/bancarios"
    with owner_engine.begin() as conn:  # conta e PIX juntos, como nos pedidos antigos
        conn.execute(
            text(
                "UPDATE pedido_dados_bancarios SET banco_codigo = '001', agencia = '1234',"
                " conta = :c, digito = '7', agencia_digito = 'X', pix_tipo = 'aleatoria',"
                " pix_chave = :pix WHERE pedido_id = :p"
            ),
            {"c": NOVA_CONTA, "pix": PIX_UUID, "p": pedido},
        )
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        antes = cliente.get(url).json()
        resposta = cliente.patch(url, json={"conta": "99988001"})
        assert resposta.status_code == 200, resposta.text
        assert resposta.json() == {"campos_alterados": ["conta"]}
        assert antes["pix_chave"] == PIX_UUID
        assert cliente.get(url).json() == {**antes, "conta": "99988001"}
        assert cliente.patch(url, json={"conta": "99988001"}).json() == {"campos_alterados": []}
        invalido = cliente.patch(url, json={"agencia_digito": "valor-ficticio-invalido"})
        assert invalido.status_code == 422
        assert "valor-ficticio-invalido" not in invalido.text
    edicoes = auditoria(owner_engine, pedido)
    assert [e[:2] for e in edicoes] == [
        ("editar_bancarios", ["conta"]),
        ("editar_bancarios", None),  # mesmos dados: reinicia o prazo de guarda (#514)
    ]
    assert all(valor not in logs.texto for valor in ("99988001", NOVA_CONTA, PIX_UUID))


def so_pix(owner_engine: Engine, pedido: UUID) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE pedido_dados_bancarios SET banco_codigo = NULL, agencia = NULL,"
                " conta = NULL, digito = NULL, agencia_digito = NULL, pix_chave = :pix"
                " WHERE pedido_id = :p"
            ),
            {"p": pedido, "pix": PIX_UUID},  # o PIX da fixture não passa na validação do banco
        )


def pix_valido(owner_engine: Engine, pedido: UUID) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE pedido_dados_bancarios SET pix_chave = :pix WHERE pedido_id = :p"),
            {"p": pedido, "pix": PIX_UUID},
        )


@pytest.mark.parametrize(
    ("corpo", "falta"),
    [
        ({"conta": "555"}, "banco_codigo"),
        ({"agencia_digito": "X"}, "banco_codigo"),
        ({"banco_codigo": "001", "conta": "555"}, "agencia"),
        ({"banco_codigo": "001", "agencia": "1234", "digito": "7"}, "conta"),
        ({"banco_codigo": "001", "agencia": "1234", "conta": "555"}, "digito"),
    ],
)
def test_pedido_so_pix_nao_grava_conta_incompleta(
    cadastro: tuple[UUID, UUID],
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    corpo: dict[str, str],
    falta: str,
) -> None:
    pedido = cadastro[0]
    so_pix(owner_engine, pedido)
    url = f"{BASE}/{pedido}/bancarios"
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        antes = cliente.get(url).json()
        resposta = cliente.patch(url, json=corpo)
        assert resposta.status_code == 422, resposta.text
        assert resposta.json() == {"detail": {"campo": falta}}
        assert cliente.get(url).json() == antes
        # sem tocar na conta, o pedido só PIX continua editável
        assert cliente.patch(f"{BASE}/{pedido}", json={"numero": "1"}).status_code == 200
        assert cliente.patch(url, json={}).json() == {"campos_alterados": []}
    assert [r[0] for r in auditoria(owner_engine, pedido)] == ["editar_pedido"]


def test_patches_simultaneos_nao_perdem_campo(
    cadastro: tuple[UUID, UUID],
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pix_valido(owner_engine, cadastro[0])
    url = f"{BASE}/{cadastro[0]}/bancarios"
    # Sem a trava, as duas leituras se encontram aqui e a segunda gravação apaga a primeira.
    # Com a trava, a segunda nem chega a ler: a primeira desiste da barreira e grava.
    barreira = Barrier(2)
    original = rotas._ler_bancarios

    def ler(*args: Any) -> Any:
        dados = original(*args)
        with suppress(BrokenBarrierError):
            barreira.wait(timeout=2)
        return dados

    with novo_cliente() as um, novo_cliente() as dois:
        entrar(um, equipe["gestor"])
        entrar(dois, equipe["administrativo"])
        monkeypatch.setattr(rotas, "_ler_bancarios", ler)
        with ThreadPoolExecutor(2) as fios:
            respostas = [
                fios.submit(um.patch, url, json={"conta": NOVA_CONTA}),
                fios.submit(dois.patch, url, json={"agencia": "4321"}),
            ]
            assert [r.result().status_code for r in respostas] == [200, 200]
        monkeypatch.undo()
        final = um.get(url).json()
    assert (final["conta"], final["agencia"]) == (NOVA_CONTA, "4321")


@pytest.mark.parametrize("metodo", ["put", "patch"])
def test_reinformar_os_mesmos_bancarios_reinicia_o_prazo(
    cadastro: tuple[UUID, UUID],
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    metodo: str,
) -> None:
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    pedido = cadastro[0]
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        url = f"{BASE}/{pedido}/bancarios"
        assert cliente.put(url, json=BANCO).status_code == 200
        _envelhecer(owner_engine, pedido, "13 months")
        assert _vence(owner_engine) == 1
        igual = getattr(cliente, metodo)(url, json=BANCO)
        assert (igual.status_code, igual.json()) == (200, {"campos_alterados": []})
    registros = auditoria(owner_engine, pedido)
    assert registros[-1] == ("editar_bancarios", None, equipe["administrativo"].id)
    assert _vence(owner_engine) == 0


def test_pedido_sem_bancarios(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    pedido = cadastro[0]
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM pedido_dados_bancarios WHERE pedido_id = :p"), {"p": pedido})
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        assert cliente.get(f"{BASE}/{pedido}/bancarios/mascarados").json() is None
        criado = cliente.put(f"{BASE}/{pedido}/bancarios", json=BANCO)
        assert criado.json() == {"campos_alterados": ["agencia", "banco_codigo", "conta", "digito"]}


@pytest.mark.parametrize("situacao", ["pendente", "rodando"])
def test_robo_em_execucao_bloqueia(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa], situacao: str
) -> None:
    pedido, par = cadastro
    with owner_engine.begin() as conn:
        conn.execute(
            text("""
                INSERT INTO robo_execucoes (tenant_id, par_id, situacao, trava_dono, trava_ate)
                VALUES (:t, :par, :s,
                        CASE WHEN :s = 'rodando' THEN gen_random_uuid() END,
                        CASE WHEN :s = 'rodando' THEN now() + interval '5 minutes' END)
            """),
            {"t": equipe["gestor"].tenant, "par": par, "s": situacao},
        )
    antes = pedido_db(owner_engine, pedido)
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        for resposta in (
            cliente.patch(f"{BASE}/{pedido}", json={"numero": "1"}),
            cliente.put(f"{BASE}/{pedido}/bancarios", json=BANCO),
            cliente.patch(f"{BASE}/{pedido}/bancarios", json={"conta": NOVA_CONTA}),
        ):
            assert resposta.status_code == 409
            assert resposta.json() == {"detail": "robo_em_execucao"}
    assert pedido_db(owner_engine, pedido) == antes


@pytest.mark.parametrize(
    ("rota", "metodo", "corpo"),
    [
        ("", "patch", {"numero": "200"}),
        ("", "patch", {"foco": ["Automóvel Individual"]}),
        ("/bancarios", "put", BANCO),
    ],
)
def test_edicao_invalida_previa_pronta(
    cadastro: tuple[UUID, UUID],
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    rota: str,
    metodo: str,
    corpo: dict[str, str | list[str]],
) -> None:
    pedido, par = cadastro
    tenant = equipe["gestor"].tenant
    hash_previa = b"\x11" * 32
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE pedido_seguradoras SET status = 'pronto_para_envio' WHERE id = :p"),
            {"p": par},
        )
        conn.execute(text("UPDATE seguradora_config SET envio_real_ativo = true"))
        conn.execute(
            text(
                "INSERT INTO robo_canario_execucoes"
                " (tenant_id, seguradora, situacao, etapa1_ok, fixtures_ok)"
                " VALUES (:t, 'excelsior', 'ok', true, true)"
            ),
            {"t": tenant},
        )
        previa = conn.execute(
            text("""
                INSERT INTO robo_execucoes (tenant_id, par_id, situacao, previa, dados_sha256,
                    previa_sha256, config_versao, expira_em)
                VALUES (:t, :par, 'previa_pronta', '[]', robo_dados_sha256(:t, :par), :h, 1,
                        now() + interval '1 hour')
                RETURNING id
            """),
            {"t": tenant, "par": par, "h": hash_previa},
        ).scalar_one()

    def motivo() -> str | None:
        with owner_engine.connect() as conn:
            resultado: str | None = conn.execute(
                text("SELECT robo_motivo_finalizar(:t, :e, :h)"),
                {"t": tenant, "e": previa, "h": hash_previa},
            ).scalar_one()
            return resultado

    assert motivo() is None
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        editar = getattr(cliente, metodo)(f"{BASE}/{pedido}{rota}", json=corpo)
        assert editar.status_code == 200, editar.text
        confirmar = cliente.post(
            f"/cadastros/pares/{par}/robo/confirmar",
            json={"execucao_previa_id": str(previa), "previa_hash": hash_previa.hex()},
        )
    assert motivo() == "hash_divergente"
    assert confirmar.status_code == 409
    assert confirmar.json() == {"detail": "hash_divergente"}


def test_cep_reaproveita_consulta_do_portal(
    equipe: dict[str, Pessoa], monkeypatch: pytest.MonkeyPatch
) -> None:
    respostas: dict[str, consulta_cep.Resultado] = {
        "01001000": consulta_cep.CepSaida(
            cep="01001000", logradouro="Praça Fictícia", bairro="Sé", cidade="São Paulo", uf="SP"
        ),
        "99999999": "ausente",
        "88888888": "falha",
    }

    async def falsa(cep: str) -> consulta_cep.Resultado:
        return respostas[cep]

    monkeypatch.setattr(consulta_cep, "consultar", falsa)
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        ok = cliente.get("/cadastros/cep/01001000")
        assert ok.status_code == 200
        assert ok.json()["cidade"] == "São Paulo"
        assert cliente.get("/cadastros/cep/99999999").status_code == 404
        assert cliente.get("/cadastros/cep/88888888").status_code == 503
        assert cliente.get("/cadastros/cep/123").status_code == 422


def test_foco_multicalculo_e_producao(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    rota = f"{BASE}/{cadastro[0]}"
    perfil = {"foco": ["Auto", "Frota"], "multicalculo": ["Sim"], "producao_ano": 1234.5}
    with novo_cliente() as cliente:
        entrar(cliente, equipe["administrativo"])
        ok = cliente.patch(rota, json=perfil)
        assert ok.status_code == 200, ok.text
        assert ok.json() == {"campos_alterados": ["foco", "multicalculo", "producao_ano"]}
        linha = pedido_db(owner_engine, cadastro[0])
        assert linha["foco"] == ["Auto", "Frota"]
        assert linha["multicalculo"] == ["Sim"]
        assert float(linha["producao_ano"]) == 1234.5
        # igual: nada muda; ausente não mexe
        assert cliente.patch(rota, json=perfil).json() == {"campos_alterados": []}
        assert cliente.patch(rota, json={"numero": "9"}).json() == {"campos_alterados": ["numero"]}
        assert pedido_db(owner_engine, cadastro[0])["foco"] == ["Auto", "Frota"]
        # lista vazia e null apagam
        apaga = cliente.patch(rota, json={"foco": [], "multicalculo": [], "producao_ano": None})
        assert apaga.json() == {"campos_alterados": ["foco", "multicalculo", "producao_ano"]}
    linha = pedido_db(owner_engine, cadastro[0])
    assert (linha["foco"], linha["multicalculo"], linha["producao_ano"]) == ([], [], None)
    registros = auditoria(owner_engine, cadastro[0])
    assert all("Frota" not in str(r) and "1234" not in str(r) for r in registros)


@pytest.mark.parametrize(
    ("campo", "valor"),
    [
        ("foco", ["x"] * 21),
        ("foco", ["y" * 101]),
        ("multicalculo", ["x"] * 21),
        ("producao_ano", -1),
        ("foco", "Auto"),
    ],
)
def test_perfil_invalido(
    cadastro: tuple[UUID, UUID],
    owner_engine: Engine,
    equipe: dict[str, Pessoa],
    campo: str,
    valor: Any,
) -> None:
    antes = pedido_db(owner_engine, cadastro[0])
    with novo_cliente() as cliente:
        entrar(cliente, equipe["gestor"])
        resposta = cliente.patch(f"{BASE}/{cadastro[0]}", json={campo: valor})
    assert resposta.status_code == 422
    assert pedido_db(owner_engine, cadastro[0]) == antes


def test_perfil_papel_e_tenant(
    cadastro: tuple[UUID, UUID], owner_engine: Engine, equipe: dict[str, Pessoa]
) -> None:
    antes = pedido_db(owner_engine, cadastro[0])
    corpo = {"foco": ["Auto"], "multicalculo": ["Sim"], "producao_ano": 10}
    with novo_cliente() as cliente:
        entrar(cliente, equipe["comercial"])
        assert cliente.patch(f"{BASE}/{cadastro[0]}", json=corpo).status_code == 403
        entrar(cliente, equipe["gestor_t2"])
        assert cliente.patch(f"{BASE}/{cadastro[0]}", json=corpo).status_code == 404
    assert pedido_db(owner_engine, cadastro[0]) == antes
