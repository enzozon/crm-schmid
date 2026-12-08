"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { Button } from "@/components/ui/button";
import { Turnstile, type TurnstileHandle } from "@/components/forms/turnstile";
import { VOLTE_EM_INSTANTES } from "@/components/forms/cadastro-form";
import { EnvioDocumentos } from "@/components/forms/envio-documentos";
import { ITENS_ACEITE, montarAceite, textoCiencia, type Documento } from "@/lib/cadastro";
import { ErroPublico, publico, type SeguradoraPublica } from "@/lib/publico";

const optionClass = "flex min-h-12 cursor-pointer items-start gap-3 rounded-xs border border-line bg-fundo px-3 py-3 text-[0.9375rem] leading-6 transition-colors hover:border-field has-[:checked]:border-ink has-[:checked]:bg-mist";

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
      <p role="alert" className="rounded-xs border border-danger bg-danger/5 px-5 py-4 text-[0.9375rem] leading-6 text-ink">
        Ative o JavaScript para enviar o cadastro.
      </p>
    </noscript>
  );

  if (estado === "lendo") return (
    <div className="max-w-2xl space-y-4">
      {avisoSemJs}
      <p role="status" className="text-muted">Conferindo o link…</p>
    </div>
  );
  if (estado === "fora") return (
    <div className="max-w-2xl space-y-4">
      <p role="alert" className="rounded-xs border border-danger bg-danger/5 px-5 py-4">{VOLTE_EM_INSTANTES}</p>
      <Button type="button" variant="outline" onClick={tentarDeNovo}>Tentar de novo</Button>
    </div>
  );
  if (estado === "invalido") return <p role="alert" className="rounded-xs border border-danger bg-danger/5 px-5 py-4">Este link não vale mais (expirou, foi substituído ou está incompleto). Fale com a equipe da Schmid para receber um novo.</p>;
  const envio = tokenDocumentos ? <EnvioDocumentos token={tokenDocumentos} documentos={documentos} /> : null;
  if (estado === "enviado") return (
    <div className="max-w-2xl space-y-8">
      <p role="status" className="rounded-xs border border-ink bg-mist px-5 py-4">Recebemos sua solicitação para completar o cadastro.</p>
      {aviso && <p role="alert">{aviso}</p>}
      {envio}
    </div>
  );

  const marcadas = catalogo.filter(s => escolhidas.includes(s.seguradora));
  return (
    <div className="max-w-2xl space-y-12">
      <form method="dialog" noValidate onSubmit={enviar} className="max-w-2xl space-y-8">
        {avisoSemJs}
        <p className="text-ink-2">Link válido até {expira}. Por aqui você só adiciona seguradoras: os dados já enviados não aparecem nem mudam.</p>
        <fieldset className="space-y-3">
          <legend className="text-[0.9375rem] font-semibold text-ink">Seguradoras a adicionar</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {catalogo.map(s => (
              <label key={s.seguradora} className={optionClass}>
                <input type="checkbox" className="mt-0.5 size-5 shrink-0" checked={escolhidas.includes(s.seguradora)}
                  onChange={e => setEscolhidas(a => e.target.checked ? [...a, s.seguradora] : a.filter(x => x !== s.seguradora))} />
                {s.nome}
              </label>
            ))}
          </div>
        </fieldset>
        <fieldset className="space-y-3">
          <legend className="text-[0.9375rem] font-semibold text-ink">Consentimento (LGPD)</legend>
          {[...ITENS_ACEITE.map(i => [i.codigo, i.texto] as const), ...marcadas.map(s => [s.seguradora, textoCiencia(s.nome)] as const)].map(([chave, texto]) => (
            <label key={chave} className="flex cursor-pointer items-start gap-3 rounded-xs border border-line p-4 text-[0.9375rem] font-medium leading-6 has-[:checked]:border-ink has-[:checked]:bg-mist">
              <input type="checkbox" required className="mt-0.5 size-5 shrink-0" />{texto}
            </label>
          ))}
        </fieldset>
        <Turnstile ref={captcha} action="completar" onToken={setVerificacao} />
        <Button type="submit" size="lg" disabled={enviando}>{enviando ? "Enviando…" : "Adicionar seguradoras"}</Button>
        <div aria-live="assertive">{aviso && <p role="alert" className="rounded-xs border border-danger bg-danger/5 px-5 py-4">{aviso}</p>}</div>
      </form>
      {envio}
    </div>
  );
}
