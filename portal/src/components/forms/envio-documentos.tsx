"use client";

import { useRef, useState, type ChangeEvent } from "react";
import { Check, FileUp } from "lucide-react";
import { Turnstile, type TurnstileHandle } from "@/components/forms/turnstile";
import { ajudaDocumento, garantirComprovanteBancario, nomeDocumento, type Documento } from "@/lib/cadastro";
import { ACEITA, conferirArquivo, enviarDocumento, mensagemDoEnvio } from "@/lib/documentos";
import { cn } from "@/lib/utils";

type Situacao = { enviados: number; progresso: number | null; erro: string };
const VAZIA: Situacao = { enviados: 0, progresso: null, erro: "" };

/** Passo de documentos (spec 017g): um campo por documento exigido, um arquivo por vez, com
 * progresso. O arquivo só existe na memória da página até o envio (nada em storage do navegador). */
export function EnvioDocumentos({ token, documentos }: { token: string; documentos: Documento[] }) {
  const captcha = useRef<TurnstileHandle>(null);
  const [verificacao, setVerificacao] = useState<string | null>(null);
  const [situacao, setSituacao] = useState<Record<string, Situacao>>({});
  const [status, setStatus] = useState("");
  const enviando = Object.values(situacao).some(s => s.progresso !== null);

  const atualizar = (tipo: string, mudar: Partial<Situacao>) =>
    setSituacao(a => ({ ...a, [tipo]: { ...(a[tipo] ?? VAZIA), ...mudar } }));

  async function escolher(tipo: string, event: ChangeEvent<HTMLInputElement>) {
    const campo = event.currentTarget;
    const arquivo = campo.files?.[0];
    campo.value = ""; // solta a referência: o mesmo arquivo pode ser escolhido de novo
    if (!arquivo) return;
    const problema = conferirArquivo(arquivo);
    if (problema) return atualizar(tipo, { erro: problema });
    if (!verificacao) return atualizar(tipo, { erro: "Faça a verificação de segurança abaixo antes de enviar." });
    atualizar(tipo, { erro: "", progresso: 0 });
    setStatus(`Enviando ${nomeDocumento(tipo)}…`);
    try {
      await enviarDocumento(token, tipo, arquivo, verificacao, pct => atualizar(tipo, { progresso: pct }));
      setSituacao(a => ({ ...a, [tipo]: { enviados: (a[tipo]?.enviados ?? 0) + 1, progresso: null, erro: "" } }));
      setStatus(`${nomeDocumento(tipo)}: arquivo recebido.`);
    } catch (erro) {
      atualizar(tipo, { progresso: null, erro: mensagemDoEnvio(erro) });
      setStatus("");
    } finally {
      captcha.current?.reset(); // token do Turnstile é de uso único: um por arquivo
    }
  }

  const lista = garantirComprovanteBancario(documentos);

  return (
    <section aria-labelledby="documentos-titulo" className="space-y-5">
      <div className="space-y-1.5">
        <h3 id="documentos-titulo" className="t-h3 text-tinta">Enviar documentos</h3>
        <p id="documentos-regras" className="text-sm leading-6 text-tinta-2">
          PDF, JPG ou PNG, até 10 MB por arquivo. Envie um arquivo por vez; cada envio pede uma nova verificação de segurança.
        </p>
      </div>

      <ul className="space-y-3.5">
        {lista.map(d => {
          const s = situacao[d.tipo];
          const id = `doc-${d.tipo}`;
          const ajuda = ajudaDocumento(d.tipo);
          const completo = (s?.enviados ?? 0) >= d.max;
          const describedBy = ["documentos-regras", ajuda && `${id}-hint`, `${id}-erro`].filter(Boolean).join(" ");
          return (
            <li
              key={d.tipo}
              className={cn(
                "space-y-2.5 rounded-xs border p-4 transition-colors",
                completo
                  ? "border-dourado/50 bg-fundo"
                  : "border-linha bg-fundo",
              )}
            >
              <div className="flex items-start justify-between gap-3">
                <label htmlFor={id} className="block text-[0.9375rem] font-semibold text-tinta">
                  {nomeDocumento(d.tipo)}
                  {d.max > 1 && <span className="font-normal text-tinta-suave"> (até {d.max} arquivos)</span>}
                </label>
                <span
                  aria-hidden="true"
                  className={cn(
                    "grid size-7 shrink-0 place-items-center rounded-xs border",
                    completo
                      ? "border-acao bg-acao text-acao-tinta"
                      : "border-linha bg-superficie text-dourado",
                  )}
                >
                  {completo ? <Check className="size-3.5" strokeWidth={2.5} /> : <FileUp className="size-3.5" />}
                </span>
              </div>
              {ajuda && <p id={`${id}-hint`} className="text-sm leading-6 text-tinta-suave">{ajuda}</p>}
              <input
                id={id}
                type="file"
                accept={ACEITA}
                disabled={enviando || completo}
                aria-describedby={describedBy}
                aria-invalid={s?.erro ? true : undefined}
                onChange={e => escolher(d.tipo, e)}
                className="block w-full text-sm text-tinta-2 file:mr-3 file:min-h-11 file:cursor-pointer file:rounded-xs file:border file:border-dourado/60 file:bg-superficie file:px-4 file:font-semibold file:text-tinta hover:file:border-acao disabled:opacity-60"
              />
              {s?.progresso != null && (
                <progress
                  max={100}
                  value={s.progresso}
                  aria-label={`Envio de ${nomeDocumento(d.tipo)}`}
                  className="h-2 w-full accent-acao"
                />
              )}
              {(s?.enviados ?? 0) > 0 && (
                <p className="text-sm font-medium text-tinta-2">
                  {s!.enviados} de {d.max} {d.max > 1 ? "arquivos recebidos" : "arquivo recebido"}.
                </p>
              )}
              <p id={`${id}-erro`} role={s?.erro ? "alert" : undefined} className="text-sm font-medium text-perigo">
                {s?.erro}
              </p>
            </li>
          );
        })}
      </ul>

      <Turnstile ref={captcha} action="documento" onToken={setVerificacao} />
      <p role="status" aria-live="polite" className="text-sm text-tinta-2">{status}</p>
    </section>
  );
}
