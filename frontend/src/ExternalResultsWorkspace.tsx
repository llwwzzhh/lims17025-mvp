import { useEffect, useState } from 'react';
import { api } from './api';

type Task = {id:number;task_code:string;external_provider_id?:number|null;status:string};
type Submission = {id:number;task_id:number;provider_id:number;report_number:string;report_date:string;archive_reference:string;file_name:string;file_sha256:string;result_summary:string;received_by:number;received_at:string};
type Review = {id:number;submission_id:number;decision:string;review_notes:string;reviewed_by:number;reviewed_at:string};

export default function ExternalResultsWorkspace({token,tasks,canSubmit,canReview}:{token:string;tasks:Task[];canSubmit:boolean;canReview:boolean}) {
  const externalTasks=tasks.filter(x=>x.external_provider_id!==null);
  const [taskId,setTaskId]=useState('');
  const [rows,setRows]=useState<Submission[]>([]);
  const [reviews,setReviews]=useState<Record<number,Review[]>>({});
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [form,setForm]=useState({report_number:'',report_date:new Date().toISOString().slice(0,16),archive_reference:'',file_name:'',file_sha256:'',result_summary:''});
  const [notes,setNotes]=useState<Record<number,string>>({});
  async function load() {
    if(!taskId){setRows([]);setReviews({});return;}
    const items=await api<Submission[]>(`/api/laboratory/tasks/${taskId}/external-results`,token);
    setRows(items);
    const entries=await Promise.all(items.map(async item=>[item.id,await api<Review[]>(`/api/laboratory/external-results/${item.id}/reviews`,token)] as const));
    setReviews(Object.fromEntries(entries));
  }
  useEffect(()=>{if(!taskId&&externalTasks.length)setTaskId(String(externalTasks[0].id));},[externalTasks.length]);
  useEffect(()=>{let live=true;if(taskId)api<Submission[]>(`/api/laboratory/tasks/${taskId}/external-results`,token).then(async items=>{if(!live)return;setRows(items);const entries=await Promise.all(items.map(async item=>[item.id,await api<Review[]>(`/api/laboratory/external-results/${item.id}/reviews`,token)] as const));if(live)setReviews(Object.fromEntries(entries));}).catch(e=>{if(live)setError(e instanceof Error?e.message:'委外报告加载失败');});return()=>{live=false;};},[token,taskId]);
  async function run(action:()=>Promise<unknown>,message:string){setBusy(true);setError('');try{await action();await load();setError(message);}catch(e){setError(e instanceof Error?e.message:'操作失败');}finally{setBusy(false);}}
  return <article className="panel wide">
    <div className="panel-head"><div><h2>委外检测报告接收与审核</h2><p>报告原件应先存入受控档案库，再登记归档位置和 SHA-256；接收人不得审核本人接收的报告。</p></div><button className="secondary" onClick={()=>void load()}>刷新</button></div>
    {error&&<p role="status" className="error-banner">{error}</p>}
    <label>委外任务<select value={taskId} onChange={e=>setTaskId(e.target.value)}><option value="">请选择任务</option>{externalTasks.map(t=><option key={t.id} value={t.id}>{t.task_code} · {t.status}</option>)}</select></label>
    {canSubmit&&taskId&&<form className="form-grid" onSubmit={e=>{e.preventDefault();void run(()=>api<Submission>(`/api/laboratory/tasks/${taskId}/external-results`,token,{method:'POST',body:JSON.stringify(form)}),'外部报告已登记，等待独立审核。');}}>
      <label>外部报告编号<input required value={form.report_number} onChange={e=>setForm({...form,report_number:e.target.value})}/></label>
      <label>报告日期<input required type="datetime-local" value={form.report_date} onChange={e=>setForm({...form,report_date:e.target.value})}/></label>
      <label className="wide">受控档案位置 / 文件引用<input required value={form.archive_reference} onChange={e=>setForm({...form,archive_reference:e.target.value})} placeholder="填写已归档文件的档案编号或受控存储引用"/></label>
      <label>原始文件名<input required value={form.file_name} onChange={e=>setForm({...form,file_name:e.target.value})}/></label>
      <label>文件 SHA-256<input required minLength={64} maxLength={64} value={form.file_sha256} onChange={e=>setForm({...form,file_sha256:e.target.value})}/></label>
      <label className="wide">检测结果摘要<textarea required value={form.result_summary} onChange={e=>setForm({...form,result_summary:e.target.value})}/></label>
      <div className="wide"><button className="primary" disabled={busy}>登记外部报告</button></div>
    </form>}
    <div className="table-wrap"><table><thead><tr><th>报告编号</th><th>文件</th><th>SHA-256</th><th>归档引用</th><th>审核状态</th></tr></thead><tbody>{rows.map(row=>{const review=reviews[row.id]?.[0];return <tr key={row.id}><td>{row.report_number}</td><td>{row.file_name}</td><td><code>{row.file_sha256}</code></td><td>{row.archive_reference}</td><td>{review?review.decision==='accepted'?'审核通过':'审核拒绝':'待审核'}{canReview&&!review&&<div className="form-grid"><input placeholder="审核意见（必填）" value={notes[row.id]||''} onChange={e=>setNotes({...notes,[row.id]:e.target.value})}/><button className="secondary" disabled={busy||!(notes[row.id]||'').trim()} onClick={()=>void run(()=>api<Review>(`/api/laboratory/external-results/${row.id}/review`,token,{method:'POST',body:JSON.stringify({decision:'accepted',review_notes:notes[row.id]})}),'外部报告审核通过。')}>通过</button><button className="secondary" disabled={busy||!(notes[row.id]||'').trim()} onClick={()=>void run(()=>api<Review>(`/api/laboratory/external-results/${row.id}/review`,token,{method:'POST',body:JSON.stringify({decision:'rejected',review_notes:notes[row.id]})}),'外部报告审核已拒绝。')}>拒绝</button></div>}</td></tr>;})}</tbody></table></div>
    {!rows.length&&taskId&&<p className="empty-state">该委外任务尚未登记外部检测报告</p>}
  </article>;
}
