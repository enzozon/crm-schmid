"""Spec 006 no banco: isolamento por carteira como crm_app, identidade só por app.sessao,
dados bancários auditados, interações e anonimização. Só dados fictícios (CPF/CNPJ gerados)."""

import subprocess
import time
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from app import cli
from app.auth.seguranca import hash_token
from tests.conftest import criar_inquilino, criar_sessao, criar_usuario, exige_crm_auth

BACKEND = Path(__file__).resolve().parent.parent


def gerar_cpf(base: str) -> str:
    digitos = [int(c) for c in base]
    for _ in range(2):
        soma = sum(d * p for d, p in zip(digitos, range(len(digitos) + 1, 1, -1), strict=True))
        digitos.append(soma * 10 % 11 % 10)
    return "".join(map(str, digitos))


def gerar_cnpj(base: str) -> str:
    digitos = [int(c) for c in base]
    for pesos in ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]):
        resto = sum(d * p for d, p in zip(digitos, pesos, strict=True)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    return "".join(map(str, digitos))


def test_geradores_conferem_com_o_banco(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        assert conn.execute(
            text("SELECT cpf_valido(:a) AND cnpj_valido(:b)"),
            {"a": gerar_cpf("123456789"), "b": gerar_cnpj("112223330001")},
        ).scalar_one()
        assert gerar_cpf("123456789") == "12345678909"
        assert gerar_cnpj("112223330001") == "11222333000181"
        invalidos = conn.execute(
            text(
                "SELECT cpf_valido('12345678900'), cpf_valido('11111111111'),"
                " cnpj_valido('11222333000180'), cnpj_valido('00000000000000'),"
                " cpf_valido('123.456.789-09')"
            )
        ).one()
        assert not any(invalidos)


def contexto(conn: Connection, tenant: uuid.UUID, token: str | None) -> None:
    """O que usuario_atual fixa (SET LOCAL); só app.sessao conta para a identidade."""
    conn.execute(
        text("SELECT set_config('app.tenant', :t, true), set_config('app.sessao', :s, true)"),
        {"t": str(tenant), "s": hash_token(token).hex() if token else ""},
    )


class Pessoa:
    def __init__(
        self,
        owner_engine: Engine,
        tenant: uuid.UUID,
        email: str,
        papel: str,
        corretor_id: uuid.UUID | None = None,
    ) -> None:
        self.tenant = tenant
        self.id = criar_usuario(owner_engine, tenant, email, papel, corretor_id=corretor_id)
        self.token = criar_sessao(owner_engine, tenant, self.id)


@pytest.fixture
def equipe(owner_engine: Engine, tenant: uuid.UUID) -> dict[str, Pessoa]:
    papeis = {
        "comercial": "comercial",
        "comercial_b": "comercial",
        "administrativo": "administrativo",
        "gestor": "gestor",
    }
    return {
        nome: Pessoa(owner_engine, tenant, f"{nome}@exemplo.test", papel)
        for nome, papel in papeis.items()
    }


def inserir_corretor(
    conn: Connection, tenant: uuid.UUID, responsavel: uuid.UUID, base: str, **extra: Any
) -> uuid.UUID:
    campos = {
        "tenant_id": tenant,
        "tipo": "pf",
        "nome": f"Corretor Fictício {base}",
        "responsavel_id": responsavel,
        **extra,
    }
    if "documento" not in campos:
        campos["documento"] = gerar_cpf(base)
    colunas = ", ".join(campos)
    valores = ", ".join(f":{c}" for c in campos)
    corretor: uuid.UUID = conn.execute(
        text(f"INSERT INTO corretores ({colunas}) VALUES ({valores}) RETURNING id"), campos
    ).scalar_one()
    return corretor


@pytest.fixture
def carteiras(
    app_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa]
) -> dict[str, uuid.UUID]:
    """X na carteira do comercial A, Y na do comercial B (criados por cada um, como crm_app)."""
    ids = {}
    for nome, quem, base in (("x", "comercial", "100000001"), ("y", "comercial_b", "200000002")):
        with app_engine.begin() as conn:
            contexto(conn, tenant, equipe[quem].token)
            ids[nome] = inserir_corretor(conn, tenant, equipe[quem].id, base)
    return ids


def ids_visiveis(conn: Connection) -> set[uuid.UUID]:
    return set(conn.execute(text("SELECT id FROM corretores")).scalars())


def sqlstate(erro: pytest.ExceptionInfo[DBAPIError]) -> str | None:
    return getattr(erro.value.orig, "sqlstate", None)


# --- isolamento por carteira ---


def test_comercial_ve_outras_carteiras_mas_so_edita_a_propria(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    """Spec 011, Q21/Q22: leitura para todo papel interno; edição só na própria carteira."""
    with app_engine.begin() as conn:
        contexto(conn, tenant, equipe["comercial_b"].token)
        assert ids_visiveis(conn) == {carteiras["x"], carteiras["y"]}
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        contexto(conn, tenant, equipe["comercial_b"].token)
        conn.execute(
            text("UPDATE corretores SET nome = 'Outro' WHERE id = :id"), {"id": carteiras["x"]}
        )
    assert sqlstate(erro) == "42501"
    for papel in ("administrativo", "gestor"):
        with app_engine.begin() as conn:
            contexto(conn, tenant, equipe[papel].token)
            assert ids_visiveis(conn) == {carteiras["x"], carteiras["y"]}


def test_outro_inquilino_nao_ve(
    app_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, carteiras: dict[str, uuid.UUID]
) -> None:
    outro = criar_inquilino(owner_engine, "Outro")
    gestor_outro = Pessoa(owner_engine, outro, "gestor@outro.test", "gestor")
    with app_engine.begin() as conn:
        contexto(conn, outro, gestor_outro.token)
        assert ids_visiveis(conn) == set()
        # sessão de outro inquilino com app.tenant forjado também não vale
        contexto(conn, tenant, gestor_outro.token)
        assert ids_visiveis(conn) == set()


def test_forjar_papel_ou_usuario_nao_muda_nada(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    with app_engine.begin() as conn:
        contexto(conn, tenant, equipe["comercial_b"].token)
        conn.execute(
            text(
                "SELECT set_config('app.papel', 'gestor', true),"
                " set_config('app.usuario', :u, true)"
            ),
            {"u": str(equipe["gestor"].id)},
        )
        with pytest.raises(DBAPIError) as erro:  # edição fora da carteira continua recusada
            conn.execute(
                text("UPDATE corretores SET nome = 'Outro' WHERE id = :id"), {"id": carteiras["x"]}
            )
    assert sqlstate(erro) == "42501"


@pytest.mark.parametrize("sessao", ["", "nao-e-hex", "zz", "00" * 32])
def test_sem_sessao_valida_zero_linhas(
    app_engine: Engine, tenant: uuid.UUID, carteiras: dict[str, uuid.UUID], sessao: str
) -> None:
    with app_engine.begin() as conn:
        conn.execute(
            text("SELECT set_config('app.tenant', :t, true), set_config('app.sessao', :s, true)"),
            {"t": str(tenant), "s": sessao},
        )
        assert ids_visiveis(conn) == set()


def test_sessao_expirada_ou_usuario_desativado_zero_linhas(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE sessoes SET expira_em_absoluto = now() - interval '1 second'"
                " WHERE usuario_id = :u"
            ),
            {"u": equipe["gestor"].id},
        )
        conn.execute(
            text("UPDATE usuarios SET ativo = false WHERE id = :u"),
            {"u": equipe["administrativo"].id},
        )
    for papel in ("gestor", "administrativo"):
        with app_engine.begin() as conn:
            contexto(conn, tenant, equipe[papel].token)
            assert ids_visiveis(conn) == set()


def test_sem_delete_para_crm_app(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    with app_engine.begin() as conn, pytest.raises(DBAPIError, match="permission denied"):
        contexto(conn, tenant, equipe["gestor"].token)
        conn.execute(text("DELETE FROM corretores"))


@pytest.mark.parametrize("coluna", ["fim_parceria_em = current_date", "anonimizado_em = now()"])
def test_crm_app_nao_altera_colunas_de_controle(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
    coluna: str,
) -> None:
    with app_engine.begin() as conn, pytest.raises(DBAPIError, match="permission denied"):
        contexto(conn, tenant, equipe["gestor"].token)
        conn.execute(text(f"UPDATE corretores SET {coluna}"))


# --- criação e responsável ---


def test_comercial_so_cria_na_propria_carteira(
    app_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa]
) -> None:
    with app_engine.begin() as conn, pytest.raises(DBAPIError, match="row-level security"):
        contexto(conn, tenant, equipe["comercial"].token)
        inserir_corretor(conn, tenant, equipe["comercial_b"].id, "300000003")
    with app_engine.begin() as conn:
        contexto(conn, tenant, equipe["administrativo"].token)
        inserir_corretor(conn, tenant, equipe["comercial_b"].id, "300000003")


def test_responsavel_precisa_ser_comercial_ativo(
    app_engine: Engine, owner_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa]
) -> None:
    inativo = criar_usuario(owner_engine, tenant, "inativo@exemplo.test", "comercial", ativo=False)
    pendente = criar_usuario(owner_engine, tenant, "pendente@exemplo.test", "comercial", senha=None)
    for responsavel in (equipe["gestor"].id, inativo, pendente):
        with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
            contexto(conn, tenant, equipe["gestor"].token)
            inserir_corretor(conn, tenant, responsavel, "400000004")
        assert sqlstate(erro) == "CR422"


def test_so_administrativo_ou_gestor_troca_responsavel(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    trocar = text("UPDATE corretores SET responsavel_id = :r WHERE id = :id")
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        contexto(conn, tenant, equipe["comercial"].token)
        conn.execute(trocar, {"r": equipe["comercial_b"].id, "id": carteiras["x"]})
    assert sqlstate(erro) == "42501"
    responsavel = text("SELECT responsavel_id FROM corretores WHERE id = :id")
    with app_engine.begin() as conn:
        contexto(conn, tenant, equipe["comercial"].token)
        assert (
            conn.execute(responsavel, {"id": carteiras["x"]}).scalar_one() == equipe["comercial"].id
        )
    with app_engine.begin() as conn:
        contexto(conn, tenant, equipe["administrativo"].token)
        conn.execute(trocar, {"r": equipe["comercial_b"].id, "id": carteiras["x"]})
    with app_engine.begin() as conn:
        contexto(conn, tenant, equipe["comercial_b"].token)
        assert (
            conn.execute(responsavel, {"id": carteiras["x"]}).scalar_one()
            == equipe["comercial_b"].id
        )


# --- regras de cadastro ---


@pytest.mark.parametrize(
    "extra",
    [
        {"documento": "12345678900"},  # dígito errado
        {"tipo": "pj"},  # CPF em PJ
        {"documento": "123.456.789-09"},  # só dígitos
        {"etapa": "ativo"},  # ativo sem SUSEP
        {"uf": "sp"},
        {"susep": " "},
        {"tipo": "pj", "documento": gerar_cnpj("500000050001"), "nome_fantasia": " "},
    ],
)
def test_checks_de_cadastro(
    app_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa], extra: dict[str, Any]
) -> None:
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        contexto(conn, tenant, equipe["gestor"].token)
        inserir_corretor(conn, tenant, equipe["comercial"].id, "500000005", **extra)
    assert sqlstate(erro) == "23514"


def test_documento_unico_e_pj_valido(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    with app_engine.begin() as conn:
        contexto(conn, tenant, equipe["gestor"].token)
        inserir_corretor(
            conn,
            tenant,
            equipe["comercial"].id,
            "pj",
            tipo="pj",
            documento=gerar_cnpj("998877660001"),
        )
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        contexto(conn, tenant, equipe["comercial_b"].token)
        inserir_corretor(conn, tenant, equipe["comercial_b"].id, "100000001")
    assert sqlstate(erro) == "23505"


def test_etapa_controla_fim_da_parceria(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    def etapa(valor: str, susep: str | None = None) -> Any:
        with app_engine.begin() as conn:
            contexto(conn, tenant, equipe["comercial"].token)
            return conn.execute(
                text(
                    "UPDATE corretores SET etapa = CAST(:e AS etapa_corretor),"
                    " susep = coalesce(:s, susep) WHERE id = :id"
                    " RETURNING fim_parceria_em = current_date AS hoje, fim_parceria_em"
                ),
                {"e": valor, "s": susep, "id": carteiras["x"]},
            ).one()

    assert etapa("encerrado").hoje
    assert etapa("ativo", "SUSEP-FICT-1").fim_parceria_em is None
    assert etapa("perdido").hoje


# --- dados bancários ---

GRAVAR = text(
    "SELECT dados_bancarios_gravar(:c, '001', '1234', '56789-0', 'corrente', NULL,"
    " CAST(:tt AS titular_tipo), :rs, :cnpj)"
)
LER = text("SELECT * FROM dados_bancarios_ler(:c)")


def test_comercial_sem_acesso_a_dados_bancarios(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    for consulta, params in (
        (LER, {"c": carteiras["x"]}),
        (GRAVAR, {"c": carteiras["x"], "tt": "corretor", "rs": None, "cnpj": None}),
    ):
        with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
            contexto(conn, tenant, equipe["comercial"].token)
            conn.execute(consulta, params)
        assert sqlstate(erro) == "42501"
    for sql in (
        "SELECT * FROM corretor_dados_bancarios",
        "SELECT * FROM auditoria_dados_bancarios",
        "INSERT INTO auditoria_dados_bancarios (tenant_id, corretor_id, usuario_id, acao)"
        " VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), 'ler')",
        "SELECT dados_bancarios_exige_acesso(gen_random_uuid())",
        "SELECT corretores_anonimizar_vencidos()",
        "SELECT last_value FROM auditoria_dados_bancarios_id_seq",
        "SELECT last_value FROM interacoes_corretor_id_seq",
    ):
        with app_engine.begin() as conn, pytest.raises(DBAPIError, match="permission denied"):
            contexto(conn, tenant, equipe["gestor"].token)
            conn.execute(text(sql))


def test_administrativo_le_e_grava_com_auditoria_sem_valores(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    adm = equipe["administrativo"]
    with app_engine.begin() as conn:
        contexto(conn, tenant, adm.token)
        assert conn.execute(LER, {"c": carteiras["x"]}).all() == []
        params = {"tt": "corretora", "rs": "Corretora Fictícia Ltda", "cnpj": gerar_cnpj("1" * 12)}
        conn.execute(GRAVAR, {"c": carteiras["x"], **params})
        linha = conn.execute(LER, {"c": carteiras["x"]}).one()
        assert (linha.conta, linha.atualizado_por) == ("56789-0", adm.id)
    with owner_engine.connect() as conn:
        colunas = conn.execute(
            text(
                "SELECT array_agg(column_name::text ORDER BY column_name)"
                " FROM information_schema.columns WHERE table_name = 'auditoria_dados_bancarios'"
            )
        ).scalar_one()
        assert colunas == ["acao", "corretor_id", "em", "id", "tenant_id", "usuario_id"]
        registros = conn.execute(
            text("SELECT usuario_id, corretor_id, acao FROM auditoria_dados_bancarios ORDER BY id")
        ).all()
    assert [tuple(r) for r in registros] == [
        (adm.id, carteiras["x"], acao) for acao in ("ler", "gravar", "ler")
    ]


@pytest.mark.parametrize(
    ("tt", "rs", "cnpj"),
    [
        ("corretora", "Corretora Fictícia", "11111111111111"),  # CNPJ inválido
        ("corretora", None, None),
        ("corretora", None, gerar_cnpj("1" * 12)),  # razão social nula
        ("corretor", "Terceiro", None),  # razão social só para corretora
    ],
)
def test_titular_invalido_recusado(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
    tt: str,
    rs: str | None,
    cnpj: str | None,
) -> None:
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        contexto(conn, tenant, equipe["gestor"].token)
        conn.execute(GRAVAR, {"c": carteiras["x"], "tt": tt, "rs": rs, "cnpj": cnpj})
    assert sqlstate(erro) == "CR422"
    assert "Fictícia" not in str(erro.value.orig)


def test_dados_bancarios_corretor_inexistente(
    app_engine: Engine, tenant: uuid.UUID, equipe: dict[str, Pessoa]
) -> None:
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        contexto(conn, tenant, equipe["gestor"].token)
        conn.execute(LER, {"c": uuid.uuid4()})
    assert sqlstate(erro) == "CR404"


def test_comercial_virou_corretor_nao_ve_a_antiga_carteira(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    com = equipe["comercial"]
    with app_engine.begin() as conn:
        contexto(conn, tenant, com.token)
        conn.execute(text(INTERAGIR.format(c="", v="")), {"t": tenant, "id": carteiras["x"]})
    with owner_engine.begin() as conn:
        conn.execute(
            text("UPDATE usuarios SET papel = 'corretor', corretor_id = :c WHERE id = :u"),
            {"u": com.id, "c": carteiras["x"]},
        )
    with app_engine.begin() as conn:
        contexto(conn, tenant, com.token)
        assert ids_visiveis(conn) == set()
        assert conn.execute(text("SELECT count(*) FROM interacoes_corretor")).scalar_one() == 0
    with app_engine.begin() as conn, pytest.raises(DBAPIError):  # trigger ou RLS recusam
        contexto(conn, tenant, com.token)
        inserir_corretor(conn, tenant, com.id, "300000003")
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        contexto(conn, tenant, com.token)
        conn.execute(LER, {"c": carteiras["x"]})
    assert sqlstate(erro) == "42501"


def test_outro_inquilino_sem_dados_bancarios_nem_interacoes(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    with app_engine.begin() as conn:
        contexto(conn, tenant, equipe["gestor"].token)
        conn.execute(GRAVAR, {"c": carteiras["x"], "tt": "corretor", "rs": None, "cnpj": None})
        conn.execute(text(INTERAGIR.format(c="", v="")), {"t": tenant, "id": carteiras["x"]})
    outro = criar_inquilino(owner_engine, "Outro")
    gestor_outro = Pessoa(owner_engine, outro, "gestor@outro.test", "gestor")
    for consulta, params in (
        (LER, {"c": carteiras["x"]}),
        (GRAVAR, {"c": carteiras["x"], "tt": "corretor", "rs": None, "cnpj": None}),
    ):
        with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
            contexto(conn, outro, gestor_outro.token)
            conn.execute(consulta, params)
        assert sqlstate(erro) == "CR404"
    with app_engine.begin() as conn:
        contexto(conn, outro, gestor_outro.token)
        assert conn.execute(text("SELECT count(*) FROM interacoes_corretor")).scalar_one() == 0
    for tenant_linha in (outro, tenant):  # inclusive forjando o tenant da linha
        with app_engine.begin() as conn, pytest.raises(DBAPIError, match="row-level security"):
            contexto(conn, outro, gestor_outro.token)
            conn.execute(
                text(INTERAGIR.format(c="", v="")), {"t": tenant_linha, "id": carteiras["x"]}
            )
    with owner_engine.connect() as conn:
        n = conn.execute(
            text("SELECT count(*) FROM auditoria_dados_bancarios WHERE tenant_id = :t"),
            {"t": outro},
        ).scalar_one()
    assert n == 0


def test_conta_incompleta_recusada(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    for valores in ("'001', NULL, NULL, NULL, 'chave-ficticia'", "'001', '1234', '5', NULL, NULL"):
        with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
            contexto(conn, tenant, equipe["gestor"].token)
            conn.execute(
                text(f"SELECT dados_bancarios_gravar(:c, {valores}, 'corretor', NULL, NULL)"),
                {"c": carteiras["x"]},
            )
        assert sqlstate(erro) == "CR422"


# --- interações ---

INTERAGIR = "INSERT INTO interacoes_corretor (tenant_id, corretor_id, tipo, resumo{c}) VALUES (:t, :id, 'ligacao', 'Contato fictício'{v}) RETURNING autor_id"  # noqa: E501


def test_interacao_autor_vem_da_sessao(
    app_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    carteiras: dict[str, uuid.UUID],
) -> None:
    com = equipe["comercial"]
    with app_engine.begin() as conn:
        contexto(conn, tenant, com.token)
        autor = conn.execute(
            text(INTERAGIR.format(c="", v="")), {"t": tenant, "id": carteiras["x"]}
        ).scalar_one()
        assert autor == com.id
    with app_engine.begin() as conn, pytest.raises(DBAPIError, match="row-level security"):
        contexto(conn, tenant, com.token)
        conn.execute(
            text(INTERAGIR.format(c=", autor_id", v=", :a")),
            {"t": tenant, "id": carteiras["x"], "a": equipe["gestor"].id},
        )
    # corretor de outra carteira: qualquer interno registra e lê (spec 011, Q22)
    with app_engine.begin() as conn:
        contexto(conn, tenant, com.token)
        conn.execute(text(INTERAGIR.format(c="", v="")), {"t": tenant, "id": carteiras["y"]})
    with app_engine.begin() as conn:
        contexto(conn, tenant, equipe["comercial_b"].token)
        assert conn.execute(text("SELECT count(*) FROM interacoes_corretor")).scalar_one() == 2
    for sql in ("UPDATE interacoes_corretor SET resumo = 'x'", "DELETE FROM interacoes_corretor"):
        with app_engine.begin() as conn, pytest.raises(DBAPIError, match="permission denied"):
            contexto(conn, tenant, equipe["gestor"].token)
            conn.execute(text(sql))


# --- anonimização ---


@pytest.fixture
def vencidos(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
) -> dict[str, uuid.UUID]:
    """perdido há 3 anos, encerrado há 6 e há 4, e um perdido há 1 ano."""
    casos = {
        "perdido_3": ("perdido", 3, "600000006"),
        "encerrado_6": ("encerrado", 6, "700000007"),
        "encerrado_4": ("encerrado", 4, "800000008"),
        "perdido_1": ("perdido", 1, "900000009"),
    }
    pf = {"nascimento": "1980-01-01"}
    # encerrado_6 é PJ com todos os campos pessoais preenchidos
    pj = {
        "tipo": "pj",
        "documento": gerar_cnpj("700000070001"),
        "nome_fantasia": "Fantasia Fictícia",
        "whatsapp": "11911111111",
        "cep": "01001000",
        "logradouro": "Rua Fictícia",
        "numero": "10",
        "complemento": "Sala 1",
        "bairro": "Centro",
        "cidade": "Cidade Fictícia",
        "uf": "SP",
    }
    ids = {}
    with app_engine.begin() as conn:
        contexto(conn, tenant, equipe["gestor"].token)
        for nome, (etapa, _, base) in casos.items():
            ids[nome] = inserir_corretor(
                conn,
                tenant,
                equipe["comercial"].id,
                base,
                email=f"{nome}@exemplo.test",
                telefone="11900000000",
                susep="SUSEP-FICT",
                etapa=etapa,
                **(pj if nome == "encerrado_6" else pf),
            )
            conn.execute(text(INTERAGIR.format(c="", v="")), {"t": tenant, "id": ids[nome]})
            conn.execute(GRAVAR, {"c": ids[nome], "tt": "corretor", "rs": None, "cnpj": None})
    with owner_engine.begin() as conn:
        for nome, (_, anos, _) in casos.items():
            conn.execute(
                text(
                    "UPDATE corretores SET fim_parceria_em ="
                    " (current_date - make_interval(years => :a))::date - 1 WHERE id = :id"
                ),
                {"a": anos, "id": ids[nome]},
            )
    return ids


def test_anonimiza_vencidos_e_preserva_os_demais(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    vencidos: dict[str, uuid.UUID],
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert cli.main(["anonimizar-corretores"]) == 0
    assert capsys.readouterr().out.strip() == "Corretores anonimizados: 2"
    with owner_engine.connect() as conn:
        linhas = {
            r.id: r
            for r in conn.execute(
                text(
                    "SELECT c.id, c.nome, c.anonimizado_em, i.resumo, c.documento, c.susep,"
                    " c.email, c.telefone, c.nascimento, c.nome_fantasia, c.whatsapp, c.cep,"
                    " c.logradouro, c.numero, c.complemento, c.bairro, c.cidade, c.uf,"
                    " EXISTS (SELECT 1 FROM corretor_dados_bancarios b"
                    "         WHERE b.corretor_id = c.id) AS bancario"
                    " FROM corretores c JOIN interacoes_corretor i ON i.corretor_id = c.id"
                )
            )
        }
        auditoria = conn.execute(
            text("SELECT count(*) FROM auditoria_dados_bancarios WHERE acao = 'anonimizar'")
        ).scalar_one()
    assert auditoria == 2
    for nome in ("perdido_3", "encerrado_6"):
        r = linhas[vencidos[nome]]
        assert r.nome == "Corretor anonimizado"
        assert r.anonimizado_em is not None
        pessoais = tuple(r)[3:-1]  # resumo e todos os campos pessoais (sem `bancario`)
        assert pessoais == (None,) * len(pessoais), nome
        assert not r.bancario
    for nome in ("encerrado_4", "perdido_1"):
        r = linhas[vencidos[nome]]
        assert r.anonimizado_em is None and r.documento and r.resumo and r.bancario
    # anonimizado é só leitura, inclusive para o gestor
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        contexto(conn, tenant, equipe["gestor"].token)
        conn.execute(
            text("UPDATE corretores SET nome = 'X' WHERE id = :id"), {"id": vencidos["perdido_3"]}
        )
    assert sqlstate(erro) == "CR409"
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        contexto(conn, tenant, equipe["gestor"].token)
        conn.execute(text(INTERAGIR.format(c="", v="")), {"t": tenant, "id": vencidos["perdido_3"]})
    assert sqlstate(erro) == "CR409"
    with app_engine.begin() as conn, pytest.raises(DBAPIError) as erro:
        contexto(conn, tenant, equipe["gestor"].token)
        conn.execute(
            GRAVAR, {"c": vencidos["perdido_3"], "tt": "corretor", "rs": None, "cnpj": None}
        )
    assert sqlstate(erro) == "CR409"
    # outro inquilino com o id real do anonimizado: RLS genérica, sem CR409 (não revela estado)
    outro = criar_inquilino(owner_engine, "Outro")
    gestor_outro = Pessoa(owner_engine, outro, "gestor@outro.test", "gestor")
    for tenant_linha in (outro, tenant):
        with app_engine.begin() as conn, pytest.raises(DBAPIError, match="row-level security"):
            contexto(conn, outro, gestor_outro.token)
            conn.execute(
                text(INTERAGIR.format(c="", v="")), {"t": tenant_linha, "id": vencidos["perdido_3"]}
            )
    # rodar de novo não muda nada
    assert cli.main(["anonimizar-corretores"]) == 0
    assert capsys.readouterr().out.strip() == "Corretores anonimizados: 0"


def esperar_bloqueio(engine: Engine, trecho: str, limite: float = 5.0) -> bool:
    """Sincroniza pelo banco: True quando a consulta com `trecho` está esperando trava."""
    fim = time.monotonic() + limite
    with engine.connect() as conn:
        while time.monotonic() < fim:
            if conn.execute(
                text(
                    "SELECT EXISTS (SELECT 1 FROM pg_stat_activity"
                    " WHERE wait_event_type = 'Lock' AND query LIKE :q"
                    " AND pid <> pg_backend_pid() AND datname = current_database())"
                ),
                {"q": f"%{trecho}%"},
            ).scalar_one():
                return True
            conn.rollback()  # novo snapshot de pg_stat_activity
            time.sleep(0.02)
    return False


def test_anonimizacao_espera_gravacao_concorrente(
    app_engine: Engine,
    owner_engine: Engine,
    tenant: uuid.UUID,
    equipe: dict[str, Pessoa],
    vencidos: dict[str, uuid.UUID],
) -> None:
    """Gravação aberta segura o corretor; a anonimização espera e limpa o que foi gravado."""
    alvo = vencidos["perdido_3"]
    with ThreadPoolExecutor(max_workers=1) as pool:
        with app_engine.begin() as conn:
            contexto(conn, tenant, equipe["gestor"].token)
            conn.execute(GRAVAR, {"c": alvo, "tt": "corretor", "rs": None, "cnpj": None})
            conn.execute(text(INTERAGIR.format(c="", v="")), {"t": tenant, "id": alvo})

            def anonimizar() -> int:
                with owner_engine.begin() as dono:
                    dono.execute(text("SET LOCAL lock_timeout = '10s'"))  # limita a espera
                    return int(
                        dono.execute(text("SELECT corretores_anonimizar_vencidos()")).scalar_one()
                    )

            futuro = pool.submit(anonimizar)
            assert esperar_bloqueio(owner_engine, "corretores_anonimizar_vencidos")
            assert not futuro.done()  # bloqueada pela trava da gravação
        assert futuro.result(timeout=10) == 2
    with owner_engine.connect() as conn:
        assert not conn.execute(
            text("SELECT EXISTS (SELECT 1 FROM corretor_dados_bancarios WHERE corretor_id = :c)"),
            {"c": alvo},
        ).scalar_one()
        assert (
            conn.execute(
                text(
                    "SELECT count(*) FROM interacoes_corretor"
                    " WHERE corretor_id = :c AND resumo IS NOT NULL"
                ),
                {"c": alvo},
            ).scalar_one()
            == 0
        )


# --- funções e migração ---


def test_funcoes_endurecidas(owner_engine: Engine) -> None:
    with owner_engine.connect() as conn:
        funcoes = {
            f.proname: f
            for f in conn.execute(
                text(
                    "SELECT p.proname, p.prosecdef, p.proconfig,"
                    " pg_get_userbyid(p.proowner) AS dono,"
                    " has_function_privilege('crm_app', p.oid, 'EXECUTE') AS app"
                    " FROM pg_proc p WHERE p.proname IN ('app_current_usuario',"
                    " 'app_current_papel', 'dados_bancarios_ler', 'dados_bancarios_gravar',"
                    " 'dados_bancarios_exige_acesso', 'corretores_anonimizar_vencidos')"
                )
            )
        }
    assert len(funcoes) == 6
    for f in funcoes.values():
        assert f.dono == "crm_owner"
        assert "search_path=pg_catalog, public, pg_temp" in f.proconfig
        assert f.app is (
            f.proname not in {"dados_bancarios_exige_acesso", "corretores_anonimizar_vencidos"}
        ), f.proname
        assert f.prosecdef or f.proname == "corretores_anonimizar_vencidos"


@pytest.fixture
def sem_conexoes_do_app(app_engine: Engine, limpa_auth: None) -> Iterator[None]:
    app_engine.dispose()  # a conexão ociosa do pool não segura lock no DROP
    yield
    app_engine.dispose()


@pytest.mark.usefixtures("sem_conexoes_do_app")
def test_migracao_desce_e_sobe() -> None:
    exige_crm_auth()  # 0005 exige o papel crm_auth
    for alvo in (("downgrade", "0002"), ("upgrade", "head")):
        subprocess.run(["alembic", *alvo], cwd=BACKEND, check=True, capture_output=True)
