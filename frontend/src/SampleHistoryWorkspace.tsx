import { useEffect, useState } from 'react';
import { api, type Sample } from './api';

type HistoryRow = Record<string, unknown> & { id: number };
type HistoryPage = { items: HistoryRow[]; total: number; has_more: boolean };
type HistoryKind = 'events' | 'custody-transfers' | 'aliquots' | 'dispositions' | 'retention-plans';
const kinds: { key: HistoryKind; label: string }[] = [
  { key: 'events', label: '样品事件' },
  { key: 'custody-transfers', label: '交接记录' },
  { key: 'aliquots', label: '分样记录' },
  { key: 'dispositions', label: '处置记录' },
  { key: 'retention-plans', label: '留样计划' },
];
function valueText(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'object') return JSON.stringify(value);
  if (typeof value === 'boolean') return value ? '是' : '否';
  return String(value);
}

export default function SampleHistoryWorkspace({ token, samples }: { token: string; samples: Sample[] }) {
  const [sampleId, setSampleId] = useState('');
  const [kind, setKind] = useState<HistoryKind>('events');
  const [rows, setRows] = useState<HistoryRow[]>([]);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!sampleId) { setRows([]); setTotal(0); setHasMore(false); setError(''); return; }
    let active = true;
    setLoading(true); setError('');
    api<HistoryPage>(`/api/samples/${sampleId}/${kind}/paged?limit=100&offset=0`, token)
      .then(page => { if (active) { setRows(page.items); setTotal(page.total); setHasMore(page.has_more); } })
      .catch(e => { if (active) setError(e instanceof Error ? e.message : '样品历史记录加载失败'); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [sampleId, kind, token]);

  async function loadMore() {
    if (!sampleId || !hasMore || loadingMore) return;
    setLoadingMore(true); setError('');
    try {
      const page = await api<HistoryPage>(`/api/samples/${sampleId}/${kind}/paged?limit=100&offset=${rows.length}`, token);
      setRows(current => [...current, ...page.items]); setTotal(page.total); setHasMore(page.has_more);
    } catch (e) { setError(e instanceof Error ? e.message : '加载更多样品历史记录失败'); }
    finally { setLoadingMore(false); }
  }

  return <article className="panel wide">
    <div className="panel-head">
      <div><h2>样品生命周期历史</h2><p>查询样品事件、保管交接、分样、处置和留样计划的可追溯记录。</p></div>
      <label>选择样品
        <select value={sampleId} onChange={e => setSampleId(e.target.value)}>
          <option value="">请选择样品</option>
          {samples.map(sample => <option key={sample.id} value={sample.id}>{sample.sample_code} · {sample.model}</option>)}
        </select>
      </label>
    </div>
    <div className="toolbar">
      {kinds.map(item => <button key={item.key} type="button" className={kind === item.key ? 'primary' : 'secondary'} onClick={() => setKind(item.key)} disabled={!sampleId}>{item.label}</button>)}
    </div>
    {sampleId && <p>已加载 {rows.length} / {total} 条</p>}
    {kind === 'retention-plans' && <p className="muted">期限状态仅提示是否到期；到期不会自动退样或销毁，必须通过留样解除申请及独立审批完成处置。</p>}
    {error && <p className="error-banner" role="status">{error}</p>}
    {!sampleId ? <p className="muted">选择样品后查看其生命周期历史。</p> : loading ? <p>正在加载记录…</p> : rows.length === 0 ? <p className="muted">暂无记录。</p> :
      <div className="history-list">
        {rows.map(row => <details key={row.id} className="history-item">
          <summary>记录 #{row.id} · {valueText(row.occurred_at ?? row.created_at ?? row.prepared_at ?? row.requested_at ?? row.retention_until)}</summary>
          <dl>{Object.entries(row).map(([key, value]) => <div key={key}><dt>{key === 'deadline_state' ? '期限状态' : key}</dt><dd>{key === 'deadline_state' ? (value === 'overdue' ? '已到期' : value === 'not_due' ? '未到期' : '非生效计划') : valueText(value)}</dd></div>)}</dl>
        </details>)}
      </div>}
    {hasMore && <button type="button" className="secondary" disabled={loadingMore || loading} onClick={() => void loadMore()}>{loadingMore ? '正在加载…' : '加载更多历史记录'}</button>}
  </article>;
}
