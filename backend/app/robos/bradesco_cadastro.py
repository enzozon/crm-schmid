"""uv run python -m app.robos.bradesco_cadastro [--uma-vez] [--intervalo S]  (spec 028)

Worker do robô Bradesco de pré-credenciamento ("Seja um corretor"), no padrão da Excelsior (fila
robo_execucoes, lease, prévia com hash, aprovação do gestor, intenção em COMMIT próprio), em
processo próprio e com Chromium próprio, sem perfil e sem sessão: nunca o Chrome nem os serviços
da coleta do Bradesco. Operador (crm_owner, MIGRATION_DATABASE_URL). O site é público
(BRADESCO_CADASTRO_URL), sem login e sem captcha no cadastro; o robô nunca abre o acompanhamento.

1. preparar: confere bloqueios, config, dados (026), sócios e documentos ANTES de abrir o
   navegador; anda tela a tela (#/credenciamento -> #/lista-sucursal -> #/pessoa-juridica),
   preenche tudo, preenche cada sócio e clica em "Cancelar" do painel, e PARA antes de "Validar".
   Não anexa nada (o anexo sobe ao servidor na seleção do arquivo). A prévia é lida de volta da
   página; os bytes dos anexos ficam em $CRM_RAIZ/robo-anexos/<execução>/ (24 h).
2. finalizar (aprovação do gestor): recheca no banco; refaz o preparo; barreira 1 (hash) antes do
   primeiro anexo; anexa; salva cada sócio; "Validar"; barreira 2 (hash relido na tela de
   validação) e intenção (COMMIT próprio); "Salvar"; protocolo no par.
3. sondagem (1x por dia útil, a partir da hora da config): passos 1 a 3 com o CNPJ de cada par
   enviado; nunca escolhe sucursal nem abre o formulário. Também aos 5 e 30 min de um envio
   indeterminado.
4. canário (1x por dia útil): só GET; confere a página, os JSONs e o contrato do bundle.

Trava de rede (regra 8): só GET nos hosts do site e do BFF e POST nas consultas de leitura;
save-file/ só depois da barreira 1, cadastro/pj/ só depois da intenção (uma vez); nunca
cadastro/pf/, cancelar-wf/, cadastro/detalhar/, captcha-google/ ou outro POST. Barrou = trava_rede.

O log leva só ids, situação, motivo, passo e ms: nunca CNPJ, CPF, nomes, e-mail, telefone,
endereço, protocolo junto de dado ou conteúdo de página.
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
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from datetime import time as hora_do_dia
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse
from zoneinfo import ZoneInfo

from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import Locator, Page, Route, sync_playwright
from playwright.sync_api import TimeoutError as PlaywrightTimeout
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.publico.documentos import EXTENSAO_DO_MIME, caminho_da_chave
from app.robos import configurar_logs, historico
from app.robos import excelsior as base
from app.robos import finalizar as fin
from app.robos.batimento import registrar_batimento
from app.robos.campos import CampoComErro, diagnostico_campos
from app.robos.catalogo import CATALOGO
from app.robos.conexao import abrir_engine
from app.robos.diagnostico import Falha
from app.robos.mapfre import _gravar_privado, imagem_para_pdf, limpar_anexos, pasta_anexos
from app.robos.mapfre_email import Recusa, _juntar, validar_pdf
from app.robos.previa import (
    PRODUTOS_BRADESCO,
    UrlRecusada,
    _do_dominio,
    caminhos_prints,
    limpar_prints,
    pode_requisitar,
    previa_sha256,
    rastreador,
    validar_url,
)
from app.robos.suhai import AgendaCanario
from app.settings import get_settings

log = logging.getLogger(__name__)

SEGURADORA = "bradesco"
ROBO = "bradesco_cadastro"  # catálogo, avisos e Saúde: nunca o 'bradesco' da coleta
LEASE_PREPARAR_SEGUNDOS = 2400
LEASE_ENVIO_SEGUNDOS = 1800
ESPERAS_RETENTATIVA = (10.0, 30.0)
ESPERA_LIMITE_S = 300.0  # 429: 5 min antes da próxima tentativa
TRANSITORIOS = frozenset(
    {"timeout", "site_fora", "servico_indisponivel", "susep_indisponivel", "susep_consulta_lenta"}
)
FUSO = ZoneInfo("America/Sao_Paulo")
# tetos iniciais (regra 13); a calibração ajusta com robo_execucoes.tempos
ESPERA_PAGINA_MS = 60_000
ESPERA_DOCUMENTO_MS = 90_000  # Receita + SUSEP do passo 2
ESPERA_CONSULTA_DOC_MS = 60_000
ESPERA_SUCURSAL_MS = 30_000
LISTA_QUIETA_MS = 1_000
ESPERA_SUSEP_MS = 60_000  # uma vez, e mais uma depois de recarregar a consulta
ESPERA_CEP_MS = 30_000
ESPERA_SOCIO_MS = 90_000
ESPERA_ANEXO_MS = 60_000
ESPERA_VALIDACAO_MS = 30_000
ESPERA_PROTOCOLO_MS = 120_000
ESPERA_LOCAL_MS = 10_000  # painel abrir/fechar, select habilitar: só a página
SONDAGEM_INTERVALO_S = 120.0
SONDAGEM_RECONCILIACAO_MIN = (5, 30)
ATRASO_TECLA_MS = 40
VIEWPORT = {"width": 1280, "height": 900}
# prints: documento, sucursal, empresa, banco_atuacao, um por sócio, final e falha = 6 + sócios
MAX_PRINTS = 20
MAX_SOCIOS = MAX_PRINTS - 6  # 14

# rede (regra 8): trechos do caminho, sem o host (o BFF fica em outro host)
HOSTS_BFF = ("susc.bradescoseguros.com.br",)
DOMINIOS_BRADESCO = ("bradescoseguros.com.br", "bradesco.com.br")
LEITURAS_POST = ("auth-fed/", "consulta-rbrf", "consulta-susep", "consulta-doc/")
UPLOAD = "save-file/"
ENVIO = "cadastro/pj/"
PROIBIDOS = ("cadastro/pf/", "cancelar-wf/", "cadastro/detalhar/", "captcha-google/")
# O app vem do WCM do portal: bundle e JSONs no mesmo componente, com o nome no parâmetro
# cmpntname (.../cnt_cadastro_digital_prd?SRV=cmpnt&cmpntname=main.<hash>.js&...; calibração
# 13/12/2026). Os JSONs são o mesmo endereço com cmpntname=assets/dados/<nome>.
JSON_SUCURSAIS = "listaSucursais.json"
JSON_BANCOS = "bancos.json"
JSON_SIMPLES = "simples.json"
BUNDLE = re.compile(r"[?&]cmpntname=main\.[0-9a-zA-Z]+\.js(?:&|$)")

# seletores confirmados na tela (passos 1 e 2) ou no bundle (o resto), calibração 13/12/2026
CNPJ = "#cnpj"  # fica com o atributo hidden até escolher Jurídica
JURIDICA = 'mat-radio-group#tipoPessoa mat-radio-button[value="j"]'  # o rótulo é "Juridica"
AVANCAR = "form:has(#cnpj) button[type=submit]"  # "Voltar" é button sem atributo type
CLIQUE_AQUI = "button.bs-button"
SEGMENTO = "mat-radio-button[name=flagFiltraSegmento]"  # o input leva o nome do grupo
ITEM_SUCURSAL = "#listSucursal .bs-media__item"
CONTINUAR_SUCURSAL = "button.bs-button__sucursal"  # "Ver no mapa" é um a.bs-button__sucursal
RECARREGAR_SUSEP = "i.icon-nav-atualizar"
# "Validar" vira "Salvar" (outro elemento); o painel do sócio também tem um "Salvar"
BOTAO_FORM = (
    "xpath=//app-pessoa-juridica//button[contains(@class,'bs-button')][not(ancestor::app-socio)]"
    "[normalize-space()='Validar' or normalize-space()='Salvar']"
)
ABRIR_PAINEL = "mat-expansion-panel-header"  # "Inclua um Sócio"; o painel fica sempre no DOM
PAINEL = "mat-expansion-panel.mat-expanded app-socio"
LISTA_SOCIOS = "app-pessoa-juridica table.table-header"
LINHAS_SOCIOS = " tbody tr:not(.ln-totais)"  # a última linha é o "Total"
MODAL_ERRO = "app-modal .bs-alert"
ANEXANDO = "app-anexando-arquivo-dialog"
PRODUTOS = PRODUTOS_BRADESCO
TIPO_SOCIO = {"sem_susep": "1", "com_susep": "2", "responsavel_tecnico": "3"}
BANCOS_COM_DIGITO = frozenset({"001", "237", "041"})
FIXOS_OBRIGATORIOS = (
    "sucursal_codigo",
    "sucursal_nome",
    "sucursal_segmento",
    "sucursal_uf",
    "sucursal_cidade",
)
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
MASCARA = re.compile(r"[.\-/\s]")
MB = 1024 * 1024
MIMES = frozenset({"application/pdf", "image/png", "image/jpeg"})
CAUSAS = {
    "trava_rede": "layout_mudou",
    "seletor": "layout_mudou",
    "botao_inesperado": "layout_mudou",
    "sucursal_nao_encontrada": "layout_mudou",
    "timeout": "lentidao",
    "susep_consulta_lenta": "lentidao",
    "site_fora": "site_fora",
    "servico_indisponivel": "site_fora",
    "susep_indisponivel": "site_fora",
    "limite_consultas": "site_fora",
    "anexo_recusado": "site_fora",
    "envio_sem_confirmacao": "site_fora",
}


@dataclass(frozen=True)
class TipoAnexo:
    crm: str
    bradesco: str
    entrada: str  # id do input[type=file]
    limite: int


ANEXOS_EMPRESA = (
    TipoAnexo("cartao_cnpj", "CNPJ", "labelAnexoCNPJ", 2 * MB),
    TipoAnexo("contrato_social", "ESTTO_SCIAL", "labelAnexoContratoSocial", 10 * MB),
    TipoAnexo("comprovante_susep", "HBLTC_SUSEP_PSSOA_JURID", "labelAnexoSusep", 2 * MB),
    TipoAnexo("inscricao_municipal", "ISS", "labelAnexoInscricaoMunicipal", 2 * MB),
)
ANEXOS_SOCIO = (
    TipoAnexo("socio_rg", "CART_ID_SOCIO", "labelAnexoRGSocio", 2 * MB),
    TipoAnexo("socio_cpf", "CPF_SOCIO", "labelAnexoCPFSocio", 2 * MB),
    TipoAnexo("socio_susep", "HBLTC_SUSEP_PSSOA_FIS_SOCIO", "labelAnexoSusepSocio", 2 * MB),
)
# (etapa, campo da prévia, seletor, como ler); o formulário PJ fora do painel do sócio
CAMPOS_EMPRESA = (
    ("empresa", "razao_social", "#nome", "texto"),
    ("empresa", "cnpj", "#cpfCNPJ", "texto"),
    ("empresa", "data_fundacao", "#dataFundacao", "texto"),
    ("empresa", "capital", "#capital", "texto"),
    ("empresa", "susep", "#susep", "texto"),
    ("empresa", "ramo_susep", "mat-radio-group#ramoSusepe", "radio"),
    ("empresa", "inscricao_municipal", "#inscrMunicipal", "texto"),
    ("contato", "telefone", "#telefone", "texto"),
    ("contato", "celular", "#celular", "texto"),
    ("contato", "email", "#email", "texto"),
    ("endereco", "cep", "#cep", "texto"),
    ("endereco", "logradouro", "#rua", "texto"),
    ("endereco", "numero", "#numeroCasa", "texto"),
    ("endereco", "complemento", "#numeroCasa2", "texto"),
    ("endereco", "bairro", "#bairro", "texto"),
    ("endereco", "cidade", "#cidade", "texto"),
    ("endereco", "uf", "select#estado", "texto"),
    ("endereco", "pais", "#pais", "texto"),
    ("endereco", "mesmo_endereco", "mat-checkbox[formcontrolname=mesmoEndereco]", "marcado"),
    ("banco", "banco", "select#banco", "opcao"),
    ("banco", "agencia", "#agencia", "texto"),
    ("banco", "agencia_digito", "#digitoAgencia", "texto"),
    ("banco", "conta", "#conta", "texto"),
    ("banco", "digito", "#digitoConta", "texto"),
    ("atuacao", "produtos", "", "produtos"),
    ("simples", "simples", "mat-radio-group#simples", "radio_texto"),
    ("simples", "aliquota_iss", "select#alicotaISS", "opcao"),
    ("simples", "termo_iss", "#aceiteTermo", "marcado"),
)
CAMPOS_SOCIO = (
    ("socio_tipo", f"{PAINEL} mat-radio-group#tipoSocio", "radio"),
    ("socio_cpf", "#cpfCnpjS", "texto"),
    ("socio_nome", "#nomeS", "texto"),
    ("socio_nascimento", "#nascimentoS", "texto"),
    ("socio_rg", "#registroRNES", "texto"),
    ("socio_rg_emissao", "#dataExpedicaoS", "texto"),
    ("socio_rg_uf", "select#ufRGS", "texto"),
    ("socio_rg_orgao", "#orgaoEmissorS", "texto"),
    ("socio_susep", "#susepS", "texto"),
    ("socio_ramo", f"{PAINEL} mat-radio-group#ramoSusepe", "radio"),
    ("socio_quota", "#montanteS", "texto"),
    ("socio_telefone", "#telefoneS", "texto"),
    ("socio_celular", "#celularS", "texto"),
    ("socio_email", "#emailS", "texto"),
    ("socio_cep", "#cepS", "texto"),
    ("socio_logradouro", "#ruaS", "texto"),
    ("socio_numero", "#numeroS", "texto"),
    ("socio_complemento", "#numero2S", "texto"),
    ("socio_bairro", "#bairroS", "texto"),
    ("socio_cidade", "#cidadeS", "texto"),
    ("socio_uf", "select#estadoS", "texto"),
    ("socio_pais", "#paisS", "texto"),
)
# contrato do bundle (canário, regra 15): ids, formControlName, tipos, caminhos e textos
CONTRATO = (
    *(s.split("#")[-1].split(" ")[0] for _, _, s, _ in CAMPOS_EMPRESA if "#" in s),
    *(s.split("#")[-1] for _, s, _ in CAMPOS_SOCIO),
    "cnpj",
    "flagFiltraSegmento",
    "listSucursal",
    "mesmoEndereco",
    "declaracao1",
    "tipoPessoa",
    *PRODUTOS,
    *(t.bradesco for t in ANEXOS_EMPRESA + ANEXOS_SOCIO),
    *(t.entrada for t in ANEXOS_EMPRESA + ANEXOS_SOCIO),
    "consulta-doc/",
    UPLOAD,
    ENVIO,
    "Validar",
    "Salvar",
    "PROTOCOLO - ",
    "cadastro em andamento",
    "localizado cadastro na CIA",
    "cmpntname=assets%2Fdados%2F",  # como o app pede os JSONs (url_do_json repete)
    JSON_SUCURSAIS,
    JSON_BANCOS,
    JSON_SIMPLES,
    "Inclua um Sócio",
    "app-socio",
    "app-modal",
    "app-anexando-arquivo-dialog",
    "bs-media__item",
    "ln-totais",
)

Valores = dict[str, Any]
Previa = list[dict[str, Any]]


class Motivo(base.Parada):
    """Parada com os NOMES dos campos envolvidos (nunca valores), para o diagnóstico."""

    def __init__(
        self,
        motivo: str,
        campos: list[str],
        situacao: str = "revisao_manual",
        *,
        regra: str | None = None,
    ) -> None:
        super().__init__(situacao, motivo, campos, regra=regra)


class Indeterminado(fin.Indeterminado):
    pass


class LimiteConsultas(Exception):
    """429 na sondagem: para a rodada e retoma no dia útil seguinte."""


@dataclass(frozen=True)
class Anexo:
    tipo: TipoAnexo
    socio: int | None  # posição do sócio (1..n); None = empresa
    nome: str
    mime: str
    dados: bytes

    def item(self) -> dict[str, Any]:
        return {
            "etapa": "anexo",
            "campo": self.tipo.bradesco,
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
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def _chave(texto: Any) -> str:
    """Comparação de cidade/UF/rótulo: sem acento, sem caixa e sem espaço sobrando."""
    return " ".join(_sem_acento(texto).casefold().split())


# A ordem importa: troca uma de cada vez até caber.
ABREVIACOES = (
    ("CORRETORA", "CORR"),
    ("CORRETAGEM", "CORRET"),
    ("CORRETORES", "CORRS"),
    ("SEGUROS", "SEG"),
    ("ADMINISTRACAO", "ADM"),
    ("ADMINISTRADORA", "ADM"),
    ("LIMITADA", "LTDA"),
    ("ASSESSORIA", "ASSESS"),
    ("CONSULTORIA", "CONSULT"),
    ("SERVICOS", "SERV"),
    ("EMPREENDIMENTOS", "EMPREEND"),
    ("PARTICIPACOES", "PART"),
    ("COMERCIO", "COM"),
    ("REPRESENTACOES", "REPR"),
)


def razao_social(valor: Any) -> str:
    """Regra 4: sem acento, só [A-Za-z0-9 ]; acima de 40 abrevia; se não couber, revisão."""
    limpo = re.sub(r"[^A-Za-z0-9 ]", "", _sem_acento(valor))
    texto = " ".join(limpo.split())
    for palavra, curta in ABREVIACOES:
        if len(texto) <= 40:
            break
        texto = " ".join(curta if p.upper() == palavra else p for p in texto.split())
    if len(texto) > 40:
        raise Motivo("razao_social_longa", ["razao_social"])
    return texto


def _mascara(valor: Any, padrao: str, campo: str) -> str:
    """Tira só a máscara (. - / e espaços); sobrou caractere fora do padrão = formato_invalido."""
    texto = MASCARA.sub("", str(valor or ""))
    if not re.fullmatch(padrao, texto):
        raise Motivo("formato_invalido", [campo])
    return texto


def _limite(valor: Any, maximo: int, campo: str, padrao: str | None = None) -> str:
    texto = " ".join(str(valor or "").split())
    if len(texto) > maximo:
        raise Motivo("formato_invalido", [campo], regra=f"Use até {maximo} caracteres.")
    if padrao and texto and not re.fullmatch(padrao, texto):
        raise Motivo("formato_invalido", [campo], regra="Use apenas letras, números e espaços.")
    return texto


def _telefone(valor: Any, tamanho: int) -> str | None:
    """DDD + número; um 55 na frente sai."""
    d = _digitos(valor)
    if len(d) == tamanho + 2 and d.startswith("55"):
        d = d[2:]
    return d if len(d) == tamanho else None


def _data(valor: Any, campo: str, passado: bool = True) -> str:
    try:
        dia = date.fromisoformat(str(valor)[:10])
    except ValueError:
        raise Motivo("formato_invalido", [campo], regra="Informe uma data válida.") from None
    if passado and dia > date.today():
        raise Motivo("formato_invalido", [campo], regra="A data não pode estar no futuro.")
    return dia.isoformat()  # input[type=date]: yyyy-mm-dd


def centavos(valor: Any) -> int | None:
    if valor is None or valor == "":
        return None
    try:
        return int((Decimal(str(valor)) * 100).to_integral_value())
    except (InvalidOperation, OverflowError, ValueError):
        return None


def proposta_valida(proposta: Any) -> bool:
    return isinstance(proposta, dict) and all(
        isinstance(v, list) and all(p in PRODUTOS for p in v) for v in proposta.values()
    )


def conferir_fixos(fixos: dict[str, Any]) -> dict[str, Any]:
    """Chaves obrigatórias da config (sem elas, config_incompleta antes de abrir o site)."""
    faltas = [
        k for k in FIXOS_OBRIGATORIOS if not isinstance(fixos.get(k), str) or not fixos[k].strip()
    ]
    if not proposta_valida(fixos.get("proposta_por_foco")):
        faltas.append("proposta_por_foco")
    duplicados = fixos.get("bancos_duplicados", {})
    if not isinstance(duplicados, dict):
        faltas.append("bancos_duplicados")
    if faltas:
        raise base.Parada("revisao_manual", "config_incompleta", faltas)
    return fixos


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


def produtos(foco: Any, tabela: dict[str, list[str]]) -> list[str]:
    """Regra 6: proposta de atuação pelo foco; nenhum produto = proposta_vazia."""
    escolhidos = {p for f in foco or [] for p in tabela.get(str(f), [])}
    if not escolhidos:
        raise Motivo("proposta_vazia", ["foco"])
    return [p for p in PRODUTOS if p in escolhidos]


def conferir_composicao(socios: list[dict[str, Any]]) -> None:
    """Regra 5: 1 com_susep e 0+ sem_susep, ou 1 responsavel_tecnico e 1+ sem_susep."""
    n = Counter(s.get("tipo") for s in socios)
    if set(n) - set(TIPO_SOCIO):
        raise Motivo("composicao_societaria_invalida", ["tipo"])
    com, rt, sem = n["com_susep"], n["responsavel_tecnico"], n["sem_susep"]
    if not ((com == 1 and rt == 0) or (rt == 1 and com == 0 and sem >= 1)):
        raise Motivo("composicao_societaria_invalida", ["tipo"])


OBRIGATORIOS_SOCIO = (
    "cpf",
    "nome",
    "nascimento",
    "rg",
    "rg_orgao",
    "rg_uf",
    "rg_emissao",
    "celular",
    "email",
    "cep",
    "logradouro",
    "numero",
    "bairro",
    "cidade",
    "uf",
)
OBRIGATORIOS_PEDIDO = (
    "razao_social",
    "cnpj",
    "susep",
    "data_fundacao",
    "inscricao_municipal",
    "cep",
    "logradouro",
    "numero",
    "bairro",
    "cidade",
    "uf",
    "email",
)


def _checar(erros: list[base.Parada] | None, funcao: Callable[..., Any], *args: Any) -> Any:
    if erros is not None and (args[0] is None or isinstance(args[0], str) and not args[0].strip()):
        return ""
    try:
        return funcao(*args)
    except base.Parada as parada:
        base.registrar_parada(erros, parada)
        return ""


def _socio(s: dict[str, Any], n: int, erros: list[base.Parada] | None = None) -> dict[str, Any]:
    pre = f"socio_{n}."
    tipo = TIPO_SOCIO.get(str(s.get("tipo")), "3")
    susep = None
    if tipo != "1" and s.get("tipo") in TIPO_SOCIO:
        susep = _digitos(s.get("susep"))
        if len(susep) != 9:
            base.registrar_parada(erros, Motivo("socio_susep_ausente", [pre + "susep"]))
    celular = _telefone(s.get("celular"), 11)
    if celular is None and s.get("celular"):
        base.registrar_parada(erros, Motivo("formato_invalido", [pre + "celular"]))
    email = _checar(erros, _limite, s.get("email"), 120, pre + "email")
    if email and not EMAIL.fullmatch(email):
        base.registrar_parada(erros, Motivo("formato_invalido", [pre + "email"]))
    return {
        "tipo": tipo,
        "cpf": _checar(erros, _mascara, s.get("cpf"), r"\d{11}", pre + "cpf"),
        "nome": _checar(erros, _limite, s.get("nome"), 120, pre + "nome"),
        "nascimento": _checar(erros, _data, s.get("nascimento"), pre + "nascimento"),
        "rg": _checar(erros, _mascara, s.get("rg"), r"[A-Za-z0-9]{1,16}", pre + "rg"),
        "rg_emissao": _checar(erros, _data, s.get("rg_emissao"), pre + "rg_emissao"),
        "rg_uf": _checar(erros, _mascara, s.get("rg_uf"), r"[A-Z]{2}", pre + "rg_uf"),
        "rg_orgao": _checar(erros, _limite, s.get("rg_orgao"), 20, pre + "rg_orgao"),
        "susep": susep,
        "quota": None if tipo == "3" else str(centavos(s.get("quota")) or 0),
        "telefone": _telefone(s.get("telefone_fixo"), 10),
        "celular": celular,
        "email": email,
        "cep": _checar(erros, _mascara, s.get("cep"), r"\d{8}", pre + "cep"),
        "logradouro": _checar(erros, _limite, s.get("logradouro"), 100, pre + "logradouro"),
        "numero": _checar(
            erros,
            _limite,
            MASCARA.sub("", str(s.get("numero") or "")),
            20,
            pre + "numero",
            r"[A-Za-z0-9 ]+",
        ),
        "complemento": _checar(erros, _limite, s.get("complemento"), 10, pre + "complemento")
        or None,
        "bairro": _checar(erros, _limite, s.get("bairro"), 40, pre + "bairro"),
        "cidade": str(s.get("cidade")).strip(),
        "uf": str(s.get("uf")).strip(),
    }


def montar_valores(snap: dict[str, Any], *, erros: list[base.Parada] | None = None) -> Valores:
    """Os valores do site, só a partir do snapshot (regras 4 a 6 e mapa de campos). Qualquer falta
    ou formato fora do padrão para aqui, sem tocar no site."""
    p = snap["pedido"]
    b = snap.get("bancario") or {}
    fixos = (snap.get("config") or {}).get("valores_fixos") or {}
    socios = list(snap.get("socios") or [])
    if not socios:
        base.registrar_parada(erros, Motivo("faltam_dados_socios", ["socios"]))
    if len(socios) > MAX_SOCIOS:
        base.registrar_parada(erros, Motivo("socios_demais", ["socios"]))
    faltam = [k for k in OBRIGATORIOS_PEDIDO if not str(p.get(k) or "").strip()]
    if p.get("simples") is None:
        faltam.append("simples")
    faltam += [k for k in ("banco_codigo", "agencia", "conta", "digito") if not b.get(k)]
    faltam += [
        f"socio_{n}.{k}"
        for n, s in enumerate(socios, start=1)
        for k in OBRIGATORIOS_SOCIO
        if not str(s.get(k) or "").strip()
    ]
    if faltam:
        base.registrar_parada(erros, Motivo("faltam_dados_socios", faltam))
    cnpj = _checar(erros, _mascara, p.get("cnpj"), r"\d{14}", "cnpj")
    if cnpj and cnpj[8:12] != "0001":
        base.registrar_parada(erros, base.Parada("revisao_manual", "filial_nao_suportada"))
    if socios:
        _checar(erros, conferir_composicao, socios)
    capital = centavos(p.get("capital_social"))
    if not capital:
        base.registrar_parada(erros, Motivo("capital_ausente", ["capital_social"]))
    lista = [_socio(s, n, erros) for n, s in enumerate(socios, start=1)]
    if (
        lista
        and capital
        and sum(int(s["quota"]) for s in lista if s["quota"] is not None) != capital
    ):
        base.registrar_parada(
            erros, Motivo("capital_diferente_das_quotas", ["capital_social", "quota"])
        )
    if any(s.get("quota") == "0" for s in lista):
        base.registrar_parada(erros, Motivo("capital_diferente_das_quotas", ["quota"]))
    celular = _telefone(p.get("whatsapp"), 11) or _telefone(p.get("telefone"), 11)
    if celular is None:
        base.registrar_parada(erros, Motivo("celular_ausente", ["whatsapp", "telefone"]))
    email = _checar(erros, _limite, p.get("email"), 120, "email")
    if email and not EMAIL.fullmatch(email):
        base.registrar_parada(erros, Motivo("formato_invalido", ["email"]))
    banco = _checar(erros, _mascara, b.get("banco_codigo"), r"\d{1,3}", "banco_codigo").zfill(3)
    digito_agencia = str(b.get("agencia_digito") or "").strip().upper() or None
    if banco in BANCOS_COM_DIGITO and not digito_agencia:
        base.registrar_parada(erros, Motivo("agencia_digito_ausente", ["agencia_digito"]))
    simples = bool(p.get("simples"))
    aliquota = None
    if simples:
        try:
            aliquota = Decimal(str(p.get("aliquota_iss"))).quantize(Decimal("0.01"))
        except InvalidOperation:
            base.registrar_parada(erros, Motivo("aliquota_iss_sem_codigo", ["aliquota_iss"]))
    proposta = fixos.get("proposta_por_foco")
    bancos_duplicados = fixos.get("bancos_duplicados")
    return {
        "cnpj": cnpj,
        "razao_social": _checar(erros, razao_social, p.get("razao_social")),
        "data_fundacao": _checar(erros, _data, p.get("data_fundacao"), "data_fundacao"),
        "capital": str(capital),
        "susep": _checar(erros, _mascara, p.get("susep"), r"\d{9}", "susep"),
        "inscricao_municipal": _checar(
            erros, _mascara, p.get("inscricao_municipal"), r"[0-9A-Za-z]+", "inscricao"
        ),
        "telefone": _telefone(p.get("telefone"), 10),
        "celular": celular,
        "email": email,
        "cep": _checar(erros, _mascara, p.get("cep"), r"\d{8}", "cep"),
        "logradouro": _checar(erros, _limite, p.get("logradouro"), 100, "logradouro"),
        "numero": _checar(
            erros,
            _limite,
            MASCARA.sub("", str(p.get("numero") or "")),
            20,
            "numero",
            r"[A-Za-z0-9 ]+",
        ),
        "complemento": _checar(erros, _limite, p.get("complemento"), 10, "complemento") or None,
        "bairro": _checar(erros, _limite, p.get("bairro"), 40, "bairro"),
        "cidade": str(p.get("cidade")).strip(),
        "uf": str(p.get("uf")).strip(),
        "banco": banco,
        "banco_rotulo": bancos_duplicados.get(banco)
        if isinstance(bancos_duplicados, dict)
        else None,
        "agencia": _checar(erros, _mascara, b.get("agencia"), r"\d{1,5}", "agencia"),
        "agencia_digito": digito_agencia,
        "conta": _checar(erros, _mascara, b.get("conta"), r"\d{1,13}", "conta"),
        "digito": _checar(
            erros, _mascara, str(b.get("digito") or "").upper(), r"[0-9X]{1,2}", "digito"
        ),
        "produtos": _checar(erros, produtos, p.get("foco") or [], proposta)
        if proposta_valida(proposta)
        else [],
        "simples": simples,
        "aliquota": aliquota,
        "socios": lista,
        "fixos": fixos,
    }


def motivo_do_modal(texto: str) -> str:
    """Modal no "Validar": o motivo do catálogo pelo texto (regra 14)."""
    t = _chave(texto)
    if "capital" in t or "quota" in t:
        return "capital_diferente_das_quotas"
    if "composicao" in t or "socio" in t:
        return "composicao_societaria_invalida"
    if "anexo" in t or "documento" in t:
        return "documento_ausente"
    return "validacao_recusada"


def protocolo_de(resposta: tuple[int, Any] | None, tela: str | None) -> str:
    """Regra 10.8: ZNUM_PROTOC (sem zeros à esquerda) e o número da tela têm de concordar."""
    numero = None
    if resposta is not None:
        status, corpo = resposta
        if status != 200 or not isinstance(corpo, dict):
            raise Indeterminado("envio_sem_confirmacao")
        numero = _digitos(corpo.get("ZNUM_PROTOC")).lstrip("0") or None
    tela = (tela or "").lstrip("0") or None
    if numero and tela and numero != tela:
        raise Indeterminado("envio_sem_confirmacao")
    if not (numero or tela):
        raise Indeterminado("envio_sem_confirmacao")
    return str(numero or tela)


def problemas_contrato(bundle: str) -> list[str]:
    """Regra 15.4: o que o mapa usa e o bundle do site não contém (texto puro ou escapado)."""
    vistos = set()
    falhos = []
    for item in CONTRATO:
        if item in vistos:
            continue
        vistos.add(item)
        # o bundle minificado escapa o acento como \xNN ("S\xf3cio") ou \uNNNN
        escapados = (json.dumps(item)[1:-1], item.encode("ascii", "backslashreplace").decode())
        if item not in bundle and not any(e in bundle for e in escapados):
            falhos.append(item)
    return falhos


CANAIS = {"REDE": ("REDE",), "CORPORATE_MERCADO": ("MERCADO", "CORPORATE")}


def url_do_json(bundle: str, nome: str) -> str | None:
    """O JSON do app no mesmo componente do WCM que o bundle (troca só o cmpntname)."""
    partes = urlparse(bundle)
    query = parse_qsl(partes.query, keep_blank_values=True)
    if not any(k == "cmpntname" for k, _ in query):
        return None
    nova = [(k, f"assets/dados/{nome}" if k == "cmpntname" else v) for k, v in query]
    return urlunparse(partes._replace(query=urlencode([q for q in nova if q[0] != "subtype"])))


def problemas_jsons(sucursais: Any, bancos: Any, simples: Any, fixos: dict[str, Any]) -> list[str]:
    """Regra 15.2-3: a sucursal da config existe; os códigos de banco repetidos também. Chaves
    como o site serve: sucursal com codigoSucursal/nomeSucursal/descricaoCanalVenda (REDE,
    MERCADO, CORPORATE; o "Não" do site junta MERCADO e CORPORATE), banco com codigo/descricao."""
    falhos = []
    itens = sucursais if isinstance(sucursais, list) else []
    canais = CANAIS.get(str(fixos.get("sucursal_segmento")), ())
    if not any(
        isinstance(s, dict)
        and str(s.get("codigoSucursal")) == str(fixos.get("sucursal_codigo"))
        and _chave(fixos.get("sucursal_nome")) in _chave(s.get("nomeSucursal"))
        and s.get("descricaoCanalVenda") in canais
        for s in itens
    ):
        falhos.append(JSON_SUCURSAIS)
    nomes = {
        (str(x.get("codigo")).zfill(3), _chave(x.get("descricao")))
        for x in (bancos if isinstance(bancos, list) else [])
        if isinstance(x, dict)
    }
    duplicados = fixos.get("bancos_duplicados") or {}
    if not nomes or any((c.zfill(3), _chave(n)) not in nomes for c, n in duplicados.items()):
        falhos.append(JSON_BANCOS)
    if not isinstance(simples, list) or not simples:
        falhos.append(JSON_SIMPLES)
    return falhos


# --- banco e storage ---


def _converter(conteudo: bytes, mime: str) -> bytes:
    return imagem_para_pdf(conteudo, mime)


def _um_arquivo(
    arquivos: list[tuple[str, bytes]], converter: Callable[[bytes, str], bytes]
) -> tuple[str, bytes]:
    """Um arquivo por tipo no site: um só vai como está; dois ou mais viram um PDF juntado."""
    for mime, _ in arquivos:
        if mime not in MIMES:
            raise base.Parada("revisao_manual", "documento_ilegivel")
    if len(arquivos) == 1:
        mime, dados = arquivos[0]
        if mime == "application/pdf":
            _validar(dados)
        return mime, dados
    pdfs = []
    for mime, dados in arquivos:
        try:
            pdf = dados if mime == "application/pdf" else converter(dados, mime)
        except Exception as erro:  # noqa: BLE001 — conversão falhou: o documento vai para revisão
            raise base.Parada("revisao_manual", "documento_ilegivel") from erro
        _validar(pdf)
        pdfs.append(pdf)
    juntado = _juntar(pdfs)
    _validar(juntado)
    return "application/pdf", juntado


def _validar(pdf: bytes) -> None:
    try:
        validar_pdf(pdf)
    except Recusa:
        raise base.Parada("revisao_manual", "documento_ilegivel") from None


def plano_anexos[Arquivo](
    snap: dict[str, Any], por: dict[tuple[str, str | None], list[Arquivo]]
) -> list[tuple[TipoAnexo, int | None, list[Arquivo] | None]]:
    planos: list[tuple[TipoAnexo, int | None, list[Arquivo] | None]] = [
        (t, None, por.get((t.crm, None))) for t in ANEXOS_EMPRESA
    ]
    for n, socio in enumerate(snap.get("socios") or [], start=1):
        sid = str(socio.get("id"))
        rg, cpf = por.get(("socio_rg", sid)), por.get(("socio_cpf", sid))
        planos.append((ANEXOS_SOCIO[0], n, rg))
        planos.append((ANEXOS_SOCIO[1], n, cpf or rg))  # sem CPF, o RG vai também (como na 027)
        if socio.get("tipo") != "sem_susep":
            planos.append((ANEXOS_SOCIO[2], n, por.get(("socio_susep", sid))))
    return planos


def ler_anexos(
    engine: Engine,
    tenant: uuid.UUID,
    snap: dict[str, Any],
    converter: Callable[[bytes, str], bytes] = _converter,
) -> list[Anexo]:
    """Documentos ok do storage, conferidos (tamanho e SHA-256), na ordem em que o site anexa."""
    tipos = [t.crm for t in ANEXOS_EMPRESA + ANEXOS_SOCIO]
    with Session(engine) as s:
        linhas = s.execute(
            text(
                "SELECT tipo, socio_id, storage_chave, mime, tamanho, sha256"
                " FROM pedido_documentos WHERE tenant_id = :t AND pedido_id = :p"
                " AND situacao = 'ok' AND tipo = ANY(:tipos) ORDER BY criado_em, id"
            ),
            {"t": tenant, "p": snap["pedido"]["id"], "tipos": tipos},
        ).all()
    por: dict[tuple[str, str | None], list[tuple[str, bytes]]] = {}
    for linha in linhas:
        try:
            conteudo = caminho_da_chave(linha.storage_chave).read_bytes()
        except (OSError, ValueError):
            raise base.Parada("revisao_manual", "documento_alterado") from None
        if len(conteudo) != linha.tamanho or hashlib.sha256(conteudo).digest() != bytes(
            linha.sha256
        ):
            raise base.Parada("revisao_manual", "documento_alterado")
        socio = str(linha.socio_id) if linha.socio_id else None
        por.setdefault((linha.tipo, socio), []).append((linha.mime, conteudo))
    planos = plano_anexos(snap, por)
    anexos = []
    for tipo, posicao, arquivos in planos:
        campo = f"socio_{posicao}.{tipo.crm.removeprefix('socio_')}" if posicao else tipo.crm
        if not arquivos:
            raise Motivo("documento_ausente", [campo])
        mime, dados = _um_arquivo(arquivos, converter)
        if len(dados) > tipo.limite:
            raise Motivo("anexo_grande", [campo])
        extensao = EXTENSAO_DO_MIME.get(mime, ".bin").lstrip(".")
        nome = f"{tipo.crm}{f'_socio_{posicao}' if posicao else ''}.{extensao}"
        anexos.append(Anexo(tipo, posicao, nome, mime, dados))
    return anexos


def guardar_anexos(execucao_id: uuid.UUID, anexos: list[Anexo]) -> None:
    for anexo in anexos:
        _gravar_privado(pasta_anexos(execucao_id) / anexo.nome, anexo.dados)


def anexos_guardados(execucao_id: uuid.UUID, previa: Previa) -> list[Anexo]:
    """Os bytes do preparo, conferidos pelo SHA-256 da prévia aprovada."""
    tipos = {t.bradesco: t for t in ANEXOS_EMPRESA + ANEXOS_SOCIO}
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
        socio = re.search(r"_socio_(\d+)\.", str(item["nome"]))
        anexos.append(
            Anexo(
                tipos[item["campo"]],
                int(socio.group(1)) if socio else None,
                item["nome"],
                item["mime"],
                dados,
            )
        )
    return anexos


def gravar_diagnostico(
    engine: Engine,
    execucao_id: uuid.UUID,
    motivo: str | None,
    extra: dict[str, Any] | None = None,
    detalhe: str = "",
) -> None:
    """JSON da spec 022 pelo catálogo (sem IA). `detalhe` leva só nomes de campo e posições."""
    guia = CATALOGO.get(f"{ROBO}.{motivo}") if motivo else None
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


# --- lease (regra 13) ---

# O pior caso (15 esperas de sócio, anexos, retentativas) passa de qualquer teto fixo: a lease é
# renovada a cada passo pelo worker que a detém; quem a perdeu para na hora (sem clicar).
_RENOVAR: ContextVar[Callable[[], None] | None] = ContextVar("bradesco_renovar", default=None)


def renovar() -> None:
    f = _RENOVAR.get()
    if f is not None:
        f()


def _renovador(engine: Engine, execucao_id: uuid.UUID, dono: uuid.UUID, segundos: int) -> Any:
    def f() -> None:
        with Session(engine) as s, s.begin():
            ok = s.execute(
                text(
                    "UPDATE robo_execucoes SET trava_ate = now() + make_interval(secs => :s)"
                    " WHERE id = :id AND trava_dono = :dono AND situacao = 'rodando' RETURNING 1"
                ),
                {"s": segundos, "id": execucao_id, "dono": dono},
            ).first()
            if ok is None:
                raise base.Parada("abortada", "lease_perdida")
            registrar_batimento(s, ROBO, "ok")

    return f


# --- rede ---


@dataclass
class Rede:
    """A trava de rede da regra 8. Guarda só caminhos e status, nunca corpo nem query."""

    host: str | None
    app_env: str
    upload: bool = False  # barreira 1 passou (finalizar)
    envio: bool = False  # intenção gravada (finalizar)
    envios: int = 0
    barrada: str | None = None
    http: int | None = None  # 429/504 de uma consulta do site
    uploads: list[tuple[int, Any]] = field(default_factory=list)
    listas: set[Any] = field(default_factory=set)  # listaSucursais pedidas e sem resposta

    def pedido(self, pedido: Any) -> None:
        # por trecho da URL: dados-json/listaSucursais/... ou o JSON do WCM (cmpntname)
        if "listaSucursais" in pedido.url:
            self.listas.add(pedido)

    def pedido_fim(self, pedido: Any) -> None:
        self.listas.discard(pedido)

    def decidir(self, url: str, metodo: str) -> str:
        """'seguir', 'abortar' (silencioso: rastreador, outro host) ou 'barrar'."""
        partes = urlparse(url)
        caminho = partes.path
        host_ok = (partes.hostname or "") == self.host or (partes.hostname or "") in HOSTS_BFF
        if partes.scheme in {"data", "blob"}:
            return "seguir"
        # caminhos que gravam: barrados em qualquer host, antes de rastreador e de host
        if any(p in caminho for p in PROIBIDOS):
            return "barrar"
        if UPLOAD in caminho:
            return "seguir" if self.upload and metodo == "POST" and host_ok else "barrar"
        if ENVIO in caminho:
            if self.envio and self.envios == 0 and metodo == "POST" and host_ok:
                self.envios += 1
                return "seguir"
            return "barrar"
        if not pode_requisitar(url, self.app_env):
            return "abortar" if metodo in ("GET", "HEAD") else "barrar"
        if not host_ok:
            if metodo in ("GET", "HEAD"):
                return "abortar"
            # POST de telemetria de terceiros (Dynatrace, goadopt, Google: o portal faz a cada
            # página, visto em 13/12/2026; nenhum beacon vai ao host do site) aborta em
            # silêncio; host do Bradesco fora da lista continua barrado
            dominio = (partes.hostname or "").lower()
            if any(_do_dominio(dominio, d) for d in DOMINIOS_BRADESCO):
                return "barrar"
            return "abortar"
        if rastreador(url, self.host):
            return "abortar"
        if metodo in ("GET", "HEAD"):
            return "seguir"
        if metodo == "OPTIONS" and host_ok:
            # pré-voo de CORS para o BFF: não muda nada. No Chromium o context.route nem recebe o
            # pré-voo (o Playwright responde sozinho; conferido em 13/12/2026)
            return "seguir"
        if metodo == "POST" and host_ok and any(p in caminho for p in LEITURAS_POST):
            return "seguir"
        return "barrar"

    def guarda(self, route: Route) -> None:
        pedido = route.request
        acao = self.decidir(pedido.url, pedido.method)
        if acao == "seguir":
            route.continue_()
            return
        if acao == "barrar" and self.barrada is None:
            self.barrada = urlparse(pedido.url).path
            log.warning("robô bradesco_cadastro: trava de rede barrou %s", pedido.method)
        route.abort()

    def resposta(self, resposta: Any) -> None:
        caminho = urlparse(resposta.url).path
        if resposta.request.method == "POST" and any(p in caminho for p in LEITURAS_POST):
            if resposta.status in (429, 504):
                self.http = resposta.status

    def conferir(self) -> None:
        if self.barrada is not None:
            raise base.Parada("revisao_manual", "trava_rede")
        if self.http == 429:
            raise base.Parada("revisao_manual", "limite_consultas")
        if self.http == 504:
            raise base.Parada("revisao_manual", "servico_indisponivel")


# --- página ---


def _esperar(
    page: Page,
    rede: Rede,
    js: str,
    teto_ms: int,
    motivo: str = "timeout",
    arg: Any = None,
) -> Any:
    """Espera por condição concreta (o JS devolve algo verdadeiro), com teto; confere a trava de
    rede a cada volta (barrou = para na hora)."""
    fim = time.monotonic() + teto_ms / 1000
    while True:
        rede.conferir()
        valor = page.evaluate(js, arg)
        if valor:
            return valor
        if time.monotonic() >= fim:
            raise base.Parada("revisao_manual", motivo)
        page.wait_for_timeout(200)


def _digitar(page: Page, seletor: str, texto: str, tab: bool = False) -> None:
    caixa = page.locator(seletor)
    caixa.fill("")
    caixa.press_sequentially(texto, delay=ATRASO_TECLA_MS)
    if tab:
        caixa.press("Tab")


def _radio(page: Page, grupo: str, valor: str) -> None:
    """Pelo atributo value do mat-radio-button (os rótulos do site variam: "Juridica")."""
    alvo = page.locator(f'{grupo} mat-radio-button[value="{valor}"]')
    if alvo.count() != 1:
        raise base.Parada("revisao_manual", "seletor")
    alvo.click()


def _marcar(page: Page, seletor: str) -> None:
    caixa = page.locator(seletor)
    entrada = caixa if caixa.evaluate("e => e.tagName") == "INPUT" else caixa.locator("input")
    entrada.check(force=True)


# Mensagens do site: o portal (FAQ, rodapé) pode ter as mesmas frases. Só vale a frase que
# aparece DEPOIS da ação: conta antes do clique e exige mais ocorrências depois.
# Textos da tela (não os da API): SUSEP fora do ar mostra o mesmo texto da Receita.
FRASES_PASSO2 = {
    "falha na autenticação de dados": "receita_nao_localizada",
    "susep inválida": "susep_invalida",
}
# consulta-doc/ devolve "CPF/CNPJ já possui cadastro no SAP"; a tela mostra "Foi localizado
# cadastro na CIA para o CPF/CNPJ..." (ou "na Cia ... informado"); visto em 13/12/2026
# a 1ª chave ganha quando várias aparecem: "não foi localizado cadastro na CIA" não pode virar
# ja_cadastrado; o código neutro não conclui nada (revisão manual; na sondagem, "falhou")
FRASES_DOC = {
    "não foi localizado cadastro": "consulta_doc_inconclusiva",
    "cadastro em andamento": "cadastro_em_andamento",
    "localizado cadastro na cia": "ja_cadastrado",
}
BLOQUEIOS_DOC = frozenset({"cadastro_em_andamento", "ja_cadastrado"})
CONTAGEM_JS = """(frases) => {
  const t = document.body.innerText.toLowerCase();
  return frases.map(f => t.split(f).length - 1);
}"""
_NOVA_FRASE = """
  const t = document.body.innerText.toLowerCase();
  const i = frases.findIndex((f, k) => t.split(f).length - 1 > antes[k]);
  if (i >= 0) return codigos[i];"""
PASSO2_JS = (
    "([frases, codigos, antes, botao]) => {"
    + _NOVA_FRASE
    + """
  const b = document.querySelector(botao);
  return b && !b.disabled ? 'ok' : null;
}"""
)
CONSULTA_DOC_JS = (
    "([frases, codigos, antes, rota]) => {"
    + _NOVA_FRASE
    + """
  return location.hash.startsWith(rota) ? 'ok' : null;
}"""
)


def _contagem(page: Page, frases: dict[str, str]) -> list[int]:
    return list(page.evaluate(CONTAGEM_JS, list(frases)))


LER_JS = """([sel, modo]) => {
  if (modo === 'produtos') return [...document.querySelectorAll('mat-checkbox[formcontrolname]')]
      .filter(m => m.getAttribute('formcontrolname').startsWith('produto')
                   && m.querySelector('input')?.checked)
      .map(m => m.getAttribute('formcontrolname'));
  const e = document.querySelector(sel);
  if (!e) return null;
  if (modo === 'marcado') return !!(e.tagName === 'INPUT' ? e : e.querySelector('input'))?.checked;
  if (modo === 'radio' || modo === 'radio_texto') {
    const i = e.querySelector('input[type=radio]:checked');
    if (!i) return '';
    return modo === 'radio' ? i.value : i.closest('mat-radio-button').innerText.trim();
  }
  if (modo === 'opcao') return e.selectedIndex >= 0 && e.value
      ? e.options[e.selectedIndex].text.trim() : '';
  return e.value ?? '';
}"""


def _ler(page: Page, seletor: str, modo: str) -> Any:
    valor = page.evaluate(LER_JS, [seletor, modo])
    if valor is None:
        raise base.Parada("revisao_manual", "seletor")
    return valor


OPCIONAIS = frozenset({"aliquota_iss", "termo_iss"})  # só existem para optante do Simples


def ler_empresa(page: Page) -> Previa:
    """Os campos da empresa como a página mostra (formulário ou tela de validação)."""
    itens = [
        {"etapa": etapa, "campo": campo, "valor": _ler(page, seletor, modo)}
        for etapa, campo, seletor, modo in CAMPOS_EMPRESA
        if campo not in OPCIONAIS or page.locator(seletor).count()
    ]
    itens.append(
        {
            "etapa": "declaracao",
            "campo": "declaracao",
            "valor": _ler(page, "#declaracao1", "marcado"),
        }
    )
    return itens


def ler_socio(page: Page, n: int) -> Previa:
    return [
        {"etapa": f"socio_{n}", "campo": campo, "valor": _ler(page, seletor, modo)}
        for campo, seletor, modo in CAMPOS_SOCIO
        if page.locator(seletor).count()  # sem quota no responsável técnico
    ]


def abrir_e_documento(page: Page, rede: Rede, url: str, cnpj: str) -> None:
    """Passos 1 e 2: página, "Clique aqui", Jurídica e CNPJ; espera "Avançar" ou o erro."""
    resposta = page.goto(url, timeout=ESPERA_PAGINA_MS)
    if resposta and resposta.status >= 400:
        raise base.Parada("revisao_manual", "site_fora")
    for rotulo in ("Recusar", "Rejeitar", "Aceitar Cookies"):  # banner de cookies, se houver
        botao = page.get_by_role("button", name=rotulo)
        if botao.count() and botao.first.is_visible():
            botao.first.click()
            break
    page.locator(CLIQUE_AQUI).nth(0).click()
    _esperar(
        page,
        rede,
        "(s) => location.hash.startsWith('#/credenciamento') && document.querySelector(s)",
        ESPERA_PAGINA_MS,
        "seletor",
        CNPJ,
    )
    page.locator(JURIDICA).click()
    antes = _contagem(page, FRASES_PASSO2)
    _digitar(page, CNPJ, cnpj, tab=True)
    arg = [list(FRASES_PASSO2), list(FRASES_PASSO2.values()), antes, AVANCAR]
    desfecho = _esperar(page, rede, PASSO2_JS, ESPERA_DOCUMENTO_MS, arg=arg)
    if desfecho != "ok":
        raise base.Parada("revisao_manual", desfecho)


def avancar(page: Page, rede: Rede, rota: str, botao: Locator) -> None:
    """Passo 3 (e o "Continuar" da sucursal): clica, espera consulta-doc e a rota seguinte, ou a
    mensagem de bloqueio que apareceu depois do clique."""
    antes = _contagem(page, FRASES_DOC)
    botao.click()
    arg = [list(FRASES_DOC), list(FRASES_DOC.values()), antes, rota]
    desfecho = _esperar(page, rede, CONSULTA_DOC_JS, ESPERA_CONSULTA_DOC_MS, arg=arg)
    if desfecho != "ok":
        raise base.Parada("bloqueado" if desfecho in BLOQUEIOS_DOC else "revisao_manual", desfecho)


def clicar_avancar(page: Page, rede: Rede) -> None:
    botao = page.locator(AVANCAR)
    if botao.inner_text().strip() != "Avançar":
        raise base.Parada("revisao_manual", "botao_inesperado")
    avancar(page, rede, "#/lista-sucursal", botao)


# o select pode trazer a lista velha ainda desabilitado enquanto recarrega (#373)
OPCAO_JS = """([s, t]) => !document.querySelector(s)?.disabled
    && [...(document.querySelector(s)?.options || [])].some(o => o.text.trim() === t)"""


OPCOES_JS = (
    "(s) => [...(document.querySelector(s)?.options || [])].map(o => o.text.trim()).join('|')"
)


def _esperar_lista(page: Page, rede: Rede) -> None:
    """A lista que chega depois redesenha o select e apaga a UF já mostrada (#440): só clica e
    só olha o select depois de LISTA_QUIETA_MS sem pedido de lista no ar (o site pede a lista
    de novo ~30 ms depois da 1ª resposta), e depois de o site ter pintado a resposta."""
    quieta_desde = time.monotonic()
    fim = quieta_desde + ESPERA_SUCURSAL_MS / 1000
    while time.monotonic() - quieta_desde < LISTA_QUIETA_MS / 1000:
        rede.conferir()
        if time.monotonic() >= fim:
            raise base.Parada("revisao_manual", "sucursal_nao_encontrada")
        page.wait_for_timeout(200)
        if rede.listas:
            quieta_desde = time.monotonic()
    page.evaluate("() => new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")


def _clicar_segmento(page: Page, rede: Rede, fixos: dict[str, Any]) -> None:
    """Se a lista de sucursais chega depois do clique, o site não refiltra e a UF some (#373):
    alterna o segmento e clica de novo, até 3 vezes."""
    alvo = page.locator(f'{SEGMENTO}[value="{fixos["sucursal_segmento"]}"]')
    outro = page.locator(f'{SEGMENTO}:not([value="{fixos["sucursal_segmento"]}"])').first
    _esperar_lista(page, rede)
    for tentativa in range(3):
        antes = page.evaluate(OPCOES_JS, "select#estado")
        alvo.click()
        _esperar_lista(page, rede)
        if tentativa:
            # a lista de UF do outro segmento ainda está no select: espera o site trocá-la, senão
            # a UF é escolhida na lista velha e se perde quando o Angular redesenha (#373)
            try:
                _esperar(page, rede, "([s, a]) => (" + OPCOES_JS + ")(s) !== a", 5_000,
                         "sucursal_nao_encontrada", ["select#estado", antes])  # fmt: skip
            except base.Parada as erro:
                if erro.motivo != "sucursal_nao_encontrada":
                    raise
        try:
            _esperar(page, rede, OPCAO_JS, ESPERA_SUCURSAL_MS // 3, "sucursal_nao_encontrada",
                     ["select#estado", fixos["sucursal_uf"]])  # fmt: skip
        except base.Parada as erro:
            # trava de rede, 429 etc. param na hora: só a UF ausente tenta de novo
            if erro.motivo != "sucursal_nao_encontrada" or tentativa == 2 or outro.count() == 0:
                raise
            outro.click()
            continue
        # a UF tem de ser a do segmento alvo, não a lista que sobrou do outro
        if not alvo.locator("input").is_checked():
            raise base.Parada("revisao_manual", "sucursal_nao_encontrada")
        return


def escolher_sucursal(page: Page, rede: Rede, fixos: dict[str, Any]) -> Previa:
    """Passo 4: "Não" para agências, UF, cidade e o único item com o nome da sucursal. UF e
    cidade pelo texto da opção: o value da UF é do Angular ([ngValue] -> "1: ES")."""
    _clicar_segmento(page, rede, fixos)
    for select, valor in (("select#estado", "sucursal_uf"), ("select#cidade", "sucursal_cidade")):
        # a UF só aparece no select se o segmento tiver sucursal nela
        _esperar(page, rede, OPCAO_JS, ESPERA_SUCURSAL_MS, "sucursal_nao_encontrada",
                 [select, fixos[valor]])  # fmt: skip
        page.select_option(select, label=fixos[valor])
    # a lista pode chegar aos poucos: espera o item com o nome, não o primeiro item
    _esperar(
        page,
        rede,
        "([s, nome]) => [...document.querySelectorAll(s)]"
        ".some(c => c.innerText.toLowerCase().includes(nome.toLowerCase()))",
        ESPERA_SUCURSAL_MS,
        "sucursal_nao_encontrada",
        [ITEM_SUCURSAL, fixos["sucursal_nome"]],
    )
    itens = page.locator(ITEM_SUCURSAL).filter(has_text=fixos["sucursal_nome"])
    if itens.count() != 1:
        raise base.Parada("revisao_manual", "sucursal_nao_encontrada")
    item = itens.first
    previa = [
        {"etapa": "sucursal", "campo": "segmento", "valor": fixos["sucursal_segmento"]},
        {"etapa": "sucursal", "campo": "uf", "valor": _ler(page, "select#estado", "opcao")},
        {"etapa": "sucursal", "campo": "cidade", "valor": _ler(page, "select#cidade", "opcao")},
        {"etapa": "sucursal", "campo": "sucursal", "valor": " ".join(item.inner_text().split())},
    ]
    item.scroll_into_view_if_needed()
    base.fotografar_previa(page, "sucursal")
    avancar(page, rede, "#/pessoa-juridica", item.locator(CONTINUAR_SUCURSAL))
    visivel = "() => (document.querySelector('#nome')?.getClientRects().length || 0) > 0"
    _esperar(page, rede, visivel, ESPERA_PAGINA_MS, "seletor")
    return previa


SUSEP_JS = """(sel) => {
  const s = (document.querySelector(sel[0])?.value || '').replace(/\\D/g, '');
  const r = document.querySelector(sel[1] + ' input[type=radio]:checked');
  return s.length === 9 ? (r ? 'ok' : 'sem_ramo') : null;
}"""


def esperar_susep(
    page: Page, rede: Rede, campo: str, grupo: str, recarregar: str | None, teto_ms: int
) -> str:
    """SUSEP de 9 dígitos e ramo marcado pela consulta do site; uma recarga se demorar."""
    try:
        return str(_esperar(page, rede, SUSEP_JS, teto_ms, "susep_consulta_lenta", [campo, grupo]))
    except base.Parada as parada:
        if parada.motivo != "susep_consulta_lenta" or recarregar is None:
            raise
    page.locator(recarregar).first.click()
    return str(_esperar(page, rede, SUSEP_JS, teto_ms, "susep_consulta_lenta", [campo, grupo]))


CEP_JS = """([s, antes]) => {
  const n = document.body.innerText.toLowerCase().split('cep inválido').length - 1;
  if (n > antes) return 'cep_invalido';
  return document.querySelector(s)?.value ? 'ok' : null;
}"""


def preencher_cep(
    page: Page, rede: Rede, cep: str, sel: dict[str, str], cidade: str, uf: str
) -> None:
    """CEP, Tab e espera a rua ou "CEP inválido"; cidade e UF do CEP têm de bater com o pedido."""
    antes = _contagem(page, {"cep inválido": "cep_invalido"})[0]
    _digitar(page, sel["cep"], cep, tab=True)
    if _esperar(page, rede, CEP_JS, ESPERA_CEP_MS, arg=[sel["rua"], antes]) != "ok":
        raise base.Parada("revisao_manual", "cep_invalido")
    lida_cidade, lida_uf = page.input_value(sel["cidade"]), page.input_value(sel["uf"])
    if _chave(lida_cidade) != _chave(cidade) or _chave(lida_uf) != _chave(uf):
        raise base.Parada("revisao_manual", "cep_divergente")


# Abreviações que os Correios e o pedido usam no tipo de logradouro e no bairro.
PREFIXOS_ENDERECO = {
    "r": "rua",
    "av": "avenida",
    "tv": "travessa",
    "trav": "travessa",
    "rod": "rodovia",
    "al": "alameda",
    "pc": "praca",
    "pca": "praca",
    "est": "estrada",
    "lgo": "largo",
    "jd": "jardim",
    "jard": "jardim",
    "vl": "vila",
    "pq": "parque",
    "res": "residencial",
}


def _endereco(texto: Any) -> str:
    """Compara logradouro/bairro: sem acento, caixa e pontos; expande a abreviação inicial."""
    palavras = _chave(str(texto or "").replace(".", " ")).split()
    if palavras:
        palavras[0] = PREFIXOS_ENDERECO.get(palavras[0], palavras[0])
    return " ".join(palavras)


def _preencher_campo_endereco(page: Page, seletor: str, esperado: str) -> None:
    caixa = page.locator(seletor)
    if caixa.is_editable():
        _digitar(page, seletor, esperado)
        return

    if _endereco(caixa.input_value()) != _endereco(esperado):
        raise base.Parada("revisao_manual", "endereco_divergente")


def _conferir_dinheiro(page: Page, seletor: str, centavos_esperados: str, campo: str) -> None:
    if _digitos(page.input_value(seletor)).lstrip("0") != centavos_esperados.lstrip("0"):
        raise Motivo("formato_invalido", [campo])


def preencher_empresa(page: Page, rede: Rede, v: Valores) -> None:
    """Passos 5 e 6: SUSEP do site, dados empresariais, contato e endereço fiscal."""
    lido = esperar_susep(
        page, rede, "#susep", "mat-radio-group#ramoSusepe", RECARREGAR_SUSEP, ESPERA_SUSEP_MS
    )
    if _digitos(page.input_value("#susep")) != v["susep"]:
        raise base.Parada("revisao_manual", "susep_divergente")
    if lido == "sem_ramo":
        raise base.Parada("revisao_manual", "ramo_susep_vazio")
    if _digitos(page.input_value("#cpfCNPJ")) != v["cnpj"]:
        raise base.Parada("revisao_manual", "tela")
    _digitar(page, "#nome", v["razao_social"])
    page.fill("#dataFundacao", v["data_fundacao"])
    _digitar(page, "#capital", v["capital"])
    _conferir_dinheiro(page, "#capital", v["capital"], "capital_social")
    _digitar(page, "#inscrMunicipal", v["inscricao_municipal"])
    if v["telefone"]:
        _digitar(page, "#telefone", v["telefone"])
    _digitar(page, "#celular", v["celular"])
    _digitar(page, "#email", v["email"])
    sel = {"cep": "#cep", "rua": "#rua", "cidade": "#cidade", "uf": "select#estado"}
    preencher_cep(page, rede, v["cep"], sel, v["cidade"], v["uf"])
    _preencher_campo_endereco(page, "#rua", v["logradouro"])
    _digitar(page, "#numeroCasa", v["numero"])
    if v["complemento"]:
        _digitar(page, "#numeroCasa2", v["complemento"])
    _preencher_campo_endereco(page, "#bairro", v["bairro"])
    if not _ler(page, "mat-checkbox[formcontrolname=mesmoEndereco]", "marcado"):
        _marcar(page, "mat-checkbox[formcontrolname=mesmoEndereco]")


def _opcao_banco(page: Page, v: Valores) -> int:
    """Índice da opção: o value é só o código e se repete (237 = "Banco NEXT" e "Banco
    Bradesco"), então select por value pegaria a primeira."""
    opcoes = page.evaluate(
        "() => [...document.querySelectorAll('select#banco option')].map(o => [o.value, o.text])"
    )
    candidatas = [
        (i, rotulo)
        for i, (valor, rotulo) in enumerate(opcoes)
        if valor and _digitos(rotulo.split("-")[0]).zfill(3) == v["banco"]
    ]
    if len(candidatas) > 1 or v["banco_rotulo"]:
        rotulo = _chave(v["banco_rotulo"])
        candidatas = [c for c in candidatas if rotulo and _chave(c[1].split("-", 1)[-1]) == rotulo]
    if len(candidatas) != 1:
        raise base.Parada("revisao_manual", "banco_ambiguo")
    return int(candidatas[0][0])


def _opcao_aliquota(page: Page, aliquota: Decimal) -> str:
    opcoes = page.evaluate(
        "() => [...document.querySelectorAll('select#alicotaISS option')]"
        ".map(o => [o.value, o.text])"
    )
    for valor, rotulo in opcoes:
        numero = re.search(r"\d+(?:[.,]\d+)?", rotulo)
        if valor and numero and Decimal(numero.group().replace(",", ".")) == aliquota:
            return str(valor)
    raise base.Parada("revisao_manual", "aliquota_iss_sem_codigo")


def preencher_banco_atuacao(page: Page, rede: Rede, v: Valores) -> None:
    """Passo 7: banco, proposta de atuação e Simples (com o termo de ISS, se optante)."""
    indice = _opcao_banco(page, v)
    page.select_option("select#banco", index=indice)
    # confere a opção que ficou (o Angular pode reescrever a seleção pelo value repetido)
    if page.evaluate("() => document.querySelector('select#banco').selectedIndex") != indice:
        raise base.Parada("revisao_manual", "banco_ambiguo")
    _digitar(page, "#agencia", v["agencia"])
    if v["agencia_digito"]:
        _digitar(page, "#digitoAgencia", v["agencia_digito"])
    _digitar(page, "#conta", v["conta"])
    _digitar(page, "#digitoConta", v["digito"])
    for produto in v["produtos"]:
        _marcar(page, f"mat-checkbox[formcontrolname={produto}]")
    _radio(page, "mat-radio-group#simples", "X" if v["simples"] else "")  # Optante / Não Optante
    if v["simples"]:
        _esperar(page, rede, "() => document.querySelector('select#alicotaISS')",
                 ESPERA_LOCAL_MS, "seletor")  # fmt: skip
        page.select_option("select#alicotaISS", value=_opcao_aliquota(page, v["aliquota"]))
        _marcar(page, "#aceiteTermo")


SOCIO_PRONTO_JS = """([tipo, antes]) => {
  const nome = document.querySelector('#nomeS');
  const n = document.body.innerText.toLowerCase().split('susep inválida').length - 1;
  if (n > antes) return 'susep_socio_invalida';
  if (!nome || nome.disabled) return null;
  if (tipo === '1') return 'ok';
  const s = (document.querySelector('#susepS')?.value || '').replace(/\\D/g, '');
  return s.length === 9 ? 'ok' : null;
}"""


def _e_receita(resposta: Any) -> bool:
    return resposta.request.method == "POST" and "consulta-rbrf" in urlparse(resposta.url).path


def _receita_nao_localizou(resposta: Any) -> bool:
    """A Receita responde 200:
    {"codigo": "RBRF…", "mensagem": "CPF/CNPJ NAO LOCALIZADO NA SRF"}
    quando não acha o documento."""
    try:
        corpo = resposta.json()
    except (PlaywrightError, ValueError):
        return False
    mensagem = _chave(str(corpo.get("mensagem") or "")) if isinstance(corpo, dict) else ""
    return "nao localizado" in mensagem


def preencher_socio(page: Page, rede: Rede, s: dict[str, Any], n: int) -> Previa:
    """Passo 8 (um sócio): abre o painel, preenche e devolve o que a página mostra."""
    page.locator(ABRIR_PAINEL).filter(has_text="Inclua um Sócio").click()
    _esperar(page, rede, "(p) => document.querySelector(p)", ESPERA_LOCAL_MS, "seletor", PAINEL)
    _radio(page, f"{PAINEL} mat-radio-group#tipoPessoa", "f")
    _radio(page, f"{PAINEL} mat-radio-group#tipoSocio", s["tipo"])
    antes = _contagem(page, {"susep inválida": "susep_invalida"})[0]
    try:
        with page.expect_response(_e_receita, timeout=ESPERA_SOCIO_MS) as receita:
            _digitar(page, "#cpfCnpjS", s["cpf"], tab=True)
        if _receita_nao_localizou(receita.value):
            # o site não mostra nada e deixa o sócio travado: pararia em timeout (#382)
            raise Motivo("socio_cpf_nao_localizado", [f"socio_{n}.cpf"])
    except PlaywrightTimeout:
        pass  # sem consulta à Receita: o desfecho vem da página, abaixo
    desfecho = _esperar(page, rede, SOCIO_PRONTO_JS, ESPERA_SOCIO_MS, arg=[s["tipo"], antes])
    if desfecho != "ok":
        # o site recusa a SUSEP ligada ao CPF do sócio, não a da corretora (#464)
        raise Motivo(desfecho, [f"socio_{n}.cpf", f"socio_{n}.susep"])
    if s["tipo"] != "1":
        if _digitos(page.input_value("#susepS")) != s["susep"]:
            raise Motivo("socio_susep_divergente", [f"socio_{n}.susep"])
    _digitar(page, "#nomeS", s["nome"])
    page.fill("#nascimentoS", s["nascimento"])
    _digitar(page, "#registroRNES", s["rg"])
    page.fill("#dataExpedicaoS", s["rg_emissao"])
    page.select_option("select#ufRGS", value=s["rg_uf"])
    _digitar(page, "#orgaoEmissorS", s["rg_orgao"])
    if s["quota"] is not None:
        _digitar(page, "#montanteS", s["quota"])
        _conferir_dinheiro(page, "#montanteS", s["quota"], f"socio_{n}.quota")
    if s["telefone"]:
        _digitar(page, "#telefoneS", s["telefone"])
    _digitar(page, "#celularS", s["celular"])
    _digitar(page, "#emailS", s["email"])
    sel = {"cep": "#cepS", "rua": "#ruaS", "cidade": "#cidadeS", "uf": "select#estadoS"}
    preencher_cep(page, rede, s["cep"], sel, s["cidade"], s["uf"])
    _preencher_campo_endereco(page, "#ruaS", s["logradouro"])
    _digitar(page, "#numeroS", s["numero"])
    if s["complemento"]:
        _digitar(page, "#numero2S", s["complemento"])
    _preencher_campo_endereco(page, "#bairroS", s["bairro"])
    return ler_socio(page, n)


def _botao_painel(page: Page, rede: Rede, rotulo: str) -> None:
    page.locator(PAINEL).get_by_role("button", name=rotulo, exact=True).click()
    _esperar(page, rede, "(p) => !document.querySelector(p)", ESPERA_LOCAL_MS, "seletor", PAINEL)


def preencher_formulario(
    page: Page, rede: Rede, v: Valores, fotografar: bool, socios: bool = True
) -> Previa:
    """Passos 5 a 9: o formulário inteiro, cada sócio preenchido e cancelado; para antes de
    "Validar" (confere só o texto do botão). Devolve a prévia lida da página. No finalizar
    (socios=False) os sócios ficam para salvar_socios, que os preenche uma vez só."""
    preencher_empresa(page, rede, v)
    renovar()
    if fotografar:
        page.locator("#nome").scroll_into_view_if_needed()
        base.fotografar_previa(page, "empresa")
    preencher_banco_atuacao(page, rede, v)
    renovar()
    if fotografar:
        page.locator("select#banco").scroll_into_view_if_needed()
        base.fotografar_previa(page, "banco_atuacao")
    lidos: Previa = []
    for n, s in enumerate(v["socios"] if socios else [], start=1):
        renovar()
        lidos += preencher_socio(page, rede, s, n)
        if fotografar:
            page.locator(PAINEL).scroll_into_view_if_needed()
            base.fotografar_previa(page, f"socio_{n}")
        _botao_painel(page, rede, "Cancelar")  # local: a inclusão só acontece no finalizar
    _marcar(page, "#declaracao1")
    botao = page.locator(BOTAO_FORM)
    botao.scroll_into_view_if_needed()
    if botao.inner_text().strip() != "Validar":
        raise base.Parada("revisao_manual", "botao_inesperado")
    if fotografar:
        base.fotografar_previa(page, "final")
    empresa = ler_empresa(page)
    return empresa[:-1] + lidos + empresa[-1:]


def ir_ao_formulario(page: Page, rede: Rede, url: str, v: Valores) -> Previa:
    """Passos 1 a 4: até o formulário; devolve os itens de documento e sucursal da prévia."""
    abrir_e_documento(page, rede, url, v["cnpj"])
    renovar()
    previa = [
        {"etapa": "documento", "campo": "tipo_pessoa", "valor": "Jurídica"},
        {"etapa": "documento", "campo": "cnpj", "valor": page.input_value(CNPJ)},
    ]
    base.fotografar_previa(page, "documento")
    clicar_avancar(page, rede)
    return previa + escolher_sucursal(page, rede, v["fixos"])


def _novo_contexto(navegador: Any, rede: Rede) -> Any:
    # sem sessão salva, sem perfil; Service Worker bloqueado: o tráfego dele não passa pelo
    # context.route e furaria a trava de rede
    contexto = navegador.new_context(viewport=VIEWPORT, service_workers="block")
    contexto.set_default_timeout(base.TIMEOUT_MS)
    contexto.route("**/*", rede.guarda)
    contexto.on("request", rede.pedido)  # só observam (#440)
    contexto.on("requestfinished", rede.pedido_fim)
    contexto.on("requestfailed", rede.pedido_fim)
    return contexto


Preencher = Callable[[Valores], Previa]


def preencher_no_navegador(url: str, app_env: str) -> Preencher:
    validar_url(url, app_env)
    host = urlparse(url).hostname

    def tentar(valores: Valores, n: int, ultima: bool) -> Previa:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                rede = Rede(host, app_env)
                contexto = _novo_contexto(navegador, rede)
                contexto.tracing.start(screenshots=True, snapshots=True)
                page = contexto.new_page()
                page.on("response", rede.resposta)
                base.reiniciar_prints()
                passos = base.Cronometro()
                try:
                    passos.append("documento")
                    previa = ir_ao_formulario(page, rede, url, valores)
                    passos.append("formulario")
                    previa += preencher_formulario(page, rede, valores, fotografar=True)
                    rede.conferir()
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
                        base._guardar_falha(page, contexto, passos[-1], motivo)
                    elif situacao == "revisao_manual":
                        base._print_local(page, f"tentativa-{n}-falha.png")
                    raise
                finally:
                    historico.fotografar_final(page)
            finally:
                navegador.close()

    def preencher(valores: Valores) -> Previa:
        total = len(ESPERAS_RETENTATIVA) + 1
        receita = 0
        for n in range(1, total + 1):
            renovar()
            try:
                return tentar(valores, n, ultima=n == total)
            except (base.Parada, PlaywrightError) as erro:
                motivo = base._motivo(erro)
                # a mensagem da Receita é a mesma para "não achou" e "falhou": refaz 1 vez
                receita += motivo == "receita_nao_localizada"
                refaz = (
                    motivo in TRANSITORIOS
                    or motivo == "limite_consultas"
                    or (motivo == "receita_nao_localizada" and receita == 1)
                )
                if n == total or not refaz:
                    raise
                log.info("robô bradesco_cadastro: %s na tentativa %d, refazendo", motivo, n)
                time.sleep(
                    ESPERA_LIMITE_S if motivo == "limite_consultas" else ESPERAS_RETENTATIVA[n - 1]
                )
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


def preparar_um(
    engine: Engine,
    preencher: Preencher,
    dono: uuid.UUID | None = None,
    converter: Callable[[bytes, str], bytes] = _converter,
) -> str | None:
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
    marca_renovar = _RENOVAR.set(_renovador(engine, execucao.id, dono, LEASE_PREPARAR_SEGUNDOS))
    marca_falhas = base._FALHAS.set(falhas)
    marca_prints = base._PRINTS.set(prints)
    marca_tempos = base._TEMPOS.set(tempos)
    try:
        if base.canario_falhou(engine, execucao.tenant_id, SEGURADORA):
            raise base.Parada("bloqueado", "canario_falhou")
        conferir_antes(snap, status)
        valores = montar_valores(snap)
        anexos = ler_anexos(engine, execucao.tenant_id, snap, converter)
        campos = preencher(valores)
        if dados_sha256_atual(engine, execucao) != dados_sha256:
            raise base.Parada("revisao_manual", "dados_mudaram")
        guardar_anexos(execucao.id, anexos)
        previa, situacao, motivo = campos + [a.item() for a in anexos], "previa_pronta", None
    except base.Parada as parada:
        situacao, motivo = parada.situacao, parada.motivo
        campos_erro = parada.campos_com_erro(ROBO)
    except PlaywrightError as erro:
        log.warning("robô bradesco_cadastro %s: falha na página (%s)", execucao.id,
                    type(erro).__name__)  # fmt: skip
        situacao, motivo = "revisao_manual", base._motivo_pagina(erro)
    except Exception as erro:  # noqa: BLE001 — preparar não envia nada; o motivo vai para a tela
        log.warning("robô bradesco_cadastro %s: falha no preparo (%s)", execucao.id,
                    type(erro).__name__)  # fmt: skip
        situacao, motivo = "revisao_manual", "tela"
    finally:
        base._EXECUCAO.reset(marca)
        _RENOVAR.reset(marca_renovar)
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
        diagnostico=diagnostico_campos(ROBO, motivo, campos_erro),
    )
    historico.registrar_execucao(
        engine,
        execucao.tenant_id,
        ROBO,
        inicio,
        "prévia",
        situacao if ok else "lease_perdida",
        motivo if ok else None,
        campos_erro if ok else [],
        par_id=execucao.par_id,
        previa=caminhos_prints(execucao.id, prints) if ok else (),
    )
    if not ok:
        log.warning("robô bradesco_cadastro %s: lease perdida, resultado descartado", execucao.id)
        return "lease_perdida"
    if previa is None:
        shutil.rmtree(pasta_anexos(execucao.id), ignore_errors=True)
        base.diagnosticar_falhas(engine, execucao.id, falhas)
        gravar_diagnostico(engine, execucao.id, motivo)
    log.info("robô bradesco_cadastro %s: %s%s", execucao.id, situacao,
             f" ({motivo})" if motivo else "")  # fmt: skip
    if tempos:
        log.info("robô bradesco_cadastro %s: tempos %s", execucao.id, json.dumps(tempos))
    return situacao


# --- finalizar ---


@dataclass
class Envio:
    """Marcas do envio (nunca valores de campo)."""

    subiu_anexo: bool = False
    intencao: bool = False
    protocolo: str | None = None  # lido depois do Salvar: vai ao diagnóstico se não gravar no par


Conferir = Callable[[Previa], None]  # hash da prévia; Parada = não anexa / não salva
# valores, anexos, itens aprovados dos sócios, barreira 1, barreira 2, marcas
Enviar = Callable[[Valores, list[Anexo], Previa, Conferir, Conferir, Envio], str]


def anexar(page: Page, rede: Rede, anexo: Anexo, envio: Envio) -> None:
    """Seleciona o arquivo (sobe ao servidor na hora) e espera o 200 com zidP8 e o nome."""
    renovar()
    entrada = page.locator(f"input#{anexo.tipo.entrada}[type=file], #{anexo.tipo.entrada} input")
    try:
        with page.expect_response(
            lambda r: UPLOAD in urlparse(r.url).path, timeout=ESPERA_ANEXO_MS
        ) as resposta:
            envio.subiu_anexo = True  # antes: o upload pode sair mesmo se a chamada falhar
            entrada.first.set_input_files(
                {"name": anexo.nome, "mimeType": anexo.mime, "buffer": anexo.dados}
            )
        try:
            corpo = resposta.value.json()
        except (PlaywrightError, ValueError):
            corpo = None
    except PlaywrightTimeout:
        rede.conferir()
        raise base.Parada("abortada", "anexo_recusado") from None
    if resposta.value.status != 200 or not (isinstance(corpo, dict) and corpo.get("zidP8")):
        raise base.Parada("abortada", "anexo_recusado")
    _esperar(
        page,
        rede,
        "([d, n]) => !document.querySelector(d) && document.body.innerText.includes(n)",
        ESPERA_ANEXO_MS,
        "anexo_recusado",
        [ANEXANDO, anexo.nome],
    )


LINHA_SOCIO_JS = """([linhas, n]) => document.querySelectorAll(linhas).length >= n"""
# CPF como a lista mostra: inteiro, com máscara (*, x, •) ou só parte dos dígitos
CPF_NA_LINHA = re.compile(r"[0-9*xX•.\-]{11,14}")


def cpf_confere(linha: str, cpf: str) -> bool:
    """O CPF da linha bate com o do sócio nos dígitos que a linha mostra (mínimo 3)."""
    for trecho in CPF_NA_LINHA.findall(linha):
        sinais = re.sub(r"[.\-]", "", trecho)
        if len(sinais) != 11:
            continue
        visiveis = [(a, b) for a, b in zip(sinais, cpf, strict=True) if a.isdigit()]
        if len(visiveis) >= 3 and all(a == b for a, b in visiveis):
            return True
    return False


def salvar_socios(
    page: Page, rede: Rede, v: Valores, aprovados: Previa, anexos: list[Anexo], envio: Envio
) -> None:
    """Regra 10.4: cada sócio preenchido (uma vez só) e conferido com a prévia aprovada antes do
    "Salvar" do painel, com os anexos dele; depois a linha na "Lista de Sócios"."""
    for n, s in enumerate(v["socios"], start=1):
        renovar()
        lido = preencher_socio(page, rede, s, n)
        if lido != [i for i in aprovados if i["etapa"] == f"socio_{n}"]:
            raise base.Parada("abortada", "hash_divergente")
        for anexo in (a for a in anexos if a.socio == n):
            anexar(page, rede, anexo, envio)
        _botao_painel(page, rede, "Salvar")
        _esperar(page, rede, LINHA_SOCIO_JS, ESPERA_LOCAL_MS, "seletor",
                 [LISTA_SOCIOS + LINHAS_SOCIOS, n])  # fmt: skip
    linhas = page.evaluate(
        "(l) => [...document.querySelectorAll(l)].map(r => r.innerText)",
        LISTA_SOCIOS + LINHAS_SOCIOS,
    )
    # a lista pode mascarar o CPF: confere linha a linha, na ordem, pelos dígitos visíveis
    if len(linhas) != len(v["socios"]) or not all(
        cpf_confere(linha, s["cpf"]) for linha, s in zip(linhas, v["socios"], strict=True)
    ):
        raise base.Parada("abortada", "hash_divergente")


VALIDACAO_JS = """(modal) => {
  const m = document.querySelector(modal);
  if (m && m.getClientRects().length > 0) return 'modal';  // offsetParent é null em fixed
  return document.body.innerText.includes('Validação do Dados') ? 'ok' : null;
}"""
PROTOCOLO_JS = """() => {
  const m = document.body.innerText.match(/PROTOCOLO - (\\d+)\\./);
  return location.hash.startsWith('#/protocolo') && m ? m[1] : null;
}"""


def validar_e_salvar(page: Page, rede: Rede, liberar: Conferir) -> str:
    """Regra 10.5-10.8: "Validar", tela de validação ou modal, barreira 2, "Salvar", protocolo."""
    renovar()  # a última antes da intenção: depois dela o robô não para mais
    botao = page.locator(BOTAO_FORM)
    if botao.inner_text().strip() != "Validar":
        raise base.Parada("abortada", "botao_inesperado")
    botao.click()
    desfecho = _esperar(page, rede, VALIDACAO_JS, ESPERA_VALIDACAO_MS, arg=MODAL_ERRO)
    if desfecho == "modal":
        raise base.Parada("abortada", motivo_do_modal(page.locator(MODAL_ERRO).inner_text()))
    if botao.inner_text().strip() != "Salvar":
        raise base.Parada("abortada", "botao_inesperado")
    liberar(ler_empresa(page))  # barreira 2: intenção gravada ou Parada
    rede.envio = True
    resposta: tuple[int, Any] | None = None
    try:
        with page.expect_response(
            lambda r: ENVIO in urlparse(r.url).path, timeout=ESPERA_PROTOCOLO_MS
        ) as aguardada:
            botao.click()
        try:
            corpo = aguardada.value.json()
        except (PlaywrightError, ValueError):
            corpo = None
        resposta = (aguardada.value.status, corpo)
    except PlaywrightTimeout:
        raise Indeterminado("envio_sem_confirmacao") from None
    tela = None
    try:
        tela = page.wait_for_function(PROTOCOLO_JS, timeout=ESPERA_PROTOCOLO_MS).json_value()
    except PlaywrightError:
        log.info("robô bradesco_cadastro: protocolo não apareceu na tela")
    return protocolo_de(resposta, tela)


def enviar_no_navegador(url: str, app_env: str) -> Enviar:
    validar_url(url, app_env)
    host = urlparse(url).hostname

    def enviar(
        v: Valores,
        anexos: list[Anexo],
        socios: Previa,
        conferir: Conferir,
        liberar: Conferir,
        envio: Envio,
    ) -> str:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                rede = Rede(host, app_env)
                contexto = _novo_contexto(navegador, rede)
                page = contexto.new_page()
                page.on("response", rede.resposta)
                passo = "formulario"
                try:
                    previa = ir_ao_formulario(page, rede, url, v)
                    previa += preencher_formulario(page, rede, v, fotografar=False, socios=False)
                    # barreira 1 (nada subiu ainda): a página relida + os sócios aprovados; cada
                    # sócio é conferido com o aprovado antes do "Salvar" dele (salvar_socios)
                    aprovada = previa[:-1] + socios + previa[-1:] + [a.item() for a in anexos]
                    conferir(aprovada)
                    rede.upload = True
                    passo = "anexos"
                    for anexo in (a for a in anexos if a.socio is None):
                        anexar(page, rede, anexo, envio)
                    passo = "socios"
                    salvar_socios(page, rede, v, socios, anexos, envio)
                    passo = "validar"
                    return validar_e_salvar(page, rede, liberar)
                except (base.Parada, PlaywrightError) as erro:
                    if not envio.intencao:
                        base.guardar_retrato(page, v, passo, base._motivo(erro), erro)
                    raise
                finally:
                    historico.fotografar_final(page)
            finally:
                navegador.close()

    return enviar


def _previa_aprovada(engine: Engine, execucao: fin.Finalizacao) -> Previa:
    with Session(engine) as s:
        previa = s.execute(
            text("SELECT previa FROM robo_execucoes WHERE id = :id"),
            {"id": execucao.previa_execucao_id},
        ).scalar_one()
    return list(previa or [])


def enviar_um(engine: Engine, enviar: Enviar, dono: uuid.UUID | None = None) -> str | None:
    """Situação final, 'lease_perdida' ou None (nada aprovado na fila)."""
    dono = dono or uuid.uuid4()
    execucao = fin.reivindicar(engine, dono, LEASE_ENVIO_SEGUNDOS, seguradora=SEGURADORA)
    if execucao is None:
        return None
    inicio = datetime.now(UTC)
    falhas: list[Falha] = []
    marca = base._FALHAS.set(falhas)
    marca_execucao = base._EXECUCAO.set(execucao.id)
    marca_renovar = _RENOVAR.set(_renovador(engine, execucao.id, dono, LEASE_ENVIO_SEGUNDOS))
    envio = Envio()
    try:
        situacao, motivo = _enviar(engine, enviar, dono, execucao, envio)
    finally:
        base._FALHAS.reset(marca)
        base._EXECUCAO.reset(marca_execucao)
        _RENOVAR.reset(marca_renovar)
    fin.registrar_rodada_envio(engine, execucao, ROBO, inicio, situacao)
    if situacao not in fin.SEM_FALHA:
        extra: dict[str, Any] = {}
        if envio.subiu_anexo and not envio.intencao:
            extra["anexos_orfaos"] = True
        if envio.protocolo:
            extra["protocolo_lido"] = envio.protocolo  # para a reconciliação humana
        if motivo not in CAUSAS and CATALOGO.get(f"{ROBO}.{motivo}") is None:
            base.diagnosticar_falhas(engine, execucao.id, falhas)
        gravar_diagnostico(engine, execucao.id, motivo, extra or None)
    return situacao


def _situacao(engine: Engine, execucao_id: uuid.UUID) -> str | None:
    with Session(engine) as s:
        return s.execute(
            text("SELECT situacao FROM robo_execucoes WHERE id = :id"), {"id": execucao_id}
        ).scalar_one_or_none()


def _enviar(
    engine: Engine, enviar: Enviar, dono: uuid.UUID, execucao: fin.Finalizacao, envio: Envio
) -> tuple[str, str | None]:
    motivo = fin.motivo_recusa(engine, execucao)  # antes de abrir o navegador
    if motivo is not None:
        return fin._fim_antes(engine, execucao, dono, "abortada", motivo), motivo
    snap, dados_sha256, status = base.snapshot(
        engine, base.Execucao(execucao.id, execucao.tenant_id, execucao.par_id, dono)
    )
    aprovada = _previa_aprovada(engine, execucao)
    anexos_aprovados = [i for i in aprovada if i.get("etapa") == "anexo"]
    socios_aprovados = [i for i in aprovada if str(i.get("etapa")).startswith("socio_")]

    def conferir(previa: Previa) -> None:
        if previa_sha256(dados_sha256, previa) != execucao.aprovada_hash:
            raise base.Parada("abortada", "hash_divergente")

    def liberar(empresa: Previa) -> None:
        """Barreira 2: a prévia relida na tela de validação (os sócios já conferidos na lista)."""
        relida = (
            [i for i in aprovada if i["etapa"] in ("documento", "sucursal")]
            + empresa[:-1]
            + socios_aprovados
            + empresa[-1:]
            + anexos_aprovados
        )
        atual = base.Execucao(execucao.id, execucao.tenant_id, execucao.par_id)
        if dados_sha256_atual(engine, atual) != dados_sha256:
            raise base.Parada("abortada", "hash_divergente")
        conferir(relida)
        fin.registrar_intencao(engine, execucao, dono, execucao.aprovada_hash)
        envio.intencao = True

    try:
        conferir_antes(snap, status)
        valores = montar_valores(snap)
        anexos = anexos_guardados(execucao.previa_execucao_id, aprovada)
        protocolo = enviar(valores, anexos, socios_aprovados, conferir, liberar, envio)
    except Indeterminado as erro:
        return fin._indeterminado(engine, execucao, erro.motivo), erro.motivo
    except base.Parada as parada:
        if envio.intencao:
            return fin._indeterminado(engine, execucao, "envio_sem_confirmacao"), (
                "envio_sem_confirmacao"
            )
        return (
            fin._fim_antes(
                engine, execucao, dono, "abortada", parada.motivo, robo=ROBO, parada=parada
            ),
            parada.motivo,
        )
    except Exception as erro:  # noqa: BLE001 — depois da intenção nada pode virar "não enviado"
        log.warning("robô bradesco_cadastro %s: falha no envio (%s)", execucao.id,
                    type(erro).__name__)  # fmt: skip
        if envio.intencao:
            return fin._indeterminado(engine, execucao, "erro_pos_clique"), "erro_pos_clique"
        motivo = base._motivo_pagina(erro) if isinstance(erro, PlaywrightError) else "tela"
        return fin._fim_antes(engine, execucao, dono, "abortada", motivo), motivo
    envio.protocolo = protocolo
    try:
        fin.concluir(engine, execucao, dono, protocolo)
    except Exception as erro:  # noqa: BLE001 — já enviado: nunca reenviar nem derrubar o worker
        # o protocolo vai no log (número da seguradora, sem dado pessoal) e no diagnóstico
        log.warning("robô bradesco_cadastro %s: envio sem registro (%s); protocolo %s",
                    execucao.id, type(erro).__name__, protocolo)  # fmt: skip
        try:
            fin.indeterminado(engine, execucao, "envio_sem_confirmacao")
        except Exception as erro2:  # noqa: BLE001 — a lease pode já ter vencido (recuperar marca)
            log.warning("robô bradesco_cadastro %s: indeterminado falhou (%s)", execucao.id,
                        type(erro2).__name__)  # fmt: skip
        return "envio_indeterminado", "envio_sem_confirmacao"
    if _situacao(engine, execucao.id) != "enviado":
        # o par mudou durante o envio (robo_concluir_finalizacao marca indeterminado sem protocolo)
        return "envio_indeterminado", "status_mudou"
    shutil.rmtree(pasta_anexos(execucao.previa_execucao_id), ignore_errors=True)
    log.info("robô bradesco_cadastro %s: enviado", execucao.id)
    return "enviado", None


# --- sondagem (regras 11 e 12) ---

Sondar = Callable[[str], str]  # CNPJ -> em_andamento | ja_cadastrado | livre | falhou


def sondar_no_navegador(url: str, app_env: str) -> Sondar:
    """Passos 1 a 3 e para na mensagem; nunca escolhe sucursal. Mesma trava do preparar."""
    validar_url(url, app_env)
    host = urlparse(url).hostname

    def sondar(cnpj: str) -> str:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                rede = Rede(host, app_env)
                page = _novo_contexto(navegador, rede).new_page()
                page.on("response", rede.resposta)
                try:
                    abrir_e_documento(page, rede, url, cnpj)
                    clicar_avancar(page, rede)
                    return "livre"
                except base.Parada as parada:
                    if parada.motivo == "limite_consultas":
                        raise LimiteConsultas from None
                    if parada.motivo == "cadastro_em_andamento":
                        return "em_andamento"
                    if parada.motivo == "ja_cadastrado":
                        return "ja_cadastrado"
                    log.info("robô bradesco_cadastro: sondagem falhou (%s)", parada.motivo)
                    return "falhou"
                except PlaywrightError as erro:
                    log.info("robô bradesco_cadastro: sondagem falhou (%s)", type(erro).__name__)
                    return "falhou"
            finally:
                navegador.close()

    return sondar


_SONDAGEM_DEVIDA = """
    SELECT s.tenant_id, s.id, s.cnpj, g.valores_fixos
      FROM pedido_seguradoras s
      JOIN seguradora_config g ON (g.tenant_id, g.seguradora) = (s.tenant_id, s.seguradora)
     WHERE s.seguradora = 'bradesco' AND s.status IN ('enviado', 'em_analise')
       AND (s.sondagem_em IS NULL OR s.sondagem_em < :inicio)
       AND cadastro_trava_equipe(s.tenant_id, s.pedido_id, s.seguradora,
                                 s.enviado_por_fora_em) IS NULL
     ORDER BY s.sondagem_em NULLS FIRST, s.id
"""
_FEITAS_HOJE = """
    SELECT count(*) FROM pedido_seguradoras
     WHERE tenant_id = :t AND seguradora = 'bradesco' AND sondagem_em >= :inicio
"""


def _hora(fixos: dict[str, Any]) -> tuple[int, int]:
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", str(fixos.get("sondagem_hora") or "10:00"))
    return (int(m.group(1)), int(m.group(2))) if m else (10, 0)


def _maximo(fixos: dict[str, Any]) -> int:
    valor = fixos.get("sondagem_max_dia", 30)
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else 30


def sondar_um(engine: Engine, sondar: Sondar, agora: datetime | None = None) -> str | None:
    """Um par devido hoje (dia útil, depois da hora da config, dentro do limite diário).
    Devolve o resultado gravado ou None (nada devido). 429 propaga LimiteConsultas."""
    from app.robos.canario import dia_util

    agora = (agora or datetime.now(FUSO)).astimezone(FUSO)
    if not dia_util(agora.date()):
        return None
    inicio = datetime.combine(agora.date(), datetime.min.time(), FUSO)
    with Session(engine) as s:
        devidos = s.execute(text(_SONDAGEM_DEVIDA), {"inicio": inicio}).all()
        alvo = None
        for linha in devidos:
            fixos = linha.valores_fixos or {}
            if agora.time() < hora_do_dia(*_hora(fixos)):
                continue
            feitas = s.execute(text(_FEITAS_HOJE), {"t": linha.tenant_id, "inicio": inicio})
            if feitas.scalar_one() < _maximo(fixos):
                alvo = linha
                break
    if alvo is None:
        return None
    resultado = sondar(_digitos(alvo.cnpj))
    registrar_sondagem(engine, alvo.tenant_id, alvo.id, resultado, alvo.valores_fixos or {}, agora)
    return resultado


def registrar_sondagem(
    engine: Engine,
    tenant: uuid.UUID,
    par: uuid.UUID,
    resultado: str,
    fixos: dict[str, Any],
    agora: datetime | None = None,
) -> None:
    """Grava no par; ja_cadastrado conclui sozinho só com a flag ligada (fase automática)."""
    concluiu = False
    concluir = resultado == "ja_cadastrado" and fixos.get("sondagem_conclui_sozinha") is True
    with Session(engine) as s, s.begin():
        ids = {"t": tenant, "p": par}
        if concluir:
            # #541: CNPJ, pedido e só então o par, como em conciliar_base; a promoção à carteira
            # trava o pedido
            s.execute(
                text(
                    "SELECT pg_advisory_xact_lock(hashtextextended("
                    "format('cadastro:%s:%s', tenant_id, cnpj), 0))"
                    " FROM pedido_seguradoras WHERE tenant_id = :t AND id = :p"
                ),
                ids,
            )
            s.execute(
                text(
                    "SELECT 1 FROM pedidos_cadastro WHERE (tenant_id, id) ="
                    " (SELECT tenant_id, pedido_id FROM pedido_seguradoras"
                    " WHERE tenant_id = :t AND id = :p) FOR UPDATE"
                ),
                ids,
            )
        anterior = s.execute(
            text(
                "SELECT sondagem_resultado FROM pedido_seguradoras"
                " WHERE tenant_id = :t AND id = :p FOR UPDATE"
            ),
            ids,
        ).scalar_one_or_none()
        s.execute(
            text(
                "UPDATE pedido_seguradoras SET sondagem_resultado = :r,"
                " sondagem_em = coalesce(CAST(:agora AS timestamptz), now())"
                " WHERE tenant_id = :t AND id = :p"
            ),
            {**ids, "r": resultado, "agora": agora},
        )
        if concluir:
            # transição oficial do robô (0055): trava do CNPJ, histórico, auditoria e carteira
            concluiu = bool(
                s.execute(
                    text("SELECT robo_bradesco_concluir_sondagem(:t, :p, :obs)"),
                    {
                        "t": tenant,
                        "p": par,
                        "obs": "bradesco_cadastro_encontrado: o Bradesco mostra o cadastro do CNPJ",
                    },
                ).scalar_one()
            )
    log.info("robô bradesco_cadastro: sondagem do par %s: %s%s", par, resultado,
             " (concluído)" if concluiu else "")  # fmt: skip
    if resultado == anterior:
        return  # o aviso já saiu quando mudou
    if resultado == "ja_cadastrado" and not concluiu:
        _avisar(engine, tenant, "cadastro_encontrado", "ja_cadastrado")
    elif resultado == "livre":
        _avisar(engine, tenant, "cadastro_livre", "sondagem_livre")


def _avisar(engine: Engine, tenant: uuid.UUID, motivo: str, codigo: str) -> None:
    from app.robos import avisos

    try:
        avisos.avisar(engine, tenant, ROBO, motivo, codigo)
    except Exception as erro:  # noqa: BLE001 — o aviso nunca derruba o robô
        log.warning("robô bradesco_cadastro: aviso falhou (%s)", type(erro).__name__)


_PARA_RECONCILIAR = """
    SELECT e.id, e.concluido_em, s.cnpj,
           coalesce(jsonb_array_length(e.reconciliacao_busca), 0) AS feitas
      FROM robo_execucoes e
      JOIN pedido_seguradoras s ON (s.tenant_id, s.id) = (e.tenant_id, e.par_id)
     WHERE s.seguradora = 'bradesco' AND e.etapa = 'finalizar'
       AND e.situacao = 'envio_indeterminado' AND e.reconciliada_em IS NULL
       AND coalesce(jsonb_array_length(e.reconciliacao_busca), 0) < :max
"""


def reconciliar(engine: Engine, sondar: Sondar, agora: datetime | None = None) -> int:
    """Regra 11: sondagem aos 5 e aos 30 min de um envio indeterminado. achado = o Bradesco
    mostra o CNPJ em andamento (ou já cadastrado); false = livre; null = falhou. A
    reconciliação continua humana. No máximo uma sondagem por chamada (o worker espaça as
    chamadas por SONDAGEM_INTERVALO_S); devolve 1 se sondou, 0 se nada estava devido."""
    with Session(engine) as s:
        pendentes = s.execute(
            text(_PARA_RECONCILIAR), {"max": len(SONDAGEM_RECONCILIACAO_MIN)}
        ).all()
        agora = agora or s.execute(text("SELECT now()")).scalar_one()
    feitas = 0
    for linha in pendentes:
        espera = timedelta(minutes=SONDAGEM_RECONCILIACAO_MIN[linha.feitas])
        if agora < linha.concluido_em + espera:
            continue
        resultado = sondar(_digitos(linha.cnpj))
        achado = {"em_andamento": True, "ja_cadastrado": True, "livre": False}.get(resultado)
        with Session(engine) as s, s.begin():
            s.execute(
                text(
                    "UPDATE robo_execucoes SET reconciliacao_busca = coalesce(reconciliacao_busca,"
                    " '[]'::jsonb) || jsonb_build_array(jsonb_build_object('em', now(),"
                    " 'achado', CAST(:a AS boolean))) WHERE id = :id"
                ),
                {"id": linha.id, "a": achado},
            )
        feitas += 1
        log.info("robô bradesco_cadastro %s: sondagem do envio indeterminado: %s", linha.id,
                 resultado)  # fmt: skip
        break  # uma por volta: o site não recebe rajadas de consulta-doc
    return feitas


@dataclass
class Agenda:
    """Regra 12 no worker: no máximo uma sondagem (reconciliação ou acompanhamento) a cada
    SONDAGEM_INTERVALO_S; HTTP 429 para as sondagens até o dia seguinte."""

    ultima: float = float("-inf")
    parada_em: date | None = None

    def rodar(
        self,
        engine: Engine,
        sondar: Sondar,
        relogio: float,
        hoje: date,
        agora: datetime | None = None,
    ) -> str | None:
        """O que rodou: 'reconciliacao', o resultado da sondagem, 'limite' (429) ou None."""
        if self.parada_em == hoje or relogio - self.ultima < SONDAGEM_INTERVALO_S:
            return None
        try:
            if reconciliar(engine, sondar, agora):
                self.ultima = relogio
                return "reconciliacao"
            resultado = sondar_um(engine, sondar, agora)
        except LimiteConsultas:
            log.warning("robô bradesco_cadastro: 429 na sondagem; volta amanhã")
            self.parada_em = hoje
            return "limite"
        if resultado is not None:
            self.ultima = relogio
        return resultado


# --- canário (regra 15) ---


def verificar_no_navegador(url: str, app_env: str) -> Callable[[], tuple[Any, ...]]:
    """Só GET: a página em #/credenciamento, o bundle main.<hash>.js e os 3 JSONs (no mesmo
    componente do WCM que o bundle)."""
    validar_url(url, app_env)
    host = urlparse(url).hostname

    def verificar() -> tuple[list[str], Any, Any, Any, str]:
        with sync_playwright() as pw:
            navegador = pw.chromium.launch(headless=True)
            try:
                rede = Rede(host, app_env)
                contexto = _novo_contexto(navegador, rede)
                page = contexto.new_page()
                resposta = page.goto(url.split("#")[0] + "#/credenciamento",
                                     timeout=ESPERA_PAGINA_MS)  # fmt: skip
                if resposta and resposta.status >= 400:
                    raise base.Parada("revisao_manual", "site_fora")
                faltando = []
                try:  # o #cnpj só fica visível depois de escolher Jurídica
                    page.wait_for_selector(CNPJ, state="attached", timeout=ESPERA_PAGINA_MS)
                except PlaywrightTimeout:
                    faltando.append(CNPJ)
                if not page.locator(JURIDICA).count():
                    faltando.append("Jurídica")
                if not page.locator(AVANCAR).filter(has_text="Avançar").count():
                    faltando.append("Avançar")
                scripts = page.evaluate(
                    "() => [...document.querySelectorAll('script[src]')].map(s => s.src)"
                )

                def obter(endereco: str) -> Any:
                    if rede.decidir(endereco, "GET") != "seguir":
                        return None
                    r = contexto.request.get(endereco, timeout=ESPERA_PAGINA_MS)
                    return r if r.ok else None

                bundle = next((s for s in scripts if BUNDLE.search(s)), None)

                def obter_json(nome: str) -> Any:
                    endereco = url_do_json(bundle, nome) if bundle else None
                    r = obter(endereco) if endereco else None
                    try:
                        return r.json() if r else None
                    except (PlaywrightError, ValueError):
                        return None

                corpo = obter(bundle) if bundle else None
                return (
                    faltando,
                    obter_json(JSON_SUCURSAIS),
                    obter_json(JSON_BANCOS),
                    obter_json(JSON_SIMPLES),
                    corpo.text() if corpo else "",
                )
            finally:
                navegador.close()

    return verificar


def verificar_canario(engine: Engine, verificar: Callable[[], tuple[Any, ...]]) -> tuple[int, bool]:
    """Uma verificação; o resultado vai para cada tenant com a config do Bradesco."""
    erro: str | None = None
    try:
        faltando, sucursais, bancos, simples, bundle = verificar()
        abriu = True
    except (base.Parada, PlaywrightError) as falha:
        faltando, sucursais, bancos, simples, bundle = [], None, None, None, ""
        abriu, erro = False, f"página não abriu ({type(falha).__name__})"
    contrato = (["bundle"] if not bundle else problemas_contrato(bundle)) if abriu else []
    with Session(engine) as s, s.begin():
        configs = s.execute(
            text("SELECT tenant_id, valores_fixos FROM seguradora_config WHERE seguradora = :s"),
            {"s": SEGURADORA},
        ).all()
        todos_ok = True
        for linha in configs:
            jsons = (
                problemas_jsons(sucursais, bancos, simples, linha.valores_fixos or {})
                if abriu
                else []
            )
            etapa1 = abriu and not faltando and not contrato
            situacao = "ok" if etapa1 and not jsons else "falha"
            todos_ok = todos_ok and situacao == "ok"
            s.execute(
                text("SELECT robo_registrar_canario(:t, :s, :sit, :e1, :fx, :falhos, :erro)"),
                {
                    "t": linha.tenant_id,
                    "s": SEGURADORA,
                    "sit": situacao,
                    "e1": etapa1,
                    "fx": abriu and not jsons,
                    "falhos": (faltando + contrato + jsons)[:50],
                    "erro": erro,
                },
            )
    log.info("robô bradesco_cadastro: canário em %d tenant(s)%s", len(configs),
             f" ({erro})" if erro else "")  # fmt: skip
    return len(configs), todos_ok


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
    from app.robos.batimento import bater
    from app.robos.canario import dia_util

    url = os.environ.get("BRADESCO_CADASTRO_URL", "")
    try:
        preencher = preencher_no_navegador(url, settings.app_env)
        enviar = enviar_no_navegador(url, settings.app_env)
        sondar = sondar_no_navegador(url, settings.app_env)
        verificar = verificar_no_navegador(url, settings.app_env)
    except UrlRecusada as erro:
        print(f"BRADESCO_CADASTRO_URL recusada: {erro}", file=sys.stderr)
        return 2
    try:
        ultima_batida = float("-inf")
        canario = AgendaCanario()
        agenda = Agenda()
        while True:
            try:
                if time.monotonic() - ultima_batida >= 60:
                    bater(engine, ROBO, "ok")
                    limpar_anexos()
                    limpar_prints()
                    base.limpar_falhas(base.pasta_falhas())
                    ultima_batida = time.monotonic()
                if canario.devido(time.monotonic()) and dia_util(date.today()):
                    _, ok = verificar_canario(engine, verificar)
                    canario.registrar(ok, time.monotonic(), date.today())
                preparado = preparar_um(engine, preencher)
                enviado = enviar_um(engine, enviar)
                agenda.rodar(engine, sondar, time.monotonic(), datetime.now(FUSO).date())
            except Exception as erro:  # noqa: BLE001 — banco ou rede fora: espera e tenta de novo
                log.warning("robô bradesco_cadastro: volta do laço falhou (%s)",
                            type(erro).__name__)  # fmt: skip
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
