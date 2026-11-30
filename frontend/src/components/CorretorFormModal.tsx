import { useId, useRef, useState, type FormEvent } from 'react';
import { ApiError, criarCorretor, editarCorretor } from '../api/client';
import {
  ETAPA_LABEL,
  ETAPAS_CORRETOR,
  type Corretor,
  type CorretorCriar,
  type CorretorEditar,
  type EtapaCorretor,
  type ResponsavelOut,
  type TipoPessoa,
} from '../api/types';
import {
  formatarCep,
  formatarDocumento,
  soDigitos,
  UFS_BR,
  validarCep,
  validarCnpj,
  validarCpf,
  validarEmail,
  validarSusep,
} from '../utils/documentos';
import { IconAlert } from './Icons';
import { ModalDialog } from './ModalDialog';

interface CorretorFormModalProps {
  open: boolean;
  mode: 'create' | 'edit';
  initialCorretor?: Corretor | null;
  canChooseResponsavel: boolean;
  responsaveis: ResponsavelOut[];
  onClose: () => void;
  onSuccess: (corretor: Corretor) => void;
  onUnauthorized: () => void;
}

interface FormState {
  tipo: TipoPessoa;
  nome: string;
  nome_fantasia: string;
  documento: string;
  susep: string;
  nascimento: string;
  etapa: EtapaCorretor;
  responsavel_id: string;
  email: string;
  telefone: string;
  whatsapp: string;
  cep: string;
  logradouro: string;
  numero: string;
  complemento: string;
  bairro: string;
  cidade: string;
  uf: string;
}

interface FieldErrors {
  nome?: string;
  documento?: string;
  susep?: string;
  responsavel_id?: string;
  email?: string;
  cep?: string;
}

function createEmptyForm(): FormState {
  return {
    tipo: 'pf',
    nome: '',
    nome_fantasia: '',
    documento: '',
    susep: '',
    nascimento: '',
    etapa: 'prospecto',
    responsavel_id: '',
    email: '',
    telefone: '',
    whatsapp: '',
    cep: '',
    logradouro: '',
    numero: '',
    complemento: '',
    bairro: '',
    cidade: '',
    uf: '',
  };
}

function formFromCorretor(corretor: Corretor): FormState {
  return {
    tipo: corretor.tipo,
    nome: corretor.nome,
    nome_fantasia: corretor.nome_fantasia ?? '',
    documento: corretor.documento ? formatarDocumento(corretor.documento, corretor.tipo) : '',
    susep: corretor.susep ?? '',
    nascimento: corretor.nascimento ?? '',
    etapa: corretor.etapa,
    responsavel_id: corretor.responsavel.id,
    email: corretor.email ?? '',
    telefone: corretor.telefone ?? '',
    whatsapp: corretor.whatsapp ?? '',
    cep: corretor.cep ? formatarCep(corretor.cep) : '',
    logradouro: corretor.logradouro ?? '',
    numero: corretor.numero ?? '',
    complemento: corretor.complemento ?? '',
    bairro: corretor.bairro ?? '',
    cidade: corretor.cidade ?? '',
    uf: corretor.uf ?? '',
  };
}

function optionalText(value: string): string | null {
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

interface CorretorFormContentProps {
  formId: string;
  mode: 'create' | 'edit';
  initialCorretor?: Corretor | null;
  canChooseResponsavel: boolean;
  responsaveis: ResponsavelOut[];
  submitting: boolean;
  onSubmittingChange: (submitting: boolean) => void;
  onSuccess: (corretor: Corretor) => void;
  onUnauthorized: () => void;
}

function CorretorFormContent({
  formId,
  mode,
  initialCorretor,
  canChooseResponsavel,
  responsaveis,
  submitting,
  onSubmittingChange,
  onSuccess,
  onUnauthorized,
}: CorretorFormContentProps) {
  const [form, setForm] = useState<FormState>(() =>
    mode === 'edit' && initialCorretor ? formFromCorretor(initialCorretor) : createEmptyForm(),
  );
  const [errors, setErrors] = useState<FieldErrors>({});
  const [formError, setFormError] = useState<string | null>(null);

  const nomeId = useId();
  const nomeErrorId = useId();
  const nomeFantasiaId = useId();
  const documentoId = useId();
  const documentoErrorId = useId();
  const susepId = useId();
  const susepErrorId = useId();
  const nascimentoId = useId();
  const etapaId = useId();
  const responsavelId = useId();
  const responsavelErrorId = useId();
  const emailId = useId();
  const emailErrorId = useId();
  const telefoneId = useId();
  const whatsappId = useId();
  const cepId = useId();
  const cepErrorId = useId();
  const logradouroId = useId();
  const numeroId = useId();
  const complementoId = useId();
  const bairroId = useId();
  const cidadeId = useId();
  const ufId = useId();

  const nomeRef = useRef<HTMLInputElement | null>(null);
  const documentoRef = useRef<HTMLInputElement | null>(null);
  const susepRef = useRef<HTMLInputElement | null>(null);
  const responsavelRef = useRef<HTMLSelectElement | null>(null);
  const emailRef = useRef<HTMLInputElement | null>(null);
  const cepRef = useRef<HTMLInputElement | null>(null);

  const isPj = form.tipo === 'pj';
  const showResponsavelField = mode === 'create' && canChooseResponsavel;

  const updateField = <K extends keyof FormState>(key: K, value: FormState[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
    if (key in errors) {
      setErrors((prev) => ({ ...prev, [key]: undefined }));
    }
  };

  const handleTipoChange = (novoTipo: TipoPessoa) => {
    setForm((prev) => ({
      ...prev,
      tipo: novoTipo,
      documento: formatarDocumento(prev.documento, novoTipo),
    }));
    setErrors((prev) => ({ ...prev, documento: undefined }));
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);

    const nextErrors: FieldErrors = {};
    const trimmedNome = form.nome.trim();
    const docDigitos = soDigitos(form.documento);
    const trimmedSusep = form.susep.trim();
    const trimmedEmail = form.email.trim();
    const trimmedCep = form.cep.trim();

    if (!trimmedNome) {
      nextErrors.nome = isPj ? 'Informe a razão social.' : 'Informe o nome completo.';
    }

    if (!docDigitos) {
      nextErrors.documento = isPj ? 'Informe o CNPJ.' : 'Informe o CPF.';
    } else if (isPj ? !validarCnpj(docDigitos) : !validarCpf(docDigitos)) {
      nextErrors.documento = isPj ? 'CNPJ inválido.' : 'CPF inválido.';
    }

    if (form.etapa === 'ativo' && !trimmedSusep) {
      nextErrors.susep = 'SUSEP é obrigatória para corretor ativo.';
    } else if (trimmedSusep && !validarSusep(trimmedSusep)) {
      nextErrors.susep = 'Código SUSEP inválido.';
    }

    if (showResponsavelField && !form.responsavel_id) {
      nextErrors.responsavel_id = 'Selecione o comercial responsável.';
    }

    if (trimmedEmail && !validarEmail(trimmedEmail)) {
      nextErrors.email = 'Informe um endereço de e-mail válido.';
    }

    if (trimmedCep && !validarCep(trimmedCep)) {
      nextErrors.cep = 'CEP deve conter 8 dígitos.';
    }

    setErrors(nextErrors);

    if (nextErrors.nome) {
      nomeRef.current?.focus();
      return;
    }
    if (nextErrors.documento) {
      documentoRef.current?.focus();
      return;
    }
    if (nextErrors.susep) {
      susepRef.current?.focus();
      return;
    }
    if (nextErrors.responsavel_id) {
      responsavelRef.current?.focus();
      return;
    }
    if (nextErrors.email) {
      emailRef.current?.focus();
      return;
    }
    if (nextErrors.cep) {
      cepRef.current?.focus();
      return;
    }

    onSubmittingChange(true);
    try {
      const common = {
        tipo: form.tipo,
        nome: trimmedNome,
        nome_fantasia: isPj ? optionalText(form.nome_fantasia) : null,
        documento: docDigitos,
        susep: optionalText(form.susep),
        nascimento: !isPj ? optionalText(form.nascimento) : null,
        etapa: form.etapa,
        email: optionalText(form.email),
        telefone: optionalText(form.telefone),
        whatsapp: optionalText(form.whatsapp),
        cep: trimmedCep ? soDigitos(trimmedCep) : null,
        logradouro: optionalText(form.logradouro),
        numero: optionalText(form.numero),
        complemento: optionalText(form.complemento),
        bairro: optionalText(form.bairro),
        cidade: optionalText(form.cidade),
        uf: optionalText(form.uf),
      };

      let saved: Corretor;
      if (mode === 'create') {
        const payload: CorretorCriar = showResponsavelField
          ? { ...common, responsavel_id: form.responsavel_id }
          : common;
        saved = await criarCorretor(payload);
      } else {
        if (!initialCorretor) {
          return;
        }
        const payload: CorretorEditar = common;
        saved = await editarCorretor(initialCorretor.id, payload);
      }

      onSuccess(saved);
    } catch (error) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          onUnauthorized();
          return;
        }
        if (error.status === 409) {
          setFormError(
            error.detail ?? 'Não foi possível salvar por conflito de cadastro.',
          );
        } else if (error.status === 422) {
          setFormError(error.detail ?? 'Verifique os dados informados.');
        } else {
          setFormError('Não foi possível salvar o corretor agora. Tente novamente.');
        }
      } else {
        setFormError('Não foi possível conectar ao servidor. Tente novamente.');
      }
    } finally {
      onSubmittingChange(false);
    }
  };

  return (
    <form id={formId} className="form-stack" onSubmit={handleSubmit} noValidate>
      {formError ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>{formError}</span>
        </div>
      ) : null}

      <div className="field">
        <span className="field-label">Tipo de pessoa</span>
        <div className="radio-group" role="radiogroup" aria-label="Tipo de pessoa">
          <label className="radio-pill">
            <input
              type="radio"
              name="tipo"
              value="pf"
              checked={form.tipo === 'pf'}
              onChange={() => handleTipoChange('pf')}
              disabled={submitting}
            />
            <span>Pessoa Física (CPF)</span>
          </label>
          <label className="radio-pill">
            <input
              type="radio"
              name="tipo"
              value="pj"
              checked={form.tipo === 'pj'}
              onChange={() => handleTipoChange('pj')}
              disabled={submitting}
            />
            <span>Pessoa Jurídica (CNPJ)</span>
          </label>
        </div>
      </div>

      <div className="form-grid-2">
        <div className="field">
          <label htmlFor={nomeId} className="field-label">
            {isPj ? 'Razão social' : 'Nome completo'}
          </label>
          <input
            ref={nomeRef}
            id={nomeId}
            name="nome"
            type="text"
            className="input"
            maxLength={200}
            value={form.nome}
            onChange={(event) => updateField('nome', event.target.value)}
            aria-invalid={errors.nome ? 'true' : undefined}
            aria-describedby={errors.nome ? nomeErrorId : undefined}
            disabled={submitting}
            required
          />
          {errors.nome ? (
            <p id={nomeErrorId} className="field-error">
              {IconAlert}
              <span>{errors.nome}</span>
            </p>
          ) : null}
        </div>

        <div className="field">
          <label htmlFor={documentoId} className="field-label">
            {isPj ? 'CNPJ' : 'CPF'}
          </label>
          <input
            ref={documentoRef}
            id={documentoId}
            name="documento"
            type="text"
            inputMode="numeric"
            className="input mono"
            placeholder={isPj ? '00.000.000/0000-00' : '000.000.000-00'}
            value={form.documento}
            onChange={(event) =>
              updateField('documento', formatarDocumento(event.target.value, form.tipo))
            }
            aria-invalid={errors.documento ? 'true' : undefined}
            aria-describedby={errors.documento ? documentoErrorId : undefined}
            disabled={submitting}
            required
          />
          {errors.documento ? (
            <p id={documentoErrorId} className="field-error">
              {IconAlert}
              <span>{errors.documento}</span>
            </p>
          ) : null}
        </div>
      </div>

      <div className="form-grid-2">
        {isPj ? (
          <div className="field">
            <label htmlFor={nomeFantasiaId} className="field-label">
              Nome fantasia
            </label>
            <input
              id={nomeFantasiaId}
              name="nome_fantasia"
              type="text"
              className="input"
              maxLength={200}
              value={form.nome_fantasia}
              onChange={(event) => updateField('nome_fantasia', event.target.value)}
              disabled={submitting}
            />
          </div>
        ) : (
          <div className="field">
            <label htmlFor={nascimentoId} className="field-label">
              Data de nascimento
            </label>
            <input
              id={nascimentoId}
              name="nascimento"
              type="date"
              className="input"
              value={form.nascimento}
              onChange={(event) => updateField('nascimento', event.target.value)}
              disabled={submitting}
            />
          </div>
        )}

        <div className="field">
          <label htmlFor={susepId} className="field-label">
            SUSEP{form.etapa === 'ativo' ? ' (obrigatória)' : ' (opcional)'}
          </label>
          <input
            ref={susepRef}
            id={susepId}
            name="susep"
            type="text"
            className="input mono"
            maxLength={30}
            value={form.susep}
            onChange={(event) => updateField('susep', event.target.value)}
            aria-invalid={errors.susep ? 'true' : undefined}
            aria-describedby={errors.susep ? susepErrorId : undefined}
            disabled={submitting}
          />
          {errors.susep ? (
            <p id={susepErrorId} className="field-error">
              {IconAlert}
              <span>{errors.susep}</span>
            </p>
          ) : null}
        </div>
      </div>

      <div className={showResponsavelField ? 'form-grid-2' : undefined}>
        <div className="field">
          <label htmlFor={etapaId} className="field-label">
            Etapa
          </label>
          <select
            id={etapaId}
            name="etapa"
            className="select"
            value={form.etapa}
            onChange={(event) => updateField('etapa', event.target.value as EtapaCorretor)}
            disabled={submitting}
          >
            {ETAPAS_CORRETOR.map((etapa) => (
              <option key={etapa} value={etapa}>
                {ETAPA_LABEL[etapa]}
              </option>
            ))}
          </select>
        </div>

        {showResponsavelField ? (
          <div className="field">
            <label htmlFor={responsavelId} className="field-label">
              Responsável comercial
            </label>
            <select
              ref={responsavelRef}
              id={responsavelId}
              name="responsavel_id"
              className="select"
              value={form.responsavel_id}
              onChange={(event) => updateField('responsavel_id', event.target.value)}
              aria-invalid={errors.responsavel_id ? 'true' : undefined}
              aria-describedby={errors.responsavel_id ? responsavelErrorId : undefined}
              disabled={submitting}
              required
            >
              <option value="">Selecione um comercial</option>
              {responsaveis.map((resp) => (
                <option key={resp.id} value={resp.id}>
                  {resp.nome}
                </option>
              ))}
            </select>
            {errors.responsavel_id ? (
              <p id={responsavelErrorId} className="field-error">
                {IconAlert}
                <span>{errors.responsavel_id}</span>
              </p>
            ) : null}
          </div>
        ) : null}
      </div>

      <h3 className="form-section-title">Contato</h3>

      <div className="form-grid-3">
        <div className="field">
          <label htmlFor={emailId} className="field-label">
            E-mail
          </label>
          <input
            ref={emailRef}
            id={emailId}
            name="email"
            type="email"
            className="input"
            autoCapitalize="none"
            spellCheck={false}
            value={form.email}
            onChange={(event) => updateField('email', event.target.value)}
            aria-invalid={errors.email ? 'true' : undefined}
            aria-describedby={errors.email ? emailErrorId : undefined}
            disabled={submitting}
          />
          {errors.email ? (
            <p id={emailErrorId} className="field-error">
              {IconAlert}
              <span>{errors.email}</span>
            </p>
          ) : null}
        </div>

        <div className="field">
          <label htmlFor={telefoneId} className="field-label">
            Telefone
          </label>
          <input
            id={telefoneId}
            name="telefone"
            type="tel"
            className="input"
            maxLength={40}
            value={form.telefone}
            onChange={(event) => updateField('telefone', event.target.value)}
            disabled={submitting}
          />
        </div>

        <div className="field">
          <label htmlFor={whatsappId} className="field-label">
            WhatsApp
          </label>
          <input
            id={whatsappId}
            name="whatsapp"
            type="tel"
            className="input"
            maxLength={40}
            value={form.whatsapp}
            onChange={(event) => updateField('whatsapp', event.target.value)}
            disabled={submitting}
          />
        </div>
      </div>

      <h3 className="form-section-title">Endereço</h3>

      <div className="form-grid-3">
        <div className="field">
          <label htmlFor={cepId} className="field-label">
            CEP
          </label>
          <input
            ref={cepRef}
            id={cepId}
            name="cep"
            type="text"
            inputMode="numeric"
            className="input mono"
            placeholder="00000-000"
            value={form.cep}
            onChange={(event) => updateField('cep', formatarCep(event.target.value))}
            aria-invalid={errors.cep ? 'true' : undefined}
            aria-describedby={errors.cep ? cepErrorId : undefined}
            disabled={submitting}
          />
          {errors.cep ? (
            <p id={cepErrorId} className="field-error">
              {IconAlert}
              <span>{errors.cep}</span>
            </p>
          ) : null}
        </div>

        <div className="field">
          <label htmlFor={logradouroId} className="field-label">
            Logradouro
          </label>
          <input
            id={logradouroId}
            name="logradouro"
            type="text"
            className="input"
            maxLength={200}
            value={form.logradouro}
            onChange={(event) => updateField('logradouro', event.target.value)}
            disabled={submitting}
          />
        </div>

        <div className="field">
          <label htmlFor={numeroId} className="field-label">
            Número
          </label>
          <input
            id={numeroId}
            name="numero"
            type="text"
            className="input"
            maxLength={40}
            value={form.numero}
            onChange={(event) => updateField('numero', event.target.value)}
            disabled={submitting}
          />
        </div>
      </div>

      <div className="form-grid-3">
        <div className="field">
          <label htmlFor={complementoId} className="field-label">
            Complemento
          </label>
          <input
            id={complementoId}
            name="complemento"
            type="text"
            className="input"
            maxLength={200}
            value={form.complemento}
            onChange={(event) => updateField('complemento', event.target.value)}
            disabled={submitting}
          />
        </div>

        <div className="field">
          <label htmlFor={bairroId} className="field-label">
            Bairro
          </label>
          <input
            id={bairroId}
            name="bairro"
            type="text"
            className="input"
            maxLength={200}
            value={form.bairro}
            onChange={(event) => updateField('bairro', event.target.value)}
            disabled={submitting}
          />
        </div>

        <div className="field">
          <label htmlFor={cidadeId} className="field-label">
            Cidade
          </label>
          <input
            id={cidadeId}
            name="cidade"
            type="text"
            className="input"
            maxLength={200}
            value={form.cidade}
            onChange={(event) => updateField('cidade', event.target.value)}
            disabled={submitting}
          />
        </div>
      </div>

      <div className="field" style={{ maxWidth: '180px' }}>
        <label htmlFor={ufId} className="field-label">
          UF
        </label>
        <select
          id={ufId}
          name="uf"
          className="select"
          value={form.uf}
          onChange={(event) => updateField('uf', event.target.value)}
          disabled={submitting}
        >
          <option value="">Selecione</option>
          {UFS_BR.map((uf) => (
            <option key={uf} value={uf}>
              {uf}
            </option>
          ))}
        </select>
      </div>
    </form>
  );
}

export function CorretorFormModal({
  open,
  mode,
  initialCorretor,
  canChooseResponsavel,
  responsaveis,
  onClose,
  onSuccess,
  onUnauthorized,
}: CorretorFormModalProps) {
  const formId = useId();
  const [submitting, setSubmitting] = useState(false);

  return (
    <ModalDialog
      open={open}
      size="wide"
      title={mode === 'create' ? 'Novo corretor' : 'Editar dados do corretor'}
      description={
        mode === 'create'
          ? 'Cadastre um corretor parceiro (PF ou PJ) na carteira.'
          : 'Atualize os dados cadastrais, contato e endereço do corretor.'
      }
      onClose={onClose}
      footer={
        <>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={onClose}
            disabled={submitting}
          >
            Cancelar
          </button>
          <button
            type="submit"
            form={formId}
            className="btn btn-primary"
            disabled={submitting}
            aria-busy={submitting}
          >
            {submitting
              ? 'Salvando…'
              : mode === 'create'
                ? 'Cadastrar corretor'
                : 'Salvar alterações'}
          </button>
        </>
      }
    >
      <CorretorFormContent
        formId={formId}
        mode={mode}
        initialCorretor={initialCorretor}
        canChooseResponsavel={canChooseResponsavel}
        responsaveis={responsaveis}
        submitting={submitting}
        onSubmittingChange={setSubmitting}
        onSuccess={onSuccess}
        onUnauthorized={onUnauthorized}
      />
    </ModalDialog>
  );
}
