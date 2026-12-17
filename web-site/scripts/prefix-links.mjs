// Astro prefixes generated bundles. Authored links in Markdown and HTML
// still point to the domain root, including URLs in static redirects.
import { readdir, readFile, writeFile } from 'node:fs/promises';
import { JSDOM } from 'jsdom';

const base = (process.env.DOCS_BASE || '/').replace(/\/$/, '');
if (!base) process.exit(0);
const root = new URL('../dist/', import.meta.url);
function prefix(url) {
  if (!url.startsWith('/') || url.startsWith('//') || url.startsWith(base + '/')) return url;
  return base + url;
}

for (const file of await readdir(root, { recursive: true })) {
  if (!file.endsWith('.html')) continue;
  const path = new URL(file.replaceAll('\\', '/'), root);
  const dom = new JSDOM(await readFile(path, 'utf8'));
  const { document } = dom.window;
  for (const attr of ['href', 'src']) {
    for (const node of document.querySelectorAll('[' + attr + ']')) {
      node.setAttribute(attr, prefix(node.getAttribute(attr)));
    }
  }
  for (const meta of document.querySelectorAll('meta[http-equiv="refresh"]')) {
    meta.content = meta.content.replace(/url=(.*)$/i, (_, url) => 'url=' + prefix(url));
  }
  await writeFile(path, dom.serialize());
  dom.window.close();
}
