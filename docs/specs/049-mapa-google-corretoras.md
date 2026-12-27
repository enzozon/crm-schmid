# Spec 049 — Mapa das corretoras com Google Maps

- **Status:** aprovada nas decisões do pedido de 22/12/2026; publicar espera o ok do Enzo (migração, RLS e risco de termos)
- **Issue:** #454
- **Tamanho (/maestro):** crítica
- **Autor / data:** maestro — 2026-12-22
- **Altera a spec 041:** deixa de ser só por município, passa a usar um serviço externo no navegador e lista todas as corretoras. Regras de total, crescimento, responsável, visibilidade e nome da 041 continuam valendo.

## Objetivo
Ver onde a produção acontece, corretora por corretora, num mapa familiar, com o ranking completo ao lado.

## Regras de negócio
1. O mapa Google é o padrão da aba Regiões. O 3D atual vira o modo apresentação.
2. **Ranking:** todas as corretoras visíveis, com posição na região e no geral, produção, % da meta e crescimento. Sem dado, "—".
3. Clicar na corretora leva o mapa até ela e abre a ficha.
4. Corretora de outro estado fica no grupo "Fora do ES". Sem localização, continua no ranking com aviso.
5. **Comercial:** recebe só a própria carteira. A posição vem calculada do servidor, só como número: sem o total de corretoras e sem nome ou valor das vizinhas.
6. Os totais batem com a Visão Geral pelas invariantes da 041.
7. **Localização:** vem do CNEFE do IBGE (Censo 2022, ES), processada no computador do CRM. O CRM não chama serviço de geocodificação.
   - **CNPJ:** endereço exato.
   - **Origem (26/12/2026):** rua, número e CEP vêm sempre da mesma fonte: o cadastro, se tiver rua; senão, a Receita. O cadastro nunca é sobrescrito. Se a cidade do cadastro difere da cidade da Receita, a rua do cadastro não é usada.
   - **CPF:** só o centro da localidade. O ponto exato nunca é gravado nem aparece em log.
8. **Níveis de precisão:** (1) CEP, rua e número; (2) rua e número no município; (3) mesma rua; (4) localidade; (5) município. Os níveis 1 e 2 são "exatos" e os demais aparecem como "aproximado". CPF começa no 4.
   - **CEP único (27/12/2026, proposta, não publicada):** a posição vira exata (nível 2) só quando rua, número e bairro da mesma origem batem com o CNEFE, com coordenada medida (NV 1 ou 2). O ponto não muda. Sem o bairro confirmado, continua no nível 3. CPF fica fora.
   - **Trecho da rua (27/12/2026, proposta, não publicada):** CNPJ cujo número o arquivo não tem vai para o trecho entre o número menor e o maior mais próximos, com coordenada medida (NV 1 ou 2), no mesmo CEP (não único) e na mesma rua, se os dois diferem em até 200 números e ficam a até cerca de 200 m um do outro. O ponto é a interpolação pelo número. Continua no nível 3, "aproximado", nunca exata. Só esta, entre as de nível 3, é marcada (`trecho`) e ganha pino **vazado** (só o contorno, na cor do responsável), com o texto "número aproximado" no cartão, no ranking, no nome acessível e na legenda; sai da lista "Sem endereço exato" e tem parcela própria na conta com a Visão Geral.
9. Mudou endereço (do cadastro ou da Receita) ou tipo de pessoa → a coordenada antiga é apagada e recalculada na próxima conferência semanal da Receita, se ligada. Anonimizou → é apagada na mesma transação.
10. **Google:** uma única instância do mapa por sessão da tela. Trocar filtro, aba, calor ou pino não abre outra.
11. **Limite:** 300 aberturas por dia na cota do Google e um contador no CRM. A API não avisa de forma documentada quando a cota acaba, por isso o contador decide antes.
12. Sem cota, chave, internet ou placa gráfica compatível, a tela abre o 3D e diz o motivo.
13. O Google e o 3D **nunca aparecem juntos**: os termos proíbem usar o mapa do Google com outro mapa ao lado. Logo e créditos ficam sempre visíveis, inclusive no celular.
14. O CRM não manda ao Google nome, endereço, documento nem produção. Calor e pinos são desenhados no navegador. O Google recebe o IP de quem usa e a área olhada.
15. O calor abre em Áreas por bairro, com a Mancha como opção (decisão do Enzo, 26/12/2026). A Mancha usa a deck.gl, com peso normalizado a partir de R$.
16. **CSP:** só os domínios exigidos na documentação do Google, só na SPA. `'unsafe-inline'` em script não entra. `'unsafe-eval'` só se o teste provar que é necessário, e nesse caso volta para decisão.
17. Os termos de uso e a política de privacidade do CRM passam a citar o Google Maps.

## Abordagens
- **Escolhida:** Google Maps para o fundo, deck.gl para calor e pinos, CNEFE para a posição.
- Geocodificação do Google: enviaria endereço e só permite guardar 30 dias.
- Mapa livre (MapLibre) para tudo: sem custo nem chave, mas não é o que foi pedido. Continua como reserva.

## Modelo de dados
| Tabela | Campo | Tipo | Observação |
|---|---|---|---|
| corretor_localizacao | corretor_id, tenant_id | uuid | um por corretor; RLS com o mesmo filtro da corretora |
| | latitude, longitude | numeric | |
| | precisao | smallint 1 a 5 | restrição: CPF só com 4 ou 5 |
| | trecho | boolean, padrão falso | ponto no trecho da rua (migração 0123); só com precisão 3 |
| | endereco_hash | text | detecta mudança sem repetir o endereço |
| | calculado_em | timestamptz | |
| corretores | logradouro_receita, numero_receita, cep_receita | text | só CNPJ, gravados pela conferência da Receita; o gatilho os esvazia se virar CPF, trocar de documento ou for anonimizada |
| mapa_aberturas | tenant_id, dia, total | | contador da regra 11, incremento atômico |

O arquivo do IBGE fica fora do repositório e do banco. Migração reversível; aplicar em produção espera o ok do Enzo.

## Contrato da API
| Método | Rota | Permissão | Response |
|---|---|---|---|
| GET | regiões da produção (existente) | a atual | acrescenta a lista completa, posições, coordenada, precisão, `trecho`, `endereco`, `bairro` e `falta` |
| POST | abertura do mapa | quem vê a aba | `{pode_abrir, motivo}` e a chave pública do navegador só quando pode |

- `lat` e `lng` são nulas quando só se sabe o município (precisão 5).
- `endereco`: rua, número e bairro, só de CNPJ; em CPF é sempre nulo. `bairro` vale para os dois.
- `falta`: `cidade`, `rua`, `numero`, `rua_nao_achada` ou `cpf`. Nulo na posição exata e em "Fora do ES". `cidade` inclui a cidade do cadastro diferente da cidade da Receita. `rua_nao_achada` é quem tem rua e número, mas o arquivo do IBGE não confirmou o ponto, ou ele ainda não foi calculado.

## Comando de localização
`crm localizar-corretoras --arquivo <csv do IBGE>` simula e mostra **só contagens**: exatas, aproximadas por nível e sem localização. `--gravar` salva. O Enzo roda com os dados reais e vê o resultado antes da publicação. Nenhum nome, documento ou endereço sai na tela ou no log.

O resultado também conta, em cada nível aproximado, o motivo (`sem_rua`, `sem_numero`, `rua_nao_achada`, `numero_nao_achado`, `cep_unico`, `cidade_diverge`, `cpf`) e, por origem do endereço, quantas ficaram exatas. Traz ainda `no_trecho_da_rua` (quantas a regra do trecho posicionou), `promovidas_no_cep_unico` (quantas o bairro tornou exatas) e `posicoes_que_mudariam` (quantas posições ficariam diferentes das gravadas, incluindo novas e removidas).

**Recalcular sozinho:** com `CNEFE_ARQUIVO` definido, a conferência semanal da Receita termina recalculando, se houver corretora do ES sem posição ou com endereço mudado. Desligado por padrão. Sem o arquivo, avisa uma vez e não falha.

## Telas
- **Computador:** busca, Bradesco ou Justos, mês ou ano, região e ranking à esquerda; mapa à direita com Calor, Pinos e 3D.
- **Celular:** a lista vira painel inferior, sem cobrir os créditos do Google.
- Justos fica desativada até a frente F7.
- Teclado e leitor de tela usam o ranking; o mapa não é o único caminho.

## Casos de borda
- Endereços iguais → pinos agrupados com a quantidade.
- CEP único de cidade pequena não conta como exato sem o bairro confirmado.
- Mapa perde o contexto gráfico → vai para o 3D com aviso.
- Contador indisponível → não abre o Google.

## Dados pessoais envolvidos
Endereço e posição de corretora. CPF nunca com ponto exato. Acesso pela RLS da corretora, apagado na anonimização.

## Limites conhecidos
- **Contador por inquilino:** a cota de 300 aberturas do Google é do projeto todo, mas o contador é de cada inquilino. Com um só inquilino dá no mesmo. Antes de entrar um segundo, o contador precisa ser global.
- **Posição em outra região (risco aceito):** o comercial pode trocar a cidade de uma corretora da própria carteira e ver a posição que ela teria em outra região. Recebe só o número, sem nome, valor ou total das vizinhas.

## Critérios de aceite
- Soma do ranking, com "Fora do ES" e "sem localização", igual à Visão Geral.
- Comercial não recebe linha, nome, valor nem coordenada fora da carteira, testado na API.
- CPF com endereço completo grava só a localidade; o banco recusa precisão 1 a 3 para CPF.
- Vinte trocas de filtro e aba geram uma abertura.
- Com 300 aberturas, sem chave ou sem rede, abre o 3D com aviso.
- As requisições ao Google, inspecionadas no teste, não têm nome, endereço nem valor.
- O comando imprime só contagens.

## Entregas
1. **a:** tabela, comando de localização e API com ranking completo.
2. **b:** tela com Google Maps, calor, pinos e reserva 3D.
3. **c:** CSP, termos e política. Publica junto com a b.

## Notas da entrega b e c (24/12/2026)
- Mapa em modo raster, sem Map ID: a API só entrega a chave. O calor e os pinos usam a deck.gl em canvas próprio.
- `'unsafe-eval'` não foi preciso: o script real do Google, sem chave, abriu com a CSP do Caddyfile e sem violação. Repetir com a chave.
- Em script, a CSP libera só `maps.googleapis.com` e `maps.gstatic.com`, mais estreito que a lista do Google.
- Sem placa gráfica, o 3D também não abre: a tela mostra o motivo e fica o ranking.
- Os termos do CRM ficam em `/termos`, sem login.

## Fora do escopo
- Rotas, Street View, busca de lugares e localização do usuário.
- Produção da Justos por corretora (F7).

Fontes: documentação e termos do Google Maps Platform e IBGE, CNEFE, Censo 2022, consultados em 22/12/2026.
