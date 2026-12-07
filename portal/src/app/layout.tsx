import type { Metadata, Viewport } from "next";
import { Archivo, Public_Sans } from "next/font/google";
import { Header } from "@/components/layout/header";
import { Footer } from "@/components/layout/footer";
import { site } from "@/data/site";
import "./globals.css";

const archivo = Archivo({ subsets: ["latin"], display: "swap", axes: ["wdth"], variable: "--font-archivo" });
const publicSans = Public_Sans({ subsets: ["latin"], display: "swap", variable: "--font-public-sans" });

export const metadata: Metadata = {
  metadataBase: new URL(site.url),
  title: { default: "Assessoria de seguros em Vitória (ES) para corretoras | Schmid", template: "%s | Schmid Assessoria de Seguros" },
  description: site.description,
  applicationName: site.name,
  icons: { icon: { url: site.logo.src, type: "image/png" } },
  robots: { index: true, follow: true },
  alternates: { canonical: "/" },
  openGraph: {
    type: "website",
    locale: "pt_BR",
    siteName: site.name,
    url: "/",
    images: [{ url: "/og.jpg", width: 1200, height: 630, alt: "Equipe da Schmid Assessoria de Seguros no escritório em Vitória" }],
  },
  twitter: { card: "summary_large_image" },
};

export const viewport: Viewport = { themeColor: "#1E2430" };

const jsonLd = {
  "@context": "https://schema.org",
  "@type": "InsuranceAgency",
  name: site.name,
  url: site.url,
  logo: `${site.url}${site.logo.src}`,
  image: `${site.url}/og.jpg`,
  description: site.description,
  email: site.generalEmail,
  address: { "@type": "PostalAddress", streetAddress: site.streetAddress, addressLocality: site.city, addressRegion: site.region, addressCountry: "BR" },
  areaServed: [{ "@type": "City", name: "Vitória" }, { "@type": "State", name: "Espírito Santo" }],
  ...(site.sameAs.length ? { sameAs: site.sameAs } : {}),
};

export default function RootLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <html lang="pt-BR" className={`${archivo.variable} ${publicSans.variable}`}>
    <body>
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON.stringify(jsonLd) }} />
      <a href="#conteudo" className="sr-only fixed left-4 top-4 z-[100] rounded-xs bg-brand px-4 py-3 font-semibold text-ink focus:not-sr-only">Pular para o conteúdo</a>
      <Header />
      <main id="conteudo">{children}</main>
      <Footer />
    </body>
  </html>;
}
