import { formatarData, formatarDataHora } from '../../utils/documentos';
import {
  SEGURADORA, SITUACAO, diferencas, nomeMedida, textoMotivo, valorMedida,
  type MedidaFechamento, type SeguradoraFechamento as Dados,
} from './fechamentoTextos';

const discreto = { fontSize: '12.5px', color: 'var(--text-secondary)' } as const;
const contar = (n: number) => (n === 1 ? '1 medida' : `${n} medidas`);

function Linha({ m, comHora }: { m: MedidaFechamento; comHora: boolean }) {
  const s = SITUACAO[m.situacao];
  const valor = (v: string | null | undefined) =>
    v === null || v === undefined ? <span style={discreto}>sem valor</span> : valorMedida(m, v);
  return (
    <tr role="row">
      <td role="rowheader" data-rotulo="Medida" style={{ fontWeight: 600 }}>{nomeMedida(m)}</td>
      <td role="cell" data-rotulo="Portal" className="num-col">{valor(m.portal)}</td>
      <td role="cell" data-rotulo="CRM" className="num-col">{valor(m.crm)}</td>
      <td role="cell" data-rotulo="Metas" className="num-col">{valor(m.metas)}</td>
      <td role="cell" data-rotulo="Situação">
        <div>
          <span className={s.classe}>{s.rotulo}</span>
          {m.motivo ? <div style={{ ...discreto, marginTop: '4px' }}>{textoMotivo(m.motivo)}</div> : null}
          {m.motivo_conferencia ? <div style={discreto}>{textoMotivo(m.motivo_conferencia)}</div> : null}
          {diferencas(m).map((d) => (
            <div key={d} style={{ fontSize: '12.5px', fontWeight: 600 }}>{d}</div>
          ))}
          {comHora && m.dados_de ? <div style={discreto}>Dados de {formatarDataHora(m.dados_de)}</div> : null}
        </div>
      </td>
    </tr>
  );
}

const COLETA_NOVA = {
  depois_da_marca: 'Houve coleta depois da marca.',
  antes_da_marca: 'A última coleta ainda não foi conferida.',
} as const;

function resumo(divergem: number, incompletas: number): string {
  if (divergem) return `${contar(divergem)} ${divergem === 1 ? 'diverge' : 'divergem'}. O mês só pode ser marcado quando nada divergir.`;
  if (!incompletas) return 'Todas as medidas conferem.';
  return `Sem prova completa em ${contar(incompletas)}. Veja os motivos na tabela antes de marcar.`;
}

export function FechamentoSeguradora({ dados, mes, podeMarcar, ocupado, erro, onMarcar }: {
  dados: Dados; mes: string; podeMarcar: boolean; ocupado: boolean; erro?: string; onMarcar: () => void;
}) {
  const { nome, nota } = SEGURADORA[dados.seguradora];
  const { marca, medidas } = dados;
  const emDia = marca && !marca.mudou && !marca.coleta_nova;
  const divergem = medidas.filter((m) => m.situacao === 'diverge').length;
  const incompletas = medidas.filter((m) => m.situacao === 'parcial' || m.situacao === 'sem_prova').length;
  const horas = [...new Set(medidas.flatMap((m) => (m.dados_de ? [m.dados_de] : [])))];
  const quando = [
    dados.dados_ate ? `Dados até ${formatarData(dados.dados_ate)}` : '',
    horas.length === 1 ? `coleta de ${formatarDataHora(horas[0]!)}` : '',
  ].filter(Boolean).join(', ');
  const titulo = `fechamento-${dados.seguradora}`;
  const resumoId = `${titulo}-resumo`;

  return (
    <section className="surface-card" aria-labelledby={titulo} style={{ marginBottom: '20px' }}>
      <div>
        <h2 id={titulo} className="surface-card-title" style={{ fontSize: '17px' }}>{nome}</h2>
        {quando ? <p className="surface-card-desc">{quando.charAt(0).toUpperCase() + quando.slice(1)}</p> : null}
      </div>
      {marca ? (
        <div className={emDia ? 'alert alert-success' : 'alert alert-warn'} role="status">
          <span>
            {marca.mudou ? <><strong>Mudou depois de conferido.</strong>{' '}</> : null}
            {marca.coleta_nova ? <><strong>{COLETA_NOVA[marca.coleta_nova]}</strong>{' '}</> : null}
            Conferido{marca.por ? ` por ${marca.por}` : ''} em {formatarDataHora(marca.em)}.
          </span>
        </div>
      ) : null}
      <div className="table-wrap table-scroll">
        <table role="table" className="data-table tabela-bloco-movel" style={{ minWidth: 0 }}>
          <caption className="sr-only">{nome} em {mes}: portal, CRM e Metas</caption>
          <thead role="rowgroup">
            <tr role="row">
              <th role="columnheader" scope="col">Medida</th>
              <th role="columnheader" scope="col" className="num-col">Portal</th>
              <th role="columnheader" scope="col" className="num-col">CRM</th>
              <th role="columnheader" scope="col" className="num-col">Metas</th>
              <th role="columnheader" scope="col" style={{ width: '36%' }}>Situação</th>
            </tr>
          </thead>
          <tbody role="rowgroup">
            {medidas.map((m) => (
              <Linha key={`${m.medida}-${m.periodo}-${m.produto}`} m={m} comHora={horas.length > 1} />
            ))}
          </tbody>
        </table>
      </div>
      <p className="surface-card-desc">{nota}</p>
      {erro ? <div className="alert alert-error" role="alert">{erro}</div> : null}
      {emDia ? null : (
        <div className="row-actions" style={{ justifyContent: 'space-between', gap: '12px' }}>
          <p id={resumoId} className="surface-card-desc">{resumo(divergem, incompletas)}</p>
          {podeMarcar ? (
            <button type="button" className="btn btn-primary" disabled={ocupado || divergem > 0}
              aria-describedby={`${titulo} ${resumoId}`} onClick={onMarcar}>
              {ocupado ? 'Marcando…' : 'Marcar conferido'}
            </button>
          ) : null}
        </div>
      )}
    </section>
  );
}
