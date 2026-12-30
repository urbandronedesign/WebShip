// Credits page of the menu: the Sketchfab attribution of <Project>/WebShip/credits.json (webship/credits.py reads it
// from the .udatasmith at intake). CC-BY makes naming the author a condition of the licence, so a published scene shows
// it. Pure helpers here (tested headless); main.js adds the page with variants.setPage('credits', ...) only when the
// file exists and holds an entry: a missing file is the normal case (a scene with no Sketchfab props) and stays silent.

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

export async function loadCredits(url = 'scene/credits.json') {
  try { const r = await fetch(url); return r.ok ? parseCredits(await r.json()) : []; } catch { return []; }
}

// the menu page: variants.setPage('credits', creditsPage(list)). Text only; the panel splits a long list over sheets.
export function creditsPage(list) {
  return {
    tab: 'Credits', title: 'Credits',
    entries: list.map(c => ({ title: c.name + (c.count > 1 ? ` (x${c.count})` : ''), sub: c.author + (c.licence ? `, ${c.licence}` : '') })),
    status: () => `${list.length} model${list.length === 1 ? '' : 's'}: names, authors and licences as published on Sketchfab`,
  };
}
