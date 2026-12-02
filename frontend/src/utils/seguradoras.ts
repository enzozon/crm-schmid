export interface SeguradoraMarca {
  nome: string;
  cor: string;
  logo: string | null;
  sigla: string;
}

export const SEGURADORA_MARCA: Record<string, SeguradoraMarca> = {
  bradesco: { nome: 'Bradesco', cor: '#CC092F', logo: '/seguradoras/bradesco.svg', sigla: 'BRA' },
  suhai: { nome: 'Suhai', cor: '#B0F867', logo: '/seguradoras/suhai.svg', sigla: 'SUH' },
  ezze: { nome: 'Ezze', cor: '#002E42', logo: '/seguradoras/ezze.svg', sigla: 'EZZ' },
  excelsior: { nome: 'Excelsior', cor: '#00008F', logo: '/seguradoras/excelsior.png', sigla: 'EXC' },
  justos: { nome: 'Justos', cor: '#E4F222', logo: '/seguradoras/justos.svg', sigla: 'JUS' },
  mapfre: { nome: 'Mapfre', cor: '#FF002D', logo: '/seguradoras/mapfre.svg', sigla: 'MAP' },
  pottencial: { nome: 'Pottencial', cor: '#F36B21', logo: '/seguradoras/pottencial.png', sigla: 'POT' },
  darwin: { nome: 'Darwin', cor: '#FF0080', logo: '/seguradoras/darwin.svg', sigla: 'DAR' },
  sompo: { nome: 'Sompo', cor: '#DD0332', logo: '/seguradoras/sompo.svg', sigla: 'SOM' },
  youse: { nome: 'Youse', cor: '#5234AF', logo: '/seguradoras/youse.svg', sigla: 'YOU' },
  zurich: { nome: 'Zurich', cor: '#2B73C2', logo: '/seguradoras/zurich.svg', sigla: 'ZUR' },
  axa: { nome: 'AXA', cor: '#00008F', logo: '/seguradoras/axa.svg', sigla: 'AXA' },
  metlife: { nome: 'MetLife', cor: '#239DE0', logo: '/seguradoras/metlife.svg', sigla: 'MET' },
};

export function obterMarcaSeguradora(codigo: string, nome?: string): SeguradoraMarca {
  const chave = codigo.trim().toLowerCase();
  if (Object.hasOwn(SEGURADORA_MARCA, chave)) {
    const marca = SEGURADORA_MARCA[chave]!;
    return nome ? { ...marca, nome } : marca;
  }

  const label = (nome?.trim() || codigo.trim() || chave).replace(/_/g, ' ');
  const sigla = label.slice(0, 3).toUpperCase();
  return { nome: label, cor: '#3F4753', logo: null, sigla };
}
