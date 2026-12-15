import { readdir, readFile } from 'node:fs/promises';
import { JSDOM } from 'jsdom';

const root = new URL('../dist/', import.meta.url);
const origin = 'https://docs.invalid';
const files = new Set((await readdir(root, { recursive: true })).map(path => path.replaceAll('\\', '/')));
const anchors = new Map();
const links = [];

for (const file of files) {
  if (!file.endsWith('index.html')) continue;
  const path = '/' + file.slice(0, -'index.html'.length);
  const { window } = new JSDOM(await readFile(new URL(file, root), 'utf8'));
  const document = window.document;
  anchors.set(path, new Set([...document.querySelectorAll('[id]')].map(node => node.id)));
  for (const node of document.querySelectorAll('a[href]')) {
    const url = new URL(node.getAttribute('href'), origin + path);
    if (url.origin === origin) links.push({ path, url });
  }
  window.close();
}

const failures = new Set();
for (const { path, url } of links) {
  const target = anchors.get(url.pathname.replace(/\/?$/, '/'));
  if (!target && files.has(url.pathname.slice(1))) continue;
  if (!target || (url.hash && !target.has(decodeURIComponent(url.hash.slice(1))))) {
    failures.add(path + ' -> ' + url.pathname + url.hash);
  }
}
for (const failure of failures) console.error(failure);
console.log(`Checked ${links.length} local links in ${anchors.size} pages. Found ${failures.size} broken links.`);
if (failures.size || !links.length) process.exitCode = 1;
