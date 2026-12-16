"""Spec 036 / #352: registro Zurich e bloqueio do envio não homologado.

Não ativa envio_real_ativo, disparo_automatico nem o serviço. Sem o serviço batendo, o disparo
Zurich é recusado (robo_parado).
A descida recusa remover o robô se houver execuções ou telemetria dele.
"""

from pathlib import Path

from sqlalchemy import text

from alembic import op, util

revision = "0062"
down_revision = "0061c"
branch_labels = None
depends_on = None

_m55 = util.load_python_file(str(Path(__file__).parent), "0055_robo_bradesco_cadastro.py")

SQL = r"""
-- Executar dentro de migração transacional do CRM, pelo dono das funções.
-- Base: CRM 8c628cf5608a7afd6b4f22e2585348c71b4ea441 (revisão 0061).
-- Registra apenas a PREPARAÇÃO. Não altera envio_real_ativo nem disparo_automatico.

DO $guard$
DECLARE corpo text;
BEGIN
    SELECT regexp_replace(prosrc, '\s+', '', 'g') INTO corpo
      FROM pg_proc WHERE oid=to_regprocedure('public.seguradora_tem_robo(text)');
    IF corpo IS NULL OR corpo NOT IN (
        'SELECTp_seguradoraIN(''excelsior'',''mapfre'',''suhai'',''bradesco'')',
        'SELECTp_seguradoraIN(''excelsior'',''mapfre'',''suhai'',''bradesco'',''zurich'')'
    ) THEN
        RAISE EXCEPTION 'contrato seguradora_tem_robo mudou; revisar integracao Zurich';
    END IF;
END
$guard$;

CREATE OR REPLACE FUNCTION public.seguradora_tem_robo(p_seguradora text)
RETURNS boolean LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $function$
    SELECT p_seguradora IN ('excelsior', 'mapfre', 'suhai', 'bradesco', 'zurich')
$function$;
REVOKE ALL ON FUNCTION public.seguradora_tem_robo(text) FROM PUBLIC;

-- Mesmo que um operador tente confirmar a prévia documental, ela ainda não é
-- uma homologação do preenchimento real. Nenhum finalizar Zurich entra na fila.
CREATE OR REPLACE FUNCTION public.zurich_bloquear_finalizacao_pendente()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public,pg_temp AS $function$
BEGIN
    IF NEW.etapa='finalizar' AND EXISTS (
        SELECT 1 FROM public.pedido_seguradoras
         WHERE tenant_id=NEW.tenant_id AND id=NEW.par_id AND seguradora='zurich'
    ) THEN
        RAISE EXCEPTION 'homologacao_zurich_pendente' USING ERRCODE='P0001';
    END IF;
    RETURN NEW;
END
$function$;
REVOKE ALL ON FUNCTION public.zurich_bloquear_finalizacao_pendente() FROM PUBLIC;
DROP TRIGGER IF EXISTS zurich_bloquear_finalizacao ON public.robo_execucoes;
CREATE TRIGGER zurich_bloquear_finalizacao
BEFORE INSERT OR UPDATE ON public.robo_execucoes
FOR EACH ROW EXECUTE FUNCTION public.zurich_bloquear_finalizacao_pendente();

-- O serviço Zurich é opcional e nasce desligado: sem batimento nos últimos 5 minutos (o mesmo
-- limite do painel), o preparo é recusado em vez de ficar pendente sem prazo. Só Zurich.
CREATE OR REPLACE FUNCTION public.zurich_exigir_servico_no_ar()
RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public,pg_temp AS $function$
BEGIN
    IF NEW.etapa='preparar' AND EXISTS (
        SELECT 1 FROM public.pedido_seguradoras
         WHERE tenant_id=NEW.tenant_id AND id=NEW.par_id AND seguradora='zurich'
    ) AND NOT EXISTS (
        SELECT 1 FROM public.robo_batimentos
         WHERE robo='zurich' AND etapa='ciclo' AND ultimo_em > now() - interval '5 minutes'
    ) THEN
        RAISE EXCEPTION 'robo_parado' USING ERRCODE='P0001';
    END IF;
    RETURN NEW;
END
$function$;
REVOKE ALL ON FUNCTION public.zurich_exigir_servico_no_ar() FROM PUBLIC;
DROP TRIGGER IF EXISTS zurich_exigir_servico ON public.robo_execucoes;
CREATE TRIGGER zurich_exigir_servico
BEFORE INSERT ON public.robo_execucoes
FOR EACH ROW EXECUTE FUNCTION public.zurich_exigir_servico_no_ar();

-- Preserva as regras atuais e acrescenta Zurich aos identificadores operacionais.
DO $constraints$
DECLARE tabela text; nome text; definicao text; expressao text;
BEGIN
    FOREACH tabela IN ARRAY ARRAY['robo_batimentos','robo_avisos','robo_rodadas'] LOOP
        nome := tabela || '_robo_check';
        SELECT pg_get_constraintdef(oid) INTO definicao
          FROM pg_constraint
         WHERE conrelid=to_regclass('public.' || tabela) AND conname=nome;
        IF definicao IS NULL OR position('zurich' in definicao)>0 THEN
            CONTINUE;
        END IF;
        IF left(definicao,7)<>'CHECK (' THEN
            RAISE EXCEPTION 'constraint operacional inesperada: %', nome;
        END IF;
        expressao := substring(definicao FROM 8 FOR length(definicao)-8);
        EXECUTE format(
            'ALTER TABLE public.%I DROP CONSTRAINT %I, ADD CONSTRAINT %I CHECK ((%s) OR robo=%L)',
            tabela,nome,nome,expressao,'zurich'
        );
    END LOOP;
END
$constraints$;
"""


def upgrade() -> None:
    op.execute(SQL)


def downgrade() -> None:
    conn = op.get_bind()
    com_dados = conn.execute(
        text("""
        SELECT EXISTS (SELECT FROM robo_execucoes e
          JOIN pedido_seguradoras s ON (s.tenant_id,s.id)=(e.tenant_id,e.par_id)
          WHERE s.seguradora='zurich')
        OR EXISTS (SELECT FROM robo_batimentos WHERE robo='zurich')
        OR EXISTS (SELECT FROM robo_avisos WHERE robo='zurich')
        OR EXISTS (SELECT FROM robo_rodadas WHERE robo='zurich')
        OR EXISTS (SELECT FROM robo_rodadas_resumo WHERE robo='zurich')
    """)
    ).scalar_one()
    if com_dados:
        raise RuntimeError("há dados do robô Zurich; preserve-os antes de descer a migração")
    op.execute("DROP TRIGGER zurich_bloquear_finalizacao ON robo_execucoes")
    op.execute("DROP FUNCTION zurich_bloquear_finalizacao_pendente()")
    op.execute("DROP TRIGGER zurich_exigir_servico ON robo_execucoes")
    op.execute("DROP FUNCTION zurich_exigir_servico_no_ar()")
    op.execute(_m55.TEM_ROBO)
    for tabela in ("robo_batimentos", "robo_avisos"):
        op.execute(_m55._check_robos(tabela, _m55.ROBOS))
    op.execute("""
        ALTER TABLE robo_rodadas DROP CONSTRAINT robo_rodadas_robo_check,
        ADD CONSTRAINT robo_rodadas_robo_check CHECK (robo IN
          ('excelsior','mapfre','suhai','bradesco_cadastro','bradesco','canario','backup'))
    """)
