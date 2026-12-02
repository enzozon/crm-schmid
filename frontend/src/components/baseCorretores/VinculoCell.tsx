import type { VinculoBase } from '../../api/baseCorretores';

interface VinculoCellProps {
  vinculo: VinculoBase | undefined;
  seguradoraNome: string;
}

function formatarTextoPlanilha(texto: string | null | undefined): string {
  const limpo = texto?.trim();
  if (!limpo) {
    return 'só planilha';
  }
  return limpo.replace(/_/g, ' ');
}

export function VinculoCell({ vinculo, seguradoraNome }: VinculoCellProps) {
  const estado = vinculo?.estado ?? 'sem_cadastro';

  if (estado === 'confirmado') {
    const detalheFonte = vinculo?.fonte ? ` (${vinculo.fonte})` : '';
    const titulo = `${seguradoraNome}: Confirmado${detalheFonte}`;
    return (
      <span className="base-vcell base-vcell-confirmado" title={titulo} aria-label={titulo}>
        ✓
      </span>
    );
  }

  if (estado === 'nao_achado_portal') {
    const titulo = `${seguradoraNome}: Não achado no portal`;
    return (
      <span
        className="base-vcell base-vcell-nao-achado"
        title={titulo}
        aria-label={titulo}
      >
        ⚠
      </span>
    );
  }

  if (estado === 'so_planilha') {
    const texto = formatarTextoPlanilha(vinculo?.texto_planilha);
    const titulo = `${seguradoraNome}: Só planilha (${texto})`;
    return (
      <span className="base-vcell base-vcell-planilha" title={titulo}>
        {texto}
      </span>
    );
  }

  if (estado === 'outra_assessoria') {
    const titulo = `${seguradoraNome}: Outra assessoria`;
    return (
      <span className="base-vcell base-vcell-oa" title={titulo} aria-label={titulo}>
        OA
      </span>
    );
  }

  const titulo = `${seguradoraNome}: Sem cadastro`;
  return (
    <span className="base-vcell base-vcell-sem" title={titulo} aria-label={titulo}>
      ·
    </span>
  );
}

export function VinculoLegenda() {
  return (
    <div className="base-legend" aria-label="Legenda dos estados por seguradora">
      <span className="base-legend-item">
        <span className="base-vcell base-vcell-confirmado" aria-hidden="true">
          ✓
        </span>
        <span>Confirmado</span>
      </span>
      <span className="base-legend-item">
        <span className="base-vcell base-vcell-nao-achado" aria-hidden="true">
          ⚠
        </span>
        <span>Não achado no portal</span>
      </span>
      <span className="base-legend-item">
        <span className="base-vcell base-vcell-planilha" aria-hidden="true">
          texto
        </span>
        <span>Só planilha</span>
      </span>
      <span className="base-legend-item">
        <span className="base-vcell base-vcell-oa" aria-hidden="true">
          OA
        </span>
        <span>Outra assessoria</span>
      </span>
      <span className="base-legend-item">
        <span className="base-vcell base-vcell-sem" aria-hidden="true">
          ·
        </span>
        <span>Sem cadastro</span>
      </span>
    </div>
  );
}
