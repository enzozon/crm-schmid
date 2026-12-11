"use client";

import type { ReactNode, RefObject } from "react";
import { ArrowRight, Building2, Check, FileCheck2, Loader2, MapPin, Search, ShieldCheck } from "lucide-react";
import { BorderBeam } from "@/components/fx/border-beam";
import { usarMovimento } from "@/components/fx/usar-movimento";
import { Turnstile, type TurnstileHandle } from "@/components/forms/turnstile";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { enderecoReceitaCompleto, type EnderecoNormalizado } from "@/lib/cadastro";
import type { CnpjSaida } from "@/lib/publico";
import { cn } from "@/lib/utils";
import {
  Aviso,
  describedBy,
  FieldError,
  hintClass,
  linhaPrincipalEndereco,
  linhaSecundariaEndereco,
  TextField,
  type CamposTextoEstado,
  type CampoTextoNome,
  type Errors,
} from "./comum";
import { CONTATO_CAMPOS } from "./etapa-dados";

export interface EtapaCnpjProps {
  tituloRef: RefObject<HTMLHeadingElement | null>;
  cnpj: string;
  consulta: CnpjSaida | "buscando" | "erro" | null;
  erroConsulta: string;
  /** SUSEP inativa ou sem registro: mensagem do bloqueio ("" = segue). */
  bloqueioSusep: string;
  enderecoReceita: EnderecoNormalizado | null;
  errors: Errors;
  captchaCnpj: RefObject<TurnstileHandle | null>;
  aoDigitarCnpj: (valor: string) => void;
  aoTokenCnpj: (token: string | null) => void;
  aoBuscarCnpj: () => void;
  aoAvancar: () => void;
  camposTexto: CamposTextoEstado;
  aoMudarTexto: (nome: CampoTextoNome, valor: string) => void;
  /** Aviso LGPD do rascunho (spec 020), aberto ao concluir a etapa. */
  avisoRascunho?: ReactNode;
}

export function EtapaCnpj({
  tituloRef,
  cnpj,
  consulta,
  erroConsulta,
  bloqueioSusep,
  enderecoReceita,
  errors,
  captchaCnpj,
  aoDigitarCnpj,
  aoTokenCnpj,
  aoBuscarCnpj,
  aoAvancar,
  camposTexto,
  aoMudarTexto,
  avisoRascunho,
}: EtapaCnpjProps) {
  const { reduzido } = usarMovimento();
  const buscando = consulta === "buscando";
  const resultadoObj = typeof consulta === "object" && consulta !== null ? consulta : null;
  const receitaOk = resultadoObj?.receita === "ok";
  const receitaAusente = resultadoObj?.receita === "ausente";
  const receitaCompleta = enderecoReceitaCompleto(enderecoReceita);

  return (
    <section id="etapa-cnpj" aria-labelledby="etapa-cnpj-titulo" className="space-y-6">
      <div className="space-y-2">
        <h2
          ref={tituloRef}
          tabIndex={-1}
          id="etapa-cnpj-titulo"
          className="t-h2 scroll-mt-36 text-tinta outline-none"
        >
          <span className="sr-only">Etapa 1 de 5 — </span>CNPJ e contato
        </h2>
        <p className="t-body max-w-[56ch]">
          Informe o CNPJ para preenchermos razão social, SUSEP, endereço e contato automaticamente, e diga com quem falamos sobre o cadastro.
        </p>
      </div>

      <div className="space-y-5">
        <div className="min-w-0 max-w-md space-y-2">
          <Label htmlFor="cnpj">CNPJ</Label>
          <p id="cnpj-hint" className={hintClass}>
            Buscamos na Receita e na SUSEP os dados da empresa para você conferir.
          </p>
          <Input
            id="cnpj"
            name="cnpj"
            inputMode="numeric"
            autoComplete="off"
            spellCheck={false}
            placeholder="00.000.000/0000-00"
            required
            value={cnpj}
            onChange={(e) => aoDigitarCnpj(e.target.value)}
            aria-invalid={errors.cnpj ? true : undefined}
            aria-describedby={describedBy("cnpj-hint", errors.cnpj && "cnpj-erro")}
            className="tabular-nums tracking-[0.02em]"
          />
          <FieldError name="cnpj" />
        </div>

        <Turnstile ref={captchaCnpj} action="cnpj" onToken={aoTokenCnpj} />

        <div className="flex flex-wrap items-center gap-3">
          <Button
            type="button"
            variant="outline"
            onClick={aoBuscarCnpj}
            disabled={buscando}
            className="border-dourado/60 bg-fundo text-tinta hover:border-acao hover:bg-superficie-2 hover:text-tinta"
          >
            {buscando ? (
              <>
                <Loader2
                  aria-hidden="true"
                  className={cn("size-4 text-dourado", !reduzido && "animate-spin")}
                />
                Buscando…
              </>
            ) : (
              <>
                <Search aria-hidden="true" className="size-4 text-dourado" />
                Buscar dados do CNPJ
              </>
            )}
          </Button>
        </div>

        {/* Feedback e card mágico da corretora */}
        <div aria-live="polite" className="space-y-3">
          {buscando && <CardBuscandoCnpj reduzido={reduzido} />}
          {erroConsulta && <Aviso tom="erro">{erroConsulta}</Aviso>}
          {receitaAusente && (
            <Aviso tom="erro">Este CNPJ não foi encontrado na Receita. Confira o número.</Aviso>
          )}
          {bloqueioSusep && <Aviso tom="erro">{bloqueioSusep}</Aviso>}
          {receitaOk && resultadoObj?.situacao_cadastral && resultadoObj.situacao_cadastral !== "ATIVA" && (
            <Aviso tom="erro">
              A Receita informa este CNPJ como {resultadoObj.situacao_cadastral}. Confira se o número está certo
              antes de seguir.
            </Aviso>
          )}
          {resultadoObj && !receitaAusente && (
            <CardResultadoCnpj
              consulta={resultadoObj}
              enderecoReceita={enderecoReceita}
              receitaOk={receitaOk}
              receitaCompleta={receitaCompleta}
              reduzido={reduzido}
            />
          )}
        </div>
      </div>

      <fieldset className="min-w-0 space-y-4 border-t border-linha pt-7">
        <legend className="text-[0.9375rem] font-semibold text-tinta">Contato</legend>
        <p className={hintClass}>Informe o telefone, o WhatsApp ou os dois.</p>
        <div className="grid gap-5 sm:grid-cols-2">
          {CONTATO_CAMPOS.map((c) => (
            <TextField
              key={c.name}
              {...c}
              value={camposTexto[c.name]}
              onChange={(e) => aoMudarTexto(c.name, e.target.value)}
              required={c.name === "contato_nome" || c.name === "email"}
            />
          ))}
        </div>
      </fieldset>

      {avisoRascunho ?? (
        <div className="flex flex-wrap items-center justify-end gap-3 border-t border-linha pt-6">
          <Button
            type="button"
            size="lg"
            onClick={aoAvancar}
            disabled={Boolean(bloqueioSusep)}
            className="w-full sm:w-auto"
          >
            Continuar
            <ArrowRight aria-hidden="true" className="size-5" />
          </Button>
        </div>
      )}
    </section>
  );
}

function CardBuscandoCnpj({ reduzido }: { reduzido: boolean }) {
  return (
    <div
      role="status"
      data-cnpj-buscando="true"
      className="rounded-xs border border-dourado/45 bg-fundo p-5 space-y-4"
    >
      <div className="flex items-center justify-between gap-3">
        <p className="text-sm font-semibold text-tinta">Consultando Receita Federal e SUSEP…</p>
        <span className="text-xs font-medium text-dourado">Em andamento</span>
      </div>
      <div className="flex flex-wrap gap-2">
        {["Receita Federal", "SUSEP", "Endereço"].map((fonte) => (
          <span
            key={fonte}
            className="inline-flex items-center gap-1.5 rounded-xs border border-linha bg-superficie px-2.5 py-1 text-xs font-medium text-tinta-2"
          >
            <Loader2
              aria-hidden="true"
              className={cn("size-3.5 text-dourado", !reduzido && "animate-spin")}
            />
            {fonte}
          </span>
        ))}
      </div>
      <div className="space-y-2.5 pt-1" aria-hidden="true">
        <div
          className={cn(
            "h-4 w-3/4 rounded-xs bg-superficie-2",
            !reduzido && "animate-pulse",
          )}
        />
        <div
          className={cn(
            "h-3.5 w-1/2 rounded-xs bg-superficie-2",
            !reduzido && "animate-pulse",
          )}
        />
      </div>
    </div>
  );
}

function CardResultadoCnpj({
  consulta,
  enderecoReceita,
  receitaOk,
  receitaCompleta,
  reduzido,
}: {
  consulta: CnpjSaida;
  enderecoReceita: EnderecoNormalizado | null;
  receitaOk: boolean;
  receitaCompleta: boolean;
  reduzido: boolean;
}) {
  const linhaPrincipal = enderecoReceita ? linhaPrincipalEndereco(enderecoReceita) : "";
  const linhaSecundaria = enderecoReceita ? linhaSecundariaEndereco(enderecoReceita) : "";

  return (
    <div
      role="status"
      data-cnpj-card="pronto"
      className="relative overflow-hidden rounded-xs border border-linha bg-fundo p-5"
    >
      <BorderBeam ativo={receitaOk} duracao={7} />
      <div className="relative z-10 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap gap-2">
            {[
              { nome: "Receita Federal", ok: receitaOk },
              { nome: "SUSEP", ok: consulta.susep === "ok" },
              { nome: "Endereço", ok: Boolean(enderecoReceita) },
            ].map((fonte) => (
              <span
                key={fonte.nome}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-xs border px-2.5 py-1 text-xs font-medium",
                  fonte.ok
                    ? "border-dourado/45 bg-superficie text-tinta"
                    : "border-linha bg-superficie/60 text-tinta-suave",
                )}
              >
                <Check
                  aria-hidden="true"
                  className={cn("size-3.5", fonte.ok ? "text-dourado" : "opacity-35")}
                />
                {fonte.nome}
              </span>
            ))}
          </div>
          {receitaOk && (
            <span className="inline-flex items-center gap-1 rounded-xs bg-acao px-2 py-0.5 text-xs font-semibold text-acao-tinta">
              <ShieldCheck aria-hidden="true" className="size-3.5" />
              Dados preenchidos
            </span>
          )}
        </div>

        {/* Bloco 1: Razão social */}
        <div
          className={cn(
            "flex items-start gap-2.5 border-t border-linha pt-4",
            !reduzido && "transition-opacity duration-200 ease-out",
          )}
        >
          <Building2 aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-dourado" />
          <div className="min-w-0">
            <p className="text-xs text-tinta-suave">Razão social</p>
            {receitaOk && consulta.razao_social ? (
              <p className="mt-0.5 text-[0.9375rem] font-semibold text-tinta">
                {consulta.razao_social}
              </p>
            ) : (
              <p className="mt-0.5 text-sm text-tinta-2">
                Não conseguimos buscar os dados da Receita agora. Preencha à mão na etapa de dados.
              </p>
            )}
          </div>
        </div>

        {/* Bloco 2: SUSEP e Endereço */}
        <div className="grid gap-4 border-t border-linha pt-4 sm:grid-cols-12">
          <div className="flex items-start gap-2.5 sm:col-span-5">
            <FileCheck2 aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-dourado" />
            <div className="min-w-0">
              <p className="text-xs text-tinta-suave">Registro SUSEP</p>
              {consulta.susep === "ok" && (
                <p className="mt-0.5 text-sm font-semibold tabular-nums text-tinta">
                  {consulta.susep_codigo || "SUSEP encontrada"}
                  {consulta.susep_situacao ? (
                    <span className="block text-xs font-normal text-tinta-2">
                      Situação: {consulta.susep_situacao}
                    </span>
                  ) : null}
                </p>
              )}
              {consulta.susep === "ausente" && (
                <p className="mt-0.5 text-sm text-tinta-2">
                  <strong>Sem SUSEP:</strong> não encontramos registro para este CNPJ.
                </p>
              )}
              {consulta.susep === "falha" && (
                <p className="mt-0.5 text-sm text-tinta-2">
                  A consulta à SUSEP não respondeu. Informe o número à mão, se tiver: a equipe confere depois.
                </p>
              )}
            </div>
          </div>

          <div className="flex items-start gap-2.5 sm:col-span-7">
            <MapPin aria-hidden="true" className="mt-0.5 size-4 shrink-0 text-dourado" />
            <div className="min-w-0">
              <p className="text-xs text-tinta-suave">Endereço</p>
              {enderecoReceita ? (
                <>
                  {linhaPrincipal && (
                    <p className="mt-0.5 text-sm font-medium text-tinta">{linhaPrincipal}</p>
                  )}
                  {linhaSecundaria && (
                    <p className="text-xs text-tinta-2">{linhaSecundaria}</p>
                  )}
                  {!receitaCompleta && (
                    <p className="mt-1 text-xs text-dourado">
                      Endereço parcial — completamos pelo CEP na etapa de dados.
                    </p>
                  )}
                </>
              ) : (
                <p className="mt-0.5 text-sm text-tinta-2">
                  Sem endereço na Receita. Vamos preencher pelo CEP na etapa de dados.
                </p>
              )}
            </div>
          </div>
        </div>

        {receitaOk && <ResumoReceita consulta={consulta} />}
      </div>
    </div>
  );
}

const dataBr = (iso: string | null | undefined) => (iso ? iso.split("-").reverse().join("/") : "");
function resumoSocios(socios: { qualificacao: string | null }[]) {
  if (!socios.length) return "";
  const qualificacoes = [...new Set(socios.map((s) => s.qualificacao).filter(Boolean))].join(", ");
  const total = `${socios.length} ${socios.length === 1 ? "sócio" : "sócios"}`;
  return qualificacoes ? `${total}: ${qualificacoes}` : total;
}

const simNao = (v: boolean | null | undefined) => (v == null ? "" : v ? "Sim" : "Não");

/** Dados da Receita só para conferência (não vão ao pedido). */
function ResumoReceita({ consulta: c }: { consulta: CnpjSaida }) {
  const situacao = c.situacao_cadastral
    ? `${c.situacao_cadastral}${c.data_situacao_cadastral ? ` desde ${dataBr(c.data_situacao_cadastral)}` : ""}`
    : "";
  const itens: [string, string][] = [
    ["Nome fantasia", c.nome_fantasia ?? ""],
    ["Situação cadastral", situacao],
    ["Abertura", dataBr(c.data_abertura)],
    ["Porte", c.porte ?? ""],
    ["Natureza jurídica", c.natureza_juridica ?? ""],
    [
      "Capital social",
      c.capital_social == null
        ? ""
        : c.capital_social.toLocaleString("pt-BR", { style: "currency", currency: "BRL" }),
    ],
    ["Atividade principal", c.cnae_principal ? `${c.cnae_principal.codigo} ${c.cnae_principal.descricao ?? ""}`.trim() : ""],
    ["Atividades secundárias", (c.cnaes_secundarios ?? []).map((a) => a.codigo).join(", ")],
    ["Optante pelo Simples", simNao(c.simples)],
    ["MEI", simNao(c.mei)],
    ["Sócios", resumoSocios(c.socios ?? [])],
  ];
  const visiveis = itens.filter(([, valor]) => valor);
  if (!visiveis.length) return null;
  return (
    <dl data-cnpj-resumo="true" className="grid gap-x-6 gap-y-3 border-t border-linha pt-4 sm:grid-cols-2">
      {visiveis.map(([rotulo, valor]) => (
        <div key={rotulo} className="min-w-0">
          <dt className="text-xs text-tinta-suave">{rotulo}</dt>
          <dd className="mt-0.5 break-words text-sm text-tinta">{valor}</dd>
        </div>
      ))}
    </dl>
  );
}
