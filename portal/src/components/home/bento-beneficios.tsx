"use client";

import { useState } from "react";
import Link from "next/link";
import {
  ArrowRight,
  BadgeCheck,
  Building2,
  Check,
  Clock,
  Handshake,
  ShieldCheck,
} from "lucide-react";
import { Bento } from "@/components/fx/bento";
import { Revelar } from "@/components/fx/revelar";
import { seguradorasHome } from "@/data/seguradoras-ramos";
import { primaryCta } from "@/data/site";
import { cn } from "@/lib/utils";

const SEGURADORAS_SIMULACAO = seguradorasHome.slice(0, 8);
const SELECAO_INICIAL = new Set(["zurich", "bradesco", "mapfre", "sompo"]);

function SeloIlustrativo() {
  return (
    <span
      data-selo-ilustrativo="true"
      className="inline-flex shrink-0 items-center rounded-xs border border-dourado/45 bg-dourado/10 px-2 py-0.5 text-[11px] font-semibold tracking-[0.04em] text-dourado"
    >
      Ilustrativo
    </span>
  );
}

export function BentoBeneficios() {
  const [selecionadas, setSelecionadas] = useState<ReadonlySet<string>>(SELECAO_INICIAL);

  function alternarSeguradora(id: string) {
    setSelecionadas((anterior) => {
      const proximo = new Set(anterior);
      if (proximo.has(id)) {
        if (proximo.size > 1) proximo.delete(id);
      } else {
        proximo.add(id);
      }
      return proximo;
    });
  }

  return (
    <section
      aria-labelledby="beneficios"
      className="section border-b border-linha bg-fundo text-tinta"
    >
      <div className="wrap">
        <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
          <div className="max-w-2xl">
            <h2 id="beneficios" className="t-h2 text-tinta">
              O que a corretora ganha com a Schmid
            </h2>
            <p className="t-body mt-3 max-w-[54ch]">
              Um único credenciamento abre {seguradorasHome.length} seguradoras parceiras, com
              apoio direto para cotar, negociar e estruturar riscos complexos.
            </p>
          </div>
          <Link
            href={primaryCta.href}
            className="link inline-flex min-h-11 shrink-0 items-center gap-1.5"
          >
            <span>{primaryCta.shortLabel}</span>
            <ArrowRight aria-hidden="true" className="size-4" />
          </Link>
        </div>

        <Bento colunas={6} className="mt-10 lg:mt-12">
          {/* Bloco 1: Acesso às 14 seguradoras (destaque 4 colunas) */}
          <Bento.Item
            colunas={4}
            destaque
            icone={<Building2 aria-hidden="true" className="size-5" />}
            titulo={`Acesso às ${seguradorasHome.length} seguradoras`}
            descricao="Você preenche um único cadastro e escolhe em quais seguradoras quer se credenciar, sem repetir ficha nem envio."
            data-beneficio="seguradoras"
          >
            <div className="rounded-xs border border-linha bg-fundo p-4 sm:p-5">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-linha pb-3">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-semibold text-tinta">
                    Painel de credenciamento · Corretora exemplo
                  </span>
                </div>
                <SeloIlustrativo />
              </div>

              <div className="mt-3.5 grid grid-cols-2 gap-2 sm:grid-cols-4">
                {SEGURADORAS_SIMULACAO.map((seg) => {
                  const marcada = selecionadas.has(seg.id);
                  return (
                    <button
                      key={seg.id}
                      type="button"
                      aria-pressed={marcada}
                      onClick={() => alternarSeguradora(seg.id)}
                      className={cn(
                        "flex min-h-11 cursor-pointer items-center justify-between gap-2 rounded-xs border px-3 py-2 text-left text-xs font-medium transition-[border-color,background-color,color,transform] duration-150 ease-out active:scale-[0.98]",
                        marcada
                          ? "border-dourado bg-dourado/10 text-tinta"
                          : "border-linha bg-superficie/70 text-tinta-2 hover:border-dourado/50 hover:text-tinta",
                      )}
                    >
                      <span className="truncate">{seg.nomeCurto}</span>
                      <span
                        aria-hidden="true"
                        className={cn(
                          "grid size-4 shrink-0 place-items-center rounded-[2px] border transition-colors duration-150",
                          marcada
                            ? "border-acao bg-acao text-acao-tinta"
                            : "border-campo/60 bg-fundo text-transparent",
                        )}
                      >
                        <Check className="size-3 stroke-[2.5]" />
                      </span>
                    </button>
                  );
                })}
              </div>

              <div className="mt-3.5 flex flex-wrap items-center justify-between gap-2 border-t border-linha pt-3 text-xs text-tinta-suave">
                <span>
                  <strong className="font-semibold tabular-nums text-tinta">
                    {selecionadas.size}
                  </strong>{" "}
                  marcadas na simulação · +{seguradorasHome.length - SEGURADORAS_SIMULACAO.length}{" "}
                  disponíveis no formulário
                </span>
                <span className="font-medium text-dourado">Clique para testar</span>
              </div>
            </div>
          </Bento.Item>

          {/* Bloco 2: Ajuda para cotar e negociar (2 colunas) */}
          <Bento.Item
            colunas={2}
            icone={<Handshake aria-hidden="true" className="size-5" />}
            titulo="Ajuda para cotar e negociar"
            descricao="A equipe esclarece regras de produto, apoia a negociação comercial e orienta a aplicação de descontos."
            data-beneficio="negociacao"
          >
            <Revelar atraso={0.04} className="rounded-xs border border-linha bg-fundo p-4">
              <div className="flex items-center justify-between gap-2 border-b border-linha pb-2.5">
                <span className="text-xs font-semibold text-tinta">Cotação assistida</span>
                <SeloIlustrativo />
              </div>
              <div className="mt-3 space-y-2.5 text-xs leading-5">
                <div className="rounded-xs border border-linha bg-superficie px-3 py-2 text-tinta-2">
                  <p className="font-semibold text-tinta">Corretora exemplo</p>
                  <p className="mt-0.5">
                    Renovação de frota leve. Cabe revisão de taxa nessa seguradora?
                  </p>
                </div>
                <div className="rounded-xs border border-dourado/40 bg-dourado/10 px-3 py-2 text-tinta">
                  <p className="font-semibold text-dourado">Especialista da carteira</p>
                  <p className="mt-0.5 text-tinta-2">
                    Sim. Ajustamos a faixa comercial e validamos o desconto com a mesa.
                  </p>
                </div>
              </div>
            </Revelar>
          </Bento.Item>

          {/* Bloco 3: Riscos especiais com análise dedicada (2 colunas) */}
          <Bento.Item
            colunas={2}
            icone={<ShieldCheck aria-hidden="true" className="size-5" />}
            titulo="Riscos especiais com análise dedicada"
            descricao="Operações de grandes riscos e corporate recebem leitura técnica antes da consulta às seguradoras."
            data-beneficio="riscos-especiais"
          >
            <Revelar atraso={0.06} className="rounded-xs border border-linha bg-fundo p-4">
              <div className="flex items-center justify-between gap-2 border-b border-linha pb-2.5">
                <span className="text-xs font-semibold text-tinta">Análise corporate</span>
                <SeloIlustrativo />
              </div>
              <ol className="mt-3 space-y-2.5 text-xs">
                {[
                  { passo: "01", titulo: "Leitura da operação", detalhe: "Atividade, ativos e sinistros" },
                  { passo: "02", titulo: "Desenho de cobertura", detalhe: "Limites e cláusulas técnicas" },
                  { passo: "03", titulo: "Consulta nas parceiras", detalhe: "Retorno comparado para proposta" },
                ].map((etapa) => (
                  <li key={etapa.passo} className="flex items-start gap-2.5">
                    <span className="mt-0.5 font-mono text-[11px] font-bold tabular-nums text-dourado">
                      {etapa.passo}
                    </span>
                    <div className="min-w-0">
                      <p className="font-semibold text-tinta">{etapa.titulo}</p>
                      <p className="text-tinta-suave">{etapa.detalhe}</p>
                    </div>
                  </li>
                ))}
              </ol>
            </Revelar>
          </Bento.Item>

          {/* Bloco 4: Sem custo e sem produção mínima (2 colunas) */}
          <Bento.Item
            colunas={2}
            icone={<BadgeCheck aria-hidden="true" className="size-5" />}
            titulo="Sem custo e sem produção mínima"
            descricao="A parceria não cobra mensalidade, taxa de adesão nem exige volume mínimo para manter o credenciamento."
            data-beneficio="sem-custo"
          >
            <Revelar atraso={0.08} className="rounded-xs border border-linha bg-fundo p-4">
              <p className="border-b border-linha pb-2.5 text-xs font-semibold text-tinta">
                Condições da parceria
              </p>
              <dl className="mt-3 divide-y divide-linha text-xs">
                <div className="flex items-center justify-between gap-3 py-2 first:pt-0">
                  <dt className="text-tinta-suave">Taxa de adesão</dt>
                  <dd className="font-semibold text-tinta">Sem custo</dd>
                </div>
                <div className="flex items-center justify-between gap-3 py-2">
                  <dt className="text-tinta-suave">Produção mínima</dt>
                  <dd className="font-semibold text-tinta">Nenhuma</dd>
                </div>
                <div className="flex items-center justify-between gap-3 py-2 last:pb-0">
                  <dt className="text-tinta-suave">Documentos</dt>
                  <dd className="font-semibold text-dourado">Envio único por CNPJ</dd>
                </div>
              </dl>
            </Revelar>
          </Bento.Item>

          {/* Bloco 5: Retorno em 1 dia útil (2 colunas) */}
          <Bento.Item
            colunas={2}
            icone={<Clock aria-hidden="true" className="size-5" />}
            titulo="Retorno em 1 dia útil"
            descricao="A equipe confere seus PDFs, valida os requisitos de cada seguradora e responde em até 1 dia útil."
            data-beneficio="retorno"
          >
            <Revelar atraso={0.1} className="rounded-xs border border-linha bg-fundo p-4">
              <div className="flex items-center justify-between gap-2 border-b border-linha pb-2.5">
                <span className="text-xs font-semibold text-tinta">Andamento do cadastro</span>
                <SeloIlustrativo />
              </div>
              <ol className="mt-3 space-y-2.5 text-xs">
                <li className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-2 text-tinta-2">
                    <span aria-hidden="true" className="size-1.5 rounded-full bg-dourado" />
                    Cadastro enviado
                  </span>
                  <span className="tabular-nums text-tinta-suave">Dia 0</span>
                </li>
                <li className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-2 text-tinta-2">
                    <span aria-hidden="true" className="size-1.5 rounded-full bg-dourado" />
                    Conferência de PDFs
                  </span>
                  <span className="text-tinta-suave">Equipe Schmid</span>
                </li>
                <li className="flex items-center justify-between gap-2 rounded-xs border border-dourado/40 bg-dourado/10 px-2.5 py-1.5 font-semibold text-tinta">
                  <span>Retorno ao corretor</span>
                  <span className="text-dourado">1 dia útil</span>
                </li>
              </ol>
            </Revelar>
          </Bento.Item>
        </Bento>
      </div>
    </section>
  );
}
