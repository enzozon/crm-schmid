import type { MetadataRoute } from "next";
import { site } from "@/data/site";

export const dynamic = "force-static";

// /cadastro e /privacidade ficam fora: as duas são noindex.
const routes = ["", "/corretores", "/seguradoras", "/sobre", "/contato"];

export default function sitemap(): MetadataRoute.Sitemap {
  return routes.map(route => ({ url: `${site.url}${route}`, changeFrequency: "monthly", priority: route === "" ? 1 : 0.7 }));
}
