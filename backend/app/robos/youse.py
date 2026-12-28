"""uv run python -m app.robos.youse [--uma-vez] [--intervalo S]  (spec 038)

Worker do robô Youse, no padrão da Suhai (fila robo_execucoes, lease, prévia com hash, aprovação do
gestor, intenção em COMMIT próprio). Operador (crm_owner, MIGRATION_DATABASE_URL). Trabalha numa aba
própria do Chrome da vistoria (spec 030), já logado na Youse: nunca digita senha, nunca resolve
captcha e só fecha a aba que abriu.
O laço só mexe na fila e no canário com a trava do Chrome (spec 059).

1. preparar: confere bloqueios, dados e documentos ANTES de abrir a aba; consulta o CNPJ, preenche
   o formulário, marca e confere as caixas de aceite `term` e `policy` (registrando na prévia),
   lê de volta e PARA antes de "PRÓXIMO". A rota só deixa sair consulta GraphQL e a renovação da
   sessão: toda mutation, todo upload e qualquer outro POST ou PUT são abortados.
   Qualquer outro termo desconhecido na tela para em `termo_na_tela` (regra 6). Captcha nunca é
   resolvido e o envio real segue bloqueado.
2. finalizar (aprovação do gestor): refaz o preenchimento e o hash; a barreira fica na rede: compara
   as variáveis de indicateBroker com a prévia, grava a intenção (COMMIT próprio) e só então deixa
   sair, uma única vez. O id da corretora criada é gravado na hora e os três documentos sobem.
   Documento que falha = faltam_documentos: a nova tentativa só anexa, nunca cria de novo.
   Resposta incerta: consulta o CNPJ e procura na lista inteira da Youse; não achou =
   envio_indeterminado.
3. canário (1x por dia útil): abre a página e confere sessão e campos; não digita nem clica.

O log leva só ids, situação, motivo e passo: nunca valores de campo, corpo de requisição, CNPJ,
e-mail ou telefone.
"""

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import (
    FilePayload,
    Locator,
    Page,
    Request,
    Response,
    Route,
    sync_playwright,
)
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.cadastros.drive_legados import _CDP, FalhaDrive, _garantir_chrome
from app.cadastros.listas import CAMPO_SENHA, FalhaLista, sem_login, trava_chrome
from app.cadastros.vistoria import _PORTAL
from app.publico.documentos import EXTENSAO_DO_MIME, caminho_da_chave
from app.robos import avisos, batimento, configurar_logs, historico
from app.robos import excelsior as base
from app.robos import finalizar as fin
from app.robos.batimento import bater
from app.robos.conexao import abrir_engine
from app.robos.diagnostico import Falha
from app.robos.mapfre import limpar_anexos, pasta_anexos
from app.robos.previa import (
    LOCAIS,
    UrlRecusada,
    _do_dominio,
    caminhos_prints,
    limpar_prints,
    pasta_prints,
    pode_requisitar,
    previa_sha256,
    validar_url,
)
from app.robos.suhai import (
    MUTATION,
    AgendaCanario,
    Anexo,
    _corpo,
    _digitos,
    _previa_aprovada,
    _sem_acento,
    anexos_guardados,
    dados_sha256_atual,
    guardar_anexos,
    responsavel,
)
from app.settings import get_settings

log = logging.getLogger(__name__)

SEGURADORA = "youse"
LEASE_SEGUNDOS = 900
CADASTRO = "/corretoras/cadastro"
ESPERA_PAGINA_MS = 30_000
ESPERA_CAMPO_MS = 10_000
ESPERA_ENVIO_MS = 60_000
ESPERA_UPLOAD_MS = 120_000
DEPOIS_DA_FALHA_S = 15.0  # para os outros arquivos, já a caminho, terminarem
VIEWPORT = {"width": 1280, "height": 900}
CRIAR = "indicateBroker"
DOCUMENTO = "createBrokerDocumentUpload"
LER_DOCUMENTO = "createRegistrationDocumentDownload"  # a página confere o que já foi enviado
CONSULTA_CNPJ = "queryCnpjValidator"
# resposta da consulta do CNPJ -> motivo no catálogo
RECUSAS = {
    "document_already_registered": "ja_cadastrado",
    "document_unavailable_on_susep": "susep_suspensa",
    "document_not_found_or_invalid": "susep_nao_encontrada",
    "failed_to_fetch_data_in_susep": "susep_fora",
    "registration_refused": "cadastro_negado",
}
INSCRICAO_ESTADUAL = "ISENTO"  # decisão 1
OPERACAO_PADRAO = "001"  # "01 - Conta Corrente"
CAIXA = "104"
# A Youse exige o dígito da agência; nestes bancos ele não existe e vai "0". Banco fora da lista
# para e avisa: pode ser só um dado que faltou no pedido.
SEM_DIGITO_AGENCIA = frozenset({"748"})  # Sicredi
# tipo do documento no CRM -> fileName da atividade na Youse
DOCUMENTOS = {
    "cartao_cnpj": "cnpj_registration_proof",
    "comprovante_susep": "susep_certificate",
    "contrato_social": "operating_agreement",
}


@dataclass(frozen=True)
class Campo:
    etapa: str
    campo: str  # nome na prévia
    tipo: str  # texto | digitos | select | radio
    nomes: tuple[str, ...]  # atributo name: o da tela e o do formulário podem diferir
    caminho: str  # onde vai nas variáveis de indicateBroker


def _endereco(etapa: str, prefixo: str, tela: str, caminho: str) -> tuple[Campo, ...]:
    uf = "commercalAddressState" if tela == "commercialAddress" else f"{tela}State"  # erro do site
    return tuple(
        Campo(etapa, f"{prefixo}{campo}", tipo, (nome, f"{tela}.{chave}"), f"{caminho}.{chave}")
        for campo, tipo, nome, chave in (
            ("cep", "digitos", f"{tela}Cep", "zipCode"),
            ("logradouro", "texto", f"{tela}Street", "street"),
            ("numero", "texto", f"{tela}Number", "number"),
            ("complemento", "texto", f"{tela}Complement", "complement"),
            ("bairro", "texto", f"{tela}Neighborhood", "neighborhood"),
            ("cidade", "texto", f"{tela}City", "city"),
            ("uf", "select", uf, "state"),
        )
    )


def _c(etapa: str, campo: str, tipo: str, *nomes: str, caminho: str = "") -> Campo:
    return Campo(etapa, campo, tipo, nomes, caminho or nomes[-1])


CADASTRAIS = (
    _c("cadastrais", "cnpj", "digitos", "documentNumber"),
    _c("cadastrais", "susep", "digitos", "regulatoryCode"),  # o portal preenche e trava
    _c("cadastrais", "razao_social", "texto", "name"),  # o portal preenche e trava
    _c("cadastrais", "email", "texto", "commercialEmail"),
    _c("cadastrais", "inscricao_estadual", "texto", "stateTaxId"),
    _c("cadastrais", "inscricao_municipal", "texto", "municipalTaxId"),
    _c("cadastrais", "simples", "radio", "optedNationalSimple", caminho="basic.optedNationalSimple"),  # noqa: E501
    _c("cadastrais", "porte", "radio", "companyType"),
    _c("cadastrais", "aliquota_simples", "texto", "nationalSimpleTaxRate", caminho="basic.nationalSimpleTaxRate"),  # noqa: E501
)  # fmt: skip
DEMAIS = (
    _c("administrador", "administrador_nome", "texto", "responsible.name"),
    _c("administrador", "administrador_email", "texto", "responsible.email"),
    _c("administrador", "administrador_telefone", "digitos", "responsible.phone1"),
    _c("responsavel_legal", "responsavel_nome", "texto", "basic.legalResponsible.name"),
    _c("responsavel_legal", "responsavel_email", "texto", "basic.legalResponsible.email"),
    _c("responsavel_legal", "responsavel_telefone", "digitos", "basic.legalResponsible.phone"),
    _c("banco", "banco", "select", "bank", "bank.bank"),
    _c("banco", "agencia", "digitos", "bankAgency", "bank.agency"),
    _c("banco", "agencia_digito", "digitos", "bankAgencyDigit", "bank.agencyDigit"),
    _c("banco", "conta", "digitos", "bankAccount", "bank.account"),
    _c("banco", "digito", "digitos", "bankAccountDigit", "bank.accountDigit"),
    _c("banco", "operacao", "select", "bank.operation"),
    *_endereco("endereco_comercial", "comercial_", "commercialAddress", "basic.commercialAddress"),
    *_endereco("endereco_fiscal", "fiscal_", "address", "address"),
    _c("relacionamento", "relacionamento", "radio", "hasRelationship"),
    _c("relacionamento", "relacionamento_tipo", "texto", "relationships.0.type", caminho="basic.relationships.0.type"),  # noqa: E501
    _c("relacionamento", "relacionamento_nome", "texto", "relationships.0.name", caminho="basic.relationships.0.name"),  # noqa: E501
    _c("relacionamento", "relacionamento_area", "texto", "relationships.0.jobPosition", caminho="basic.relationships.0.jobPosition"),  # noqa: E501
)  # fmt: skip
CAMPOS = CADASTRAIS + DEMAIS
POR_CAMPO = {c.campo: c for c in CAMPOS}
DO_PORTAL = frozenset({"susep", "razao_social"})
TERMOS = ("term", "policy")

Valores = dict[str, str | None]  # None = não se aplica; não entra na prévia
Previa = list[dict[str, Any]]


class Faltam(base.Parada):
    """Dado que falta no pedido, com os NOMES dos campos (nunca valores)."""

    def __init__(self, campos: list[str]) -> None:
        super().__init__("revisao_manual", "faltam_dados")
        self.campos = campos


# --- regras puras (sem navegador nem banco) ---


def _telefone(valor: Any) -> str | None:
    d = _digitos(valor)
    if len(d) in (12, 13) and d.startswith("55"):
        d = d[2:]
    return d if len(d) in (10, 11) else None


def conferir_antes(
    snap: dict[str, Any], status: str, erros: list[base.Parada] | None = None
) -> None:
    if snap["par"]["seguradora"] != SEGURADORA:
        base.registrar_parada(erros, base.Parada("bloqueado", "seguradora_sem_robo"))
    if status != "pronto_para_envio":
        base.registrar_parada(erros, base.Parada("bloqueado", "status_invalido"))
    if not (snap.get("aceite") or {}).get("ciencia"):
        base.registrar_parada(erros, base.Parada("bloqueado", "sem_aceite"))
    if (snap.get("pedido") or {}).get("duplicado_de"):
        base.registrar_parada(erros, base.Parada("bloqueado", "duplicado"))
    if snap["pedido"].get("relacao_youse") is None:  # o robô nunca supõe "não" (decisão 3)
        base.registrar_parada(
            erros, base.Parada("revisao_manual", "sem_relacionamento", ["relacao_youse"])
        )


def montar_valores(snap: dict[str, Any], *, erros: list[base.Parada] | None = None) -> Valores:
    """Os valores de cada campo, só a partir do snapshot. Qualquer falta para aqui."""
    p = snap["pedido"]
    b = dict(snap.get("bancario") or {})
    if _digitos(b.get("banco_codigo")).zfill(3) in SEM_DIGITO_AGENCIA:
        b["agencia_digito"] = str(b.get("agencia_digito") or "").strip() or "0"
    resp = responsavel(snap) or {}
    faltam = [
        chave
        for chave in (
            *("cnpj", "susep", "razao_social", "email", "inscricao_municipal", "contato_nome"),
            *("cep", "logradouro", "numero", "bairro", "cidade", "uf"),
        )
        if not str(p.get(chave) or "").strip()
    ]
    faltam += [
        chave
        for chave in ("banco_codigo", "agencia", "agencia_digito", "conta", "digito")
        if not str(b.get(chave) or "").strip()
    ]
    if not resp:
        faltam.append("socio_responsavel")
    else:
        faltam += [f"socio_{k}" for k in ("nome", "email") if not str(resp.get(k) or "").strip()]
        if _telefone(resp.get("celular")) is None:
            faltam.append("socio_celular")
    admin = _telefone(p.get("telefone")) or _telefone(p.get("whatsapp"))
    if admin is None:
        faltam.append("telefone")
    if p.get("simples") is None:
        faltam.append("simples")
    elif p["simples"] and p.get("aliquota_iss") is None:
        faltam.append("aliquota_iss")
    if p.get("relacao_youse"):
        faltam += [
            k
            for k in ("relacao_youse_tipo", "relacao_youse_nome", "relacao_youse_area")
            if not str(p.get(k) or "").strip()
        ]
    if faltam:
        base.registrar_parada(erros, Faltam(faltam))
    aliquota = 0.0
    if p.get("simples") and p.get("aliquota_iss") is not None:
        try:
            aliquota = float(p["aliquota_iss"])
        except (ValueError, TypeError):
            base.registrar_parada(
                erros, base.Parada("revisao_manual", "aliquota_fora_da_faixa", ["aliquota_iss"])
            )
        else:
            if not 2 <= aliquota <= 5:
                base.registrar_parada(
                    erros,
                    base.Parada("revisao_manual", "aliquota_fora_da_faixa", ["aliquota_iss"]),
                )
    # Os dígitos da conta e da agência só aceitam números.
    digitos_invalidos = [
        k for k in ("agencia_digito", "digito") if b.get(k) and not str(b[k]).isdigit()
    ]
    if digitos_invalidos:
        base.registrar_parada(
            erros, base.Parada("revisao_manual", "digito_conta_x", digitos_invalidos)
        )
    banco, agencia, conta = (_digitos(b.get(k)) for k in ("banco_codigo", "agencia", "conta"))
    if banco.zfill(3) == CAIXA:  # o pedido não guarda se é corrente (003) ou poupança (022)
        base.registrar_parada(
            erros, base.Parada("revisao_manual", "caixa_operacao", ["banco_codigo"])
        )
    fora_do_formato = [
        k
        for k, numero, teto in (("agencia", agencia, 4), ("conta", conta, 20))
        if b.get(k) and not 1 <= len(numero) <= teto
    ]
    if fora_do_formato:
        base.registrar_parada(
            erros, base.Parada("revisao_manual", "conta_fora_do_formato", fora_do_formato)
        )
    if erros:
        return {}
    v: Valores = {
        "cnpj": _digitos(p["cnpj"]),
        "susep": _digitos(p["susep"]),
        "razao_social": str(p["razao_social"]).strip(),
        "email": str(p["email"]).strip(),
        "inscricao_estadual": INSCRICAO_ESTADUAL,
        "inscricao_municipal": str(p["inscricao_municipal"]).strip(),
        "simples": "true" if p["simples"] else "false",
        "porte": "me" if p["simples"] else None,  # MEI teria alíquota 0
        "aliquota_simples": f"{aliquota:.2f}".rstrip("0").rstrip(".") if p["simples"] else None,
        "administrador_nome": str(p["contato_nome"]).strip(),
        "administrador_email": str(p["email"]).strip(),
        "administrador_telefone": admin,
        "responsavel_nome": str(resp["nome"]).strip(),
        "responsavel_email": str(resp["email"]).strip(),
        "responsavel_telefone": _telefone(resp["celular"]),
        "banco": banco.zfill(3),
        "agencia": agencia,
        "agencia_digito": str(b["agencia_digito"]),
        "conta": conta,
        "digito": str(b["digito"]),
        "operacao": OPERACAO_PADRAO,
        "relacionamento": "true" if p["relacao_youse"] else "false",
    }
    for k in ("tipo", "nome", "area"):
        v[f"relacionamento_{k}"] = (
            str(p[f"relacao_youse_{k}"]).strip() if p["relacao_youse"] else None
        )
    for prefixo in ("comercial_", "fiscal_"):
        for chave in ("logradouro", "numero", "bairro", "cidade", "uf"):
            v[f"{prefixo}{chave}"] = str(p[chave]).strip()
        v[f"{prefixo}cep"] = _digitos(p["cep"])
        # sem complemento é "": o CEP pode trazer um, e o que vai precisa estar na prévia
        v[f"{prefixo}complemento"] = str(p.get("complemento") or "").strip()
    return v


def _igual(tipo: str, lido: Any, previsto: Any) -> bool:
    if tipo == "digitos":
        return _digitos(lido) == _digitos(previsto)
    return str("" if lido is None else lido).strip() == str(previsto).strip()


def conferir_leitura(previa: Previa, valores: Valores) -> None:
    """O que a página mostra precisa ser o que o robô quis pôr. Nome da corretora, logradouro e
    bairro podem vir do portal (SUSEP e CEP) com outra grafia: valem os da tela, na prévia."""
    aceites = [(i["campo"], i["valor"]) for i in previa if i["campo"] in TERMOS]
    if aceites != [(nome, True) for nome in TERMOS]:
        raise base.Parada("revisao_manual", "formulario_mudou")
    for item in previa:
        if item["campo"] in TERMOS:
            continue
        campo, lido, previsto = item["campo"], item["valor"], valores[item["campo"]]
        if campo == "susep":
            if _digitos(lido).lstrip("0") != _digitos(previsto).lstrip("0"):
                raise base.Parada("revisao_manual", "susep_divergente")
        elif campo.endswith(("_cidade", "_uf")):
            if _sem_acento(lido) != _sem_acento(previsto):
                raise base.Parada("revisao_manual", "endereco_divergente")
        elif campo == "razao_social" or campo.endswith(("_logradouro", "_bairro")):
            if not str(lido).strip():
                raise base.Parada("revisao_manual", "formulario_mudou")
        elif not _igual(POR_CAMPO[campo].tipo, lido, previsto):
            raise base.Parada("revisao_manual", "formulario_mudou")


def _no_caminho(dados: Any, caminho: str) -> Any:
    for parte in caminho.split("."):
        if isinstance(dados, list) and parte.isdigit() and int(parte) < len(dados):
            dados = dados[int(parte)]
        elif isinstance(dados, dict):
            dados = dados.get(parte)
        else:
            return None
    return dados


def divergencias(variaveis: Any, previa: Previa) -> list[str]:
    """Barreira: nomes dos campos de indicateBroker que não conferem com a prévia aprovada."""
    if not isinstance(variaveis, dict):
        return ["variaveis"]
    erradas = []
    previstos = {i["campo"]: i["valor"] for i in previa if i["campo"] in POR_CAMPO}
    for campo, previsto in previstos.items():
        definicao = POR_CAMPO[campo]
        enviado = _no_caminho(variaveis, definicao.caminho)
        if campo == "porte":
            continue  # só da tela: o que vale para a Youse é a alíquota
        if campo == "relacionamento":
            relacoes = _no_caminho(variaveis, "basic.relationships")
            ok = isinstance(relacoes, list) and len(relacoes) == (1 if previsto == "true" else 0)
        elif campo == "simples":
            ok = enviado is (previsto == "true")
        elif campo.endswith("_telefone"):
            ok = _digitos(enviado) == "55" + _digitos(previsto)
        else:
            ok = _igual(definicao.tipo, enviado, previsto)
        if not ok:
            erradas.append(campo)
    if "simples" in previstos and previstos["simples"] == "false":
        if str(_no_caminho(variaveis, "basic.nationalSimpleTaxRate") or "0") != "0":
            erradas.append("aliquota_simples")
    return erradas


# --- rede (a barreira) ---


# textos (que podem ter "#", chaves e "mutation" dentro) ou comentários do GraphQL
TEXTO_OU_COMENTARIO = re.compile(r'"""(?:\\"""|[\s\S])*?"""|"(?:\\.|[^"\\\r\n])*"|#[^\r\n]*')
CAMINHO_SESSAO = re.compile(r"/(?:token|refresh|refresh[-_]token)/?$")
CHAVES_SESSAO = frozenset({"grant_type", "refresh_token", "client_id", "scope"})
# a sessão do portal é do Cognito: só este endereço, este alvo e estas chaves
COGNITO = "cognito-idp.sa-east-1.amazonaws.com"
ALVO_COGNITO = "AWSCognitoIdentityProviderService.InitiateAuth"
CHAVES_COGNITO = frozenset({"ClientId", "AuthFlow", "AuthParameters"})
PARAMETROS_COGNITO = frozenset({"REFRESH_TOKEN", "DEVICE_KEY"})


def _sem_comentarios(query: str) -> str:
    return TEXTO_OU_COMENTARIO.sub(lambda m: " " if m[0].startswith("#") else '""', query)


def _so_consulta(query: str) -> bool:
    """True só quando cada definição do documento é query ou fragment. Vale a primeira palavra
    fora de chaves e parênteses, então diretiva ou comentário não escondem uma mutation."""
    tipos: list[str] = []
    fora, nivel = "", 0
    for c in _sem_comentarios(query):
        if c in "({[":
            if c == "{" and nivel == 0:
                palavra = re.search(r"\w+", fora)
                tipos.append(palavra[0] if palavra else "query")
                fora = ""
            nivel += 1
        elif c in ")}]":
            nivel -= 1
            if nivel < 0:
                return False
        elif nivel == 0:
            fora += c
    sobra = nivel != 0 or fora.strip(" \t\r\n,")
    return "query" in tipos and set(tipos) <= {"query", "fragment"} and not sobra


def _renova_no_cognito(request: Request) -> bool:
    """InitiateAuth que só troca o token de renovação; login e qualquer chave a mais não passam."""
    partes = urlsplit(request.url)
    if (partes.scheme, partes.path, partes.query) != ("https", "/", ""):
        return False
    if request.headers.get("x-amz-target") != ALVO_COGNITO:
        return False
    texto, corpo = _corpo(request)
    if not isinstance(corpo, dict) or corpo.keys() != CHAVES_COGNITO:
        return False
    parametros = corpo["AuthParameters"]
    if not isinstance(parametros, dict) or not parametros.keys() <= PARAMETROS_COGNITO:
        return False
    # chave repetida some no dict, mas iria na requisição
    chaves: list[str] = []
    json.loads(texto, object_pairs_hook=lambda pares: chaves.extend(k for k, _ in pares))
    return (
        len(chaves) == len(corpo) + len(parametros)
        and corpo["AuthFlow"] == "REFRESH_TOKEN_AUTH"
        and isinstance(corpo["ClientId"], str)
        and isinstance(parametros.get("REFRESH_TOKEN"), str)
        # o portal manda DEVICE_KEY null quando o aparelho não está registrado
        and isinstance(parametros.get("DEVICE_KEY"), str | None)
    )


def _renova_sessao(request: Request) -> bool:
    """POST da Youse ou do Cognito dela que só troca o token: nenhum dado cabe nele, nem no
    endereço."""
    partes = urlsplit(request.url)
    if partes.netloc == COGNITO:
        return _renova_no_cognito(request)
    host = (partes.hostname or "").lower()
    if not (host in LOCAIS or _do_dominio(host, "youse.com.br")):
        return False
    if partes.query or not CAMINHO_SESSAO.search(partes.path):
        return False
    texto, corpo = _corpo(request)
    if not texto:
        return True  # renovação pelo cookie
    if corpo is None:
        campos = dict(parse_qsl(texto, keep_blank_values=True))
        corpo = campos if len(campos) == texto.count("&") + 1 else None
    return (
        isinstance(corpo, dict)
        and corpo.keys() <= CHAVES_SESSAO
        and all(isinstance(v, str) for v in corpo.values())
        and corpo.get("grant_type") == "refresh_token"
    )


def operacao(request: Request) -> str | None:
    """Classe de uma requisição pelo corpo, em qualquer host.

    None = não escreve; 'consulta' = query GraphQL; CRIAR, DOCUMENTO e LER_DOCUMENTO = a mutation
    com só esse campo; 'mutation' = qualquer outra, ou GraphQL que não dá para classificar;
    'arquivo' = PUT, multipart ou corpo que não é texto; 'outro' = POST sem GraphQL."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return None
    tipo = (request.headers.get("content-type") or "").lower()
    if request.method != "POST" or tipo.startswith("multipart/"):
        return "arquivo"
    texto, corpo = _corpo(request)
    if texto == "?":
        return "arquivo"
    itens = corpo if isinstance(corpo, list) else [corpo]
    consultas = [str(i.get("query") or "") if isinstance(i, dict) else "" for i in itens]
    if MUTATION.search(texto) or any(c and not _so_consulta(c) for c in consultas):
        for nome in (CRIAR, DOCUMENTO, LER_DOCUMENTO):
            # [nome da operação, único campo chamado]
            chamados = re.findall(r"(\w+)\s*\(", _sem_comentarios(consultas[0]))
            if len(itens) == 1 and chamados[1:] == [nome]:
                return nome
        return "mutation"
    if any(consultas):
        return "consulta" if all(consultas) else "mutation"
    if any(isinstance(i, dict) and {"operationName", "extensions"} & i.keys() for i in itens):
        return "mutation"
    return "outro"


def _leitura_liberada(request: Request, classe: str | None, app_env: str) -> bool:
    """O que sai em qualquer etapa: leitura e a renovação da sessão."""
    if not pode_requisitar(request.url, app_env):
        return False
    return classe in (None, "consulta") or (classe == "outro" and _renova_sessao(request))


def _guarda_de_leitura(app_env: str) -> Callable[[Route], None]:
    def guarda(route: Route) -> None:
        classe = operacao(route.request)
        if _leitura_liberada(route.request, classe, app_env):
            route.continue_()
        else:
            if classe in ("mutation", "arquivo", CRIAR, DOCUMENTO):
                log.info("robô youse: %s barrada antes do envio", classe)
            route.abort()

    return guarda


# --- página ---

AbrirAba = Callable[[], AbstractContextManager[Page]]


@contextmanager
def aba_logada() -> Iterator[Page]:
    """Aba própria no Chrome da vistoria (perfil já logado). Só ela é fechada no fim."""
    try:
        _garantir_chrome()
    except (FalhaDrive, OSError, subprocess.SubprocessError):
        raise base.Parada("revisao_manual", "navegador_fora") from None
    with sync_playwright() as pw:
        try:
            navegador = pw.chromium.connect_over_cdp(_CDP, timeout=15_000)
            page = navegador.contexts[0].new_page()
        except (PlaywrightError, IndexError):
            raise base.Parada("revisao_manual", "navegador_fora") from None
        try:
            yield page
        finally:
            page.close()


def _tela_login(page: Page) -> bool:
    return sem_login(page.url) or (not page.is_closed() and page.locator(CAMPO_SENHA).count() > 0)


def _conferir_login(page: Page) -> None:
    if _tela_login(page):
        raise base.Parada("bloqueado", "sem_login")


def _ir(page: Page, url: str) -> None:
    resposta = page.goto(url, wait_until="domcontentloaded", timeout=ESPERA_PAGINA_MS)
    _conferir_login(page)
    if resposta and resposta.status == 401:
        raise base.Parada("bloqueado", "sem_login")
    if resposta and resposta.status >= 400:
        raise base.Parada("revisao_manual", "site_fora")
    # requisições de um service worker escapariam da rota
    if page.evaluate("() => Boolean(navigator.serviceWorker?.controller)"):
        raise base.Parada("revisao_manual", "requisicao_inesperada")


def _esperar(page: Page, alvo: Locator, motivo: str = "formulario_mudou") -> None:
    try:
        alvo.wait_for(state="visible", timeout=ESPERA_CAMPO_MS)
    except PlaywrightTimeout:
        _conferir_login(page)  # a sessão pode cair depois de a página abrir
        raise base.Parada("revisao_manual", motivo) from None


def _caixa(page: Page, campo: Campo) -> Locator:
    return page.locator(", ".join(f'[name="{n}"]' for n in campo.nomes))


def _uma_caixa(page: Page, campo: Campo) -> Locator:
    caixa = _caixa(page, campo)
    if caixa.count() != 1:
        raise base.Parada("revisao_manual", "formulario_mudou")
    return caixa


def abrir(page: Page, portal: str) -> None:
    _ir(page, portal + CADASTRO)
    _esperar(page, _caixa(page, POR_CAMPO["cnpj"]))


def _abrir_para_preencher(page: Page, portal: str) -> None:
    try:
        abrir(page, portal)
    except base.Parada as erro:
        if erro.motivo == "sem_login":
            # O endpoint de login não foi confirmado. A guarda continua fechada.
            log.warning("robô youse: login automático bloqueado (login_endpoint_desconhecido)")
        raise


def _fotografar_final(page: Page) -> None:
    try:
        if not page.is_closed() and not _tela_login(page):
            historico.fotografar_final(page)
    except PlaywrightError:
        pass


def _dados(resposta: Response, campo: str) -> Any:
    if resposta.status == 401:
        raise base.Parada("bloqueado", "sem_login")
    try:
        corpo = resposta.json()
        return corpo["data"][campo] if not corpo.get("errors") else None
    except (PlaywrightError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _da_operacao(nome: str, pagina: int | None = None) -> Callable[[Response], bool]:
    def confere(resposta: Response) -> bool:
        corpo = _corpo(resposta.request)[1] if resposta.request.method == "POST" else None
        if not isinstance(corpo, dict) or corpo.get("operationName") != nome:
            return False
        return pagina is None or (corpo.get("variables") or {}).get("number") == pagina

    return confere


def _disponibilidade(page: Page, cnpj: str) -> Any:
    """Digitar o CNPJ só consulta a disponibilidade; não cria rascunho."""
    with page.expect_response(_da_operacao(CONSULTA_CNPJ), timeout=ESPERA_PAGINA_MS) as evento:
        _uma_caixa(page, POR_CAMPO["cnpj"]).fill(cnpj)
    return _dados(evento.value, "partnerDocumentAvailability")


def consultar_cnpj(page: Page, cnpj: str) -> None:
    dados = _disponibilidade(page, cnpj)
    if not isinstance(dados, dict):
        raise base.Parada("revisao_manual", "susep_fora")
    if dados.get("available") is not True:
        raise base.Parada("revisao_manual", RECUSAS.get(str(dados.get("reason")), "tela"))


def _radio(page: Page, campo: Campo, valor: str) -> None:
    opcao = page.locator(f'input[name="{campo.nomes[0]}"][value="{valor}"]')
    if opcao.count() != 1:
        raise base.Parada("revisao_manual", "formulario_mudou")
    if not opcao.is_checked():
        opcao.check(force=True)  # o rádio do site fica escondido sob o desenho


def _por(page: Page, campo: Campo, valor: str) -> None:
    if campo.tipo == "radio":
        _radio(page, campo, valor)
        return
    caixa = _uma_caixa(page, campo)
    if not caixa.is_enabled():  # preenchido e travado pelo portal: a leitura confere
        return
    if campo.tipo == "select":
        if caixa.evaluate("e => e.tagName") != "SELECT":
            raise base.Parada("revisao_manual", "formulario_mudou")
        try:
            caixa.locator(f'option[value="{valor}"]').wait_for(
                state="attached", timeout=ESPERA_CAMPO_MS
            )
        except PlaywrightTimeout:
            motivo = "banco_nao_listado" if campo.campo == "banco" else "formulario_mudou"
            raise base.Parada("revisao_manual", motivo) from None
        caixa.select_option(value=valor)
    else:
        caixa.fill(valor)
    caixa.blur()


def _cep(page: Page, campo: Campo, valor: str, cidade: Campo) -> None:
    """O CEP traz rua, bairro, cidade e UF e limpa número e complemento: espera a cidade chegar.
    A segunda consulta do mesmo CEP pode vir do cache da página, sem requisição."""
    _por(page, campo, valor)
    try:
        page.wait_for_function(
            "s => document.querySelector(s)?.value",
            arg=", ".join(f'[name="{n}"]' for n in cidade.nomes),
            timeout=ESPERA_CAMPO_MS,
        )
    except PlaywrightTimeout:
        raise base.Parada("revisao_manual", "cep_invalido") from None


def _aceitar_termos(page: Page) -> None:
    """Regra 6: marca e confere `term` e `policy`; qualquer outro termo para em termo_na_tela."""
    for caixa in page.locator('input[type="checkbox"], [role="checkbox"]').all():
        if (caixa.get_attribute("name") or "") not in TERMOS:
            raise base.Parada("revisao_manual", "termo_na_tela")
    for nome in TERMOS:
        caixa = page.locator(f'[name="{nome}"]')
        if caixa.count() != 1:
            raise base.Parada("revisao_manual", "formulario_mudou")
        if caixa.evaluate("e => e.tagName !== 'INPUT' || e.type !== 'checkbox'"):
            raise base.Parada("revisao_manual", "formulario_mudou")
        if not caixa.is_checked():
            try:
                caixa.evaluate("e => e.click()")  # o input do portal tem tamanho zero
            except PlaywrightError as erro:
                raise base.Parada("revisao_manual", "formulario_mudou") from erro
        if not caixa.is_checked():
            raise base.Parada("revisao_manual", "formulario_mudou")


def preencher_pagina(
    page: Page,
    valores: Valores,
    passos: list[str],
    fotografar: Callable[[str], None] | None = None,
) -> Previa:
    """Preenche na ordem da página e PARA antes de "PRÓXIMO". Devolve a prévia lida da página."""
    passos.append("cnpj")
    consultar_cnpj(page, str(valores["cnpj"]))
    _esperar(page, _caixa(page, POR_CAMPO["email"]))
    etapa = ""
    for campo in CAMPOS:
        valor = valores.get(campo.campo)
        if campo.etapa != etapa:
            if campo is DEMAIS[0]:
                page.get_by_role("button", name="CONTINUAR", exact=True).click()
                _esperar(page, _caixa(page, campo))
            etapa = campo.etapa
            passos.append(etapa)
        if valor is None or campo.campo == "cnpj" or campo.campo in DO_PORTAL:
            continue
        if campo.campo.endswith("_cep"):
            _cep(page, campo, valor, POR_CAMPO[campo.campo.replace("_cep", "_cidade")])
        else:
            _por(page, campo, valor)
    passos.append("termo")
    _aceitar_termos(page)
    passos.append("previa")
    previa = ler_previa(page, valores)
    if fotografar is not None:
        for nome, primeiro in (
            ("cadastrais", "cnpj"),
            ("contatos", "administrador_nome"),
            ("banco", "banco"),
            ("enderecos", "comercial_cep"),
            ("relacionamento", "relacionamento"),
        ):
            _caixa(page, POR_CAMPO[primeiro]).first.scroll_into_view_if_needed()
            _conferir_login(page)
            fotografar(nome)
    conferir_leitura(previa, valores)
    return previa


def ler_previa(page: Page, valores: Valores) -> Previa:
    previa: Previa = []
    for campo in CAMPOS:
        if valores.get(campo.campo) is None:
            continue
        if campo.tipo == "radio":
            marcado = page.locator(f'input[name="{campo.nomes[0]}"]:checked')
            lido = marcado.get_attribute("value") or "" if marcado.count() == 1 else ""
        else:
            lido = _uma_caixa(page, campo).input_value()
        previa.append({"etapa": campo.etapa, "campo": campo.campo, "valor": lido})
    for nome in TERMOS:
        caixa = page.locator(f'input[type="checkbox"][name="{nome}"]')
        if caixa.count() == 1:
            previa.append({"etapa": "termo", "campo": nome, "valor": caixa.is_checked()})
    return previa


def _guardar_retrato(
    page: Page,
    snap: dict[str, Any] | None,
    passo: str,
    erro: base.Parada | PlaywrightError,
    preparo: bool = False,
) -> None:
    """O retrato vai para a IA: nenhum nome de pessoa ou corretora. Sem os sócios no snapshot
    (ou depois de expurgados) não há o que filtrar, e nenhum texto da página entra."""
    motivo = base._motivo(erro)
    motivos = base.MOTIVOS_ELEMENTO if preparo else ("formulario_mudou", "seletor", "tela")
    if motivo not in motivos or _tela_login(page):
        return
    snap = snap or {}
    pedido = snap.get("pedido") or {}
    # o portal mostra a corretora com a grafia da SUSEP: filtra palavra por palavra, como pessoa
    nomes = [pedido.get(k) for k in ("razao_social", "nome_fantasia")]
    base.guardar_retrato(
        page,
        {**snap, "nome_corretora": nomes},
        passo,
        motivo,
        erro,
        com_texto=bool(snap.get("socios")),
        preparo=preparo,
    )


Preencher = Callable[[Valores, dict[str, Any]], Previa]  # o snapshot só filtra o retrato da falha


def preencher_no_navegador(portal: str, app_env: str, abrir_aba: AbrirAba) -> Preencher:
    validar_url(portal, app_env)

    def tentar(valores: Valores, snap: dict[str, Any]) -> Previa:
        with abrir_aba() as page:
            page.set_viewport_size(VIEWPORT)  # type: ignore[arg-type]
            page.set_default_timeout(base.TIMEOUT_MS)
            page.route("**/*", _guarda_de_leitura(app_env))
            base.reiniciar_prints()
            passos = base.Cronometro()
            try:
                passos.append("abrir")
                _abrir_para_preencher(page, portal)
                previa = preencher_pagina(
                    page, valores, passos, lambda n: base.fotografar_previa(page, n)
                )
                base._anotar_tempos(passos, None)
                return previa
            except (base.Parada, PlaywrightError) as erro:
                _conferir_login(page)
                motivo = base._motivo(erro)
                base._anotar_tempos(passos, motivo)
                if not isinstance(erro, base.Parada) or erro.situacao == "revisao_manual":
                    base._print_da_falha(page)
                    _guardar_retrato(page, snap, passos[-1], erro, preparo=True)
                raise
            finally:
                _fotografar_final(page)

    return lambda valores, snap: base.com_retentativas(
        lambda _n: tentar(valores, snap), base.ESPERAS_RETENTATIVA
    )


# --- banco e storage ---


def ler_anexos(engine: Engine, tenant: uuid.UUID, pedido: Any) -> list[Anexo]:
    """Os três documentos exigidos, do storage, conferidos (tamanho e SHA-256) contra o banco."""
    with Session(engine) as s:
        linhas = s.execute(
            text(
                "SELECT tipo, storage_chave, mime, tamanho, sha256 FROM pedido_documentos"
                " WHERE tenant_id = :t AND pedido_id = :p AND situacao = 'ok'"
                " AND tipo = ANY(:tipos) ORDER BY criado_em, id"
            ),
            {"t": tenant, "p": pedido, "tipos": list(DOCUMENTOS)},
        ).all()
    anexos: list[Anexo] = []
    for tipo, chave in DOCUMENTOS.items():
        do_tipo = [linha for linha in linhas if linha.tipo == tipo]
        if not do_tipo:
            raise base.Parada("revisao_manual", "documento_ausente")
        for n, linha in enumerate(do_tipo, start=1):
            try:
                dados = caminho_da_chave(linha.storage_chave).read_bytes()
            except (OSError, ValueError):
                raise base.Parada("revisao_manual", "documento_alterado") from None
            if len(dados) != linha.tamanho or hashlib.sha256(dados).digest() != bytes(linha.sha256):
                raise base.Parada("revisao_manual", "documento_alterado")
            extensao = EXTENSAO_DO_MIME.get(linha.mime, "bin")
            anexos.append(Anexo(chave, f"{tipo}_{n}.{extensao}", linha.mime, dados))
    return anexos


def _anexos_aprovados(
    engine: Engine, execucao: fin.Finalizacao, pedido: Any, aprovada: Previa
) -> list[Anexo]:
    """Os bytes guardados no preparo valem 24 h; depois, os do storage, se forem os aprovados."""
    try:
        return anexos_guardados(execucao.previa_execucao_id, aprovada)
    except base.Parada:
        anexos = ler_anexos(engine, execucao.tenant_id, pedido)
        if [a.item() for a in anexos] != [i for i in aprovada if i.get("etapa") == "anexo"]:
            raise base.Parada("revisao_manual", "documento_alterado") from None
        return anexos


def _anotar_falta(engine: Engine, execucao_id: uuid.UUID, campos: list[str]) -> None:
    """Quais dados faltam (só nomes), no diagnóstico que a tela já mostra."""
    diagnostico = {
        "causa": "dado_invalido",
        "explicacao_pt": ("Faltam no pedido: " + ", ".join(campos) + ".")[:300],
        "seletor_sugerido": None,
        "confianca": 1,
    }
    with Session(engine) as s, s.begin():
        s.execute(
            text("UPDATE robo_execucoes SET diagnostico = CAST(:d AS jsonb) WHERE id = :id"),
            {"id": execucao_id, "d": json.dumps(diagnostico)},
        )


# --- preparar ---


@batimento.durante("youse")
def preparar_um(engine: Engine, preencher: Preencher, dono: uuid.UUID | None = None) -> str | None:
    """Situação final, 'lease_perdida' ou None (fila vazia)."""
    dono = dono or uuid.uuid4()
    execucao = base.reivindicar(engine, dono, LEASE_SEGUNDOS, seguradora=SEGURADORA)
    if execucao is None:
        return None
    inicio = datetime.now(UTC)
    snap, dados_sha256, status = base.snapshot(engine, execucao)
    previa: Previa | None = None
    faltam: list[str] = []
    falhas: list[Falha] = []
    prints: list[str] = []
    tempos: list[dict[str, Any]] = []
    marca = base._EXECUCAO.set(execucao.id)
    marca_falhas = base._FALHAS.set(falhas)
    marca_prints = base._PRINTS.set(prints)
    marca_tempos = base._TEMPOS.set(tempos)
    motivo: str | None
    try:
        if base.canario_falhou(engine, execucao.tenant_id, SEGURADORA):
            raise base.Parada("bloqueado", "canario_falhou")
        conferir_antes(snap, status)
        valores = montar_valores(snap)
        anexos = ler_anexos(engine, execucao.tenant_id, snap["pedido"]["id"])
        campos = preencher(valores, snap)
        if dados_sha256_atual(engine, execucao) != dados_sha256:
            raise base.Parada("revisao_manual", "dados_mudaram")
        guardar_anexos(execucao.id, anexos)
        previa, situacao, motivo = campos + [a.item() for a in anexos], "previa_pronta", None
    except base.Parada as parada:
        situacao, motivo = parada.situacao, parada.motivo
        faltam = parada.campos if isinstance(parada, Faltam) else []
    except PlaywrightError as erro:
        log.warning("robô youse %s: falha na página (%s)", execucao.id, type(erro).__name__)
        situacao, motivo = "revisao_manual", base._motivo_pagina(erro)
    except Exception as erro:  # noqa: BLE001 — preparar não envia nada; o motivo vai para a tela
        log.warning("robô youse %s: falha no preparo (%s)", execucao.id, type(erro).__name__)
        situacao, motivo = "revisao_manual", "tela"
    finally:
        base._EXECUCAO.reset(marca)
        base._FALHAS.reset(marca_falhas)
        base._PRINTS.reset(marca_prints)
        base._TEMPOS.reset(marca_tempos)
    if previa is None and situacao != "revisao_manual":
        prints.clear()
        shutil.rmtree(pasta_prints(execucao.id), ignore_errors=True)
    ok = base.concluir(
        engine,
        execucao,
        dono,
        situacao,
        motivo,
        previa,
        dados_sha256 if previa else None,
        snap["config"]["versao"] if previa else None,
        prints,
        tempos,
    )
    historico.registrar_execucao(
        engine,
        execucao.tenant_id,
        SEGURADORA,
        inicio,
        "prévia",
        situacao if ok else "lease_perdida",
        motivo if ok else None,
        previa=caminhos_prints(execucao.id, prints) if ok else (),
    )
    if not ok:
        log.warning("robô youse %s: lease perdida, resultado descartado", execucao.id)
        return "lease_perdida"
    if previa is None:
        shutil.rmtree(pasta_anexos(execucao.id), ignore_errors=True)
        base.diagnosticar_falhas(engine, execucao.id, falhas)
        if faltam:
            _anotar_falta(engine, execucao.id, faltam)
    if motivo == "sem_login" or previa is not None:
        bater(engine, SEGURADORA, "login" if motivo == "sem_login" else "ok", etapa="sessao")
    if motivo == "sem_login":  # regra 7: sem login não gasta tentativa
        with Session(engine) as s, s.begin():
            s.execute(
                text(
                    "UPDATE robo_execucoes SET tentativas = greatest(tentativas - 1, 0)"
                    " WHERE id = :id"
                ),
                {"id": execucao.id},
            )
    log.info("robô youse %s: %s%s", execucao.id, situacao, f" ({motivo})" if motivo else "")
    return situacao


# --- finalizar e anexar ---


class Recusado(Exception):
    """A Youse respondeu que não criou o cadastro, ou não respondeu com clareza."""

    def __init__(self, motivo: str) -> None:
        super().__init__(motivo)
        self.motivo = motivo


@dataclass
class Envio:
    """O que a rota viu. Nunca guarda valores de campo."""

    armado: bool = False  # só depois de conferir o hash
    visto: bool = False  # a página tentou criar o cadastro
    liberada: bool = False  # intenção gravada: a mutation saiu
    anexando: bool = False
    parada: base.Parada | None = None
    respostas: list[Response] = field(default_factory=list)
    falhas: list[Request] = field(default_factory=list)  # requisições sem resposta


@dataclass(frozen=True)
class Passos:
    """O que o envio pede ao banco; cada um com COMMIT próprio."""

    conferir: Callable[[Previa], None]  # Parada = não clica
    liberar: Callable[[Any], None]  # variáveis de indicateBroker; Parada = não sai
    criado: Callable[[str], None]  # id da corretora na Youse
    enviado: Callable[[str], None]  # nome do arquivo que subiu
    consultado: Callable[[bool | None], None]  # o CNPJ já consta na Youse? None = sem resposta


# o snapshot só filtra o retrato da falha
Enviar = Callable[[Valores | None, list[Anexo], str | None, Passos, dict[str, Any]], str]


def _destino_de_arquivo(url: str, app_env: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return _do_dominio(host, "amazonaws.com") or (app_env != "production" and host in LOCAIS)


def _guarda_de_envio(envio: Envio, passos: Passos, app_env: str) -> Callable[[Route], None]:
    def criar(route: Route) -> None:
        """Compara, grava a intenção e só então deixa sair, uma única vez."""
        if not envio.armado or envio.visto:
            route.abort()
            return
        envio.visto = True
        try:
            passos.liberar((route.request.post_data_json or {}).get("variables"))
        except base.Parada as parada:
            envio.parada = parada
        except Exception as erro:  # noqa: BLE001 — na dúvida, não sai
            log.warning("robô youse: barreira falhou (%s)", type(erro).__name__)
            envio.parada = base.Parada("abortada", "barreira_falhou")
        if envio.parada is not None:
            route.abort()
            return
        envio.liberada = True
        route.continue_()

    def guarda(route: Route) -> None:
        pedido = route.request
        classe = operacao(pedido)
        if _leitura_liberada(pedido, classe, app_env):
            route.continue_()
        elif not pode_requisitar(pedido.url, app_env):
            route.abort()
        elif classe == CRIAR:
            criar(route)
        elif envio.anexando and (
            classe in (DOCUMENTO, LER_DOCUMENTO)
            or (
                classe == "arquivo"
                and pedido.method == "PUT"
                and _destino_de_arquivo(pedido.url, app_env)
            )
        ):
            route.continue_()
        else:
            route.abort()

    return guarda


def _aguardar(page: Page, pronto: Callable[[], bool], teto_ms: int) -> bool:
    fim = time.monotonic() + teto_ms / 1000
    while not pronto():
        if time.monotonic() >= fim:
            return False
        page.wait_for_timeout(100)
    return True


def _criar(page: Page, portal: str, cnpj: str, envio: Envio, passos: Passos) -> str:
    """Clica em "PRÓXIMO" e devolve o id da corretora criada."""
    envio.armado = True
    page.get_by_role("button", name="PRÓXIMO", exact=True).click()
    if not _aguardar(page, lambda: envio.visto, ESPERA_CAMPO_MS):
        envio.armado = False  # o formulário recusou algum campo: nada saiu
        raise base.Parada("abortada", "formulario_mudou")
    if envio.parada is not None:
        raise envio.parada

    def resposta() -> Response | None:
        return next((r for r in envio.respostas if operacao(r.request) == CRIAR), None)

    def terminou() -> bool:
        return resposta() is not None or any(operacao(r) == CRIAR for r in envio.falhas)

    _aguardar(page, terminou, ESPERA_ENVIO_MS)
    motivo = "envio_sem_confirmacao"
    if (recebida := resposta()) is not None:
        try:
            corpo = recebida.json()["data"][CRIAR]
            if corpo["success"] is True and str(corpo["broker"]["id"]).strip():
                return str(corpo["broker"]["id"])
            motivo = "envio_recusado"
        except (PlaywrightError, ValueError, KeyError, TypeError):
            pass
    # regra 4: resposta incerta; consulta o CNPJ, procura na lista da assessoria e nunca reenvia
    passos.consultado(ja_consta(page, portal, cnpj))
    achado = procurar(page, portal, cnpj)
    if achado is None:
        raise Recusado(motivo)
    return achado


def ja_consta(page: Page, portal: str, cnpj: str) -> bool | None:
    """O CNPJ consta como cadastrado na Youse? None = a consulta não respondeu com clareza."""
    try:
        abrir(page, portal)
        dados = _disponibilidade(page, cnpj)
    except (base.Parada, PlaywrightError) as erro:
        log.warning("robô youse: CNPJ não conferido (%s)", type(erro).__name__)
        return None
    if not isinstance(dados, dict):
        return None
    if dados.get("reason") == "document_already_registered":
        return True
    return False if dados.get("available") is True else None


def procurar(page: Page, portal: str, cnpj: str) -> str | None:
    """Id da corretora na lista "Corretoras", página a página (como a vistoria, spec 030). O CNPJ
    estava livre antes do envio: se está lá, foi este envio que criou.

    Não bate o ponto: o cadastro já saiu e esta busca é que o confirma (spec 047, regra 13)."""
    try:
        numero, paginas = 1, 1
        while numero <= paginas:
            with page.expect_response(
                _da_operacao("queryBrokers", numero), timeout=ESPERA_PAGINA_MS
            ) as evento:
                if numero == 1:
                    _ir(page, portal + "/corretoras")
                else:
                    page.locator(f"a:text-is('{numero:02d}')").first.click()
            dados = _dados(evento.value, "adminBrokers")
            for item in dados["nodes"]:
                if _digitos(item.get("documentNumber")) == cnpj and item.get("id"):
                    return str(item["id"])
            paginas = int(dados["pageInfo"]["totalPages"])
            numero += 1
    except PlaywrightTimeout:
        _conferir_login(page)
        log.warning("robô youse: lista não conferida (timeout)")
    except base.Parada as erro:
        if erro.motivo == "sem_login":
            raise
        log.warning("robô youse: lista não conferida (%s)", erro.motivo)
    except (
        PlaywrightError,
        AttributeError,
        KeyError,
        TypeError,
        ValueError,
    ) as erro:
        log.warning("robô youse: lista não conferida (%s)", type(erro).__name__)
    return None


def _atividades(page: Page, portal: str, corretora: str) -> dict[str, int]:
    """fileName -> quantos arquivos ainda cabem, na ordem em que a página mostra."""
    page.goto("about:blank")  # o site vai sozinho para esta tela depois de criar: uma visita só
    try:
        with page.expect_response(
            _da_operacao("GetDocumentTabs"), timeout=ESPERA_PAGINA_MS
        ) as evento:
            _ir(page, f"{portal}{CADASTRO}/{corretora}")
        resposta = evento.value
    except PlaywrightTimeout:
        _conferir_login(page)
        raise
    achadas: dict[str, int] = {}
    for item in _dados(resposta, "partnerActivities") or []:
        dados = item.get("data") or {}
        achadas[str(dados.get("fileName"))] = int(dados.get("maxFiles") or 0) - len(
            item.get("childrenActivities") or []
        )
    if not set(DOCUMENTOS.values()) <= achadas.keys():
        raise base.Parada("revisao_manual", "formulario_mudou")
    return achadas


def _subidos(envio: Envio) -> tuple[set[str], set[str]]:
    """(nomes que subiram, nomes que falharam), ligando brokerDocumentUpload ao PUT."""
    destino: dict[str, str] = {}
    falhos: set[str] = set()

    def nome(request: Request) -> str:
        variaveis = (_corpo(request)[1] or {}).get("variables") or {}
        metadados = json.loads(variaveis.get("metadata") or "{}").get("metadata") or {}
        return str(metadados.get("x-amz-meta-broker-document-group-type"))

    for resposta in envio.respostas:
        if operacao(resposta.request) == DOCUMENTO:
            dados = _dados(resposta, DOCUMENTO) or {}
            if dados.get("uploadUrl"):
                destino[str(dados["uploadUrl"])] = nome(resposta.request)
            else:
                falhos.add(nome(resposta.request))
    subiram: set[str] = set()
    for resposta in envio.respostas:
        if resposta.request.method == "PUT" and resposta.url in destino:
            (subiram if resposta.ok else falhos).add(destino[resposta.url])
    for request in envio.falhas:
        if request.method == "PUT" and request.url in destino:
            falhos.add(destino[request.url])
        elif operacao(request) == DOCUMENTO:
            falhos.add(nome(request))
    return subiram, falhos


def anexar(
    page: Page, portal: str, corretora: str, anexos: list[Anexo], envio: Envio, passos: Passos
) -> None:
    """Sobe os anexos pendentes na página de documentos. Nunca cria cadastro."""
    if not anexos:
        return
    envio.anexando = True
    livres = _atividades(page, portal, corretora)
    entradas = page.locator('input[type="file"]')
    com_vaga = [chave for chave, vagas in livres.items() if vagas > 0]
    # a página pode esconder a entrada de quem já está completo; outra contagem = não dá para
    # saber qual entrada é de qual documento
    if not _aguardar(
        page, lambda: entradas.count() in (len(livres), len(com_vaga)), ESPERA_CAMPO_MS
    ):
        raise base.Parada("revisao_manual", "formulario_mudou")
    ordem = list(livres) if entradas.count() == len(livres) else com_vaga
    por_documento = {c: [a for a in anexos if a.campo == c] for c in DOCUMENTOS.values()}
    if any(len(arquivos) > livres[chave] for chave, arquivos in por_documento.items()):
        # a Youse já tem algo que o robô não confirmou: gente confere
        raise base.Parada("revisao_manual", "documento_parcial")
    for chave, arquivos in por_documento.items():
        if arquivos:
            entradas.nth(ordem.index(chave)).set_input_files(
                [FilePayload(name=a.nome, mimeType=a.mime, buffer=a.dados) for a in arquivos]
            )
    botao = page.get_by_role("button", name="Enviar Documentos", exact=True)
    if not _aguardar(page, botao.is_enabled, ESPERA_CAMPO_MS):
        raise base.Parada("revisao_manual", "formulario_mudou")
    botao.click()
    nomes = {a.nome for a in anexos}

    falhou_em: float | None = None

    def terminou() -> bool:
        nonlocal falhou_em
        subiram, falhos = _subidos(envio)
        if falhos and falhou_em is None:
            falhou_em = time.monotonic()
        # uma falha ao pedir o endereço derruba as outras na página: o resto não vem mais
        return nomes <= subiram | falhos or (
            falhou_em is not None and time.monotonic() - falhou_em > DEPOIS_DA_FALHA_S
        )

    _aguardar(page, terminou, ESPERA_UPLOAD_MS)
    subiram, _ = _subidos(envio)
    for nome in sorted(subiram & nomes):
        passos.enviado(nome)
    if not nomes <= subiram:
        raise base.Parada("revisao_manual", "upload_falhou")
    try:  # reforço, não prova: o aviso aparece 5 s depois do último arquivo
        page.get_by_text("Documentos enviados").first.wait_for(timeout=15_000)
    except PlaywrightError:
        log.info("robô youse: documentos enviados sem o aviso na página")


def enviar_no_navegador(
    portal: str, app_env: str, abrir_aba: AbrirAba
) -> Callable[[Envio], Enviar]:
    validar_url(portal, app_env)

    def para(envio: Envio) -> Enviar:
        def enviar(
            valores: Valores | None,
            anexos: list[Anexo],
            corretora: str | None,
            passos: Passos,
            snap: dict[str, Any],
        ) -> str:
            if app_env == "production":
                raise base.Parada("bloqueado", "envio_real_desligado")
            with abrir_aba() as page:
                page.set_viewport_size(VIEWPORT)  # type: ignore[arg-type]
                page.set_default_timeout(base.TIMEOUT_MS)
                page.on("response", lambda r: envio.respostas.append(r))
                page.on("requestfailed", lambda r: envio.falhas.append(r))
                page.route("**/*", _guarda_de_envio(envio, passos, app_env))
                etapas = batimento.Passos()
                try:
                    etapas.append("abrir")
                    if corretora is None:
                        assert valores is not None
                        _abrir_para_preencher(page, portal)
                        passos.conferir(preencher_pagina(page, valores, etapas))
                        etapas.append("enviar")
                        corretora = _criar(page, portal, str(valores["cnpj"]), envio, passos)
                        passos.criado(corretora)
                    etapas.append("anexos")
                    anexar(page, portal, corretora, anexos, envio, passos)
                    return corretora
                except (base.Parada, PlaywrightError) as erro:
                    envio.armado = False
                    _conferir_login(page)
                    _guardar_retrato(page, snap, etapas[-1], erro)
                    raise
                finally:
                    _fotografar_final(page)

        return enviar

    return para


def _gravar(engine: Engine, sql: str, **valores: Any) -> None:
    with Session(engine) as s, s.begin():
        s.execute(text(sql), valores)


def _motivo_anexar(engine: Engine, execucao: fin.Finalizacao) -> str | None:
    """Para só anexar, a prévia pode ter vencido: o cadastro já existe. O resto continua valendo."""
    with Session(engine) as s:
        linha = s.execute(
            text(
                "SELECT s.status::text AS status, g.envio_real_ativo,"
                " g.robo_pausado_motivo IS NOT NULL AS pausado,"
                " robo_canario_ok(s.tenant_id, s.seguradora) AS canario"
                " FROM pedido_seguradoras s JOIN seguradora_config g"
                " ON (g.tenant_id, g.seguradora) = (s.tenant_id, s.seguradora)"
                " WHERE s.tenant_id = :t AND s.id = :p"
            ),
            {"t": execucao.tenant_id, "p": execucao.par_id},
        ).one()
    if linha.status != "pronto_para_envio":
        return "transicao_invalida"
    if linha.pausado:
        return "robo_pausado"
    if not linha.envio_real_ativo:
        return "envio_real_desligado"
    return None if linha.canario else "canario_falhou"


@batimento.durante("youse")
def enviar_um(
    engine: Engine, enviar: Callable[[Envio], Enviar], dono: uuid.UUID | None = None
) -> str | None:
    """Situação final, 'lease_perdida' ou None (nada aprovado na fila)."""
    dono = dono or uuid.uuid4()
    execucao = fin.reivindicar(engine, dono, LEASE_SEGUNDOS, seguradora=SEGURADORA)
    if execucao is None:
        return None
    inicio = datetime.now(UTC)
    falhas: list[Falha] = []
    marca = base._FALHAS.set(falhas)
    marca_execucao = base._EXECUCAO.set(execucao.id)
    try:
        situacao = _enviar(engine, enviar(Envio()), dono, execucao)
    finally:
        base._FALHAS.reset(marca)
        base._EXECUCAO.reset(marca_execucao)
    fin.registrar_rodada_envio(engine, execucao, SEGURADORA, inicio, situacao)
    if situacao not in fin.SEM_FALHA:
        base.diagnosticar_falhas(engine, execucao.id, falhas)
    return situacao


def _enviar(engine: Engine, enviar: Enviar, dono: uuid.UUID, execucao: fin.Finalizacao) -> str:
    with Session(engine) as s:
        corretora, enviados = s.execute(
            text(
                "SELECT provedor_rascunho_id, coalesce(documentos_enviados, '{}')"
                " FROM robo_execucoes WHERE id = :id"
            ),
            {"id": execucao.id},
        ).one()
    so_anexar = corretora is not None
    criou = so_anexar  # daqui em diante o cadastro existe: nunca mais "não enviado"
    intencao = so_anexar

    def fim(situacao_antes: str, motivo: str) -> str:
        if motivo == "robo_pausado" or not (intencao or criou):
            return fin._fim_antes(engine, execucao, dono, situacao_antes, motivo)
        # no banco: com o id da corretora guardado, vira faltam_documentos
        situacao = fin._indeterminado(engine, execucao, motivo)
        return "faltam_documentos" if criou else situacao

    motivo = (_motivo_anexar if so_anexar else fin.motivo_recusa)(engine, execucao)
    if motivo is not None:
        return fim("abortada", motivo)
    snap, dados_sha256, status = base.snapshot(
        engine, base.Execucao(execucao.id, execucao.tenant_id, execucao.par_id, dono)
    )
    aprovada = _previa_aprovada(engine, execucao)
    anexos: list[Anexo] = []

    def conferir(campos: Previa) -> None:
        previa = campos + [a.item() for a in anexos]
        if previa_sha256(dados_sha256, previa) != execucao.aprovada_hash:
            raise base.Parada("abortada", "hash_divergente")

    def liberar(variaveis: Any) -> None:
        nonlocal intencao
        erradas = divergencias(variaveis, aprovada)
        if erradas:
            log.warning("robô youse %s: envio diverge da prévia em %s", execucao.id, erradas)
            raise base.Parada("abortada", "valor_divergente")
        fin.registrar_intencao(engine, execucao, dono, execucao.aprovada_hash)
        intencao = True

    def criado(corretora_id: str) -> None:
        nonlocal criou
        _gravar(
            engine,
            "UPDATE robo_execucoes SET provedor_rascunho_id = :c WHERE id = :id",
            c=corretora_id,
            id=execucao.id,
        )
        criou = True

    def enviado(nome: str) -> None:
        _gravar(
            engine,
            "UPDATE robo_execucoes SET documentos_enviados ="
            " array_append(coalesce(documentos_enviados, '{}'), :n) WHERE id = :id",
            n=nome,
            id=execucao.id,
        )

    def consultado(achado: bool | None) -> None:
        _gravar(
            engine,
            "UPDATE robo_execucoes SET reconciliacao_busca = coalesce(reconciliacao_busca,"
            " '[]'::jsonb) || jsonb_build_array(jsonb_build_object('em', now(),"
            " 'achado', CAST(:a AS boolean))) WHERE id = :id",
            a=achado,
            id=execucao.id,
        )

    try:
        valores: Valores | None = None
        if so_anexar:
            todos = _anexos_aprovados(engine, execucao, snap["pedido"]["id"], aprovada)
            anexos += [a for a in todos if a.nome not in enviados]
        else:
            conferir_antes(snap, status)
            valores = montar_valores(snap)
            anexos += anexos_guardados(execucao.previa_execucao_id, aprovada)
        passos = Passos(conferir, liberar, criado, enviado, consultado)
        protocolo = enviar(valores, anexos, corretora, passos, snap)
    except Recusado as erro:
        return fim("abortada", erro.motivo)
    except base.Parada as parada:
        # depois da intenção e antes do id, o motivo da tela não explica nada: é envio incerto
        motivo = "envio_sem_confirmacao" if intencao and not criou else parada.motivo
        return fim("abortada", motivo)
    except Exception as erro:  # noqa: BLE001 — depois da intenção nada pode virar "não enviado"
        log.warning("robô youse %s: falha no envio (%s)", execucao.id, type(erro).__name__)
        if intencao and not criou:
            return fim("abortada", "erro_pos_clique")
        motivo = base._motivo_pagina(erro) if isinstance(erro, PlaywrightError) else "tela"
        return fim("abortada", motivo)
    try:
        fin.concluir(engine, execucao, dono, protocolo[:100])
    except Exception as erro:  # noqa: BLE001 — a lease vence e o recuperador decide pelo id guardado
        log.warning("robô youse %s: envio sem registro (%s)", execucao.id, type(erro).__name__)
        return "lease_perdida"
    shutil.rmtree(pasta_anexos(execucao.previa_execucao_id), ignore_errors=True)
    log.info("robô youse %s: enviado", execucao.id)
    return "enviado"


# --- canário (regra 8) ---

Verificar = Callable[[], list[str]]  # campos que não estão na tela


def verificar_no_navegador(portal: str, app_env: str, abrir_aba: AbrirAba) -> Verificar:
    """Só o que a página mostra sem digitar: sessão, campo do CNPJ e botão "CONTINUAR"."""
    validar_url(portal, app_env)

    def verificar() -> list[str]:
        with abrir_aba() as page:
            page.route("**/*", _guarda_de_leitura(app_env))
            abrir(page, portal)
            botao = page.get_by_role("button", name="CONTINUAR", exact=True)
            return [] if botao.count() == 1 else ["continuar"]

    return verificar


def verificar_canario(engine: Engine, verificar: Verificar) -> bool:
    """O resultado vai para cada tenant com a Youse configurada. Sem login, levanta a Parada: não é
    defeito da página, e vermelho aqui cancelaria a fila."""
    falhos: list[str] = []
    erro: str | None = None
    try:
        falhos = verificar()
        bater(engine, SEGURADORA, "ok", etapa="sessao")
    except (base.Parada, PlaywrightError) as falha:
        if isinstance(falha, base.Parada) and falha.motivo == "sem_login":
            bater(engine, SEGURADORA, "login", etapa="sessao")
        if isinstance(falha, base.Parada) and falha.motivo in ("sem_login", "navegador_fora"):
            raise
        erro = f"página não abriu ({base._motivo(falha)})"
    ok = erro is None and not falhos
    with Session(engine) as s, s.begin():
        tenants = s.execute(
            text("SELECT tenant_id FROM seguradora_config WHERE seguradora = :s"),
            {"s": SEGURADORA},
        ).scalars()
        for tenant in list(tenants):
            s.execute(
                text("SELECT robo_registrar_canario(:t, :s, :sit, :e1, :fx, :falhos, :erro)"),
                {
                    "t": tenant,
                    "s": SEGURADORA,
                    "sit": "ok" if ok else "falha",
                    "e1": erro is None,
                    "fx": ok,
                    "falhos": falhos,
                    "erro": erro,
                },
            )
    log.info("robô youse: canário %s", "ok" if ok else "em falha")
    return ok


PAUSA_ENTRE_VOLTAS = 6.0
CHROME_PRESO_S = 90 * 60
AVISO_CHROME_PRESO_S = 15 * 60  # envio falho: nova tentativa só depois disso


def _avisar_chrome_preso(engine: Engine) -> None:
    """Um aviso por dia a cada tenant com a Youse configurada. Nunca derruba o laço."""
    try:
        hoje = datetime.now(avisos.FUSO).replace(hour=0, minute=0, second=0, microsecond=0)
        with Session(engine) as s:
            tenants = s.execute(
                text("SELECT tenant_id FROM seguradora_config WHERE seguradora = :s"),
                {"s": SEGURADORA},
            ).scalars()
            for tenant in list(tenants):
                avisos.avisar(engine, tenant, SEGURADORA, "chrome_preso", "", desde=hoje)
    except Exception as erro:  # noqa: BLE001 — a próxima volta tenta de novo
        log.warning("robô youse: aviso de Chrome ocupado falhou (%s)", type(erro).__name__)


def main(argv: list[str] | None = None) -> int:
    configurar_logs()
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--uma-vez", action="store_true", help="esvazia a fila e sai")
    parser.add_argument("--intervalo", type=float, default=30.0)
    args = parser.parse_args(argv)
    settings = get_settings()
    engine = abrir_engine(settings.migration_database_url)
    if engine is None:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    from app.robos.canario import dia_util

    portal = os.environ.get("YOUSE_URL", _PORTAL).rstrip("/")
    try:
        preencher = preencher_no_navegador(portal, settings.app_env, aba_logada)
        enviar = enviar_no_navegador(portal, settings.app_env, aba_logada)
        verificar = verificar_no_navegador(portal, settings.app_env, aba_logada)
    except UrlRecusada as erro:
        print(f"YOUSE_URL recusada: {erro}", file=sys.stderr)
        return 2
    try:
        ultima_batida = float("-inf")
        canario = AgendaCanario()
        ocupado_desde: float | None = None
        ultima_tentativa_aviso = float("-inf")
        while True:
            try:
                if time.monotonic() - ultima_batida >= 60:
                    bater(engine, SEGURADORA, "ok")
                    limpar_anexos()
                    limpar_prints()
                    base.limpar_falhas(base.pasta_falhas())
                    ultima_batida = time.monotonic()
                # Antes de reivindicar a fila: ocupado, nada começou e nada precisa ser desfeito.
                # Sem espera: o laço tenta de novo no próximo intervalo e segue batendo o ponto.
                with trava_chrome(espera=0):
                    ocupado_desde = None
                    if canario.devido(time.monotonic()) and dia_util(date.today()):
                        try:
                            ok = verificar_canario(engine, verificar)
                        except base.Parada as parada:
                            log.warning("robô youse: canário adiado (%s)", parada.motivo)
                            ok = False
                        canario.registrar(ok, time.monotonic(), date.today())
                    preparado = preparar_um(engine, preencher)
                    enviado = enviar_um(engine, enviar)
            except Exception as erro:  # noqa: BLE001 — banco ou rede fora: espera e tenta de novo
                if not (isinstance(erro, FalhaLista) and str(erro) == "chrome_ocupado"):
                    log.warning("robô youse: volta do laço falhou (%s)", type(erro).__name__)
                    if args.uma_vez:
                        return 1
                    time.sleep(args.intervalo)
                    continue
                log.info("robô youse: volta adiada (%s)", erro)
                preparado = enviado = None
                if ocupado_desde is None:
                    ocupado_desde = time.monotonic()
                elif (
                    time.monotonic() - ocupado_desde > CHROME_PRESO_S
                    and time.monotonic() - ultima_tentativa_aviso >= AVISO_CHROME_PRESO_S
                ):
                    ultima_tentativa_aviso = time.monotonic()
                    _avisar_chrome_preso(engine)
            if preparado is not None or enviado is not None:
                # Brecha com a trava solta: a leitura dos portais a tenta a cada 5 s.
                time.sleep(PAUSA_ENTRE_VOLTAS)
                continue
            if args.uma_vez:
                return 0
            time.sleep(args.intervalo)
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
