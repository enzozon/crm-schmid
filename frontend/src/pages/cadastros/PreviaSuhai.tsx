import type { CampoPrevia } from './api';
import { tamanhoLegivel } from './PreviaMapfre';

// Spec 027: a prévia do robô Suhai é o formulário como será enviado, na ordem da página. `etapa`
// é a seção; 'aviso' = o site perde o zero à esquerda de algum número; 'anexo' = arquivo que só o
// envio anexa (valor = SHA-256, nome = o nome que vai para o site). Spec 028: o Bradesco usa a
// mesma prévia, com as seções dele e uma por sócio (socio_1, socio_2...).
const SECAO: Record<string, string> = {
  assessoria: 'Assessoria',
  empresa: 'Empresa',
  endereco: 'Endereço',
  ccm: 'CCM',
  contato: 'Contato',
  banco: 'Dados bancários',
  master: 'Usuário master',
  tributos: 'Tributos e outras corretoras',
  fundacao: 'Fundação',
  documento: 'CNPJ',
  sucursal: 'Sucursal',
  atuacao: 'Proposta de atuação',
  simples: 'Simples Nacional',
  declaracao: 'Declaração',
};

const secao = (etapa: CampoPrevia['etapa']) => {
  const socio = /^socio_(\d+)$/.exec(String(etapa));
  return socio ? `Sócio ${socio[1]}` : (SECAO[String(etapa)] ?? String(etapa));
};

function texto(c: CampoPrevia): string {
  const v = c.valor;
  if (typeof v === 'boolean') return v ? 'Sim' : 'Não';
  if (Array.isArray(v)) return v.join(', ');
  return v === '' ? '—' : v;
}

export function PreviaSuhai({
  previa,
  seguradora = 'suhai',
}: {
  previa: CampoPrevia[];
  seguradora?: 'suhai' | 'bradesco';
}) {
  const site = seguradora === 'bradesco' ? 'Formulário do Bradesco' : 'Formulário da Suhai';
  const avisos = previa.filter((c) => c.etapa === 'aviso');
  const anexos = previa.filter((c) => c.etapa === 'anexo');
  const campos = previa.filter((c) => c.etapa !== 'aviso' && c.etapa !== 'anexo');
  return (
    <div className="cad-previa-suhai">
      {avisos.map((c) => (
        <div key={c.campo} className="alert alert-warn" role="status">
          Atenção: {texto(c)}. Confira esses campos antes de confirmar.
        </div>
      ))}
      <div className="table-scroll">
        <table className="data-table">
          <caption>{site} como será enviado</caption>
          <thead>
            <tr>
              <th scope="col">Seção</th>
              <th scope="col">Campo</th>
              <th scope="col">Como será enviado</th>
            </tr>
          </thead>
          <tbody>
            {campos.map((c) => (
              <tr key={`${c.etapa}-${c.campo}`}>
                <td>{secao(c.etapa)}</td>
                <th scope="row">{c.campo}</th>
                <td className="mono">{texto(c)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="table-scroll">
        <table className="data-table">
          <caption>Anexos (só o envio anexa; nada subiu ainda)</caption>
          <thead>
            <tr>
              <th scope="col">Arquivo</th>
              <th scope="col">Campo do site</th>
              <th scope="col">Tamanho</th>
              <th scope="col">SHA-256</th>
            </tr>
          </thead>
          <tbody>
            {anexos.map((c) => (
              <tr key={`${c.campo}-${c.nome ?? texto(c)}`}>
                <th scope="row">{c.nome ?? '—'}</th>
                <td>{c.campo}</td>
                <td>{c.tamanho == null ? '—' : tamanhoLegivel(c.tamanho)}</td>
                <td className="mono" title={texto(c)}>
                  {texto(c).slice(0, 16)}…
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
