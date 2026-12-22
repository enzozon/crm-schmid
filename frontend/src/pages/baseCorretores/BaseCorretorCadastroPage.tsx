import { useCallback, useEffect, useId, useMemo, useRef, useState, type FormEvent } from 'react';
import {
  SITUACOES_ORDEM,
  consultarReceitaCnpj,
  criarContatoBase,
  editarContatoBase,
  getFichaBaseCorretor,
  gravarVinculoBase,
  avisoPedidos,
  listSeguradorasBase,
  type ContatoBase,
  type ContatoCriar,
  type ContatoEditar,
  type FichaBase,
  type ReceitaSaida,
  type SeguradoraBase,
  type SituacaoPlanilha,
} from '../../api/baseCorretores';
import {
  ApiError,
  criarCorretor,
  editarCorretor,
  getCorretor,
  listResponsaveis,
  trocarResponsavel,
} from '../../api/client';
import {
  ETAPA_BADGE_CLASS,
  ETAPA_LABEL,
  ETAPAS_CORRETOR,
  podeGerirCarteira,
  type Corretor,
  type CorretorCriar,
  type CorretorEditar,
  type EtapaCorretor,
  type ResponsavelOut,
  type TipoPessoa,
} from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import {
  IconAlert,
  IconArrowLeft,
  IconCheck,
  IconSearch,
  IconWarning,
} from '../../components/Icons';
import {
  ContatosEditor,
  type ContatoFormItem,
} from '../../components/baseCorretores/ContatosEditor';
import { SeguradoraVinculosEditor } from '../../components/baseCorretores/SeguradoraVinculosEditor';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import {
  UFS_BR,
  formatarCnpj,
  formatarCpf,
  formatarData,
  soDigitos,
  validarCnpj,
  validarCpf,
  validarEmail,
  validarSusep,
} from '../../utils/documentos';

const TELEFONE_PERMITIDO_RE = /^\+?[0-9(). -]+$/;

interface BaseCorretorCadastroPageProps {
  mode: 'create' | 'edit';
  corretorId?: string;
}

interface CadastroFormState {
  tipo: TipoPessoa;
  cnpj: string;
  nome: string;
  nome_fantasia: string;
  susep: string;
  cidade: string;
  bairro: string;
  uf: string;
  etapa: EtapaCorretor;
  responsavel_id: string;
  ultima_visita: string;
  intervalo_visita_dias: string;
}

interface FieldErrors {
  cnpj?: string;
  nome?: string;
  susep?: string;
  responsavel_id?: string;
  intervalo_visita_dias?: string;
}

type ReceitaCampoKey = 'nome' | 'nome_fantasia' | 'cidade' | 'bairro' | 'uf';

interface ReceitaDiffItem {
  field: ReceitaCampoKey;
  label: string;
  atual: string;
  receita: string;
}

interface ReceitaFeedback {
  situacao: string | null;
  preenchidos: string[];
  pendentes: ReceitaDiffItem[];
}

function createEmptyForm(): CadastroFormState {
  return {
    tipo: 'pj',
    cnpj: '',
    nome: '',
    nome_fantasia: '',
    susep: '',
    cidade: '',
    bairro: '',
    uf: '',
    etapa: 'prospecto',
    responsavel_id: '',
    ultima_visita: '',
    intervalo_visita_dias: '',
  };
}

function optionalText(value: string): string | null {
  const trimmed = value.trim();
  return trimmed.length > 0 ? trimmed : null;
}

function normalizeContatoPayload(ct: ContatoFormItem): ContatoEditar {
  return {
    nome: optionalText(ct.nome),
    cargo: optionalText(ct.cargo),
    telefone: optionalText(ct.telefone),
    email: optionalText(ct.email),
    principal: ct.principal,
  };
}

function contatoMudou(atual: ContatoFormItem, original: ContatoBase): boolean {
  return (
    optionalText(atual.nome) !== (original.nome ?? null) ||
    optionalText(atual.cargo) !== (original.cargo ?? null) ||
    optionalText(atual.telefone) !== (original.telefone ?? null) ||
    optionalText(atual.email) !== (original.email ?? null) ||
    atual.principal !== original.principal
  );
}

function contatoVazio(ct: ContatoFormItem): boolean {
  return (
    !ct.nome.trim() && !ct.cargo.trim() && !ct.telefone.trim() && !ct.email.trim()
  );
}

function calcularProximaVisita(ultimaVisita: string, intervaloDias: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(ultimaVisita.trim());
  const dias = Number.parseInt(intervaloDias.trim(), 10);
  if (!match || !Number.isInteger(dias) || dias <= 0) {
    return '';
  }
  const ano = Number(match[1]);
  const mes = Number(match[2]);
  const dia = Number(match[3]);
  const data = new Date(Date.UTC(ano, mes - 1, dia));
  if (Number.isNaN(data.getTime())) {
    return '';
  }
  data.setUTCDate(data.getUTCDate() + dias);
  return data.toISOString().slice(0, 10);
}

function validarTelefoneContato(valor: string): boolean {
  const trimmed = valor.trim();
  if (!TELEFONE_PERMITIDO_RE.test(trimmed)) {
    return false;
  }
  const digitos = soDigitos(trimmed).length;
  return digitos >= 8 && digitos <= 15;
}

function badgeSituacaoReceita(situacao: string | null): { label: string; className: string } | null {
  if (!situacao) {
    return null;
  }
  const upper = situacao.trim().toUpperCase();
  if (upper === 'ATIVA') {
    return { label: 'Receita: ATIVA', className: 'badge badge-success' };
  }
  return { label: `Receita: ${upper}`, className: 'badge badge-error' };
}

function mergeSeguradoras(
  catalogo: SeguradoraBase[],
  ficha: FichaBase | null,
): SeguradoraBase[] {
  if (catalogo.length > 0) {
    return catalogo;
  }
  if (!ficha) {
    return [];
  }
  return ficha.situacoes.map((item, idx) => ({
    codigo: item.seguradora,
    nome: item.seguradora,
    ordem: idx + 1,
  }));
}

export function BaseCorretorCadastroPage({
  mode,
  corretorId,
}: BaseCorretorCadastroPageProps) {
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const canManage = podeGerirCarteira(user?.papel);

  useDocumentTitle(mode === 'edit' ? 'Editar Corretora · Base' : 'Nova Corretora · Base');

  const [form, setForm] = useState<CadastroFormState>(createEmptyForm);
  const [situacaoReceita, setSituacaoReceita] = useState<string | null>(null);
  const [seguradoras, setSeguradoras] = useState<SeguradoraBase[]>([]);
  const [responsaveis, setResponsaveis] = useState<ResponsavelOut[]>([]);
  const [contatos, setContatos] = useState<ContatoFormItem[]>(() =>
    mode === 'create'
      ? [
          {
            localKey: 'novo-1',
            id: null,
            nome: '',
            cargo: '',
            telefone: '',
            email: '',
            principal: true,
          },
        ]
      : [],
  );
  const [contatosOriginais, setContatosOriginais] = useState<Record<string, ContatoBase>>({});
  const [vinculos, setVinculos] = useState<Record<string, SituacaoPlanilha | null>>({});
  const [vinculosOriginais, setVinculosOriginais] = useState<
    Record<string, SituacaoPlanilha | null>
  >({});

  const [loadedCorretor, setLoadedCorretor] = useState<Corretor | null>(null);
  const [persistedId, setPersistedId] = useState<string | null>(
    mode === 'edit' ? (corretorId ?? null) : null,
  );
  const [loading, setLoading] = useState(mode === 'edit');
  const [loadError, setLoadError] = useState<string | null>(null);
  const [notFound, setNotFound] = useState(false);
  const [forbidden, setForbidden] = useState(false);
  const [anonimizado, setAnonimizado] = useState(false);

  const [consultandoReceita, setConsultandoReceita] = useState(false);
  const [receitaError, setReceitaError] = useState<string | null>(null);
  const [receitaFeedback, setReceitaFeedback] = useState<ReceitaFeedback | null>(null);

  const [errors, setErrors] = useState<FieldErrors>({});
  const [contatoErrors, setContatoErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [vinculoNotice, setVinculoNotice] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const nextContatoSeq = useRef(2);
  const formRef = useRef<CadastroFormState>(form);
  const receitaRequestSeqRef = useRef(0);
  const receitaAbortRef = useRef<AbortController | null>(null);
  const cnpjRef = useRef<HTMLInputElement | null>(null);
  const nomeRef = useRef<HTMLInputElement | null>(null);
  const susepRef = useRef<HTMLInputElement | null>(null);
  const responsavelRef = useRef<HTMLSelectElement | null>(null);
  const intervaloRef = useRef<HTMLInputElement | null>(null);

  const cnpjId = useId();
  const cnpjErrorId = useId();
  const nomeId = useId();
  const nomeErrorId = useId();
  const fantasiaId = useId();
  const susepId = useId();
  const susepErrorId = useId();
  const cidadeId = useId();
  const bairroId = useId();
  const ufId = useId();
  const etapaId = useId();
  const responsavelId = useId();
  const responsavelErrorId = useId();
  const ultimaVisitaId = useId();
  const intervaloId = useId();
  const intervaloErrorId = useId();
  const proximaVisitaId = useId();

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  useEffect(() => {
    formRef.current = form;
  }, [form]);

  useEffect(() => {
    return () => {
      receitaRequestSeqRef.current += 1;
      receitaAbortRef.current?.abort();
      receitaAbortRef.current = null;
    };
  }, []);

  // Carrega seguradoras, responsáveis (se gestor/adm) e dados do corretor (se edição)
  useEffect(() => {
    let active = true;
    const controller = new AbortController();

    async function load() {
      setLoadError(null);
      setNotFound(false);
      setForbidden(false);
      setAnonimizado(false);
      if (mode === 'edit') {
        setLoading(true);
      }

      const segPromise = listSeguradorasBase(controller.signal).catch((error: unknown) => {
        if (error instanceof ApiError && error.status === 401) {
          throw error;
        }
        return [] as SeguradoraBase[];
      });

      const respPromise = canManage
        ? listResponsaveis(controller.signal).catch((error: unknown) => {
            if (error instanceof ApiError && error.status === 401) {
              throw error;
            }
            return [] as ResponsavelOut[];
          })
        : Promise.resolve([] as ResponsavelOut[]);

      if (mode === 'create' || !corretorId) {
        try {
          const [segs, resps] = await Promise.all([segPromise, respPromise]);
          if (!active) return;
          setSeguradoras(segs);
          setResponsaveis(resps);
        } catch (error: unknown) {
          if (!active) return;
          if (error instanceof DOMException && error.name === 'AbortError') return;
          if (error instanceof ApiError && error.status === 401) {
            handleUnauthorized();
          }
        }
        return;
      }

      try {
        const [segs, resps, corretorData, fichaData] = await Promise.all([
          segPromise,
          respPromise,
          getCorretor(corretorId, controller.signal),
          getFichaBaseCorretor(corretorId, controller.signal).catch((error: unknown) => {
            if (error instanceof ApiError && error.status === 401) {
              throw error;
            }
            return null;
          }),
        ]);

        if (!active) return;

        const segsEfetivas = mergeSeguradoras(segs, fichaData);
        setSeguradoras(segsEfetivas);
        setResponsaveis(resps);
        setLoadedCorretor(corretorData);
        setPersistedId(corretorData.id);

        if (corretorData.anonimizado_em !== null) {
          setAnonimizado(true);
          return;
        }

        const podeEditar =
          canManage ||
          (user?.papel === 'comercial' && corretorData.responsavel.id === user.id);
        if (!podeEditar) {
          setForbidden(true);
          return;
        }

        const docFormatado = corretorData.documento
          ? corretorData.tipo === 'pf'
            ? formatarCpf(corretorData.documento)
            : formatarCnpj(corretorData.documento)
          : '';
        const ultimaVisita = corretorData.ultima_visita ?? fichaData?.ultima_visita ?? '';
        const intervalo =
          corretorData.intervalo_visita_dias ?? fichaData?.intervalo_visita_dias ?? null;

        setForm({
          tipo: corretorData.tipo,
          cnpj: docFormatado,
          nome: corretorData.nome,
          nome_fantasia: corretorData.nome_fantasia ?? '',
          susep: corretorData.susep ?? '',
          cidade: corretorData.cidade ?? '',
          bairro: corretorData.bairro ?? '',
          uf: corretorData.uf ?? '',
          etapa: corretorData.etapa,
          responsavel_id: corretorData.responsavel.id,
          ultima_visita: ultimaVisita ? ultimaVisita.slice(0, 10) : '',
          intervalo_visita_dias: intervalo !== null && intervalo > 0 ? String(intervalo) : '',
        });
        setSituacaoReceita(corretorData.situacao_receita ?? null);

        const mapaOriginais: Record<string, ContatoBase> = {};
        const listaContatos: ContatoFormItem[] = (fichaData?.contatos ?? []).map((ct) => {
          mapaOriginais[ct.id] = ct;
          return {
            localKey: ct.id,
            id: ct.id,
            nome: ct.nome ?? '',
            cargo: ct.cargo ?? '',
            telefone: ct.telefone ?? '',
            email: ct.email ?? '',
            principal: ct.principal,
          };
        });
        setContatos(listaContatos);
        setContatosOriginais(mapaOriginais);

        const mapaVinculos: Record<string, SituacaoPlanilha | null> = {};
        for (const seg of segsEfetivas) {
          mapaVinculos[seg.codigo] = null;
        }
        for (const sit of fichaData?.situacoes ?? []) {
          mapaVinculos[sit.seguradora] = sit.situacao ?? null;
        }
        setVinculos(mapaVinculos);
        setVinculosOriginais({ ...mapaVinculos });
      } catch (error: unknown) {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError) {
          if (error.status === 401) {
            handleUnauthorized();
            return;
          }
          if (error.status === 404) {
            setNotFound(true);
            return;
          }
          if (error.status === 403) {
            setForbidden(true);
            return;
          }
        }
        setLoadError('Não foi possível carregar os dados da corretora.');
      } finally {
        if (active) {
          setLoading(false);
        }
      }
    }

    void load();
    return () => {
      active = false;
      controller.abort();
    };
  }, [mode, corretorId, canManage, user?.id, user?.papel, handleUnauthorized]);

  const isPj = form.tipo === 'pj';
  const proximaVisitaCalculada = useMemo(
    () => calcularProximaVisita(form.ultima_visita, form.intervalo_visita_dias),
    [form.ultima_visita, form.intervalo_visita_dias],
  );

  const cnpjStatusBadge = useMemo(() => {
    const dig = soDigitos(form.cnpj);
    if (!dig.length) {
      return { label: isPj ? 'Aguardando CNPJ' : 'Aguardando CPF', className: 'badge badge-neutral' };
    }
    const esperado = isPj ? 14 : 11;
    if (dig.length < esperado) {
      return { label: `${dig.length}/${esperado} dígitos`, className: 'badge badge-warn' };
    }
    const ok = isPj ? validarCnpj(dig) : validarCpf(dig);
    return ok
      ? { label: isPj ? 'CNPJ válido' : 'CPF válido', className: 'badge badge-success' }
      : { label: isPj ? 'CNPJ inválido' : 'CPF inválido', className: 'badge badge-error' };
  }, [form.cnpj, isPj]);

  const totalVinculosPreenchidos = useMemo(() => {
    let count = 0;
    for (const seg of seguradoras) {
      if (vinculos[seg.codigo]) {
        count += 1;
      }
    }
    return count;
  }, [seguradoras, vinculos]);

  const updateField = <K extends keyof CadastroFormState>(
    key: K,
    value: CadastroFormState[K],
  ) => {
    setForm((prev) => ({ ...prev, [key]: value }));
    if (key in errors) {
      setErrors((prev) => ({ ...prev, [key]: undefined }));
    } else if (key === 'etapa' && errors.susep) {
      setErrors((prev) => ({ ...prev, susep: undefined }));
    }
  };

  const handleAddContato = () => {
    const key = `novo-${nextContatoSeq.current}`;
    nextContatoSeq.current += 1;
    setContatos((prev) => [
      ...prev,
      {
        localKey: key,
        id: null,
        nome: '',
        cargo: '',
        telefone: '',
        email: '',
        principal: prev.length === 0,
      },
    ]);
  };

  const handleContatoChange = <K extends keyof Omit<ContatoFormItem, 'localKey' | 'id'>>(
    localKey: string,
    field: K,
    value: ContatoFormItem[K],
  ) => {
    setContatos((prev) =>
      prev.map((ct) => (ct.localKey === localKey ? { ...ct, [field]: value } : ct)),
    );
    if (contatoErrors[localKey]) {
      setContatoErrors((prev) => {
        const next = { ...prev };
        delete next[localKey];
        return next;
      });
    }
  };

  const invalidarConsultaReceita = () => {
    receitaRequestSeqRef.current += 1;
    receitaAbortRef.current?.abort();
    receitaAbortRef.current = null;
    setConsultandoReceita(false);
    setReceitaError(null);
    setReceitaFeedback(null);
    setSituacaoReceita(null);
  };

  const handleConsultarReceita = async () => {
    const digitos = soDigitos(formRef.current.cnpj);
    setReceitaError(null);

    if (digitos.length !== 14 || !validarCnpj(digitos)) {
      setReceitaError('Informe um CNPJ válido com 14 dígitos para consultar.');
      cnpjRef.current?.focus();
      return;
    }

    receitaAbortRef.current?.abort();
    const controller = new AbortController();
    receitaAbortRef.current = controller;
    const requestId = receitaRequestSeqRef.current + 1;
    receitaRequestSeqRef.current = requestId;

    setConsultandoReceita(true);
    try {
      const dados: ReceitaSaida = await consultarReceitaCnpj(digitos, controller.signal);
      if (
        requestId !== receitaRequestSeqRef.current ||
        soDigitos(formRef.current.cnpj) !== digitos
      ) {
        return;
      }

      const situacao = dados.situacao?.trim() || null;
      setSituacaoReceita(situacao);

      const candidatos: Array<{
        field: ReceitaCampoKey;
        label: string;
        valor: string | null;
      }> = [
        { field: 'nome', label: 'Razão social', valor: dados.razao_social?.trim() || null },
        {
          field: 'nome_fantasia',
          label: 'Nome fantasia',
          valor: dados.nome_fantasia?.trim() || null,
        },
        { field: 'cidade', label: 'Cidade', valor: dados.municipio?.trim() || null },
        { field: 'bairro', label: 'Bairro', valor: dados.bairro?.trim() || null },
        {
          field: 'uf',
          label: 'UF',
          valor: dados.uf?.trim() ? dados.uf.trim().toUpperCase() : null,
        },
      ];

      const formAtual = formRef.current;
      const updates: Partial<CadastroFormState> = {};
      const preenchidos: string[] = [];
      const pendentes: ReceitaDiffItem[] = [];

      for (const item of candidatos) {
        if (!item.valor) {
          continue;
        }
        const atual = formAtual[item.field].trim();
        if (!atual) {
          updates[item.field] = item.valor;
          preenchidos.push(item.label);
        } else if (atual.toLowerCase() !== item.valor.toLowerCase()) {
          pendentes.push({
            field: item.field,
            label: item.label,
            atual,
            receita: item.valor,
          });
        }
      }

      if (Object.keys(updates).length > 0) {
        setForm((prev) => ({ ...prev, ...updates }));
        if (updates.nome) {
          setErrors((prev) => ({ ...prev, nome: undefined }));
        }
      }

      setReceitaFeedback({ situacao, preenchidos, pendentes });
    } catch (error: unknown) {
      if (
        requestId !== receitaRequestSeqRef.current ||
        (error instanceof DOMException && error.name === 'AbortError')
      ) {
        return;
      }
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        if (error.status === 404) {
          setReceitaError('CNPJ não encontrado na Receita Federal.');
        } else if (error.status === 422) {
          setReceitaError('CNPJ inválido para consulta na Receita.');
        } else if (error.status === 503) {
          setReceitaError('Consulta à Receita indisponível no momento.');
        } else {
          setReceitaError('Não foi possível consultar a Receita agora.');
        }
      } else {
        setReceitaError('Não foi possível conectar ao servidor.');
      }
    } finally {
      if (requestId === receitaRequestSeqRef.current) {
        if (receitaAbortRef.current === controller) {
          receitaAbortRef.current = null;
        }
        setConsultandoReceita(false);
      }
    }
  };

  const handleAplicarDadosReceita = () => {
    if (!receitaFeedback || receitaFeedback.pendentes.length === 0) {
      return;
    }
    const updates: Partial<CadastroFormState> = {};
    const aplicados: string[] = [];
    for (const diff of receitaFeedback.pendentes) {
      updates[diff.field] = diff.receita;
      aplicados.push(diff.label);
    }
    setForm((prev) => ({ ...prev, ...updates }));
    setErrors((prev) => ({ ...prev, nome: undefined }));
    setReceitaFeedback((prev) =>
      prev
        ? {
            ...prev,
            preenchidos: [...prev.preenchidos, ...aplicados],
            pendentes: [],
          }
        : null,
    );
  };

  const handleManterDadosAtuais = () => {
    setReceitaFeedback((prev) => (prev ? { ...prev, pendentes: [] } : null));
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    setVinculoNotice(null);

    const nextErrors: FieldErrors = {};
    const nextContatoErrors: Record<string, string> = {};

    const trimmedNome = form.nome.trim();
    const docDigitos = soDigitos(form.cnpj);
    const trimmedSusep = form.susep.trim();
    const intervaloTrim = form.intervalo_visita_dias.trim();
    const isCreating = !persistedId;
    const documentoExistenteVazio = Boolean(loadedCorretor && !loadedCorretor.documento);

    if (!trimmedNome) {
      nextErrors.nome = isPj ? 'Informe a razão social.' : 'Informe o nome completo.';
    }

    if (isCreating || !documentoExistenteVazio || docDigitos.length > 0) {
      if (!docDigitos) {
        nextErrors.cnpj = isPj ? 'Informe o CNPJ.' : 'Informe o CPF.';
      } else if (isPj ? !validarCnpj(docDigitos) : !validarCpf(docDigitos)) {
        nextErrors.cnpj = isPj ? 'CNPJ inválido.' : 'CPF inválido.';
      }
    }

    const susepOriginal = (loadedCorretor?.susep ?? '').trim();
    const mudouEtapaParaAtivo =
      form.etapa === 'ativo' && (isCreating || loadedCorretor?.etapa !== 'ativo');
    const alterouSusep = isCreating ? trimmedSusep.length > 0 : trimmedSusep !== susepOriginal;

    if (mudouEtapaParaAtivo || alterouSusep) {
      if (form.etapa === 'ativo' && !trimmedSusep) {
        nextErrors.susep = 'SUSEP é obrigatória para corretora ativa.';
      } else if (trimmedSusep && !validarSusep(trimmedSusep)) {
        nextErrors.susep = 'Código SUSEP inválido.';
      }
    }

    if (isCreating && canManage && !form.responsavel_id) {
      nextErrors.responsavel_id = 'Selecione o comercial responsável.';
    }

    let intervaloNum: number | null = null;
    if (intervaloTrim) {
      if (!/^\d+$/.test(intervaloTrim)) {
        nextErrors.intervalo_visita_dias = 'Informe um número inteiro de dias.';
      } else {
        const parsed = Number.parseInt(intervaloTrim, 10);
        if (!Number.isInteger(parsed) || parsed <= 0) {
          nextErrors.intervalo_visita_dias = 'O intervalo deve ser maior que zero.';
        } else {
          intervaloNum = parsed;
        }
      }
    }

    for (const ct of contatos) {
      const vazio = contatoVazio(ct);
      if (ct.id === null && vazio) {
        continue;
      }
      const temIdentificacao = Boolean(
        ct.nome.trim() || ct.telefone.trim() || ct.email.trim(),
      );
      if (!temIdentificacao) {
        nextContatoErrors[ct.localKey] = 'Informe nome, telefone ou e-mail do contato.';
        continue;
      }
      if (ct.telefone.trim() && !validarTelefoneContato(ct.telefone)) {
        nextContatoErrors[ct.localKey] = 'Telefone inválido (informe entre 8 e 15 dígitos).';
        continue;
      }
      if (ct.email.trim() && !validarEmail(ct.email)) {
        nextContatoErrors[ct.localKey] = 'Informe um e-mail válido para o contato.';
      }
    }

    setErrors(nextErrors);
    setContatoErrors(nextContatoErrors);

    if (nextErrors.cnpj) {
      cnpjRef.current?.focus();
      return;
    }
    if (nextErrors.nome) {
      nomeRef.current?.focus();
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
    if (nextErrors.intervalo_visita_dias) {
      intervaloRef.current?.focus();
      return;
    }
    if (Object.keys(nextContatoErrors).length > 0) {
      setFormError('Revise os contatos com erro antes de salvar.');
      return;
    }

    setSubmitting(true);
    try {
      let targetId = persistedId;

      if (!targetId) {
        const criarPayload: CorretorCriar = {
          tipo: 'pj',
          nome: trimmedNome,
          nome_fantasia: optionalText(form.nome_fantasia),
          documento: docDigitos,
          susep: optionalText(form.susep),
          cidade: optionalText(form.cidade),
          bairro: optionalText(form.bairro),
          uf: optionalText(form.uf),
          etapa: form.etapa,
          ultima_visita: optionalText(form.ultima_visita),
          intervalo_visita_dias: intervaloNum,
          ...(canManage && form.responsavel_id ? { responsavel_id: form.responsavel_id } : {}),
        };
        const criado = await criarCorretor(criarPayload);
        targetId = criado.id;
        setPersistedId(criado.id);
        setLoadedCorretor(criado);
      } else {
        const editarPayload: CorretorEditar = {
          nome: trimmedNome,
          ...(isPj ? { nome_fantasia: optionalText(form.nome_fantasia) } : {}),
          ...(docDigitos ? { documento: docDigitos } : {}),
          ...(alterouSusep ? { susep: optionalText(form.susep) } : {}),
          cidade: optionalText(form.cidade),
          bairro: optionalText(form.bairro),
          uf: optionalText(form.uf),
          etapa: form.etapa,
          ultima_visita: optionalText(form.ultima_visita),
          intervalo_visita_dias: intervaloNum,
        };
        let atualizado = await editarCorretor(targetId, editarPayload);
        if (
          canManage &&
          form.responsavel_id &&
          loadedCorretor &&
          form.responsavel_id !== loadedCorretor.responsavel.id
        ) {
          atualizado = await trocarResponsavel(targetId, form.responsavel_id);
        }
        setLoadedCorretor(atualizado);
      }

      // Salva contatos (novos via POST; existentes alterados via PATCH; sem DELETE).
      // Conserva o ID de cada contato gravado antes de tentar o próximo para evitar
      // duplicação em caso de falha parcial seguida de nova tentativa.
      const novosOriginais: Record<string, ContatoBase> = { ...contatosOriginais };
      const contatosAtualizados: ContatoFormItem[] = [...contatos];

      for (let i = 0; i < contatosAtualizados.length; i += 1) {
        const ct = contatosAtualizados[i]!;
        if (ct.id === null) {
          if (contatoVazio(ct)) {
            continue;
          }
          const payload: ContatoCriar = normalizeContatoPayload(ct);
          const salvo = await criarContatoBase(targetId, payload);
          novosOriginais[salvo.id] = salvo;
          contatosAtualizados[i] = {
            localKey: salvo.id,
            id: salvo.id,
            nome: salvo.nome ?? '',
            cargo: salvo.cargo ?? '',
            telefone: salvo.telefone ?? '',
            email: salvo.email ?? '',
            principal: salvo.principal,
          };
          setContatos([...contatosAtualizados]);
          setContatosOriginais({ ...novosOriginais });
        } else {
          const original = novosOriginais[ct.id];
          if (!original || contatoMudou(ct, original)) {
            const payload: ContatoEditar = normalizeContatoPayload(ct);
            const salvo = await editarContatoBase(targetId, ct.id, payload);
            novosOriginais[salvo.id] = salvo;
            contatosAtualizados[i] = {
              localKey: salvo.id,
              id: salvo.id,
              nome: salvo.nome ?? '',
              cargo: salvo.cargo ?? '',
              telefone: salvo.telefone ?? '',
              email: salvo.email ?? '',
              principal: salvo.principal,
            };
            setContatos([...contatosAtualizados]);
            setContatosOriginais({ ...novosOriginais });
          }
        }
      }

      // Salva vínculos por seguradora alterados
      const vinculosAlterados: Array<[string, SituacaoPlanilha | null]> = [];
      for (const seg of seguradoras) {
        const atual = vinculos[seg.codigo] ?? null;
        const inicial = vinculosOriginais[seg.codigo] ?? null;
        if (atual !== inicial) {
          vinculosAlterados.push([seg.codigo, atual]);
        }
      }

      let vinculoErro: string | null = null;
      const pedidos = { pedidos_concluidos: 0, pedidos_com_robo: 0 };
      const novosVinculosOriginais: Record<string, SituacaoPlanilha | null> = {
        ...vinculosOriginais,
      };

      for (const [segCodigo, sit] of vinculosAlterados) {
        try {
          const fechados = await gravarVinculoBase(targetId, segCodigo, sit);
          pedidos.pedidos_concluidos += fechados.pedidos_concluidos;
          pedidos.pedidos_com_robo += fechados.pedidos_com_robo;
          novosVinculosOriginais[segCodigo] = sit;
        } catch (error: unknown) {
          if (error instanceof ApiError) {
            if (error.status === 401) {
              handleUnauthorized();
              return;
            }
            if (error.status === 404 || error.status === 409) {
              vinculoErro =
                error.status === 409
                  ? 'Corretora salva, mas a situação não foi gravada: a corretora está anonimizada.'
                  : 'Corretora salva, mas a situação não foi gravada: sem permissão nesta corretora.';
              break;
            }
          }
          setVinculoNotice(avisoPedidos(pedidos) || null); // o erro em si sai no formulário
          throw error;
        }
      }

      setVinculosOriginais(novosVinculosOriginais);

      const aviso = avisoPedidos(pedidos);

      if (vinculoErro) {
        setVinculoNotice([vinculoErro, aviso].filter(Boolean).join(' '));
        return;
      }

      navigate(`/corretores/${targetId}`, { state: { from: '/base-corretores', aviso } });
    } catch (error: unknown) {
      if (error instanceof ApiError) {
        if (error.status === 401) {
          handleUnauthorized();
          return;
        }
        if (error.status === 403) {
          setFormError('Você não tem permissão para salvar alterações nesta corretora.');
        } else if (error.status === 409) {
          setFormError(error.detail ?? 'Já existe uma corretora cadastrada com este CNPJ.');
        } else if (error.status === 422) {
          setFormError(error.detail ?? 'Verifique os dados informados.');
        } else {
          setFormError('Não foi possível salvar a corretora agora. Tente novamente.');
        }
      } else {
        setFormError('Não foi possível conectar ao servidor. Tente novamente.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  const backTo =
    mode === 'edit' && corretorId ? `/corretores/${corretorId}` : '/base-corretores';
  const backLabel = mode === 'edit' ? 'Voltar à ficha' : 'Voltar à base';
  const backState = mode === 'edit' ? { from: '/base-corretores' } : undefined;

  const responsavelAtualInvalido =
    loadedCorretor &&
    !responsaveis.some((r) => r.id === loadedCorretor.responsavel.id)
      ? loadedCorretor.responsavel
      : null;

  const receitaBadge = badgeSituacaoReceita(situacaoReceita);
  const receitaAtiva = situacaoReceita?.trim().toUpperCase() === 'ATIVA';
  const susepObrigatoria =
    form.etapa === 'ativo' &&
    (!persistedId || loadedCorretor?.etapa !== 'ativo' || Boolean(loadedCorretor?.susep?.trim()));

  if (loading) {
    return (
      <AppShell sectionTitle="Base de Corretores">
        <div className="empty-state" role="status" aria-live="polite">
          <p className="empty-desc">Carregando dados da corretora…</p>
        </div>
      </AppShell>
    );
  }

  if (notFound) {
    return (
      <AppShell sectionTitle="Base de Corretores">
        <section className="surface-card">
          <h1 className="page-title">Corretora não encontrada</h1>
          <p className="surface-card-desc">
            A corretora solicitada não existe ou não está disponível.
          </p>
          <div>
            <Link to="/base-corretores" className="btn btn-secondary">
              {IconArrowLeft}
              <span>Voltar à base</span>
            </Link>
          </div>
        </section>
      </AppShell>
    );
  }

  if (forbidden || anonimizado || loadError) {
    return (
      <AppShell sectionTitle="Base de Corretores">
        <section className="surface-card">
          <h1 className="page-title">
            {forbidden
              ? 'Edição não permitida'
              : anonimizado
                ? 'Corretora somente leitura'
                : 'Erro ao carregar'}
          </h1>
          <p className="surface-card-desc">
            {forbidden
              ? 'Apenas gestores, administrativo ou o comercial responsável podem editar esta corretora.'
              : anonimizado
                ? 'Esta corretora foi anonimizada e não pode mais ser editada.'
                : loadError}
          </p>
          <div>
            <Link to="/base-corretores" className="btn btn-secondary">
              {IconArrowLeft}
              <span>Voltar à base</span>
            </Link>
          </div>
        </section>
      </AppShell>
    );
  }

  return (
    <AppShell sectionTitle="Base de Corretores">
      <Link
        to={backTo}
        state={backState}
        className="btn btn-secondary btn-sm ficha-back-btn"
      >
        {IconArrowLeft}
        <span>{backLabel}</span>
      </Link>

      <div className="page-header base-page-header">
        <div>
          <h1 className="page-title">
            {mode === 'edit' ? 'Editar corretora' : 'Nova corretora'}
          </h1>
          <p className="page-desc">
            {mode === 'edit'
              ? 'Atualize os dados cadastrais, agenda de visitas, contatos e situação nas seguradoras.'
              : 'Informe o CNPJ e consulte a Receita Federal para preencher os dados iniciais da corretora.'}
          </p>
        </div>
      </div>

      {formError ? (
        <div className="alert alert-error" role="alert" style={{ marginBottom: '14px' }}>
          {IconAlert}
          <span>{formError}</span>
        </div>
      ) : null}

      {vinculoNotice ? (
        <div className="alert alert-warn cadastro-notice-banner" role="status">
          {IconWarning}
          <span style={{ flex: 1 }}>{vinculoNotice}</span>
          {persistedId ? (
            <Link
              to={`/corretores/${persistedId}`}
              state={{ from: '/base-corretores' }}
              className="btn btn-secondary btn-sm"
            >
              Abrir ficha
            </Link>
          ) : null}
        </div>
      ) : null}

      <div className="ficha-detail-grid">
        <form
          className="ficha-main-stack"
          onSubmit={handleSubmit}
          noValidate
          aria-label={mode === 'edit' ? 'Editar corretora' : 'Cadastrar corretora'}
        >
          {/* Bloco 1: CNPJ & Consulta Receita */}
          <section
            className="surface-card ficha-panel cadastro-panel-accent"
            aria-labelledby="cadastro-receita-heading"
          >
            <div className="ficha-section-head">
              <div>
                <h2 id="cadastro-receita-heading" className="ficha-section-title">
                  1. Identificação e Receita Federal
                </h2>
                <p className="field-hint">
                  A consulta preenche campos vazios automaticamente e mostra comparações antes de
                  sobrescrever qualquer dado já preenchido.
                </p>
              </div>
              <span className={cnpjStatusBadge.className}>{cnpjStatusBadge.label}</span>
            </div>

            <div className="cadastro-cnpj-row">
              <div className="field cadastro-cnpj-field">
                <label htmlFor={cnpjId} className="field-label">
                  {isPj ? 'CNPJ *' : 'CPF *'}
                </label>
                <input
                  ref={cnpjRef}
                  id={cnpjId}
                  type="text"
                  inputMode="numeric"
                  className="input mono"
                  maxLength={isPj ? 18 : 14}
                  placeholder={isPj ? '00.000.000/0000-00' : '000.000.000-00'}
                  value={form.cnpj}
                  aria-invalid={errors.cnpj ? 'true' : undefined}
                  aria-describedby={errors.cnpj ? cnpjErrorId : undefined}
                  disabled={submitting}
                  onChange={(event) => {
                    const formatted = isPj
                      ? formatarCnpj(event.target.value)
                      : formatarCpf(event.target.value);
                    const mudouDocumento = soDigitos(formatted) !== soDigitos(form.cnpj);
                    updateField('cnpj', formatted);
                    if (mudouDocumento) {
                      invalidarConsultaReceita();
                    } else if (receitaError) {
                      setReceitaError(null);
                    }
                  }}
                />
                {errors.cnpj ? (
                  <p id={cnpjErrorId} className="field-error" role="alert">
                    {IconAlert}
                    <span>{errors.cnpj}</span>
                  </p>
                ) : null}
              </div>

              {isPj ? (
                <button
                  type="button"
                  className="btn btn-primary cadastro-receita-btn"
                  disabled={submitting || consultandoReceita}
                  aria-busy={consultandoReceita}
                  onClick={handleConsultarReceita}
                >
                  {IconSearch}
                  <span>{consultandoReceita ? 'Consultando…' : 'Consultar Receita'}</span>
                </button>
              ) : null}
            </div>

            {receitaError ? (
              <div className="alert alert-error" role="alert">
                {IconAlert}
                <span>{receitaError}</span>
              </div>
            ) : null}

            {receitaFeedback ? (
              <div
                className={`cadastro-receita-box${
                  receitaFeedback.situacao
                    ? receitaAtiva
                      ? ' cadastro-receita-ativa'
                      : ' cadastro-receita-alerta'
                    : ''
                }`}
                role="status"
                aria-live="polite"
              >
                <div className="cadastro-receita-head">
                  <strong className="cadastro-receita-status">
                    {receitaAtiva ? IconCheck : IconWarning}
                    <span>
                      Receita Federal: {receitaFeedback.situacao ?? 'Situação não informada'}
                    </span>
                  </strong>
                </div>

                {receitaFeedback.preenchidos.length > 0 ? (
                  <p className="cadastro-receita-note">
                    Preenchidos: <strong>{receitaFeedback.preenchidos.join(', ')}</strong>.
                  </p>
                ) : null}

                {receitaFeedback.pendentes.length > 0 ? (
                  <div className="cadastro-diff-wrap">
                    <p className="cadastro-receita-note">
                      Os campos abaixo já tinham valores e não foram sobrescritos automaticamente:
                    </p>
                    <ul className="cadastro-diff-list">
                      {receitaFeedback.pendentes.map((item) => (
                        <li key={item.field} className="cadastro-diff-item">
                          <span className="cadastro-diff-label">{item.label}:</span>{' '}
                          <span className="cadastro-diff-old">{item.atual}</span>{' '}
                          <span aria-hidden="true">→</span>{' '}
                          <strong className="cadastro-diff-new">{item.receita}</strong>
                        </li>
                      ))}
                    </ul>
                    <div className="cadastro-diff-actions">
                      <button
                        type="button"
                        className="btn btn-primary btn-sm"
                        onClick={handleAplicarDadosReceita}
                      >
                        Aplicar dados da Receita
                      </button>
                      <button
                        type="button"
                        className="btn btn-secondary btn-sm"
                        onClick={handleManterDadosAtuais}
                      >
                        Manter atuais
                      </button>
                    </div>
                  </div>
                ) : receitaFeedback.preenchidos.length === 0 ? (
                  <p className="cadastro-receita-note">
                    Os dados atuais já coincidem com a Receita Federal.
                  </p>
                ) : null}
              </div>
            ) : null}
          </section>

          {/* Bloco 2: Dados cadastrais & SUSEP */}
          <section
            className="surface-card ficha-panel"
            aria-labelledby="cadastro-dados-heading"
          >
            <div className="ficha-section-head">
              <h2 id="cadastro-dados-heading" className="ficha-section-title">
                2. Dados cadastrais e SUSEP
              </h2>
              {receitaBadge ? (
                <span className={receitaBadge.className}>{receitaBadge.label}</span>
              ) : null}
            </div>

            <div className="cadastro-form-grid">
              <div className="field cadastro-col-8">
                <label htmlFor={nomeId} className="field-label">
                  {isPj ? 'Razão social *' : 'Nome completo *'}
                </label>
                <input
                  ref={nomeRef}
                  id={nomeId}
                  type="text"
                  className="input"
                  maxLength={200}
                  placeholder="Ex.: ALVORADA CORRETORA DE SEGUROS LTDA"
                  value={form.nome}
                  aria-invalid={errors.nome ? 'true' : undefined}
                  aria-describedby={errors.nome ? nomeErrorId : undefined}
                  disabled={submitting}
                  onChange={(event) => updateField('nome', event.target.value)}
                  required
                />
                {errors.nome ? (
                  <p id={nomeErrorId} className="field-error" role="alert">
                    {IconAlert}
                    <span>{errors.nome}</span>
                  </p>
                ) : null}
              </div>

              {isPj ? (
                <div className="field cadastro-col-4">
                  <label htmlFor={fantasiaId} className="field-label">
                    Nome fantasia
                  </label>
                  <input
                    id={fantasiaId}
                    type="text"
                    className="input"
                    maxLength={200}
                    placeholder="Opcional"
                    value={form.nome_fantasia}
                    disabled={submitting}
                    onChange={(event) => updateField('nome_fantasia', event.target.value)}
                  />
                </div>
              ) : null}

              <div className="field cadastro-col-4">
                <label htmlFor={susepId} className="field-label">
                  SUSEP{susepObrigatoria ? ' *' : ''}
                </label>
                <input
                  ref={susepRef}
                  id={susepId}
                  type="text"
                  className="input mono"
                  maxLength={30}
                  placeholder="Ex.: 202010000"
                  value={form.susep}
                  aria-invalid={errors.susep ? 'true' : undefined}
                  aria-describedby={errors.susep ? susepErrorId : undefined}
                  disabled={submitting}
                  onChange={(event) => updateField('susep', event.target.value)}
                />
                {errors.susep ? (
                  <p id={susepErrorId} className="field-error" role="alert">
                    {IconAlert}
                    <span>{errors.susep}</span>
                  </p>
                ) : null}
              </div>

              <div className="field cadastro-col-4">
                <label htmlFor={etapaId} className="field-label">
                  Etapa
                </label>
                <select
                  id={etapaId}
                  className="select"
                  value={form.etapa}
                  disabled={submitting}
                  onChange={(event) =>
                    updateField('etapa', event.target.value as EtapaCorretor)
                  }
                >
                  {ETAPAS_CORRETOR.map((etapa) => (
                    <option key={etapa} value={etapa}>
                      {ETAPA_LABEL[etapa]}
                    </option>
                  ))}
                </select>
              </div>

              <div className="field cadastro-col-4">
                <label htmlFor={responsavelId} className="field-label">
                  Responsável{mode === 'create' && canManage ? ' *' : ''}
                </label>
                {canManage ? (
                  <>
                    <select
                      ref={responsavelRef}
                      id={responsavelId}
                      className="select"
                      value={form.responsavel_id}
                      aria-invalid={errors.responsavel_id ? 'true' : undefined}
                      aria-describedby={errors.responsavel_id ? responsavelErrorId : undefined}
                      disabled={submitting}
                      onChange={(event) => updateField('responsavel_id', event.target.value)}
                    >
                      <option value="">Selecione um comercial</option>
                      {responsavelAtualInvalido ? (
                        <option value={responsavelAtualInvalido.id}>
                          {responsavelAtualInvalido.nome}
                          {!responsavelAtualInvalido.valido ? ' (inválido)' : ''}
                        </option>
                      ) : null}
                      {responsaveis.map((resp) => (
                        <option key={resp.id} value={resp.id}>
                          {resp.nome}
                        </option>
                      ))}
                    </select>
                    {errors.responsavel_id ? (
                      <p id={responsavelErrorId} className="field-error" role="alert">
                        {IconAlert}
                        <span>{errors.responsavel_id}</span>
                      </p>
                    ) : null}
                  </>
                ) : (
                  <input
                    id={responsavelId}
                    type="text"
                    className="input"
                    value={loadedCorretor?.responsavel.nome ?? user?.nome ?? ''}
                    readOnly
                    disabled
                  />
                )}
              </div>

              <div className="field cadastro-col-5">
                <label htmlFor={cidadeId} className="field-label">
                  Cidade
                </label>
                <input
                  id={cidadeId}
                  type="text"
                  className="input"
                  maxLength={200}
                  placeholder="Ex.: Vitória"
                  value={form.cidade}
                  disabled={submitting}
                  onChange={(event) => updateField('cidade', event.target.value)}
                />
              </div>

              <div className="field cadastro-col-5">
                <label htmlFor={bairroId} className="field-label">
                  Bairro
                </label>
                <input
                  id={bairroId}
                  type="text"
                  className="input"
                  maxLength={200}
                  placeholder="Ex.: Praia do Canto"
                  value={form.bairro}
                  disabled={submitting}
                  onChange={(event) => updateField('bairro', event.target.value)}
                />
              </div>

              <div className="field cadastro-col-2">
                <label htmlFor={ufId} className="field-label">
                  UF
                </label>
                <select
                  id={ufId}
                  className="select"
                  value={form.uf}
                  disabled={submitting}
                  onChange={(event) => updateField('uf', event.target.value)}
                >
                  <option value="">—</option>
                  {UFS_BR.map((uf) => (
                    <option key={uf} value={uf}>
                      {uf}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </section>

          {/* Bloco 3: Agenda de visitas & Contatos */}
          <section
            className="surface-card ficha-panel"
            aria-labelledby="cadastro-visitas-contatos-heading"
          >
            <div className="ficha-section-head">
              <h2 id="cadastro-visitas-contatos-heading" className="ficha-section-title">
                3. Agenda de visitas e contatos
              </h2>
            </div>

            <div className="cadastro-form-grid">
              <div className="field cadastro-col-4">
                <label htmlFor={ultimaVisitaId} className="field-label">
                  Última visita
                </label>
                <input
                  id={ultimaVisitaId}
                  type="date"
                  className="input"
                  value={form.ultima_visita}
                  disabled={submitting}
                  onChange={(event) => updateField('ultima_visita', event.target.value)}
                />
              </div>

              <div className="field cadastro-col-4">
                <label htmlFor={intervaloId} className="field-label">
                  Intervalo (dias)
                </label>
                <input
                  ref={intervaloRef}
                  id={intervaloId}
                  type="number"
                  min={1}
                  max={3650}
                  className="input tabular"
                  placeholder="Ex.: 30"
                  value={form.intervalo_visita_dias}
                  aria-invalid={errors.intervalo_visita_dias ? 'true' : undefined}
                  aria-describedby={errors.intervalo_visita_dias ? intervaloErrorId : undefined}
                  disabled={submitting}
                  onChange={(event) => updateField('intervalo_visita_dias', event.target.value)}
                />
                {errors.intervalo_visita_dias ? (
                  <p id={intervaloErrorId} className="field-error" role="alert">
                    {IconAlert}
                    <span>{errors.intervalo_visita_dias}</span>
                  </p>
                ) : null}
              </div>

              <div className="field cadastro-col-4">
                <label htmlFor={proximaVisitaId} className="field-label">
                  Próxima visita (calculada)
                </label>
                <input
                  id={proximaVisitaId}
                  type="date"
                  className="input cadastro-readonly-input"
                  value={proximaVisitaCalculada}
                  readOnly
                />
              </div>
            </div>

            <hr className="cadastro-divider" />

            <ContatosEditor
              contatos={contatos}
              errors={contatoErrors}
              disabled={submitting}
              onAdd={handleAddContato}
              onChange={handleContatoChange}
            />
          </section>

          {/* Bloco 4: Situação por seguradora */}
          <section
            className="surface-card ficha-panel"
            aria-labelledby="cadastro-seguradoras-heading"
          >
            <div className="ficha-section-head">
              <div>
                <h2 id="cadastro-seguradoras-heading" className="ficha-section-title">
                  4. Situação por seguradora
                </h2>
                <p className="field-hint">
                  Selecione a situação da planilha ou deixe como &ldquo;Sem informação&rdquo;.
                </p>
              </div>
              <span className="badge badge-neutral tabular">
                {totalVinculosPreenchidos}/{seguradoras.length} preenchidas
              </span>
            </div>

            <SeguradoraVinculosEditor
              seguradoras={seguradoras}
              vinculos={vinculos}
              disabled={submitting}
              onChange={(segCodigo, sit) =>
                setVinculos((prev) => ({ ...prev, [segCodigo]: sit }))
              }
            />
          </section>

          <div className="cadastro-form-actions">
            <Link to={backTo} state={backState} className="btn btn-secondary">
              Cancelar
            </Link>
            <button
              type="submit"
              className="btn btn-primary"
              disabled={submitting}
              aria-busy={submitting}
            >
              {submitting
                ? 'Salvando…'
                : mode === 'edit'
                  ? 'Salvar alterações'
                  : 'Salvar corretora'}
            </button>
          </div>
        </form>

        {/* Inspetor lateral */}
        <aside className="ficha-side-stack" aria-label="Resumo do cadastro">
          <section className="surface-card ficha-panel">
            <h2 className="ficha-inspector-title">
              <span>Resumo</span>
            </h2>

            <div className="cadastro-preview-head">
              <div className="cadastro-preview-nome">
                {form.nome.trim() || 'Nova corretora'}
              </div>
              {form.nome_fantasia.trim() ? (
                <div className="cadastro-preview-fantasia">{form.nome_fantasia.trim()}</div>
              ) : null}
              <div className="cadastro-preview-badges">
                <span className={ETAPA_BADGE_CLASS[form.etapa]}>
                  <span className="badge-dot" aria-hidden="true" />
                  <span>{ETAPA_LABEL[form.etapa]}</span>
                </span>
                {receitaBadge ? (
                  <span className={receitaBadge.className}>{receitaBadge.label}</span>
                ) : null}
              </div>
            </div>

            <div className="ficha-attr-list">
              <div className="ficha-attr-row">
                <span className="ficha-attr-key">{isPj ? 'CNPJ' : 'CPF'}</span>
                <span className="ficha-attr-val mono">
                  {form.cnpj.trim() || <span className="ficha-attr-muted">Não informado</span>}
                </span>
              </div>
              <div className="ficha-attr-row">
                <span className="ficha-attr-key">SUSEP</span>
                <span className="ficha-attr-val mono">
                  {form.susep.trim() || <span className="ficha-attr-muted">Não informada</span>}
                </span>
              </div>
              <div className="ficha-attr-row">
                <span className="ficha-attr-key">Localização</span>
                <span className="ficha-attr-val">
                  {form.cidade.trim() || form.uf.trim() ? (
                    `${form.cidade.trim()}${form.cidade.trim() && form.uf.trim() ? '/' : ''}${form.uf.trim()}`
                  ) : (
                    <span className="ficha-attr-muted">Não informada</span>
                  )}
                </span>
              </div>
              <div className="ficha-attr-row">
                <span className="ficha-attr-key">Próxima visita</span>
                <span className="ficha-attr-val tabular">
                  {proximaVisitaCalculada ? (
                    formatarData(proximaVisitaCalculada)
                  ) : (
                    <span className="ficha-attr-muted">Não agendada</span>
                  )}
                </span>
              </div>
              <div className="ficha-attr-row">
                <span className="ficha-attr-key">Situações preenchidas</span>
                <span className="ficha-attr-val tabular">
                  {totalVinculosPreenchidos} de {seguradoras.length} ({SITUACOES_ORDEM.length}{' '}
                  opções)
                </span>
              </div>
            </div>
          </section>
        </aside>
      </div>
    </AppShell>
  );
}
