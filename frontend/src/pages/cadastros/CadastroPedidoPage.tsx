import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError } from '../../api/client';
import { useAuth } from '../../auth/AuthContext';
import { AppShell } from '../../components/AppShell';
import { IconAlert, IconArrowLeft, IconCopy, IconLink, IconShield, IconWarning } from '../../components/Icons';
import { ModalDialog } from '../../components/ModalDialog';
import { SeguradoraLogoBox } from '../../components/baseCorretores/SeguradoraHeader';
import '../../components/cadastros/cadastros.css';
import {
  AvisoDialog,
  DescartarMarcaDialog,
  BancariosCard,
  MudarStatusDialog,
} from '../../components/cadastros/dialogos';
import { DivergenciasCard } from '../../components/cadastros/DivergenciasCard';
import { EditarPedidoDialog } from '../../components/cadastros/EditarPedidoDialog';
import {
  LeituraDocumentoDialog,
  TIPOS_PDF_LEGIVEIS,
} from '../../components/cadastros/LeituraDocumentoDialog';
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
import { useLinksPedido } from '../robos/useLinksPedido';
import {
  AnexarDocumentoDialog,
  rotuloTipoDocumento,
  formatarTamanhoDocumento,
} from './AnexarDocumentoDialog';
import { BotaoPottencial } from './BotaoPottencial';
import { ConferenciaIA } from './ConferenciaIA';
import type { Correcao } from './FaltasRobo';
import { MetlifeFluxo } from './MetlifeFluxo';
import { RoboExcelsior, useRobosPedido, type SeguradoraRobo } from './RoboExcelsior';

const ROBOS: ReadonlySet<string> = new Set(['excelsior', 'mapfre', 'suhai', 'bradesco', 'zurich', 'youse']);
const SEM_SOCIOS: SocioResumo[] = [];
const ENCERRADOS: ReadonlySet<string> = new Set(['enviado', 'envio_indeterminado', 'concluido', 'recusado', 'cancelado']);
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
  removerDocumentoPedido,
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

const ORIGEM_PEDIDO: Record<Pedido['origem'], string> = {
  portal: 'Portal',
  importado: 'Importação',
  equipe: 'Equipe',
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

type AnexarPreset = { tipo?: string; socioId?: string };

type Dialogo =
  | { tipo: 'status' | 'aviso' | 'descartar-marca'; parId: string }
  | { tipo: 'editar' | 'perguntas' | 'socios'; campo?: string }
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
  const [anexarPreset, setAnexarPreset] = useState<AnexarPreset | null>(null);

  useDocumentTitle(pedido ? `Pedido ${pedido.protocolo}` : 'Pedido de cadastro');

  const handleUnauthorized = useCallback(() => {
    clearSession();
    navigate('/entrar', { replace: true });
  }, [clearSession, navigate]);

  const linksPedido = useLinksPedido(handleUnauthorized);

  const recarregar = useCallback(() => {
    setEstado('carregando');
    setReloadKey((k) => k + 1);
  }, []);

  const temRobos = Boolean(
    podeEditar &&
      pedido?.pares.some(
        (p) =>
          ROBOS.has(p.seguradora) && !p.enviado_por_fora_em && p.trava !== 'enviado_por_fora',
      ),
  );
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

  const corrigir = useCallback(
    (correcao: Correcao) => {
      if (correcao.tipo !== 'aceite' && correcao.tipo !== 'documento') {
        setDialogo(correcao);
        return;
      }
      if (correcao.tipo === 'documento' && correcao.doc) {
        const socios = pedido?.socios ?? [];
        const socio =
          correcao.socio === 'responsavel'
            ? socios.find((s) => s.responsavel)
            : correcao.socio
              ? socios[correcao.socio - 1]
              : undefined;
        // o robô aceita o RG no lugar do CPF e vice-versa
        const troca: Record<string, string> = { socio_rg: 'socio_cpf', socio_cpf: 'socio_rg' };
        const anexo = [correcao.doc, troca[correcao.doc]]
          .map((tipo) =>
            pedido?.documentos?.find(
              (d) => d.tipo === tipo && (!socio || d.socio_id === socio.id),
            ),
          )
          .find(Boolean);
        if (!correcao.ausente && anexo) {
          document.getElementById(`doc-${anexo.id}`)?.focus();
          return;
        }
        setAnexarPreset({ tipo: correcao.doc, socioId: socio?.id });
        return;
      }
      const titulo = document.getElementById(
        correcao.tipo === 'aceite' ? 'sec-aceite' : 'sec-documentos',
      );
      titulo?.setAttribute('tabindex', '-1');
      titulo?.focus();
      titulo?.scrollIntoView?.({ block: 'start' });
    },
    [pedido],
  );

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
    dialogo && 'parId' in dialogo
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
              <span>{ORIGEM_PEDIDO[pedido.origem]}</span>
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
              origem={pedido.origem}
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
              onDescartarMarca={() => setDialogo({ tipo: 'descartar-marca', parId: par.id })}
              onRecarregar={recarregar}
              onCorrigir={corrigir}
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
                {pedido.origem === 'equipe' ? (
                  <BlocoLinkEquipe
                    pedido={pedido}
                    linkGerado={linksPedido.links[pedido.id]}
                    erro={linksPedido.erros[pedido.id] ?? null}
                    gerando={linksPedido.gerandoId === pedido.id}
                    onGerar={() => void linksPedido.gerar(pedido.id)}
                    onCopiar={() => void linksPedido.copiar(pedido.id)}
                  />
                ) : null}
              </section>
              <DivergenciasCard
                pedidoId={pedido.id}
                reloadKey={reloadKey}
                onRecarregar={recarregar}
                onUnauthorized={handleUnauthorized}
              />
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
              <BancariosCard
                key={`${pedido.id}:${reloadKey}`}
                pedidoId={pedido.id}
                onUnauthorized={handleUnauthorized}
              />
              <DocumentosPedido
                key={pedido.id}
                pedido={pedido}
                podeEditar={podeEditar}
                documentos={pedido.documentos ?? []}
                socios={pedido.socios ?? SEM_SOCIOS}
                anexarPreset={anexarPreset}
                setAnexarPreset={setAnexarPreset}
                onAbrirSocios={() => setDialogo({ tipo: 'socios' })}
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
      {parAberto && dialogo?.tipo === 'descartar-marca' ? (
        <DescartarMarcaDialog
          par={parAberto}
          seguradoraNome={obterMarcaSeguradora(parAberto.seguradora).nome}
          onClose={() => setDialogo(null)}
          onRecarregar={recarregarTudo}
          onUnauthorized={handleUnauthorized}
        />
      ) : null}
      {podeEditar && dialogo?.tipo === 'editar' ? (
        <EditarPedidoDialog
          pedido={pedido}
          focar={dialogo.campo}
          onClose={() => setDialogo(null)}
          onRecarregar={recarregarTudo}
          onUnauthorized={handleUnauthorized}
        />
      ) : null}
      {dialogo?.tipo === 'perguntas' ? (
        <PerguntasDialog
          focar={dialogo.campo}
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
    </AppShell>
  );
}

function BlocoLinkEquipe({
  pedido,
  linkGerado,
  erro,
  gerando,
  onGerar,
  onCopiar,
}: {
  pedido: Pedido;
  linkGerado?: { link: string; expira_em: string; copiado: boolean };
  erro: string | null;
  gerando: boolean;
  onGerar: () => void;
  onCopiar: () => void;
}) {
  const temAguardandoAceite = pedido.pares.some((p) => p.trava === 'sem_aceite');
  const temAberto = pedido.pares.some(
    (p) => !['concluido', 'recusado', 'cancelado'].includes(p.status),
  );
  if (!temAberto) return null;

  return (
    <div className="cad-link-equipe">
      <div className="cad-link-topo">
        <div>
          <p className="field-label">Link para aceite da corretora</p>
          <p className="cad-sub">
            {temAguardandoAceite
              ? 'Há seguradoras aguardando o aceite da corretora pelo link.'
              : 'Gere um link se precisar que a corretora responda perguntas ou assine novas seguradoras.'}
          </p>
        </div>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={gerando}
          aria-busy={gerando}
          onClick={onGerar}
        >
          {IconLink}
          <span>{gerando ? 'Gerando link…' : linkGerado ? 'Gerar novo link' : 'Gerar link para aceite'}</span>
        </button>
      </div>

      {erro ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>{erro}</span>
        </div>
      ) : null}

      {linkGerado ? (
        <div className="cad-link-gerado" role="status">
          <p className="cad-sub">
            Copie e envie para a corretora. Válido até {formatarDataHora(linkGerado.expira_em)}.
          </p>
          <div className="cad-link-linha">
            <input
              type="text"
              readOnly
              className="input mono"
              aria-label="Link para aceite da corretora"
              value={linkGerado.link}
              onFocus={(e) => e.currentTarget.select()}
            />
            <button type="button" className="btn btn-secondary btn-sm" onClick={onCopiar}>
              {IconCopy}
              <span>{linkGerado.copiado ? 'Copiado' : 'Copiar link'}</span>
            </button>
          </div>
        </div>
      ) : null}
    </div>
  );
}

function DocumentosPedido({
  pedido,
  podeEditar,
  documentos,
  socios,
  anexarPreset,
  setAnexarPreset,
  onAbrirSocios,
  onRecarregar,
  onUnauthorized,
}: {
  pedido: Pedido;
  podeEditar: boolean;
  documentos: Documento[];
  socios: SocioResumo[];
  anexarPreset: AnexarPreset | null;
  setAnexarPreset: (preset: AnexarPreset | null) => void;
  onAbrirSocios: () => void;
  onRecarregar: () => void;
  onUnauthorized: () => void;
}) {
  const nomeSocio = new Map(socios.map((s) => [s.id, s.nome]));
  const [baixandoId, setBaixandoId] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [lendoDoc, setLendoDoc] = useState<Documento | null>(null);
  const [removendoDoc, setRemovendoDoc] = useState<Documento | null>(null);
  const [removendo, setRemovendo] = useState(false);
  const [erroRemocao, setErroRemocao] = useState<string | null>(null);
  const [anuncio, setAnuncio] = useState('');
  const anexarBtnRef = useRef<HTMLButtonElement | null>(null);
  const estavaAnexandoRef = useRef(false);
  const anexando = anexarPreset !== null;
  const podeRemover = podeEditar && pedido.origem === 'equipe';
  const temDocumentoSocios =
    podeEditar &&
    pedido.origem === 'importado' &&
    documentos.some((d) => d.tipo === 'documento_socios');

  function nomeDocumento(doc: Documento): string {
    return `${rotuloTipoDocumento(doc.tipo)}${doc.socio_id ? ` de ${nomeSocio.get(doc.socio_id) ?? 'sócio'}` : ''}`;
  }

  async function confirmarRemocao() {
    if (!removendoDoc || removendo) return;
    setRemovendo(true);
    setErroRemocao(null);
    try {
      await removerDocumentoPedido(pedido.id, removendoDoc.id);
      setAnuncio(`Documento ${nomeDocumento(removendoDoc)} removido.`);
      setRemovendoDoc(null);
      onRecarregar();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      if (error instanceof ApiError && error.status === 404) {
        setErroRemocao('O documento já não está no pedido.');
        return;
      }
      if (error instanceof ApiError && error.status === 409) {
        if (error.detail === 'par_liberado') {
          setErroRemocao(
            'Este documento já valeu para uma seguradora liberada e não há outra cópia igual no pedido. Ele não pode ser removido.',
          );
          return;
        }
        if (error.detail === 'youse_aguarda_documentos') {
          setErroRemocao(
            'O cadastro da Youse parou por falta de documentos e vai continuar com a lista já aprovada. Conclua ou reconcilie a Youse antes de remover este documento.',
          );
          return;
        }
        if (error.detail === 'robo_em_execucao') {
          setErroRemocao('O robô está usando o pedido. Tente quando ele terminar.');
          return;
        }
      }
      setErroRemocao('Não foi possível remover o documento. Tente novamente.');
    } finally {
      setRemovendo(false);
    }
  }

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
                setAnexarPreset({});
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
      {temDocumentoSocios ? (
        <div className="alert alert-warn cad-aviso-socios" role="note">
          {IconWarning}
          <div className="cad-aviso-socios-corpo">
            <p>
              Este pedido importado trouxe o arquivo único dos sócios (documento_socios). Suhai e
              Bradesco exigem RG e CPF anexados individualmente e ligados a cada sócio.
            </p>
            {socios.length > 0 ? (
              <ul className="cad-atalhos-socios" aria-label="Atalhos para anexar RG e CPF por sócio">
                {socios.map((s) => {
                  const temRg = documentos.some(
                    (d) => d.tipo === 'socio_rg' && d.socio_id === s.id,
                  );
                  const temCpf = documentos.some(
                    (d) => d.tipo === 'socio_cpf' && d.socio_id === s.id,
                  );
                  return (
                    <li key={s.id} className="cad-atalho-socio">
                      <span className="cad-atalho-nome">{s.nome}</span>
                      <div className="cad-atalho-acoes">
                        {temRg ? (
                          <span className="badge badge-success">RG anexado</span>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={() => {
                              setAnuncio('');
                              setAnexarPreset({ tipo: 'socio_rg', socioId: s.id });
                            }}
                          >
                            Anexar RG — {s.nome}
                          </button>
                        )}
                        {temCpf ? (
                          <span className="badge badge-success">CPF anexado</span>
                        ) : (
                          <button
                            type="button"
                            className="btn btn-secondary btn-sm"
                            onClick={() => {
                              setAnuncio('');
                              setAnexarPreset({ tipo: 'socio_cpf', socioId: s.id });
                            }}
                          >
                            Anexar CPF — {s.nome}
                          </button>
                        )}
                      </div>
                    </li>
                  );
                })}
              </ul>
            ) : (
              <div>
                <button
                  type="button"
                  className="btn btn-secondary btn-sm"
                  onClick={onAbrirSocios}
                >
                  Cadastrar sócios para anexar RG e CPF
                </button>
              </div>
            )}
          </div>
        </div>
      ) : null}
      {documentos.length > 0 ? (
        <ul className="cad-docs" aria-label="Documentos enviados">
          {documentos.map((doc) => {
            const podeLer =
              podeEditar &&
              doc.situacao === 'ok' &&
              doc.mime === 'application/pdf' &&
              TIPOS_PDF_LEGIVEIS.has(doc.tipo);
            return (
              <li key={doc.id} id={`doc-${doc.id}`} tabIndex={-1}>
                <span>
                  {rotuloTipoDocumento(doc.tipo)}
                  {doc.socio_id ? ` de ${nomeSocio.get(doc.socio_id) ?? 'sócio'}` : ''}
                  <span className="cad-sub">
                    {' '}
                    · {formatarTamanhoDocumento(doc.tamanho)} · {formatarData(doc.criado_em)}
                  </span>
                </span>
                <div className="cad-doc-acoes">
                  <span className={SITUACAO_DOC[doc.situacao].cls}>
                    {SITUACAO_DOC[doc.situacao].label}
                  </span>
                  {podeLer ? (
                    <button
                      type="button"
                      className="btn btn-secondary btn-sm"
                      onClick={() => setLendoDoc(doc)}
                    >
                      Ler documento
                    </button>
                  ) : null}
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={doc.situacao !== 'ok' || baixandoId !== null}
                    onClick={() => void baixar(doc)}
                  >
                    {baixandoId === doc.id ? 'Baixando…' : 'Baixar'}
                  </button>
                  {podeRemover ? (
                    <button
                      type="button"
                      className="btn btn-danger-outline btn-sm"
                      onClick={() => {
                        setErroRemocao(null);
                        setRemovendoDoc(doc);
                      }}
                    >
                      Remover
                    </button>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="surface-card-desc">Nenhum documento enviado.</p>
      )}
      {anexarPreset ? (
        <AnexarDocumentoDialog
          pedidoId={pedido.id}
          socios={socios}
          tipoInicial={anexarPreset.tipo}
          socioInicialId={anexarPreset.socioId}
          onClose={() => setAnexarPreset(null)}
          onConcluido={(rotuloTipo) => {
            setAnexarPreset(null);
            setAnuncio(`Documento ${rotuloTipo} anexado.`);
            onRecarregar();
          }}
          onUnauthorized={onUnauthorized}
        />
      ) : null}
      {lendoDoc ? (
        <LeituraDocumentoDialog
          pedido={pedido}
          documento={lendoDoc}
          onClose={() => setLendoDoc(null)}
          onRecarregar={onRecarregar}
          onUnauthorized={onUnauthorized}
        />
      ) : null}
      {removendoDoc ? (
        <ModalDialog
          open
          title="Remover documento"
          description={`Remover “${nomeDocumento(removendoDoc)}” do pedido? Se este arquivo gerava divergência, ela sairá junto.`}
          onClose={removendo ? () => {} : () => setRemovendoDoc(null)}
          footer={
            <>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setRemovendoDoc(null)}
                disabled={removendo}
              >
                Cancelar
              </button>
              <button
                type="button"
                className="btn btn-danger"
                disabled={removendo}
                aria-busy={removendo}
                onClick={() => void confirmarRemocao()}
              >
                {removendo ? 'Removendo…' : 'Confirmar remoção'}
              </button>
            </>
          }
        >
          {erroRemocao ? (
            <div className="alert alert-error" role="alert">
              {IconAlert}
              <span>{erroRemocao}</span>
            </div>
          ) : (
            <p className="surface-card-desc">
              Esta ação remove o arquivo anexado deste pedido criado pela equipe.
            </p>
          )}
        </ModalDialog>
      ) : null}
    </section>
  );
}

function ParCard({
  par,
  origem,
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
  onDescartarMarca,
  onRecarregar,
  onCorrigir,
}: {
  par: ParDetalhado;
  origem: Pedido['origem'];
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
  onDescartarMarca: () => void;
  onRecarregar: () => void;
  onCorrigir: (correcao: Correcao) => void;
}) {
  const marca = obterMarcaSeguradora(par.seguradora);
  const tituloId = `par-${par.id}`;
  const enviadoPorFora = Boolean(par.enviado_por_fora_em || par.trava === 'enviado_por_fora');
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

      {par.trava === 'sem_aceite' ? (
        <div className="alert alert-warn" role="status">
          {IconWarning}
          <span>Aguardando aceite da corretora</span>
        </div>
      ) : par.trava === 'divergencia_bloqueia' ? (
        <div className="alert alert-error" role="status">
          {IconAlert}
          <span>Divergência bloqueia o preparo (confira CNPJ e situação na Receita).</span>
        </div>
      ) : null}

      {enviadoPorFora ? (
        <div className="alert alert-warn" role="note">
          {IconWarning}
          <span>
            Enviado por fora do CRM
            {par.enviado_por_fora_em ? ` em ${formatarData(par.enviado_por_fora_em)}` : ''}
            {par.protocolo_seguradora ? ` · protocolo ${par.protocolo_seguradora}` : ''} — não entra
            na fila do robô.
          </span>
        </div>
      ) : null}

      {podeEditar && par.marca_ja_cadastrado ? (
        <div className="alert alert-warn cad-marca" role="status">
          {IconWarning}
          <span>Marcado como já cadastrado nesta seguradora; o robô não dispara.</span>
          <button type="button" className="btn btn-secondary btn-sm" onClick={onDescartarMarca}>
            Descartar marca
          </button>
        </div>
      ) : null}

      <dl className="detail-grid">
        <Campo rotulo="Corretor avisado em">
          {par.corretor_avisado_em ? formatarDataHora(par.corretor_avisado_em) : 'Ainda não'}
        </Campo>
        <Campo rotulo="Protocolo na seguradora">
          <span className="mono">{texto(par.protocolo_seguradora)}</span>
        </Campo>
        {par.enviado_por_fora_em ? (
          <Campo rotulo="Enviado por fora em">{formatarData(par.enviado_por_fora_em)}</Campo>
        ) : null}
        {par.corretor_avisado_obs ? (
          <Campo rotulo="Observação do aviso">{par.corretor_avisado_obs}</Campo>
        ) : null}
      </dl>

      {par.seguradora === 'bradesco' && par.sondagem_resultado ? (
        <p className="cad-sub" role="status">
          Sondagem no Bradesco: <span className="badge badge-neutral">
            {par.sondagem_descartada ? 'marca descartada' : SONDAGEM[par.sondagem_resultado]}
          </span>
          {par.sondagem_em ? ` em ${formatarDataHora(par.sondagem_em)}` : ''}
        </p>
      ) : null}

      {podeEditar && par.seguradora === 'metlife' && !enviadoPorFora ? (
        <MetlifeFluxo
          key={`${par.id}:${revisao}`}
          parId={par.id}
          documentos={documentos}
          gestor={gestor}
          onUnauthorized={onUnauthorized}
        />
      ) : null}

      {par.seguradora === 'pottencial' && !enviadoPorFora && !ENCERRADOS.has(par.status) ? (
        <BotaoPottencial parId={par.id} onUnauthorized={onUnauthorized} />
      ) : null}

      {podeEditar && ROBOS.has(par.seguradora) && !enviadoPorFora ? (
        <RoboExcelsior
          seguradora={par.seguradora as SeguradoraRobo}
          parId={par.id}
          pedidoId={par.pedido_id}
          status={par.status}
          origem={origem}
          semMarcaAtiva={par.robo_sem_marca}
          resumoPar={resumoPar}
          canarioResumo={canarioResumo}
          carregandoResumo={carregandoResumo}
          erroResumo={erroResumo}
          onRecarregarResumo={onRecarregarResumo}
          onUnauthorized={onUnauthorized}
          onRecarregar={onRecarregar}
          revisao={revisao}
          onCorrigir={onCorrigir}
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
