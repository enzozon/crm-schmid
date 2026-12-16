import { useId, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import {
  editarComplemento,
  lerSocios,
  type EditarComplemento,
  type Pedido,
  type Socio,
} from '../../pages/cadastros/api';
import { IconAlert, IconShield } from '../Icons';
import { ModalDialog } from '../ModalDialog';
import { mensagemErro } from './dialogos';

type Tipo = Socio['tipo'];

export const TIPO_SOCIO: Record<Tipo, string> = {
  com_susep: 'Sócio com SUSEP',
  sem_susep: 'Sócio sem SUSEP',
  responsavel_tecnico: 'Responsável técnico',
};

const CAMPOS = {
  nome: 'Nome',
  cpf: 'CPF',
  nascimento: 'Nascimento',
  rg: 'RG',
  rg_orgao: 'Órgão do RG',
  rg_uf: 'UF do RG',
  rg_emissao: 'Emissão do RG',
  quota: 'Quota (R$)',
  susep: 'SUSEP',
  celular: 'Celular',
  telefone_fixo: 'Telefone fixo',
  email: 'E-mail',
  cep: 'CEP',
  logradouro: 'Logradouro',
  numero: 'Número',
  complemento: 'Complemento',
  bairro: 'Bairro',
  cidade: 'Cidade',
  uf: 'UF',
} as const;
type Campo = keyof typeof CAMPOS;
const OPCIONAIS = new Set<Campo>(['telefone_fixo', 'complemento', 'susep']);
const DATAS = new Set<Campo>(['nascimento', 'rg_emissao']);

type Linha = { id: string | null; tipo: Tipo; responsavel: boolean } & Record<Campo, string>;

const ROTULOS: Record<string, string> = {
  socios: 'Sócios (composição ou soma das quotas)',
  'socios.responsavel': 'Sócio responsável',
  'socios.quota': 'Soma das quotas',
  retem_inss_seguradora: 'Seguradora que retém o INSS',
  retem_inss_cnpj: 'CNPJ da seguradora que retém',
  outras_corretoras_cnpj: 'CNPJs das outras corretoras',
  data_fundacao: 'Data de fundação',
  capital_social: 'Capital social',
  nome_fantasia: 'Nome fantasia',
};

/** Rótulo de um campo do 422 (`socios.<i>.<campo>` vira "Sócio i — Campo"). */
function rotulo(campo: string): string | undefined {
  const m = /^socios\.(\d+)\.(\w+)$/.exec(campo);
  if (m) return `Sócio ${Number(m[1]) + 1} — ${CAMPOS[m[2] as Campo] ?? m[2]}`;
  return ROTULOS[campo];
}

const MSG_SOCIO: Record<string, string> = {
  cpf: 'CPF precisa ter 11 dígitos válidos e não pode repetir outro sócio',
  nascimento: 'Data de nascimento inválida',
  rg_emissao: 'A emissão do RG precisa ser depois do nascimento e não pode ser futura',
  quota: 'A quota precisa ser maior que zero (só o responsável técnico pode ter zero)',
  celular: 'O celular precisa ter de 10 a 13 dígitos',
  telefone_fixo: 'O telefone fixo precisa ter de 10 a 13 dígitos',
  cep: 'CEP precisa ter 8 dígitos',
  susep: 'Informe a SUSEP deste sócio',
};

/** Onde mostrar o erro do 422: id do campo (sufixo) e mensagem em português. Só o nome do campo
 * chega da API, nunca o valor. */
function localizar(campo: string, id: (i: number, c: string) => string, p: string) {
  const m = /^socios\.(\d+)\.(\w+)$/.exec(campo);
  if (m?.[1] && m[2]) {
    return { alvo: id(Number(m[1]), m[2]), msg: MSG_SOCIO[m[2]] ?? 'Revise este campo' };
  }
  const fixos: Record<string, { alvo: string; msg: string }> = {
    socios: { alvo: id(0, 'tipo'), msg: 'Ao menos um sócio precisa ter SUSEP' },
    'socios.responsavel': { alvo: id(0, 'responsavel'), msg: 'Marque exatamente um sócio como responsável' },
    'socios.quota': {
      alvo: `${p}-capital`,
      msg: 'A soma das cotas precisa ser igual ao capital social',
    },
    retem_inss_seguradora: { alvo: `${p}-seg`, msg: 'Informe a seguradora que retém o INSS' },
    retem_inss_cnpj: { alvo: `${p}-cnpj-inss`, msg: 'CNPJ da seguradora inválido' },
    outras_corretoras_cnpj: {
      alvo: `${p}-outras`,
      msg: 'Informe de 1 a 3 CNPJs válidos, diferentes entre si e do desta corretora',
    },
    data_fundacao: { alvo: `${p}-fundacao`, msg: 'Data de fundação inválida' },
    capital_social: { alvo: `${p}-capital`, msg: 'Capital social inválido' },
    nome_fantasia: { alvo: `${p}-fantasia`, msg: 'Nome fantasia inválido' },
  };
  return fixos[campo] ?? null;
}

function linhaDe(s: Socio): Linha {
  const linha = { id: s.id, tipo: s.tipo, responsavel: s.responsavel } as Linha;
  for (const c of Object.keys(CAMPOS) as Campo[]) linha[c] = String(s[c] ?? '');
  return linha;
}

function vazia(): Linha {
  const linha = { id: null, tipo: 'sem_susep', responsavel: false } as Linha;
  for (const c of Object.keys(CAMPOS) as Campo[]) linha[c] = '';
  return linha;
}

const MILHAR_BR = /^\d{1,3}(\.\d{3})+$/;

/** Valor em reais digitado ("50.000,00", "50000.5", "R$ 1.000"): número, null se vazio ou
 * NaN se não der para ler (nunca vira null por erro de leitura). */
export function valorBR(texto: string | number | null | undefined): number | null {
  const t = String(texto ?? '').replace(/R\$|\s/g, '');
  if (!t) return null;
  const normal = t.includes(',')
    ? t.replace(/\./g, '').replace(',', '.')
    : MILHAR_BR.test(t)
      ? t.replace(/\./g, '')
      : t;
  return /^\d+(\.\d+)?$/.test(normal) ? Number(normal) : Number.NaN;
}

const simNao = (v: boolean | null | undefined) => (v === null || v === undefined ? '' : v ? 'sim' : 'nao');

/** Spec 026: sócios completos (leitura auditada) e edição de sócios, perguntas e dados da Receita. */
export function SociosDialog({
  pedido,
  onClose,
  onRecarregar,
  onUnauthorized,
}: {
  pedido: Pedido;
  onClose: () => void;
  onRecarregar: () => void;
  onUnauthorized: () => void;
}) {
  // Os dados ficam só neste estado: somem quando o diálogo fecha.
  const [linhas, setLinhas] = useState<Linha[] | null>(null);
  const [retem, setRetem] = useState(simNao(pedido.retem_inss));
  const [seguradora, setSeguradora] = useState(pedido.retem_inss_seguradora ?? '');
  const [cnpjInss, setCnpjInss] = useState(pedido.retem_inss_cnpj ?? '');
  const [outra, setOutra] = useState(simNao(pedido.outra_corretora));
  const [outras, setOutras] = useState((pedido.outras_corretoras_cnpj ?? []).join(', '));
  const [fundacao, setFundacao] = useState(pedido.data_fundacao ?? '');
  const [capital, setCapital] = useState(pedido.capital_social ?? '');
  const [fantasia, setFantasia] = useState(pedido.nome_fantasia ?? '');
  const [erro, setErro] = useState<string | null>(null);
  const [ocupado, setOcupado] = useState(false);
  const [errosCampo, setErrosCampo] = useState<Record<string, string>>({});
  const formId = useId();
  const prefixo = useId();

  const id = (i: number, campo: string) => `${prefixo}-${i}-${campo}`;
  const falha = (alvo: string) =>
    errosCampo[alvo] ? (
      <p id={`${alvo}-erro`} className="field-error">
        {IconAlert}
        <span>{errosCampo[alvo]}</span>
      </p>
    ) : null;
  const invalido = (alvo: string) => (errosCampo[alvo] ? 'true' : undefined);
  const descricaoErro = (alvo: string) => (errosCampo[alvo] ? `${alvo}-erro` : undefined);

  const falhar = (error: unknown, acao: string) => {
    if (error instanceof ApiError && error.status === 401) {
      onUnauthorized();
      return;
    }
    if (error instanceof ApiError && error.status === 409) {
      setErro('O robô está trabalhando neste pedido. Espere a execução terminar e tente de novo.');
      return;
    }
    const campo = error instanceof ApiError && error.status === 422 ? error.campo : undefined;
    const nome = campo ? rotulo(campo) : undefined;
    const lugar = campo ? localizar(campo, id, prefixo) : null;
    if (lugar) {
      setErrosCampo({ [lugar.alvo]: lugar.msg });
      // Espera o formulário repintar com o erro antes de focar.
      setTimeout(() => document.getElementById(lugar.alvo)?.focus(), 0);
    }
    setErro(mensagemErro(error, acao, campo && nome ? { [campo]: nome } : {}));
  };

  const ler = async () => {
    setOcupado(true);
    setErro(null);
    try {
      const socios = await lerSocios(pedido.id);
      setLinhas(socios.length ? socios.map(linhaDe) : [{ ...vazia(), responsavel: true }]);
    } catch (error: unknown) {
      falhar(error, 'ler os sócios');
    } finally {
      setOcupado(false);
    }
  };

  const mudar = (i: number, parte: Partial<Linha>) =>
    setLinhas((atual) => atual && atual.map((l, j) => (j === i ? { ...l, ...parte } : l)));

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!linhas) return;
    const nulo = (v: string) => v.trim() || null;
    const quotas = linhas.map((l) => valorBR(l.quota));
    const invalida = quotas.findIndex((q) => q === null || Number.isNaN(q));
    const capitalNum = valorBR(capital);
    if (invalida >= 0 || Number.isNaN(capitalNum)) {
      const campo = invalida >= 0 ? `Sócio ${invalida + 1} — ${CAMPOS.quota}` : 'Capital social';
      setErro(`O campo “${campo}” não é um valor em reais. Use, por exemplo, 50.000,00.`);
      return;
    }
    const dados: EditarComplemento = {
      socios: linhas.map((l, i) => ({
        id: l.id,
        tipo: l.tipo,
        responsavel: l.responsavel,
        nome: l.nome.trim(),
        cpf: l.cpf.replace(/\D/g, ''),
        nascimento: l.nascimento,
        rg: l.rg.trim(),
        rg_orgao: l.rg_orgao.trim(),
        rg_uf: l.rg_uf.trim(),
        rg_emissao: l.rg_emissao,
        quota: quotas[i] as number,
        celular: l.celular.trim(),
        telefone_fixo: nulo(l.telefone_fixo),
        email: l.email.trim(),
        cep: l.cep.trim(),
        logradouro: l.logradouro.trim(),
        numero: l.numero.trim(),
        complemento: nulo(l.complemento),
        bairro: l.bairro.trim(),
        cidade: l.cidade.trim(),
        uf: l.uf.trim(),
        susep: l.tipo === 'sem_susep' ? null : nulo(l.susep),
      })),
      retem_inss: retem === 'sim',
      retem_inss_seguradora: retem === 'sim' ? nulo(seguradora) : null,
      retem_inss_cnpj: retem === 'sim' ? nulo(cnpjInss.replace(/\D/g, '')) : null,
      outra_corretora: outra === 'sim',
      outras_corretoras_cnpj:
        outra === 'sim' ? outras.split(/[,\s]+/).map((c) => c.replace(/\D/g, '')).filter(Boolean) : [],
      data_fundacao: fundacao || null,
      capital_social: capitalNum,
      nome_fantasia: nulo(fantasia),
    };
    setOcupado(true);
    setErro(null);
    setErrosCampo({});
    try {
      await editarComplemento(pedido.id, dados);
      onRecarregar();
      onClose();
    } catch (error: unknown) {
      falhar(error, 'salvar os sócios');
    } finally {
      setOcupado(false);
    }
  };

  return (
    <ModalDialog
      open
      size="wide"
      title="Sócios e dados do cadastro"
      description="Sócios, perguntas de INSS e de outra corretora, e os dados vindos da Receita."
      onClose={onClose}
      footer={
        linhas ? (
          <>
            <button type="button" className="btn btn-secondary" onClick={onClose} disabled={ocupado}>
              Cancelar
            </button>
            <button type="submit" form={formId} className="btn btn-primary" disabled={ocupado} aria-busy={ocupado}>
              {ocupado ? 'Salvando…' : 'Salvar'}
            </button>
          </>
        ) : (
          <>
            <button type="button" className="btn btn-secondary" onClick={onClose} disabled={ocupado}>
              Cancelar
            </button>
            <button type="button" className="btn btn-primary" onClick={ler} disabled={ocupado} aria-busy={ocupado}>
              {ocupado ? 'Lendo…' : 'Ver sócios e registrar leitura'}
            </button>
          </>
        )
      }
    >
      {erro ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>{erro}</span>
        </div>
      ) : null}
      {!linhas ? (
        <div className="alert alert-warn" role="note">
          {IconShield}
          <span>
            CPF, RG, nascimento, contatos e endereço dos sócios são dados pessoais. Esta leitura fica
            registrada na auditoria com seu nome, a data e o pedido.
          </span>
        </div>
      ) : (
        <form id={formId} onSubmit={onSubmit} className="form-stack">
          {linhas.map((l, i) => (
            <fieldset key={l.id ?? `novo-${i}`} className="form-fieldset">
              <legend className="form-section-title">Sócio {i + 1}</legend>
              <div className="form-grid-3">
                <div className="field">
                  <label htmlFor={id(i, 'tipo')} className="field-label">Tipo</label>
                  <select
                    id={id(i, 'tipo')}
                    className="input"
                    value={l.tipo}
                    onChange={(e) => mudar(i, { tipo: e.target.value as Tipo })}
                    aria-invalid={invalido(id(i, 'tipo'))}
                    aria-describedby={errosCampo[id(i, 'tipo')] ? `${id(i, 'tipo')}-erro` : undefined}
                    disabled={ocupado}
                  >
                    {(Object.keys(TIPO_SOCIO) as Tipo[]).map((t) => (
                      <option key={t} value={t}>{TIPO_SOCIO[t]}</option>
                    ))}
                  </select>
                  {falha(id(i, 'tipo'))}
                </div>
                {(Object.keys(CAMPOS) as Campo[])
                  .filter((c) => c !== 'susep' || l.tipo !== 'sem_susep')
                  .map((c) => (
                    <div className="field" key={c}>
                      <label htmlFor={id(i, c)} className="field-label">
                        {CAMPOS[c]}
                        {OPCIONAIS.has(c) && c !== 'susep' ? ' (opcional)' : ''}
                      </label>
                      <input
                        id={id(i, c)}
                        type={DATAS.has(c) ? 'date' : 'text'}
                        className="input"
                        autoComplete="off"
                        value={l[c]}
                        onChange={(e) => mudar(i, { [c]: e.target.value })}
                        aria-invalid={invalido(id(i, c))}
                        aria-describedby={errosCampo[id(i, c)] ? `${id(i, c)}-erro` : undefined}
                        disabled={ocupado}
                      />
                      {falha(id(i, c))}
                    </div>
                  ))}
              </div>
              <div className="cad-socio-acoes">
                <label className="cadastro-checkbox-label">
                  <input
                    type="radio"
                    id={id(i, 'responsavel')}
                    name={`${prefixo}-responsavel`}
                    aria-invalid={invalido(id(i, 'responsavel'))}
                    aria-describedby={descricaoErro(id(i, 'responsavel'))}
                    checked={l.responsavel}
                    onChange={() =>
                      setLinhas((atual) => atual && atual.map((x, j) => ({ ...x, responsavel: j === i })))
                    }
                    disabled={ocupado}
                  />
                  <span>Responsável pela corretora</span>
                </label>
                {falha(id(i, 'responsavel'))}
                {linhas.length > 1 ? (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    onClick={() => setLinhas((atual) => atual && atual.filter((_, j) => j !== i))}
                    disabled={ocupado}
                  >
                    Remover sócio {i + 1}
                  </button>
                ) : null}
              </div>
            </fieldset>
          ))}
          {linhas.length < 10 ? (
            <button
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => setLinhas((atual) => atual && [...atual, vazia()])}
              disabled={ocupado}
            >
              Adicionar sócio
            </button>
          ) : null}

          <h3 className="form-section-title">Perguntas</h3>
          <div className="form-grid-3">
            <div className="field">
              <label htmlFor={`${prefixo}-retem`} className="field-label">Seguradora retém INSS?</label>
              <select id={`${prefixo}-retem`} className="input" required value={retem} onChange={(e) => setRetem(e.target.value)} disabled={ocupado}>
                <option value="">Escolha</option>
                <option value="sim">Sim</option>
                <option value="nao">Não</option>
              </select>
            </div>
            {retem === 'sim' ? (
              <>
                <div className="field">
                  <label htmlFor={`${prefixo}-seg`} className="field-label">Seguradora que retém</label>
                  <input id={`${prefixo}-seg`} className="input" value={seguradora} onChange={(e) => setSeguradora(e.target.value)} aria-invalid={invalido(`${prefixo}-seg`)} aria-describedby={descricaoErro(`${prefixo}-seg`)} disabled={ocupado} />
                  {falha(`${prefixo}-seg`)}
                </div>
                <div className="field">
                  <label htmlFor={`${prefixo}-cnpj-inss`} className="field-label">CNPJ da seguradora</label>
                  <input id={`${prefixo}-cnpj-inss`} className="input mono" value={cnpjInss} onChange={(e) => setCnpjInss(e.target.value)} aria-invalid={invalido(`${prefixo}-cnpj-inss`)} aria-describedby={descricaoErro(`${prefixo}-cnpj-inss`)} disabled={ocupado} />
                  {falha(`${prefixo}-cnpj-inss`)}
                </div>
              </>
            ) : null}
            <div className="field">
              <label htmlFor={`${prefixo}-outra`} className="field-label">Sócios em outra corretora?</label>
              <select id={`${prefixo}-outra`} className="input" required value={outra} onChange={(e) => setOutra(e.target.value)} disabled={ocupado}>
                <option value="">Escolha</option>
                <option value="sim">Sim</option>
                <option value="nao">Não</option>
              </select>
            </div>
            {outra === 'sim' ? (
              <div className="field">
                <label htmlFor={`${prefixo}-outras`} className="field-label">CNPJs (até 3, separados por vírgula)</label>
                <input id={`${prefixo}-outras`} className="input mono" value={outras} onChange={(e) => setOutras(e.target.value)} aria-invalid={invalido(`${prefixo}-outras`)} aria-describedby={descricaoErro(`${prefixo}-outras`)} disabled={ocupado} />
                  {falha(`${prefixo}-outras`)}
              </div>
            ) : null}
          </div>

          <h3 className="form-section-title">Dados da Receita</h3>
          <div className="form-grid-3">
            <div className="field">
              <label htmlFor={`${prefixo}-fundacao`} className="field-label">Data de fundação</label>
              <input id={`${prefixo}-fundacao`} type="date" className="input" value={fundacao} onChange={(e) => setFundacao(e.target.value)} aria-invalid={invalido(`${prefixo}-fundacao`)} aria-describedby={descricaoErro(`${prefixo}-fundacao`)} disabled={ocupado} />
              {falha(`${prefixo}-fundacao`)}
            </div>
            <div className="field">
              <label htmlFor={`${prefixo}-capital`} className="field-label">Capital social (R$)</label>
              <input id={`${prefixo}-capital`} className="input" inputMode="decimal" value={capital} onChange={(e) => setCapital(e.target.value)} aria-invalid={invalido(`${prefixo}-capital`)} aria-describedby={descricaoErro(`${prefixo}-capital`)} disabled={ocupado} />
              {falha(`${prefixo}-capital`)}
            </div>
            <div className="field">
              <label htmlFor={`${prefixo}-fantasia`} className="field-label">Nome fantasia</label>
              <input id={`${prefixo}-fantasia`} className="input" value={fantasia} onChange={(e) => setFantasia(e.target.value)} aria-invalid={invalido(`${prefixo}-fantasia`)} aria-describedby={descricaoErro(`${prefixo}-fantasia`)} disabled={ocupado} />
              {falha(`${prefixo}-fantasia`)}
            </div>
          </div>
        </form>
      )}
    </ModalDialog>
  );
}
