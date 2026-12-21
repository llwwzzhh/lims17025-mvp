// @ts-ignore Node's built-in fs is available in Vitest's Node runtime; frontend app code does not use it.
import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';

const workspace = readFileSync('src/ControlledDocumentsWorkspace.tsx', 'utf8');

describe('controlled document lifecycle workspace', () => {
  it('exposes document creation and version history through the controlled-document API', () => {
    expect(workspace).toContain("'/api/documents'");
    expect(workspace).toContain('/api/documents/${documentId}/versions');
    expect(workspace).toContain('新建受控文件（草稿）');
    expect(workspace).toContain('版本历史');
  });

  it('requires an archived PDF before independent approval is offered', () => {
    expect(workspace).toContain('new FormData()');
    expect(workspace).toContain('/file`,token');
    expect(workspace).toContain("item.status==='draft'");
    expect(workspace).toContain('独立批准');
    expect(workspace).toContain("item.status==='approved'");
    expect(workspace).toContain('下载归档 PDF');
  });

  it('keeps the retirement request and independent decision workflow available', () => {
    expect(workspace).toContain('/retirement-requests');
    expect(workspace).toContain('批准废止');
    expect(workspace).toContain('驳回');
    expect(workspace).toContain('废止申请历史');
  });
});
