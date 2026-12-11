import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ColetaBradesco } from "./ColetaBradesco";

// Só dados fictícios.
const ID = "dddddddd-0000-4000-8000-000000000001";
const leitura = {
  id: ID,
  competencia: "2027-03-01",
  data: "2027-03-10",
  situacao: "pendente",
  motivo: "sem_vinculo",
  produtos: { auto: 10010, residencial: 5000 },
  em: "2027-03-10T12:00:00Z",
  resolvida_em: null,
  resolucao: null,
};

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => vi.restoreAllMocks());

describe("ColetaBradesco", () => {
  it("lista a pendência e exige observação para resolver", async () => {
    const spy = vi
      .spyOn(globalThis, "fetch")
      .mockImplementation(async (input, init) => {
        const url = typeof input === "string" ? input : input.toString();
        if (
          init?.method === "POST" &&
          url.endsWith(`/metas/coleta-bradesco/${ID}/resolver`)
        ) {
          return json({
            ...leitura,
            resolvida_em: "2027-03-11T10:00:00Z",
            resolucao: "vinculei",
          });
        }
        return json([leitura]);
      });
    render(<ColetaBradesco />);
    expect(
      await screen.findByText("Sem vínculo do acumulado Bradesco"),
    ).toBeTruthy();
    expect(screen.getByText("10/03/2027")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Resolver" }));
    fireEvent.click(screen.getByRole("button", { name: "Confirmar" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Informe a observação.",
    );
    expect(spy.mock.calls.some(([, i]) => i?.method === "POST")).toBe(false);

    fireEvent.change(screen.getByLabelText("Observação"), {
      target: { value: " vinculei " },
    });
    fireEvent.click(screen.getByRole("button", { name: "Confirmar" }));
    await waitFor(() =>
      expect(screen.getByText("Pendente (resolvida)")).toBeTruthy(),
    );
    const post = spy.mock.calls.find(([, i]) => i?.method === "POST");
    expect(JSON.parse(String(post?.[1]?.body))).toEqual({
      observacao: "vinculei",
    });
    expect(screen.queryByRole("button", { name: "Resolver" })).toBeNull();
  });
});
