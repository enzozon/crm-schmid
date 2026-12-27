import { BarraValor as Barra } from '../../comum/BarraValor';
import { centavos, reais, type Seguradora } from './textos';

const ESTADOS = [
  { id: 'ok', rotulo: 'Bate' },
  { id: 'ruim', rotulo: 'Não bate' },
  { id: 'espera', rotulo: 'Falta conferir' },
] as const;
const TOM = { bate: 'ok', nao_bate: 'ruim', falta_conferir: 'espera', fora: 'fora' } as const;

export function BarraValor({ seguradoras }: { seguradoras: Seguradora[] | null }) {
  const itens = (seguradoras ?? []).map((s) => {
    const valor = centavos(s.valor) ?? 0;
    return { id: s.seguradora, nome: s.nome, estado: TOM[s.estado], valor, texto: reais(valor) };
  });
  return <Barra itens={itens} estados={ESTADOS} titulo="Valor por seguradora" coluna="Seguradora" />;
}
