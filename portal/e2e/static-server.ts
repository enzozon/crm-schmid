import { createReadStream, existsSync, statSync } from "node:fs";
import { createServer, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { extname, join, normalize, resolve } from "node:path";

const OUT_DIR = resolve(__dirname, "../out");

const MIME: Record<string, string> = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".ico": "image/x-icon",
  ".jpeg": "image/jpeg",
  ".jpg": "image/jpeg",
  ".js": "application/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".mjs": "application/javascript; charset=utf-8",
  ".png": "image/png",
  ".svg": "image/svg+xml",
  ".txt": "text/plain; charset=utf-8",
  ".webp": "image/webp",
  ".woff": "font/woff",
  ".woff2": "font/woff2",
  ".xml": "application/xml; charset=utf-8",
};

function resolverArquivo(pathname: string): string | null {
  let decoded: string;
  try {
    decoded = decodeURIComponent(pathname);
  } catch {
    return null;
  }
  const rel = normalize(decoded).replace(/^(\.\.(\/|\\|$))+/, "").replace(/^\/+/, "");
  const candidatos: string[] = [];

  if (!rel) {
    candidatos.push(join(OUT_DIR, "index.html"));
  } else {
    const direto = join(OUT_DIR, rel);
    candidatos.push(direto);
    if (!extname(rel)) {
      candidatos.push(`${direto}.html`);
      candidatos.push(join(direto, "index.html"));
    }
  }

  for (const candidato of candidatos) {
    if (!candidato.startsWith(OUT_DIR)) continue;
    if (existsSync(candidato) && statSync(candidato).isFile()) {
      return candidato;
    }
  }
  return null;
}

export type ServidorEstatico = {
  baseURL: string;
  fechar: () => Promise<void>;
};

export async function iniciarServidorEstatico(): Promise<ServidorEstatico> {
  if (!existsSync(join(OUT_DIR, "index.html"))) {
    throw new Error(`Export estático não encontrado em ${OUT_DIR}. Rode "pnpm build" antes.`);
  }

  const server: Server = createServer((req, res) => {
    const url = new URL(req.url || "/", "http://127.0.0.1");
    if (req.method !== "GET" && req.method !== "HEAD") {
      res.writeHead(405, { "Content-Type": "text/plain; charset=utf-8" });
      res.end("Method Not Allowed");
      return;
    }

    const arquivo = resolverArquivo(url.pathname);
    if (!arquivo) {
      const notFound = join(OUT_DIR, "404.html");
      res.writeHead(404, { "Content-Type": "text/html; charset=utf-8" });
      if (req.method === "HEAD") {
        res.end();
        return;
      }
      if (existsSync(notFound)) {
        createReadStream(notFound).pipe(res);
      } else {
        res.end("Not Found");
      }
      return;
    }

    const contentType = MIME[extname(arquivo).toLowerCase()] || "application/octet-stream";
    res.writeHead(200, { "Content-Type": contentType, "Cache-Control": "no-store" });
    if (req.method === "HEAD") {
      res.end();
      return;
    }
    createReadStream(arquivo).pipe(res);
  });

  await new Promise<void>((resolveListen, rejectListen) => {
    server.once("error", rejectListen);
    server.listen(0, "127.0.0.1", () => {
      server.off("error", rejectListen);
      resolveListen();
    });
  });

  const { port } = server.address() as AddressInfo;
  return {
    baseURL: `http://127.0.0.1:${port}`,
    fechar: () =>
      new Promise<void>((resolveClose) => {
        server.closeAllConnections?.();
        server.close(() => resolveClose());
      }),
  };
}
