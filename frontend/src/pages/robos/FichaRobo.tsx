import { useEffect, useId, useRef } from 'react';
import { SEGURADORAS, type Cartao, type Catalogo, type LeituraRobo, type NomeRobo } from './api';
import { CartaoRobo } from './CartaoRobo';
import { ChipResultado } from './Chips';
import type { Envio } from './disparo';
import { LinkPipeline } from './NavegacaoRobos';
import { fraseRodada, NOME, quando, resolverMotivo } from './robosUtils';

/** Tudo do cartão do Painel, mais as 3 últimas rodadas. Não prende o foco: a cena segue clicável. */
export function FichaRobo({
  cartao,
  leitura,
  envio,
  catalogo,
  gestor,
  onDisparar,
  onRecarregar,
  onFechar,
}: {
  cartao: Cartao;
  leitura?: LeituraRobo;
  envio?: Envio;
  catalogo: Catalogo;
  gestor: boolean;
  onDisparar: (robo: NomeRobo) => void;
  onRecarregar: () => void;
  onFechar: () => void;
}) {
  const { robo } = cartao;
  const nome = NOME[robo];
  const idTitulo = useId();
  const idRodadas = useId();
  const caixa = useRef<HTMLElement>(null);
  const rodadas = leitura?.rodadas;

  useEffect(() => caixa.current?.focus(), [robo]);

  useEffect(() => {
    const aoTeclar = (evento: KeyboardEvent) => {
      // A janela de disparo aberta por cima cuida do próprio Esc.
      if (evento.key !== 'Escape' || evento.defaultPrevented || document.querySelector('dialog[open]')) return;
      onFechar();
    };
    window.addEventListener('keydown', aoTeclar);
    return () => window.removeEventListener('keydown', aoTeclar);
  }, [onFechar]);

  return (
    <section
      ref={caixa}
      role="dialog"
      aria-labelledby={idTitulo}
      tabIndex={-1}
      className={`est-ficha robo-cor-${robo}`}
    >
      <button type="button" className="btn btn-secondary est-fechar" onClick={onFechar}>
        Fechar
      </button>
      <CartaoRobo
        cartao={cartao}
        leitura={leitura}
        envio={envio}
        catalogo={catalogo}
        gestor={gestor}
        modo="ficha"
        idTitulo={idTitulo}
        onDisparar={onDisparar}
        acoesExtras={
          SEGURADORAS.includes(robo) ? (
            <LinkPipeline
              robo={robo}
              etapa="falta_dado"
              className="btn btn-secondary"
              rotulo={`Ver pedidos de ${nome}`}
            >
              Ver pedidos
            </LinkPipeline>
          ) : null
        }
      />
      <div className="est-rodadas">
        <h3 id={idRodadas}>Últimas rodadas</h3>
        {rodadas === null ? (
          <div className="alert alert-error">
            <span>Não foi possível carregar as rodadas.</span>
            <button type="button" className="btn btn-secondary" onClick={onRecarregar}>
              Tentar de novo
            </button>
          </div>
        ) : !rodadas?.length ? (
          <p className="robo-sub">Ainda não há rodada registrada.</p>
        ) : (
          <ul aria-labelledby={idRodadas}>
            {rodadas.slice(0, 3).map((rodada) => {
              const motivo = resolverMotivo(rodada, {}, catalogo);
              return (
                <li key={rodada.id}>
                  <span className="est-rodada-topo">
                    <strong>{quando(rodada.terminada_em)}</strong>
                    <ChipResultado resultado={rodada.resultado} />
                  </span>
                  <span className="robo-sub">{fraseRodada(rodada)}</span>
                  {motivo ? (
                    <span className="robo-sub">
                      <strong>Por quê:</strong> {motivo.titulo.replace(/\.$/, '')}.{' '}
                      <strong>O que fazer:</strong> {motivo.acao}
                    </span>
                  ) : null}
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </section>
  );
}
