# Revisão React do frontend

| Regra | Onde | Aplicada |
| --- | --- | --- |
| `rendering-hoist-jsx` | `App.tsx`, cabeçalho estático extraído do componente | Sim |
| `client-swr-dedup` | `App.tsx`, consulta de saúde. Avaliar deduplicação se surgirem outros consumidores | Não |
| `rendering-resource-hints` | `index.html`, fontes já usam `preconnect`. Logo local de 6,5 kB segue com carregamento padrão | Não |
| `bundle-dynamic-imports` | `main.tsx` e `App.tsx`, a única tela é pequena e faz parte do carregamento inicial | Não |
