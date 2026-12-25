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
- Histórico (spec 057, seção 3): o crm_robo passa a executar robo_registrar_rodada (0058).
- Só aditiva; a descida remove as duas funções, o EXECUTE do histórico e a
  tabela. O gasto já somado em orcamento_ia fica.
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

FUNCOES = {
    "robo_svc_ia_reservar(uuid, uuid, text, numeric)": _RESERVAR,
    "robo_svc_ia_acertar(uuid, uuid, uuid, numeric)": _ACERTAR,
}
_RODADA = "robo_registrar_rodada(uuid,uuid,text,timestamptz,text,text,text,jsonb,text[])"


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
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{_RODADA} TO crm_robo")


def downgrade() -> None:
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.{_RODADA} FROM crm_robo")
    for assinatura in FUNCOES:
        op.execute(f"DROP FUNCTION public.{assinatura}")
    op.execute("DROP TABLE robo_ia_reservas")
