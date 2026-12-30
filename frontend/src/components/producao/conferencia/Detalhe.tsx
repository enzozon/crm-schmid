import { useEffect, useState, type ReactNode } from 'react';
import { apiFetch } from '../../../api/client';
import { formatarInteiro } from '../../../utils/producaoFormat';
import { IconClose } from '../../Icons';
import { Caminho } from './Caminho';
import {
  centavos,
  formatarDeltaDiferenca,
  formatarLocalDiferenca,
  formatarValorDiferenca,
  fraseMaiuscula,
  isMotivoExplicado,
  motivo,
  nomeMedidaDiferenca,
  nomeSegundaFonte,
  semCifrao,
  textoErro,
  textoLeituraSegundaFonte,
  type DetalheConferencia,
  type DiferencaSegundaFonte,
  type Seguradora,
} from './textos';

export function Linha({ nome, valor, nota, children }: {
  nome: string; valor: string; nota?: string; children?: ReactNode;
}) {
  return (
    <div className="conf-linha">
      <span>{nome}{nota ? <small>{nota}</small> : null}{children}</span>
      <span className="tabular">{valor}</span>
    </div>
  );
}

const SELO_SEGUNDA = {
  confere: { rotulo: 'Confere', classe: 'badge badge-success' },
  explicada: { rotulo: 'Explicada', classe: 'badge badge-warn' },
  sem_explicacao: { rotulo: 'Não bate', classe: 'badge badge-error' },
  sem_prova: { rotulo: 'Falta conferir', classe: 'badge badge-neutral' },
} as const;

function situacaoItem(item: DiferencaSegundaFonte, situacaoGeral: string) {
  if (isMotivoExplicado(item.motivo)) return 'explicada';
  if (situacaoGeral === 'sem_prova' || item.motivo === 'nome_ambiguo' || item.motivo === 'primeira_fonte_ausente' || item.motivo === 'csv_dia_alterado') {
    return 'sem_prova';
  }
  return 'sem_explicacao';
}

function ItemDiferenca({ item, precisaoReais, situacaoGeral }: {
  item: DiferencaSegundaFonte;
  precisaoReais: boolean;
  situacaoGeral: string;
}) {
  const situacao = situacaoItem(item, situacaoGeral);
  const explicada = situacao === 'explicada';
  const ehApolice = item.tipo === 'apolice' && item.quantidade !== null && item.quantidade !== undefined;
  const delta = ehApolice
    ? `${formatarInteiro(item.quantidade)} ${item.quantidade === 1 ? 'apólice' : 'apólices'}`
    : formatarDeltaDiferenca(item.medida, item.diferenca, item.crm, item.segunda_fonte, precisaoReais);

  return (
    <li className="conf-diferenca-item" data-situacao={situacao}>
      <div className="conf-diferenca-topo">
        <div>
          <span className="conf-diferenca-local">{formatarLocalDiferenca(item)}</span>
          <span className="conf-diferenca-medida">{nomeMedidaDiferenca(item.medida)}</span>
        </div>
        <span className="conf-diferenca-delta tabular">{delta}</span>
      </div>
      {!ehApolice ? (
        <dl className="conf-diferenca-valores">
          <div>
            <dt>CRM</dt>
            <dd>{formatarValorDiferenca(item.medida, item.crm, precisaoReais)}</dd>
          </div>
          <div>
            <dt>Segunda fonte</dt>
            <dd>{formatarValorDiferenca(item.medida, item.segunda_fonte, precisaoReais)}</dd>
          </div>
        </dl>
      ) : null}
      <p className="conf-diferenca-motivo">
        {explicada ? <span className="badge badge-warn">Explicada</span> : null}
        <span>{motivo(item.motivo)}</span>
      </p>
    </li>
  );
}

function BlocoSegundaFonte({ visto, d, carregando }: {
  visto: Seguradora | DetalheConferencia;
  d: DetalheConferencia | null;
  carregando: boolean;
}) {
  const sf = visto.segunda_fonte;
  const situacao = sf?.situacao ?? 'sem_prova';
  const selo = SELO_SEGUNDA[situacao];
  const diferencas = d?.diferencas ?? [];
  const precisaoReais = Boolean(sf?.precisao_reais);
  const temFonte = Boolean(sf?.nome);

  return (
    <div className="conf-segunda">
      <div className="conf-segunda-topo">
        <h3>{temFonte ? nomeSegundaFonte(sf?.nome) : 'Segunda fonte'}</h3>
        <span className={selo.classe}>{selo.rotulo}</span>
      </div>
      {temFonte ? (
        <p className="conf-suave">
          {textoLeituraSegundaFonte(sf?.lida_em)}
          {precisaoReais ? ' · Comparado em reais inteiros' : ''}
        </p>
      ) : (
        <p className="conf-suave">{motivo(sf?.motivo ?? 'sem_segunda_fonte')}</p>
      )}
      {temFonte && situacao === 'confere' && diferencas.length === 0 ? (
        <p className="conf-suave">
          {sf && sf.itens > 0
            ? `Todos os ${sf.itens} ${sf.itens === 1 ? 'item confere' : 'itens conferem'}.`
            : 'Todos os itens conferem.'}
        </p>
      ) : null}
      {temFonte && situacao === 'explicada' ? (
        <p className="conf-suave">Diferença explicada: {motivo(sf?.motivo)}</p>
      ) : null}
      {temFonte && situacao === 'sem_prova' && sf?.motivo ? (
        <p className="conf-suave">{motivo(sf.motivo)}</p>
      ) : null}
      {temFonte && situacao === 'sem_explicacao' && sf && sf.sem_explicacao > 0 ? (
        <p className="conf-suave">
          {sf.sem_explicacao === 1 ? '1 item com diferença sem explicação.' : `${sf.sem_explicacao} itens com diferença sem explicação.`}
        </p>
      ) : null}
      {carregando ? <p className="conf-suave" role="status">Lendo os detalhes…</p> : null}
      {diferencas.some((item) => item.diferenca != null) ? (
        <p className="conf-suave">Diferença = valor da segunda fonte menos valor do CRM.</p>
      ) : null}
      {diferencas.length > 0 ? (
        <ul className="conf-diferencas-lista" aria-label="Diferenças da segunda fonte" tabIndex={0}>
          {diferencas.map((item, idx) => (
            <ItemDiferenca
              key={`${item.tipo}-${item.dia ?? item.corretora ?? 'mes'}-${item.medida}-${item.motivo}-${idx}`}
              item={item}
              precisaoReais={precisaoReais}
              situacaoGeral={situacao}
            />
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function Corretoras({ d }: { d: DetalheConferencia }) {
  const lista = d.corretoras ?? [];
  if (lista.length === 0) {
    return (
      <>
        <h3>Sem divisão por corretora</h3>
        <p className="conf-suave">{motivo(d.motivo_sem_corretoras)}</p>
      </>
    );
  }
  const batem = d.corretoras_batem ?? 0;
  return (
    <>
      <h3>Está em {lista.length} {lista.length === 1 ? 'corretora' : 'corretoras'}</h3>
      {lista.map((c, i) => {
        const falta = centavos(c.falta)!;
        return (
          <Linha key={c.corretor_id ?? `sem-${i}`} nome={c.nome}
            valor={`${falta > 0 ? '−' : '+'} ${semCifrao(Math.abs(falta))}`} />
        );
      })}
      {batem > 0 ? <p className="conf-suave">{batem === 1 ? 'A outra bate.' : `As outras ${batem} batem.`}</p> : null}
    </>
  );
}

interface Props {
  s: Seguradora;
  mes: string;
  onFechar?: () => void;
  acao?: ReactNode;
}

/** Montar com `key` do mês e da leitura: cada leitura da lista pede o detalhe de novo. */
export function Detalhe({ s, mes, onFechar, acao }: Props) {
  const [lido, setLido] = useState<{ de: Seguradora; d: DetalheConferencia } | null>(null);
  const [falha, setFalha] = useState<{ de: Seguradora; texto: string } | null>(null);
  const [tentativa, setTentativa] = useState(0);
  useEffect(() => {
    const c = new AbortController();
    apiFetch(`/producao/conferencia/${encodeURIComponent(s.seguradora)}?mes=${mes}`, { signal: c.signal })
      .then((r) => r.json() as Promise<DetalheConferencia>)
      .then((d) => setLido({ de: s, d }))
      .catch((e: unknown) => { if (!c.signal.aborted) setFalha({ de: s, texto: textoErro(e) }); });
    return () => c.abort();
  }, [s, mes, tentativa]);
  // O detalhe é mais novo que a lista; o de uma leitura anterior não serve.
  const d = lido?.de === s ? lido.d : null;
  const erro = falha?.de === s ? falha.texto : '';
  const carregando = !d && !erro;
  const visto = d ?? s;
  const mostrarCorretoras = visto.estado === 'nao_bate' && (!d || d.corretoras !== null || d.diferencas.length === 0 || visto.onde === 'metas');

  return (
    <div className="conf-detalhe">
      <div>
        <div className="conf-detalhe-topo">
          <p>{s.nome}</p>
          {onFechar ? <button type="button" className="conf-fechar" onClick={onFechar} aria-label="Fechar detalhe">{IconClose}</button> : null}
        </div>
        <h2>{visto.estado === 'bate' ? 'Agora está batendo' : fraseMaiuscula(visto)}</h2>
        {visto.estado !== 'bate' ? <p className="conf-suave">{motivo(visto.motivo)}</p> : null}
      </div>
      <Caminho s={visto} />
      <BlocoSegundaFonte visto={visto} d={d} carregando={carregando && visto.estado !== 'nao_bate'} />
      {mostrarCorretoras ? (
        <div className="conf-detalhe-corretoras">
          {d ? <Corretoras d={d} /> : erro ? (
            <div role="alert">
              <p>{erro}</p>
              <button type="button" className="conf-botao" onClick={() => { setFalha(null); setTentativa((n) => n + 1); }}>Tentar novamente</button>
            </div>
          ) : <p className="conf-suave" role="status">Lendo as corretoras…</p>}
        </div>
      ) : erro ? (
        <div className="conf-detalhe-corretoras" role="alert">
          <p>{erro}</p>
          <button type="button" className="conf-botao" onClick={() => { setFalha(null); setTentativa((n) => n + 1); }}>Tentar novamente</button>
        </div>
      ) : null}
      {acao}
    </div>
  );
}
