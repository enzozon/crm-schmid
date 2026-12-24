"""uv run python -m app.robos.suhai [--uma-vez] [--intervalo S]  (spec 027)

Worker do robô Suhai, no padrão da Excelsior (fila robo_execucoes, lease, prévia com hash,
aprovação do gestor, intenção em COMMIT próprio), em processo próprio. Operador (crm_owner,
MIGRATION_DATABASE_URL). O site é o formulário público da Suhai no Pipefy (SUHAI_URL): página
única, sem login.

1. preparar: confere bloqueios, config, dados (026) e documentos ANTES de abrir o navegador;
   abre a página, lê o schema (getPublicFormPublicAPI, a própria página o pede) e o compara com
   o esperado; preenche na ordem da página e PARA antes de "Enviar Cadastro". Não anexa nada
   (escolher o arquivo já sobe para o S3 do Pipefy): a prévia lista os anexos (nome, tamanho,
   SHA-256) e os bytes ficam em $CRM_RAIZ/robo-anexos/<execução>/ (24 h). A rota aborta toda
   mutation, todo upload e todo PUT. 5 prints.
2. finalizar (aprovação do gestor): recheca no banco; refaz o preenchimento e o hash; anexa os
   bytes guardados; clica em "Enviar Cadastro". O clique só dispara o hCaptcha: o efeito
   irreversível é a mutation submitPublicForm, então a barreira fica na rede: a rota compara o
   filledFields com a prévia e grava a intenção (COMMIT próprio) antes de deixar a mutation
   sair. Desafio de captcha ou nada em 30 s = abortada, nada enviado (envio manual liberado).
   Sem resposta clara depois da mutation = envio_indeterminado; nunca reenvia.
3. canário (1x por dia útil): abre a página, lê o schema e compara; não digita nem clica.

O log leva só ids, situação, motivo, passo e ms: nunca valores de campo, corpo de requisição,
nomes de arquivo, CPF, e-mail ou telefone.
"""

import argparse
import hashlib
import json
import logging
import os
import re
import shutil
import sys
import time
import unicodedata
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Request, Route, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.db import sqlalchemy_url
from app.publico.documentos import EXTENSAO_DO_MIME, caminho_da_chave
from app.robos import batimento, configurar_logs, historico
from app.robos import excelsior as base
from app.robos import finalizar as fin
from app.robos.campos import CampoComErro, diagnostico_campos
from app.robos.catalogo import CATALOGO
from app.robos.diagnostico import Falha
from app.robos.mapfre import _gravar_privado, limpar_anexos, pasta_anexos
from app.robos.previa import (
    UrlRecusada,
    _do_dominio,
    caminhos_prints,
    limpar_prints,
    pode_requisitar,
    previa_sha256,
    rastreador,
    validar_url,
)
from app.settings import get_settings

log = logging.getLogger(__name__)

SEGURADORA = "suhai"
LEASE_PREPARAR_SEGUNDOS = 900
LEASE_ENVIO_SEGUNDOS = 900
ESPERAS_RETENTATIVA = (10.0, 30.0)
CANARIO_INTERVALO_S = 24 * 3600.0
CANARIO_RETENTATIVA_S = 15 * 60.0
CANARIO_MAX_RETENTATIVAS = 3  # por dia
TRANSITORIOS = frozenset({"site_fora", "timeout", "campo_nao_apareceu"})
# esperas por condição concreta (regra 11); nunca networkidle: o Pipefy manda analytics sem parar
ESPERA_PAGINA_MS = 60_000
ESPERA_SCHEMA_MS = 30_000
ESPERA_CONDICIONAL_MS = 10_000
ESPERA_CAMPO_MS = 5_000  # documento, select, telefone e data
ESPERA_UPLOAD_MS = 60_000
ESPERA_CAPTCHA_MS = 30_000
ESPERA_CONFIRMACAO_MS = 30_000
VIEWPORT = {"width": 1280, "height": 900}
PRIMEIRO = "#publicForm-Select-como_nos_conheceu"
ENVIAR = "#submit-form-button"
SCHEMA = "getPublicFormPublicAPI"
LEITURAS = frozenset({SCHEMA, "getConditionalFields"})
SUBMIT = "submitPublicForm"
PLACEHOLDER_BR = "(99) 99999-9999"
DESAFIO = 'iframe[src*="hcaptcha"][src*="frame=challenge"], iframe[title*="hCaptcha challenge" i]'
MUTATION = re.compile(r"(?:^|[\s\"'{}])mutation\b\s*\w*\s*[({]")
ESCRITA = frozenset({"POST", "PUT", "PATCH"})
# gatilhos dos campos condicionais: o único conteúdo que o getConditionalFields do preparo leva
GATILHOS = frozenset(
    {
        "como_nos_conheceu",
        "copy_of_possui_cadastro_ccm",
        "retem_inss_com_outra_seguradora",
        "possui_outra_corretora_cadastrada_na_suhai",
    }
)
# depois do clique só saem a submitPublicForm (pela barreira) e o hCaptcha invisível
HOSTS_CAPTCHA = ("hcaptcha.com",)
TRACE = "trace-suhai.zip"  # tem a rede (dados do par): apagado em 24 h (limpar_traces)
RETENCAO_TRACE_SEGUNDOS = 24 * 3600
CAUSAS = {
    "formulario_mudou": "layout_mudou",
    "seletor": "layout_mudou",
    "campo_nao_apareceu": "lentidao",
    "timeout": "lentidao",
    "captcha_desafio": "captcha",
    "captcha_sem_resposta": "captcha",
    "site_fora": "site_fora",
    "upload_falhou": "site_fora",
    "envio_sem_confirmacao": "site_fora",
    "requisicao_inesperada": "layout_mudou",
}
UF_NOME = {
    "AC": "Acre",
    "AL": "Alagoas",
    "AP": "Amapá",
    "AM": "Amazonas",
    "BA": "Bahia",
    "CE": "Ceará",
    "DF": "Distrito Federal",
    "ES": "Espírito Santo",
    "GO": "Goiás",
    "MA": "Maranhão",
    "MT": "Mato Grosso",
    "MS": "Mato Grosso do Sul",
    "MG": "Minas Gerais",
    "PA": "Pará",
    "PB": "Paraíba",
    "PR": "Paraná",
    "PE": "Pernambuco",
    "PI": "Piauí",
    "RJ": "Rio de Janeiro",
    "RN": "Rio Grande do Norte",
    "RS": "Rio Grande do Sul",
    "RO": "Rondônia",
    "RR": "Roraima",
    "SC": "Santa Catarina",
    "SP": "São Paulo",
    "SE": "Sergipe",
    "TO": "Tocantins",
}
SIM_NAO = ("Sim", "Não")
INSS = ("SIM", "NÃO")


@dataclass(frozen=True)
class Campo:
    etapa: str  # seção da página (prévia e prints)
    campo: str  # nome na prévia
    tipo: str  # <Tipo> do id publicForm-<Tipo>-<field_id>
    field_id: str
    schema: str  # tipo no schema do Pipefy
    obrigatorio: bool
    rotulo: str
    condicional: bool = False

    @property
    def seletor(self) -> str:
        return f"#publicForm-{self.tipo}-{self.field_id}"


_C = Campo
# ordem da página (mapeamento de 12/12/2026); a mesma tabela serve ao envio manual
CAMPOS = (
    _C("assessoria", "como_conheceu", "Select", "como_nos_conheceu", "select", True, "Como você conheceu a Suhai?"),  # noqa: E501
    _C("assessoria", "assessoria_nome", "Select", "lista_nome_assessoria", "select", True, "Lista Nome Assessoria", True),  # noqa: E501
    _C("assessoria", "assessoria_email", "Email", "e_mail_da_assessoria", "email", True, "E-mail da assessoria", True),  # noqa: E501
    _C("empresa", "razao_social", "ShortText", "raz_o_social", "short_text", True, "Razão Social"),
    _C("empresa", "nome_fantasia", "ShortText", "nome_corretor_a", "short_text", True, "Nome Fantasia"),  # noqa: E501
    _C("empresa", "cnpj", "Document", "cnpj", "cnpj", True, "CNPJ"),
    _C("empresa", "susep", "Numeric", "susep", "number", True, "SUSEP"),
    _C("endereco", "cep", "Numeric", "cep", "number", True, "CEP"),
    _C("endereco", "logradouro", "ShortText", "endere_o", "short_text", True, "Endereço"),
    _C("endereco", "numero", "Numeric", "n_mero_da_resid_ncia", "number", True, "Número"),
    _C("endereco", "complemento", "ShortText", "complemento", "short_text", False, "Complemento"),
    _C("endereco", "bairro", "ShortText", "copy_of_complemento", "short_text", True, "Bairro"),
    _C("endereco", "cidade", "ShortText", "copy_of_bairro", "short_text", True, "Cidade"),
    _C("endereco", "estado", "Select", "estado", "select", True, "Estado"),
    _C("endereco", "uf", "Select", "uf", "select", True, "UF"),
    _C("ccm", "possui_ccm", "Radio", "copy_of_possui_cadastro_ccm", "radio_horizontal", True, "Possui Cadastro CCM"),  # noqa: E501
    _C("ccm", "codigo_ccm", "Numeric", "c_digo_ccm", "number", True, "Código CCM", True),
    _C("contato", "email", "Email", "email", "email", True, "Email Principal da Corretora"),
    _C("contato", "celular", "Phone", "n_mero_celular", "phone", True, "Número Celular"),
    _C("banco", "banco", "Select", "banco", "select", True, "Banco"),
    _C("banco", "agencia", "Numeric", "ag_ncia", "number", True, "Agência"),
    _C("banco", "conta", "Numeric", "conta", "number", True, "Conta"),
    _C("banco", "digito", "Numeric", "d_gito_da_conta", "number", True, "Dígito da conta"),
    _C("master", "master_nome", "ShortText", "nome_cadastro_cotador_usu_rio_1", "short_text", True, "Nome Usuário Master"),  # noqa: E501
    _C("master", "master_cpf", "Document", "cpf_cadastro_cotador_usu_rio_2", "cpf", True, "CPF para Usuário Master"),  # noqa: E501
    _C("master", "master_email", "Email", "email_cadastro_cotador_usu_rio_1", "email", True, "E-mail do Usuário Master"),  # noqa: E501
    _C("master", "master_celular", "Phone", "celular_cadastro_cotador_usu_rio_1", "phone", False, "Celular do Usuário Master"),  # noqa: E501
    _C("tributos", "retem_inss", "Select", "retem_inss_com_outra_seguradora", "select", True, "Retém INSS com outra seguradora?"),  # noqa: E501
    _C("tributos", "retem_inss_seguradora", "ShortText", "qual_seguradora_retem_o_inss", "short_text", True, "Qual seguradora retém o INSS?", True),  # noqa: E501
    _C("tributos", "retem_inss_cnpj", "Document", "cnpj_da_seguradora_que_retem_o_inss", "cnpj", True, "CNPJ da seguradora que retém", True),  # noqa: E501
    _C("tributos", "outra_corretora", "Radio", "possui_outra_corretora_cadastrada_na_suhai", "radio_horizontal", True, "Possui outra corretora na Suhai?"),  # noqa: E501
    _C("tributos", "outra_corretora_cnpj_1", "Numeric", "caso_possua_outra_corretora_cadastrada_na_companhia_informe_o_outro_cnpj_ou_cpf", "number", False, "Outro CNPJ", True),  # noqa: E501
    _C("tributos", "outra_corretora_cnpj_2", "Numeric", "copy_of_caso_possua_outra_corretora_cadastrada_na_companhia_informe_o_outro_cnpj_ou_cpf", "number", False, "2º CNPJ", True),  # noqa: E501
    _C("tributos", "outra_corretora_cnpj_3", "Numeric", "copy_of_informe_o_2_cnpj_ou_cpf_caso_tenha", "number", False, "3º CNPJ", True),  # noqa: E501
    _C("fundacao", "data_fundacao", "Date", "informar_a_data_de_funda_o_da_corretora", "date", True, "Data de fundação"),  # noqa: E501
)  # fmt: skip
POR_CAMPO = {c.campo: c for c in CAMPOS}
POR_ID = {c.field_id: c for c in CAMPOS}
# (field_id, obrigatório no schema), na ordem da página; só o finalizar anexa (regra 8)
ANEXOS = (
    ("anexar_c_pia_rg", True),
    ("anexar_c_pia_cpf", True),
    ("cadastro_de_contribuintes_mobili_rios_ccm", False),
    ("anexar_c_pia_contrato_social_e_ltima_altera_o", True),
    ("anexar_declara_o_de_optante_pelo_simples", False),
    ("anexar_declara_o_de_isen_es_tribut_rias_se_houver", False),
)
ANEXO_RG, ANEXO_CPF, _, ANEXO_CONTRATO, ANEXO_SIMPLES, ANEXO_ISENCOES = (a for a, _ in ANEXOS)
# telefones: índice do intl-tel-input na página (0 = celular da corretora, 1 = master)
TELEFONES = {"celular": 0, "master_celular": 1}
# prints (regra 9): nome -> primeiro campo da seção (rolado até ele)
PRINTS = (
    ("assessoria_empresa", "como_conheceu"),
    ("endereco_ccm", "cep"),
    ("contato_banco", "email"),
    ("master_tributos", "master_nome"),
)

Valores = dict[str, str | None]
Previa = list[dict[str, Any]]


class Faltam(base.Parada):
    """faltam_dados_socios com os NOMES dos campos que faltam (nunca valores)."""

    def __init__(self, campos: list[str]) -> None:
        super().__init__("revisao_manual", "faltam_dados_socios", campos)


class Indeterminado(fin.Indeterminado):
    pass


@dataclass(frozen=True)
class Anexo:
    campo: str  # field_id do campo de anexo do site
    nome: str  # nome canônico enviado (o original pode ter o nome da pessoa)
    mime: str
    dados: bytes

    def item(self) -> dict[str, Any]:
        return {
            "etapa": "anexo",
            "campo": self.campo,
            "valor": hashlib.sha256(self.dados).hexdigest(),
            "nome": self.nome,
            "mime": self.mime,
            "tamanho": len(self.dados),
        }


# --- regras puras (sem navegador nem banco) ---


def _digitos(valor: Any) -> str:
    return "".join(c for c in str(valor or "") if c.isdigit())


def _sem_acento(texto: Any) -> str:
    decomposto = unicodedata.normalize("NFKD", str(texto or ""))
    return "".join(c for c in decomposto if not unicodedata.combining(c)).casefold().strip()


def sede_sao_paulo(pedido: dict[str, Any]) -> bool:
    """Município de São Paulo (regra 6.3): uf SP e cidade "São Paulo", sem acento nem caixa."""
    return pedido.get("uf") == "SP" and _sem_acento(pedido.get("cidade")) == "sao paulo"


def _celular(valor: Any) -> str | None:
    """DDD + celular (11 dígitos); um 55 na frente (13 dígitos) sai."""
    d = _digitos(valor)
    if len(d) == 13 and d.startswith("55"):
        d = d[2:]
    return d if len(d) == 11 else None


def responsavel(snap: dict[str, Any]) -> dict[str, Any] | None:
    return next((s for s in snap.get("socios") or [] if s.get("responsavel")), None)


def conferir_fixos(fixos: dict[str, Any]) -> None:
    """Regra 4: sem algum dos três, config_incompleta antes de abrir o site."""
    nome = fixos.get("assessoria_nome")
    email = fixos.get("assessoria_email")
    faltas = []
    if fixos.get("como_conheceu") != "Assessoria":
        faltas.append("como_conheceu")
    if not isinstance(nome, str) or not nome.strip():
        faltas.append("assessoria_nome")
    if not isinstance(email, str) or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
        faltas.append("assessoria_email")
    if faltas:
        raise base.Parada("revisao_manual", "config_incompleta", faltas)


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
    try:
        conferir_fixos((snap.get("config") or {}).get("valores_fixos") or {})
    except base.Parada as parada:
        base.registrar_parada(erros, parada)


def montar_valores(snap: dict[str, Any], *, erros: list[base.Parada] | None = None) -> Valores:
    """Os valores de cada campo do site, só a partir do snapshot (regras 5, 6 e 7).

    Qualquer falta para aqui, sem tocar no site. O banco do site ("NNN - Nome") só sai do schema.
    """
    p = snap["pedido"]
    b = snap.get("bancario") or {}
    fixos = (snap.get("config") or {}).get("valores_fixos") or {}
    resp = responsavel(snap) or {}
    posicao = next((n for n, socio in enumerate(snap.get("socios") or [], 1) if socio is resp), 0)
    prefixo = f"socio_{posicao}." if posicao else "socio_"
    faltam = [f"{prefixo}{k}" for k in ("nome", "cpf", "email") if not resp.get(k)]
    if not resp:
        faltam = ["socio_responsavel"]
    if not p.get("data_fundacao"):
        faltam.append("data_fundacao")
    if p.get("retem_inss") is None:
        faltam.append("retem_inss")
    elif p["retem_inss"] and not (p.get("retem_inss_seguradora") and p.get("retem_inss_cnpj")):
        faltam.extend(k for k in ("retem_inss_seguradora", "retem_inss_cnpj") if not p.get(k))
    outras = [_digitos(c) for c in p.get("outras_corretoras_cnpj") or []]
    if p.get("outra_corretora") is None:
        faltam.append("outra_corretora")
    elif p["outra_corretora"] and not any(outras):
        faltam.append("outras_corretoras_cnpj")
    # o portal já exige os demais; pedido antigo ou editado pode não ter
    for chave in ("razao_social", "cnpj", "cep", "logradouro", "bairro", "cidade", "email"):
        if not str(p.get(chave) or "").strip():
            faltam.append(chave)
    if not _digitos(p.get("susep")):
        faltam.append("susep")
    if p.get("uf") not in UF_NOME:
        faltam.append("uf")
    for chave in ("banco_codigo", "agencia", "conta", "digito"):
        if not str(b.get(chave) or "").strip():
            faltam.append(chave)
    if not str(p.get("numero") or "").strip():
        faltam.append("numero")
    if faltam:
        base.registrar_parada(erros, Faltam(faltam))
    if len(outras) > 3:
        base.registrar_parada(erros, base.Parada("revisao_manual", "outras_corretoras_demais"))
    numero = re.sub(r"\s+", "", str(p.get("numero") or ""))
    if numero and not numero.isdigit():
        base.registrar_parada(erros, base.Parada("revisao_manual", "numero_nao_numerico"))
    digito = str(b.get("digito") or "").strip()
    if digito and not digito.isdigit():
        base.registrar_parada(erros, base.Parada("revisao_manual", "digito_conta_x"))
    celular = _celular(p.get("whatsapp")) or _celular(p.get("telefone"))
    if celular is None:
        base.registrar_parada(erros, base.Parada("revisao_manual", "celular_ausente"))
    fundacao = date.min
    try:
        fundacao = date.fromisoformat(str(p.get("data_fundacao"))[:10])
    except ValueError:
        if p.get("data_fundacao"):
            base.registrar_parada(
                erros, base.Parada("revisao_manual", "formato_invalido", ["data_fundacao"])
            )
    if erros:
        return {}
    ccm = _digitos(p.get("inscricao_municipal")) if sede_sao_paulo(p) else ""
    v: Valores = {
        "como_conheceu": fixos["como_conheceu"],
        "assessoria_nome": fixos["assessoria_nome"],
        "assessoria_email": fixos["assessoria_email"],
        "razao_social": str(p["razao_social"]).strip(),
        "nome_fantasia": str(p.get("nome_fantasia") or "").strip()
        or str(p["razao_social"]).strip(),
        "cnpj": _digitos(p["cnpj"]),
        "susep": _digitos(p["susep"]),
        "cep": _digitos(p["cep"]),
        "logradouro": str(p["logradouro"]).strip(),
        "numero": numero,
        "complemento": str(p.get("complemento") or "").strip() or None,
        "bairro": str(p["bairro"]).strip(),
        "cidade": str(p["cidade"]).strip(),
        "estado": UF_NOME[p["uf"]],
        "uf": p["uf"],
        "possui_ccm": SIM_NAO[0] if ccm else SIM_NAO[1],
        "codigo_ccm": ccm or None,
        "email": str(p["email"]).strip(),
        "celular": celular,
        "banco_codigo": _digitos(b["banco_codigo"]).zfill(3),
        "banco": None,  # a opção exata vem do schema (conferir_schema)
        "agencia": _digitos(b["agencia"]),
        "conta": _digitos(b["conta"]),
        "digito": digito,
        "master_nome": str(resp["nome"]).strip(),
        "master_cpf": _digitos(resp["cpf"]),
        "master_email": str(resp["email"]).strip(),
        "master_celular": _celular(resp.get("celular")),
        "retem_inss": INSS[0] if p["retem_inss"] else INSS[1],
        "retem_inss_seguradora": str(p["retem_inss_seguradora"]).strip()
        if p["retem_inss"]
        else None,
        "retem_inss_cnpj": _digitos(p["retem_inss_cnpj"]) if p["retem_inss"] else None,
        "outra_corretora": SIM_NAO[0] if p["outra_corretora"] else SIM_NAO[1],
        "data_fundacao": fundacao.strftime("%m/%d/%Y"),  # o site é MM/DD/AAAA
    }
    for n in range(3):
        v[f"outra_corretora_cnpj_{n + 1}"] = (
            outras[n] if p["outra_corretora"] and n < len(outras) and outras[n] else None
        )
    return v


def _campos_do_schema(schema: Any) -> dict[str, dict[str, Any]]:
    try:
        campos = schema["data"]["publicForm"]["formFields"]
        return {str(c["id"]): c for c in campos if isinstance(c, dict)}
    except (KeyError, TypeError):
        return {}


def diferencas_schema(schema: Any) -> list[str]:
    """field_ids da regra 5 (e anexos) ausentes ou com tipo/obrigatório diferente."""
    campos = _campos_do_schema(schema)
    esperados = [(c.field_id, c.schema, c.obrigatorio) for c in CAMPOS] + [
        (a, "attachment", obrigatorio) for a, obrigatorio in ANEXOS
    ]
    return [
        fid
        for fid, tipo, obrigatorio in esperados
        if fid not in campos
        or campos[fid].get("type") != tipo
        or bool(campos[fid].get("required")) != obrigatorio
    ]


def _opcoes(campos: dict[str, dict[str, Any]], field_id: str) -> list[str]:
    opcoes = (campos.get(field_id) or {}).get("options")
    return [str(o) for o in opcoes] if isinstance(opcoes, list) else []


def conferir_schema(schema: Any, valores: Valores) -> None:
    """Regra 3.3: schema e opções usadas; acerta valores["banco"] com a opção exata do site."""
    if diferencas_schema(schema):
        raise base.Parada("revisao_manual", "formulario_mudou")
    campos = _campos_do_schema(schema)
    if valores["assessoria_nome"] not in _opcoes(campos, "lista_nome_assessoria"):
        raise base.Parada("revisao_manual", "assessoria_nao_listada")
    bancos = [o for o in _opcoes(campos, "banco") if o.startswith(f"{valores['banco_codigo']} - ")]
    if len(bancos) != 1:
        raise base.Parada("revisao_manual", "banco_nao_listado")
    valores["banco"] = bancos[0]
    usadas = {
        "como_nos_conheceu": valores["como_conheceu"],
        "estado": valores["estado"],
        "uf": valores["uf"],
        "retem_inss_com_outra_seguradora": valores["retem_inss"],
        "copy_of_possui_cadastro_ccm": valores["possui_ccm"],
        "possui_outra_corretora_cadastrada_na_suhai": valores["outra_corretora"],
    }
    if any(v not in _opcoes(campos, fid) for fid, v in usadas.items()):
        raise base.Parada("revisao_manual", "formulario_mudou")


def problemas_canario(schema: Any, fixos: dict[str, Any]) -> list[str]:
    """Regra 12: campos fora do esperado, "Assessoria" e o nome da assessoria da config."""
    falhos = diferencas_schema(schema)
    campos = _campos_do_schema(schema)
    if "Assessoria" not in _opcoes(campos, "como_nos_conheceu"):
        falhos.append("como_nos_conheceu")
    nome = fixos.get("assessoria_nome")
    if nome and nome not in _opcoes(campos, "lista_nome_assessoria"):
        falhos.append("lista_nome_assessoria")
    return falhos


def _numero_enviado(valor: Any) -> str | None:
    if isinstance(valor, bool):
        return None
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    if isinstance(valor, (int, float, str)):
        return str(valor)
    return None


def _ano_mes_dia(valor: Any) -> tuple[int, int, int] | None:
    """ISO (AAAA-MM-DD, com ou sem hora) ou o formato da página (MM/DD/AAAA)."""
    texto = str(valor or "").strip()
    if achado := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?", texto):
        ano, mes, dia = achado.groups()
    elif achado := re.fullmatch(r"(\d{2})/(\d{2})/(\d{4})", texto):
        mes, dia, ano = achado.groups()
    else:
        return None
    return int(ano), int(mes), int(dia)


def _confere(campo: Campo, previsto: str, enviado: Any) -> tuple[bool, bool]:
    """(confere, perdeu zero à esquerda) de um valor do filledFields contra a prévia."""
    if campo.tipo == "Numeric":
        texto = _numero_enviado(enviado)
        if texto == previsto:
            return True, False
        mesmo = texto is not None and texto.lstrip("0") == previsto.lstrip("0")
        return mesmo, mesmo
    if campo.tipo == "Document":
        return isinstance(enviado, str) and _digitos(enviado) == _digitos(previsto), False
    if campo.tipo == "Phone":
        d = _digitos(previsto.split(" ", 1)[-1])
        return isinstance(enviado, str) and _digitos(enviado) in (d, "55" + d), False
    if campo.tipo == "Date":
        data = _ano_mes_dia(enviado)
        return data is not None and data == _ano_mes_dia(previsto), False
    if isinstance(enviado, list) and len(enviado) == 1:
        enviado = enviado[0]  # select e radio podem ir como lista de um item
    return enviado == previsto, False


def divergencias(filled: Any, previa: Previa) -> tuple[list[str], bool]:
    """Barreira (regra 10.4): fieldIds que não conferem com a prévia (nunca valores) e se algum
    número perdeu o zero à esquerda. Anexos: a quantidade por campo."""
    if not isinstance(filled, list) or not all(isinstance(f, dict) for f in filled):
        return ["filledFields"], False
    enviados = {str(f.get("fieldId")): f.get("fieldValue") for f in filled}
    if len(enviados) != len(filled):
        return ["filledFields"], False
    previstos = {
        POR_CAMPO[i["campo"]].field_id: i["valor"] for i in previa if i["campo"] in POR_CAMPO
    }
    anexos = Counter(i["campo"] for i in previa if i.get("etapa") == "anexo")
    erradas: list[str] = []
    zeros = False
    for fid, previsto in previstos.items():
        ok, perdeu = (
            _confere(POR_ID[fid], str(previsto), enviados[fid])
            if fid in enviados
            else (False, False)
        )
        zeros = zeros or perdeu
        if not ok:
            erradas.append(fid)
    ids_anexos = {a for a, _ in ANEXOS}
    for fid, enviado in enviados.items():
        if fid in previstos:
            continue
        if fid in ids_anexos:
            if anexos[fid] == 0:
                ok = enviado in (None, "", [])
            else:
                ok = isinstance(enviado, list) and len(enviado) == anexos[fid]
            if not ok:
                erradas.append(fid)
        elif enviado not in (None, "", []):
            erradas.append(fid)
    erradas += [fid for fid in anexos if fid not in enviados]
    return erradas, zeros


def conferir_leitura(previa: Previa, valores: Valores) -> None:
    """O que a página mostra precisa ser o que o robô quis pôr (bandeira +1 inclusive)."""
    for item in previa:
        campo = POR_CAMPO.get(item["campo"])
        if campo is None:
            continue
        lido, previsto = str(item["valor"]), str(valores[campo.campo])
        if campo.tipo in ("Document", "Phone"):
            certo = _digitos(lido.split(" ", 1)[-1] if campo.tipo == "Phone" else lido)
            certo_ok = certo == _digitos(previsto)
            if campo.tipo == "Phone" and not lido.startswith("BR "):
                certo_ok = False
        else:
            certo_ok = lido == previsto
        if not certo_ok:
            raise base.Parada("revisao_manual", "formulario_mudou")


# --- banco e storage ---


def plano_anexos[Arquivo](
    p: dict[str, Any], por_tipo: dict[str, list[Arquivo]]
) -> tuple[tuple[str, str, list[Arquivo], bool], ...]:
    rg = por_tipo.get("socio_rg") or por_tipo.get("socio_cpf")
    cpf = por_tipo.get("socio_cpf") or por_tipo.get("socio_rg")
    simples = por_tipo.get("declaracao_simples")
    return (
        (ANEXO_RG, "rg_socio", rg or [], True),
        (ANEXO_CPF, "cpf_socio", cpf or [], True),
        (ANEXO_CONTRATO, "contrato_social", por_tipo.get("contrato_social") or [], True),
        (
            ANEXO_SIMPLES,
            "declaracao_simples",
            simples or [],
            p.get("simples") is True and sede_sao_paulo(p),
        ),
        (ANEXO_ISENCOES, "declaracao_isencoes", por_tipo.get("declaracao_isencoes") or [], False),
    )


def ler_anexos(engine: Engine, tenant: uuid.UUID, snap: dict[str, Any]) -> list[Anexo]:
    """Regra 8: documentos ok do storage, conferidos (tamanho e SHA-256) contra o banco."""
    p = snap["pedido"]
    resp = responsavel(snap) or {}
    with Session(engine) as s:
        linhas = s.execute(
            text(
                "SELECT tipo, socio_id, storage_chave, mime, tamanho, sha256"
                " FROM pedido_documentos WHERE tenant_id = :t AND pedido_id = :p"
                " AND situacao = 'ok' AND tipo = ANY(:tipos) ORDER BY criado_em, id"
            ),
            {
                "t": tenant,
                "p": p["id"],
                "tipos": [
                    "socio_rg",
                    "socio_cpf",
                    "contrato_social",
                    "declaracao_simples",
                    "declaracao_isencoes",
                ],
            },
        ).all()
    por_tipo: dict[str, list[tuple[str, bytes]]] = {}
    for linha in linhas:
        if linha.tipo.startswith("socio_") and str(linha.socio_id) != str(resp.get("id")):
            continue  # RG e CPF são sempre do sócio responsável (o usuário master)
        try:
            conteudo = caminho_da_chave(linha.storage_chave).read_bytes()
        except (OSError, ValueError):
            raise base.Parada("revisao_manual", "documento_alterado") from None
        if len(conteudo) != linha.tamanho or hashlib.sha256(conteudo).digest() != bytes(
            linha.sha256
        ):
            raise base.Parada("revisao_manual", "documento_alterado")
        por_tipo.setdefault(linha.tipo, []).append((linha.mime, conteudo))
    planos = plano_anexos(p, por_tipo)
    if any(obrigatorio and not arquivos for _, _, arquivos, obrigatorio in planos):
        raise base.Parada("revisao_manual", "documento_ausente")
    anexos: list[Anexo] = []
    for campo, nome, arquivos, _ in planos:
        numerar = campo == ANEXO_CONTRATO or len(arquivos) > 1
        for n, (mime, conteudo) in enumerate(arquivos, start=1):
            extensao = EXTENSAO_DO_MIME.get(mime, ".bin").lstrip(".")
            sufixo = f"_{n}" if numerar else ""
            anexos.append(Anexo(campo, f"{nome}{sufixo}.{extensao}", mime, conteudo))
    return anexos


def guardar_anexos(execucao_id: uuid.UUID, anexos: list[Anexo]) -> None:
    for anexo in anexos:
        _gravar_privado(pasta_anexos(execucao_id) / anexo.nome, anexo.dados)


def anexos_guardados(execucao_id: uuid.UUID, previa: Previa) -> list[Anexo]:
    """Os bytes guardados no preparo, conferidos pelo SHA-256 da prévia aprovada."""
    anexos = []
    for item in previa:
        if item.get("etapa") != "anexo":
            continue
        try:
            dados = (pasta_anexos(execucao_id) / str(item["nome"])).read_bytes()
        except (OSError, KeyError):
            raise base.Parada("abortada", "previa_expirada") from None
        if hashlib.sha256(dados).hexdigest() != item["valor"]:
            raise base.Parada("abortada", "hash_divergente")
        anexos.append(Anexo(item["campo"], item["nome"], item["mime"], dados))
    return anexos


def gravar_diagnostico(
    engine: Engine,
    execucao_id: uuid.UUID,
    motivo: str | None,
    extra: dict[str, Any] | None = None,
    detalhe: str = "",
) -> None:
    """JSON da spec 022 pelo catálogo (motivos de dado e de envio; sem IA). `extra` leva só
    marcas booleanas (zeros_perdidos, anexos_orfaos); `detalhe`, só nomes de campo."""
    guia = CATALOGO.get(f"{SEGURADORA}.{motivo}") if motivo else None
    if guia is None and not extra:
        return
    diagnostico: dict[str, Any] = {
        "causa": CAUSAS.get(
            str(motivo), "dado_invalido" if guia and guia.tipo == "dado" else "outro"
        ),
        "explicacao_pt": ((guia.o_que_aconteceu if guia else "Envio feito.") + detalhe)[:300],
        "seletor_sugerido": None,
        "confianca": 1,
        **(extra or {}),
    }
    with Session(engine) as s, s.begin():
        s.execute(
            text(
                "UPDATE robo_execucoes SET diagnostico ="
                " CASE WHEN diagnostico ? 'causa' THEN diagnostico || CAST(:x AS jsonb)"
                # sem IA, ou com a IA fora do ar, vale a explicação do catálogo
                " ELSE coalesce(diagnostico, '{}') || CAST(:d AS jsonb) END WHERE id = :id"
            ),
            {"id": execucao_id, "d": json.dumps(diagnostico), "x": json.dumps(extra or {})},
        )


# --- página ---


def _corpo(request: Request) -> tuple[str, Any]:
    """(texto, JSON ou None) do corpo; nunca lança."""
    try:
        texto = request.post_data or ""
    except (PlaywrightError, UnicodeDecodeError):
        return "?", None
    try:
        return texto, json.loads(texto)
    except ValueError:
        return texto, None


def _operacao(request: Request, host: str | None) -> str | None:
    """Classe de uma requisição pelo CORPO, em qualquer host e caminho (a barreira).

    None = não escreve (GET, HEAD...); SCHEMA/getConditionalFields = leitura no public_api do
    site; SUBMIT = a submitPublicForm no public_api do site; 'mutation' = qualquer outra mutation
    GraphQL, em qualquer endereço; 'upload' = anexo (URL assinada e S3); '?' = outra operação no
    public_api do site; 'outro' = outra escrita sem mutation (telemetria, captcha)."""
    if request.method not in ESCRITA:
        return None
    if _upload(request):
        return "upload"
    partes = urlparse(request.url)
    no_site = (partes.hostname or "") == (host or "") and partes.path.endswith("/public_api")
    texto, corpo = _corpo(request)
    if isinstance(corpo, list):  # lote GraphQL: só leitura conhecida passa
        return "mutation" if MUTATION.search(texto) else "?"
    query = str(corpo.get("query") or "") if isinstance(corpo, dict) else ""
    nome = corpo.get("operationName") if isinstance(corpo, dict) else None
    if MUTATION.search(query) or MUTATION.search(texto):
        so_submit = re.findall(r"\bmutation\s+(\w+)", query) == [SUBMIT]
        return SUBMIT if no_site and nome == SUBMIT and so_submit else "mutation"
    if no_site:
        return nome if isinstance(nome, str) and nome in LEITURAS else "?"
    return "outro"


def _so_gatilhos(texto: str) -> str | None:
    """Corpo do getConditionalFields só com os gatilhos (sem CPF, e-mail, celular, bancários)."""
    try:
        corpo = json.loads(texto)
        valores = corpo["variables"]["currentFieldValues"]
        corpo["variables"]["currentFieldValues"] = [
            v for v in valores if isinstance(v, dict) and v.get("fieldId") in GATILHOS
        ]
    except (ValueError, KeyError, TypeError):
        return None
    return json.dumps(corpo)


def _upload(request: Request) -> bool:
    partes = urlparse(request.url)
    return (
        request.method == "PUT"
        or "/upload_attachments" in partes.path
        or (partes.hostname or "").endswith("amazonaws.com")
    )


def _visivel(page: Page, campo: Campo) -> None:
    try:
        page.wait_for_selector(campo.seletor, state="visible", timeout=ESPERA_CONDICIONAL_MS)
    except PlaywrightTimeout:
        raise base.Parada("revisao_manual", "campo_nao_apareceu") from None


def _esperar(page: Page, js: str, arg: Any, motivo: str = "formulario_mudou") -> None:
    try:
        page.wait_for_function(js, arg=arg, timeout=ESPERA_CAMPO_MS)
    except PlaywrightTimeout:
        raise base.Parada("revisao_manual", motivo) from None


def _select(page: Page, campo: Campo, texto: str) -> None:
    caixa = page.locator(campo.seletor)
    caixa.click()
    try:
        if caixa.is_editable():
            caixa.fill(texto)  # a lista é pesquisável: digitar filtra
        else:
            page.keyboard.type(texto)  # Pipefy: combobox não editável filtra pelo teclado
    except PlaywrightError:
        pass  # o seletor não é um input: a opção é clicada sem filtrar
    # escopo no menu aberto: a lista de países dos telefones também tem [role=option]
    opcao = page.locator("[role=listbox]:visible").get_by_role("option", name=texto, exact=True)
    try:
        opcao.first.click(timeout=ESPERA_CAMPO_MS)
    except PlaywrightTimeout:
        raise base.Parada("revisao_manual", "formulario_mudou") from None
    _esperar(page, "([s, t]) => document.querySelector(s)?.value === t", [campo.seletor, texto])


def _documento(page: Page, campo: Campo, digitos: str) -> None:
    page.fill(campo.seletor, digitos)
    page.press(campo.seletor, "Tab")
    # espera a validação do blur: aria-invalid (ou classe de erro) decidido, com teto
    try:
        veredito = page.wait_for_function(
            DOCUMENTO_JS, arg=campo.seletor, timeout=ESPERA_CAMPO_MS
        ).json_value()
    except PlaywrightTimeout:
        raise base.Parada("revisao_manual", "formulario_mudou") from None
    if veredito != "valido":
        raise base.Parada("revisao_manual", "documento_invalido")


def _telefone(page: Page, campo: Campo, digitos: str) -> None:
    indice = TELEFONES[campo.campo]
    page.locator(".iti").filter(has=page.locator(campo.seletor)).locator(
        ".iti__selected-country"
    ).click()
    try:
        page.locator(f"#iti-{indice}__item-br").click(timeout=ESPERA_CAMPO_MS)
    except PlaywrightTimeout:
        raise base.Parada("revisao_manual", "formulario_mudou") from None
    _esperar(
        page,
        "([s, p]) => document.querySelector(s)?.getAttribute('placeholder') === p",
        [campo.seletor, PLACEHOLDER_BR],
    )
    page.fill(campo.seletor, digitos)


def _data(page: Page, mm_dd_aaaa: str) -> None:
    caixa = page.locator("[data-testid=date-input-wrapper]")
    if caixa.count() != 1:
        raise base.Parada("revisao_manual", "formulario_mudou")
    caixa.locator("[data-testid=month-input]").click()
    partes = mm_dd_aaaa.split("/")
    for parte in partes:
        page.keyboard.type(parte)
    _esperar(page, f"p => ({LER_DATA_JS})() === p.join('/')", partes)


DOCUMENTO_JS = """s => { const e = document.querySelector(s); if (!e) return null;
    const erro = e.getAttribute('aria-invalid') === 'true'
        || [...e.classList].some(c => /error|invalid/i.test(c))
        || [...document.querySelectorAll('body *')].some(n => n.childElementCount === 0
            && n.textContent.trim() === 'Invalid document ID' && n.offsetParent);
    if (erro) return 'invalido';
    return e.getAttribute('aria-invalid') === 'false' && /\\D/.test(e.value) ? 'valido' : null }"""
LER_DATA_JS = """() => ['month', 'day', 'year'].map(n => (document.querySelector(
    `[data-testid=date-input-wrapper] [data-testid=${n}-input]`)?.textContent || '').trim())
    .join('/')"""
PAIS_JS = """e => { const f = e.closest('.iti')?.querySelector('.iti__selected-country .iti__flag');
    return f ? ([...f.classList].find(c => /^iti__[a-z]{2}$/.test(c)) || '').slice(5) : '' }"""


def preencher_pagina(
    page: Page,
    valores: Valores,
    passos: list[str] | None = None,
    fotografar: Callable[[str], None] | None = None,
) -> Previa:
    """Preenche na ordem da página e PARA antes de "Enviar Cadastro". Devolve a prévia lida de
    volta da página. Não anexa nada. Zeros à esquerda: só a camada 2 (barreira, regra 7); o
    getConditionalFields do preparo não leva os números (só os gatilhos)."""
    passo = (passos if passos is not None else []).append
    etapa_atual = ""
    for campo in CAMPOS:
        valor = valores.get(campo.campo)
        if valor is None:
            continue
        if campo.etapa != etapa_atual:
            etapa_atual = campo.etapa
            passo(campo.etapa)
        if campo.condicional:
            _visivel(page, campo)
        if campo.tipo == "Select":
            _select(page, campo, valor)
        elif campo.tipo == "Document":
            _documento(page, campo, valor)
        elif campo.tipo == "Phone":
            _telefone(page, campo, valor)
        elif campo.tipo == "Date":
            _data(page, valor)
        elif campo.tipo == "Radio":
            _radio(page, campo, valor)
        else:
            page.fill(campo.seletor, valor)
    passo("previa")
    previa = ler_previa(page, valores)
    conferir_leitura(previa, valores)
    if fotografar is not None:
        passo("prints")
        for nome, primeiro in PRINTS:
            page.locator(POR_CAMPO[primeiro].seletor).scroll_into_view_if_needed()
            fotografar(nome)
        page.locator(ENVIAR).scroll_into_view_if_needed()  # rolada até o botão, sem clicar
        fotografar("final")
    return previa


def _radio(page: Page, campo: Campo, valor: str) -> None:
    page.locator(f"{campo.seletor}-{SIM_NAO.index(valor)}").check(force=True)


def ler_previa(page: Page, valores: Valores) -> Previa:
    """Cada campo preenchido como está na página, isto é, como seria enviado."""
    previa: Previa = []
    for campo in CAMPOS:
        if valores.get(campo.campo) is None:
            continue
        if campo.tipo == "Radio":
            lido = next(
                (o for n, o in enumerate(SIM_NAO) if page.is_checked(f"{campo.seletor}-{n}")), ""
            )
        elif campo.tipo == "Date":
            lido = page.evaluate(LER_DATA_JS)
        elif campo.tipo == "Phone":
            pais = page.locator(campo.seletor).evaluate(PAIS_JS)
            lido = f"{str(pais).upper()} {page.input_value(campo.seletor)}"
        else:
            lido = page.input_value(campo.seletor)
        previa.append({"etapa": campo.etapa, "campo": campo.campo, "valor": lido})
    return previa


def abrir(page: Page, url: str) -> Any:
    """Abre a página e devolve o schema que ela mesma pede (getPublicFormPublicAPI)."""
    host = urlparse(url).hostname
    with page.expect_response(
        lambda r: _operacao(r.request, host) == SCHEMA, timeout=ESPERA_SCHEMA_MS
    ) as resposta_schema:
        resposta = page.goto(url, timeout=ESPERA_PAGINA_MS)
        if resposta and resposta.status >= 400:  # o goto não lança erro em 4xx/5xx
            raise base.Parada("revisao_manual", "site_fora")
    page.wait_for_selector(PRIMEIRO, state="visible", timeout=ESPERA_PAGINA_MS)
    try:
        return resposta_schema.value.json()
    except (PlaywrightError, ValueError):
        raise base.Parada("revisao_manual", "formulario_mudou") from None


def _novo_contexto(navegador: Any) -> Any:
    # sem sessão salva; service worker bloqueado: as requisições dele escapariam da rota
    contexto = navegador.new_context(viewport=VIEWPORT, service_workers="block")
    contexto.set_default_timeout(base.TIMEOUT_MS)
    return contexto


def _guardar_falha(page: Page, contexto: Any, passo: str, motivo: str | None) -> None:
    """Tela + trace da falha final em robo-falhas/<execução>/; o trace (com a rede) vai com nome
    próprio para limpar_traces apagar em 24 h. O log leva só o caminho, o passo e o motivo."""
    execucao = base._EXECUCAO.get()
    try:
        pasta = base.pasta_da_falha(base.pasta_falhas(), str(execucao or uuid.uuid4()))
        page.screenshot(path=str(pasta / "tela.png"), full_page=True)
        contexto.tracing.stop(path=str(pasta / TRACE))
    except (OSError, PlaywrightError) as erro:
        log.warning("robô suhai %s: artefatos não salvos (%s)", execucao, type(erro).__name__)
        return
    log.warning(
        "robô suhai %s: parou no passo %s (%s); artefatos em %s", execucao, passo, motivo, pasta
    )


def limpar_traces(agora: float | None = None) -> int:
    """Apaga os traces da Suhai com mais de 24 h (os de outros robôs seguem a retenção deles)."""
    limite = (agora if agora is not None else time.time()) - RETENCAO_TRACE_SEGUNDOS
    apagados = 0
    for trace in base.pasta_falhas().glob(f"*/{TRACE}"):
        try:
            if trace.stat().st_mtime < limite:
                trace.unlink()
                apagados += 1
        except OSError:
            continue
    return apagados


Preencher = Callable[[Valores], Previa]


def preencher_no_navegador(url: str, app_env: str) -> Preencher:
    validar_url(url, app_env)
    host = urlparse(url).hostname

    def tentar(valores: Valores, n: int, ultima: bool) -> Previa:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                contexto = _novo_contexto(navegador)
                # sem snapshots nem screenshots; a rede fica no trace, apagado em 24 h
                contexto.tracing.start(screenshots=False, snapshots=False)

                def guarda(route: Route) -> None:
                    pedido = route.request
                    operacao = _operacao(pedido, host)
                    # preparar nunca envia nem anexa: mutation, upload e S3 morrem aqui
                    if (
                        not pode_requisitar(pedido.url, app_env)
                        or rastreador(pedido.url, host)
                        or _upload(pedido)
                        or operacao not in (None, "outro", *LEITURAS)
                    ):
                        route.abort()
                    elif operacao == "getConditionalFields":
                        # só os gatilhos saem; o resto do formulário fica na máquina
                        corpo = _so_gatilhos(_corpo(pedido)[0])
                        if corpo is None:
                            route.abort()
                        else:
                            route.continue_(post_data=corpo)
                    else:
                        route.continue_()

                contexto.route("**/*", guarda)
                page = contexto.new_page()
                base.reiniciar_prints()
                passos = base.Cronometro()
                try:
                    passos.append("abrir")
                    schema = abrir(page, url)
                    passos.append("schema")
                    conferir_schema(schema, valores)
                    previa = preencher_pagina(
                        page,
                        valores,
                        passos,
                        lambda nome: base.fotografar_previa(page, nome),
                    )
                    base._anotar_tempos(passos, None)
                    return previa
                except (base.Parada, PlaywrightError) as erro:
                    motivo = base._motivo(erro)
                    base._anotar_tempos(passos, motivo)
                    situacao = erro.situacao if isinstance(erro, base.Parada) else "revisao_manual"
                    if situacao == "revisao_manual" and (ultima or motivo not in TRANSITORIOS):
                        base._print_da_falha(page)
                        if motivo in base.MOTIVOS_ELEMENTO:
                            base.guardar_retrato(
                                page, valores, passos[-1], motivo, erro, preparo=True
                            )
                        _guardar_falha(page, contexto, passos[-1], motivo)
                    elif situacao == "revisao_manual":
                        base._print_local(page, f"tentativa-{n}-falha.png")
                    raise
                finally:
                    historico.fotografar_final(page)
            finally:
                navegador.close()

    def preencher(valores: Valores) -> Previa:
        total = len(ESPERAS_RETENTATIVA) + 1
        for n in range(1, total + 1):
            try:
                return tentar(valores, n, ultima=n == total)
            except (base.Parada, PlaywrightError) as erro:
                if n == total or base._motivo(erro) not in TRANSITORIOS:
                    raise
                log.info("robô suhai: %s na tentativa %d, refazendo", base._motivo(erro), n)
                time.sleep(ESPERAS_RETENTATIVA[n - 1])
        raise AssertionError("inalcançável")

    return preencher


# --- preparar ---


def dados_sha256_atual(engine: Engine, execucao: base.Execucao) -> bytes:
    with Session(engine) as s:
        return bytes(
            s.execute(
                text("SELECT robo_dados_sha256(:t, :p)"),
                {"t": execucao.tenant_id, "p": execucao.par_id},
            ).scalar_one()
        )


@batimento.durante("suhai")
def preparar_um(engine: Engine, preencher: Preencher, dono: uuid.UUID | None = None) -> str | None:
    """Situação final, 'lease_perdida' ou None (fila vazia)."""
    dono = dono or uuid.uuid4()
    execucao = base.reivindicar(engine, dono, LEASE_PREPARAR_SEGUNDOS, seguradora=SEGURADORA)
    if execucao is None:
        return None
    inicio = datetime.now(UTC)
    snap, dados_sha256, status = base.snapshot(engine, execucao)
    previa: Previa | None = None
    campos_erro: list[CampoComErro] = []
    falhas: list[Falha] = []
    prints: list[str] = []
    tempos: list[dict[str, Any]] = []
    marca = base._EXECUCAO.set(execucao.id)
    marca_falhas = base._FALHAS.set(falhas)
    marca_prints = base._PRINTS.set(prints)
    marca_tempos = base._TEMPOS.set(tempos)
    try:
        if base.canario_falhou(engine, execucao.tenant_id, SEGURADORA):
            raise base.Parada("bloqueado", "canario_falhou")
        conferir_antes(snap, status)
        valores = montar_valores(snap)
        anexos = ler_anexos(engine, execucao.tenant_id, snap)
        campos = preencher(valores)
        if dados_sha256_atual(engine, execucao) != dados_sha256:
            raise base.Parada("revisao_manual", "dados_mudaram")
        guardar_anexos(execucao.id, anexos)
        previa, situacao, motivo = campos + [a.item() for a in anexos], "previa_pronta", None
    except base.Parada as parada:
        situacao, motivo = parada.situacao, parada.motivo
        campos_erro = parada.campos_com_erro(SEGURADORA)
    except PlaywrightError as erro:
        log.warning("robô suhai %s: falha na página (%s)", execucao.id, type(erro).__name__)
        situacao, motivo = "revisao_manual", base._motivo_pagina(erro)
    except Exception as erro:  # noqa: BLE001 — preparar não envia nada; o motivo vai para a tela
        log.warning("robô suhai %s: falha no preparo (%s)", execucao.id, type(erro).__name__)
        situacao, motivo = "revisao_manual", "tela"
    finally:
        base._EXECUCAO.reset(marca)
        base._FALHAS.reset(marca_falhas)
        base._PRINTS.reset(marca_prints)
        base._TEMPOS.reset(marca_tempos)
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
        diagnostico=diagnostico_campos(SEGURADORA, motivo, campos_erro),
    )
    historico.registrar_execucao(
        engine,
        execucao.tenant_id,
        SEGURADORA,
        inicio,
        "prévia",
        situacao if ok else "lease_perdida",
        motivo if ok else None,
        campos_erro if ok else [],
        par_id=execucao.par_id,
        previa=caminhos_prints(execucao.id, prints) if ok else (),
    )
    if not ok:
        log.warning("robô suhai %s: lease perdida, resultado descartado", execucao.id)
        return "lease_perdida"
    if previa is None:
        shutil.rmtree(pasta_anexos(execucao.id), ignore_errors=True)
        base.diagnosticar_falhas(engine, execucao.id, falhas)  # falha de página: IA, se houver
        gravar_diagnostico(engine, execucao.id, motivo)
    log.info("robô suhai %s: %s%s", execucao.id, situacao, f" ({motivo})" if motivo else "")
    if tempos:
        log.info("robô suhai %s: tempos %s", execucao.id, json.dumps(tempos))
    return situacao


# --- finalizar ---


@dataclass
class Envio:
    """Estado do envio visto pela rota (a barreira). Nunca guarda valores de campo."""

    visto: bool = False  # a página tentou a submitPublicForm (ou outra mutation)
    fechado: bool = False  # captcha ou erro: daqui em diante nada de escrita sai
    clicou: bool = False  # depois do clique, só a submitPublicForm e o hCaptcha
    liberada: bool = False  # intenção gravada: a mutation saiu
    parada: base.Parada | None = None
    resposta: tuple[int, Any] | None = None
    respondeu: bool = False
    subiu_anexo: bool = False


Conferir = Callable[[Previa], None]  # campos lidos da página; Parada = não anexa nem clica
Liberar = Callable[[Any], None]  # filledFields; Parada = a mutation não sai
Enviar = Callable[[Valores, list[Anexo], Conferir, Liberar], str]


def _protocolo(resposta: tuple[int, Any] | None) -> str:
    if resposta is None:
        raise Indeterminado("envio_sem_confirmacao")
    status, corpo = resposta
    if isinstance(corpo, dict) and corpo.get("errors"):
        raise Indeterminado("envio_recusado")
    try:
        protocolo = corpo["data"]["submitPublicForm"]["repoItem"]["id"]
    except (KeyError, TypeError):
        raise Indeterminado("envio_sem_confirmacao") from None
    if status != 200 or not isinstance(protocolo, (str, int)) or not str(protocolo).strip():
        raise Indeterminado("envio_sem_confirmacao")
    return str(protocolo)[:100]


def anexar(page: Page, anexos: list[Anexo], envio: Envio) -> None:
    """Um arquivo por vez, escopado ao campo; espera o nome na lista do campo (60 s cada)."""
    for anexo in anexos:
        batimento.passo()  # até 60 s cada
        bloco = page.locator(f"#publicForm-Attachment-{anexo.campo}")
        bloco.locator("[data-testid=attachments-input-file]").set_input_files(
            {"name": anexo.nome, "mimeType": anexo.mime, "buffer": anexo.dados}
        )
        envio.subiu_anexo = True
        try:
            bloco.get_by_text(anexo.nome, exact=True).first.wait_for(
                state="visible", timeout=ESPERA_UPLOAD_MS
            )
        except PlaywrightTimeout:
            raise base.Parada("abortada", "upload_falhou") from None


def clicar_e_esperar(page: Page, envio: Envio) -> str:
    """Regra 10.5/10.6: clica em "Enviar Cadastro" e espera a mutation, o desafio ou nada."""
    if envio.visto:  # alguma mutation estranha já foi barrada no preenchimento
        raise envio.parada or base.Parada("abortada", "requisicao_inesperada")
    envio.clicou = True
    page.click(ENVIAR)
    fim = time.monotonic() + ESPERA_CAPTCHA_MS / 1000
    while not envio.visto:
        if page.locator(DESAFIO).first.is_visible():
            envio.fechado = True  # antes de print, close ou raise: um submit atrasado morre
            raise base.Parada("abortada", "captcha_desafio")  # o robô nunca resolve captcha
        if time.monotonic() >= fim:
            envio.fechado = True
            raise base.Parada("abortada", "captcha_sem_resposta")
        page.wait_for_timeout(200)
    if envio.parada is not None:
        raise envio.parada
    fim = time.monotonic() + (ESPERA_CONFIRMACAO_MS + 5_000) / 1000
    while not envio.respondeu and time.monotonic() < fim:
        page.wait_for_timeout(200)
    protocolo = _protocolo(envio.resposta)
    try:  # reforço, não prova
        page.get_by_text("Pedido de cadastro enviado.").first.wait_for(timeout=5_000)
    except PlaywrightError:
        log.info("robô suhai: enviado sem a mensagem de confirmação na página")
    return protocolo


def enviar_no_navegador(url: str, app_env: str) -> Callable[[Envio], Enviar]:
    validar_url(url, app_env)
    host = urlparse(url).hostname

    def para(envio: Envio) -> Enviar:
        def enviar(
            valores: Valores, anexos: list[Anexo], conferir: Conferir, liberar: Liberar
        ) -> str:
            with sync_playwright() as pw:
                navegador = pw.chromium.launch(headless=True)
                try:
                    contexto = _novo_contexto(navegador)

                    def submeter(route: Route) -> None:
                        """A barreira: compara, grava a intenção e só então deixa sair."""
                        if envio.visto or envio.fechado:  # nunca duas; nada depois do captcha
                            route.abort()
                            return
                        envio.visto = True
                        try:
                            liberar(
                                (route.request.post_data_json or {})["variables"]["filledFields"]
                            )
                        except base.Parada as parada:
                            envio.parada = parada
                        except Exception as erro:  # noqa: BLE001 — na dúvida, não sai
                            log.warning("robô suhai: barreira falhou (%s)", type(erro).__name__)
                            envio.parada = base.Parada("abortada", "barreira_falhou")
                        if envio.parada is not None:
                            route.abort()
                            return
                        envio.liberada = True
                        try:
                            resposta = route.fetch(timeout=ESPERA_CONFIRMACAO_MS)
                            try:
                                corpo = resposta.json()
                            except (PlaywrightError, ValueError):
                                corpo = None
                            envio.resposta = (resposta.status, corpo)
                            route.fulfill(response=resposta)
                        except PlaywrightError:
                            route.abort()
                        finally:
                            envio.respondeu = True

                    def guarda(route: Route) -> None:
                        pedido = route.request
                        operacao = _operacao(pedido, host)
                        captcha = any(
                            _do_dominio((urlparse(pedido.url).hostname or "").lower(), d)
                            for d in HOSTS_CAPTCHA
                        )
                        if not pode_requisitar(pedido.url, app_env) or rastreador(pedido.url, host):
                            route.abort()
                        elif operacao == SUBMIT:
                            submeter(route)
                        elif operacao == "mutation":  # qualquer outra: barra e encerra o envio
                            if not envio.visto:
                                envio.visto = True
                                envio.parada = base.Parada("abortada", "requisicao_inesperada")
                            route.abort()
                        elif operacao is not None and (envio.fechado or operacao == "?"):
                            route.abort()
                        elif operacao is not None and envio.clicou and not captcha:
                            route.abort()  # depois do clique: só a allowlist
                        else:
                            route.continue_()

                    contexto.route("**/*", guarda)
                    page = contexto.new_page()
                    passos = batimento.Passos()
                    try:
                        passos.append("abrir")
                        schema = abrir(page, url)
                        conferir_schema(schema, valores)
                        passos.append("preencher")
                        # as seções batem o ponto numa lista à parte: a falha grava "preencher"
                        conferir(preencher_pagina(page, valores, batimento.Passos()))
                        passos.append("anexos")
                        anexar(page, anexos, envio)
                        passos.append("enviar")
                        return clicar_e_esperar(page, envio)
                    except (base.Parada, PlaywrightError) as erro:
                        envio.fechado = True  # antes do print e do close
                        if isinstance(erro, base.Parada) and erro.motivo == "captcha_desafio":
                            base._print_local(page, "captcha.png")  # só no disco
                        elif not envio.liberada:
                            base.guardar_retrato(
                                page, valores, passos[-1], base._motivo(erro), erro
                            )
                        raise
                    finally:
                        historico.fotografar_final(page)
                finally:
                    navegador.close()

        return enviar

    return para


def _gravar_intencao(
    engine: Engine, execucao: fin.Finalizacao, dono: uuid.UUID, previa_aprovada: Previa
) -> tuple[Liberar, dict[str, bool]]:
    marcas = {"intencao": False, "zeros": False}

    def liberar(filled: Any) -> None:
        erradas, zeros = divergencias(filled, previa_aprovada)
        if erradas:
            log.warning("robô suhai %s: filledFields diverge em %s", execucao.id, erradas)
            raise base.Parada("abortada", "valor_divergente")
        fin.registrar_intencao(engine, execucao, dono, execucao.aprovada_hash)
        marcas["intencao"] = True  # daqui em diante, qualquer falha é envio_indeterminado
        marcas["zeros"] = zeros  # camada 2 da regra 7: envia e registra no diagnóstico

    return liberar, marcas


def _previa_aprovada(engine: Engine, execucao: fin.Finalizacao) -> Previa:
    with Session(engine) as s:
        previa = s.execute(
            text("SELECT previa FROM robo_execucoes WHERE id = :id"),
            {"id": execucao.previa_execucao_id},
        ).scalar_one()
    return list(previa or [])


@batimento.durante("suhai")
def enviar_um(
    engine: Engine, enviar: Callable[[Envio], Enviar], dono: uuid.UUID | None = None
) -> str | None:
    """Situação final, 'lease_perdida' ou None (nada aprovado na fila)."""
    dono = dono or uuid.uuid4()
    execucao = fin.reivindicar(engine, dono, LEASE_ENVIO_SEGUNDOS, seguradora=SEGURADORA)
    if execucao is None:
        return None
    inicio = datetime.now(UTC)
    falhas: list[Falha] = []
    marca = base._FALHAS.set(falhas)
    marca_execucao = base._EXECUCAO.set(execucao.id)  # print do captcha em robo-falhas/<execução>
    envio = Envio()
    extra: dict[str, Any] = {}
    try:
        situacao, motivo = _enviar(engine, enviar(envio), dono, execucao, envio, extra)
    finally:
        base._FALHAS.reset(marca)
        base._EXECUCAO.reset(marca_execucao)
    if envio.subiu_anexo and not envio.liberada:
        extra["anexos_orfaos"] = True  # já no S3 do Pipefy, sem cartão; não há como apagar
    fin.registrar_rodada_envio(engine, execucao, SEGURADORA, inicio, situacao)
    if situacao not in fin.SEM_FALHA:
        if motivo not in CAUSAS and motivo not in ("valor_divergente", "envio_recusado"):
            base.diagnosticar_falhas(engine, execucao.id, falhas)
        gravar_diagnostico(engine, execucao.id, motivo, extra)
    elif situacao == "enviado" and extra:
        gravar_diagnostico(
            engine,
            execucao.id,
            None,
            extra,
            "O formulário perdeu o zero à esquerda de um número (confira CEP, agência e conta na"
            " Suhai).",
        )
    return situacao


def _enviar(
    engine: Engine,
    enviar: Enviar,
    dono: uuid.UUID,
    execucao: fin.Finalizacao,
    envio: Envio,
    extra: dict[str, Any],
) -> tuple[str, str | None]:
    motivo = fin.motivo_recusa(engine, execucao)  # antes de abrir o navegador
    if motivo is not None:
        return fin._fim_antes(engine, execucao, dono, "abortada", motivo), motivo
    snap, dados_sha256, status = base.snapshot(
        engine, base.Execucao(execucao.id, execucao.tenant_id, execucao.par_id)
    )
    aprovada = _previa_aprovada(engine, execucao)
    liberar, marcas = _gravar_intencao(engine, execucao, dono, aprovada)

    anexos: list[Anexo] = []

    def conferir(campos: Previa) -> None:
        previa = campos + [a.item() for a in anexos]
        if previa_sha256(dados_sha256, previa) != execucao.aprovada_hash:
            raise base.Parada("abortada", "hash_divergente")

    try:
        conferir_antes(snap, status)
        valores = montar_valores(snap)
        anexos += anexos_guardados(execucao.previa_execucao_id, aprovada)
        protocolo = enviar(valores, anexos, conferir, liberar)
    except Indeterminado as erro:
        return fin._indeterminado(engine, execucao, erro.motivo), erro.motivo
    except base.Parada as parada:
        if marcas["intencao"]:
            motivo = "envio_sem_confirmacao"
            return fin._indeterminado(engine, execucao, motivo), motivo
        return (
            fin._fim_antes(
                engine, execucao, dono, "abortada", parada.motivo, robo=SEGURADORA, parada=parada
            ),
            parada.motivo,
        )
    except Exception as erro:  # noqa: BLE001 — depois da intenção nada pode virar "não enviado"
        log.warning("robô suhai %s: falha no envio (%s)", execucao.id, type(erro).__name__)
        if marcas["intencao"]:
            return fin._indeterminado(engine, execucao, "erro_pos_clique"), "erro_pos_clique"
        motivo = base._motivo_pagina(erro) if isinstance(erro, PlaywrightError) else "tela"
        return fin._fim_antes(engine, execucao, dono, "abortada", motivo), motivo
    if marcas["zeros"]:
        extra["zeros_perdidos"] = True
    try:
        fin.concluir(engine, execucao, dono, protocolo)
    except Exception as erro:  # noqa: BLE001 — já enviado: nunca reenviar nem derrubar o worker
        # lease perdida ou banco fora: a lease vence e o recuperador marca envio_indeterminado
        log.warning("robô suhai %s: envio sem registro (%s)", execucao.id, type(erro).__name__)
        return "lease_perdida", None
    shutil.rmtree(pasta_anexos(execucao.previa_execucao_id), ignore_errors=True)
    log.info("robô suhai %s: enviado", execucao.id)
    return "enviado", None


# --- canário (regra 12) ---

Verificar = Callable[[], Any]  # devolve o schema


def verificar_no_navegador(url: str, app_env: str) -> Verificar:
    validar_url(url, app_env)
    host = urlparse(url).hostname

    def verificar() -> Any:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                contexto = _novo_contexto(navegador)

                def guarda(route: Route) -> None:
                    pedido = route.request
                    leitura = pedido.method == "GET" or _operacao(pedido, host) in LEITURAS
                    if leitura and not _upload(pedido) and pode_requisitar(pedido.url, app_env):
                        route.continue_()
                    else:
                        route.abort()

                contexto.route("**/*", guarda)
                return abrir(contexto.new_page(), url)
            finally:
                navegador.close()

    return verificar


@dataclass
class AgendaCanario:
    """24 h entre canários; depois de falha, 15 min, até 3 extras por dia."""

    proximo: float = float("-inf")
    dia: date | None = None
    extras: int = 0

    def devido(self, relogio: float) -> bool:
        return relogio >= self.proximo

    def registrar(self, ok: bool, relogio: float, hoje: date) -> None:
        if hoje != self.dia:
            self.dia, self.extras = hoje, 0
        espera = CANARIO_INTERVALO_S
        if not ok and self.extras < CANARIO_MAX_RETENTATIVAS:
            self.extras += 1
            espera = CANARIO_RETENTATIVA_S
        self.proximo = relogio + espera


def verificar_canario(engine: Engine, verificar: Verificar) -> tuple[int, bool]:
    """Uma verificação da página; o resultado vai para cada tenant com a Suhai configurada."""
    erro: str | None = None
    try:
        schema = verificar()
        abriu = True
    except (base.Parada, PlaywrightError) as falha:
        schema, abriu, erro = None, False, f"página não abriu ({type(falha).__name__})"
    with Session(engine) as s, s.begin():
        configs = s.execute(
            text("SELECT tenant_id, valores_fixos FROM seguradora_config WHERE seguradora = :s"),
            {"s": SEGURADORA},
        ).all()
        todos_ok = True
        for linha in configs:
            falhos = problemas_canario(schema, linha.valores_fixos or {}) if abriu else []
            situacao = "ok" if abriu and not falhos else "falha"
            todos_ok = todos_ok and situacao == "ok"
            s.execute(
                text("SELECT robo_registrar_canario(:t, :s, :sit, :e1, :fx, :falhos, :erro)"),
                {
                    "t": linha.tenant_id,
                    "s": SEGURADORA,
                    "sit": situacao,
                    "e1": abriu,
                    "fx": abriu and not falhos,
                    "falhos": falhos,
                    "erro": erro,
                },
            )
    log.info("robô suhai: canário em %d tenant(s)%s", len(configs), f" ({erro})" if erro else "")
    return len(configs), todos_ok


def main(argv: list[str] | None = None) -> int:
    configurar_logs()
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--uma-vez", action="store_true", help="esvazia a fila e sai")
    parser.add_argument("--intervalo", type=float, default=30.0)
    args = parser.parse_args(argv)
    settings = get_settings()
    if not settings.migration_database_url:
        print("Defina MIGRATION_DATABASE_URL (papel crm_owner).", file=sys.stderr)
        return 2
    from app.robos.batimento import bater
    from app.robos.canario import dia_util

    url = os.environ.get("SUHAI_URL", "")
    try:
        preencher = preencher_no_navegador(url, settings.app_env)
        enviar = enviar_no_navegador(url, settings.app_env)
        verificar = verificar_no_navegador(url, settings.app_env)
    except UrlRecusada as erro:
        print(f"SUHAI_URL recusada: {erro}", file=sys.stderr)
        return 2
    engine = create_engine(sqlalchemy_url(settings.migration_database_url), hide_parameters=True)
    try:
        ultima_batida = float("-inf")
        canario = AgendaCanario()
        while True:
            try:
                if time.monotonic() - ultima_batida >= 60:
                    bater(engine, SEGURADORA, "ok")
                    limpar_anexos()
                    limpar_prints()
                    limpar_traces()
                    base.limpar_falhas(base.pasta_falhas())
                    ultima_batida = time.monotonic()
                if canario.devido(time.monotonic()) and dia_util(date.today()):
                    _, ok = verificar_canario(engine, verificar)
                    canario.registrar(ok, time.monotonic(), date.today())
                preparado = preparar_um(engine, preencher)
                enviado = enviar_um(engine, enviar)
            except Exception as erro:  # noqa: BLE001 — banco ou rede fora: espera e tenta de novo
                log.warning("robô suhai: volta do laço falhou (%s)", type(erro).__name__)
                if args.uma_vez:
                    return 1
                time.sleep(args.intervalo)
                continue
            if preparado is not None or enviado is not None:
                continue
            if args.uma_vez:
                return 0
            time.sleep(args.intervalo)
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
