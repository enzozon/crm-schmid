import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../../api/client";
import {
  lerColetaBradesco,
  resolverPendencia,
  type LeituraColeta,
} from "./api";

const SITUACAO: Record<LeituraColeta["situacao"], string> = {
  aplicada: "Aplicada",
  conferencia: "Conferência",
  ignorada: "Ignorada",
  pendente: "Pendente",
};

const MOTIVO: Record<string, string> = {
  sem_vinculo: "Sem vínculo do acumulado Bradesco",
  referencia_futura: "Data de referência no futuro",
  competencia_fechada: "Competência já fechada",
  falha: "Falha na sincronização",
};

function dataBR(iso: string): string {
  const [a, m, d] = iso.slice(0, 10).split("-");
  return `${d}/${m}/${a}`;
}

function reais(centavos: number): string {
  return (centavos / 100).toLocaleString("pt-BR", {
    style: "currency",
    currency: "BRL",
  });
}

function valores(p: LeituraColeta["produtos"]): string {
  if (!p) return "—";
  return Object.entries(p)
    .map(([produto, c]) => `${produto}: ${reais(c)}`)
    .join(" · ");
}

/** Spec 021e (C5): leituras da coleta Bradesco; o editor resolve as pendências com observação. */
export function ColetaBradesco() {
  const [itens, setItens] = useState<LeituraColeta[] | null>(null);
  const [falha, setFalha] = useState(false);
  const [aberta, setAberta] = useState<string | null>(null);
  const [obs, setObs] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  const [enviando, setEnviando] = useState(false);

  useEffect(() => {
    const c = new AbortController();
    lerColetaBradesco(c.signal)
      .then((r) => setItens(Array.isArray(r) ? r : []))
      .catch((e: unknown) => {
        if (!(e instanceof DOMException && e.name === "AbortError"))
          setFalha(true);
      });
    return () => c.abort();
  }, []);

  const resolver = async (e: FormEvent, l: LeituraColeta) => {
    e.preventDefault();
    if (!obs.trim()) {
      setErro("Informe a observação.");
      return;
    }
    setEnviando(true);
    setErro(null);
    try {
      const nova = await resolverPendencia(l.id, obs.trim());
      setItens((atual) =>
        (atual ?? []).map((x) => (x.id === nova.id ? nova : x)),
      );
      setAberta(null);
      setObs("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        // Outra sessão já resolveu: recarrega a fila e fecha o formulário.
        setAberta(null);
        setObs("");
        try {
          const r = await lerColetaBradesco();
          setItens(Array.isArray(r) ? r : []);
        } catch {
          setFalha(true);
        }
        setEnviando(false);
        return;
      }
      setErro(
        err instanceof ApiError
          ? (err.detail ?? err.message)
          : "Não foi possível resolver.",
      );
    }
    setEnviando(false);
  };

  return (
    <section className="surface-card mp-card" aria-labelledby="metas-coleta">
      <div>
        <h2 className="mp-card-title" id="metas-coleta">
          Coleta Bradesco
        </h2>
        <p className="surface-card-desc">
          Uma linha por importação do BI. Pendência resolvida some da fila, mas a
          observação fica na auditoria.
        </p>
      </div>
      {falha ? (
        <p className="field-error" role="alert">
          Não foi possível carregar a coleta.
        </p>
      ) : itens === null ? (
        <p className="surface-card-desc">Carregando…</p>
      ) : itens.length === 0 ? (
        <p className="mp-vazio">Nenhuma leitura da coleta.</p>
      ) : (
        <div className="table-scroll mp-tabela">
          <table role="table" className="data-table tabela-bloco-movel">
            <thead role="rowgroup">
              <tr role="row">
                <th role="columnheader" scope="col">Competência</th>
                <th role="columnheader" scope="col">Data do corte</th>
                <th role="columnheader" scope="col">Situação</th>
                <th role="columnheader" scope="col">Motivo</th>
                <th role="columnheader" scope="col">Valores</th>
                <th role="columnheader" scope="col">
                  <span className="sr-only">Ações</span>
                </th>
              </tr>
            </thead>
            <tbody role="rowgroup">
              {itens.map((l) => {
                const aberto = l.situacao === "pendente" && !l.resolvida_em;
                return (
                  <tr role="row" key={l.id}>
                    <td role="cell" className="tabular" data-rotulo="Competência">
                      {l.competencia.slice(5, 7)}/{l.competencia.slice(0, 4)}
                    </td>
                    <td role="cell" className="tabular" data-rotulo="Data do corte">{dataBR(l.data)}</td>
                    <td role="cell" data-rotulo="Situação">
                      {l.resolvida_em
                        ? "Pendente (resolvida)"
                        : SITUACAO[l.situacao]}
                    </td>
                    <td role="cell" data-rotulo="Motivo">
                      {l.motivo ? (MOTIVO[l.motivo] ?? l.motivo) : "—"}
                      {l.resolucao ? ` — ${l.resolucao}` : ""}
                    </td>
                    <td role="cell" data-rotulo="Valores">{valores(l.produtos)}</td>
                    <td role="cell" className="bloco-acoes">
                      {aberto && aberta !== l.id ? (
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => {
                            setAberta(l.id);
                            setObs("");
                            setErro(null);
                          }}
                        >
                          Resolver
                        </button>
                      ) : null}
                      {aberto && aberta === l.id ? (
                        <form onSubmit={(e) => void resolver(e, l)} noValidate>
                          <label className="field">
                            <span className="field-label">Observação</span>
                            <input
                              className="input"
                              maxLength={500}
                              value={obs}
                              onChange={(e) => setObs(e.target.value)}
                            />
                          </label>
                          {erro ? (
                            <p className="field-error" role="alert">
                              {erro}
                            </p>
                          ) : null}
                          <button
                            type="submit"
                            className="btn btn-primary btn-sm"
                            disabled={enviando}
                          >
                            Confirmar
                          </button>{" "}
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={() => setAberta(null)}
                          >
                            Cancelar
                          </button>
                        </form>
                      ) : null}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
