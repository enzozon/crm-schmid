import type { CSSProperties } from 'react';
import {
  SITUACOES_ORDEM,
  SITUACAO_META,
  type SeguradoraBase,
  type SituacaoPlanilha,
} from '../../api/baseCorretores';
import { SeguradoraLogoBox, resolveMarcaSeguradora } from './SeguradoraHeader';
import { SituacaoChip } from './SituacaoChip';

interface SeguradoraVinculosEditorProps {
  seguradoras: SeguradoraBase[];
  vinculos: Record<string, SituacaoPlanilha | null>;
  disabled: boolean;
  onChange: (seguradora: string, situacao: SituacaoPlanilha | null) => void;
}

export function SeguradoraVinculosEditor({
  seguradoras,
  vinculos,
  disabled,
  onChange,
}: SeguradoraVinculosEditorProps) {
  const contagens: Record<string, number> = {};
  let semInformacao = 0;

  for (const seg of seguradoras) {
    const val = vinculos[seg.codigo] ?? null;
    if (val) {
      contagens[val] = (contagens[val] ?? 0) + 1;
    } else {
      semInformacao += 1;
    }
  }

  if (seguradoras.length === 0) {
    return (
      <div className="ficha-empty-box">Nenhuma seguradora disponível para vínculo no momento.</div>
    );
  }

  return (
    <>
      <div className="ficha-resumo-chips" aria-label="Resumo das situações selecionadas">
        {SITUACOES_ORDEM.map((sit) => {
          const count = contagens[sit];
          if (!count) {
            return null;
          }
          return <SituacaoChip key={sit} situacao={sit} prefix={count} />;
        })}
        {semInformacao > 0 ? (
          <SituacaoChip situacao={null} showEmpty prefix={semInformacao} />
        ) : null}
      </div>

      <div className="cadastro-seg-grid">
        {seguradoras.map((seg) => {
          const marca = resolveMarcaSeguradora(seg);
          const atual = vinculos[seg.codigo] ?? null;
          const selectId = `vinculo-seg-${seg.codigo}`;

          return (
            <div
              key={seg.codigo}
              className="ficha-seg-card cadastro-seg-card"
              style={{ '--seg-brand-color': marca.cor } as CSSProperties}
            >
              <div className="cadastro-seg-top">
                <div className="ficha-seg-left">
                  <SeguradoraLogoBox
                    nome={marca.nome}
                    logo={marca.logo}
                    sigla={marca.sigla}
                    size="compact"
                  />
                  <div className="ficha-seg-meta">
                    <label htmlFor={selectId} className="ficha-seg-name">
                      {marca.nome}
                    </label>
                  </div>
                </div>
                <SituacaoChip situacao={atual} showEmpty seguradoraNome={marca.nome} />
              </div>

              <select
                id={selectId}
                aria-label={`Situação na ${marca.nome}`}
                className="select cadastro-seg-select"
                value={atual ?? ''}
                disabled={disabled}
                onChange={(event) => {
                  const val = event.target.value;
                  onChange(seg.codigo, val ? (val as SituacaoPlanilha) : null);
                }}
              >
                <option value="">Sem informação</option>
                {SITUACOES_ORDEM.map((sit) => (
                  <option key={sit} value={sit}>
                    {SITUACAO_META[sit].label}
                  </option>
                ))}
              </select>
            </div>
          );
        })}
      </div>
    </>
  );
}
