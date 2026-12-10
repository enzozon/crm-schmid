import type { MetadataRoute } from "next";
import { site } from "@/data/site";

export const dynamic = "force-static";

// /cadastro fica fora: é noindex.
const routes = ["", "/assessoria-de-seguros-vitoria-es", "/corretores", "/seguradoras", "/sobre", "/contato", "/privacidade"];

export default function sitemap(): MetadataRoute.Sitemap {
  return routes.map(route => ({ url: `${site.url}${route}`, changeFrequency: "monthly", priority: route === "" ? 1 : 0.7 }));
}
