import { useCallback, useEffect, useState } from 'react';
import { api } from './api';

type RiskItem = {
  task_id: number;
  task_code: string;
  sample_id: number;
  assigned_to: number | null;
  assignee_active: boolean;
  method_code: string | null;
  authorization_valid: boolean | null;
  execution_held: boolean;
  risk_codes: string[];
  requires_supervisor_review: boolean;
};

type Review = {
  reviewed_at: string;
  in_progress_count: number;
  at_risk_count: number;
  items: RiskItem[];
};

export default function TaskSupervisorWorkspace({
  token, canManage,
}: { token: string; canManage: boolean }) {
  const [review, setReview] = useState<Review | null>(null);
  const [error, setError] = useState('');
  const [busyTask, setBusyTask] = useState<number | null>(null);

  const load = useCallback(async () => {
    try {
      const result = await api<Review>('/api/tasks/execution-risk-review', token);
      setReview(result);
      setError('');
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载任务风险复核失败');
    }
  }, [token]);

  useEffect(() => { void load(); }, [load]);

  const intervene = async (item: RiskItem, action: 'hold' | 'resume') => {
    const reason = window.prompt(action === 'hold' ? '请输入主管暂停原因（至少 10 个字符）' : '请输入恢复执行依据（至少 10 个字符）');
    if (!reason?.trim() || reason.trim().length < 10) return;
    setBusyTask(item.task_id);
    try {
      await api(`/api/tasks/${item.task_id}/supervisor-${action}`, token, {
        method: 'POST', body: JSON.stringify({ reason: reason.trim() }),
      });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : '主管介入操作失败');
    } finally {
      setBusyTask(null);
    }
  };

  return <section className="panel task-supervisor-workspace">
    <div className="panel-head">
      <div><h2>执行中任务风险复核</h2><p>复核人员状态、方法授权和主管暂停状态</p></div>
      <button className="text-button" onClick={() => void load()}>刷新</button>
    </div>
    {error && <p className="form-error" role="alert">{error}</p>}
    {review && <>
      <div className="attention-list">
        <div><span className="attention-icon purple">i</span><p><b>{review.in_progress_count} 项执行中任务</b><small>最近复核：{new Date(review.reviewed_at).toLocaleString()}</small></p></div>
        <div><span className="attention-icon amber">!</span><p><b>{review.at_risk_count} 项需要主管关注</b><small>风险检查为只读，不会改写执行历史</small></p></div>
      </div>
      {review.items.length === 0 ? <p className="muted">当前没有执行中的任务。</p> : <div className="table-wrap"><table>
        <thead><tr><th>任务编号</th><th>执行人</th><th>方法</th><th>授权</th><th>主管状态</th><th>风险</th>{canManage && <th>操作</th>}</tr></thead>
        <tbody>{review.items.map(item => <tr key={item.task_id}>
          <td>{item.task_code}<small>样品 ID：{item.sample_id}</small></td>
          <td>{item.assigned_to ?? '未分配'}{!item.assignee_active && <small>人员不可用</small>}</td>
          <td>{item.method_code ?? '—'}</td>
          <td>{item.authorization_valid === null ? '外部执行' : item.authorization_valid ? '有效' : '失效/缺失'}</td>
          <td>{item.execution_held ? '已暂停' : '执行中'}</td>
          <td>{item.risk_codes.length ? item.risk_codes.join('、') : '无'}</td>
          {canManage && <td><div className="inline-actions">
            {!item.execution_held
              ? <button className="button-secondary" disabled={busyTask === item.task_id} onClick={() => void intervene(item, 'hold')}>主管暂停</button>
              : <button className="button-secondary" disabled={busyTask === item.task_id || !item.assignee_active || item.authorization_valid === false} onClick={() => void intervene(item, 'resume')}>恢复执行</button>}
          </div></td>}
        </tr>)}</tbody>
      </table></div>}
    </>}
  </section>;
}
