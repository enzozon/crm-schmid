import { useEffect, useId, useState, type ReactNode } from 'react';
import { ApiError } from '../../api/client';
import '../../components/cadastros/cadastros.css';
import { ModalDialog } from '../../components/ModalDialog';
import { formatarDataHora } from '../../utils/documentos';
import {
  lerDetalheErro,
  listarErros,
  listarSeletoresPropostos,
  ROBOS,
  type DetalheErro,
  type ErroRobo,
  type NomeRobo,
  type SeletorProposto,
  type TipoErro,
} from './api';
import { Icone } from './Chips';
import { abortado, contar, NOME } from './robosUtils';

const TIPO: Record<TipoErro, string> = { tecnico: 'Falha técnica', dado: 'Dado do pedido', bloqueio: 'Bloqueio' };

/** Bloco fechado por padrão; o conteúdo só é montado (e buscado) quando aberto. */
function Recolhido({ titulo, resumo, children }: { titulo: string; resumo: string; children: ReactNode }) {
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
  captcha: 'Captcha',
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
      .catch(() => undefined); // lista opcional: sem ela a tela segue igual
    return () => controller.abort();
  }, []);

  if (!itens.length) return null;
  return (
    <Recolhido titulo="Seletores propostos pela IA" resumo={contar(itens.length, 'sugestão', 'sugestões')}>
      <p className="robo-sub">Sugestões para conferir. O robô nunca aplica sozinho.</p>
      <ul className="robo-seletores">
        {itens.map((item) => (
          <li key={item.execucao_id}>
            <span className="mono">{item.seletor_sugerido}</span> · {percentual(item.confianca)} de confiança
            {item.passo ? ` · passo ${item.passo}` : ''} · {formatarDataHora(item.em)}
            <br />
            <span className="robo-sub">{item.explicacao_pt}</span>
          </li>
        ))}
      </ul>
    </Recolhido>
  );
}

function DetalheDialog({ erro, onClose }: { erro: ErroRobo; onClose: () => void }) {
  const [detalhe, setDetalhe] = useState<DetalheErro | null>(null);
  const [falhou, setFalhou] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    lerDetalheErro(erro, controller.signal)
      .then(setDetalhe)
      .catch((e: unknown) => {
        if (!abortado(e)) setFalhou(true);
      });
    return () => controller.abort();
  }, [erro]);

  return (
    <ModalDialog open title={erro.titulo} description={`${NOME[erro.robo]} · ${formatarDataHora(erro.em)}`} onClose={onClose}>
      {falhou ? (
        <div className="alert alert-error" role="alert">
          Não foi possível carregar o detalhe.
        </div>
      ) : null}
      {!detalhe && !falhou ? (
        <p className="robo-sub" role="status">
          Carregando…
        </p>
      ) : null}
      {detalhe ? (
        <>
          <section className="robo-detalhe-bloco">
            <h3>O que aconteceu</h3>
            <p>{detalhe.o_que_aconteceu}</p>
          </section>
          <section className="robo-detalhe-bloco">
            <h3>Como corrigir</h3>
            <p>{detalhe.como_corrigir}</p>
          </section>
          <p className="robo-sub">
            Código: <span className="mono">{detalhe.codigo}</span>
            {detalhe.tentativas !== null ? ` · ${detalhe.tentativas} tentativas` : ''}
            {detalhe.par_id ? (
              <>
                {' '}
                · Pedido na seguradora: <span className="mono">{detalhe.par_id}</span>
              </>
            ) : null}
          </p>
          {detalhe.seletores_falhos?.length ? (
            <p className="robo-sub">
              Campos que o robô não achou: <span className="mono">{detalhe.seletores_falhos.join(', ')}</span>
            </p>
          ) : null}
          {detalhe.diagnostico ? (
            <section className="robo-detalhe-bloco">
              <h3>O que a IA viu</h3>
              <p>
                <strong>{CAUSA[detalhe.diagnostico.causa] ?? detalhe.diagnostico.causa}</strong>
                {detalhe.passo ? ` · parou no passo ${detalhe.passo}` : ''} ·{' '}
                {percentual(detalhe.diagnostico.confianca)} de confiança
              </p>
              <p>{detalhe.diagnostico.explicacao_pt}</p>
              {detalhe.diagnostico.seletor_sugerido ? (
                <p className="robo-sub">
                  Correção sugerida (não aplicada): <span className="mono">{detalhe.diagnostico.seletor_sugerido}</span>
                </p>
              ) : null}
            </section>
          ) : null}
        </>
      ) : null}
    </ModalDialog>
  );
}

function ListaErros({ onUnauthorized }: { onUnauthorized: () => void }) {
  const [robo, setRobo] = useState<NomeRobo | ''>('');
  const [tipo, setTipo] = useState<TipoErro | ''>('');
  const [dias, setDias] = useState<7 | 30>(7);
  const [itens, setItens] = useState<ErroRobo[]>([]);
  const [proximo, setProximo] = useState<string | null>(null);
  const [resolvida, setResolvida] = useState<string | null>(null);
  const [erroErros, setErroErros] = useState(false);
  const [tentar, setTentar] = useState(0);
  const chaveErros = `${robo}|${tipo}|${dias}|${tentar}`;
  const carregandoErros = resolvida !== chaveErros;
  const [aberto, setAberto] = useState<ErroRobo | null>(null);

  const roboId = useId();
  const tipoId = useId();
  const diasId = useId();

  useEffect(() => {
    const controller = new AbortController();
    listarErros({ robo: robo || undefined, tipo: tipo || undefined, dias }, controller.signal)
      .then((pagina) => {
        setItens(pagina.itens);
        setProximo(pagina.proximo);
        setErroErros(false);
        setResolvida(chaveErros);
      })
      .catch((error: unknown) => {
        if (abortado(error)) return;
        if (error instanceof ApiError && error.status === 401) return onUnauthorized();
        setErroErros(true);
        setResolvida(chaveErros);
      });
    return () => controller.abort();
  }, [robo, tipo, dias, tentar, chaveErros, onUnauthorized]);

  async function maisErros() {
    if (!proximo) return;
    try {
      const pagina = await listarErros({ robo: robo || undefined, tipo: tipo || undefined, dias, cursor: proximo });
      setItens((atual) => [...atual, ...pagina.itens]);
      setProximo(pagina.proximo);
    } catch {
      setErroErros(true);
    }
  }

  return (
    <>
      <section className="cad-filtros" aria-label="Filtros de erros">
        <div className="cad-filtro">
          <label htmlFor={roboId} className="cad-filtro-label">
            Robô
          </label>
          <select id={roboId} className="select filter-select" value={robo} onChange={(e) => setRobo(e.target.value as NomeRobo | '')}>
            <option value="">Todos</option>
            {(ROBOS).map((r) => (
              <option key={r} value={r}>
                {NOME[r]}
              </option>
            ))}
          </select>
        </div>
        <div className="cad-filtro">
          <label htmlFor={tipoId} className="cad-filtro-label">
            Tipo
          </label>
          <select id={tipoId} className="select filter-select" value={tipo} onChange={(e) => setTipo(e.target.value as TipoErro | '')}>
            <option value="">Todos</option>
            {(Object.keys(TIPO) as TipoErro[]).map((t) => (
              <option key={t} value={t}>
                {TIPO[t]}
              </option>
            ))}
          </select>
        </div>
        <div className="cad-filtro">
          <label htmlFor={diasId} className="cad-filtro-label">
            Período
          </label>
          <select id={diasId} className="select filter-select" value={dias} onChange={(e) => setDias(Number(e.target.value) as 7 | 30)}>
            <option value={7}>Últimos 7 dias</option>
            <option value={30}>Últimos 30 dias</option>
          </select>
        </div>
      </section>

      {erroErros ? (
        <div className="alert alert-error" role="alert">
          Não foi possível carregar os erros.{' '}
          <button type="button" className="btn btn-secondary" onClick={() => setTentar((n) => n + 1)}>
            Tentar de novo
          </button>
        </div>
      ) : carregandoErros ? (
        <div className="skeleton-stack" role="status" aria-label="Carregando erros">
          <div className="skeleton-block" style={{ height: 40 }} />
          <div className="skeleton-block" style={{ height: 40 }} />
        </div>
      ) : itens.length === 0 ? (
        <p className="robo-sub" role="status">
          Nenhum erro nos últimos {dias} dias.
        </p>
      ) : (
        <div className="table-scroll">
          <table className="data-table robo-tabela-erros">
            <caption className="sr-only">Erros recentes dos robôs</caption>
            <thead>
              <tr>
                <th scope="col">Quando</th>
                <th scope="col">Robô</th>
                <th scope="col">Tipo</th>
                <th scope="col">Erro</th>
              </tr>
            </thead>
            <tbody>
              {itens.map((e) => (
                <tr key={`${e.origem}-${e.id}`}>
                  <td>{formatarDataHora(e.em)}</td>
                  <td>{NOME[e.robo]}</td>
                  <td>{TIPO[e.tipo]}</td>
                  <td>
                    <button type="button" className="btn btn-link" onClick={() => setAberto(e)}>
                      {e.titulo} <span className="mono">({e.codigo})</span>
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          {proximo ? (
            <div className="pagination-bar">
              <button type="button" className="btn btn-secondary" onClick={() => void maisErros()}>
                Carregar mais
              </button>
            </div>
          ) : null}
        </div>
      )}

      {aberto ? <DetalheDialog erro={aberto} onClose={() => setAberto(null)} /> : null}
    </>
  );
}

export function ErrosRecentes({ onUnauthorized }: { onUnauthorized: () => void }) {
  return (
    <Recolhido titulo="Erros recentes" resumo="Abra para ver e filtrar">
      <ListaErros onUnauthorized={onUnauthorized} />
    </Recolhido>
  );
}
