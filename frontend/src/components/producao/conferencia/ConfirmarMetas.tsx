import { useEffect, useRef, useState } from 'react';
import { ApiError, apiFetch } from '../../../api/client';
import { ModalDialog } from '../../ModalDialog';
import { Linha } from './Detalhe';
import { centavos, comPonto, maiuscula, motivo, nomeDoMes, reais, rotuloDoMes, textoErro, type PreviaMetas, type Seguradora } from './textos';

/** O que dizer de um envio que falhou: só afirma "nada foi enviado" quando o servidor recusou. */
function textoFalha(e: unknown): string {
  if (!(e instanceof ApiError) || e.status >= 500) {
    return 'Não deu para saber se o envio chegou às Metas. Ao fechar esta janela, a lista mostra os valores de agora.';
  }
  const texto = comPonto(e.detail ?? (e.status === 409 ? 'O valor mudou desde a prévia' : e.message));
  return texto.includes('Nada foi enviado') ? texto : `${texto} Nada foi enviado às Metas.`;
}

const antes = (v: string | null) => (v === null ? 'não estava' : reais(centavos(v)!));
const depois = (v: string | null) => (v === null ? 'sai das Metas' : reais(centavos(v)!));
const juntar = (nomes: string[]) => new Intl.ListFormat('pt-BR').format(nomes);

function Previa({ p }: { p: PreviaMetas }) {
  const corretoras = p.corretoras ?? [];
  return (
    <>
      <dl className="conf-antes-depois">
        <div><dt>{rotuloDoMes(p.mes)} nas Metas hoje</dt><dd>{antes(p.antes)}</dd></div>
        <div><dt>Depois do envio</dt><dd>{depois(p.depois)}</dd></div>
      </dl>
      <table className="conf-meses">
        <caption>{p.meses.length === 1 ? 'O envio mexe em 1 mês' : `O envio mexe em ${p.meses.length} meses`}</caption>
        <thead><tr><th scope="col">Mês</th><th scope="col">Antes</th><th scope="col">Depois</th></tr></thead>
        <tbody>
          {p.meses.map((m) => (
            <tr key={m.mes}>
              <th scope="row">{rotuloDoMes(m.mes)}{m.fecha ? <strong>vai fechar</strong> : null}</th>
              <td>{antes(m.antes)}</td>
              <td>{m.antes !== null && m.antes === m.depois ? 'não muda' : depois(m.depois)}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <div>
        <h3>{corretoras.length > 0 ? 'Por corretora' : 'Sem divisão por corretora'}</h3>
        {corretoras.length > 0
          ? corretoras.map((c, i) => (
            <Linha key={c.corretor_id ?? `sem-${i}`} nome={c.nome} valor={`${antes(c.metas ?? null)} → ${depois(c.crm ?? null)}`} />
          ))
          : <p className="conf-suave">{motivo(p.motivo_sem_corretoras)}</p>}
      </div>
    </>
  );
}

export function ConfirmarMetas({ s, mes, onFechar, onEnviado }: {
  s: Seguradora; mes: string; onFechar: (reler: boolean) => void; onEnviado: () => void;
}) {
  const [previa, setPrevia] = useState<PreviaMetas | null>(null);
  const [falha, setFalha] = useState('');
  const [ciente, setCiente] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const [tentativa, setTentativa] = useState(0);
  const travado = useRef(false); // o segundo clique chega antes de a tela redesenhar
  const reler = useRef(false); // depois de um envio que falhou, a lista atrás pode estar velha
  const corpo = useRef<HTMLDivElement>(null);
  const rota = `/producao/conferencia/${encodeURIComponent(s.seguradora)}/metas`;

  useEffect(() => {
    const c = new AbortController();
    apiFetch(`${rota}?mes=${mes}`, { signal: c.signal })
      .then((r) => r.json() as Promise<PreviaMetas>)
      .then(setPrevia)
      .catch((e: unknown) => { if (!c.signal.aborted) setFalha(comPonto(textoErro(e))); });
    return () => c.abort();
  }, [rota, mes, tentativa]);

  const novaPrevia = () => {
    setPrevia(null);
    setFalha('');
    setCiente(false);
    setTentativa((n) => n + 1);
    corpo.current?.focus(); // o botão clicado some
  };
  const enviar = async () => {
    if (!previa || travado.current) return;
    travado.current = true;
    setEnviando(true);
    try {
      await apiFetch(rota, { method: 'POST', body: { mes: previa.mes, versao: previa.versao } });
      onEnviado();
    } catch (e) {
      setPrevia(null); // a prévia vista já não vale como autorização
      setFalha(textoFalha(e));
      reler.current = true;
      corpo.current?.focus();
    } finally {
      travado.current = false;
      setEnviando(false);
    }
  };

  const fechar = () => { if (!enviando) onFechar(reler.current); };
  const fecham = (previa?.meses ?? []).filter((m) => m.fecha).map((m) => nomeDoMes(m.mes, true));
  const plural = fecham.length > 1;
  return (
    <ModalDialog open title={`Atualizar as Metas: ${s.nome}`} onClose={fechar}
      footer={
        <>
          <button type="button" className="conf-botao" disabled={enviando} onClick={fechar}>Cancelar</button>
          {falha
            ? <button type="button" className="conf-botao conf-botao-principal" onClick={novaPrevia}>Ver nova prévia</button>
            : (
              <button type="button" className="conf-botao conf-botao-principal" onClick={() => void enviar()}
                disabled={!previa || enviando || (fecham.length > 0 && !ciente)}>
                {enviando ? 'Enviando às Metas…' : 'Confirmar envio'}
              </button>
            )}
        </>
      }>
      <div ref={corpo} tabIndex={-1} className="conf-previa">
        {falha ? <p className="alert alert-error" role="alert">{falha}</p> : null}
        {!previa && !falha ? <p className="conf-suave" role="status">Lendo a prévia…</p> : null}
        {previa ? <Previa p={previa} /> : null}
        {previa?.reativa_automatica ? (
          <p className="alert alert-warn">
            Este envio liga a publicação automática: as próximas coletas passam a atualizar as Metas sozinhas.
          </p>
        ) : null}
        {fecham.length > 0 ? (
          <div className="alert alert-warn conf-fecha">
            <p>
              <strong>{maiuscula(juntar(fecham))} {plural ? 'vão' : 'vai'} fechar.</strong>{' '}
              Depois do envio, o valor {plural ? 'desses meses' : 'desse mês'} não muda mais por aqui.
            </p>
            <label>
              <input type="checkbox" checked={ciente} disabled={enviando} onChange={(e) => setCiente(e.target.checked)} />
              Entendi que {plural ? 'esses meses vão' : 'esse mês vai'} fechar
            </label>
          </div>
        ) : null}
      </div>
    </ModalDialog>
  );
}
