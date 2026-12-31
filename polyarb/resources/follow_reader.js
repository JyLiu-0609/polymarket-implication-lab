const cases = [...document.querySelectorAll('details.case')];
const filters = [...document.querySelectorAll('button[data-key]')];
const search = document.getElementById('search');
const visit = document.getElementById('visit');
const sector = document.getElementById('sector');
const labels = cases.map(row => row.textContent.toLowerCase());
let stage = 'all';
function filter() {
  const q = search.value.trim().toLowerCase();
  const pairs = new Set(), markets = new Set(), events = new Set();
  const counts = Object.fromEntries(filters.map(b => [b.dataset.key, 0]));
  let visible = 0, cross = 0, unknown = 0, initial = 0, final = 0;
  cases.forEach((row, i) => {
    const match = stage === 'all' || row.dataset.stage === stage || row.dataset.cost === stage ||
      (stage === 'slow' && row.dataset.slow === 'yes');
    const inSector = sector.value === 'all' || row.dataset.sector === sector.value;
    const inVisit = visit.value === 'all' || row.dataset.visit === visit.value;
    const eligible = inSector && inVisit && labels[i].includes(q);
    if (eligible) {
      counts.all++;
      counts[row.dataset.stage]++;
      if (row.dataset.cost) counts[row.dataset.cost]++;
      if (row.dataset.slow === 'yes') counts.slow++;
    }
    row.hidden = !(eligible && match);
    if (row.hidden) return;
    visible++;
    if (row.dataset.initialPriced === 'yes') initial++;
    if (row.dataset.finalPriced === 'yes') final++;
    pairs.add(row.dataset.pair);
    JSON.parse(row.dataset.pair).forEach(id => markets.add(id));
    const ids = JSON.parse(row.dataset.events);
    if (!ids) { unknown++; return; }
    ids.forEach(id => events.add(id));
    if (ids.length === 2) cross++;
  });
  const known = visible > unknown;
  document.getElementById('coverage').textContent = visible ?
    '当前筛选  ·  ' + markets.size + ' 个市场  ·  ' + pairs.size + ' 个无向对  ·  ' +
    (known ? events.size + ' 个已知事件 ID  ·  ' + cross + ' 次已知跨事件请求' : '事件归属未知') +
    (unknown ? '  ·  ' + unknown + ' 次归属不明' : '') +
    '  ·  原记录初始有价 ' + initial + ' 次 · 跟踪后有价 ' + final + ' 次' : '';
  filters.forEach(b => {
    b.setAttribute('aria-pressed', String(b.dataset.key === stage));
    b.querySelector('span').textContent = counts[b.dataset.key];
  });
  document.getElementById('empty').hidden = visible > 0 || !cases.length;
  document.getElementById('visible').textContent = cases.length ? visible + ' 条' : '';
}
filters.forEach(b => b.addEventListener('click', () => {stage = b.dataset.key; filter();}));
search.addEventListener('input', filter);
sector.addEventListener('change', filter);
visit.addEventListener('change', filter);
document.querySelectorAll('.points').forEach(points => {
  function show(button) {
    points.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed',String(button === b)));
    points.nextElementSibling.textContent = button.title;
    points.parentNode.querySelectorAll('.sizes').forEach(panel => {
      panel.hidden = panel.dataset.point !== button.textContent;
    });
  }
  points.addEventListener('click', event => {
    if (event.target.tagName === 'BUTTON') show(event.target);
  });
  show(points.querySelector('.priced') || points.querySelector('.limit') || points.firstElementChild);
});
filter();
