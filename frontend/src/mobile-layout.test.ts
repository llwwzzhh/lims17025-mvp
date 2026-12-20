import { describe, expect, it } from 'vitest';
import stylesheet from './styles.css?raw';

describe('mobile layout contract', () => {
  it('keeps primary navigation horizontally scrollable on phone widths', () => {
    expect(stylesheet).toContain('@media(max-width:680px){.sidebar{position:static');
    expect(stylesheet).toContain('.sidebar nav{display:flex;overflow:auto}');
    expect(stylesheet).toContain('.nav-item{white-space:nowrap');
    expect(stylesheet).toContain('.main-area{margin:0}');
  });

  it('stacks data-entry forms and preserves compact phone spacing', () => {
    expect(stylesheet).toContain('.form-grid{grid-template-columns:1fr}');
    expect(stylesheet).toContain('.page-content{padding:23px 14px}');
    expect(stylesheet).toContain('.topbar{height:57px;padding:0 14px}');
  });

  it('keeps wide result tables scrollable instead of clipping columns', () => {
    expect(stylesheet).toContain('.table-wrap{overflow:auto}');
  });
});
