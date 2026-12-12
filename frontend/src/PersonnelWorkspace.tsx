import { useEffect, useState } from 'react';
import { api } from './api';

type Assessment = { id:number; user_id:number; test_type:string; method_code:string; assessment_type:string; outcome:string; assessment_notes:string; evidence_reference:string; assessed_at:string; review_due_at:string|null; assessor_id:number; created_at:string };
type Authorization = { id:number; user_id:number; test_type:string; method_code:string; scope_description:string; status:string; valid_from:string; valid_until:string|null; authorized_by:number; evidence_reference:string|null; created_at:string };

export default function PersonnelWorkspace({token,canManage}:{token:string;canManage:boolean}) {
  const [assessments,setAssessments]=useState<Assessment[]>([]); const [dueAssessments,setDueAssessments]=useState<Assessment[]>([]);
  const [authorizations,setAuthorizations]=useState<Authorization[]>([]);
  const [expiringAuthorizations,setExpiringAuthorizations]=useState<Authorization[]>([]);
  const [busy,setBusy]=useState(false); const [error,setError]=useState('');
  const [form,setForm]=useState({user_id:'',test_type:'final',method_code:'OPTO-FINAL',assessment_type:'practical',outcome:'competent',assessment_notes:'',evidence_reference:'',assessed_at:new Date().toISOString().slice(0,16),review_due_at:''});
  const [auth,setAuth]=useState({user_id:'',test_type:'final',method_code:'OPTO-FINAL',scope_description:'光电耦合器终检检测',valid_from:new Date().toISOString().slice(0,16),valid_until:'',evidence_reference:''});
  async function load(){const [a,b,d,x]=await Promise.all([api<Assessment[]>('/api/personnel-authorizations/competence-assessments',token),api<Authorization[]>('/api/personnel-authorizations',token),api<Assessment[]>('/api/personnel-authorizations/competence-assessments/review-due?within_days=30',token),api<Authorization[]>('/api/personnel-authorizations/expiring?within_days=30',token)]);setAssessments(a);setAuthorizations(b);setDueAssessments(d);setExpiringAuthorizations(x);}
  useEffect(()=>{let active=true;Promise.all([api<Assessment[]>('/api/personnel-authorizations/competence-assessments',token),api<Authorization[]>('/api/personnel-authorizations',token),api<Assessment[]>('/api/personnel-authorizations/competence-assessments/review-due?within_days=30',token),api<Authorization[]>('/api/personnel-authorizations/expiring?within_days=30',token)]).then(([a,b,d,x])=>{if(active){setAssessments(a);setAuthorizations(b);setDueAssessments(d);setExpiringAuthorizations(x);}}).catch(e=>{if(active)setError(e instanceof Error?e.message:'人员能力记录载入失败');});return()=>{active=false;};},[token]);
  async function submitAssessment(e:React.FormEvent){e.preventDefault();setBusy(true);setError('');try{await api('/api/personnel-authorizations/competence-assessments',token,{method:'POST',body:JSON.stringify({...form,user_id:Number(form.user_id),assessed_at:new Date(form.assessed_at).toISOString(),review_due_at:form.review_due_at?new Date(form.review_due_at).toISOString():null})});await load();setError('能力评估记录已追加保存。');}catch(e){setError(e instanceof Error?e.message:'提交能力评估失败');}finally{setBusy(false);}}
  async function submitAuthorization(e:React.FormEvent){e.preventDefault();setBusy(true);setError('');try{await api('/api/personnel-authorizations',token,{method:'POST',body:JSON.stringify({...auth,user_id:Number(auth.user_id),valid_from:new Date(auth.valid_from).toISOString(),valid_until:auth.valid_until?new Date(auth.valid_until).toISOString():null})});await load();setError('方法授权已建立。');}catch(e){setError(e instanceof Error?e.message:'建立人员授权失败');}finally{setBusy(false);}}
  async function revoke(id:number){if(!window.confirm('确认撤销该项有效授权？撤销操作会保留审计记录。'))return;setBusy(true);setError('');try{await api('/api/personnel-authorizations/'+id+'/revoke',token,{method:'POST'});await load();}catch(e){setError(e instanceof Error?e.message:'撤销授权失败');}finally{setBusy(false);}}
  return <div className="dashboard-grid">
    {error&&<div className="error-banner wide" role="status">{error}</div>}
    <article className="panel wide"><div className="panel-head"><div><h2>能力复评到期预警</h2><p>只显示当前有效人员、每种检测类别与方法的最新评估；已被新评估替代的旧记录不会重复预警。</p></div><span className="status-pill">{dueAssessments.length} 项待复评</span></div><DataTable columns={['人员','检测类别','方法','最近评估','复评到期','评估结论','证据']} rows={dueAssessments.map(x=>[x.user_id,x.test_type,x.method_code,new Date(x.assessed_at).toLocaleDateString(),x.review_due_at?new Date(x.review_due_at).toLocaleDateString():'—',x.outcome,x.evidence_reference])} empty="未来 30 天内没有到期或逾期的能力复评记录"/></article>
    <article className="panel wide"><div className="panel-head"><div><h2>方法授权到期预警</h2><p>列出已过期及未来 30 天内到期的有效授权；预警只读，不自动更改授权历史状态。</p></div><span className="status-pill">{expiringAuthorizations.length} 项预警</span></div><DataTable columns={['人员','检测类别','方法','授权生效','授权到期','预警状态','授权人']} rows={expiringAuthorizations.map(x=>[x.user_id,x.test_type,x.method_code,new Date(x.valid_from).toLocaleDateString(),x.valid_until?new Date(x.valid_until).toLocaleDateString():'—',x.valid_until&&new Date(x.valid_until).getTime()<=Date.now()?'已过期':'即将到期',x.authorized_by])} empty="未来 30 天内没有已过期或即将到期的有效授权"/></article>
    <article className="panel wide"><div className="panel-head"><div><h2>人员能力评估与培训证据</h2><p>按检测类型和方法建立能力证据；评估记录只追加，不覆盖历史结论。</p></div><button className="secondary" disabled={busy} onClick={()=>void load()}>刷新</button></div>
      {canManage&&<form className="form-grid" onSubmit={submitAssessment}>
        <label>人员用户 ID<input type="number" min="1" required value={form.user_id} onChange={e=>setForm({...form,user_id:e.target.value})}/></label>
        <label>检测类别<select value={form.test_type} onChange={e=>setForm({...form,test_type:e.target.value})}>{['final','reliability','fa','electrical','package','other'].map(x=><option key={x}>{x}</option>)}</select></label>
        <label>方法编号<input required value={form.method_code} onChange={e=>setForm({...form,method_code:e.target.value})}/></label>
        <label>评估方式<select value={form.assessment_type} onChange={e=>setForm({...form,assessment_type:e.target.value})}><option value="training">培训</option><option value="practical">实操考核</option><option value="witness">现场见证</option><option value="proficiency">能力验证</option><option value="periodic_review">定期复评</option></select></label>
        <label>评估结论<select value={form.outcome} onChange={e=>setForm({...form,outcome:e.target.value})}><option value="competent">胜任</option><option value="not_yet_competent">暂不胜任</option><option value="restricted">限制授权</option></select></label>
        <label>评估时间<input type="datetime-local" required value={form.assessed_at} onChange={e=>setForm({...form,assessed_at:e.target.value})}/></label>
        <label>下次复评日期<input type="datetime-local" value={form.review_due_at} onChange={e=>setForm({...form,review_due_at:e.target.value})}/></label>
        <label className="wide">证据编号 / 受控文件引用<input required minLength={3} value={form.evidence_reference} onChange={e=>setForm({...form,evidence_reference:e.target.value})}/></label>
        <label className="wide">评估内容与结果<textarea required minLength={20} rows={3} value={form.assessment_notes} onChange={e=>setForm({...form,assessment_notes:e.target.value})} placeholder="记录培训内容、实操项目、判定标准、观察结果和限制条件"/></label>
        <button className="primary" disabled={busy}>追加能力评估记录</button>
      </form>}
      <DataTable columns={['人员','检测类别','方法','评估方式','结论','评估日期','复评日期','证据','评估人']} rows={assessments.map(x=>[x.user_id,x.test_type,x.method_code,({training:'培训',practical:'实操考核',witness:'现场见证',proficiency:'能力验证',periodic_review:'定期复评'} as Record<string,string>)[x.assessment_type]??x.assessment_type,({competent:'胜任',not_yet_competent:'暂不胜任',restricted:'限制授权'} as Record<string,string>)[x.outcome]??x.outcome,new Date(x.assessed_at).toLocaleDateString(),x.review_due_at?new Date(x.review_due_at).toLocaleDateString():'未设定',x.evidence_reference,x.assessor_id])} empty="暂无人员能力评估记录"/>
    </article>
    <article className="panel wide"><div className="panel-head"><div><h2>检测方法人员授权</h2><p>只有存在当前有效且结论为“胜任”的同类方法评估，才允许新建授权。</p></div></div>
      {canManage&&<form className="form-grid" onSubmit={submitAuthorization}>
        <label>人员用户 ID<input type="number" min="1" required value={auth.user_id} onChange={e=>setAuth({...auth,user_id:e.target.value})}/></label>
        <label>检测类别<select value={auth.test_type} onChange={e=>setAuth({...auth,test_type:e.target.value})}>{['final','reliability','fa','electrical','package','other'].map(x=><option key={x}>{x}</option>)}</select></label>
        <label>方法编号<input required value={auth.method_code} onChange={e=>setAuth({...auth,method_code:e.target.value})}/></label>
        <label>授权生效时间<input type="datetime-local" required value={auth.valid_from} onChange={e=>setAuth({...auth,valid_from:e.target.value})}/></label>
        <label>授权到期时间<input type="datetime-local" value={auth.valid_until} onChange={e=>setAuth({...auth,valid_until:e.target.value})}/></label>
        <label>能力证据引用<input required minLength={3} value={auth.evidence_reference} onChange={e=>setAuth({...auth,evidence_reference:e.target.value})}/></label>
        <label className="wide">授权范围说明<textarea required rows={2} value={auth.scope_description} onChange={e=>setAuth({...auth,scope_description:e.target.value})}/></label>
        <button className="primary" disabled={busy}>建立方法授权</button>
      </form>}
      <DataTable columns={['人员','检测类别','方法','授权范围','生效时间','到期时间','状态','授权人','操作']} rows={authorizations.map(x=>[x.user_id,x.test_type,x.method_code,x.scope_description,new Date(x.valid_from).toLocaleDateString(),x.valid_until?new Date(x.valid_until).toLocaleDateString():'长期',x.status,x.authorized_by,x.status==='active'&&canManage?<button className="secondary" disabled={busy} onClick={()=>void revoke(x.id)}>撤销</button>:'—'])} empty="暂无人员方法授权"/>
    </article>
  </div>;
}

function DataTable({columns,rows,empty}:{columns:string[];rows:(string|number|React.ReactNode)[][];empty:string}) {
 return <div className="table-wrap"><table><thead><tr>{columns.map(x=><th key={x}>{x}</th>)}</tr></thead><tbody>{rows.length?rows.map((row,i)=><tr key={i}>{row.map((x,j)=><td key={j}>{x}</td>)}</tr>):<tr><td colSpan={columns.length}>{empty}</td></tr>}</tbody></table></div>;
}
