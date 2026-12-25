import type { components } from '../api/schema';

export type Elemento = components['schemas']['ElementoProvavel'];

const TIPO: Record<Elemento['tipo'], string> = {
  botao: 'botão',
  link: 'link',
  campo: 'campo',
  lista: 'lista',
  marcacao: 'caixa de marcação',
  arquivo: 'campo de arquivo',
};

/** Spec 048, regra 6: a IA só aponta. O texto nunca manda clicar. */
export function ElementoProvavel({ elemento }: { elemento?: Elemento | null }) {
  if (!elemento) return null;
  return (
    <p>
      <strong>
        Provável: {TIPO[elemento.tipo]} «{elemento.nome}»
      </strong>
      . Confira no portal antes de clicar{elemento.alerta_envio ? ': pode enviar a proposta' : ''}.
    </p>
  );
}
