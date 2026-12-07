import type { insurerGuides } from "./insurer-guides";

export type InsurerLink = { label: string; url: string };

type InsurerLine = {
  name: string;
  links: readonly InsurerLink[];
};

type InsurerProfile = {
  name: string;
  brand: keyof typeof insurerGuides;
  description: string;
  lines: readonly InsurerLine[];
};

// Ramos do material da Schmid, pp. 6–19, e páginas oficiais das parceiras.
export const insurerProfiles: readonly InsurerProfile[] = [
  {
    name: "Zurich",
    brand: "zurich",
    description: "Grupo segurador de origem suíça com atuação no Brasil. Atende pessoas e empresas, com destaque para seguros patrimoniais, de vida e de automóvel.",
    lines: [
      {
        name: "Carro, moto e frota; caminhão sob consulta",
        links: [
          { label: "Seguro Auto", url: "https://www.zurich.com.br/seguros-para-voce/seguros-para-veiculos/automovel" },
          { label: "Seguro Moto", url: "https://www.zurich.com.br/seguros-para-voce/seguros-para-veiculos/seguro-de-moto" },
          { label: "Seguro Frota", url: "https://www.zurich.com.br/seguros-empresariais/frotas" },
        ],
      },
      {
        name: "Residencial",
        links: [
          { label: "Seguro Residencial", url: "https://www.zurich.com.br/seguros-para-voce/imoveis/residencia" },
        ],
      },
      {
        name: "Empresarial",
        links: [
          { label: "Seguro Zurich Empresa", url: "https://www.zurich.com.br/seguros-empresariais/patrimonial/empresa" },
        ],
      },
      {
        name: "Riscos de engenharia",
        links: [
          { label: "Engenharia e construção", url: "https://www.zurich.com.br/seguros-empresariais/construcao/engenharia-e-construcao" },
        ],
      },
      {
        name: "Seguro garantia",
        links: [
          { label: "Seguro Garantia", url: "https://www.zurich.com.br/seguros-empresariais/garantia" },
        ],
      },
      {
        name: "D&O, E&O, responsabilidade civil e cyber",
        links: [
          { label: "D&O", url: "https://www.zurich.com.br/seguros-empresariais/para-seu-negocio/conselheiros-diretores-administradores" },
          { label: "E&O", url: "https://www.zurich.com.br/seguros-empresariais/para-seu-negocio/erros-e-omissoes" },
          { label: "Responsabilidade civil", url: "https://www.zurich.com.br/seguros-empresariais/seguro-de-responsabilidade-civil" },
          { label: "Seguro Cyber", url: "https://www.zurich.com.br/seguros-empresariais/protecao-digital" },
        ],
      },
      {
        name: "Vida individual e em grupo",
        links: [
          { label: "Vida individual", url: "https://www.zurich.com.br/seguros-para-voce/vida/seguro-vida" },
          { label: "Vida em grupo", url: "https://www.zurich.com.br/seguros-empresariais/seguros-beneficio-colaboradores/vida-em-grupo" },
        ],
      },
      {
        name: "Riscos diversos",
        links: [
          { label: "Seguro de Equipamentos", url: "https://www.zurich.com.br/seguros-empresariais/patrimonial/equipamentos" },
        ],
      },
    ],
  },
  {
    name: "Sompo Seguros",
    brand: "sompo",
    description: "Seguradora de origem japonesa. Sua operação brasileira reuniu a experiência da Marítima Seguros e da Yasuda Seguros.",
    lines: [
      {
        name: "Empresarial",
        links: [
          { label: "Seguro Empresarial", url: "https://sompo.com.br/produto/sompo-seguro-empresarial" },
        ],
      },
      {
        name: "Riscos diversos para equipamentos",
        links: [
          { label: "RD Equipamentos", url: "https://sompo.com.br/produto/sompo-rd-equipamentos" },
        ],
      },
      {
        name: "Responsabilidade civil",
        links: [
          { label: "Seguro de Responsabilidade Civil", url: "https://sompo.com.br/produto/sompo-responsabilidade-civil" },
        ],
      },
      {
        name: "Seguro garantia",
        links: [
          { label: "Seguro Garantia", url: "https://sompo.com.br/produto/sompo-garantia" },
        ],
      },
    ],
  },
  {
    name: "Pottencial",
    brand: "pottencial",
    description: "Seguradora brasileira com especialização em seguro garantia e foco na proteção de contratos, obrigações financeiras e operações empresariais.",
    lines: [
      {
        name: "Seguro garantia",
        links: [
          { label: "Seguro Garantia", url: "https://pottencial.com.br/seguro-garantia/" },
        ],
      },
      {
        name: "Fiança locatícia",
        links: [
          { label: "Condições da fiança (PDF)", url: "https://static.pottencial.com.br/sitefiles/FiancaLocaticia/CGFiancaLocaticia7.pdf" },
        ],
      },
      {
        name: "Riscos de engenharia",
        links: [
          { label: "Portal de Riscos de Engenharia", url: "https://engenharia.pottencial.com.br/" },
        ],
      },
      {
        name: "Residencial",
        links: [
          { label: "Seguro Residencial", url: "https://pottencial.com.br/seguro-residencial/" },
        ],
      },
    ],
  },
  {
    name: "Excelsior Seguros",
    brand: "excelsior",
    description: "Seguradora com atuação nacional. Combina experiência técnica e tecnologia no desenvolvimento de produtos para diferentes segmentos.",
    lines: [
      {
        name: "Responsabilidade civil profissional",
        links: [
          { label: "RC para profissionais de saúde", url: "https://www.excelsiorseguros.com.br/seguros/responsabilidade/rcp-profissionais-de-saude/" },
        ],
      },
      {
        name: "Riscos diversos para equipamentos",
        links: [
          { label: "Equipamentos Plus", url: "https://www.excelsiorseguros.com.br/seguros/maquinas-e-equipamentos/equipamentos-plus/" },
        ],
      },
      {
        name: "Empresarial",
        links: [
          { label: "Seguro Empresarial", url: "https://www.excelsiorseguros.com.br/seguros/patrimonial/empresarial-riscos-comerciais-e-industriais/" },
        ],
      },
      { name: "Seguro garantia", links: [] },
    ],
  },
  {
    name: "AXA",
    brand: "axa",
    description: "Grupo segurador de origem francesa com operação no Brasil. Oferece proteção para pessoas e empresas, incluindo riscos patrimoniais e corporativos.",
    lines: [
      {
        name: "Aeronáutico e marítimo",
        links: [
          { label: "Aeronáutico", url: "https://axa.com.br/seguros/para-empresas/aeronautico" },
          { label: "Marítimo", url: "https://axa.com.br/seguros/para-empresas/maritimo" },
        ],
      },
      {
        name: "Cyber e responsabilidade civil",
        links: [
          { label: "Riscos cibernéticos", url: "https://axa.com.br/seguros/para-empresas/cyber/riscos-ciberneticos" },
          { label: "Responsabilidade civil", url: "https://axa.com.br/seguros/para-empresas/responsabilidade-civil" },
        ],
      },
      {
        name: "Seguro garantia",
        links: [
          { label: "Seguro Garantia", url: "https://axa.com.br/seguros/para-empresas/garantia/garantia" },
        ],
      },
      {
        name: "Vida em grupo",
        links: [
          { label: "Vida em grupo", url: "https://axa.com.br/seguros/para-empresas/vida/vida-em-grupo" },
        ],
      },
      {
        name: "Engenharia",
        links: [
          { label: "Engenharia e RC Obras", url: "https://axa.com.br/seguros/para-empresas/engenharia/engenharia-e-rc-obras" },
        ],
      },
      {
        name: "Frota de automóveis",
        links: [
          { label: "Auto Frota", url: "https://axa.com.br/seguros/para-empresas/automovel/auto-frota" },
        ],
      },
      {
        name: "Patrimonial",
        links: [
          { label: "Seguros patrimoniais", url: "https://axa.com.br/seguros/para-empresas/patrimoniais" },
        ],
      },
      {
        name: "Transporte de cargas",
        links: [
          { label: "Transporte de cargas", url: "https://axa.com.br/seguros/para-empresas/transporte-de-carga" },
        ],
      },
    ],
  },
  {
    name: "Ezze Seguros",
    brand: "ezze",
    description: "Seguradora independente de capital brasileiro que atua em diferentes segmentos e trabalha em parceria com corretores.",
    lines: [
      {
        name: "Residencial",
        links: [
          { label: "Seguro Residencial", url: "https://ezzeseguros.com.br/seguro/residencial/" },
        ],
      },
      {
        name: "Automóvel",
        links: [
          { label: "Seguro Auto", url: "https://ezzeseguros.com.br/seguro/auto/" },
        ],
      },
      {
        name: "Empresarial",
        links: [
          { label: "Empresarial PME", url: "https://ezzeseguros.com.br/seguro/empresarial-pme/" },
        ],
      },
      {
        name: "Responsabilidade civil",
        links: [
          { label: "RC Geral", url: "https://ezzeseguros.com.br/seguro/responsabilidade-civil-geral/" },
          { label: "RC Profissional (E&O)", url: "https://ezzeseguros.com.br/seguro/eeo/" },
        ],
      },
      {
        name: "Seguro garantia",
        links: [
          { label: "Seguro Garantia", url: "https://ezzeseguros.com.br/seguro/garantia/" },
        ],
      },
    ],
  },
  {
    name: "MetLife",
    brand: "metlife",
    description: "Especializada em proteção pessoal, com seguros de vida, previdência e planos odontológicos para pessoas e empresas.",
    lines: [
      {
        name: "Vida individual e em grupo",
        links: [
          { label: "Vida individual", url: "https://www.metlife.com.br/individual/seguro-de-vida/" },
          { label: "Vida para empresas", url: "https://www.metlife.com.br/empresas/seguro-de-vida/" },
        ],
      },
      {
        name: "Seguro de acidentes pessoais",
        links: [
          { label: "Condições gerais de acidentes pessoais", url: "https://www.metlife.com.br/suporte/condicoes-gerais/" },
        ],
      },
      {
        name: "Odontológico individual e empresarial",
        links: [
          { label: "Odontológico individual", url: "https://www.metlife.com.br/individual/planos-odontologicos/" },
          { label: "Odontológico para empresas", url: "https://www.metlife.com.br/empresas/planos-odontologicos/" },
        ],
      },
    ],
  },
  {
    name: "Suhai Seguradora",
    brand: "suhai",
    description: "Especializada em proteção para automóveis, motocicletas e caminhões, com foco em atender diferentes perfis de clientes e veículos.",
    lines: [
      {
        name: "Residencial",
        links: [
          { label: "Seguro Residencial", url: "https://suhaiseguradora.com/seguro-residencial/" },
        ],
      },
      {
        name: "Automóvel",
        links: [
          { label: "Seguro Carro", url: "https://suhaiseguradora.com/seguro-carro/" },
        ],
      },
    ],
  },
  {
    name: "Mapfre",
    brand: "mapfre",
    description: "Grupo segurador de origem espanhola com atuação no Brasil. Atende pessoas e empresas em segmentos como automóvel, residencial, vida, rural e grandes riscos.",
    lines: [
      {
        name: "Automóvel, moto e caminhão",
        links: [
          { label: "Seguro Auto", url: "https://www.mapfre.com.br/para-voce/seguro-auto/automais/" },
          { label: "Seguro Moto", url: "https://www.mapfre.com.br/para-voce/seguro-auto/seguro-moto/" },
          { label: "Seguro Caminhão", url: "https://www.mapfre.com.br/para-voce/seguro-auto/automais-caminhao/" },
        ],
      },
      {
        name: "Residencial",
        links: [
          { label: "Seguro Residencial", url: "https://www.mapfre.com.br/para-voce/imoveis/residencial/" },
        ],
      },
      {
        name: "Empresarial",
        links: [
          { label: "Seguro Empresarial", url: "https://www.mapfre.com.br/para-seus-negocios/patrimoniais/empresarial/" },
        ],
      },
      {
        name: "Riscos diversos para equipamentos não agrícolas",
        links: [
          { label: "Equipamentos não agrícolas", url: "https://www.mapfre.com.br/para-seus-negocios/patrimoniais/maquinas-e-equipamentos-nao-agricolas/" },
        ],
      },
      {
        name: "Vida individual e em grupo",
        links: [
          { label: "Vida individual", url: "https://www.mapfre.com.br/para-voce/seguro-vida/" },
          { label: "Vida em grupo", url: "https://www.mapfre.com.br/para-seus-negocios/funcionarios/seguro-vida/apolices-especificas/" },
        ],
      },
      {
        name: "Responsabilidade civil profissional para médicos e dentistas",
        links: [
          { label: "RC para médicos e dentistas", url: "https://www.mapfre.com.br/para-voce/rc-profissional/medico/" },
        ],
      },
    ],
  },
  {
    name: "Bradesco Seguros",
    brand: "bradesco",
    description: "Integrante do Grupo Bradesco, atende pessoas e empresas no Brasil com produtos de automóvel, residencial, vida, saúde, previdência e seguros empresariais.",
    lines: [
      {
        name: "Automóvel individual e frota",
        links: [
          { label: "Seguro Auto", url: "https://www.bradescoseguros.com.br/clientes/produtos/seguro-auto/" },
          { label: "Seguro Auto Frota", url: "https://www.bradescoseguros.com.br/clientes/produtos/seguro-auto/seguro-auto-para-empresas/auto-frota/" },
        ],
      },
      {
        name: "Residencial",
        links: [
          { label: "Seguro Residencial", url: "https://www.bradescoseguros.com.br/clientes/produtos/seguro-residencial/" },
        ],
      },
      {
        name: "Empresarial",
        links: [
          { label: "Seguro Empresarial", url: "https://www.bradescoseguros.com.br/clientes/produtos/seguro-patrimonial/seguro-empresarial/" },
        ],
      },
      {
        name: "Riscos diversos para equipamentos",
        links: [
          { label: "Seguro para Equipamentos", url: "https://www.bradescoseguros.com.br/clientes/produtos/outros-seguros/para-equipamentos" },
        ],
      },
      {
        name: "Condomínio",
        links: [
          { label: "Seguro Condomínio", url: "https://www.bradescoseguros.com.br/clientes/produtos/seguro-patrimonial/seguro-condominio-sob-medida/" },
        ],
      },
    ],
  },
  {
    name: "Darwin Seguros",
    brand: "darwin",
    description: "Seguradora brasileira com foco no mercado corporativo. Atua em garantia, responsabilidade civil, linhas financeiras e proteção patrimonial.",
    lines: [
      {
        name: "Seguro garantia",
        links: [
          { label: "Garantia para empresas", url: "https://www.darwinseguros.com/para-sua-empresa" },
        ],
      },
      {
        name: "Fiança locatícia",
        links: [
          { label: "Condições gerais da fiança", url: "https://www.darwinseguros.com/condicoes-gerais" },
        ],
      },
      { name: "Leiloeiro Protegido", links: [] },
      { name: "Responsabilidade civil geral e profissional (E&O)", links: [] },
      { name: "Riscos de engenharia", links: [] },
      {
        name: "Vida Capital Global",
        links: [
          { label: "Condições gerais de Capital Global", url: "https://www.darwinseguros.com/condicoes-gerais" },
        ],
      },
      { name: "Riscos diversos", links: [] },
    ],
  },
  {
    name: "Swiss Re",
    brand: "swissRe",
    description: "Resseguradora de origem suíça que apoia seguradoras na gestão e na transferência de riscos, com experiência técnica e capacidade financeira.",
    lines: [
      {
        name: "Seguro garantia",
        links: [
          { label: "Seguro Garantia Contratual", url: "https://corporatesolutions.swissre.com/brasil-seguros/nossas-solucoes/Garantia/seguro-garantia-contratual.html" },
        ],
      },
      {
        name: "Agrícola",
        links: [
          { label: "Seguros agrícolas", url: "https://corporatesolutions.swissre.com/brasil-seguros/nossas-solucoes/agro/seguros-agricolas.html" },
        ],
      },
      {
        name: "Riscos de engenharia",
        links: [
          { label: "Riscos de Engenharia", url: "https://corporatesolutions.swissre.com/brasil-seguros/nossas-solucoes/engenharia/riscos-de-engenharia.html" },
        ],
      },
      {
        name: "D&O",
        links: [
          { label: "Seguro D&O", url: "https://corporatesolutions.swissre.com/brasil-seguros/nossas-solucoes/FinPro/Seguro-FinPro-DeO.html" },
        ],
      },
      {
        name: "Responsabilidade civil",
        links: [
          { label: "Responsabilidade Civil", url: "https://corporatesolutions.swissre.com/brasil-seguros/nossas-solucoes/responsabilidade-civil.html" },
        ],
      },
    ],
  },
  {
    name: "Justos",
    brand: "justos",
    description: "Empresa brasileira de seguros que usa tecnologia e dados sobre a condução para oferecer seguro automóvel de acordo com o perfil do motorista.",
    lines: [
      {
        name: "Carro particular — seguro anual",
        links: [
          { label: "Orientações sobre o seguro anual", url: "https://atendimento.justos.com.br/hc/pt-br/articles/42916406350619-Como-contratar-um-seguro-anual-na-Justos" },
        ],
      },
      {
        name: "Carro particular — seguro mensal",
        links: [
          { label: "Orientações sobre o seguro mensal", url: "https://atendimento.justos.com.br/hc/pt-br/articles/42954836388763-Como-contratar-um-seguro-mensal-na-Justos" },
        ],
      },
    ],
  },
  {
    name: "Youse",
    brand: "youse",
    description: "Plataforma digital de seguros com contratação e gestão online. Seu portfólio inclui proteção para automóveis, residências e vida.",
    lines: [
      {
        name: "Automóvel",
        links: [
          { label: "Seguro Auto Youse", url: "https://www.youse.com.br/seguro-auto/" },
        ],
      },
    ],
  },
];
