"""Ações do núcleo Python, com arquivos privados e sem transporte externo instalado."""

import hashlib
import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any
from uuid import UUID

from metlife_bot.acompanhamento import acompanhar
from metlife_bot.assinaturas import ControleAssinaturas
from metlife_bot.diario import Diario
from metlife_bot.documentos import (
    TETO,
    ArquivoDocumento,
    ManifestoDocumentos,
    RequisitosDocumentais,
    conferir_documentos,
    ler_conferido,
)
from metlife_bot.envio import enviar_documentos
from metlife_bot.modelos import SnapshotMetlife
from metlife_bot.operacoes import gerar
from metlife_bot.previa import preparar
from metlife_bot.provisionamento import criar_rascunho, salvar_rascunho
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.cadastros.schemas import Documento
from app.publico.documentos import caminho_da_chave, raiz_uploads
from app.robos.metlife_fluxo import EXTERNAS, Complemento, PedidoAcao
from app.robos.previa import raiz_estado


def pasta_par(tenant: UUID, par: UUID) -> Path:
    raiz = raiz_estado().resolve() / "metlife"
    pasta = raiz / str(tenant) / str(par)
    # Componentes são UUIDs do banco, nunca texto livre da requisição.
    pasta.mkdir(parents=True, exist_ok=True, mode=0o700)
    if pasta.is_symlink() or pasta.resolve() != pasta:
        raise ValueError("caminho_recusado")
    os.chmod(pasta, 0o700)
    return pasta


class LeitorAnexos:
    def __init__(self, db: Session, tenant: UUID, pedido: UUID) -> None:
        self.db, self.tenant, self.pedido = db, tenant, pedido

    def ler(self, documento: Any, limite: int) -> bytes:
        if not 0 < limite <= TETO:
            raise ValueError("limite_invalido")
        meta = (
            self.db.execute(
                text(
                    "SELECT storage_chave,tamanho,encode(sha256,'hex') AS sha256,mime,situacao "
                    "FROM pedido_documentos WHERE tenant_id=:t AND pedido_id=:p AND id=:d"
                ),
                {"t": self.tenant, "p": self.pedido, "d": UUID(documento.id)},
            )
            .mappings()
            .one_or_none()
        )
        if (
            meta is None
            or meta["situacao"] != "ok"
            or meta["mime"] != "application/pdf"
            or meta["sha256"] != documento.sha256
            or meta["tamanho"] != documento.tamanho
        ):
            raise ValueError("documento_nao_autorizado")
        if not 0 < meta["tamanho"] <= limite:
            raise ValueError("tamanho_excedido")
        chave = str(meta["storage_chave"])
        if chave.partition("/")[0] != str(self.tenant):
            raise ValueError("caminho_recusado")
        caminho = caminho_da_chave(chave)
        if caminho.is_symlink() or caminho.resolve().parent != raiz_uploads().resolve() / str(
            self.tenant
        ):
            raise ValueError("caminho_recusado")
        with caminho.open("rb") as arquivo:
            dados = arquivo.read(limite + 1)
        if len(dados) != meta["tamanho"]:
            raise ValueError("integridade_divergente")
        return dados


def arquivos_selecionados(
    entrada: PedidoAcao,
    metas: list[Documento],
    cnpj: str,
) -> list[Any]:
    conhecidos = {d.id: d for d in metas}
    arquivos = []
    for ident, tipo in entrada.documentos.items():
        d = conhecidos.get(ident)
        esperado = d.tipo.removeprefix("metlife_") if d is not None else None
        if d is None or esperado != tipo:
            raise ValueError("documento_nao_autorizado")
        arquivos.append(
            ArquivoDocumento(
                id=str(d.id),
                tipo=tipo,
                arquivo=str(d.id) + ".pdf",
                mime=d.mime,
                tamanho=d.tamanho,
                sha256=d.sha256,
                situacao=d.situacao,
                # Não inferir titularidade pelo pedido: declaração bancária exige revisão própria.
                titular_cnpj=cnpj
                if entrada.titularidade_bancaria_conferida and tipo == "comprovante_bancario"
                else None,
            )
        )
    return arquivos


class Executor:
    def __init__(
        self, pasta: Path, leitor: Any, *, portais_locais: dict[str, Any] | None = None
    ) -> None:
        self.pasta, self.leitor = pasta, leitor
        # Injeção restrita ao código de testes; o worker instalado nunca fornece transportes.
        self.portais_locais = portais_locais

    def executar(
        self,
        entrada: PedidoAcao,
        snapshot: Any,
        complemento: Complemento,
        metas: list[Documento],
        revisor: UUID,
        remetente: str,
        trabalho: UUID,
        destinatario: str | None = None,
    ) -> dict[str, Any]:
        if entrada.acao in EXTERNAS and self.portais_locais is None:
            raise ValueError("homologacao_metlife_pendente")
        if entrada.versao_fonte != snapshot.versao:
            raise ValueError("hash_divergente")
        if entrada.acao == "gerar":
            diario = Diario(self.pasta / "diario.sqlite")
            original_path = self.pasta / "snapshot-original.json"
            if original_path.exists():
                salvo = SnapshotMetlife.model_validate_json(
                    original_path.read_text(encoding="utf-8")
                )
                if salvo != snapshot:
                    raise ValueError("snapshot_divergente")
            else:
                gravar_snapshot_original(self.pasta, snapshot)
            assert self.portais_locais is not None
            resultado = gerar(
                snapshot, preparar(snapshot).hash, diario, self.portais_locais["gerar"], self.pasta
            )
            saida = asdict(resultado)
            if resultado.pdf_disponivel:
                conteudo = (self.pasta / (resultado.operation_id + ".pdf")).read_bytes()
                salvar_rascunho(self.pasta / (str(trabalho) + ".pdf"), conteudo)
                saida.update(
                    arquivo_tipo="pdf",
                    tamanho=len(conteudo),
                    arquivo_sha256=hashlib.sha256(conteudo).hexdigest(),
                )
            return dict(saida)
        arquivos = arquivos_selecionados(entrada, metas, str(snapshot.dados_pj["PJ_cnpj"]))
        # Mesmo antes do formulário existir, a validação dos PDFs do CRM é útil.
        if entrada.acao == "validar_documentos":
            pendencias = []
            for arquivo in arquivos:
                try:
                    ler_conferido(arquivo, self.leitor, TETO)
                except (ValueError, OSError):
                    pendencias.append({"campo": arquivo.tipo, "codigo": "documento_invalido"})
            if not arquivos:
                pendencias.append({"campo": "documentos", "codigo": "documentos_ausentes"})
            if not (self.pasta / "snapshot-original.json").is_file():
                pendencias.append({"campo": "formulario", "codigo": "formulario_original_pendente"})
                return {"situacao": "documentacao_pendente", "pendencias": pendencias}
            if pendencias:
                return {"situacao": "documentacao_pendente", "pendencias": pendencias}
        original_path = self.pasta / "snapshot-original.json"
        if not original_path.is_file():
            raise ValueError("formulario_original_pendente")
        original = SnapshotMetlife.model_validate_json(original_path.read_text(encoding="utf-8"))
        if (original.tenant_id, original.par_id, original.pedido_id) != (
            snapshot.tenant_id,
            snapshot.par_id,
            snapshot.pedido_id,
        ):
            raise ValueError("identidade_divergente")
        for campo in ("dados_pj", "controladores", "aceite_metlife", "config"):
            if getattr(original, campo) != getattr(snapshot, campo):
                raise ValueError("snapshot_divergente")
        atuais = {str(d.id): (d.sha256, d.situacao) for d in metas}
        if any(atuais.get(d.id) != (d.sha256, "ok") for d in original.documentos):
            raise ValueError("snapshot_divergente")
        diario = Diario(self.pasta / "diario.sqlite")
        controle = ControleAssinaturas(diario)
        if entrada.acao == "acompanhar":
            assert self.portais_locais is not None
            consulta = acompanhar(original, diario, self.portais_locais["acompanhar"])
            return {
                "situacao": "consulta_registrada",
                "consulta_id": consulta.id,
                "classificacao": consulta.classificacao,
            }
        if entrada.acao == "rascunho_provisionamento":
            dados = criar_rascunho(original, diario, remetente, destinatario)
            salvar_rascunho(self.pasta / (str(trabalho) + ".eml"), dados)
            return {
                "situacao": "rascunho_criado",
                "arquivo_tipo": "eml",
                "arquivo_sha256": hashlib.sha256(dados).hexdigest(),
                "tamanho": len(dados),
            }
        if entrada.acao == "revogar_assinatura":
            controle.revogar(
                str(entrada.registro_assinatura),
                revisor_id=revisor,
                tenant_id=original.tenant_id,
                par_id=original.par_id,
            )
            return {"situacao": "assinatura_revogada"}
        op = diario.consultar(original.tenant_id, original.par_id)
        if op is None or not op.pdf_sha256:
            raise ValueError("formulario_original_pendente")
        manifesto = ManifestoDocumentos(
            tenant_id=original.tenant_id,
            par_id=original.par_id,
            pedido_id=original.pedido_id,
            snapshot_hash=preparar(original).hash,
            protocolo=op.protocolo,
            original_pdf_sha256=op.pdf_sha256,
            documentos=arquivos,
            optou_contribuicao_sindical=complemento.optou_contribuicao_sindical,
        )
        if entrada.acao == "confirmar_assinaturas":
            registro = controle.confirmar(
                original,
                manifesto,
                self.leitor,
                revisor_id=revisor,
                signatarios=entrada.signatarios,
            )
            return {"situacao": "assinatura_confirmada", "registro_assinatura": registro.id}
        if entrada.acao == "enviar_documentos":
            assert self.portais_locais is not None
            requisitos = RequisitosDocumentais(
                versao="simulado", homologado=True, permitir_consolidacao=True
            )
            from metlife_bot.envio import preparar_lote

            lote = preparar_lote(original, manifesto, requisitos, self.leitor, controle)
            return dict(
                asdict(
                    enviar_documentos(
                        original,
                        manifesto,
                        requisitos,
                        self.leitor,
                        controle,
                        self.portais_locais["enviar_documentos"],
                        lote.hash,
                    )
                )
            )
        faltas = conferir_documentos(
            original,
            manifesto,
            RequisitosDocumentais(versao="metlife-crm-v1", homologado=False),
            self.leitor,
            controle,
        )
        return {
            "situacao": "documentacao_pendente" if faltas else "documentacao_pronta",
            "pendencias": [p.model_dump() for p in faltas],
        }


def gravar_snapshot_original(pasta: Path, snapshot: Any) -> None:
    """Ponto de integração futuro da geração: arquivo exclusivo antes do primeiro efeito."""
    dados = json.dumps(snapshot.model_dump(mode="json"), sort_keys=True).encode()
    salvar_rascunho(pasta / "snapshot-original.json", dados)
