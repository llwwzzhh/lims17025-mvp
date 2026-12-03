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

export default function EquipmentDueWorkspace({ token }: { token: string }) {
  const [rows, setRows] = useState<EquipmentDue[]>([]);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  async function load() {
    setLoading(true);
    setError('');
    try {
      setRows(await api<EquipmentDue[]>('/api/equipment/due?within_days=30', token));
    } catch (e) {
      setError(e instanceof Error ? e.message : '设备到期清单加载失败');
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    let active = true;
    api<EquipmentDue[]>('/api/equipment/due?within_days=30', token)
      .then(value => { if (active) setRows(value); })
      .catch(e => { if (active) setError(e instanceof Error ? e.message : '设备到期清单加载失败'); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [token]);

  return <div className="dashboard-grid">
    <article className="panel wide">
      <div className="panel-head">
        <div><h2>设备校准与维护到期预警</h2><p>显示已逾期及未来 30 天内到期的设备；校准和维护分别标记，不以设备状态代替有效期判断。</p></div>
        <button className="secondary" disabled={loading} onClick={() => void load()}>刷新</button>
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
    </article>
  </div>;
}
