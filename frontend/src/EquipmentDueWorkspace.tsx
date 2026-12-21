import { useEffect, useState } from 'react';
import { api } from './api';

type EquipmentDue = {
  id: number;
  equipment_code: string;
  name: string;
  status: string;
  calibration_due_at: string | null;
  maintenance_due_at: string | null;
  calibration_overdue: boolean;
  maintenance_overdue: boolean;
};

type EquipmentDuePage = {
  items: EquipmentDue[];
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
};

const PAGE_SIZE = 100;

export default function EquipmentDueWorkspace({ token }: { token: string }) {
  const [rows, setRows] = useState<EquipmentDue[]>([]);
  const [total, setTotal] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);

  async function loadPage(offset: number, append: boolean) {
    if (append && loadingMore) return;
    if (append) setLoadingMore(true);
    else setLoading(true);
    setError('');
    try {
      const page = await api<EquipmentDuePage>(
        `/api/equipment/due/paged?within_days=30&limit=${PAGE_SIZE}&offset=${offset}`,
        token,
      );
      setRows(current => append ? [...current, ...page.items] : page.items);
      setTotal(page.total);
      setHasMore(page.has_more);
    } catch (e) {
      setError(e instanceof Error ? e.message : '设备到期清单加载失败');
    } finally {
      if (append) setLoadingMore(false);
      else setLoading(false);
    }
  }

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    api<EquipmentDuePage>(`/api/equipment/due/paged?within_days=30&limit=${PAGE_SIZE}&offset=0`, token)
      .then(page => {
        if (!active) return;
        setRows(page.items);
        setTotal(page.total);
        setHasMore(page.has_more);
      })
      .catch(e => {
        if (active) setError(e instanceof Error ? e.message : '设备到期清单加载失败');
      })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [token]);

  return <div className="dashboard-grid">
    <article className="panel wide">
      <div className="panel-head">
        <div><h2>设备校准与维护到期预警</h2><p>显示已逾期及未来 30 天内到期的设备；校准和维护分别标记，不以设备状态代替有效期判断。已加载 {rows.length} / {total} 台。</p></div>
        <button className="secondary" disabled={loading || loadingMore} onClick={() => void loadPage(0, false)}>刷新</button>
      </div>
      {error && <p className="error-banner" role="status">{error}</p>}
      <table>
        <thead><tr><th>设备编号</th><th>设备名称</th><th>设备状态</th><th>校准有效期</th><th>维护到期</th><th>预警</th></tr></thead>
        <tbody>
          {rows.length ? rows.map(row => <tr key={row.id}>
            <td>{row.equipment_code}</td><td>{row.name}</td><td>{row.status}</td>
            <td>{row.calibration_due_at ? new Date(row.calibration_due_at).toLocaleDateString() : '未设置'}</td>
            <td>{row.maintenance_due_at ? new Date(row.maintenance_due_at).toLocaleDateString() : '未设置'}</td>
            <td>{[row.calibration_overdue ? '校准已逾期' : '', row.maintenance_overdue ? '维护已逾期' : ''].filter(Boolean).join('；') || '即将到期'}</td>
          </tr>) : <tr><td colSpan={6}>{loading ? '正在加载设备到期清单…' : '未来 30 天内没有到期或逾期设备'}</td></tr>}
        </tbody>
      </table>
      {hasMore && <button className="secondary" disabled={loading || loadingMore} onClick={() => void loadPage(rows.length, true)}>{loadingMore ? '正在加载…' : '加载更多设备'}</button>}
    </article>
  </div>;
}
