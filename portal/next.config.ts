import type { NextConfig } from "next";

// HTML estático para o Cloudflare Pages. Redirecionamentos ficam em public/_redirects.
const nextConfig: NextConfig = {
  output: "export",
  trailingSlash: false,
  reactStrictMode: true,
  devIndicators: false,
  agentRules: false,
  // As imagens já saem otimizadas em WebP de public/; o export não tem otimizador.
  images: { unoptimized: true },
};

export default nextConfig;
