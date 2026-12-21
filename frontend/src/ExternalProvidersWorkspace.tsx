import { activateRowOnKeyDown } from './dialogAccessibility';
import { useEffect, useState } from 'react';
import { api } from './api';

type Provider = {
  id:number; provider_code:string; provider_name:string; service_category:string;
  supplied_scope:string; risk_level:string; evaluation_criteria:string; status:string;
  created_by:number; approved_by:number|null; approved_at:string|null;
  suspended_by:number|null; suspended_at:string|null; suspension_reason:string|null; created_at:string;
};
type ProviderRecurrence = { provider_id:number; provider_code:string; provider_name:string; provider_status:string; recurrence_pattern:string; occurrences:number; classification:string; first_seen:string|null; last_seen:string|null; management_action:string; };
type ProviderTask = { id:number; task_code:string; sample_id:number; template_id:number; external_provider_id:number; external_due_at:string|null; status:string; assigned_to:number|null; created_at:string; };
type ProviderPerformance = { provider_id:number; provider_code:string; provider_name:string; provider_status:string; outsourced_tasks:number; overdue_deliveries:number; rejected_reports:number; linked_nonconformities:number; overdue_capa_actions:number; failed_capa_verifications:number; score:number; risk_grade:string; recommendation:string; is_advisory:boolean; };
type Page<T> = {items:T[];total:number;limit:number;offset:number;has_more:boolean};
type ProviderEvaluationAlert = { provider_id:number; provider_code:string; provider_name:string; service_category:string; provider_status:string; alert:string; next_review_date:string|null; latest_evaluation_result:string|null; latest_evaluation_date:string|null; evaluated_by:number|null; days_until_review:number|null; };
type Evaluation = {
  id:number; provider_id:number; result:string; evaluation_date:string; next_review_date:string|null;
  criteria_summary:string; evidence_reference:string|null; evaluated_by:number; created_at:string;
};

export default function ExternalProvidersWorkspace({token,canManage,canApprove,canEvaluate}:{token:string;canManage:boolean;canApprove:boolean;canEvaluate:boolean}) {
  const [providers,setProviders]=useState<Provider[]>([]);
  const [performance,setPerformance]=useState<ProviderPerformance[]>([]);
  const [providerTasks,setProviderTasks]=useState<ProviderTask[]>([]);
  const [providerTasksTotal,setProviderTasksTotal]=useState(0);
  const [providerTasksHasMore,setProviderTasksHasMore]=useState(false);
  const [providerTasksLoadingMore,setProviderTasksLoadingMore]=useState(false);
  const [recurrences,setRecurrences]=useState<ProviderRecurrence[]>([]);
  const [evaluationAlerts,setEvaluationAlerts]=useState<ProviderEvaluationAlert[]>([]);
  const [evaluationAlertsTotal,setEvaluationAlertsTotal]=useState(0);
  const [evaluationAlertsHasMore,setEvaluationAlertsHasMore]=useState(false);
  const [evaluationAlertsLoadingMore,setEvaluationAlertsLoadingMore]=useState(false);
  const [selected,setSelected]=useState('');
  const [evaluations,setEvaluations]=useState<Evaluation[]>([]);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [form,setForm]=useState({provider_code:'',provider_name:'',service_category:'校准服务',supplied_scope:'',risk_level:'medium',evaluation_criteria:'资质能力、溯源性、服务质量、交付时效及异常响应'});
  const [evaluation,setEvaluation]=useState({result:'acceptable',evaluation_date:new Date().toISOString().slice(0,16),next_review_date:'',criteria_summary:'',evidence_reference:''});
  const [suspensionReason,setSuspensionReason]=useState('');
  async function load() {
    const rows=await api<Provider[]>('/api/laboratory/external-providers',token);
    setProviders(rows);
    const scoreRows=await api<{items:ProviderPerformance[]}>('/api/laboratory/external-providers/quality-performance',token);
    setPerformance(scoreRows.items);
    const recurrenceRows=await api<{items:ProviderRecurrence[]}>('/api/laboratory/external-providers/recurrence-analysis',token);
    setRecurrences(recurrenceRows.items);
    const alertPage=await api<Page<ProviderEvaluationAlert>>('/api/laboratory/external-providers/evaluation-alerts/paged?days_ahead=30&limit=100&offset=0',token);
    setEvaluationAlerts(alertPage.items);setEvaluationAlertsTotal(alertPage.total);setEvaluationAlertsHasMore(alertPage.has_more);
    if(selected && !rows.some(x=>String(x.id)===selected)) setSelected('');
    if(!selected && rows.length) setSelected(String(rows[0].id));
  }
  useEffect(()=>{let live=true;Promise.all([api<Provider[]>('/api/laboratory/external-providers',token),api<{items:ProviderPerformance[]}>('/api/laboratory/external-providers/quality-performance',token),api<{items:ProviderRecurrence[]}>('/api/laboratory/external-providers/recurrence-analysis',token),api<Page<ProviderEvaluationAlert>>('/api/laboratory/external-providers/evaluation-alerts/paged?days_ahead=30&limit=100&offset=0',token)]).then(([rows,scores,repeat,alerts])=>{if(live){setProviders(rows);setPerformance(scores.items);setRecurrences(repeat.items);setEvaluationAlerts(alerts.items);setEvaluationAlertsTotal(alerts.total);setEvaluationAlertsHasMore(alerts.has_more);if(rows.length)setSelected(String(rows[0].id));}}).catch(e=>{if(live)setError(e instanceof Error?e.message:'外部服务商加载失败');});return()=>{live=false;};},[token]);
  useEffect(()=>{if(!selected){setEvaluations([]);return;}let live=true;api<Evaluation[]>(`/api/laboratory/external-providers/${selected}/evaluations`,token).then(rows=>{if(live)setEvaluations(rows);}).catch(e=>{if(live)setError(e instanceof Error?e.message:'评价记录加载失败');});return()=>{live=false;};},[token,selected]);
  useEffect(()=>{if(!selected){setProviderTasks([]);setProviderTasksTotal(0);setProviderTasksHasMore(false);return;}let live=true;api<Page<ProviderTask>>(`/api/laboratory/external-providers/${selected}/tasks/paged?limit=100&offset=0`,token).then(page=>{if(live){setProviderTasks(page.items);setProviderTasksTotal(page.total);setProviderTasksHasMore(page.has_more);}}).catch(e=>{if(live)setError(e instanceof Error?e.message:'委外任务加载失败');});return()=>{live=false;};},[token,selected]);
  async function loadMoreProviderTasks(){if(!selected||providerTasksLoadingMore||!providerTasksHasMore)return;setProviderTasksLoadingMore(true);setError('');try{const page=await api<Page<ProviderTask>>(`/api/laboratory/external-providers/${selected}/tasks/paged?limit=100&offset=${providerTasks.length}`,token);setProviderTasks(current=>[...current,...page.items]);setProviderTasksTotal(page.total);setProviderTasksHasMore(page.has_more);}catch(e){setError(e instanceof Error?e.message:'加载更多委外任务失败');}finally{setProviderTasksLoadingMore(false);}}

  async function loadMoreEvaluationAlerts(){if(evaluationAlertsLoadingMore||!evaluationAlertsHasMore)return;setEvaluationAlertsLoadingMore(true);setError('');try{const page=await api<Page<ProviderEvaluationAlert>>(`/api/laboratory/external-providers/evaluation-alerts/paged?days_ahead=30&limit=100&offset=${evaluationAlerts.length}`,token);setEvaluationAlerts(current=>[...current,...page.items]);setEvaluationAlertsTotal(page.total);setEvaluationAlertsHasMore(page.has_more);}catch(e){setError(e instanceof Error?e.message:'复评预警加载失败');}finally{setEvaluationAlertsLoadingMore(false);}}
  async function run(fn:()=>Promise<unknown>,message:string){setBusy(true);setError('');try{await fn();await load();if(selected)setEvaluations(await api<Evaluation[]>(`/api/laboratory/external-providers/${selected}/evaluations`,token));setError(message);}catch(e){setError(e instanceof Error?e.message:'操作失败');}finally{setBusy(false);}}
  const current=providers.find(x=>String(x.id)===selected);
  return <div className="dashboard-grid">
    <article className="panel wide">
      <div className="panel-head"><div><h2>外部提供方控制</h2><p>管理外部校准、委外检测及其他影响检测结果的服务商；批准前必须完成评价，评价历史保留。</p></div><button className="secondary" onClick={()=>void load()}>刷新</button></div>
      <h3>服务商质量绩效（提示性评分）</h3>
      <p>评分仅用于风险识别和管理评审，不会自动暂停服务商。扣分规则：拒收报告每项10分（最多40）、逾期交付每项5分（最多30）、关联不符合每项4分（最多20）、逾期CAPA每项5分（最多20）、CAPA验证失败每项15分（最多30）。</p>
      <table><thead><tr>{['服务商','状态','委外任务','拒收报告','逾期交付','关联NC','逾期CAPA','验证失败','评分','风险级别','建议'].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{performance.map(x=><tr key={x.provider_id}><td>{x.provider_name}（{x.provider_code}）</td><td>{x.provider_status}</td><td>{x.outsourced_tasks}</td><td>{x.rejected_reports}</td><td>{x.overdue_deliveries}</td><td>{x.linked_nonconformities}</td><td>{x.overdue_capa_actions}</td><td>{x.failed_capa_verifications}</td><td>{x.score}</td><td>{x.risk_grade==='high'?'高':x.risk_grade==='medium'?'中':'低'}</td><td>{x.recommendation==='quality_review_required'?'需质量评审':x.recommendation==='monitor'?'加强监控':'常规监控'}</td></tr>)}</tbody></table>
      <h3>供应商复评预警（未来 30 天）</h3>
      <p>显示已批准或已暂停供应商的逾期复评、即将到期复评及缺少复评日期记录。</p>
      <table><thead><tr>{['服务商','类别','当前状态','最近评价','评价结论','下次评价日期','剩余天数','预警'].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{evaluationAlerts.map(x=><tr key={x.provider_id}><td>{x.provider_name}（{x.provider_code}）</td><td>{x.service_category}</td><td>{x.provider_status==='approved'?'已批准':'已暂停'}</td><td>{x.latest_evaluation_date?new Date(x.latest_evaluation_date).toLocaleDateString():'—'}</td><td>{x.latest_evaluation_result??'—'}</td><td>{x.next_review_date??'—'}</td><td>{x.days_until_review??'—'}</td><td>{x.alert==='overdue'?'已逾期':x.alert==='due_soon'?'即将到期':'缺少复评日期'}</td></tr>)}</tbody></table>
      <p>已加载 {evaluationAlerts.length} / {evaluationAlertsTotal} 条复评预警。</p>{evaluationAlertsHasMore&&<button className="secondary" disabled={evaluationAlertsLoadingMore} onClick={()=>void loadMoreEvaluationAlerts()}>{evaluationAlertsLoadingMore?'加载中…':'加载更多复评预警'}</button>}
      <h3>供应商不符合项重复发生分析（近 365 天）</h3>
      <p>按同一供应商关联任务中的不符合项标题归一化统计；重复发生提示根因调查，达到 4 次提示供应商质量评审，不自动暂停资格。</p>
      <table><thead><tr>{['服务商','重复问题模式','发生次数','分级','首次发生','最近发生','建议措施'].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{recurrences.map((x,i)=><tr key={x.provider_id+'-'+x.recurrence_pattern+'-'+i}><td>{x.provider_name}（{x.provider_code}）</td><td>{x.recurrence_pattern}</td><td>{x.occurrences}</td><td>{x.classification==='repeated'?'重复发生':'持续/再次发生'}</td><td>{x.first_seen?new Date(x.first_seen).toLocaleDateString():'—'}</td><td>{x.last_seen?new Date(x.last_seen).toLocaleDateString():'—'}</td><td>{x.management_action==='supplier_quality_review'?'供应商质量评审':'调查根本原因'}</td></tr>)}</tbody></table>
      {error&&<p role="status" className="error-banner">{error}</p>}
      {canManage&&<form className="form-grid" onSubmit={e=>{e.preventDefault();void run(()=>api<Provider>('/api/laboratory/external-providers',token,{method:'POST',body:JSON.stringify(form)}),'外部服务商已登记，当前状态为待评价/待批准。');}}>
        <label>服务商编号<input required value={form.provider_code} onChange={e=>setForm({...form,provider_code:e.target.value})}/></label>
        <label>服务商名称<input required value={form.provider_name} onChange={e=>setForm({...form,provider_name:e.target.value})}/></label>
        <label>服务类别<input required value={form.service_category} onChange={e=>setForm({...form,service_category:e.target.value})}/></label>
        <label>风险等级<select value={form.risk_level} onChange={e=>setForm({...form,risk_level:e.target.value})}><option value="low">低</option><option value="medium">中</option><option value="high">高</option></select></label>
        <label className="wide">提供服务范围<textarea required minLength={5} rows={2} value={form.supplied_scope} onChange={e=>setForm({...form,supplied_scope:e.target.value})}/></label>
        <label className="wide">评价准则<textarea required minLength={5} rows={2} value={form.evaluation_criteria} onChange={e=>setForm({...form,evaluation_criteria:e.target.value})}/></label>
        <button className="primary" disabled={busy}>登记外部服务商</button>
      </form>}
      <table><thead><tr>{['编号','名称','类别','风险','状态','批准人','创建时间'].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{providers.length?providers.map(x=><tr key={x.id} className="selectable-row" tabIndex={0} onClick={()=>setSelected(String(x.id))} onKeyDown={event=>activateRowOnKeyDown(event,()=>setSelected(String(x.id)))} aria-selected={selected===String(x.id)}><td>{x.provider_code}</td><td>{x.provider_name}</td><td>{x.service_category}</td><td>{x.risk_level}</td><td>{x.status==='approved'?'已批准':x.status==='suspended'?'已暂停':'待批准'}</td><td>{x.approved_by??'—'}</td><td>{new Date(x.created_at).toLocaleDateString()}</td></tr>):<tr><td colSpan={7}>暂无外部服务商记录，请先登记并完成独立评价。</td></tr>}</tbody></table>
    </article>
    {current&&<article className="panel wide">
      <div className="panel-head"><div><h2>{current.provider_name} · {current.provider_code}</h2><p>服务范围：{current.supplied_scope}</p><p>评价准则：{current.evaluation_criteria}</p></div><span className="status-pill">{current.status}</span></div>
      {canEvaluate&&<form className="form-grid" onSubmit={e=>{e.preventDefault();void run(()=>api<Evaluation>(`/api/laboratory/external-providers/${current.id}/evaluations`,token,{method:'POST',body:JSON.stringify({...evaluation,evaluation_date:new Date(evaluation.evaluation_date).toISOString(),next_review_date:evaluation.next_review_date})}),'评价已追加保存。');}}>
        <label>评价结论<select value={evaluation.result} onChange={e=>setEvaluation({...evaluation,result:e.target.value})}><option value="acceptable">合格</option><option value="conditional">有条件接受</option><option value="unacceptable">不合格</option></select></label>
        <label>评价时间<input required type="datetime-local" value={evaluation.evaluation_date} onChange={e=>setEvaluation({...evaluation,evaluation_date:e.target.value})}/></label>
        <label>下次评价日期<input required type="date" value={evaluation.next_review_date} onChange={e=>setEvaluation({...evaluation,next_review_date:e.target.value})}/></label>
        <label>证据引用<input value={evaluation.evidence_reference} onChange={e=>setEvaluation({...evaluation,evidence_reference:e.target.value})} placeholder="证书编号、报告编号或文件路径"/></label>
        <label className="wide">评价摘要<textarea required minLength={5} rows={3} value={evaluation.criteria_summary} onChange={e=>setEvaluation({...evaluation,criteria_summary:e.target.value})}/></label>
        <button className="primary" disabled={busy}>追加评价记录</button>
      </form>}
      {canApprove&&(current.status==='pending'||current.status==='suspended')&&<button className="primary" disabled={busy} onClick={()=>void run(()=>api<Provider>(`/api/laboratory/external-providers/${current.id}/approve`,token,{method:'POST'}),current.status==='suspended'?'服务商已根据暂停后的新合格评价恢复批准。':'服务商已批准。')}>{current.status==='suspended'?'重新评价后恢复资格':'批准服务商'}</button>}
      {canManage&&current.status!=='suspended'&&<div className="form-grid"><label className="wide">暂停原因<textarea required minLength={5} rows={2} value={suspensionReason} onChange={e=>setSuspensionReason(e.target.value)}/></label><button className="secondary" disabled={busy||suspensionReason.trim().length<5} onClick={()=>void run(()=>api<Provider>(`/api/laboratory/external-providers/${current.id}/suspend`,token,{method:'POST',body:JSON.stringify({reason:suspensionReason})}),'服务商已暂停使用。')}>暂停服务商</button></div>}
      <h3>关联委外任务</h3>
      <p>仅显示明确分配给当前服务商的任务；委外结果仍须通过外部报告提交、文件完整性核验和独立审核后才能完成任务。</p>
      <table><thead><tr>{['任务编号','样品 ID','模板 ID','任务状态','外部截止时间','创建时间'].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{providerTasks.map(task=><tr key={task.id}><td>{task.task_code}</td><td>#{task.sample_id}</td><td>#{task.template_id}</td><td>{task.status}</td><td>{task.external_due_at?new Date(task.external_due_at).toLocaleString():'—'}</td><td>{new Date(task.created_at).toLocaleString()}</td></tr>)}</tbody></table>
      <p>已加载 {providerTasks.length} / {providerTasksTotal} 条委外任务。</p>
      {providerTasksHasMore&&<button type="button" className="secondary" disabled={providerTasksLoadingMore} onClick={()=>void loadMoreProviderTasks()}>{providerTasksLoadingMore?'加载中…':'加载更多委外任务'}</button>}
      <h3>评价历史（只追加，不覆盖）</h3>
      <table><thead><tr>{['评价时间','结论','评价摘要','证据引用','下次评价','评价人'].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{evaluations.map(x=><tr key={x.id}><td>{new Date(x.evaluation_date).toLocaleString()}</td><td>{x.result}</td><td>{x.criteria_summary}</td><td>{x.evidence_reference??'—'}</td><td>{x.next_review_date??'—'}</td><td>{x.evaluated_by}</td></tr>)}</tbody></table>
    </article>}
  </div>;
}
