import functools
import inspect
import os
import re
import secrets
import subprocess
import time
import uuid
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Chaveiro fictício do TOTP (spec 013) antes de importar o app (Settings em cache).
os.environ.setdefault("TOTP_ENCRYPTION_KEY_ID", "teste")
os.environ.setdefault("TOTP_ENCRYPTION_KEYS", "teste:" + "A" * 43)
# Origem fictícia do portal público (spec 017e): CORS e Origin das rotas /publico.
os.environ.setdefault("PORTAL_ORIGIN", "http://portal.exemplo.test")

from urllib.parse import unquote, urlsplit  # noqa: E402

import psycopg  # noqa: E402
import pytest  # noqa: E402
from psycopg import sql  # noqa: E402
from psycopg.conninfo import conninfo_to_dict  # noqa: E402

# pytest-xdist (#251): cada worker (gw0, gw1...) usa <base>_gwN, cópia do banco já migrado.
# Migração, papéis e ACL são por banco, então downgrade/upgrade de um worker não afeta os outros.
# Sem -n nada muda. Admin: superusuário (local: socket do PGHOST; CI: TEST_ADMIN_DATABASE_URL).
_ADMIN_URL = os.environ.get("TEST_ADMIN_DATABASE_URL", "dbname=postgres")
_URLS = (
    "DATABASE_URL",
    "MIGRATION_DATABASE_URL",
    "AUTH_DATABASE_URL",
    "PUBLICO_DATABASE_URL",
    "ROBO_DATABASE_URL",
)


def _validar_bancos_de_teste(env: Mapping[str, str]) -> None:
    prefixos_bloqueados = ("crm_producao", "crm_restaurad")
    for var in (*_URLS, "TEST_ADMIN_DATABASE_URL"):
        url = env.get(var)
        if url is None:
            continue
        dsn = url
        if dsn.startswith("postgresql+psycopg://"):
            dsn = dsn.replace("postgresql+psycopg://", "postgresql://", 1)
        try:
            params = conninfo_to_dict(dsn)
            # O xdist usa o caminho da URL como nome do banco a copiar.
            caminho = (
                unquote(urlsplit(dsn).path.lstrip("/"))
                if dsn.startswith(("postgresql://", "postgres://"))
                else ""
            )
        except (psycopg.ProgrammingError, ValueError):
            raise pytest.UsageError(f"{var}: conexão PostgreSQL inválida para os testes") from None
        if not params.get("dbname") and (params.get("service") or env.get("PGSERVICE")):
            raise pytest.UsageError(f"{var}: informe o banco de teste explicitamente")
        banco = (
            params.get("dbname") or env.get("PGDATABASE") or params.get("user") or env.get("PGUSER")
        )
        if str(banco).lower().startswith(prefixos_bloqueados) or caminho.lower().startswith(
            prefixos_bloqueados
        ):
            raise pytest.UsageError(f"{var}: banco de produção ou restaurado bloqueado nos testes")


_validar_bancos_de_teste(os.environ)


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def _trocar_banco(var: str, base: str, novo: str) -> None:
    partes = urlsplit(os.environ[var])
    assert partes.path == f"/{base}", f"{var} aponta para outro banco que não {base}"
    os.environ[var] = partes._replace(path=f"/{novo}").geturl()


def _criar_banco_do_worker(conn: psycopg.Connection[tuple[str, ...]], base: str, nome: str) -> None:
    novo = sql.Identifier(nome)
    dono = conn.execute(
        "SELECT datdba::regrole::text FROM pg_database WHERE datname = %s", (base,)
    ).fetchone()
    assert dono, f"banco base {base} não existe"
    criar = sql.SQL("CREATE DATABASE {} TEMPLATE {} OWNER {}").format(
        novo, sql.Identifier(base), sql.SQL(dono[0])
    )
    for tentativa in range(3):
        try:
            conn.execute(criar)
            break
        except psycopg.errors.ObjectInUse:  # base com sessão aberta (app ou psql)
            if tentativa == 2:
                raise RuntimeError(
                    f"banco base {base} tem sessão aberta: feche o app/psql nele e rode de novo"
                ) from None
            time.sleep(1)
    # TEMPLATE não copia a ACL do banco (CONNECT/TEMP): replica a do base.
    conn.execute(sql.SQL("REVOKE ALL ON DATABASE {} FROM PUBLIC").format(novo))
    acl = conn.execute(
        "SELECT CASE g.grantee WHEN 0 THEN 'PUBLIC' ELSE g.grantee::regrole::text END,"
        " g.privilege_type FROM pg_database d,"
        " aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) g"
        " WHERE d.datname = %s AND g.grantee <> d.datdba",
        (base,),
    ).fetchall()
    for papel, privilegio in acl:
        conn.execute(
            sql.SQL("GRANT {} ON DATABASE {} TO {}").format(
                sql.SQL(privilegio), novo, sql.SQL(papel)
            )
        )


def _dropar(conn: psycopg.Connection[tuple[str, ...]], nome: str) -> None:
    conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(nome)))


def _preparar_worker(worker: str) -> None:
    """<base>_gwN_<pid da sessão controladora>: dois `pytest -n` no mesmo worktree não colidem."""
    global _BANCO_WORKER
    base = urlsplit(os.environ["MIGRATION_DATABASE_URL"]).path.lstrip("/")
    # execnet sobe cada worker como filho direto da sessão controladora
    nome = f"{base}_{worker}_{os.getppid()}"
    with psycopg.connect(_ADMIN_URL, autocommit=True) as conn:
        # sobras de sessões que morreram sem o pytest_sessionfinish
        restos = conn.execute(
            "SELECT datname FROM pg_database WHERE datname ~ %s",
            (f"^{re.escape(base)}_gw[0-9]+_[0-9]+$",),
        ).fetchall()
        for (velho,) in restos:
            if not _vivo(int(velho.rsplit("_", 1)[1])):
                _dropar(conn, velho)
        _BANCO_WORKER = nome  # antes do CREATE: o sessionfinish apaga mesmo após falha parcial
        try:
            _dropar(conn, nome)
            _criar_banco_do_worker(conn, base, nome)
        except BaseException:
            _dropar(conn, nome)
            raise
    for var in _URLS:
        if var in os.environ:
            _trocar_banco(var, base, nome)


_BANCO_WORKER: str | None = None
_WORKER = os.environ.get("PYTEST_XDIST_WORKER")
if _WORKER and os.environ.get("MIGRATION_DATABASE_URL"):
    _preparar_worker(_WORKER)


def pytest_sessionfinish() -> None:
    if _BANCO_WORKER:
        with psycopg.connect(_ADMIN_URL, autocommit=True) as conn:
            _dropar(conn, _BANCO_WORKER)


import pyotp  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import Engine, create_engine, text  # noqa: E402
from sqlalchemy.exc import OperationalError  # noqa: E402

from app.auth.seguranca import gerar_hash_senha, hash_token  # noqa: E402
from app.db import make_app_engine, make_auth_engine, sqlalchemy_url  # noqa: E402
from app.main import app  # noqa: E402
from app.settings import get_settings  # noqa: E402


@pytest.fixture(autouse=True)
def susep_ficticia(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """O envio do pedido do portal consulta a SUSEP: nos testes, sempre uma SUSEP ativa falsa.
    O cache em disco da SUSEP vai para tmp_path (nenhum teste grava em ~/.cache)."""
    from app.publico import cnpj

    monkeypatch.setattr(cnpj, "CACHE_SUSEP", tmp_path / "publico-susep")
    monkeypatch.setattr(cnpj, "situacao_susep", lambda _cnpj: ("FICT-1", "ATIVO"))
    # spec 026: o pedido busca capital/fundação na Receita; nos testes, sem consulta de rede
    monkeypatch.setattr(cnpj, "receita_do_pedido", lambda _cnpj: None)


@pytest.fixture(autouse=True)
def leitor_de_codigo_desligado(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """O arquivo real do leitor (spec 063), se existir na máquina, nunca liga nos testes."""
    from app.cadastros import codigo_email

    monkeypatch.setattr(codigo_email, "CONFIGURACAO", tmp_path / "sem-leitor-de-codigo")


@pytest.fixture(autouse=True)
def crm_raiz_temporaria(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """CRM_RAIZ tem padrão no HOME (~/.local/state/crm, a pasta real de produção): uploads,
    prints e falhas do robô vão para tmp_path em todo teste (nenhum teste grava no HOME)."""
    raiz = tmp_path / "crm-raiz"
    monkeypatch.setenv("CRM_RAIZ", str(raiz))
    return raiz


def db_url(var: str) -> str:
    url = os.environ.get(var)
    if not url:
        pytest.skip(f"{var} não definida (testes de banco)")
    return url


# max_connections do cluster é 50 e cada worker do xdist tem 4+ engines de sessão: o pool padrão
# (5 + 10 de overflow por engine) estoura "remaining connection slots are reserved".
# sem prepared statement: teste de downgrade muda tabela e recria enum, e o plano guardado quebraria
# o teste seguinte que caísse na mesma conexão ("cached plan must not change result type")
SEM_PLANO: dict[str, Any] = {"connect_args": {"prepare_threshold": None}}
POOL_TESTE: dict[str, Any] = {"pool_size": 2, "max_overflow": 3, **SEM_PLANO}


@pytest.fixture(scope="session", autouse=True)
def pool_pequeno_do_app() -> Iterator[None]:
    """get_engine() (rotas do TestClient) nasce com o pool padrão: nos testes, usa o pequeno."""
    import app.db as db

    original = db.make_app_engine
    db.make_app_engine = lambda url, **kw: original(url, **(POOL_TESTE | kw))
    yield
    db.make_app_engine = original


@pytest.fixture
def volta_ao_head() -> Iterator[None]:
    """Devolve o banco do worker ao head mesmo se o teste falhar no meio da descida: com
    `--dist loadfile` o próximo arquivo no mesmo worker herdaria o banco abaixo do head."""
    yield
    if os.environ.get("MIGRATION_DATABASE_URL"):
        sobe = subprocess.run(
            ["alembic", "upgrade", "head"],
            cwd=Path(__file__).resolve().parent.parent,
            capture_output=True,
            text=True,
        )
        assert sobe.returncode == 0, sobe.stderr


@pytest.hookimpl(tryfirst=True)  # antes do filtro do -m
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    # todo teste que usa o Chromium vai para o job navegador do CI, mesmo sem o marcador escrito
    for item in items:
        if {"chromium", "navegador"} & set(getattr(item, "fixturenames", ())):
            item.add_marker("navegador")
    # todo teste que desce migração ganha o volta_ao_head (inclusive os que vierem depois)
    for item in items:
        funcao = getattr(item, "function", None)
        if funcao is not None and "downgrade" in inspect.getsource(funcao):
            item.fixturenames.append("volta_ao_head")  # type: ignore[attr-defined]


@pytest.fixture
def batidas(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Quem bateu o ponto a cada passo (a batida real também acontece).

    Batida entre a intenção de envio e a confirmação sai como "<robô> no envio".
    """
    from app.robos import batimento

    robos: list[str] = []
    original = batimento.presenca

    def presenca(engine: Engine, robo: str) -> None:
        with engine.connect() as conn:
            # na Youse, o id guardado é a confirmação do cadastro; na MAPFRE, só o rascunho
            enviando = conn.execute(
                text(
                    "SELECT EXISTS (SELECT FROM robo_execucoes e"
                    " JOIN pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)"
                    " WHERE e.situacao = 'rodando' AND e.intencao_clique_em IS NOT NULL"
                    " AND (s.seguradora <> 'youse' OR e.provedor_rascunho_id IS NULL))"
                )
            ).scalar_one()
        robos.append(f"{robo} no envio" if enviando else robo)
        original(engine, robo)

    monkeypatch.setattr(batimento, "presenca", presenca)
    return robos


@pytest.fixture(scope="session")
def migration_url() -> str:
    return db_url("MIGRATION_DATABASE_URL")


@pytest.fixture(scope="session")
def owner_engine(migration_url: str) -> Iterator[Engine]:
    engine = create_engine(sqlalchemy_url(migration_url), **POOL_TESTE)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def app_engine() -> Iterator[Engine]:
    # pool de 1 conexão: toda transação reusa a mesma conexão física
    engine = make_app_engine(db_url("DATABASE_URL"), pool_size=1, max_overflow=0, **SEM_PLANO)
    yield engine
    engine.dispose()


@functools.cache
def _crm_auth_conecta() -> bool:
    engine = make_auth_engine(db_url("AUTH_DATABASE_URL"))
    try:
        with engine.connect():
            return True
    except OperationalError:
        if os.environ.get("CI"):
            raise
        return False
    finally:
        engine.dispose()


def exige_crm_auth() -> None:
    """Spec 009: fora do CI, sem o papel crm_auth no cluster local -> skip (login, migração)."""
    if not _crm_auth_conecta():
        pytest.skip("papel crm_auth indisponível (spec 009)")


@pytest.fixture(scope="session")
def auth_engine() -> Iterator[Engine]:
    exige_crm_auth()
    engine = make_auth_engine(db_url("AUTH_DATABASE_URL"))
    yield engine
    engine.dispose()


@functools.cache
def _crm_publico_conecta() -> bool:
    engine = create_engine(sqlalchemy_url(db_url("PUBLICO_DATABASE_URL")))
    try:
        with engine.connect():
            return True
    except OperationalError:
        if os.environ.get("CI"):
            raise
        return False
    finally:
        engine.dispose()


@pytest.fixture(scope="session")
def publico_engine() -> Iterator[Engine]:
    """Spec 017a: portal público (crm_publico, só EXECUTE nas publico_*). Fora do CI, sem o
    papel no cluster local -> skip."""
    if not os.environ.get("PUBLICO_DATABASE_URL") and not os.environ.get("CI"):
        pytest.skip("PUBLICO_DATABASE_URL não definida (spec 017a)")
    if not _crm_publico_conecta():
        pytest.skip("papel crm_publico indisponível (spec 017a)")
    engine = create_engine(sqlalchemy_url(db_url("PUBLICO_DATABASE_URL")), **POOL_TESTE)
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def robo_engine() -> Iterator[Engine]:
    """Spec 057: robôs (crm_robo, sem acesso direto a tabelas). Fora do CI, sem o papel no
    cluster local -> skip; no CI, a falta da variável ou do papel é erro."""
    if not os.environ.get("ROBO_DATABASE_URL") and not os.environ.get("CI"):
        pytest.skip("ROBO_DATABASE_URL não definida (spec 057)")
    engine = create_engine(sqlalchemy_url(os.environ["ROBO_DATABASE_URL"]), **POOL_TESTE)
    try:
        with engine.connect():
            pass
    except OperationalError:
        engine.dispose()
        if os.environ.get("CI"):
            raise
        pytest.skip("papel crm_robo indisponível (spec 057)")
    yield engine
    engine.dispose()


# --- autenticação (spec 005): só dados fictícios (@exemplo.test) ---

SENHA = "senha-ficticia-123"
TABELAS_AUTH = (
    "cadastro_marcas_descartadas, "
    "metlife_acoes, metlife_dados, metlife_auditoria, "
    "conferencia_segunda_fonte, "
    "conferencia_marcas, conferencia_faltas, conferencias, "
    "ezze_corretora_cotador, ezze_fora, ezze_cotador_apolices, ezze_cotador_leituras, "
    "ezze_parcelas, ezze_endossos, ezze_apolices, ezze_coletas, "
    "justos_provas, justos_apolices_movimentos, justos_fechamentos, justos_apolices, "
    "justos_corretoras, justos_corretoras_meses, justos_cotacoes, justos_cotacoes_meses, "
    "justos_coleta_config, justos_renda_competencias, justos_renda_importacoes, "
    "producao_youse_arquivo, "
    "producao_youse_mensal, producao_youse_relatorios, producao_youse_coletas, "
    "producao_youse_coleta_estado, "
    "suhai_totais, suhai_coletas, "
    "bradesco_consulta_linhas, bradesco_consulta_leituras, "
    "mapfre_totais, mapfre_relatorios, "
    "ponto_eventos, ponto_fechamentos, ponto_saldo_ancora, ponto_jornadas_referencia, "
    "ponto_dias_decisoes, ponto_jornadas, "
    "metas_financeiras, metas_desafio_historico, metas_atividades, metas_desafios, "
    "metas_leituras_coleta, metas_coleta_vinculos, "
    "metas_importacoes_previas, metas_acumulados, metas_vendas, "
    "auditoria_metas, metas_vigencias, metas_programa_datas, metas_seguradora_aliases, "
    "metas_usuarios, "
    "auditoria_alertas, alertas_comerciais, alertas_limiares, "
    "controle_leitura_portal, leituras_portal, ausencias_portal, "
    "robo_batimentos, robo_rodadas, robo_rodadas_resumo, robo_avisos, robo_pedidos, "
    "robo_canario_execucoes, robo_ia_reservas, robo_execucoes,"
    " cadastro_importacao_itens, cadastro_importacoes, pedido_documentos_legados, "
    "cadastro_lead_historico, cadastro_leads, funil_etapas_dia, "
    "orcamento_ia, extracoes_documento, auditoria_cadastro, eventos_portal, pedido_documentos,"
    " pedido_socios, pedido_divergencias_conferidas, pedido_historico,"
    " pedido_seguradoras, pedido_dados_bancarios, pedido_aceites, pedidos_cadastro,"
    " seguradora_config_versoes, seguradora_config, portal_inquilino, "
    "auditoria_revisao, procedencia_campos, solicitacoes_inativacao, fila_revisao,"
    " contatos_corretor, "
    "aliases_seguradora, vinculos_seguradora, "  # seguradoras: catálogo global semeado
    "auditoria_portal, portal_cotas, aceites_termo, "
    "coletas_bradesco, "
    "auditoria_producao, vinculos_producao, ramos_internos, premio_aceito_corretor, "
    "premio_aceito_parcelas, producao_corretor, producao_grupo, importacoes_producao, "
    "mapa_aberturas, corretor_localizacao, "
    "auditoria_dados_bancarios, interacoes_corretor, corretor_dados_bancarios, corretores, "
    "auth_tentativas_2fa, auth_desafios_2fa, auth_recuperacao, auth_totp, "
    "login_tentativas, auditoria_auth, convites, sessoes, usuarios, inquilinos"
)


@pytest.fixture
def limpa_auth(owner_engine: Engine) -> Iterator[None]:
    def limpar() -> None:
        with owner_engine.begin() as conn:
            existentes = set(
                conn.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
                ).scalars()
            )
            tabelas = [t for t in TABELAS_AUTH.split(", ") if t in existentes]
            # TRUNCATE de ~80 tabelas custa ~1,5 s mesmo vazias: só roda se alguma tem dado.
            # pg_relation_size ignora RLS e é exato: tabela que recebeu linha tem ao menos 1 página.
            suja = conn.execute(
                text(
                    "SELECT coalesce(bool_or(pg_relation_size(t::regclass) > 0), false)"
                    " FROM unnest(CAST(:t AS text[])) AS t"
                ),
                {"t": tabelas},
            ).scalar_one()
            if suja:
                conn.execute(text("SET LOCAL synchronous_commit = off"))  # banco de teste
                # só no banco de teste: a guarda da Youse recusa TRUNCATE; volta na mesma transação
                guardadas = [
                    t
                    for t in tabelas
                    if t.startswith("producao_youse_") and t != "producao_youse_coleta_estado"
                ]
                for t in guardadas:
                    conn.execute(text(f"ALTER TABLE {t} DISABLE TRIGGER nao_esvazia"))
                conn.execute(text(f"TRUNCATE {', '.join(tabelas)}"))
                for t in guardadas:
                    conn.execute(text(f"ALTER TABLE {t} ENABLE TRIGGER nao_esvazia"))
            # O portal usa uma seguradora fictícia fora do catálogo semeado.
            if "seguradoras" in existentes:
                conn.execute(text("DELETE FROM seguradoras WHERE codigo = 'outra'"))

    limpar()
    yield
    limpar()


def criar_inquilino(owner_engine: Engine, nome: str) -> uuid.UUID:
    with owner_engine.begin() as conn:
        tenant: uuid.UUID = conn.execute(
            text("INSERT INTO inquilinos (nome) VALUES (:n) RETURNING id"), {"n": nome}
        ).scalar_one()
    return tenant


def criar_usuario(
    owner_engine: Engine,
    tenant: uuid.UUID,
    email: str,
    papel: str = "comercial",
    senha: str | None = SENHA,
    ativo: bool = True,
    corretor_id: uuid.UUID | None = None,
    carencia: bool = True,
    codigo_comercial: str | None = None,
) -> uuid.UUID:
    """Grava como crm_owner (política TO crm_owner), como as funções SECURITY DEFINER.
    carencia: conta existente na ativação do 2FA (7 dias para cadastrar; spec 013).
    codigo_comercial: grava vínculo de metas ativo com esse código (spec 021a); None = sem
    vínculo (papel comercial segue responsável válido pela regra de transição)."""
    with owner_engine.begin() as conn:
        usuario: uuid.UUID = conn.execute(
            text(
                "INSERT INTO usuarios"
                " (tenant_id, email, nome, papel, senha_hash, ativo, corretor_id)"
                " VALUES (:t, :e, :n, CAST(:p AS papel_usuario), :h, :a, :c) RETURNING id"
            ),
            {
                "t": tenant,
                "e": email,
                "n": email.split("@")[0].title(),
                "p": papel,
                "h": gerar_hash_senha(senha) if senha else None,
                "a": ativo,
                "c": corretor_id,
            },
        ).scalar_one()
        # testes de migração também criam usuários em esquemas anteriores à 0011
        tem_coluna = conn.execute(
            text(
                "SELECT 1 FROM information_schema.columns"
                " WHERE table_name = 'usuarios' AND column_name = 'mfa_carencia_ate'"
            )
        ).first()
        tem_metas = conn.execute(text("SELECT to_regclass('metas_usuarios') IS NOT NULL")).scalar()
        if codigo_comercial and tem_metas:
            conn.execute(
                text(
                    "INSERT INTO metas_usuarios (tenant_id, usuario_id, codigo_comercial,"
                    " comercial_ativo) VALUES (:t, :u, :c, true)"
                ),
                {"t": tenant, "u": usuario, "c": codigo_comercial},
            )
        if carencia and senha and tem_coluna:
            conn.execute(
                text(
                    "UPDATE usuarios SET mfa_carencia_ate = now() + interval '7 days' WHERE id = :u"
                ),
                {"u": usuario},
            )
    return usuario


def criar_sessao(owner_engine: Engine, tenant: uuid.UUID, usuario: uuid.UUID) -> str:
    """Sessão completa (2FA verificado)."""
    token = secrets.token_urlsafe(32)
    with owner_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO sessoes (token_hash, tenant_id, usuario_id) VALUES (:h, :t, :u)"),
            {"h": hash_token(token), "t": tenant, "u": usuario},
        )
        if conn.execute(
            text(
                "SELECT 1 FROM information_schema.columns"
                " WHERE table_name = 'sessoes' AND column_name = 'mfa_verificado_em'"
            )
        ).first():
            conn.execute(
                text("UPDATE sessoes SET mfa_verificado_em = now() WHERE token_hash = :h"),
                {"h": hash_token(token)},
            )
    return token


@pytest.fixture
def tenant(owner_engine: Engine, limpa_auth: None) -> uuid.UUID:
    return criar_inquilino(owner_engine, "Schmid")


@pytest.fixture
def gestor(owner_engine: Engine, tenant: uuid.UUID) -> uuid.UUID:
    return criar_usuario(owner_engine, tenant, "gestora@exemplo.test", "gestor")


def novo_cliente() -> TestClient:
    exige_crm_auth()  # login e lifespan usam crm_auth
    origem = get_settings().frontend_origin
    if not origem:
        pytest.skip("FRONTEND_ORIGIN não definida")
    return TestClient(app, headers={"Origin": origem, "X-Requested-With": "crm"})


@pytest.fixture
def cliente(limpa_auth: None, auth_engine: Engine) -> Iterator[TestClient]:
    with novo_cliente() as c:
        yield c


def logar(cliente: TestClient, email: str, senha: str = SENHA) -> TestClient:
    """Senha + "Configurar depois" (conta na carência): sessão sem 2FA, como antes da spec 013."""
    resposta = cliente.post("/auth/login", json={"email": email, "senha": senha})
    assert resposta.status_code == 202, resposta.text
    assert resposta.json()["etapa"] == "cadastrar", resposta.text
    adiar = cliente.post("/auth/2fa/adiar")
    assert adiar.status_code == 204, adiar.text
    return cliente


def codigo_totp(segredo: str, deslocamento: int = 0) -> str:
    totp = pyotp.TOTP(segredo)
    return totp.generate_otp(totp.timecode(datetime.now(UTC)) + deslocamento)


def cadastrar_2fa(cliente: TestClient, deslocamento: int = 0) -> tuple[str, list[str]]:
    """Com o desafio de cadastro/troca no cookie: QR -> confirmação. (segredo, códigos)."""
    r = cliente.post("/auth/2fa/cadastro/iniciar")
    assert r.status_code == 200, r.text
    segredo = r.json()["chave_manual"]
    r = cliente.post(
        "/auth/2fa/cadastro/confirmar", json={"codigo": codigo_totp(segredo, deslocamento)}
    )
    assert r.status_code == 200, r.text
    return segredo, r.json()["codigos_recuperacao"]


def logar_2fa(cliente: TestClient, email: str, senha: str = SENHA) -> tuple[str, list[str]]:
    """Login com cadastro do 2FA (sessão completa). Devolve (segredo, códigos)."""
    r = cliente.post("/auth/login", json={"email": email, "senha": senha})
    assert r.status_code == 202 and r.json()["etapa"] == "cadastrar", r.text
    return cadastrar_2fa(cliente)


@pytest.fixture
def gestor_logado(cliente: TestClient, gestor: uuid.UUID) -> TestClient:
    return logar(cliente, "gestora@exemplo.test")
