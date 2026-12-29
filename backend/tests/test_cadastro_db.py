"""Spec 017a no banco: cadastro nas seguradoras (migração 0017).

Dois tenants; o portal público grava como crm_publico só pelas publico_*; a equipe lê pelo
crm_app sob RLS e escreve só pelas cadastro_*. Só dados fictícios (CNPJ gerado, @exemplo.com).
"""

import importlib.util
import json
import os
import re
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import DBAPIError

from tests.conftest import criar_inquilino
from tests.test_carteira_db import Pessoa, contexto

BACKEND = Path(__file__).resolve().parent.parent

NOVAS = (
    "seguradora_config",
    "seguradora_config_versoes",
    "portal_inquilino",
    "pedidos_cadastro",
    "pedido_aceites",
    "pedido_dados_bancarios",
    "pedido_seguradoras",
    "pedido_historico",
    "pedido_documentos",
    "eventos_portal",
    "auditoria_cadastro",
    "pedido_socios",  # 0053 (spec 026)
    "pedido_divergencias_conferidas",  # 0074 (spec 044)
    "cadastro_marcas_descartadas",  # 0107 (#546)
)
# D4: o que o crm_app lê sob RLS (o resto só por função ou só o crm_owner)
LEITURA_TODOS = (
    "pedidos_cadastro",
    "pedido_seguradoras",
    "pedido_historico",
    "seguradora_config",
    "seguradora_config_versoes",
    "eventos_portal",
)
LEITURA_GESTAO = ("pedido_aceites", "pedido_documentos")
SEM_LEITURA = (
    "pedido_dados_bancarios",
    "auditoria_cadastro",
    "portal_inquilino",
    "cadastro_marcas_descartadas",
)
FUNCOES = (
    "cadastro_mudar_status(uuid, status_pedido_seguradora, text, text, text)",
    "cadastro_dashboard_ia(date, date, numeric)",
    "cadastro_registrar_aviso(uuid, timestamp with time zone, text)",
    "cadastro_salvar_config(text, jsonb, jsonb)",
    "cadastro_ler_bancarios(uuid)",
    "publico_requisitos()",
    "publico_criar_pedido(jsonb, bytea, bytea)",  # 0036 (spec 020): + rascunho
    "publico_evento(text, text)",  # 0019 (spec 017e)
    "publico_completar_ler(bytea)",  # 0021 (spec 017f)
    "publico_completar_pedido(bytea, jsonb)",
    "cadastro_documento_vaga(bytea, text, bigint, boolean)",  # 0022 (spec 017g)
    "cadastro_documento_tipos(uuid, uuid)",
    "publico_completar_documentos(bytea)",
    "publico_documento_preparar(bytea, text)",
    "publico_registrar_documento(bytea, text, text, text, bigint, bytea)",
    "publico_remover_documento(bytea, uuid)",  # 0049
    "publico_listar_documentos(bytea)",  # 0049
    "cadastro_ler_documento(uuid)",
    "cadastro_expurgar_documentos(integer)",
    "cadastro_ler_extracoes(uuid)",  # 0023 (spec 017h)
    "cadastro_revisar_extracao(uuid)",
    "cadastro_disparar_robo(uuid)",  # 0029 (spec 017i)
    "cadastro_ler_previa(uuid)",
    "cadastro_ponto_robo(uuid)",
    "cadastro_reconciliar_envio(uuid, status_pedido_seguradora, text, text)",  # 0030 (017j)
    "cadastro_ler_finalizacao(uuid)",
    "cadastro_canario(text)",
    "cadastro_envios_robo()",  # 0041 (#109)
    "cadastro_ler_prints(uuid)",  # 0048 (spec 024)
    "cadastro_ver_print(uuid, integer)",  # 0067 (#370)
    "cadastro_editar_pedido(uuid, jsonb)",  # 0033 (spec 017m)
    "cadastro_editar_bancarios(uuid, jsonb)",
    "cadastro_bancarios_mascarados(uuid)",
    "cadastro_travar_pedido(uuid, uuid)",
    "cadastro_mascarar(text)",
    "cadastro_criar_pedido_portal(jsonb, bytea)",  # 0036 (spec 020): antigo publico_criar_pedido
    "publico_rascunho_criar(bytea, jsonb, text, bytea)",
    "publico_rascunho_salvar(bytea, integer, jsonb)",
    "publico_rascunho_ler(bytea)",
    "publico_rascunho_descartar(bytea)",
    "publico_funil_evento(integer, text, text, integer)",
    "publico_completar_situacao(bytea)",  # 0053 (spec 026)
    "publico_completar_perguntas_faltando(bytea)",  # 0063 (spec 039)
    "publico_completar_perguntas(bytea, jsonb)",
    "publico_completar_dados(bytea, jsonb)",
    "publico_registrar_documento(bytea, text, text, text, bigint, bytea, integer)",
    "cadastro_complemento_texto(jsonb, text, boolean, integer)",
    "cadastro_gravar_complemento(uuid, uuid, jsonb, text)",
    "cadastro_ler_socios(uuid)",
    "cadastro_editar_complemento(uuid, jsonb)",
    "cadastro_expurgar_socios(integer, integer)",
    "cadastro_documento_cota(uuid, uuid, text, bigint)",  # 0059 (spec 032)
    "cadastro_documentos_oferecidos(uuid)",
    "cadastro_preparar_anexo(uuid, text, uuid, bigint)",
    "cadastro_anexar_documento(uuid, text, text, text, bigint, bytea, uuid)",
    "cadastro_pedido_gerar_link(uuid, bytea)",  # 0061 (spec 035)
    "cadastro_criar_pedido_equipe(jsonb)",  # 0074 (spec 044)
    "cadastro_registrar_leitura(uuid, bytea, text, text[])",
    "cadastro_remover_documento(uuid, uuid)",
    "cadastro_conferir_divergencia(uuid, text, bytea)",
    "publico_completar_equipe(bytea)",
    "publico_completar_apontar(bytea, text)",
    "cadastro_trava_equipe(uuid, uuid, text, date)",
    "cadastro_aguardam_aceite(uuid, uuid)",
    "cadastro_ia_liberada_equipe(uuid, uuid)",
    "cadastro_pares_ja_cadastrado()",  # 0077
    "cadastro_mascarar_palavras(text)",
    "cadastro_ler_conferencia_robo(uuid, uuid, boolean)",
    "cadastro_par_com_robo(uuid, uuid)",  # 0087 (#438)
    "cadastro_concluir_pela_base()",
    "cadastro_descartar_ja_cadastrado(uuid, text)",  # 0107 (#546)
    "cadastro_cancelar_robo(uuid)",  # 0108 (#542)
    "cadastro_ficha_pottencial(uuid)",  # 0128 (spec 065)
)
PROTOCOLO = re.compile(r"^[0-9A-F]{10}$")
# regra 14: códigos dos itens obrigatórios do aceite (spec 017a)
ITENS_ACEITE = ("termo", "ia_anthropic", "envio_seguradoras", "exclusao_12_meses")
REQUISITOS = {"campos": ["susep"], "documentos": [{"tipo": "contrato_social", "max": 1}]}


def cnpj_ficticio(base: str) -> str:
    """12 dígitos fictícios + os 2 verificadores."""
    digitos = [int(c) for c in base]
    for pesos in ([5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2], [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]):
        resto = sum(d * p for d, p in zip(digitos, pesos, strict=True)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    return "".join(map(str, digitos))


CNPJ_A = cnpj_ficticio("123456780001")
CNPJ_B = cnpj_ficticio("876543210001")


def sqlstate(erro: BaseException) -> str | None:
    return getattr(getattr(erro, "orig", None), "sqlstate", None)


def dados(
    cnpj: str = CNPJ_A, seguradoras: tuple[str, ...] = ("excelsior", "bradesco"), **mudar: Any
) -> dict[str, Any]:
    d: dict[str, Any] = {
        "cnpj": cnpj,
        "razao_social": "Corretora Ficticia Ltda",
        "susep": "SUSEP-FICT",
        "cep": "01001000",
        "logradouro": "Rua Ficticia",
        "numero": "100",
        "bairro": "Centro",
        "cidade": "Sao Paulo",
        "uf": "SP",
        "contato_nome": "Contato Ficticio",
        "email": "contato@exemplo.com",
        "telefone": "11900000000",
        "multicalculo": ["Agger"],
        "foco": ["auto"],
        "producao_ano": 120000,
        "simples": True,
        "aliquota_iss": 2,
        "seguradoras": list(seguradoras),
        "bancario": {"banco_codigo": "001", "agencia": "1234", "conta": "56789", "digito": "0"},
        "aceite": {
            "termo_versao": "2026-12-07",
            "itens": list(ITENS_ACEITE),
            "texto_sha256": "ab" * 32,
            "seguradoras_ciencia": list(seguradoras),
        },
    }
    d.update(mudar)
    # a matriz que a API validou (0021); a semente é a versão 1
    d.setdefault(
        "requisitos_versao", {s: 1 for s in d.get("seguradoras") or [] if isinstance(s, str)}
    )
    return d


ACEITE = dados()["aceite"]


def criar(publico_engine: Engine, d: dict[str, Any]) -> str:
    with publico_engine.begin() as conn:
        protocolo: str = conn.execute(
            text("SELECT publico_criar_pedido(CAST(:d AS jsonb), :h)"),
            {"d": json.dumps(d), "h": os.urandom(32)},
        ).scalar_one()
    return protocolo


def contagens(owner_engine: Engine) -> dict[str, int]:
    with owner_engine.connect() as conn:
        return {t: conn.execute(text(f"SELECT count(*) FROM {t}")).scalar_one() for t in NOVAS}


@dataclass
class Cad:
    tenant: uuid.UUID
    tenant2: uuid.UUID
    gestor: Pessoa
    adm: Pessoa
    com: Pessoa
    gestor2: Pessoa


def portal_para(owner_engine: Engine, tenant: uuid.UUID) -> None:
    with owner_engine.begin() as conn:
        conn.execute(text("DELETE FROM portal_inquilino"))
        conn.execute(text("INSERT INTO portal_inquilino (tenant_id) VALUES (:t)"), {"t": tenant})


@pytest.fixture
def cad(owner_engine: Engine, tenant: uuid.UUID) -> Cad:
    tenant2 = criar_inquilino(owner_engine, "Outra assessoria")
    c = Cad(
        tenant,
        tenant2,
        Pessoa(owner_engine, tenant, "gestor@exemplo.com", "gestor"),
        Pessoa(owner_engine, tenant, "adm@exemplo.com", "administrativo"),
        Pessoa(owner_engine, tenant, "comercial@exemplo.com", "comercial"),
        Pessoa(owner_engine, tenant2, "gestor2@exemplo.com", "gestor"),
    )
    with owner_engine.begin() as conn:
        for t, seg in ((tenant, "excelsior"), (tenant, "bradesco"), (tenant2, "excelsior")):
            conn.execute(
                text(
                    "INSERT INTO seguradora_config (tenant_id, seguradora, valores_fixos,"
                    " requisitos) VALUES (:t, :s, CAST(:v AS jsonb), CAST(:r AS jsonb))"
                ),
                {
                    "t": t,
                    "s": seg,
                    "v": json.dumps({"assessoria": "fixo"}),
                    "r": json.dumps(REQUISITOS),
                },
            )
    portal_para(owner_engine, tenant)
    return c


def como(conn: Connection, p: Pessoa) -> None:
    contexto(conn, p.tenant, p.token)


def chamar(app_engine: Engine, p: Pessoa, sql: str, /, **params: Any) -> list[Any]:
    with app_engine.begin() as conn:
        como(conn, p)
        return list(conn.execute(text(sql), params).mappings())


def erro_chamar(app_engine: Engine, p: Pessoa, sql: str, /, **params: Any) -> str | None:
    try:
        chamar(app_engine, p, sql, **params)
    except DBAPIError as erro:
        return sqlstate(erro) or "erro"
    return None


def pares(owner_engine: Engine) -> list[Any]:
    with owner_engine.connect() as conn:
        return list(
            conn.execute(
                text(
                    "SELECT s.id, s.pedido_id, s.seguradora, s.status, s.cnpj, s.tenant_id"
                    " FROM pedido_seguradoras s ORDER BY s.seguradora, s.criado_em"
                )
            ).mappings()
        )


def par_de(owner_engine: Engine, seguradora: str) -> uuid.UUID:
    par: uuid.UUID = next(p["id"] for p in pares(owner_engine) if p["seguradora"] == seguradora)
    return par


# --- criação pelo portal (regras 3, 4, 6, 14) ---


def test_criar_pedido_gera_pares_pendentes_com_historico(
    owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    protocolo = criar(publico_engine, dados())
    assert PROTOCOLO.match(protocolo)
    lista = pares(owner_engine)
    assert [(p["seguradora"], p["status"], p["cnpj"]) for p in lista] == [
        ("bradesco", "pendente", CNPJ_A),
        ("excelsior", "pendente", CNPJ_A),
    ]
    with owner_engine.connect() as conn:
        pedido = conn.execute(text("SELECT * FROM pedidos_cadastro")).mappings().one()
        historico = list(conn.execute(text("SELECT * FROM pedido_historico")).mappings())
        aceite = conn.execute(text("SELECT * FROM pedido_aceites")).mappings().one()
        banco = conn.execute(text("SELECT * FROM pedido_dados_bancarios")).mappings().one()
    assert pedido["tenant_id"] == cad.tenant and pedido["protocolo"] == protocolo
    assert pedido["origem"] == "portal" and pedido["duplicado_de"] is None
    assert pedido["requisitos_versao"] == {"excelsior": 1, "bradesco": 1}
    assert pedido["token_hash"] is not None and pedido["token_expira_em"] is not None
    assert len(historico) == 2
    assert {(h["de"], h["para"], h["origem"], h["usuario_id"]) for h in historico} == {
        (None, "pendente", "portal", None)
    }
    assert sorted(aceite["seguradoras_ciencia"]) == ["bradesco", "excelsior"]
    assert banco["conta"] == "56789" and banco["pix_chave"] is None


def test_criar_pedido_aceita_pix_sem_conta(
    owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    pix = {"pix_tipo": "email", "pix_chave": "pix@exemplo.com"}
    protocolo = criar(publico_engine, dados(bancario=pix))
    assert PROTOCOLO.fullmatch(protocolo)
    with owner_engine.connect() as conn:
        banco = conn.execute(text("SELECT * FROM pedido_dados_bancarios")).mappings().one()
    assert banco["pix_tipo"] == pix["pix_tipo"]
    assert banco["pix_chave"] == pix["pix_chave"]
    assert banco["conta"] is None


def test_reenvio_vira_duplicado_sem_mudar_o_antigo(
    owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    primeiro = criar(publico_engine, dados())
    with owner_engine.connect() as conn:
        antes = conn.execute(text("SELECT * FROM pedidos_cadastro")).mappings().one()
        banco_antes = conn.execute(text("SELECT * FROM pedido_dados_bancarios")).mappings().one()
    segundo = criar(
        publico_engine,
        dados(
            seguradoras=("excelsior",),
            razao_social="Outro Nome Ficticio",
            bancario={"pix_tipo": "email", "pix_chave": "pix@exemplo.com"},
        ),
    )
    assert PROTOCOLO.match(segundo) and segundo != primeiro
    assert len(pares(owner_engine)) == 2  # nenhum par novo para a Excelsior
    with owner_engine.connect() as conn:
        depois = (
            conn.execute(text("SELECT * FROM pedidos_cadastro WHERE id = :i"), {"i": antes["id"]})
            .mappings()
            .one()
        )
        novo = (
            conn.execute(
                text("SELECT * FROM pedidos_cadastro WHERE protocolo = :p"), {"p": segundo}
            )
            .mappings()
            .one()
        )
        banco_depois = (
            conn.execute(
                text("SELECT * FROM pedido_dados_bancarios WHERE pedido_id = :i"),
                {"i": antes["id"]},
            )
            .mappings()
            .one()
        )
    assert dict(depois) == dict(antes) and dict(banco_depois) == dict(banco_antes)
    assert novo["duplicado_de"] == antes["id"]


def test_reenvio_so_cria_par_para_seguradora_sem_par_ativo(
    owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    criar(publico_engine, dados())
    lista = pares(owner_engine)
    assert sorted(p["seguradora"] for p in lista) == ["bradesco", "excelsior"]
    bradesco = next(p for p in lista if p["seguradora"] == "bradesco")
    with owner_engine.connect() as conn:
        dono = conn.execute(
            text("SELECT duplicado_de FROM pedidos_cadastro WHERE id = :i"),
            {"i": bradesco["pedido_id"]},
        ).scalar_one()
    assert dono is not None


@pytest.mark.parametrize("seg", ["excelsior", "bradesco"])
def test_concorrencia_mesmo_cnpj(
    owner_engine: Engine, publico_engine: Engine, cad: Cad, seg: str
) -> None:
    d = json.dumps(dados(seguradoras=("excelsior",)))
    sql = text("SELECT publico_criar_pedido(CAST(:d AS jsonb), :h)")
    erros: list[BaseException] = []

    def segunda() -> None:
        try:
            with publico_engine.begin() as conn:
                conn.execute(sql, {"d": json.dumps(dados(seguradoras=(seg,))), "h": os.urandom(32)})
        except BaseException as erro:  # noqa: BLE001 (repassado ao teste)
            erros.append(erro)

    with publico_engine.begin() as conn:
        conn.execute(sql, {"d": d, "h": os.urandom(32)})
        outra = threading.Thread(target=segunda)
        outra.start()
        time.sleep(0.5)  # a segunda espera pela trava do CNPJ
        assert outra.is_alive()
    outra.join(10)
    assert not outra.is_alive() and erros == []
    assert len(pares(owner_engine)) == len({"excelsior", seg})
    with owner_engine.connect() as conn:
        duplicados = conn.execute(
            text("SELECT count(*) FROM pedidos_cadastro WHERE duplicado_de IS NOT NULL")
        ).scalar_one()
    assert duplicados == 1


@pytest.mark.parametrize(
    "mudar",
    [
        {"bancario": {"banco_codigo": "001", "agencia": "1234", "conta": "56789"}},
        {"bancario": {"pix_tipo": "email"}},
        {"aliquota_iss": 0},
        {"aliquota_iss": 5.01},
        {"cnpj": CNPJ_A[:-1] + str((int(CNPJ_A[-1]) + 1) % 10)},
        {"cnpj": "1234"},
        {
            "aceite": {
                "termo_versao": "2026-12-07",
                "itens": ["termo"],
                "texto_sha256": "ab" * 32,
                "seguradoras_ciencia": ["excelsior"],
            }
        },
        {"seguradoras": ["mapfre"], "aceite": None},  # sem configuração no tenant
        {"seguradoras": []},
        {"aceite": {**ACEITE, "itens": list(ITENS_ACEITE[:3])}},
        {"aceite": {**ACEITE, "itens": [*ITENS_ACEITE, "outro"]}},
        {"aceite": {**ACEITE, "itens": [*ITENS_ACEITE[:3], None]}},
        {"aceite": {**ACEITE, "seguradoras_ciencia": ["excelsior", "bradesco", None]}},
        {"aceite": {**ACEITE, "seguradoras_ciencia": ["excelsior", "bradesco", "mapfre"]}},
        {"razao_social": 123},
        {"cidade": ["Sao Paulo"]},
        {"multicalculo": [1]},
        {"foco": [None]},
        {"seguradoras": ["excelsior", None]},
        {"producao_ano": "NaN"},
        {"producao_ano": "100"},
        {"simples": "true"},
        {"aliquota_iss": "2"},
        {"email": "contato@exemplo"},
        {"telefone": "abc"},
        {"whatsapp": "123"},
        {"cep": "abc"},
        {"cep": "01001abc000"},
        {
            "bancario": {
                "banco_codigo": "001",
                "agencia": "1234",
                "conta": "56789",
                "digito": "0",
                "pix_chave": "pix@exemplo.com",
            }
        },
        {"bancario": {"banco_codigo": "001", "agencia": 1234, "conta": "56789", "digito": "0"}},
        {"bancario": {"pix_tipo": "cpf", "pix_chave": "123"}},
        {"bancario": {"pix_tipo": "cnpj", "pix_chave": "1234567800019"}},
        {"bancario": {"pix_tipo": "email", "pix_chave": "sem-arroba"}},
        {"bancario": {"pix_tipo": "telefone", "pix_chave": "12"}},
        {"bancario": {"pix_tipo": "aleatoria", "pix_chave": "nao-e-uuid"}},
        {"bancario": {"pix_tipo": "boleto", "pix_chave": "x"}},
    ],
    ids=[
        "conta_incompleta",
        "pix_incompleto",
        "iss_baixo",
        "iss_alto",
        "cnpj_dv",
        "cnpj_curto",
        "sem_ciencia",
        "seguradora_desabilitada",
        "sem_seguradora",
        "item_faltando",
        "item_desconhecido",
        "item_nulo",
        "ciencia_nula",
        "ciencia_desconhecida",
        "texto_numero",
        "texto_lista",
        "lista_numero",
        "lista_nulo",
        "seguradora_nula",
        "producao_nan",
        "producao_texto",
        "booleano_texto",
        "iss_texto",
        "email_sem_dominio",
        "telefone_letras",
        "whatsapp_curto",
        "cep_letras",
        "cep_letras_e_digitos",
        "pix_chave_sem_tipo_com_conta",
        "agencia_numero",
        "pix_cpf",
        "pix_cnpj",
        "pix_email",
        "pix_telefone",
        "pix_aleatoria",
        "pix_tipo",
    ],
)
def test_dados_invalidos_nao_gravam_nada(
    owner_engine: Engine, publico_engine: Engine, cad: Cad, mudar: dict[str, Any]
) -> None:
    d = dados(**mudar)
    if d["aceite"] is None:
        d["aceite"] = dados(seguradoras=tuple(d["seguradoras"]))["aceite"]
    antes = contagens(owner_engine)
    with pytest.raises(DBAPIError):
        criar(publico_engine, d)
    assert contagens(owner_engine) == antes


@pytest.mark.parametrize(
    ("mudar", "campo", "valor"),
    [
        ({"email": "fict.sem.arroba.998877"}, "email", "998877"),
        (
            {"bancario": {"pix_tipo": "boleto", "pix_chave": "CHAVE-FICT-554433"}},
            "pix_tipo",
            "554433",
        ),
        ({"bancario": {"pix_tipo": "cpf", "pix_chave": "77788899"}}, "pix_chave", "77788899"),
    ],
    ids=["email", "pix_tipo", "pix_chave"],
)
def test_erro_do_portal_sem_dados(
    publico_engine: Engine, cad: Cad, mudar: dict[str, Any], campo: str, valor: str
) -> None:
    with pytest.raises(DBAPIError) as erro:
        criar(publico_engine, dados(**mudar))
    orig = erro.value.orig
    assert sqlstate(erro.value) == "P0001"
    diag = getattr(orig, "diag", None)
    assert diag is not None and diag.message_primary == "pedido_invalido"
    assert diag.message_detail == campo
    assert valor not in str(orig) and valor not in str(diag.context)


def test_erro_nativo_do_portal_sem_detail_original(
    owner_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    sql = text("SELECT publico_criar_pedido(CAST(:d AS jsonb), :h)")
    token = bytes.fromhex("ab" * 32)
    params = {"d": json.dumps(dados()), "h": token}
    with publico_engine.begin() as conn:
        conn.execute(sql, params)
    antes = contagens(owner_engine)
    with pytest.raises(DBAPIError) as erro, publico_engine.begin() as conn:
        conn.execute(sql, params)
    diag = getattr(erro.value.orig, "diag", None)
    assert sqlstate(erro.value) == "P0001"
    assert diag is not None and diag.message_primary == "pedido_invalido"
    assert diag.message_detail == "pedido"
    assert token.hex() not in str(erro.value.orig)
    assert contagens(owner_engine) == antes


def test_publico_requisitos_sem_valores_fixos(publico_engine: Engine, cad: Cad) -> None:
    with publico_engine.connect() as conn:
        linhas = list(conn.execute(text("SELECT * FROM publico_requisitos()")).mappings())
    assert sorted(r["seguradora"] for r in linhas) == ["bradesco", "excelsior"]
    for r in linhas:
        assert "valores_fixos" not in r and r["requisitos"] == REQUISITOS
        assert "assessoria" not in json.dumps({k: str(v) for k, v in r.items()})


def test_par_vencedor_finalizado_durante_a_espera_nao_deixa_pedido_orfao(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    """O reenvio espera a finalização e cria um novo par ativo."""
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    vencedor = par_de(owner_engine, "excelsior")
    d = json.dumps(dados(seguradoras=("excelsior",)))
    erros: list[BaseException] = []

    def perdedor() -> None:
        try:
            with publico_engine.begin() as conn:
                conn.execute(
                    text("SELECT publico_criar_pedido(CAST(:d AS jsonb), :h)"),
                    {"d": d, "h": os.urandom(32)},
                )
        except BaseException as erro:  # noqa: BLE001 (repassado ao teste)
            erros.append(erro)

    with app_engine.begin() as conn:
        como(conn, cad.gestor)
        conn.execute(text(MUDAR), {"p": vencedor, "s": "cancelado", "o": None})
        outra = threading.Thread(target=perdedor)
        outra.start()
        time.sleep(0.5)  # espera a transação que finalizou o par liberar a trava do CNPJ
        assert outra.is_alive()
    outra.join(10)
    assert not outra.is_alive() and erros == []
    with owner_engine.connect() as conn:
        orfaos = conn.execute(
            text(
                "SELECT count(*) FROM pedidos_cadastro c WHERE c.duplicado_de IS NULL"
                " AND NOT EXISTS (SELECT 1 FROM pedido_seguradoras s WHERE s.pedido_id = c.id)"
            )
        ).scalar_one()
    ativos = [p for p in pares(owner_engine) if p["status"] == "pendente"]
    assert orfaos == 0 and len(ativos) == 1 and ativos[0]["id"] != vencedor


# --- permissões de crm_publico ---


def _migracao_inventario() -> Any:
    """A última migração que redefine o inventário do crm_publico (0074)."""
    caminho = BACKEND / "alembic" / "versions" / "0074_pedido_equipe.py"
    spec = importlib.util.spec_from_file_location("migracao_0074", caminho)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _inventario(owner_engine: Engine, preparo: str = "", papel: str = "crm_publico") -> str | None:
    """Roda o inventário atual numa transação desfeita; devolve a mensagem de erro."""
    sql = _migracao_inventario().INVENTARIO.replace("crm_publico", papel)
    with owner_engine.connect() as conn:
        try:
            if preparo:
                conn.execute(text(preparo))
            conn.execute(text(sql))
        except DBAPIError as erro:
            diag: Any = getattr(erro.orig, "diag", None)
            return str(diag.message_primary if diag else erro)
        finally:
            conn.rollback()
    return None


def test_inventario_passa_no_banco_migrado(owner_engine: Engine, cad: Cad) -> None:
    assert _inventario(owner_engine) is None


@pytest.mark.parametrize(
    ("preparo", "esperado"),
    [
        ("GRANT USAGE ON SEQUENCE seguradora_config_versoes_id_seq TO crm_publico", "sequência"),
        ("GRANT SELECT (cnpj) ON pedidos_cadastro TO crm_publico", "acessa"),
        ("GRANT REFERENCES (cnpj) ON pedidos_cadastro TO crm_publico", "acessa"),
        ("CREATE SCHEMA inv_teste; GRANT CREATE ON SCHEMA inv_teste TO crm_publico", "cria"),
        (
            "CREATE FUNCTION publico_requisitos(int) RETURNS int LANGUAGE sql AS 'SELECT 1';"
            " GRANT EXECUTE ON FUNCTION publico_requisitos(int) TO crm_publico",
            "publico_requisitos(integer)",
        ),
        ("GRANT EXECUTE ON FUNCTION cnpj_valido(text) TO crm_publico", "executa"),
        (
            "CREATE SCHEMA inv_teste; CREATE FUNCTION inv_teste.f() RETURNS int"
            " LANGUAGE sql AS 'SELECT 1'; GRANT EXECUTE ON FUNCTION inv_teste.f() TO crm_publico",
            "executa",
        ),
        (
            "CREATE SCHEMA inv_teste; CREATE TABLE inv_teste.t (x int);"
            " GRANT USAGE ON SCHEMA inv_teste TO crm_publico;"
            " GRANT SELECT ON inv_teste.t TO crm_publico",
            "acessa",
        ),
    ],
    ids=[
        "sequencia",
        "coluna",
        "references_coluna",
        "create_schema",
        "sobrecarga",
        "funcao_public",
        "funcao_outro_schema",
        "tabela_outro_schema",
    ],
)
def test_inventario_falha_com_privilegio_a_mais(
    owner_engine: Engine, cad: Cad, preparo: str, esperado: str
) -> None:
    erro = _inventario(owner_engine, preparo)
    assert erro is not None and esperado in erro


def test_inventario_falha_com_atributo_de_papel(owner_engine: Engine, cad: Cad) -> None:
    # Simula a linha do catálogo com CREATEDB, sem depender dos atributos do cluster de testes.
    erro = _inventario(
        owner_engine,
        "CREATE SCHEMA inv_teste;"
        " CREATE VIEW inv_teste.pg_roles AS SELECT rolname, rolsuper, rolbypassrls,"
        " rolcreaterole, true AS rolcreatedb, rolreplication, oid FROM pg_catalog.pg_roles"
        " WHERE rolname = 'crm_publico';"
        " SET LOCAL search_path = inv_teste, pg_catalog, public",
    )
    assert erro is not None and "atributo" in erro


def test_inventario_falha_com_replicacao(owner_engine: Engine, cad: Cad) -> None:
    # Simula a linha do catálogo sem conceder replicação no cluster de testes.
    erro = _inventario(
        owner_engine,
        "CREATE SCHEMA inv_teste;"
        " CREATE VIEW inv_teste.pg_roles AS SELECT rolname, rolsuper, rolbypassrls,"
        " rolcreaterole, rolcreatedb, true AS rolreplication, oid FROM pg_catalog.pg_roles"
        " WHERE rolname = 'crm_publico';"
        " SET LOCAL search_path = inv_teste, pg_catalog, public",
    )
    assert erro is not None and "atributo" in erro


def test_inventario_aceita_funcao_de_extensao(owner_engine: Engine, cad: Cad) -> None:
    with owner_engine.connect() as conn:
        extensao = conn.execute(
            text(
                "SELECT count(*) FROM pg_proc p JOIN pg_depend d ON d.objid = p.oid"
                " AND d.deptype = 'e' JOIN pg_namespace n ON n.oid = p.pronamespace"
                " WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')"
                " AND has_function_privilege('crm_publico', p.oid, 'EXECUTE')"
            )
        ).scalar_one()
    assert extensao > 0  # pgvector: exceção explícita do inventário
    assert _inventario(owner_engine) is None


# --- permissões de crm_publico (ACL) ---


def _tabelas_public(owner_engine: Engine) -> list[str]:
    with owner_engine.connect() as conn:
        return list(
            conn.execute(
                text("SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY 1")
            ).scalars()
        )


def test_crm_publico_sem_privilegio_em_tabela(owner_engine: Engine, cad: Cad) -> None:
    achados = []
    with owner_engine.connect() as conn:
        for tabela in _tabelas_public(owner_engine):
            if conn.execute(
                text(
                    "SELECT has_table_privilege('crm_publico', :t,"
                    " 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')"
                    " OR has_any_column_privilege('crm_publico', :t, 'SELECT,INSERT,UPDATE')"
                ),
                {"t": f"public.{tabela}"},
            ).scalar_one():
                achados.append(tabela)
    assert achados == []


@pytest.mark.parametrize(
    "tabela", [*NOVAS, "corretores", "corretor_dados_bancarios", "usuarios", "sessoes"]
)
def test_crm_publico_select_da_erro_de_permissao(
    publico_engine: Engine, cad: Cad, tabela: str
) -> None:
    with pytest.raises(DBAPIError) as erro, publico_engine.connect() as conn:
        conn.execute(text(f"SELECT 1 FROM {tabela} LIMIT 1"))
    assert sqlstate(erro.value) == "42501"


def test_crm_publico_executa_so_as_publico(owner_engine: Engine, cad: Cad) -> None:
    sql = (
        "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace"
        " WHERE n.nspname = 'public' AND has_function_privilege(:r, p.oid, 'EXECUTE')"
        " AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')"
        " ORDER BY 1"
    )
    with owner_engine.connect() as conn:
        publico = list(conn.execute(text(sql), {"r": "crm_publico"}).scalars())
        app = set(conn.execute(text(sql), {"r": "crm_app"}).scalars())
    esperadas = [
        "publico_completar_apontar",  # 0074 (spec 044)
        "publico_completar_dados",  # 0053 (spec 026)
        "publico_completar_documentos",  # 0022 (spec 017g)
        "publico_completar_equipe",  # 0074 (spec 044)
        "publico_completar_ler",  # 0021 (spec 017f)
        "publico_completar_pedido",
        "publico_completar_perguntas",  # 0063 (spec 039)
        "publico_completar_perguntas_faltando",
        "publico_completar_situacao",  # 0053
        "publico_criar_pedido",
        "publico_documento_preparar",  # 0022 (spec 017g)
        "publico_evento",
        "publico_funil_evento",  # 0036 (spec 020)
        "publico_listar_documentos",  # 0049
        "publico_rascunho_criar",
        "publico_rascunho_descartar",
        "publico_rascunho_ler",
        "publico_rascunho_salvar",
        "publico_registrar_documento",
        "publico_remover_documento",  # 0049
        "publico_requisitos",
    ]
    assert publico == esperadas
    assert not app & set(esperadas)


# --- isolamento por tenant e D4 ---


@pytest.fixture
def dois_tenants(owner_engine: Engine, publico_engine: Engine, app_engine: Engine, cad: Cad) -> Cad:
    criar(publico_engine, dados())
    portal_para(owner_engine, cad.tenant2)
    criar(publico_engine, dados(cnpj=CNPJ_B, seguradoras=("excelsior",)))
    portal_para(owner_engine, cad.tenant)
    with owner_engine.begin() as conn:
        for t in (cad.tenant, cad.tenant2):
            conn.execute(
                text(
                    "INSERT INTO pedido_documentos (tenant_id, pedido_id, tipo, storage_chave,"
                    " mime, tamanho, sha256) SELECT tenant_id, id, 'contrato_social',"
                    " gen_random_uuid()::text, 'application/pdf', 10, :h"
                    " FROM pedidos_cadastro WHERE tenant_id = :t"
                ),
                {"t": t, "h": b"\x00" * 32},
            )
            conn.execute(
                text(
                    "INSERT INTO eventos_portal (tenant_id, tipo, dia, total)"
                    " VALUES (:t, 'abriu_landing', current_date, 3)"
                ),
                {"t": t},
            )
    for p in (cad.gestor, cad.gestor2):
        chamar(app_engine, p, SALVAR, s="excelsior", v="{}", r=json.dumps(NOVOS_REQUISITOS))
    return cad


@pytest.mark.parametrize("tabela", LEITURA_TODOS + LEITURA_GESTAO)
def test_tenant_le_so_o_proprio(app_engine: Engine, dois_tenants: Cad, tabela: str) -> None:
    c = dois_tenants
    for p, t in ((c.gestor, c.tenant), (c.gestor2, c.tenant2)):
        linhas = chamar(app_engine, p, f"SELECT tenant_id FROM {tabela}")
        assert linhas and {r["tenant_id"] for r in linhas} == {t}


@pytest.mark.parametrize("tabela", LEITURA_GESTAO)
def test_comercial_nao_le_aceite_nem_documento(
    app_engine: Engine, dois_tenants: Cad, tabela: str
) -> None:
    assert chamar(app_engine, dois_tenants.com, f"SELECT 1 FROM {tabela}") == []
    assert chamar(app_engine, dois_tenants.adm, f"SELECT 1 FROM {tabela}") != []


@pytest.mark.parametrize("tabela", SEM_LEITURA)
def test_tabelas_so_por_funcao(app_engine: Engine, dois_tenants: Cad, tabela: str) -> None:
    assert erro_chamar(app_engine, dois_tenants.gestor, f"SELECT 1 FROM {tabela}") == "42501"


@pytest.mark.parametrize("tabela", NOVAS)
def test_crm_app_nao_escreve_direto(app_engine: Engine, dois_tenants: Cad, tabela: str) -> None:
    c = dois_tenants
    for sql in (
        f"UPDATE {tabela} SET tenant_id = tenant_id",
        f"DELETE FROM {tabela}",
        f"INSERT INTO {tabela} (tenant_id) VALUES ('{c.tenant2}')",
    ):
        assert erro_chamar(app_engine, c.gestor, sql) == "42501", sql


def test_funcoes_nao_alcancam_outro_tenant(
    owner_engine: Engine, app_engine: Engine, dois_tenants: Cad
) -> None:
    c = dois_tenants
    with owner_engine.connect() as conn:
        par_b, pedido_b = conn.execute(
            text("SELECT id, pedido_id FROM pedido_seguradoras WHERE tenant_id = :t"),
            {"t": c.tenant2},
        ).one()
    assert erro_chamar(
        app_engine, c.gestor, "SELECT cadastro_mudar_status(:p, 'em_analise', NULL)", p=par_b
    )
    assert erro_chamar(
        app_engine, c.gestor, "SELECT cadastro_registrar_aviso(:p, now(), 'x')", p=par_b
    )
    assert chamar(app_engine, c.adm, "SELECT * FROM cadastro_ler_bancarios(:p)", p=pedido_b) == []
    with owner_engine.connect() as conn:
        acoes = conn.execute(
            text("SELECT count(*) FROM auditoria_cadastro WHERE acao <> 'salvar_config'")
        ).scalar_one()
        assert acoes == 0
        status = conn.execute(
            text("SELECT status FROM pedido_seguradoras WHERE id = :p"), {"p": par_b}
        ).scalar_one()
    assert status == "pendente"


# --- máquina de estados (regra 2) ---

MUDAR = "SELECT cadastro_mudar_status(:p, CAST(:s AS status_pedido_seguradora), :o)"


def test_mudar_status_grava_historico_e_auditoria(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados())
    par = par_de(owner_engine, "excelsior")
    chamar(app_engine, cad.adm, MUDAR, p=par, s="em_analise", o="conferindo")
    chamar(app_engine, cad.gestor, MUDAR, p=par, s="pronto_para_envio", o=None)
    with owner_engine.connect() as conn:
        status = conn.execute(
            text("SELECT status FROM pedido_seguradoras WHERE id = :p"), {"p": par}
        ).scalar_one()
        historico = list(
            conn.execute(
                text(
                    "SELECT de, para, origem, usuario_id, observacao FROM pedido_historico"
                    " WHERE par_id = :p ORDER BY id"
                ),
                {"p": par},
            ).mappings()
        )
        auditoria = list(
            conn.execute(
                text("SELECT usuario_id, acao, par_id FROM auditoria_cadastro ORDER BY id")
            ).mappings()
        )
    assert status == "pronto_para_envio"
    assert [(h["de"], h["para"], h["origem"], h["usuario_id"]) for h in historico] == [
        (None, "pendente", "portal", None),
        ("pendente", "em_analise", "interno", cad.adm.id),
        ("em_analise", "pronto_para_envio", "interno", cad.gestor.id),
    ]
    assert historico[1]["observacao"] == "conferindo"
    assert [(a["usuario_id"], a["acao"], a["par_id"]) for a in auditoria] == [
        (cad.adm.id, "mudar_status", par),
        (cad.gestor.id, "mudar_status", par),
    ]


@pytest.mark.parametrize("para", ["concluido", "enviado", "envio_indeterminado", "pendente"])
def test_transicao_invalida_da_erro(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad, para: str
) -> None:
    criar(publico_engine, dados())
    par = par_de(owner_engine, "excelsior")
    assert erro_chamar(app_engine, cad.gestor, MUDAR, p=par, s=para, o=None)
    with owner_engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM pedido_historico")).scalar_one() == 2


def test_enviado_recusado_mesmo_de_pronto_para_envio(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados())
    par = par_de(owner_engine, "excelsior")
    chamar(app_engine, cad.gestor, MUDAR, p=par, s="em_analise", o=None)
    chamar(app_engine, cad.gestor, MUDAR, p=par, s="pronto_para_envio", o=None)
    assert erro_chamar(app_engine, cad.gestor, MUDAR, p=par, s="enviado", o=None)


def test_seguradora_sem_robo_habilitada_vai_ao_portal_e_tem_envio_manual(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    """#232: seguradora sem robô habilitada pelo gestor; a equipe marca o envio à mão."""
    chamar(app_engine, cad.gestor, SALVAR, s="suhai", v=json.dumps({}), r=json.dumps(REQUISITOS))
    with publico_engine.connect() as conn:
        linhas = list(conn.execute(text("SELECT * FROM publico_requisitos()")).mappings())
    suhai = next(r for r in linhas if r["seguradora"] == "suhai")
    assert (suhai["nome"], suhai["requisitos"], suhai["versao"]) == ("Suhai", REQUISITOS, 1)
    with owner_engine.connect() as conn:
        flags = conn.execute(
            text(
                "SELECT disparo_automatico, envio_real_ativo FROM seguradora_config"
                " WHERE tenant_id = :t AND seguradora = 'suhai'"
            ),
            {"t": cad.tenant},
        ).one()
    assert tuple(flags) == (False, False)

    criar(publico_engine, dados(seguradoras=("suhai",)))
    par = par_de(owner_engine, "suhai")
    assert erro_chamar(app_engine, cad.gestor, MUDAR, p=par, s="enviado", o="no site") == "22023"
    for para in ("em_analise", "pronto_para_envio"):
        chamar(app_engine, cad.gestor, MUDAR, p=par, s=para, o=None)
    # revisão #240: envio manual exige observação; comercial não marca
    for obs in (None, "", "   "):
        assert erro_chamar(app_engine, cad.gestor, MUDAR, p=par, s="enviado", o=obs) == "22023"
    assert erro_chamar(app_engine, cad.com, MUDAR, p=par, s="enviado", o="no site") == "42501"
    chamar(app_engine, cad.adm, MUDAR, p=par, s="enviado", o="cadastrado no site da Suhai")
    chamar(app_engine, cad.gestor, MUDAR, p=par, s="concluido", o=None)
    with owner_engine.connect() as conn:
        status = conn.execute(
            text("SELECT status FROM pedido_seguradoras WHERE id = :p"), {"p": par}
        ).scalar_one()
        envio = conn.execute(
            text("SELECT usuario_id, observacao FROM pedido_historico WHERE para = 'enviado'")
        ).one()
    assert status == "concluido"
    assert tuple(envio) == (cad.adm.id, "cadastrado no site da Suhai")


def test_final_libera_novo_par(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    chamar(app_engine, cad.gestor, MUDAR, p=par_de(owner_engine, "excelsior"), s="cancelado", o="x")
    assert erro_chamar(
        app_engine, cad.gestor, MUDAR, p=par_de(owner_engine, "excelsior"), s="em_analise", o=None
    )
    criar(publico_engine, dados(seguradoras=("excelsior",)))
    assert sorted(p["status"] for p in pares(owner_engine)) == ["cancelado", "pendente"]


def test_comercial_nao_muda_status_nem_avisa(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados())
    par = par_de(owner_engine, "excelsior")
    assert erro_chamar(app_engine, cad.com, MUDAR, p=par, s="em_analise", o=None) == "42501"
    assert (
        erro_chamar(app_engine, cad.com, "SELECT cadastro_registrar_aviso(:p, now(), 'x')", p=par)
        == "42501"
    )


def test_registrar_aviso_grava_par_e_historico(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados())
    par = par_de(owner_engine, "excelsior")
    chamar(app_engine, cad.adm, "SELECT cadastro_registrar_aviso(:p, now(), 'liguei')", p=par)
    with owner_engine.connect() as conn:
        avisado = conn.execute(
            text(
                "SELECT corretor_avisado_em, corretor_avisado_obs"
                " FROM pedido_seguradoras WHERE id = :p"
            ),
            {"p": par},
        ).one()
        ultimo = conn.execute(
            text(
                "SELECT de, para, usuario_id, observacao FROM pedido_historico"
                " WHERE par_id = :p ORDER BY id DESC LIMIT 1"
            ),
            {"p": par},
        ).one()
    assert avisado[0] is not None and avisado[1] == "liguei"
    assert ultimo[0] == ultimo[1] == "pendente" and ultimo[2] == cad.adm.id
    assert "liguei" in ultimo[3]


# --- dados bancários e configuração ---


def test_ler_bancarios_comercial_erro_administrativo_audita(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad
) -> None:
    criar(publico_engine, dados())
    with owner_engine.connect() as conn:
        pedido = conn.execute(text("SELECT id FROM pedidos_cadastro")).scalar_one()
    ler = "SELECT * FROM cadastro_ler_bancarios(:p)"
    assert erro_chamar(app_engine, cad.com, ler, p=pedido) == "42501"
    linhas = chamar(app_engine, cad.adm, ler, p=pedido)
    assert [(r["banco_codigo"], r["agencia"], r["conta"], r["digito"]) for r in linhas] == [
        ("001", "1234", "56789", "0")
    ]
    with owner_engine.connect() as conn:
        auditoria = conn.execute(
            text("SELECT usuario_id, acao, pedido_id, tenant_id FROM auditoria_cadastro")
        ).one()
    assert tuple(auditoria) == (cad.adm.id, "ler_bancarios", pedido, cad.tenant)


SALVAR = "SELECT cadastro_salvar_config(:s, CAST(:v AS jsonb), CAST(:r AS jsonb))"
NOVOS_REQUISITOS = {"campos": ["susep", "cep"], "documentos": [{"tipo": "cartao_cnpj", "max": 2}]}


def test_salvar_config_so_gestor_versiona(
    owner_engine: Engine, app_engine: Engine, cad: Cad
) -> None:
    params = {"s": "excelsior", "v": json.dumps({"x": 1}), "r": json.dumps(NOVOS_REQUISITOS)}
    assert erro_chamar(app_engine, cad.adm, SALVAR, **params) == "42501"
    assert erro_chamar(app_engine, cad.com, SALVAR, **params) == "42501"
    chamar(app_engine, cad.gestor, SALVAR, **params)
    with owner_engine.connect() as conn:
        atual = conn.execute(
            text(
                "SELECT versao, requisitos, valores_fixos FROM seguradora_config"
                " WHERE tenant_id = :t AND seguradora = 'excelsior'"
            ),
            {"t": cad.tenant},
        ).one()
        anterior = conn.execute(
            text("SELECT versao, requisitos, substituida_por FROM seguradora_config_versoes")
        ).one()
        acao = conn.execute(text("SELECT acao, seguradora FROM auditoria_cadastro")).one()
    assert tuple(atual) == (2, NOVOS_REQUISITOS, {"x": 1})
    assert tuple(anterior) == (1, REQUISITOS, cad.gestor.id)
    assert tuple(acao) == ("salvar_config", "excelsior")


@pytest.mark.parametrize(
    "requisitos", [{"campos": "x"}, {"campos": [], "documentos": [{"max": 1}]}, []]
)
def test_salvar_config_recusa_requisitos_malformados(
    app_engine: Engine, cad: Cad, requisitos: Any
) -> None:
    assert erro_chamar(
        app_engine, cad.gestor, SALVAR, s="excelsior", v="{}", r=json.dumps(requisitos)
    )


# --- migração ---


def _alembic(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["alembic", *args], cwd=BACKEND, capture_output=True, text=True)


def _restos(owner_engine: Engine) -> list[str]:
    with owner_engine.connect() as conn:
        tabelas = conn.execute(
            text(
                "SELECT tablename FROM pg_tables"
                " WHERE schemaname = 'public' AND tablename = ANY(:n)"
            ),
            {"n": list(NOVAS)},
        ).scalars()
        tipos = conn.execute(
            text("SELECT typname FROM pg_type WHERE typname = 'status_pedido_seguradora'")
        ).scalars()
        funcoes = conn.execute(
            text(
                "SELECT proname FROM pg_proc WHERE proname LIKE 'cadastro\\_%'"
                " OR proname LIKE 'publico\\_%'"
            )
        ).scalars()
        return [*tabelas, *tipos, *funcoes]


def test_migracao_desce_remove_tudo_e_sobe(owner_engine: Engine, limpa_auth: None) -> None:
    try:
        desce = _alembic("downgrade", "0016")
        assert desce.returncode == 0, desce.stderr
        assert _restos(owner_engine) == []
    finally:
        sobe = _alembic("upgrade", "head")
        assert sobe.returncode == 0, sobe.stderr
    objetos = _restos(owner_engine)
    objetos.remove("cadastro_registrar_documento_legado")  # função exclusiva do operador
    objetos.remove("cadastro_fechar_vistoria")  # função exclusiva do operador
    assert len(objetos) == len(NOVAS) + 1 + len(FUNCOES)


@pytest.mark.parametrize("seguradora", ["excelsior", "mapfre"])
def test_envio_manual_com_robo_so_com_envio_real_desligado(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad, seguradora: str
) -> None:
    """Spec 025, D5: com robô, o envio manual vale enquanto o envio real está desligado."""

    def envio_real(ativo: bool) -> None:
        with owner_engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos,"
                    " envio_real_ativo) VALUES (:t, :s, '{}', :a)"
                    " ON CONFLICT (tenant_id, seguradora) DO UPDATE SET envio_real_ativo = :a"
                ),
                {"t": cad.tenant, "s": seguradora, "a": ativo},
            )

    envio_real(False)
    criar(publico_engine, dados(seguradoras=(seguradora,)))
    par = par_de(owner_engine, seguradora)
    for para in ("em_analise", "pronto_para_envio"):
        chamar(app_engine, cad.gestor, MUDAR, p=par, s=para, o=None)
    envio_real(True)
    assert erro_chamar(app_engine, cad.gestor, MUDAR, p=par, s="enviado", o="à mão") == "22023"
    envio_real(False)
    chamar(app_engine, cad.adm, MUDAR, p=par, s="enviado", o="cadastrado à mão")


def _par_com_envio_real(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad, seguradora: str
) -> str:
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos,"
                " envio_real_ativo) VALUES (:t, :s, '{}', true)"
                " ON CONFLICT (tenant_id, seguradora) DO UPDATE SET envio_real_ativo = true"
            ),
            {"t": cad.tenant, "s": seguradora},
        )
    criar(publico_engine, dados(seguradoras=(seguradora,)))
    par = par_de(owner_engine, seguradora)
    for para in ("em_analise", "pronto_para_envio"):
        chamar(app_engine, cad.gestor, MUDAR, p=par, s=para, o=None)
    return str(par)


def _execucao(
    owner_engine: Engine,
    cad: Cad,
    par: str,
    etapa: str,
    situacao: str,
    motivo: str = "tela",
    intencao: bool = False,
) -> None:
    """Execução do robô direto no banco; o finalizar aponta para um preparar e uma aprovação."""
    previa = None
    if etapa == "finalizar":  # transação própria: o finalizar fica depois (criado_em = now())
        with owner_engine.begin() as conn:
            previa = conn.execute(
                text(
                    "INSERT INTO robo_execucoes (tenant_id, par_id, etapa, situacao, motivo,"
                    " concluido_em) VALUES (:t, :p, 'preparar', 'bloqueado', 'tela', now())"
                    " RETURNING id"
                ),
                {"t": cad.tenant, "p": par},
            ).scalar_one()
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO robo_execucoes (tenant_id, par_id, etapa, situacao, motivo,"
                " concluido_em, previa_execucao_id, aprovada_por, aprovada_em, aprovada_hash,"
                " intencao_clique_em) VALUES (:t, :p, :e, :s, :m, now(), :prev,"
                " CASE WHEN CAST(:prev AS uuid) IS NULL THEN NULL ELSE CAST(:g AS uuid) END,"
                " CASE WHEN CAST(:prev AS uuid) IS NULL THEN NULL ELSE now() END,"
                " CASE WHEN CAST(:prev AS uuid) IS NULL THEN NULL ELSE sha256('x') END,"
                " CASE WHEN CAST(:i AS boolean) THEN now() END)"
            ),
            {
                "t": cad.tenant,
                "p": par,
                "e": etapa,
                "s": situacao,
                "m": motivo,
                "prev": previa,
                "g": cad.gestor.id,
                "i": intencao,
            },
        )


@pytest.mark.parametrize("seguradora", ["excelsior", "mapfre", "suhai"])
def test_envio_manual_depois_da_revisao_manual_do_robo(
    owner_engine: Engine, app_engine: Engine, publico_engine: Engine, cad: Cad, seguradora: str
) -> None:
    """Spec 027, regra 10.8: com o envio real ligado, o manual vale se o robô parou em revisão."""
    par = _par_com_envio_real(owner_engine, app_engine, publico_engine, cad, seguradora)
    # sem execução, ou com a última sem revisão manual: o envio é do robô
    assert erro_chamar(app_engine, cad.gestor, MUDAR, p=par, s="enviado", o="à mão") == "22023"
    _execucao(owner_engine, cad, par, "preparar", "revisao_manual")
    _execucao(owner_engine, cad, par, "preparar", "bloqueado")
    assert erro_chamar(app_engine, cad.gestor, MUDAR, p=par, s="enviado", o="à mão") == "22023"
    _execucao(owner_engine, cad, par, "preparar", "revisao_manual")
    assert erro_chamar(app_engine, cad.gestor, MUDAR, p=par, s="enviado", o=" ") == "22023"
    chamar(app_engine, cad.adm, MUDAR, p=par, s="enviado", o="cadastrado à mão pela prévia")


@pytest.mark.parametrize(
    ("execucoes", "libera"),
    [
        ([("finalizar", "abortada", "captcha_desafio", False)], True),
        ([("finalizar", "abortada", "captcha_sem_resposta", False)], True),
        ([("finalizar", "abortada", "valor_divergente", False)], False),
        ([("finalizar", "abortada", "upload_falhou", False)], False),
        ([("preparar", "revisao_manual", "tela", False)], True),
        (
            [
                ("finalizar", "envio_indeterminado", "envio_sem_confirmacao", True),
                ("preparar", "revisao_manual", "tela", False),
            ],
            False,
        ),
        (
            [
                ("finalizar", "abortada", "barreira_falhou", True),
                ("finalizar", "abortada", "captcha_desafio", False),
            ],
            False,
        ),
    ],
    ids=[
        "captcha_desafio",
        "captcha_sem_resposta",
        "finalizar_outro_motivo",
        "upload_falhou",
        "revisao_manual",
        "intencao_pendente_depois_revisao",
        "intencao_pendente_depois_captcha",
    ],
)
def test_envio_manual_regra_10_8(
    owner_engine: Engine,
    app_engine: Engine,
    publico_engine: Engine,
    cad: Cad,
    execucoes: list[tuple[str, str, str, bool]],
    libera: bool,
) -> None:
    """Regra 10.8: libera só revisão manual ou captcha na última execução, sem intenção pendente."""
    par = _par_com_envio_real(owner_engine, app_engine, publico_engine, cad, "suhai")
    for etapa, situacao, motivo, intencao in execucoes:
        _execucao(owner_engine, cad, par, etapa, situacao, motivo, intencao)
    if libera:
        chamar(app_engine, cad.adm, MUDAR, p=par, s="enviado", o="cadastrado à mão pela prévia")
    else:
        assert erro_chamar(app_engine, cad.adm, MUDAR, p=par, s="enviado", o="à mão") == "22023"
