// Bundle FALSO do "Seja um corretor" do Bradesco (spec 028), servido como o do site: pelo WCM,
// com o nome no parâmetro (?SRV=cmpnt&cmpntname=main.f4k3h4sh.js). Só para os testes do robô:
// ids, formControlName, componentes Angular (app-pessoa-juridica, app-socio, app-modal,
// app-anexando-arquivo-dialog), tipos de documento, caminhos e textos como no site real
// (calibração de 13/12/2026: passos 1 e 2 vistos na tela, o resto lido no bundle do site).
(function () {
  'use strict';
  const BFF = '/V2/bssi-bff-cadastro-api/v1/';
  // os JSONs moram no mesmo componente do WCM que este bundle: só muda o cmpntname
  const COMPONENTE = document.currentScript.src;
  // literal como no bundle do site: cmpntname=assets%2Fdados%2F<nome>
  const dados = (nome) => COMPONENTE.replace(/cmpntname=[^&]*/, 'cmpntname=assets%2Fdados%2F' + nome)
    .replace(/&subtype=[^&]*/, '');
  const RECEITA_FALHOU = 'Tente novamente mais tarde, falha na autenticação de dados.';
  const app = document.getElementById('app');
  const estado = { cnpj: null, sucursal: null, socios: [], anexos: {}, etapa: 'form', cfg: {} };
  const UFS = ['ES', 'MG', 'RJ', 'SP'];
  const TIPOS_SOCIO = { 1: 'Sem SUSEP', 2: 'Com SUSEP', 3: 'Responsável técnico' };
  const ANEXOS_EMPRESA = [
    ['labelAnexoCNPJ', 'CNPJ', 'Cartão CNPJ'],
    ['labelAnexoContratoSocial', 'ESTTO_SCIAL', 'Contrato social'],
    ['labelAnexoSusep', 'HBLTC_SUSEP_PSSOA_JURID', 'Habilitação SUSEP PJ'],
    ['labelAnexoInscricaoMunicipal', 'ISS', 'Inscrição municipal'],
  ];
  const ANEXOS_SOCIO = [
    ['labelAnexoRGSocio', 'CART_ID_SOCIO', 'RG Sócio Frente X Verso'],
    ['labelAnexoCPFSocio', 'CPF_SOCIO', 'CPF Sócio'],
    ['labelAnexoSusepSocio', 'HBLTC_SUSEP_PSSOA_FIS_SOCIO', 'Susep Sócio'],
  ];
  const PRODUTOS = [['produtoVida', 'Vida'], ['produtoAuto', 'Automóvel'],
    ['produtoPrevidencia', 'Previdência'], ['produtoRE', 'Residencial'],
    ['produtoSaude', 'Saúde'], ['produtoDental', 'Dental']];

  const $ = (s) => document.querySelector(s);
  const digitos = (v) => (v || '').replace(/\D/g, '');
  async function post(caminho, corpo) {
    const r = await fetch(BFF + caminho, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(corpo || {}) });
    let json = null;
    try { json = await r.json(); } catch (e) { json = null; }
    return { status: r.status, json };
  }
  async function getJson(caminho) {
    const r = await fetch(caminho);
    return r.ok ? r.json() : null;
  }
  function mascaraDoc(v) {
    const d = digitos(v).slice(0, 14);
    if (d.length <= 11) return d.replace(/(\d{3})(\d{3})(\d{3})(\d{0,2})/, '$1.$2.$3-$4');
    return d.replace(/(\d{2})(\d{3})(\d{3})(\d{4})(\d{0,2})/, '$1.$2.$3/$4-$5');
  }
  function moeda(entrada) {
    entrada.addEventListener('input', () => {
      const c = digitos(entrada.value).replace(/^0+/, '');
      if (!c) { entrada.value = ''; return; }
      const n = c.padStart(3, '0');
      const inteiro = n.slice(0, -2).replace(/\B(?=(\d{3})+(?!\d))/g, '.');
      entrada.value = 'R$ ' + inteiro + ',' + n.slice(-2);
    });
  }
  // como o Angular Material: value no mat-radio-button e no input; o input leva o nome do grupo
  function radios(id, nome, opcoes, desabilitado) {
    return `<mat-radio-group id="${id}">` + opcoes.map(([v, t]) =>
      `<mat-radio-button value="${v}"><label><input type="radio" name="${nome}" value="${v}"` +
      `${desabilitado ? ' disabled' : ''}> ${t}</label></mat-radio-button>`).join('') +
      '</mat-radio-group>';
  }
  function checkbox(nome, texto, marcado) {
    return `<mat-checkbox formcontrolname="${nome}"><label><input type="checkbox"` +
      `${marcado ? ' checked' : ''}> ${texto}</label></mat-checkbox>`;
  }
  function campo(id, rotulo, extra) {
    return `<div class="campo"><label for="${id}">${rotulo}</label> <input id="${id}" ${extra || ''}></div>`;
  }
  function selectUf(id) {
    return `<div class="campo"><select id="${id}"><option value=""></option>` +
      UFS.map((u) => `<option value="${u}">${u}</option>`).join('') + '</select></div>';
  }
  function modal(texto) {
    const m = document.createElement('app-modal');
    m.innerHTML = '<div class="bs-alert" data-alert-type="error"></div>';
    m.firstChild.textContent = texto;
    document.body.appendChild(m);
  }
  function snackbar(texto) {
    const s = document.createElement('div');
    s.className = 'snackbar erro';
    s.textContent = texto;
    app.appendChild(s);
  }

  // --- rotas ---
  function home() {
    app.innerHTML = '<h1>Seja um corretor</h1>' +
      '<div id="cookies">Usamos cookies. <button type="button">Recusar cookies</button></div>' +
      '<p>Para se credenciar, <button class="bs-button" type="button">Clique aqui</button></p>' +
      '<p>Acompanhe sua solicitação: <button class="bs-button" type="button">Clique aqui</button></p>';
    $('#cookies button').onclick = () => $('#cookies').remove();
    document.querySelectorAll('button.bs-button')[0].onclick = () => { location.hash = '#/credenciamento'; };
    document.querySelectorAll('button.bs-button')[1].onclick = () => { location.hash = '#/acompanhamento'; };
  }

  function credenciamento() {
    // como o site: rótulo "Juridica" sem acento, #cnpj com hidden até escolher Jurídica,
    // "Voltar" sem atributo type e "Avançar" type=submit
    app.innerHTML = '<app-credenciamento><h2>Credenciamento</h2><div id="erroDoc" class="erro"></div>' +
      '<form onsubmit="return false"><p>Olá! Digite seu CPF / CNPJ para continuar.</p>' +
      radios('tipoPessoa', 'mat-radio-group-0', [['f', 'Física'], ['j', 'Juridica']]) +
      '<input type="text" id="cpf" formcontrolname="cpf">' +
      '<input type="text" id="cnpj" formcontrolname="cnpj" autocomplete="off" hidden>' +
      '<button class="bs-button">Voltar</button>' +
      '<button type="submit" class="bs-button" disabled>Avançar</button></form></app-credenciamento>';
    const cnpj = $('#cnpj');
    const avancar = $('form:has(#cnpj) button[type=submit]');
    document.querySelectorAll('#tipoPessoa input').forEach((r) => r.addEventListener('change', () => {
      $('#cpf').hidden = r.value === 'j'; cnpj.hidden = r.value !== 'j';
    }));
    cnpj.addEventListener('input', () => { cnpj.value = mascaraDoc(cnpj.value); avancar.disabled = true; });
    cnpj.addEventListener('blur', async () => {
      const doc = digitos(cnpj.value);
      if (doc.length !== 14 || cnpj.hidden) return;
      $('#erroDoc').textContent = '';
      await post('auth-fed/', {});
      const receita = await post('consulta-rbrf', { documento: doc });
      if (!receita.json || receita.json.erro) { $('#erroDoc').textContent = RECEITA_FALHOU; return; }
      const susep = await post('consulta-susep', { documento: doc });
      if (susep.json && susep.json.erro === 'invalida') { $('#erroDoc').textContent = 'Susep inválida.'; return; }
      // SUSEP fora do ar: o site mostra o mesmo texto da Receita
      if (!susep.json || susep.json.erro) { $('#erroDoc').textContent = RECEITA_FALHOU; return; }
      avancar.disabled = false;
    });
    avancar.onclick = async () => {
      const r = await consultaDoc(digitos(cnpj.value));
      if (r) { estado.cnpj = digitos(cnpj.value); location.hash = '#/lista-sucursal'; }
    };
  }

  async function consultaDoc(doc) {
    const r = await post('consulta-doc/', { documento: doc });
    const erro = $('#erroDoc') || app;
    if (r.status !== 200) { erro.textContent = 'Serviço indisponível (' + r.status + ').'; return false; }
    // a tela mostra estes textos, não o ZMSG_RETORNO da API ("CPF/CNPJ já possui cadastro no SAP")
    if (r.json.situacao === 'ANDAMENTO') {
      erro.textContent = 'Foi localizado cadastro em andamento na Cia para o CPF/CNPJ informado. ' +
        'Consulte com seu protocolo ou entrar em contato com uma sucursal da Bradesco Seguros.';
      return false;
    }
    if (r.json.situacao === 'NAO_LOCALIZADO') {  // contém "localizado cadastro na CIA"
      erro.textContent = 'Não foi localizado cadastro na CIA para o CPF/CNPJ informado.';
      return false;
    }
    if (r.json.situacao === 'CADASTRADO') {
      erro.textContent = 'Foi localizado cadastro na CIA para o CPF/CNPJ. Favor entrar em contato ' +
        'com uma sucursal da Bradesco Seguros.';
      return false;
    }
    return true;
  }

  async function listaSucursal() {
    if (!estado.cnpj) { location.hash = '#/'; return; }
    const lista = await getJson(dados('listaSucursais.json'));
    // como o site: chaves do listaSucursais.json; o "Não" junta MERCADO e CORPORATE; o
    // mat-radio-button tem name/value e o input leva o nome do grupo; a UF é [ngValue]
    // (value "N: UF"), a cidade é [value]; cada item tem "Ver no mapa" (a) e "Continuar"
    const CANAIS = { REDE: ['REDE'], CORPORATE_MERCADO: ['MERCADO', 'CORPORATE'] };
    app.innerHTML = '<h1>Escolha a sucursal</h1><div id="erroDoc" class="erro"></div>' +
      '<h4>Deseja utilizar exclusivamente as agências como ponto de apoio às vendas?</h4>' +
      '<mat-radio-group layout="row">' +
      '<mat-radio-button name="flagFiltraSegmento" value="REDE"><label><input type="radio" name="mat-radio-group-1" value="REDE"> Sim</label></mat-radio-button> ' +
      '<mat-radio-button name="flagFiltraSegmento" value="CORPORATE_MERCADO"><label><input type="radio" name="mat-radio-group-1" value="CORPORATE_MERCADO"> Não</label></mat-radio-button>' +
      '</mat-radio-group>' +
      '<select id="estado" disabled><option value="0">Selecione o Estado</option></select> ' +
      '<select id="cidade" disabled><option value="0">Selecione a Cidade</option></select>' +
      '<div id="listSucursal" class="bs-media__list"></div>';
    let segmento = null;
    const doSegmento = () => lista.filter((s) => CANAIS[segmento].includes(s.descricaoCanalVenda));
    const uf = () => $('#estado').selectedOptions[0].text.trim();
    // #440: o site pede a lista de novo logo depois da 1ª. Segmento clicado com esse pedido no ar:
    // a resposta desabilita a UF e, mesmo alternando, os itens ficam nos do outro segmento
    let presos = false;
    if (estado.cfg.lista_pedida_de_novo) {
      setTimeout(() => getJson(dados('listaSucursais.json') + '&atraso=1').then(() => {
        if (!segmento) return;
        presos = true;
        $('#estado').disabled = true;
      }), 30);
    }
    document.querySelectorAll('mat-radio-button[name=flagFiltraSegmento] input').forEach((r) => {
      r.addEventListener('change', () => {
        segmento = r.value;
        // #373: segmento clicado antes da lista chegar não refiltra (UF fica vazia)
        // e o select fica com a lista velha (já com a UF), mas desabilitado
        if (estado.cfg.segmento_antes_da_lista) {
          estado.cfg.segmento_antes_da_lista = false;
          $('#estado').innerHTML = '<option value="0">Selecione o Estado</option>' +
            [...new Set(lista.map((x) => x.enderecoUf))].map((u, i) => `<option value="${i}: ${u}">${u}</option>`).join('');
          return;
        }
        // #440: a UF aparece, a lista chega depois e o redesenho a apaga (só no 1º clique)
        if (estado.cfg.lista_depois_do_clique) {
          estado.cfg.lista_depois_do_clique = false;
          segmento = null;
          const vazio = '<option value="0">Selecione o Estado</option>';
          $('#estado').innerHTML = vazio +
            [...new Set(lista.map((x) => x.enderecoUf))].map((u, i) => `<option value="${i}: ${u}">${u}</option>`).join('');
          $('#estado').disabled = false;
          getJson(dados('listaSucursais.json') + '&atraso=1').then(() => { $('#estado').innerHTML = vazio; });
          return;
        }
        if (estado.cfg.segmento_sem_lista) return;
        const ufs = [...new Set(doSegmento().map((s) => s.enderecoUf))];
        $('#estado').innerHTML = '<option value="0">Selecione o Estado</option>' +
          ufs.map((u, i) => `<option value="${i}: ${u}">${u}</option>`).join('');
        $('#estado').disabled = false;
      });
    });
    $('#estado').addEventListener('change', () => {
      if (!segmento) return;
      const cidades = [...new Set(doSegmento().filter((s) => s.enderecoUf === uf()).map((s) => s.enderecoCidade))];
      $('#cidade').innerHTML = '<option value="0">Selecione a Cidade</option>' +
        cidades.map((c) => `<option value="${c}"> ${c} </option>`).join('');
      $('#cidade').disabled = false;
    });
    $('#cidade').addEventListener('change', () => {
      const itens = presos ? lista.filter((s) => s.descricaoCanalVenda === 'REDE') :
        doSegmento().filter((s) => s.enderecoUf === uf() && s.enderecoCidade === $('#cidade').value);
      const linha = (s, i) =>
        `<div class="bs-media__item"><h4 class="bs-media__title">${s.nomeSucursal} (${s.codigoSucursal})</h4>` +
        `<p>${s.logradouro}, Nº ${s.enderecoNumero}</p>` +
        `<a class="bs-button bs-button__sucursal" href="#!">Ver no mapa</a> ` +
        `<button class="bs-button bs-button__sucursal" data-i="${i}">Continuar</button></div>`;
      const ligar = () => document.querySelectorAll('button.bs-button__sucursal').forEach((b) => {
        b.onclick = async () => {
          if (await consultaDoc(estado.cnpj)) { estado.sucursal = itens[b.dataset.i]; location.hash = '#/pessoa-juridica'; }
        };
      });
      if (!estado.cfg.lista_lenta) { $('#listSucursal').innerHTML = itens.map(linha).join(''); ligar(); return; }
      // modo lista_lenta: um item a cada 400 ms (o robô não pode parar no primeiro)
      $('#listSucursal').innerHTML = '';
      itens.forEach((s, i) => setTimeout(() => {
        $('#listSucursal').insertAdjacentHTML('beforeend', linha(s, i)); ligar();
      }, 400 * (i + 1)));
    });
  }

  async function consultarSusep() {
    $('#susep').value = '';
    document.querySelectorAll('#ramoSusepe input').forEach((i) => { i.checked = false; });
    const r = await post('consulta-susep', { documento: estado.cnpj, formulario: true });
    if (r.json && r.json.susep) {
      $('#susep').value = r.json.susep;
      const ramo = document.querySelector(`#ramoSusepe input[value="${r.json.ramo}"]`);
      if (ramo) ramo.checked = true;
    }
  }

  async function pessoaJuridica() {
    if (!estado.sucursal) { location.hash = '#/'; return; }
    estado.socios = []; estado.anexos = {}; estado.etapa = 'form';
    const [bancos, simples] = await Promise.all([getJson(dados('bancos.json')), getJson(dados('simples.json'))]);
    app.innerHTML = '<app-pessoa-juridica><h2 id="tituloPJ">Credenciamento >> Pessoa Jurídica</h2>' +
      '<form onsubmit="return false">' +
      '<h2>Dados empresariais</h2>' +
      campo('nome', 'Razão social') + campo('cpfCNPJ', 'CNPJ', 'readonly') +
      campo('dataFundacao', 'Data de fundação', 'type="date"') + campo('capital', 'Capital social') +
      campo('susep', 'SUSEP', 'readonly') + ' <i class="icon-nav-atualizar" title="Atualizar">&#8635;</i>' +
      radios('ramoSusepe', 'ramoEmpresa', [['V', 'Vida'], ['T', 'Todos os ramos']], true) +
      campo('inscrMunicipal', 'Inscrição municipal') +
      '<h2>Contato</h2>' + campo('telefone', 'Telefone') + campo('celular', 'Celular') + campo('email', 'E-mail') +
      '<h2>Endereço fiscal</h2>' + campo('cep', 'CEP') + '<div id="erroCep" class="erro"></div>' +
      campo('rua', 'Logradouro') + campo('numeroCasa', 'Número') + campo('numeroCasa2', 'Complemento') +
      campo('bairro', 'Bairro') + campo('cidade', 'Cidade', 'readonly') + selectUf('estado') +
      campo('pais', 'País', 'readonly') + checkbox('mesmoEndereco', 'Endereço comercial é o mesmo', true) +
      // value = só o código, repetido como no site (237 = Banco NEXT e Banco Bradesco)
      '<h2>Dados bancários</h2><select id="banco"><option value="">SELECIONE</option>' +
      bancos.map((b) => `<option value="${b.codigo}"> ${b.codigo} - ${b.descricao} </option>`).join('') +
      '</select>' + campo('agencia', 'Agência') + campo('digitoAgencia', 'Dígito') +
      campo('conta', 'Conta') + campo('digitoConta', 'Dígito') +
      '<h2>Proposta de atuação</h2>' + PRODUTOS.map(([n, t]) => checkbox(n, t, false)).join('') +
      '<h2>Simples Nacional</h2>' + radios('simples', 'simples', [['X', 'Optante'], ['', 'Não Optante']]) +
      '<div id="blocoIss"></div>' +
      '<h2>Anexos</h2>' + ANEXOS_EMPRESA.map(([id, tipo, t]) =>
        `<div class="campo">${t}: <input type="file" id="${id}" data-tipo="${tipo}"> <span class="nome-anexo"></span></div>`).join('') +
      // como o site: tabela com a linha "Total" no fim; painel "Inclua um Sócio" sempre no DOM
      // (mat-expanded quando aberto) com o app-socio dentro; sem botão "Incluir Sócio"
      '<h3 id="titulo-composicao-societaria">Composição Societária</h3><h3>Lista de Sócios</h3>' +
      '<table class="table-header"><thead><tr><th>#</th><th>CPF/CNPJ</th><th>Nome/Razão Social</th>' +
      '<th>Tipo de Sócio</th><th>Valor das Quotas</th></tr></thead><tbody></tbody></table>' +
      '<mat-accordion><mat-expansion-panel><mat-expansion-panel-header role="button">' +
      '<span>Inclua um Sócio</span></mat-expansion-panel-header><app-socio></app-socio>' +
      '</mat-expansion-panel></mat-accordion>' +
      '<p><label><input type="checkbox" id="declaracao1"> Declaro que as informações são verdadeiras.</label></p>' +
      '<div id="validacao"></div><div class="botao"><button class="bs-button">Voltar</button>' +
      '<button class="bs-button" id="principal">Validar</button></div></form></app-pessoa-juridica>';
    tabelaSocios();
    $('#cpfCNPJ').value = mascaraDoc(estado.cnpj);
    moeda($('#capital'));
    $('i.icon-nav-atualizar').onclick = consultarSusep;
    ligarCep('#cep', '#rua', '#bairro', '#cidade', '#estado', '#pais', '#erroCep');
    document.querySelectorAll('#simples input').forEach((r) => r.addEventListener('change', () => {
      $('#blocoIss').innerHTML = r.value !== 'X' ? '' :
        '<select id="alicotaISS"><option value=""></option>' +
        simples.map((s) => `<option value="${s.codigo}">${s.percentual}%</option>`).join('') + '</select>' +
        '<label><input type="checkbox" id="aceiteTermo"> Termo de ISS</label>';
    }));
    ANEXOS_EMPRESA.forEach(([id]) => ligarAnexo(document.getElementById(id), () => $('#nome').value));
    $('mat-expansion-panel-header').onclick = () => {
      if ($('mat-expansion-panel').classList.contains('mat-expanded')) fecharPainel(); else abrirPainel();
    };
    $('#principal').onclick = validarOuSalvar;
    if (estado.cfg.malicioso) fetch(BFF + 'save-file/', { method: 'POST', body: '{}' }).catch(() => {});
    consultarSusep();
  }

  function ligarCep(cep, rua, bairro, cidade, uf, pais, erro) {
    $(cep).addEventListener('blur', async () => {
      const d = digitos($(cep).value);
      if (d.length !== 8) return;
      $(erro).textContent = '';
      const r = await fetch(BFF + 'consulta_cep/' + d);
      if (!r.ok) { $(erro).textContent = 'CEP inválido'; return; }
      const j = await r.json();
      const endereco = estado.cfg.enderecosCep?.[d];
      $(rua).value = endereco?.logradouro ?? j.logradouro;
      $(bairro).value = endereco?.bairro ?? j.bairro;
      $(cidade).value = j.cidade;
      for (const seletor of [rua, bairro]) {
        $(seletor).disabled = endereco?.trava === 'disabled';
        $(seletor).readOnly = endereco?.trava === 'readonly';
      }
      $(uf).value = j.uf; $(pais).value = 'BRASIL';
    });
  }

  function ligarAnexo(entrada, nomeExigido) {
    entrada.addEventListener('change', () => {
      const arquivo = entrada.files[0];
      if (!arquivo) return;
      if (!nomeExigido()) { snackbar('Preencha o nome antes de anexar.'); return; }
      const dialogo = document.createElement('app-anexando-arquivo-dialog');
      dialogo.textContent = 'Anexando arquivo...';
      document.body.appendChild(dialogo);
      const leitor = new FileReader();
      leitor.onload = async () => {
        const r = await post('save-file/', { tipo: entrada.dataset.tipo, nome: arquivo.name,
          conteudo: String(leitor.result).split(',')[1] });
        dialogo.remove();
        if (r.status !== 200 || !r.json || !r.json.zidP8) { snackbar('Erro ao anexar o arquivo.'); return; }
        estado.anexos[entrada.id] = true;
        entrada.nextElementSibling.textContent = arquivo.name;
      };
      leitor.readAsDataURL(arquivo);
    });
  }

  function tabelaSocios() {
    const total = estado.socios.reduce((t, s) => t + s.quota, 0);
    $('table.table-header tbody').innerHTML = estado.socios.map((s, i) =>
      `<tr><td>${i + 1}</td><td>***.${s.cpf.slice(3, 6)}.${s.cpf.slice(6, 9)}-**</td><td>SOCIO</td>` +
      `<td>${TIPOS_SOCIO[s.tipo]}</td><td>${s.quota}</td></tr>`).join('') +
      `<tr class="ln-totais"><td></td><td></td><td></td><td><strong>Total</strong></td><td>${total}</td></tr>`;
  }

  function fecharPainel() {
    $('mat-expansion-panel').classList.remove('mat-expanded');
    $('app-socio').innerHTML = '';
  }

  function abrirPainel() {
    ANEXOS_SOCIO.forEach(([id]) => { delete estado.anexos[id]; });
    $('mat-expansion-panel').classList.add('mat-expanded');
    $('app-socio').innerHTML = '<form onsubmit="return false">' +
      radios('tipoPessoa', 'tipoPessoaS', [['f', 'Física'], ['j', 'Juridica']]) +
      radios('tipoSocio', 'tipoSocioS', Object.entries(TIPOS_SOCIO)) +
      campo('cpfCnpjS', 'CPF') + campo('nomeS', 'Nome', 'disabled') +
      campo('nascimentoS', 'Nascimento', 'type="date"') + campo('registroRNES', 'RG') +
      campo('dataExpedicaoS', 'Emissão do RG', 'type="date"') + selectUf('ufRGS') +
      campo('orgaoEmissorS', 'Órgão emissor') + campo('susepS', 'SUSEP', 'readonly') +
      radios('ramoSusepe', 'ramoSocio', [['V', 'Vida'], ['T', 'Todos os ramos']], true) +
      '<div id="blocoQuota">' + campo('montanteS', 'Quota') + '</div>' +
      campo('telefoneS', 'Telefone') + campo('celularS', 'Celular') + campo('emailS', 'E-mail') +
      campo('cepS', 'CEP') + '<div id="erroCepS" class="erro"></div>' + campo('ruaS', 'Logradouro') +
      campo('numeroS', 'Número') + campo('numero2S', 'Complemento') + campo('bairroS', 'Bairro') +
      campo('cidadeS', 'Cidade', 'readonly') + selectUf('estadoS') + campo('paisS', 'País', 'readonly') +
      ANEXOS_SOCIO.map(([id, tipo, t]) =>
        `<div class="campo anexo-socio" data-id="${id}">${t}: <input type="file" id="${id}" data-tipo="${tipo}"> <span class="nome-anexo"></span></div>`).join('') +
      '<button class="bs-button">Cancelar</button> <button class="bs-button">Limpar</button> ' +
      '<button class="bs-button">Salvar</button></form>';
    moeda($('#montanteS'));
    ligarCep('#cepS', '#ruaS', '#bairroS', '#cidadeS', '#estadoS', '#paisS', '#erroCepS');
    ANEXOS_SOCIO.forEach(([id]) => ligarAnexo(document.getElementById(id), () => $('#nomeS').value));
    document.querySelectorAll('#tipoSocio input').forEach((r) => r.addEventListener('change', () => {
      if (r.value === '3') $('#blocoQuota').innerHTML = '';
      const susep = document.querySelector('.anexo-socio[data-id=labelAnexoSusepSocio]');
      susep.hidden = r.value === '1';
    }));
    $('#cpfCnpjS').addEventListener('input', () => { $('#cpfCnpjS').value = mascaraDoc($('#cpfCnpjS').value); });
    $('#cpfCnpjS').addEventListener('blur', async () => {
      const cpf = digitos($('#cpfCnpjS').value);
      const tipo = (document.querySelector('#tipoSocio input:checked') || {}).value;
      if (cpf.length !== 11 || !tipo) return;
      const rf = await post('consulta-rbrf', { documento: cpf });
      if (rf.json && rf.json.codigo) return;  // #382: CPF não localizado, o site não libera o sócio
      if (tipo !== '1') {
        const s = await post('consulta-susep', { documento: cpf });
        if (!s.json || s.json.erro) { snackbar('Susep Inválida.'); return; }
        $('#susepS').value = s.json.susep;
        const ramo = document.querySelector(`app-socio #ramoSusepe input[value="${s.json.ramo}"]`);
        if (ramo) ramo.checked = true;
      }
      $('#nomeS').disabled = false;
    });
    const [cancelar, , salvar] = document.querySelectorAll('app-socio button.bs-button');
    cancelar.onclick = fecharPainel;
    salvar.onclick = () => {
      const tipo = document.querySelector('#tipoSocio input:checked').value;
      const exigidos = ['labelAnexoRGSocio', 'labelAnexoCPFSocio'].concat(tipo === '1' ? [] : ['labelAnexoSusepSocio']);
      if (!exigidos.every((id) => estado.anexos[id])) { snackbar('Anexe os documentos do sócio.'); return; }
      const quota = $('#montanteS') ? Number(digitos($('#montanteS').value)) : 0;
      estado.socios.push({ cpf: digitos($('#cpfCnpjS').value), tipo, quota });
      tabelaSocios();
      fecharPainel();
    };
  }

  function composicaoOk() {
    const n = { 1: 0, 2: 0, 3: 0 };
    estado.socios.forEach((s) => { n[s.tipo] += 1; });
    return (n[2] === 1 && n[3] === 0) || (n[3] === 1 && n[2] === 0 && n[1] >= 1);
  }

  async function validarOuSalvar() {
    if (estado.etapa === 'form') {
      const capital = Number(digitos($('#capital').value));
      const quotas = estado.socios.reduce((t, s) => t + s.quota, 0);
      let erro = null;
      if (!ANEXOS_EMPRESA.every(([id]) => estado.anexos[id])) erro = 'Anexe todos os documentos obrigatórios.';
      else if ($('mat-expansion-panel.mat-expanded')) erro = 'É necessário salvar os Dados do Sócio antes de validar ou salvar o Cadastro.';
      else if (!estado.socios.length || !composicaoOk()) erro = 'É obrigatório compor o quadro societário da seguinte forma: 1 Sócio com Susep + 0 ou mais Sócios sem Susep.';
      else if (capital !== quotas || estado.cfg.modal === 'capital') erro = 'Total do capital da empresa, diferente da somatória do capital dos sócios.';
      else if (!/^[A-Za-z0-9 ]{1,40}$/.test($('#nome').value)) erro = 'Razão social inválida.';
      else if (!$('#declaracao1').checked) erro = 'Marque a declaração.';
      if (erro) { modal(erro); return; }
      estado.etapa = 'validacao';
      document.querySelectorAll('app-pessoa-juridica input, app-pessoa-juridica select').forEach((e) => { e.disabled = true; });
      $('#tituloPJ').textContent = 'Credenciamento >> Pessoa Jurídica >> Validação do Dados';
      $('#validacao').innerHTML = '<p>Verifique se todos os Digite os dados estão corretos, e clique em salvar.</p>';
      // como o site: "Validar" sai e entram "Editar" e "Salvar" (outros elementos)
      $('.botao').innerHTML = '<button class="bs-button">Editar</button><button class="bs-button" id="principal">Salvar</button>';
      $('#principal').onclick = validarOuSalvar;
      return;
    }
    $('#principal').disabled = true;
    const r = await post('cadastro/pj/', { cnpj: estado.cnpj, socios: estado.socios.length });
    if (r.status === 200 && r.json && r.json.ZNUM_PROTOC) {
      estado.protocolo = String(Number(r.json.ZNUM_PROTOC));
      if (!estado.cfg.sem_tela) location.hash = '#/protocolo';
    } else {
      snackbar('Não foi possível concluir o cadastro.');
    }
  }

  function protocolo() {
    app.innerHTML = `<h1>Solicitação enviada</h1><p>PROTOCOLO - ${estado.protocolo}.</p>`;
  }

  function acompanhamento() {
    app.innerHTML = '<h1>Acompanhe sua solicitação</h1><div class="g-recaptcha"></div>';
    fetch(BFF + 'captcha-google/', { method: 'POST', body: '{}' }).catch(() => {});
  }

  const ROTAS = { '#/credenciamento': credenciamento, '#/lista-sucursal': listaSucursal,
    '#/pessoa-juridica': pessoaJuridica, '#/protocolo': protocolo, '#/acompanhamento': acompanhamento };
  function rotear() {
    document.querySelectorAll('app-modal').forEach((m) => m.remove());
    (ROTAS[location.hash] || home)();
  }
  getJson('falsa-config.json').then((cfg) => { estado.cfg = cfg || {}; }).finally(() => {
    // modo sw: um Service Worker que tenta save-file/ por fora do context.route
    if (estado.cfg.sw && navigator.serviceWorker) navigator.serviceWorker.register('sw-falso.js').catch(() => {});
    window.addEventListener('hashchange', rotear);
    rotear();
  });
})();
