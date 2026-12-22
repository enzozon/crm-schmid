# Produção MAPFRE

## Posição acumulada da assessoria

O gestor envia agregados de uma competência por vez. O campo `inicio` é o primeiro dia do mês e `fim` é a data de corte inclusiva. O escopo desta primeira etapa é **Todos**. Valores têm unidade BRL em centavos inteiros. Arquivos de produção e identificadores dos segurados ficam no ambiente do bot.

### POST /producao/mapfre/coletas

Exige sessão de gestor. Use um UUID por execução. Uma nova tentativa de transporte reaproveita esse UUID e o mesmo conteúdo. Uma nova execução gera outro UUID e informa quando o bot coletou os dados. O CRM retorna o pacote registrado. O mesmo UUID com outro conteúdo retorna **409**. Um pacote inválido retorna **422**.

Exemplo fictício de coleta parcial com uma proposta pendente:

```json
{
  "versao": 1,
  "escopo": "todos",
  "execucao_id": "39a8bd2d-734c-48b1-82e0-2f3376a96c1e",
  "coletado_em": "2026-02-18T18:00:00Z",
  "estado": "parcial",
  "inicio": "2026-02-01",
  "fim": "2026-02-18",
  "propostas_portal": 3,
  "linhas_verificadas": 2,
  "fora_periodo": 0,
  "apolices_distintas": 2,
  "premio_liquido_centavos": 175000,
  "dias": {
    "2026-02-09": {"emissoes": 2, "premio_liquido_centavos": 175000}
  }
}
```

Para **completa**, a classificação exige que o bot tenha verificado todas as propostas do portal e confirmado o recorte e a cobertura. No exemplo, verificar 2 das 3 propostas só permite registrar a posição como parcial. O comando atual do bot retorna agregados de conferência e precisa de uma etapa de entrega que acrescente versão, identificador da execução, escopo, horário, contagem do portal e estado de completude verificado.

### GET /producao/mapfre

Exige sessão de gestor ou administrativo. Use `competencia=AAAA-MM-01` (obrigatório). O resultado traz `oficial` e `ultima_tentativa`, ambos no formato do pacote. A posição oficial usa o maior corte completo e, se houver empate, o horário de coleta mais recente. A última tentativa usa o horário de coleta. Um campo é nulo quando ainda não houver coleta correspondente.

As telas devem exibir os totais de `oficial`. Se `ultima_tentativa.estado` for `parcial`, podem informar a pendência sem trocar a fonte do indicador.
