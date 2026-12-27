const cases = [...document.querySelectorAll('details.case')];
const filters = [...document.querySelectorAll('button[data-key]')];
const search = document.getElementById('search');
const labels = cases.map(row => row.textContent.toLowerCase());
let stage = 'all';
function filter() {
  const q = search.value.trim().toLowerCase();
  let visible = 0;
  cases.forEach((row, i) => {
    const match = stage === 'all' || row.dataset.stage === stage ||
      (stage === 'slow' && row.dataset.slow === 'yes');
    row.hidden = !(match && labels[i].includes(q));
    if (!row.hidden) visible++;
  });
  filters.forEach(b => b.setAttribute('aria-pressed', String(b.dataset.key === stage)));
  document.getElementById('empty').hidden = visible > 0 || !cases.length;
  document.getElementById('visible').textContent = cases.length ? visible + ' 条' : '';
}
filters.forEach(b => b.addEventListener('click', () => {stage = b.dataset.key; filter();}));
search.addEventListener('input', filter);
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
