#!/usr/bin/env node
// Sync or verify the shared .al-* CSS block between Full (desktop/plugin.js)
// and Market (catalog/desktop/plugin.js) without introducing runtime imports.
import { readFile, writeFile } from 'node:fs/promises';

const START = '/* === SHARED_AL_CSS_START === */';
const END = '/* === SHARED_AL_CSS_END === */';
const fullUrl = new URL('../desktop/plugin.js', import.meta.url);
const marketUrl = new URL('../catalog/desktop/plugin.js', import.meta.url);

function extractBlock(text, label) {
  const s = text.indexOf(START);
  const e = text.indexOf(END);
  if (s < 0 || e < 0 || e <= s) throw new Error(`Missing shared CSS markers in ${label}`);
  return text.slice(s, e + END.length);
}

const fullText = await readFile(fullUrl, 'utf8');
const marketText = await readFile(marketUrl, 'utf8');
const fullBlock = extractBlock(fullText, 'desktop/plugin.js');
const marketBlock = extractBlock(marketText, 'catalog/desktop/plugin.js');

if (process.argv.includes('--check')) {
  if (fullBlock !== marketBlock) {
    console.error('Shared .al-* CSS block diverged between desktop/plugin.js and catalog/desktop/plugin.js');
    process.exit(1);
  }
  console.log('Shared .al-* CSS block matches across Full and Market.');
} else if (fullBlock !== marketBlock) {
  const updated = marketText.replace(marketBlock, fullBlock);
  await writeFile(marketUrl, updated, 'utf8');
  console.log('Synced shared .al-* CSS block from desktop/plugin.js to catalog/desktop/plugin.js.');
} else {
  console.log('Already in sync.');
}
