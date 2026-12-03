"""Carrega a base fictícia de demonstração em um tenant local dedicado."""

import argparse
import json
import os
import re
import sys
from datetime import date, datetime
from pathlib import Path
from typing import Any, cast
from uuid import UUID, uuid5

from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.auth.seguranca import gerar_hash_senha, verificar_senha  # noqa: E402
from app.corretores.schemas import so_digitos  # noqa: E402
from app.db import sqlalchemy_url  # noqa: E402

FONTE = Path(__file__).resolve().parents[2] / "prototipos/base-corretores/dados.exemplo.js"
TENANT = UUID("c12de000-0000-4000-8000-000000000012")


def usuario(conn: Connection, papel: str, senha: str) -> UUID:
    email = f"{papel}.demo@exemplo.test"
    atual = conn.execute(
        text("SELECT id, tenant_id, papel, senha_hash FROM usuarios WHERE email = :email"),
        {"email": email},
    ).one_or_none()
    if atual is None:
        novo_id = conn.execute(
            text("""
                INSERT INTO usuarios (tenant_id, email, nome, papel, senha_hash)
                VALUES (:tenant, :email, :nome, CAST(:papel AS papel_usuario), :hash)
                RETURNING id
            """),
            dict(
                tenant=TENANT,
                email=email,
                nome=f"{papel.title()} Demo",
                papel=papel,
                hash=gerar_hash_senha(senha),
            ),
        ).scalar_one()
        return cast(UUID, novo_id)
    if atual.tenant_id != TENANT or atual.papel != papel:
        raise ValueError("Usuário de demo em conflito.")
    if not verificar_senha(atual.senha_hash, senha):
        conn.execute(
            text("""
                UPDATE usuarios SET senha_hash = :hash, credencial_versao = credencial_versao + 1
                WHERE tenant_id = :tenant AND id = :id
            """),
            dict(hash=gerar_hash_senha(senha), tenant=TENANT, id=atual.id),
        )
    return cast(UUID, atual.id)


def cnpj_demo(valor: str) -> str:
    # A fonte fictícia preserva a base de cada CNPJ, mas usa dígitos ilustrativos.
    base = so_digitos(valor)[:12]
    for pesos in (
        (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2),
        (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2),
    ):
        resto = sum(int(digito) * peso for digito, peso in zip(base, pesos, strict=True)) % 11
        base += str(0 if resto < 2 else 11 - resto)
    return base


def corretor(
    conn: Connection, c: dict[str, Any], comercial: UUID, gestor: UUID, consultada: datetime
) -> None:
    ultima = date.fromisoformat(c["ultimaVisita"]) if c["ultimaVisita"] else None
    proxima = date.fromisoformat(c["proximaVisita"]) if c["proximaVisita"] else None
    cid = uuid5(TENANT, c["id"])
    conn.execute(
        text("""
            INSERT INTO corretores (
                id, tenant_id, tipo, nome, nome_fantasia, documento, susep, cidade, bairro, uf,
                etapa, responsavel_id, origem, situacao_receita, receita_consultada_em,
                susep_situacao, susep_consultada_em, ultima_visita, intervalo_visita_dias
            ) VALUES (
                :id, :tenant, 'pj', :nome, :fantasia, :documento, :susep, :cidade, :bairro, :uf,
                CAST(:etapa AS etapa_corretor), :responsavel, 'planilha', :receita, :consulta,
                :situacao, :consulta, :ultima, :intervalo
            ) ON CONFLICT (id) DO NOTHING
        """),
        dict(
            id=cid,
            tenant=TENANT,
            nome=c["nome"],
            fantasia=c["nomeFantasia"] or None,
            documento=cnpj_demo(c["cnpj"]),
            susep=c["susep"] or None,
            cidade=c["cidade"],
            bairro=c["bairro"],
            uf=c["uf"] or None,
            etapa=c["etapa"],
            responsavel=comercial,
            receita=c["situacaoReceita"],
            consulta=consultada,
            situacao=c["susepSituacao"],
            ultima=ultima,
            intervalo=(proxima - ultima).days if ultima and proxima and proxima > ultima else None,
        ),
    )
    for seguradora, v in c["vinculos"].items():
        conn.execute(
            text("""
                INSERT INTO vinculos_seguradora (
                    tenant_id, corretor_id, seguradora, status_planilha, status_verificado,
                    fonte, codigo_na_seguradora, verificado_em
                ) VALUES (
                    :tenant, :id, :seg, CAST(:planilha AS status_vinculo),
                    CAST(:verificado AS status_vinculo), CAST(:fonte AS fonte_vinculo),
                    :codigo, CAST(:data AS timestamptz)
                ) ON CONFLICT (tenant_id, corretor_id, seguradora) DO NOTHING
            """),
            dict(
                tenant=TENANT,
                id=cid,
                seg=seguradora,
                planilha=v["planilha"],
                verificado=v["verificado"],
                fonte=v["fonte"],
                codigo=v["codigo"],
                data=v["verificadoEm"],
            ),
        )
    for indice, contato in enumerate(c["contatos"]):
        conn.execute(
            text("""
                INSERT INTO contatos_corretor (
                    id, tenant_id, corretor_id, nome, telefone, email, principal
                ) VALUES (:id, :tenant, :cid, :nome, :telefone, :email, :principal)
                ON CONFLICT (id) DO NOTHING
            """),
            dict(
                id=uuid5(cid, f"contato:{indice}"),
                tenant=TENANT,
                cid=cid,
                nome=contato.get("nome") or None,
                telefone=contato.get("telefone") or None,
                email=contato.get("email") or None,
                principal=indice == 0,
            ),
        )
    for interacao in c["interacoes"]:
        conn.execute(
            text("""
                INSERT INTO interacoes_corretor (tenant_id, corretor_id, autor_id, tipo, em, resumo)
                SELECT :tenant, :cid, :gestor, 'outro', CAST(:em AS timestamptz), :resumo
                WHERE NOT EXISTS (
                    SELECT 1 FROM interacoes_corretor
                    WHERE tenant_id = :tenant AND corretor_id = :cid
                      AND em = CAST(:em AS timestamptz) AND resumo = :resumo
                )
            """),
            dict(
                tenant=TENANT, cid=cid, gestor=gestor, em=interacao["em"], resumo=interacao["texto"]
            ),
        )


def item_revisao(conn: Connection, item: dict[str, Any], corretores: dict[str, Any]) -> None:
    referencia = item["corretorId"]
    c = corretores[referencia] if referencia else {}
    cid = uuid5(TENANT, referencia) if referencia else None
    tipo = item["tipo"]
    resumo = item["resumo"]
    seg = item["seguradora"]
    payload = {
        "demo_id": str(item["id"]),
        "motivo": item["motivo"],
        "resumo": resumo,
        "pre_aprovar": item["preAprovar"],
        "candidatos": [
            {"corretor_id": str(uuid5(TENANT, x["corretorId"])), "score": x["score"]}
            for x in item["candidatos"]
        ],
    }
    if seg:
        payload["seguradora"] = seg
    if tipo == "match_nome":
        codigo, nome = resumo.removeprefix("Código ").split(" — ", 1)
        payload["codigo"] = codigo
        conn.execute(
            text("""
                INSERT INTO aliases_seguradora (tenant_id, seguradora, codigo, nome_na_seguradora)
                VALUES (:tenant, :seg, :codigo, :nome)
                ON CONFLICT (tenant_id, seguradora, codigo) DO NOTHING
            """),
            dict(tenant=TENANT, seg=seg.lower(), codigo=codigo, nome=nome),
        )
    elif tipo == "divergencia_status":
        vinculo = c["vinculos"].get(seg.lower())
        if vinculo and vinculo["verificado"]:
            payload.update(status_verificado=vinculo["verificado"], codigo=vinculo["codigo"])
        else:
            # O resumo da fila pode representar uma observação ausente na grade do protótipo.
            status = resumo.rsplit("verificado = ", 1)[-1].lower().replace(" ", "_")
            payload["status_verificado"] = status
    elif tipo == "inativar_receita":
        payload["situacao"] = resumo.rsplit(" consta como ", 1)[-1].removesuffix(" na Receita")
    elif tipo == "contato_sem_corretor":
        contato, telefone = resumo.removeprefix("Contato: ").split(" (", 1)
        payload.update(contato=contato, telefone="(" + telefone.split(" — ", 1)[0])
    elif tipo == "divergencia_susep" and "× oficial " in resumo:
        oficial = re.search(r"× oficial (\d+)", resumo)
        if oficial:
            payload.update(motivo="numero", planilha=c["susep"], oficial=oficial[1])
    elif tipo == "divergencia_receita":
        payload["campos"] = {
            "cidade": {"planilha": c["cidade"], "receita": "Vitória"},
            "bairro": {"planilha": c["bairro"], "receita": "Enseada do Suá"},
        }
    conn.execute(
        text("""
            INSERT INTO fila_revisao (tenant_id, tipo, corretor_id, payload)
            SELECT :tenant, CAST(:tipo AS tipo_revisao), :cid, CAST(:payload AS jsonb)
            WHERE NOT EXISTS (
                SELECT 1 FROM fila_revisao
                WHERE tenant_id = :tenant AND payload->>'demo_id' = :demo_id
            )
        """),
        dict(
            tenant=TENANT,
            tipo=tipo,
            cid=cid,
            payload=json.dumps(payload),
            demo_id=payload["demo_id"],
        ),
    )


def carregar(conn: Connection, dados: dict[str, Any], senha: str) -> dict[str, int]:
    if conn.scalar(text("SELECT current_user")) != "crm_owner":
        raise ValueError("A carga exige crm_owner.")
    conn.execute(
        text("INSERT INTO inquilinos (id, nome) VALUES (:id, :nome) ON CONFLICT (id) DO NOTHING"),
        {"id": TENANT, "nome": "Demo Base de Corretores"},
    )
    nome = conn.scalar(
        text("SELECT nome FROM inquilinos WHERE id = :id FOR UPDATE"), {"id": TENANT}
    )
    if nome != "Demo Base de Corretores":
        raise ValueError("Tenant de demo em conflito.")
    gestor = usuario(conn, "gestor", senha)
    comercial = usuario(conn, "comercial", senha)
    consultada = datetime.fromisoformat(dados["geradoEm"])
    corretores = {c["id"]: c for c in dados["corretores"]}
    for c in corretores.values():
        corretor(conn, c, comercial, gestor, consultada)
    for item in dados["fila"]:
        item_revisao(conn, item, corretores)
    tabelas = ("corretores", "vinculos_seguradora", "contatos_corretor", "fila_revisao", "usuarios")
    return {
        tabela: conn.execute(
            text(f"SELECT count(*) FROM {tabela} WHERE tenant_id = :tenant"), {"tenant": TENANT}
        ).scalar_one()
        for tabela in tabelas
    }


def main() -> None:
    if os.environ.get("APP_ENV") == "production":
        raise SystemExit("A carga de demonstração é proibida em produção (APP_ENV=production).")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--senha", required=True)
    args = parser.parse_args()

    dados = json.loads(
        FONTE.read_text(encoding="utf-8").split("window.DADOS = ", 1)[1].strip().removesuffix(";")
    )
    if dados.get("_exemplo") is not True:
        raise SystemExit("A carga exige o arquivo fictício de exemplo.")
    url = os.environ.get("MIGRATION_DATABASE_URL")
    if not url:
        raise SystemExit("Defina MIGRATION_DATABASE_URL.")
    try:
        with create_engine(sqlalchemy_url(url), hide_parameters=True).begin() as conn:
            contagens = carregar(conn, dados, args.senha)
    except (SQLAlchemyError, ValueError) as erro:
        raise SystemExit(f"Falha na carga de demonstração ({type(erro).__name__}).") from None
    print(json.dumps(contagens))


if __name__ == "__main__":
    main()
