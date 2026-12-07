// Mostra que o sistema está trabalhando e impede o segundo clique.
// - Todo formulário enviado: o botão fica travado com "Processando…" e um segundo envio é ignorado.
// - Formulários com data-carregando="texto": também cobre a tela com um aviso (ações longas).
// - Formulários com data-download: o botão volta sozinho depois de alguns segundos (a página não muda).
// - Ao abrir outra página do sistema: barra fina no topo enquanto carrega.
(function () {
    'use strict';
    var barra = document.createElement('div');
    barra.className = 'carga-barra';
    barra.setAttribute('aria-hidden', 'true');
    document.body.appendChild(barra);

    var cobertura = document.createElement('div');
    cobertura.className = 'carga-cobertura';
    cobertura.setAttribute('role', 'status');
    cobertura.setAttribute('aria-live', 'polite');
    cobertura.innerHTML = '<div class="carga-caixa"><span class="carga-giro" aria-hidden="true"></span>' +
        '<b class="carga-texto">Processando…</b><small>Não feche nem atualize a página.</small></div>';
    document.body.appendChild(cobertura);

    function mostrarBarra() { barra.classList.add('is-on'); }
    function travarBotao(botao) {
        if (!botao || botao.dataset.cargaOriginal !== undefined) return;
        botao.dataset.cargaOriginal = botao.innerHTML;
        botao.style.minWidth = botao.offsetWidth + 'px';
        var compacto = botao.offsetWidth < 70 || !botao.textContent.trim();
        botao.innerHTML = '<span class="carga-giro carga-giro-sm" aria-hidden="true"></span>' +
            (compacto ? '' : ' Processando…');
        botao.classList.add('is-carregando');
        botao.disabled = true;
    }
    function soltar(form) {
        delete form.dataset.enviando;
        form.querySelectorAll('[data-carga-original]').forEach(function (b) {
            b.innerHTML = b.dataset.cargaOriginal;
            delete b.dataset.cargaOriginal;
            b.disabled = false;
            b.style.minWidth = '';
            b.classList.remove('is-carregando');
        });
    }

    document.addEventListener('submit', function (e) {
        var form = e.target;
        if (e.defaultPrevented || form.hasAttribute('data-sem-carga') || form.target === '_blank') return;
        if (form.dataset.enviando) { e.preventDefault(); return; }
        form.dataset.enviando = '1';
        var botao = e.submitter || form.querySelector('[type=submit], button:not([type])');
        // Espera o navegador montar os dados do envio antes de travar o botão (botão travado não é enviado).
        setTimeout(function () {
            travarBotao(botao);
            if (form.hasAttribute('data-download')) {
                setTimeout(function () { soltar(form); }, 4000);
                return;
            }
            mostrarBarra();
            var texto = form.getAttribute('data-carregando');
            if (texto) {
                cobertura.querySelector('.carga-texto').textContent = texto;
                cobertura.classList.add('is-on');
            }
        }, 0);
    });

    document.addEventListener('click', function (e) {
        if (e.defaultPrevented || e.button !== 0 || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
        var link = e.target.closest ? e.target.closest('a[href]') : null;
        if (!link || link.target || link.hasAttribute('download') || link.hasAttribute('data-bs-toggle')) return;
        var href = link.getAttribute('href');
        if (!href || href.charAt(0) === '#' || /^(mailto:|tel:|javascript:)/i.test(href)) return;
        if (link.origin !== window.location.origin) return;
        if (link.pathname === window.location.pathname && link.search === window.location.search && link.hash) return;
        mostrarBarra();
    });

    // Ao voltar pelo navegador, a página pode vir da memória com o botão ainda travado.
    window.addEventListener('pageshow', function (e) {
        if (!e.persisted) return;
        barra.classList.remove('is-on');
        cobertura.classList.remove('is-on');
        document.querySelectorAll('form[data-enviando]').forEach(soltar);
    });
})();
