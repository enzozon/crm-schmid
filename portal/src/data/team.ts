// Textos já publicados no site. Fotos em public/about/ (WebP 720×960; Thiago 578×607).
export type TeamMember = {
  readonly name: string;
  readonly role: string;
  readonly photo: { readonly src: string; readonly width: number; readonly height: number };
  readonly bio: string;
  readonly phone?: string;
  readonly whatsappUrl?: string;
  readonly email?: string;
  readonly insurers?: readonly string[];
};

export const founder: TeamMember = {
  name: "Thiago Schmid",
  role: "Fundador e diretor",
  photo: { src: "/about/thiago-schmid.webp", width: 578, height: 607 },
  bio: "Thiago iniciou sua carreira na área comercial e trabalhou por anos na Autoglass. Essa experiência inspirou a criação da Schmid Assessoria de Seguros, que ele dirige desde 2022. Hoje, coordena a operação e o relacionamento com uma rede de mais de 650 corretoras e 14 seguradoras parceiras.",
};

export const commercialTeam: readonly TeamMember[] = [
  {
    name: "Lucas Lyrio",
    role: "Bradesco, Suhai e EZZE",
    photo: { src: "/about/lucas-lyrio.webp", width: 720, height: 960 },
    phone: "+55 27 99511-7780",
    whatsappUrl: "https://wa.me/5527995117780",
    email: "lucas.lyrio@tschmid.com.br",
    insurers: ["Bradesco", "Suhai", "EZZE"],
    bio: "Lucas é responsável pelo atendimento comercial das seguradoras EZZE e Suhai e responde exclusivamente pela Bradesco na equipe da Schmid. Ele acompanha os corretores da base, ajuda a desenvolver novas oportunidades de negócio e oferece suporte comercial e estratégico às demandas do dia a dia.",
  },
  {
    name: "Hevelyn Valério",
    role: "Automóvel, Residencial e Vida Individual",
    photo: { src: "/about/hevelyn-valerio.webp", width: 720, height: 960 },
    phone: "+55 27 99949-2496",
    whatsappUrl: "https://wa.me/5527999492496",
    email: "hevelyn@tschmid.com.br",
    insurers: ["Zurich", "Mapfre", "Youse", "Justos"],
    bio: "Hevelyn atende os corretores nas carteiras de Automóvel Individual, Residencial e Vida Individual das seguradoras Zurich, Mapfre, Youse e Justos. Ela esclarece dúvidas sobre produtos, auxilia em cotações, negociações e aplicação de descontos, e acompanha as demandas comerciais para facilitar o fechamento de negócios.",
  },
  {
    name: "Elder Cavassani",
    role: "Grandes riscos e corporate",
    photo: { src: "/about/elder-cavassani.webp", width: 720, height: 960 },
    phone: "+55 27 99994-2824",
    whatsappUrl: "https://wa.me/5527999942824",
    email: "elder.cavassani@tschmid.com.br",
    insurers: ["AXA", "Excelsior", "EZZE", "Pottencial", "Sompo", "Zurich", "Darwin", "MetLife"],
    bio: "Elder atende corretores em operações de grandes riscos e corporate. Ele analisa as características de cada operação, identifica os riscos envolvidos e consulta as seguradoras parceiras para encontrar alternativas de cobertura adequadas à necessidade apresentada.",
  },
];
