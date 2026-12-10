# Spec 021c — C3 · Presença, banco de horas e fechamento

Rascunho crítico da #33 · Codex · 09/12/2026. Usa os vínculos da C1, após C2 na fila. Executor CRM responde pelo registro e Claude pelas três telas de Ponto.

## Entrega

- Cada batida exige confirmação e usa o relógio do banco em America/Sao_Paulo. Sequência: entrada, saída para almoço, volta do almoço e saída da empresa. Data de trabalho é a da entrada. Jornada aberta impede outra entrada. Permitir encerrar ponto legado aberto com a regra de almoço de sua criação.
- Serializar escritas por membro. Na mesma transação conferir a versão esperada e registrar evento com versão resultante, origem, antes/depois e ator autenticado. Deduplicar por (ator, request_id) inclusive entre abas: repetição idêntica recupera o resultado antes de rejeitar versão antiga; reuso com outra operação ou atualização concorrente obsoleta retorna conflito.
- Somente editor lança dia manual ou corrige horário com justificativa de 1 a 500 caracteres. Rejeitar futuro, sobreposição, sequência impossível, correção sem mudança e duplicidade por membro/dia. Preservar data real de saída no dia seguinte.
- Banco semanal usa dias fechados menos almoço (intervalo real ou 1h de fallback). Contar trabalho no fim de semana. Dias úteis sem batida ficam visíveis. Na semana corrente mostrar quanto falta e incorporar saldo à abertura da segunda seguinte. Meta cheia de 42h; na semana inicial de 01/12/2026, 4/5 equivalem a 33h36. Aplicar proporção pelos dias úteis a partir da maior data entre início do programa e active_from da pessoa. Zero débito anterior.
- Exportar XLSX de mês/ano no escopo de leitura do usuário. Distinguir batida, carga administrativa e jornada de referência. Esta só aparece onde falta ponto real e não entra no saldo.
- Após fim do mês, editor envia espelho individual com jornadas e saldo das semanas cujo domingo pertence ao mês. Exigir registros e nenhuma jornada considerada aberta. A pessoa lê e aceita a revisão pela sessão CRM sem 2FA adicional. Guardar ator, instantes, documento e revisão. Envio repetido sem alteração material mantém revisão. Correção material pede novo envio e aceite; o mês seguinte continua operando.
- Usar projeção explícita de negócio para comparação de revisões. Aplicar a retenção e anonimização da [021](021-metas-e-ponto.md) aos registros e documentos vinculados.

## Critério de pronto

Testar duas abas com retry, participante futuro ou de início no sábado, virada domingo/segunda, turno entre meses, ausência de almoço, ajuste após aceite, mudança estrutural sem impacto e exportação de outro titular recusada. Confirmar que API, Excel e espelho exibem horários e saldos coerentes. Aceite indevido por editor, gestor ou outro tenant é recusado. Testar o vencimento da retenção com dados fictícios.
