"use client";

import { useContext, useMemo, useState, type ComponentProps } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  campoSocio,
  MAX_RANKING,
  MAX_SOCIOS,
  OPCIONAIS_SOCIO,
  LINHAS_NEGOCIO_ZURICH,
  REGIMES_TRIBUTARIOS,
  PERGUNTAS_039,
  reais,
  socioVazio,
  somaRanking,
  TIPOS_SOCIO,
  type CampoSocio,
  type ItemRanking,
  type PerguntasForm,
  type SocioForm,
} from "@/lib/socios";
import { choiceClass, describedBy, ErrorsContext, FieldError, hintClass, optionClass, TextField, type Errors } from "./comum";

type Campo = { campo: CampoSocio; label: string; span?: boolean } & Omit<ComponentProps<typeof Input>, "name">;

const CAMPOS: Campo[] = [
  { campo: "nome", label: "Nome completo", autoComplete: "off", span: true },
  { campo: "cpf", label: "CPF", inputMode: "numeric", placeholder: "000.000.000-00" },
  { campo: "nascimento", label: "Data de nascimento", type: "date" },
  { campo: "rg", label: "RG" },
  { campo: "rg_orgao", label: "Órgão emissor do RG", placeholder: "SSP" },
  { campo: "rg_uf", label: "UF do RG", maxLength: 2, placeholder: "ES" },
  { campo: "rg_emissao", label: "Data de emissão do RG", type: "date" },
  { campo: "quota", label: "Quota no capital social (R$)", inputMode: "decimal" },
  { campo: "susep", label: "SUSEP do sócio" },
  { campo: "celular", label: "Celular", type: "tel", placeholder: "(27) 90000-0000" },
  { campo: "telefone_fixo", label: "Telefone fixo", type: "tel" },
  { campo: "email", label: "E-mail", type: "email", spellCheck: false, span: true },
  { campo: "cep", label: "CEP", inputMode: "numeric", placeholder: "00000-000" },
  { campo: "logradouro", label: "Logradouro" },
  { campo: "numero", label: "Número" },
  { campo: "complemento", label: "Complemento" },
  { campo: "bairro", label: "Bairro" },
  { campo: "cidade", label: "Cidade" },
  { campo: "uf", label: "UF", maxLength: 2, placeholder: "ES" },
];

export interface SecaoSociosProps {
  socios: SocioForm[];
  responsavel: number | null;
  capital?: number | null;
  aoMudar: (socios: SocioForm[], responsavel: number | null) => void;
}

/** Spec 026: sócios da corretora (até 10). Nada disso vai para o rascunho. */
export function SecaoSocios({ socios, responsavel, capital, aoMudar }: SecaoSociosProps) {
  const errors = useContext(ErrorsContext);
  const mudar = (i: number, parte: Partial<SocioForm>) =>
    aoMudar(socios.map((s, j) => (j === i ? { ...s, ...parte } : s)), responsavel);
  function remover(i: number) {
    const resto = socios.filter((_, j) => j !== i);
    aoMudar(resto, responsavel === null || responsavel === i ? null : responsavel > i ? responsavel - 1 : responsavel);
  }
  return (
    <fieldset
      id="socios"
      className="min-w-0 space-y-5 border-t border-linha pt-7"
      aria-describedby={describedBy("socios-hint", errors.socios && "socios-erro")}
    >
      <legend className="text-[0.9375rem] font-semibold text-tinta">Sócios</legend>
      <p id="socios-hint" className={hintClass}>
        Informe todos os sócios do contrato social e o responsável técnico. Pelo menos um precisa ter SUSEP ou ser o responsável técnico.
        {capital != null && <> A soma das quotas precisa ser igual ao capital social da Receita: <strong className="font-semibold text-tinta">{reais(capital)}</strong>.</>}
      </p>
      <FieldError name="socios" />
      {socios.map((s, i) => (
        <fieldset key={i} className="min-w-0 space-y-4 rounded-xs border border-linha bg-fundo p-4">
          <div className="flex items-center justify-between gap-3">
            <legend className="float-left text-[0.9375rem] font-semibold text-tinta">Sócio {i + 1}</legend>
            {socios.length > 1 && (
              <Button type="button" variant="outline" onClick={() => remover(i)} aria-label={`Remover sócio ${i + 1}`}>
                <Trash2 aria-hidden="true" className="size-4" />
                Remover
              </Button>
            )}
          </div>
          <div
            role="radiogroup"
            aria-label={`Tipo do sócio ${i + 1}`}
            aria-describedby={describedBy(errors[campoSocio(i, "tipo")] && campoSocio(i, "tipo") + "-erro")}
            className="clear-both grid gap-2 sm:grid-cols-3"
          >
            {TIPOS_SOCIO.map(t => (
              <label key={t.valor} className={optionClass}>
                <input
                  type="radio"
                  name={campoSocio(i, "tipo")}
                  value={t.valor}
                  required
                  checked={s.tipo === t.valor}
                  onChange={() => mudar(i, { tipo: t.valor, ...(t.valor === "sem_susep" ? { susep: "" } : {}) })}
                  className={choiceClass}
                />
                <span>{t.rotulo}</span>
              </label>
            ))}
          </div>
          <FieldError name={campoSocio(i, "tipo")} />
          <label className={optionClass}>
            <input
              type="radio"
              name="socio_responsavel"
              value={i}
              required
              checked={responsavel === i}
              onChange={() => aoMudar(socios, i)}
              className={choiceClass}
            />
            <span>Este sócio é o responsável pela corretora</span>
          </label>
          {i === socios.length - 1 && <FieldError name="socio_responsavel" />}
          <div className="grid gap-5 sm:grid-cols-2">
            {CAMPOS.filter(c => c.campo !== "susep" || (s.tipo && s.tipo !== "sem_susep")).map(({ campo, label, ...props }) => (
              <TextField
                key={campo}
                {...props}
                name={campoSocio(i, campo)}
                label={label}
                required={!OPCIONAIS_SOCIO.has(campo) || campo === "susep"}
                value={s[campo]}
                onChange={e => mudar(i, { [campo]: e.target.value })}
              />
            ))}
          </div>
        </fieldset>
      ))}
      {socios.length < MAX_SOCIOS && (
        <Button type="button" variant="outline" onClick={() => aoMudar([...socios, socioVazio()], responsavel)}>
          <Plus aria-hidden="true" className="size-4" />
          Adicionar sócio
        </Button>
      )}
    </fieldset>
  );
}

function SimNao({ nome, legenda, valor, aoMudar }: { nome: string; legenda: string; valor: string; aoMudar: (v: "sim" | "nao") => void }) {
  const errors = useContext(ErrorsContext);
  return (
    <fieldset className="min-w-0 space-y-2" aria-describedby={describedBy(errors[nome] && nome + "-erro")}>
      <legend className="text-[0.9375rem] font-medium text-tinta">{legenda}</legend>
      <div className="grid gap-2 sm:grid-cols-2">
        {(["sim", "nao"] as const).map(v => (
          <label key={v} className={optionClass}>
            <input type="radio" name={nome} value={v} required checked={valor === v} onChange={() => aoMudar(v)} className={choiceClass} />
            <span>{v === "sim" ? "Sim" : "Não"}</span>
          </label>
        ))}
      </div>
      <FieldError name={nome} />
    </fieldset>
  );
}

function PerguntasInssEOutra({
  perguntas,
  aoMudar,
  mostrarInss = true,
  mostrarOutra = true,
}: {
  perguntas: PerguntasForm;
  aoMudar: (p: PerguntasForm) => void;
  mostrarInss?: boolean;
  mostrarOutra?: boolean;
}) {
  const mudar = (parte: Partial<PerguntasForm>) => aoMudar({ ...perguntas, ...parte });
  return (
    <>
      {mostrarInss && (
        <>
          <SimNao
            nome="retem_inss"
            legenda="Alguma seguradora já retém o INSS das comissões da corretora?"
            valor={perguntas.retem_inss}
            aoMudar={v => mudar({ retem_inss: v })}
          />
          {perguntas.retem_inss === "sim" && (
            <div className="grid gap-5 sm:grid-cols-2">
              <TextField name="retem_inss_seguradora" label="Seguradora que retém" required value={perguntas.retem_inss_seguradora} onChange={e => mudar({ retem_inss_seguradora: e.target.value })} />
              <TextField name="retem_inss_cnpj" label="CNPJ da seguradora" required inputMode="numeric" value={perguntas.retem_inss_cnpj} onChange={e => mudar({ retem_inss_cnpj: e.target.value })} />
            </div>
          )}
        </>
      )}
      {mostrarOutra && (
        <>
          <SimNao
            nome="outra_corretora"
            legenda="Os sócios participam de outra corretora?"
            valor={perguntas.outra_corretora}
            aoMudar={v => mudar({ outra_corretora: v })}
          />
          {perguntas.outra_corretora === "sim" && (
            <div className="grid gap-5 sm:grid-cols-3">
              {perguntas.outras_corretoras_cnpj.map((c, i) => (
                <TextField
                  key={i}
                  name={`outras_corretoras_cnpj_${i}`}
                  label={`CNPJ da corretora ${i + 1}`}
                  required={i === 0}
                  inputMode="numeric"
                  value={c}
                  onChange={e => {
                    const lista = [...perguntas.outras_corretoras_cnpj] as PerguntasForm["outras_corretoras_cnpj"];
                    lista[i] = e.target.value;
                    mudar({ outras_corretoras_cnpj: lista });
                  }}
                />
              ))}
            </div>
          )}
        </>
      )}
    </>
  );
}

/** Spec 026, regras 4 e 5: retenção do INSS e cadastro em outra corretora. */
export function PerguntasNovas({ perguntas, aoMudar, so }: {
  perguntas: PerguntasForm; aoMudar: (p: PerguntasForm) => void; so?: readonly string[];
}) {
  return (
    <div className="min-w-0 space-y-5 border-t border-linha pt-7">
      <PerguntasInssEOutra perguntas={perguntas} aoMudar={aoMudar} />
      <PerguntasDaCorretora
        perguntas={perguntas}
        aoMudar={aoMudar}
        so={so?.filter(k => k !== "retem_inss" && k !== "outra_corretora")}
      />
    </div>
  );
}

/** Spec 039: perguntas para todas as corretoras. `so` = só as que o link "completar" pede. */
export function PerguntasDaCorretora({ perguntas, aoMudar, so = PERGUNTAS_039 }: {
  perguntas: PerguntasForm; aoMudar: (p: PerguntasForm) => void; so?: readonly string[];
}) {
  const errors = useContext(ErrorsContext);
  const [errosSuprimidos, setErrosSuprimidos] = useState<Errors | null>(null);
  const ocultarRanking = errosSuprimidos === errors;
  const errorsVisiveis = useMemo(
    () =>
      ocultarRanking
        ? Object.fromEntries(Object.entries(errors).filter(([k]) => !k.startsWith("ranking_")))
        : errors,
    [errors, ocultarRanking],
  );
  const mudar = (parte: Partial<PerguntasForm>) => aoMudar({ ...perguntas, ...parte });
  const itens = perguntas.ranking_seguradoras;
  const mudarItem = (i: number, parte: Partial<ItemRanking>) =>
    mudar({ ranking_seguradoras: itens.map((r, j) => (j === i ? { ...r, ...parte } : r)) });
  return (
    <>
      <PerguntasInssEOutra
        perguntas={perguntas}
        aoMudar={aoMudar}
        mostrarInss={so.includes("retem_inss")}
        mostrarOutra={so.includes("outra_corretora")}
      />
      {so.includes("relacao_youse") && (
        <SimNao
          nome="relacao_youse"
          legenda="Alguém da corretora tem relacionamento com funcionário da Youse ou da CNP?"
          valor={perguntas.relacao_youse}
          aoMudar={v => mudar({ relacao_youse: v })}
        />
      )}
      {so.includes("relacao_youse") && perguntas.relacao_youse === "sim" && (
        <div className="grid gap-5 sm:grid-cols-3">
          <TextField name="relacao_youse_tipo" label="Tipo de relacionamento" required maxLength={200} value={perguntas.relacao_youse_tipo} onChange={e => mudar({ relacao_youse_tipo: e.target.value })} />
          <TextField name="relacao_youse_nome" label="Nome do funcionário" required maxLength={200} autoComplete="off" value={perguntas.relacao_youse_nome} onChange={e => mudar({ relacao_youse_nome: e.target.value })} />
          <TextField name="relacao_youse_area" label="Área do funcionário" required maxLength={200} value={perguntas.relacao_youse_area} onChange={e => mudar({ relacao_youse_area: e.target.value })} />
        </div>
      )}
      {(so.includes("producao_zurich") || so.includes("patrimonio_liquido")) && (
        <div className="grid gap-5 sm:grid-cols-2">
          {so.includes("producao_zurich") && (
            <TextField name="producao_zurich" label="Quanto a corretora produz por ano na Zurich (R$)" hint="Ainda não produz na Zurich? Informe 0." required inputMode="decimal" value={perguntas.producao_zurich} onChange={e => mudar({ producao_zurich: e.target.value })} />
          )}
          {so.includes("patrimonio_liquido") && (
            <TextField name="patrimonio_liquido" label="Patrimônio líquido da corretora (R$)" hint="O valor do último balanço, não o capital social." required inputMode="decimal" value={perguntas.patrimonio_liquido} onChange={e => mudar({ patrimonio_liquido: e.target.value })} />
          )}
        </div>
      )}
      {so.includes("linha_negocio_zurich") && (
        <div className="min-w-0 space-y-2">
          <Label htmlFor="linha_negocio_zurich">Principal linha de negócio na Zurich</Label>
          <select
            id="linha_negocio_zurich"
            name="linha_negocio_zurich"
            required
            value={perguntas.linha_negocio_zurich}
            onChange={e => mudar({ linha_negocio_zurich: e.target.value })}
            aria-invalid={errorsVisiveis.linha_negocio_zurich ? true : undefined}
            aria-describedby={describedBy(errorsVisiveis.linha_negocio_zurich && "linha_negocio_zurich-erro")}
            className="h-12 w-full rounded-xs border border-field bg-fundo px-4 text-base text-ink focus-visible:border-ink focus-visible:shadow-[0_0_0_3px_rgba(252,196,0,.45)] focus-visible:outline-none"
          >
            <option value="">Selecione uma opção</option>
            {LINHAS_NEGOCIO_ZURICH.map(l => <option key={l} value={l}>{l}</option>)}
          </select>
          <FieldError name="linha_negocio_zurich" />
        </div>
      )}
      {so.includes("regime_tributario") && (
        <div className="min-w-0 space-y-2">
          <Label htmlFor="regime_tributario">Regime tributário</Label>
          <select
            id="regime_tributario"
            name="regime_tributario"
            required
            value={perguntas.regime_tributario}
            onChange={e => mudar({ regime_tributario: e.target.value })}
            aria-invalid={errorsVisiveis.regime_tributario ? true : undefined}
            aria-describedby={describedBy(errorsVisiveis.regime_tributario && "regime_tributario-erro")}
            className="h-12 w-full rounded-xs border border-field bg-fundo px-4 text-base text-ink focus-visible:border-ink focus-visible:shadow-[0_0_0_3px_rgba(252,196,0,.45)] focus-visible:outline-none"
          >
            <option value="">Selecione uma opção</option>
            {REGIMES_TRIBUTARIOS.map(r => <option key={r} value={r}>{r}</option>)}
          </select>
          <FieldError name="regime_tributario" />
        </div>
      )}
      {so.includes("pep") && (
        <SimNao
          nome="pep"
          legenda="Você ou algum sócio se enquadra como PEP (pessoa politicamente exposta)?"
          valor={perguntas.pep}
          aoMudar={v => mudar({ pep: v })}
        />
      )}
      {so.includes("ranking_seguradoras") && (
        <ErrorsContext.Provider value={errorsVisiveis}>
          <fieldset
            id="ranking_seguradoras"
            className="min-w-0 space-y-4"
            aria-describedby={describedBy("ranking_seguradoras-hint", errorsVisiveis.ranking_seguradoras && "ranking_seguradoras-erro")}
          >
          <legend className="text-[0.9375rem] font-medium text-tinta">Em quais seguradoras a corretora mais produz?</legend>
          <p id="ranking_seguradoras-hint" className={hintClass}>
            Informe de 1 a {MAX_RANKING} seguradoras e o percentual de cada uma na sua produção. A soma precisa dar 100%.
          </p>
          <label className={optionClass}>
            <input
              type="checkbox"
              name="sem_ranking"
              checked={perguntas.sem_ranking}
              onChange={e => mudar({ sem_ranking: e.target.checked })}
              className={choiceClass}
            />
            <span>A corretora ainda não tem produção para informar</span>
          </label>
          {!perguntas.sem_ranking && (
            <>
              {itens.map((r, i) => (
                <div key={i} className="grid items-end gap-3 sm:grid-cols-[2fr_1fr_auto]">
                  <TextField name={`ranking_${i}_seguradora`} label={`Seguradora ${i + 1}`} required maxLength={100} value={r.seguradora} onChange={e => mudarItem(i, { seguradora: e.target.value })} />
                  <TextField name={`ranking_${i}_percentual`} label="Percentual (%)" aria-label={`Percentual (%) da seguradora ${i + 1}`} required inputMode="decimal" value={r.percentual} onChange={e => mudarItem(i, { percentual: e.target.value })} />
                  {itens.length > 1 && (
                    <Button
                      type="button"
                      variant="outline"
                      onClick={() => {
                        setErrosSuprimidos(errors);
                        mudar({ ranking_seguradoras: itens.filter((_, j) => j !== i) });
                      }}
                      aria-label={`Remover seguradora ${i + 1} do ranking`}
                    >
                      <Trash2 aria-hidden="true" className="size-4" />
                      Remover
                    </Button>
                  )}
                </div>
              ))}
              <p className={hintClass} aria-live="polite">
                Soma: <strong className="font-semibold tabular-nums text-tinta">{somaRanking(itens).toLocaleString("pt-BR")}%</strong>
              </p>
              {itens.length < MAX_RANKING && (
                <Button type="button" variant="outline" onClick={() => mudar({ ranking_seguradoras: [...itens, { seguradora: "", percentual: "" }] })}>
                  <Plus aria-hidden="true" className="size-4" />
                  Adicionar seguradora
                </Button>
              )}
            </>
          )}
          <FieldError name="ranking_seguradoras" />
        </fieldset>
        </ErrorsContext.Provider>
      )}
    </>
  );
}
