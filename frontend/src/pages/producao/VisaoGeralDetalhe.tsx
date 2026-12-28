import type { RankingCorretoraItem } from '../../api/producao';
import { IconClose } from '../../components/Icons';
import {
  FONTE_CURTA,
  formatarCurto,
  formatarInteiro,
  formatarMoeda,
} from '../../utils/producaoFormat';

interface VisaoGeralDetalheProps {
  corretora: RankingCorretoraItem;
  periodo: 'mes' | 'ano';
  onAbrirFicha: (corretorId: string) => void;
  onFechar?: () => void;
}

export function VisaoGeralDetalhe({
  corretora,
  periodo,
  onAbrirFicha,
  onFechar,
}: VisaoGeralDetalheProps) {
  const sufixoPeriodo = periodo === 'mes' ? 'no mês' : 'no ano';

  return (
    <div className="vg-detalhe">
      <div className="vg-detalhe-topo">
        <div style={{ minWidth: 0 }}>
          <p className="vg-detalhe-kicker">
            Detalhe da corretora · {corretora.fonte ? FONTE_CURTA[corretora.fonte] : 'Mapa/BI'}
          </p>
          <h2 className="vg-detalhe-nome">{corretora.nome}</h2>
          {corretora.nome_bradesco ? (
            <p className="vg-detalhe-bradesco">Bradesco: {corretora.nome_bradesco}</p>
          ) : null}
        </div>
        {onFechar ? (
          <button
            type="button"
            className="vg-detalhe-fechar"
            onClick={onFechar}
            aria-label="Fechar detalhe da corretora"
          >
            {IconClose}
          </button>
        ) : null}
      </div>

      <div className="vg-detalhe-total">
        <span>Total líquido {sufixoPeriodo}</span>
        <strong className={corretora.total < 0 ? 'val-down' : undefined}>
          {formatarMoeda(corretora.total)}
        </strong>
      </div>

      <dl className="vg-detalhe-linhas">
        <div>
          <dt>Auto</dt>
          <dd>{formatarMoeda(corretora.auto)}</dd>
        </div>
        <div>
          <dt>Residencial</dt>
          <dd>{formatarMoeda(corretora.residencial)}</dd>
        </div>
        <div>
          <dt>Demais ramos (RE)</dt>
          <dd>{formatarMoeda(corretora.demais_re)}</dd>
        </div>
        <div>
          <dt>Itens emitidos</dt>
          <dd>{corretora.itens !== null ? formatarInteiro(corretora.itens) : '—'}</dd>
        </div>
        <div>
          <dt>Prêmio aceito no ano</dt>
          <dd>
            {corretora.premio_aceito_ano !== null
              ? formatarCurto(corretora.premio_aceito_ano)
              : 'Sem leitura'}
          </dd>
        </div>
      </dl>

      {corretora.corretor_id ? (
        <button
          type="button"
          className="vg-btn vg-btn-principal"
          onClick={() => onAbrirFicha(corretora.corretor_id!)}
        >
          Abrir ficha completa
        </button>
      ) : (
        <p className="vg-card-sub">
          Corretora ainda sem vínculo no CRM. Vincule na aba Não vinculados para abrir a ficha.
        </p>
      )}
    </div>
  );
}
