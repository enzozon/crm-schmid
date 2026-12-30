import { Decisoes } from '../../components/comum/Decisoes';
import { Link } from '../../router';
import {
  ROBOS,
  SEGURADORAS,
  type Cartao,
  type Catalogo,
  type EtapaPedido,
  type NomeRobo,
} from './api';
import { SeloEstado } from './Chips';
import { LinkPipeline } from './NavegacaoRobos';
import type { LeituraRotinas } from './SaudeRotinas';
import { contar, ehEtapasValidas, NOME, orientacaoDoCodigo } from './robosUtils';

interface AvisoTriagem {
  id: string;
  seloTom: 'error' | 'warn';
  seloTexto: string;
  titulo: string;
  porque: string;
  acao:
    | { tipo: 'link'; para: string; rotulo: string; primario?: boolean }
    | { tipo: 'ancora'; para: string; rotulo: string; primario?: boolean }
    | { tipo: 'etapa'; robo: NomeRobo | 'todos'; etapa: EtapaPedido; rotulo: string; primario?: boolean };
}

function avisoRotinas({ dados, erro }: LeituraRotinas): AvisoTriagem | null {
  const ruins = (dados ?? []).filter((r) => r.situacao === 'com_erro' || r.situacao === 'atrasada');
  if (ruins.length === 0 && !erro) return null;
  const comErro = ruins.some((r) => r.situacao === 'com_erro');
  return {
    id: 'rotinas',
    seloTom: comErro ? 'error' : 'warn',
    seloTexto: comErro ? 'Com erro' : ruins.length > 0 ? 'Atrasada' : 'Sem leitura',
    titulo:
      ruins.length > 0
        ? contar(ruins.length, 'rotina com problema', 'rotinas com problema')
        : 'Rotinas sem conferência',
    porque:
      ruins.length > 0
        ? `${ruins.map((r) => r.nome).join(', ')}.`
        : 'Não foi possível ler a saúde das rotinas.',
    acao: { tipo: 'ancora', para: '#sec-saude', rotulo: 'Ver saúde das rotinas' },
  };
}

function montarAvisos(
  cartoes: readonly Cartao[],
  catalogo: Catalogo,
  rotinas: LeituraRotinas,
): AvisoTriagem[] {
  const porRobo = new Map(cartoes.map((c) => [c.robo, c]));
  const ordenados = ROBOS.flatMap((r) => porRobo.get(r) ?? []);
  const seguradoras = SEGURADORAS.flatMap((r) => porRobo.get(r) ?? []);
  const avisos: AvisoTriagem[] = [];

  // 1. Robô parado ou com erro
  for (const cartao of ordenados) {
    if (cartao.estado !== 'parado' && cartao.estado !== 'com_erro') continue;
    const nome = NOME[cartao.robo];
    const parado = cartao.estado === 'parado';
    const camposErro = cartao.ultimo_erro?.campos;
    const falhasCanario = cartao.canario_falhas ?? [];
    const motivo = parado
      ? 'Parou de enviar sinal de funcionamento ao sistema.'
      : camposErro && camposErro.length > 0
        ? camposErro.map((c) => `${c.rotulo}: ${c.problema}`).join('; ')
        : orientacaoDoCodigo(cartao.ultimo_erro?.codigo, cartao.robo, catalogo).porque;
    const porque =
      !parado && falhasCanario.length > 0
        ? `${falhasCanario.map((r) => NOME[r]).join(', ')}: ${motivo}`
        : motivo;
    avisos.push({
      id: `estado-${cartao.robo}`,
      seloTom: 'error',
      seloTexto: parado ? 'Parado' : 'Falhou',
      titulo: parado ? `${nome} está parado` : `${nome} falhou na última rodada`,
      porque,
      acao: {
        tipo: 'link',
        para: `/robos/${cartao.robo}`,
        rotulo: `Ver robô ${nome}`,
        primario: true,
      },
    });
  }

  // Rotina com erro, atrasada ou sem leitura
  const rotina = avisoRotinas(rotinas);
  if (rotina) avisos.push(rotina);

  // 2. Prévias para aprovar
  const comPrevia = seguradoras.filter((c) => c.robo !== 'zurich' && c.robo !== 'youse' && ehEtapasValidas(c.etapas) && c.etapas.previa > 0);
  const totalPrevias = comPrevia.reduce((s, c) => s + (c.etapas?.previa ?? 0), 0);
  if (totalPrevias > 0) {
    const resumo = comPrevia.map((c) => `${NOME[c.robo]} (${c.etapas?.previa ?? 0})`).join(', ');
    const alvo: NomeRobo | 'todos' = comPrevia.length === 1 ? comPrevia[0]!.robo : 'todos';
    avisos.push({
      id: 'previas',
      seloTom: 'warn',
      seloTexto: 'Aguardando você',
      titulo: contar(totalPrevias, 'prévia para aprovar', 'prévias para aprovar'),
      porque: `${resumo}. Confira as prévias antes de aprovar.`,
      acao: {
        tipo: 'etapa',
        robo: alvo,
        etapa: 'previa',
        rotulo: 'Ver prévias para aprovar',
        primario: true,
      },
    });
  }

  // 3. Versão antiga
  for (const cartao of ordenados) {
    if (!cartao.versao || cartao.versao.atual !== false) continue;
    const nome = NOME[cartao.robo];
    avisos.push({
      id: `versao-${cartao.robo}`,
      seloTom: 'warn',
      seloTexto: 'Versão antiga',
      titulo: `${nome} precisa reiniciar`,
      porque: 'Versão antiga: precisa reiniciar para carregar a versão atual.',
      acao: {
        tipo: 'link',
        para: `/robos/${cartao.robo}`,
        rotulo: `Ver robô ${nome}`,
      },
    });
  }

  // 4. Disparo pausado
  for (const cartao of seguradoras) {
    if (!cartao.pausado_motivo) continue;
    const nome = NOME[cartao.robo];
    avisos.push({
      id: `pausa-${cartao.robo}`,
      seloTom: 'warn',
      seloTexto: 'Disparo pausado',
      titulo: `${nome} com disparo pausado`,
      porque: cartao.pausado_motivo,
      acao: {
        tipo: 'link',
        para: `/robos/${cartao.robo}`,
        rotulo: `Ver robô ${nome}`,
      },
    });
  }

  // 5. Pedidos com falta
  const comFalta = seguradoras.filter((c) => ehEtapasValidas(c.etapas) && c.etapas.falta_dado > 0);
  const totalFaltas = comFalta.reduce((s, c) => s + (c.etapas?.falta_dado ?? 0), 0);
  if (totalFaltas > 0) {
    const resumo = comFalta.map((c) => `${NOME[c.robo]} (${c.etapas?.falta_dado ?? 0})`).join(', ');
    const alvo: NomeRobo | 'todos' = comFalta.length === 1 ? comFalta[0]!.robo : 'todos';
    avisos.push({
      id: 'faltas',
      seloTom: 'warn',
      seloTexto: 'Falta dado',
      titulo: contar(totalFaltas, 'pedido com falta', 'pedidos com falta'),
      porque: `${resumo}: falta aceite, cadastro de sócios, documento ou conferência final.`,
      acao: {
        tipo: 'etapa',
        robo: alvo,
        etapa: 'falta_dado',
        rotulo: 'Ver pedidos com falta',
      },
    });
  }

  return avisos.slice(0, 3);
}

export interface PrecisaDeVoceProps {
  cartoes: readonly Cartao[];
  catalogo: Catalogo;
  rotinas: LeituraRotinas;
  semAtualizacao: boolean;
}

function AcaoTriagem({ acao }: { acao: AvisoTriagem['acao'] }) {
  const className = acao.primario ? 'btn btn-primary' : 'btn btn-secondary';
  if (acao.tipo === 'ancora') {
    return <a href={acao.para} className={className}>{acao.rotulo}</a>;
  }
  if (acao.tipo === 'link') {
    return <Link to={acao.para} className={className}>{acao.rotulo}</Link>;
  }
  return (
    <LinkPipeline robo={acao.robo} etapa={acao.etapa} className={className}>
      {acao.rotulo}
    </LinkPipeline>
  );
}

export function PrecisaDeVoce({ cartoes, catalogo, rotinas, semAtualizacao }: PrecisaDeVoceProps) {
  const avisos = montarAvisos(cartoes, catalogo, rotinas);

  if (avisos.length === 0 && (!rotinas.dados || semAtualizacao)) {
    return (
      <section className="robo-secao" aria-labelledby="sec-precisa">
        <h2 id="sec-precisa" className="robo-titulo-secao">Precisa de você agora</h2>
        <p className="surface-card robo-vazio" role="status">
          {semAtualizacao ? 'Prioridades aguardam uma visão atualizada dos robôs.' : 'Carregando…'}
        </p>
      </section>
    );
  }

  const temDados = cartoes.length > 0 || (rotinas.dados?.length ?? 0) > 0;
  const titulo = temDados ? 'Tudo em dia' : 'Nenhuma prioridade nas leituras';

  return (
    <Decisoes
      rotulo="Precisa de você agora"
      titulo={avisos.length > 0 ? 'Precisa de você agora' : titulo}
      vazio={temDados
        ? 'Nenhum aviso de robô ou rotina pede ação agora.'
        : 'Nenhum robô ou rotina de saúde nas leituras recebidas.'}
      itens={avisos.map((aviso) => ({
        id: aviso.id,
        titulo: aviso.titulo,
        texto: aviso.porque,
        acoes: (
          <>
            <AcaoTriagem acao={aviso.acao} />
            <SeloEstado tom={aviso.seloTom}>{aviso.seloTexto}</SeloEstado>
          </>
        ),
      }))}
    />
  );
}
