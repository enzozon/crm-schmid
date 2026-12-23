import { useEffect, useId, useRef, type ReactNode } from 'react';
import { SEGURADORAS, type Cartao, type Catalogo, type Fonte, type LeituraRobo, type NomeRobo } from './api';
import { CartaoFonte } from './CartaoFonte';
import { CartaoRobo } from './CartaoRobo';
import { ChipResultado } from './Chips';
import type { Envio } from './disparo';
import { LinkPipeline } from './NavegacaoRobos';
import { fraseRodada, NOME, quando, resolverMotivo } from './robosUtils';

/** Painel ao lado da cena. Não prende o foco: a cena segue clicável. */
function CaixaFicha({
  id,
  idTitulo,
  onFechar,
  children,
}: {
  id: string;
  idTitulo: string;
  onFechar: () => void;
  children: ReactNode;
}) {
  const caixa = useRef<HTMLElement>(null);

  useEffect(() => caixa.current?.focus(), [id]);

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
      className={`est-ficha robo-cor-${id}`}
    >
      <button type="button" className="btn btn-secondary est-fechar" onClick={onFechar}>
        Fechar
      </button>
      {children}
    </section>
  );
}

export function FichaFonte({ fonte, recem, onFechar }: { fonte: Fonte; recem: boolean; onFechar: () => void }) {
  const idTitulo = useId();
  return (
    <CaixaFicha id={fonte.id} idTitulo={idTitulo} onFechar={onFechar}>
      <CartaoFonte fonte={fonte} recem={recem} idTitulo={idTitulo} ficha />
    </CaixaFicha>
  );
}

/** Tudo do cartão do Painel, mais as 3 últimas rodadas. */
export function FichaRobo({
  cartao,
  leitura,
  envio,
  catalogo,
  gestor,
  recem,
  onDisparar,
  onRecarregar,
  onFechar,
}: {
  cartao: Cartao;
  leitura?: LeituraRobo;
  envio?: Envio;
  catalogo: Catalogo;
  gestor: boolean;
  recem: boolean;
  onDisparar: (robo: NomeRobo) => void;
  onRecarregar: () => void;
  onFechar: () => void;
}) {
  const { robo } = cartao;
  const nome = NOME[robo];
  const idTitulo = useId();
  const idRodadas = useId();
  const rodadas = leitura?.rodadas;

  return (
    <CaixaFicha id={robo} idTitulo={idTitulo} onFechar={onFechar}>
      <CartaoRobo
        recem={recem}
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
    </CaixaFicha>
  );
}
