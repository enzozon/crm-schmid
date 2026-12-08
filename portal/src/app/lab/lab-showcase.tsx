"use client";

import { useState } from "react";
import { Building2, Clock3, ShieldCheck, Sparkles, TrendingUp } from "lucide-react";
import { Bento } from "@/components/fx/bento";
import { BorderBeam } from "@/components/fx/border-beam";
import { Contador } from "@/components/fx/contador";
import { Marquee, type MarqueeItem } from "@/components/fx/marquee";
import { Revelar } from "@/components/fx/revelar";
import { SpotlightCard } from "@/components/fx/spotlight-card";
import { usarMovimento } from "@/components/fx/usar-movimento";
import { featuredPartners } from "@/data/partners";

const itensSeguradoras: MarqueeItem[] = featuredPartners.map((parceira) => ({
  id: parceira.name.toLowerCase().replace(/\s+/g, "-"),
  nome: parceira.name,
  conteudo: (
    <span className="flex items-center gap-3">
      <span className="inline-flex h-8 w-24 items-center justify-center rounded-xs bg-white/95 px-2.5 py-1">
        {/* eslint-disable-next-line @next/next/no-img-element */}
        <img
          src={parceira.logo}
          alt=""
          aria-hidden="true"
          width={88}
          height={24}
          loading="lazy"
          className="max-h-5 w-auto object-contain"
        />
      </span>
      <span className="whitespace-nowrap text-xs font-semibold tracking-[0.01em] text-tinta-2">
        {parceira.name}
      </span>
    </span>
  ),
}));

export function LabShowcase() {
  const { reduzido, ponteiroFino } = usarMovimento();
  const [selecionada, setSelecionada] = useState<string | null>(null);
  const [beamAtivo, setBeamAtivo] = useState(true);

  const parceiraAtiva = itensSeguradoras.find((i) => i.id === selecionada);

  return (
    <div className="bg-fundo text-tinta">
      {/* Cabeçalho e estado de movimento */}
      <section className="secao-escura relative overflow-hidden border-b border-linha py-14 md:py-20">
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-x-0 -top-24 mx-auto h-64 max-w-3xl rounded-full bg-[radial-gradient(ellipse_at_center,var(--dourado-brilho)_0%,transparent_70%)]"
        />
        <div className="wrap relative space-y-6">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="inline-flex items-center rounded-xs border border-dourado/40 bg-dourado/10 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-[0.12em] text-dourado">
              Prévia interna · noindex
            </span>
            <span className="inline-flex items-center rounded-xs border border-linha bg-superficie px-2.5 py-1 text-xs text-tinta-2">
              src/components/fx/
            </span>
          </div>

          <div className="max-w-3xl space-y-3">
            <h1 className="t-h1 text-tinta">Componentes de efeito</h1>
            <p className="t-lead">
              Vitrine de verificação visual e de acessibilidade dos primitivos de movimento do redesign:
              marquee pausável, spotlight em ponteiro fino, border beam dourado, grade bento, contador e
              revelação ao rolar.
            </p>
          </div>

          <dl className="grid max-w-2xl grid-cols-1 gap-3 pt-2 sm:grid-cols-2">
            <div className="flex items-center justify-between rounded-xs border border-linha bg-superficie/90 px-4 py-3">
              <dt className="text-xs uppercase tracking-[0.08em] text-tinta-suave">Movimento reduzido</dt>
              <dd
                data-estado-reduzido={reduzido ? "sim" : "nao"}
                className="text-xs font-semibold text-tinta"
              >
                {reduzido ? "Ativo (sem animação)" : "Desligado"}
              </dd>
            </div>
            <div className="flex items-center justify-between rounded-xs border border-linha bg-superficie/90 px-4 py-3">
              <dt className="text-xs uppercase tracking-[0.08em] text-tinta-suave">Ponteiro fino</dt>
              <dd
                data-estado-ponteiro={ponteiroFino ? "sim" : "nao"}
                className="text-xs font-semibold text-tinta"
              >
                {ponteiroFino ? "Desktop (efeitos ativos)" : "Toque / compacto (versão leve)"}
              </dd>
            </div>
          </dl>
        </div>
      </section>

      {/* 1. Marquee */}
      <section aria-labelledby="lab-marquee-titulo" className="secao-escura border-b border-linha py-14">
        <div className="wrap mb-6 flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-dourado">01 · Marquee</p>
            <h2 id="lab-marquee-titulo" className="t-h2 mt-1 text-tinta">
              Faixa das 14 seguradoras
            </h2>
          </div>
          <p className="text-sm text-tinta-2" aria-live="polite">
            {parceiraAtiva
              ? `Selecionada: ${parceiraAtiva.nome}`
              : "Pausa no hover e no foco. Clique ou pressione Enter em uma seguradora."}
          </p>
        </div>

        <div className="wrap">
          <Marquee
            itens={itensSeguradoras}
            velocidade={38}
            pausarNoHover
            rotulo="Seguradoras parceiras em demonstração"
            onSelecionar={setSelecionada}
          />
        </div>
      </section>

      {/* 2. SpotlightCard e BorderBeam */}
      <section aria-labelledby="lab-cartoes-titulo" className="border-b border-linha py-14 md:py-16">
        <div className="wrap space-y-8">
          <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
            <div>
              <p className="text-xs font-semibold uppercase tracking-[0.12em] text-dourado">
                02 · SpotlightCard &amp; BorderBeam
              </p>
              <h2 id="lab-cartoes-titulo" className="t-h2 mt-1 text-tinta">
                Superfícies reativas e borda iluminada
              </h2>
            </div>
            <button
              type="button"
              onClick={() => setBeamAtivo((v) => !v)}
              aria-pressed={beamAtivo}
              className="inline-flex min-h-11 shrink-0 cursor-pointer items-center justify-center rounded-xs border border-linha bg-superficie px-4 text-sm font-semibold text-tinta transition-[transform,border-color,background-color] duration-150 ease-out hover:border-dourado active:scale-[0.97]"
            >
              {beamAtivo ? "Desligar BorderBeam" : "Ativar BorderBeam"}
            </button>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <SpotlightCard className="p-6">
              <div className="space-y-3">
                <span className="inline-flex rounded-xs border border-linha bg-superficie-2 px-2 py-0.5 text-[11px] font-medium uppercase tracking-[0.08em] text-tinta-suave">
                  SpotlightCard
                </span>
                <h3 className="t-h3 text-tinta">Luz que acompanha o cursor</h3>
                <p className="text-sm leading-relaxed text-tinta-2">
                  Halo dourado interpolado por mola no compositor. Só ativa em aparelhos com
                  <code className="mx-1 text-xs text-dourado">pointer: fine</code>.
                </p>
              </div>
            </SpotlightCard>

            <div className="relative overflow-hidden rounded-xs border border-linha bg-superficie p-6">
              <BorderBeam ativo={beamAtivo} duracao={5} />
              <div className="relative z-10 space-y-3">
                <span className="inline-flex rounded-xs border border-dourado/40 bg-dourado/10 px-2 py-0.5 text-[11px] font-medium uppercase tracking-[0.08em] text-dourado">
                  BorderBeam {beamAtivo ? "ativo" : "desligado"}
                </span>
                <h3 className="t-h3 text-tinta">Estado de seleção</h3>
                <p className="text-sm leading-relaxed text-tinta-2">
                  Usado nos cards de seguradoras selecionadas na etapa 2. Em movimento reduzido, vira
                  borda dourada estática.
                </p>
              </div>
            </div>

            <SpotlightCard className="p-6">
              <BorderBeam ativo={beamAtivo} duracao={7} atraso={1.5} />
              <div className="space-y-3">
                <span className="inline-flex rounded-xs border border-linha bg-superficie-2 px-2 py-0.5 text-[11px] font-medium uppercase tracking-[0.08em] text-tinta-suave">
                  Combinado
                </span>
                <h3 className="t-h3 text-tinta">Spotlight + BorderBeam</h3>
                <p className="text-sm leading-relaxed text-tinta-2">
                  Destaque sutil para blocos prioritários sem poluição visual e mantendo contraste AA nos
                  dois modos.
                </p>
              </div>
            </SpotlightCard>
          </div>
        </div>
      </section>

      {/* 3. Bento */}
      <section aria-labelledby="lab-bento-titulo" className="border-b border-linha py-14 md:py-16">
        <div className="wrap space-y-8">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-dourado">
              03 · Bento &amp; Bento.Item
            </p>
            <h2 id="lab-bento-titulo" className="t-h2 mt-1 text-tinta">
              Grade editorial responsiva
            </h2>
          </div>

          <Bento>
            <Bento.Item
              colunas={3}
              destaque
              icone={<Building2 aria-hidden="true" className="size-5" />}
              selo="Ilustrativo"
              titulo="14 seguradoras em um único cadastro"
              descricao="A corretora envia a documentação uma vez e escolhe em quais companhias quer abrir código."
            >
              <div className="flex flex-wrap gap-2 pt-1">
                {["Bradesco", "Zurich", "Mapfre", "AXA", "Sompo", "+9"].map((nome) => (
                  <span
                    key={nome}
                    className="rounded-xs border border-linha bg-fundo/80 px-2.5 py-1 text-xs font-medium text-tinta-2"
                  >
                    {nome}
                  </span>
                ))}
              </div>
            </Bento.Item>

            <Bento.Item
              colunas={3}
              icone={<Sparkles aria-hidden="true" className="size-5" />}
              selo="Ilustrativo"
              titulo="Ajuda prática para cotar e negociar"
              descricao="Especialistas nomeados acompanham cotações complexas, condições comerciais e liberações."
            >
              <div className="rounded-xs border border-linha bg-fundo/80 p-3 text-xs text-tinta-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold text-tinta">Cotação frota · 18 veículos</span>
                  <span className="font-semibold text-dourado">Em análise</span>
                </div>
              </div>
            </Bento.Item>

            <Bento.Item
              colunas={2}
              icone={<ShieldCheck aria-hidden="true" className="size-5" />}
              titulo="Riscos especiais"
              descricao="Análise dedicada para grandes riscos, garantia, engenharia e transporte."
            />

            <Bento.Item
              colunas={2}
              icone={<TrendingUp aria-hidden="true" className="size-5" />}
              titulo="Sem custo e sem produção mínima"
              descricao="A assessoria é remunerada pelas seguradoras parceiras, sem taxa para a corretora."
            />

            <Bento.Item
              colunas={2}
              icone={<Clock3 aria-hidden="true" className="size-5" />}
              titulo="Retorno em 1 dia útil"
              descricao="Contato direto por WhatsApp com quem realmente resolve o cadastro e o comercial."
            />
          </Bento>
        </div>
      </section>

      {/* 4. Contador */}
      <section aria-labelledby="lab-contador-titulo" className="secao-escura border-b border-linha py-14 md:py-16">
        <div className="wrap space-y-8">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-dourado">04 · Contador</p>
            <h2 id="lab-contador-titulo" className="t-h2 mt-1 text-tinta">
              Números com tabular-nums
            </h2>
          </div>

          <dl className="grid grid-cols-1 gap-4 sm:grid-cols-3">
            <div className="rounded-xs border border-linha bg-superficie p-6">
              <dd className="t-display text-acao">
                <Contador ate={650} sufixo="+" />
              </dd>
              <dt className="mt-2 text-sm text-tinta-2">corretoras atendidas no Brasil</dt>
            </div>
            <div className="rounded-xs border border-linha bg-superficie p-6">
              <dd className="t-display text-tinta">
                <Contador ate={14} />
              </dd>
              <dt className="mt-2 text-sm text-tinta-2">seguradoras parceiras disponíveis</dt>
            </div>
            <div className="rounded-xs border border-linha bg-superficie p-6">
              <dd className="t-display text-tinta">
                <Contador ate={1} sufixo=" dia útil" />
              </dd>
              <dt className="mt-2 text-sm text-tinta-2">tempo de retorno da equipe</dt>
            </div>
          </dl>
        </div>
      </section>

      {/* 5. Revelar */}
      <section aria-labelledby="lab-revelar-titulo" className="py-14 md:py-16">
        <div className="wrap space-y-8">
          <div>
            <p className="text-xs font-semibold uppercase tracking-[0.12em] text-dourado">05 · Revelar</p>
            <h2 id="lab-revelar-titulo" className="t-h2 mt-1 text-tinta">
              Revelação suave ao rolar (Motion whileInView)
            </h2>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            {[
              {
                etapa: "Atraso 0 ms",
                titulo: "Entrada imediata",
                texto: "Curva ease-out forte (0.23, 1, 0.32, 1) com deslocamento discreto de 16 px.",
                atraso: 0,
              },
              {
                etapa: "Atraso 60 ms",
                titulo: "Cadência em cascata",
                texto: "Stagger curto para ritmo editorial sem atrasar a leitura nem bloquear cliques.",
                atraso: 0.06,
              },
              {
                etapa: "Atraso 120 ms",
                titulo: "Movimento reduzido",
                texto: "Com prefers-reduced-motion ativo, todos os blocos já nascem com opacidade 1.",
                atraso: 0.12,
              },
            ].map((item) => (
              <Revelar key={item.etapa} atraso={item.atraso}>
                <article className="h-full rounded-xs border border-linha bg-superficie p-6">
                  <p className="text-xs font-semibold uppercase tracking-[0.1em] text-dourado">{item.etapa}</p>
                  <h3 className="t-h3 mt-2 text-tinta">{item.titulo}</h3>
                  <p className="mt-2 text-sm leading-relaxed text-tinta-2">{item.texto}</p>
                </article>
              </Revelar>
            ))}
          </div>
        </div>
      </section>
    </div>
  );
}
