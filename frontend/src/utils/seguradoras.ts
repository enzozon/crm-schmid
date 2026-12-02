export const SEGURADORA_MARCA: Record<string, { cor: string; logo: string }> = {
  bradesco: { cor: '#CC092F', logo: '/seguradoras/bradesco.svg' },
  suhai: { cor: '#B0F867', logo: '/seguradoras/suhai.svg' },
  ezze: { cor: '#002E42', logo: '/seguradoras/ezze.svg' },
  excelsior: { cor: '#00008F', logo: '/seguradoras/excelsior.png' },
  justos: { cor: '#E4F222', logo: '/seguradoras/justos.svg' },
  mapfre: { cor: '#FF002D', logo: '/seguradoras/mapfre.svg' },
  pottencial: { cor: '#F36B21', logo: '/seguradoras/pottencial.png' },
  darwin: { cor: '#FF0080', logo: '/seguradoras/darwin.svg' },
  sompo: { cor: '#DD0332', logo: '/seguradoras/sompo.svg' },
  youse: { cor: '#5234AF', logo: '/seguradoras/youse.svg' },
  zurich: { cor: '#2B73C2', logo: '/seguradoras/zurich.svg' },
  axa: { cor: '#00008F', logo: '/seguradoras/axa.svg' },
  metlife: { cor: '#239DE0', logo: '/seguradoras/metlife.svg' },
};

export function obterMarcaSeguradora(codigo: string, nome = codigo) {
  const chave = codigo.trim().toLowerCase();
  if (Object.hasOwn(SEGURADORA_MARCA, chave)) {
    return SEGURADORA_MARCA[chave];
  }

  const sigla = (nome.trim() || chave).slice(0, 3).toUpperCase();
  return { cor: '#3F4753', logo: null, sigla };
}
