import { describe, expect, it } from "vitest";
import { conferirArquivo, extensaoDe, MAX_BYTES, mensagemDaRemocao, mensagemDoEnvio } from "./documentos";
import { ErroPublico } from "./publico";

describe("documentos (spec 017g)", () => {
  it("extensão em minúsculas, sem ponto = vazia", () => {
    expect(extensaoDe("Contrato.Social.PDF")).toBe("pdf");
    expect(extensaoDe("sem-extensao")).toBe("");
  });

  it("aceita PDF/JPG/PNG até 10 MB", () => {
    expect(conferirArquivo({ name: "a.pdf", size: MAX_BYTES })).toBeNull();
    expect(conferirArquivo({ name: "a.jpeg", size: 1 })).toBeNull();
    expect(conferirArquivo({ name: "a.png", size: 1 })).toBeNull();
  });

  it("recusa tipo, vazio e tamanho com mensagem clara", () => {
    expect(conferirArquivo({ name: "a.exe", size: 1 })).toMatch(/PDF, JPG ou PNG/);
    expect(conferirArquivo({ name: "a.pdf", size: 0 })).toMatch(/vazio/);
    expect(conferirArquivo({ name: "a.pdf", size: MAX_BYTES + 1 })).toMatch(/10 MB/);
  });

  it("traduz os erros do servidor", () => {
    expect(mensagemDoEnvio(new ErroPublico(413))).toMatch(/10 MB/);
    expect(mensagemDoEnvio(new ErroPublico(422, "arquivo"))).toMatch(/não combina com a extensão/);
    expect(mensagemDoEnvio(new ErroPublico(422, "duplicado"))).toBe("Este mesmo arquivo já foi recebido neste documento. Não precisa enviar de novo.");
    expect(mensagemDoEnvio(new ErroPublico(422, "cota"))).toMatch(/limite de arquivos ou de tamanho total/);
    expect(mensagemDoEnvio(new ErroPublico(422, "tipo"))).toMatch(/não é pedido/);
    expect(mensagemDoEnvio(new ErroPublico(503))).toMatch(/fora do ar/);
  });

  it("remoção recusada agora: texto próprio, sem detalhe interno", () => {
    expect(mensagemDaRemocao(new ErroPublico(422, "remocao_indisponivel"))).toBe("Este documento não pode ser removido agora. Fale com a equipe da Schmid.");
  });
});
