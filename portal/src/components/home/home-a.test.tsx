import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { renderToStaticMarkup } from "react-dom/server";
import { cnpjValido } from "../../lib/cadastro";
import { site } from "../../data/site";
import { seguradorasHome } from "../../data/seguradoras-ramos";

vi.mock("next/link", () => ({
  default: ({ href, children, ...props }: { href: string; children: ReactNode }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

vi.mock("@radix-ui/react-dialog", () => ({
  Root: ({ open, children }: { open?: boolean; children: ReactNode }) => (open ? <div data-dialog-root>{children}</div> : null),
  Portal: ({ children }: { children: ReactNode }) => <>{children}</>,
  Overlay: () => <div data-dialog-overlay />,
  Content: ({ children }: { children: ReactNode }) => <div role="dialog">{children}</div>,
  Title: ({ children }: { children: ReactNode }) => <h2>{children}</h2>,
  Description: ({ children, id }: { children: ReactNode; id?: string }) => <p id={id}>{children}</p>,
  Close: ({ children }: { children: ReactNode }) => <>{children}</>,
}));

vi.mock("@/lib/utils", async () => import("../../lib/utils"));
vi.mock("@/data/site", async () => import("../../data/site"));
vi.mock("@/data/seguradoras-ramos", async () => import("../../data/seguradoras-ramos"));
vi.mock("@/components/ui/button", async () => import("../ui/button"));
vi.mock("@/components/fx/usar-movimento", async () => import("../fx/usar-movimento"));
vi.mock("@/components/fx/border-beam", async () => import("../fx/border-beam"));

const { AberturaRede } = await import("./abertura-rede");
const { DEMO_CORRETORA, DemoCadastro } = await import("./demo-cadastro");
const { PainelSeguradora } = await import("./painel-seguradora");
const { NOS_SEGURADORAS, PONTOS_CORRETORAS } = await import("./constelacao-dados");

describe("Home Parte A (renderização estática e contratos)", () => {
  it("usa CNPJ fictício válido diferente do CNPJ real da Schmid e exibe o selo Ilustrativo", () => {
    expect(cnpjValido(DEMO_CORRETORA.cnpj)).toBe(true);
    expect(DEMO_CORRETORA.cnpj).not.toBe(site.cnpj);

    const html = renderToStaticMarkup(<DemoCadastro />);
    expect(html).toContain(DEMO_CORRETORA.cnpj);
    expect(html).toContain("Ilustrativo");
    expect(html).toContain('href="/cadastro"');
  });

  it("renderiza abertura com h1 real, CTA do PR #150, 14 logos clicáveis e versão estática no SSR", () => {
    expect(PONTOS_CORRETORAS.length).toBe(650);
    expect(NOS_SEGURADORAS.length).toBe(14);

    const html = renderToStaticMarkup(<AberturaRede />);
    expect(html).toContain("<h1");
    expect(html).toContain(site.headline);
    expect(html).toContain("Cadastre sua corretora nas seguradoras parceiras");
    expect(html).toContain('data-rede-viva="estatica"');
    expect(html).toContain("secao-escura");
    expect(html).toContain("/monograma-96.webp");
    expect(html).toContain("Corretora");

    for (const seg of seguradorasHome) {
      expect(html).toContain(`data-seguradora-chip="${seg.id}"`);
      expect(html).toContain(seg.logo);
    }
    expect(html).toContain("Lucas Lyrio");
    expect(html).toContain("Hevelyn Valério");
    expect(html).toContain("Elder Cavassani");
  });

  it("PainelSeguradora oculta ramos quando validado: false e exibe quando validado: true", () => {
    const bradesco = seguradorasHome.find((s) => s.id === "bradesco")!;

    const htmlPadrao = renderToStaticMarkup(
      <PainelSeguradora seguradora={bradesco} aoFechar={() => {}} />,
    );
    expect(htmlPadrao).toContain("Lucas Lyrio");
    expect(htmlPadrao).toContain("https://wa.me/5527995117780?text=");
    expect(htmlPadrao).not.toContain('data-painel-ramos="visivel"');
    expect(htmlPadrao).not.toContain("Ramos fortes");

    const htmlValidado = renderToStaticMarkup(
      <PainelSeguradora
        seguradora={bradesco}
        aoFechar={() => {}}
        infoRamosOverride={{
          ramos: ["Automóvel", "Residencial"],
          paraCotar: ["CPF e placa do veículo"],
          validado: true,
        }}
      />,
    );
    expect(htmlValidado).toContain('data-painel-ramos="visivel"');
    expect(htmlValidado).toContain("Ramos fortes");
    expect(htmlValidado).toContain("Automóvel");
    expect(htmlValidado).toContain("O que separar para cotar");
    expect(htmlValidado).toContain("CPF e placa do veículo");
  });
});
