import { useEffect, useState } from 'react';
import { listarLeiturasPortal, type LeituraPortal } from './api';

const SITUACAO: Record<LeituraPortal['situacao'], string> = {
  rodando: 'Lendo agora',
  concluida: 'Concluída',
  falha: 'Falhou',
  precisa_login: 'Precisa de login',
  freio: 'Freio: tudo foi à revisão',
};

const NOMES: Record<string, string> = {
  zurich: 'Zurich',
  ezze: 'Ezze',
  suhai: 'Suhai',
  justos: 'Justos',
  youse: 'Youse',
  mapfre: 'MAPFRE',
};

function quando(iso: string): string {
  return new Date(iso).toLocaleString('pt-BR', { dateStyle: 'short', timeStyle: 'short' });
}

/** Bloco "Leitura dos portais" (spec 043): última leitura de cada seguradora e aviso de login. */
export function LeiturasPortal() {
  const [leituras, setLeituras] = useState<LeituraPortal[] | null>(null);
  const [erro, setErro] = useState(false);

  useEffect(() => {
    const controle = new AbortController();
    listarLeiturasPortal(controle.signal)
      .then(setLeituras)
      .catch((e: unknown) => {
        if (!controle.signal.aborted && !(e instanceof DOMException)) setErro(true);
      });
    return () => controle.abort();
  }, []);

  const semLogin = (leituras ?? []).filter((l) => l.situacao === 'precisa_login');

  return (
    <section className="robo-secao" aria-labelledby="sec-leituras-portal">
      <div className="robo-secao-topo">
        <h2 id="sec-leituras-portal" className="robo-titulo-secao">
          Leitura dos portais
        </h2>
        <span className="robo-sub">Lista de cada seguradora lida para a base de corretores</span>
      </div>
      {erro ? (
        <p className="surface-card robo-vazio">Não foi possível carregar as leituras.</p>
      ) : leituras === null ? (
        <p className="surface-card robo-vazio">Carregando…</p>
      ) : leituras.length === 0 ? (
        <p className="surface-card robo-vazio">Nenhuma leitura ainda.</p>
      ) : (
        <>
          {semLogin.length > 0 ? (
            <p className="surface-card" role="alert">
              Entre no portal pelo Chrome dos robôs:{' '}
              {semLogin.map((l) => NOMES[l.seguradora] ?? l.seguradora).join(', ')}.
            </p>
          ) : null}
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th scope="col">Seguradora</th>
                  <th scope="col">Situação</th>
                  <th scope="col">Quando</th>
                  <th scope="col">No portal</th>
                  <th scope="col">Criados</th>
                  <th scope="col">Na revisão</th>
                  <th scope="col">Saíram</th>
                </tr>
              </thead>
              <tbody>
                {leituras.map((l) => (
                  <tr key={l.seguradora}>
                    <th scope="row">{NOMES[l.seguradora] ?? l.seguradora}</th>
                    <td>
                      {SITUACAO[l.situacao]}
                      {l.motivo ? <span className="robo-sub"> ({l.motivo})</span> : null}
                    </td>
                    <td>{quando(l.concluida_em ?? l.iniciada_em)}</td>
                    <td>{l.total_portal ?? '—'}</td>
                    <td>{l.novos}</td>
                    <td>{l.revisao}</td>
                    <td>{l.saidas}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
