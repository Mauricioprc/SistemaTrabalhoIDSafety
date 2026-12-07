// Simulador da tela Preços: ganho no ano se o preço subir X%, com o mesmo volume.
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

    function brl(centavos) {
        var r = centavos / 100;
        if (Math.abs(r) >= 1e6) return 'R$ ' + (r / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 2 }) + ' mi';
        if (Math.abs(r) >= 1e4) return 'R$ ' + (r / 1e3).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + ' mil';
        return 'R$ ' + r.toLocaleString('pt-BR', { maximumFractionDigits: 0 });
    }
    function precoBrl(centavos) {
        return 'R$ ' + (centavos / 100).toLocaleString('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }
    function atualizar(x) {
        if (isNaN(x) || x < 0) x = 0;
        if (x > 100) x = 100;
        var total = 0, ate = 0;
        linhas.forEach(function (tr) {
            var fat = parseInt(tr.getAttribute('data-centavos'), 10) || 0;
            var perda = parseInt(tr.getAttribute('data-perda'), 10) || 0;
            var ganho = Math.round(fat * x / 100);
            if (teto.checked) ganho = Math.min(ganho, perda);
            total += ganho;
            ate += perda;
            tr.querySelector('.prc-ganho-linha').textContent = ganho ? brl(ganho) : '—';
            var preco = parseInt(tr.getAttribute('data-preco'), 10) || 0;
            var precoTab = parseInt(tr.getAttribute('data-preco-tabela'), 10) || 0;
            var novo = Math.round(preco * (1 + x / 100));
            if (teto.checked && precoTab) novo = Math.min(novo, Math.max(preco, precoTab));
            var cel = tr.querySelector('.prc-preco-novo b');
            if (cel) cel.textContent = precoBrl(novo);
        });
        var rot = x.toLocaleString('pt-BR', { maximumFractionDigits: 1 });
        document.querySelectorAll('.prc-x-rot').forEach(function (s) { s.textContent = rot; });
        document.getElementById('prc-ganho').textContent = brl(total);
        document.getElementById('prc-ganho-ipi').textContent = brl(Math.round(total * ipi)) + ' com IPI';
        document.getElementById('prc-qtd').textContent = linhas.length.toLocaleString('pt-BR');
        document.getElementById('prc-tabela').textContent = brl(ate);
        if (form) form.value = x;
    }
    faixa.addEventListener('input', function () { num.value = faixa.value; atualizar(parseFloat(faixa.value)); });
    num.addEventListener('input', function () {
        var v = parseFloat(String(num.value).replace(',', '.'));
        if (!isNaN(v)) faixa.value = Math.min(v, parseFloat(faixa.max));
        atualizar(v);
    });
    teto.addEventListener('change', function () { atualizar(parseFloat(num.value)); });
    atualizar(parseFloat(num.value));
})();
