import { useEffect, useState } from 'react';
import { naFilaDePrints } from '../../api/filaPrints';
import { ModalDialog } from '../../components/ModalDialog';
import { lerPrint } from './api';

// Spec 024: prints que o robô tirou da página da seguradora já preenchida, para conferir
// junto da tabela antes de "Confirmar envio"; na revisão manual, os da falha.
const ROTULO: Record<string, string> = {
  documento: 'Documento',
  empresa: 'Empresa e contatos',
  fiscal_bancario: 'Fiscal e bancário',
  final: 'Tela final, antes de "Finalizar"',
  falha: 'Tela no momento da falha',
  parada: 'Motivo da parada',
};

// Montado com key={execucaoId}: outra execução recomeça do zero.
export function PrintsPrevia({
  execucaoId,
  prints,
  titulo = 'Prints da página da seguradora já preenchida (clique para ampliar)',
  rotuloSecao = 'Prints da prévia',
  roboNome,
  situacao,
}: {
  execucaoId: string;
  prints: string[];
  titulo?: string;
  rotuloSecao?: string;
  roboNome?: string;
  situacao?: string;
}) {
  const [urls, setUrls] = useState<(string | null | undefined)[]>([]);
  const [aberto, setAberto] = useState<number | null>(null);
  const total = prints.length;

  useEffect(() => {
    const controller = new AbortController();
    const criadas: string[] = [];
    Array.from({ length: total }, (_, i) =>
      naFilaDePrints(() => lerPrint(execucaoId, i + 1, controller.signal), controller.signal)
        .then((blob) => {
          if (controller.signal.aborted) return null; // desmontou: nada a revogar depois
          const url = URL.createObjectURL(blob);
          criadas.push(url);
          return url;
        })
        .catch(() => null)
        .then((url) => {
          if (controller.signal.aborted) return;
          setUrls((atual) => {
            const novo = [...atual];
            novo[i] = url;
            return novo;
          });
        }),
    );
    return () => {
      controller.abort();
      criadas.forEach((url) => URL.revokeObjectURL(url));
    };
  }, [execucaoId, total]);

  const rotulo = (i: number) => {
    const nome = prints[i] ?? '';
    const titulo = ROTULO[nome] ?? nome;
    return nome === 'parada' ? titulo : `Etapa ${i + 1} · ${titulo}`;
  };
  const urlAberta = aberto === null ? null : urls[aberto];

  return (
    <section aria-label={rotuloSecao}>
      <p className="cad-sub">{titulo}</p>
      <ul className="cad-prints">
        {prints.map((nome, i) => (
          <li key={`${i}-${nome}`}>
            {urls[i] ? (
              <button type="button" className="cad-print" onClick={() => setAberto(i)}>
                <img
                  src={urls[i] ?? undefined}
                  alt={
                    roboNome
                      ? `Print da etapa ${i + 1} do robô ${roboNome}${situacao ? ` (${situacao})` : ''}`
                      : `Etapa ${i + 1}`
                  }
                />
                <span className="cad-sub">{rotulo(i)}</span>
              </button>
            ) : (
              <span className="cad-sub" role={urls[i] === null ? 'alert' : 'status'}>
                {rotulo(i)}: {urls[i] === null ? 'print indisponível' : 'carregando…'}
              </span>
            )}
          </li>
        ))}
      </ul>
      <ModalDialog
        open={aberto !== null && Boolean(urlAberta)}
        title={aberto === null ? '' : rotulo(aberto)}
        size="wide"
        onClose={() => setAberto(null)}
      >
        {aberto !== null && urlAberta ? (
          <img className="cad-print-grande" src={urlAberta} alt={`Etapa ${aberto + 1}`} />
        ) : null}
      </ModalDialog>
    </section>
  );
}
