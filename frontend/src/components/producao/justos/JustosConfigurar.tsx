import { useState, type FormEvent } from 'react';
import { reais } from '../../../pages/metas/api';
import { formatarData, formatarDataHora } from '../../../utils/documentos';
import { IconWarning } from '../../Icons';
import {
  listaPulados,
  nomeTitular,
  SEM_VOLTA,
  TIPO,
  type Coleta,
  type Manual,
  type Titular,
} from './textos';

type Pendencias = NonNullable<Coleta['pendencias']>;

const PENDENCIA = {
  anuais_sem_parcela_1: 'Anuais de 2026 sem a parcela 1 (fora das Metas)',
  mensais_sem_cobranca: 'Mensais sem cobrança no primeiro mês (fora das Metas)',
  mensais_com_duas_cobrancas: 'Mensais com mais de uma cobrança no primeiro mês (só a primeira conta)',
  dia_fora_do_extrato: 'Emissões com data fora do mês do extrato',
  provisorios_antigos: 'Meses anteriores ao mês passado com comissão ainda provisória no portal',
  anuais_com_estorno: 'Anuais com parcela devolvida, a conferir (a comissão caiu, as Metas não)',
  estornos_sem_cobranca: 'Devoluções de anual sem a cobrança correspondente no extrato, a conferir',
  meses_com_defeito: 'Meses fechados com defeito no portal, mantidos com os números que já tinham',
  mensais_a_conferir: 'Mensais em conferência, que podem ter começado em um mês com defeito (fora das Metas)',
  anuais_sem_linha: 'Anuais ativas sem nenhuma linha no extrato (fora da produção)',
} satisfies Record<keyof Pendencias, string>;

const SUSPENSA = {
  despublicada: 'a posição foi despublicada',
  titular_trocado: 'o titular da coleta mudou',
  coleta_desligada: 'a coleta foi desligada',
} satisfies Record<NonNullable<Coleta['suspensa_por']>, string>;

/** Se a próxima coleta atualiza as Metas sozinha e, se não, por quê. */
function Automatica({ coleta }: { coleta: Coleta }) {
  if (coleta.publicar_automatico) {
    return (
      <p className="surface-card-desc">
        <strong>Atualização automática das Metas: ativa.</strong>
        {coleta.meses_pulados.length > 0
          ? ` Ficaram de fora na última publicação: ${listaPulados(coleta.meses_pulados)}.`
          : ''}
      </p>
    );
  }
  const motivo = !coleta.ligada
    ? 'a coleta está desligada. Ligue a coleta e publique uma posição do portal para ativar'
    : `${coleta.suspensa_por ? SUSPENSA[coleta.suspensa_por] : 'falta a sua primeira publicação'}. Publique a posição do titular da coleta para ativar`;
  return (
    <p className="surface-card-desc">
      <strong>Atualização automática das Metas: suspensa</strong>, porque {motivo}.
    </p>
  );
}

/** Titular e chave da coleta automática, com o resultado da última tentativa. */
function ColetaAutomatica({ coleta, titulares, ocupado, larga, salvar }: {
  coleta: Coleta; titulares: Titular[]; ocupado: boolean; larga: boolean;
  salvar: (titular: string, ligada: boolean) => void;
}) {
  const [titular, setTitular] = useState(coleta.titular_id ?? '');
  const [ligada, setLigada] = useState(coleta.ligada);
  const mudou = titular !== (coleta.titular_id ?? '') || ligada !== coleta.ligada;
  const pendencias = (Object.keys(PENDENCIA) as (keyof Pendencias)[]).filter(
    (k) => (coleta.pendencias?.[k] ?? 0) > 0,
  );
  return (
    <section className={`chart-card just-config ${larga ? 'col-12' : 'col-7'}`} aria-label="Coleta automática Justos">
      <div className="chart-card-head">
        <div>
          <h2 className="chart-card-title">Coleta automática</h2>
          <p className="chart-card-sub">
            Lê o portal da Justos nos dias úteis. A primeira publicação nas Metas é sua; depois, os meses
            abertos se atualizam sozinhos.
          </p>
        </div>
        <span className={coleta.ligada ? 'badge badge-success' : 'badge badge-neutral'}>
          {coleta.ligada ? 'Ligada' : 'Desligada'}
        </span>
      </div>
      <form
        className="just-form"
        onSubmit={(e) => {
          e.preventDefault();
          salvar(titular, ligada);
        }}
      >
        <label className="field">
          <span className="field-label">Titular da coleta</span>
          <select className="select" value={titular} onChange={(e) => setTitular(e.target.value)} disabled={ocupado} required>
            <option value="">Selecione o titular</option>
            {titulares
              .filter((t) => t.ativo || t.id === coleta.titular_id)
              .map((t) => <option value={t.id} key={t.id}>{nomeTitular(t)}</option>)}
          </select>
        </label>
        <label className="just-check">
          <input type="checkbox" checked={ligada} onChange={(e) => setLigada(e.target.checked)} disabled={ocupado} />
          <span>Coletar automaticamente</span>
        </label>
        <button className="btn btn-primary" disabled={ocupado || !titular || !mudou}>Salvar coleta</button>
      </form>
      <Automatica coleta={coleta} />
      <p className="surface-card-desc">
        Última coleta: {coleta.ultima_coleta_em ? formatarDataHora(coleta.ultima_coleta_em) : 'nenhuma ainda'}.
        {coleta.ligada ? ' Para enviar um arquivo, desligue a coleta.' : ''}
      </p>
      {coleta.falha ? (
        <div className="alert alert-warn" role="alert">
          {IconWarning}
          <span>
            {coleta.ultima_tentativa_em ? `Tentativa de ${formatarDataHora(coleta.ultima_tentativa_em)}: ` : ''}
            {coleta.falha} A última posição foi mantida.
          </span>
        </div>
      ) : null}
      {coleta.pendencias ? (
        pendencias.length === 0 ? (
          <p className="surface-card-desc">Nenhuma pendência na última coleta.</p>
        ) : (
          <div>
            <h3 className="field-label just-subtitulo">Pendências da última coleta</h3>
            <p className="chart-card-sub">Não impedem publicar.</p>
            <ul className="just-lista">
              {pendencias.map((k) => (
                <li key={k}>{PENDENCIA[k]}: <strong>{coleta.pendencias?.[k]}</strong></li>
              ))}
              {coleta.meses_com_defeito.map((m) => (
                <li key={m.competencia}>{formatarData(m.competencia).slice(3)}: {m.motivo}</li>
              ))}
              {coleta.meses_a_conferir.map((m) => (
                <li key={`conferir-${m.competencia}`}>
                  {formatarData(m.competencia).slice(3)}: tem {m.quantidade}{' '}
                  {m.quantidade === 1 ? 'venda mensal' : 'vendas mensais'} em conferência, fora das Metas.
                </li>
              ))}
            </ul>
          </div>
        )
      ) : null}
    </section>
  );
}

/** O que impede publicar: lançamentos manuais dos meses abertos, de todos os comerciais. */
function Manuais({ manuais, ocupado, excluir }: {
  manuais: Manual[]; ocupado: boolean; excluir: (m: Manual) => void;
}) {
  return (
    <section className="chart-card col-12" aria-label="Lançamentos manuais Justos">
      <div>
        <h2 className="chart-card-title">Lançamentos manuais nos meses abertos</h2>
        <p className="chart-card-sub">
          Mês com lançamento manual, de qualquer comercial, não é publicado.
        </p>
      </div>
      <div className="table-wrap table-scroll" role="region" aria-label="Tabela de lançamentos manuais" tabIndex={0}>
        <table className="data-table just-manuais">
          <caption className="sr-only">Lançamentos manuais Justos nos meses abertos</caption>
          <thead>
            <tr>
              <th scope="col">Titular</th>
              <th scope="col">Data</th>
              <th scope="col">Tipo</th>
              <th scope="col" className="num-col">Valor</th>
              <th scope="col" className="col-acoes">Ação</th>
            </tr>
          </thead>
          <tbody>
            {manuais.map((m) => (
              <tr key={m.id}>
                <th scope="row">{m.titular}</th>
                <td>{formatarData(m.data)}</td>
                <td>{TIPO[m.tipo]}</td>
                <td className="num-col">{reais(m.valor_centavos)}</td>
                <td className="col-acoes">
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={ocupado}
                    aria-label={`Excluir ${TIPO[m.tipo].toLowerCase()} de ${m.titular}, ${formatarData(m.data)}, ${reais(m.valor_centavos)}`}
                    onClick={() => excluir(m)}
                  >
                    Excluir
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

export function JustosConfigurar({
  coleta, titulares, manuais, publicadas, ocupado, podeImportar, salvarColeta, importar, despublicar, excluirManual,
}: {
  coleta: Coleta | null; titulares: Titular[]; manuais: Manual[];
  publicadas: { id: string; meses: string }[]; ocupado: boolean; podeImportar: boolean;
  salvarColeta: (titular: string, ligada: boolean) => void; importar: (arquivo: File) => void;
  despublicar: (id: string, meses: string) => void; excluirManual: (m: Manual) => void;
}) {
  const [arquivo, setArquivo] = useState<File | null>(null);
  const enviar = (e: FormEvent) => {
    e.preventDefault();
    if (arquivo) importar(arquivo);
  };
  const mostraArquivo = coleta !== null && !coleta.ligada;
  const lateral = mostraArquivo || publicadas.length > 0;
  return (
    <div className="prod-grid">
      {coleta ? (
        <ColetaAutomatica
          key={`${coleta.titular_id}-${coleta.ligada}`}
          coleta={coleta}
          titulares={titulares}
          ocupado={ocupado}
          larga={!lateral}
          salvar={salvarColeta}
        />
      ) : null}
      {lateral ? (
        <div className={`just-lateral ${coleta ? 'col-5' : 'col-12'}`}>
          {publicadas.length > 0 ? (
            <section className="chart-card">
              <div>
                <h2 className="chart-card-title">Tirar das Metas</h2>
                <p className="chart-card-sub">
                  Tira a Justos só dos meses indicados. Dá para publicar de novo depois. {SEM_VOLTA}
                </p>
              </div>
              <div className="prod-chips">
                {publicadas.map(({ id, meses }) => (
                  <button
                    key={id}
                    type="button"
                    className="btn btn-danger-outline just-quebra"
                    disabled={ocupado}
                    onClick={() => despublicar(id, meses)}
                  >
                    Despublicar {meses}
                  </button>
                ))}
              </div>
            </section>
          ) : null}
          {mostraArquivo ? (
            <section className="chart-card">
              <div>
                <h2 className="chart-card-title">Importar arquivo</h2>
                <p className="chart-card-sub">Vale para o titular escolhido no topo da tela.</p>
              </div>
              <form className="form-stack" onSubmit={enviar}>
                <label className="field">
                  <span className="field-label">Arquivo agregado Justos (.json)</span>
                  <input
                    className="input"
                    type="file"
                    accept=".json,application/json"
                    onChange={(e) => setArquivo(e.target.files?.[0] ?? null)}
                    disabled={ocupado}
                  />
                </label>
                <div>
                  <button className="btn btn-primary" disabled={ocupado || !arquivo || !podeImportar}>
                    Importar posição
                  </button>
                </div>
              </form>
            </section>
          ) : null}
        </div>
      ) : null}
      {manuais.length > 0 ? <Manuais manuais={manuais} ocupado={ocupado} excluir={excluirManual} /> : null}
    </div>
  );
}
