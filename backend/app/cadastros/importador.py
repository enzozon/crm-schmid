"""Importação transacional da planilha histórica do Forms (spec 017l)."""

import csv
import json
import sys
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import UUID, uuid4
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

from openpyxl import Workbook
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import Connection, create_engine, text
from sqlalchemy.exc import SQLAlchemyError

from app.cadastros.importador_planilha import (
    COLUNAS,
    OPCIONAIS,
    EntradaInvalida,
    Linha,
    ler_linhas,
    normalizar,
)
from app.db import ROLE_CHECK_SQL, sqlalchemy_url

FINAIS = "('concluido', 'recusado', 'cancelado')"


@dataclass
class Resumo:
    importacao_id: UUID | None
    dry_run: bool
    lidos_forms: int = 0
    pedidos_criados: int = 0
    pedidos_duplicados: int = 0
    pares_criados: int = 0
    pares_ignorados_par_ativo: int = 0
    ignorados_idempotente: int = 0
    rejeitados: int = 0
    avisos_bancarios: int = 0


@dataclass
class Registro:
    linha: int
    chave: str
    situacao: str
    motivo: str | None = None
    seguradora: str | None = None
    pedido_id: UUID | None = None
    par_id: UUID | None = None


@dataclass
class Lote:
    conn: Connection
    tenant: UUID
    resumo: Resumo
    aliases: dict[str, str]
    mencoes: dict[str, str]
    registros: list[Registro] = field(default_factory=list)
    conferencia: list[dict[str, object]] = field(default_factory=list)
    ativos: dict[str, dict[str, tuple[UUID, UUID]]] = field(default_factory=dict)
    vistos: dict[bytes, tuple[UUID | None, UUID | None] | None] = field(default_factory=dict)

    def ativo(self, cnpj: str) -> dict[str, tuple[UUID, UUID]]:
        if cnpj not in self.ativos:
            linhas = self.conn.execute(
                text(f"""
                    SELECT seguradora, pedido_id, id FROM pedido_seguradoras
                    WHERE tenant_id = :t AND cnpj = :cnpj AND status NOT IN {FINAIS}
                    ORDER BY criado_em, id
                """),
                {"t": self.tenant, "cnpj": cnpj},
            )
            self.ativos[cnpj] = {seg: (pedido, par) for seg, pedido, par in linhas}
        return self.ativos[cnpj]

    def anterior(self, chave: bytes) -> tuple[UUID | None, UUID | None] | None:
        if chave not in self.vistos:
            linha = self.conn.execute(
                text("""
                    SELECT pedido_id, par_id FROM cadastro_importacao_itens
                    WHERE tenant_id = :t AND chave_externa_hash = :chave
                      AND (situacao IN ('criado', 'duplicado') OR motivo = 'par_ativo_existente')
                    LIMIT 1
                """),
                {"t": self.tenant, "chave": chave},
            ).one_or_none()
            self.vistos[chave] = (linha.pedido_id, linha.par_id) if linha else None
        return self.vistos[chave]

    def item(
        self,
        linha: Linha,
        chave: bytes,
        situacao: str,
        motivo: str | None = None,
        *,
        seguradora: str | None = None,
        pedido: UUID | None = None,
        par: UUID | None = None,
    ) -> None:
        if situacao in {"criado", "duplicado"} or motivo == "par_ativo_existente":
            self.vistos[chave] = (pedido, par)
        lote = self.resumo.importacao_id
        if lote:
            self.conn.execute(
                text("""
                    INSERT INTO cadastro_importacao_itens (
                        tenant_id, importacao_id, chave_externa_hash, fonte_origem, linha_origem,
                        pedido_id, par_id, situacao, motivo
                    ) VALUES (:t, :lote, :chave, 'forms', :linha, :pedido, :par, :situacao, :motivo)
                """),
                {
                    "t": self.tenant,
                    "lote": lote,
                    "chave": chave,
                    "linha": linha.numero,
                    "pedido": pedido,
                    "par": par,
                    "situacao": situacao,
                    "motivo": motivo,
                },
            )
        self.registros.append(
            Registro(linha.numero, chave.hex()[:16], situacao, motivo, seguradora, pedido, par)
        )

    def pedido(self, linha: Linha, duplicado: UUID | None, codigos: set[str]) -> UUID:
        self.resumo.pedidos_criados += 1
        self.resumo.pedidos_duplicados += int(duplicado is not None)
        pedido = uuid4()
        if self.resumo.dry_run:
            return pedido
        params = {
            "t": self.tenant,
            "p": pedido,
            "cnpj": linha.cnpj,
            "data": linha.enviado_em,
            "duplicado": duplicado,
            "dados": json.dumps(linha.campos),
            "codigos": sorted(codigos),
        }
        self.conn.execute(
            text("""
            INSERT INTO pedidos_cadastro (
                id, tenant_id, protocolo, cnpj, razao_social, susep, cep, logradouro, numero,
                complemento, bairro, cidade, uf, contato_nome, email, telefone, whatsapp,
                multicalculo, foco, producao_ano, simples, aliquota_iss, inscricao_municipal,
                origem, duplicado_de, criado_em, requisitos_versao, corretor_id
            )
            SELECT :p, :t, upper(left(replace(CAST(:p AS text), '-', ''), 10)), :cnpj,
                   d.razao_social, d.susep, d.cep, d.logradouro, d.numero,
                   d.complemento, d.bairro, d.cidade, d.uf, d.contato_nome, d.email, d.telefone,
                   d.whatsapp, d.multicalculo, d.foco, d.producao_ano, d.simples,
                   d.aliquota_iss, d.inscricao_municipal, 'importado', :duplicado, :data,
                   coalesce((
                       SELECT jsonb_object_agg(seguradora, versao) FROM seguradora_config
                       WHERE tenant_id = :t AND seguradora = ANY(CAST(:codigos AS text[]))
                   ), '{}'),
                   (
                       SELECT CASE WHEN count(*) = 1 THEN (array_agg(c.id))[1] END
                       FROM corretores c
                       WHERE c.tenant_id = :t
                         AND c.documento = :cnpj
                         AND c.anonimizado_em IS NULL
                   )
            FROM jsonb_populate_record(NULL::pedidos_cadastro, CAST(:dados AS jsonb)) AS d
        """),
            params,
        )
        if linha.termo:
            self.conn.execute(
                text("""
                INSERT INTO pedido_aceites (
                    tenant_id, pedido_id, termo_versao, itens, texto_sha256,
                    seguradoras_ciencia, aceito_em
                ) VALUES (:t, :p, 'forms-legado', ARRAY['termo'], :hash, ARRAY[]::text[], :data)
            """),
                {**params, "hash": sha256(linha.termo.encode()).digest()},
            )
        if linha.retorno:
            self.conn.execute(
                text("""
                INSERT INTO pedido_historico (tenant_id, pedido_id, origem, observacao)
                VALUES (:t, :p, 'importacao', :nota)
            """),
                {**params, "nota": linha.retorno},
            )
        for tipo, url in linha.documentos:
            self.conn.execute(
                text("""
                INSERT INTO pedido_documentos_legados (tenant_id, pedido_id, tipo, url)
                VALUES (:t, :p, :tipo, :url)
            """),
                {**params, "tipo": tipo, "url": url},
            )
        return pedido

    def par(self, linha: Linha, pedido: UUID, codigo: str) -> UUID:
        par = uuid4()
        self.resumo.pares_criados += 1
        self.ativo(linha.cnpj)[codigo] = (pedido, par)
        if self.resumo.importacao_id:
            params = {
                "t": self.tenant,
                "p": pedido,
                "par": par,
                "seg": codigo,
                "cnpj": linha.cnpj,
                "lote_curto": f"Importado do histórico (lote {str(self.resumo.importacao_id)[:8]})",
            }
            self.conn.execute(
                text("""
                INSERT INTO pedido_seguradoras (id, tenant_id, pedido_id, seguradora, cnpj, status,
                                                criado_em)
                VALUES (:par, :t, :p, :seg, :cnpj, 'solicitado', clock_timestamp())
            """),
                params,
            )
            self.conn.execute(
                text("""
                INSERT INTO pedido_historico (tenant_id, par_id, para, origem, observacao)
                VALUES (:t, :par, 'solicitado', 'importacao', :lote_curto)
            """),
                params,
            )
        return par

    def processar(self, linha: Linha) -> None:
        base = f"forms|{linha.enviado_em.isoformat()}|{linha.cnpj}"
        if linha.rejeicao:
            self.resumo.rejeitados += 1
            chave = sha256(f"{base}|invalida|{linha.numero}".encode()).digest()
            self.item(linha, chave, "rejeitado", linha.rejeicao)
            return

        chave_linha = sha256(base.encode()).digest()
        codigos = set()
        for nome in linha.seguradoras:
            alias = normalizar(nome)
            if codigo := self.aliases.get(alias):
                codigos.add(codigo)
            else:
                self.resumo.rejeitados += 1
                chave = sha256(f"{base}|desconhecida|{alias}".encode()).digest()
                self.item(linha, chave, "rejeitado", "seguradora_desconhecida")

        pendentes = {}
        anterior = self.anterior(chave_linha)
        for codigo in sorted(codigos):
            chave = sha256(f"{base}|{codigo}".encode()).digest()
            if registro := self.anterior(chave):
                self.resumo.ignorados_idempotente += 1
                self.item(
                    linha,
                    chave,
                    "ignorado_existente",
                    "idempotencia",
                    seguradora=codigo,
                    pedido=registro[0],
                    par=registro[1],
                )
            else:
                pendentes[codigo] = chave

        if anterior and not pendentes:
            pedido = anterior[0]
            if not codigos:
                self.resumo.ignorados_idempotente += 1
                self.item(linha, chave_linha, "ignorado_existente", "idempotencia", pedido=pedido)
        else:
            ativos = self.ativo(linha.cnpj)
            duplicado = next((pedido for pedido, _ in ativos.values()), None)
            pedido = self.pedido(linha, duplicado, codigos)
            situacao = "duplicado" if duplicado else "criado"
            if anterior is None:
                self.item(linha, chave_linha, situacao, pedido=pedido)
            for codigo, chave in pendentes.items():
                if ativo := ativos.get(codigo):
                    self.resumo.pares_ignorados_par_ativo += 1
                    self.item(
                        linha,
                        chave,
                        "ignorado_existente",
                        "par_ativo_existente",
                        seguradora=codigo,
                        pedido=ativo[0],
                        par=ativo[1],
                    )
                else:
                    par = self.par(linha, pedido, codigo)
                    self.item(linha, chave, situacao, seguradora=codigo, pedido=pedido, par=par)

        for aviso in linha.avisos:
            self.resumo.avisos_bancarios += int(aviso.startswith("comprovante_bancario"))
            self.registros.append(Registro(linha.numero, chave_linha.hex()[:16], "aviso", aviso))
        if linha.retorno:
            nota = f" {normalizar(linha.retorno, palavras=True)} "
            self.conferencia.append(
                {
                    "linha": linha.numero,
                    "chave": chave_linha.hex()[:16],
                    "pedido_id": pedido if not self.resumo.dry_run or anterior else None,
                    "retorno_hevelyn": linha.retorno,
                    "seguradoras_citadas": sorted(
                        {codigo for nome, codigo in self.mencoes.items() if f" {nome} " in nota}
                    ),
                }
            )


def _mapa(caminho: Path) -> tuple[dict[str, str], dict[str, str]]:
    dados = json.loads(caminho.read_text(encoding="utf-8-sig"))
    if not isinstance(dados, dict):
        raise EntradaInvalida("mapa_invalido")
    colunas = dados.get("colunas", {})
    seguradoras = dados.get("mapa_seguradoras")
    if not isinstance(colunas, dict) or not isinstance(seguradoras, dict):
        raise EntradaInvalida("mapa_invalido")
    if any(
        chave not in COLUNAS
        and chave not in OPCIONAIS
        or not isinstance(valor, str)
        or not normalizar(valor)
        for chave, valor in colunas.items()
    ) or any(
        not normalizar(chave) or not isinstance(valor, str) or not normalizar(valor)
        for chave, valor in seguradoras.items()
    ):
        raise EntradaInvalida("mapa_invalido")
    unicas = {normalizar(nome): codigo.strip() for nome, codigo in seguradoras.items()}
    if len(unicas) != len(seguradoras):
        raise EntradaInvalida("alias_duplicado")
    return {**COLUNAS, **colunas}, seguradoras


def _lote(
    conn: Connection,
    tenant: str,
    linhas: list[Linha],
    dados: bytes,
    aliases: dict[str, str],
    dry_run: bool,
) -> Lote | None:
    papel, superusuario, bypass, dono = conn.execute(text(ROLE_CHECK_SQL)).one()
    if papel != "crm_owner" or superusuario or bypass or not dono:
        raise EntradaInvalida("papel_invalido")
    try:
        tenant_id = UUID(tenant)
    except ValueError:
        tenant_id = conn.scalar(text("SELECT id FROM inquilinos WHERE nome = :n"), {"n": tenant})
    else:
        tenant_id = conn.scalar(text("SELECT id FROM inquilinos WHERE id = :t"), {"t": tenant_id})
    if tenant_id is None:
        return None
    conn.execute(text("SELECT set_config('app.tenant', :t, true)"), {"t": str(tenant_id)})
    # A ordem de aquisição é a mesma em todos os lotes e a chave é compartilhada com o portal.
    for cnpj in sorted({linha.cnpj for linha in linhas if not linha.rejeicao}):
        conn.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:chave, 0))"),
            {"chave": f"cadastro:{tenant_id}:{cnpj}"},
        )
    catalogo: dict[str, str] = {
        codigo: nome for codigo, nome in conn.execute(text("SELECT codigo, nome FROM seguradoras"))
    }
    aliases_validos = {
        nome: codigo.strip() for nome, codigo in aliases.items() if codigo.strip() in catalogo
    }
    nomes = [(nome, codigo) for codigo, nome in catalogo.items()] + list(aliases_validos.items())
    id_lote = None
    if linhas and not dry_run:
        id_lote = conn.execute(
            text("""
            INSERT INTO cadastro_importacoes (tenant_id, fonte, arquivo_forms_sha256)
            VALUES (:t, 'forms', :hash) RETURNING id
        """),
            {"t": tenant_id, "hash": sha256(dados).digest()},
        ).scalar_one()
    lote = Lote(
        conn,
        tenant_id,
        Resumo(id_lote, dry_run, lidos_forms=len(linhas)),
        {normalizar(nome): codigo for nome, codigo in aliases_validos.items()},
        {normalizar(nome, palavras=True): codigo for nome, codigo in nomes},
    )
    for linha in linhas:
        lote.processar(linha)
    if id_lote:
        contagens = {
            k: v for k, v in asdict(lote.resumo).items() if k not in {"importacao_id", "dry_run"}
        }
        conn.execute(
            text("""
            UPDATE cadastro_importacoes SET resumo = CAST(:resumo AS jsonb)
            WHERE tenant_id = :t AND id = :id
        """),
            {"resumo": json.dumps(contagens), "t": tenant_id, "id": id_lote},
        )
        conn.execute(
            text("""
            INSERT INTO auditoria_cadastro (tenant_id, acao) VALUES (:t, 'importar_historico')
        """),
            {"t": tenant_id},
        )
    return lote


def _relatorio(lote: Lote, destino: Path, temporario: Path) -> None:
    registros = [{"fonte": "forms", **asdict(registro)} for registro in lote.registros]
    if destino.suffix.lower() == ".json":
        dados = {"resumo": asdict(lote.resumo), "itens": registros, "conferencia": lote.conferencia}
        temporario.write_text(
            json.dumps(dados, default=str, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return
    livro = Workbook()
    livro.remove(livro.worksheets[0])
    for titulo, linhas in (
        ("Resumo", [asdict(lote.resumo)]),
        ("Itens", registros),
        ("Conferência", lote.conferencia),
    ):
        aba = livro.create_sheet(titulo)
        if linhas:
            aba.append(list(linhas[0]))
        for linha in linhas:
            aba.append(
                [
                    json.dumps(v, ensure_ascii=False)
                    if isinstance(v, list)
                    else ""
                    if v is None
                    else str(v)
                    for v in linha.values()
                ]
            )
            for celula in aba[aba.max_row]:
                celula.data_type = "s"
    livro.save(temporario)


def importar_historico(
    url: str | None,
    tenant: str,
    forms: Path,
    mapa: Path,
    relatorio: Path,
    dry_run: bool,
) -> int:
    temporario: Path | None = None
    try:
        if (
            not url
            or relatorio.is_dir()
            or relatorio.resolve() in {forms.resolve(), mapa.resolve()}
        ):
            raise EntradaInvalida("configuracao_invalida")
        if relatorio.suffix.lower() not in {".json", ".xlsx"}:
            raise EntradaInvalida("relatorio_formato_invalido")
        colunas, aliases = _mapa(mapa)
        dados = forms.read_bytes()
        linhas = sorted(ler_linhas(dados, forms, colunas), key=lambda linha: linha.enviado_em)
        with NamedTemporaryFile(dir=relatorio.parent, prefix=".importacao-", delete=False) as arq:
            temporario = Path(arq.name)
        engine = create_engine(sqlalchemy_url(url), hide_parameters=True)
        try:
            with engine.begin() as conn:
                lote = _lote(conn, tenant, linhas, dados, aliases, dry_run)
                if lote is None:
                    print("tenant_inexistente", file=sys.stderr)
                    return 3
                _relatorio(lote, relatorio, temporario)
        finally:
            engine.dispose()
        temporario.replace(relatorio)
        print(json.dumps(asdict(lote.resumo), default=str))
        return 0
    except EntradaInvalida as erro:
        print(str(erro), file=sys.stderr)
        return 2
    except (OSError, ValueError, csv.Error, BadZipFile, InvalidFileException, KeyError, ParseError):
        print("arquivo_invalido_ou_inacessivel", file=sys.stderr)
        return 2
    except SQLAlchemyError:
        print("falha_banco", file=sys.stderr)
        return 4
    finally:
        if temporario is not None:
            temporario.unlink(missing_ok=True)
