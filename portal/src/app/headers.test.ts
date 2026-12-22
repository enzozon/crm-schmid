import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

const HEADERS_PATH = resolve(process.cwd(), "public/_headers");

describe("Cabeçalhos de segurança do portal (_headers)", () => {
  it("define nosniff, Referrer-Policy, HSTS, frame-ancestors e CSP compatível com Turnstile e hero-api", () => {
    expect(existsSync(HEADERS_PATH)).toBe(true);
    const raw = readFileSync(HEADERS_PATH, "utf-8");
    const lines = raw.split(/\r?\n/).filter(l => l.trim() && !l.trim().startsWith("#"));
    expect(lines[0]).toBe("/*");

    const headers = new Map<string, string>();
    for (const line of lines.slice(1)) {
      expect(line.startsWith("  ")).toBe(true);
      const idx = line.indexOf(":");
      expect(idx).toBeGreaterThan(0);
      headers.set(line.slice(0, idx).trim().toLowerCase(), line.slice(idx + 1).trim());
    }

    expect(headers.get("x-content-type-options")).toBe("nosniff");
    expect(headers.get("x-frame-options")).toBe("DENY");
    expect(headers.get("referrer-policy")).toBe("strict-origin-when-cross-origin");
    expect(headers.get("strict-transport-security")).toBe("max-age=31536000");
    expect(headers.get("permissions-policy")).toContain("camera=()");

    const csp = headers.get("content-security-policy") ?? "";
    expect(csp).toContain("default-src 'self'");
    expect(csp).toContain("https://challenges.cloudflare.com");
    expect(csp).toContain("https://hero-api.tschmid.com.br");
    expect(csp).toContain("frame-src https://challenges.cloudflare.com");
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).toContain("object-src 'none'");
    expect(csp).toContain("base-uri 'self'");
  });
});
