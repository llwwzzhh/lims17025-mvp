import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const source = (name: string) => readFileSync(fileURLToPath(new URL(name, import.meta.url)), 'utf8');

describe('usability and accessibility regression guards', () => {
  it('keeps modal dialog semantics and keyboard escape/focus handling', () => {
    const app = source('./App.tsx');
    expect(app).toContain('role="dialog"');
    expect(app).toContain('aria-modal="true"');
    expect(app).toContain("event.key === 'Escape'");
    expect(app).toContain("event.key !== 'Tab'");
    expect(app).toContain('required={field.required}');
  });

  it('keeps visible keyboard focus and reduced-motion support', () => {
    const css = source('./styles.css');
    expect(css).toContain(':focus-visible');
    expect(css).toContain('prefers-reduced-motion:reduce');
  });

  it('keeps a readable A4 print layout for tables and report views', () => {
    const css = source('./styles.css');
    expect(css).toContain('@media print');
    expect(css).toContain('@page{size:A4');
    expect(css).toContain('white-space:normal!important');
  });
});
