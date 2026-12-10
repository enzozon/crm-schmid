"""Demonstra a entrega e a reentrega de um webhook MAPFRE por HTTP local."""

import argparse
import json
import sqlite3
from contextlib import closing
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from bot_mapfre import (
    ENVIADO,
    INDETERMINADO,
    PAR_EM_ANALISE,
    PRONTO,
    ROTA_PARES,
    AguardandoReconciliacao,
    RetornoPendente,
    api_crm_ficticia,
    processar_par,
    reconciliar_envio,
    servir_http_local,
)

TIPO_EVENTO = "cadastro.par.pronto_para_envio"
ROTA_WEBHOOK = "/webhooks/crm"


def _post_json(url: str, caminho: str, dados: dict) -> tuple[int, dict]:
    destino = urlsplit(url)
    if destino.scheme != "http" or destino.hostname != "127.0.0.1" or destino.port is None:
        raise ValueError("Use um endereço HTTP com porta em 127.0.0.1.")
    with closing(HTTPConnection(destino.hostname, destino.port, timeout=10)) as conexao:
        conexao.request(
            "POST",
            caminho,
            body=json.dumps(dados),
            headers={"Content-Type": "application/json"},
        )
        with conexao.getresponse() as resposta:
            if resposta.headers.get_content_type() != "application/json":
                return resposta.status, {}
            return resposta.status, json.load(resposta)


def evento_pronto(crm_url: str, par_id: UUID) -> dict[str, str]:
    """Simula a emissão pelo CRM após confirmar a mudança de estado do par."""
    codigo, resposta = _post_json(crm_url, f"{ROTA_PARES}/{par_id}/status", {"para": PRONTO})
    if codigo != 200 or resposta != {"par_id": str(par_id), "status": PRONTO}:
        raise ValueError(
            f"O CRM fictício não confirmou {PRONTO} para o par {par_id} (HTTP {codigo})."
        )
    return {
        "evento_id": str(uuid4()),
        "tipo": TIPO_EVENTO,
        "seguradora": "mapfre",
        "par_id": str(par_id),
    }


def entregar_evento(webhook_url: str, evento: dict[str, str]) -> tuple[int, dict]:
    return _post_json(webhook_url, ROTA_WEBHOOK, evento)


def api_webhook(
    caixa: Path,
    crm_url: str,
    *,
    simular_timeout: bool = False,
    simular_timeout_sem_aceite: bool = False,
):
    class Webhook(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != ROTA_WEBHOOK:
                self.send_error(404)
                return
            tamanho = self.headers.get("Content-Length", "")
            if not tamanho.isdigit() or not 0 < int(tamanho) <= 2048:
                self._responder(400, {"resultado": "evento_invalido"})
                return
            try:
                evento = json.loads(self.rfile.read(int(tamanho)))
                par_id = UUID(evento["par_id"])
                UUID(evento["evento_id"])
            except (TypeError, AttributeError, KeyError, ValueError):
                self._responder(400, {"resultado": "evento_invalido"})
                return
            if evento.get("tipo") != TIPO_EVENTO or evento.get("seguradora") != "mapfre":
                self._responder(200, {"resultado": "ignorado"})
                return
            try:
                resultado = processar_par(
                    caixa,
                    crm_url,
                    par_id,
                    simular_timeout=simular_timeout,
                    simular_timeout_sem_aceite=simular_timeout_sem_aceite,
                )
            except AguardandoReconciliacao:
                self._responder(
                    200,
                    {
                        "resultado": "aguardando_reconciliacao",
                        "status_crm": INDETERMINADO,
                    },
                )
                return
            except RetornoPendente:
                self._responder(503, {"resultado": "retorno_pendente"})
                return
            except ValueError as erro:
                self._responder(409, {"resultado": "bloqueado", "motivo": str(erro)})
                return
            except (OSError, HTTPException, sqlite3.Error):
                self._responder(503, {"resultado": "crm_indisponivel"})
                return

            estado = "envio_simulado" if resultado.registrado else "duplicado"
            self._responder(200, {"resultado": estado, "status_crm": ENVIADO})

        def _responder(self, codigo, dados):
            corpo = json.dumps(dados).encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def log_message(self, formato, *args):
            return

    return servir_http_local(Webhook)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--caixa", type=Path, required=True, help="Use um banco local novo para a demonstração."
    )
    cenario = parser.add_mutually_exclusive_group()
    cenario.add_argument(
        "--timeout-provedor",
        action="store_true",
        help="Simula o timeout após o aceite e reconcilia depois da reentrega.",
    )
    cenario.add_argument(
        "--timeout-sem-aceite",
        action="store_true",
        help="Simula o primeiro timeout sem aceite e libera nova tentativa após reconciliar.",
    )
    args = parser.parse_args()
    banco_crm = args.caixa.with_name(f"{args.caixa.name}.crm.sqlite3")
    try:
        with (
            api_crm_ficticia(banco_crm) as crm_url,
            api_webhook(
                args.caixa,
                crm_url,
                simular_timeout=args.timeout_provedor,
                simular_timeout_sem_aceite=args.timeout_sem_aceite,
            ) as webhook_url,
        ):
            evento = evento_pronto(crm_url, PAR_EM_ANALISE)
            print(f"Evento {evento['evento_id']} | par_id={evento['par_id']}")
            for entrega in (1, 2):
                codigo, resposta = entregar_evento(webhook_url, evento)
                print(
                    f"Entrega {entrega} | HTTP {codigo} | "
                    f"{json.dumps(resposta, ensure_ascii=False)}"
                )
                if codigo != 200:
                    parser.exit(2)
            if args.timeout_provedor or args.timeout_sem_aceite:
                status = reconciliar_envio(args.caixa, crm_url, PAR_EM_ANALISE)
                evidencia = (
                    "ausência de aceite confirmada" if status == PRONTO else "aceite localizado"
                )
                print(f"Reconciliação | {evidencia} no provedor simulado | status_crm={status}")
                for entrega in (3, 4) if args.timeout_sem_aceite else (3,):
                    codigo, resposta = entregar_evento(webhook_url, evento)
                    print(
                        f"Entrega {entrega} | HTTP {codigo} | "
                        f"{json.dumps(resposta, ensure_ascii=False)}"
                    )
                    if codigo != 200:
                        parser.exit(2)
    except (OSError, HTTPException, ValueError) as erro:
        parser.exit(2, f"Simulação interrompida | {erro}\n")


if __name__ == "__main__":
    main()
