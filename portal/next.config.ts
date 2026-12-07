import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  devIndicators: false,
  agentRules: false,
  async redirects() {
    return [
      { source: "/clientes", destination: "/seguradoras", permanent: true },
      {
        source: "/contato",
        has: [{ type: "query", key: "perfil", value: "nova-parceria" }],
        destination: "/seja-parceiro",
        permanent: false,
      },
    ];
  },
};

export default nextConfig;
