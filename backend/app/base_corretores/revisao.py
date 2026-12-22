"""Ciclo da revisão por xlsx (spec 011, regra 13 e "Decisões do orquestrador", item 1).

gerar_revisao_xlsx: itens abertos da fila numa aba "Revisao" com a coluna DECISAO; lê como
crm_owner, como os relatórios (dado real só no disco).

aplicar_revisao_xlsx: roda como crm_app com a sessão do gestor (app.sessao fixado pelo chamador)
e uma transação por linha do xlsx. Primeiro resolve o item: a política fila_revisao_decidir é
quem garante "só gestor" e "decisão final" (item resolvido não é tocado de novo). Depois o efeito;
erro no efeito desfaz a decisão da linha e não afeta as outras. Decisão sobre linha da planilha
(trocar CNPJ, ficar com a outra versão do duplicado) só é registrada aqui: quem a materializa é a
próxima carga (importador._decisoes), única que grava fato vindo da planilha.
"""

import re
from collections import Counter
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any, NamedTuple
from uuid import UUID

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from app.base_corretores.normalizacao import _cnpj_valido
from app.base_corretores.relatorios import _aba, _salvar
from app.producao.importadores.bi_xlsx import conferir_tamanho

ABA = "Revisao"
CABECALHO = ("id", "tipo", "motivo", "resumo", "candidatos", "DECISAO", "observacao")
PALAVRAS = ("aprovar", "trocar:", "nova", "ignorar")
OCULTOS = {"linha", "motivo", "candidatos", "pre_aprovar", "candidatos_anonimizados"}
TIPOS_SQL = {"ultima_visita": "date", "intervalo_visita_dias": "integer"}  # demais: text
CAMPOS_RECEITA = {"nome", "cidade", "bairro"}
# A planilha só tira não-dígitos da Susep (sem limite); 3–20 cobre os números antigos (6) e os
# novos (até 15) sem aceitar sobra de digitação.
SUSEP_RE = re.compile(r"[0-9]{3,20}")
# decisões que só a próxima carga materializa (importador._decisoes)
AGUARDAM_CARGA = {("sem_cnpj", "trocar"), ("cnpj_invalido", "trocar"), ("duplicado", "nova")}
# o banco guarda antes/depois destes (revisao_registrar_estado); os outros: revisao_desfazer
# recusa (decisão final)
DESFAZIVEIS = {
    "match_nome", "divergencia_status", "divergencia_receita", "divergencia_susep",
    "susep_faltando", "saiu_do_portal",
}  # fmt: skip


class ErroDecisao(Exception):
    """Código curto (sem valor de célula) da linha recusada."""


class Item(NamedTuple):
    id: int
    tipo: str
    corretor_id: UUID | None
    payload: dict[str, Any]


class Decisao(NamedTuple):
    acao: str  # aprovar | trocar | nova | ignorar
    arg: str | None  # aprovar:<n> / trocar:<dígitos> / trocar:<id da PF>


# --- gerar ---


def _texto(valor: Any) -> str:
    if isinstance(valor, dict):
        return ", ".join(f"{k}={_texto(v)}" for k, v in valor.items() if v not in (None, "", {}))
    return str(valor)


def _resumo(item: Item, rotulo: str | None) -> str:
    p = item.payload
    if item.tipo == "duplicado":  # só o que difere entre as versões
        m, o = p.get("mantida", {}), p.get("outra", {})
        partes = [
            f"{k}: {_texto(m.get(k))} | outra: {_texto(o.get(k))}"
            for k in sorted(set(m) | set(o))
            if m.get(k) != o.get(k)
        ]
    else:
        partes = [f"{k}: {_texto(v)}" for k, v in p.items() if k not in OCULTOS and v]
    linha = f"linha {p['linha']}" if "linha" in p else None
    return "; ".join(x for x in (rotulo, linha, *partes) if x)


def _candidatos(item: Item, rotulos: dict[str, str]) -> str:
    cands = item.payload.get("candidatos") or []
    partes = []
    for n, c in enumerate(cands, 1):
        if c is None or (isinstance(c, dict) and c["corretor_id"] is None):
            partes.append(f"{n}) Candidato anonimizado")
        elif isinstance(c, dict):  # match_nome: {corretor_id, score}
            marca = " (pré-marcado)" if n == 1 and item.payload.get("pre_aprovar") else ""
            partes.append(f"{n}) {rotulos.get(c['corretor_id'], '?')} {c['score']}{marca}")
        else:  # contato_sem_corretor: ids
            partes.append(f"{n}) {rotulos.get(c, '?')}")
    return "; ".join(partes)


def gerar_revisao_xlsx(conn: Connection, tenant: UUID, saida: Path) -> int:
    """Uma linha por item aberto; devolve quantos."""
    p = {"t": tenant}
    rotulos = {
        str(i): f"{nome} {doc or 'sem documento'}"
        for i, nome, doc in conn.execute(
            text("SELECT id, nome, documento FROM corretores WHERE tenant_id = :t"), p
        )
    }
    itens = [
        Item(*r)
        for r in conn.execute(
            text(
                "SELECT id, tipo::text, corretor_id, payload FROM fila_revisao"
                " WHERE tenant_id = :t AND resolvido_em IS NULL ORDER BY tipo, id"
            ),
            p,
        )
    ]
    linhas = [
        (
            i.id,
            i.tipo,
            str(i.payload.get("motivo") or i.payload.get("campo") or ""),
            _resumo(i, rotulos.get(str(i.corretor_id)) if i.corretor_id else None),
            _candidatos(i, rotulos),
            None,
            None,
        )
        for i in itens
    ]
    wb = Workbook()
    _aba(wb, ABA, CABECALHO, linhas)
    ws = wb[ABA]
    for celula in ws[1]:
        celula.font = Font(bold=True)
    # lista sugere as palavras; aprovar:<n> e trocar:<número> também valem (sem bloqueio)
    validacao = DataValidation(
        type="list", formula1=f'"{",".join(PALAVRAS)}"', allow_blank=True, showErrorMessage=False
    )
    ws.add_data_validation(validacao)
    validacao.add(f"F2:F{max(ws.max_row, 2)}")
    for coluna, largura in zip("ABCDEFG", (8, 20, 18, 80, 60, 16, 30), strict=True):
        ws.column_dimensions[coluna].width = largura
    _salvar(wb, saida)
    return len(itens)


# --- aplicar ---


def _ler_decisao(valor: object) -> Decisao | None:
    acao, sep, arg = str(valor).strip().lower().partition(":")
    arg = re.sub(r"[\s./-]", "", arg)  # CNPJ digitado com máscara
    if not sep and acao in ("aprovar", "nova", "ignorar"):
        return Decisao(acao, None)
    if sep and re.fullmatch(r"[0-9]+", arg) and acao in ("aprovar", "trocar"):
        return Decisao(acao, arg)
    return None


class _Aplicacao(NamedTuple):
    conn: Connection
    tenant: UUID
    gestor: UUID

    def sql(self, sql: str, **p: Any) -> Any:
        return self.conn.execute(text(sql), {"t": self.tenant, **p})

    def vivo(self, corretor: Any) -> UUID:
        achado: UUID | None = self.sql(
            "SELECT id FROM corretores WHERE tenant_id = :t AND id = CAST(:c AS uuid)"
            " AND anonimizado_em IS NULL",
            c=str(corretor),
        ).scalar()
        if achado is None:
            raise ErroDecisao("corretor_indisponivel")
        return achado

    def por_cnpj(self, cnpj: str) -> UUID:
        if not _cnpj_valido(cnpj):
            raise ErroDecisao("cnpj_invalido")
        achado: UUID | None = self.sql(
            "SELECT id FROM corretores WHERE tenant_id = :t AND documento = :d"
            " AND anonimizado_em IS NULL",
            d=cnpj,
        ).scalar()
        if achado is None:
            raise ErroDecisao("cnpj_nao_encontrado")
        return achado

    def candidato(self, d: Decisao, cands: list[Any], pre: bool) -> UUID:
        """trocar:<cnpj ou id da PF>, aprovar:<n> (1-based) ou aprovar = o pré-marcado (1º)."""
        if d.acao == "trocar":
            assert d.arg is not None
            return self.vivo(d.arg) if "-" in d.arg else self.por_cnpj(d.arg)
        if d.arg is not None:
            n = int(d.arg)
            if not 1 <= n <= len(cands):
                raise ErroDecisao("candidato_inexistente")
            escolhido = cands[n - 1]
        elif pre and cands:
            escolhido = cands[0]
        else:
            raise ErroDecisao("sem_pre_marcado")
        corretor = escolhido["corretor_id"] if isinstance(escolhido, dict) else escolhido
        if corretor is None:
            raise ErroDecisao("corretor_indisponivel")
        return self.vivo(corretor)

    def seguradora(self, nome: str) -> str:
        codigo: str | None = self.sql(
            "SELECT codigo FROM seguradoras WHERE nome = :n", n=nome
        ).scalar()
        if codigo is None:
            raise ErroDecisao("seguradora_desconhecida")
        return codigo

    def vinculo(self, item: Item, corretor: UUID) -> None:
        """Status, código e fonte o banco deriva do item (tipo, decisão, payload)."""
        self.sql("SELECT revisao_gravar_vinculo(:f, :c)", f=item.id, c=corretor)


def _so(d: Decisao, *acoes: str) -> None:
    """Aceita só estas ações (aprovar sem número)."""
    if d.acao not in acoes or (d.acao == "aprovar" and d.arg is not None):
        raise ErroDecisao("decisao_nao_se_aplica")


def _informativo(a: _Aplicacao, item: Item, d: Decisao) -> None:
    """aprovar/ignorar só fecham o item."""
    _so(d, "aprovar", "ignorar")


def _linha_sem_documento(a: _Aplicacao, item: Item, d: Decisao) -> None:
    """sem_cnpj/cnpj_invalido: trocar:<cnpj> fica registrado e a próxima carga importa a linha
    com ele; ignorar descarta. nova/aprovar sem CNPJ não têm o que importar."""
    if d.acao == "trocar":
        assert d.arg is not None
        if not _cnpj_valido(d.arg):
            raise ErroDecisao("cnpj_invalido")
        # a carga trataria a linha como esse corretor (ou disputaria com outra troca)
        if a.sql(
            "SELECT 1 FROM corretores WHERE tenant_id = :t AND (documento = :d"
            " OR documento_hash = encode(sha256(convert_to(:d, 'UTF8')), 'hex'))"
            " UNION ALL SELECT 1 FROM fila_revisao WHERE tenant_id = :t AND id <> :f"
            " AND tipo IN ('sem_cnpj', 'cnpj_invalido') AND decisao = 'trocar:' || :d",
            d=d.arg,
            f=item.id,
        ).first():
            raise ErroDecisao("cnpj_ja_na_base")
        return
    _so(d, "ignorar")


def _duplicado(a: _Aplicacao, item: Item, d: Decisao) -> None:
    """aprovar/ignorar: mantém a do banco; nova: a próxima carga fica com a outra versão."""
    _so(d, "aprovar", "ignorar", "nova")


def _match_nome(a: _Aplicacao, item: Item, d: Decisao) -> None:
    p = item.payload
    seg = a.seguradora(p["seguradora"])
    # alias aprovado para corretor vivo diferente nunca é trocado por aqui
    de_outro = (
        "status_revisao = 'aprovado' AND corretor_id IS DISTINCT FROM CAST(:c AS uuid)"
        " AND EXISTS (SELECT 1 FROM corretores x WHERE x.tenant_id = :t"
        " AND x.id = aliases_seguradora.corretor_id AND x.anonimizado_em IS NULL)"
    )
    filtro = "tenant_id = :t AND seguradora = :s AND codigo = :cod"
    if d.acao == "nova":  # "possíveis novas" = itens match_nome decididos nova
        return
    if d.acao == "ignorar":
        a.sql(
            f"UPDATE aliases_seguradora SET status_revisao = 'rejeitado'"
            f" WHERE {filtro} AND NOT ({de_outro})",
            s=seg,
            cod=p["codigo"],
            c=None,
        )
        return
    corretor = a.candidato(d, p.get("candidatos") or [], bool(p.get("pre_aprovar")))
    if not a.sql(
        f"UPDATE aliases_seguradora SET corretor_id = :c, status_revisao = 'aprovado'"
        f" WHERE {filtro} AND NOT ({de_outro})",
        s=seg,
        cod=p["codigo"],
        c=corretor,
    ).rowcount:
        raise ErroDecisao("codigo_de_outro_corretor")
    a.vinculo(item, corretor)


def _contato(a: _Aplicacao, item: Item, d: Decisao) -> None:
    p = item.payload
    if d.acao == "ignorar":
        return
    if d.acao == "nova":
        raise ErroDecisao("decisao_nao_se_aplica")
    cands = p.get("candidatos") or []
    corretor = a.candidato(d, cands, pre=len(cands) == 1)
    a.sql(
        "INSERT INTO contatos_corretor (tenant_id, corretor_id, nome, telefone)"
        " SELECT :t, :c, CAST(:n AS text), CAST(:f AS text)"
        " WHERE NOT EXISTS (SELECT 1 FROM contatos_corretor k WHERE k.tenant_id = :t"
        " AND k.corretor_id = :c AND k.nome IS NOT DISTINCT FROM CAST(:n AS text)"
        " AND k.telefone IS NOT DISTINCT FROM CAST(:f AS text))",
        c=corretor,
        n=p.get("contato"),
        f=p.get("telefone"),
    )


def _adotar(a: _Aplicacao, item: Item, campo: str, novo: Any, antigo: Any) -> None:
    """Grava no cadastro só se o valor atual ainda é o que o revisor viu."""
    tipo = TIPOS_SQL.get(campo, "text")
    if not a.sql(
        f"UPDATE corretores SET {campo} = CAST(:novo AS {tipo})"
        f" WHERE tenant_id = :t AND id = :c AND anonimizado_em IS NULL"
        f" AND {campo} IS NOT DISTINCT FROM CAST(:antigo AS {tipo})",
        c=item.corretor_id,
        novo=novo,
        antigo=antigo,
    ).rowcount:
        raise ErroDecisao("valor_mudou")


def _divergencia_receita(a: _Aplicacao, item: Item, d: Decisao) -> None:
    _so(d, "aprovar", "ignorar")
    if d.acao == "ignorar":
        return
    for campo, valores in item.payload["campos"].items():
        if campo not in CAMPOS_RECEITA:
            raise ErroDecisao("campo_desconhecido")
        _adotar(a, item, campo, valores["receita"], valores["planilha"])


def _inativar_receita(a: _Aplicacao, item: Item, d: Decisao) -> None:
    """aprovar pede a inativação; a etapa só muda quando a solicitação for aprovada."""
    _so(d, "aprovar", "ignorar")
    if d.acao == "aprovar":
        a.sql(
            "INSERT INTO solicitacoes_inativacao (tenant_id, corretor_id, motivo, criado_por)"
            " SELECT :t, :c, :m, :u WHERE NOT EXISTS (SELECT 1 FROM solicitacoes_inativacao s"
            " WHERE s.tenant_id = :t AND s.corretor_id = :c AND s.status = 'pendente')",
            c=a.vivo(item.corretor_id),
            m=f"Receita: {item.payload.get('situacao')}",
            u=a.gestor,
        )


def _susep(a: _Aplicacao, item: Item, d: Decisao) -> None:
    """divergencia_susep/susep_faltando: trocar:<número> grava; aprovar adota o oficial quando
    há um (motivo numero), senão só fecha (nao_encontrada, situacao, susep_faltando)."""
    p = item.payload
    if d.acao == "trocar":
        if not SUSEP_RE.fullmatch(d.arg or ""):
            raise ErroDecisao("susep_invalida")
        if item.tipo == "susep_faltando":
            _adotar(a, item, "susep", d.arg, None)
        elif p.get("motivo") == "numero":
            _adotar(a, item, "susep", d.arg, p["planilha"])
        else:  # nao_encontrada/situacao: o payload não diz o valor visto
            a.vivo(item.corretor_id)
            a.sql(
                "UPDATE corretores SET susep = :n WHERE tenant_id = :t AND id = :c",
                n=d.arg,
                c=item.corretor_id,
            )
        return
    _so(d, "aprovar", "ignorar")
    if d.acao == "aprovar" and p.get("motivo") == "numero":
        _adotar(a, item, "susep", p["oficial"], p["planilha"])


def _divergencia_status(a: _Aplicacao, item: Item, d: Decisao) -> None:
    """aprovar adota o status verificado (da fonte) no vínculo; status desconhecido (planilha ou
    fonte) é informativo. ignorar mantém o status da planilha."""
    _so(d, "aprovar", "ignorar")
    p, motivo = item.payload, str(item.payload.get("motivo") or "")
    if d.acao == "ignorar" or motivo in ("", "status_desconhecido", "cadastro_concluido"):
        return
    assert item.corretor_id is not None
    a.seguradora(p["seguradora"])
    a.vinculo(item, item.corretor_id)


def _divergencia_planilha(a: _Aplicacao, item: Item, d: Decisao) -> None:
    """Campo editado no sistema (sem motivo): aprovar adota o valor da planilha, ignorar mantém
    o do sistema. anonimizado, sem_nome e valor ilegível: informativos."""
    _so(d, "aprovar", "ignorar")
    p = item.payload
    if d.acao == "aprovar" and "motivo" not in p:
        _adotar(a, item, p["campo"], p["planilha"], p["sistema"])


def _novo_no_portal(a: _Aplicacao, item: Item, d: Decisao) -> None:
    """Spec 043: nova cria o cadastro (SUSEP do item), aprovar:<n>/trocar liga a um existente,
    ignorar descarta. Nos três o banco guarda o corretor ou apaga o CPF do item."""
    if d.acao in ("aprovar", "trocar"):
        a.seguradora(item.payload["seguradora"])
        corretor = a.candidato(d, item.payload.get("candidatos") or [], False)
        a.vinculo(item, corretor)
    else:
        _so(d, "nova", "ignorar")
    a.sql("SELECT revisao_portal_aplicar(:f)", f=item.id)


def _saiu_do_portal(a: _Aplicacao, item: Item, d: Decisao) -> None:
    """aprovar marca o vínculo como sem cadastro; ignorar mantém (reabre só se voltar e sumir)."""
    _so(d, "aprovar", "ignorar")
    if d.acao == "aprovar":
        assert item.corretor_id is not None
        a.seguradora(item.payload["seguradora"])
        a.vinculo(item, item.corretor_id)


def _fora_do_escopo(a: _Aplicacao, item: Item, d: Decisao) -> None:
    raise ErroDecisao("fora_do_escopo")  # vem com a regra comercial × seguradora


EFEITOS: dict[str, Callable[[_Aplicacao, Item, Decisao], None]] = {
    "sem_cnpj": _linha_sem_documento,
    "cnpj_invalido": _linha_sem_documento,
    "duplicado": _duplicado,
    "match_nome": _match_nome,
    "contato_sem_corretor": _contato,
    "divergencia_receita": _divergencia_receita,
    "inativar_receita": _inativar_receita,
    "divergencia_susep": _susep,
    "susep_faltando": _susep,
    "divergencia_status": _divergencia_status,
    "divergencia_planilha": _divergencia_planilha,
    "sumiu_da_planilha": _informativo,  # nunca inativa sozinha (decisão 5)
    "atribuir_responsavel": _fora_do_escopo,
    "novo_no_portal": _novo_no_portal,
    "saiu_do_portal": _saiu_do_portal,
}


def _fixar(conn: Connection, tenant: UUID) -> None:
    conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant)})


def _aplicar_linha(a: _Aplicacao, fila: int, tipo: str, d: Decisao) -> str:
    """Numa transação aberta: resolve o item e aplica o efeito; devolve o resultado."""
    _fixar(a.conn, a.tenant)
    if tipo in {"novo_no_portal", "saiu_do_portal"}:
        a.sql("SELECT pg_advisory_xact_lock(hashtext('leitura_portal:' || CAST(:t AS text)))")
    decisao = d.acao if d.arg is None else f"{d.acao}:{d.arg}"
    r = a.sql(
        "UPDATE fila_revisao SET decisao = :d, resolvido_por = :u, resolvido_em = now()"
        " WHERE tenant_id = :t AND id = :id AND resolvido_em IS NULL"
        " RETURNING id, tipo::text, corretor_id, payload",
        d=decisao,
        u=a.gestor,
        id=fila,
    ).first()
    if r is None:
        existe = a.sql("SELECT 1 FROM fila_revisao WHERE tenant_id = :t AND id = :id", id=fila)
        if existe.first() is None:
            raise ErroDecisao("item_inexistente")
        return "ja_resolvido"
    item = Item(*r)
    if item.tipo != tipo:  # id editado na planilha: não aplica no item errado
        raise ErroDecisao("tipo_diverge")
    desfazivel = item.tipo in DESFAZIVEIS
    if desfazivel:  # 1ª chamada: antes
        a.sql("SELECT revisao_registrar_estado(:f)", f=item.id)
    EFEITOS[item.tipo](a, item, d)
    if desfazivel:  # 2ª chamada: depois
        a.sql("SELECT revisao_registrar_estado(:f)", f=item.id)
    return "aplicado"


def aplicar_revisao_xlsx(
    conn: Connection,
    tenant: UUID,
    gestor_id: UUID,
    caminho: Path,
    erros: list[tuple[int, str]] | None = None,
) -> Counter[str]:
    """conn: crm_app, fora de transação, com app.sessao do gestor fixado na sessão. Chaves:
    aplicado, aplicado:<tipo>, aguarda_importar, ignorado_vazio, ja_resolvido, erro,
    erro:<código>. `erros`
    recebe (linha do xlsx, código)."""
    a = _Aplicacao(conn, tenant, gestor_id)
    with conn.begin():  # recusa antes de abrir o arquivo
        _fixar(conn, tenant)
        quem = conn.execute(text("SELECT app_current_usuario(), app_current_papel()::text")).one()
    if tuple(quem) != (gestor_id, "gestor"):
        raise PermissionError("só o gestor da sessão aplica a revisão")
    conferir_tamanho(caminho)
    with closing(load_workbook(caminho, read_only=True, data_only=True)) as wb:
        if ABA not in wb.sheetnames:
            raise ValueError(f"aba {ABA} ausente")
        linhas = wb[ABA].iter_rows(values_only=True)
        cabecalho = [str(c).strip() if c is not None else "" for c in next(linhas, ())]
        if not {"id", "tipo", "DECISAO"} <= set(cabecalho):
            raise ValueError("colunas id, tipo e DECISAO são obrigatórias")
        contagem: Counter[str] = Counter()
        for numero, valores in enumerate(linhas, 2):
            celula = dict(zip(cabecalho, valores, strict=False))
            bruto = celula.get("DECISAO")
            if bruto is None or not str(bruto).strip():
                contagem["ignorado_vazio"] += 1
                continue
            try:
                d = _ler_decisao(bruto)
                if d is None:
                    raise ErroDecisao("decisao_invalida")
                fila = celula.get("id")
                if not re.fullmatch(r"[0-9]+", str(fila).strip()):
                    raise ErroDecisao("id_invalido")
                with conn.begin():
                    resultado = _aplicar_linha(
                        a, int(str(fila).strip()), str(celula.get("tipo")), d
                    )
            except ErroDecisao as e:
                codigo = str(e)
            except (KeyError, TypeError, ValueError):  # payload fora do formato do tipo
                codigo = "payload_invalido"
            except DBAPIError as e:  # 42501: RLS/função recusou; CR409: conflito
                codigo = {"42501": "sem_permissao", "CR409": "conflito"}.get(
                    getattr(e.orig, "sqlstate", None) or "", "banco"
                )
            else:
                contagem[resultado] += 1
                if resultado == "aplicado":
                    contagem[f"aplicado:{celula.get('tipo')}"] += 1
                    if (celula.get("tipo"), d.acao) in AGUARDAM_CARGA:
                        contagem["aguarda_importar"] += 1
                continue
            contagem["erro"] += 1
            contagem[f"erro:{codigo}"] += 1
            if erros is not None:
                erros.append((numero, codigo))
    return contagem
