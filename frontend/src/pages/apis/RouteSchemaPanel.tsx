import { useId, useState } from 'react';
import { IconChevronDown } from '../../components/Icons';
import type { RouteSchemaInfo } from './openapiSchema';

interface RouteSchemaPanelProps {
  schemaInfo: RouteSchemaInfo | null;
  method: string;
  path: string;
}

export function RouteSchemaPanel({ schemaInfo, method, path }: RouteSchemaPanelProps) {
  const [open, setOpen] = useState(false);
  const panelId = useId();

  if (!schemaInfo || schemaInfo.sections.length === 0) {
    return null;
  }

  const countLabel =
    schemaInfo.totalFields > 0
      ? `${schemaInfo.totalFields} ${schemaInfo.totalFields === 1 ? 'campo' : 'campos'}`
      : 'sem campos';

  return (
    <div className={open ? 'apis-schema-box open' : 'apis-schema-box'}>
      <button
        type="button"
        className="apis-schema-toggle"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => setOpen((prev) => !prev)}
      >
        <span className="apis-schema-toggle-left">
          <span className="apis-schema-title">Schema</span>
          <span className="badge badge-neutral tabular">{countLabel}</span>
          <span className="sr-only">
            de {method} {path}
          </span>
        </span>
        <span className={open ? 'apis-chevron rotated' : 'apis-chevron'}>
          {IconChevronDown}
        </span>
      </button>

      {open ? (
        <div id={panelId} className="apis-schema-body">
          {schemaInfo.sections.map((section, idx) => (
            <div key={`${section.title}-${idx}`} className="apis-schema-section">
              <div className="apis-schema-section-head">
                <span className="apis-schema-section-title">{section.title}</span>
                {section.schemaName ? (
                  <code className="apis-inline-code">{section.schemaName}</code>
                ) : null}
                {section.contentType ? (
                  <span className="apis-schema-media mono">{section.contentType}</span>
                ) : null}
              </div>

              {section.fields.length > 0 ? (
                <div className="table-wrap apis-schema-table-wrap">
                  <div className="table-scroll">
                    <table className="data-table apis-schema-table">
                      <thead>
                        <tr>
                          <th scope="col">Campo</th>
                          <th scope="col">Tipo</th>
                          <th scope="col">Obrigatório</th>
                        </tr>
                      </thead>
                      <tbody>
                        {section.fields.map((field) => (
                          <tr key={`${field.location ?? 'body'}-${field.name}`}>
                            <td>
                              <div className="apis-field-name-wrap">
                                <code className="apis-inline-code">{field.name}</code>
                                {field.location ? (
                                  <span className="apis-param-in mono">{field.location}</span>
                                ) : null}
                              </div>
                              {field.description ? (
                                <div className="apis-field-desc">{field.description}</div>
                              ) : null}
                            </td>
                            <td className="mono apis-field-type">{field.type}</td>
                            <td>
                              {field.required ? (
                                <span className="badge badge-warn">Sim</span>
                              ) : (
                                <span className="badge badge-neutral">Não</span>
                              )}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                </div>
              ) : section.emptyNote ? (
                <p className="apis-schema-empty">{section.emptyNote}</p>
              ) : null}
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
}
