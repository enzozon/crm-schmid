"""Endereço da Receita na corretora, para a posição no mapa (spec 049)

Revision ID: 0122
Revises: 0121
Create Date: 2026-12-26

- logradouro_receita, numero_receita e cep_receita em corretores: só CNPJ e só o operador grava
  (crm_owner). O app lê pela RLS da corretora, como as outras colunas *_receita.
- O gatilho esvazia as três quando a corretora vira CPF, troca de documento ou é anonimizada, na
  mesma transação e por qualquer caminho.
- Mudou uma das três: a posição no mapa sai, como já acontece com o endereço do cadastro.
- A descida apaga as três colunas: a conferência semanal da Receita as preenche de novo.
"""

from alembic import op

revision = "0122"
down_revision = "0121"
branch_labels = None
depends_on = None

NOVAS = ("logradouro_receita", "numero_receita", "cep_receita")
# cópia da 0097
ENDERECO = (
    "tipo",
    "cep",
    "logradouro",
    "numero",
    "bairro",
    "cidade",
    "uf",
    "bairro_receita",
    "municipio_receita",
    "uf_receita",
    "anonimizado_em",
)


def gatilho(colunas: tuple[str, ...], tambem: tuple[str, ...] = ()) -> str:
    """`tambem`: dispara, mas não compara. Coluna trocada por gatilho BEFORE não conta no OF."""
    return f"""
DROP TRIGGER corretores_apagar_localizacao ON corretores;
CREATE TRIGGER corretores_apagar_localizacao
    AFTER UPDATE OF {", ".join(colunas + tambem)} ON corretores FOR EACH ROW
    WHEN (({", ".join(f"OLD.{c}" for c in colunas)})
          IS DISTINCT FROM ({", ".join(f"NEW.{c}" for c in colunas)}))
    EXECUTE FUNCTION corretores_apagar_localizacao();
"""


DDL = f"""
ALTER TABLE corretores
    ADD COLUMN logradouro_receita text,
    ADD COLUMN numero_receita text,
    ADD COLUMN cep_receita text CHECK (cep_receita ~ '^[0-9]{{8}}$');

CREATE FUNCTION public.corretores_endereco_receita() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF NEW.tipo = 'pf' OR NEW.anonimizado_em IS NOT NULL
       OR (TG_OP = 'UPDATE' AND NEW.documento IS DISTINCT FROM OLD.documento) THEN
        NEW.logradouro_receita := NULL;
        NEW.numero_receita := NULL;
        NEW.cep_receita := NULL;
    END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION public.corretores_endereco_receita()
    FROM PUBLIC, crm_app, crm_auth, crm_publico;
CREATE TRIGGER corretores_endereco_receita BEFORE INSERT OR UPDATE ON corretores
    FOR EACH ROW EXECUTE FUNCTION corretores_endereco_receita();
{gatilho(ENDERECO + NOVAS, ("documento",))}
"""


def upgrade() -> None:
    op.get_bind().exec_driver_sql(DDL)


def downgrade() -> None:
    op.execute(f"""
    {gatilho(ENDERECO)}
    DROP TRIGGER corretores_endereco_receita ON corretores;
    DROP FUNCTION public.corretores_endereco_receita();
    ALTER TABLE corretores DROP COLUMN logradouro_receita, DROP COLUMN numero_receita,
        DROP COLUMN cep_receita;
    """)
