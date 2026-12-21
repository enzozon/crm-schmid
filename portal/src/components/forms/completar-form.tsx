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
import { ErrorsContext, type Errors } from "@/components/forms/cadastro/comum";
import { PerguntasDaCorretora, PerguntasNovas, SecaoSocios } from "@/components/forms/cadastro/secao-socios";
import { campoDoFormulario, ITENS_ACEITE, montarAceite, textoCiencia, type Documento } from "@/lib/cadastro";
import { ErroPublico, publico, type CompletarLido, type SeguradoraPublica } from "@/lib/publico";
import {
  montarComplemento,
  montarPerguntas,
  PERGUNTAS_INICIAL,
  socioVazio,
  validarComplemento,
  validarPerguntas,
  type PerguntasForm,
  type SocioDoc,
  type SocioForm,
} from "@/lib/socios";
import { cn } from "@/lib/utils";

type Estado = "lendo" | "invalido" | "fora" | "pronto" | "enviado";

/** Só 422 no campo `token` significa link inválido; rede, 503 e outros erros permitem tentar de novo. */
export function ehTokenInvalido(erro: unknown) {
  return erro instanceof ErroPublico && erro.status === 422 && erro.campo === "token";
}

/** Sócios do pedido para o upload: o link só sabe a ordem e quem tem SUSEP (spec 026). */
export function sociosDoLink(r: Pick<CompletarLido, "socios" | "socios_susep">): SocioDoc[] {
  return Array.from({ length: r.socios }, (_, i) => ({ ordem: i + 1, nome: `Sócio ${i + 1}`, comSusep: r.socios_susep.includes(i + 1) }));
}

/** Pedido de antes dos sócios (spec 026, regra 7) ou das perguntas da spec 039: o link pede o que
 * falta uma vez só. `faltamSocios` inclui sócios + INSS/outra corretora; `so` limita as da spec 039. */
function CompletarDados({
  token,
  faltamSocios,
  so,
  aoConcluir,
}: {
  token: string;
  faltamSocios: boolean;
  so: string[];
  aoConcluir: () => void;
}) {
  const captcha = useRef<TurnstileHandle>(null);
  const [socios, setSocios] = useState<SocioForm[]>(() => [socioVazio()]);
  const [responsavel, setResponsavel] = useState<number | null>(0);
  const [perguntas, setPerguntas] = useState<PerguntasForm>(PERGUNTAS_INICIAL);
  const [errors, setErrors] = useState<Errors>({});
  const [verificacao, setVerificacao] = useState<string | null>(null);
  const [aviso, setAviso] = useState("");
  const [enviando, setEnviando] = useState(false);

  async function enviar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAviso("");
    const found = faltamSocios
      ? validarComplemento(socios, responsavel, perguntas, { so })
      : validarPerguntas(perguntas, so);
    setErrors(found);
    if (Object.keys(found).length) return setAviso("Confira os campos marcados.");
    if (!verificacao) return setAviso("Faça a verificação de segurança antes de enviar.");
    setEnviando(true);
    try {
      if (faltamSocios) await publico.completarDados({ token, ...montarComplemento(socios, responsavel, perguntas, so) }, verificacao);
      else await publico.completarPerguntas({ token, ...montarPerguntas(perguntas, so) }, verificacao);
      aoConcluir();
    } catch (erro) {
      if (erro instanceof ErroPublico && erro.status === 422 && erro.campo === "ja_preenchido") aoConcluir();
      else if (erro instanceof ErroPublico && erro.status === 422 && erro.campo) {
        setErrors({ [campoDoFormulario(erro.campo)]: "Confira este campo." });
        setAviso("Confira os campos marcados.");
      } else setAviso(erro instanceof ErroPublico && erro.foraDoAr ? VOLTE_EM_INSTANTES : "Não foi possível enviar agora. Tente de novo em instantes.");
    } finally {
      captcha.current?.reset();
      setEnviando(false);
    }
  }

  return (
    <ErrorsContext.Provider value={errors}>
      <form
        method="dialog"
        noValidate
        onSubmit={enviar}
        className="space-y-6 rounded-xs border border-linha bg-superficie/70 p-5 sm:p-8"
      >
        <p className="text-[0.9375rem] leading-7 text-tinta-2">
          {faltamSocios
            ? "Seu cadastro é de antes destes campos. Informe os sócios e responda às perguntas abaixo para seguirmos com as seguradoras. Isso é feito uma vez só."
            : "Faltam algumas respostas para seguirmos com as seguradoras. Isso é feito uma vez só."}
        </p>
        {faltamSocios ? (
          <>
            <SecaoSocios socios={socios} responsavel={responsavel} aoMudar={(l, r) => { setSocios(l); setResponsavel(r); }} />
            <PerguntasNovas perguntas={perguntas} aoMudar={setPerguntas} so={so} />
          </>
        ) : (
          <PerguntasDaCorretora perguntas={perguntas} aoMudar={setPerguntas} so={so} />
        )}
        <div className="space-y-4 border-t border-linha pt-6">
          <Turnstile ref={captcha} action="completar" onToken={setVerificacao} />
          <Button type="submit" size="lg" disabled={enviando}>
            {enviando ? "Enviando…" : faltamSocios ? "Enviar dados dos sócios" : "Enviar respostas"}
          </Button>
          <div aria-live="assertive">
            {aviso && <p role="alert" className="rounded-xs border border-perigo/60 bg-perigo/10 px-5 py-4 text-tinta">{aviso}</p>}
          </div>
        </div>
      </form>
    </ErrorsContext.Provider>
  );
}

/** Link "completar" (regra 5): token só do fragmento, enviado no corpo; adiciona seguradoras e pede o que falta. */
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
  const [socios, setSocios] = useState<SocioDoc[]>([]);
  const [faltamDados, setFaltamDados] = useState(false);
  const [emAberto, setEmAberto] = useState<string[]>([]);
  function aplicarLido(r: CompletarLido) {
    setDocumentos(r.documentos);
    setSocios(sociosDoLink(r));
    setFaltamDados(r.faltam_dados);
    setEmAberto(r.perguntas ?? []);
  }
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
      aplicarLido(r);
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
        aplicarLido,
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
  const envio = tokenDocumentos ? <EnvioDocumentos token={tokenDocumentos} documentos={documentos} socios={socios} /> : null;
  const dadosNovos = (faltamDados || emAberto.length > 0) && tokenDocumentos ? (
    <CompletarDados
      key={faltamDados ? "socios" : "perguntas"}
      token={tokenDocumentos}
      faltamSocios={faltamDados}
      so={emAberto}
      aoConcluir={() => void publico.lerCompletar(tokenDocumentos).then(aplicarLido, () => { setFaltamDados(false); setEmAberto([]); })}
    />
  ) : null;
  if (estado === "enviado") return (
    <div className="mx-auto max-w-3xl space-y-8">
      <p role="status" className="rounded-xs border border-dourado/50 bg-superficie px-5 py-4 text-tinta">
        Recebemos sua solicitação para completar o cadastro.
      </p>
      {aviso && <p role="alert" className="rounded-xs border border-perigo/60 bg-perigo/10 px-5 py-4 text-tinta">{aviso}</p>}
      {dadosNovos}
      <div className="rounded-xs border border-linha bg-superficie/70 p-6 sm:p-8">
        {envio}
      </div>
    </div>
  );

  const marcadas = catalogo.filter(s => escolhidas.includes(s.seguradora));
  return (
    <div className="mx-auto max-w-3xl space-y-10">
      {dadosNovos}
      <form
        method="dialog"
        noValidate
        onSubmit={enviar}
        className="space-y-8 rounded-xs border border-linha bg-superficie/70 p-5 shadow-[0_18px_44px_-30px_rgba(10,14,23,0.32)] sm:p-8"
      >
        {avisoSemJs}
        <p className="text-[0.9375rem] leading-7 text-tinta-2">
          Link válido até <strong className="font-semibold tabular-nums text-tinta">{expira}</strong>. Por aqui você adiciona seguradoras: os dados já enviados não aparecem nem mudam.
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
