export function formatarNomeCorretora(
  nome: string,
  nomeBradesco?: string | null,
): string {
  const bradesco = nomeBradesco?.trim();
  if (!bradesco) return nome;
  return `${nome} (Bradesco: ${bradesco})`;
}

interface NomeCorretoraProps {
  nome: string;
  nomeBradesco?: string | null;
  className?: string;
}

export function NomeCorretora({ nome, nomeBradesco, className }: NomeCorretoraProps) {
  const bradesco = nomeBradesco?.trim();
  const rootClass = className ? `corretora-nome ${className}` : 'corretora-nome';
  const texto = formatarNomeCorretora(nome, bradesco);

  return (
    <span className={rootClass} title={bradesco ? texto : undefined}>
      {texto}
    </span>
  );
}
