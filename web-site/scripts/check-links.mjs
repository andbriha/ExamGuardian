import { readdir, readFile } from 'node:fs/promises';
import { JSDOM } from 'jsdom';

const root = new URL('../dist/', import.meta.url);
const base = (process.env.DOCS_BASE || '/').replace(/\/$/, '');
const origin = 'https://docs.invalid';
const files = new Set((await readdir(root, { recursive: true })).map(path => path.replaceAll('\\', '/')));
const anchors = new Map();
const links = [];
const chapters = new Set();
const listed = new Set();
const navigationErrors = [];

for (const file of files) {
  if (!file.endsWith('index.html')) continue;
  const path = base + '/' + file.slice(0, -'index.html'.length);
  const { window } = new JSDOM(await readFile(new URL(file, root), 'utf8'));
  const document = window.document;
  const article = document.querySelector('.documentation-article');
  if (article && path === base + '/docs/') {
    for (const link of article.querySelectorAll('section ol a')) {
      const target = new URL(link.href, origin).pathname.replace(/\/?$/, '/');
      if (listed.has(target)) navigationErrors.push('Duplicate chapter in guide index: ' + target);
      listed.add(target);
    }
  } else if (article) {
    chapters.add(path);
    const current = document.querySelectorAll('.documentation-sidebar details[open] a[aria-current="page"]');
    if (current.length !== 1 || current[0].getAttribute('href') !== path.slice(0, -1)) {
      navigationErrors.push('Missing or incorrect current chapter: ' + path);
    }
    const headings = [...article.querySelectorAll('h2[id]')].map(h => '#' + h.id);
    const desktopToc = [...document.querySelectorAll('.chapter-toc a')].map(a => a.getAttribute('href'));
    const mobileToc = [...article.querySelectorAll('.chapter-outline-mobile a')].map(a => a.getAttribute('href'));
    if (headings.length > 1 && (headings.join('\n') !== desktopToc.join('\n') || headings.join('\n') !== mobileToc.join('\n'))) {
      navigationErrors.push('Page outline does not match headings: ' + path);
    }
  }
  anchors.set(path, new Set([...document.querySelectorAll('[id]')].map(node => node.id)));
  for (const node of document.querySelectorAll('a[href], link[href], img[src], script[src], meta[http-equiv="refresh"]')) {
    const target = node.getAttribute('href') ?? node.getAttribute('src') ?? node.content.split('url=')[1];
    const url = new URL(target, origin + path);
    if (url.origin === origin) links.push({ path, url });
  }
  for (const image of document.querySelectorAll('.guide-example img, .tour img, .lesson img')) {
    const src = image.getAttribute('src');
    if (!src || !image.alt.trim() || image.closest('a')?.getAttribute('href') !== src) {
      navigationErrors.push('Guide image needs alt text and a matching full-size link: ' + path);
    }
  }
  if (path === base + '/') {
    const slides = document.querySelectorAll('.tour figure');
    const buttons = document.querySelectorAll('.switches button');
    if (!slides.length || slides.length !== buttons.length ||
        document.querySelectorAll('.tour figure:not([hidden])').length !== 1) {
      navigationErrors.push('The homepage needs one visible preview and a button for each slide.');
    }
  }
  if (path === base + '/docs/one-exam/') {
    const options = document.querySelectorAll('.scenario-lab input[type="radio"]');
    if (options.length !== 4 || document.querySelectorAll('.scenario-lab input:checked').length !== 1) {
      navigationErrors.push('The scenario comparison needs four choices and one initial view.');
    }
    for (const option of options) {
      const scene = option.value;
      const panel = document.querySelector('.scenario-panel.' + scene);
      if (!option.labels.length || !panel || !panel.querySelector('svg') || !panel.querySelector('.scenario-reading')) {
        navigationErrors.push('Incomplete scenario schematic: ' + scene);
      }
    }
  }
  if (path === base + '/why/') {
    const policies = document.querySelectorAll('.policy-demo input[type="radio"]');
    if (policies.length !== 3 || document.querySelectorAll('.policy-demo input:checked').length !== 1) {
      navigationErrors.push('The reconnection policy demo needs three choices and one initial view.');
    }
  }
  for (const image of document.querySelectorAll('.cover img, .story-lead img, .story-task img, .story-answer img, .story-ending img, .shots img')) {
    if (!image.alt.trim() || !image.getAttribute('src')) navigationErrors.push('Missing illustration or alt text: ' + path);
  }
  if (path === base + '/tutorials/') {
    const lessons = document.querySelectorAll('.lesson');
    if (!lessons.length) navigationErrors.push('No tutorials found.');
    for (const lesson of lessons) {
      if (!lesson.querySelector('img') || !lesson.querySelector('a[href^="/"][href*="#"]')) {
        navigationErrors.push('Missing screenshot or guide section for ' + lesson.querySelector('h2')?.textContent);
      }
    }
  }
  window.close();
}

const failures = new Set();
for (const path of chapters) {
  if (!listed.has(path)) navigationErrors.push('Chapter missing from guide index: ' + path);
}
for (const error of navigationErrors) console.error(error);
console.log(`Checked navigation for ${chapters.size} chapters. Found ${navigationErrors.length} errors.`);
for (const { path, url } of links) {
  if (!url.pathname.startsWith(base + '/')) {
    failures.add(path + ' escapes the site root -> ' + url.pathname);
    continue;
  }
  const target = anchors.get(url.pathname.replace(/\/?$/, '/'));
  if (!target && files.has(url.pathname.slice(base.length + 1))) continue;
  if (!target || (url.hash && !target.has(decodeURIComponent(url.hash.slice(1))))) {
    failures.add(path + ' -> ' + url.pathname + url.hash);
  }
}
for (const failure of failures) console.error(failure);
console.log(`Checked ${links.length} local links in ${anchors.size} pages. Found ${failures.size} broken links.`);
if (failures.size || !links.length || !chapters.size || navigationErrors.length) process.exitCode = 1;
