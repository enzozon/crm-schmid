"""Gravador da produção da Suhai (spec 061, partes 4 e 5): PostgreSQL com RLS, sem navegador.

Só dado fictício.
"""

import json
import os
import uuid
from collections.abc import Callable
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text

if not os.environ.get("MIGRATION_DATABASE_URL"):
    pytest.skip("PostgreSQL isolado não configurado", allow_module_level=True)

from app import cli
from app.base_corretores.leitura_portal import pf_codigo
from app.suhai_producao import gravar as gravador
from app.suhai_producao.gravar import Falha, PacoteCanario, PacoteColeta, PacoteFalha
from tests.conftest import criar_inquilino, criar_usuario

A, B, C = "990001", "990002", "990003"
CNPJ, CPF, PF = "11222333000181", "52998224725", "pf-0123456789ab"
NOV, DEZ = "2026-11", "2026-12"
CNPJ_2, CPF_2, PF_CPF = "11444777000161", "11144477735", pf_codigo("52998224725")
NOVO = "Recusada"  # rótulo de status que o gravador não conhece
RESERVADOS = (A, B, C, CNPJ, CNPJ_2, CPF, CPF_2, PF, "pf-", NOVO)
Saida = tuple[int, dict[str, Any]]
Total = tuple[str, str, str, int, int]  # mês, documento, código, quantidade, centavos


@pytest.fixture(autouse=True)
def relogio(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gravador, "_agora", lambda: datetime(2027, 1, 31, tzinfo=UTC))


def em(dia: int = 28, hora: int = 11) -> str:
    return datetime(2026, 12, dia, hora, 20, tzinfo=UTC).isoformat()


def linha_status(
    mes: str, documento: str, quantidade: int, valor: int, nome: str | None = None
) -> dict[str, Any]:
    """Sem nome: "Emitida" quando há produção, nulo quando o par está vazio."""
    return {
        "mes": mes,
        "documento": documento,
        "nome": nome or ("Emitida" if quantidade or valor else None),
        "quantidade": quantidade,
        "valor_centavos": valor,
    }


def pacote(*totais: Total, quando: str = "", **mudar: Any) -> dict[str, Any]:
    """Coleta em que a soma por Status fecha com a soma por Corretor."""
    meses = mudar.get("meses", [NOV, DEZ])
    return {
        "versao": 1,
        "tipo": "coleta",
        "coletada_em": quando or em(),
        "meses": meses,
        "falha": None,
        "totais": [
            {"mes": m, "documento": d, "codigo": c, "quantidade": q, "valor_centavos": v}
            for m, d, c, q, v in totais
        ],
        "status": [
            linha_status(
                m,
                d,
                sum(t[3] for t in totais if t[:2] == (m, d)),
                sum(t[4] for t in totais if t[:2] == (m, d)),
            )
            for m in meses
            for d in ("apolice", "endosso")
        ],
        "corretores": [{"codigo": A, "cnpj": CNPJ}, {"codigo": B, "pf": PF}, {"codigo": C}],
    } | mudar


def sem_corpo(**mudar: Any) -> dict[str, Any]:
    return {"versao": 1, "tipo": "coleta", "coletada_em": em(), "meses": [NOV, DEZ]} | mudar


def falhou(codigo: Any = "erro_portal", **mudar: Any) -> dict[str, Any]:
    return sem_corpo(falha=codigo, **mudar)


def canario(**mudar: Any) -> dict[str, Any]:
    return sem_corpo(
        **{"tipo": "canario", "meses": [NOV], "falha": None, "contagens": {"corretoras": 3}} | mudar
    )


BASE: tuple[Total, ...] = (
    (NOV, "apolice", A, 3, 30_001),
    (NOV, "apolice", B, 2, 20_002),
    (NOV, "endosso", A, -1, -5_000),
    (DEZ, "apolice", A, 1, 10_000),
)


def abrir(conteudo: Any) -> Any:
    return gravador._abrir(json.dumps(conteudo).encode())


# --- pacote ---


def test_os_tres_pacotes_sao_aceitos() -> None:
    assert isinstance(abrir(pacote(*BASE)).pacote, PacoteColeta)
    assert isinstance(abrir(canario()).pacote, PacoteCanario)
    assert isinstance(abrir(falhou()).pacote, PacoteFalha)


@pytest.mark.parametrize(
    "dados",
    [
        b"",
        b"\xff\xfe",
        b"[]",
        b'{"versao": 1',
        b"[" * 200_000,
        json.dumps(sem_corpo(coletada_em=None)).encode(),
        json.dumps(sem_corpo(coletada_em="2026-12-28T08:20:00")).encode(),  # sem fuso
        json.dumps(sem_corpo(coletada_em="0001-01-01T00:00:00+00:00")).encode(),
        json.dumps(sem_corpo(coletada_em="1970-01-01T00:00:00+00:00")).encode(),
        json.dumps(sem_corpo(coletada_em="2027-02-01T00:00:00+00:00")).encode(),  # futuro
        json.dumps(pacote(*BASE)).replace("{", '{"versao": 1, ', 1).encode(),  # chave repetida
    ],
)
def test_ilegivel_ou_sem_data_confiavel(dados: bytes) -> None:
    with pytest.raises(Falha, match="^pacote_ilegivel$"):
        gravador._abrir(dados)


def _linha(campo: str, indice: int = 0, **mudar: Any) -> dict[str, Any]:
    p = pacote(*BASE)
    p[campo][indice] |= mudar
    return p


def _com_status(*extras: dict[str, Any]) -> dict[str, Any]:
    p = pacote(*BASE)
    p["status"] += extras
    return p


INVALIDOS = {
    "versao": pacote(*BASE, versao=2),
    "tipo": pacote(*BASE, tipo="outro"),
    "tipo_lista": pacote(*BASE, tipo=[]),
    "campo_a_mais": pacote(*BASE, nome="Corretora Inventada"),
    "sem_corpo": sem_corpo(falha=None),
    "sem_falha": {k: v for k, v in pacote(*BASE).items() if k != "falha"},
    "falha_com_corpo": pacote(*BASE, falha="erro_portal"),
    "falha_que_nao_e_texto": falhou(7),
    "sem_meses": pacote(meses=[]),
    "mes_repetido": pacote(meses=[NOV, NOV]),
    "meses_com_buraco": pacote(meses=["2026-10", DEZ]),
    "mes_futuro": pacote(meses=[DEZ, "2027-01"]),
    "mes_ilegivel": pacote(meses=["2026-13"]),
    "codigo_repetido": pacote(*BASE, BASE[0]),
    "total_de_mes_nao_pedido": pacote(*BASE, ("2026-10", "apolice", A, 0, 0)),
    "codigo_com_letra": _linha("totais", codigo=PF),
    "cpf_no_campo_a_mais": _linha("totais", cpf=CPF),
    "documento": _linha("totais", documento="proposta"),
    "quantidade_texto": _linha("totais", quantidade="3"),
    "quantidade_grande": _linha("totais", quantidade=2**31),
    "valor_fracionado": _linha("totais", valor_centavos=30001.0),
    "valor_grande": _linha("totais", valor_centavos=2**63),
    "status_repetido": _linha("status", mes=DEZ),
    "status_faltando": pacote(*BASE, status=pacote(*BASE)["status"][:-1]),
    "nome_repetido": _com_status(linha_status(NOV, "apolice", 0, 0, "Emitida")),
    "nulo_com_quantidade": _linha("status", 3, quantidade=1),
    "nulo_com_valor": _linha("status", 3, valor_centavos=1),
    "nulo_junto_de_outro": _com_status(linha_status(DEZ, "endosso", 0, 0, "Emitida")),
    "nulo_repetido": _com_status(linha_status(DEZ, "endosso", 0, 0)),
    "status_sem_nome": pacote(
        *BASE, status=[{k: v for k, v in s.items() if k != "nome"} for s in pacote(*BASE)["status"]]
    ),
    "nome_vazio": _linha("status", nome=""),
    "nome_longo": _linha("status", nome="a" * 41),
    "nome_com_digito": _linha("status", nome="Emitida 2"),
    "status_de_mes_nao_pedido": _com_status(linha_status("2026-10", "apolice", 0, 0)),
    "cpf_no_cnpj": _linha("corretores", cnpj=CPF),
    "cnpj_invalido": _linha("corretores", cnpj="11222333000180"),
    "cpf_no_pf": _linha("corretores", 1, pf=CPF),
    "cnpj_e_pf": _linha("corretores", pf=PF),
    "corretor_repetido": _linha("corretores", 1, codigo=A),
    "canario_com_totais": canario(totais=[]),
    "canario_com_codigo": canario(contagens={A: 1}),
    "canario_com_cpf": canario(contagens={"corretoras": int(CPF)}),
}


@pytest.mark.parametrize("nome", INVALIDOS)
def test_campos_fechados(nome: str) -> None:
    recebido = abrir(INVALIDOS[nome])
    assert recebido.pacote is None
    assert recebido.tipo == ("canario" if nome.startswith("canario") else "coleta")


def test_erro_do_modelo_nao_repete_documento() -> None:
    for modelo, conteudo in (
        (PacoteColeta, _linha("corretores", cnpj=CPF)),
        (PacoteColeta, _linha("corretores", 1, pf=CPF)),
        (PacoteColeta, _linha("corretores", pf=PF)),
    ):
        with pytest.raises(ValueError) as erro:
            modelo.model_validate_json(json.dumps(conteudo))
        assert not any(r in str(erro.value) for r in RESERVADOS if r != "pf-")


# --- gravação ---


@pytest.fixture
def gravar(
    tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> Callable[..., Saida]:
    def gravar(conteudo: dict[str, Any] | bytes, *opcoes: str) -> Saida:
        dados = conteudo if isinstance(conteudo, bytes) else json.dumps(conteudo).encode()
        origem = tmp_path / "pacote.json"
        origem.write_bytes(dados)
        capsys.readouterr()
        codigo = cli.main(["suhai-gravar", str(origem), "--tenant", str(tenant), *opcoes])
        saida = capsys.readouterr()
        for reservado in RESERVADOS:  # só códigos de motivo e contagens
            assert reservado not in saida.out + saida.err
        return codigo, json.loads(saida.out)

    return gravar


def linhas(engine: Engine, sql: str) -> list[tuple[Any, ...]]:
    with engine.begin() as conn:
        return [tuple(r) for r in conn.execute(text(sql))]


def coletas(engine: Engine) -> list[tuple[Any, ...]]:
    return linhas(
        engine, "SELECT tipo, situacao, falha FROM suhai_coletas ORDER BY coletada_em, falha"
    )


def versoes(engine: Engine) -> list[tuple[Any, ...]]:
    """Todas as linhas de total, da mais antiga para a mais nova."""
    return linhas(
        engine,
        "SELECT to_char(mes, 'YYYY-MM'), documento, corretor_codigo, quantidade, valor_centavos"
        " FROM suhai_totais t JOIN suhai_coletas c ON c.id = t.coleta_id"
        " ORDER BY c.coletada_em, 1, 2, 3",
    )


def recusada(saida: Saida, motivo: str) -> None:
    assert saida == (1, {"resultado": "recusada", "motivo": motivo})


def test_grava_totais_e_pf_sem_ligar_corretora(gravar: Any, owner_engine: Engine) -> None:
    assert gravar(pacote(*BASE)) == (
        0,
        {
            "resultado": "gravada",
            "tipo": "coleta",
            "contagens": {
                "linhas": 4, "corretores": 3, "novas": 4, "alteradas": 0, "zeradas": 0,
                "sem_corretora": 2,
            },
        },
    )  # fmt: skip
    assert versoes(owner_engine) == sorted(BASE)
    assert linhas(
        owner_engine,
        "SELECT DISTINCT corretor_codigo, pf_codigo, corretor_id FROM suhai_totais ORDER BY 1",
    ) == [(A, None, None), (B, PF, None)]
    assert linhas(
        owner_engine, "SELECT situacao, periodo_ini, periodo_fim, contagens FROM suhai_coletas"
    ) == [
        (
            "ok", date(2026, 11, 1), date(2026, 12, 31),
            {
                "linhas": 4, "corretores": 3, "novas": 4, "alteradas": 0, "zeradas": 0,
                "sem_corretora": 2,
            },
        )
    ]  # fmt: skip


def test_mesmo_pacote_duas_vezes_nao_grava_nada(gravar: Any, owner_engine: Engine) -> None:
    for conteudo in (pacote(*BASE), falhou(coletada_em=em(29)), canario(coletada_em=em(30))):
        gravar(conteudo)
        antes = coletas(owner_engine), versoes(owner_engine)
        assert gravar(conteudo) == (0, {"resultado": "repetida"})
        assert (coletas(owner_engine), versoes(owner_engine)) == antes


def test_sem_mudanca_so_cria_a_coleta(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(*BASE))
    assert gravar(pacote(*BASE, quando=em(29)))[0] == 0
    assert len(coletas(owner_engine)) == 2
    assert versoes(owner_engine) == sorted(BASE)


def test_so_o_que_mudou_vira_linha_e_quem_sumiu_fica_com_zero(
    gravar: Any, owner_engine: Engine
) -> None:
    gravar(pacote(*BASE))
    mudou, nova = (NOV, "apolice", A, 2, 20_001), (DEZ, "apolice", C, 1, 700)
    # sumiu: B da apólice de novembro
    segunda = pacote(mudou, *BASE[2:], nova, quando=em(29))
    contagens = gravar(segunda)[1]["contagens"]
    assert (contagens["novas"], contagens["alteradas"], contagens["zeradas"]) == (1, 1, 1)
    zerada = (NOV, "apolice", B, 0, 0)
    depois = sorted(BASE) + sorted([mudou, zerada, nova])
    assert versoes(owner_engine) == depois
    # a que já está em zero não ganha outra linha, e pode voltar
    gravar(segunda | {"coletada_em": em(30)})
    assert versoes(owner_engine) == depois
    gravar(pacote(mudou, *BASE[1:], nova, quando=em(31)))
    assert versoes(owner_engine) == [*depois, BASE[1]]
    # o pseudônimo da que sumiu continua na linha com zero
    assert linhas(
        owner_engine, f"SELECT DISTINCT pf_codigo FROM suhai_totais WHERE corretor_codigo = '{B}'"
    ) == [(PF,)]


def test_corretor_fora_da_lista_mantem_o_pf_e_nao_vira_mudanca(
    gravar: Any, owner_engine: Engine
) -> None:
    gravar(pacote(*BASE))
    gravar(pacote(*BASE, quando=em(29), corretores=[]))
    assert versoes(owner_engine) == sorted(BASE)
    # já o pseudônimo que mudou na lista é versão nova
    gravar(pacote(*BASE, quando=em(30), corretores=[{"codigo": B, "pf": "pf-ba9876543210"}]))
    assert versoes(owner_engine) == [*sorted(BASE), BASE[1]]
    # sumiu do painel; depois só o pseudônimo muda: versão nova, mas não é outra zerada
    sem_b = (BASE[0], *BASE[2:])
    assert gravar(pacote(*sem_b, quando=em(31, 9)))[1]["contagens"]["zeradas"] == 1
    trocou = pacote(*sem_b, quando=em(31, 10), corretores=[{"codigo": B, "pf": "pf-aaaaaaaaaaaa"}])
    assert gravar(trocou)[1]["contagens"]["zeradas"] == 0


def test_mes_fora_do_pacote_nao_e_zerado(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(*BASE))
    gravar(pacote(BASE[3], quando=em(29), meses=[DEZ]))
    assert versoes(owner_engine) == sorted(BASE)


# --- vínculo com o CRM (regras 7 e 8) ---


@pytest.fixture
def corretor(owner_engine: Engine, tenant: uuid.UUID) -> Callable[..., uuid.UUID]:
    """Cria a corretora e, se pedido, o código dela no vínculo ou no alias."""
    donos: dict[uuid.UUID, uuid.UUID] = {}

    def criar(
        documento: str,
        vinculo: str | None = None,
        alias: str | None = None,
        *,
        revisao: str = "auto",
        seguradora: str = "suhai",
        dono: uuid.UUID = tenant,
    ) -> uuid.UUID:
        if dono not in donos:
            donos[dono] = criar_usuario(owner_engine, dono, f"{dono}@teste.local")
        p = {"t": dono, "s": seguradora, "v": vinculo, "a": alias, "r": revisao}
        with owner_engine.begin() as conn:
            novo: uuid.UUID = conn.execute(
                text(
                    "INSERT INTO corretores (tenant_id, tipo, nome, documento, responsavel_id)"
                    " VALUES (:t, CAST(:tipo AS tipo_pessoa), 'Corretora Inventada', :d, :u)"
                    " RETURNING id"
                ),
                p | {"tipo": "pf" if len(documento) == 11 else "pj", "d": documento}
                | {"u": donos[dono]},
            ).scalar_one()  # fmt: skip
            if vinculo:
                conn.execute(
                    text(
                        "INSERT INTO vinculos_seguradora (tenant_id, corretor_id, seguradora,"
                        " codigo_na_seguradora, fonte) VALUES (:t, :c, :s, :v, 'portal')"
                    ),
                    p | {"c": novo},
                )
            if alias:
                conn.execute(
                    text(
                        "INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo,"
                        " corretor_id, status_revisao)"
                        " VALUES (:t, :s, :a, :c, CAST(:r AS status_alias))"
                    ),
                    p | {"c": novo},
                )
        return novo

    return criar


def anonimizar(engine: Engine, corretor_id: uuid.UUID) -> None:
    """Só a marca: prova que o gravador a olha, mesmo com documento e códigos ainda no lugar."""
    with engine.begin() as conn:
        conn.execute(
            text("UPDATE corretores SET anonimizado_em = now() WHERE id = :c"), {"c": corretor_id}
        )


def um(codigo: str = A, quando: str = "", **documento: str) -> dict[str, Any]:
    """Pacote com uma corretora só, com o documento que a lista do portal trouxe."""
    return pacote(
        (DEZ, "apolice", codigo, 1, 100),
        quando=quando,
        corretores=[{"codigo": codigo, **documento}],
    )


def ligadas(engine: Engine) -> list[uuid.UUID | None]:
    """A corretora de cada linha de total, da mais antiga para a mais nova."""
    return [
        r[0]
        for r in linhas(
            engine,
            "SELECT t.corretor_id FROM suhai_totais t JOIN suhai_coletas c ON c.id = t.coleta_id"
            " ORDER BY c.coletada_em, t.mes, t.documento, t.corretor_codigo",
        )
    ]


def sem_corretora(saida: Saida) -> int:
    assert saida[1]["resultado"] == "gravada"
    return int(saida[1]["contagens"]["sem_corretora"])


@pytest.mark.parametrize(
    ("cadastro", "documento"),
    [
        ({"documento": CNPJ_2, "vinculo": A}, {}),
        ({"documento": CPF, "vinculo": PF_CPF}, {"pf": PF_CPF}),
        ({"documento": CNPJ_2, "alias": A}, {}),
        ({"documento": CNPJ_2, "alias": A, "revisao": "aprovado"}, {}),
        # o alias aponta para outro documento: prova que não foi o passo 3 que ligou
        ({"documento": CPF_2, "alias": PF}, {"pf": PF}),
        ({"documento": CNPJ}, {"cnpj": CNPJ}),
        ({"documento": CPF}, {"pf": PF_CPF}),
    ],
    ids=["vinculo", "vinculo_pf", "alias", "alias_aprovado", "alias_pf", "cnpj", "cpf"],
)
def test_liga_por_cada_passo_e_ignora_anonimizado(
    gravar: Any, corretor: Any, owner_engine: Engine, cadastro: Any, documento: Any
) -> None:
    dona = corretor(**cadastro)
    assert sem_corretora(gravar(um(**documento))) == 0
    assert ligadas(owner_engine) == [dona]
    anonimizar(owner_engine, dona)
    assert sem_corretora(gravar(um(quando=em(29), **documento))) == 1
    assert ligadas(owner_engine) == [dona, None]


@pytest.mark.parametrize("revisao", ["pendente", "rejeitado"])
def test_alias_sem_aprovacao_nao_liga(
    gravar: Any, corretor: Any, owner_engine: Engine, revisao: str
) -> None:
    corretor(CNPJ_2, alias=A, revisao=revisao)
    assert sem_corretora(gravar(um())) == 1
    assert ligadas(owner_engine) == [None]


def test_passos_na_ordem(gravar: Any, corretor: Any, owner_engine: Engine) -> None:
    por_documento = corretor(CNPJ)
    gravar(um(cnpj=CNPJ))
    por_alias = corretor(CNPJ_2, alias=A)
    gravar(um(cnpj=CNPJ, quando=em(29)))
    por_vinculo = corretor(CPF_2, vinculo=A)
    gravar(um(cnpj=CNPJ, quando=em(30)))
    assert ligadas(owner_engine) == [por_documento, por_alias, por_vinculo]
    # anonimizado não ocupa o passo: a busca segue para o seguinte
    anonimizar(owner_engine, por_vinculo)
    gravar(um(cnpj=CNPJ, quando=em(31)))
    assert ligadas(owner_engine)[-1] == por_alias


@pytest.mark.parametrize("campo", ["vinculo", "alias"])
def test_dois_candidatos_no_passo_ficam_sem_corretora(
    gravar: Any, corretor: Any, owner_engine: Engine, campo: str
) -> None:
    corretor(CNPJ_2, **{campo: A})
    outra = corretor(CPF, **{campo: PF_CPF})  # o documento só casa com esta, mas o passo já parou
    assert sem_corretora(gravar(um(pf=PF_CPF))) == 1
    assert ligadas(owner_engine) == [None]
    # sem um dos dois, deixa de haver dúvida
    anonimizar(owner_engine, outra)
    assert sem_corretora(gravar(um(pf=PF_CPF, quando=em(29)))) == 0


def test_mesmo_codigo_em_dois_vinculos_fica_sem_corretora(
    gravar: Any, corretor: Any, owner_engine: Engine
) -> None:
    corretor(CNPJ, vinculo=A)
    corretor(CNPJ_2, vinculo=A)
    assert sem_corretora(gravar(um(cnpj=CNPJ))) == 1
    assert ligadas(owner_engine) == [None]


def test_dois_documentos_com_o_mesmo_pf_ficam_sem_corretora(
    gravar: Any, corretor: Any, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    corretor(CPF)
    corretor(CPF_2)
    monkeypatch.setattr(gravador, "pf_codigo", lambda _: PF)
    assert sem_corretora(gravar(um(pf=PF))) == 1
    assert ligadas(owner_engine) == [None]


def test_outro_tenant_ou_seguradora_nunca_e_candidato(
    gravar: Any, corretor: Any, owner_engine: Engine
) -> None:
    outro = criar_inquilino(owner_engine, "Outra assessoria")
    corretor(CNPJ, vinculo=A, alias=A, dono=outro)
    corretor(CPF, vinculo=PF_CPF, alias=PF_CPF, dono=outro)
    corretor(CNPJ_2, vinculo=A, alias=A, seguradora="ezze")
    dois = pacote(
        (DEZ, "apolice", A, 1, 100),
        (DEZ, "apolice", B, 1, 100),
        corretores=[{"codigo": A, "cnpj": CNPJ}, {"codigo": B, "pf": PF_CPF}],
    )
    assert sem_corretora(gravar(dois)) == 2
    assert ligadas(owner_engine) == [None, None]


def test_ligacao_refeita_vira_linha_nova_e_nada_mais_e_gravado(
    gravar: Any, corretor: Any, owner_engine: Engine
) -> None:
    contar = (
        "SELECT (SELECT count(*) FROM corretores), (SELECT count(*) FROM vinculos_seguradora),"
        " (SELECT count(*) FROM aliases_seguradora)"
    )
    assert sem_corretora(gravar(pacote(*BASE))) == 2  # corretoras, não linhas
    assert linhas(owner_engine, contar) == [(0, 0, 0)]
    dona = corretor(CNPJ_2, vinculo=A)
    contagens = gravar(pacote(*BASE, quando=em(29)))[1]["contagens"]
    assert (contagens["alteradas"], contagens["sem_corretora"]) == (3, 1)
    # os números se repetem nas linhas de A; as antigas continuam como estavam
    so_a = sorted(t for t in BASE if t[2] == A)
    assert versoes(owner_engine) == sorted(BASE) + so_a
    assert ligadas(owner_engine) == [None] * 4 + [dona] * 3
    assert linhas(owner_engine, contar) == [(1, 1, 0)]
    # sem mudança nenhuma, nem de vínculo, não há linha nova
    assert sem_corretora(gravar(pacote(*BASE, quando=em(30)))) == 1
    assert len(ligadas(owner_engine)) == 7


def test_fora_da_lista_liga_pelo_codigo_ou_pelo_pf_guardado(
    gravar: Any, corretor: Any, owner_engine: Engine
) -> None:
    por_codigo, por_pf = corretor(CNPJ_2, vinculo=A), corretor(CPF)
    totais = ((DEZ, "apolice", A, 1, 100), (DEZ, "apolice", B, 1, 100))
    gravar(pacote(*totais, corretores=[{"codigo": B, "pf": PF_CPF}]))
    assert sem_corretora(gravar(pacote(*totais, quando=em(29), corretores=[]))) == 0
    assert ligadas(owner_engine) == [por_codigo, por_pf]


def test_pf_fora_da_lista_continua_ligada_em_mes_e_documento_novos(
    gravar: Any, corretor: Any, owner_engine: Engine
) -> None:
    dona = corretor(CPF)
    antes: Total = (NOV, "apolice", A, 1, 100)
    gravar(pacote(antes, corretores=[{"codigo": A, "pf": PF_CPF}]))
    novos: tuple[Total, ...] = ((NOV, "endosso", A, 1, 50), (DEZ, "apolice", A, 1, 100))
    assert sem_corretora(gravar(pacote(antes, *novos, quando=em(29), corretores=[]))) == 0
    assert ligadas(owner_engine) == [dona] * 3


# --- conferência (regras 17 a 19) ---


@pytest.mark.parametrize("campo", ["quantidade", "valor_centavos"])
@pytest.mark.parametrize("indice", range(4))  # cada mês e documento
def test_painel_nao_fecha(gravar: Any, owner_engine: Engine, campo: str, indice: int) -> None:
    gravar(pacote(*BASE))
    errado = pacote((NOV, "apolice", A, 9, 9), *BASE[1:], quando=em(29))
    errado["status"][indice][campo] += 1
    errado["status"][indice]["nome"] = "Emitida"
    recusada(gravar(errado), "painel_nao_fecha")
    assert coletas(owner_engine)[1] == ("coleta", "falha", "painel_nao_fecha")
    assert versoes(owner_engine) == sorted(BASE)


@pytest.mark.parametrize(("quantidade", "valor"), [(1, 0), (0, 1), (-1, -5_000)])
@pytest.mark.parametrize("documento", ["apolice", "endosso"])
def test_status_novo_recusa_e_nao_grava_total(
    gravar: Any,
    owner_engine: Engine,
    caplog: pytest.LogCaptureFixture,
    documento: str,
    quantidade: int,
    valor: int,
) -> None:
    gravar(pacote(*BASE))
    novo = pacote((NOV, "apolice", A, 9, 9), *BASE[1:], quando=em(29))
    novo["status"].append(linha_status(DEZ, documento, quantidade, valor, NOVO))
    if documento == "endosso":  # a linha de nome nulo do par vazio não convive com outra
        del novo["status"][3]
    # a soma não fecha, mas o motivo é o status
    recusada(gravar(novo), "status_desconhecido")
    assert coletas(owner_engine)[1] == ("coleta", "falha", "status_desconhecido")
    assert versoes(owner_engine) == sorted(BASE)
    assert NOVO not in caplog.text


def test_status_novo_junto_de_emitida_recusa_mesmo_com_a_soma_batendo(
    gravar: Any, owner_engine: Engine
) -> None:
    p = pacote(*BASE)
    p["status"][0] = linha_status(NOV, "apolice", 3, 30_001)
    p["status"].append(linha_status(NOV, "apolice", 2, 20_002, NOVO))
    recusada(gravar(p), "status_desconhecido")
    assert versoes(owner_engine) == []


@pytest.mark.parametrize("nome", ["Pré-emitida", "Cancelada/Recusada", "Em ana\u0301lise"])
def test_nome_com_sinal_segue_a_regra_do_status(gravar: Any, nome: str) -> None:
    p = pacote(*BASE)
    p["status"].append(linha_status(NOV, "apolice", 0, 0, nome))
    assert gravar(p)[0] == 0
    p = pacote(*BASE, quando=em(29))
    p["status"].append(linha_status(NOV, "apolice", 1, 1, nome))
    recusada(gravar(p), "status_desconhecido")


def test_status_desconhecido_vem_antes_de_portal_vazio(gravar: Any) -> None:
    gravar(pacote(*BASE))
    vazio = pacote(quando=em(29))
    vazio["status"][0] = linha_status(NOV, "apolice", 1, 1, NOVO)
    recusada(gravar(vazio), "status_desconhecido")


@pytest.mark.parametrize("emitida", ["Emitida", " EMITIDA ", "emitida", "Emitida\u00a0"])
def test_status_novo_zerado_passa_e_soma_das_linhas_fecha(
    gravar: Any, owner_engine: Engine, emitida: str
) -> None:
    p = pacote(*BASE)
    p["status"][0] = linha_status(NOV, "apolice", 5, 50_003, emitida)
    p["status"].append(linha_status(NOV, "apolice", 0, 0, NOVO))
    p["status"].append(linha_status(NOV, "apolice", 0, 0, "Em análise"))
    assert gravar(p)[0] == 0
    assert versoes(owner_engine) == sorted(BASE)


@pytest.mark.parametrize("zerado", [(), ((NOV, "endosso", A, 0, 0),)])
def test_portal_vazio_so_com_valor_gravado(
    gravar: Any, owner_engine: Engine, zerado: tuple[Total, ...]
) -> None:
    assert gravar(pacote(*BASE))[0] == 0  # endosso de dezembro vazio e sem nada gravado: aceito
    assert gravar(pacote(*BASE, quando=em(29)))[0] == 0
    recusada(gravar(pacote(*BASE[:2], *zerado, BASE[3], quando=em(30))), "portal_vazio")
    assert coletas(owner_engine)[2] == ("coleta", "falha", "portal_vazio")
    assert versoes(owner_engine) == sorted(BASE)


def test_mes_sem_producao_e_coleta_boa(gravar: Any, owner_engine: Engine) -> None:
    assert gravar(pacote())[0] == 0
    assert gravar(pacote(quando=em(29)))[0] == 0
    assert coletas(owner_engine) == [("coleta", "ok", None)] * 2
    assert versoes(owner_engine) == []


@pytest.mark.parametrize("nome", INVALIDOS)
def test_pacote_invalido_so_registra_a_coleta(gravar: Any, owner_engine: Engine, nome: str) -> None:
    recusada(gravar(INVALIDOS[nome]), "pacote_invalido")
    tipo = "canario" if nome.startswith("canario") else "coleta"
    assert coletas(owner_engine) == [(tipo, "falha", "pacote_invalido")]
    assert versoes(owner_engine) == []


def test_ilegivel_so_avisa(gravar: Any, owner_engine: Engine) -> None:
    recusada(gravar(b"{"), "pacote_ilegivel")
    recusada(gravar(sem_corpo(falha="erro_portal", coletada_em="ontem")), "pacote_ilegivel")
    assert coletas(owner_engine) == []


def test_pacote_grande_demais(gravar: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gravador, "MAX_PACOTE", 10)
    recusada(gravar(pacote()), "pacote_ilegivel")


# --- falha, canário e ordem dos pacotes (regra 22) ---


def test_falhas_iguais_em_dias_diferentes_sao_duas_linhas(
    gravar: Any, owner_engine: Engine
) -> None:
    for dia in (28, 29):
        recusada(gravar(falhou("navegador_sem_login", coletada_em=em(dia))), "navegador_sem_login")
    assert coletas(owner_engine) == [("coleta", "falha", "navegador_sem_login")] * 2


def test_falha_fora_da_lista_nao_e_repetida(gravar: Any, owner_engine: Engine) -> None:
    for dia, codigo in ((28, f"erro no {CPF}"), (29, "painel_nao_fecha")):
        recusada(gravar(falhou(codigo, coletada_em=em(dia))), "falha_na_coleta")
    recusada(gravar(falhou("captcha_no_portal", tipo="canario")), "captcha_no_portal")
    assert sorted(coletas(owner_engine)) == [
        ("canario", "falha", "captcha_no_portal"),
        ("coleta", "falha", "falha_na_coleta"),
        ("coleta", "falha", "falha_na_coleta"),
    ]


def test_canario_so_registra_a_coleta(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(*BASE))
    assert gravar(canario(coletada_em=em(29))) == (
        0,
        {"resultado": "gravada", "tipo": "canario", "contagens": {"corretoras": 3}},
    )
    assert coletas(owner_engine)[1] == ("canario", "ok", None)
    assert versoes(owner_engine) == sorted(BASE)


def test_canario_ou_falha_mais_nova_nao_barra_a_coleta_pendente(
    gravar: Any, owner_engine: Engine
) -> None:
    gravar(canario(coletada_em=em(30)))
    gravar(falhou(coletada_em=em(30, 12)))
    gravar(pacote(*BASE, quando=em(30, 13), versao=2))
    assert gravar(pacote(*BASE))[0] == 0
    assert versoes(owner_engine) == sorted(BASE)


def test_pacote_mais_antigo_nao_grava_nada(gravar: Any, owner_engine: Engine) -> None:
    gravar(pacote(BASE[3], quando=em(29), meses=[DEZ]))
    antes = coletas(owner_engine), versoes(owner_engine)
    # basta um mês em comum; na mesma hora também não há como saber qual vale
    recusada(gravar(pacote(*BASE)), "pacote_antigo")
    recusada(gravar(pacote(quando=em(29), meses=[DEZ])), "pacote_antigo")
    assert (coletas(owner_engine), versoes(owner_engine)) == antes
    # mês que a mais nova não cobriu entra
    assert gravar(pacote(*BASE[:3], meses=[NOV]))[0] == 0
    assert sorted(versoes(owner_engine)) == sorted(BASE)


# --- banco e comando ---


def test_erro_no_meio_desfaz_tudo(
    gravar: Any, owner_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    def quebrar(*_: Any) -> None:
        with owner_engine.connect() as conn:
            conn.execute(text("SELECT 1/0"))

    monkeypatch.setattr(gravador, "_inserir_totais", quebrar)  # a coleta já foi inserida
    recusada(gravar(pacote(*BASE)), "falha_banco")
    assert coletas(owner_engine) == []


def test_ensaio_confere_e_nao_grava_nada(gravar: Any, owner_engine: Engine) -> None:
    codigo, saida = gravar(pacote(*BASE), "--dry-run")
    assert (codigo, saida["resultado"], saida["contagens"]["novas"]) == (0, "ensaio", 4)
    assert saida["contagens"]["sem_corretora"] == 2
    recusada(gravar(falhou(), "--dry-run"), "erro_portal")
    assert coletas(owner_engine) == []


def test_dois_tenants_nao_se_misturam(gravar: Any, owner_engine: Engine) -> None:
    outro = ("--tenant", str(criar_inquilino(owner_engine, "Outra assessoria")))
    assert gravar(pacote(*BASE, quando=em(30)), *outro)[0] == 0
    # nem antigo, nem portal vazio, nem repetido por causa do outro
    assert gravar(pacote())[1]["resultado"] == "gravada"
    assert gravar(pacote(*BASE, quando=em(30)))[1]["contagens"]["novas"] == 4


def test_espera_a_trava_do_tenant(
    gravar: Any, owner_engine: Engine, tenant: uuid.UUID, monkeypatch: pytest.MonkeyPatch
) -> None:
    outro = ("--tenant", str(criar_inquilino(owner_engine, "Outra assessoria")))
    monkeypatch.setenv("PGOPTIONS", "-c lock_timeout=300ms")  # vale para o engine do comando
    with owner_engine.begin() as conn:
        gravador._travar(conn, tenant)
        recusada(gravar(pacote(*BASE)), "falha_banco")
        assert gravar(pacote(*BASE), *outro)[0] == 0  # a trava é por tenant
    assert gravar(pacote(*BASE))[0] == 0


def test_comando_sem_banco_tenant_ou_arquivo(
    tenant: uuid.UUID, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    falta = str(tmp_path / "nao-existe.json")
    assert cli.main(["suhai-gravar", falta, "--tenant", "Inexistente"]) == 2
    assert "tenant_inexistente" in capsys.readouterr().err
    assert cli.main(["suhai-gravar", falta, "--tenant", str(tenant)]) == 1
    assert json.loads(capsys.readouterr().out)["motivo"] == "pacote_ilegivel"
    assert gravador.suhai_gravar_cli(None, Path(falta), str(tenant), False) == 2
