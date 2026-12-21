// Simulador da tela Preços: ganho no ano se o preço subir X%, com o mesmo volume.
// Cada linha usa o reajuste geral, a menos que tenha um % próprio. O % próprio fica no banco (vale para
// todos e entra na meta); o que estava guardado só neste navegador é enviado uma vez e apagado daqui.
(function () {
    'use strict';
    var faixa = document.getElementById('prc-x');
    if (!faixa) return;
    var num = document.getElementById('prc-x-num');
    var teto = document.getElementById('prc-teto');
    var form = document.getElementById('prc-x-form');
    var sim = document.getElementById('simulador');
    var ipi = parseFloat(sim.getAttribute('data-ipi')) || 1;
    var linhas = document.querySelectorAll('#prc-tabela-clientes tbody tr');
    var CHAVE = 'precos.reajuste_linha';
    var URL = sim.getAttribute('data-salvar');
    var CSRF = sim.getAttribute('data-csrf');
    var proprios = {};
    try { proprios = JSON.parse(sim.getAttribute('data-proprios') || '{}') || {}; } catch (e) { proprios = {}; }

    function enviar(ent, pct) {
        var corpo = new URLSearchParams({ entidade: ent, pct: pct === null ? '' : String(pct), csrf_token: CSRF });
        return fetch(URL, { method: 'POST', body: corpo, credentials: 'same-origin', headers: { 'X-CSRF-Token': CSRF } })
            .then(function (r) { if (!r.ok) throw new Error(r.status); })
            .catch(function () { window.alert('Não foi possível salvar o reajuste. Atualize a página e tente de novo.'); });
    }
    function guardar(ent) { return enviar(ent, Object.prototype.hasOwnProperty.call(proprios, ent) ? proprios[ent] : null); }
    // Migração única do que estava só no navegador.
    try {
        var locais = JSON.parse(localStorage.getItem(CHAVE) || '{}') || {};
        var pend = Object.keys(locais).filter(function (k) { return !Object.prototype.hasOwnProperty.call(proprios, k); });
        pend.forEach(function (k) { proprios[k] = locais[k]; });
        Promise.all(pend.map(guardar)).then(function () { localStorage.removeItem(CHAVE); });
    } catch (e) { /* sem armazenamento */ }
    function brl(centavos) {
        var r = centavos / 100;
        if (Math.abs(r) >= 1e6) return 'R$ ' + (r / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 2 }) + ' mi';
        if (Math.abs(r) >= 1e4) return 'R$ ' + (r / 1e3).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + ' mil';
        return 'R$ ' + r.toLocaleString('pt-BR', { maximumFractionDigits: 0 });
    }
    function precoBrl(centavos) {
        return 'R$ ' + (centavos / 100).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    function pctTxt(v) { return v.toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + '%'; }
    function lerNum(v) { var n = parseFloat(String(v).replace(',', '.')); return isNaN(n) ? NaN : Math.min(Math.max(n, 0), 100); }
    function geral() { var v = lerNum(num.value); return isNaN(v) ? 0 : v; }

    function atualizar() {
        var g = geral();
        var total = 0, fatTotal = 0, ate = 0, resta = 0, nProprios = 0;
        linhas.forEach(function (tr) {
            var ent = tr.getAttribute('data-entidade');
            var proprio = Object.prototype.hasOwnProperty.call(proprios, ent);
            var x = proprio ? proprios[ent] : g;
            if (proprio) nProprios++;
            var fat = parseInt(tr.getAttribute('data-centavos'), 10) || 0;
            var tab = parseInt(tr.getAttribute('data-tabela'), 10) || 0;
            var perda = parseInt(tr.getAttribute('data-perda'), 10) || 0;
            var ganho = Math.round(fat * x / 100);
            if (teto.checked) ganho = Math.min(ganho, perda);
            var falta = Math.max(perda - ganho, 0);
            total += ganho; fatTotal += fat; ate += perda; resta += falta;

            var chip = tr.querySelector('.prc-pct-chip');
            if (chip) {
                chip.textContent = '+' + pctTxt(x);
            }
            var volta = tr.querySelector('.prc-volta');
            if (volta) volta.hidden = !proprio;

            var rot = 'com ' + pctTxt(x) + ': ';
            tr.querySelector('.prc-ganho-linha').textContent = ganho ? brl(ganho) : '—';
            tr.querySelector('.prc-fat-novo-linha').textContent = rot + brl(fat + ganho);
            var preco = parseInt(tr.getAttribute('data-preco'), 10) || 0;
            var precoTab = parseInt(tr.getAttribute('data-preco-tabela'), 10) || 0;
            var novo = Math.round(preco * (1 + x / 100));
            if (teto.checked && precoTab) novo = Math.min(novo, Math.max(preco, precoTab));
            var cel = tr.querySelector('.prc-preco-novo b');
            if (cel) cel.textContent = precoBrl(novo);
        });
        document.querySelectorAll('.prc-x-rot').forEach(function (s) { s.textContent = g.toLocaleString('pt-BR', { maximumFractionDigits: 1 }); });
        document.querySelectorAll('.prc-atalho').forEach(function (b) { b.classList.toggle('is-on', parseFloat(b.getAttribute('data-x')) === g); });
        document.getElementById('prc-ganho').textContent = brl(total);
        document.getElementById('prc-ganho-ipi').textContent = brl(Math.round(total * ipi)) + ' com IPI';
        document.getElementById('prc-fat-novo').textContent = brl(fatTotal + total);
        document.getElementById('prc-fat-atual').textContent = 'hoje ' + brl(fatTotal) + ' · ' + linhas.length.toLocaleString('pt-BR') + ' clientes na conta';
        document.getElementById('prc-resta').textContent = brl(resta);
        document.getElementById('prc-tabela').textContent = 'de ' + brl(ate) + ' de diferença hoje';
        var aviso = document.getElementById('prc-proprios');
        aviso.hidden = !nProprios;
        aviso.querySelector('span').textContent = nProprios === 1 ? '1 linha com % próprio.' : nProprios + ' linhas com % próprio.';
        if (form) form.value = g;
    }
    function definirGeral(v) {
        num.value = v;
        faixa.value = Math.min(v, parseFloat(faixa.max));
        atualizar();
    }
    faixa.addEventListener('input', function () { num.value = faixa.value; atualizar(); });
    num.addEventListener('input', function () {
        var v = lerNum(num.value);
        if (!isNaN(v)) faixa.value = Math.min(v, parseFloat(faixa.max));
        atualizar();
    });
    teto.addEventListener('change', atualizar);
    document.querySelectorAll('.prc-atalho').forEach(function (b) {
        b.addEventListener('click', function () { definirGeral(parseFloat(b.getAttribute('data-x'))); });
    });
    document.getElementById('prc-limpar').addEventListener('click', function () { proprios = {}; enviar('*', null); atualizar(); });
    linhas.forEach(function (tr) {
        var ent = tr.getAttribute('data-entidade');
        var chip = tr.querySelector('.prc-pct-chip');
        var inp = tr.querySelector('.prc-pct');
        var volta = tr.querySelector('.prc-volta');
        if (!chip) return;
        function fechar(salvar) {
            if (salvar) {
                var v = lerNum(inp.value);
                if (inp.value === '' || isNaN(v) || v === geral()) delete proprios[ent]; else proprios[ent] = v;
                guardar(ent);
            }
            inp.hidden = true; chip.hidden = false;
            atualizar();
        }
        chip.addEventListener('click', function () {
            inp.value = Object.prototype.hasOwnProperty.call(proprios, ent) ? proprios[ent] : geral();
            chip.hidden = true; inp.hidden = false; inp.focus(); inp.select();
        });
        inp.addEventListener('keydown', function (e) {
            if (e.key === 'Enter') { e.preventDefault(); fechar(true); }
            if (e.key === 'Escape') fechar(false);
        });
        inp.addEventListener('blur', function () { if (!inp.hidden) fechar(true); });
        volta.addEventListener('click', function () { delete proprios[ent]; guardar(ent); atualizar(); });
    });
    atualizar();
})();
