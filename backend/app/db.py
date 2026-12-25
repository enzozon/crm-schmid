"""Conexão do app como crm_app (DATABASE_URL), sujeita a RLS, e a de autenticação como crm_auth
(AUTH_DATABASE_URL, spec 009): só ela cria sessão, convite ou muda papel de usuário.

O inquilino vale só dentro da transação (set_config(..., true) = SET LOCAL): ao devolver a
conexão ao pool, o valor some e a próxima transação não o herda.
"""

import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from functools import lru_cache
from typing import Any, NamedTuple

from sqlalchemy import Connection, Engine, create_engine, event, text
from sqlalchemy.orm import Session

from app.settings import Settings


def sqlalchemy_url(url: str) -> str:
    """postgresql://... usa o driver psycopg 3 (o padrão do SQLAlchemy seria psycopg2)."""
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url.removeprefix("postgresql://")
    return url


# Papel efetivo: nome, superusuário, BYPASSRLS e se é (ou herda) o dono do schema public.
ROLE_CHECK_SQL = (
    "SELECT r.rolname, r.rolsuper, r.rolbypassrls, pg_has_role(current_user, n.nspowner, 'MEMBER')"
    " FROM pg_roles r, pg_namespace n WHERE r.rolname = current_user AND n.nspname = 'public'"
)


# Pertence a crm_app/crm_owner/crm_auth (sem contar o próprio papel), com ou sem herança.
PAPEL_SQL = (
    "SELECT r.rolname, r.rolsuper, r.rolbypassrls, r.rolinherit,"
    " pg_has_role(current_user, n.nspowner, 'MEMBER'),"
    " EXISTS (SELECT 1 FROM pg_roles o WHERE o.rolname = 'crm_app' AND o.rolname <> current_user"
    "  AND pg_has_role(current_user, o.oid, 'MEMBER')),"
    " EXISTS (SELECT 1 FROM pg_roles o WHERE o.rolname = 'crm_owner' AND o.rolname <> current_user"
    "  AND pg_has_role(current_user, o.oid, 'MEMBER')),"
    " EXISTS (SELECT 1 FROM pg_roles o WHERE o.rolname = 'crm_auth' AND o.rolname <> current_user"
    "  AND pg_has_role(current_user, o.oid, 'MEMBER')),"
    " r.rolcreatedb, r.rolcreaterole,"
    " EXISTS (SELECT 1 FROM pg_roles o WHERE o.rolname <> current_user"
    "  AND pg_has_role(current_user, o.oid, 'MEMBER')),"
    " session_user = current_user"
    " FROM pg_roles r, pg_namespace n WHERE r.rolname = current_user AND n.nspname = 'public'"
)


class Papel(NamedTuple):
    rolname: str
    superuser: bool
    bypassrls: bool
    inherit: bool
    dono_public: bool
    membro_app: bool
    membro_owner: bool
    membro_auth: bool
    createdb: bool
    createrole: bool
    membro_outro: bool = False  # de qualquer papel do cluster
    login_proprio: bool = True  # falso: entrou com outro papel e trocou por SET ROLE


def _papel(dbapi_connection: Any) -> Papel:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(PAPEL_SQL)
        papel = Papel(*cursor.fetchone())
    finally:
        cursor.close()
        dbapi_connection.rollback()
    return papel


def confere_papel_app(papel: Papel) -> None:
    if papel.superuser or papel.bypassrls or papel.dono_public:
        raise RuntimeError(
            f"Conexão do app recusada: papel {papel.rolname!r} é privilegiado "
            "(superusuário, BYPASSRLS ou dono do schema public); use o papel crm_app"
        )
    if papel.rolname != "crm_app" or papel.membro_auth or papel.membro_owner:
        raise RuntimeError(
            f"Conexão do app recusada: papel {papel.rolname!r}; use crm_app, sem pertencer a "
            "crm_auth nem crm_owner"
        )


def confere_papel_auth(papel: Papel) -> None:
    if (
        papel.rolname != "crm_auth"
        or papel.superuser
        or papel.bypassrls
        or papel.dono_public
        or papel.inherit
        or papel.membro_app
        or papel.membro_owner
        or papel.createdb
        or papel.createrole
    ):
        raise RuntimeError(
            f"Conexão de autenticação recusada: papel {papel.rolname!r}; use crm_auth (NOINHERIT,"
            " sem superusuário/BYPASSRLS/CREATEDB/CREATEROLE, sem ser dono do schema nem membro"
            " de crm_app/crm_owner)"
        )


def confere_papel_robo(papel: Papel) -> None:
    if (
        papel.rolname != "crm_robo"
        or not papel.login_proprio
        or papel.superuser
        or papel.bypassrls
        or papel.dono_public
        or papel.inherit
        or papel.membro_outro
        or papel.createdb
        or papel.createrole
    ):
        raise RuntimeError(
            f"Conexão do robô recusada: papel {papel.rolname!r}; use crm_robo (NOINHERIT, sem"
            " superusuário/BYPASSRLS/CREATEDB/CREATEROLE, sem ser dono do schema nem membro de"
            " outro papel)"
        )


def _recusa_papel_privilegiado(dbapi_connection: Any, _record: Any) -> None:
    confere_papel_app(_papel(dbapi_connection))


def _recusa_papel_fora_de_auth(dbapi_connection: Any, _record: Any) -> None:
    confere_papel_auth(_papel(dbapi_connection))


def _recusa_papel_fora_do_robo(dbapi_connection: Any, _record: Any) -> None:
    confere_papel_robo(_papel(dbapi_connection))


def _conecta_sem_expor(dialect: Any, _record: Any, cargs: Any, cparams: Any) -> Any:
    """O erro do driver traz host, porta e usuário; aqui ele não sai nem encadeado."""
    try:
        return dialect.connect(*cargs, **cparams)
    except Exception:  # noqa: BLE001 — relançado abaixo, fora do except: sem __context__
        pass
    raise dialect.loaded_dbapi.OperationalError("falha ao conectar")


def make_app_engine(url: str, **kwargs: Any) -> Engine:
    """Engine do app: recusa papel privilegiado e esconde parâmetros SQL em erros (LGPD)."""
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True, **kwargs)
    event.listen(engine, "connect", _recusa_papel_privilegiado)
    return engine


def make_auth_engine(url: str, **kwargs: Any) -> Engine:
    """Engine de crm_auth: pool pequeno e sem overflow; esgotado, a rota responde 503 em 5 s."""
    opcoes: dict[str, Any] = {
        "pool_size": 3,
        "max_overflow": 0,
        "pool_timeout": 5,
        "pool_pre_ping": True,
    }
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True, **(opcoes | kwargs))
    event.listen(engine, "connect", _recusa_papel_fora_de_auth)
    return engine


def make_robo_engine(url: str, **kwargs: Any) -> Engine:
    """Engine de crm_robo (spec 057): só esse papel, com o mesmo pool que os robôs já usam."""
    engine = create_engine(sqlalchemy_url(url), hide_parameters=True, **kwargs)
    event.listen(engine, "do_connect", _conecta_sem_expor)
    event.listen(engine, "connect", _recusa_papel_fora_do_robo)
    return engine


@lru_cache
def get_engine() -> Engine:
    url = Settings().database_url
    if not url:
        raise RuntimeError("DATABASE_URL não definida")
    # P9: 5 extras eram abertas e fechadas a cada rajada; mesmo teto de 15 (Postgres: 50)
    return make_app_engine(url, pool_pre_ping=True, pool_size=10, max_overflow=5)


@lru_cache
def get_auth_engine() -> Engine:
    url = Settings().auth_database_url
    if not url:
        raise RuntimeError("AUTH_DATABASE_URL não definida")
    return make_auth_engine(url)


def conferir_conexao(nome: str, fabrica: Callable[[str], Engine], url: str) -> None:
    """Conecta uma vez para conferir o papel. O erro nunca leva a URL (tem senha)."""
    falhou = False
    engine: Engine | None = None
    try:
        # a construção também fica aqui: DSN malformada (ex.: porta não numérica) ecoa a DSN
        engine = fabrica(url)
        with engine.connect():
            pass
    except RuntimeError as erro:
        if not str(erro).startswith("Conexão "):
            falhou = True
        else:
            raise  # recusa do guard de papel: leva só o nome do papel
    except Exception:
        falhou = True
    finally:
        if engine is not None:
            engine.dispose()
    if falhou:
        # fora do except: nem __cause__ nem __context__ guardam a DSN
        raise RuntimeError(f"{nome}: falha ao conectar")


def conferir_papeis(database_url: str | None, auth_database_url: str | None) -> None:
    """Subida do app: as duas URLs existem, são distintas e conectam com o papel certo.
    O erro nunca leva a URL (tem senha)."""
    if not database_url:
        raise RuntimeError("DATABASE_URL não definida")
    if not auth_database_url:
        raise RuntimeError("AUTH_DATABASE_URL não definida")
    if database_url == auth_database_url:
        raise RuntimeError("DATABASE_URL e AUTH_DATABASE_URL precisam ser papéis distintos")
    conferir_conexao("DATABASE_URL", make_app_engine, database_url)
    conferir_conexao("AUTH_DATABASE_URL", make_auth_engine, auth_database_url)


def exige_papel(conn: Connection, nome: str) -> None:
    """Migração que concede a um papel do cluster: falha clara (nada aplicado) se ele não existe."""
    if conn.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :n"), {"n": nome}).first() is None:
        raise RuntimeError(
            f"Papel {nome!r} não existe no cluster: crie-o antes de migrar (spec 009)"
        )


@contextmanager
def tenant_session(tenant_id: uuid.UUID, engine: Engine | None = None) -> Iterator[Session]:
    """Abre uma transação com app.tenant = tenant_id; commit ao sair, rollback em erro."""
    with Session(engine or get_engine()) as session, session.begin():
        session.execute(
            text("SELECT set_config('app.tenant', :tenant, true)"),
            {"tenant": str(tenant_id)},
        )
        yield session


def _sessao(engine: Engine) -> Iterator[Session]:
    with Session(engine) as session:
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise


def sessao_db() -> Iterator[Session]:
    """Uma transação por requisição: commit no fim, rollback em qualquer exceção."""
    yield from _sessao(get_engine())


def sessao_db_auth() -> Iterator[Session]:
    """Como sessao_db, na conexão crm_auth (só as rotas do inventário da spec 009)."""
    yield from _sessao(get_auth_engine())
