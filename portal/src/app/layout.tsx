import type { Metadata, Viewport } from "next";
import { Bricolage_Grotesque, Fraunces, Public_Sans } from "next/font/google";
import { Header } from "@/components/layout/header";
import { Footer } from "@/components/layout/footer";
import { site } from "@/data/site";
import { SCRIPT_TEMA_INICIAL } from "@/lib/tema";
import "./globals.css";

// Duas candidatas display para comparação na prévia (?fonte=a | ?fonte=b).
// A: Bricolage Grotesque (padrão) — neo-grotesca autoral, tecnológica e humana.
// B: Fraunces — serifa ótica institucional de autoridade editorial.
const displayA = Bricolage_Grotesque({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-display-a",
});
const displayB = Fraunces({
  subsets: ["latin"],
  display: "swap",
  preload: false,
  variable: "--font-display-b",
});
const publicSans = Public_Sans({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-public-sans",
});

export const metadata: Metadata = {
  metadataBase: new URL(site.url),
  title: { default: `${site.headline} | Schmid`, template: "%s | Schmid" },
  description: site.description,
  applicationName: site.name,
  icons: { icon: { url: site.logo.src, type: "image/png" } },
  robots: { index: true, follow: true },
  openGraph: {
    type: "website",
    locale: "pt_BR",
    siteName: site.name,
    title: `${site.headline} | Schmid`,
    description: site.description,
    images: [{ url: "/og.jpg", width: 1200, height: 630, alt: "Equipe da Schmid Assessoria de Seguros no escritório em Vitória" }],
  },
  twitter: { card: "summary_large_image" },
};

export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#FAFBFD" },
    { media: "(prefers-color-scheme: dark)", color: "#0A0E17" },
  ],
};

const jsonLd = {
  "@context": "https://schema.org",
  "@type": "InsuranceAgency",
  name: site.name,
  taxID: site.cnpj,
  url: site.url,
  logo: `${site.url}${site.logo.src}`,
  image: `${site.url}/og.jpg`,
  description: site.description,
  email: site.generalEmail,
  address: {
    "@type": "PostalAddress",
    streetAddress: site.streetAddress,
    addressLocality: site.city,
    addressRegion: site.region,
    postalCode: site.postalCode,
    addressCountry: "BR",
  },
  areaServed: { "@type": "Country", name: "Brasil" },
  sameAs: site.sameAs,
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="pt-BR" className={`${displayA.variable} ${displayB.variable} ${publicSans.variable}`} suppressHydrationWarning>
    <head>
      <script dangerouslySetInnerHTML={{ __html: SCRIPT_TEMA_INICIAL }} />
    </head>
    <body>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }} />
      <a href="#conteudo" className="sr-only fixed left-4 top-4 z-[100] rounded-xs bg-acao px-4 py-3 font-semibold text-acao-tinta focus:not-sr-only">Pular para o conteúdo</a>
      <Header />
      <main id="conteudo">{children}</main>
      <Footer />
    </body>
  </html>;
}
