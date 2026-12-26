"""Orçamento mensal da IA para o papel crm_robo (spec 057, antecipado da parte 13, #414)

Revision ID: 0115
Revises: 0114
Create Date: 2026-12-25

- robo_svc_ia_reservar e robo_svc_ia_acertar (SECURITY DEFINER do crm_owner), EXECUTE só para o
  crm_robo. Mesma regra de app.ia.orcamento: mês corrente, uso 'extracao' ou 'diagnostico', reserva
  atômica dentro do teto e acerto pelo uso real, inteiro. O inquilino sai da execução.
- robo_ia_reservas: guarda o valor de cada reserva, para o acerto devolver só o que ela reservou e
  uma vez só. Sem dado de cliente; só o dono lê e grava, e a linha some com a execução.
- Teto de uma linha nova de orcamento_ia: o da linha mais recente do mesmo inquilino e uso, para um
  teto diferente não se perder na virada do mês; sem linha anterior, US$ 20, o padrão do código.
- Histórico (spec 057, seção 3): robo_svc_registrar_rodada, no lugar de robo_registrar_rodada
  (0058), que aceita qualquer robô e inquilino e segue só do dono.
- Só aditiva; a descida remove as três funções e a tabela. O gasto já somado em orcamento_ia e as
  rodadas gravadas ficam.
"""

from alembic import op
from app.db import exige_papel

revision = "0115"
down_revision = "0114"
branch_labels = None
depends_on = None

_TABELA = """
CREATE TABLE robo_ia_reservas (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES inquilinos (id),
    execucao_id uuid NOT NULL,
    mes date NOT NULL,
    uso text NOT NULL,
    valor numeric(12, 6) NOT NULL CHECK (valor >= 0),
    criada_em timestamptz NOT NULL DEFAULT now(),
    acertada_em timestamptz,
    FOREIGN KEY (tenant_id, execucao_id) REFERENCES robo_execucoes (tenant_id, id)
        ON DELETE CASCADE
);
CREATE INDEX robo_ia_reservas_execucao ON robo_ia_reservas (tenant_id, execucao_id);
ALTER TABLE robo_ia_reservas ENABLE ROW LEVEL SECURITY;
ALTER TABLE robo_ia_reservas FORCE ROW LEVEL SECURITY;
CREATE POLICY robo_ia_reservas_operador ON robo_ia_reservas TO crm_owner
    USING (true) WITH CHECK (true);
REVOKE ALL ON robo_ia_reservas FROM PUBLIC, crm_app, crm_auth, crm_publico, crm_robo;
"""

_OPCOES = "SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp"
_INVALIDO = "RAISE EXCEPTION 'parametro_invalido' USING ERRCODE = 'P0001'"


def _pode(uso: str) -> str:
    """Trava viva; no diagnóstico, também até 15 minutos depois do fim, como na 0113."""
    return f"""e.id = p_execucao
       AND ((e.situacao = 'rodando' AND e.trava_dono = p_dono
             AND e.trava_ate > clock_timestamp())
            OR ({uso} = 'diagnostico' AND e.situacao NOT IN ('pendente', 'rodando')
                AND e.concluido_em > clock_timestamp() - interval '15 minutes'))"""


# Devolve a reserva, ou NULL se não há saldo. O limite 'Infinity' também recusa NaN.
_RESERVAR = f"""
CREATE FUNCTION public.robo_svc_ia_reservar(
    p_execucao uuid, p_dono uuid, p_uso text, p_valor numeric)
RETURNS uuid
LANGUAGE plpgsql {_OPCOES} AS $$
DECLARE
    v_tenant uuid;
    v_mes date := date_trunc('month', now())::date;
    v_valor numeric := round(p_valor, 6);
    v_id uuid;
BEGIN
    IF (p_uso IN ('extracao', 'diagnostico') AND p_valor >= 0
        AND p_valor < 'Infinity'::numeric) IS NOT TRUE THEN
        {_INVALIDO};
    END IF;
    SELECT e.tenant_id INTO v_tenant FROM public.robo_execucoes e
     WHERE {_pode("p_uso")} FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    INSERT INTO public.orcamento_ia (tenant_id, mes, uso, teto)
    VALUES (v_tenant, v_mes, p_uso,
            coalesce((SELECT o.teto FROM public.orcamento_ia o
                       WHERE o.tenant_id = v_tenant AND o.uso = p_uso
                       ORDER BY o.mes DESC LIMIT 1), 20))
    ON CONFLICT DO NOTHING;
    UPDATE public.orcamento_ia o SET reservado = o.reservado + v_valor
     WHERE o.tenant_id = v_tenant AND o.mes = v_mes AND o.uso = p_uso
       AND o.reservado + v_valor <= o.teto;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    INSERT INTO public.robo_ia_reservas (tenant_id, execucao_id, mes, uso, valor)
    VALUES (v_tenant, p_execucao, v_mes, p_uso, v_valor) RETURNING id INTO v_id;
    RETURN v_id;
END $$
"""

_USO = """(SELECT r.uso FROM public.robo_ia_reservas r
                 WHERE r.id = p_reserva AND r.execucao_id = p_execucao)"""

# Sem o uso real (NULL), conta a reserva toda, como hoje
_ACERTAR = f"""
CREATE FUNCTION public.robo_svc_ia_acertar(
    p_execucao uuid, p_dono uuid, p_reserva uuid, p_real numeric)
RETURNS void
LANGUAGE plpgsql {_OPCOES} AS $$
DECLARE
    v_reserva record;
BEGIN
    IF p_real < 0 OR p_real >= 'Infinity'::numeric THEN
        {_INVALIDO};
    END IF;
    PERFORM 1 FROM public.robo_execucoes e
     WHERE {_pode(_USO)} FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
    END IF;
    UPDATE public.robo_ia_reservas r SET acertada_em = now()
     WHERE r.id = p_reserva AND r.execucao_id = p_execucao AND r.acertada_em IS NULL
    RETURNING r.tenant_id, r.mes, r.uso, r.valor INTO v_reserva;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sem_reserva' USING ERRCODE = 'P0001';
    END IF;
    UPDATE public.orcamento_ia o
       SET reservado = greatest(o.reservado - v_reserva.valor
                                + coalesce(p_real, v_reserva.valor), 0),
           liquidado = o.liquidado + coalesce(p_real, v_reserva.valor)
     WHERE o.tenant_id = v_reserva.tenant_id AND o.mes = v_reserva.mes AND o.uso = v_reserva.uso;
END $$
"""

# A rodada é gravada depois de concluir, ou com a trava perdida: por isso não exige trava viva, e
# sim que a trava ou o fim da execução seja recente. O início não serve: no preparo ele é o da
# primeira tentativa. Execução já nas mãos de outro dono é recusada. O texto livre chega mascarado
# pelo Python (historico._sem_dado_pessoal); aqui só o tamanho é limitado.
# A poda alcança só o mesmo robô e inquilino; a dos 30 dias dos demais é do expurgo diário.
_REGISTRAR_RODADA = f"""
CREATE FUNCTION public.robo_svc_registrar_rodada(
    p_id uuid, p_execucao uuid, p_dono uuid, p_tenant uuid, p_robo text, p_iniciada timestamptz,
    p_resultado text, p_resumo text, p_motivo text, p_detalhe jsonb, p_prints text[])
RETURNS TABLE (robo text, id uuid)
LANGUAGE plpgsql {_OPCOES} AS $$
DECLARE
    v_tenant uuid;
    v_robo text;
    v_pedido uuid;
    v_detalhe jsonb := coalesce(p_detalhe, '{{}}');
    v_prints text[] := coalesce(p_prints, '{{}}');
    v_iniciada timestamptz := least(greatest(p_iniciada, now() - interval '3 hours'), now());
BEGIN
    IF (p_id IS NOT NULL AND p_iniciada IS NOT NULL AND jsonb_typeof(v_detalhe) = 'object'
        AND octet_length(v_detalhe::text) <= 65536) IS NOT TRUE THEN
        {_INVALIDO};
    END IF;
    v_detalhe := v_detalhe - 'pedido_id';
    IF p_execucao IS NOT NULL THEN
        SELECT e.tenant_id, s.pedido_id,
               CASE s.seguradora WHEN 'bradesco' THEN 'bradesco_cadastro' ELSE s.seguradora END
          INTO v_tenant, v_pedido, v_robo
          FROM public.robo_execucoes e
          JOIN public.pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
         WHERE e.id = p_execucao AND e.iniciado_em IS NOT NULL
           AND (e.trava_dono IS NULL OR e.trava_dono = p_dono)
           AND coalesce(e.concluido_em, e.trava_ate) > clock_timestamp() - interval '1 hour';
        IF NOT FOUND THEN
            RAISE EXCEPTION 'lease_perdida' USING ERRCODE = 'P0001';
        END IF;
        IF (p_robo = v_robo AND p_tenant = v_tenant) IS NOT TRUE THEN
            {_INVALIDO};
        END IF;
        v_detalhe := v_detalhe || jsonb_build_object('pedido_id', v_pedido);
    ELSE
        IF (p_robo = 'canario' AND (p_tenant IS NULL OR EXISTS (
                SELECT 1 FROM public.robo_pedidos p
                 WHERE p.robo = 'canario' AND p.tenant_id = p_tenant
                   AND p.situacao IN ('concluido', 'erro')
                   AND p.concluido_em > clock_timestamp() - interval '15 minutes'))) IS NOT TRUE
        THEN
            {_INVALIDO};
        END IF;
        v_tenant := p_tenant;
        v_robo := 'canario';
        v_prints := '{{}}';
    END IF;
    INSERT INTO public.robo_rodadas (id, tenant_id, robo, iniciada_em, terminada_em, resultado,
                                     resumo, motivo, detalhe, prints)
    VALUES (p_id, v_tenant, v_robo, v_iniciada, now(), p_resultado, left(p_resumo, 300), p_motivo,
            v_detalhe, v_prints);
    INSERT INTO public.robo_rodadas_resumo AS t (robo, tenant_id, primeira_em, ultima_falha_em)
    VALUES (v_robo, v_tenant, v_iniciada, CASE WHEN p_resultado = 'erro' THEN now() END)
    ON CONFLICT ON CONSTRAINT robo_rodadas_resumo_chave DO UPDATE
    SET ultima_falha_em = coalesce(excluded.ultima_falha_em, t.ultima_falha_em);
    RETURN QUERY
    DELETE FROM public.robo_rodadas r
     WHERE r.robo = v_robo AND r.tenant_id IS NOT DISTINCT FROM v_tenant
       AND (r.terminada_em < now() - interval '30 days'
            OR r.id IN (SELECT x.id FROM public.robo_rodadas x
                         WHERE x.robo = v_robo AND x.tenant_id IS NOT DISTINCT FROM v_tenant
                         ORDER BY x.terminada_em DESC, x.id DESC OFFSET 3))
    RETURNING r.robo, r.id;
END $$
"""

FUNCOES = {
    "robo_svc_ia_reservar(uuid, uuid, text, numeric)": _RESERVAR,
    "robo_svc_ia_acertar(uuid, uuid, uuid, numeric)": _ACERTAR,
    "robo_svc_registrar_rodada(uuid, uuid, uuid, uuid, text, timestamptz, text, text, text, jsonb,"
    " text[])": _REGISTRAR_RODADA,
}


def upgrade() -> None:
    exige_papel(op.get_bind(), "crm_robo")
    op.execute(_TABELA)
    for assinatura, sql in FUNCOES.items():
        op.execute(sql)
        op.execute(
            f"REVOKE ALL ON FUNCTION public.{assinatura}"
            " FROM PUBLIC, crm_app, crm_auth, crm_publico"
        )
        op.execute(f"GRANT EXECUTE ON FUNCTION public.{assinatura} TO crm_robo")


def downgrade() -> None:
    for assinatura in FUNCOES:
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute("DROP TABLE robo_ia_reservas")
