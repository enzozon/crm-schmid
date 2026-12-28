"""Coleta de produção da Justos e leitura das corretoras para a tela dos robôs (#462).

Só leitura do que a origem já registra: códigos, contagens e horários.
"""

from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.base_corretores.leitura_portal import SEGURADORAS
from app.justos.configuracao import texto_falha

SituacaoFonte = Literal[
    "rodando", "ok", "ressalva", "falha", "sem_registro", "desligado", "restrito"
]

_NOMES = {
    "youse": "Youse",
    "suhai": "Suhai",
    "justos": "Justos",
    "ezze": "Ezze",
    "zurich": "Zurich",
    "mapfre": "MAPFRE",
}
_DE_NOVO = "A próxima leitura tenta de novo. Se repetir, avise o suporte."
_MOTIVOS_LEITURA = {
    "login_recusado": "O portal não aceitou o login.",
    "login_bloqueado": "O login automático de hoje já foi usado.",
    "login_captcha": "O portal pediu captcha no login.",
    "captcha_no_portal": "O portal mostrou um captcha.",
    "login_codigo": "O portal pediu um código de acesso.",
    "login_senha": "O portal recusou a senha ou pediu a troca dela.",
    "login_campo_vazio": "O Chrome dos robôs não preencheu o login salvo.",
    "navegador_sem_login": "A sessão do portal venceu e o login não abriu.",
    "escolha_de_usuario": "O portal pediu para escolher o usuário.",
    "navegador_indisponivel": "O Chrome dos robôs não respondeu.",
    "aba_nao_abriu": "A aba do portal não abriu no Chrome dos robôs.",
    "chrome_ocupado": "O Chrome dos robôs estava ocupado.",
    "timeout": "O portal demorou demais para responder.",
    "erro_portal": "O portal está fora do ar ou respondeu com erro.",
    "interrompida": "A leitura foi interrompida antes de terminar.",
    "conta_ou_lista_diferente": "A conta ou a lista do portal é diferente da esperada.",
    "lista_vazia": "O portal entregou a lista vazia.",
    "falha_banco": "O banco de dados não respondeu.",
    "navegador_travado": "A leitura do portal passou do tempo máximo e foi encerrada.",
    "navegador_caiu": "O programa que lê o portal parou no meio da leitura.",
    "navegador_resposta_invalida": "O programa que lê o portal respondeu algo inesperado.",
    "erro_inesperado": "A leitura parou por um erro inesperado do robô.",
    "arquivo_ausente": "O arquivo com a lista do portal não foi encontrado.",
    "arquivo_inseguro": "O arquivo com a lista do portal não estava protegido.",
    "arquivo_grande": "A lista do portal é maior que o limite aceito.",
    "arquivo_formato": "O arquivo com a lista do portal veio fora do formato esperado.",
    "arquivo_outro_inquilino": "O arquivo com a lista era de outra assessoria.",
    "arquivo_outra_seguradora": "O arquivo com a lista era de outra seguradora.",
    "arquivo_outra_leitura": "O arquivo com a lista era de outra leitura.",
    "arquivo_fora_da_hora": "O horário do arquivo com a lista não bate com o desta leitura.",
    "arquivo_repetido": "Esta lista do portal já tinha sido usada.",
}


class Fonte(BaseModel):
    id: str
    grupo: Literal["coleta", "leitura"]
    seguradora: str
    situacao: SituacaoFonte
    ultima_em: datetime | None = None
    resultado: str | None = None
    proxima_execucao: datetime | None = None
    motivo: str | None = None
    orientacao: str | None = None


def fontes(db: Session) -> list[Fonte]:
    agora: datetime = db.execute(text("SELECT now()")).scalar_one()
    proxima: datetime | None = db.execute(
        text("SELECT proxima_em FROM robos_saude() WHERE robo = 'leitura_portais'")
    ).scalar_one_or_none()
    if proxima is not None and proxima <= agora:
        proxima = None
    return [_coleta_justos(db, agora, proxima), *_leituras(db, agora, proxima)]


def _coleta_justos(db: Session, agora: datetime, proxima: datetime | None) -> Fonte:
    def fonte(situacao: SituacaoFonte, **campos: object) -> Fonte:
        return Fonte.model_validate(
            {
                "id": "coleta_justos",
                "grupo": "coleta",
                "seguradora": "justos",
                "situacao": situacao,
                **campos,
            }
        )

    # A política da tabela só mostra a coleta ao editor de Metas: sem isso, "vazio" mentiria.
    if not db.execute(text("SELECT app_current_editor_metas()")).scalar_one():
        return fonte("restrito")
    c = db.execute(
        text(
            "SELECT ligada, falha, ultima_coleta_em, ultima_tentativa_em, corretoras_falha"
            " FROM justos_coleta_config"
        )
    ).one_or_none()
    if c is None:
        return fonte("desligado")
    if not c.ligada:
        return fonte("desligado", ultima_em=c.ultima_coleta_em)
    # A coleta grava "interrompida" ao começar e troca o código ao terminar.
    if (
        c.falha == "interrompida"
        and c.ultima_tentativa_em
        and agora - c.ultima_tentativa_em < timedelta(minutes=30)
    ):
        return fonte("rodando", ultima_em=c.ultima_tentativa_em, proxima_execucao=proxima)
    if c.falha:
        entrar = c.falha.startswith(("login_", "captcha", "navegador_sem_login"))
        return fonte(
            "falha",
            ultima_em=c.ultima_tentativa_em,
            resultado="Não coletou. Nada foi gravado.",
            proxima_execucao=proxima,
            motivo=texto_falha(c.falha),
            orientacao="Entre no portal da Justos pelo Chrome dos robôs." if entrar else _DE_NOVO,
        )
    if c.ultima_coleta_em is None:
        return fonte("sem_registro", proxima_execucao=proxima)
    if c.corretoras_falha:
        return fonte(
            "ressalva",
            ultima_em=c.ultima_coleta_em,
            resultado="Total coletado, sem a divisão por corretora.",
            proxima_execucao=proxima,
            motivo=texto_falha(c.corretoras_falha),
            orientacao=_DE_NOVO,
        )
    return fonte(
        "ok",
        ultima_em=c.ultima_coleta_em,
        resultado="Produção coletada.",
        proxima_execucao=proxima,
    )


def _leituras(db: Session, agora: datetime, proxima: datetime | None) -> list[Fonte]:
    linhas = {
        r.seguradora: r
        for r in db.execute(
            text("""
            SELECT DISTINCT ON (seguradora) seguradora, situacao, motivo, iniciada_em,
                   concluida_em, total_portal, novos, revisao, saidas
            FROM leituras_portal ORDER BY seguradora, iniciada_em DESC, id DESC
        """)
        )
    }
    saida = []
    for seguradora in SEGURADORAS:
        r = linhas.get(seguradora)
        f = Fonte(
            id=f"leitura_{seguradora}",
            grupo="leitura",
            seguradora=seguradora,
            situacao="sem_registro",
            proxima_execucao=proxima,
        )
        saida.append(f)
        if r is None:
            continue
        f.ultima_em = r.concluida_em or r.iniciada_em
        situacao, motivo = r.situacao, r.motivo
        # shortcut: queda do processo deixa "rodando" até a próxima leitura; 1 h já é falha.
        if situacao == "rodando":
            if agora - r.iniciada_em < timedelta(hours=1):
                f.situacao = "rodando"
                continue
            situacao, motivo = "falha", "interrompida"
        contagens = (
            f"No portal: {r.total_portal if r.total_portal is not None else 'sem registro'}"
            f" · criados: {r.novos} · na revisão: {r.revisao} · saíram: {r.saidas}"
        )
        if situacao == "concluida":
            f.situacao, f.resultado = "ok", contagens
        elif situacao == "freio":
            f.situacao, f.resultado = "ressalva", contagens
            f.motivo = "Freio: novos demais de uma vez, tudo foi à revisão."
            f.orientacao = "Confira a fila de revisão da base de corretores."
        else:
            f.situacao, f.resultado = "falha", "Não leu a lista."
            f.motivo = _MOTIVOS_LEITURA.get(
                motivo or "", "A leitura falhou por um motivo não previsto."
            )
            f.orientacao = (
                f"Entre no portal da {_NOMES[seguradora]} pelo Chrome dos robôs."
                if situacao == "precisa_login"
                else _DE_NOVO
            )
    return saida
