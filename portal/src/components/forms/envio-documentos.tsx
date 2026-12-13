"use client";

import { useRef, useState, type ChangeEvent } from "react";
import { Check, FileUp } from "lucide-react";
import { Turnstile, type TurnstileHandle } from "@/components/forms/turnstile";
import { Button } from "@/components/ui/button";
import { ajudaDocumento, garantirComprovanteBancario, nomeDocumento, type Documento } from "@/lib/cadastro";
import { vagasDeDocumento, type SocioDoc, type Vaga } from "@/lib/socios";
import { ACEITA, AVISO_TALVEZ_RECEBIDO, conferirArquivo, enviarDocumento, formatarTamanho, listarDocumentos, mensagemDaRemocao, mensagemDoEnvio, removerDocumento } from "@/lib/documentos";
import { ErroPublico } from "@/lib/publico";
import { cn } from "@/lib/utils";

type Estado = "fila" | "enviando" | "ok" | "erro";
type Item = { id: number; chave: string; tipo: string; socio?: number; nome: string; arquivo: File; estado: Estado; pct: number; erro: string; docId?: string };

/** Nome do bloco: o documento e, se for de sócio, de quem (spec 026). */
const nomeVaga = (v: Vaga) => (v.rotulo ? `${nomeDocumento(v.tipo)} de ${v.rotulo}` : nomeDocumento(v.tipo));

const ESPERA_TOKEN_MS = 90_000;

/** Passo de documentos (spec 017g): escolher não envia nada. Os arquivos ficam numa lista por
 * documento (nome, tamanho, "Remover") e só vão ao servidor no botão "Enviar documentos". O arquivo
 * só existe na memória da página (nada em storage do navegador). */
export function EnvioDocumentos({ token, documentos, socios = [] }: { token: string; documentos: Documento[]; socios?: SocioDoc[] }) {
  const captcha = useRef<TurnstileHandle>(null);
  const verificacao = useRef<string | null>(null);
  const proximoId = useRef(1);
  const [itens, setItens] = useState<Item[]>([]);
  const [erros, setErros] = useState<Record<string, string>>({});
  const [enviando, setEnviando] = useState(false);
  const [status, setStatus] = useState("");

  const mudar = (id: number, parte: Partial<Item>) =>
    setItens(a => a.map(i => (i.id === id ? { ...i, ...parte } : i)));
  const erroDoTipo = (tipo: string, erro: string) => setErros(a => ({ ...a, [tipo]: erro }));

  function escolher(d: Vaga, event: ChangeEvent<HTMLInputElement>) {
    const campo = event.currentTarget;
    const arquivo = campo.files?.[0];
    campo.value = ""; // solta a referência: o mesmo arquivo pode ser escolhido de novo
    if (!arquivo) return;
    const problema = conferirArquivo(arquivo);
    if (problema) return erroDoTipo(d.chave, problema);
    const doTipo = itens.filter(i => i.chave === d.chave);
    const recebidos = doTipo.filter(i => i.estado === "ok").length;
    const pendentes = doTipo.filter(i => i.estado !== "ok");
    const trocar = d.max === 1 && recebidos === 0 && pendentes.length === 1; // um só arquivo: a escolha nova troca a antiga
    if (!trocar && doTipo.length >= d.max) {
      return erroDoTipo(d.chave, `Este documento aceita até ${d.max} ${d.max > 1 ? "arquivos" : "arquivo"}. Remova um para trocar.`);
    }
    erroDoTipo(d.chave, "");
    const novo: Item = { id: proximoId.current++, chave: d.chave, tipo: d.tipo, socio: d.socio, nome: nomeVaga(d), arquivo, estado: "fila", pct: 0, erro: "" };
    setItens(a => [...(trocar ? a.filter(i => i.chave !== d.chave) : a), novo]);
    setStatus(`${arquivo.name} adicionado a ${novo.nome}. Ainda não enviado.`);
  }

  async function remover(item: Item) {
    if (item.estado === "ok") return removerRecebido(item);
    setItens(a => a.filter(i => i.id !== item.id));
    setStatus(`${item.arquivo.name} removido de ${item.nome}.`);
  }

  /** Arquivo já recebido pelo servidor: pede confirmação e apaga lá (DELETE com o mesmo token e Turnstile). */
  async function removerRecebido(item: Item) {
    if (!item.docId || enviando) return;
    if (!globalThis.confirm?.(`Remover ${item.arquivo.name} de ${item.nome}? O arquivo enviado será apagado.`)) return;
    setEnviando(true);
    mudar(item.id, { erro: "" });
    setStatus(`Removendo ${item.arquivo.name}…`);
    try {
      const turnstile = await obterToken();
      if (!turnstile) throw new Error("sem verificação");
      verificacao.current = null;
      await removerDocumento(token, item.docId, turnstile);
      setItens(a => a.filter(i => i.id !== item.id));
      setStatus(`${item.arquivo.name} removido de ${item.nome}.`);
    } catch (erro) {
      const msg = mensagemDaRemocao(erro);
      mudar(item.id, { erro: msg });
      setStatus(msg);
    } finally {
      captcha.current?.reset();
      setEnviando(false);
    }
  }

  /** Cada envio consome um token do Turnstile (uso único); após o reset espera o seguinte. */
  async function obterToken(): Promise<string | null> {
    for (let t = 0; !verificacao.current && t < ESPERA_TOKEN_MS; t += 250) await new Promise(r => setTimeout(r, 250));
    return verificacao.current;
  }

  /** id do documento do servidor que bate com o arquivo (tipo + tamanho) e ainda não é de outro item; null = não consta ou lista indisponível. */
  async function conferirNoServidor(item: Item, conhecidos: Set<string>): Promise<string | null> {
    try {
      const lista = await listarDocumentos(token);
      return lista.find(d => d.tipo === item.tipo && d.tamanho === item.arquivo.size && !conhecidos.has(d.id))?.id ?? null;
    } catch {
      return null;
    }
  }

  async function enviarTudo() {
    const fila = itens.filter(i => i.estado === "fila" || i.estado === "erro");
    if (!fila.length || enviando) return;
    setEnviando(true);
    let ok = 0;
    const conhecidos = new Set(itens.flatMap(i => (i.docId ? [i.docId] : [])));
    for (const [n, item] of fila.entries()) {
      setStatus(`Enviando ${item.nome}: arquivo ${n + 1} de ${fila.length}…`);
      mudar(item.id, { estado: "enviando", pct: 0, erro: "" });
      const turnstile = await obterToken();
      if (!turnstile) {
        mudar(item.id, { estado: "erro", erro: "A verificação de segurança não terminou. Tente de novo." });
        continue;
      }
      try {
        const docId = await enviarDocumento(token, item.tipo, item.arquivo, turnstile, pct => mudar(item.id, { pct }), item.socio);
        conhecidos.add(docId);
        mudar(item.id, { estado: "ok", pct: 100, docId });
        ok++;
      } catch (erro) {
        if (erro instanceof ErroPublico && erro.status === 0) {
          // sem resposta: o servidor pode ter gravado; confere a lista antes de liberar o reenvio
          const achado = await conferirNoServidor(item, conhecidos);
          if (achado) {
            conhecidos.add(achado);
            mudar(item.id, { estado: "ok", pct: 100, docId: achado });
            ok++;
          } else {
            mudar(item.id, { estado: "erro", erro: AVISO_TALVEZ_RECEBIDO });
          }
        } else {
          mudar(item.id, { estado: "erro", erro: mensagemDoEnvio(erro) });
        }
      } finally {
        captcha.current?.reset();
      }
    }
    setEnviando(false);
    const falhas = fila.length - ok;
    setStatus(falhas === 0
      ? `${ok} ${ok > 1 ? "arquivos recebidos" : "arquivo recebido"}.`
      : `${ok} de ${fila.length} arquivos recebidos. ${falhas} com erro: corrija ou remova e envie de novo.`);
  }

  const lista = vagasDeDocumento(garantirComprovanteBancario(documentos), socios);
  const naFila = itens.filter(i => i.estado !== "ok");
  const tiposNaFila = new Set(naFila.map(i => i.chave)).size;

  return (
    <section aria-labelledby="documentos-titulo" className="space-y-5">
      <div className="space-y-1.5">
        <h3 id="documentos-titulo" className="t-h3 text-tinta">Enviar documentos</h3>
        <p id="documentos-regras" className="text-sm leading-6 text-tinta-2">
          PDF, JPG ou PNG, até 10 MB por arquivo. Escolha os arquivos de cada documento e, no fim, use o botão &ldquo;Enviar documentos&rdquo;. Nada é enviado antes disso.
        </p>
      </div>

      <ul className="space-y-3.5">
        {lista.map(d => {
          const id = `doc-${d.chave.replace(":", "-")}`;
          const ajuda = ajudaDocumento(d.tipo);
          const doTipo = itens.filter(i => i.chave === d.chave);
          const recebidos = doTipo.filter(i => i.estado === "ok").length;
          const completo = recebidos >= d.max;
          const erro = erros[d.chave];
          const describedBy = ["documentos-regras", ajuda && `${id}-hint`, `${id}-erro`].filter(Boolean).join(" ");
          return (
            <li
              key={d.chave}
              className={cn(
                "space-y-2.5 rounded-xs border p-4 transition-colors",
                completo ? "border-dourado/50 bg-fundo" : "border-linha bg-fundo",
              )}
            >
              <div className="flex items-start justify-between gap-3">
                <label htmlFor={id} className="block text-[0.9375rem] font-semibold text-tinta">
                  {nomeVaga(d)}
                  {d.max > 1 && <span className="font-normal text-tinta-suave"> (até {d.max} arquivos)</span>}
                </label>
                <span
                  aria-hidden="true"
                  className={cn(
                    "grid size-7 shrink-0 place-items-center rounded-xs border",
                    completo ? "border-acao bg-acao text-acao-tinta" : "border-linha bg-superficie text-dourado",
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
                aria-invalid={erro ? true : undefined}
                onChange={e => escolher(d, e)}
                className="block w-full text-sm text-tinta-2 file:mr-3 file:min-h-11 file:cursor-pointer file:rounded-xs file:border file:border-dourado/60 file:bg-superficie file:px-4 file:font-semibold file:text-tinta hover:file:border-acao disabled:opacity-60"
              />
              {doTipo.length > 0 && (
                <ul aria-label={`Arquivos de ${nomeVaga(d)}`} className="space-y-2">
                  {doTipo.map(i => (
                    <li key={i.id} className="space-y-1 rounded-xs border border-linha bg-superficie px-3 py-2">
                      <div className="flex items-center justify-between gap-3">
                        <p className="min-w-0 break-words text-sm text-tinta">
                          <span className="font-medium">{i.arquivo.name}</span>
                          <span className="text-tinta-suave"> · {formatarTamanho(i.arquivo.size)}</span>
                          {i.estado === "ok" && <span className="font-medium text-tinta-2"> · recebido</span>}
                        </p>
                        <Button
                          type="button"
                          variant="outline"
                          disabled={i.estado === "enviando" || enviando}
                          aria-label={`Remover ${i.arquivo.name} de ${nomeVaga(d)}`}
                          onClick={() => void remover(i)}
                        >
                          Remover
                        </Button>
                      </div>
                      {i.estado === "enviando" && (
                        <progress max={100} value={i.pct} aria-label={`Envio de ${i.arquivo.name}`} className="h-2 w-full accent-acao" />
                      )}
                      {i.erro && <p role="alert" className="text-sm font-medium text-perigo">{i.erro}</p>}
                    </li>
                  ))}
                </ul>
              )}
              <p id={`${id}-erro`} role={erro ? "alert" : undefined} className="text-sm font-medium text-perigo">
                {erro}
              </p>
            </li>
          );
        })}
      </ul>

      <Turnstile ref={captcha} action="documento" onToken={t => { verificacao.current = t; }} />

      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <p className="text-sm text-tinta-2">
          {naFila.length === 0
            ? "Nenhum arquivo escolhido para enviar."
            : `${naFila.length} ${naFila.length > 1 ? "arquivos" : "arquivo"} em ${tiposNaFila} ${tiposNaFila > 1 ? "documentos" : "documento"}, prontos para enviar.`}
        </p>
        <Button type="button" size="lg" disabled={enviando || naFila.length === 0} onClick={enviarTudo} className="w-full sm:w-auto">
          {enviando ? "Enviando…" : "Enviar documentos"}
        </Button>
      </div>
      <p role="status" aria-live="polite" className="text-sm text-tinta-2">{status}</p>
    </section>
  );
}
