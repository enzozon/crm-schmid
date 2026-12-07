import type { Metadata } from "next";
import { Manrope } from "next/font/google";
import { Header } from "@/components/layout/header";
import { Footer } from "@/components/layout/footer";
import { site } from "@/data/site";
import "./globals.css";

const manrope = Manrope({ subsets: ["latin"], display: "swap" });

export const metadata: Metadata = {
  title: { default: "Schmid Assessoria de Seguros | Vitória, ES", template: "%s | Schmid Assessoria de Seguros" },
  description: "Atendimento especializado em seguros e suporte comercial e operacional para corretores parceiros em Vitória, Espírito Santo.",
  icons: { icon: { url: site.logo.src, type: "image/png" } },
  robots: { index: true, follow: true },
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="pt-BR"><body className={manrope.className}><a href="#conteudo" className="sr-only fixed left-4 top-4 z-[100] rounded-sm bg-[#D8AF45] px-4 py-2 text-[#242932] focus:not-sr-only">Pular para o conteúdo</a><Header /><main id="conteudo">{children}</main><Footer /></body></html>;
}
