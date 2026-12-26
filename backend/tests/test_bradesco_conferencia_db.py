"""Spec 058: segundo cálculo do Bradesco pelas linhas guardadas. Só dados fictícios."""

# ruff: noqa: F811
import json
import subprocess
import uuid
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import DBAPIError

from app.producao.bradesco_conferencia import _folga
from tests.conftest import criar_sessao, criar_usuario
from tests.test_carteira_db import contexto, sqlstate
from tests.test_metas_c1 import Time, time_a, time_b  # noqa: F401
from tests.test_metas_c5 import sinc, sql, vigencia, vincular

ROTA = "/producao/bradesco/conferencia"
REF = date(2027, 3, 10)
COMPETENCIA = date(2027, 3, 1)
MARCA = "MARCADOR-FICTICIO"
# Escrito à mão: (corretora 1, corretora 2, total do grupo).
VALORES = {
    ("mes", "auto"): ("60.10", "40.00", "100.10"),
    ("mes", "residencial"): ("30.00", "20.00", "50.00"),
    ("mes", "demais_re"): ("0.35", "0.00", "0.35"),
    ("mes", "total"): ("90.45", "60.00", "150.45"),
    ("ano", "total"): ("900.45", "600.00", "1500.45"),
}
PARCELAS = ("10.10", "20.20", "-5.05")  # soma 25.25


def importar(
    engine: Engine,
    time: Time,
    fonte: str,
    resumo: dict[str, Any],
    referencia: date = REF,
    situacao: str = "ativo",
) -> uuid.UUID:
    [r] = sql(
        engine,
        """INSERT INTO importacoes_producao
        (tenant_id,fonte,referencia,situacao,importado_por,confirmado_em,arquivo_nome,resumo)
        VALUES (:t,CAST(:f AS fonte_producao),:r,CAST(:s AS situacao_importacao),:u,now(),:n,
                CAST(:j AS jsonb)) RETURNING id""",
        t=time.tenant,
        f=fonte,
        r=referencia,
        s=situacao,
        u=time.ids["gestor"],
        n=MARCA,
        j=json.dumps(resumo),
    )
    ident: uuid.UUID = r.id
    return ident


def bi(engine: Engine, time: Time, fonte: str = "bi_xlsx", **opcoes: Any) -> uuid.UUID:
    ident = importar(engine, time, fonte, {"soma": 1500.45}, **opcoes)
    for (periodo, produto), (um, dois, total) in VALORES.items():
        chave = {"t": time.tenant, "i": ident, "pe": periodo, "pr": produto}
        sql(
            engine,
            """INSERT INTO producao_grupo (tenant_id,importacao_id,periodo,produto,realizado)
            VALUES (:t,:i,CAST(:pe AS periodo_producao),CAST(:pr AS produto_producao),
                    CAST(:v AS numeric))""",
            v=total,
            **chave,
        )
        for linha, valor in enumerate((um, dois)):
            sql(
                engine,
                """INSERT INTO producao_corretor
                (tenant_id,importacao_id,linha_origem,nome_origem,periodo,produto,realizado)
                VALUES (:t,:i,:l,:n,CAST(:pe AS periodo_producao),
                        CAST(:pr AS produto_producao),CAST(:v AS numeric))""",
                l=linha,
                n=f"{MARCA} {linha}",
                v=valor,
                **chave,
            )
    return ident


def premio(engine: Engine, time: Time, **opcoes: Any) -> uuid.UUID:
    ident = importar(
        engine,
        time,
        "premio_aceito_xls",
        {"soma": 25.25, "parcelas": 3},
        **{"referencia": COMPETENCIA, **opcoes},
    )
    for linha, valor in enumerate(PARCELAS):  # nenhuma tem corretora vinculada
        sql(
            engine,
            """INSERT INTO premio_aceito_parcelas (tenant_id,importacao_id,linha_origem,
            competencia,premio,apolice,nome_corretor,segurado_nome)
            VALUES (:t,:i,:l,:c,CAST(:v AS numeric),:m,:m,:m)""",
            t=time.tenant,
            i=ident,
            l=linha,
            c=COMPETENCIA,
            v=valor,
            m=MARCA,
        )
    for produto, valor, quantidade in (("auto", "30.30", 2), ("residencial", "-5.05", 1)):
        sql(
            engine,
            """INSERT INTO premio_aceito_corretor
            (tenant_id,importacao_id,competencia,produto,premio,parcelas,apolices)
            VALUES (:t,:i,:c,CAST(:p AS produto_producao),CAST(:v AS numeric),:q,1)""",
            t=time.tenant,
            i=ident,
            c=COMPETENCIA,
            p=produto,
            v=valor,
            q=quantidade,
        )
    return ident


def ver(time: Time, ident: uuid.UUID, quem: str = "editor") -> dict[tuple[Any, ...], Any]:
    resposta = time.cliente(quem).get(ROTA)
    assert resposta.status_code == 200, resposta.text
    assert MARCA not in resposta.text
    [imp] = [i for i in resposta.json() if i["importacao_id"] == str(ident)]
    return {(m["medida"], m["periodo"], m["produto"]): m for m in imp["medidas"]}


def estado(medida: dict[str, Any]) -> tuple[str, str | None]:
    return medida["situacao"], medida["motivo"]


MES_AUTO = ("producao", "mes", "auto")
ANO = ("producao", "ano", "total")
METAS_AUTO = ("metas", "mes", "auto")
PREMIO = ("premio_aceito", None, None)
QUANTIDADE = ("premio_aceito_parcelas", None, None)


@pytest.fixture
def aplicada(owner_engine: Engine, time_a: Time) -> uuid.UUID:
    vigencia(owner_engine, time_a)
    assert vincular(time_a, "--automatico", "on") == 0
    ident = bi(owner_engine, time_a)
    assert sinc(owner_engine, time_a, ident, "2027-03-10") == "aplicada"
    return ident


def test_bi_que_confere(time_a: Time, aplicada: uuid.UUID) -> None:
    medidas = ver(time_a, aplicada)
    ano = medidas[ANO]
    assert estado(ano) == ("confere", None)
    assert (ano["publicado"], ano["refeito"], ano["guardado"]) == ("1500.45",) * 3
    # o resumo só guarda o total do ano: nas outras a terceira ponta não existe
    for chave, medida in medidas.items():
        if chave[0] == "producao" and chave != ANO:
            assert estado(medida) == ("parcial", "resumo_nao_cobre")
            assert medida["guardado"] is None and Decimal(medida["diferenca"]) == 0
    for produto, valor in (("auto", "100.10"), ("residencial", "50"), ("demais_re", "0.35")):
        metas = medidas["metas", "mes", produto]
        assert estado(metas) == ("confere", None)
        for ponta in ("publicado", "refeito", "guardado"):
            assert Decimal(metas[ponta]) == Decimal(valor)
    for medida in ("comissao", "cancelamento"):
        assert estado(medidas[medida, None, None]) == ("sem_prova", "fora_do_arquivo")


@pytest.mark.parametrize(
    ("mudanca", "chave", "motivo"),
    [
        (
            "UPDATE producao_corretor SET realizado = realizado + 1.01"
            " WHERE importacao_id = :i AND linha_origem = 0",
            MES_AUTO,
            "diferente",
        ),
        (
            "UPDATE producao_corretor SET realizado = realizado + 1"
            " WHERE importacao_id = :i AND linha_origem = 0",
            MES_AUTO,
            "dentro_da_tolerancia_da_importacao",
        ),
        (
            "UPDATE producao_grupo SET realizado = realizado + 1 WHERE importacao_id = :i",
            METAS_AUTO,
            "diferente",
        ),
        (
            "UPDATE producao_grupo SET realizado = realizado + 1 WHERE importacao_id = :i",
            MES_AUTO,
            "dentro_da_tolerancia_da_importacao",
        ),
        (
            "UPDATE importacoes_producao SET resumo = '{\"soma\": 1501.45}' WHERE id = :i",
            ANO,
            "guardado_diferente",
        ),
        (
            "UPDATE metas_leituras_coleta SET produtos = produtos || '{\"auto\": 10110}'"
            " WHERE importacao_producao_id = :i",
            METAS_AUTO,
            "guardado_diferente",
        ),
        (
            "UPDATE metas_acumulados SET produtos = produtos || '{\"auto\": 10110}'"
            " WHERE importacao_producao_id = :i",
            METAS_AUTO,
            "diferente",
        ),
    ],
)
def test_um_real_alterado_diverge(
    time_a: Time,
    owner_engine: Engine,
    aplicada: uuid.UUID,
    mudanca: str,
    chave: tuple[Any, ...],
    motivo: str,
) -> None:
    sql(owner_engine, mudanca, i=aplicada)
    assert estado(ver(time_a, aplicada)[chave]) == ("diverge", motivo)


def test_folga_e_um_centavo_por_linha(time_a: Time, owner_engine: Engine) -> None:
    ident = bi(owner_engine, time_a, fonte="mapa_pdf")
    mudar = "UPDATE producao_grupo SET realizado = realizado + 0.01 WHERE importacao_id = :i"
    for _ in range(2):  # duas corretoras: cabem 2 centavos
        sql(owner_engine, mudar, i=ident)
    medidas = ver(time_a, ident)
    assert estado(medidas[MES_AUTO]) == ("parcial", "resumo_nao_cobre")
    assert medidas[MES_AUTO]["diferenca"] == "-0.02"  # a folga não esconde a diferença
    # contra o resumo é um valor só: 1 centavo
    assert estado(medidas[ANO]) == ("diverge", "guardado_diferente")
    assert not [c for c in medidas if c[0] == "metas"]  # as Metas não recebem o Mapa
    sql(owner_engine, mudar, i=ident)
    assert estado(ver(time_a, ident)[MES_AUTO]) == (
        "diverge",
        "dentro_da_tolerancia_da_importacao",
    )


@pytest.mark.parametrize(
    ("linhas", "esperada"), [(0, "0.00"), (98, "0.98"), (99, "0.99"), (100, "0.99"), (5000, "0.99")]
)
def test_folga_nunca_chega_a_um_real(linhas: int, esperada: str) -> None:
    assert _folga(linhas) == Decimal(esperada)


@pytest.mark.parametrize(
    ("grupo", "outro", "soma_guardada", "motivo"),
    [
        ("2003", "50", 2003, "arredondamento_possivel"),
        ("1990", "50", 1990, "arredondamento_possivel"),  # -10: antes "diferente"
        ("2010.5", "50", 2010.5, "diferente"),  # o próprio total tem centavos
        ("2011", "50", 2011, "diferente"),  # passa de 0,5 x (20 + 1)
        ("2200", "50", 2200, "diferente"),
        ("2001", "50.10", 2001, "dentro_da_tolerancia_da_importacao"),  # centavos em outro produto
        ("2003", "50", 2010, "guardado_diferente"),  # o arredondamento não esconde a 3ª ponta
    ],
)
def test_arredondamento_possivel_so_em_arquivo_sem_centavos(
    time_a: Time, owner_engine: Engine, grupo: str, outro: str, soma_guardada: float, motivo: str
) -> None:
    ident = importar(owner_engine, time_a, "bi_xlsx", {"soma": soma_guardada})
    for periodo, produto, linhas, valor, total in (
        ("ano", "total", 20, "100", grupo),
        ("mes", "auto", 1, outro, outro),
    ):
        chave = {"t": time_a.tenant, "i": ident, "pe": periodo, "pr": produto}
        sql(
            owner_engine,
            """INSERT INTO producao_grupo (tenant_id,importacao_id,periodo,produto,realizado)
            VALUES (:t,:i,CAST(:pe AS periodo_producao),CAST(:pr AS produto_producao),
                    CAST(:v AS numeric))""",
            v=total,
            **chave,
        )
        sql(
            owner_engine,
            """INSERT INTO producao_corretor
            (tenant_id,importacao_id,linha_origem,nome_origem,periodo,produto,realizado)
            SELECT :t,:i,n,:n,CAST(:pe AS periodo_producao),CAST(:pr AS produto_producao),
                   CAST(:v AS numeric) FROM generate_series(1, :q) n""",
            n=MARCA,
            v=valor,
            q=linhas,
            **chave,
        )
    medida = ver(time_a, ident)[ANO]
    assert estado(medida) == ("diverge", motivo)
    assert Decimal(medida["diferenca"]) == 2000 - Decimal(grupo)  # o valor segue à vista


def test_premio_aceito_confere_e_diverge(time_a: Time, owner_engine: Engine) -> None:
    ident = premio(owner_engine, time_a)
    medidas = ver(time_a, ident)
    assert estado(medidas[PREMIO]) == ("confere", None)
    assert [medidas[PREMIO][p] for p in ("publicado", "refeito", "guardado")] == ["25.25"] * 3
    assert estado(medidas[QUANTIDADE]) == ("confere", None)
    assert Decimal(medidas[QUANTIDADE]["refeito"]) == 3

    for tabela, filtro, motivo in (
        ("premio_aceito_parcelas", "linha_origem = 0", "diferente"),
        ("premio_aceito_corretor", "produto = 'auto'", "diferente"),
    ):
        mudar = f"UPDATE {tabela} SET premio = premio + :v WHERE importacao_id = :i AND {filtro}"
        sql(owner_engine, mudar, i=ident, v=1)
        assert estado(ver(time_a, ident)[PREMIO]) == ("diverge", motivo)
        sql(owner_engine, mudar, i=ident, v=-1)
    resumo = "UPDATE importacoes_producao SET resumo = CAST(:j AS jsonb) WHERE id = :i"
    sql(owner_engine, resumo, i=ident, j='{"soma": 26.25, "parcelas": 4}')
    medidas = ver(time_a, ident)
    assert estado(medidas[PREMIO]) == ("diverge", "guardado_diferente")
    assert estado(medidas[QUANTIDADE]) == ("diverge", "guardado_diferente")
    sql(owner_engine, resumo, i=ident, j="{}")
    assert estado(ver(time_a, ident)[PREMIO]) == ("parcial", "resumo_ausente")


def test_leitura_das_metas_que_nao_foi_aplicada(time_a: Time, owner_engine: Engine) -> None:
    ident = bi(owner_engine, time_a)
    assert estado(ver(time_a, ident)[METAS_AUTO]) == ("sem_prova", "leitura_ausente")
    vigencia(owner_engine, time_a)
    assert vincular(time_a) == 0  # modo conferência: não conta no acumulado
    assert sinc(owner_engine, time_a, ident, "2027-03-10") == "conferencia"
    medida = ver(time_a, ident)[METAS_AUTO]
    assert estado(medida) == ("parcial", "metas_em_conferencia")
    # nada foi publicado nas Metas: o valor lido sai como guardado
    assert (medida["publicado"], medida["refeito"], medida["guardado"]) == (
        None,
        "100.10",
        "100.1",
    )
    mudar = "UPDATE producao_grupo SET realizado = realizado + :v WHERE importacao_id = :i"
    sql(owner_engine, mudar, i=ident, v=1)
    medida = ver(time_a, ident)[METAS_AUTO]
    assert estado(medida) == ("diverge", "guardado_diferente")
    assert medida["publicado"] is None
    sql(owner_engine, mudar, i=ident, v=-1)
    assert sinc(owner_engine, time_a, ident, "2027-05-10") == "pendente"
    medida = ver(time_a, ident)[METAS_AUTO]
    assert estado(medida) == ("sem_prova", "competencia_fechada")
    assert (medida["publicado"], medida["refeito"]) == (None, "100.10")


def test_acumulado_manual_nao_vale_como_prova(
    time_a: Time, owner_engine: Engine, aplicada: uuid.UUID
) -> None:
    # como metas/importar.py regrava o dia quando o comercial envia o acumulado à mão
    sql(
        owner_engine,
        """UPDATE metas_acumulados SET produtos = produtos || '{"auto": 12000}',
        origem = 'manual', importacao_producao_id = NULL, confirmado_em_origem = NULL
        WHERE importacao_producao_id = :i""",
        i=aplicada,
    )
    medidas = ver(time_a, aplicada)
    for produto in ("auto", "residencial", "demais_re"):
        medida = medidas["metas", "mes", produto]
        assert estado(medida) == ("sem_prova", "manual_existente")
        assert medida["publicado"] is None


def test_acumulado_de_outra_pessoa_ou_dia_nao_entra(
    time_a: Time, owner_engine: Engine, aplicada: uuid.UUID
) -> None:
    for quem, dia in (("davi", REF), ("lia", date(2027, 3, 9)), ("lia", date(2027, 3, 11))):
        sql(
            owner_engine,
            """INSERT INTO metas_acumulados
            SELECT (jsonb_populate_record(a, jsonb_build_object('id', gen_random_uuid(),
                    'usuario_id', CAST(:u AS uuid), 'data', CAST(:d AS date),
                    'produtos', a.produtos || '{"auto": 999}'))).*
              FROM metas_acumulados a WHERE a.data = :r AND a.usuario_id = :lia""",
            u=time_a.ids[quem],
            d=dia,
            r=REF,
            lia=time_a.ids["lia"],
        )
    assert sql(owner_engine, "SELECT count(*) AS n FROM metas_acumulados")[0].n == 4
    assert estado(ver(time_a, aplicada)[METAS_AUTO]) == ("confere", None)


def test_gestor_sem_metas_nao_sabe_se_a_leitura_existe(
    time_a: Time, owner_engine: Engine, aplicada: uuid.UUID
) -> None:
    def metas() -> list[Any]:
        return [m for c, m in ver(time_a, aplicada, "gestor").items() if c[0] == "metas"]

    com_leitura = metas()
    assert {estado(m) for m in com_leitura} == {("sem_prova", "sem_acesso_metas")}
    assert all(m["publicado"] is None and m["guardado"] is None for m in com_leitura)
    sql(owner_engine, "DELETE FROM metas_leituras_coleta")
    assert metas() == com_leitura


def test_substituida_nao_entra_e_vazia_nao_confere(time_a: Time, owner_engine: Engine) -> None:
    bi(owner_engine, time_a, situacao="substituido")
    premio(owner_engine, time_a, situacao="substituido")
    assert time_a.cliente("editor").get(ROTA).json() == []
    for fonte, ref in (("bi_xlsx", REF), ("premio_aceito_xls", COMPETENCIA)):
        vazia = importar(owner_engine, time_a, fonte, {"soma": 0.0, "parcelas": 0}, ref)
        medidas = ver(time_a, vazia)
        assert {m["situacao"] for m in medidas.values()} == {"sem_prova"}
        assert (ANO if fonte == "bi_xlsx" else PREMIO) in medidas


def test_outros_papeis_e_outro_tenant(
    time_a: Time, time_b: Time, owner_engine: Engine, app_engine: Engine
) -> None:
    ident = premio(owner_engine, time_a)
    premio(owner_engine, time_a, situacao="substituido")  # a função também tem de ignorar
    bi(owner_engine, time_a)
    assert time_a.cliente("davi").get(ROTA).status_code == 403
    adm = criar_usuario(owner_engine, time_a.tenant, "adm@exemplo.test", "administrativo")
    time_a.emails["adm"] = "adm@exemplo.test"
    assert time_a.cliente("adm").get(ROTA).status_code == 403
    assert time_b.cliente("editor").get(ROTA).json() == []

    def funcao(time: Time, usuario: uuid.UUID | None) -> list[Any]:
        token = criar_sessao(owner_engine, time.tenant, usuario) if usuario else None
        with app_engine.connect() as conn:
            contexto(conn, time.tenant, token)
            return list(conn.execute(text("SELECT * FROM producao_parcelas_conferir()")))

    assert [tuple(r) for r in funcao(time_a, time_a.ids["gestor"])] == [
        (ident, Decimal("25.25"), 3)
    ]
    assert funcao(time_b, time_b.ids["gestor"]) == []
    for sem_permissao in (time_a.ids["davi"], adm, None):
        with pytest.raises(DBAPIError) as recusa:
            funcao(time_a, sem_permissao)
        assert sqlstate(recusa) == "42501"


def test_migracao_sobe_desce_sobe_sem_abrir_a_tabela(owner_engine: Engine) -> None:
    def alembic(*args: str) -> None:
        raiz = Path(__file__).resolve().parents[1]
        r = subprocess.run(["alembic", *args], cwd=raiz, capture_output=True, text=True)
        assert r.returncode == 0, r.stderr

    permissoes = """SELECT pg_get_userbyid(p.proowner) AS dono, p.prosecdef, p.provolatile,
            p.proconfig,
            ARRAY(SELECT a.grantee::regrole::text FROM aclexplode(p.proacl) a ORDER BY 1) AS quem
       FROM pg_proc p WHERE p.proname = 'producao_parcelas_conferir'"""
    leitura = """SELECT has_table_privilege('crm_app','premio_aceito_parcelas','SELECT')
        OR has_any_column_privilege('crm_app','premio_aceito_parcelas','SELECT') AS le"""

    def no_ar() -> None:
        [f] = sql(owner_engine, permissoes)
        assert (f.dono, f.prosecdef, f.provolatile) == ("crm_owner", True, "s")
        assert f.proconfig == ["search_path=pg_catalog, public, pg_temp"]
        assert f.quem == ["crm_app", "crm_owner"]
        assert sql(owner_engine, leitura)[0].le is False

    no_ar()
    alembic("downgrade", "0105-1")
    assert sql(owner_engine, permissoes) == []
    assert sql(owner_engine, leitura)[0].le is False
    alembic("upgrade", "head")
    no_ar()
