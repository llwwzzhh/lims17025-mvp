import { useEffect, useState } from 'react';
import { api, type Equipment } from './api';

type HistoryRow = Record<string, unknown> & { id: number };
type HistoryPage = { items: HistoryRow[]; total: number; has_more: boolean };
type HistoryKind = 'usage' | 'calibrations' | 'checks' | 'maintenance' | 'calibration-impact-assessments';

const kinds: { key: HistoryKind; label: string }[] = [
  { key: 'usage', label: '使用记录' },
  { key: 'calibrations', label: '校准记录' },
  { key: 'checks', label: '期间核查' },
  { key: 'maintenance', label: '维护记录' },
  { key: 'calibration-impact-assessments', label: '校准影响评估' },
];

function displayValue(value: unknown): string {
  if (value === null || value === undefined || value === '') return '—';
  if (typeof value === 'object') return JSON.stringify(value);
  if (typeof value === 'boolean') return value ? '是' : '否';
  return String(value);
}

export default function EquipmentHistoryWorkspace({ token, equipment }: { token: string; equipment: Equipment[] }) {
  const [equipmentId, setEquipmentId] = useState('');
  const [kind, setKind] = useState<HistoryKind>('usage');
  const [rows, setRows] = useState<HistoryRow[]>([]);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    if (!equipmentId) {
      setRows([]); setTotal(0); setHasMore(false); setError('');
      return;
    }
    let active = true;
    setLoading(true); setError('');
    api<HistoryPage>(`/api/equipment/${equipmentId}/${kind}/paged?limit=100&offset=0`, token)
      .then(page => {
        if (!active) return;
        setRows(page.items); setTotal(page.total); setHasMore(page.has_more);
      })
      .catch(e => { if (active) setError(e instanceof Error ? e.message : '设备历史记录加载失败'); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [equipmentId, kind, token]);

  async function loadMore() {
    if (!equipmentId || !hasMore || loadingMore) return;
    setLoadingMore(true); setError('');
    try {
      const page = await api<HistoryPage>(`/api/equipment/${equipmentId}/${kind}/paged?limit=100&offset=${rows.length}`, token);
      setRows(current => [...current, ...page.items]); setTotal(page.total); setHasMore(page.has_more);
    } catch (e) {
      setError(e instanceof Error ? e.message : '加载更多设备历史记录失败');
    } finally {
      setLoadingMore(false);
    }
  }

  return <article className="panel wide">
    <div className="panel-head">
      <div><h2>设备生命周期历史</h2><p>按设备查询使用、校准、期间核查、维护及校准影响评估记录。</p></div>
      <label>选择设备
        <select value={equipmentId} onChange={e => setEquipmentId(e.target.value)}>
          <option value="">请选择设备</option>
          {equipment.map(item => <option key={item.id} value={item.id}>{item.equipment_code} · {item.name}</option>)}
        </select>
      </label>
    </div>
    <div className="toolbar">
      {kinds.map(item => <button key={item.key} type="button" className={kind === item.key ? 'primary' : 'secondary'} onClick={() => setKind(item.key)} disabled={!equipmentId}>{item.label}</button>)}
    </div>
    {equipmentId && <p>已加载 {rows.length} / {total} 条</p>}
    {error && <p className="error-banner" role="status">{error}</p>}
    {!equipmentId ? <p className="muted">选择设备后查看其生命周期历史。</p> : loading ? <p>正在加载记录…</p> : rows.length === 0 ? <p className="muted">暂无{ kinds.find(item => item.key === kind)?.label }。</p> :
      <div className="history-list">
        {rows.map(row => <details key={row.id} className="history-item">
          <summary>记录 #{row.id} · {displayValue(row.created_at ?? row.started_at ?? row.calibrated_at ?? row.checked_at ?? row.performed_at ?? row.assessed_at)}</summary>
          <dl>{Object.entries(row).map(([key, value]) => <div key={key}><dt>{key}</dt><dd>{displayValue(value)}</dd></div>)}</dl>
        </details>)}
      </div>}
    {hasMore && <button type="button" className="secondary" disabled={loadingMore || loading} onClick={() => void loadMore()}>{loadingMore ? '正在加载…' : '加载更多历史记录'}</button>}
  </article>;
}
