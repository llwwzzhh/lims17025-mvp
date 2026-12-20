// @ts-ignore Node's built-in fs is available in Vitest's Node runtime; frontend app code does not use it.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const stylesheet = readFileSync('src/styles.css', 'utf8');

function blockAfterToken(source: string, token: string): string {
  const tokenIndex = source.indexOf(token);
  if (tokenIndex < 0) return '';
  const openBrace = source.indexOf('{', tokenIndex + token.length - 1);
  if (openBrace < 0) return '';
  let depth = 0;
  for (let index = openBrace; index < source.length; index += 1) {
    if (source[index] === '{') depth += 1;
    if (source[index] === '}') {
      depth -= 1;
      if (depth === 0) return source.slice(openBrace + 1, index);
    }
  }
  return '';
}

function declarations(source: string, selector: string): string {
  return blockAfterToken(source, `${selector}{`);
}

const phoneLayout = blockAfterToken(stylesheet, '@media(max-width:680px)');

describe('mobile layout contract', () => {
  it('keeps primary navigation horizontally scrollable on phone widths', () => {
    expect(declarations(phoneLayout, '.sidebar')).toContain('position:static');
    expect(declarations(phoneLayout, '.sidebar nav')).toContain('display:flex');
    expect(declarations(phoneLayout, '.sidebar nav')).toContain('overflow:auto');
    expect(declarations(phoneLayout, '.nav-item')).toContain('white-space:nowrap');
    expect(declarations(phoneLayout, '.main-area')).toContain('margin:0');
  });

  it('stacks data-entry forms and preserves compact phone spacing', () => {
    expect(declarations(phoneLayout, '.form-grid')).toContain('grid-template-columns:1fr');
    expect(declarations(phoneLayout, '.page-content')).toContain('padding:23px 14px');
    expect(declarations(phoneLayout, '.topbar')).toContain('padding:0 14px');
  });

  it('keeps wide result tables scrollable instead of clipping columns', () => {
    expect(declarations(stylesheet, '.table-wrap')).toContain('overflow:auto');
  });
});
