# Spec 021d — C4 · Importação do dump e corte

Rascunho crítico da #33 · Codex · 09/12/2026. Depende de C1–C3 homologadas. Somente Claude ou maestro manipula o dump real. Enzo fornece o arquivo, autoriza a troca e desliga o Supabase ao final.

## Ensaio

1. Exercitar o importador em base isolada com dados fictícios e acesso restrito. No início de C4, solicitar ao Enzo o dump se ausente em armazenamento privado fora do Git (por exemplo, ~/dados/metas/). Proibir dados reais em fixture, teste, log, commit, PR, issue ou instrução a outro executor.
2. Restaurar cópia privada isolada, verificar integridade e inventariar esquema real e dependências. Conferir definições finais de intervalo, referência, banco semanal e espelho (012–015), sem reaplicar SQL manual pelo simples fato de faltar o ledger.
3. Validar mapa explícito de perfil/código e UUID de Auth para usuário CRM do mesmo tenant, inclusive inativos. Resolver actor_user, requested_by e signed_by sem atribuir eventos à conta do importador. Identidade ausente ou ambígua impede publicação. Não migrar senhas ou sessões Supabase.
4. Importar configuração e vigências, metas, desafios, atividades, vendas e leituras completas; em seguida pontos, eventos, jornadas de referência, cargas administrativas e recibos de todas as revisões. Preservar UUIDs de registros e eventos, ordem, instantes, atores e chaves compostas. Conservar o documento original aceito imutável, com vínculo separado à identidade CRM e sem recalcular sua assinatura ou seu conteúdo.
5. Carregar em área isolada. Repetição do mesmo dump mantém IDs, contagens e totais; registro conflitante aborta a promoção. Comparar origem e destino por competência e titular: contagem/centavos de vendas por seguradora, leituras e totais por corte/produto, segundos de saldo por semana, contagens/revisões/estado e integridade dos documentos aceitos. Conferir referência, carga administrativa e eventos separadamente. Documentar diferenças esperadas da correção de active_from no saldo derivado; manter recibos históricos íntegros. Divergência sem explicação bloqueia o corte.

## Corte e recuperação

Escolher dia útil diferente do dia 1. O legado fica no ar e operacional até C4. Verificar ausência de ponto aberto e de espelho pendente, suspender escritas na origem, repetir as verificações e obter cópia final consistente. Se uma condição falhar, manter o legado como autoridade e remarcar. Fazer backup restaurável do destino, repetir importação e conciliação final antes de habilitar escritas no CRM.

Se a validação falhar antes da abertura do CRM, descartar a carga isolada e devolver a escrita à origem. Depois da abertura, congelar a escrita afetada, preservar operações feitas no CRM e reconciliá-las antes de qualquer retorno autorizado. Evitar duas fontes graváveis. Validar por papel os indicadores, a marcação e a leitura de um recibo. Manter o Supabase somente leitura por 30 dias, depois Enzo desliga.

**Pronto quando** o ensaio de restauração, repetição do importador e comparação final passarem, Enzo aceitar o corte e houver responsáveis e data para o desligamento. Registrar apenas estado da conferência e divergências resolvidas sem conteúdo pessoal.
