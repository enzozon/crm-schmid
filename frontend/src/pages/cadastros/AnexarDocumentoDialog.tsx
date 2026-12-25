import { useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, type FormEvent } from 'react';
import { ApiError } from '../../api/client';
import { IconAlert } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { TIPO_SOCIO } from '../../components/cadastros/SociosDialog';
import {
  anexarDocumento,
  listarTiposDocumentoPedido,
  type SocioResumo,
  type TipoDocumentoPedido,
} from './api';

export const MAX_BYTES_DOCUMENTO = 10 * 1024 * 1024;
const EXTENSOES_ACEITAS = new Set(['pdf', 'jpg', 'jpeg', 'png']);
const ACEITA_ARQUIVOS = '.pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png';
const TIPOS_DOC_SOCIO = new Set(['socio_rg', 'socio_cpf', 'socio_susep']);

const FOCUSABLE_SELECTOR = [
  'a[href]',
  'button:not([disabled])',
  'input:not([disabled])',
  'select:not([disabled])',
  'textarea:not([disabled])',
  '[tabindex]:not([tabindex="-1"])',
].join(', ');

// Spec 026: nomes dos documentos novos (na lista de documentos já enviados, os antigos seguem pelo código).
export const NOME_DOC: Record<string, string> = {
  declaracao_simples: 'Declaração do Simples',
  declaracao_isencoes: 'Declaração de isenções',
  socio_rg: 'RG',
  socio_cpf: 'CPF',
  socio_susep: 'Habilitação SUSEP',
};

const ROTULO_DOC_COMPLEMENTAR: Record<string, string> = {
  contrato_social: 'Contrato social',
  metlife_formulario_assinado: 'Formulário MetLife assinado',
  metlife_comprovante_endereco: 'Comprovante de endereço MetLife',
  metlife_ultima_alteracao: 'Última alteração contratual MetLife',
  metlife_declaracao_sindical: 'Declaração sindical MetLife',
  metlife_declaracao_sindicato: 'Declaração do sindicato MetLife',
  metlife_comprovante_sindical: 'Comprovante sindical MetLife',
  cartao_cnpj: 'Cartão CNPJ',
  comprovante_susep: 'Comprovante SUSEP',
  comprovante_bancario: 'Comprovante de dados bancários',
  comprovante_endereco: 'Comprovante de endereço',
  inscricao_municipal: 'Inscrição municipal',
  documento_socios: 'Documento do responsável técnico e dos sócios',
};

export function rotuloTipoDocumento(tipo: string): string {
  return NOME_DOC[tipo] ?? ROTULO_DOC_COMPLEMENTAR[tipo] ?? tipo;
}

const NUM_BR = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 1 });

export function formatarTamanhoDocumento(bytes: number): string {
  if (bytes < 1024) return `${bytes}\u00a0B`;
  if (bytes < 1024 * 1024) return `${NUM_BR.format(Math.round(bytes / 1024))}\u00a0KB`;
  return `${NUM_BR.format(bytes / (1024 * 1024))}\u00a0MB`;
}

export function extensaoArquivo(nome: string): string {
  const ponto = nome.lastIndexOf('.');
  return ponto < 0 ? '' : nome.slice(ponto + 1).toLowerCase();
}

export function validarArquivoDocumento(arquivo: Pick<File, 'name' | 'size'>): string | null {
  if (!EXTENSOES_ACEITAS.has(extensaoArquivo(arquivo.name))) {
    return 'Tipo de arquivo não aceito. Envie PDF, JPG ou PNG.';
  }
  if (arquivo.size === 0) {
    return 'O arquivo está vazio.';
  }
  if (arquivo.size > MAX_BYTES_DOCUMENTO) {
    return 'O arquivo passa de 10 MB. Envie uma versão menor.';
  }
  return null;
}

function ordenarTipos(
  tipos: TipoDocumentoPedido[],
  socios: SocioResumo[],
): TipoDocumentoPedido[] {
  const temSocios = socios.length > 0;
  const temSocioComSusep = socios.some((s) => s.tipo !== 'sem_susep');
  const visiveis = tipos.filter((t) => {
    if (!temSocios && TIPOS_DOC_SOCIO.has(t.tipo)) return false;
    if (t.tipo === 'socio_susep' && !temSocioComSusep) return false;
    return true;
  });
  const rank = (t: TipoDocumentoPedido) => {
    if (t.max <= 0 || t.usados >= t.max) return 2;
    return t.usados === 0 ? 0 : 1;
  };
  return visiveis
    .map((item, idx) => ({ item, idx }))
    .sort((a, b) => rank(a.item) - rank(b.item) || a.idx - b.idx)
    .map(({ item }) => item);
}

function mensagemErroAnexo(error: unknown): string {
  if (error instanceof ApiError) {
    switch (error.status) {
      case 403:
        return 'Você não tem permissão para anexar documentos neste pedido.';
      case 404:
        return 'Pedido não encontrado ou indisponível.';
      case 408:
        return 'O envio demorou demais e expirou. Tente novamente.';
      case 409:
        return 'Este pedido está encerrado ou com documentos expurgados e não aceita novos anexos.';
      case 413:
        return 'O arquivo passa de 10 MB. Envie uma versão menor.';
      case 422:
        if (error.campo === 'arquivo' || error.campo === 'extensao') {
          return 'O arquivo não é um PDF, JPG ou PNG válido, está vazio ou não combina com a extensão.';
        }
        if (error.campo === 'duplicado') {
          return 'Este mesmo arquivo já está anexado neste documento. Escolha outro arquivo.';
        }
        if (error.campo === 'cota') {
          return 'Este documento já foi enviado para o sócio ou o pedido atingiu o limite de arquivos.';
        }
        if (error.campo === 'tipo') {
          return 'Este tipo de documento não é aceito para este pedido.';
        }
        if (error.campo === 'socio') {
          return 'Sócio inválido para este tipo de documento.';
        }
        return 'Não foi possível validar o arquivo ou os dados informados. Revise e tente novamente.';
      case 503:
        return 'O serviço de armazenamento está indisponível no momento. Tente novamente em instantes.';
      default:
        break;
    }
  }
  return 'Não foi possível enviar o documento. Verifique a conexão e tente novamente.';
}

type CampoErro = 'tipo' | 'socio' | 'arquivo' | null;

export function AnexarDocumentoDialog({
  pedidoId,
  socios,
  tipoInicial,
  socioInicialId,
  onClose,
  onConcluido,
  onUnauthorized,
}: {
  pedidoId: string;
  socios: SocioResumo[];
  tipoInicial?: string;
  socioInicialId?: string;
  onClose: () => void;
  onConcluido: (rotuloTipo: string) => void;
  onUnauthorized: () => void;
}) {
  const [tipos, setTipos] = useState<TipoDocumentoPedido[] | null>(null);
  const [carregandoTipos, setCarregandoTipos] = useState(true);
  const [erroCargaTipos, setErroCargaTipos] = useState<string | null>(null);
  const [reloadTiposKey, setReloadTiposKey] = useState(0);

  const [tipo, setTipo] = useState('');
  const [socioId, setSocioId] = useState('');
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [erroCampo, setErroCampo] = useState<CampoErro>(null);
  const [foco, setFoco] = useState<{ campo: CampoErro } | null>(null);

  const wrapRef = useRef<HTMLDivElement | null>(null);
  const tipoRef = useRef<HTMLSelectElement | null>(null);
  const socioRef = useRef<HTMLSelectElement | null>(null);
  const arquivoRef = useRef<HTMLInputElement | null>(null);
  const sociosRef = useRef(socios);
  const onCloseRef = useRef(onClose);
  useEffect(() => {
    sociosRef.current = socios;
    onCloseRef.current = onClose;
  });

  const formId = useId();
  const tipoId = useId();
  const socioIdHtml = useId();
  const arquivoId = useId();
  const erroId = useId();

  const tiposOrdenados = useMemo(
    () => (tipos ? ordenarTipos(tipos, socios) : []),
    [tipos, socios],
  );
  const precisaSocio = TIPOS_DOC_SOCIO.has(tipo);
  const sociosElegiveis = useMemo(
    () => (tipo === 'socio_susep' ? socios.filter((s) => s.tipo !== 'sem_susep') : socios),
    [socios, tipo],
  );
  const todosCheios =
    tipos !== null && tiposOrdenados.every((t) => t.max <= 0 || t.usados >= t.max);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    listarTiposDocumentoPedido(pedidoId, controller.signal)
      .then((lista) => {
        if (!active) return;
        setTipos(lista);
        const ordenados = ordenarTipos(lista, sociosRef.current);
        const disponivelInicial = tipoInicial
          ? ordenados.find((t) => t.tipo === tipoInicial && t.max > 0 && t.usados < t.max)
          : undefined;
        const primeiroDisponivel = ordenados.find((t) => t.max > 0 && t.usados < t.max);
        const escolhido = disponivelInicial?.tipo ?? primeiroDisponivel?.tipo ?? '';
        setTipo(escolhido);
        if (TIPOS_DOC_SOCIO.has(escolhido) && socioInicialId) {
          const socioValido = sociosRef.current.some(
            (s) => s.id === socioInicialId && (escolhido !== 'socio_susep' || s.tipo !== 'sem_susep'),
          );
          if (socioValido) setSocioId(socioInicialId);
        }
      })
      .catch((error: unknown) => {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        if (error instanceof ApiError && error.status === 403) {
          setErroCargaTipos('Você não tem permissão para anexar documentos neste pedido.');
        } else if (error instanceof ApiError && error.status === 404) {
          setErroCargaTipos('Pedido não encontrado ou indisponível.');
        } else {
          setErroCargaTipos('Não foi possível carregar os tipos de documento. Tente novamente.');
        }
      })
      .finally(() => {
        if (active) setCarregandoTipos(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [pedidoId, reloadTiposKey, tipoInicial, socioInicialId, onUnauthorized]);

  // Garante foco inicial dentro do diálogo, armadilha de Tab e fechamento por Esc (também no jsdom).
  useEffect(() => {
    const dialog = wrapRef.current?.closest('dialog');
    if (!dialog) return;

    const moverFocoInicial = () => {
      if (dialog.contains(document.activeElement)) return;
      const primeiro = dialog.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      primeiro?.focus();
    };
    moverFocoInicial();

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        if (!enviando) onCloseRef.current();
        return;
      }
      if (event.key !== 'Tab') return;
      const focusables = Array.from(dialog.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR));
      if (focusables.length === 0) {
        event.preventDefault();
        return;
      }
      const primeiro = focusables[0]!;
      const ultimo = focusables[focusables.length - 1]!;
      const ativo = document.activeElement;
      if (event.shiftKey) {
        if (ativo === primeiro || !dialog.contains(ativo)) {
          event.preventDefault();
          ultimo.focus();
        }
      } else if (ativo === ultimo || !dialog.contains(ativo)) {
        event.preventDefault();
        primeiro.focus();
      }
    };

    dialog.addEventListener('keydown', handleKeyDown);
    return () => {
      dialog.removeEventListener('keydown', handleKeyDown);
    };
  }, [enviando]);

  const marcarErro = useCallback((campo: CampoErro, mensagem: string) => {
    setErro(mensagem);
    setErroCampo(campo);
    setFoco({ campo });
  }, []);

  // Só depois do envio: durante ele os campos estão desabilitados e não recebem foco.
  useLayoutEffect(() => {
    if (enviando) return;
    if (foco?.campo === 'tipo') tipoRef.current?.focus();
    if (foco?.campo === 'socio') socioRef.current?.focus();
    if (foco?.campo === 'arquivo') arquivoRef.current?.focus();
  }, [enviando, foco]);

  const aoMudarTipo = (novoTipo: string) => {
    setTipo(novoTipo);
    if (erroCampo === 'tipo') {
      setErro(null);
      setErroCampo(null);
    }
    if (!TIPOS_DOC_SOCIO.has(novoTipo)) {
      setSocioId('');
    } else if (novoTipo === 'socio_susep') {
      const valido = socios.some((s) => s.id === socioId && s.tipo !== 'sem_susep');
      if (!valido) setSocioId('');
    }
  };

  const aoEscolherArquivo = (selecionado: File | null) => {
    setArquivo(selecionado);
    if (!selecionado) return;
    const problema = validarArquivoDocumento(selecionado);
    if (problema) {
      setErro(problema);
      setErroCampo('arquivo');
    } else if (erroCampo === 'arquivo' || erro) {
      setErro(null);
      setErroCampo(null);
    }
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (enviando) return;
    if (!tipo) {
      marcarErro('tipo', 'Escolha o tipo de documento.');
      return;
    }
    if (precisaSocio && !socioId) {
      marcarErro('socio', 'Escolha o sócio.');
      return;
    }
    if (!arquivo) {
      marcarErro('arquivo', 'Escolha um arquivo PDF, JPG ou PNG.');
      return;
    }
    const problemaArquivo = validarArquivoDocumento(arquivo);
    if (problemaArquivo) {
      marcarErro('arquivo', problemaArquivo);
      return;
    }

    setEnviando(true);
    setErro(null);
    setErroCampo(null);
    try {
      await anexarDocumento(
        pedidoId,
        {
          tipo,
          extensao: extensaoArquivo(arquivo.name),
          ...(precisaSocio ? { socio: socioId } : {}),
        },
        arquivo,
      );
      onConcluido(rotuloTipoDocumento(tipo));
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      const campoErro: CampoErro =
        error instanceof ApiError && error.status === 422
          ? error.campo === 'tipo'
            ? 'tipo'
            : error.campo === 'socio'
              ? 'socio'
              : error.campo === 'arquivo' ||
                  error.campo === 'extensao' ||
                  error.campo === 'duplicado'
                ? 'arquivo'
                : null
          : null;
      marcarErro(campoErro, mensagemErroAnexo(error));
    } finally {
      setEnviando(false);
    }
  };

  const handleClose = useCallback(() => {
    if (!enviando) onClose();
  }, [enviando, onClose]);

  return (
    <ModalDialog
      open
      title="Anexar documento"
      description="Envie um arquivo em PDF, JPG ou PNG de até 10 MB."
      onClose={handleClose}
      footer={
        <>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={handleClose}
            disabled={enviando}
          >
            Cancelar
          </button>
          <button
            type="submit"
            form={formId}
            className="btn btn-primary"
            disabled={enviando || carregandoTipos || Boolean(erroCargaTipos) || !tipo || todosCheios}
            aria-busy={enviando}
          >
            {enviando ? 'Enviando…' : 'Anexar'}
          </button>
        </>
      }
    >
      <div ref={wrapRef}>
        {carregandoTipos ? (
          <p className="surface-card-desc" role="status">
            Carregando tipos de documento…
          </p>
        ) : erroCargaTipos ? (
          <div className="form-stack">
            <div className="alert alert-error" role="alert">
              {IconAlert}
              <span>{erroCargaTipos}</span>
            </div>
            <div>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => {
                  setCarregandoTipos(true);
                  setErroCargaTipos(null);
                  setReloadTiposKey((k) => k + 1);
                }}
              >
                Tentar novamente
              </button>
            </div>
          </div>
        ) : (
          <form id={formId} className="form-stack" onSubmit={onSubmit} noValidate>
            {erro ? (
              <div className="alert alert-error" role="alert" id={erroId}>
                {IconAlert}
                <span>{erro}</span>
              </div>
            ) : null}

            {todosCheios ? (
              <p className="surface-card-desc" role="status">
                Todos os tipos de documento exigidos neste pedido já atingiram o limite.
              </p>
            ) : null}

            <div className="field">
              <label htmlFor={tipoId} className="field-label">
                Tipo de documento
              </label>
              <select
                id={tipoId}
                ref={tipoRef}
                className="select"
                value={tipo}
                disabled={enviando || todosCheios}
                required
                aria-invalid={erroCampo === 'tipo'}
                aria-describedby={erroCampo === 'tipo' ? erroId : undefined}
                onChange={(e) => aoMudarTipo(e.target.value)}
              >
                {todosCheios ? (
                  <option value="">Nenhum tipo disponível</option>
                ) : null}
                {tiposOrdenados.map((item) => {
                  const cheio = item.max <= 0 || item.usados >= item.max;
                  const rotulo = rotuloTipoDocumento(item.tipo);
                  return (
                    <option key={item.tipo} value={item.tipo} disabled={cheio}>
                      {cheio
                        ? `${rotulo} — já enviado`
                        : item.max > 1
                          ? `${rotulo} (${item.usados}/${item.max})`
                          : rotulo}
                    </option>
                  );
                })}
              </select>
            </div>

            {precisaSocio ? (
              <div className="field">
                <label htmlFor={socioIdHtml} className="field-label">
                  Sócio
                </label>
                <select
                  id={socioIdHtml}
                  ref={socioRef}
                  className="select"
                  value={socioId}
                  disabled={enviando}
                  required
                  aria-invalid={erroCampo === 'socio'}
                  aria-describedby={erroCampo === 'socio' ? erroId : undefined}
                  onChange={(e) => {
                    setSocioId(e.target.value);
                    if (erroCampo === 'socio') {
                      setErro(null);
                      setErroCampo(null);
                    }
                  }}
                >
                  <option value="">Selecione o sócio</option>
                  {sociosElegiveis.map((s) => (
                    <option key={s.id} value={s.id}>
                      {s.nome} · {TIPO_SOCIO[s.tipo]}
                    </option>
                  ))}
                </select>
              </div>
            ) : null}

            <div className="field">
              <label htmlFor={arquivoId} className="field-label">
                Arquivo
              </label>
              <input
                id={arquivoId}
                ref={arquivoRef}
                className="input"
                type="file"
                accept={ACEITA_ARQUIVOS}
                disabled={enviando || todosCheios}
                required
                aria-invalid={erroCampo === 'arquivo'}
                aria-describedby={erroCampo === 'arquivo' ? erroId : undefined}
                onChange={(e) => aoEscolherArquivo(e.target.files?.[0] ?? null)}
              />
              {arquivo ? (
                <p className="field-hint" style={{ overflowWrap: 'anywhere' }}>
                  Selecionado: {arquivo.name} ({formatarTamanhoDocumento(arquivo.size)})
                </p>
              ) : (
                <p className="field-hint">Formatos aceitos: PDF, JPG ou PNG · até 10 MB.</p>
              )}
            </div>
          </form>
        )}
      </div>
    </ModalDialog>
  );
}
