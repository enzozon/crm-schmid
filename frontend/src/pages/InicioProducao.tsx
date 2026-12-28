/* Número do mês no Início (#120, proposta B). Só mostra o que a rota devolve a quem está olhando. */
import { MotionConfig } from 'motion/react';
import { useEffect, useState } from 'react';
import { ApiError, apiFetch } from '../api/client';
import type { components } from '../api/schema';
import { Numero } from '../components/comum/Numero';
import { BarraValor } from '../components/producao/conferencia/BarraValor';
import {
  centavos, mesesDaLista, nomeDoMes, reais, type Conferencia, type Seguradora,
} from '../components/producao/conferencia/textos';
import { Link } from '../router';
import { lerConfiguracao } from './metas/api';

type Schemas = components['schemas'];

const ler = <T,>(rota: string, signal: AbortSignal) =>
  apiFetch(rota, { signal }).then((r) => r.json() as Promise<T>);

/** undefined: lendo. null: a leitura falhou (ou não há acesso). */
function useLeitura<T>(ativo: boolean, carregar: (s: AbortSignal) => Promise<T>): T | null | undefined {
  const [lido, setLido] = useState<T | null>();
  useEffect(() => {
    if (!ativo) return;
    const c = new AbortController();
    carregar(c.signal).then(setLido).catch(() => { if (!c.signal.aborted) setLido(null); });
    return () => c.abort();
    // carregar é fixo por tela
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ativo]);
  return lido;
}

const diaMes = (iso: string) => iso.slice(0, 10).split('-').reverse().slice(0, 2).join('/');

const SITUACAO: Record<string, string> = {
  bate: 'Bate',
  nao_bate: 'Não bate',
  falta_conferir: 'Falta conferir',
  fora: 'Fora da conta',
};
const TOM: Record<string, string> = {
  bate: 'ok',
  nao_bate: 'ruim',
  falta_conferir: 'espera',
  fora: 'fora',
};

function Quadro({ children }: { children: React.ReactNode }) {
  return <section className="inicio-numero" aria-label="Produção do mês">{children}</section>;
}

const Aviso = ({ texto }: { texto: string }) => <p className="inicio-nota" role="status">{texto}</p>;

/** Gestor e administrativo: a soma que a Conferência já faz no servidor. */
export function ProducaoEmpresa() {
  const mes = mesesDaLista()[0]!;
  const dados = useLeitura(true, (s) => ler<Conferencia>(`/producao/conferencia?mes=${mes}`, s));
  const temValor = !!dados?.seguradoras.length;
  const visao = useLeitura(temValor, (s) => ler<Schemas['VisaoGeralProducao']>('/producao/visao-geral?periodo=mes', s));

  if (dados === undefined) return <Aviso texto={`Lendo a produção de ${nomeDoMes(mes)}`} />;
  if (dados === null) return <Aviso texto="Não consegui ler a produção do mês. Recarregue a página." />;
  if (!temValor) return <Aviso texto="Seu acesso não inclui os valores das Metas." />;

  const total = centavos(dados.valor_total);
  const temLeitura = (s: Seguradora) => s.estado !== 'fora' && centavos(s.valor) !== null;
  const contam = dados.seguradoras.filter(temLeitura).map((s): Seguradora => ({
    ...s,
    estado: s.estado === 'bate' || s.estado === 'nao_bate' ? s.estado : 'falta_conferir',
  }));
  const fora = dados.seguradoras.filter((s) => !temLeitura(s));
  const ritmo = visao?.ritmo_meta;
  // Meta de outro mês não entra: seria comparar coisas diferentes.
  const meta = ritmo && ritmo.referencia.slice(0, 7) === mes.slice(0, 7)
    ? ritmo.linhas.find((l) => l.produto === 'total')
    : undefined;
  const falta = meta ? Math.max(meta.objetivo - meta.realizado, 0) : 0;

  return (
    <MotionConfig reducedMotion="user">
      <Quadro>
        <div>
          <h2>Produção de {nomeDoMes(mes)}</h2>
          {total === null
            ? <p className="inicio-sem">Sem valor para somar</p>
            : <p className="inicio-valor"><Numero texto={reais(total)} /></p>}
          <p className="inicio-nota">Mês em andamento, somando o que já foi lido de cada seguradora.</p>
          {meta && ritmo ? (
            <p className="inicio-meta">
              <strong>{falta > 0 ? `Faltam ${reais(Math.round(falta * 100))}` : 'Meta atingida'}</strong>
              <span>
                meta do Bradesco, de {reais(Math.round(meta.objetivo * 100))}, até {diaMes(ritmo.referencia)}
              </span>
            </p>
          ) : null}
        </div>
        <div>
          <BarraValor seguradoras={contam} />
          {contam.length > 0 ? (
            <ul className="inicio-lista">
              {contam.map((s: Seguradora) => {
                const valor = centavos(s.valor)!;
                return (
                  <li key={s.seguradora} data-tom={TOM[s.estado] ?? 'espera'}>
                    <i aria-hidden="true" />
                    <strong>{s.nome}</strong>
                    <b>{reais(valor)}</b>
                    <small>{SITUACAO[s.estado] ?? 'Falta conferir'}{s.dados_ate ? `, dados até ${diaMes(s.dados_ate)}` : ', sem data'}</small>
                  </li>
                );
              })}
            </ul>
          ) : null}
          {fora.length > 0 ? (
            <p className="inicio-nota">Fora da conta: {fora.map((s) => s.nome).join(', ')}.</p>
          ) : null}
          <Link to="/producao/conferencia" className="inicio-link">Abrir a conferência</Link>
        </div>
      </Quadro>
    </MotionConfig>
  );
}

/** Comercial: só a própria linha das Metas. */
export function ProducaoMinha() {
  const mes = mesesDaLista()[0]!;
  const dados = useLeitura(true, async (s) => {
    try {
      return { relatorio: await ler<Schemas['Relatorio']>('/metas/minhas', s) };
    } catch (erro) {
      if (erro instanceof ApiError && erro.status === 403) return { relatorio: null };
      throw erro;
    }
  });
  const config = useLeitura(true, lerConfiguracao);

  if (dados === undefined) return <Aviso texto={`Lendo a sua produção de ${nomeDoMes(mes)}`} />;
  if (dados === null) return <Aviso texto="Não consegui ler a sua produção. Recarregue a página." />;
  const relatorio = dados.relatorio;
  const linha = relatorio?.linhas[0];
  if (!relatorio || !linha) return <Aviso texto="Sem valores das Metas para mostrar no seu acesso." />;
  const nome = (codigo: string) => config?.seguradoras.find((s) => s.codigo === codigo)?.nome ?? codigo;

  return (
    <MotionConfig reducedMotion="user">
      <Quadro>
        <div>
          <h2>Sua produção em {nomeDoMes(relatorio.data)}</h2>
          <p className="inicio-valor"><Numero texto={reais(linha.realizado)} /></p>
          <p className="inicio-nota">Lançado nas Metas, consulta de {diaMes(relatorio.data)}.</p>
        </div>
        <div>
          {linha.seguradoras.length > 0 ? (
            <ul className="inicio-lista">
              {linha.seguradoras.map((s) => (
                <li key={s.seguradora_codigo} data-meta>
                  <strong>{nome(s.seguradora_codigo)}</strong>
                  <b>{reais(s.realizado)}</b>
                  <small>
                    {s.meta_id && s.percentual != null
                      ? `${Number(s.percentual).toLocaleString('pt-BR', { maximumFractionDigits: 1 })}% da meta de ${reais(s.alvo)}`
                      : 'Sem meta'}
                  </small>
                  <span className="inicio-medidor" aria-hidden="true">
                    <span style={{ width: `${Math.min(100, Number(s.percentual_barra))}%` }} />
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
          <Link to="/metas" className="inicio-link">Abrir minhas metas</Link>
        </div>
      </Quadro>
    </MotionConfig>
  );
}
