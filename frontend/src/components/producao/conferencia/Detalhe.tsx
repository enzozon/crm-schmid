import { useEffect, useState, type ReactNode } from 'react';
import { apiFetch } from '../../../api/client';
import { IconClose } from '../../Icons';
import { Caminho } from './Caminho';
import { centavos, fraseMaiuscula, motivo, semCifrao, textoErro, type DetalheConferencia, type Seguradora } from './textos';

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
  const visto = d ?? s;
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
      {visto.estado === 'nao_bate' ? (
        <div className="conf-detalhe-corretoras">
          {d ? <Corretoras d={d} /> : erro ? (
            <div role="alert">
              <p>{erro}</p>
              <button type="button" className="conf-botao" onClick={() => { setFalha(null); setTentativa((n) => n + 1); }}>Tentar novamente</button>
            </div>
          ) : <p className="conf-suave" role="status">Lendo as corretoras…</p>}
        </div>
      ) : null}
      {acao}
    </div>
  );
}
