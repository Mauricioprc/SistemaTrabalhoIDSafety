// Gráficos do painel em SVG puro. Só recebe números (nada de texto vindo do banco entra no SVG).
(function () {
    'use strict';
    var NS = 'http://www.w3.org/2000/svg';
    var MESES = ['jan', 'fev', 'mar', 'abr', 'mai', 'jun', 'jul', 'ago', 'set', 'out', 'nov', 'dez'];
    // Cores vêm do tema (style.css), para o gráfico acompanhar claro/escuro.
    var estilo = getComputedStyle(document.documentElement);
    function cor(nome, padrao) { return (estilo.getPropertyValue(nome) || '').trim() || padrao; }
    var V = {
        s1: cor('--graf-1', '#2bb24c'), s7: cor('--s7', '#9887ef'), desce: cor('--graf-desce', '#eb6263'),
        fundo: cor('--card', '#0f1d16'), ink: cor('--ink', '#e9f1ec'), ink3: cor('--ink-3', '#6f8577'),
        grade: cor('--graf-grade', 'rgba(160,220,180,.08)'), trilho: cor('--graf-trilho', 'rgba(160,220,180,.10)'),
        cruz: cor('--graf-cruz', 'rgba(200,210,255,.35)')
    };
    var CORES = { sobe: V.s1, desce: V.desce };

    function el(tag, attrs, pai) {
        var e = document.createElementNS(NS, tag);
        for (var k in attrs) e.setAttribute(k, attrs[k]);
        if (pai) pai.appendChild(e);
        return e;
    }
    function brl(centavos) {
        var r = centavos / 100;
        if (Math.abs(r) >= 1e6) return 'R$ ' + (r / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 2 }) + ' mi';
        if (Math.abs(r) >= 1e4) return 'R$ ' + (r / 1e3).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + ' mil';
        return 'R$ ' + r.toLocaleString('pt-BR', { maximumFractionDigits: 0 });
    }
    function eixo(v) {
        var r = v / 100;
        if (r >= 1e6) return (r / 1e6).toLocaleString('pt-BR', { maximumFractionDigits: 1 }) + ' mi';
        if (r >= 1e3) return Math.round(r / 1e3) + ' mil';
        return String(Math.round(r));
    }
    function passoBonito(max) {
        var bruto = max / 5, pot = Math.pow(10, Math.floor(Math.log10(bruto || 1)));
        var n = bruto / pot;
        return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 2.5 ? 2.5 : n <= 5 ? 5 : 10) * pot;
    }
    var gradientes = 0;
    function gradiente(svg, cor, opacidade) {
        var id = 'g' + (gradientes++);
        var g = el('linearGradient', { id: id, x1: 0, x2: 0, y1: 0, y2: 1 }, el('defs', {}, svg));
        el('stop', { offset: 0, 'stop-color': cor, 'stop-opacity': opacidade }, g);
        el('stop', { offset: 1, 'stop-color': cor, 'stop-opacity': 0 }, g);
        return 'url(#' + id + ')';
    }

    // Minigráfico dos cards de indicador.
    document.querySelectorAll('svg.js-spark').forEach(function (svg) {
        var serie = JSON.parse(svg.dataset.serie || '[]');
        if (serie.length < 2) return;
        var cor = CORES[svg.dataset.cor] || CORES.sobe;
        var mn = Math.min.apply(null, serie), mx = Math.max.apply(null, serie);
        var pts = serie.map(function (v, i) { return [i * 200 / (serie.length - 1), 42 - (v - mn) / ((mx - mn) || 1) * 34]; });
        var linha = 'M' + pts.map(function (p) { return p.join(','); }).join('L');
        el('path', { d: linha + 'L200,46L0,46Z', fill: gradiente(svg, cor, 0.35) }, svg);
        el('path', { d: linha, fill: 'none', stroke: cor, 'stroke-width': 2, 'vector-effect': 'non-scaling-stroke' }, svg);
    });

    // Faturamento real dos últimos 24 meses na tabela de risco (sem previsão).
    document.querySelectorAll('svg.js-spark-linha').forEach(function (svg) {
        var serie = JSON.parse(svg.dataset.serie || '[]');
        if (!serie.length) return;
        var pedidos = JSON.parse(svg.dataset.pedidos || '[]');
        var fim = (svg.dataset.fim || '').split('-');
        var anoFim = parseInt(fim[0], 10), mesFim = parseInt(fim[1], 10);
        var n = serie.length;
        var mx = Math.max.apply(null, serie) || 1;
        function px(i) { return i * 118 / (n - 1) + 1; }
        function py(v) { return 21 - v / mx * 18; }
        var pts = serie.map(function (v, i) { return px(i) + ',' + py(v); });
        el('polyline', { points: pts.join(' '), fill: 'none', stroke: V.desce, 'stroke-width': 1.6, 'stroke-linejoin': 'round' }, svg);
        if (isNaN(anoFim) || isNaN(mesFim)) return;
        var ponto = el('circle', { r: 3, fill: V.desce, stroke: V.fundo, 'stroke-width': 1.5, opacity: 0 }, svg);
        var alvo = el('rect', { x: 0, y: 0, width: 120, height: 24, fill: 'transparent' }, svg);
        svg.removeAttribute('aria-hidden');
        alvo.addEventListener('mousemove', function (e) {
            var caixa = svg.getBoundingClientRect();
            var i = Math.max(0, Math.min(n - 1, Math.round(((e.clientX - caixa.left) * 120 / caixa.width - 1) / (118 / (n - 1)))));
            var atras = n - 1 - i;
            var m = mesFim - 1 - atras, a = anoFim;
            while (m < 0) { m += 12; a -= 1; }
            ponto.setAttribute('cx', px(i)); ponto.setAttribute('cy', py(serie[i])); ponto.setAttribute('opacity', 1);
            var txt = MESES[m] + '/' + a + ': ' + (serie[i] ? brl(serie[i]) : 'sem compra');
            if (pedidos.length && serie[i]) txt += ' (' + (pedidos[i] || 0).toLocaleString('pt-BR') + (pedidos[i] === 1 ? ' pedido)' : ' pedidos)');
            if (i === n - 1) txt += '\n(mês em andamento)';
            alvo.setAttribute('data-tip', txt);
        });
        alvo.addEventListener('mouseleave', function () { ponto.setAttribute('opacity', 0); });
    });

    // Rosca das linhas de produto.
    var rosca = document.getElementById('rosca-linhas');
    if (rosca) {
        var valores = JSON.parse(rosca.dataset.valores || '[]');
        var total = valores.reduce(function (a, b) { return a + b; }, 0);
        var cores = [V.s1, V.s7];
        var cx = 100, cy = 100, r = 80, w = 24, a0 = -Math.PI / 2, folga = valores.filter(Boolean).length > 1 ? 0.025 : 0;
        if (!total) {
            el('circle', { cx: cx, cy: cy, r: r - w / 2, fill: 'none', stroke: V.trilho, 'stroke-width': w }, rosca);
        }
        valores.forEach(function (v, i) {
            if (!v) return;
            var a1 = a0 + v / total * 2 * Math.PI;
            if (v === total) {
                el('circle', { cx: cx, cy: cy, r: r - w / 2, fill: 'none', stroke: cores[i], 'stroke-width': w }, rosca);
            } else {
                var A = a0 + folga / 2, B = a1 - folga / 2, big = (B - A) > Math.PI ? 1 : 0;
                var P = function (a, rr) { return [cx + rr * Math.cos(a), cy + rr * Math.sin(a)]; };
                var p1 = P(A, r), p2 = P(B, r), p3 = P(B, r - w), p4 = P(A, r - w);
                el('path', { d: 'M' + p1 + 'A' + r + ',' + r + ' 0 ' + big + ' 1 ' + p2 + 'L' + p3 + 'A' + (r - w) + ',' + (r - w) + ' 0 ' + big + ' 0 ' + p4 + 'Z', fill: cores[i] }, rosca);
            }
            a0 = a1;
        });
        var t = el('text', { x: 100, y: 98, 'text-anchor': 'middle', 'class': 'rotulo-forte', style: 'font-size:18px;font-weight:700;fill:' + V.ink }, rosca);
        t.textContent = brl(total);
        var t2 = el('text', { x: 100, y: 117, 'text-anchor': 'middle', style: 'font-size:11px;fill:' + V.ink3 }, rosca);
        t2.textContent = rosca.dataset.rotulo || '';
    }

    // Faturamento mês a mês: ano atual (linha cheia) x anterior (tracejada), com dica ao passar o mouse.
    var svg = document.getElementById('grafico-mensal');
    var fonte = document.getElementById('dados-mensal');
    if (svg && fonte) {
        var d = JSON.parse(fonte.textContent);
        var W = 760, H = 270, L = 56, R = 14, T = 14, B = 28;
        var prev = d.previsao || [];
        var todos = d.atual.concat(d.anterior, prev).filter(function (v) { return v != null; });
        var passo = passoBonito(Math.max.apply(null, todos.concat([1])));
        var max = Math.ceil(Math.max.apply(null, todos.concat([1])) / passo) * passo;
        var x = function (i) { return L + i * (W - L - R) / 11; };
        var y = function (v) { return T + (1 - v / max) * (H - T - B); };
        for (var v = 0; v <= max + 1; v += passo) {
            el('line', { x1: L, x2: W - R, y1: y(v), y2: y(v), stroke: V.grade }, svg);
            el('text', { x: L - 8, y: y(v) + 4, 'text-anchor': 'end' }, svg).textContent = v ? eixo(v) : '0';
        }
        MESES.forEach(function (m, i) { el('text', { x: x(i), y: H - 8, 'text-anchor': 'middle' }, svg).textContent = m; });
        var caminho = function (serie) {
            var s = '';
            serie.forEach(function (v, i) { if (v != null) s += (s && serie[i - 1] != null ? 'L' : 'M') + x(i) + ',' + y(v); });
            return s;
        };
        var ultimo = -1;
        d.atual.forEach(function (v, i) { if (v != null) ultimo = i; });
        // Mês em andamento: fica fora da linha cheia e aparece só como ponto vazado com traço.
        var parcial = d.mes_parcial ? d.mes_parcial - 1 : -1;
        var cheia = d.atual.map(function (v, i) { return i === parcial ? null : v; });
        var temPrev = prev.some(function (v) { return v != null; });
        if (temPrev && parcial === ultimo) ultimo = parcial - 1;
        if (!temPrev && parcial === ultimo && parcial > 0 && d.atual[parcial - 1] != null) {
            el('path', { d: 'M' + x(parcial - 1) + ',' + y(d.atual[parcial - 1]) + 'L' + x(parcial) + ',' + y(d.atual[parcial]), fill: 'none', stroke: V.s1, 'stroke-width': 1.5, 'stroke-dasharray': '2 4', opacity: 0.8 }, svg);
            el('circle', { cx: x(parcial), cy: y(d.atual[parcial]), r: 4, fill: V.fundo, stroke: V.s1, 'stroke-width': 2 }, svg);
            ultimo = parcial - 1;
        }
        if (ultimo >= 0) {
            el('path', { d: caminho(cheia) + 'L' + x(ultimo) + ',' + y(0) + 'L' + x(0) + ',' + y(0) + 'Z', fill: gradiente(svg, V.s1, 0.28) }, svg);
        }
        el('path', { d: caminho(d.anterior), fill: 'none', stroke: V.ink3, 'stroke-width': 2, 'stroke-dasharray': '5 4' }, svg);
        el('path', { d: caminho(cheia), fill: 'none', stroke: V.s1, 'stroke-width': 2.5 }, svg);
        // Previsão dos meses que não fecharam: pontilhado verde a partir do último mês fechado, pontos vazados.
        if (temPrev) {
            var serieP = prev.map(function (v, i) { return (i === ultimo && ultimo >= 0) ? d.atual[i] : v; });
            el('path', { d: caminho(serieP), fill: 'none', stroke: V.s1, 'stroke-width': 2, 'stroke-dasharray': '3 4', opacity: 0.9 }, svg);
            prev.forEach(function (v, i) {
                if (v != null) el('circle', { cx: x(i), cy: y(v), r: 4, fill: V.fundo, stroke: V.s1, 'stroke-width': 2 }, svg);
            });
        }
        if (ultimo >= 0) {
            el('circle', { cx: x(ultimo), cy: y(d.atual[ultimo]), r: 4, fill: V.s1, stroke: V.fundo, 'stroke-width': 2 }, svg);
        }
        var cruz = el('line', { y1: T, y2: H - B, stroke: V.cruz, opacity: 0 }, svg);
        var ponto = el('circle', { r: 5, fill: V.s1, stroke: V.fundo, 'stroke-width': 2, opacity: 0 }, svg);
        var alvo = el('rect', { x: L, y: T, width: W - L - R, height: H - T - B, fill: 'transparent' }, svg);
        alvo.addEventListener('mousemove', function (e) {
            var caixa = svg.getBoundingClientRect();
            var px = (e.clientX - caixa.left) * W / caixa.width;
            var i = Math.max(0, Math.min(11, Math.round((px - L) / ((W - L - R) / 11))));
            cruz.setAttribute('x1', x(i)); cruz.setAttribute('x2', x(i)); cruz.setAttribute('opacity', 1);
            var a = d.atual[i], b = d.anterior[i], pv = prev[i];
            var mostrado = pv != null ? pv : a;
            if (mostrado != null) { ponto.setAttribute('cx', x(i)); ponto.setAttribute('cy', y(mostrado)); ponto.setAttribute('opacity', 1); }
            else ponto.setAttribute('opacity', 0);
            var txt = MESES[i] + '\n' + d.ano + ': ' + (a != null ? brl(a) + ' (' + d.pedidos_atual[i].toLocaleString('pt-BR') + ' pedidos)' : '—')
                + '\n' + (d.ano_comparacao || d.ano - 1) + ': ' + brl(b) + ' (' + (d.pedidos_anterior[i] || 0).toLocaleString('pt-BR') + ' pedidos)';
            if (a != null && b) {
                var vr = (a / b - 1) * 100;
                txt += '\nVariação: ' + (vr >= 0 ? '+' : '') + vr.toFixed(1).replace('.', ',') + '%';
            }
            if (pv != null) {
                txt = MESES[i] + '\n' + d.ano + ' previsão: ' + brl(pv) + (a ? '\n(já faturado: ' + brl(a) + ')' : '')
                    + '\n' + (d.ano_comparacao || d.ano - 1) + ': ' + brl(b) + ' (' + (d.pedidos_anterior[i] || 0).toLocaleString('pt-BR') + ' pedidos)';
            } else if (d.mes_parcial && i === d.mes_parcial - 1) txt += '\n(mês em andamento)';
            alvo.setAttribute('data-tip', txt);
        });
        alvo.addEventListener('mouseleave', function () { cruz.setAttribute('opacity', 0); ponto.setAttribute('opacity', 0); });
    }
})();
