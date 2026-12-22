import { useEffect, useRef, useState, type KeyboardEvent, type ReactNode } from 'react';
import type { RegioesProducao } from '../../../api/producao';
import {
  formatarCurto,
  formatarMoeda2,
  formatarPctPontos as pct,
} from '../../../utils/producaoFormat';
import { contexto } from './modelo';
import './apresentacao.css';

interface Props {
  dados: RegioesProducao;
  mapa: (codigo: string | null, escolher: (codigo: string) => void) => ReactNode;
}

function Tour({ dados, mapa, sair }: Props & { sair: () => void }) {
  const { kpis, regioes } = dados;
  const roteiro = regioes.filter((r) => r.realizado > 0).sort((a, b) => b.realizado - a.realizado);
  const [codigo, setCodigo] = useState<string | null>(null);
  const [rodando, setRodando] = useState(false);
  const [media] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)'));
  const [reduzir, setReduzir] = useState(media.matches);
  const indice = roteiro.findIndex((r) => r.codigo === codigo);
  const foco = regioes.find((r) => r.codigo === codigo);
  const proxima = roteiro[indice + 1]?.codigo ?? null;
  const anterior = roteiro[indice < 0 ? roteiro.length - 1 : indice - 1]?.codigo ?? null;
  const automatico = !reduzir && roteiro.length > 0;

  useEffect(() => {
    function movimento() {
      setReduzir(media.matches);
      if (media.matches) setRodando(false);
    }
    function visibilidade() {
      if (document.hidden) setRodando(false);
    }
    media.addEventListener('change', movimento);
    document.addEventListener('visibilitychange', visibilidade);
    return () => {
      media.removeEventListener('change', movimento);
      document.removeEventListener('visibilitychange', visibilidade);
    };
  }, [media]);

  useEffect(() => {
    if (!rodando || !automatico) return;
    const timer = window.setTimeout(() => {
      setCodigo(proxima);
      if (!proxima) setRodando(false);
    }, 8000);
    return () => window.clearTimeout(timer);
  }, [rodando, automatico, proxima]);

  function escolher(destino: string | null) {
    setRodando(false);
    setCodigo(destino);
  }

  function alternar() {
    if (automatico) setRodando(!rodando);
  }

  function teclado(e: KeyboardEvent) {
    if (e.altKey || e.ctrlKey || e.metaKey) return;
    switch (e.key) {
      case 'Tab': {
        const botoes = e.currentTarget.querySelectorAll<HTMLButtonElement>('button:enabled');
        const primeiro = botoes[0];
        const ultimo = botoes[botoes.length - 1];
        if (e.shiftKey && e.target === primeiro) ultimo?.focus();
        else if (!e.shiftKey && e.target === ultimo) primeiro?.focus();
        else return;
        break;
      }
      case 'ArrowLeft':
        escolher(anterior);
        break;
      case 'ArrowRight':
        escolher(proxima);
        break;
      case ' ':
        if (
          e.target instanceof Element &&
          e.target.closest('button, a[href], input, select, textarea, [contenteditable], [role="button"]')
        ) {
          return;
        }
        if (!e.repeat) alternar();
        break;
      default:
        return;
    }
    e.preventDefault();
    e.stopPropagation();
  }

  const cobertura = kpis.cobertura_cresc;
  return (
    <div className="tour" onKeyDownCapture={teclado}>
      <div className="tour-topo">
        <div>
          <h2 id="titulo-tour">Produção Bradesco · ES</h2>
          {contexto(dados)}
        </div>
        <button autoFocus type="button" onClick={sair}>
          Sair
        </button>
      </div>
      <div className="tour-kpis">
        <div>
          Realizado total<strong>{formatarMoeda2(kpis.total?.valor)}</strong>
        </div>
        <div>
          Variação mensal<strong>{pct(kpis.variacao_mes_anterior, 1, true)}</strong>
        </div>
        <div>
          Corretores ativos<strong>{kpis.corretores_ativos}</strong>
        </div>
        <div>
          Crescimento{' '}
          {cobertura && (
            <span>
              ({cobertura.com_base} de {cobertura.total})
            </span>
          )}
          <strong>{pct(kpis.cresc_total, 1, true)}</strong>
        </div>
      </div>
      <div className="tour-corpo">
        <div className="tour-mapa" onClickCapture={() => setRodando(false)}>
          {mapa(codigo, escolher)}
        </div>
        <aside className="tour-painel">
          <section className="tour-foco">
            <h3 aria-live="polite">{foco?.nome ?? 'Espírito Santo'}</h3>
            {foco ? (
              <>
                <strong>{formatarMoeda2(foco.realizado)}</strong>
                <div>
                  {pct(foco.pct_real_obj)} do objetivo{' '}
                  {foco.pct_real_obj !== null && foco.objetivo_cobertura < 1 && '(parcial)'}
                </div>
                <div>
                  Crescimento {pct(foco.cresc, 1, true)} ({foco.cobertura_cresc.com_base} de{' '}
                  {foco.cobertura_cresc.total} corretores)
                </div>
                <h4>Principais corretores</h4>
                {foco.top.slice(0, 3).map((c, i) => (
                  <div key={c.id ?? i} className="tour-linha">
                    <span title={c.nome}>{c.nome}</span>
                    <b>{formatarCurto(c.realizado)}</b>
                  </div>
                ))}
                {!foco.top.length && 'Sem corretores'}
              </>
            ) : (
              <>
                <div>Região líder</div>
                <strong>{kpis.regiao_lider ?? '—'}</strong>
                <div>Selecione uma região para ver os principais corretores.</div>
              </>
            )}
          </section>
          <section className="tour-ranking">
            <h4>{dados.divisao === 'micro' ? 'Microrregiões' : 'Regiões intermediárias'}</h4>
            {regioes.map((r, i) => (
              <button
                type="button"
                key={r.codigo}
                className="tour-linha"
                aria-pressed={r.codigo === codigo}
                onClick={() => escolher(r.codigo)}
              >
                <b>{i + 1}</b>
                <span>{r.nome}</span>
                <b>{formatarCurto(r.realizado)}</b>
              </button>
            ))}
          </section>
        </aside>
      </div>
      <div className="tour-comandos">
        <button type="button" onClick={() => escolher(null)}>
          Estado
        </button>
        <button type="button" onClick={() => escolher(anterior)} disabled={!roteiro.length}>
          Anterior
        </button>
        <button type="button" className="tour-play" disabled={!automatico} onClick={alternar}>
          {rodando ? 'Pausar' : 'Iniciar'}
        </button>
        <button type="button" onClick={() => escolher(proxima)} disabled={!roteiro.length}>
          Próxima
        </button>
        <span>
          {reduzir
            ? 'Movimento reduzido · navegação manual'
            : '← → Regiões · Espaço para iniciar ou pausar'}
        </span>
      </div>
    </div>
  );
}

export function Apresentacao(props: Props) {
  const botao = useRef<HTMLButtonElement>(null);
  const dialogo = useRef<HTMLDialogElement>(null);
  const janela = useRef<HTMLDivElement>(null);
  const [aberto, setAberto] = useState(false);

  async function sair() {
    // O restante da página fica inerte até a saída efetiva da tela cheia.
    if (janela.current && document.fullscreenElement === janela.current) {
      await document.exitFullscreen().catch(() => {});
    }
    dialogo.current?.close();
    setAberto(false);
    botao.current?.focus();
  }

  useEffect(() => {
    if (!aberto) return;
    function mudou() {
      if (!document.fullscreenElement && dialogo.current?.open) void sair();
    }
    document.addEventListener('fullscreenchange', mudou);
    return () => document.removeEventListener('fullscreenchange', mudou);
  }, [aberto]);

  function abrir() {
    dialogo.current!.showModal();
    setAberto(true);
    // O diálogo modal continua ocupando a janela se o navegador recusar a tela cheia.
    void janela.current!.requestFullscreen?.().catch(() => {});
  }

  return (
    <>
      <button ref={botao} type="button" className="btn btn-primary btn-sm" onClick={abrir}>
        Apresentar
      </button>
      <dialog
        ref={dialogo}
        className="tour-dialogo"
        aria-labelledby="titulo-tour"
        onCancel={(e) => {
          e.preventDefault();
          sair();
        }}
        onKeyDown={(e) => {
          if (e.key === 'Escape') {
            e.preventDefault();
            sair();
          }
        }}
      >
        <div ref={janela} className="tour-janela">
          {aberto && <Tour {...props} sair={sair} />}
        </div>
      </dialog>
    </>
  );
}
