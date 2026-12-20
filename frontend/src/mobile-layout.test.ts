import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const stylesheet = readFileSync(new URL('./styles.css', import.meta.url), 'utf8');

function mobileRules(maxWidth: string): CSSStyleRule[] {
  const style = document.createElement('style');
  style.textContent = stylesheet;
  document.head.append(style);
  const sheet = style.sheet;
  if (!sheet) throw new Error('Application stylesheet could not be parsed');

  return Array.from(sheet.cssRules)
    .filter((rule): rule is CSSMediaRule =>
      rule.type === CSSRule.MEDIA_RULE && rule.conditionText.includes(maxWidth),
    )
    .flatMap(rule => Array.from(rule.cssRules))
    .filter((rule): rule is CSSStyleRule => rule.type === CSSRule.STYLE_RULE);
}

describe('mobile layout contract', () => {
  it('keeps primary navigation horizontally scrollable on phone widths', () => {
    const rules = mobileRules('680px');
    const styleFor = (selector: string) =>
      rules.find(rule => rule.selectorText === selector)?.style;

    expect(styleFor('.sidebar')?.getPropertyValue('position')).toBe('static');
    expect(styleFor('.sidebar nav')?.getPropertyValue('display')).toBe('flex');
    expect(styleFor('.sidebar nav')?.getPropertyValue('overflow')).toBe('auto');
    expect(styleFor('.nav-item')?.getPropertyValue('white-space')).toBe('nowrap');
    expect(styleFor('.main-area')?.getPropertyValue('margin')).toBe('0');
  });

  it('stacks data-entry forms and preserves compact phone spacing', () => {
    const rules = mobileRules('680px');
    const styleFor = (selector: string) =>
      rules.find(rule => rule.selectorText === selector)?.style;

    expect(styleFor('.form-grid')?.getPropertyValue('grid-template-columns')).toBe('1fr');
    expect(styleFor('.page-content')?.getPropertyValue('padding')).toBe('23px 14px');
    expect(styleFor('.topbar')?.getPropertyValue('padding')).toBe('0 14px');
  });

  it('keeps wide result tables scrollable instead of clipping columns', () => {
    const style = document.createElement('style');
    style.textContent = stylesheet;
    document.head.append(style);
    const tableRule = Array.from(style.sheet?.cssRules ?? [])
      .find((rule): rule is CSSStyleRule =>
        rule.type === CSSRule.STYLE_RULE && (rule as CSSStyleRule).selectorText === '.table-wrap',
      );
    expect(tableRule?.style.getPropertyValue('overflow')).toBe('auto');
  });
});
