"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { Building2, Check } from "lucide-react";
import { BorderBeam } from "@/components/fx/border-beam";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { Turnstile, type TurnstileHandle } from "@/components/forms/turnstile";
import { VOLTE_EM_INSTANTES } from "@/components/forms/cadastro-form";
import { EnvioDocumentos } from "@/components/forms/envio-documentos";
import { partnerLogos } from "@/data/partners";
import { resolverSeguradoraId } from "@/data/seguradoras-ramos";
import { describedBy, ErrorsContext, FieldError, type Errors } from "@/components/forms/cadastro/comum";
import { AceiteItem } from "@/components/forms/cadastro/etapa-consentimento";
import { PerguntasDaCorretora, PerguntasNovas, SecaoSocios } from "@/components/forms/cadastro/secao-socios";
import { campoDoFormulario, ITENS_ACEITE, montarAceite, textoCiencia, type Documento } from "@/lib/cadastro";
import {
  ErroPublico,
  publico,
  type CompletarEquipe,
  type CompletarLido,
  type DadosMascarados,
  type SeguradoraPublica,
} from "@/lib/publico";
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

const MAX_ERRO_APONTADO = 1000;

const CAMPOS_EQUIPE: { campo: keyof DadosMascarados; label: string; mono?: boolean }[] = [
  { campo: "cnpj", label: "CNPJ", mono: true },
  { campo: "razao_social", label: "Razão social" },
  { campo: "susep", label: "SUSEP", mono: true },
  { campo: "cep", label: "CEP", mono: true },
  { campo: "logradouro", label: "Logradouro" },
  { campo: "bairro", label: "Bairro" },
  { campo: "cidade", label: "Cidade" },
  { campo: "uf", label: "UF" },
  { campo: "contato_nome", label: "Nome do contato" },
  { campo: "email", label: "E-mail" },
  { campo: "telefone", label: "Telefone", mono: true },
  { campo: "whatsapp", label: "WhatsApp", mono: true },
];

/** Só 422 no campo `token` significa link inválido; rede, 503 e outros erros permitem tentar de novo. */
export function ehTokenInvalido(erro: unknown) {
  return erro instanceof ErroPublico && erro.status === 422 && erro.campo === "token";
}

/** Sócios do pedido para o upload: o link só sabe a ordem e quem tem SUSEP (spec 026). */
export function sociosDoLink(r: Pick<CompletarLido, "socios" | "socios_susep">): SocioDoc[] {
  return Array.from({ length: r.socios }, (_, i) => ({ ordem: i + 1, nome: `Sócio ${i + 1}`, comSusep: r.socios_susep.includes(i + 1) }));
}

function GradeSeguradoras({
  legenda,
  descricao,
  lista,
  escolhidas,
  aoAlternar,
  borda = false,
}: {
  legenda: string;
  descricao?: string;
  lista: SeguradoraPublica[];
  escolhidas: string[];
  aoAlternar: (seguradora: string, marcada: boolean) => void;
  borda?: boolean;
}) {
  return (
    <fieldset className={cn("space-y-3", borda && "border-t border-linha pt-6")}>
      <legend className="text-[0.9375rem] font-semibold text-tinta">{legenda}</legend>
      {descricao && <p className="text-sm leading-6 text-tinta-suave">{descricao}</p>}
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {lista.map(s => {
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
                  onChange={e => aoAlternar(s.seguradora, e.target.checked)}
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
      <FieldError name="seguradoras" />
    </fieldset>
  );
}

function SecaoDadosEquipe({ dados }: { dados: DadosMascarados }) {
  return (
    <section aria-labelledby="equipe-dados-titulo" className="space-y-3 border-t border-linha pt-6">
      <h2 id="equipe-dados-titulo" className="text-[0.9375rem] font-semibold text-tinta">
        Confira os dados que a Schmid preencheu
      </h2>
      <dl className="grid gap-3 rounded-xs border border-linha bg-fundo p-4 text-sm sm:grid-cols-2 lg:grid-cols-3">
        {CAMPOS_EQUIPE.map(({ campo, label, mono }) => (
          <div key={campo} className="min-w-0">
            <dt className="text-xs text-tinta-suave">{label}</dt>
            <dd className={cn("mt-0.5 break-words font-medium text-tinta", mono && "tabular-nums")}>
              {dados[campo]?.trim() || "—"}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

/** Pedido de antes dos sócios (spec 026, regra 7) ou das perguntas (specs 039 e 044): o link pede o que
 * falta uma vez só. `faltamSocios` inclui sócios + INSS/outra corretora; `so` limita as demais. */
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

/** Link "completar" (regra 5 e spec 044): token só do fragmento, enviado no corpo; adiciona seguradoras ou aceita pedido da equipe. */
export function CompletarForm() {
  const token = useRef<string | null>(null);
  const captcha = useRef<TurnstileHandle>(null);
  const [estado, setEstado] = useState<Estado>("lendo");
  const [tentativa, setTentativa] = useState(0);
  const [expira, setExpira] = useState("");
  const [catalogo, setCatalogo] = useState<SeguradoraPublica[]>([]);
  const [escolhidas, setEscolhidas] = useState<string[]>([]);
  const [aceites, setAceites] = useState<Record<string, boolean>>({});
  const [erroApontado, setErroApontado] = useState("");
  const [errors, setErrors] = useState<Errors>({});
  const [verificacao, setVerificacao] = useState<string | null>(null);
  const [aviso, setAviso] = useState("");
  const [confirmacao, setConfirmacao] = useState("");
  const [enviando, setEnviando] = useState(false);

  const [documentos, setDocumentos] = useState<Documento[]>([]);
  const [socios, setSocios] = useState<SocioDoc[]>([]);
  const [faltamDados, setFaltamDados] = useState(false);
  const [emAberto, setEmAberto] = useState<string[]>([]);
  const [equipe, setEquipe] = useState<CompletarEquipe | null>(null);
  function aplicarLido(r: CompletarLido) {
    setDocumentos(r.documentos);
    setSocios(sociosDoLink(r));
    setFaltamDados(r.faltam_dados);
    setEmAberto(r.perguntas ?? []);
    const eq = r.equipe ?? null;
    setEquipe(eq);
    if (eq) {
      setEscolhidas(atuais => atuais.filter(seg => eq.seguradoras.includes(seg)));
    }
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

  const seguradorasEquipe = equipe ? catalogo.filter(s => equipe.seguradoras.includes(s.seguradora)) : [];

  function alternarSeguradoraEquipe(seguradora: string, marcada: boolean) {
    setEscolhidas(a => (marcada ? (a.includes(seguradora) ? a : [...a, seguradora]) : a.filter(x => x !== seguradora)));
    if (!marcada) {
      setAceites(prev => {
        if (!(`ciencia_${seguradora}` in prev)) return prev;
        const proximo = { ...prev };
        delete proximo[`ciencia_${seguradora}`];
        return proximo;
      });
    }
    setErrors(prev => ({ ...prev, seguradoras: "", aceite: "" }));
  }

  function alternarAceiteEquipe(chave: string, marcado: boolean) {
    setAceites(prev => ({ ...prev, [chave]: marcado }));
    setErrors(prev => ({ ...prev, [chave]: "", aceite: "" }));
  }

  async function enviar(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setAviso("");
    const tokenAtual = token.current;
    if (!tokenAtual) return setEstado("invalido");

    if (!equipe) {
      if (!escolhidas.length) return setAviso("Escolha pelo menos uma seguradora.");
      if (!event.currentTarget.checkValidity()) return setAviso("Marque todos os itens do consentimento.");
      if (!verificacao) return setAviso("Faça a verificação de segurança antes de enviar.");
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
      return;
    }

    const erroTexto = erroApontado.replace(/\u0000/g, "").trim();
    const aceita = escolhidas.length > 0;
    const novosErros: Errors = {};
    if (!aceita && !erroTexto) {
      if (seguradorasEquipe.length > 0) {
        novosErros.seguradoras = "Escolha pelo menos uma seguradora ou informe um erro encontrado.";
        setErrors(novosErros);
        return setAviso("Escolha pelo menos uma seguradora para aceitar ou informe um erro encontrado.");
      }
      novosErros.erro_apontado = "Descreva o erro encontrado antes de enviar.";
      setErrors(novosErros);
      return setAviso("Descreva o erro encontrado antes de enviar.");
    }
    if (erroTexto.length > MAX_ERRO_APONTADO) {
      novosErros.erro_apontado = `O texto pode ter no máximo ${MAX_ERRO_APONTADO} caracteres.`;
      setErrors(novosErros);
      return setAviso("Confira os campos marcados.");
    }
    const marcadasEquipe = seguradorasEquipe.filter(s => escolhidas.includes(s.seguradora));
    if (aceita) {
      const chaves = [
        ...ITENS_ACEITE.map(i => `aceite_${i.codigo}`),
        ...marcadasEquipe.map(s => `ciencia_${s.seguradora}`),
      ];
      const faltando = chaves.filter(k => !aceites[k]);
      if (faltando.length > 0) {
        for (const k of faltando) novosErros[k] = "Marque esta opção para continuar.";
        novosErros.aceite = "Marque todos os itens do consentimento.";
        setErrors(novosErros);
        return setAviso("Marque todos os itens do consentimento.");
      }
    }
    if (!verificacao) return setAviso("Faça a verificação de segurança antes de enviar.");
    setErrors({});
    setEnviando(true);
    try {
      const aceite = aceita ? await montarAceite(marcadasEquipe) : undefined;
      await publico.completar(
        {
          token: tokenAtual,
          ...(aceita ? { seguradoras: escolhidas, aceite } : {}),
          ...(erroTexto ? { erro_apontado: erroTexto } : {}),
        },
        verificacao,
      );
      setConfirmacao(
        aceita && erroTexto
          ? "Recebemos seu aceite e o apontamento de erro."
          : aceita
            ? "Recebemos seu aceite para o cadastro."
            : "Recebemos o apontamento de erro. A equipe da Schmid vai conferir.",
      );
      setEscolhidas([]);
      setAceites({});
      setErroApontado("");
      setVerificacao(null);
      setEstado("enviado");
      void publico.lerCompletar(tokenAtual).then(
        aplicarLido,
        () => setAviso("Não foi possível atualizar a lista do pedido. Reabra o link para consultar a lista atual."),
      );
    } catch (erro) {
      if (ehTokenInvalido(erro)) setEstado("invalido");
      else if (erro instanceof ErroPublico && erro.status === 422 && erro.campo === "erro_apontado") {
        setErrors({ erro_apontado: "Confira o texto informado (até 1.000 caracteres)." });
        setAviso("Confira os campos marcados.");
      } else if (erro instanceof ErroPublico && erro.status === 422 && erro.campo === "seguradoras") {
        setErrors({ seguradoras: "Alguma seguradora escolhida não está mais disponível para aceite." });
        setAviso("Atualizamos as seguradoras disponíveis para aceite.");
        void publico.lerCompletar(tokenAtual).then(aplicarLido, () => undefined);
      } else if (erro instanceof ErroPublico && erro.status === 422 && erro.campo?.startsWith("aceite")) {
        setErrors({ aceite: "Confira os itens do consentimento." });
        setAviso("Marque todos os itens do consentimento.");
      } else setAviso(erro instanceof ErroPublico && erro.foraDoAr ? VOLTE_EM_INSTANTES : "Não foi possível enviar agora. Tente de novo em instantes.");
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
        {equipe ? confirmacao || "Recebemos seu aceite para o cadastro." : "Recebemos sua solicitação para completar o cadastro."}
      </p>
      {equipe && equipe.seguradoras.length > 0 && (
        <div className="flex flex-col gap-3 rounded-xs border border-linha bg-fundo p-4 sm:flex-row sm:items-center sm:justify-between">
          <p className="text-sm leading-6 text-tinta-2">
            Ainda {equipe.seguradoras.length === 1 ? "há 1 seguradora aguardando" : `há ${equipe.seguradoras.length} seguradoras aguardando`} aceite. Você pode aceitar agora ou voltar a este link até <strong className="font-semibold tabular-nums text-tinta">{expira}</strong>.
          </p>
          <Button
            type="button"
            variant="outline"
            onClick={() => {
              setEscolhidas([]);
              setAceites({});
              setErroApontado("");
              setErrors({});
              setAviso("");
              setVerificacao(null);
              setEstado("pronto");
            }}
          >
            Aceitar seguradoras
          </Button>
        </div>
      )}
      {aviso && <p role="alert" className="rounded-xs border border-perigo/60 bg-perigo/10 px-5 py-4 text-tinta">{aviso}</p>}
      {dadosNovos}
      <div className="rounded-xs border border-linha bg-superficie/70 p-6 sm:p-8">
        {envio}
      </div>
    </div>
  );

  if (equipe) {
    const marcadasEquipe = seguradorasEquipe.filter(s => escolhidas.includes(s.seguradora));
    const temErroTexto = erroApontado.replace(/\u0000/g, "").trim().length > 0;
    const rotuloBotaoEquipe = enviando
      ? "Enviando…"
      : escolhidas.length > 0 && temErroTexto
        ? "Confirmar aceite e enviar aviso"
        : escolhidas.length > 0 || (seguradorasEquipe.length > 0 && !temErroTexto)
          ? "Confirmar aceite"
          : "Enviar aviso de erro";

    return (
      <div className="mx-auto max-w-3xl space-y-10">
        <ErrorsContext.Provider value={errors}>
          <form
            method="dialog"
            noValidate
            onSubmit={enviar}
            className="space-y-8 rounded-xs border border-linha bg-superficie/70 p-5 shadow-[0_18px_44px_-30px_rgba(10,14,23,0.32)] sm:p-8"
          >
            {avisoSemJs}
            <p className="text-[0.9375rem] leading-7 text-tinta-2">
              Link válido até <strong className="font-semibold tabular-nums text-tinta">{expira}</strong>. Confira os dados que a Schmid preencheu, escolha as seguradoras para aceitar e confirme o consentimento.
            </p>

            <SecaoDadosEquipe dados={equipe.dados} />

            {seguradorasEquipe.length > 0 ? (
              <GradeSeguradoras
                legenda="Seguradoras para aceite"
                descricao="Marque as seguradoras em que deseja confirmar o cadastro agora. Todas começam desmarcadas."
                lista={seguradorasEquipe}
                escolhidas={escolhidas}
                aoAlternar={alternarSeguradoraEquipe}
                borda
              />
            ) : (
              <p role="status" className="rounded-xs border border-linha bg-fundo px-4 py-3 text-sm text-tinta-2">
                Todas as seguradoras deste pedido já foram aceitas.
              </p>
            )}

            {seguradorasEquipe.length > 0 && (
              <fieldset
                className="space-y-3 border-t border-linha pt-6"
                aria-describedby={describedBy("consentimento-equipe-nota", errors.aceite && "aceite-erro")}
              >
                <legend className="text-[0.9375rem] font-semibold text-tinta">Consentimento (LGPD)</legend>
                <p id="consentimento-equipe-nota" className="text-[0.9375rem] leading-7 text-tinta-2">
                  Os dados e documentos do cadastro destinam-se exclusivamente ao credenciamento junto às seguradoras escolhidas, conforme a LGPD (Lei nº 13.709/2018). Consulte a{" "}
                  <Link href="/privacidade" className="link">
                    política de privacidade
                  </Link>
                  .
                </p>
                {ITENS_ACEITE.map(item => {
                  const chave = `aceite_${item.codigo}`;
                  return (
                    <AceiteItem
                      key={item.codigo}
                      name={chave}
                      checked={Boolean(aceites[chave])}
                      required={escolhidas.length > 0}
                      onChange={marcado => alternarAceiteEquipe(chave, marcado)}
                    >
                      {item.texto}
                    </AceiteItem>
                  );
                })}
                {marcadasEquipe.map(s => {
                  const chave = `ciencia_${s.seguradora}`;
                  return (
                    <AceiteItem
                      key={s.seguradora}
                      name={chave}
                      checked={Boolean(aceites[chave])}
                      required={escolhidas.length > 0}
                      onChange={marcado => alternarAceiteEquipe(chave, marcado)}
                    >
                      {textoCiencia(s.nome)}
                    </AceiteItem>
                  );
                })}
                <FieldError name="aceite" />
              </fieldset>
            )}

            <div className="space-y-2 border-t border-linha pt-6">
              <Label htmlFor="erro_apontado">
                Encontrou algum erro?
                <span className="font-normal text-tinta-suave"> (opcional)</span>
              </Label>
              <p id="erro_apontado-hint" className="text-sm leading-6 text-tinta-suave">
                Se algum dado acima estiver errado ou desatualizado, descreva aqui (até 1.000 caracteres). Pode ser enviado sozinho ou junto com o aceite.
              </p>
              <Textarea
                id="erro_apontado"
                name="erro_apontado"
                maxLength={MAX_ERRO_APONTADO}
                value={erroApontado}
                onChange={e => {
                  setErroApontado(e.target.value);
                  if (errors.erro_apontado) setErrors(prev => ({ ...prev, erro_apontado: "" }));
                }}
                aria-invalid={errors.erro_apontado ? true : undefined}
                aria-describedby={describedBy("erro_apontado-hint", errors.erro_apontado && "erro_apontado-erro")}
                placeholder="Ex.: O telefone ou o endereço mudou..."
              />
              <div className="flex items-center justify-between gap-3">
                <FieldError name="erro_apontado" />
                <p className="ml-auto text-xs tabular-nums text-tinta-suave">
                  {erroApontado.length}/{MAX_ERRO_APONTADO}
                </p>
              </div>
            </div>

            <div className="space-y-4 border-t border-linha pt-6">
              <Turnstile ref={captcha} action="completar" onToken={setVerificacao} />
              <Button type="submit" size="lg" disabled={enviando}>
                {rotuloBotaoEquipe}
              </Button>
              <div aria-live="assertive">
                {aviso && <p role="alert" className="rounded-xs border border-perigo/60 bg-perigo/10 px-5 py-4 text-tinta">{aviso}</p>}
              </div>
            </div>
          </form>
        </ErrorsContext.Provider>

        {dadosNovos}

        {envio && (
          <div className="rounded-xs border border-linha bg-superficie/70 p-5 sm:p-8">
            {envio}
          </div>
        )}
      </div>
    );
  }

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

        <GradeSeguradoras
          legenda="Seguradoras a adicionar"
          lista={catalogo}
          escolhidas={escolhidas}
          aoAlternar={(seg, marcada) => setEscolhidas(a => marcada ? [...a, seg] : a.filter(x => x !== seg))}
        />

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
