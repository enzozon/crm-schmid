import { useEffect, useState, type ReactNode } from 'react';
import { AppShell } from '../../AppShell';
import { ProducaoSubnav } from '../ProducaoSubnav';
import { lerConfiguracao } from '../../../pages/metas/api';

export function JustosCorretorasLayout({ children }: { children: ReactNode }) {
  const [editor, setEditor] = useState(false);

  useEffect(() => {
    const controle = new AbortController();
    lerConfiguracao(controle.signal).then((config) => {
      if (!controle.signal.aborted) setEditor(config.editor);
    }).catch(() => {
      // A configuração só controla a aba Configurar.
    });
    return () => controle.abort();
  }, []);

  return (
    <AppShell sectionTitle="Justos" sectionParent={{ to: '/producao', label: 'Produção' }}>
      <ProducaoSubnav editorJustos={editor} />
      {children}
    </AppShell>
  );
}
