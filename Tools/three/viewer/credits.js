// Credits page of the menu: the Sketchfab attribution of <Project>/WebShip/credits.json (webship/credits.py reads it
// from the .udatasmith at intake). CC-BY makes naming the author a condition of the licence, so a published scene shows
// it. Pure helpers here (tested headless); main.js adds the page with variants.setPage('credits', ...) only when the
// file exists and holds an entry: a missing file is the normal case (a scene with no Sketchfab props) and stays silent.

export const PER_PAGE = 6;                            // entries per page: the menu panel is a fixed-height 3D plane

// credits.json -> clean entries: strings trimmed, entries without a name AND an author dropped, count >= 1 (file order kept)
export function parseCredits(json) {
  const list = json && Array.isArray(json.credits) ? json.credits : [];
  const s = v => (typeof v === 'string' ? v.trim() : '');
  const out = [];
  for (const c of list) {
    if (!c || typeof c !== 'object') continue;
    const name = s(c.name), author = s(c.author);
    if (!name && !author) continue;
    out.push({ name: name || 'Untitled', author: author || 'Unknown author', licence: s(c.licence),
               url: /^https?:\/\//i.test(s(c.url)) ? s(c.url) : '', count: Math.max(1, Math.floor(Number(c.count)) || 1) });
  }
  return out;
}

// "Armchair - Ada Lovelace (CC BY)": one button label (the canvas squeezes it to the button's width)
export const creditLabel = c => `${c.name} - ${c.author}${c.licence ? ` (${c.licence})` : ''}`;

export const pageCount = (n, per = PER_PAGE) => Math.max(1, Math.ceil(n / per));

// the buttons of page `page` (0-based, wraps): the entries, then "More" when there is a second page
export function pageItems(list, page, per = PER_PAGE) {
  const pages = pageCount(list.length, per), p = ((page % pages) + pages) % pages;
  const items = list.slice(p * per, (p + 1) * per).map((c, i) => ({ id: `c${p * per + i}`, label: creditLabel(c) }));
  if (pages > 1) items.push({ id: 'more', label: `More (${p + 1}/${pages})` });
  return items;
}

export async function loadCredits(url = 'scene/credits.json') {
  try { const r = await fetch(url); return r.ok ? parseCredits(await r.json()) : []; } catch { return []; }
}

// the menu page: variants.setPage('credits', creditsPage(list, onChange?)). Entries do nothing when pressed (they are text);
// "More" turns the page. The returned def has the same shape as the Glass and Photo pages.
export function creditsPage(list) {
  let page = 0, cb = null;
  const pages = pageCount(list.length);
  return {
    tab: 'Credits', title: 'Credits: 3D models used under licence', cols: 1, max: Math.min(list.length, PER_PAGE) + (pages > 1 ? 1 : 0),
    items: () => pageItems(list, page),
    press: id => { if (id !== 'more') return false; page = (page + 1) % pages; if (cb) cb(); return true; },
    onChange: f => { cb = f; },
    status: () => `${list.length} model${list.length === 1 ? '' : 's'}: names, authors and licences as published on Sketchfab`,
  };
}
