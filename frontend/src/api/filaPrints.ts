// Cada print ocupa uma conexão do banco (o registro de quem abriu é gravado antes de a imagem sair).
// Pedir todos juntos esgota as conexões da API, então as galerias dividem estas vagas.
const VAGAS = 4;
let ativos = 0;
const espera: (() => void)[] = [];

export async function naFilaDePrints<T>(tarefa: () => Promise<T>, signal?: AbortSignal): Promise<T> {
  if (ativos < VAGAS) ativos += 1;
  else await new Promise<void>((vez) => espera.push(vez)); // recebe a vaga de quem terminou
  try {
    signal?.throwIfAborted();
    return await tarefa();
  } finally {
    const proximo = espera.shift();
    if (proximo) proximo();
    else ativos -= 1;
  }
}
