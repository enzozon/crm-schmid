"""Configuração da coleta automática da Justos (spec 046): titular, chave e último resultado."""

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import RowMapping

from app.auth.deps import erros_de_negocio, exige_papel
from app.justos.schemas import (
    ColetaJustos,
    CompetenciaPulada,
    ConfigurarColetaJustos,
    FechamentoPendenteJustos,
    MesComDefeitoJustos,
)
from app.metas.contexto import Contexto, Ctx

router = APIRouter(
    prefix="/justos/coleta",
    tags=["renda-justos"],
    dependencies=[Depends(exige_papel("gestor", "administrativo", "comercial"))],
)

_ENTRAR = "Entre no portal da Justos pelo Chrome dos robôs."
FALHAS = {
    "navegador_sem_login": f"A sessão do portal venceu e o login não abriu. {_ENTRAR}",
    "login_recusado": f"O portal não aceitou o login. {_ENTRAR}",
    "login_bloqueado": f"O login automático de hoje já foi usado. {_ENTRAR}",
    "login_captcha": f"O portal pediu captcha no login. {_ENTRAR}",
    "captcha_no_portal": f"O portal mostrou um captcha. {_ENTRAR}",
    "login_codigo": f"O portal pediu um código de acesso. {_ENTRAR}",
    "login_senha": f"O portal recusou a senha ou pediu a troca dela. {_ENTRAR}",
    "login_campo_vazio": f"O Chrome dos robôs não preencheu o login salvo. {_ENTRAR}",
    "navegador_indisponivel": "O Chrome dos robôs não respondeu.",
    "aba_nao_abriu": "A aba do portal não abriu no Chrome dos robôs.",
    "tela_inesperada_ou_incompleta": "A tela do portal não respondeu como esperado.",
    "sem_tempo": "Faltou tempo na rodada para entrar no portal. A próxima coleta tenta de novo.",
    "navegador_travado": "A entrada no portal passou do tempo máximo e foi encerrada.",
    "navegador_caiu": "O programa que entra no portal parou no meio.",
    "erro_portal": "O portal da Justos está fora do ar ou respondeu com erro.",
    "excesso_de_consultas": "O portal da Justos bloqueou a leitura por excesso de consultas. "
    "A próxima coleta tenta de novo.",
    "formato_novo": "O portal mudou o formato dos dados. A coleta precisa de ajuste.",
    "data_sem_fuso": "O portal mudou o formato das datas. A coleta precisa de ajuste.",
    "paginacao_incompleta": "O portal não entregou todas as páginas do extrato.",
    "mes_faltando": "O portal não entregou todos os meses do extrato.",
    "total_de_linhas_diverge": "O número de linhas não bate com o total do portal",
    "linha_repetida": "O portal entregou uma linha repetida",
    "premio_diverge_do_resumo": "A soma dos prêmios não bate com o resumo do portal",
    "comissao_vazia": "O portal deixou comissão vazia em mês fechado ou em parte das linhas",
    "comissao_diverge_do_resumo": "A soma das comissões não bate com o resumo do portal",
    "apolice_anual_e_mensal": "Uma apólice aparece como anual e mensal.",
    "parcela_1_repetida": "Uma apólice anual aparece com a parcela 1 repetida.",
    "parcela_1_sem_premio": "Uma apólice anual aparece com a parcela 1 sem prêmio.",
    "emissao_futura": "Uma emissão aparece com data futura.",
    "valor_fora_do_limite": "Um valor passou do limite aceito pelo CRM.",
    "titular_inativo": "O titular da coleta não está mais ativo nas Metas. Escolha outro.",
    "configuracao_mudou": "A configuração mudou durante a coleta.",
    "posicao_recusada": "A coleta é mais antiga ou cobre menos meses que a posição atual.",
    "publicacao_falhou": "A coleta foi conferida, mas a atualização das Metas falhou. "
    "Nada mudou nas Metas.",
    "interrompida": "A última tentativa ainda está em andamento ou foi interrompida.",
    "corretora_sem_documento": "O portal não identificou a corretora de uma linha",
    "corretoras_divergem": "A soma das corretoras não bate com o total conferido",
    "corretoras_fora_do_oficial": "A soma das corretoras não bate com o total oficial do mês "
    "fechado",
    "falha_no_detalhe": "A divisão por corretora falhou por um motivo não previsto.",
    "segredo_ausente": "Falta no servidor o segredo que protege o código das apólices. A coleta "
    "seguiu sem conferir cancelamentos.",
    "segredo_mudou": "O segredo que protege o código das apólices mudou: nenhuma apólice "
    "guardada foi reconhecida, e os cancelamentos não foram conferidos.",
    "lista_indisponivel": "O portal não entregou a lista de apólices. Os cancelamentos novos "
    "ficam para a próxima coleta.",
    "falha_nas_apolices": "A conferência dos cancelamentos falhou por um motivo não previsto.",
    "prova_sem_segredo": "Falta no servidor o segredo que protege o código das apólices. Nenhum "
    "mês desta coleta ficou com arquivo de prova.",
    "prova_segredo_mudou": "O segredo que protege o código das apólices mudou. Nenhum mês desta "
    "coleta ficou com arquivo de prova.",
    "prova_nao_conferida": "A prova desta coleta foi guardada, mas não deu para conferir se os "
    "arquivos das coletas anteriores continuam no disco.",
    "prova_sem_disco": "O arquivo de prova não pôde ser gravado no disco",
    "prova_sem_indice": "O arquivo de prova não entrou no índice. Nenhum mês desta coleta ficou "
    "com prova.",
    "prova_perdida": "O arquivo de prova de uma coleta anterior sumiu ou mudou no disco",
    "prova_falhou": "O arquivo de prova falhou por um motivo não previsto.",
    "conferencia_falhou": "O segundo cálculo da conferência falhou por um motivo não previsto. Os "
    "meses ficam sem prova.",
    "estorno_instavel": "Um estorno sumiu do extrato e voltou, ou trocou de parcela, ou foi "
    "reativada uma apólice com cancelamento em mês lançado à mão, e o valor cancelado pode estar "
    "errado. O mês não fecha até alguém conferir no portal. Só dá para "
    "resolver depois da virada do mês: aí a tela da Justos mostra o que fazer. Isso aconteceu",
    "falha_banco": "O banco de dados não respondeu.",
}


def texto_falha(codigo: str) -> str:
    """O código traz, no máximo, os meses (AAAA-MM) ou o campo que mudou: nunca dado da apólice."""
    motivo, _, detalhe = codigo.partition(" ")
    texto = FALHAS.get(motivo, "A coleta falhou por um motivo não previsto.")
    return texto if texto.endswith(".") else f"{texto} em {detalhe.replace(' ', ', ')}."


def pulados(meses: dict[str, str] | None) -> list[CompetenciaPulada]:
    return [
        CompetenciaPulada.model_validate({"competencia": mes, "motivo": motivo})
        for mes, motivo in sorted((meses or {}).items())
    ]


def com_defeito(defeitos: dict[str, str] | None) -> list[MesComDefeitoJustos]:
    """`defeitos` é o mês (AAAA-MM-01) e o código do motivo."""
    return [
        MesComDefeitoJustos.model_validate({"competencia": mes, "motivo": texto_falha(codigo)})
        for mes, codigo in sorted((defeitos or {}).items())
    ]


def _parado(pendencias: dict[str, Any], meses: list[date]) -> tuple[list[date], str]:
    """Meses que já passaram e não fecham por causa de mês antigo ilegível ou de estorno instável, e
    o texto da tela."""
    desde = pendencias.get("segura_desde")
    presos = [m for m in meses if desde and str(m) >= desde]
    if not presos:
        return [], ""

    def nomes(lista: list[date]) -> str:
        return ", ".join(f"{m:%m/%Y}" for m in lista)

    textos = []
    if any(mes >= str(meses[0]) for mes in pendencias.get("a_conferir") or {}):
        antigos = nomes([date.fromisoformat(m) for m in pendencias["ilegiveis"]])
        textos.append(
            f"O fechamento de {nomes(presos)} está parado: o portal entregou {antigos} com defeito,"
            " e uma venda mensal pode ter começado lá ou ser nova. Quando o portal corrigir, a "
            "coleta seguinte decide se ela conta e fecha sozinha."
        )
    if instaveis := pendencias.get("estorno_instavel"):
        em = nomes([date.fromisoformat(m) for m in instaveis])
        textos.append(
            f"O fechamento de {nomes(presos)} está parado: em {em}, um estorno sumiu do extrato e "
            "voltou, ou trocou de parcela, ou foi reativada uma apólice com cancelamento em mês "
            "lançado à mão, e o valor cancelado pode estar errado. Confira no portal, despublique "
            "a leitura, lance o valor certo à mão e publique de novo. Na reativada, devolva o que "
            "foi lançado à mão, não o que o CRM guardou. A "
            "coleta seguinte fecha o mês. Atenção: com o mês lançado à mão, o cancelamento "
            "posterior de qualquer venda da Justos daquele mês não desconta mais sozinho das Metas."
        )
    return presos, " ".join(textos)


def _fechamento(ctx: Contexto, config: RowMapping) -> FechamentoPendenteJustos | None:
    """Meses que já passaram e seguem abertos, com o que falta para fecharem."""
    meses: list[Any] = list(
        ctx.sql(
            """SELECT m::date FROM generate_series(CAST(justos_abertura(:t) AS timestamp),
            CAST(:h AS date)-interval '1 month',interval '1 month') m
            WHERE m<date_trunc('month',CAST(:h AS date))""",
            t=ctx.tenant,
            h=ctx.hoje,
        ).scalars()
    )
    if not meses:
        return None
    presos, parado = _parado(config["pendencias"] or {}, meses)
    if not config["ligada"]:
        motivo = "A coleta automática está desligada."
    elif falha := config["falha"]:
        motivo = texto_falha(falha)
    elif not config["publicar_automatico"]:
        motivo = "A atualização automática está suspensa. Publique a última leitura."
    elif falha := config["apolices_falha"]:
        motivo = texto_falha(falha)
    elif vazio := ctx.sql(
        """SELECT min(d) FROM unnest(CAST(:m AS date[])) d
        WHERE NOT EXISTS(SELECT 1 FROM justos_renda_competencias c WHERE c.competencia=d)
        AND NOT EXISTS(SELECT 1 FROM metas_vendas v
            WHERE v.seguradora_codigo='justos' AND date_trunc('month',v.data)=d)
        AND NOT EXISTS(SELECT 1 FROM metas_acumulados a
            WHERE a.seguradora_codigo='justos' AND date_trunc('month',a.data)=d)""",
        m=meses,
    ).scalar():
        motivo = (
            f"{vazio:%m/%Y} não tem leitura publicada nem lançamento manual. "
            "Publique a última leitura."
        )
    elif crua := ctx.sql(
        """SELECT min(c.competencia) FROM justos_renda_competencias c
        JOIN justos_renda_importacoes i ON i.id=c.importacao_id
        WHERE c.competencia=ANY(:m) AND i.usuario_id<>:u AND NOT i.com_apolices
        AND EXISTS(SELECT 1 FROM justos_apolices)""",
        m=meses,
        u=config["titular_id"],
    ).scalar():
        motivo = (
            f"{crua:%m/%Y} está publicado para outro titular por uma leitura que não conferiu os "
            "cancelamentos. Despublique essa leitura e publique a última."
        )
    elif presos == meses:
        motivo = parado
    else:
        dia = ctx.sql("SELECT justos_primeiro_dia_util(:m)", m=ctx.hoje.replace(day=1)).scalar_one()
        motivo = f"Fecha na primeira coleta conferida a partir de {dia:%d/%m/%Y}."
    if parado and motivo != parado:
        motivo = f"{motivo} {parado}"
    return FechamentoPendenteJustos(competencias=meses, motivo=motivo)


@router.get("")
def ler(ctx: Ctx) -> ColetaJustos:
    """Configuração, última coleta e pendências (só contagens). Sem configuração, desligada."""
    ctx.exige_editor()
    r = (
        ctx.sql(
            """SELECT titular_id,ligada,ultima_coleta_em,ultima_tentativa_em,falha,pendencias,
            publicar_automatico,suspensa_por,meses_pulados,corretoras_falha,
            apolices_falha,anuais_sem_linha
            FROM justos_coleta_config"""
        )
        .mappings()
        .first()
    )
    if r is None:
        return ColetaJustos()
    return ColetaJustos.model_validate(
        dict(r)
        | {
            "pendencias": r["pendencias"]
            and r["pendencias"] | {"anuais_sem_linha": r["anuais_sem_linha"]},
            "falha": texto_falha(r["falha"]) if r["falha"] else None,
            "meses_com_defeito": com_defeito((r["pendencias"] or {}).get("defeitos")),
            # No banco ficam os códigos das apólices; a tela só recebe a quantidade.
            "meses_a_conferir": [
                {"competencia": mes, "quantidade": len(codigos)}
                for mes, codigos in ((r["pendencias"] or {}).get("a_conferir") or {}).items()
            ],
            "meses_pulados": pulados(r["meses_pulados"]),
            "corretoras_falha": texto_falha(r["corretoras_falha"])
            if r["corretoras_falha"]
            else None,
            "fechamento_pendente": _fechamento(ctx, r),
            "apolices_falha": texto_falha(r["apolices_falha"]) if r["apolices_falha"] else None,
        }
    )


@router.put("")
def configurar(entrada: ConfigurarColetaJustos, ctx: Ctx) -> ColetaJustos:
    """Escolhe o titular e liga ou desliga a coleta (auditado). Não publica nada, e qualquer
    mudança suspende a atualização automática até o editor publicar de novo."""
    ctx.exige_editor()
    with erros_de_negocio():
        ctx.sql("SELECT justos_coleta_configurar(:t,:l)", t=entrada.titular_id, l=entrada.ligada)
    return ler(ctx)
