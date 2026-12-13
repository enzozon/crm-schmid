import { describe, expect, it } from "vitest";
import { campoDoFormulario, montarPedido } from "./cadastro";
import {
  campoDoComplemento, cpfValido, documentosDoPedido, montarComplemento, PERGUNTAS_INICIAL, socioVazio,
  sociosParaDocumentos, validarComplemento, vagasDeDocumento, type PerguntasForm, type SocioForm,
} from "./socios";

// Só dados fictícios (CPF gerado com dígitos válidos, e-mail @exemplo.com).
const CPF_A = "00145678903";
const CPF_B = "00245678921";

function socio(n: number, mudar: Partial<SocioForm> = {}): SocioForm {
  return {
    ...socioVazio(), tipo: n === 1 ? "com_susep" : "sem_susep", nome: `Socio Ficticio ${n}`,
    cpf: n === 1 ? CPF_A : CPF_B, nascimento: "1980-05-20", rg: "1234567", rg_orgao: "SSP", rg_uf: "es",
    rg_emissao: "2000-01-10", quota: "5.000", susep: n === 1 ? "SUSEP-PF" : "", celular: "(27) 90000-0000",
    email: `socio${n}@exemplo.com`, cep: "29000-000", logradouro: "Rua Ficticia", numero: "10",
    bairro: "Centro", cidade: "Cidade Ficticia", uf: "es", ...mudar,
  };
}
const RESPONDIDAS: PerguntasForm = { ...PERGUNTAS_INICIAL, retem_inss: "nao", outra_corretora: "nao" };

describe("sócios (spec 026)", () => {
  it("CPF com dígitos verificadores", () => {
    expect(cpfValido(CPF_A)).toBe(true);
    expect(cpfValido("001.456.789-03")).toBe(true);
    expect(cpfValido("00145678904")).toBe(false);
    expect(cpfValido("11111111111")).toBe(false);
  });

  it("composição válida passa; a soma das quotas confere com o capital", () => {
    const socios = [socio(1), socio(2)];
    expect(validarComplemento(socios, 0, RESPONDIDAS, { capital: 10000 })).toEqual({});
    expect(validarComplemento(socios, 0, RESPONDIDAS, { capital: null })).toEqual({});
    expect(validarComplemento(socios, 0, RESPONDIDAS, { capital: 9000 }).socios).toMatch(/soma das quotas/);
  });

  it("aponta o campo do sócio e as regras de composição", () => {
    const erros = validarComplemento(
      [socio(1, { susep: "", tipo: "com_susep" }), socio(2, { cpf: CPF_A, quota: "0" })], null, PERGUNTAS_INICIAL,
    );
    expect(erros).toMatchObject({
      socio_0_susep: expect.any(String),
      socio_1_cpf: "Este CPF já foi informado em outro sócio.",
      socio_1_quota: "Só o responsável técnico pode ter quota zero.",
      socio_responsavel: expect.any(String),
      retem_inss: "Escolha uma opção.",
      outra_corretora: "Escolha uma opção.",
    });
    expect(validarComplemento([socio(2)], 0, RESPONDIDAS).socios).toMatch(/SUSEP/);
    const rt = socio(1, { tipo: "responsavel_tecnico", quota: "0" });
    expect(validarComplemento([rt], 0, RESPONDIDAS)).toEqual({});
  });

  it("perguntas: INSS pede seguradora e CNPJ; outra corretora pede CNPJ válido e não repetido", () => {
    const p: PerguntasForm = {
      retem_inss: "sim", retem_inss_seguradora: "", retem_inss_cnpj: "123",
      outra_corretora: "sim", outras_corretoras_cnpj: ["11.222.333/0001-81", "11222333000181", ""],
    };
    expect(validarComplemento([socio(1)], 0, p, { cnpj: "11444777000161" })).toEqual({
      retem_inss_seguradora: "Informe a seguradora.",
      retem_inss_cnpj: "CNPJ inválido. Confira os 14 números.",
      outras_corretoras_cnpj_0: "CNPJ inválido ou repetido.",
      outras_corretoras_cnpj_1: "CNPJ inválido ou repetido.",
    });
  });

  it("monta o pedido nos nomes da API, com o dígito da agência", () => {
    const c = montarComplemento([socio(1), socio(2, { susep: "ignorado" })], 0, RESPONDIDAS);
    expect(c.socios[0]).toMatchObject({ tipo: "com_susep", responsavel: true, cpf: CPF_A, quota: 5000, rg_uf: "ES", uf: "ES", cep: "29000000", telefone_fixo: null });
    expect(c.socios[1]).toMatchObject({ responsavel: false, susep: null });
    expect(c).toMatchObject({ retem_inss: false, retem_inss_seguradora: null, outra_corretora: false, outras_corretoras_cnpj: [] });
    const form = new FormData();
    for (const [k, v] of [["banco_codigo", "237"], ["agencia", "1234"], ["agencia_digito", "x"], ["conta", "1"], ["digito", "2"]]) form.append(k, v);
    const pedido = montarPedido(form, { cnpj: "11222333000181", seguradoras: ["bradesco"], autopreenchimentoFalhou: false, aceite: {} as never, complemento: c });
    expect(pedido.bancario.agencia_digito).toBe("X");
    expect(pedido.socios).toHaveLength(2);
  });

  it("422 do servidor vira o campo do formulário", () => {
    expect(campoDoComplemento("socios.1.cpf")).toBe("socio_1_cpf");
    expect(campoDoFormulario("socios.0.rg_uf")).toBe("socio_0_rg_uf");
    expect(campoDoFormulario("socios.responsavel")).toBe("socio_responsavel");
    expect(campoDoFormulario("socios.quota")).toBe("socios");
    expect(campoDoFormulario("outras_corretoras_cnpj")).toBe("outras_corretoras_cnpj_0");
    expect(campoDoFormulario("email")).toBe("email");
  });

  it("documentos: declarações e uma vaga por sócio; habilitação SUSEP só de quem tem SUSEP", () => {
    const socios = [socio(1), socio(2)];
    const docs = documentosDoPedido([{ tipo: "contrato_social", max: 1 }], true, socios);
    expect(docs).toEqual([
      { tipo: "contrato_social", max: 1 },
      { tipo: "declaracao_isencoes", max: 1 },
      { tipo: "declaracao_simples", max: 1 },
      { tipo: "socio_cpf", max: 2 },
      { tipo: "socio_rg", max: 4 },
      { tipo: "socio_susep", max: 1 },
    ]);
    const vagas = vagasDeDocumento(docs, sociosParaDocumentos(socios));
    expect(vagas.filter(v => v.tipo === "socio_rg").map(v => [v.socio, v.max, v.rotulo])).toEqual([[1, 2, "Socio Ficticio 1"], [2, 2, "Socio Ficticio 2"]]);
    expect(vagas.filter(v => v.tipo === "socio_susep").map(v => v.socio)).toEqual([1]);
    expect(documentosDoPedido([], false, []).map(d => d.tipo)).toEqual(["declaracao_isencoes"]);
  });
});
