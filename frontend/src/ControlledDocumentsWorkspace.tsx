import {useCallback,useEffect,useState} from 'react';
import {api} from './api';

type ControlledDocument = {
  id:number; document_code:string; title:string; document_type:string;
  current_version:string; status:string; created_by:number; created_at:string;
};
type DocumentVersion = {
  id:number; document_id:number; version:string; change_summary:string;
  file_reference:string|null; status:string; approved_by:number|null;
  approved_at:string|null; created_by:number; created_at:string;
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
  const [versions,setVersions]=useState<DocumentVersion[]>([]);
  const [requests,setRequests]=useState<RetirementRequest[]>([]);
  const [documentId,setDocumentId]=useState('');
  const [replacementId,setReplacementId]=useState('');
  const [reason,setReason]=useState('');
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [newDocument,setNewDocument]=useState({document_code:'',title:'',document_type:'method',current_version:'1.0'});
  const [newVersion,setNewVersion]=useState({version:'',change_summary:'',file_reference:''});
  const [versionFile,setVersionFile]=useState<File|null>(null);

  const load=useCallback(async()=>{
    const rows=await api<ControlledDocument[]>('/api/documents',token);
    setDocuments(rows);
    const histories=await Promise.all(rows.map(doc=>
      api<RetirementRequest[]>(`/api/documents/${doc.id}/retirement-requests`,token)
    ));
    setRequests(histories.flat().sort((a,b)=>b.requested_at.localeCompare(a.requested_at)));
    setDocumentId(current=>current&&rows.some(x=>String(x.id)===current)?current:String(rows.find(x=>x.status==='active')?.id??rows[0]?.id??''));
  },[token]);

  const loadVersions=useCallback(async()=>{
    if(!documentId){setVersions([]);return;}
    const rows=await api<DocumentVersion[]>(`/api/documents/${documentId}/versions`,token);
    setVersions(rows);
  },[documentId,token]);

  useEffect(()=>{load().catch(e=>setError(e instanceof Error?e.message:'受控文件记录加载失败'));},[load]);
  useEffect(()=>{loadVersions().catch(e=>setError(e instanceof Error?e.message:'文件版本记录加载失败'));},[loadVersions]);

  async function run(action:()=>Promise<unknown>,message:string){
    setBusy(true);setError('');
    try{await action();await load();await loadVersions();setReason('');setReplacementId('');setError(message);}
    catch(e){setError(e instanceof Error?e.message:'受控文件操作失败');}
    finally{setBusy(false);}
  }

  async function createDocument(event:React.FormEvent){
    event.preventDefault();
    await run(async()=>{
      const created=await api<ControlledDocument>('/api/documents',token,{method:'POST',body:JSON.stringify(newDocument)});
      setDocumentId(String(created.id));
      setNewDocument({document_code:'',title:'',document_type:'method',current_version:'1.0'});
    },'受控文件草稿已创建；上传 PDF 并由独立人员批准后才会生效。');
  }

  async function createVersion(event:React.FormEvent){
    event.preventDefault();
    if(!documentId)return;
    await run(async()=>{
      await api<DocumentVersion>(`/api/documents/${documentId}/versions`,token,{
        method:'POST',body:JSON.stringify({...newVersion,file_reference:newVersion.file_reference.trim()||null}),
      });
      setNewVersion({version:'',change_summary:'',file_reference:''});
      await loadVersions();
    },'新版本草稿已建立；须归档 PDF 并由非编制人独立批准。');
  }

  async function uploadVersionFile(event:React.FormEvent){
    event.preventDefault();
    if(!documentId||!versionFile){setError('请选择待归档的 PDF 文件。');return;}
    const target=versions.find(x=>x.status==='draft'&&x.version===documents.find(d=>String(d.id)===documentId)?.current_version);
    if(!target){setError('当前文件没有可上传的草稿版本，请先创建新版本。');return;}
    await run(async()=>{
      const body=new FormData();body.append('file',versionFile,versionFile.name);
      await api(`/api/documents/${documentId}/versions/${target.id}/file`,token,{method:'POST',body});
      setVersionFile(null);
      await loadVersions();
    },'PDF 原件已归档并记录 SHA-256；等待独立批准。');
  }

  async function approveVersion(item:DocumentVersion){
    await run(()=>api<DocumentVersion>(`/api/documents/${item.document_id}/versions/${item.id}/approve`,token,{method:'POST'}),
      '文件版本已由独立审批人批准并生效。');
  }

  async function downloadVersion(item:DocumentVersion){
    setError('');
    try{
      const response=await fetch(`/api/documents/${item.document_id}/versions/${item.id}/file`,{
        headers:{Authorization:`Bearer ${token}`},
      });
      if(!response.ok)throw new Error(response.status===404?'该版本没有归档 PDF。':'文件下载失败，请检查权限或联系管理员。');
      const blob=await response.blob();
      const url=URL.createObjectURL(blob);
      const anchor=document.createElement('a');
      anchor.href=url;anchor.download=`${documents.find(x=>x.id===item.document_id)?.document_code??'controlled-document'}-${item.version}.pdf`;
      document.body.appendChild(anchor);anchor.click();anchor.remove();URL.revokeObjectURL(url);
    }catch(e){setError(e instanceof Error?e.message:'文件下载失败');}
  }

  async function requestRetirement(event:React.FormEvent){
    event.preventDefault();
    if(!documentId||reason.trim().length<10){setError('请选择有效文件并填写至少10字的废止理由');return;}
    await run(()=>api<RetirementRequest>(`/api/documents/${documentId}/retirement-requests`,token,{
      method:'POST',body:JSON.stringify({reason:reason.trim(),replacement_document_id:replacementId?Number(replacementId):null}),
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
  const selected=documents.find(x=>String(x.id)===documentId);
  const currentDraft=versions.find(x=>x.status==='draft'&&x.version===selected?.current_version);
  const docName=(id:number)=>documents.find(x=>x.id===id)?.document_code??String(id);
  const statusLabel=(status:string)=>({draft:'草稿',active:'有效',obsolete:'已废止',pending:'待审批',approved:'已批准',rejected:'已驳回'}[status]??status);

  return <div className="dashboard-grid">
    <article className="panel wide">
      <div className="panel-head"><div><h2>受控文件台账、版本与废止控制</h2><p>文件必须先归档 PDF 原件、再由非编制人独立批准；保留历次版本和 SHA-256 追溯。已废止文件不可重新启用。</p></div></div>
      {error&&<p role="status" className="error-banner">{error}</p>}
      {canManage&&<form className="form-grid" onSubmit={createDocument}>
        <h3 className="wide">新建受控文件（草稿）</h3>
        <label>文件编号<input required maxLength={60} value={newDocument.document_code} onChange={e=>setNewDocument({...newDocument,document_code:e.target.value})}/></label>
        <label>文件类型<input required maxLength={40} value={newDocument.document_type} onChange={e=>setNewDocument({...newDocument,document_type:e.target.value})}/></label>
        <label className="wide">文件名称<input required maxLength={240} value={newDocument.title} onChange={e=>setNewDocument({...newDocument,title:e.target.value})}/></label>
        <label>初始版本<input required maxLength={40} value={newDocument.current_version} onChange={e=>setNewDocument({...newDocument,current_version:e.target.value})}/></label>
        <button className="primary" disabled={busy}>创建文件草稿</button>
      </form>}
      <h3>受控文件台账</h3>
      <table><thead><tr>{['文件编号','文件名称','类型','当前版本','状态'].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{documents.map(doc=><tr key={doc.id}><td>{doc.document_code}</td><td>{doc.title}</td><td>{doc.document_type}</td><td>{doc.current_version}</td><td>{statusLabel(doc.status)}</td></tr>)}
        {documents.length===0&&<tr><td colSpan={5}>暂无受控文件记录。</td></tr>}</tbody>
      </table>
      <div className="form-grid" style={{marginTop:20}}>
        <label className="wide">查看文件版本<select value={documentId} onChange={e=>setDocumentId(e.target.value)}>
          <option value="">请选择文件</option>{documents.map(doc=><option key={doc.id} value={doc.id}>{doc.document_code} · {doc.title} · {doc.current_version} · {statusLabel(doc.status)}</option>)}
        </select></label>
      </div>
      <h3>版本历史</h3>
      <table><thead><tr>{['版本','变更摘要','状态','编制人','批准人','创建时间','操作'].map(x=><th key={x}>{x}</th>)}</tr></thead>
        <tbody>{versions.map(item=><tr key={item.id}><td>{item.version}</td><td>{item.change_summary}</td><td>{statusLabel(item.status)}</td><td>{item.created_by}</td><td>{item.approved_by??'—'}</td><td>{new Date(item.created_at).toLocaleString()}</td><td><div className="button-row">{item.status==='approved'&&<button type="button" className="secondary" onClick={()=>void downloadVersion(item)}>下载归档 PDF</button>}{canApprove&&item.status==='draft'&&<button type="button" disabled={busy} onClick={()=>void approveVersion(item)}>独立批准</button>}</div></td></tr>)}
        {versions.length===0&&<tr><td colSpan={7}>请选择文件；暂无版本记录。</td></tr>}</tbody>
      </table>
      {canManage&&selected?.status!=='obsolete'&&documentId&&<form className="form-grid" onSubmit={createVersion} style={{marginTop:20}}>
        <h3 className="wide">建立新版本草稿</h3>
        <label>版本号<input required maxLength={40} value={newVersion.version} onChange={e=>setNewVersion({...newVersion,version:e.target.value})}/></label>
        <label>文件引用（可选）<input maxLength={500} value={newVersion.file_reference} onChange={e=>setNewVersion({...newVersion,file_reference:e.target.value})}/></label>
        <label className="wide">变更摘要<textarea required value={newVersion.change_summary} onChange={e=>setNewVersion({...newVersion,change_summary:e.target.value})}/></label>
        <button className="primary" disabled={busy||!newVersion.version.trim()||!newVersion.change_summary.trim()}>创建版本草稿</button>
      </form>}
      {canManage&&currentDraft&&<form className="form-grid" onSubmit={uploadVersionFile} style={{marginTop:16}}>
        <h3 className="wide">归档当前草稿 PDF（版本 {currentDraft.version}）</h3>
        <label className="wide">PDF 原件<input required type="file" accept="application/pdf,.pdf" onChange={e=>setVersionFile(e.target.files?.[0]??null)}/></label>
        <button className="primary" disabled={busy||!versionFile}>上传并归档 PDF</button>
      </form>}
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
          <td>#{item.id}</td><td>{docName(item.document_id)}</td><td>{statusLabel(item.status)}</td>
          <td>{item.requested_by}</td><td>{item.decided_by??'—'}</td>
          <td>{new Date(item.requested_at).toLocaleString()}</td>
          <td>{item.decided_at?new Date(item.decided_at).toLocaleString():'—'}</td>
          <td>{item.decision_notes??'—'}</td>
        </tr>)}{requests.length===0&&<tr><td colSpan={8}>暂无废止申请历史。</td></tr>}</tbody>
      </table>
    </article>
  </div>;
}
