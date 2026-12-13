"use client";

import { useContext, type ComponentProps } from "react";
import { Plus, Trash2 } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  campoSocio,
  MAX_SOCIOS,
  OPCIONAIS_SOCIO,
  reais,
  socioVazio,
  TIPOS_SOCIO,
  type CampoSocio,
  type PerguntasForm,
  type SocioForm,
} from "@/lib/socios";
import { choiceClass, describedBy, ErrorsContext, FieldError, hintClass, optionClass, TextField } from "./comum";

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

/** Spec 026, regras 4 e 5: retenção do INSS e cadastro em outra corretora. */
export function PerguntasNovas({ perguntas, aoMudar }: { perguntas: PerguntasForm; aoMudar: (p: PerguntasForm) => void }) {
  const mudar = (parte: Partial<PerguntasForm>) => aoMudar({ ...perguntas, ...parte });
  return (
    <div className="min-w-0 space-y-5 border-t border-linha pt-7">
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
    </div>
  );
}
