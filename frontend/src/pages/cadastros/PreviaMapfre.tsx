import type { CampoPrevia } from './api';

// Spec 025: a prévia do robô MAPFRE é o e-mail como será enviado. Etapas: 1 = cabeçalhos e
// corpo, 2 = os 7 campos do corpo, 3 = as 21 colunas da ficha, 4 = os anexos (valor = SHA-256).
const CABECALHO: Record<string, string> = { de: 'De', para: 'Para', cc: 'Cc', assunto: 'Assunto' };

function texto(c: CampoPrevia): string {
  const v = c.valor;
  if (typeof v === 'boolean') return v ? 'Sim' : 'Não';
  if (Array.isArray(v)) return v.join(', ');
  return v === '' ? '—' : v;
}

export function tamanhoLegivel(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const [valor, unidade] = bytes < 1024 * 1024 ? [bytes / 1024, 'KB'] : [bytes / (1024 * 1024), 'MB'];
  return `${valor.toFixed(1).replace('.', ',')} ${unidade}`;
}

export function PreviaMapfre({ previa }: { previa: CampoPrevia[] }) {
  const email = previa.filter((c) => c.etapa === 1);
  const corpo = email.find((c) => c.campo === 'corpo');
  const ficha = previa.filter((c) => c.etapa === 3);
  const anexos = previa.filter((c) => c.etapa === 4);
  return (
    <div className="cad-previa-mapfre">
      <section aria-label="E-mail para a MAPFRE">
        <dl>
          {email
            .filter((c) => c.campo in CABECALHO)
            .map((c) => (
              <div key={c.campo}>
                <dt>{CABECALHO[c.campo]}</dt>
                <dd className="mono">{texto(c)}</dd>
              </div>
            ))}
        </dl>
        {corpo ? <pre className="cad-email-corpo">{texto(corpo)}</pre> : null}
      </section>
      <div className="table-scroll">
        <table className="data-table">
          <caption>Anexos do e-mail</caption>
          <thead>
            <tr>
              <th scope="col">Arquivo</th>
              <th scope="col">Tamanho</th>
              <th scope="col">SHA-256</th>
            </tr>
          </thead>
          <tbody>
            {anexos.map((c) => (
              <tr key={c.campo}>
                <th scope="row">{c.campo}</th>
                <td>{c.tamanho == null ? '—' : tamanhoLegivel(c.tamanho)}</td>
                <td className="mono" title={texto(c)}>
                  {texto(c).slice(0, 16)}…
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="table-scroll">
        <table className="data-table">
          <caption>Ficha MAPFRE (anexo formulario_mapfre.xlsx)</caption>
          <thead>
            <tr>
              <th scope="col">Coluna</th>
              <th scope="col">Valor</th>
            </tr>
          </thead>
          <tbody>
            {ficha.map((c) => (
              <tr key={c.campo}>
                <th scope="row">{c.rotulo ?? c.campo}</th>
                <td className="mono">{texto(c)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
