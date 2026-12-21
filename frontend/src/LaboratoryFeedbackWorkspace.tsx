import {useCallback,useEffect,useState} from 'react';
import {api} from './api';
type Feedback={id:number;title:string;description:string;category:string;severity:string;status:string;created_by:number;assigned_to_user_id:number|null;resolution_notes:string|null;resolved_at:string|null;closed_at:string|null;created_at:string;updated_at:string};
type Screenshot={id:number;feedback_id:number;file_name:string;content_type:string;size_bytes:number;sha256:string;uploaded_by:number;uploaded_at:string};
type EventRow={id:number;feedback_id:number;actor_user_id:number;event_type:string;from_status:string|null;to_status:string|null;note:string|null;created_at:string};
const severityLabel=(v:string)=>({critical:'紧急',high:'高',medium:'中',low:'低'}[v]??v);
const statusLabel=(v:string)=>({submitted:'已提交',triaged:'已分诊',in_progress:'处理中',resolved:'已解决',closed:'已关闭',rejected:'已驳回'}[v]??v);
const transitions:Record<string,string[]>={submitted:['triaged','rejected'],triaged:['in_progress','rejected'],in_progress:['resolved','rejected'],resolved:['in_progress','closed'],closed:['in_progress'],rejected:['triaged']};
export default function LaboratoryFeedbackWorkspace({token,canManage}:{token:string;canManage:boolean}){
 const [items,setItems]=useState<Feedback[]>([]),[selectedId,setSelectedId]=useState(''),[screenshots,setScreenshots]=useState<Screenshot[]>([]),[events,setEvents]=useState<EventRow[]>([]);
 const [title,setTitle]=useState(''),[description,setDescription]=useState(''),[category,setCategory]=useState('function'),[severity,setSeverity]=useState('medium'),[screenshot,setScreenshot]=useState<File|null>(null);
 const [targetStatus,setTargetStatus]=useState(''),[resolutionNotes,setResolutionNotes]=useState(''),[assignedTo,setAssignedTo]=useState(''),[filterStatus,setFilterStatus]=useState(''),[filterSeverity,setFilterSeverity]=useState(''),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const load=useCallback(async()=>{const q=new URLSearchParams({limit:'100'});if(filterStatus)q.set('status',filterStatus);if(filterSeverity)q.set('severity',filterSeverity);const rows=await api<Feedback[]>(`/api/feedback?${q.toString()}`,token);setItems(rows);setSelectedId(cur=>cur&&rows.some(x=>String(x.id)===cur)?cur:String(rows[0]?.id??''));},[token,filterStatus,filterSeverity]);
 const loadDetail=useCallback(async()=>{if(!selectedId){setScreenshots([]);setEvents([]);return;}const [files,history]=await Promise.all([api<Screenshot[]>(`/api/feedback/${selectedId}/screenshots`,token),api<EventRow[]>(`/api/feedback/${selectedId}/events`,token)]);setScreenshots(files);setEvents(history);},[selectedId,token]);
 useEffect(()=>{load().catch(e=>setError(e instanceof Error?e.message:'问题反馈列表加载失败'));},[load]);
 useEffect(()=>{loadDetail().catch(e=>setError(e instanceof Error?e.message:'问题详情加载失败'));},[loadDetail]);
 useEffect(()=>{const current=items.find(x=>String(x.id)===selectedId);if(current)setSeverity(current.severity);},[items,selectedId]);
 async function create(event:React.FormEvent){event.preventDefault();setBusy(true);setError('');try{const created=await api<Feedback>('/api/feedback',token,{method:'POST',body:JSON.stringify({title,description,category,severity})});setSelectedId(String(created.id));setTitle('');setDescription('');await load();setSelectedId(String(created.id));if(screenshot){const body=new FormData();body.append('file',screenshot,screenshot.name);await api<Screenshot>(`/api/feedback/${created.id}/screenshots`,token,{method:'POST',body});}setScreenshot(null);setError('问题反馈已登记；状态为“已提交”。');}catch(e){setError(e instanceof Error?e.message:'问题反馈提交失败');}finally{setBusy(false);}}
 async function uploadScreenshot(event:React.FormEvent){event.preventDefault();if(!selectedId||!screenshot)return;setBusy(true);setError('');try{const body=new FormData();body.append('file',screenshot,screenshot.name);await api<Screenshot>(`/api/feedback/${selectedId}/screenshots`,token,{method:'POST',body});setScreenshot(null);await loadDetail();setError('截图已归档并记录 SHA-256。');}catch(e){setError(e instanceof Error?e.message:'截图上传失败');}finally{setBusy(false);}}
 async function transition(event:React.FormEvent){event.preventDefault();if(!selectedId||!targetStatus)return;setBusy(true);setError('');try{await api<Feedback>(`/api/feedback/${selectedId}/transition`,token,{method:'POST',body:JSON.stringify({status:targetStatus,severity,assigned_to_user_id:assignedTo.trim()?Number(assignedTo):null,resolution_notes:resolutionNotes.trim()||null})});await load();await loadDetail();setResolutionNotes('');setError('问题状态已更新，事件与审计记录已保存。');}catch(e){setError(e instanceof Error?e.message:'问题状态更新失败');}finally{setBusy(false);}}
 async function download(item:Screenshot){setError('');try{const r=await fetch(`/api/feedback/${item.feedback_id}/screenshots/${item.id}/download`,{headers:{Authorization:`Bearer ${token}`}});if(!r.ok)throw new Error('截图下载失败，请检查权限。');const blob=await r.blob(),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=item.file_name;document.body.appendChild(a);a.click();a.remove();URL.revokeObjectURL(url);}catch(e){setError(e instanceof Error?e.message:'截图下载失败');}}
 const selected=items.find(x=>String(x.id)===selectedId),options=selected?transitions[selected.status]??[]:[];
 return <div className="dashboard-grid">
  <article className="panel wide"><div className="panel-head"><div><h2>试用问题反馈与缺陷登记</h2><p>登记试用问题、缺陷和改进建议；支持严重程度、截图附件及状态流转。上传截图前请遮蔽客户信息、个人信息和其他保密内容。</p></div></div>
   {error&&<p role="status" className="error-banner">{error}</p>}
   <form className="form-grid" onSubmit={create}><h3 className="wide">提交新问题</h3>
    <label className="wide">问题标题<input required minLength={4} maxLength={240} value={title} onChange={e=>setTitle(e.target.value)} placeholder="简要描述问题现象"/></label>
    <label>问题类别<select value={category} onChange={e=>setCategory(e.target.value)}><option value="function">功能问题</option><option value="data">数据问题</option><option value="permission">权限问题</option><option value="report">报告问题</option><option value="import">文件导入问题</option><option value="deployment">部署问题</option><option value="suggestion">改进建议</option><option value="other">其他</option></select></label>
    <label>严重程度<select value={severity} onChange={e=>setSeverity(e.target.value)}>{['critical','high','medium','low'].map(x=><option key={x} value={x}>{severityLabel(x)}</option>)}</select></label>
    <label className="wide">问题描述（至少10字）<textarea required minLength={10} maxLength={12000} rows={4} value={description} onChange={e=>setDescription(e.target.value)} placeholder="描述操作步骤、实际结果、预期结果和影响范围"/></label>
    <label className="wide">截图附件（PNG/JPEG/WebP，最大10 MiB）<input type="file" accept="image/png,image/jpeg,image/webp" onChange={e=>setScreenshot(e.target.files?.[0]??null)}/></label>
    <button className="primary" disabled={busy||title.trim().length<4||description.trim().length<10}>提交问题反馈</button>
   </form>
  </article>
  <article className="panel wide"><h3>反馈记录</h3><div className="form-grid">
   <label>状态筛选<select value={filterStatus} onChange={e=>setFilterStatus(e.target.value)}><option value="">全部状态</option>{Object.keys(transitions).map(x=><option key={x} value={x}>{statusLabel(x)}</option>)}</select></label>
   <label>严重程度筛选<select value={filterSeverity} onChange={e=>setFilterSeverity(e.target.value)}><option value="">全部等级</option>{['critical','high','medium','low'].map(x=><option key={x} value={x}>{severityLabel(x)}</option>)}</select></label>
  </div><table><thead><tr>{['编号','标题','类别','严重程度','状态','提交人','指派给','提交时间'].map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>
   {items.map(item=><tr key={item.id} aria-selected={selectedId===String(item.id)}><td>FB-{String(item.id).padStart(5,'0')}</td><td><button type="button" className="link-button" onClick={()=>setSelectedId(String(item.id))}>{item.title}</button></td><td>{item.category}</td><td>{severityLabel(item.severity)}</td><td>{statusLabel(item.status)}</td><td>{item.created_by}</td><td>{item.assigned_to_user_id??'—'}</td><td>{new Date(item.created_at).toLocaleString()}</td></tr>)}
   {items.length===0&&<tr><td colSpan={8}>暂无反馈记录。</td></tr>}</tbody></table></article>
  {selected&&<article className="panel wide"><h3>反馈详情 · FB-{String(selected.id).padStart(5,'0')}</h3><p><strong>{selected.title}</strong></p><p>{selected.description}</p><p>严重程度：{severityLabel(selected.severity)}　状态：{statusLabel(selected.status)}</p>{selected.resolution_notes&&<p>最近处置说明：{selected.resolution_notes}</p>}
   <h4>截图附件（{screenshots.length}）</h4><ul>{screenshots.map(item=><li key={item.id}>{item.file_name} · {(item.size_bytes/1024).toFixed(1)} KB · SHA-256 {item.sha256.slice(0,16)}… <button type="button" className="secondary" onClick={()=>void download(item)}>下载</button></li>)}{screenshots.length===0&&<li>暂无截图附件。</li>}</ul>
   {selected.status!=='closed'&&selected.status!=='rejected'&&<form className="form-grid" onSubmit={uploadScreenshot}><label className="wide">追加截图（PNG/JPEG/WebP，最大10 MiB）<input type="file" required accept="image/png,image/jpeg,image/webp" onChange={e=>setScreenshot(e.target.files?.[0]??null)}/></label><button className="secondary" disabled={busy||!screenshot}>上传截图</button></form>}
   <h4>状态事件历史</h4><ol>{events.map(item=><li key={item.id}>{new Date(item.created_at).toLocaleString()} · {item.event_type} · {item.from_status?statusLabel(item.from_status)+' → ':''}{item.to_status?statusLabel(item.to_status):''} · {item.note??'—'}（操作人 {item.actor_user_id}）</li>)}</ol>
   {canManage&&options.length>0&&<form className="form-grid" onSubmit={transition}><h4 className="wide">更新状态 / 分派</h4>
    <label>目标状态<select required value={targetStatus} onChange={e=>setTargetStatus(e.target.value)}><option value="">请选择下一状态</option>{options.map(x=><option key={x} value={x}>{statusLabel(x)}</option>)}</select></label>
    <label>严重程度<select value={severity} onChange={e=>setSeverity(e.target.value)}>{['critical','high','medium','low'].map(x=><option key={x} value={x}>{severityLabel(x)}</option>)}</select></label>
    <label>指派用户 ID（可选）<input inputMode="numeric" value={assignedTo} onChange={e=>setAssignedTo(e.target.value.replace(/[^0-9]/g,''))}/></label>
    <label className="wide">处理依据 / 驳回理由 / 重开原因<textarea rows={3} value={resolutionNotes} onChange={e=>setResolutionNotes(e.target.value)} placeholder="解决、关闭、驳回或重新打开时至少填写10个字"/></label>
    <button className="primary" disabled={busy||!targetStatus}>保存状态变更</button>
   </form>}
  </article>}
 </div>;
}
