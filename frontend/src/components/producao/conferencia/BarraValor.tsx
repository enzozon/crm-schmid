import { BarraValor as Barra } from '../../comum/BarraValor';
import { formatarCurto } from '../../../utils/producaoFormat';
import { centavos, frase, notaDaLinha, reais, type Seguradora } from './textos';

const ESTADOS = [
  { id: 'ok', rotulo: 'Bate' },
  { id: 'ruim', rotulo: 'Não bate' },
  { id: 'espera', rotulo: 'Falta conferir' },
] as const;
const TOM = { bate: 'ok', nao_bate: 'ruim', falta_conferir: 'espera', fora: 'fora' } as const;

const diaMes = (iso: string) => iso.slice(0, 10).split('-').reverse().slice(0, 2).join('/');

function detalheDaSeguradora(s: Seguradora): string | undefined {
  if (s.estado === 'nao_bate') {
    const diff = frase(s);
    const maiuscula = diff.charAt(0).toUpperCase() + diff.slice(1);
    return s.dados_ate ? `${maiuscula} · dados até ${diaMes(s.dados_ate)}` : `${maiuscula} · sem data`;
  }
  if (s.dados_ate) return `Dados até ${diaMes(s.dados_ate)}`;
  if (s.estado === 'fora') return notaDaLinha(s);
  const nota = notaDaLinha(s);
  return nota ? `${nota.replace(/\.$/, '')} · sem data` : 'Sem data';
}

export function BarraValor({
  seguradoras,
  centro,
  cabecalho,
}: {
  seguradoras: Seguradora[] | null;
  centro?: { valor: string; rotulo?: string };
  cabecalho?: string;
}) {
  const itens = (seguradoras ?? []).map((s) => {
    const valor = centavos(s.valor) ?? 0;
    return {
      id: s.seguradora,
      nome: s.nome,
      estado: TOM[s.estado],
      valor,
      texto: reais(valor),
      detalhe: detalheDaSeguradora(s),
    };
  });
  const totalPositivo = itens.reduce((acc, item) => acc + (item.estado !== 'fora' && item.valor > 0 ? item.valor : 0), 0);
  const resumoCentro =
    centro ?? (totalPositivo > 0 ? { valor: formatarCurto(totalPositivo / 100), rotulo: 'total lido' } : undefined);

  return (
    <Barra
      itens={itens}
      estados={ESTADOS}
      titulo="Valor por seguradora"
      coluna="Seguradora"
      centro={resumoCentro}
      cabecalho={cabecalho}
    />
  );
}
