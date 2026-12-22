import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from 'react';
import { getSituacaoMeta } from '../../api/baseCorretores';
import { ApiError } from '../../api/client';
import {
  criarPedidoEquipe,
  obterNovoPedidoCorretor,
  type EnviadaPorFora,
  type NovoPedido,
  type SeguradoraNovoPedido,
} from '../../pages/cadastros/api';
import { Link, useRouter } from '../../router';
import { formatarCep, formatarCnpj, formatarData, formatarDataHora } from '../../utils/documentos';
import { obterMarcaSeguradora } from '../../utils/seguradoras';
import { IconAlert, IconWarning } from '../Icons';
import { ModalDialog } from '../ModalDialog';

const ORIGEM_LABEL: Record<'portal' | 'importado' | 'equipe', string> = {
  portal: 'Portal',
  importado: 'Importação',
  equipe: 'Equipe',
};

const DATA_BRASIL = new Intl.DateTimeFormat('sv-SE', { timeZone: 'America/Sao_Paulo' });

function hojeIsoBrasil(): string {
  return DATA_BRASIL.format(new Date());
}

function rotuloSituacao(situacao: string): string {
  if (situacao === 'nao_verificado') return 'Não verificado';
  return getSituacaoMeta(situacao)?.label ?? situacao.replace(/_/g, ' ');
}

interface EstadoPorFora {
  ativo: boolean;
  protocolo: string;
  data: string;
}

export function NovoPedidoEquipeDialog({
  corretorId,
  onClose,
  onUnauthorized,
}: {
  corretorId: string;
  onClose: () => void;
  onUnauthorized: () => void;
}) {
  const { navigate } = useRouter();
  const [dados, setDados] = useState<NovoPedido | null>(null);
  const [carregando, setCarregando] = useState(true);
  const [erroCarga, setErroCarga] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [selecionadas, setSelecionadas] = useState<Set<string>>(() => new Set());
  const [confirmadas, setConfirmadas] = useState<Set<string>>(() => new Set());
  const [confirmandoSeg, setConfirmandoSeg] = useState<string | null>(null);
  const [porFora, setPorFora] = useState<Record<string, EstadoPorFora>>({});

  const [erro, setErro] = useState<string | null>(null);
  const [errosCampo, setErrosCampo] = useState<Record<string, string>>({});
  const [enviando, setEnviando] = useState(false);

  const formId = useId();
  const prefixo = useId();
  const erroId = useId();
  const confirmarBtnRef = useRef<HTMLButtonElement | null>(null);
  const focoAlvoRef = useRef<string | null>(null);

  const carregar = useCallback(() => {
    setCarregando(true);
    setErroCarga(null);
    setReloadKey((k) => k + 1);
  }, []);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    obterNovoPedidoCorretor(corretorId, controller.signal)
      .then((resp) => {
        if (!active) return;
        setDados(resp);
        setSelecionadas(
          new Set(resp.seguradoras.filter((s) => s.marcada).map((s) => s.seguradora)),
        );
        setConfirmadas(new Set());
        setConfirmandoSeg(null);
        setPorFora({});
        setErro(null);
        setErrosCampo({});
      })
      .catch((error: unknown) => {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        setErroCarga(
          error instanceof ApiError && error.status === 404
            ? 'Corretor indisponível para pedido (precisa ser PJ ativo com CNPJ).'
            : 'Não foi possível carregar os dados para o novo pedido.',
        );
      })
      .finally(() => {
        if (active) setCarregando(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [corretorId, reloadKey, onUnauthorized]);

  useEffect(() => {
    if (confirmandoSeg) {
      confirmarBtnRef.current?.focus();
    }
  }, [confirmandoSeg]);

  useEffect(() => {
    if (enviando || !focoAlvoRef.current) return;
    const alvo = focoAlvoRef.current;
    focoAlvoRef.current = null;
    document.getElementById(alvo)?.focus();
  }, [enviando, errosCampo, erro]);

  const idDe = (seg: string, parte: 'pedir' | 'fora' | 'protocolo' | 'data') =>
    `${prefixo}-${seg}-${parte}`;

  const alternarPedir = (item: SeguradoraNovoPedido, marcar: boolean) => {
    setErro(null);
    if (!marcar) {
      setSelecionadas((prev) => {
        const next = new Set(prev);
        next.delete(item.seguradora);
        return next;
      });
      setConfirmadas((prev) => {
        const next = new Set(prev);
        next.delete(item.seguradora);
        return next;
      });
      if (confirmandoSeg === item.seguradora) setConfirmandoSeg(null);
      return;
    }

    if (!item.marcada && !confirmadas.has(item.seguradora)) {
      setConfirmandoSeg(item.seguradora);
      return;
    }

    setSelecionadas((prev) => new Set(prev).add(item.seguradora));
  };

  const confirmarInclusao = (seguradora: string) => {
    setConfirmadas((prev) => new Set(prev).add(seguradora));
    setSelecionadas((prev) => new Set(prev).add(seguradora));
    setConfirmandoSeg(null);
    setErro(null);
  };

  const alternarPorFora = (seguradora: string, ativo: boolean) => {
    setErro(null);
    setPorFora((prev) => ({
      ...prev,
      [seguradora]: {
        ativo,
        protocolo: prev[seguradora]?.protocolo ?? '',
        data: prev[seguradora]?.data ?? '',
      },
    }));
    if (ativo) {
      setSelecionadas((prev) => {
        const next = new Set(prev);
        next.delete(seguradora);
        return next;
      });
      if (confirmandoSeg === seguradora) setConfirmandoSeg(null);
    }
  };

  const atualizarPorFora = (
    seguradora: string,
    parte: Partial<Pick<EstadoPorFora, 'protocolo' | 'data'>>,
  ) => {
    setPorFora((prev) => ({
      ...prev,
      [seguradora]: {
        ativo: true,
        protocolo: prev[seguradora]?.protocolo ?? '',
        data: prev[seguradora]?.data ?? '',
        ...parte,
      },
    }));
    setErrosCampo((prev) => {
      const next = { ...prev };
      if (parte.protocolo !== undefined) delete next[idDe(seguradora, 'protocolo')];
      if (parte.data !== undefined) delete next[idDe(seguradora, 'data')];
      return next;
    });
  };

  const onSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!dados || dados.pedido_aberto || enviando) return;

    const hoje = hojeIsoBrasil();
    const enviadas: EnviadaPorFora[] = [];
    const novosErros: Record<string, string> = {};
    let primeiroFoco: string | null = null;

    for (const seg of dados.seguradoras) {
      const estado = porFora[seg.seguradora];
      if (!estado?.ativo) continue;
      const proto = estado.protocolo.trim();
      const data = estado.data.trim();
      if (!proto) {
        const idCampo = idDe(seg.seguradora, 'protocolo');
        novosErros[idCampo] = 'Informe o protocolo.';
        primeiroFoco ??= idCampo;
      }
      if (!data || data < '2000-01-01' || data > hoje) {
        const idCampo = idDe(seg.seguradora, 'data');
        novosErros[idCampo] = 'Informe uma data válida até hoje.';
        primeiroFoco ??= idCampo;
      }
      if (proto && data >= '2000-01-01' && data <= hoje) {
        enviadas.push({ seguradora: seg.seguradora, protocolo: proto, data });
      }
    }

    if (Object.keys(novosErros).length > 0) {
      setErrosCampo(novosErros);
      setErro('Revise os dados das seguradoras enviadas por fora.');
      focoAlvoRef.current = primeiroFoco;
      return;
    }

    const segsPedidas = dados.seguradoras
      .filter((s) => !porFora[s.seguradora]?.ativo && selecionadas.has(s.seguradora))
      .map((s) => s.seguradora);

    if (segsPedidas.length === 0 && enviadas.length === 0) {
      const primeiro = dados.seguradoras[0]?.seguradora;
      setErro('Escolha pelo menos uma seguradora para pedir ou registrar como enviada por fora.');
      if (primeiro) focoAlvoRef.current = idDe(primeiro, 'pedir');
      return;
    }

    const semConfirmacao = dados.seguradoras.find(
      (s) => !s.marcada && segsPedidas.includes(s.seguradora) && !confirmadas.has(s.seguradora),
    );
    if (semConfirmacao) {
      setConfirmandoSeg(semConfirmacao.seguradora);
      setErro(`Confirme a inclusão de ${semConfirmacao.nome}, que já possui vínculo.`);
      return;
    }

    setEnviando(true);
    setErro(null);
    setErrosCampo({});
    try {
      const criado = await criarPedidoEquipe({
        corretor_id: dados.ficha.id,
        seguradoras: segsPedidas,
        enviadas,
        confirmar: [...confirmadas].filter((s) => segsPedidas.includes(s)),
      });
      onClose();
      navigate(`/cadastros/pedidos/${criado.id}`);
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      if (error instanceof ApiError && error.status === 409) {
        setErro('Já existe um pedido em aberto para este CNPJ.');
        carregar();
        return;
      }
      if (error instanceof ApiError && error.status === 422) {
        if (error.campo === 'confirmar') {
          setErro('Confirme a inclusão das seguradoras já cadastradas antes de criar o pedido.');
        } else if (error.campo === 'enviadas') {
          setErro('Confira o protocolo e a data das seguradoras enviadas por fora.');
        } else {
          setErro('Revise as seguradoras selecionadas e tente novamente.');
        }
        return;
      }
      setErro('Não foi possível criar o pedido. Tente novamente.');
    } finally {
      setEnviando(false);
    }
  };

  const podeCriar = Boolean(dados && !dados.pedido_aberto);
  const ficha = dados?.ficha;
  const endereco = ficha
    ? [ficha.logradouro, ficha.numero, ficha.complemento, ficha.bairro]
        .filter((v) => v?.trim())
        .join(', ')
    : '';
  const cidadeUf = ficha
    ? [ficha.cidade, ficha.uf].filter((v) => v?.trim()).join(' / ')
    : '';

  return (
    <ModalDialog
      open
      size="wide"
      title="Novo pedido de cadastro"
      description="Os dados da ficha serão copiados para o pedido. A corretora receberá o link para conferir e aceitar."
      onClose={enviando ? () => {} : onClose}
      footer={
        podeCriar ? (
          <>
            <button
              type="button"
              className="btn btn-secondary"
              onClick={onClose}
              disabled={enviando}
            >
              Cancelar
            </button>
            <button
              type="submit"
              form={formId}
              className="btn btn-primary"
              disabled={enviando}
              aria-busy={enviando}
            >
              {enviando ? 'Criando pedido…' : 'Criar pedido'}
            </button>
          </>
        ) : (
          <button type="button" className="btn btn-secondary" onClick={onClose}>
            Fechar
          </button>
        )
      }
    >
      {carregando ? (
        <p className="surface-card-desc" role="status" aria-live="polite">
          Carregando dados da ficha…
        </p>
      ) : erroCarga ? (
        <div className="form-stack">
          <div className="alert alert-error" role="alert">
            {IconAlert}
            <span>{erroCarga}</span>
          </div>
          <div>
            <button type="button" className="btn btn-secondary btn-sm" onClick={carregar}>
              Tentar novamente
            </button>
          </div>
        </div>
      ) : dados && ficha ? (
        <div className="form-stack">
          {dados.pedido_aberto ? (
            <div className="alert alert-warn cad-pedido-aberto" role="status">
              {IconWarning}
              <div className="cad-pedido-aberto-corpo">
                <p>
                  Já existe um pedido em aberto para este CNPJ: protocolo{' '}
                  <strong className="mono">{dados.pedido_aberto.protocolo}</strong> (
                  {ORIGEM_LABEL[dados.pedido_aberto.origem]} ·{' '}
                  {formatarDataHora(dados.pedido_aberto.criado_em)}). Não é possível criar outro.
                </p>
                <Link
                  to={`/cadastros/pedidos/${dados.pedido_aberto.id}`}
                  className="btn btn-primary btn-sm"
                  onClick={onClose}
                >
                  Abrir pedido {dados.pedido_aberto.protocolo}
                </Link>
              </div>
            </div>
          ) : null}

          <section aria-labelledby={`${prefixo}-ficha-titulo`}>
            <h3 id={`${prefixo}-ficha-titulo`} className="form-section-title">
              Dados copiados da ficha
            </h3>
            <dl className="detail-grid">
              <div className="detail-field">
                <dt>Razão social</dt>
                <dd>{ficha.razao_social}</dd>
              </div>
              <div className="detail-field">
                <dt>CNPJ</dt>
                <dd className="mono">{formatarCnpj(ficha.cnpj)}</dd>
              </div>
              <div className="detail-field">
                <dt>Nome fantasia</dt>
                <dd>{ficha.nome_fantasia ?? '—'}</dd>
              </div>
              <div className="detail-field">
                <dt>SUSEP</dt>
                <dd className="mono">{ficha.susep ?? '—'}</dd>
              </div>
              <div className="detail-field">
                <dt>Responsável</dt>
                <dd>{ficha.responsavel ?? '—'}</dd>
              </div>
              <div className="detail-field">
                <dt>Situação na Receita</dt>
                <dd>
                  {ficha.situacao_receita
                    ? `${ficha.situacao_receita}${
                        ficha.receita_consultada_em
                          ? ` (${formatarData(ficha.receita_consultada_em)})`
                          : ''
                      }`
                    : '—'}
                </dd>
              </div>
              <div className="detail-field">
                <dt>E-mail</dt>
                <dd>{ficha.email ?? '—'}</dd>
              </div>
              <div className="detail-field">
                <dt>Telefone</dt>
                <dd>{ficha.telefone ?? '—'}</dd>
              </div>
              <div className="detail-field">
                <dt>WhatsApp</dt>
                <dd>{ficha.whatsapp ?? '—'}</dd>
              </div>
              <div className="detail-field">
                <dt>Endereço</dt>
                <dd>
                  {endereco || cidadeUf || ficha.cep
                    ? [
                        endereco,
                        cidadeUf,
                        ficha.cep ? `CEP ${formatarCep(ficha.cep)}` : '',
                      ]
                        .filter(Boolean)
                        .join(' · ')
                    : '—'}
                </dd>
              </div>
            </dl>
          </section>

          {!dados.pedido_aberto ? (
            <form id={formId} className="form-stack" onSubmit={onSubmit} noValidate>
              {erro ? (
                <div id={erroId} className="alert alert-error" role="alert">
                  {IconAlert}
                  <span>{erro}</span>
                </div>
              ) : null}

              <fieldset className="form-fieldset" disabled={enviando}>
                <legend className="field-label">Seguradoras</legend>
                <p className="field-hint" style={{ marginBottom: 10 }}>
                  Seguradoras já cadastradas ou em processo vêm desmarcadas e pedem confirmação para incluir.
                </p>
                <ul className="cad-novo-seg-lista">
                  {dados.seguradoras.map((item) => {
                    const marca = obterMarcaSeguradora(item.seguradora);
                    const fora = porFora[item.seguradora];
                    const ativoPorFora = Boolean(fora?.ativo);
                    const marcada = !ativoPorFora && selecionadas.has(item.seguradora);
                    const pedindoConfirmacao = confirmandoSeg === item.seguradora;
                    const pedirId = idDe(item.seguradora, 'pedir');
                    const foraId = idDe(item.seguradora, 'fora');
                    const protoId = idDe(item.seguradora, 'protocolo');
                    const dataId = idDe(item.seguradora, 'data');

                    return (
                      <li key={item.seguradora} className="cad-novo-seg-item">
                        <div className="cad-novo-seg-topo">
                          <label className="cadastro-checkbox-label cad-novo-seg-nome" htmlFor={pedirId}>
                            <input
                              id={pedirId}
                              type="checkbox"
                              checked={marcada}
                              disabled={ativoPorFora}
                              onChange={(e) => alternarPedir(item, e.target.checked)}
                            />
                            <span>{marca.nome || item.nome}</span>
                          </label>

                          <div className="cad-novo-seg-meta">
                            <span
                              className={
                                item.marcada ? 'badge badge-neutral' : 'badge badge-warn'
                              }
                            >
                              {rotuloSituacao(item.situacao)}
                            </span>
                            {item.situacao_em ? (
                              <span className="cad-sub tabular">
                                em {formatarData(item.situacao_em)}
                              </span>
                            ) : null}
                          </div>

                          <label className="cadastro-checkbox-label" htmlFor={foraId}>
                            <input
                              id={foraId}
                              type="checkbox"
                              checked={ativoPorFora}
                              onChange={(e) =>
                                alternarPorFora(item.seguradora, e.target.checked)
                              }
                            />
                            <span>Já enviei por fora</span>
                          </label>
                        </div>

                        {pedindoConfirmacao ? (
                          <div
                            className="alert alert-warn cad-novo-confirmar"
                            role="region"
                            aria-label={`Confirmar inclusão de ${marca.nome || item.nome}`}
                          >
                            {IconWarning}
                            <div className="cad-novo-confirmar-corpo">
                              <p>
                                {marca.nome || item.nome} já consta como{' '}
                                <strong>{rotuloSituacao(item.situacao)}</strong>
                                {item.situacao_em ? ` (${formatarData(item.situacao_em)})` : ''}.
                                Confirmar inclusão mesmo assim?
                              </p>
                              <div className="cad-novo-confirmar-acoes">
                                <button
                                  ref={confirmarBtnRef}
                                  type="button"
                                  className="btn btn-primary btn-sm"
                                  onClick={() => confirmarInclusao(item.seguradora)}
                                >
                                  Confirmar inclusão
                                </button>
                                <button
                                  type="button"
                                  className="btn btn-secondary btn-sm"
                                  onClick={() => setConfirmandoSeg(null)}
                                >
                                  Cancelar
                                </button>
                              </div>
                            </div>
                          </div>
                        ) : null}

                        {ativoPorFora ? (
                          <div className="cad-novo-por-fora">
                            <p className="cad-sub">
                              Nascerá em “Em análise” com este protocolo e não entrará na fila do robô.
                            </p>
                            <div className="form-grid-2">
                              <div className="field">
                                <label htmlFor={protoId} className="field-label">
                                  Protocolo ({marca.nome || item.nome})
                                </label>
                                <input
                                  id={protoId}
                                  type="text"
                                  className="input mono"
                                  maxLength={100}
                                  value={fora?.protocolo ?? ''}
                                  aria-invalid={Boolean(errosCampo[protoId])}
                                  aria-describedby={
                                    errosCampo[protoId] ? `${protoId}-erro` : undefined
                                  }
                                  onChange={(e) =>
                                    atualizarPorFora(item.seguradora, {
                                      protocolo: e.target.value,
                                    })
                                  }
                                  required
                                />
                                {errosCampo[protoId] ? (
                                  <p id={`${protoId}-erro`} className="field-error">
                                    {IconAlert}
                                    <span>{errosCampo[protoId]}</span>
                                  </p>
                                ) : null}
                              </div>
                              <div className="field">
                                <label htmlFor={dataId} className="field-label">
                                  Data do envio ({marca.nome || item.nome})
                                </label>
                                <input
                                  id={dataId}
                                  type="date"
                                  className="input"
                                  min="2000-01-01"
                                  max={hojeIsoBrasil()}
                                  value={fora?.data ?? ''}
                                  aria-invalid={Boolean(errosCampo[dataId])}
                                  aria-describedby={
                                    errosCampo[dataId] ? `${dataId}-erro` : undefined
                                  }
                                  onChange={(e) =>
                                    atualizarPorFora(item.seguradora, { data: e.target.value })
                                  }
                                  required
                                />
                                {errosCampo[dataId] ? (
                                  <p id={`${dataId}-erro`} className="field-error">
                                    {IconAlert}
                                    <span>{errosCampo[dataId]}</span>
                                  </p>
                                ) : null}
                              </div>
                            </div>
                          </div>
                        ) : null}
                      </li>
                    );
                  })}
                </ul>
              </fieldset>
            </form>
          ) : null}
        </div>
      ) : null}
    </ModalDialog>
  );
}
