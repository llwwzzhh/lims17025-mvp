import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { api } from './api';

type PagedRows<T> = { items:T[]; total:number; limit:number; offset:number; has_more:boolean };
type Product = { id:number; product_code:string; product_name:string; package_type?:string|null; lifecycle_status:string; lifecycle_changed_by?:number|null; lifecycle_changed_at?:string|null; lifecycle_change_reason?:string|null };
type Lot = { id:number; product_id:number; lot_number:string; status:string; quantity:number };
type Equipment = { id:number; equipment_code:string; name:string; status:string; calibration_due_at?:string|null; maintenance_due_at?:string|null };
type Method = { id:number; document_code:string; title:string; status:string; current_version:string };
type ProfileItem = { code:string; name:string; criteria_document_id:number; criteria_document_version:string; acceptance_criteria?:Record<string,unknown> };
type Profile = { id:number; profile_code:string; revision:string; package_type:string; status:string; inspection_items:ProfileItem[]; approved_by?:number|null; approved_at?:string|null };
type Inspection = { id:number; product_id:number; lot_id:number; unit_identifier:string; package_type:string; inspection_item:string; result:string; disposition:string; defect_code?:string|null; inspected_by:number; inspected_at:string; nonconformity_id?:number|null };
type PackageReport = { id:number; report_code:string; version:number; lot_id:number; status:string; created_at:string; revision_reason?:string|null };
type FailureCase = { id:number; case_number:string; product_id:number; lot_id:number|null; unit_identifier:string; source_test_run_id:number|null; failure_symptom:string; status:string; failure_mode?:string|null; analysis_method?:string|null; root_cause?:string|null; corrective_action?:string|null; effectiveness_verification?:string|null; created_at:string };
type Attachment = { id:number; original_filename:string; media_type:string; size_bytes:number; sha256:string; uploaded_at:string };
type FailureEvent = { id:number; event_type:string; event_data:Record<string,unknown>; actor_user_id:number; created_at:string };
type FailureEvidence = { id:number; description:string; linked_at:string; document_version_id?:number|null; raw_data_record_id?:number|null; reliability_observation_id?:number|null; electrical_measurement_id?:number|null; package_inspection_id?:number|null };
type ProductLifecycleEvent = { id:number; previous_status:string; new_status:string; reason:string; actor_user_id:number; created_at:string };

const initialPackage = { productId:'', lotId:'', profileId:'', item:'', unitIdentifier:'', result:'pass', defectCode:'', evidenceReference:'', inspectionData:'{}', methodId:'', methodVersion:'', equipmentId:'' };
const initialCase = { caseNumber:'', productId:'', lotId:'', unitIdentifier:'', sourceTestRunId:'', symptom:'' };

export default function SemiconductorQualityWorkspace({token,canExecute,canManage,canApproveProfile,canReadReports,canCreateReport,canReviewReport,canApproveReport}:{token:string;canExecute:boolean;canManage:boolean;canApproveProfile:boolean;canReadReports:boolean;canCreateReport:boolean;canReviewReport:boolean;canApproveReport:boolean}) {
  const [products,setProducts]=useState<Product[]>([]);
  const [lots,setLots]=useState<Lot[]>([]);
  const [equipment,setEquipment]=useState<Equipment[]>([]);
  const [methods,setMethods]=useState<Method[]>([]);
  const [profiles,setProfiles]=useState<Profile[]>([]);
  const [inspections,setInspections]=useState<Inspection[]>([]);
  const [cases,setCases]=useState<FailureCase[]>([]);
  const [reports,setReports]=useState<PackageReport[]>([]);
  const [inspectionTotal,setInspectionTotal]=useState(0);
  const [caseTotal,setCaseTotal]=useState(0);
  const [inspectionHasMore,setInspectionHasMore]=useState(false);
  const [caseHasMore,setCaseHasMore]=useState(false);
  const [loadingMore,setLoadingMore]=useState(false);
  const [reportCode,setReportCode]=useState('');
  const [selectedProductId,setSelectedProductId]=useState('');
  const [nextLifecycle,setNextLifecycle]=useState('');
  const [lifecycleReason,setLifecycleReason]=useState('');
  const [lifecycleEvents,setLifecycleEvents]=useState<ProductLifecycleEvent[]>([]);
  const [profileCode,setProfileCode]=useState('');
  const [profileRevision,setProfileRevision]=useState('A');
  const [profilePackageType,setProfilePackageType]=useState('DIP');
  const [profileReason,setProfileReason]=useState('');
  const [profileItemsJson,setProfileItemsJson]=useState('[]');
  const [reportLotId,setReportLotId]=useState('');
  const [revisionReason,setRevisionReason]=useState('');
  const [attachments,setAttachments]=useState<Attachment[]>([]);
  const [events,setEvents]=useState<FailureEvent[]>([]);
  const [eventTotal,setEventTotal]=useState(0);
  const [eventHasMore,setEventHasMore]=useState(false);
  const [loadingMoreEvents,setLoadingMoreEvents]=useState(false);
  const [linkedEvidence,setLinkedEvidence]=useState<FailureEvidence[]>([]);
  const [evidenceType,setEvidenceType]=useState('electrical_measurement_id');
  const [evidenceId,setEvidenceId]=useState('');
  const [evidenceDescription,setEvidenceDescription]=useState('');
  const [selectedCase,setSelectedCase]=useState('');
  const [packageForm,setPackageForm]=useState(initialPackage);
  const [caseForm,setCaseForm]=useState(initialCase);
  const [attachmentFile,setAttachmentFile]=useState<File|null>(null);
  const [investigation,setInvestigation]=useState({failureMode:'',analysisMethod:'',rootCause:'',correctiveAction:'',effectivenessVerification:''});
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);

  async function loadAll() {
    const results=await Promise.allSettled([
      api<Product[]>('/api/ic/products',token),
      api<Lot[]>('/api/ic/lots',token),
      api<Equipment[]>('/api/equipment',token),
      api<Method[]>('/api/documents',token),
      api<Profile[]>('/api/ic/quality/package-inspection-profiles',token),
      api<PagedRows<Inspection>>('/api/ic/quality/package-inspections/paged?limit=100&offset=0',token),
      api<PagedRows<FailureCase>>('/api/ic/quality/failure-cases/paged?limit=100&offset=0',token),
    ]);
    const [p,l,e,m,pr,ins,fa]=results;
    if(p.status==='fulfilled')setProducts(p.value);
    if(l.status==='fulfilled')setLots(l.value);
    if(e.status==='fulfilled')setEquipment(e.value);
    if(m.status==='fulfilled')setMethods(m.value);
    if(pr.status==='fulfilled')setProfiles(pr.value);
    if(ins.status==='fulfilled'){setInspections(ins.value.items);setInspectionTotal(ins.value.total);setInspectionHasMore(ins.value.has_more)}
    if(fa.status==='fulfilled'){setCases(fa.value.items);setCaseTotal(fa.value.total);setCaseHasMore(fa.value.has_more)}
    const failures=results.filter(x=>x.status==='rejected');
    if(failures.length===results.length)setError('无法加载半导体质量数据，请检查账户权限或服务连接。');
  }

  async function refreshFailureEvents(caseId:number,append=false) {
    const offset=append?events.length:0;
    const page=await api<PagedRows<FailureEvent>>(`/api/ic/quality/failure-cases/${caseId}/events/paged?limit=100&offset=${offset}`,token);
    setEvents(current=>append?[...current,...page.items]:page.items);
    setEventTotal(page.total);setEventHasMore(page.has_more);
  }

  async function loadMoreFailureEvents() {
    if(loadingMoreEvents||!eventHasMore||!selectedCase)return;
    setLoadingMoreEvents(true);setError('');
    try{await refreshFailureEvents(Number(selectedCase),true)}
    catch(e){setError(e instanceof Error?e.message:'加载更多失效分析事件失败')}
    finally{setLoadingMoreEvents(false)}
  }

  async function loadMoreQualityRows(kind:'inspections'|'cases') {
    if(loadingMore)return;
    setLoadingMore(true);setError('');
    try {
      if(kind==='inspections'&&inspectionHasMore){
        const page=await api<PagedRows<Inspection>>(`/api/ic/quality/package-inspections/paged?limit=100&offset=${inspections.length}`,token);
        setInspections(old=>[...old,...page.items]);setInspectionTotal(page.total);setInspectionHasMore(page.has_more);
      } else if(kind==='cases'&&caseHasMore){
        const page=await api<PagedRows<FailureCase>>(`/api/ic/quality/failure-cases/paged?limit=100&offset=${cases.length}`,token);
        setCases(old=>[...old,...page.items]);setCaseTotal(page.total);setCaseHasMore(page.has_more);
      }
    } catch(e) {setError(e instanceof Error?e.message:'加载更多半导体质量记录失败')}
    finally {setLoadingMore(false)}
  }

  useEffect(()=>{void loadAll()},[token]);
  useEffect(()=>{
    if(!canReadReports){setReports([]);return}
    let live=true;
    api<PackageReport[]>('/api/ic/quality/package-inspection-reports',token)
      .then(rows=>{if(live)setReports(rows)})
      .catch(e=>{if(live)setError(e instanceof Error?e.message:'加载封装检查报告失败')});
    return()=>{live=false};
  },[token,canReadReports]);

  useEffect(()=>{
    if(!selectedProductId){setLifecycleEvents([]);return}
    let live=true;
    api<ProductLifecycleEvent[]>(`/api/ic/products/${selectedProductId}/lifecycle`,token)
      .then(rows=>{if(live)setLifecycleEvents(rows)})
      .catch(e=>{if(live)setError(e instanceof Error?e.message:'加载产品生命周期历史失败')});
    return()=>{live=false};
  },[token,selectedProductId]);

  useEffect(()=>{
    if(!selectedCase){setAttachments([]);setEvents([]);setEventTotal(0);setEventHasMore(false);setLinkedEvidence([]);return}
    let live=true;
    Promise.all([
      api<Attachment[]>(`/api/ic/quality/failure-cases/${selectedCase}/attachments`,token),
      api<PagedRows<FailureEvent>>(`/api/ic/quality/failure-cases/${selectedCase}/events/paged?limit=100&offset=0`,token),
      api<FailureEvidence[]>(`/api/ic/quality/failure-cases/${selectedCase}/evidence`,token),
    ]).then(([files,history,links])=>{if(live){setAttachments(files);setEvents(history.items);setEventTotal(history.total);setEventHasMore(history.has_more);setLinkedEvidence(links)}})
      .catch(e=>{if(live)setError(e instanceof Error?e.message:'加载失效分析证据或时间线失败')});
    return()=>{live=false};
  },[token,selectedCase]);

  const activeProfiles=profiles.filter(p=>p.status==='active');
  const selectedProfile=activeProfiles.find(p=>String(p.id)===packageForm.profileId);
  const profileItems=selectedProfile?.inspection_items??[];
  const selectedItem=profileItems.find(x=>x.code===packageForm.item||x.name===packageForm.item);
  const productLots=useMemo(()=>lots.filter(x=>x.product_id===Number(packageForm.productId)&&!['hold','released','scrapped'].includes(x.status)),[lots,packageForm.productId]);
  const caseProductLots=useMemo(()=>lots.filter(x=>x.product_id===Number(caseForm.productId)&&!['scrapped'].includes(x.status)),[lots,caseForm.productId]);
  const activeMethods=methods.filter(x=>x.status==='active');
  const availableEquipment=equipment.filter(x=>x.status==='available'&&!!x.calibration_due_at&&Date.parse(x.calibration_due_at)>=Date.now()&&(!x.maintenance_due_at||Date.parse(x.maintenance_due_at)>=Date.now()));
  function setPackage<K extends keyof typeof initialPackage>(key:K,value:string){setPackageForm(old=>({...old,[key]:value}))}
  function setCase<K extends keyof typeof initialCase>(key:K,value:string){setCaseForm(old=>({...old,[key]:value}))}

  async function createInspectionProfile(event:FormEvent) {
    event.preventDefault();if(!canManage)return;
    setBusy(true);setError('');
    try {
      const inspectionItems=JSON.parse(profileItemsJson);
      if(!Array.isArray(inspectionItems)||inspectionItems.length===0)throw new Error('检查项目必须是非空 JSON 数组');
      await api('/api/ic/quality/package-inspection-profiles',token,{method:'POST',body:JSON.stringify({
        profile_code:profileCode.trim(),revision:profileRevision.trim(),package_type:profilePackageType.trim(),
        change_reason:profileReason.trim(),inspection_items:inspectionItems,
      })});
      setProfiles(await api<Profile[]>('/api/ic/quality/package-inspection-profiles',token));
      setProfileReason('');setError('封装检查配置草稿已创建，需独立批准后才能用于检测。');
    } catch(e) {setError(e instanceof Error?e.message:'创建封装检查配置失败')}
    finally {setBusy(false)}
  }

  async function approveInspectionProfile(profileId:number) {
    if(!canApproveProfile)return;
    setBusy(true);setError('');
    try {
      await api(`/api/ic/quality/package-inspection-profiles/${profileId}/approve`,token,{method:'POST'});
      setProfiles(await api<Profile[]>('/api/ic/quality/package-inspection-profiles',token));
      setError('封装检查配置已批准并启用。');
    } catch(e) {setError(e instanceof Error?e.message:'批准封装检查配置失败')}
    finally {setBusy(false)}
  }

  async function submitProductLifecycle(event:FormEvent) {
    event.preventDefault();if(!canManage||!selectedProductId||!nextLifecycle)return;
    setBusy(true);setError('');
    try {
      await api(`/api/ic/products/${selectedProductId}/lifecycle`,token,{method:'POST',body:JSON.stringify({
        lifecycle_status:nextLifecycle,reason:lifecycleReason.trim(),
      })});
      await loadAll();
      setLifecycleEvents(await api<ProductLifecycleEvent[]>(`/api/ic/products/${selectedProductId}/lifecycle`,token));
      setNextLifecycle('');setLifecycleReason('');
      setError('产品生命周期状态已更新，并写入不可修改的历史记录。');
    } catch(e) {setError(e instanceof Error?e.message:'更新产品生命周期失败')}
    finally {setBusy(false)}
  }

  async function submitInspection(event:FormEvent) {
    event.preventDefault();if(!canExecute)return;
    setBusy(true);setError('');
    try {
      const inspectionData=JSON.parse(packageForm.inspectionData||'{}');
      if(!inspectionData||Array.isArray(inspectionData)||typeof inspectionData!=='object')throw new Error('检查数据必须是 JSON 对象');
      if(packageForm.result==='fail'&&(!packageForm.defectCode.trim()||(!packageForm.evidenceReference.trim()&&Object.keys(inspectionData).length===0)))throw new Error('FAIL 必须填写缺陷代码，并提供证据引用或检查数据');
      await api('/api/ic/quality/package-inspections',token,{method:'POST',body:JSON.stringify({
        product_id:Number(packageForm.productId),lot_id:Number(packageForm.lotId),unit_identifier:packageForm.unitIdentifier.trim(),
        package_type:selectedProfile?.package_type,inspection_item:packageForm.item,result:packageForm.result,
        defect_code:packageForm.defectCode.trim()||null,evidence_reference:packageForm.evidenceReference.trim()||null,
        inspection_data:inspectionData,method_document_id:Number(packageForm.methodId),method_version:packageForm.methodVersion,
        profile_id:Number(packageForm.profileId),equipment_id:packageForm.equipmentId?Number(packageForm.equipmentId):null,
        disposition:'pending',
      })});
      setPackageForm(initialPackage);await loadAll();setError('封装检查记录已保存；FAIL 结果会自动建立不符合项并隔离批次。');
    } catch(e) {setError(e instanceof Error?e.message:'保存封装检查记录失败')}
    finally {setBusy(false)}
  }

  async function createPackageReport(event:FormEvent) {
    event.preventDefault();if(!canCreateReport)return;
    setBusy(true);setError('');
    try {
      await api('/api/ic/quality/package-inspection-reports',token,{method:'POST',body:JSON.stringify({report_code:reportCode.trim(),lot_id:Number(reportLotId)})});
      setReportCode('');
      const rows=await api<PackageReport[]>('/api/ic/quality/package-inspection-reports',token);setReports(rows);
      setError('封装检查报告快照已创建，等待独立技术审核和批准。');
    } catch(e) {setError(e instanceof Error?e.message:'创建封装检查报告失败')}
    finally {setBusy(false)}
  }

  async function advanceReport(reportId:number,action:'technical-review'|'approve') {
    setBusy(true);setError('');
    try {
      await api(`/api/ic/quality/package-inspection-reports/${reportId}/${action}`,token,{method:'POST'});
      const rows=await api<PackageReport[]>('/api/ic/quality/package-inspection-reports',token);setReports(rows);
      setError(action==='approve'?'封装检查报告已批准。':'封装检查报告技术审核已完成。');
    } catch(e) {setError(e instanceof Error?e.message:'报告流程操作失败')}
    finally {setBusy(false)}
  }

  async function createPackageReportRevision(reportId:number) {
    if(!canCreateReport||revisionReason.trim().length<10)return;
    setBusy(true);setError('');
    try {
      await api(`/api/ic/quality/package-inspection-reports/${reportId}/revision`,token,{method:'POST',body:JSON.stringify({revision_reason:revisionReason.trim()})});
      setRevisionReason('');
      const rows=await api<PackageReport[]>('/api/ic/quality/package-inspection-reports',token);setReports(rows);
      setError('报告修订草稿已创建，原批准版本继续保留。');
    } catch(e) {setError(e instanceof Error?e.message:'创建报告修订失败')}
    finally {setBusy(false)}
  }

  async function downloadPackageReport(report:PackageReport) {
    try {
      const response=await fetch(`${import.meta.env.VITE_API_BASE??''}/api/ic/quality/package-inspection-reports/${report.id}/pdf`,{headers:{Authorization:`Bearer ${token}`}});
      if(!response.ok)throw new Error('报告 PDF 下载失败');
      const blob=await response.blob();const url=URL.createObjectURL(blob);const link=document.createElement('a');
      link.href=url;link.download=`${report.report_code}-v${report.version}.pdf`;link.click();window.setTimeout(()=>URL.revokeObjectURL(url),1000);
    } catch(e) {setError(e instanceof Error?e.message:'报告 PDF 下载失败')}
  }

  async function submitFailureCase(event:FormEvent) {
    event.preventDefault();if(!canManage)return;
    setBusy(true);setError('');
    try {
      await api('/api/ic/quality/failure-cases',token,{method:'POST',body:JSON.stringify({
        case_number:caseForm.caseNumber.trim(),product_id:Number(caseForm.productId),
        lot_id:caseForm.lotId?Number(caseForm.lotId):null,
        unit_identifier:caseForm.unitIdentifier.trim(),
        source_test_run_id:caseForm.sourceTestRunId?Number(caseForm.sourceTestRunId):null,
        failure_symptom:caseForm.symptom.trim(),
      })});
      setCaseForm(initialCase);await loadAll();setError('失效分析案件已创建。');
    } catch(e) {setError(e instanceof Error?e.message:'创建失效分析案件失败')}
    finally {setBusy(false)}
  }

  async function saveInvestigation(event:FormEvent) {
    event.preventDefault();if(!canManage||!selectedCase)return;
    setBusy(true);setError('');
    try {
      await api(`/api/ic/quality/failure-cases/${selectedCase}`,token,{method:'PATCH',body:JSON.stringify({
        failure_mode:investigation.failureMode.trim(),analysis_method:investigation.analysisMethod.trim(),
        root_cause:investigation.rootCause.trim(),corrective_action:investigation.correctiveAction.trim(),
        effectiveness_verification:investigation.effectivenessVerification.trim(),
      })});
      await loadAll();await refreshFailureEvents(Number(selectedCase));setError('失效分析调查与纠正措施已保存。');
    } catch(e) {setError(e instanceof Error?e.message:'保存失效分析调查失败')}
    finally {setBusy(false)}
  }

  async function closeFailureCase() {
    if(!canManage||!selectedCase)return;
    setBusy(true);setError('');
    try {
      await api(`/api/ic/quality/failure-cases/${selectedCase}/close`,token,{method:'POST'});
      await loadAll();await refreshFailureEvents(Number(selectedCase));setError('失效分析案件已关闭，原始调查记录已锁定。');
    } catch(e) {setError(e instanceof Error?e.message:'关闭失效分析案件失败')}
    finally {setBusy(false)}
  }

  async function linkSourceEvidence(event:FormEvent) {
    event.preventDefault();if(!canManage||!selectedCase||!evidenceId.trim())return;
    setBusy(true);setError('');
    try {
      await api(`/api/ic/quality/failure-cases/${selectedCase}/evidence`,token,{method:'POST',body:JSON.stringify({
        [evidenceType]:Number(evidenceId),description:evidenceDescription.trim(),
      })});
      const [links,history]=await Promise.all([
        api<FailureEvidence[]>(`/api/ic/quality/failure-cases/${selectedCase}/evidence`,token),
        api<PagedRows<FailureEvent>>(`/api/ic/quality/failure-cases/${selectedCase}/events/paged?limit=100&offset=0`,token),
      ]);
      setLinkedEvidence(links);setEvents(history.items);setEventTotal(history.total);setEventHasMore(history.has_more);setEvidenceId('');setEvidenceDescription('');
      setError('受控来源证据已关联至失效分析案件。');
    } catch(e) {setError(e instanceof Error?e.message:'关联来源证据失败')}
    finally {setBusy(false)}
  }

  async function uploadAttachment(event:FormEvent) {
    event.preventDefault();if(!canManage||!selectedCase||!attachmentFile)return;
    setBusy(true);setError('');
    try {
      const body=new FormData();body.append('upload',attachmentFile);
      await api(`/api/ic/quality/failure-cases/${selectedCase}/attachments`,token,{method:'POST',body});
      setAttachmentFile(null);
      const rows=await api<Attachment[]>(`/api/ic/quality/failure-cases/${selectedCase}/attachments`,token);
      setAttachments(rows);await refreshFailureEvents(Number(selectedCase));setError('失效分析证据附件已上传并完成 SHA-256 登记。');
    } catch(e) {setError(e instanceof Error?e.message:'上传失效分析附件失败')}
    finally {setBusy(false)}
  }

  return <article className="panel wide">
    <div className="panel-head"><div><h2>半导体封装检查与失效分析</h2><p>封装检查依据受控配置文件执行；失败结果自动关联不符合项和批次隔离。失效分析附件保留原始文件及 SHA-256。</p></div><button className="secondary" disabled={busy} onClick={()=>void loadAll()}>刷新</button></div>
    {error&&<p className="status-chip" role="status">{error}</p>}
    <h3>IC 产品生命周期</h3>
    <p className="muted">产品主数据创建后保持身份与技术属性不变；状态仅允许受控推进，且变更必须由独立人员说明原因。</p>
    <label>查看产品生命周期<select value={selectedProductId} onChange={e=>{setSelectedProductId(e.target.value);setNextLifecycle('')}}><option value="">选择产品</option>{products.map(p=><option key={p.id} value={p.id}>{p.product_code} · {p.product_name} · {p.lifecycle_status}</option>)}</select></label>
    {canManage&&selectedProductId&&<form className="form-grid" onSubmit={submitProductLifecycle}>      <label>目标状态<select required value={nextLifecycle} onChange={e=>setNextLifecycle(e.target.value)}><option value="">选择下一状态</option>{(products.find(p=>String(p.id)===selectedProductId)?.lifecycle_status==='development'?['qualification','obsolete']:products.find(p=>String(p.id)===selectedProductId)?.lifecycle_status==='qualification'?['production','obsolete']:products.find(p=>String(p.id)===selectedProductId)?.lifecycle_status==='production'?['obsolete']:[]).map(s=><option key={s} value={s}>{s}</option>)}</select></label>
      <label className="wide">变更原因（至少10字）<input required minLength={10} maxLength={2000} value={lifecycleReason} onChange={e=>setLifecycleReason(e.target.value)}/></label>
      <button className="primary" disabled={busy||!selectedProductId||!nextLifecycle||lifecycleReason.trim().length<10}>提交生命周期变更</button>
    </form>}
    {selectedProductId&&<div className="table-wrap"><table><thead><tr><th>原状态</th><th>新状态</th><th>原因</th><th>操作人 ID</th><th>时间</th></tr></thead><tbody>
      {lifecycleEvents.map(x=><tr key={x.id}><td>{x.previous_status}</td><td>{x.new_status}</td><td>{x.reason}</td><td>{x.actor_user_id}</td><td>{new Date(x.created_at).toLocaleString()}</td></tr>)}
      {!lifecycleEvents.length&&<tr><td colSpan={5} className="muted">暂无生命周期变更记录</td></tr>}
    </tbody></table></div>}
    <h3>封装检查配置</h3>
    {canManage&&<form className="form-grid" onSubmit={createInspectionProfile}>
      <label>配置代码<input required maxLength={80} value={profileCode} onChange={e=>setProfileCode(e.target.value)}/></label>
      <label>版本<input required maxLength={40} value={profileRevision} onChange={e=>setProfileRevision(e.target.value)}/></label>
      <label>封装类型<input required maxLength={100} value={profilePackageType} onChange={e=>setProfilePackageType(e.target.value)}/></label>
      <label>变更原因<input required minLength={5} maxLength={1000} value={profileReason} onChange={e=>setProfileReason(e.target.value)}/></label>
      <label className="wide">检查项目 JSON（每项必须引用受控验收依据）<textarea rows={4} value={profileItemsJson} onChange={e=>setProfileItemsJson(e.target.value)} placeholder='[{"code":"VISUAL","name":"外观检查","unit":"项","acceptance_criteria":{"criteria":"填写受控验收准则"},"criteria_document_id":实际文件版本ID,"criteria_document_version":"A","required":true}]'/></label>
      <button className="primary" disabled={busy||!profileCode.trim()||!profileReason.trim()}>创建配置草稿</button>
    </form>}
    <div className="table-wrap"><table><thead><tr><th>配置代码</th><th>版本</th><th>封装类型</th><th>状态</th><th>批准人</th><th>操作</th></tr></thead><tbody>
      {profiles.map(p=><tr key={p.id}><td>{p.profile_code}</td><td>{p.revision}</td><td>{p.package_type}</td><td>{p.status}</td><td>{p.approved_by??'—'}</td><td>{p.status==='draft'&&canApproveProfile&&<button className="secondary" disabled={busy} onClick={()=>void approveInspectionProfile(p.id)}>独立批准</button>}</td></tr>)}
      {!profiles.length&&<tr><td colSpan={6} className="muted">暂无封装检查配置</td></tr>}
    </tbody></table></div>
    <h3>封装检查记录</h3>
    {canExecute&&<form className="form-grid" onSubmit={submitInspection}>
      <label>产品<select required value={packageForm.productId} onChange={e=>setPackageForm({...initialPackage,productId:e.target.value})}><option value="">选择产品</option>{products.map(p=><option key={p.id} value={p.id}>{p.product_code} · {p.product_name}</option>)}</select></label>
      <label>批次<select required value={packageForm.lotId} onChange={e=>setPackage('lotId',e.target.value)}><option value="">选择批次</option>{productLots.map(l=><option key={l.id} value={l.id}>{l.lot_number} · {l.status}</option>)}</select></label>
      <label>检查配置<select required value={packageForm.profileId} onChange={e=>setPackageForm(old=>({...old,profileId:e.target.value,item:''}))}><option value="">选择已启用配置</option>{activeProfiles.map(p=><option key={p.id} value={p.id}>{p.profile_code} · {p.revision} · {p.package_type}</option>)}</select></label>
      <label>检查项目<select required value={packageForm.item} onChange={e=>setPackage('item',e.target.value)}><option value="">选择配置项目</option>{profileItems.map(x=><option key={x.code} value={x.code}>{x.code} · {x.name}</option>)}</select></label>
      <label>单颗编号<input required maxLength={120} value={packageForm.unitIdentifier} onChange={e=>setPackage('unitIdentifier',e.target.value)}/></label>
      <label>检查结果<select value={packageForm.result} onChange={e=>setPackage('result',e.target.value)}><option value="pass">PASS</option><option value="fail">FAIL</option><option value="conditional">有条件</option><option value="not_applicable">不适用</option></select></label>
      <label>缺陷代码<input maxLength={60} value={packageForm.defectCode} onChange={e=>setPackage('defectCode',e.target.value)} placeholder="FAIL 必填"/></label>
      <label>证据引用<input maxLength={500} value={packageForm.evidenceReference} onChange={e=>setPackage('evidenceReference',e.target.value)}/></label>
      <label>检测方法<select required value={packageForm.methodId} onChange={e=>{const m=activeMethods.find(x=>String(x.id)===e.target.value);setPackageForm(old=>({...old,methodId:e.target.value,methodVersion:m?.current_version??''}))}}><option value="">选择有效方法</option>{activeMethods.map(m=><option key={m.id} value={m.id}>{m.document_code} · {m.title} · {m.current_version}</option>)}</select></label>
      <label>方法版本<input required value={packageForm.methodVersion} onChange={e=>setPackage('methodVersion',e.target.value)}/></label>
      <label>设备（可选）<select value={packageForm.equipmentId} onChange={e=>setPackage('equipmentId',e.target.value)}><option value="">手工检查/不指定</option>{availableEquipment.map(x=><option key={x.id} value={x.id}>{x.equipment_code} · {x.name}</option>)}</select></label>
      <label className="wide">检查数据 JSON<textarea rows={2} value={packageForm.inspectionData} onChange={e=>setPackage('inspectionData',e.target.value)}/></label>
      <button className="primary" disabled={busy||!selectedItem||!packageForm.productId||!packageForm.lotId||!packageForm.methodId}>保存封装检查</button>
    </form>}
    {!canExecute&&<p className="muted">当前账号没有封装检查执行权限。</p>}
    <div className="table-wrap"><table><thead><tr><th>时间</th><th>产品/批次</th><th>单颗编号</th><th>项目</th><th>结果</th><th>处置</th><th>不符合项</th></tr></thead><tbody>
      {inspections.map(x=><tr key={x.id}><td>{new Date(x.inspected_at).toLocaleString()}</td><td>{products.find(p=>p.id===x.product_id)?.product_code??x.product_id} / {lots.find(l=>l.id===x.lot_id)?.lot_number??x.lot_id}</td><td>{x.unit_identifier}</td><td>{x.inspection_item}</td><td>{x.result}</td><td>{x.disposition}</td><td>{x.nonconformity_id??'—'}</td></tr>)}
      {!inspections.length&&<tr><td colSpan={7} className="muted">暂无封装检查记录</td></tr>}
    </tbody></table></div>
    <p className="muted">已加载 {inspections.length} / {inspectionTotal} 条封装检查记录</p>
    {inspectionHasMore&&<button className="secondary" disabled={loadingMore} onClick={()=>void loadMoreQualityRows('inspections')}>{loadingMore?'加载中…':'加载更多封装检查记录'}</button>}
    {canReadReports&&<><h3>封装检查报告</h3>
      {canCreateReport&&<form className="form-grid" onSubmit={createPackageReport}>
        <label>报告编号<input required minLength={3} maxLength={80} value={reportCode} onChange={e=>setReportCode(e.target.value)}/></label>
        <label>批次<select required value={reportLotId} onChange={e=>setReportLotId(e.target.value)}><option value="">选择已有检查记录的批次</option>{lots.map(l=><option key={l.id} value={l.id}>{l.lot_number}</option>)}</select></label>
        <button className="primary" disabled={busy||!reportCode.trim()||!reportLotId}>生成报告快照</button>
      </form>}
      <div className="table-wrap"><table><thead><tr><th>报告编号</th><th>版本</th><th>批次</th><th>状态</th><th>创建时间</th><th>操作</th></tr></thead><tbody>
        {reports.map(r=><tr key={r.id}><td>{r.report_code}</td><td>v{r.version}</td><td>{lots.find(l=>l.id===r.lot_id)?.lot_number??r.lot_id}</td><td>{r.status}</td><td>{new Date(r.created_at).toLocaleString()}</td><td>
          {r.status==='draft'&&canReviewReport&&<button className="secondary" disabled={busy} onClick={()=>void advanceReport(r.id,'technical-review')}>技术审核</button>}
          {r.status==='technical_reviewed'&&canApproveReport&&<button className="secondary" disabled={busy} onClick={()=>void advanceReport(r.id,'approve')}>批准</button>}
          {r.status==='approved'&&<><button className="secondary" onClick={()=>void downloadPackageReport(r)}>下载 PDF</button>{canCreateReport&&<><input aria-label="修订原因" minLength={10} maxLength={2000} placeholder="填写修订原因（至少10字）" value={revisionReason} onChange={e=>setRevisionReason(e.target.value)}/><button className="secondary" disabled={busy||revisionReason.trim().length<10} onClick={()=>void createPackageReportRevision(r.id)}>创建修订</button></>}</>}
        </td></tr>)}
        {!reports.length&&<tr><td colSpan={6} className="muted">暂无封装检查报告</td></tr>}
      </tbody></table></div>
    </>}
    <h3>失效分析案件</h3>
    {canManage&&<form className="form-grid" onSubmit={submitFailureCase}>
      <label>案件编号<input required maxLength={100} value={caseForm.caseNumber} onChange={e=>setCase('caseNumber',e.target.value)}/></label>
      <label>产品<select required value={caseForm.productId} onChange={e=>setCaseForm(old=>({...old,productId:e.target.value,lotId:''}))}><option value="">选择产品</option>{products.map(p=><option key={p.id} value={p.id}>{p.product_code} · {p.product_name}</option>)}</select></label>
      <label>批次（可选）<select value={caseForm.lotId} onChange={e=>setCase('lotId',e.target.value)}><option value="">不关联批次</option>{caseProductLots.map(l=><option key={l.id} value={l.id}>{l.lot_number}</option>)}</select></label>
      <label>单颗编号<input required maxLength={120} value={caseForm.unitIdentifier} onChange={e=>setCase('unitIdentifier',e.target.value)}/></label>
      <label>来源测试运行 ID（可选）<input type="number" min="1" value={caseForm.sourceTestRunId} onChange={e=>setCase('sourceTestRunId',e.target.value)}/></label>
      <label className="wide">失效现象<textarea required minLength={5} maxLength={4000} rows={2} value={caseForm.symptom} onChange={e=>setCase('symptom',e.target.value)}/></label>
      <button className="primary" disabled={busy||!caseForm.productId||!caseForm.caseNumber.trim()}>创建失效分析案件</button>
    </form>}
    <div className="table-wrap"><table><thead><tr><th>案件编号</th><th>产品</th><th>批次</th><th>单颗编号</th><th>失效现象</th><th>状态</th><th>附件</th></tr></thead><tbody>
      {cases.map(x=><tr key={x.id} onClick={()=>{setSelectedCase(String(x.id));setInvestigation({failureMode:x.failure_mode??'',analysisMethod:x.analysis_method??'',rootCause:x.root_cause??'',correctiveAction:x.corrective_action??'',effectivenessVerification:x.effectiveness_verification??''})}} className={selectedCase===String(x.id)?'selected-row':''}><td>{x.case_number}</td><td>{products.find(p=>p.id===x.product_id)?.product_code??x.product_id}</td><td>{lots.find(l=>l.id===x.lot_id)?.lot_number??'—'}</td><td>{x.unit_identifier}</td><td>{x.failure_symptom}</td><td>{x.status}</td><td>{selectedCase===String(x.id)?attachments.length:'点击查看'}</td></tr>)}
      {!cases.length&&<tr><td colSpan={7} className="muted">暂无失效分析案件</td></tr>}
    </tbody></table></div>
    <p className="muted">已加载 {cases.length} / {caseTotal} 条失效分析案件</p>
    {caseHasMore&&<button className="secondary" disabled={loadingMore} onClick={()=>void loadMoreQualityRows('cases')}>{loadingMore?'加载中…':'加载更多失效分析案件'}</button>}
    {selectedCase&&<section className="panel"><div className="panel-head"><div><h3>案件 #{selectedCase} 的调查与证据</h3><p>原始文件不可覆盖；每个附件均有独立 SHA-256。</p></div><button className="secondary" onClick={()=>setSelectedCase('')}>关闭</button></div>
      {canManage&&cases.find(x=>String(x.id)===selectedCase)?.status==='open'&&<>
        <form className="form-grid" onSubmit={linkSourceEvidence}>
          <label>来源类型<select value={evidenceType} onChange={e=>setEvidenceType(e.target.value)}><option value="document_version_id">受控文件版本 ID</option><option value="raw_data_record_id">原始数据记录 ID</option><option value="reliability_observation_id">可靠性观察记录 ID</option><option value="electrical_measurement_id">电气测量记录 ID</option><option value="package_inspection_id">封装检查记录 ID</option></select></label>
          <label>来源记录 ID<input required type="number" min="1" value={evidenceId} onChange={e=>setEvidenceId(e.target.value)}/></label>
          <label className="wide">关联说明<input required minLength={3} maxLength={500} value={evidenceDescription} onChange={e=>setEvidenceDescription(e.target.value)}/></label>
          <button className="secondary" disabled={busy||!evidenceId||evidenceDescription.trim().length<3}>关联来源证据</button>
        </form>
        <form className="form-grid" onSubmit={saveInvestigation}>
          <label>失效模式<input required maxLength={160} value={investigation.failureMode} onChange={e=>setInvestigation(x=>({...x,failureMode:e.target.value}))}/></label>
          <label>分析方法<input required maxLength={160} value={investigation.analysisMethod} onChange={e=>setInvestigation(x=>({...x,analysisMethod:e.target.value}))}/></label>
          <label className="wide">根本原因<textarea required rows={2} maxLength={4000} value={investigation.rootCause} onChange={e=>setInvestigation(x=>({...x,rootCause:e.target.value}))}/></label>
          <label className="wide">纠正措施<textarea required rows={2} maxLength={4000} value={investigation.correctiveAction} onChange={e=>setInvestigation(x=>({...x,correctiveAction:e.target.value}))}/></label>
          <label className="wide">有效性验证<textarea required rows={2} maxLength={4000} value={investigation.effectivenessVerification} onChange={e=>setInvestigation(x=>({...x,effectivenessVerification:e.target.value}))}/></label>
          <button className="primary" disabled={busy}>保存调查与纠正措施</button>
        </form>
        <button className="secondary" disabled={busy||(!attachments.length&&!linkedEvidence.length)} onClick={()=>void closeFailureCase()}>关闭案件（需完整调查与证据）</button>
        <form className="form-grid" onSubmit={uploadAttachment}><label className="wide">上传 PDF / PNG / JPEG 证据<input type="file" accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg" onChange={e=>setAttachmentFile(e.target.files?.[0]??null)}/></label><button className="primary" disabled={busy||!attachmentFile}>上传证据附件</button></form>
      </>}
      <div className="table-wrap"><table><thead><tr><th>文件名</th><th>类型</th><th>大小</th><th>SHA-256</th><th>上传时间</th><th>下载</th></tr></thead><tbody>
        {attachments.map(a=><tr key={a.id}><td>{a.original_filename}</td><td>{a.media_type}</td><td>{a.size_bytes.toLocaleString()} bytes</td><td><code>{a.sha256}</code></td><td>{new Date(a.uploaded_at).toLocaleString()}</td><td><a href={`/api/ic/quality/failure-cases/${selectedCase}/attachments/${a.id}/download`} onClick={async e=>{e.preventDefault();try{const response=await fetch(`${import.meta.env.VITE_API_BASE??''}/api/ic/quality/failure-cases/${selectedCase}/attachments/${a.id}/download`,{headers:{Authorization:`Bearer ${token}`}});if(!response.ok)throw new Error('附件下载失败');const blob=await response.blob();const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download=a.original_filename;link.click();window.setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(err){setError(err instanceof Error?err.message:'附件下载失败')}}}>下载</a></td></tr>)}
        {!attachments.length&&<tr><td colSpan={6} className="muted">暂无证据附件</td></tr>}
      </tbody></table></div>
      <h3>已关联的受控来源证据</h3>
      <div className="table-wrap"><table><thead><tr><th>来源类型</th><th>来源 ID</th><th>关联说明</th><th>关联时间</th></tr></thead><tbody>
        {linkedEvidence.map(link=>{const entry=Object.entries(link).find(([key,value])=>key.endsWith('_id')&&value!==null&&value!==undefined);return <tr key={link.id}><td>{entry?.[0]??'来源'}</td><td>{entry?.[1]??'—'}</td><td>{link.description}</td><td>{new Date(link.linked_at).toLocaleString()}</td></tr>})}
        {!linkedEvidence.length&&<tr><td colSpan={4} className="muted">暂无关联来源证据</td></tr>}
      </tbody></table></div>
      <h3>案件操作时间线（已加载 {events.length} / {eventTotal} 条）</h3>
      <div className="table-wrap"><table><thead><tr><th>时间</th><th>事件</th><th>操作人 ID</th><th>记录详情</th></tr></thead><tbody>
        {events.map(event=><tr key={event.id}><td>{new Date(event.created_at).toLocaleString()}</td><td>{event.event_type}</td><td>{event.actor_user_id}</td><td><code>{JSON.stringify(event.event_data)}</code></td></tr>)}
        {!events.length&&<tr><td colSpan={4} className="muted">暂无案件事件</td></tr>}
        {eventHasMore&&<tr><td colSpan={4}><button type="button" className="secondary" onClick={()=>void loadMoreFailureEvents()} disabled={loadingMoreEvents}>{loadingMoreEvents?"加载中…":"加载更多案件事件"}</button></td></tr>}
      </tbody></table></div>
    </section>}
  </article>;
}
