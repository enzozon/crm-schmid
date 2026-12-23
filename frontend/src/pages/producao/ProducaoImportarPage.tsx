import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ChangeEvent,
  type DragEvent,
} from 'react';
import { ApiError } from '../../api/client';
import { BradescoColetaCard } from '../../components/producao/BradescoColetaCard';
import { listarTodosCorretores } from '../../components/producao/listarTodosCorretores';
import {
  confirmarImportacaoProducao,
  descartarImportacaoProducao,
  uploadImportacaoProducao,
  type PreviaImportacao,
} from '../../api/producao';
import type { CorretorResumo } from '../../api/types';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconCheck, IconUpload, IconWarning } from '../../components/Icons';
import { ProducaoAcessoRestrito } from '../../components/producao/ProducaoStates';
import { ProducaoSubnav } from '../../components/producao/ProducaoSubnav';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarData, formatarDataHora } from '../../utils/documentos';
import {
  FONTE_LABEL,
  formatarBytes,
  formatarCompetencia,
  formatarInteiro,
  formatarMoeda2,
  podeImportarProducao,
  PRODUTO_LABEL,
} from '../../utils/producaoFormat';

const MAX_FILE_BYTES = 20 * 1024 * 1024;
const ALLOWED_EXT_RE = /\.(pdf|xlsx|xls)$/i;

interface FilaItem {
  localId: string;
  arquivo: File;
  arquivoNome: string;
  arquivoBytes: number;
  status: 'enviando' | 'previa' | 'confirmando' | 'confirmado' | 'erro';
  progresso: number;
  erro: string | null;
  previa: PreviaImportacao | null;
  referenciaInput: string;
  referenciaEditavel: boolean;
  atualizandoReferencia: boolean;
  vinculos: Record<number, string>;
  forcarMotivo: string;
}

const ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

function normalizarReferenciaParaApi(fonte: PreviaImportacao['fonte'], valor: string): string {
  const limpo = valor.trim();
  if (!limpo) return '';
  if (fonte === 'premio_aceito_xls' && /^\d{4}-\d{2}$/.test(limpo)) {
    return `${limpo}-01`;
  }
  return limpo;
}

function isReferenciaCompleta(valor: string): boolean {
  return ISO_DATE_RE.test(valor);
}

function referenciaParaInput(fonte: PreviaImportacao['fonte'], ref: string | null): string {
  if (!ref) return '';
  if (fonte === 'premio_aceito_xls') {
    return ref.slice(0, 7);
  }
  return ref.slice(0, 10);
}

function totalDiverge(previa: PreviaImportacao): boolean {
  if (previa.total_confere === 'nao_aplicavel') return false;
  return previa.total_confere.some((item) => !item.confere);
}

export function ProducaoImportarPage() {
  useDocumentTitle('Produção · Bradesco · Importar');

  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const canImport = podeImportarProducao(user?.papel);

  const [fila, setFila] = useState<FilaItem[]>([]);
  const [dragOver, setDragOver] = useState(false);
  const [referenciaUpload, setReferenciaUpload] = useState('');
  const [corretores, setCorretores] = useState<CorretorResumo[]>([]);
  const [statusLive, setStatusLive] = useState('');
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const fileInputId = useId();
  const refUploadInputId = useId();
  const seqRef = useRef(0);
  const refreshControllersRef = useRef<Map<string, AbortController>>(new Map());
  const refreshSeqRef = useRef<Map<string, number>>(new Map());

  useEffect(() => {
    const controllers = refreshControllersRef.current;
    return () => {
      for (const controller of controllers.values()) {
        controller.abort();
      }
      controllers.clear();
    };
  }, []);

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  // Carrega corretores da Carteira para o combobox de vínculo de não vinculados
  useEffect(() => {
    if (!canImport) return;

    let active = true;
    const controller = new AbortController();

    listarTodosCorretores(controller.signal)
      .then((itens) => {
        if (!active) return;
        setCorretores(itens);
      })
      .catch((error: unknown) => {
        if (!active) return;
        if (error instanceof DOMException && error.name === 'AbortError') return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
        }
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [canImport, handleUnauthorized]);

  const processarArquivos = async (arquivos: File[]) => {
    if (!canImport || arquivos.length === 0) return;

    for (const arquivo of arquivos) {
      seqRef.current += 1;
      const localId = `imp-${seqRef.current}`;

      if (!ALLOWED_EXT_RE.test(arquivo.name)) {
        setFila((prev) => [
          ...prev,
          {
            localId,
            arquivo,
            arquivoNome: arquivo.name,
            arquivoBytes: arquivo.size,
            status: 'erro',
            progresso: 100,
            erro: 'Formato não aceito. Envie arquivos .pdf, .xlsx ou .xls.',
            previa: null,
            referenciaInput: '',
            referenciaEditavel: false,
            atualizandoReferencia: false,
            vinculos: {},
            forcarMotivo: '',
          },
        ]);
        continue;
      }

      if (arquivo.size > MAX_FILE_BYTES) {
        setFila((prev) => [
          ...prev,
          {
            localId,
            arquivo,
            arquivoNome: arquivo.name,
            arquivoBytes: arquivo.size,
            status: 'erro',
            progresso: 100,
            erro: 'Arquivo acima do limite de 20 MB.',
            previa: null,
            referenciaInput: '',
            referenciaEditavel: false,
            atualizandoReferencia: false,
            vinculos: {},
            forcarMotivo: '',
          },
        ]);
        continue;
      }

      setFila((prev) => [
        ...prev,
        {
          localId,
          arquivo,
          arquivoNome: arquivo.name,
          arquivoBytes: arquivo.size,
          status: 'enviando',
          progresso: 40,
          erro: null,
          previa: null,
          referenciaInput: '',
          referenciaEditavel: false,
          atualizandoReferencia: false,
          vinculos: {},
          forcarMotivo: '',
        },
      ]);

      try {
        const previa = await uploadImportacaoProducao(
          arquivo,
          referenciaUpload.trim() || undefined,
        );
        setFila((prev) =>
          prev.map((item) =>
            item.localId === localId
              ? {
                  ...item,
                  status: 'previa',
                  progresso: 100,
                  erro: null,
                  previa,
                  referenciaInput: referenciaParaInput(previa.fonte, previa.referencia),
                  referenciaEditavel: !previa.referencia,
                  atualizandoReferencia: false,
                }
              : item,
          ),
        );
        setStatusLive(`Prévia gerada para ${arquivo.name}.`);
      } catch (error: unknown) {
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        const msg =
          error instanceof ApiError
            ? (error.detail ?? `Erro HTTP ${error.status} ao gerar prévia.`)
            : 'Não foi possível enviar o arquivo.';
        setFila((prev) =>
          prev.map((item) =>
            item.localId === localId
              ? { ...item, status: 'erro', progresso: 100, erro: msg }
              : item,
          ),
        );
      }
    }
  };

  const handleFileChange = (event: ChangeEvent<HTMLInputElement>) => {
    const files = event.target.files ? Array.from(event.target.files) : [];
    event.target.value = '';
    void processarArquivos(files);
  };

  const handleDrop = (event: DragEvent<HTMLLabelElement>) => {
    event.preventDefault();
    setDragOver(false);
    const files = Array.from(event.dataTransfer.files);
    void processarArquivos(files);
  };

  const handleAlterarReferencia = async (item: FilaItem, novoValor: string) => {
    if (!item.previa) return;
    const previaAtual = item.previa;

    refreshControllersRef.current.get(item.localId)?.abort();
    refreshControllersRef.current.delete(item.localId);

    const refNormalizada = normalizarReferenciaParaApi(previaAtual.fonte, novoValor);
    const deveAtualizar =
      isReferenciaCompleta(refNormalizada) && refNormalizada !== previaAtual.referencia;

    setFila((prev) =>
      prev.map((row) =>
        row.localId === item.localId
          ? {
              ...row,
              referenciaInput: novoValor,
              atualizandoReferencia: deveAtualizar,
              erro: null,
            }
          : row,
      ),
    );

    if (!deveAtualizar) {
      return;
    }

    const reqSeq = (refreshSeqRef.current.get(item.localId) ?? 0) + 1;
    refreshSeqRef.current.set(item.localId, reqSeq);
    const controller = new AbortController();
    refreshControllersRef.current.set(item.localId, controller);

    try {
      const novaPrevia = await uploadImportacaoProducao(
        item.arquivo,
        refNormalizada,
        controller.signal,
      );

      if (
        controller.signal.aborted ||
        refreshSeqRef.current.get(item.localId) !== reqSeq
      ) {
        void descartarImportacaoProducao(novaPrevia.id).catch(() => {});
        return;
      }

      refreshControllersRef.current.delete(item.localId);

      const linhasPendentes = new Set(novaPrevia.nao_vinculados.map((nv) => nv.linha_origem));

      setFila((prev) =>
        prev.map((row) => {
          if (row.localId !== item.localId) return row;
          const vinculosPreservados: Record<number, string> = {};
          for (const [linhaStr, corretorId] of Object.entries(row.vinculos)) {
            const linha = Number(linhaStr);
            if (linhasPendentes.has(linha) && corretorId) {
              vinculosPreservados[linha] = corretorId;
            }
          }
          return {
            ...row,
            previa: novaPrevia,
            atualizandoReferencia: false,
            erro: null,
            vinculos: vinculosPreservados,
          };
        }),
      );

      if (previaAtual.id !== novaPrevia.id) {
        void descartarImportacaoProducao(previaAtual.id).catch(() => {});
      }

      setStatusLive(
        novaPrevia.substitui
          ? `Prévia de ${item.arquivoNome} atualizada; substituirá snapshot ativo.`
          : `Prévia de ${item.arquivoNome} atualizada para a nova referência.`,
      );
    } catch (error: unknown) {
      if (
        (error instanceof DOMException && error.name === 'AbortError') ||
        controller.signal.aborted ||
        refreshSeqRef.current.get(item.localId) !== reqSeq
      ) {
        return;
      }
      refreshControllersRef.current.delete(item.localId);
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      const msg =
        error instanceof ApiError
          ? (error.detail ?? `Erro HTTP ${error.status} ao atualizar a prévia.`)
          : 'Não foi possível atualizar a prévia para a referência escolhida.';
      setFila((prev) =>
        prev.map((row) =>
          row.localId === item.localId
            ? { ...row, atualizandoReferencia: false, erro: msg }
            : row,
        ),
      );
    }
  };

  const handleConfirmar = async (item: FilaItem) => {
    if (!item.previa || item.atualizandoReferencia) return;
    const previa = item.previa;

    if (!previa.estrutura_completa) {
      return;
    }

    const refNormalizada = normalizarReferenciaParaApi(previa.fonte, item.referenciaInput);
    if (!previa.referencia || (item.referenciaEditavel && previa.referencia !== refNormalizada)) {
      setFila((prev) =>
        prev.map((row) =>
          row.localId === item.localId
            ? {
                ...row,
                erro: 'Informe a data de referência e aguarde a atualização da prévia antes de confirmar.',
              }
            : row,
        ),
      );
      return;
    }

    const precisaMotivo = totalDiverge(previa);
    const motivoLimpo = item.forcarMotivo.trim();
    if (precisaMotivo && motivoLimpo.length < 10) {
      setFila((prev) =>
        prev.map((row) =>
          row.localId === item.localId
            ? {
                ...row,
                erro: 'Informe um motivo com pelo menos 10 caracteres para forçar a publicação.',
              }
            : row,
        ),
      );
      return;
    }

    setFila((prev) =>
      prev.map((row) =>
        row.localId === item.localId ? { ...row, status: 'confirmando', erro: null } : row,
      ),
    );

    const vinculosLista =
      previa.fonte === 'premio_aceito_xls'
        ? []
        : Object.entries(item.vinculos)
            .filter(([, corretorId]) => corretorId.length > 0)
            .map(([linhaOrigem, corretorId]) => ({
              linha_origem: Number(linhaOrigem),
              corretor_id: corretorId,
            }));

    try {
      await confirmarImportacaoProducao(previa.id, {
        referencia: previa.referencia,
        substitui_esperado: previa.substitui?.id ?? null,
        vinculos: vinculosLista,
        forcar_motivo: precisaMotivo ? motivoLimpo : undefined,
      });

      setFila((prev) =>
        prev.map((row) =>
          row.localId === item.localId ? { ...row, status: 'confirmado', erro: null } : row,
        ),
      );
      setStatusLive(`Importação de ${item.arquivoNome} publicada com sucesso.`);
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        handleUnauthorized();
        return;
      }
      let msg = 'Não foi possível confirmar a importação.';
      if (error instanceof ApiError) {
        if (error.status === 409) {
          msg = 'A produção mudou desde a prévia; gere a prévia de novo.';
        } else if (error.detail) {
          msg = error.detail;
        }
      }
      setFila((prev) =>
        prev.map((row) =>
          row.localId === item.localId ? { ...row, status: 'previa', erro: msg } : row,
        ),
      );
    }
  };

  const handleDescartar = async (item: FilaItem) => {
    refreshControllersRef.current.get(item.localId)?.abort();
    refreshControllersRef.current.delete(item.localId);
    refreshSeqRef.current.set(item.localId, (refreshSeqRef.current.get(item.localId) ?? 0) + 1);

    if (item.previa && item.status !== 'confirmado') {
      try {
        await descartarImportacaoProducao(item.previa.id);
      } catch (error: unknown) {
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        const erro =
          (error instanceof ApiError && error.detail) ||
          'Não foi possível descartar a prévia.';
        setFila((prev) =>
          prev.map((row) => (row.localId === item.localId ? { ...row, erro } : row)),
        );
        return;
      }
    }
    setFila((prev) => prev.filter((row) => row.localId !== item.localId));
    setStatusLive(`Prévia de ${item.arquivoNome} descartada.`);
  };

  if (!canImport) {
    return (
      <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
        <ProducaoSubnav />
        <ProducaoAcessoRestrito />
      </AppShell>
    );
  }

  return (
    <AppShell sectionTitle="Bradesco" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav />

      <div className="page-header">
        <div>
          <h1 className="page-title">Importar arquivos de produção</h1>
          <p className="page-desc">
            Envie o Mapa de Produção (PDF), a planilha BI (.xlsx) ou o relatório de Prêmio Aceito
            (.xls). Cada arquivo passa por prévia antes de ser publicado.
          </p>
        </div>

        <Link to="/producao/bradesco/historico" className="btn btn-secondary btn-sm">
          Ver histórico
        </Link>
      </div>

      <div className="sr-only" role="status" aria-live="polite">
        {statusLive}
      </div>

      <div className="prod-grid">
        <BradescoColetaCard
          canSolicitar={user?.papel === 'gestor'}
          onUnauthorized={handleUnauthorized}
          onStatusLive={setStatusLive}
        />

        <section className="chart-card col-7">
          <div>
            <h2 className="chart-card-title">Envio de arquivos</h2>
            <p className="chart-card-sub">
              Arraste um ou mais arquivos (.pdf, .xlsx, .xls — até 20 MB cada). O arquivo original
              não fica armazenado após a leitura.
            </p>
          </div>

          <div className="field">
            <label htmlFor={refUploadInputId} className="field-label">
              Referência opcional (para arquivos sem data)
            </label>
            <input
              id={refUploadInputId}
              type="date"
              className="input"
              value={referenciaUpload}
              onChange={(e) => setReferenciaUpload(e.target.value)}
            />
            <span className="chart-note">
              Opcional. Use quando o arquivo não informar a data (ex.: BI) para detectar
              substituições na prévia. Para Prêmio Aceito (.xls), informe o 1º dia do mês.
            </span>
          </div>

          <label
            htmlFor={fileInputId}
            className={dragOver ? 'dropzone dropzone-over' : 'dropzone'}
            onDragEnter={(e) => {
              e.preventDefault();
              setDragOver(true);
            }}
            onDragOver={(e) => {
              e.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={(e) => {
              e.preventDefault();
              setDragOver(false);
            }}
            onDrop={handleDrop}
          >
            {IconUpload}
            <span className="dropzone-title">Arraste os arquivos aqui ou clique para escolher</span>
            <span className="chart-note">Formatos aceitos: .pdf, .xlsx e .xls · máx. 20 MB</span>
            <input
              ref={fileInputRef}
              id={fileInputId}
              type="file"
              multiple
              accept=".pdf,.xlsx,.xls"
              className="sr-only"
              onChange={handleFileChange}
            />
          </label>

          {fila.length > 0 ? (
            <div className="import-queue" aria-label="Fila de importação">
              {fila.map((item) => {
                const previa = item.previa;
                const precisaMotivo = previa ? totalDiverge(previa) : false;
                const refNormalizada = previa
                  ? normalizarReferenciaParaApi(previa.fonte, item.referenciaInput)
                  : '';
                const referenciaPendente = previa
                  ? !previa.referencia ||
                    (item.referenciaEditavel && previa.referencia !== refNormalizada)
                  : false;
                const bloquearConfirmar =
                  !previa ||
                  item.status === 'confirmando' ||
                  item.atualizandoReferencia ||
                  !previa.estrutura_completa ||
                  referenciaPendente ||
                  (precisaMotivo && item.forcarMotivo.trim().length < 10);

                return (
                  <article key={item.localId} className="import-card">
                    <div className="import-card-head">
                      <div>
                        <strong>{item.arquivoNome}</strong>
                        <div className="chart-note">
                          {formatarBytes(item.arquivoBytes)}
                          {previa ? ` · ${FONTE_LABEL[previa.fonte]}` : ''}
                        </div>
                      </div>

                      <div>
                        {item.status === 'enviando' ? (
                          <span className="badge badge-neutral">Gerando prévia…</span>
                        ) : item.atualizandoReferencia ? (
                          <span className="badge badge-neutral">Atualizando prévia…</span>
                        ) : item.status === 'confirmado' ? (
                          <span className="badge badge-success">
                            {IconCheck}
                            <span>Publicado</span>
                          </span>
                        ) : item.status === 'erro' ? (
                          <span className="badge badge-error">Falha na leitura</span>
                        ) : (
                          <span className="badge badge-warn">Prévia pendente</span>
                        )}
                      </div>
                    </div>

                    <div className="import-progress" aria-hidden="true">
                      <div
                        className="import-progress-bar"
                        style={{ width: `${item.progresso}%` }}
                      />
                    </div>

                    {item.erro ? (
                      <div className="alert alert-error" role="alert">
                        {IconAlert}
                        <span>{item.erro}</span>
                      </div>
                    ) : null}

                    {previa && item.status !== 'confirmado' ? (
                      <>
                        <div className="confere-grid">
                          <span className="badge badge-neutral">
                            {formatarInteiro(previa.contagens.corretoras)} corretoras
                          </span>
                          <span className="badge badge-neutral">
                            {formatarInteiro(previa.contagens.linhas)} linhas
                          </span>
                          {previa.contagens.parcelas > 0 ? (
                            <span className="badge badge-neutral">
                              {formatarInteiro(previa.contagens.parcelas)} parcelas
                            </span>
                          ) : null}
                          <span className="badge badge-neutral">
                            Soma: {formatarMoeda2(previa.soma)}
                          </span>
                          {previa.duplicatas > 0 ? (
                            <span className="badge badge-warn">
                              {previa.duplicatas} possível(is) duplicata(s)
                            </span>
                          ) : null}
                        </div>

                        <div className="confere-grid" aria-label="Validação de totais">
                          {previa.total_confere === 'nao_aplicavel' ? (
                            <span className="badge badge-neutral">
                              Conferência de total: não aplicável (Prêmio Aceito)
                            </span>
                          ) : (
                            previa.total_confere.map((tc) => (
                              <span
                                key={`${tc.periodo}-${tc.produto}`}
                                className={
                                  tc.confere ? 'badge badge-success' : 'badge badge-error'
                                }
                              >
                                {tc.periodo === 'mes' ? 'Mês' : 'Ano'} ·{' '}
                                {tc.produto === 'total' ? 'Total' : PRODUTO_LABEL[tc.produto]}:{' '}
                                {tc.confere ? 'total confere ✓' : 'total diverge ✗'}
                              </span>
                            ))
                          )}
                        </div>

                        {!previa.estrutura_completa ? (
                          <div className="alert alert-error" role="alert">
                            {IconAlert}
                            <span>
                              Lote estruturalmente incompleto — falta período, produto ou coluna
                              obrigatória. Não pode ser publicado.
                            </span>
                          </div>
                        ) : null}

                        {previa.substitui ? (
                          <div className="alert alert-warn" role="status">
                            {IconWarning}
                            <span>
                              Esta publicação substituirá o snapshot ativo de{' '}
                              <strong>
                                {previa.fonte === 'premio_aceito_xls'
                                  ? formatarCompetencia(previa.substitui.referencia)
                                  : formatarData(previa.substitui.referencia)}
                              </strong>{' '}
                              (importado em {formatarDataHora(previa.substitui.importado_em)}
                              {previa.substitui.arquivo_nome
                                ? ` · ${previa.substitui.arquivo_nome}`
                                : ''}
                              ).
                            </span>
                          </div>
                        ) : null}

                        {previa.avisos.map((aviso, idx) => (
                          <div key={idx} className="alert alert-warn" role="status">
                            {IconWarning}
                            <span>{aviso}</span>
                          </div>
                        ))}

                        <p className="chart-note">
                          Prévia expira em {formatarDataHora(previa.expira_em)}.
                        </p>

                        {item.referenciaEditavel || !previa.referencia ? (
                          <div className="field">
                            <label
                              htmlFor={`ref-${item.localId}`}
                              className="field-label"
                            >
                              {previa.fonte === 'premio_aceito_xls'
                                ? 'Competência do prêmio aceito'
                                : 'Data de referência'}
                            </label>
                            <input
                              id={`ref-${item.localId}`}
                              type={previa.fonte === 'premio_aceito_xls' ? 'month' : 'date'}
                              className="input"
                              value={item.referenciaInput}
                              disabled={item.status === 'confirmando'}
                              onChange={(e) => {
                                void handleAlterarReferencia(item, e.target.value);
                              }}
                            />
                            {item.atualizandoReferencia ? (
                              <span className="chart-note" role="status">
                                Atualizando prévia para verificar substituições…
                              </span>
                            ) : null}
                          </div>
                        ) : (
                          <p className="chart-note">
                            Referência detectada:{' '}
                            <strong>
                              {previa.fonte === 'premio_aceito_xls'
                                ? formatarCompetencia(previa.referencia)
                                : formatarData(previa.referencia)}
                            </strong>
                          </p>
                        )}

                        {previa.nao_vinculados.length > 0 ? (
                          <div className="field">
                            <span className="field-label">
                              Corretoras não vinculadas ({previa.nao_vinculados.length})
                            </span>
                            <div className="vinculo-list">
                              {previa.nao_vinculados.map((nv) => (
                                <div key={nv.linha_origem} className="vinculo-row">
                                  <div>
                                    <div>
                                      <strong>{nv.nome_origem}</strong>{' '}
                                      <span className="chart-note">
                                        (linha {nv.linha_origem})
                                      </span>
                                    </div>
                                    <div className="chart-note">
                                      {nv.motivo}
                                      {nv.documento ? ` · doc. ${nv.documento}` : ''}
                                    </div>
                                  </div>

                                  {previa.fonte === 'premio_aceito_xls' ? (
                                    <span className="chart-note">
                                      Vínculo automático por CPF/CNPJ (cadastre na Carteira e
                                      reprocesse)
                                    </span>
                                  ) : (
                                    <select
                                      aria-label={`Vincular ${nv.nome_origem} (linha ${nv.linha_origem})`}
                                      className="select"
                                      value={item.vinculos[nv.linha_origem] ?? ''}
                                      onChange={(e) => {
                                        const val = e.target.value;
                                        setFila((prev) =>
                                          prev.map((row) =>
                                            row.localId === item.localId
                                              ? {
                                                  ...row,
                                                  vinculos: {
                                                    ...row.vinculos,
                                                    [nv.linha_origem]: val,
                                                  },
                                                }
                                              : row,
                                          ),
                                        );
                                      }}
                                    >
                                      <option value="">Deixar pendente</option>
                                      {nv.candidatos.length > 0 ? (
                                        <optgroup label="Candidatos sugeridos">
                                          {nv.candidatos.map((cand) => (
                                            <option key={cand.corretor_id} value={cand.corretor_id}>
                                              {cand.nome}
                                            </option>
                                          ))}
                                        </optgroup>
                                      ) : null}
                                      {corretores.length > 0 ? (
                                        <optgroup label="Carteira">
                                          {corretores.map((corr) => (
                                            <option key={corr.id} value={corr.id}>
                                              {corr.nome}
                                            </option>
                                          ))}
                                        </optgroup>
                                      ) : null}
                                    </select>
                                  )}
                                </div>
                              ))}
                            </div>
                          </div>
                        ) : null}

                        {precisaMotivo && previa.estrutura_completa ? (
                          <div className="field">
                            <label
                              htmlFor={`forcar-${item.localId}`}
                              className="field-label"
                            >
                              Motivo para forçar publicação (mín. 10 caracteres)
                            </label>
                            <textarea
                              id={`forcar-${item.localId}`}
                              className="textarea"
                              placeholder="Explique por que publicar mesmo com divergência na conferência de totais"
                              value={item.forcarMotivo}
                              onChange={(e) => {
                                const val = e.target.value;
                                setFila((prev) =>
                                  prev.map((row) =>
                                    row.localId === item.localId
                                      ? { ...row, forcarMotivo: val, erro: null }
                                      : row,
                                  ),
                                );
                              }}
                            />
                          </div>
                        ) : null}

                        <div className="row-actions">
                          <button
                            type="button"
                            className="btn btn-primary btn-sm"
                            disabled={bloquearConfirmar}
                            onClick={() => handleConfirmar(item)}
                          >
                            {item.status === 'confirmando'
                              ? 'Publicando…'
                              : 'Confirmar e publicar'}
                          </button>
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            disabled={item.status === 'confirmando' || item.atualizandoReferencia}
                            onClick={() => handleDescartar(item)}
                          >
                            Descartar
                          </button>
                        </div>
                      </>
                    ) : item.status === 'erro' ? (
                      <div className="row-actions">
                        <button
                          type="button"
                          className="btn btn-secondary btn-sm"
                          onClick={() => handleDescartar(item)}
                        >
                          Remover da fila
                        </button>
                      </div>
                    ) : null}
                  </article>
                );
              })}
            </div>
          ) : null}
        </section>

        <section className="chart-card col-5">
          <div>
            <h2 className="chart-card-title">O que cada arquivo traz</h2>
            <p className="chart-card-sub">
              A precedência entre Mapa e BI é resolvida na leitura; a ordem de carga não altera os
              resultados.
            </p>
          </div>

          <div className="table-wrap">
            <table className="data-table" style={{ minWidth: 0 }}>
              <thead>
                <tr>
                  <th scope="col">Fonte</th>
                  <th scope="col">Conteúdo</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>
                    <strong>Mapa de Produção</strong>
                    <div className="chart-note">.pdf · oficial</div>
                  </td>
                  <td>
                    PEL, objetivo, % Real/Obj, itens e % crescimento oficial (mês e ano).
                  </td>
                </tr>
                <tr>
                  <td>
                    <strong>Planilha BI</strong>
                    <div className="chart-note">.xlsx · complemento</div>
                  </td>
                  <td>
                    Preenche somente métricas que o Mapa não publica, sem sobrescrever zeros
                    oficiais.
                  </td>
                </tr>
                <tr>
                  <td>
                    <strong>Prêmio Aceito</strong>
                    <div className="chart-note">.xls · 1 por mês</div>
                  </td>
                  <td>
                    Parcelas por competência com CPF/CNPJ do corretor; segurado visível apenas na
                    Ficha.
                  </td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </AppShell>
  );
}
