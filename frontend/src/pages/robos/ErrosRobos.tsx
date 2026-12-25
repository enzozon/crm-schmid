import { useEffect, useRef, useState, type ReactNode } from 'react';
import { ApiError } from '../../api/client';
import { ElementoProvavel } from '../../components/ElementoProvavel';
import { ModalDialog } from '../../components/ModalDialog';
import { Link } from '../../router';
import { formatarDataHora } from '../../utils/documentos';
import {
  lerDetalheErro,
  listarErros,
  listarSeletoresPropostos,
  SEGURADORAS,
  type Catalogo,
  type DetalheErro,
  type ErroRobo,
  type NomeRobo,
  type SeletorProposto,
} from './api';
import { AvisoSemAtualizacao, Icone, SeloEstado } from './Chips';
import {
  abortado,
  contar,
  NOME,
  orientacaoDoCodigo,
  quando,
  useFocoDialogo,
} from './robosUtils';

const chaveFalha = (f: ErroRobo) => `${f.origem}-${f.id}`;

/** `primeiras`, seguidas das de `outras` que ainda não apareceram. */
function juntarFalhas(primeiras: ErroRobo[], outras: ErroRobo[]): ErroRobo[] {
  const vistas = new Set(primeiras.map(chaveFalha));
  return [...primeiras, ...outras.filter((f) => !vistas.has(chaveFalha(f)))];
}

type FiltroFalhas = 'todas' | 'abertas' | 'resolvidas';

/** Bloco fechado por padrão; o conteúdo só é montado quando aberto. */
function Recolhido({
  titulo,
  resumo,
  children,
}: {
  titulo: string;
  resumo: string;
  children: ReactNode;
}) {
  const [aberto, setAberto] = useState(false);
  return (
    <details className="robo-bloco robo-recolhido" onToggle={(e) => setAberto(e.currentTarget.open)}>
      <summary>
        <h2 className="robo-titulo">{titulo}</h2>
        <span className="robo-sub">{resumo}</span>
        <Icone forma="seta" tamanho={18} />
      </summary>
      {aberto ? <div className="robo-recolhido-corpo">{children}</div> : null}
    </details>
  );
}

const CAUSA: Record<string, string> = {
  layout_mudou: 'O site mudou de layout',
  lentidao: 'Site lento',
  login: 'Problema de login',
  captcha: 'Confirmação visual pedida pelo portal',
  site_fora: 'Site fora do ar',
  dado_invalido: 'Dado inválido',
  outro: 'Outra causa',
};

function percentual(valor: number) {
  return `${Math.round(valor * 100)}%`;
}

export function SeletoresPropostos() {
  const [itens, setItens] = useState<SeletorProposto[]>([]);

  useEffect(() => {
    const controller = new AbortController();
    listarSeletoresPropostos(controller.signal)
      .then(setItens)
      .catch(() => undefined);
    return () => controller.abort();
  }, []);

  if (!itens.length) return null;
  return (
    <Recolhido
      titulo="Seletores propostos pela IA"
      resumo={contar(itens.length, 'sugestão', 'sugestões')}
    >
      <p className="robo-sub">Sugestões para conferir. O robô nunca aplica sozinho.</p>
      <ul className="robo-seletores">
        {itens.map((item) => (
          <li key={item.execucao_id}>
            <span className="mono">{item.seletor_sugerido}</span> · {percentual(item.confianca)} de
            confiança
            {item.passo ? ` · etapa ${item.passo}` : ''} · {formatarDataHora(item.em)}
            <br />
            <span className="robo-sub">{item.explicacao_pt}</span>
          </li>
        ))}
      </ul>
    </Recolhido>
  );
}

function DetalheDialog({
  erro,
  catalogo,
  onClose,
}: {
  erro: ErroRobo;
  catalogo: Catalogo;
  onClose: () => void;
}) {
  const [detalhe, setDetalhe] = useState<DetalheErro | null>(null);
  const [falhou, setFalhou] = useState(false);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  useFocoDialogo(wrapRef, onClose);

  useEffect(() => {
    const controller = new AbortController();
    lerDetalheErro(erro, controller.signal)
      .then(setDetalhe)
      .catch((e: unknown) => {
        if (!abortado(e)) setFalhou(true);
      });
    return () => controller.abort();
  }, [erro]);

  const guia = orientacaoDoCodigo(erro.codigo, erro.robo, catalogo, erro.titulo);

  return (
    <ModalDialog
      open
      title={guia.titulo}
      description={`${NOME[erro.robo]} · ${formatarDataHora(erro.em)}`}
      onClose={onClose}
      footer={
        <button type="button" className="btn btn-secondary" onClick={onClose}>
          Fechar
        </button>
      }
    >
      <div ref={wrapRef}>
        {falhou ? (
          <div className="alert alert-error" role="alert">
            Não foi possível carregar o diagnóstico detalhado.
          </div>
        ) : null}
        {!detalhe && !falhou ? (
          <p className="robo-sub" role="status">
            Carregando diagnóstico…
          </p>
        ) : null}
        {detalhe ? (
          <>
            <section className="robo-detalhe-bloco">
              <h3>O que aconteceu</h3>
              <p>{detalhe.o_que_aconteceu}</p>
            </section>
            <section className="robo-detalhe-bloco">
              <h3>O que fazer</h3>
              <p>{detalhe.como_corrigir}</p>
            </section>
            {detalhe.tentativas !== null ? (
              <p className="robo-sub">
                {contar(detalhe.tentativas, 'tentativa realizada', 'tentativas realizadas')}
              </p>
            ) : null}
            {detalhe.diagnostico ? (
              <section className="robo-detalhe-bloco">
                <h3>O que a IA viu</h3>
                <p>
                  <strong>{CAUSA[detalhe.diagnostico.causa] ?? 'Análise automática'}</strong>
                  {detalhe.passo ? ` · parou na etapa ${detalhe.passo}` : ''} ·{' '}
                  {percentual(detalhe.diagnostico.confianca)} de confiança
                </p>
                <p>{detalhe.diagnostico.explicacao_pt}</p>
                <ElementoProvavel elemento={detalhe.diagnostico.elemento_provavel} />
              </section>
            ) : null}
          </>
        ) : null}
      </div>
    </ModalDialog>
  );
}

export interface FalhasRobo30DiasProps {
  robo: NomeRobo;
  catalogo: Catalogo;
  recarga: number;
  onUnauthorized: () => void;
}

export function FalhasRobo30Dias({
  robo,
  catalogo,
  recarga,
  onUnauthorized,
}: FalhasRobo30DiasProps) {
  const [filtro, setFiltro] = useState<FiltroFalhas>('todas');
  const [tentativa, setTentativa] = useState(0);
  // A atualização periódica (`recarga`) não entra na chave: troca a primeira página sem voltar ao esqueleto.
  const chaveCarga = `${robo}|${tentativa}`;
  const [estadoCarga, setEstadoCarga] = useState<{
    chave: string;
    itens: ErroRobo[];
    proximo: string | null;
    erro: boolean;
    boaEm: number;
    /** A última atualização falhou; a lista é de `boaEm`. */
    desatualizada: boolean;
    /** Já há páginas além da primeira; a atualização não mexe no cursor. */
    maisPaginas: boolean;
  } | null>(null);
  const [carregandoMais, setCarregandoMais] = useState(false);
  const [erroMais, setErroMais] = useState(false);
  const [erroAberto, setErroAberto] = useState<ErroRobo | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    const inicio = Date.now();
    listarErros({ robo, dias: 30, todos: true }, controller.signal)
      .then((pagina) => {
        if (controller.signal.aborted) return;
        setEstadoCarga((atual) => {
          const mesma = atual?.chave === chaveCarga && !atual.erro ? atual : null;
          return {
            chave: chaveCarga,
            itens: mesma ? juntarFalhas(pagina.itens, mesma.itens) : pagina.itens,
            proximo: mesma?.maisPaginas ? mesma.proximo : pagina.proximo,
            erro: false,
            boaEm: inicio,
            desatualizada: false,
            maisPaginas: mesma?.maisPaginas ?? false,
          };
        });
      })
      .catch((error: unknown) => {
        if (abortado(error) || controller.signal.aborted) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        setEstadoCarga((atual) =>
          atual?.chave === chaveCarga && !atual.erro
            ? { ...atual, desatualizada: true }
            : {
                chave: chaveCarga,
                itens: [],
                proximo: null,
                erro: true,
                boaEm: inicio,
                desatualizada: false,
                maisPaginas: false,
              },
        );
      });
    return () => controller.abort();
  }, [robo, chaveCarga, recarga, onUnauthorized]);

  const carregando = estadoCarga?.chave !== chaveCarga;
  const falhou = !carregando && Boolean(estadoCarga?.erro);
  const itens = !carregando && estadoCarga ? estadoCarga.itens : [];
  const proximo = !carregando && estadoCarga ? estadoCarga.proximo : null;
  const mais = proximo ? '+' : '';

  const totalAbertas = itens.filter((i) => !i.resolvida).length;
  const totalResolvidas = itens.filter((i) => i.resolvida).length;
  const filtradas = itens.filter((i) => {
    if (filtro === 'abertas') return !i.resolvida;
    if (filtro === 'resolvidas') return i.resolvida;
    return true;
  });

  async function carregarMais() {
    if (!proximo || carregandoMais) return;
    setCarregandoMais(true);
    setErroMais(false);
    try {
      const pagina = await listarErros({ robo, dias: 30, todos: true, cursor: proximo });
      setEstadoCarga((atual) =>
        atual && atual.chave === chaveCarga
          ? {
              ...atual,
              itens: juntarFalhas(atual.itens, pagina.itens),
              proximo: pagina.proximo,
              maisPaginas: true,
            }
          : atual,
      );
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      setErroMais(true);
    } finally {
      setCarregandoMais(false);
    }
  }

  return (
    <section className="robo-secao" aria-labelledby="det-falhas">
      <div className="robo-secao-topo">
        <h2 id="det-falhas" className="robo-titulo-secao">
          Falhas de 30 dias
        </h2>
        {!carregando && !falhou ? (
          <div className="filter-bar" role="group" aria-label="Filtrar falhas por situação">
            <button
              type="button"
              className={`filter-btn${filtro === 'todas' ? ' active' : ''}`}
              aria-pressed={filtro === 'todas'}
              onClick={() => setFiltro('todas')}
            >
              Todas ({itens.length}{mais})
            </button>
            <button
              type="button"
              className={`filter-btn${filtro === 'abertas' ? ' active' : ''}`}
              aria-pressed={filtro === 'abertas'}
              onClick={() => setFiltro('abertas')}
            >
              Abertas ({totalAbertas}{mais})
            </button>
            <button
              type="button"
              className={`filter-btn${filtro === 'resolvidas' ? ' active' : ''}`}
              aria-pressed={filtro === 'resolvidas'}
              onClick={() => setFiltro('resolvidas')}
            >
              Resolvidas ({totalResolvidas}{mais})
            </button>
          </div>
        ) : null}
      </div>

      {carregando ? (
        <div className="skeleton-stack" role="status" aria-label="Carregando falhas de 30 dias">
          <div className="skeleton-block" style={{ height: 76 }} />
          <div className="skeleton-block" style={{ height: 76 }} />
        </div>
      ) : falhou ? (
        <div className="alert alert-error" role="alert">
          <span>Não foi possível carregar as falhas de 30 dias.</span>
          <button
            type="button"
            className="btn btn-secondary"
            onClick={() => setTentativa((n) => n + 1)}
          >
            Tentar de novo
          </button>
        </div>
      ) : (
        <div className="fails-list">
          {estadoCarga?.desatualizada ? <AvisoSemAtualizacao boaEm={estadoCarga.boaEm} /> : null}
          {itens.length === 0 ? (
            <p className="robo-bloco robo-vazio">Nenhuma falha registrada nos últimos 30 dias.</p>
          ) : filtradas.length === 0 ? (
            <p className="robo-bloco robo-vazio">
              {proximo ? 'Nenhuma falha neste filtro nas páginas já carregadas.' : 'Nenhuma falha neste filtro.'}
            </p>
          ) : null}
          {filtradas.map((falha) => {
            const guia = orientacaoDoCodigo(falha.codigo, falha.robo, catalogo, falha.titulo);
            const partesPedido = [
              falha.seguradora ? NOME[falha.seguradora] : null,
              falha.corretora,
              falha.protocolo,
            ].filter(Boolean);
            const rotuloPedido = partesPedido.join(' · ');

            return (
              <article key={`${falha.origem}-${falha.id}`} className="fail-item">
                <div className="fail-item-top">
                  <div className="fail-meta">
                    <strong>{quando(falha.em)}</strong>
                    {falha.pedido_id ? (
                      <Link
                        to={`/cadastros/pedidos/${falha.pedido_id}`}
                        className="order-proto"
                      >
                        {rotuloPedido || 'Abrir pedido'}
                      </Link>
                    ) : rotuloPedido ? (
                      <span className="order-proto">{rotuloPedido}</span>
                    ) : null}
                  </div>
                  <div className="fail-meta">
                    <SeloEstado
                      tom={falha.resolvida ? 'success' : 'error'}
                      forma={falha.resolvida ? 'ok' : 'erro'}
                    >
                      {falha.resolvida ? 'Resolvida' : 'Aberta'}
                    </SeloEstado>
                    <button
                      type="button"
                      className="btn btn-ghost"
                      onClick={() => setErroAberto(falha)}
                    >
                      Diagnóstico
                    </button>
                  </div>
                </div>

                <div className="fail-grid">
                  <div className="fail-cell">
                    <strong>Por quê:</strong> {guia.porque}
                  </div>
                  <div className="fail-cell">
                    <strong>O que fazer:</strong>{' '}
                    {falha.resolvida
                      ? SEGURADORAS.includes(falha.robo)
                        ? 'Nada agora. O pedido já avançou depois.'
                        : 'A rotina rodou bem depois.'
                      : guia.oQueFazer}
                  </div>
                </div>
              </article>
            );
          })}

          {proximo ? (
            <div>
              {erroMais ? (
                <div className="alert alert-error" role="alert">
                  Não foi possível carregar mais falhas. Tente de novo.
                </div>
              ) : null}
              <button
                type="button"
                className="btn btn-secondary"
                disabled={carregandoMais}
                onClick={() => void carregarMais()}
              >
                {carregandoMais ? 'Carregando…' : 'Carregar mais falhas'}
              </button>
            </div>
          ) : null}
        </div>
      )}

      {erroAberto ? (
        <DetalheDialog
          erro={erroAberto}
          catalogo={catalogo}
          onClose={() => setErroAberto(null)}
        />
      ) : null}
    </section>
  );
}
