"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { Marquee, type MarqueeItem } from "@/components/fx/marquee";
import { seguradorasHome, type SeguradoraResumo } from "@/data/seguradoras-ramos";
import { PainelSeguradora } from "./painel-seguradora";

export function FaixaSeguradoras() {
  const [selecionadaId, setSelecionadaId] = useState<string | null>(null);
  const gatilhoRef = useRef<HTMLElement | null>(null);

  const itens: readonly MarqueeItem[] = useMemo(
    () =>
      seguradorasHome.map((seg) => ({
        id: seg.id,
        nome: seg.nome,
        conteudo: (
          <span className="flex items-center gap-3.5">
            <span className="inline-flex h-9 w-24 items-center justify-center rounded-xs bg-white px-2.5 py-1.5">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img
                src={seg.logo}
                alt=""
                aria-hidden="true"
                width={88}
                height={26}
                loading="lazy"
                className="max-h-6 w-auto object-contain"
              />
            </span>
            <span className="whitespace-nowrap text-sm font-medium text-tinta">
              {seg.nomeCurto}
            </span>
          </span>
        ),
      })),
    [],
  );

  const seguradoraAtiva: SeguradoraResumo | null = useMemo(
    () => seguradorasHome.find((seg) => seg.id === selecionadaId) ?? null,
    [selecionadaId],
  );

  const abrirPainel = useCallback((id: string) => {
    if (typeof document !== "undefined" && document.activeElement instanceof HTMLElement) {
      gatilhoRef.current = document.activeElement;
    }
    setSelecionadaId(id);
  }, []);

  const fecharPainel = useCallback(() => {
    setSelecionadaId(null);
  }, []);

  return (
    <section
      aria-labelledby="parceiras"
      className="secao-escura border-b border-linha py-16 md:py-24"
    >
      <div className="wrap">
        <div className="flex flex-col gap-5 lg:flex-row lg:items-end lg:justify-between">
          <div className="max-w-2xl">
            <h2 id="parceiras" className="t-h2 text-tinta">
              {seguradorasHome.length} seguradoras parceiras
            </h2>
            <p className="t-body mt-3 max-w-[54ch]">
              Clique em uma seguradora para falar direto com o especialista da Schmid que cuida
              daquela carteira.
            </p>
          </div>
          <Link href="/seguradoras" className="link inline-flex min-h-11 shrink-0 items-center">
            Ver o diretório de seguradoras
          </Link>
        </div>

        <div className="mt-10">
          <Marquee
            itens={itens}
            velocidade={36}
            pausarNoHover
            rotulo="Seguradoras parceiras da Schmid"
            onSelecionar={abrirPainel}
            itemClassName="min-h-16 px-4 py-3"
          />
        </div>

        <p className="mt-4 text-xs text-tinta-suave">
          Passe o cursor ou navegue com Tab para pausar a faixa. Pressione Enter para abrir o
          contato do especialista.
        </p>
      </div>

      <PainelSeguradora
        seguradora={seguradoraAtiva}
        aoFechar={fecharPainel}
        gatilhoRef={gatilhoRef}
      />
    </section>
  );
}
