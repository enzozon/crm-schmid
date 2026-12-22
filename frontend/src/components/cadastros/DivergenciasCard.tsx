import { useEffect, useState } from 'react';
import { ApiError } from '../../api/client';
import { rotuloTipoDocumento } from '../../pages/cadastros/AnexarDocumentoDialog';
import {
  MENSAGEM_LEITURA_OCUPADA,
  conferirDivergencia,
  listarDivergencias,
  type CampoDivergencia,
  type Divergencia,
  type ValorFonte,
} from '../../pages/cadastros/api';
import { formatarCep, formatarCnpj, formatarDataHora } from '../../utils/documentos';
import { IconAlert, IconWarning } from '../Icons';

const ROTULO_CAMPO: Record<CampoDivergencia, string> = {
  razao_social: 'Razão social',
  cnpj: 'CNPJ',
  susep: 'SUSEP',
  cep: 'CEP',
  cidade: 'Cidade',
  uf: 'UF',
  situacao: 'Situação na Receita',
};

const ROTULO_FONTE: Record<ValorFonte['fonte'], string> = {
  documento: 'Documento',
  ficha: 'Ficha',
  pedido: 'Pedido',
  receita: 'Receita',
};

function formatarValor(campo: CampoDivergencia, valor: string): string {
  if (campo === 'cnpj') return formatarCnpj(valor);
  if (campo === 'cep') return formatarCep(valor);
  return valor;
}

function textoFonte(v: ValorFonte): string {
  if (v.fonte === 'documento' && v.documento_tipo) {
    return `${rotuloTipoDocumento(v.documento_tipo)}${v.pagina ? ` (pág. ${v.pagina})` : ''}`;
  }
  return ROTULO_FONTE[v.fonte];
}

export function DivergenciasCard({
  pedidoId,
  reloadKey,
  onRecarregar,
  onUnauthorized,
}: {
  pedidoId: string;
  reloadKey: number;
  onRecarregar: () => void;
  onUnauthorized: () => void;
}) {
  const [itens, setItens] = useState<Divergencia[] | null>(null);
  const [erroCarga, setErroCarga] = useState<string | null>(null);
  const [erroAcao, setErroAcao] = useState<string | null>(null);
  const [conferindo, setConferindo] = useState<CampoDivergencia | null>(null);
  const [localReload, setLocalReload] = useState(0);
  const [anuncio, setAnuncio] = useState('');

  useEffect(() => {
    let active = true;
    const controller = new AbortController();
    listarDivergencias(pedidoId, controller.signal)
      .then((lista) => {
        if (!active) return;
        setItens(lista);
        setErroCarga(null);
      })
      .catch((error: unknown) => {
        if (!active || (error instanceof DOMException && error.name === 'AbortError')) return;
        if (error instanceof ApiError && error.status === 401) {
          onUnauthorized();
          return;
        }
        if (error instanceof ApiError && error.status === 503 && error.detail === 'ocupado') {
          setErroCarga(MENSAGEM_LEITURA_OCUPADA);
          return;
        }
        setErroCarga('Não foi possível carregar as divergências.');
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [pedidoId, reloadKey, localReload, onUnauthorized]);

  const marcarConferida = async (campo: CampoDivergencia) => {
    setConferindo(campo);
    setErroAcao(null);
    try {
      await conferirDivergencia(pedidoId, campo);
      setAnuncio(`Divergência em ${ROTULO_CAMPO[campo]} marcada como conferida.`);
      setLocalReload((k) => k + 1);
      onRecarregar();
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 401) {
        onUnauthorized();
        return;
      }
      if (error instanceof ApiError && error.status === 503 && error.detail === 'ocupado') {
        setErroAcao(MENSAGEM_LEITURA_OCUPADA);
        return;
      }
      if (error instanceof ApiError && error.status === 409) {
        setErroAcao(
          error.detail === 'divergencia_bloqueia'
            ? 'Esta divergência bloqueia o preparo e não pode ser marcada como conferida.'
            : 'Os valores mudaram e não há mais divergência neste campo.',
        );
        setLocalReload((k) => k + 1);
        return;
      }
      setErroAcao('Não foi possível marcar a divergência como conferida.');
    } finally {
      setConferindo(null);
    }
  };

  return (
    <section className="surface-card" aria-labelledby="sec-divergencias">
      <h2 id="sec-divergencias" className="surface-card-title">
        Divergências
      </h2>
      <p className="sr-only" role="status" aria-live="polite">
        {anuncio}
      </p>

      {erroAcao ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span>{erroAcao}</span>
        </div>
      ) : null}

      {erroCarga ? (
        <div className="alert alert-error" role="alert">
          {IconAlert}
          <span style={{ flex: 1 }}>{erroCarga}</span>
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => setLocalReload((k) => k + 1)}
          >
            Tentar novamente
          </button>
        </div>
      ) : itens === null ? (
        <p className="surface-card-desc" role="status">
          Verificando divergências…
        </p>
      ) : itens.length === 0 ? (
        <p className="surface-card-desc">Nenhuma divergência encontrada.</p>
      ) : (
        <ul className="cad-div-lista" aria-label="Divergências entre documentos, ficha, pedido e Receita">
          {itens.map((d) => (
            <li
              key={d.campo}
              className={`cad-div-item${d.bloqueia ? ' cad-div-bloqueia' : ''}`}
            >
              <div className="cad-div-head">
                <div className="cad-div-titulo">
                  {d.bloqueia ? IconAlert : IconWarning}
                  <strong>{ROTULO_CAMPO[d.campo]}</strong>
                  {d.bloqueia ? (
                    <span className="badge badge-error">Bloqueia o preparo</span>
                  ) : d.conferida_em ? (
                    <span className="badge badge-success">Conferida</span>
                  ) : (
                    <span className="badge badge-warn">Avisar / conferir</span>
                  )}
                </div>

                {!d.bloqueia && !d.conferida_em ? (
                  <button
                    type="button"
                    className="btn btn-secondary btn-sm"
                    disabled={conferindo !== null}
                    aria-busy={conferindo === d.campo}
                    onClick={() => void marcarConferida(d.campo)}
                  >
                    {conferindo === d.campo ? 'Salvando…' : 'Marcar como conferida'}
                  </button>
                ) : null}
              </div>

              <dl className="cad-div-valores">
                {d.valores.map((v, i) => (
                  <div key={`${v.fonte}-${v.documento_id ?? i}`} className="cad-div-valor">
                    <dt>{textoFonte(v)}</dt>
                    <dd>
                      <span className="mono">{formatarValor(d.campo, v.valor)}</span>
                      {v.trecho ? <span className="cad-sub"> · “{v.trecho}”</span> : null}
                    </dd>
                  </div>
                ))}
              </dl>

              {d.bloqueia ? (
                <p className="cad-sub">
                  Diferença impeditiva (CNPJ ou situação na Receita): corrija a ficha ou remova o documento errado antes de liberar para envio.
                </p>
              ) : d.conferida_em ? (
                <p className="cad-sub">
                  Conferida por <strong>{d.conferida_por ?? '—'}</strong> em{' '}
                  {formatarDataHora(d.conferida_em)}
                </p>
              ) : null}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
