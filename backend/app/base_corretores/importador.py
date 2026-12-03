"""Carga idempotente da planilha em corretores (spec 011, regras de negócio 1–7).

Roda como crm_owner na transação do chamador (uma só: erro inesperado desfaz tudo), com
app.tenant fixado. Nada entra como fato sem prova: documento ausente/inválido, duplicado, campo
editado no sistema, status desconhecido, contato sem corretor e corretora que sumiu viram itens
de fila_revisao. Campo só é sobrescrito se o valor atual tem o hash que a planilha gravou
(procedencia_campos).

Identidade do relatório: inseridos + atualizados + inalterados + rejeitadas == total_linhas.
em_revisao conta itens por tipo (podem ser de linhas inseridas e de contatos, não só rejeitadas).
"""

import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from typing import Any
from uuid import UUID

from sqlalchemy import Connection, text

from app.base_corretores.normalizacao import Documento, normalizar_nome, separar_grupo
from app.base_corretores.observacoes import quebrar_observacoes
from app.base_corretores.planilha import CODIGOS, SEGURADORAS, LinhaPlanilha, mapear_status

CADASTRO = {"cadastrado", "filial", "produtor"}
CAMPOS = (
    "nome", "grupo_economico", "cidade", "bairro", "susep", "multicalculo", "ultima_visita",
    "intervalo_visita_dias",
)  # fmt: skip
PREFIXO_INFERIDO = "[ano inferido] "
# Q26: hash do valor da planilha que a Receita substituiu, numa linha à parte de
# procedencia_campos (campo + sufixo); a carga só diverge se a planilha mudar depois disso
FONTE_SUBSTITUIDA = "planilha_substituida"
SUFIXO_SUBSTITUIDA = ":" + FONTE_SUBSTITUIDA
MAX_RESUMO = 2000
SEM_LOGIN = "!sem-login"  # não é hash argon2: verificar_senha sempre recusa


@dataclass
class RelatorioCarga:
    inseridos: int = 0
    atualizados: int = 0
    inalterados: int = 0
    em_revisao: Counter[str] = field(default_factory=Counter)
    total_linhas: int = 0
    rejeitadas: int = 0  # linhas que foram só para a revisão (não entraram em corretores)


def _hash(valor: Any) -> str:
    return hashlib.sha256(json.dumps(valor, default=str).encode()).hexdigest()


def _valores(linha: LinhaPlanilha) -> dict[str, Any]:
    """Valores da linha para o revisor, sem o número da linha (só no topo do payload, fora da
    chave de dedup: a mesma linha deslocada não reabre item)."""
    valores = asdict(linha)
    del valores["documento"], valores["linha"]
    return valores


def _chave(valores: dict[str, Any]) -> str:
    """Mesma forma do payload gravado (datas como texto), para comparar com o banco."""
    return json.dumps(json.loads(json.dumps(valores, default=str)), sort_keys=True)


def inserir_revisao(
    conn: Connection, tenant: UUID, tipo: str, corretor: UUID | None, payload: dict[str, Any]
) -> bool:
    """Idempotente: não repete item igual (ignorando o número da linha), mesmo resolvido;
    devolve True só se o item é novo. A chave é o índice único fila_revisao_chave (0008a):
    tenant, tipo, corretor e payload sem linha/decisao_lote (marca de lote da Q26)."""
    return bool(
        conn.execute(
            text(
                "INSERT INTO fila_revisao (tenant_id, tipo, corretor_id, payload)"
                " VALUES (:t, CAST(:tipo AS tipo_revisao), CAST(:c AS uuid), CAST(:p AS jsonb))"
                " ON CONFLICT DO NOTHING"
            ),
            {
                "t": tenant,
                "tipo": tipo,
                "c": corretor,
                "p": json.dumps(payload, default=str, ensure_ascii=False),
            },
        ).rowcount
    )


class _Carga:
    def __init__(self, conn: Connection, tenant: UUID, data_carga: date) -> None:
        self.conn, self.tenant, self.data_carga = conn, tenant, data_carga
        self.rel = RelatorioCarga()
        conn.execute(text("SELECT set_config('app.tenant', :s, true)"), {"s": str(tenant)})
        self.a_distribuir = self._usuario("a-distribuir", "A distribuir", "comercial", True)
        self.importacao = self._usuario(
            "importacao-planilha", "Importação planilha", "administrativo", False
        )

    def sql(self, sql: str, **params: Any) -> Any:
        return self.conn.execute(text(sql), {"t": self.tenant, **params})

    def _usuario(self, prefixo: str, nome: str, papel: str, ativo: bool) -> UUID:
        """Usuário de sistema sem login: o comercial ativo tem hash inutilizável (o trigger de
        corretores exige responsável não pendente); o autor das interações fica inativo."""
        email = f"{prefixo}+{self.tenant}@sistema.invalid"  # e-mail é único entre inquilinos
        self.sql(
            "INSERT INTO usuarios (tenant_id, email, nome, papel, senha_hash, ativo, sistema)"
            " VALUES (:t, :e, :n, CAST(:p AS papel_usuario), :h, :a, true)"
            " ON CONFLICT (email) DO NOTHING",
            e=email,
            n=nome,
            p=papel,
            h=SEM_LOGIN if ativo else None,
            a=ativo,
        )
        usuario: UUID = self.sql(
            "SELECT id FROM usuarios WHERE tenant_id = :t AND email = :e", e=email
        ).scalar_one()
        return usuario

    def revisar(self, tipo: str, corretor: UUID | None, payload: dict[str, Any]) -> None:
        """em_revisao conta só os itens novos (ver inserir_revisao)."""
        if inserir_revisao(self.conn, self.tenant, tipo, corretor, payload):
            self.rel.em_revisao[tipo] += 1

    def procedencia(self, corretor: UUID, campo: str, valor: Any) -> None:
        self.sql(
            "INSERT INTO procedencia_campos (tenant_id, corretor_id, campo, valor_hash, fonte)"
            " VALUES (:t, :c, :campo, :h, 'planilha')"
            " ON CONFLICT (tenant_id, corretor_id, campo)"
            " DO UPDATE SET valor_hash = EXCLUDED.valor_hash, fonte = EXCLUDED.fonte,"
            " gravado_em = now()",
            c=corretor,
            campo=campo,
            h=_hash(valor),
        )

    def contato(self, corretor: UUID, nome: str | None, telefone: str | None) -> bool:
        return bool(
            self.sql(
                "INSERT INTO contatos_corretor (tenant_id, corretor_id, nome, telefone)"
                " SELECT :t, :c, CAST(:n AS text), CAST(:f AS text)"
                " WHERE NOT EXISTS (SELECT 1 FROM contatos_corretor k WHERE k.tenant_id = :t"
                " AND k.corretor_id = :c AND k.nome IS NOT DISTINCT FROM CAST(:n AS text)"
                " AND k.telefone IS NOT DISTINCT FROM CAST(:f AS text))",
                c=corretor,
                n=nome,
                f=telefone,
            ).rowcount
        )

    def anonimizado(self, documento: str) -> UUID | None:
        """Corretor apagado por retenção (LGPD) com este documento e sem cadastro novo."""
        apagado: UUID | None = self.sql(
            "SELECT id FROM corretores WHERE tenant_id = :t AND documento_hash = :h"
            " AND NOT EXISTS (SELECT 1 FROM corretores c WHERE c.tenant_id = :t"
            " AND c.documento = :d) LIMIT 1",
            h=hashlib.sha256(documento.encode()).hexdigest(),
            d=documento,
        ).scalar()
        return apagado

    def linha(self, linha: LinhaPlanilha, status: dict[str, str]) -> tuple[UUID, bool, bool]:
        """Grava a linha; devolve (corretor, inserido, mudou)."""
        novos = {
            "nome": linha.nome,
            "grupo_economico": linha.grupo,
            "cidade": linha.cidade,
            "bairro": linha.bairro,
            "susep": linha.susep,
            "multicalculo": linha.multicalculo,
            "ultima_visita": linha.ultima_visita,
            "intervalo_visita_dias": linha.intervalo_dias,
        }
        atual = (
            self.sql(
                f"SELECT id, etapa, {', '.join(CAMPOS)} FROM corretores"
                " WHERE tenant_id = :t AND documento = :d",
                d=linha.documento.digitos,
            )
            .mappings()
            .first()
        )
        if atual is None:
            etapa = "ativo" if linha.susep and CADASTRO & set(status.values()) else "prospecto"
            corretor: UUID = self.sql(
                f"INSERT INTO corretores (tenant_id, tipo, documento, etapa, responsavel_id,"
                f" origem, {', '.join(CAMPOS)}) VALUES (:t, CAST(:tipo AS tipo_pessoa), :d,"
                f" CAST(:etapa AS etapa_corretor), :r, 'planilha',"
                f" {', '.join(':' + c for c in CAMPOS)}) RETURNING id",
                tipo=linha.documento.tipo,
                d=linha.documento.digitos,
                etapa=etapa,
                r=self.a_distribuir,
                **novos,
            ).scalar_one()
            for campo in CAMPOS:
                self.procedencia(corretor, campo, novos[campo])
            return corretor, True, True
        corretor, mudou = atual["id"], False
        gravados = dict(
            self.sql(
                # só valor gravado pela planilha é sobrescrito; o adotado da Receita (Q26) diverge
                "SELECT campo, valor_hash FROM procedencia_campos WHERE tenant_id = :t"
                " AND corretor_id = :c AND fonte IN ('planilha', :sub)",
                c=corretor,
                sub=FONTE_SUBSTITUIDA,
            ).all()
        )
        # célula ilegível não é vazia: o parser a vira None, mas o valor atual fica (#52);
        # o item de revisão sai em importar()
        coluna = {"intervalo_dias": "intervalo_visita_dias"}
        ilegiveis = {coluna.get(c, c) for c in linha.ilegiveis}
        for campo in CAMPOS:
            novo, valor = novos[campo], atual[campo]
            if campo in ilegiveis:
                continue
            if novo == valor or gravados.get(campo + SUFIXO_SUBSTITUIDA) == _hash(novo):
                continue  # igual, ou a planilha não mudou desde que a Receita a substituiu
            some_susep_de_ativo = campo == "susep" and novo is None and atual["etapa"] == "ativo"
            if gravados.get(campo) == _hash(valor) and not some_susep_de_ativo:
                self.sql(
                    f"UPDATE corretores SET {campo} = :v WHERE tenant_id = :t AND id = :c",
                    v=novo,
                    c=corretor,
                )
                self.procedencia(corretor, campo, novo)
                mudou = True
            else:  # editado no sistema (ou sem procedência da planilha): não sobrescreve
                self.revisar(
                    "divergencia_planilha",
                    corretor,
                    {"linha": linha.linha, "campo": campo, "planilha": novo, "sistema": valor},
                )
        return corretor, False, mudou

    def vinculos(self, corretor: UUID, status: dict[str, str]) -> bool:
        mudou = False
        for seguradora, valor in status.items():
            mudou |= bool(
                self.sql(
                    "INSERT INTO vinculos_seguradora"
                    " (tenant_id, corretor_id, seguradora, status_planilha, fonte)"
                    " VALUES (:t, :c, :s, CAST(:v AS status_vinculo), 'planilha')"
                    " ON CONFLICT (tenant_id, corretor_id, seguradora)"
                    " DO UPDATE SET status_planilha = EXCLUDED.status_planilha"
                    " WHERE vinculos_seguradora.status_planilha"
                    " IS DISTINCT FROM EXCLUDED.status_planilha",
                    c=corretor,
                    s=CODIGOS[seguradora],
                    v=valor,
                ).rowcount
            )
        return mudou

    def interacoes(self, corretor: UUID, linha: LinhaPlanilha) -> bool:
        mudou = False
        for trecho in quebrar_observacoes(linha.observacoes, linha.ultima_visita, self.data_carga):
            texto = (PREFIXO_INFERIDO if trecho.ano_inferido else "") + trecho.texto
            for i in range(0, len(texto), MAX_RESUMO):
                # mesmo texto do mesmo autor = mesma interação (a data da carga pode mudar)
                mudou |= bool(
                    self.sql(
                        "INSERT INTO interacoes_corretor"
                        " (tenant_id, corretor_id, autor_id, tipo, em, resumo)"
                        " SELECT :t, :c, :a, 'outro', CAST(:em AS date), CAST(:r AS text)"
                        " WHERE NOT EXISTS (SELECT 1 FROM interacoes_corretor i"
                        " WHERE i.tenant_id = :t AND i.corretor_id = :c AND i.autor_id = :a"
                        " AND i.resumo = CAST(:r AS text))",
                        c=corretor,
                        a=self.importacao,
                        em=trecho.em,
                        r=texto[i : i + MAX_RESUMO],
                    ).rowcount
                )
        return mudou


def _decisoes(
    carga: _Carga, linhas: list[LinhaPlanilha]
) -> tuple[list[LinhaPlanilha], set[tuple[str, str]]]:
    """Decisões da revisão sobre linhas da planilha (revisao.py só as registra; a carga é quem
    grava fato vindo da planilha): `trocar:<cnpj>` dá o documento à linha sem CNPJ válido;
    `nova` num duplicado põe a outra versão antes da mantida. Linha trocada vai para o fim.
    Devolve as linhas e os pares
    (mantida, outra) decididos `nova`, cuja inversão não reabre revisão."""
    trocas = {
        _chave(p): d.removeprefix("trocar:")
        for p, d in carga.sql(
            "SELECT payload - 'linha', decisao FROM fila_revisao WHERE tenant_id = :t"
            " AND tipo IN ('sem_cnpj', 'cnpj_invalido') AND decisao LIKE 'trocar:%'"
        )
    }
    reais: list[LinhaPlanilha] = []
    trocadas: list[LinhaPlanilha] = []  # no fim: linha com o CNPJ de verdade tem prioridade
    for linha in linhas:
        doc = linha.documento
        chave = _chave({"motivo": doc.motivo, **_valores(linha)})
        if doc.digitos is None and (troca := trocas.get(chave)):
            trocadas.append(replace(linha, documento=Documento("pj", troca, None)))
        else:
            reais.append(linha)
    linhas = reais + trocadas
    novas = {
        (_chave(p["mantida"]), _chave(p["outra"]))
        for (p,) in carga.sql(
            "SELECT payload FROM fila_revisao WHERE tenant_id = :t AND tipo = 'duplicado'"
            " AND decisao = 'nova'"
        )
    }
    chaves = [(linha.documento.digitos, _chave(_valores(linha))) for linha in linhas]
    for mantida, outra in novas:
        i = next((i for i, (doc, c) in enumerate(chaves) if doc and c == mantida), None)
        if i is None:
            continue
        j = next((j for j, c in enumerate(chaves) if j > i and c == (chaves[i][0], outra)), None)
        if j is not None:
            linhas[i], linhas[j] = linhas[j], linhas[i]
            chaves[i], chaves[j] = chaves[j], chaves[i]
    return linhas, novas


def importar(
    conn: Connection,
    tenant: UUID,
    linhas: list[LinhaPlanilha],
    contatos: list[tuple[str, str | None, str | None]],
    data_carga: date,
) -> RelatorioCarga:
    carga = _Carga(conn, tenant, data_carga)
    rel = carga.rel
    rel.total_linhas = len(linhas)
    linhas, novas = _decisoes(carga, linhas)
    primeira: dict[str, tuple[LinhaPlanilha, UUID | None]] = {}
    por_nome: dict[str, set[UUID]] = defaultdict(set)
    for linha in linhas:
        doc = linha.documento
        if doc.digitos is None:
            rel.rejeitadas += 1
            tipo = "sem_cnpj" if doc.motivo == "sem_documento" else "cnpj_invalido"
            carga.revisar(
                tipo, None, {"linha": linha.linha, "motivo": doc.motivo, **_valores(linha)}
            )
            continue
        apagado = carga.anonimizado(doc.digitos)
        if apagado is not None:  # não ressuscita dado apagado; payload sem valores da linha
            rel.rejeitadas += 1
            carga.revisar(
                "divergencia_planilha", apagado, {"linha": linha.linha, "motivo": "anonimizado"}
            )
            continue
        if doc.digitos in primeira:
            rel.rejeitadas += 1
            mantida, corretor_mantido = primeira[doc.digitos]
            if (_chave(_valores(linha)), _chave(_valores(mantida))) in novas:
                continue  # a versão trocada pela revisão: já decidida
            carga.revisar(
                "duplicado",
                corretor_mantido,
                {"linha": linha.linha, "mantida": _valores(mantida), "outra": _valores(linha)},
            )
            continue
        if not linha.nome:
            primeira[doc.digitos] = (linha, None)
            rel.rejeitadas += 1
            carga.revisar(
                "divergencia_planilha",
                None,
                {"linha": linha.linha, "motivo": "sem_nome", **_valores(linha)},
            )
            continue
        status: dict[str, str] = {}
        desconhecidos: list[tuple[str, str]] = []
        for seguradora in SEGURADORAS:
            bruto = linha.status.get(seguradora, "")
            mapeado = mapear_status(bruto)
            if mapeado is None:
                desconhecidos.append((seguradora, bruto))
            status[seguradora] = mapeado or "nao_verificado"
        corretor, inserido, mudou = carga.linha(linha, status)
        primeira[doc.digitos] = (linha, corretor)
        por_nome[normalizar_nome(linha.nome)].add(corretor)
        mudou |= carga.vinculos(corretor, status)
        mudou |= carga.interacoes(corretor, linha)
        if linha.contato:
            eh_telefone = len(re.sub(r"\D", "", linha.contato)) >= 8
            mudou |= carga.contato(
                corretor,
                None if eh_telefone else linha.contato,
                linha.contato if eh_telefone else None,
            )
        for campo, bruto in linha.ilegiveis.items():
            carga.revisar(
                "divergencia_planilha",
                corretor,
                {"linha": linha.linha, "campo": campo, "motivo": "valor ilegível", "valor": bruto},
            )
        for seguradora, bruto in desconhecidos:
            carga.revisar(
                "divergencia_status",
                corretor,
                {"linha": linha.linha, "seguradora": seguradora, "valor": bruto},
            )
        susep = carga.sql(
            "SELECT susep FROM corretores WHERE tenant_id = :t AND id = :c", c=corretor
        ).scalar_one()
        if susep is None and CADASTRO & set(status.values()):
            carga.revisar("susep_faltando", corretor, {"linha": linha.linha})
        if inserido:
            rel.inseridos += 1
        elif mudou:
            rel.atualizados += 1
        else:
            rel.inalterados += 1

    for corretora, telefone, nome in contatos:
        if not (telefone or nome):
            continue
        chave = normalizar_nome(separar_grupo(corretora)[0]) if corretora else ""
        candidatos = por_nome.get(chave, set())
        if len(candidatos) == 1:
            carga.contato(next(iter(candidatos)), nome, telefone)
        else:
            carga.revisar(
                "contato_sem_corretor",
                None,
                {
                    "corretora": corretora,
                    "telefone": telefone,
                    "contato": nome,
                    "candidatos": sorted(str(c) for c in candidatos),
                },
            )

    sumidos = carga.sql(
        "SELECT id FROM corretores WHERE tenant_id = :t AND origem = 'planilha'"
        " AND anonimizado_em IS NULL AND documento <> ALL (CAST(:docs AS text[]))",
        docs=list(primeira),
    ).scalars()
    for corretor in sumidos:
        carga.revisar("sumiu_da_planilha", corretor, {})
    return rel
