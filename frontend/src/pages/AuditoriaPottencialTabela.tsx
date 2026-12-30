import type { AberturaPottencialItem } from '../api/painel';
import { Link } from '../router';
import { formatarDataHora } from '../utils/documentos';

interface AuditoriaPottencialTabelaProps {
  itens: AberturaPottencialItem[];
}

/**
 * Tabela somente leitura das aberturas da ficha da Pottencial na tela Auditoria.
 */
export function AuditoriaPottencialTabela({ itens }: AuditoriaPottencialTabelaProps) {
  return (
    <div className="table-scroll">
      <table className="data-table audit-pottencial-table">
        <caption className="sr-only">Registros de abertura da ficha da Pottencial</caption>
        <thead>
          <tr>
            <th scope="col">Quando</th>
            <th scope="col">Quem abriu</th>
            <th scope="col">Corretora</th>
          </tr>
        </thead>
        <tbody>
          {itens.map((item) => (
            <tr key={item.id}>
              <td className="tabular" data-rotulo="Quando">
                {formatarDataHora(item.em)}
              </td>
              <td data-rotulo="Quem abriu">
                {item.usuario_nome ? (
                  item.usuario_nome
                ) : (
                  <span className="audit-muted">Usuário removido</span>
                )}
              </td>
              <td className="audit-cel-larga" data-rotulo="Corretora">
                {item.razao_social && item.pedido_id ? (
                  <Link
                    to={`/cadastros/pedidos/${encodeURIComponent(item.pedido_id)}`}
                    className="audit-pedido-link"
                  >
                    <span>{item.razao_social}</span>
                    <span aria-hidden="true">↗</span>
                  </Link>
                ) : item.razao_social ? (
                  item.razao_social
                ) : (
                  <span className="audit-muted">Pedido removido</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
