from metlife_bot.modelos import Pendencia, SnapshotMetlife


def validar(snapshot: SnapshotMetlife) -> list[Pendencia]:
    faltas = []

    def falta(campo, codigo):
        faltas.append(Pendencia(campo=campo, codigo=codigo))

    if not snapshot.aceite_metlife:
        falta("aceite_metlife", "sem_aceite")
    if not 1 <= len(snapshot.controladores) <= 4:
        falta("controladores", "limite_controladores")
    for n, c in enumerate(snapshot.controladores, 1):
        if c.pep is None:
            falta(f"controladores.{n}.pep", "pep_ausente")
        if c.pep and not c.esclarecimento.strip():
            falta(f"controladores.{n}.esclarecimento", "esclarecimento_ausente")
    requisitos = {"PJ_razao_social", "PJ_cnpj"} | set(snapshot.config.get("requisitos", []))
    for gatilho, campo in (
        ("PJ_subsidiaria_sim", "PJ_cademp"),
        ("PJ_estabelecida_brasil_nao", "PJ_pais_origem"),
        ("PJ_filiais_sim", "PJ_filial_local"),
    ):
        if snapshot.dados_pj.get(gatilho) is True:
            requisitos.add(campo)
    for campo in sorted(requisitos):
        valor = snapshot.dados_pj.get(campo, "")
        if not isinstance(valor, str):
            falta(campo, "tipo_invalido")
        elif not valor.strip():
            falta(campo, "campo_ausente")
    for d in snapshot.documentos:
        if d.situacao != "ok":
            falta("documentos", "documento_nao_aprovado")
    return faltas
