"""Saúde das rotinas (spec 053, #575): a última execução boa de cada uma, num só lugar.

Só sucesso registrado conta: batimento diz que o processo vive, não que a rotina deu certo.
"""

from datetime import date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.base_corretores.dias_uteis import feriados
from app.base_corretores.leitura_portal import SEGURADORAS
from app.robos.avisos import manutencao_bradesco
from app.robos.batimento import LIMITES

SituacaoRotina = Literal[
    "em_dia", "em_andamento", "atrasada", "com_erro", "sem_registro", "sem_prazo", "manutencao"
]

LIMITE = LIMITES["backup"]  # 26 h: o mesmo dos diários do batimento
FUSO = ZoneInfo("America/Sao_Paulo")
_CANARIOS = ("excelsior", "mapfre", "suhai", "bradesco", "youse", "zurich")
_NOMES = {
    "bradesco": "Bradesco",
    "excelsior": "Excelsior",
    "ezze": "Ezze",
    "justos": "Justos",
    "mapfre": "MAPFRE",
    "suhai": "Suhai",
    "youse": "Youse",
    "zurich": "Zurich",
}


class Rotina(BaseModel):
    id: str
    nome: str
    ultima_boa: datetime | None
    ultima_tentativa: datetime | None
    situacao: SituacaoRotina
    aviso: str | None = None  # texto da situação "manutencao"


def _util(dia: date) -> bool:
    return dia.weekday() < 5 and dia not in feriados(dia.year)


def atrasada(boa: datetime, agora: datetime, so_dias_uteis: bool) -> bool:
    """Passou o limite desde a última boa. Rotina de dia útil não conta fim de semana e feriado."""
    boa, agora = boa.astimezone(FUSO), agora.astimezone(FUSO)
    if so_dias_uteis and not _util(boa.date()):
        # Sucesso em dia não útil: o prazo começa no dia útil seguinte.
        dia = boa.date()
        while not _util(dia):
            dia += timedelta(days=1)
        boa = datetime.combine(dia, datetime.min.time(), FUSO)
    parado = agora - boa
    if so_dias_uteis:
        dia = boa.date() + timedelta(days=1)
        while dia <= agora.date():
            if not _util(dia):
                inicio = datetime.combine(dia, datetime.min.time(), FUSO)
                parado -= min(agora - inicio, timedelta(days=1))
            dia += timedelta(days=1)
    return parado >= LIMITE


def _rotina(
    agora: datetime,
    id_: str,
    nome: str,
    boa: datetime | None,
    tentativa: datetime | None,
    erro: bool,
    dias_uteis: bool = True,
    em_curso: bool = False,
) -> Rotina:
    situacao: SituacaoRotina
    if erro:
        situacao = "com_erro"
    elif boa is not None and atrasada(boa, agora, dias_uteis):
        situacao = "atrasada"
    elif em_curso:
        situacao = "em_andamento"
    else:
        situacao = "sem_registro" if boa is None else "em_dia"
    return Rotina(id=id_, nome=nome, ultima_boa=boa, ultima_tentativa=tentativa, situacao=situacao)


def _coletas(db: Session, agora: datetime, papel: str) -> list[Rotina]:
    c: Any = db.execute(
        text("""
        SELECT (SELECT max(concluido_em) FROM coletas_bradesco WHERE situacao='concluida') AS boa,
               (SELECT max(coalesce(concluido_em, iniciado_em, criado_em))
                  FROM coletas_bradesco) AS em,
               (SELECT situacao FROM coletas_bradesco
                 WHERE situacao NOT IN ('pendente','rodando')
                 ORDER BY coalesce(concluido_em, iniciado_em, criado_em) DESC LIMIT 1) AS fim,
               EXISTS (SELECT 1 FROM coletas_bradesco
                        WHERE situacao IN ('pendente','rodando')) AS em_curso
    """)
    ).one()
    saida = [
        _rotina(
            agora,
            "coleta_bradesco",
            "Coleta de produção · Bradesco",
            c.boa,
            c.em,
            c.fim in ("erro", "precisa_login", "parcial"),
            em_curso=c.em_curso,
        )
    ]
    if aviso := manutencao_bradesco(db):
        saida[0].situacao, saida[0].aviso = "manutencao", aviso
    # As políticas (RLS) escondem estas tabelas de quem não pode ver: sem a linha, nada de "vazio".
    if db.execute(text("SELECT app_current_editor_metas()")).scalar_one():
        j = db.execute(
            text("SELECT falha, ultima_coleta_em, ultima_tentativa_em FROM justos_coleta_config")
        ).one_or_none()
        boa = j.ultima_coleta_em if j else None
        tentativa = (j.ultima_tentativa_em if j else None) or boa
        # A coleta grava "interrompida" ao começar e troca o código ao terminar.
        rodando = bool(
            j
            and j.falha == "interrompida"
            and tentativa
            and agora - tentativa < timedelta(minutes=30)
        )
        saida.append(
            _rotina(
                agora,
                "coleta_justos",
                "Coleta de produção · Justos",
                boa,
                tentativa,
                bool(j and j.falha and not rodando),
                em_curso=rodando,
            )
        )
    if papel == "gestor":
        saida.append(_youse(db, agora))
        saida.append(_ezze(db, agora))
    return saida


def _ezze(db: Session, agora: datetime) -> Rotina:
    r: Any = db.execute(
        text("""
        SELECT max(coletada_em) FILTER (WHERE situacao <> 'falha') AS boa,
               max(coletada_em) AS tentativa,
               (array_agg(situacao = 'falha'
                          ORDER BY coletada_em DESC, gravada_em DESC))[1] AS erro,
               bool_or(contagens ? 'automatica') AS agendada
          FROM ezze_coletas
    """)
    ).one()
    linha = _rotina(
        agora, "coleta_ezze", "Coleta de produção · Ezze", r.boa, r.tentativa, bool(r.erro)
    )
    # Só gravação à mão: a agenda está desligada, não há atraso a medir.
    if not r.agendada and r.boa is not None:
        linha.situacao = "sem_prazo"
    return linha


def _youse(db: Session, agora: datetime) -> Rotina:
    e = db.execute(
        text(
            "SELECT falha, ultima_coleta_em, ultima_tentativa_em FROM producao_youse_coleta_estado"
        )
    ).one_or_none()
    pacote = db.execute(text("SELECT max(coletado_em) FROM producao_youse_coletas")).scalar_one()
    automatica = e.ultima_coleta_em if e else None
    tentativa = e.ultima_tentativa_em if e else None
    # A importação manual (spec 055) conta como boa.
    boa = max((d for d in (automatica, pacote) if d), default=None)
    # A coleta grava "interrompida" ao começar e troca o código ao terminar.
    rodando = bool(
        e and e.falha == "interrompida" and tentativa and agora - tentativa < timedelta(minutes=30)
    )
    # Pacote mais novo que tudo o que a coleta registrou é importação à mão: supera a falha,
    # menos a do mês antigo, que ele pode não trazer.
    a_mao = pacote and all(pacote > d for d in (automatica, tentativa) if d)
    erro = bool(e and e.falha and not rodando and (e.falha == "mes_antigo_perdido" or not a_mao))
    r = _rotina(
        agora,
        "coleta_youse",
        "Coleta de produção · Youse",
        boa,
        tentativa or boa,
        erro,
        em_curso=rodando,
    )
    # Sem tentativa automática a agenda está desligada: não há atraso a medir.
    if e is None and boa is not None:
        r.situacao = "sem_prazo"
    return r


def _leituras(db: Session, agora: datetime) -> list[Rotina]:
    linhas = {
        r.seguradora: r
        for r in db.execute(
            text("""
            SELECT seguradora,
                   max(concluida_em) FILTER (WHERE situacao='concluida') AS boa,
                   max(iniciada_em) AS tentativa,
                   bool_or(situacao = 'rodando'
                           AND iniciada_em > now() - interval '1 hour') AS em_curso,
                   -- rodando há mais de 1 h é leitura que caiu (mesmo critério de fontes.py)
                   (array_agg(situacao <> 'concluida' ORDER BY iniciada_em DESC, id DESC)
                      FILTER (WHERE situacao <> 'rodando'
                                 OR iniciada_em <= now() - interval '1 hour'))[1] AS erro
              FROM leituras_portal GROUP BY seguradora
        """)
        )
    }
    saida = []
    for s in SEGURADORAS:
        r = linhas.get(s)
        saida.append(
            _rotina(
                agora,
                f"leitura_{s}",
                f"Leitura de corretoras · {_NOMES[s]}",
                r.boa if r else None,
                r.tentativa if r else None,
                bool(r and r.erro),
                em_curso=bool(r and r.em_curso),
            )
        )
    return saida


def _backup(db: Session, agora: datetime) -> Rotina:
    # shortcut: o histórico guarda 3 rodadas; depois de 3 falhas seguidas a última boa some
    # (a linha segue "com erro"). Guardar mais pede migração.
    r = db.execute(
        text("""
        SELECT max(terminada_em) FILTER (WHERE resultado='ok') AS boa,
               max(terminada_em) AS tentativa,
               (array_agg(resultado='erro' ORDER BY terminada_em DESC, id DESC))[1] AS erro
          FROM robo_rodadas WHERE robo='backup'
    """)
    ).one()
    return _rotina(agora, "backup", "Backup", r.boa, r.tentativa, bool(r.erro), dias_uteis=False)


def _testes(db: Session, agora: datetime) -> list[Rotina]:
    configuradas = set(
        db.execute(
            text("SELECT seguradora FROM seguradora_config WHERE tenant_id=app_current_tenant()")
        ).scalars()
    )
    linhas = {
        r.seguradora: r
        for r in db.execute(
            text("""
            SELECT seguradora,
                   max(executado_em) FILTER (WHERE situacao='ok') AS boa,
                   max(executado_em) AS tentativa,
                   (array_agg(situacao='falha' ORDER BY executado_em DESC, id DESC))[1] AS erro
              FROM robo_canario_execucoes GROUP BY seguradora
        """)
        )
    }
    # Sem nenhuma seguradora, a linha da Excelsior fica: teste que não roda não some da tela.
    esperadas = [s for s in _CANARIOS if s in configuradas or s in linhas] or ["excelsior"]
    saida = []
    for s in esperadas:
        r = linhas.get(s)
        saida.append(
            _rotina(
                agora,
                f"teste_{s}",
                f"Teste diário · {_NOMES[s]}",
                r.boa if r else None,
                r.tentativa if r else None,
                bool(r and r.erro),
            )
        )
    return saida


def rotinas(db: Session, papel: str) -> list[Rotina]:
    agora: datetime = db.execute(text("SELECT now()")).scalar_one()
    return [
        *_coletas(db, agora, papel),
        *_leituras(db, agora),
        _backup(db, agora),
        *_testes(db, agora),
    ]
