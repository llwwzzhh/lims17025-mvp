import {useCallback,useEffect,useState} from 'react';
import {api} from './api';

type ControlledDocument = {
  id:number; document_code:string; title:string; document_type:string;
  current_version:string; status:string; created_by:number; created_at:string;
};
type RetirementRequest = {
  id:number; document_id:number; reason:string; replacement_document_id:number|null;
  requested_by:number; requested_at:string; status:string; decided_by:number|null;
  decided_at:string|null; decision_notes:string|null;
};

export default function ControlledDocumentsWorkspace({
  token,canManage,canApprove,
}:{token:string;canManage:boolean;canApprove:boolean}){
  const [documents,setDocuments]=useState<ControlledDocument[]>([]);
  const [requests,setRequests]=useState<RetirementRequest[]>([]);
  const [documentId,setDocumentId]=useState('');
  const [replacementId,setReplacementId]=useState('');
  const [reason,setReason]=useState('');
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);

  const load=useCallback(async()=>{
    const rows=await api<ControlledDocument[]>('/api/documents',token);
    setDocuments(rows);
    const histories=await Promise.all(rows.map(async doc=>{
      const items=await api<RetirementRequest[]>(`/api/documents/${doc.id}/retirement-requests`,token);
      return items;
    }));
    setRequests(histories.flat().sort((a,b)=>b.requested_at.localeCompare(a.requested_at)));
    if(!documentId){
      const first=rows.find(x=>x.status==='active');
      if(first)setDocumentId(String(first.id));
    }
  },[token,documentId]);

  useEffect(()=>{
    let live=true;
    Promise.all([api<ControlledDocument[]>('/api/documents',token)]).then(async([rows])=>{
      if(!live)return;
      setDocuments(rows);
      const histories=await Promise.all(rows.map(doc=>api<RetirementRequest[]>(`/api/documents/${doc.id}/retirement-requests`,token)));
      if(live)setRequests(histories.flat().sort((a,b)=>b.requested_at.localeCompare(a.requested_at)));
      if(live&&!documentId){const first=rows.find(x=>x.status==='active');if(first)setDocumentId(String(first.id));}
    }).catch(e=>{if(live)setError(e instanceof Error?e.message:'受控文件记录加载失败')});
    return()=>{live=false};
  },[token,documentId]);

  async function run(action:()=>Promise<unknown>,message:string){
    setBusy(true);setError('');
    try{await action();await load();setReason('');setReplacementId('');setError(message);}
    catch(e){setError(e instanceof Error?e.message:'受控文件操作失败');}
    finally{setBusy(false);}
  }

  async function requestRetirement(event:React.FormEvent){
    event.preventDefault();
    if(!documentId||reason.trim().length<10){setError('请选择有效文件并填写至少10字的废止理由');return;}
    await run(()=>api<RetirementRequest>(`/api/documents/${documentId}/retirement-requests`,token,{
      method:'POST',body:JSON.stringify({
        reason:reason.trim(),
        replacement_document_id:replacementId?Number(replacementId):null,
      }),
    }),'废止申请已提交，等待独立审批。');
  }

  async function decide(item:RetirementRequest,decision:'approve'|'reject'){
    const notes=window.prompt(decision==='approve'?'填写批准废止的依据（至少10字）':'填写驳回原因（至少10字）');
    if(!notes||notes.trim().length<10){setError('审批说明至少需要10个字');return;}
    await run(()=>api<RetirementRequest>(
      `/api/documents/${item.document_id}/retirement-requests/${item.id}/${decision}`,
      token,{method:'POST',body:JSON.stringify({decision_notes:notes.trim()})},
    ),decision==='approve'?'废止已批准，文件已转为 obsolete。':'废止申请已驳回，文件保持有效。');
  }

  const pending=requests.filter(x=>x.status==='pending');
  const active=documents.filter(x=>x.status==='active');
  const docName=(id:number)=>documents.find(x=>x.id===id)?.document_code??String(id);

  return <div className="dashboard-grid">
    <article className="panel wide">
      <div className="panel-head"><div><h2>受控文件台账与废止控制</h2><p>保留历史版本和 PDF 原件；废止须由不同人员独立审批，废止后不可重新启用。</p></div></div>
      {error&&<p role="status" className="error-banner">{error}</p>}
      <h3>受控文件台账</h3>
      <table><thead><tr>{['文件编号','文件名称','类型','当前版本','状态'].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{documents.map(doc=><tr key={doc.id}><td>{doc.document_code}</td><td>{doc.title}</td><td>{doc.document_type}</td><td>{doc.current_version}</td><td>{doc.status}</td></tr>)}
        {documents.length===0&&<tr><td colSpan={5}>暂无受控文件记录。</td></tr>}</tbody>
      </table>
      {canManage&&<form className="form-grid" onSubmit={requestRetirement} style={{marginTop:20}}>
        <h3 className="wide">提交文件废止申请</h3>
        <label>待废止文件<select required value={documentId} onChange={e=>setDocumentId(e.target.value)}>
          <option value="">请选择有效文件</option>{active.map(doc=><option key={doc.id} value={doc.id}>{doc.document_code} · {doc.title} · {doc.current_version}</option>)}
        </select></label>
        <label>替代文件（可选）<select value={replacementId} onChange={e=>setReplacementId(e.target.value)}>
          <option value="">无替代文件</option>{active.filter(doc=>String(doc.id)!==documentId).map(doc=><option key={doc.id} value={doc.id}>{doc.document_code} · {doc.title}</option>)}
        </select></label>
        <label className="wide">废止理由（至少10字）<textarea required minLength={10} maxLength={4000} value={reason} onChange={e=>setReason(e.target.value)} placeholder="说明废止原因、适用范围、风险及替代安排"/></label>
        <button className="primary" disabled={busy||!documentId||reason.trim().length<10}>提交废止申请</button>
      </form>}
    </article>
    <article className="panel wide">
      <h3>待审批废止申请（{pending.length}）</h3>
      <table><thead><tr>{['申请编号','文件','理由','替代文件','申请人','申请时间','操作'].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{pending.map(item=><tr key={item.id}>
          <td>#{item.id}</td><td>{docName(item.document_id)}</td><td>{item.reason}</td>
          <td>{item.replacement_document_id?docName(item.replacement_document_id):'无'}</td>
          <td>{item.requested_by}</td><td>{new Date(item.requested_at).toLocaleString()}</td>
          <td>{canApprove?<div className="button-row"><button disabled={busy} onClick={()=>void decide(item,'approve')}>批准废止</button><button className="secondary" disabled={busy} onClick={()=>void decide(item,'reject')}>驳回</button></div>:'无审批权限'}</td>
        </tr>)}{pending.length===0&&<tr><td colSpan={7}>当前没有待审批申请。</td></tr>}</tbody>
      </table>
    </article>
    <article className="panel wide">
      <h3>废止申请历史</h3>
      <table><thead><tr>{['申请编号','文件','状态','申请人','审批人','申请时间','审批时间','审批说明'].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{requests.map(item=><tr key={item.id}>
          <td>#{item.id}</td><td>{docName(item.document_id)}</td><td>{item.status}</td>
          <td>{item.requested_by}</td><td>{item.decided_by??'—'}</td>
          <td>{new Date(item.requested_at).toLocaleString()}</td>
          <td>{item.decided_at?new Date(item.decided_at).toLocaleString():'—'}</td>
          <td>{item.decision_notes??'—'}</td>
        </tr>)}{requests.length===0&&<tr><td colSpan={8}>暂无废止申请历史。</td></tr>}</tbody>
      </table>
    </article>
  </div>;
}
