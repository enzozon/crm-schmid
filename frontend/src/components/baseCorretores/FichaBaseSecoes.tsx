import type { CSSProperties } from 'react';
import {
  SITUACOES_ORDEM,
  type ContatoBase,
  type FichaBase,
  type SituacaoFicha,
} from '../../api/baseCorretores';
import { formatarData } from '../../utils/documentos';
import { obterMarcaSeguradora } from '../../utils/seguradoras';
import { SeguradoraLogoBox } from './SeguradoraHeader';
import { SituacaoChip } from './SituacaoChip';

function getTodayIsoLocal(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function getVisitaStatus(
  proximaVisita: string | null,
): { label: string; badgeClass: string } | null {
  if (!proximaVisita) {
    return null;
  }
  const iso = proximaVisita.slice(0, 10);
  const hoje = getTodayIsoLocal();
  if (iso < hoje) {
    return { label: 'Atrasada', badgeClass: 'badge badge-error' };
  }
  const d1 = new Date(`${hoje}T00:00:00`);
  const d2 = new Date(`${iso}T00:00:00`);
  const diffDays = (d2.getTime() - d1.getTime()) / 86_400_000;
  if (diffDays >= 0 && diffDays <= 7) {
    return { label: 'Em breve', badgeClass: 'badge badge-warn' };
  }
  return { label: 'Agendada', badgeClass: 'badge badge-info' };
}

function formatarIntervaloVisitas(dias: number | null): string {
  if (dias === null || dias <= 0) {
    return 'Não definido';
  }
  return dias === 1 ? 'A cada 1 dia' : `A cada ${dias} dias`;
}

interface FichaSeguradorasSectionProps {
  situacoes: SituacaoFicha[];
}

export function FichaSeguradorasSection({ situacoes }: FichaSeguradorasSectionProps) {
  const contagens: Record<string, number> = {};
  let semInformacao = 0;
  for (const item of situacoes) {
    if (item.situacao) {
      contagens[item.situacao] = (contagens[item.situacao] ?? 0) + 1;
    } else {
      semInformacao += 1;
    }
  }

  return (
    <section className="surface-card ficha-panel" aria-labelledby="ficha-situacao-seguradoras-heading">
      <div className="ficha-section-head">
        <h2 id="ficha-situacao-seguradoras-heading" className="ficha-section-title">
          Situação nas seguradoras
        </h2>
      </div>

      {situacoes.length === 0 ? (
        <div className="ficha-empty-box">Nenhuma seguradora cadastrada para esta base.</div>
      ) : (
        <>
          <div className="ficha-resumo-chips" aria-label="Resumo por situação">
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

          <div className="ficha-seg-grid">
            {situacoes.map((item) => {
              const marca = obterMarcaSeguradora(item.seguradora);
              return (
                <div
                  key={item.seguradora}
                  className="ficha-seg-card"
                  style={{ '--seg-brand-color': marca.cor } as CSSProperties}
                >
                  <div className="ficha-seg-left">
                    <SeguradoraLogoBox
                      nome={marca.nome}
                      logo={marca.logo}
                      sigla={marca.sigla}
                      size="compact"
                    />
                    <div className="ficha-seg-meta">
                      <span className="ficha-seg-name">{marca.nome}</span>
                    </div>
                  </div>
                  <div className="ficha-seg-right">
                    <SituacaoChip
                      situacao={item.situacao}
                      showEmpty
                      seguradoraNome={marca.nome}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </>
      )}
    </section>
  );
}

interface FichaAgendaVisitasCardProps {
  ficha: Pick<FichaBase, 'ultima_visita' | 'proxima_visita' | 'intervalo_visita_dias'>;
}

export function FichaAgendaVisitasCard({ ficha }: FichaAgendaVisitasCardProps) {
  const statusProx = getVisitaStatus(ficha.proxima_visita);

  return (
    <section className="surface-card ficha-panel" aria-labelledby="ficha-agenda-visitas-heading">
      <h2 id="ficha-agenda-visitas-heading" className="ficha-inspector-title">
        <span>Agenda de visitas</span>
      </h2>
      <div className="ficha-attr-list">
        <div className="ficha-attr-row">
          <span className="ficha-attr-key">Última visita realizada</span>
          <span className="ficha-attr-val tabular">
            {ficha.ultima_visita ? (
              formatarData(ficha.ultima_visita)
            ) : (
              <span className="ficha-attr-muted">Sem registro</span>
            )}
          </span>
        </div>
        <div className="ficha-attr-row">
          <span className="ficha-attr-key">Próxima visita prevista</span>
          <span className="ficha-attr-val tabular">
            {ficha.proxima_visita ? (
              formatarData(ficha.proxima_visita)
            ) : (
              <span className="ficha-attr-muted">Não agendada</span>
            )}
            {statusProx ? (
              <span className={statusProx.badgeClass}>{statusProx.label}</span>
            ) : null}
          </span>
        </div>
        <div className="ficha-attr-row">
          <span className="ficha-attr-key">Intervalo entre visitas</span>
          <span className="ficha-attr-val tabular">
            {ficha.intervalo_visita_dias ? (
              formatarIntervaloVisitas(ficha.intervalo_visita_dias)
            ) : (
              <span className="ficha-attr-muted">Não definido</span>
            )}
          </span>
        </div>
      </div>
    </section>
  );
}

interface FichaContatosCardProps {
  contatos: ContatoBase[];
}

export function FichaContatosCard({ contatos }: FichaContatosCardProps) {
  return (
    <section className="surface-card ficha-panel" aria-labelledby="ficha-contatos-heading">
      <h2 id="ficha-contatos-heading" className="ficha-inspector-title">
        <span>Contatos</span>
        <span className="badge badge-neutral tabular">{contatos.length}</span>
      </h2>

      {contatos.length === 0 ? (
        <div className="ficha-empty-box">Nenhum contato cadastrado para esta corretora.</div>
      ) : (
        <div className="ficha-attr-list">
          {contatos.map((ct) => (
            <div key={ct.id} className="ficha-contact-card">
              <div className="ficha-contact-head">
                <span className="ficha-contact-name">{ct.nome?.trim() || 'Contato sem nome'}</span>
                {ct.principal ? <span className="badge badge-info">Principal</span> : null}
              </div>
              {ct.cargo ? <div className="ficha-contact-cargo">{ct.cargo}</div> : null}
              <div className="ficha-contact-line">
                <span className="ficha-contact-label">Tel:</span>
                {ct.telefone ? (
                  <span className="mono">{ct.telefone}</span>
                ) : (
                  <span className="ficha-attr-muted">Sem telefone</span>
                )}
              </div>
              <div className="ficha-contact-line">
                <span className="ficha-contact-label">E-mail:</span>
                {ct.email ? (
                  <span>{ct.email}</span>
                ) : (
                  <span className="ficha-attr-muted">Sem e-mail</span>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
