const form = document.querySelector('#search-form');
const input = document.querySelector('#query');
const suggestions = document.querySelector('#suggestions');
const results = document.querySelector('#results');
const grid = document.querySelector('#product-grid');
const relatedSection = document.querySelector('#related-section');
const relatedGrid = document.querySelector('#related-grid');
const errorBox = document.querySelector('#error');
const priceFormat = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
let suggestionTimer;

function text(tag, value, className) {
  const node = document.createElement(tag);
  node.textContent = value;
  if (className) node.className = className;
  return node;
}

function card(item) {
  const node = document.createElement('article');
  node.className = 'card';
  const image = text('div', '', 'card-image');
  if (item.picture) {
    const img = document.createElement('img');
    img.src = item.picture;
    img.alt = '';
    img.loading = 'lazy';
    image.append(img);
  }
  node.append(image);
  const badge = text('div', item.match_type === 'related' ? 'Дополнить решение' : item.match_type === 'alternative' ? 'Другой товар по теме' : 'Подходит под запрос', `card-badge ${item.match_type}`);
  node.append(badge, text('h3', item.title), text('div', item.category, 'card-category'), text('p', item.reason, 'card-reason'), text('div', '', 'card-spacer'), text('div', `${priceFormat.format(item.price)} ₽`, 'card-price'));
  if (item.variant_count > 1) node.append(text('div', `${item.variant_count} вариантов в каталоге`, 'card-variants'));
  const links = text('div', '', 'card-links');
  const product = text('a', 'Открыть товар ↗');
  product.href = item.url;
  product.target = '_blank';
  product.rel = 'noopener noreferrer';
  links.append(product);
  if (item.source_url) {
    const source = text('a', 'Источник ↗');
    source.href = item.source_url;
    source.target = '_blank';
    source.rel = 'noopener noreferrer';
    links.append(source);
  }
  node.append(links);
  return node;
}

async function runSearch(query) {
  const q = query.trim();
  if (!q) return;
  input.value = q;
  suggestions.hidden = true;
  errorBox.hidden = true;
  history.replaceState(null, '', `?q=${encodeURIComponent(q)}`);
  try {
    const response = await fetch(`/api/search?q=${encodeURIComponent(q)}`);
    if (!response.ok) throw new Error('Не удалось выполнить поиск');
    const data = await response.json();
    document.querySelector('#results-title').textContent = `По запросу «${q}»`;
    document.querySelector('#interpretation').textContent = data.understood_query !== q.toLowerCase() ? `Поняли как: «${data.understood_query}»` : `Показано подходящих товаров: ${data.matched_product_count}`;
    document.querySelector('#feed-date').textContent = data.feed_date ? `Снимок каталога: ${data.feed_date}` : '';
    const note = document.querySelector('#intent-note');
    note.hidden = data.intent !== 'server_hardware' && data.intent !== 'server_software';
    if (!note.hidden) note.textContent = data.intent === 'server_hardware' ? 'Показываем серверное оборудование. Для программ попробуйте «серверное ПО».' : 'Показываем программы для серверов. Для оборудования попробуйте «сервер».';
    grid.replaceChildren(...data.products.map(card));
    relatedGrid.replaceChildren(...data.related.map(card));
    results.hidden = false;
    relatedSection.hidden = !data.related.length;
    results.scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (error) {
    errorBox.textContent = error.message;
    errorBox.hidden = false;
  }
}

form.addEventListener('submit', event => { event.preventDefault(); runSearch(input.value); });
document.querySelectorAll('[data-query]').forEach(button => button.addEventListener('click', () => runSearch(button.dataset.query)));
input.addEventListener('input', () => {
  clearTimeout(suggestionTimer);
  suggestions.hidden = true;
  const q = input.value.trim();
  if (q.length < 2) return;
  suggestionTimer = setTimeout(async () => {
    try {
      const response = await fetch(`/api/suggest?q=${encodeURIComponent(q)}`);
      const items = await response.json();
      if (input.value.trim() !== q || !items.length) return;
      suggestions.replaceChildren(...items.map(item => {
        const button = text('button', item.title);
        button.type = 'button';
        button.addEventListener('click', () => runSearch(item.title));
        return button;
      }));
      suggestions.hidden = false;
    } catch (_) { suggestions.hidden = true; }
  }, 250);
});
document.addEventListener('click', event => { if (!form.contains(event.target)) suggestions.hidden = true; });
const startQuery = new URLSearchParams(location.search).get('q');
if (startQuery) runSearch(startQuery);
