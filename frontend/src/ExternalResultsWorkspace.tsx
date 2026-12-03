import { useEffect, useState } from 'react';
import { api } from './api';

type Task = {id:number;task_code:string;external_provider_id?:number|null;external_due_at?:string|null;status:string};
type DeadlineEvent = {id:number;task_id:number;previous_due_at:string|null;new_due_at:string;change_reason:string;changed_by:number;changed_at:string};
type DeadlineAlert = {task_id:number;task_code:string;provider_id:number;task_status:string;due_at:string|null;alert:string;hours_overdue:number|null};
type Submission = {id:number;task_id:number;provider_id:number;report_number:string;report_date:string;archive_reference:string;file_name:string;file_sha256:string;result_summary:string;received_by:number;received_at:string};
type Review = {id:number;submission_id:number;decision:string;review_notes:string;reviewed_by:number;reviewed_at:string};
type ExternalFile = {id:number;submission_id:number;file_name:string;content_type:string;size_bytes:number;sha256:string;uploaded_by:number;uploaded_at:string};

export default function ExternalResultsWorkspace({token,tasks,canSubmit,canReview,canManageDeadline}:{token:string;tasks:Task[];canSubmit:boolean;canReview:boolean;canManageDeadline:boolean}) {
  const externalTasks=tasks.filter(x=>x.external_provider_id!=null);
  const [taskId,setTaskId]=useState('');
  const [rows,setRows]=useState<Submission[]>([]);
  const [reviews,setReviews]=useState<Record<number,Review[]>>({});
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [form,setForm]=useState({report_number:'',report_date:new Date().toISOString().slice(0,16),archive_reference:'',file_name:'',file_sha256:'',result_summary:''});
  const [notes,setNotes]=useState<Record<number,string>>({});
  const [reportFile,setReportFile]=useState<File|null>(null);
  const [uploadedFiles,setUploadedFiles]=useState<Record<number,ExternalFile>>({});
  const [deadline,setDeadline]=useState('');
  const [deadlineReason,setDeadlineReason]=useState('');
  const [deadlineHistory,setDeadlineHistory]=useState<DeadlineEvent[]>([]);
  const [deadlineAlerts,setDeadlineAlerts]=useState<DeadlineAlert[]>([]);
  async function load() {
    if(!taskId){setRows([]);setReviews({});setDeadlineHistory([]);}
    else {
      const items=await api<Submission[]>(`/api/laboratory/tasks/${taskId}/external-results`,token);
      setRows(items);
      const fileEntries=await Promise.all(items.map(async item=>{try{return [item.id,await api<ExternalFile>(`/api/laboratory/external-results/${item.id}/file-metadata`,token)] as const;}catch{return [item.id,null] as const;}}));
      setUploadedFiles(Object.fromEntries(fileEntries.filter((entry):entry is readonly [number,ExternalFile]=>entry[1]!==null)));
      const entries=await Promise.all(items.map(async item=>[item.id,await api<Review[]>(`/api/laboratory/external-results/${item.id}/reviews`,token)] as const));
      setReviews(Object.fromEntries(entries));
      const history=await api<DeadlineEvent[]>(`/api/laboratory/tasks/${taskId}/external-deadline-history`,token);
      setDeadlineHistory(history);
    }
    const alerts=await api<DeadlineAlert[]>('/api/laboratory/external-task-delivery-alerts',token);
    setDeadlineAlerts(alerts);
  }
  useEffect(()=>{if(!taskId&&externalTasks.length)setTaskId(String(externalTasks[0].id));},[externalTasks.length]);
  useEffect(()=>{let live=true;if(taskId)api<Submission[]>(`/api/laboratory/tasks/${taskId}/external-results`,token).then(async items=>{if(!live)return;setRows(items);const [entries,fileEntries]=await Promise.all([Promise.all(items.map(async item=>[item.id,await api<Review[]>(`/api/laboratory/external-results/${item.id}/reviews`,token)] as const)),Promise.all(items.map(async item=>{try{return [item.id,await api<ExternalFile>(`/api/laboratory/external-results/${item.id}/file-metadata`,token)] as const;}catch{return [item.id,null] as const;}}))]);if(live){setReviews(Object.fromEntries(entries));setUploadedFiles(Object.fromEntries(fileEntries.filter((entry):entry is readonly [number,ExternalFile]=>entry[1]!==null)));}}).catch(e=>{if(live)setError(e instanceof Error?e.message:'委外报告加载失败');});else{setRows([]);setReviews({});setUploadedFiles({});}return()=>{live=false;};},[token,taskId]);
  useEffect(()=>{let live=true;if(taskId)api<DeadlineEvent[]>(`/api/laboratory/tasks/${taskId}/external-deadline-history`,token).then(v=>{if(live)setDeadlineHistory(v);}).catch(()=>{if(live)setDeadlineHistory([]);});else setDeadlineHistory([]);return()=>{live=false;};},[token,taskId]);
  useEffect(()=>{let live=true;api<DeadlineAlert[]>('/api/laboratory/external-task-delivery-alerts',token).then(v=>{if(live)setDeadlineAlerts(v);}).catch(()=>{if(live)setDeadlineAlerts([]);});return()=>{live=false;};},[token,tasks.length]);
  async function run(action:()=>Promise<unknown>,message:string){setBusy(true);setError('');try{await action();await load();setError(message);}catch(e){setError(e instanceof Error?e.message:'操作失败');}finally{setBusy(false);}}
  async function submitDeadline(event:{preventDefault:()=>void}) {
    event.preventDefault();
    await run(
      () => api<DeadlineEvent>(`/api/laboratory/tasks/${taskId}/external-deadline`, token, {
        method: 'PUT',
        body: JSON.stringify({due_at: new Date(deadline).toISOString(), reason: deadlineReason}),
      }),
      '委外交付期限已更新。',
    );
    setDeadlineReason('');
  }
  return <article className="panel wide">
    <div className="panel-head"><div><h2>委外检测报告接收与审核</h2><p>报告原件应先存入受控档案库，再登记归档位置和 SHA-256；接收人不得审核本人接收的报告。</p></div><button className="secondary" onClick={()=>void load()}>刷新</button></div>
    {error&&<p role="status" className="error-banner">{error}</p>}
    <label>委外任务<select value={taskId} onChange={e=>setTaskId(e.target.value)}><option value="">请选择任务</option>{externalTasks.map(t=><option key={t.id} value={t.id}>{t.task_code} · {t.status}</option>)}</select></label>
    {canManageDeadline&&taskId&&<form className="form-grid" onSubmit={submitDeadline}>
      <label>委外交付截止时间<input required type="datetime-local" value={deadline} onChange={e=>setDeadline(e.target.value)}/></label>
      <label>调整原因<input required minLength={5} value={deadlineReason} onChange={e=>setDeadlineReason(e.target.value)}/></label>
      <div className="wide"><button className="primary" disabled={busy||!deadline}>保存交付期限</button></div>
    </form>}
    {deadlineHistory.length>0&&<div className="table-wrap"><table><thead><tr><th>原期限</th><th>新期限</th><th>调整原因</th><th>记录时间</th></tr></thead><tbody>{deadlineHistory.map(x=><tr key={x.id}><td>{x.previous_due_at?new Date(x.previous_due_at).toLocaleString():'首次设置'}</td><td>{new Date(x.new_due_at).toLocaleString()}</td><td>{x.change_reason}</td><td>{new Date(x.changed_at).toLocaleString()}</td></tr>)}</tbody></table></div>}
    <h3>委外任务交付预警</h3>
    <div className="table-wrap"><table><thead><tr><th>任务</th><th>状态</th><th>截止时间</th><th>预警</th><th>逾期小时</th></tr></thead><tbody>{deadlineAlerts.map(x=><tr key={x.task_id}><td>{x.task_code}</td><td>{x.task_status}</td><td>{x.due_at?new Date(x.due_at).toLocaleString():'未设置'}</td><td>{x.alert==='overdue'?'已逾期':x.alert==='due_soon'?'即将到期':'未设置期限'}</td><td>{x.hours_overdue??'—'}</td></tr>)}</tbody></table></div>
    {canSubmit&&taskId&&<form className="form-grid" onSubmit={e=>{e.preventDefault();if(!reportFile){setError('请先选择外部报告原件');return;}void run(async()=>{const submission=await api<Submission>(`/api/laboratory/tasks/${taskId}/external-results`,token,{method:'POST',body:JSON.stringify(form)});const data=new FormData();data.append('file',reportFile);const stored=await api<ExternalFile>(`/api/laboratory/external-results/${submission.id}/file`,token,{method:'POST',body:data});setUploadedFiles(v=>({...v,[submission.id]:stored}));setReportFile(null);return submission;},'外部报告原件已上传，服务器 SHA-256 校验通过，等待独立审核。');}}>
      <label>外部报告编号<input required value={form.report_number} onChange={e=>setForm({...form,report_number:e.target.value})}/></label>
      <label>报告日期<input required type="datetime-local" value={form.report_date} onChange={e=>setForm({...form,report_date:e.target.value})}/></label>
      <label className="wide">受控档案位置 / 文件引用<input required value={form.archive_reference} onChange={e=>setForm({...form,archive_reference:e.target.value})} placeholder="填写已归档文件的档案编号或受控存储引用"/></label>
      <label className="wide">上传外部报告原件（PDF / Excel / CSV / Word / 图片 / ZIP）<input required type="file" accept=".pdf,.xls,.xlsx,.csv,.doc,.docx,.png,.jpg,.jpeg,.zip" onChange={async e=>{const file=e.target.files?.[0]??null;setReportFile(file);if(file){setForm(v=>({...v,file_name:file.name}));const digest=await crypto.subtle.digest('SHA-256',await file.arrayBuffer());setForm(v=>({...v,file_name:file.name,file_sha256:Array.from(new Uint8Array(digest)).map(b=>b.toString(16).padStart(2,'0')).join('')}));}else setForm(v=>({...v,file_name:'',file_sha256:''}));}}/></label>
      <label>原始文件名<input required readOnly value={form.file_name}/></label>
      <label>文件 SHA-256（自动计算）<input required readOnly minLength={64} maxLength={64} value={form.file_sha256}/></label>
      <label className="wide">检测结果摘要<textarea required value={form.result_summary} onChange={e=>setForm({...form,result_summary:e.target.value})}/></label>
      <div className="wide"><button className="primary" disabled={busy||!reportFile||form.file_sha256.length!==64}>登记并上传报告原件</button></div>
    </form>}
    <div className="table-wrap"><table><thead><tr><th>报告编号</th><th>文件</th><th>SHA-256</th><th>归档引用</th><th>审核状态</th></tr></thead><tbody>{rows.map(row=>{const review=reviews[row.id]?.[0];return <tr key={row.id}><td>{row.report_number}</td><td>{row.file_name}{uploadedFiles[row.id]&&<small> · 已归档 {Math.ceil(uploadedFiles[row.id].size_bytes/1024)} KB</small>}</td><td><code>{row.file_sha256}</code>{uploadedFiles[row.id]&&<small> · 服务器校验通过</small>}</td><td>{row.archive_reference}</td><td>{review?review.decision==='accepted'?'审核通过':'审核拒绝':'待审核'}{canReview&&!review&&<div className="form-grid"><input placeholder="审核意见（必填）" value={notes[row.id]||''} onChange={e=>setNotes({...notes,[row.id]:e.target.value})}/><button className="secondary" disabled={busy||!(notes[row.id]||'').trim()} onClick={()=>void run(()=>api<Review>(`/api/laboratory/external-results/${row.id}/review`,token,{method:'POST',body:JSON.stringify({decision:'accepted',review_notes:notes[row.id]})}),'外部报告审核通过。')}>通过</button><button className="secondary" disabled={busy||!(notes[row.id]||'').trim()} onClick={()=>void run(()=>api<Review>(`/api/laboratory/external-results/${row.id}/review`,token,{method:'POST',body:JSON.stringify({decision:'rejected',review_notes:notes[row.id]})}),'外部报告审核已拒绝。')}>拒绝</button></div>}</td></tr>;})}</tbody></table></div>
    {!rows.length&&taskId&&<p className="empty-state">该委外任务尚未登记外部检测报告</p>}
  </article>;
}
