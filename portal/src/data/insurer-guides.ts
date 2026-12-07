export const coverageFilters = [
  { value: "all", label: "Todos" },
  { value: "auto", label: "Veículos" },
  { value: "home", label: "Residencial e condomínio" },
  { value: "business", label: "Empresas e RC" },
  { value: "life", label: "Vida e odonto" },
  { value: "guarantee", label: "Garantia e fiança" },
  { value: "specialty", label: "Riscos especializados" },
] as const;

export type CoverageFilter = (typeof coverageFilters)[number]["value"];
export type InsurerGuide = {
  categories: readonly Exclude<CoverageFilter, "all">[];
  vehicleNote?: string;
  example: { title: string; text: string };
  preparation: readonly string[];
  source: { label: string; url: string };
};

export const insurerGuides = {
  zurich: {
    categories: ["auto", "home", "business", "life", "guarantee", "specialty"],
    vehicleNote: "Carros e motos. O Zurich Moto informa aceitação para scooters e motocicletas a partir de 500 cilindradas. Para caminhões, consulte a Schmid sobre o enquadramento na solução de frotas.",
    example: { title: "Seguro residencial", text: "O produto distingue a proteção básica contra incêndio, raio e explosão de opções como danos elétricos e roubo de bens. Há também serviços de assistência para emergências domésticas." },
    preparation: ["Tipo do imóvel, cidade e se é próprio ou alugado.", "Se deseja proteger a estrutura, os bens ou ambos.", "Coberturas e assistências que gostaria de comparar."],
    source: { label: "Seguro residencial Zurich", url: "https://www.zurich.com.br/seguros-para-voce/imoveis/residencia" },
  },
  sompo: {
    categories: ["business", "guarantee", "specialty"],
    example: { title: "Empresarial para PME e grandes riscos", text: "A Sompo apresenta opções para comércio, serviços e indústria. O produto para PME tem serviços de assistência, e o de grandes riscos é voltado a operações que demandam proteção mais ampla." },
    preparation: ["Atividade e porte da empresa.", "Local de operação e bens ou equipamentos a proteger.", "Riscos prioritários, como danos elétricos ou paralisação."],
    source: { label: "Seguro empresarial Sompo", url: "https://sompo.com.br/produto/sompo-seguro-empresarial" },
  },
  pottencial: {
    categories: ["home", "guarantee", "specialty"],
    example: { title: "Garantia de obrigações contratuais", text: "O portfólio separa modalidades conforme a obrigação. Há, por exemplo, garantias vinculadas à execução de obras, ao fornecimento e a demandas judiciais." },
    preparation: ["Finalidade e tipo de obrigação previstos no contrato ou edital.", "Valor da garantia e período exigido.", "Modalidade que o contratante solicitou, se já estiver definida."],
    source: { label: "Modalidades de garantia da Pottencial", url: "https://pottencial.com.br/seguro-garantia/" },
  },
  excelsior: {
    categories: ["business", "guarantee", "specialty"],
    example: { title: "Equipamentos Plus", text: "A Excelsior reúne opções para equipamentos usados em atividades profissionais. Vale verificar o tipo de bem e se a operação precisa de proteção para danos ao equipamento ou de responsabilidade civil." },
    preparation: ["Tipo, uso e valor aproximado dos equipamentos.", "Local de operação e se o equipamento é móvel.", "Riscos a analisar e eventual locação a terceiros."],
    source: { label: "Equipamentos Plus da Excelsior", url: "https://www.excelsiorseguros.com.br/seguros/maquinas-e-equipamentos/equipamentos-plus/" },
  },
  axa: {
    categories: ["auto", "business", "life", "guarantee", "specialty"],
    example: { title: "Transporte, obras e responsabilidade", text: "No portfólio empresarial, a AXA separa transporte de cargas para transportadoras e embarcadores. Também apresenta opções específicas para obras, riscos cibernéticos e diferentes tipos de responsabilidade civil." },
    preparation: ["Atividade da empresa e o que precisa proteger.", "Para cargas, papel da empresa, mercadoria e rotas habituais.", "Para obras ou frota, tipo de operação, porte e vigência desejada."],
    source: { label: "Seguros empresariais da AXA", url: "https://axa.com.br/seguros/para-empresas" },
  },
  ezze: {
    categories: ["auto", "home", "business", "guarantee"],
    example: { title: "Empresarial para pequenas e médias empresas", text: "O produto de PME traz opções para o patrimônio empresarial, como danos elétricos e roubo ou furto qualificado, além de um pacote de assistência." },
    preparation: ["Ramo da atividade e localização do estabelecimento.", "Valores aproximados de estoque, máquinas e outros bens.", "Eventos que mais preocupam e serviços de assistência de interesse."],
    source: { label: "Seguro empresarial PME da Ezze", url: "https://ezzeseguros.com.br/seguro/empresarial-pme/" },
  },
  metlife: {
    categories: ["life"],
    example: { title: "Proteção para a família e opções em vida", text: "A MetLife detalha opções de vida individual e coberturas que podem ser usadas em vida, conforme o plano. É possível avaliar acidentes pessoais e odontológico separadamente." },
    preparation: ["Se a proteção é individual, familiar ou para uma equipe.", "Objetivo principal, como proteção financeira da família ou benefício empresarial.", "Número aproximado de pessoas, quando for uma contratação em grupo."],
    source: { label: "Seguro de vida individual da MetLife", url: "https://www.metlife.com.br/individual/seguro-de-vida/" },
  },
  suhai: {
    categories: ["auto", "home"],
    example: { title: "Proteção para carro, moto e caminhão", text: "No seguro de veículos, a Suhai publica modalidades com roubo e furto, perda total ou danos a terceiros. A composição varia conforme a opção contratada." },
    preparation: ["Tipo, modelo e ano do veículo.", "Cidade e uso do veículo, como pessoal ou trabalho.", "Se a prioridade é roubo e furto, perda total ou danos a terceiros."],
    source: { label: "Opções de seguro da Suhai", url: "https://suhaiseguradora.com/" },
  },
  mapfre: {
    categories: ["auto", "home", "business", "life", "specialty"],
    vehicleNote: "A Mapfre apresenta seguros para carros, motos e caminhões. Informe o tipo de veículo ao pedir a cotação para verificar o produto e a aceitação adequados.",
    example: { title: "Responsabilidade civil para médicos e dentistas", text: "A Mapfre tem um produto voltado a reclamações relacionadas ao exercício profissional. Entre os exemplos publicados estão alegações de erro ou omissão e despesas de defesa, conforme as regras da apólice." },
    preparation: ["Especialidade profissional e tipo de atendimento, se a consulta for sobre RC.", "Local e estrutura de atuação, como consultório próprio ou clínica.", "Outras necessidades, como proteção para veículo, residência ou equipamento."],
    source: { label: "RC para médicos e dentistas da Mapfre", url: "https://www.mapfre.com.br/para-voce/rc-profissional/medico/" },
  },
  bradesco: {
    categories: ["auto", "home", "business", "specialty"],
    example: { title: "Assistências no seguro residencial", text: "O Bradesco explica como solicitar serviços como chaveiro, eletricista e encanador. A consulta de apólice ajuda a identificar quais serviços foram contratados." },
    preparation: ["Se a consulta é para imóvel, condomínio, empresa ou veículo.", "Local e tipo de bem ou operação a proteger.", "Se é cotação nova ou comparação com um seguro vigente."],
    source: { label: "Assistências residenciais do Bradesco Seguros", url: "https://www.bradescoseguros.com.br/clientes/produtos/seguro-residencial/coberturas-e-assistencias/" },
  },
  darwin: {
    categories: ["business", "life", "guarantee", "specialty"],
    example: { title: "Garantia pública, privada e fiança locatícia", text: "A Darwin disponibiliza documentos distintos para garantia no setor público, garantia no setor privado e fiança locatícia. Também publica as condições de vida em grupo na modalidade Capital Global." },
    preparation: ["Se é uma obrigação contratual, locação ou outra necessidade corporativa.", "Valor e prazo exigidos no contrato ou na locação.", "Modalidade solicitada pela contraparte, quando houver."],
    source: { label: "Condições gerais da Darwin", url: "https://www.darwinseguros.com/condicoes-gerais" },
  },
  swissRe: {
    categories: ["business", "guarantee", "specialty"],
    example: { title: "Seguro agrícola por cultura e ciclo", text: "No Brasil, a Swiss Re Corporate Solutions apresenta opções para culturas como milho, soja, café e cana-de-açúcar. A análise considera a região, o ciclo de produção e os riscos escolhidos." },
    preparation: ["Cultura, município e tipo de solo.", "Área aproximada e data de plantio.", "Riscos de interesse, como granizo, geada ou vendaval."],
    source: { label: "Seguros agrícolas da Swiss Re Corporate Solutions", url: "https://corporatesolutions.swissre.com/brasil-seguros/nossas-solucoes/agro/seguros-agricolas.html" },
  },
  justos: {
    categories: ["auto"],
    vehicleNote: "A Justos atende carros particulares elegíveis, incluindo algumas picapes leves. Não oferece esta opção para motos ou caminhões. Consulte os critérios de aceitação antes de cotar.",
    example: { title: "Seguro auto e acompanhamento pelo aplicativo", text: "A Justos apresenta opções de pagamento mensal ou parcelamento anual e permite consultar o andamento de sinistros e acionar assistência pelo aplicativo." },
    preparation: ["Modelo, ano e uso habitual do carro.", "Se prefere pagamento mensal ou quer comparar com outra forma de pagamento.", "Coberturas e assistências mais importantes para sua rotina."],
    source: { label: "Seguro auto e aplicativo da Justos", url: "https://www.justos.com.br/" },
  },
  youse: {
    categories: ["auto"],
    example: { title: "Coberturas e assistências selecionáveis", text: "O Seguro Auto Youse permite escolher coberturas, como colisão ou roubo e furto, e serviços de assistência, como guincho. A assistência tem regras e limites próprios." },
    preparation: ["Modelo, ano, cidade e uso do veículo.", "Coberturas que deseja comparar, incluindo danos a terceiros.", "Assistências de interesse, como guincho ou carro reserva."],
    source: { label: "Seguro auto da Youse", url: "https://www.youse.com.br/seguro-auto/" },
  },
} satisfies Record<string, InsurerGuide>;
