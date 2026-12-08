"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Building2, Check } from "lucide-react";
import { BorderBeam } from "@/components/fx/border-beam";
import { Button } from "@/components/ui/button";
import { Turnstile, type TurnstileHandle } from "@/components/forms/turnstile";
import { VOLTE_EM_INSTANTES } from "@/components/forms/cadastro-form";
import { EnvioDocumentos } from "@/components/forms/envio-documentos";
import { partnerLogos } from "@/data/partners";
import { resolverSeguradoraId } from "@/data/seguradoras-ramos";
import { ITENS_ACEITE, montarAceite, textoCiencia, type Documento } from "@/lib/cadastro";
import { ErroPublico, publico, type SeguradoraPublica } from "@/lib/publico";
import { cn } from "@/lib/utils";

type Estado = "lendo" | "invalido" | "fora" | "pronto" | "enviado";

/** Só 422 no campo `token` significa link inválido; rede, 503 e outros erros permitem tentar de novo. */
export function ehTokenInvalido(erro: unknown) {
  return erro instanceof ErroPublico && erro.status === 422 && erro.campo === "token";
}

/** Link "completar" (regra 5): token só do fragmento, enviado no corpo; só adiciona seguradoras. */
export function CompletarForm() {
  const token = useRef<string | null>(null);
  const captcha = useRef<TurnstileHandle>(null);
  const [estado, setEstado] = useState<Estado>("lendo");
  const [tentativa, setTentativa] = useState(0);
  const [expira, setExpira] = useState("");
  const [catalogo, setCatalogo] = useState<SeguradoraPublica[]>([]);
  const [escolhidas, setEscolhidas] = useState<string[]>([]);
  const [verificacao, setVerificacao] = useState<string | null>(null);
  const [aviso, setAviso] = useState("");
  const [enviando, setEnviando] = useState(false);

  const [documentos, setDocumentos] = useState<Documento[]>([]);
  const [tokenDocumentos, setTokenDocumentos] = useState<string | null>(null);

  function tentarDeNovo() {
    setEstado("lendo");
    setTentativa(n => n + 1);
  }

  useEffect(() => {
    let vivo = true;
    const lido = window.location.hash.slice(1);
    // tira o token da barra de endereço e do histórico; ele fica só na memória desta página
    if (lido) history.replaceState(null, "", window.location.pathname);
    token.current = lido || token.current;
    if (!token.current) { setEstado("invalido"); return; }
    Promise.all([publico.lerCompletar(token.current), publico.requisitos()]).then(([r, lista]) => {
      if (!vivo) return;
      setExpira(new Date(r.expira_em + "T12:00:00").toLocaleDateString("pt-BR"));
      setCatalogo(lista);
      setDocumentos(r.documentos);
      setTokenDocumentos(token.current);
      setEstado("pronto");
    }, erro => {
      if (!vivo) return;
      setEstado(ehTokenInvalido(erro) ? "invalido" : "fora");
    });
    return () => { vivo = false; };
  }, [tentativa]);

  async function enviar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAviso("");
    if (!escolhidas.length) return setAviso("Escolha pelo menos uma seguradora.");
    if (!event.currentTarget.checkValidity()) return setAviso("Marque todos os itens do consentimento.");
    if (!verificacao) return setAviso("Faça a verificação de segurança antes de enviar.");
    const tokenAtual = token.current;
    if (!tokenAtual) return setEstado("invalido");
    setEnviando(true);
    try {
      const aceite = await montarAceite(catalogo.filter(s => escolhidas.includes(s.seguradora)));
      await publico.completar({ token: tokenAtual, seguradoras: escolhidas, aceite }, verificacao);
      setEstado("enviado");
      void publico.lerCompletar(tokenAtual).then(
        r => setDocumentos(r.documentos),
        () => setAviso("Não foi possível atualizar a lista de documentos. Reabra o link para consultar a lista atual."),
      );
    } catch (erro) {
      if (ehTokenInvalido(erro)) setEstado("invalido");
      else setAviso(erro instanceof ErroPublico && erro.foraDoAr ? VOLTE_EM_INSTANTES : "Não foi possível enviar agora. Tente de novo em instantes.");
    } finally {
      captcha.current?.reset();
      setEnviando(false);
    }
  }

  const avisoSemJs = (
    <noscript>
      <p role="alert" className="rounded-xs border border-perigo/60 bg-perigo/10 px-5 py-4 text-[0.9375rem] leading-6 text-tinta">
        Ative o JavaScript para enviar o cadastro.
      </p>
    </noscript>
  );

  if (estado === "lendo") return (
    <div className="mx-auto max-w-3xl space-y-4">
      {avisoSemJs}
      <p role="status" className="text-tinta-suave">Conferindo o link…</p>
    </div>
  );
  if (estado === "fora") return (
    <div className="mx-auto max-w-3xl space-y-4">
      <p role="alert" className="rounded-xs border border-perigo/60 bg-perigo/10 px-5 py-4 text-tinta">{VOLTE_EM_INSTANTES}</p>
      <Button type="button" variant="outline" onClick={tentarDeNovo}>Tentar de novo</Button>
    </div>
  );
  if (estado === "invalido") return (
    <p role="alert" className="mx-auto max-w-3xl rounded-xs border border-perigo/60 bg-perigo/10 px-5 py-4 text-tinta">
      Este link não vale mais (expirou, foi substituído ou está incompleto). Fale com a equipe da Schmid para receber um novo.
    </p>
  );
  const envio = tokenDocumentos ? <EnvioDocumentos token={tokenDocumentos} documentos={documentos} /> : null;
  if (estado === "enviado") return (
    <div className="mx-auto max-w-3xl space-y-8">
      <p role="status" className="rounded-xs border border-dourado/50 bg-superficie px-5 py-4 text-tinta">
        Recebemos sua solicitação para completar o cadastro.
      </p>
      {aviso && <p role="alert" className="rounded-xs border border-perigo/60 bg-perigo/10 px-5 py-4 text-tinta">{aviso}</p>}
      <div className="rounded-xs border border-linha bg-superficie/70 p-6 sm:p-8">
        {envio}
      </div>
    </div>
  );

  const marcadas = catalogo.filter(s => escolhidas.includes(s.seguradora));
  return (
    <div className="mx-auto max-w-3xl space-y-10">
      <form
        method="dialog"
        noValidate
        onSubmit={enviar}
        className="space-y-8 rounded-xs border border-linha bg-superficie/70 p-5 shadow-[0_18px_44px_-30px_rgba(10,14,23,0.32)] sm:p-8"
      >
        {avisoSemJs}
        <p className="text-[0.9375rem] leading-7 text-tinta-2">
          Link válido até <strong className="font-semibold tabular-nums text-tinta">{expira}</strong>. Por aqui você só adiciona seguradoras: os dados já enviados não aparecem nem mudam.
        </p>

        <fieldset className="space-y-3">
          <legend className="text-[0.9375rem] font-semibold text-tinta">Seguradoras a adicionar</legend>
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {catalogo.map(s => {
              const selecionada = escolhidas.includes(s.seguradora);
              const id = resolverSeguradoraId(s.seguradora) ?? resolverSeguradoraId(s.nome);
              const logo = id ? partnerLogos[id] : null;
              return (
                <label
                  key={s.seguradora}
                  className={cn(
                    "relative flex min-h-20 cursor-pointer flex-col justify-between gap-3 overflow-hidden rounded-xs border p-4 transition-[border-color,background-color] duration-200",
                    selecionada
                      ? "border-dourado bg-fundo"
                      : "border-linha bg-fundo/80 hover:border-dourado/60 hover:bg-fundo",
                  )}
                >
                  <BorderBeam ativo={selecionada} duracao={6} />
                  <div className="relative z-10 flex items-start justify-between gap-3">
                    {logo ? (
                      <span className="inline-flex h-9 w-24 shrink-0 items-center justify-center rounded-xs bg-white px-2 py-1">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={logo}
                          alt=""
                          aria-hidden="true"
                          width={84}
                          height={24}
                          loading="lazy"
                          className="max-h-6 w-auto object-contain"
                        />
                      </span>
                    ) : (
                      <span
                        aria-hidden="true"
                        className="inline-flex size-9 shrink-0 items-center justify-center rounded-xs border border-linha bg-superficie text-dourado"
                      >
                        <Building2 className="size-4" />
                      </span>
                    )}
                    <input
                      type="checkbox"
                      className="mt-0.5 size-5 shrink-0 accent-acao"
                      checked={selecionada}
                      onChange={e => setEscolhidas(a => e.target.checked ? [...a, s.seguradora] : a.filter(x => x !== s.seguradora))}
                    />
                  </div>
                  <span className="relative z-10 flex items-center gap-1.5 text-[0.9375rem] font-semibold text-tinta">
                    {selecionada && <Check aria-hidden="true" className="size-4 text-dourado" />}
                    {s.nome}
                  </span>
                </label>
              );
            })}
          </div>
        </fieldset>

        <fieldset className="space-y-3 border-t border-linha pt-6">
          <legend className="text-[0.9375rem] font-semibold text-tinta">Consentimento (LGPD)</legend>
          {[...ITENS_ACEITE.map(i => [i.codigo, i.texto] as const), ...marcadas.map(s => [s.seguradora, textoCiencia(s.nome)] as const)].map(([chave, texto]) => (
            <label
              key={chave}
              className="flex cursor-pointer items-start gap-3 rounded-xs border border-linha bg-fundo p-4 text-[0.9375rem] font-medium leading-6 text-tinta transition-colors hover:border-dourado/60 has-[:checked]:border-dourado has-[:checked]:bg-superficie"
            >
              <input type="checkbox" required className="mt-0.5 size-5 shrink-0 accent-acao" />
              <span>{texto}</span>
            </label>
          ))}
        </fieldset>

        <div className="space-y-4 border-t border-linha pt-6">
          <Turnstile ref={captcha} action="completar" onToken={setVerificacao} />
          <Button type="submit" size="lg" disabled={enviando}>
            {enviando ? "Enviando…" : "Adicionar seguradoras"}
          </Button>
          <div aria-live="assertive">
            {aviso && <p role="alert" className="rounded-xs border border-perigo/60 bg-perigo/10 px-5 py-4 text-tinta">{aviso}</p>}
          </div>
        </div>
      </form>

      {envio && (
        <div className="rounded-xs border border-linha bg-superficie/70 p-5 sm:p-8">
          {envio}
        </div>
      )}
    </div>
  );
}
