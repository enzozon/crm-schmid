"""Gravador da leitura de portais (spec 057, parte 17): crm_owner, sem navegador.

O navegador, sem credencial de banco, entrega um arquivo por leitura (leitura_arquivo.escrever).
Aqui a leitura é reservada, o arquivo é conferido e só então valem as regras de
base_corretores.leitura_portal, com os mesmos freios. Não pode importar Playwright, nem por tabela.
"""

import csv
import math
import time
from collections import Counter
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal
from uuid import UUID

import httpx
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.base_corretores import leitura_portal as lp
from app.base_corretores.adapters._portal_csv import ler_coletado
from app.base_corretores.matcher import RegistroFonte
from app.base_corretores.receita import DadosReceita
from app.base_corretores.receita import consultar as consultar_receita
from app.base_corretores.susep import RegistroSusep, consultar_susep
from app.cadastros import codigo_email, leitura_arquivo
from app.cadastros.leitura_arquivo import Coleta, FalhaLista, Linha
from app.db import ROLE_CHECK_SQL

ROBO = "leitura_portais"
LEITURAS_DIA = 2
_CACHE = Path.home() / ".local/state/crm/leitura-portais"
# login que não se resolve sozinho: só volta a tentar no dia seguinte
_BLOQUEIA_DIA = {
    "login_recusado", "login_bloqueado", "login_captcha", "login_codigo",
    "login_senha", "login_campo_vazio", "captcha_no_portal",
}  # fmt: skip
_SEM_STATUS = {"zurich", "justos", "mapfre"}
# (situação, motivo, total no portal, contagem)
Resultado = tuple[str, str | None, int | None, Counter[str]]


def registros_de(seguradora: str, linhas: list[Linha]) -> list[RegistroFonte]:
    """Mesmo leitor do CSV gravado (ler_coletado), numa pasta temporária 0700."""
    with TemporaryDirectory() as pasta:
        arquivo = Path(pasta) / "lista.csv"
        with arquivo.open("w", encoding="utf-8", newline="") as saida:
            escritor = csv.writer(saida, delimiter=";")
            escritor.writerow(("codigo", "nome", "cnpj", "status_no_portal"))
            escritor.writerows(linhas)
        return ler_coletado(arquivo, sem_status=seguradora in _SEM_STATUS)


class _SemTempo(Exception):
    pass


class Consultas:
    """Receita e SUSEP de verdade, sempre renovadas (ajuste 6).

    prazo: instante de time.monotonic. Depois dele a consulta conta como fora do ar, e o corretor
    fica para a próxima leitura. Só o pedido já aberto pode passar do prazo."""

    def __init__(
        self, http: httpx.Client, cache: Path = _CACHE, *, prazo: float = math.inf
    ) -> None:
        self.http = http
        self.prazo = prazo
        self.receita_dir = cache / "receita"
        for pasta in (cache, self.receita_dir):
            pasta.mkdir(parents=True, mode=0o700, exist_ok=True)

    def _dormir(self, segundos: float) -> None:
        if time.monotonic() + segundos >= self.prazo:
            raise _SemTempo
        time.sleep(segundos)

    def receita(self, cnpj: str) -> DadosReceita | None:
        try:
            self._dormir(0)
            return consultar_receita(
                cnpj, self.receita_dir, self.http, dormir=self._dormir, renovar=True
            )
        except _SemTempo:
            return None

    def susep(self, documento: str) -> RegistroSusep | None | Literal["falha"]:
        try:
            self._dormir(0)
            return consultar_susep(documento, None, self.http, dormir=self._dormir, renovar=True)
        except _SemTempo:
            return "falha"


def pular(historico: list[tuple[str, str | None]]) -> str | None:
    """Por que não ler hoje, pelas leituras do dia (situação, motivo)."""
    if any(s in ("concluida", "freio") for s, _ in historico):
        return "ja_lida_hoje"
    if any(s == "precisa_login" and m in _BLOQUEIA_DIA for s, m in historico):
        return "login_bloqueado"
    if len(historico) >= LEITURAS_DIA:
        return "tentativas_esgotadas"
    return None


def _historico(engine: Engine, tenant: UUID, seguradora: str) -> list[tuple[str, str | None]]:
    with engine.begin() as conn:
        return [
            (s, m)
            for s, m in conn.execute(
                text(
                    "SELECT situacao, motivo FROM leituras_portal WHERE tenant_id = :t"
                    " AND seguradora = :s AND situacao <> 'rodando'"
                    " AND (iniciada_em AT TIME ZONE 'America/Sao_Paulo')::date"
                    " = (now() AT TIME ZONE 'America/Sao_Paulo')::date"
                ),
                {"t": tenant, "s": seguradora},
            )
        ]


def _interromper_abandonadas(engine: Engine, tenant: UUID) -> None:
    """O chamador já detém a trava exclusiva do Chrome."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE leituras_portal SET situacao='falha', motivo='interrompida',"
                " concluida_em=now() WHERE tenant_id=:t AND situacao='rodando'"
            ),
            {"t": tenant},
        )


def _reservar_login(engine: Engine, tenant: UUID, seguradora: str) -> None:
    with engine.begin() as conn:
        if seguradora == "youse":
            # A sessão da Youse é compartilhada pelos serviços e pelos tenants.
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('crm.login.youse'))"))
            if conn.scalar(
                text("""
                SELECT EXISTS (
                    SELECT 1 FROM controle_leitura_portal
                    WHERE seguradora = 'youse'
                      AND dia_login = (now() AT TIME ZONE 'America/Sao_Paulo')::date
                )
            """)
            ):
                raise FalhaLista("login_bloqueado")
        reservado = conn.execute(
            text("""
            INSERT INTO controle_leitura_portal (tenant_id, seguradora, dia_login)
            VALUES (:t, :s, (now() AT TIME ZONE 'America/Sao_Paulo')::date)
            ON CONFLICT (tenant_id, seguradora) DO UPDATE SET dia_login = EXCLUDED.dia_login
            WHERE controle_leitura_portal.dia_login IS DISTINCT FROM EXCLUDED.dia_login
            RETURNING dia_login
        """),
            {"t": tenant, "s": seguradora},
        ).first()
        if reservado is None:
            raise FalhaLista("login_bloqueado")


def _iniciar(engine: Engine, tenant: UUID, seguradora: str) -> int | None:
    with engine.begin() as conn:
        id_: int | None = conn.execute(
            text(
                "INSERT INTO leituras_portal (tenant_id, seguradora, situacao)"
                " VALUES (:t, :s, 'rodando') ON CONFLICT DO NOTHING RETURNING id"
            ),
            {"t": tenant, "s": seguradora},
        ).scalar_one_or_none()
        return id_


def _desistir(engine: Engine, tenant: UUID, leitura: int) -> None:
    """Reserva desfeita por falta de tempo: não gasta uma das leituras do dia."""
    with engine.begin() as conn:
        conn.execute(
            text(
                "DELETE FROM leituras_portal"
                " WHERE tenant_id = :t AND id = :id AND situacao = 'rodando'"
            ),
            {"t": tenant, "id": leitura},
        )


def _concluir(
    engine: Engine,
    tenant: UUID,
    leitura: int,
    situacao: str,
    motivo: str | None,
    total: int | None,
    contagem: Counter[str],
) -> None:
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE leituras_portal SET situacao = :sit, motivo = :m, concluida_em = now(),"
                " total_portal = :total, novos = :novos, revisao = :rev, saidas = :saidas"
                " WHERE tenant_id = :t AND id = :id"
            ),
            {
                "t": tenant,
                "id": leitura,
                "sit": situacao,
                "m": motivo,
                "total": total,
                "novos": contagem["novos"],
                "rev": contagem["revisao"],
                "saidas": contagem["saidas"],
            },
        )


def situacao_da_falha(motivo: str) -> str:
    if motivo.startswith("login_") or motivo in (
        "navegador_sem_login",
        "captcha_no_portal",
        "escolha_de_usuario",
    ):
        return "precisa_login"
    return "falha"


def aplicar_coleta(
    engine: Engine,
    tenant: UUID,
    seguradora: str,
    consultas: lp.Consultas,
    dry_run: bool,
    coletor: Callable[[str], Coleta],
    *,
    processar: Callable[..., int] = leitura_arquivo.processar,
    lista_em: datetime | None = None,
) -> Resultado:
    """Freios de volume e regras da base sobre uma coleta. Nunca levanta FalhaLista.

    lista_em: hora da coleta; sem ela, vale a do CSV gravado."""
    contagem: Counter[str] = Counter()
    total: list[int] = []

    def aplicar(registros: list[RegistroFonte], em: datetime | None, ensaio: bool) -> None:
        total.append(len(registros))
        contagem.update(
            lp.aplicar(engine, tenant, seguradora, registros, consultas, em, dry_run=ensaio)
        )

    def cruzar_arquivo(seg: str, arquivo: Path, _tenant: UUID) -> int:
        registros = ler_coletado(arquivo, sem_status=seg in _SEM_STATUS)
        em = lista_em or datetime.fromtimestamp(arquivo.stat().st_mtime, UTC)
        aplicar(registros, em, False)
        return 0

    try:
        processar(
            seguradora,
            tenant,
            dry_run,
            cruzar_arquivo,
            coletor=coletor,
            ensaio=lambda linhas: aplicar(registros_de(seguradora, linhas), None, True),
        )
    except (FalhaLista, lp.ListaDiferente) as falha:
        motivo = str(falha)
        return situacao_da_falha(motivo), motivo, None, contagem
    except (OSError, ValueError, KeyError, TypeError, csv.Error):
        return "falha", "falha_na_coleta_ou_no_arquivo", None, contagem
    except SQLAlchemyError:
        return "falha", "falha_banco", None, contagem
    if contagem["freio"]:
        return "freio", None, total[0] if total else None, contagem
    return "concluida", None, total[0] if total else None, contagem


def avisar_login_unico(engine: Engine, tenant: UUID, portal: str, texto: str) -> None:
    """Com o leitor de código ligado: um aviso de login por portal por dia, da lista ou da
    produção, o que falhar primeiro."""
    from app.robos.avisos import FUSO, avisar

    hoje = datetime.now(FUSO).replace(hour=0, minute=0, second=0, microsecond=0)
    avisar(engine, tenant, ROBO, "leitura_login", texto, chave=portal, desde=hoje)


def _avisar(engine: Engine, tenant: UUID, resultados: dict[str, tuple[str, Counter[str]]]) -> None:
    from app.robos.avisos import avisar

    nomes = {s: s.capitalize() for s in resultados}
    sem_login = [s for s, (sit, _) in resultados.items() if sit == "precisa_login"]
    if codigo_email.ligado():
        for portal in codigo_email.PORTAIS.intersection(sem_login):
            avisar_login_unico(engine, tenant, portal, nomes[portal])
        sem_login = [s for s in sem_login if s not in codigo_email.PORTAIS]
    if login := [nomes[s] for s in sem_login]:
        avisar(engine, tenant, ROBO, "leitura_login", ", ".join(login))
    if freio := [nomes[s] for s, (sit, _) in resultados.items() if sit == "freio"]:
        avisar(engine, tenant, ROBO, "leitura_freio", ", ".join(freio))
    repetidas = [
        nomes[s]
        for s, (sit, _) in resultados.items()
        if sit == "falha"
        and [h for h, _ in _historico(engine, tenant, s)].count("falha") >= LEITURAS_DIA
    ]
    if repetidas:
        avisar(engine, tenant, ROBO, "leitura_falha", ", ".join(repetidas))
    criados = [f"{nomes[s]} {c['novos']}" for s, (_, c) in resultados.items() if c["novos"]]
    if criados:
        avisar(engine, tenant, ROBO, "leitura_cadastros", ", ".join(criados))


def _conferir_dono(conn: Connection) -> None:
    # com outro papel a RLS esconderia a leitura, e isso pareceria "leitura não aberta"
    papel, superusuario, bypass, _ = conn.execute(text(ROLE_CHECK_SQL)).one()
    if papel != "crm_owner" or superusuario or bypass:
        raise FalhaLista("papel_invalido")


def reservar(
    engine: Engine, tenant: UUID, seguradora: str, *, entregas: Path = leitura_arquivo._ENTREGAS
) -> tuple[int | None, str | None]:
    """(leitura reservada, None) ou (None, por que não ler agora)."""
    with engine.connect() as conn:
        _conferir_dono(conn)
    if motivo := pular(_historico(engine, tenant, seguradora)):
        return None, motivo
    leitura = _iniciar(engine, tenant, seguradora)
    if leitura is None:
        return None, "em_andamento"
    leitura_arquivo.descartar_entregas(entregas, tenant, seguradora)
    return leitura, None


def _ler_entrega(
    arquivo: Path, tenant: UUID, seguradora: str, leitura: int
) -> leitura_arquivo.Entrega:
    entrega = leitura_arquivo.ler(arquivo)
    if entrega.tenant != tenant:
        raise FalhaLista("arquivo_outro_inquilino")
    if entrega.seguradora != seguradora:
        raise FalhaLista("arquivo_outra_seguradora")
    if entrega.leitura != leitura:
        raise FalhaLista("arquivo_outra_leitura")
    return entrega


def ensaiar(
    engine: Engine,
    tenant: UUID,
    seguradora: str,
    leitura: int,
    consultas: lp.Consultas,
    *,
    entregas: Path,
    pasta: Path = leitura_arquivo._PASTA,
) -> Resultado:
    """--dry-run: as mesmas conferências e regras sobre o arquivo, sem leitura no banco e sem
    gravar. `leitura` só dá nome ao arquivo; quem chama apaga `entregas`."""
    arquivo = leitura_arquivo.caminho(entregas, tenant, seguradora, leitura)

    def coletor(_: str) -> Coleta:
        entrega = _ler_entrega(arquivo, tenant, seguradora, leitura)
        return entrega.linhas, entrega.total

    return aplicar_coleta(
        engine,
        tenant,
        seguradora,
        consultas,
        True,
        coletor,
        processar=partial(leitura_arquivo.processar, pasta=pasta),
    )


def gravar(
    engine: Engine,
    tenant: UUID,
    seguradora: str,
    leitura: int,
    consultas: lp.Consultas,
    *,
    entregas: Path = leitura_arquivo._ENTREGAS,
    pasta: Path = leitura_arquivo._PASTA,
) -> Resultado:
    """Confere e aplica o arquivo da leitura reservada, encerra a leitura e apaga o arquivo.

    Quem chama junta os resultados da rodada em _avisar (um aviso por motivo a cada hora)."""
    arquivo = leitura_arquivo.caminho(entregas, tenant, seguradora, leitura)
    chave = {"c": f"leitura_gravador:{tenant}:{seguradora}"}
    # trava de sessão: a consulta à Receita e à SUSEP não pode ficar dentro de uma transação
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        _conferir_dono(conn)
        conn.execute(text("SELECT pg_advisory_lock(hashtext(:c))"), chave)
        try:
            aberta = conn.execute(
                text(
                    "SELECT l.iniciada_em, c.aplicada_em, clock_timestamp() AS agora"
                    " FROM leituras_portal l LEFT JOIN controle_leitura_portal c"
                    " ON c.tenant_id = l.tenant_id AND c.seguradora = l.seguradora"
                    " WHERE l.tenant_id = :t AND l.seguradora = :s AND l.id = :id"
                    " AND l.situacao = 'rodando'"
                ),
                {"t": tenant, "s": seguradora, "id": leitura},
            ).one_or_none()
            if aberta is None:  # repetido ou nunca reservado: o que já foi registrado fica
                return "falha", "leitura_nao_aberta", None, Counter()
            try:
                try:
                    entrega = _ler_entrega(arquivo, tenant, seguradora, leitura)
                    if not aberta.iniciada_em <= entrega.coletada_em <= aberta.agora:
                        raise FalhaLista("arquivo_fora_da_hora")
                    # queda entre aplicar e encerrar: a leitura segue aberta, mas a lista já valeu
                    if aberta.aplicada_em is not None and aberta.aplicada_em >= entrega.coletada_em:
                        raise FalhaLista("arquivo_repetido")
                except FalhaLista as falha:
                    resultado: Resultado = ("falha", str(falha), None, Counter())
                else:
                    resultado = aplicar_coleta(
                        engine,
                        tenant,
                        seguradora,
                        consultas,
                        False,
                        lambda _: (entrega.linhas, entrega.total),
                        processar=partial(leitura_arquivo.processar, pasta=pasta),
                        lista_em=entrega.coletada_em,
                    )
                _concluir(engine, tenant, leitura, *resultado)
                return resultado
            except Exception:
                # motivo fixo: o erro pode citar dado pessoal; falhar aqui não esconde o original
                with suppress(Exception):
                    _concluir(engine, tenant, leitura, "falha", "erro_inesperado", None, Counter())
                raise
        finally:
            with suppress(OSError):  # sobra é apagada na reserva seguinte
                arquivo.unlink(missing_ok=True)
            conn.execute(text("SELECT pg_advisory_unlock(hashtext(:c))"), chave)
