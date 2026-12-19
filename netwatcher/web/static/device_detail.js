// Device history chart. External file because the CSP forbids inline scripts; data comes from a JSON block.
(function() {
  var canvas = document.getElementById('historyChart');
  var dataEl = document.getElementById('history-data');
  if (!canvas || !dataEl || typeof Chart === 'undefined') return;
  var raw = JSON.parse(dataEl.textContent);
  var labels = raw.map(function(r) { return r.ts.slice(0, 16).replace('T', ' '); });
  var typeMap = {arp: 1, detail: 2, offline: 0};
  var data = raw.map(function(r) { return typeMap[r.type] !== undefined ? typeMap[r.type] : 1; });
  var yLabels = [canvas.dataset.labelOffline, 'arp', 'detail'];
  new Chart(canvas, {
    type: 'line',
    data: {labels: labels, datasets: [{label: canvas.dataset.labelEvents, data: data, stepped: true,
      borderColor: '#0d6efd', backgroundColor: 'rgba(13,110,253,0.1)', fill: true, pointRadius: 3}]},
    options: {responsive: true, plugins: {legend: {display: false}},
      scales: {y: {min: 0, max: 2, ticks: {callback: function(v) { return yLabels[v] || v; }}},
               x: {ticks: {maxTicksLimit: 8, maxRotation: 45}}}}
  });
})();
