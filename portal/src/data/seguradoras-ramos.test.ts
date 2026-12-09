import { describe, expect, it } from "vitest";
import {
  especialistasDe,
  FILTRO_RAMOS_ATIVO,
  linkWhatsappSeguradora,
  ramosPorSeguradora,
  seguradorasHome,
} from "./seguradoras-ramos";

describe("seguradoras-ramos", () => {
  it("mantém FILTRO_RAMOS_ATIVO desligado e todas as 14 seguradoras com validado: false", () => {
    expect(FILTRO_RAMOS_ATIVO).toBe(false);
    expect(seguradorasHome).toHaveLength(14);
    expect(Object.keys(ramosPorSeguradora)).toHaveLength(14);

    for (const seg of seguradorasHome) {
      const info = ramosPorSeguradora[seg.id];
      expect(info).toBeDefined();
      expect(info.validado).toBe(false);
      expect(info.ramos.length).toBeGreaterThan(0);
      expect(info.paraCotar.length).toBeGreaterThan(0);
    }
  });

  it("retorna os especialistas corretos pela tabela da spec (Zurich e EZZE com 2; Swiss Re com Elder; Bradesco com Lucas)", () => {
    expect(especialistasDe("zurich").map((p) => p.name)).toEqual([
      "Hevelyn Valério",
      "Elder Cavassani",
    ]);
    expect(especialistasDe("ezze").map((p) => p.name)).toEqual([
      "Lucas Lyrio",
      "Elder Cavassani",
    ]);
    expect(especialistasDe("swissRe").map((p) => p.name)).toEqual(["Elder Cavassani"]);
    expect(especialistasDe("swiss-re").map((p) => p.name)).toEqual(["Elder Cavassani"]);
    expect(especialistasDe("bradesco").map((p) => p.name)).toEqual(["Lucas Lyrio"]);

    // Todas as 14 seguradoras têm ao menos 1 especialista com WhatsApp e sem Thiago Schmid.
    for (const seg of seguradorasHome) {
      const equipe = especialistasDe(seg.id);
      expect(equipe.length).toBeGreaterThanOrEqual(1);
      for (const pessoa of equipe) {
        expect(pessoa.name).not.toBe("Thiago Schmid");
        expect(pessoa.whatsappUrl).toMatch(/^https:\/\/wa\.me\/55\d+$/);
      }
    }
  });

  it("gera o link do WhatsApp com número e mensagem codificada exata", () => {
    const [lucas] = especialistasDe("bradesco");
    const url = linkWhatsappSeguradora(lucas, "Bradesco");
    expect(url).toBe(
      `https://wa.me/5527995117780?text=${encodeURIComponent(
        "Olá, Lucas! Vim pelo site da Schmid e quero saber sobre a Bradesco.",
      )}`,
    );
  });
});
