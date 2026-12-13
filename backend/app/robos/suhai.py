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
from datetime import date
from typing import Any
from urllib.parse import urlparse

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Page, Request, Route, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from app.db import sqlalchemy_url
from app.publico.documentos import EXTENSAO_DO_MIME, caminho_da_chave
from app.robos import excelsior as base
from app.robos import finalizar as fin
from app.robos.catalogo import CATALOGO
from app.robos.diagnostico import Falha
from app.robos.mapfre import _gravar_privado, limpar_anexos, pasta_anexos
from app.robos.previa import (
    UrlRecusada,
    limpar_prints,
    pasta_prints,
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
MUTATION = re.compile(r"(?:^|\})\s*mutation\b")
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
        super().__init__("revisao_manual", "faltam_dados_socios")
        self.campos = campos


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
    email = fixos.get("assessoria_email")
    if (
        fixos.get("como_conheceu") != "Assessoria"
        or not isinstance(fixos.get("assessoria_nome"), str)
        or not fixos["assessoria_nome"].strip()
        or not isinstance(email, str)
        or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email)
    ):
        raise base.Parada("revisao_manual", "config_incompleta")


def conferir_antes(snap: dict[str, Any], status: str) -> None:
    if snap["par"]["seguradora"] != SEGURADORA:
        raise base.Parada("bloqueado", "seguradora_sem_robo")
    if status != "pronto_para_envio":
        raise base.Parada("bloqueado", "status_invalido")
    if not (snap.get("aceite") or {}).get("ciencia"):
        raise base.Parada("bloqueado", "sem_aceite")
    if (snap.get("pedido") or {}).get("duplicado_de"):
        raise base.Parada("bloqueado", "duplicado")
    conferir_fixos((snap.get("config") or {}).get("valores_fixos") or {})


def montar_valores(snap: dict[str, Any]) -> Valores:
    """Os valores de cada campo do site, só a partir do snapshot (regras 5, 6 e 7).

    Qualquer falta para aqui, sem tocar no site. O banco do site ("NNN - Nome") só sai do schema.
    """
    p = snap["pedido"]
    b = snap.get("bancario") or {}
    fixos = snap["config"]["valores_fixos"]
    resp = responsavel(snap) or {}
    faltam = [f"socio_{k}" for k in ("nome", "cpf", "email") if not resp.get(k)]
    if not resp:
        faltam = ["socio_responsavel"]
    if not p.get("data_fundacao"):
        faltam.append("data_fundacao")
    if p.get("retem_inss") is None:
        faltam.append("retem_inss")
    elif p["retem_inss"] and not (p.get("retem_inss_seguradora") and p.get("retem_inss_cnpj")):
        faltam.append("retem_inss_seguradora")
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
        raise Faltam(faltam)
    if len(outras) > 3:
        raise base.Parada("revisao_manual", "outras_corretoras_demais")
    numero = re.sub(r"\s+", "", str(p["numero"]))
    if not numero.isdigit():
        raise base.Parada("revisao_manual", "numero_nao_numerico")
    digito = str(b["digito"]).strip()
    if not digito.isdigit():
        raise base.Parada("revisao_manual", "digito_conta_x")
    celular = _celular(p.get("whatsapp")) or _celular(p.get("telefone"))
    if celular is None:
        raise base.Parada("revisao_manual", "celular_ausente")
    ccm = _digitos(p.get("inscricao_municipal")) if sede_sao_paulo(p) else ""
    fundacao = date.fromisoformat(str(p["data_fundacao"])[:10])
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


def zeros_perdidos(corpo: Any, valores: Valores) -> list[str]:
    """Camada 1 (regra 7): rótulos dos campos numéricos que o getConditionalFields mandou sem o
    zero à esquerda (ou como número JSON). Sem os campos no corpo, não conclui nada ([])."""
    try:
        atuais = {
            str(i["fieldId"]): i.get("fieldValue") for i in corpo["variables"]["currentFieldValues"]
        }
    except (KeyError, TypeError):
        return []
    perdidos = []
    for c in CAMPOS:
        valor = valores.get(c.campo)
        if c.schema != "number" or not valor or not valor.startswith("0"):
            continue
        if c.field_id not in atuais:
            continue
        enviado = atuais[c.field_id]
        if not isinstance(enviado, str) or enviado != valor:
            if (_numero_enviado(enviado) or "").lstrip("0") == valor.lstrip("0"):
                perdidos.append(c.rotulo)
    return perdidos


def item_aviso(rotulos: list[str]) -> dict[str, Any]:
    return {
        "etapa": "aviso",
        "campo": "zero_a_esquerda",
        "valor": "o formulário da Suhai remove o zero à esquerda de: " + ", ".join(rotulos),
    }


def _grupos_data(valor: Any) -> list[int]:
    return sorted(int(g) for g in re.findall(r"\d+", str(valor or ""))[:3])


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
        grupos = _grupos_data(enviado)
        return len(grupos) == 3 and grupos == _grupos_data(previsto), False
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
            if not isinstance(enviado, list) or len(enviado) != anexos[fid]:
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
    rg = por_tipo.get("socio_rg") or por_tipo.get("socio_cpf")
    cpf = por_tipo.get("socio_cpf") or por_tipo.get("socio_rg")
    simples = por_tipo.get("declaracao_simples")
    if (
        not rg
        or not cpf
        or not por_tipo.get("contrato_social")
        or (p.get("simples") is True and sede_sao_paulo(p) and not simples)
    ):
        raise base.Parada("revisao_manual", "documento_ausente")
    anexos: list[Anexo] = []
    for campo, nome, arquivos in (
        (ANEXO_RG, "rg_socio", rg),
        (ANEXO_CPF, "cpf_socio", cpf),
        (ANEXO_CONTRATO, "contrato_social", por_tipo["contrato_social"]),
        (ANEXO_SIMPLES, "declaracao_simples", simples or []),
        (ANEXO_ISENCOES, "declaracao_isencoes", por_tipo.get("declaracao_isencoes") or []),
    ):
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
                " CASE WHEN diagnostico IS NULL THEN CAST(:d AS jsonb)"
                " ELSE diagnostico || CAST(:x AS jsonb) END WHERE id = :id"
            ),
            {"id": execucao_id, "d": json.dumps(diagnostico), "x": json.dumps(extra or {})},
        )


# --- página ---


def _operacao(request: Request) -> str | None:
    """Operação GraphQL de um POST ao public_api; '?' quando não dá para saber."""
    if request.method != "POST" or not urlparse(request.url).path.endswith("/public_api"):
        return None
    try:
        corpo = request.post_data_json
    except (PlaywrightError, ValueError):
        return "?"
    if not isinstance(corpo, dict):
        return "?"
    nome = corpo.get("operationName")
    if MUTATION.search(str(corpo.get("query") or "")):
        return SUBMIT if nome == SUBMIT else "mutation"
    return nome if isinstance(nome, str) and nome in LEITURAS else "?"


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
    # máscara aplicada (o valor ganha pontuação) ou a recusa do dígito verificador
    _esperar(
        page,
        "s => /\\D/.test(document.querySelector(s)?.value || '')"
        " || document.body.innerText.includes('Invalid document ID')",
        campo.seletor,
    )
    try:  # a validação é no blur e pode vir logo depois da máscara
        page.get_by_text("Invalid document ID").first.wait_for(state="visible", timeout=500)
    except PlaywrightTimeout:
        return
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
    volta da página (mais o aviso dos zeros, regra 7). Não anexa nada."""
    passo = (passos if passos is not None else []).append
    corpo_condicional: Any = None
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
        elif campo.tipo == "Radio" and campo.campo == "outra_corretora":
            # último gatilho, depois de todos os números: o corpo do getConditionalFields
            # mostra como o site guarda os números (camada 1 dos zeros, regra 7)
            passo("zeros")
            try:
                with page.expect_request(
                    lambda r: _operacao(r) == "getConditionalFields",
                    timeout=ESPERA_CONDICIONAL_MS,
                ) as pedido:
                    _radio(page, campo, valor)
                corpo_condicional = pedido.value.post_data_json
            except (PlaywrightTimeout, ValueError):
                corpo_condicional = None
            passo(campo.etapa)
        elif campo.tipo == "Radio":
            _radio(page, campo, valor)
        else:
            page.fill(campo.seletor, valor)
    passo("previa")
    previa = ler_previa(page, valores)
    conferir_leitura(previa, valores)
    if rotulos := zeros_perdidos(corpo_condicional, valores):
        previa.append(item_aviso(rotulos))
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
    with page.expect_response(
        lambda r: _operacao(r.request) == SCHEMA, timeout=ESPERA_SCHEMA_MS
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
    contexto = navegador.new_context(viewport=VIEWPORT)  # sem sessão salva
    contexto.set_default_timeout(base.TIMEOUT_MS)
    return contexto


Preencher = Callable[[Valores], Previa]


def preencher_no_navegador(url: str, app_env: str) -> Preencher:
    validar_url(url, app_env)
    host = urlparse(url).hostname

    def tentar(valores: Valores, n: int, ultima: bool) -> Previa:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                contexto = _novo_contexto(navegador)
                contexto.tracing.start(screenshots=True, snapshots=True)

                def guarda(route: Route) -> None:
                    pedido = route.request
                    # preparar nunca envia nem anexa: mutation, upload e S3 morrem aqui
                    if (
                        not pode_requisitar(pedido.url, app_env)
                        or rastreador(pedido.url, host)
                        or _upload(pedido)
                        or _operacao(pedido) not in (None, *LEITURAS)
                    ):
                        route.abort()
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
                        lambda nome: base.guardar_print(nome, page.screenshot()),
                    )
                    base._anotar_tempos(passos, None)
                    return previa
                except (base.Parada, PlaywrightError) as erro:
                    motivo = base._motivo(erro)
                    base._anotar_tempos(passos, motivo)
                    situacao = erro.situacao if isinstance(erro, base.Parada) else "revisao_manual"
                    if situacao == "revisao_manual" and (ultima or motivo not in TRANSITORIOS):
                        base._print_da_falha(page)
                        base.guardar_retrato(page, valores, passos[-1], motivo, erro)
                        base._guardar_falha(page, contexto, passos[-1], motivo)
                    elif situacao == "revisao_manual":
                        base._print_local(page, f"tentativa-{n}-falha.png")
                    raise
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


def preparar_um(engine: Engine, preencher: Preencher, dono: uuid.UUID | None = None) -> str | None:
    """Situação final, 'lease_perdida' ou None (fila vazia)."""
    dono = dono or uuid.uuid4()
    execucao = base.reivindicar(engine, dono, LEASE_PREPARAR_SEGUNDOS, seguradora=SEGURADORA)
    if execucao is None:
        return None
    snap, dados_sha256, status = base.snapshot(engine, execucao)
    previa: Previa | None = None
    detalhe = ""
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
    except Faltam as faltam:
        situacao, motivo, detalhe = (
            faltam.situacao,
            faltam.motivo,
            " Faltam: " + ", ".join(faltam.campos),
        )
    except base.Parada as parada:
        situacao, motivo = parada.situacao, parada.motivo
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
    if not ok:
        log.warning("robô suhai %s: lease perdida, resultado descartado", execucao.id)
        return "lease_perdida"
    if previa is None:
        shutil.rmtree(pasta_anexos(execucao.id), ignore_errors=True)
        base.diagnosticar_falhas(engine, execucao.id, falhas)  # falha de página: IA, se houver
        gravar_diagnostico(engine, execucao.id, motivo, detalhe=detalhe)
    log.info("robô suhai %s: %s%s", execucao.id, situacao, f" ({motivo})" if motivo else "")
    if tempos:
        log.info("robô suhai %s: tempos %s", execucao.id, json.dumps(tempos))
    return situacao


# --- finalizar ---


@dataclass
class Envio:
    """Estado do envio visto pela rota (a barreira). Nunca guarda valores de campo."""

    visto: bool = False  # a página tentou a submitPublicForm
    liberada: bool = False  # intenção gravada: a mutation saiu
    parada: base.Parada | None = None
    resposta: tuple[int, Any] | None = None
    respondeu: bool = False
    subiu_anexo: bool = False


Conferir = Callable[[Previa], None]  # hash da prévia refeita; Parada = não anexa nem clica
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
    page.click(ENVIAR)
    fim = time.monotonic() + ESPERA_CAPTCHA_MS / 1000
    while not envio.visto:
        if page.locator(DESAFIO).first.is_visible():
            raise base.Parada("abortada", "captcha_desafio")  # o robô nunca resolve captcha
        if time.monotonic() >= fim:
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
                        if envio.visto:  # nunca duas mutations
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
                            envio.parada = base.Parada("abortada", "valor_divergente")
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
                        operacao = _operacao(pedido)
                        if not pode_requisitar(pedido.url, app_env) or rastreador(pedido.url, host):
                            route.abort()
                        elif operacao == SUBMIT:
                            submeter(route)
                        elif operacao not in (None, *LEITURAS):
                            route.abort()
                        else:
                            route.continue_()

                    contexto.route("**/*", guarda)
                    page = contexto.new_page()
                    passos = ["abrir"]
                    try:
                        schema = abrir(page, url)
                        conferir_schema(schema, valores)
                        passos.append("preencher")
                        previa = preencher_pagina(page, valores)
                        conferir(previa + [a.item() for a in anexos])
                        passos.append("anexos")
                        anexar(page, anexos, envio)
                        passos.append("enviar")
                        return clicar_e_esperar(page, envio)
                    except (base.Parada, PlaywrightError) as erro:
                        if isinstance(erro, base.Parada) and erro.motivo == "captcha_desafio":
                            base._print_local(page, "captcha.png")  # só no disco
                        elif not envio.liberada:
                            base.guardar_retrato(
                                page, valores, passos[-1], base._motivo(erro), erro
                            )
                        raise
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
        marcas["zeros"] = zeros and not any(i.get("etapa") == "aviso" for i in previa_aprovada)

    return liberar, marcas


def _previa_aprovada(engine: Engine, execucao: fin.Finalizacao) -> Previa:
    with Session(engine) as s:
        previa = s.execute(
            text("SELECT previa FROM robo_execucoes WHERE id = :id"),
            {"id": execucao.previa_execucao_id},
        ).scalar_one()
    return list(previa or [])


def enviar_um(
    engine: Engine, enviar: Callable[[Envio], Enviar], dono: uuid.UUID | None = None
) -> str | None:
    """Situação final, 'lease_perdida' ou None (nada aprovado na fila)."""
    dono = dono or uuid.uuid4()
    execucao = fin.reivindicar(engine, dono, LEASE_ENVIO_SEGUNDOS, seguradora=SEGURADORA)
    if execucao is None:
        return None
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
    if situacao not in ("enviado", "lease_perdida"):
        if motivo not in CAUSAS and motivo not in ("valor_divergente", "envio_recusado"):
            base.diagnosticar_falhas(engine, execucao.id, falhas)
        gravar_diagnostico(engine, execucao.id, motivo, extra)
    elif situacao == "enviado" and extra:
        gravar_diagnostico(
            engine,
            execucao.id,
            None,
            extra,
            "O formulário perdeu o zero à esquerda de um número sem o aviso na prévia.",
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

    def conferir(previa: Previa) -> None:
        if previa_sha256(dados_sha256, previa) != execucao.aprovada_hash:
            raise base.Parada("abortada", "hash_divergente")

    try:
        conferir_antes(snap, status)
        valores = montar_valores(snap)
        anexos = anexos_guardados(execucao.previa_execucao_id, aprovada)
        protocolo = enviar(valores, anexos, conferir, liberar)
    except Indeterminado as erro:
        return fin._indeterminado(engine, execucao, erro.motivo), erro.motivo
    except base.Parada as parada:
        if marcas["intencao"]:
            motivo = "envio_sem_confirmacao"
            return fin._indeterminado(engine, execucao, motivo), motivo
        return fin._fim_antes(engine, execucao, dono, "abortada", parada.motivo), parada.motivo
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

    def verificar() -> Any:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                contexto = _novo_contexto(navegador)

                def guarda(route: Route) -> None:
                    pedido = route.request
                    leitura = pedido.method == "GET" or _operacao(pedido) in LEITURAS
                    if leitura and not _upload(pedido) and pode_requisitar(pedido.url, app_env):
                        route.continue_()
                    else:
                        route.abort()

                contexto.route("**/*", guarda)
                return abrir(contexto.new_page(), url)
            finally:
                navegador.close()

    return verificar


def verificar_canario(engine: Engine, verificar: Verificar) -> int:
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
        for linha in configs:
            falhos = problemas_canario(schema, linha.valores_fixos or {}) if abriu else []
            situacao = "ok" if abriu and not falhos else "falha"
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
    return len(configs)


def main(argv: list[str] | None = None) -> int:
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
        ultima_batida = ultimo_canario = float("-inf")
        while True:
            try:
                if time.monotonic() - ultima_batida >= 60:
                    bater(engine, SEGURADORA, "ok")
                    limpar_anexos()
                    limpar_prints()
                    base.limpar_falhas(base.pasta_falhas())
                    ultima_batida = time.monotonic()
                if time.monotonic() - ultimo_canario >= 24 * 3600 and dia_util(date.today()):
                    verificar_canario(engine, verificar)
                    ultimo_canario = time.monotonic()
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
