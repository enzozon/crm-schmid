// Bundle FALSO do "Seja um corretor" do Bradesco (spec 028), servido como main.f4k3h4sh.js.
// Só para os testes do robô: ids, formControlName, tipos de documento, caminhos e textos do mapa.
(function () {
  'use strict';
  const BFF = '/V2/bssi-bff-cadastro-api/v1/';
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
    ['labelAnexoRgSocio', 'CART_ID_SOCIO', 'RG do sócio'],
    ['labelAnexoCpfSocio', 'CPF_SOCIO', 'CPF do sócio'],
    ['labelAnexoSusepSocio', 'HBLTC_SUSEP_PSSOA_FIS_SOCIO', 'Habilitação SUSEP do sócio'],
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
  function radios(id, nome, opcoes, desabilitado) {
    return `<mat-radio-group id="${id}">` + opcoes.map(([v, t]) =>
      `<mat-radio-button><label><input type="radio" name="${nome}" value="${v}"` +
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
    const m = document.createElement('div');
    m.className = 'modal-erro';
    m.textContent = texto;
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
      '<div id="cookies">Usamos cookies. <button type="button">Recusar</button></div>' +
      '<p>Para se credenciar, <button class="bs-button" type="button">Clique aqui</button></p>' +
      '<p>Acompanhe sua solicitação: <button class="bs-button" type="button">Clique aqui</button></p>';
    $('#cookies button').onclick = () => $('#cookies').remove();
    document.querySelectorAll('button.bs-button')[0].onclick = () => { location.hash = '#/credenciamento'; };
    document.querySelectorAll('button.bs-button')[1].onclick = () => { location.hash = '#/acompanhamento'; };
  }

  function credenciamento() {
    app.innerHTML = '<h1>Credenciamento</h1><form id="formDoc" onsubmit="return false">' +
      radios('tipoPessoaDoc', 'tipoDoc', [['F', 'Física'], ['J', 'Jurídica']]) +
      campo('cnpj', 'CPF/CNPJ', 'autocomplete="off"') + '<div id="erroDoc" class="erro"></div>' +
      '<button type="submit" class="bs-button--avancar" disabled>Avançar</button></form>';
    const cnpj = $('#cnpj');
    const avancar = $('#formDoc button[type=submit]');
    cnpj.addEventListener('input', () => { cnpj.value = mascaraDoc(cnpj.value); avancar.disabled = true; });
    cnpj.addEventListener('blur', async () => {
      const doc = digitos(cnpj.value);
      const j = document.querySelector('input[name=tipoDoc]:checked');
      if (doc.length !== 14 || !j || j.value !== 'J') return;
      $('#erroDoc').textContent = '';
      await post('auth-fed/', {});
      const receita = await post('consulta-rbrf', { documento: doc });
      if (!receita.json || receita.json.erro) { $('#erroDoc').textContent = 'Falha na autenticação de dados.'; return; }
      const susep = await post('consulta-susep', { documento: doc });
      if (susep.json && susep.json.erro === 'invalida') { $('#erroDoc').textContent = 'Susep inválida.'; return; }
      if (!susep.json || susep.json.erro) { $('#erroDoc').textContent = 'Serviço SUSEP indisponível.'; return; }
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
    if (r.json.situacao === 'ANDAMENTO') { erro.textContent = 'Este CNPJ possui cadastro em andamento no SAP.'; return false; }
    if (r.json.situacao === 'CADASTRADO') { erro.textContent = 'Este CNPJ já possui cadastro no SAP.'; return false; }
    return true;
  }

  async function listaSucursal() {
    if (!estado.cnpj) { location.hash = '#/'; return; }
    const lista = await getJson('listaSucursais.json');
    app.innerHTML = '<h1>Escolha a sucursal</h1><div id="erroDoc" class="erro"></div>' +
      '<p>Deseja ser atendido por uma agência? ' +
      '<label><input type="radio" name="flagFiltraSegmento" value="REDE"> Sim</label> ' +
      '<label><input type="radio" name="flagFiltraSegmento" value="CORPORATE_MERCADO"> Não</label></p>' +
      '<select id="estado" disabled><option value=""></option></select> ' +
      '<select id="cidade" disabled><option value=""></option></select>' +
      '<div id="listSucursal"></div>';
    let segmento = null;
    document.querySelectorAll('input[name=flagFiltraSegmento]').forEach((r) => {
      r.addEventListener('change', () => {
        segmento = r.value;
        const ufs = [...new Set(lista.filter((s) => s.segmento === segmento).map((s) => s.uf))];
        $('#estado').innerHTML = '<option value=""></option>' + ufs.map((u) => `<option value="${u}">${u}</option>`).join('');
        $('#estado').disabled = false;
      });
    });
    $('#estado').addEventListener('change', () => {
      const cidades = [...new Set(lista.filter((s) => s.segmento === segmento && s.uf === $('#estado').value).map((s) => s.cidade))];
      $('#cidade').innerHTML = '<option value=""></option>' + cidades.map((c) => `<option value="${c}">${c}</option>`).join('');
      $('#cidade').disabled = false;
    });
    $('#cidade').addEventListener('change', () => {
      const itens = lista.filter((s) => s.segmento === segmento && s.uf === $('#estado').value && s.cidade === $('#cidade').value);
      const linha = (s, i) =>
        `<div class="sucursal">${s.codigo} - ${s.nome} - ${s.endereco} ` +
        `<button type="button" class="bs-button__sucursal" data-i="${i}">Continuar</button></div>`;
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
    const [bancos, simples] = await Promise.all([getJson('bancos.json'), getJson('simples.json')]);
    app.innerHTML = '<h1>Pessoa Jurídica</h1><form id="formPJ" onsubmit="return false">' +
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
      '<h2>Dados bancários</h2><select id="banco"><option value=""></option>' +
      bancos.map((b, i) => `<option value="${b.codigo}|${i}">${b.codigo} - ${b.nome}</option>`).join('') +
      '</select>' + campo('agencia', 'Agência') + campo('digitoAgencia', 'Dígito') +
      campo('conta', 'Conta') + campo('digitoConta', 'Dígito') +
      '<h2>Proposta de atuação</h2>' + PRODUTOS.map(([n, t]) => checkbox(n, t, false)).join('') +
      '<h2>Simples Nacional</h2>' + radios('simples', 'simples', [['X', 'Optante'], ['N', 'Não optante']]) +
      '<div id="blocoIss"></div>' +
      '<h2>Anexos</h2>' + ANEXOS_EMPRESA.map(([id, tipo, t]) =>
        `<div class="campo">${t}: <input type="file" id="${id}" data-tipo="${tipo}"> <span class="nome-anexo"></span></div>`).join('') +
      '<h2>Sócios</h2><button type="button" id="incluirSocio">Incluir Sócio</button><div id="painel"></div>' +
      '<table id="listaSocios"><thead><tr><th>CPF</th><th>Tipo</th><th>Quota</th></tr></thead><tbody></tbody></table>' +
      '<p><label><input type="checkbox" id="declaracao1"> Declaro que as informações são verdadeiras.</label></p>' +
      '<div id="validacao"></div><button type="submit" class="bs-button">Validar</button></form>';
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
    $('#incluirSocio').onclick = abrirPainel;
    $('#formPJ button[type=submit]').onclick = validarOuSalvar;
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
      $(rua).value = j.logradouro; $(bairro).value = j.bairro; $(cidade).value = j.cidade;
      $(uf).value = j.uf; $(pais).value = 'BRASIL';
    });
  }

  function ligarAnexo(entrada, nomeExigido) {
    entrada.addEventListener('change', () => {
      const arquivo = entrada.files[0];
      if (!arquivo) return;
      if (!nomeExigido()) { snackbar('Preencha o nome antes de anexar.'); return; }
      const dialogo = document.createElement('div');
      dialogo.className = 'dialogo-anexando';
      dialogo.textContent = 'Anexando...';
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

  function abrirPainel() {
    if ($('#formSocio')) return;
    ANEXOS_SOCIO.forEach(([id]) => { delete estado.anexos[id]; });
    $('#painel').innerHTML = '<div id="formSocio"><h3>Inclua um Sócio</h3>' +
      radios('tipoPessoa', 'tipoPessoaS', [['f', 'Física'], ['j', 'Jurídica']]) +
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
      '<button type="button">Salvar</button> <button type="button">Cancelar</button></div>';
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
      await post('consulta-rbrf', { documento: cpf });
      if (tipo !== '1') {
        const s = await post('consulta-susep', { documento: cpf });
        if (!s.json || s.json.erro) { snackbar('Serviço SUSEP indisponível.'); return; }
        $('#susepS').value = s.json.susep;
        const ramo = document.querySelector(`#formSocio #ramoSusepe input[value="${s.json.ramo}"]`);
        if (ramo) ramo.checked = true;
      }
      $('#nomeS').disabled = false;
    });
    const [salvar, cancelar] = document.querySelectorAll('#formSocio > button');
    cancelar.onclick = () => { $('#painel').innerHTML = ''; };
    salvar.onclick = () => {
      const tipo = document.querySelector('#tipoSocio input:checked').value;
      const exigidos = ['labelAnexoRgSocio', 'labelAnexoCpfSocio'].concat(tipo === '1' ? [] : ['labelAnexoSusepSocio']);
      if (!exigidos.every((id) => estado.anexos[id])) { snackbar('Anexe os documentos do sócio.'); return; }
      const quota = $('#montanteS') ? Number(digitos($('#montanteS').value)) : 0;
      estado.socios.push({ cpf: digitos($('#cpfCnpjS').value), tipo, quota });
      $('#listaSocios tbody').innerHTML = estado.socios.map((s) =>
        `<tr><td>***.${s.cpf.slice(3, 6)}.${s.cpf.slice(6, 9)}-**</td><td>${TIPOS_SOCIO[s.tipo]}</td><td>${s.quota}</td></tr>`).join('');
      $('#painel').innerHTML = '';
    };
  }

  function composicaoOk() {
    const n = { 1: 0, 2: 0, 3: 0 };
    estado.socios.forEach((s) => { n[s.tipo] += 1; });
    return (n[2] === 1 && n[3] === 0) || (n[3] === 1 && n[2] === 0 && n[1] >= 1);
  }

  async function validarOuSalvar() {
    const botao = $('#formPJ button[type=submit]');
    if (estado.etapa === 'form') {
      const capital = Number(digitos($('#capital').value));
      const quotas = estado.socios.reduce((t, s) => t + s.quota, 0);
      let erro = null;
      if (!ANEXOS_EMPRESA.every(([id]) => estado.anexos[id])) erro = 'Anexe todos os documentos obrigatórios.';
      else if ($('#formSocio')) erro = 'Conclua ou cancele a inclusão do sócio.';
      else if (!estado.socios.length || !composicaoOk()) erro = 'Composição societária inválida.';
      else if (capital !== quotas || estado.cfg.modal === 'capital') erro = 'O capital social deve ser igual à soma das quotas.';
      else if (!/^[A-Za-z0-9 ]{1,40}$/.test($('#nome').value)) erro = 'Razão social inválida.';
      else if (!$('#declaracao1').checked) erro = 'Marque a declaração.';
      if (erro) { modal(erro); return; }
      estado.etapa = 'validacao';
      document.querySelectorAll('#formPJ input, #formPJ select').forEach((e) => { e.disabled = true; });
      $('#validacao').innerHTML = '<h2>Validação do Dados</h2><p>Confira os dados e clique em Salvar.</p>';
      botao.textContent = 'Salvar';
      return;
    }
    botao.disabled = true;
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
    document.querySelectorAll('.modal-erro').forEach((m) => m.remove());
    (ROTAS[location.hash] || home)();
  }
  getJson('falsa-config.json').then((cfg) => { estado.cfg = cfg || {}; }).finally(() => {
    // modo sw: um Service Worker que tenta save-file/ por fora do context.route
    if (estado.cfg.sw && navigator.serviceWorker) navigator.serviceWorker.register('sw-falso.js').catch(() => {});
    window.addEventListener('hashchange', rotear);
    rotear();
  });
})();
