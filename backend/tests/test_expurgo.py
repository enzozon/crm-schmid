"""Spec 020 (T20-4): expurgo dos leads do funil (regra 11) na transação do expurgo manual.
Só dados fictícios.
E o prazo dos dados bancários dos pedidos (#514)."""

import os
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, Engine, text

from app.cadastros import expurgo
from app.robos import metlife_retencao
from tests.conftest import criar_inquilino
from tests.test_producao_db import Pessoa
from tests.test_publico_pedido import CNPJ_B, pedido
from tests.test_publico_pedido import portal as portal
from tests.test_publico_pedido import siteverify as siteverify
from tests.test_publico_pedido import tenant as tenant
from tests.test_publico_pedido import zera_limites as zera_limites
from tests.test_publico_rascunho import criar
from tests.test_robo_metlife_db import _acao, criar_metlife
from tests.test_socios import _enviar


def test_expurgo_de_leads(
    portal: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))  # sem tocar nos uploads da máquina
    velho = criar(portal, contato_nome="Velho")
    recente = criar(portal, contato_nome="Recente")
    com_link = criar(portal, contato_nome="Com Link")
    convertido = criar(portal, cnpj=CNPJ_B, contato_nome="Convertido")
    r = portal.post("/publico/pedidos", json=pedido(cnpj=CNPJ_B, rascunho_token=convertido))
    assert r.status_code == 201, r.text
    portal.post("/publico/funil", json={"etapa": 1, "acao": "entrou"})
    with owner_engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE cadastro_leads SET token_expira_em = now() - interval '89 days',"
                " retomado_em = now() - CASE contato_nome WHEN 'Recente'"
                " THEN interval '89 days' ELSE interval '91 days' END"
                " WHERE pedido_id IS NULL"
            )
        )
        conn.execute(
            text(
                "UPDATE cadastro_leads SET token_expira_em = now() + interval '1 day'"
                " WHERE contato_nome = 'Com Link'"
            )
        )
        conn.execute(
            text(
                "UPDATE cadastro_leads SET retomado_em = now() - interval '91 days',"
                " observacao = 'Ligar depois' WHERE pedido_id IS NOT NULL"
            )
        )
        conn.execute(
            text(
                "INSERT INTO cadastro_lead_historico (tenant_id, lead_id, tipo, para)"
                " SELECT tenant_id, id, 'observacao', 'Ligar depois' FROM cadastro_leads"
            )
        )
        funil_antes = conn.execute(text("SELECT * FROM funil_etapas_dia")).all()
    assert velho and recente and com_link

    arquivos = [
        tmp_path / pasta / "item" for pasta in ("robo-prints/p", "robo-historico/r/p", "uploads/t")
    ]
    for arquivo in arquivos:
        arquivo.parent.mkdir(parents=True, exist_ok=True)
        arquivo.write_bytes(b"teste")
        os.utime(arquivo, (1, 1))
        os.utime(arquivo.parent, (1, 1))
    consulta = text("SELECT * FROM cadastro_leads ORDER BY id")
    with owner_engine.connect() as conn:
        antes = conn.execute(consulta).all()
    capsys.readouterr()
    assert expurgo.main(["--dry-run"]) == 0
    previa = capsys.readouterr().out
    with owner_engine.connect() as conn:
        assert conn.execute(consulta).all() == antes
    assert all(a.read_bytes() == b"teste" for a in arquivos)
    assert expurgo.main([]) == 0
    assert capsys.readouterr().out == previa
    assert "leads=2" in previa and "pastas_historico=1" in previa
    assert all(not a.exists() for a in arquivos)
    assert expurgo.executar(owner_engine) == expurgo.Contagens()

    with owner_engine.connect() as conn:
        leads = {
            r.contato_nome: r for r in conn.execute(text("SELECT * FROM cadastro_leads")).mappings()
        }
        observacoes = (
            conn.execute(
                text(
                    "SELECT l.contato_nome FROM cadastro_lead_historico h"
                    " JOIN cadastro_leads l ON l.id = h.lead_id WHERE h.tipo = 'observacao'"
                )
            )
            .scalars()
            .all()
        )
        orfaos = conn.execute(
            text(
                "SELECT count(*) FROM cadastro_lead_historico h WHERE NOT EXISTS"
                " (SELECT 1 FROM cadastro_leads l WHERE l.id = h.lead_id)"
            )
        ).scalar_one()
        assert conn.execute(text("SELECT * FROM funil_etapas_dia")).all() == funil_antes
    assert set(leads) == {"Recente", "Com Link", None}  # convertido: contato já nulo
    anonimo = leads[None]
    assert anonimo["pedido_id"] is not None and anonimo["observacao"] is None
    assert sorted(observacoes) == ["Com Link", "Recente"] and orfaos == 0
    assert expurgo.expurgar_tudo(owner_engine)[2] == 0  # idempotente


def test_batimento_expurgo(owner_engine: Engine) -> None:
    from app.robos.batimento import bater

    bater(owner_engine, "expurgo", "ok")
    with owner_engine.begin() as conn:
        assert (
            conn.scalar(
                text("DELETE FROM robo_batimentos WHERE robo='expurgo' RETURNING resultado")
            )
            == "ok"
        )


FINAIS = ("concluido", "recusado", "cancelado")


def _sql(engine: Engine, sql: str, **p: object) -> None:
    with engine.begin() as conn:
        conn.execute(text(sql), p)


def _trocar_inquilino(engine: Engine) -> None:
    """O portal passa a atender um segundo inquilino, com a mesma configuração."""
    outro = criar_inquilino(engine, "Outro")
    _sql(
        engine,
        "INSERT INTO seguradora_config (tenant_id, seguradora, requisitos)"
        " SELECT :t, seguradora, requisitos FROM seguradora_config",
        t=outro,
    )
    _sql(engine, "UPDATE portal_inquilino SET tenant_id = :t", t=outro)


def _novo(portal: TestClient, engine: Engine, cnpj: str | None = None) -> uuid.UUID:
    r = portal.post("/publico/pedidos", json=pedido() if cnpj is None else pedido(cnpj=cnpj))
    assert r.status_code == 201, r.text
    with engine.connect() as conn:
        return uuid.UUID(
            str(
                conn.scalar(text("SELECT id FROM pedidos_cadastro ORDER BY criado_em DESC LIMIT 1"))
            )
        )


def _envelhecer(engine: Engine, pid: uuid.UUID, idade: str, status: str = "recusado") -> None:
    """Todo o movimento do pedido passa a ter `idade`; sem documentos nem marcas de expurgo."""
    quando = "now() - CAST(:i AS interval)"
    p = {"p": pid, "i": idade}
    _sql(engine, "DELETE FROM pedido_documentos WHERE pedido_id = :p", **p)
    _sql(engine, "DELETE FROM auditoria_cadastro WHERE pedido_id = :p", **p)
    _sql(
        engine,
        f"UPDATE pedidos_cadastro SET criado_em = {quando}, documentos_expurgados_em = NULL,"
        f" socios_expurgados_em = NULL, token_expira_em = {quando} WHERE id = :p",
        **p,
    )
    _sql(
        engine,
        f"UPDATE pedido_seguradoras SET status = '{status}', atualizado_em = {quando}"
        " WHERE pedido_id = :p",
        **p,
    )
    _sql(
        engine,
        f"UPDATE pedido_historico SET criado_em = {quando} WHERE par_id IN"
        " (SELECT id FROM pedido_seguradoras WHERE pedido_id = :p)",
        **p,
    )
    _sql(engine, f"UPDATE pedido_socios SET atualizado_em = {quando} WHERE pedido_id = :p", **p)


def _documento(engine: Engine, pid: uuid.UUID, idade: str) -> None:
    _sql(
        engine,
        "INSERT INTO pedido_documentos (tenant_id, pedido_id, tipo, storage_chave, mime,"
        " tamanho, sha256, situacao, criado_em) SELECT tenant_id, id, 'contrato_social',"
        " tenant_id || '/' || gen_random_uuid(), 'application/pdf', 1, sha256('x'), 'ok',"
        " now() - CAST(:i AS interval) FROM pedidos_cadastro WHERE id = :p",
        p=pid,
        i=idade,
    )


def _vence(engine: Engine) -> int:
    return expurgo.executar(engine, dry_run=True).bancarios


def _bancarios(engine: Engine) -> set[uuid.UUID]:
    with engine.connect() as conn:
        return set(conn.execute(text("SELECT pedido_id FROM pedido_dados_bancarios")).scalars())


def test_prazo_dos_dados_bancarios(
    portal: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    pid = _novo(portal, owner_engine)
    antes, depois = "5 years -1 day", "5 years 1 day"
    for idade, vence in ((antes, 0), (depois, 1)):
        _envelhecer(owner_engine, pid, idade, "concluido")
        assert _vence(owner_engine) == vence, idade
    # concluído com par em andamento: nunca
    um_par = (
        "UPDATE pedido_seguradoras SET status = :s WHERE id ="
        " (SELECT id FROM pedido_seguradoras WHERE pedido_id = :p LIMIT 1)"
    )
    _sql(owner_engine, um_par, p=pid, s="em_analise")
    assert _vence(owner_engine) == 0

    antes, depois = "12 months -1 day", "12 months 1 day"
    for status in (*FINAIS[1:], "pendente"):
        for idade, vence in ((antes, 0), (depois, 1)):
            _envelhecer(owner_engine, pid, idade, status)
            assert _vence(owner_engine) == vence, (status, idade)

    # um movimento recente em qualquer fonte segura
    recente = "now() - interval '11 months'"
    fontes = (
        f"UPDATE pedidos_cadastro SET criado_em = {recente} WHERE id = :p",
        f"UPDATE pedido_seguradoras SET atualizado_em = {recente} WHERE pedido_id = :p",
        f"UPDATE pedido_historico SET criado_em = {recente} WHERE par_id IN"
        " (SELECT id FROM pedido_seguradoras WHERE pedido_id = :p)",
        f"UPDATE pedido_socios SET atualizado_em = {recente} WHERE pedido_id = :p",
        # sócio editado depois do encerramento e já expurgado: sobra a auditoria
        "INSERT INTO auditoria_cadastro (tenant_id, acao, pedido_id, em) SELECT"
        f" tenant_id, 'editar_complemento', id, {recente} FROM pedidos_cadastro WHERE id = :p",
    )
    for fonte in fontes:
        _envelhecer(owner_engine, pid, "20 months")
        _sql(owner_engine, fonte, p=pid)
        assert _vence(owner_engine) == 0, fonte
    _envelhecer(owner_engine, pid, "20 months")
    _documento(owner_engine, pid, "11 months")
    assert _vence(owner_engine) == 0

    # sócios expurgados: a data da limpeza só limita o movimento de quem não está encerrado
    marca = "UPDATE pedidos_cadastro SET socios_expurgados_em = now() WHERE id = :p"
    for status, vence in (("pendente", 0), ("recusado", 1)):
        _envelhecer(owner_engine, pid, "20 months", status)
        _sql(owner_engine, "DELETE FROM pedido_socios WHERE pedido_id = :p", p=pid)
        _sql(owner_engine, marca, p=pid)
        assert _vence(owner_engine) == vence, status
    _envelhecer(owner_engine, pid, "20 months", "pendente")
    _sql(owner_engine, marca.replace("now()", "now() - interval '6 months 1 day'"), p=pid)
    assert _vence(owner_engine) == 1

    # dois inquilinos: o movimento recente de um não segura nem apaga o outro
    _trocar_inquilino(owner_engine)
    novo = _novo(portal, owner_engine)
    _envelhecer(owner_engine, pid, "20 months")
    assert _bancarios(owner_engine) == {pid, novo}
    assert _vence(owner_engine) == 1
    assert _bancarios(owner_engine) == {pid, novo}  # dry-run não apaga
    assert expurgo.executar(owner_engine).bancarios == 1
    assert _bancarios(owner_engine) == {novo}
    assert expurgo.executar(owner_engine).bancarios == 0


@pytest.mark.parametrize(
    ("acao", "vence"),
    [
        ("editar_pedido", 0),
        ("editar_bancarios", 0),
        ("pedido_gerar_link", 0),
        ("disparar_robo", 0),
        ("confirmar_envio", 0),
        ("conferir_divergencia", 0),
        ("revisar_extracao", 0),
        ("ler_bancarios", 1),
    ],
)
def test_bancarios_mexer_no_pedido_parado_reinicia_o_prazo(
    portal: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    acao: str,
    vence: int,
) -> None:
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    pid = _novo(portal, owner_engine)
    _envelhecer(owner_engine, pid, "13 months")
    assert _vence(owner_engine) == 1
    _sql(
        owner_engine,
        "INSERT INTO auditoria_cadastro (tenant_id, acao, pedido_id)"
        " SELECT tenant_id, :a, id FROM pedidos_cadastro WHERE id = :p",
        p=pid,
        a=acao,
    )
    assert expurgo.executar(owner_engine).bancarios == vence
    assert _bancarios(owner_engine) == (set() if vence else {pid})
    # o prazo recomeça: 12 meses depois da ação, vence
    _sql(owner_engine, "UPDATE auditoria_cadastro SET em = now() - interval '12 months 1 day'")
    assert _vence(owner_engine) == 1 - vence


def test_bancarios_depois_do_expurgo_de_documentos(
    portal: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reprodução da t054p: sem pares, documento de 9 meses fica e o de 15 sai."""
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    nove = _novo(portal, owner_engine)
    _trocar_inquilino(owner_engine)
    quinze = _novo(portal, owner_engine)
    for pid, idade in ((nove, "9 months"), (quinze, "15 months")):
        _envelhecer(owner_engine, pid, "20 months", "pendente")
        _documento(owner_engine, pid, idade)
        for sql in (
            "DELETE FROM pedido_historico WHERE par_id IN"
            " (SELECT id FROM pedido_seguradoras WHERE pedido_id = :p)",
            "DELETE FROM pedido_seguradoras WHERE pedido_id = :p",
            "DELETE FROM pedido_socios WHERE pedido_id = :p",
        ):
            _sql(owner_engine, sql, p=pid)

    primeira = expurgo.executar(owner_engine)
    assert (primeira.bancarios, primeira.documentos) == (1, 2)
    assert _bancarios(owner_engine) == {nove}
    assert expurgo.executar(owner_engine).bancarios == 0
    assert _bancarios(owner_engine) == {nove}
    # limpeza de documentos há 6 meses e 1 dia: vale como último movimento possível
    _sql(
        owner_engine,
        "UPDATE pedidos_cadastro SET documentos_expurgados_em ="
        " now() - interval '6 months 1 day' WHERE id = :p",
        p=nove,
    )
    assert expurgo.executar(owner_engine).bancarios == 1


@pytest.mark.parametrize(
    ("acao", "vence"),
    [
        ("editar_complemento", 0),
        ("solicitar_gerar", 0),
        ("ler_complemento", 1),
        ("baixar_artefato", 1),
    ],
)
def test_bancarios_mexer_no_complemento_metlife_reinicia_o_prazo(
    portal: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    acao: str,
    vence: int,
) -> None:
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    par = criar_metlife(portal, tenant, owner_engine)
    with owner_engine.connect() as conn:
        pid = conn.execute(
            text("SELECT pedido_id FROM pedido_seguradoras WHERE id=:p"), {"p": par}
        ).scalar_one()
    _envelhecer(owner_engine, pid, "13 months")
    _sql(owner_engine, "UPDATE metlife_auditoria SET em = now() - interval '13 months'")
    assert _vence(owner_engine) == 1
    gestor = Pessoa(owner_engine, tenant, "gestor-expurgo@exemplo.test", "gestor")
    _sql(
        owner_engine,
        "INSERT INTO metlife_auditoria (tenant_id, par_id, usuario_id, acao)"
        " VALUES (:t, :p, :u, :a)",
        t=tenant,
        p=par,
        u=gestor.id,
        a=acao,
    )
    assert expurgo.executar(owner_engine).bancarios == vence
    assert _bancarios(owner_engine) == (set() if vence else {pid})


@pytest.mark.parametrize(
    ("colunas", "valores"),
    [
        ("criado_em", "now()-interval '23 hours'"),
        ("situacao,dono,trava_ate", "'rodando',gen_random_uuid(),now()+interval '1 hour'"),
    ],
    ids=["pendente", "rodando"],
)
def test_bancarios_pulam_acao_metlife_ativa(
    portal: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    colunas: str,
    valores: str,
) -> None:
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    par = criar_metlife(portal, tenant, owner_engine)
    with owner_engine.connect() as conn:
        bloqueado = conn.execute(
            text("SELECT pedido_id FROM pedido_seguradoras WHERE id=:p"), {"p": par}
        ).scalar_one()
    mesmo_inquilino = _novo(portal, owner_engine, CNPJ_B)
    _trocar_inquilino(owner_engine)
    outro_inquilino = _novo(portal, owner_engine)
    for pid in (bloqueado, mesmo_inquilino, outro_inquilino):
        _envelhecer(owner_engine, pid, "13 months")

    gestor = Pessoa(owner_engine, tenant, "gestor-expurgo@exemplo.test", "gestor")
    acao = _acao(owner_engine, tenant, par, gestor.id, colunas, valores)
    capsys.readouterr()
    assert expurgo.main(["--dry-run"]) == 0
    previa = capsys.readouterr().out
    assert "bancarios=2" in previa
    assert _bancarios(owner_engine) == {bloqueado, mesmo_inquilino, outro_inquilino}
    assert expurgo.main([]) == 0
    assert capsys.readouterr().out == previa
    assert _bancarios(owner_engine) == {bloqueado}
    assert expurgo.executar(owner_engine).bancarios == 0

    _sql(
        owner_engine,
        "UPDATE metlife_acoes SET situacao='concluida', concluido_em=now(),"
        " dono=NULL, trava_ate=NULL WHERE id=:a",
        a=acao,
    )
    assert expurgo.executar(owner_engine).bancarios == 1
    assert not _bancarios(owner_engine)


def test_bancarios_preservam_envio_posterior_ao_encerramento(
    portal: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    criado = portal.post("/publico/pedidos", json=pedido())
    assert criado.status_code == 201
    (pid,) = _bancarios(owner_engine)
    _envelhecer(owner_engine, pid, "12 months 10 days")
    # O status já é final e o link continua válido. Simula o envelhecimento após os uploads reais.
    _sql(owner_engine, "UPDATE pedidos_cadastro SET token_expira_em = now() + interval '1 day'")
    for tipo, idade in (("socio_rg", "12 months -5 days"), ("socio_cpf", "12 months -10 days")):
        assert _enviar(portal, criado.json()["token"], tipo, 1).status_code == 201
        _sql(
            owner_engine,
            "UPDATE pedido_documentos SET criado_em = now() - CAST(:i AS interval)"
            " WHERE pedido_id = :p AND tipo = :t",
            p=pid,
            i=idade,
            t=tipo,
        )
    _sql(owner_engine, "UPDATE pedidos_cadastro SET token_expira_em = now() - interval '11 months'")
    with owner_engine.connect() as conn:
        ultimo = conn.scalar(text("SELECT max(criado_em) FROM pedido_documentos"))
        historico = conn.scalar(text("SELECT count(*) FROM pedido_historico"))
    registro = (
        "SELECT em, usuario_id, campos FROM auditoria_cadastro"
        " WHERE pedido_id = :p AND 'anexar_documento' = ANY (campos)"
    )

    simulada = expurgo.executar(owner_engine, dry_run=True)
    with owner_engine.connect() as conn:
        assert conn.execute(text(registro), {"p": pid}).all() == []
    primeira = expurgo.executar(owner_engine)
    assert (primeira.bancarios, primeira.documentos) == (0, 2)
    assert (simulada.bancarios, simulada.documentos) == (0, 2)
    for _ in range(2):
        assert expurgo.executar(owner_engine).bancarios == 0
    assert _bancarios(owner_engine) == {pid}
    with owner_engine.connect() as conn:
        # um registro só, com a data do envio mais recente
        assert [tuple(r) for r in conn.execute(text(registro), {"p": pid})] == [
            (ultimo, None, ["anexar_documento", "socio_cpf"])
        ]
        assert conn.scalar(text("SELECT count(*) FROM pedido_historico")) == historico

    # 12 meses exatos do último envio; a validade do link, mais nova, não estende
    recuo = "UPDATE auditoria_cadastro SET em = em - CAST(:i AS interval) WHERE pedido_id = :p"
    _sql(owner_engine, recuo, p=pid, i="9 days 23 hours")
    assert _vence(owner_engine) == 0
    _sql(owner_engine, recuo, p=pid, i="2 hours")
    assert expurgo.executar(owner_engine).bancarios == 1
    assert not _bancarios(owner_engine)


def test_bancarios_de_pedido_limpo_antes_do_registro_do_envio(
    portal: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sem a data do envio, vale o fim do link, limitado pela data da limpeza."""
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    pid = _novo(portal, owner_engine)
    _envelhecer(owner_engine, pid, "20 months")
    _sql(owner_engine, "DELETE FROM pedido_socios WHERE pedido_id = :p", p=pid)
    datas = (
        "UPDATE pedidos_cadastro SET token_expira_em = now() - CAST(:link AS interval),"
        " socios_expurgados_em = now() - CAST(:limpeza AS interval) WHERE id = :p"
    )
    for link, limpeza, vence in (
        ("12 months -1 day", "1 day", 0),
        ("12 months 1 day", "1 day", 1),
        ("1 day", "12 months 1 day", 1),
        (None, "1 day", 1),  # nunca teve link: não houve envio pelo portal
    ):
        _sql(owner_engine, datas, p=pid, link=link, limpeza=limpeza)
        assert _vence(owner_engine) == vence, (link, limpeza)


@pytest.mark.parametrize(("status", "prazo"), [("recusado", "12 months"), ("concluido", "5 years")])
def test_bancarios_fronteira_exata(
    portal: TestClient, owner_engine: Engine, tenant: uuid.UUID, status: str, prazo: str
) -> None:
    pid = _novo(portal, owner_engine)
    _envelhecer(owner_engine, pid, "6 years", status)
    # now() é estável nesta transação. A idade igual ao prazo ainda deve ser preservada.
    with owner_engine.begin() as conn:
        for extra, esperado in (("0 seconds", 0), ("1 microsecond", 1)):
            conn.execute(
                text(
                    "UPDATE pedido_seguradoras SET atualizado_em="
                    " now()-CAST(:prazo AS interval)-CAST(:extra AS interval) WHERE pedido_id=:p"
                ),
                {"prazo": prazo, "extra": extra, "p": pid},
            )
            assert (
                conn.execute(
                    expurgo.EXPURGAR_BANCARIOS,
                    {"anos": 5, "abandono": 6, "retencao": 12},
                ).rowcount
                == esperado
            )


def test_bancarios_rollback_se_etapa_posterior_falhar(
    portal: TestClient,
    owner_engine: Engine,
    tenant: uuid.UUID,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CRM_RAIZ", str(tmp_path))
    pid = _novo(portal, owner_engine)
    _envelhecer(owner_engine, pid, "20 months", "pendente")
    _documento(owner_engine, pid, "15 months")

    def falhar(conn: Connection, *_: object, **__: object) -> None:
        assert conn.scalar(text("SELECT count(*) FROM pedido_dados_bancarios")) == 0
        assert conn.scalar(text("SELECT count(*) FROM pedido_documentos")) == 0
        assert conn.scalar(text("SELECT count(*) FROM pedido_socios")) == 0
        raise RuntimeError("falha de teste durante a transação")

    with monkeypatch.context() as m:
        m.setattr(metlife_retencao, "expurgar_na_transacao", falhar)
        with pytest.raises(RuntimeError, match="falha de teste durante a transação"):
            expurgo.executar(owner_engine)

    assert _bancarios(owner_engine) == {pid}
    with owner_engine.connect() as conn:
        assert conn.scalar(text("SELECT count(*) FROM pedido_documentos")) == 1
        assert conn.scalar(text("SELECT count(*) FROM pedido_socios")) == 2
    assert expurgo.executar(owner_engine).bancarios == 1
    assert expurgo.executar(owner_engine).bancarios == 0
