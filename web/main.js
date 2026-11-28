const form = document.querySelector('#search-form');
const input = document.querySelector('#query');
const suggestions = document.querySelector('#suggestions');
const results = document.querySelector('#results');
const grid = document.querySelector('#product-grid');
const relatedSection = document.querySelector('#related-section');
const relatedGrid = document.querySelector('#related-grid');
const errorBox = document.querySelector('#error');
const variantSection = document.querySelector('#variant-section');
const variantFilters = document.querySelector('#variant-filters');
const variantSummary = document.querySelector('#variant-summary');
const variantWarning = document.querySelector('#variant-warning');
const variantItems = document.querySelector('#variant-items');
const variantSource = document.querySelector('#variant-source');
const priceFormat = new Intl.NumberFormat('ru-RU', { maximumFractionDigits: 2 });
let suggestionTimer;
let currentProductKey = null;
let currentVariantFilters = {};
let variantRequestId = 0;
let searchRequestId = 0;

function variantWord(count) {
  if (count % 10 === 1 && count % 100 !== 11) return 'вариант';
  if ([2, 3, 4].includes(count % 10) && ![12, 13, 14].includes(count % 100)) return 'варианта';
  return 'вариантов';
}

async function loadVariants(productKey) {
  const requestId = ++variantRequestId;
  const selectedAtRequest = { ...currentVariantFilters };
  const params = new URLSearchParams({ product_key: productKey, ...selectedAtRequest });
  try {
    const response = await fetch(`/api/variants?${params}`);
    if (!response.ok) throw new Error('Варианты не загружены');
    const data = await response.json();
    if (currentProductKey !== productKey || requestId !== variantRequestId) return;
    if (!data.options.length) {
      variantSection.hidden = true;
      return;
    }
    variantFilters.replaceChildren();
    for (const facet of data.options) {
      const label = text('label', '', 'variant-filter');
      label.append(text('span', facet.label));
      const select = document.createElement('select');
      const any = document.createElement('option');
      any.value = '';
      any.textContent = 'Любой вариант';
      select.append(any);
      for (const value of facet.values) {
        const option = document.createElement('option');
        option.value = value;
        option.textContent = value;
        select.append(option);
      }
      select.value = currentVariantFilters[facet.key] || '';
      select.addEventListener('change', () => {
        if (select.value) currentVariantFilters[facet.key] = select.value;
        else delete currentVariantFilters[facet.key];
        loadVariants(productKey);
      });
      label.append(select);
      variantFilters.append(label);
    }
    const isFiltered = Object.keys(currentVariantFilters).length > 0;
    variantSummary.textContent = isFiltered
      ? `Подходят под выбранные параметры: ${data.matching_variants} ${variantWord(data.matching_variants)}. Уточните остальные поля, если вариантов много.`
      : `В каталоге ${data.total_variants} ${variantWord(data.total_variants)}. Выберите хотя бы один параметр, чтобы увидеть конкретные лицензии.`;
    variantWarning.hidden = !data.warning;
    variantWarning.textContent = data.warning || '';
    variantItems.replaceChildren(...data.items.map(item => {
      const row = text('div', '', 'variant-item');
      const info = text('div', '');
      info.append(text('div', item.title, 'variant-item-title'));
      info.append(text('div', Object.values(item.attributes).join(' · '), 'variant-item-attrs'));
      const action = text('div', '');
      action.append(text('div', `${priceFormat.format(item.price)} ₽`, 'variant-item-price'));
      const link = text('a', 'Открыть SKU ↗');
      link.href = item.url;
      link.target = '_blank';
      link.rel = 'noopener noreferrer';
      action.append(link);
      row.append(info, action);
      return row;
    }));
    variantSource.hidden = !data.source_url;
    if (data.source_url) variantSource.href = data.source_url;
  } catch (_) {
    if (currentProductKey === productKey && requestId === variantRequestId) variantSection.hidden = true;
  }
}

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
  const badge = text('div', item.match_type === 'related' ? 'Дополнить решение' : item.match_type === 'catalog' ? 'Пример из каталога' : item.match_type === 'adjacent' ? 'Смежный продукт' : item.match_type === 'alternative' ? 'Альтернативный товар' : item.match_type === 'variant' ? 'Вариант искомого товара' : 'Подходит под запрос', `card-badge ${item.match_type}`);
  node.append(badge, text('h3', item.title), text('div', item.category, 'card-category'));
  const attributes = [item.purpose, item.license_type, item.duration, item.certification]
    .filter(value => value && !['не определено', 'другое или отсутствует'].includes(value.toLowerCase()));
  if (attributes.length) node.append(text('div', attributes.join(' · '), 'card-attributes'));
  node.append(text('p', item.reason, 'card-reason'), text('div', '', 'card-spacer'), text('div', `${priceFormat.format(item.price)} ₽`, 'card-price'));
  if (item.variant_count > 1) node.append(text('div', 'Цена показанного SKU', 'card-price-label'));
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
  const requestId = ++searchRequestId;
  input.value = q;
  suggestions.hidden = true;
  errorBox.hidden = true;
  history.replaceState(null, '', `?q=${encodeURIComponent(q)}`);
  try {
    const response = await fetch(`/api/search?q=${encodeURIComponent(q)}`);
    if (!response.ok) throw new Error('Не удалось выполнить поиск');
    const data = await response.json();
    if (requestId !== searchRequestId) return;
    document.querySelector('#results-title').textContent = `По запросу «${q}»`;
    const interpretation = data.corrected_query
      ? `Исправили опечатку: «${data.corrected_query}»`
      : data.understood_query !== q.toLowerCase()
        ? `Поняли как: «${data.understood_query}»`
        : '';
    document.querySelector('#interpretation').textContent = data.matched_product_count
      ? `${interpretation ? `${interpretation} · ` : ''}Подходящих карточек показано: ${data.matched_product_count}`
      : 'Точных совпадений нет. Ниже показаны примеры товаров из каталога.';
    document.querySelector('#feed-date').textContent = data.feed_date ? `Снимок каталога: ${data.feed_date}` : '';
    const note = document.querySelector('#intent-note');
    note.hidden = !data.guidance?.message;
    if (!note.hidden) {
      const actions = text('div', '', 'intent-actions');
      for (const action of data.guidance.actions) {
        const button = text('button', `${action.label} →`);
        button.type = 'button';
        button.addEventListener('click', () => runSearch(action.query));
        actions.append(button);
      }
      note.replaceChildren(text('span', data.guidance.message), actions);
    }
    grid.replaceChildren(...data.products.map(card));
    relatedGrid.replaceChildren(...data.related.map(card));
    results.hidden = false;
    relatedSection.hidden = !data.related.length;
    const first = data.products[0];
    currentProductKey = first?.match_type === 'match' && first.variant_count > 1 ? first.product_key : null;
    currentVariantFilters = {};
    ++variantRequestId;
    variantFilters.replaceChildren();
    variantItems.replaceChildren();
    variantSummary.textContent = '';
    variantWarning.hidden = true;
    variantSource.hidden = true;
    variantSource.removeAttribute('href');
    variantSection.hidden = !currentProductKey;
    if (currentProductKey) loadVariants(currentProductKey);
    results.scrollIntoView({ behavior: 'smooth', block: 'start' });
  } catch (error) {
    if (requestId !== searchRequestId) return;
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
