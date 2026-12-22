import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconArrowLeft, IconShield } from '../../components/Icons';
import { SeguradoraLogoBox } from '../../components/baseCorretores/SeguradoraHeader';
import '../../components/cadastros/cadastros.css';
import {
  AvisoDialog,
  BancariosDialog,
  MudarStatusDialog,
} from '../../components/cadastros/dialogos';
import { EditarPedidoDialog } from '../../components/cadastros/EditarPedidoDialog';
import { PerguntasDialog } from '../../components/cadastros/PerguntasDialog';
import { SociosDialog, TIPO_SOCIO } from '../../components/cadastros/SociosDialog';
import {
  DuplicadoBadge,
  STATUS_LABEL,
  StatusBadge,
  transicoes,
} from '../../components/cadastros/status';
import { useDocumentTitle } from '../../hooks/useDocumentTitle';
import { Link, useRouter } from '../../router';
import { formatarCep, formatarCnpj, formatarData, formatarDataHora } from '../../utils/documentos';
import { obterMarcaSeguradora } from '../../utils/seguradoras';
import {
  AnexarDocumentoDialog,
  NOME_DOC,
  formatarTamanhoDocumento,
} from './AnexarDocumentoDialog';
import { ConferenciaIA } from './ConferenciaIA';
import { MetlifeFluxo } from './MetlifeFluxo';
import { RoboExcelsior, useRobosPedido, type SeguradoraRobo } from './RoboExcelsior';

const ROBOS: ReadonlySet<string> = new Set(['excelsior', 'mapfre', 'suhai', 'bradesco', 'zurich', 'youse']);
const SEM_SOCIOS: SocioResumo[] = [];
// spec 028, regra 12: o que a sondagem diária viu no "Seja um corretor" (na fase assistida, só o selo)
const SONDAGEM: Record<'em_andamento' | 'ja_cadastrado' | 'livre' | 'falhou', string> = {
  em_andamento: 'cadastro em andamento',
  ja_cadastrado: 'já cadastrado — confirmar concluído',
  livre: 'não aparece mais — conferir',
  falhou: 'consulta falhou',
};
import {
  baixarDocumento,
  obterPedido,
  type Canario,
  type Documento,
  type ParDetalhado,
  type Pedido,
  type ResumoParRobo,
  type SocioResumo,
} from './api';

function simNao(valor: boolean | null | undefined): string {
  return valor === null || valor === undefined ? '—' : valor ? 'Sim' : 'Não';
}

const ORIGEM_HIST: Record<string, string> = {
  interno: 'equipe',
  portal: 'portal',
  robo: 'robô',
  importacao: 'importação',
};

const SITUACAO_DOC: Record<Documento['situacao'], { label: string; cls: string }> = {
  quarentena: { label: 'Em verificação', cls: 'badge badge-warn' },
  ok: { label: 'Liberado', cls: 'badge badge-success' },
  recusado: { label: 'Recusado', cls: 'badge badge-error' },
};

const MOEDA_BR = new Intl.NumberFormat('pt-BR', { style: 'currency', currency: 'BRL' });
const PERCENTUAL_BR = new Intl.NumberFormat('pt-BR', { maximumFractionDigits: 2 });

/** Decimal da API (string) formatado; mantém o texto se não for número. */
function numero(valor: string | null, formatar: (n: number) => string): string {
  if (!valor?.trim()) return '—';
  const n = Number(valor);
  return Number.isFinite(n) ? formatar(n) : valor;
}

const EM_ABERTO = 'Não respondida';

/** Ranking da spec 039: nulo é pergunta em aberto; lista vazia é "ainda não tem". */
function ranking(itens: Pedido['ranking_seguradoras']): string {
  if (!itens) return EM_ABERTO;
  if (itens.length === 0) return 'Ainda não tem';
  return itens.map((r) => `${r.seguradora} ${PERCENTUAL_BR.format(r.percentual)}\u00a0%`).join(', ');
}

function Campo({ rotulo, children }: { rotulo: string; children: ReactNode }) {
  return (
    <div className="detail-field">
      <dt>{rotulo}</dt>
      <dd>{children ?? '—'}</dd>
    </div>
  );
}

function texto(valor: string | null | undefined): string {
  return valor?.trim() ? valor : '—';
}

type Dialogo =
  | { tipo: 'status' | 'aviso'; parId: string }
  | { tipo: 'bancarios' | 'editar' | 'perguntas' | 'socios' }
  | null;

export function CadastroPedidoPage({ pedidoId }: { pedidoId: string }) {
  const { user, clearSession } = useAuth();
  const { navigate } = useRouter();
  const podeEditar = user?.papel === 'gestor' || user?.papel === 'administrativo';

  const [pedido, setPedido] = useState<Pedido | null>(null);
  const [estado, setEstado] = useState<'carregando' | 'ok' | 'nao-encontrado' | 'erro'>(
    'carregando',
  );
  const [reloadKey, setReloadKey] = useState(0);
  // Última recarga falhou com o pedido já na tela.
  const [falhou, setFalhou] = useState(false);
  const [dialogo, setDialogo] = useState<Dialogo>(null);

  useDocumentTitle(pedido ? `Pedido ${pedido.protocolo}` : 'Pedido de cadastro');

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const recarregar = useCallback(() => {
    setEstado('carregando');
    setReloadKey((k) => k + 1);
  }, []);

  const temRobos = Boolean(podeEditar && pedido?.pares.some((p) => ROBOS.has(p.seguradora)));
  const {
    resumo: resumoRobos,
    carregando: carregandoRobos,
    erro: erroRobos,
    recarregar: recarregarRobos,
  } = useRobosPedido(temRobos && pedido ? pedido.id : null, {
    ativo: temRobos,
    onUnauthorized: handleUnauthorized,
    onTerminar: recarregar,
  });

  const recarregarTudo = useCallback(() => {
    recarregar();
    recarregarRobos();
  }, [recarregar, recarregarRobos]);

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    obterPedido(pedidoId, controller.signal)
      .then((p) => {
        if (!active) return;
        setPedido(p);
        setEstado('ok');
        setFalhou(false);
      })
      .catch((error: unknown) => {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return;
        if (error instanceof ApiError && error.status === 401) {
          handleUnauthorized();
          return;
        }
        // 403 e 404 têm o mesmo corpo na API (não revela se o pedido existe).
        if (error instanceof ApiError && (error.status === 404 || error.status === 403)) {
          setPedido(null);
          setEstado('nao-encontrado');
          return;
        }
        setEstado('erro');
        setFalhou(true);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [pedidoId, reloadKey, handleUnauthorized]);

  const voltar = (
    <Link to="/cadastros/pedidos" className="back-link">
      {IconArrowLeft}
      <span>Pedidos recebidos</span>
    </Link>
  );

  if (!pedido) {
    return (
      <AppShell sectionTitle="Cadastros">
        {voltar}
        {estado === 'carregando' ? (
          <div className="empty-state" role="status" aria-live="polite">
            <p className="empty-desc">Carregando pedido…</p>
          </div>
        ) : estado === 'nao-encontrado' ? (
          <section className="surface-card">
            <h1 className="surface-card-title">Pedido não encontrado</h1>
            <p className="surface-card-desc">
              O link pode estar errado ou o pedido não está disponível para você.
            </p>
          </section>
        ) : (
          <FalhaCarga onTentar={recarregar} />
        )}
      </AppShell>
    );
  }

  const parAberto =
    dialogo && (dialogo.tipo === 'status' || dialogo.tipo === 'aviso')
      ? pedido.pares.find((p) => p.id === dialogo.parId) ?? null
      : null;
  // Um 409 pode levar o par a status final: aí o diálogo de status some.
  const statusAberto =
    parAberto && dialogo?.tipo === 'status' && transicoes(parAberto).length > 0;
  const endereco = [
    pedido.logradouro,
    pedido.numero,
    pedido.complemento,
    pedido.bairro,
  ]
    .filter((v) => v?.trim())
    .join(', ');
  const cidade = [pedido.cidade, pedido.uf].filter((v) => v?.trim()).join('/');

  return (
    <AppShell sectionTitle="Cadastros" wide>
      {voltar}

      {falhou ? (
        <FalhaCarga
          onTentar={recarregar}
          carregando={estado === 'carregando'}
          texto="Não foi possível atualizar o pedido. Os dados abaixo podem estar desatualizados."
        />
      ) : null}

      <section className="detail-header-card" aria-labelledby="pedido-titulo">
        <div className="detail-header-top">
          <div className="detail-title-group">
            <div className="detail-title-row">
              <h1 id="pedido-titulo" className="page-title">
                {pedido.razao_social}
              </h1>
              {pedido.duplicado_de ? <DuplicadoBadge /> : null}
              {pedido.autopreenchimento_falhou ? (
                <span className="badge badge-warn">Autopreenchimento falhou</span>
              ) : null}
            </div>
            <p className="page-desc mono">{formatarCnpj(pedido.cnpj)}</p>
          </div>
          {podeEditar ? (
            <div className="detail-header-actions">
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setDialogo({ tipo: 'editar' })}
              >
                Editar dados
              </button>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setDialogo({ tipo: 'bancarios' })}
              >
                {IconShield}
                <span>Ver dados bancários</span>
              </button>
            </div>
          ) : null}
        </div>
        <div className="detail-header-meta">
          <div className="detail-meta-group">
            <div className="detail-meta-item">
              <span className="detail-meta-label">Protocolo:</span>
              <span className="mono">{pedido.protocolo}</span>
            </div>
            <div className="detail-meta-item">
              <span className="detail-meta-label">Recebido em:</span>
              <span>{formatarDataHora(pedido.criado_em)}</span>
            </div>
            <div className="detail-meta-item">
              <span className="detail-meta-label">Origem:</span>
              <span>{pedido.origem === 'portal' ? 'Portal' : 'Importação'}</span>
            </div>
          </div>
        </div>
      </section>

      <div className="cad-detalhe">
        <div className="cad-coluna">
          <h2 className="sr-only">Seguradoras</h2>
          {pedido.pares.map((par) => (
            <ParCard
              key={par.id}
              par={par}
              documentos={pedido.documentos ?? []}
              gestor={user?.papel === 'gestor'}
              revisao={reloadKey}
              podeEditar={podeEditar}
              resumoPar={resumoRobos?.pares.find((p) => p.par_id === par.id)}
              canarioResumo={resumoRobos?.canarios[par.seguradora]}
              carregandoResumo={carregandoRobos}
              erroResumo={erroRobos}
              onRecarregarResumo={recarregarRobos}
              onUnauthorized={handleUnauthorized}
              onStatus={() => setDialogo({ tipo: 'status', parId: par.id })}
              onAviso={() => setDialogo({ tipo: 'aviso', parId: par.id })}
              onRecarregar={recarregar}
            />
          ))}
          {podeEditar ? (
            <>
              <section className="surface-card" aria-labelledby="sec-aceite">
                <h2 id="sec-aceite" className="surface-card-title">Aceite</h2>
                {pedido.aceite ? (
                  <dl className="detail-grid">
                    <Campo rotulo="Aceito em">{formatarDataHora(pedido.aceite.aceito_em)}</Campo>
                    <Campo rotulo="Versão do termo">{pedido.aceite.termo_versao}</Campo>
                    <Campo rotulo="Seguradoras cientes">
                      {pedido.aceite.seguradoras_ciencia
                        .map((s) => obterMarcaSeguradora(s).nome)
                        .join(', ') || '—'}
                    </Campo>
                  </dl>
                ) : (
                  <p className="surface-card-desc">Sem aceite registrado.</p>
                )}
              </section>
              <section className="surface-card" aria-labelledby="sec-socios">
                <h2 id="sec-socios" className="surface-card-title">Sócios</h2>
                {pedido.socios && pedido.socios.length > 0 ? (
                  <ul className="cad-docs" aria-label="Sócios do pedido">
                    {pedido.socios.map((s) => (
                      <li key={s.id}>
                        <span>
                          {s.nome}
                          <span className="cad-sub">
                            {' '}
                            · {TIPO_SOCIO[s.tipo]}
                            {s.susep ? ` · SUSEP ${s.susep}` : ''} ·{' '}
                            {numero(s.quota, (n) => MOEDA_BR.format(n))}
                          </span>
                        </span>
                        {s.responsavel ? <span className="badge badge-success">Responsável</span> : null}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <p className="surface-card-desc">
                    Sem sócios informados (pedido de antes da spec 026: o link completar pede os dados).
                  </p>
                )}
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={() => setDialogo({ tipo: 'socios' })}
                >
                  {IconShield}
                  <span>Ver e editar sócios</span>
                </button>
              </section>
              <DocumentosPedido
                key={pedido.id}
                pedidoId={pedido.id}
                podeEditar={podeEditar}
                documentos={pedido.documentos ?? []}
                socios={pedido.socios ?? SEM_SOCIOS}
                onRecarregar={recarregarTudo}
                onUnauthorized={handleUnauthorized}
              />
            </>
          ) : (
            <p className="surface-card-desc">
              Aceite, documentos e dados bancários ficam visíveis só para gestor e
              administrativo.
            </p>
          )}
          {podeEditar ? (
            <ConferenciaIA pedidoId={pedido.id} onUnauthorized={handleUnauthorized} />
          ) : null}
        </div>

        <div className="cad-coluna">
          <section className="surface-card" aria-labelledby="sec-corretora">
            <h2 id="sec-corretora" className="surface-card-title">
              Corretora
            </h2>
            <dl className="detail-grid">
              <Campo rotulo="SUSEP">
                <span className="mono">{texto(pedido.susep)}</span>
              </Campo>
              <Campo rotulo="Contato">{texto(pedido.contato_nome)}</Campo>
              <Campo rotulo="E-mail">{texto(pedido.email)}</Campo>
              <Campo rotulo="Telefone">{texto(pedido.telefone)}</Campo>
              <Campo rotulo="WhatsApp">{texto(pedido.whatsapp)}</Campo>
              <Campo rotulo="Endereço">{texto(endereco)}</Campo>
              <Campo rotulo="Cidade">{texto(cidade)}</Campo>
              <Campo rotulo="CEP">
                {pedido.cep ? formatarCep(pedido.cep) : '—'}
              </Campo>
            </dl>
          </section>

          <section className="surface-card" aria-labelledby="sec-perfil">
            <h2 id="sec-perfil" className="surface-card-title">
              Perfil e fiscal
            </h2>
            <dl className="detail-grid">
              <Campo rotulo="Produção anual">
                {numero(pedido.producao_ano, (n) => MOEDA_BR.format(n))}
              </Campo>
              <Campo rotulo="Foco">{pedido.foco.length ? pedido.foco.join(', ') : '—'}</Campo>
              <Campo rotulo="Multicálculo">
                {pedido.multicalculo.length ? pedido.multicalculo.join(', ') : '—'}
              </Campo>
              <Campo rotulo="Simples Nacional">
                {pedido.simples === null ? '—' : pedido.simples ? 'Sim' : 'Não'}
              </Campo>
              <Campo rotulo="Alíquota de ISS">
                {numero(pedido.aliquota_iss, (n) => `${PERCENTUAL_BR.format(n)}\u00a0%`)}
              </Campo>
              <Campo rotulo="Inscrição municipal">{texto(pedido.inscricao_municipal)}</Campo>
              <Campo rotulo="Nome fantasia">{texto(pedido.nome_fantasia)}</Campo>
              <Campo rotulo="Data de fundação">
                {pedido.data_fundacao ? formatarData(pedido.data_fundacao) : '—'}
              </Campo>
              <Campo rotulo="Capital social">
                {numero(pedido.capital_social ?? null, (n) => MOEDA_BR.format(n))}
              </Campo>
              <Campo rotulo="Seguradora retém INSS">
                {pedido.retem_inss
                  ? `Sim · ${texto(pedido.retem_inss_seguradora)}${
                      pedido.retem_inss_cnpj ? ` · ${formatarCnpj(pedido.retem_inss_cnpj)}` : ''
                    }`
                  : simNao(pedido.retem_inss)}
              </Campo>
              <Campo rotulo="Outra corretora">
                {pedido.outra_corretora
                  ? `Sim · ${pedido.outras_corretoras_cnpj.map(formatarCnpj).join(', ')}`
                  : simNao(pedido.outra_corretora)}
              </Campo>
            </dl>
          </section>

          <section className="surface-card" aria-labelledby="sec-perguntas">
            <h2 id="sec-perguntas" className="surface-card-title">
              Perguntas do cadastro
            </h2>
            <dl className="detail-grid">
              <Campo rotulo="Relacionamento com funcionário da Youse ou da CNP">
                {pedido.relacao_youse
                  ? `Sim · ${[pedido.relacao_youse_tipo, pedido.relacao_youse_nome, pedido.relacao_youse_area]
                      .filter(Boolean)
                      .join(' · ')}`
                  : pedido.relacao_youse === false ? 'Não' : EM_ABERTO}
              </Campo>
              <Campo rotulo="Produção anual na Zurich">
                {pedido.producao_zurich ? numero(pedido.producao_zurich, (n) => MOEDA_BR.format(n)) : EM_ABERTO}
              </Campo>
              <Campo rotulo="Principal linha de negócio na Zurich">
                {pedido.linha_negocio_zurich ?? EM_ABERTO}
              </Campo>
              <Campo rotulo="Regime tributário">{pedido.regime_tributario ?? EM_ABERTO}</Campo>
              <Campo rotulo="Você ou algum sócio é PEP">
                {pedido.pep === null || pedido.pep === undefined ? EM_ABERTO : pedido.pep ? 'Sim' : 'Não'}
              </Campo>
              <Campo rotulo="Ranking de seguradoras">{ranking(pedido.ranking_seguradoras)}</Campo>
              <Campo rotulo="Patrimônio líquido">
                {pedido.patrimonio_liquido ? numero(pedido.patrimonio_liquido, (n) => MOEDA_BR.format(n)) : EM_ABERTO}
              </Campo>
            </dl>
            {podeEditar ? (
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                onClick={() => setDialogo({ tipo: 'perguntas' })}
              >
                Responder perguntas
              </button>
            ) : null}
          </section>

        </div>

      </div>

      {parAberto && statusAberto ? (
        <MudarStatusDialog
          par={parAberto}
          seguradoraNome={obterMarcaSeguradora(parAberto.seguradora).nome}
          onClose={() => setDialogo(null)}
          onRecarregar={recarregarTudo}
          onUnauthorized={handleUnauthorized}
        />
      ) : null}
      {parAberto && dialogo?.tipo === 'aviso' ? (
        <AvisoDialog
          par={parAberto}
          seguradoraNome={obterMarcaSeguradora(parAberto.seguradora).nome}
          onClose={() => setDialogo(null)}
          onRecarregar={recarregarTudo}
          onUnauthorized={handleUnauthorized}
        />
      ) : null}
      {dialogo?.tipo === 'editar' ? (
        <EditarPedidoDialog
          pedido={pedido}
          onClose={() => setDialogo(null)}
          onRecarregar={recarregarTudo}
          onUnauthorized={handleUnauthorized}
        />
      ) : null}
      {dialogo?.tipo === 'perguntas' ? (
        <PerguntasDialog
          pedido={pedido}
          onClose={() => setDialogo(null)}
          onRecarregar={recarregarTudo}
          onUnauthorized={handleUnauthorized}
        />
      ) : null}
      {dialogo?.tipo === 'socios' ? (
        <SociosDialog
          pedido={pedido}
          onClose={() => setDialogo(null)}
          onRecarregar={recarregarTudo}
          onUnauthorized={handleUnauthorized}
        />
      ) : null}
      {dialogo?.tipo === 'bancarios' ? (
        <BancariosDialog
          pedidoId={pedido.id}
          onClose={() => setDialogo(null)}
          onUnauthorized={handleUnauthorized}
        />
      ) : null}
    </AppShell>
  );
}

function DocumentosPedido({
  pedidoId,
  podeEditar,
  documentos,
  socios,
  onRecarregar,
  onUnauthorized,
}: {
  pedidoId: string;
  podeEditar: boolean;
  documentos: Documento[];
  socios: SocioResumo[];
  onRecarregar: () => void;
  onUnauthorized: () => void;
}) {
  const nomeSocio = new Map(socios.map((s) => [s.id, s.nome]));
  const [baixandoId, setBaixandoId] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [anexando, setAnexando] = useState(false);
  const [anuncio, setAnuncio] = useState('');
  const anexarBtnRef = useRef<HTMLButtonElement | null>(null);
  const estavaAnexandoRef = useRef(false);

  useLayoutEffect(() => {
    if (estavaAnexandoRef.current && !anexando && anexarBtnRef.current?.isConnected) {
      anexarBtnRef.current.focus();
    }
    estavaAnexandoRef.current = anexando;
  }, [anexando]);

  async function baixar(doc: Documento) {
    setBaixandoId(doc.id);
    setErro(null);
    try {
      await baixarDocumento(doc);
    } catch (error) {
      const status = error instanceof ApiError ? error.status : undefined;
      switch (status) {
        case 401:
          onUnauthorized();
          break;
        case 403:
          setErro('Você não tem permissão para baixar este documento.');
          break;
        case 410:
          setErro('O link de download venceu. Clique em Baixar para gerar outro.');
          break;
        case 404:
          setErro('O documento está indisponível ou o link venceu. Tente baixar novamente.');
          break;
        default:
          setErro('Não foi possível baixar o documento. Tente novamente.');
      }
    } finally {
      setBaixandoId(null);
    }
  }

  return (
    <section className="surface-card" aria-labelledby="sec-documentos">
      <div className="cad-par-head">
        <div className="cad-par-titulo">
          <h2 id="sec-documentos" className="surface-card-title">Documentos</h2>
        </div>
        {podeEditar ? (
          <div className="cad-par-acoes">
            <button
              ref={anexarBtnRef}
              type="button"
              className="btn btn-secondary btn-sm"
              onClick={() => {
                setAnuncio('');
                setAnexando(true);
              }}
            >
              Anexar documento
            </button>
          </div>
        ) : null}
      </div>
      <p className="sr-only" aria-live="polite" role="status">
        {anuncio}
      </p>
      {erro ? <p className="alert alert-error" role="alert">{erro}</p> : null}
      {documentos.length > 0 ? (
        <ul className="cad-docs" aria-label="Documentos enviados">
          {documentos.map((doc) => (
            <li key={doc.id}>
              <span>
                {NOME_DOC[doc.tipo] ?? doc.tipo}
                {doc.socio_id ? ` de ${nomeSocio.get(doc.socio_id) ?? 'sócio'}` : ''}
                <span className="cad-sub">
                  {' '}
                  · {formatarTamanhoDocumento(doc.tamanho)} · {formatarData(doc.criado_em)}
                </span>
              </span>
              <span className={SITUACAO_DOC[doc.situacao].cls}>
                {SITUACAO_DOC[doc.situacao].label}
              </span>
              <button
                type="button"
                className="btn btn-secondary btn-sm"
                disabled={doc.situacao !== 'ok' || baixandoId !== null}
                onClick={() => void baixar(doc)}
              >
                {baixandoId === doc.id ? 'Baixando…' : 'Baixar'}
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="surface-card-desc">Nenhum documento enviado.</p>
      )}
      {anexando ? (
        <AnexarDocumentoDialog
          pedidoId={pedidoId}
          socios={socios}
          onClose={() => setAnexando(false)}
          onConcluido={(rotuloTipo) => {
            setAnexando(false);
            setAnuncio(`Documento ${rotuloTipo} anexado.`);
            onRecarregar();
          }}
          onUnauthorized={onUnauthorized}
        />
      ) : null}
    </section>
  );
}

function ParCard({
  par,
  documentos,
  gestor,
  revisao,
  podeEditar,
  resumoPar,
  canarioResumo,
  carregandoResumo,
  erroResumo,
  onRecarregarResumo,
  onUnauthorized,
  onStatus,
  onAviso,
  onRecarregar,
}: {
  par: ParDetalhado;
  documentos: Documento[];
  gestor: boolean;
  revisao: number;
  podeEditar: boolean;
  resumoPar?: ResumoParRobo;
  canarioResumo?: Canario | null;
  carregandoResumo?: boolean;
  erroResumo?: boolean;
  onRecarregarResumo?: () => void;
  onUnauthorized: () => void;
  onStatus: () => void;
  onAviso: () => void;
  onRecarregar: () => void;
}) {
  const marca = obterMarcaSeguradora(par.seguradora);
  const tituloId = `par-${par.id}`;
  // Mais recente primeiro; no mesmo instante, o id maior (inserido depois) vem antes.
  const historico = [...par.historico].sort(
    (a, b) => Date.parse(b.criado_em) - Date.parse(a.criado_em) || b.id - a.id,
  );

  return (
    <section className="surface-card" aria-labelledby={tituloId}>
      <div className="cad-par-head">
        <div className="cad-par-titulo">
          <SeguradoraLogoBox nome={marca.nome} logo={marca.logo} sigla={marca.sigla} size="compact" />
          <h3 id={tituloId} className="surface-card-title">
            {marca.nome}
          </h3>
          <StatusBadge status={par.status} />
        </div>
        {podeEditar ? (
          <div className="cad-par-acoes">
            {transicoes(par).length > 0 ? (
              <button type="button" className="btn btn-secondary btn-sm" onClick={onStatus}>
                Mudar status
              </button>
            ) : null}
            <button type="button" className="btn btn-ghost btn-sm" onClick={onAviso}>
              Registrar aviso
            </button>
          </div>
        ) : null}
      </div>

      <dl className="detail-grid">
        <Campo rotulo="Corretor avisado em">
          {par.corretor_avisado_em ? formatarDataHora(par.corretor_avisado_em) : 'Ainda não'}
        </Campo>
        <Campo rotulo="Protocolo na seguradora">
          <span className="mono">{texto(par.protocolo_seguradora)}</span>
        </Campo>
        {par.corretor_avisado_obs ? (
          <Campo rotulo="Observação do aviso">{par.corretor_avisado_obs}</Campo>
        ) : null}
      </dl>

      {par.seguradora === 'bradesco' && par.sondagem_resultado ? (
        <p className="cad-sub" role="status">
          Sondagem no Bradesco: <span className="badge badge-neutral">{SONDAGEM[par.sondagem_resultado]}</span>
          {par.sondagem_em ? ` em ${formatarDataHora(par.sondagem_em)}` : ''}
        </p>
      ) : null}

      {podeEditar && par.seguradora === 'metlife' ? <>
        <MetlifeFluxo key={`${par.id}:${revisao}`} parId={par.id} documentos={documentos} gestor={gestor} onUnauthorized={onUnauthorized} />
      </> : null}

      {podeEditar && ROBOS.has(par.seguradora) ? (
        <RoboExcelsior
          seguradora={par.seguradora as SeguradoraRobo}
          parId={par.id}
          pedidoId={par.pedido_id}
          status={par.status}
          resumoPar={resumoPar}
          canarioResumo={canarioResumo}
          carregandoResumo={carregandoResumo}
          erroResumo={erroResumo}
          onRecarregarResumo={onRecarregarResumo}
          onUnauthorized={onUnauthorized}
          onRecarregar={onRecarregar}
        />
      ) : null}

      <ol className="cad-historico" aria-label={`Histórico — ${marca.nome}`}>
        {historico.map((h) => (
          <li key={h.id}>
            <span>
              {h.de ? `${STATUS_LABEL[h.de]} → ` : ''}
              <strong>{STATUS_LABEL[h.para]}</strong>
              <span className="cad-sub"> · {ORIGEM_HIST[h.origem] ?? h.origem}</span>
            </span>
            <span className="cad-hist-quando">{formatarDataHora(h.criado_em)}</span>
            {h.observacao ? <span className="cad-hist-obs">{h.observacao}</span> : null}
          </li>
        ))}
      </ol>
    </section>
  );
}

function FalhaCarga({
  onTentar,
  carregando = false,
  texto = 'Não foi possível carregar o pedido.',
}: {
  onTentar: () => void;
  carregando?: boolean;
  texto?: string;
}) {
  return (
    <div className="alert alert-error" role="alert">
      {IconAlert}
      <span style={{ flex: 1 }}>{texto}</span>
      <button
        type="button"
        className="btn btn-secondary btn-sm"
        onClick={onTentar}
        disabled={carregando}
        aria-busy={carregando}
      >
        {carregando ? 'Tentando…' : 'Tentar novamente'}
      </button>
    </div>
  );
}
