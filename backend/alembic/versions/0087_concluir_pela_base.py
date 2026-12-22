"""marcar cadastrado/filial na Base de Corretores conclui o pedido aberto (#438, spec 033)

Revision ID: 0087
Revises: 0086
Create Date: 2026-12-22

- cadastro_par_com_robo: o critério de "robô em andamento", comum à CLI conciliar-base e à tela.
- cadastro_concluir_pela_base(): SECURITY DEFINER, sem argumentos. Só vale para vínculo que o
  próprio usuário gravou nesta transação (verificado_por e verificado_em = now()): a permissão é
  a de quem gravou a situação, e não dá para concluir pedido de outra forma.
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0087"
down_revision: str | None = "0086"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FUNCOES = """
CREATE FUNCTION public.cadastro_par_com_robo(p_tenant uuid, p_par uuid) RETURNS boolean
LANGUAGE sql STABLE SET search_path = pg_catalog, public, pg_temp AS $$
    -- mesmo critério de robo_confirmar_envio: inclui clique de envio sem reconciliação
    SELECT EXISTS (SELECT 1 FROM public.robo_execucoes e
                    WHERE e.tenant_id = p_tenant AND e.par_id = p_par
                      AND (e.situacao IN ('pendente', 'rodando')
                           OR (e.intencao_clique_em IS NOT NULL AND e.reconciliada_em IS NULL
                               AND e.situacao <> 'enviado')))
        OR EXISTS (SELECT 1 FROM public.metlife_acoes a
                    WHERE a.tenant_id = p_tenant AND a.par_id = p_par
                      AND a.situacao IN ('pendente', 'rodando'))
$$;

CREATE FUNCTION public.cadastro_concluir_pela_base()
RETURNS TABLE (pedidos_concluidos integer, pedidos_com_robo integer)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    v_tenant uuid := public.app_current_tenant();
    v_usuario uuid := public.app_current_usuario();
    v_cnpjs text[];
    r record;
BEGIN
    pedidos_concluidos := 0;
    pedidos_com_robo := 0;
    SELECT array_agg(DISTINCT c.documento ORDER BY c.documento) INTO v_cnpjs
      FROM public.vinculos_seguradora v
      JOIN public.corretores c ON c.tenant_id = v.tenant_id AND c.id = v.corretor_id
     WHERE v.tenant_id = v_tenant AND v.verificado_por = v_usuario AND v.verificado_em = now()
       AND v.status_verificado IN ('cadastrado', 'filial') AND c.anonimizado_em IS NULL;
    -- mesma ordem de travas da conciliação: CNPJ, pedidos, pares. Quem chama já pegou a do CNPJ
    -- antes de gravar o vínculo (consultas.travar_*), na ordem de cadastro_mudar_status; aqui ela
    -- só é repetida
    PERFORM pg_advisory_xact_lock(
               hashtextextended(format('cadastro:%s:%s', v_tenant, x), 0))
       FROM unnest(v_cnpjs) x;
    PERFORM 1 FROM public.pedidos_cadastro p
      WHERE p.tenant_id = v_tenant AND p.cnpj = ANY (v_cnpjs) ORDER BY p.id FOR UPDATE;
    PERFORM 1 FROM public.pedido_seguradoras s
      WHERE s.tenant_id = v_tenant AND s.cnpj = ANY (v_cnpjs)
        AND s.status IN ('solicitado', 'pendente', 'em_analise', 'pronto_para_envio')
      ORDER BY s.id FOR UPDATE;
    FOR r IN
        SELECT s.id, s.pedido_id, s.seguradora, s.status, c.id AS corretor_id,
               v.status_verificado AS situacao
          FROM public.vinculos_seguradora v
          JOIN public.corretores c ON c.tenant_id = v.tenant_id AND c.id = v.corretor_id
          JOIN public.pedidos_cadastro p ON p.tenant_id = v.tenant_id AND p.cnpj = c.documento
          JOIN public.pedido_seguradoras s
            ON s.tenant_id = p.tenant_id AND s.pedido_id = p.id AND s.seguradora = v.seguradora
         WHERE v.tenant_id = v_tenant AND v.verificado_por = v_usuario AND v.verificado_em = now()
           AND v.status_verificado IN ('cadastrado', 'filial') AND c.anonimizado_em IS NULL
           AND s.status IN ('solicitado', 'pendente', 'em_analise', 'pronto_para_envio')
           -- spec 044: o comercial não sabe que o pedido da equipe existe (RLS da 0074)
           AND (p.origem <> 'equipe' OR public.app_current_papel() <> 'comercial')
         ORDER BY s.id
    LOOP
        IF public.cadastro_par_com_robo(v_tenant, r.id) THEN
            pedidos_com_robo := pedidos_com_robo + 1;
            CONTINUE;
        END IF;
        UPDATE public.pedido_seguradoras
           SET status = 'concluido', motivo_recusa = NULL, motivo_recusa_texto = NULL,
               atualizado_em = clock_timestamp()
         WHERE tenant_id = v_tenant AND id = r.id;
        INSERT INTO public.pedido_historico
            (tenant_id, par_id, de, para, usuario_id, origem, observacao)
        VALUES (v_tenant, r.id, r.status, 'concluido', v_usuario, 'interno',
                'conciliar_base:' || r.situacao::text);
        INSERT INTO public.auditoria_cadastro
            (tenant_id, usuario_id, acao, pedido_id, par_id, seguradora)
        VALUES (v_tenant, v_usuario, 'conciliar_base', r.pedido_id, r.id, r.seguradora);
        -- só liga o pedido ao corretor, sem a promoção (spec 033, regra 5)
        UPDATE public.pedidos_cadastro SET corretor_id = r.corretor_id
         WHERE tenant_id = v_tenant AND id = r.pedido_id;
        pedidos_concluidos := pedidos_concluidos + 1;
    END LOOP;
    RETURN NEXT;
END;
$$;

REVOKE ALL ON FUNCTION public.cadastro_par_com_robo(uuid, uuid) FROM PUBLIC;
REVOKE ALL ON FUNCTION public.cadastro_concluir_pela_base() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.cadastro_concluir_pela_base() TO crm_app;
"""


def upgrade() -> None:
    op.execute(FUNCOES)


def downgrade() -> None:
    op.execute("DROP FUNCTION public.cadastro_concluir_pela_base()")
    op.execute("DROP FUNCTION public.cadastro_par_com_robo(uuid, uuid)")
