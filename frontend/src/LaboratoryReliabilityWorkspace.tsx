import { useEffect, useState } from 'react';
import { api } from './api';

type Page<T>={items:T[];total:number;limit:number;offset:number;has_more:boolean};
type SampleOption = {id:number;sample_code:string;model:string;quantity:number;receipt_status:string;status:string};
type ProductOption = {id:number;product_code:string;product_name:string;device_family:string};
type AliquotOption = {id:number;aliquot_code:string;quantity:number;available_quantity:number;purpose:string;storage_location:string};
type SampleAllocations = {sample_id:number;sample_quantity:number;unaliquoted_available_quantity:number;aliquots:AliquotOption[]};
type EquipmentOption = {id:number;equipment_code:string;name:string;status:string;calibration_due_at:string|null;maintenance_due_at:string|null};
type MethodOption = {id:number;document_code:string;title:string;current_version:string;status:string;document_type:string};
type SpecOption = {specification_revision:string;status:string};
type Study = {id:number;study_number:string;sample_id:number;aliquot_id:number|null;product_id:number;sample_quantity:number;test_standard:string;test_type:string;stress_conditions:Record<string,unknown>;planned_duration_hours:number;planned_observation_hours:number[];specification_revision:string;equipment_id:number;method_document_id:number;method_version:string;status:string;started_at:string|null;completed_at:string|null};
type Observation = {id:number;unit_identifier:string;observation_time_hours:number;result:string;measurements:Record<string,unknown>;notes:string|null;observed_at:string;measurement_time_basis:string;import_batch_id:number|null;source_file_row:number|null;recorded_by:number};
type ImportBatch = {id:number;original_filename:string;sha256:string;row_count:number;valid_count:number;invalid_count:number;status:string;imported_at:string;committed_at:string|null};
type ReliabilityEvent = {id:number;event_type:string;reason:string|null;event_data:Record<string,unknown>;actor_user_id:number;created_at:string};
type StudyDetail = {study:Study;events:ReliabilityEvent[];observations:Observation[];import_batches:ImportBatch[]};
type ReliabilityReport = {id:number;report_code:string;version:number;study_id:number;status:string;snapshot_sha256:string;revision_reason:string|null;supersedes_report_id:number|null;created_by:number;technical_reviewed_by:number|null;approved_by:number|null;approved_at:string|null};
type ReliabilityCorrection = {id:number;report_id:number;observation_id:number;field_name:string;original_value:unknown;proposed_value:unknown;reason:string;evidence_reference:string;status:string;requested_by:number;reviewed_by:number|null;approved_by:number|null;review_notes:string|null;approval_notes:string|null;nonconformity_id:number|null;impact_assessment_status:string;impact_assessment_decision:string|null;impact_assessment_notes:string|null;impact_assessment_evidence_reference:string|null;impact_assessed_by:number|null;impact_assessed_at:string|null};
type ReliabilityNotice = {id:number;original_report_id:number;replacement_report_id:number;original_delivery_id:number;replacement_delivery_id:number|null;recipient_name:string;recipient_email:string|null;channel:string;status:string;notified_at:string|null;notification_evidence_reference:string|null;acknowledged_at:string|null;acknowledgement_reference:string|null};
type ReliabilityDelivery = {id:number;report_id:number;channel:string;recipient_name:string;recipient_email:string|null;evidence_reference:string;notes:string|null;delivered_by:number;delivered_at:string};
type ReliabilityLineage = {integrity_status:'consistent'|'attention_required';warnings:Array<{code:string;report_id:number;related_report_id?:number;related_report_ids?:number[]}>;reports:Array<{report_id:number;report_code:string;version:number;study_id:number;status:string;supersedes_report_id:number|null;snapshot_sha256:string}>};
type Preview = {id:number;study_id:number;original_filename:string;sha256:string;row_count:number;valid_count:number;invalid_count:number;status:string;rows:Array<{source_row:number;unit_identifier:string;observation_time_hours:number|null;result:string|null;measurements:Record<string,unknown>;errors:string[]}>};

export default function LaboratoryReliabilityWorkspace({token,canManage,canManageNonconformities,canExecute,canCreateReport,canReviewReport,canApproveReport,canReadReports,canDeliverReport}:{token:string;canManage:boolean;canManageNonconformities:boolean;canExecute:boolean;canCreateReport:boolean;canReviewReport:boolean;canApproveReport:boolean;canReadReports:boolean;canDeliverReport:boolean}){
  const [samples,setSamples]=useState<SampleOption[]>([]);
  const [products,setProducts]=useState<ProductOption[]>([]);
  const [equipment,setEquipment]=useState<EquipmentOption[]>([]);
  const [methods,setMethods]=useState<MethodOption[]>([]);
  const [studies,setStudies]=useState<Study[]>([]);
  const [studyTotal,setStudyTotal]=useState(0);
  const [studyHasMore,setStudyHasMore]=useState(false);
  const [loadingMoreStudies,setLoadingMoreStudies]=useState(false);
  const [reports,setReports]=useState<ReliabilityReport[]>([]);
  const [deliveries,setDeliveries]=useState<Record<number,ReliabilityDelivery[]>>({});
  const [lineages,setLineages]=useState<Record<number,ReliabilityLineage>>({});
  const [corrections,setCorrections]=useState<Record<number,ReliabilityCorrection[]>>({});
  const [notices,setNotices]=useState<Record<number,ReliabilityNotice[]>>({});
  const [detail,setDetail]=useState<StudyDetail|null>(null);
  const [selectedStudyId,setSelectedStudyId]=useState('');
  const [sampleId,setSampleId]=useState('');
  const [aliquotId,setAliquotId]=useState('');
  const [allocations,setAllocations]=useState<SampleAllocations|null>(null);
  const [productId,setProductId]=useState('');
  const [spec,setSpec]=useState<SpecOption|null>(null);
  const [equipmentId,setEquipmentId]=useState('');
  const [methodId,setMethodId]=useState('');
  const [studyNumber,setStudyNumber]=useState('');
  const [testStandard,setTestStandard]=useState('IEC 60749');
  const [testType,setTestType]=useState('temperature_cycle');
  const [quantity,setQuantity]=useState('3');
  const [duration,setDuration]=useState('1000');
  const [schedule,setSchedule]=useState('[0, 168, 500, 1000]');
  const [stress,setStress]=useState('{"low_temperature_c":-40,"high_temperature_c":125,"cycles":500}');
  const [file,setFile]=useState<File|null>(null);
  const [mapping,setMapping]=useState('{"unit_identifier":"unit_identifier","observation_time_hours":"observation_time_hours","result":"result","measurements":"measurements","notes":"notes","observed_at":"observed_at"}');
  const [preview,setPreview]=useState<Preview|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');

  async function loadStudies(){
    const page=await api<Page<Study>>('/api/laboratory/reliability/studies/paged?limit=100&offset=0',token);
    setStudies(page.items);setStudyTotal(page.total);setStudyHasMore(page.has_more);
  }
  async function loadMoreStudies(){if(loadingMoreStudies||!studyHasMore)return;setLoadingMoreStudies(true);setError('');try{const page=await api<Page<Study>>('/api/laboratory/reliability/studies/paged?limit=100&offset='+studies.length,token);setStudies(current=>[...current,...page.items]);setStudyTotal(page.total);setStudyHasMore(page.has_more)}catch(e){setError(e instanceof Error?e.message:'可靠性试验任务加载失败')}finally{setLoadingMoreStudies(false)}}
  async function loadReports(id:string){if(!id||!canReadReports){setReports([]);setDeliveries({});setLineages({});setCorrections({});setNotices({});return;}const rows=await api<ReliabilityReport[]>('/api/laboratory/reliability/reports?study_id='+id,token);setReports(rows);const pairs=await Promise.all(rows.map(async report=>[report.id,await api<ReliabilityDelivery[]>('/api/laboratory/reliability/reports/'+report.id+'/deliveries',token)] as const));setDeliveries(Object.fromEntries(pairs));const lineagePairs=await Promise.all(rows.map(async report=>[report.id,await api<ReliabilityLineage>('/api/laboratory/reliability/reports/'+report.id+'/lineage-integrity',token)] as const));setLineages(Object.fromEntries(lineagePairs));const correctionPairs=await Promise.all(rows.map(async report=>[report.id,await api<ReliabilityCorrection[]>('/api/laboratory/reliability/reports/'+report.id+'/corrections',token)] as const));setCorrections(Object.fromEntries(correctionPairs));const noticePairs=await Promise.all(rows.map(async report=>[report.id,await api<ReliabilityNotice[]>('/api/laboratory/reliability/reports/'+report.id+'/notices',token)] as const));setNotices(Object.fromEntries(noticePairs));}
  async function loadDetail(id:string){
    if(!id){setDetail(null);return;}
    setDetail(await api<StudyDetail>('/api/laboratory/reliability/studies/'+id,token));
  }
  useEffect(()=>{
    Promise.all([
      api<SampleOption[]>('/api/samples',token),
      api<ProductOption[]>('/api/ic/products',token),
      api<EquipmentOption[]>('/api/equipment',token),
      api<MethodOption[]>('/api/documents',token),
      api<Page<Study>>('/api/laboratory/reliability/studies/paged?limit=100&offset=0',token),
    ]).then(([s,p,e,m,r])=>{
      setSamples(s);setProducts(p.filter(x=>x.device_family.toLowerCase().includes('opto')));
      setEquipment(e);setMethods(m.filter(x=>x.status==='active'));setStudies(r.items);setStudyTotal(r.total);setStudyHasMore(r.has_more);
    }).catch(e=>setError(e instanceof Error?e.message:'加载可靠性试验资源失败'));
  },[token]);
  useEffect(()=>{
    if(!sampleId){setAllocations(null);setAliquotId('');return;}
    setAllocations(null);setAliquotId('');
    api<SampleAllocations>('/api/laboratory/reliability/samples/'+sampleId+'/allocations',token)
      .then(data=>{
        setAllocations(data);
        const first=data.aliquots.find(x=>x.available_quantity>0);
        const available=data.unaliquoted_available_quantity>0?data.unaliquoted_available_quantity:(first?.available_quantity??0);
        if(data.unaliquoted_available_quantity<=0&&first)setAliquotId(String(first.id));
        setQuantity(String(Math.max(1,Math.min(3,available||1))));
      })
      .catch(e=>{setAllocations(null);setError(e instanceof Error?e.message:'读取样品分样占用情况失败');});
  },[token,sampleId]);
  useEffect(()=>{
    if(!productId){setSpec(null);return;}
    api<SpecOption>('/api/ic/optocouplers/'+productId+'/specification',token)
      .then(setSpec).catch(e=>{setSpec(null);setError(e instanceof Error?e.message:'读取产品批准规格失败');});
  },[token,productId]);
  useEffect(()=>{void loadDetail(selectedStudyId).catch(e=>setError(e instanceof Error?e.message:'加载可靠性试验详情失败'));void loadReports(selectedStudyId).catch(e=>setError(e instanceof Error?e.message:'加载可靠性报告失败'));},[token,selectedStudyId,canReadReports]);
  async function createStudy(event:React.FormEvent){
    event.preventDefault();setBusy(true);setError('');
    try{
      const planned=JSON.parse(schedule);
      const conditions=JSON.parse(stress);
      if(!Array.isArray(planned)||!planned.length)throw new Error('观察时间点必须是 JSON 数组');
      if(!spec||spec.status!=='approved')throw new Error('必须先选择已批准的产品规格');
      const item=await api<Study>('/api/laboratory/reliability/studies',token,{method:'POST',body:JSON.stringify({
        study_number:studyNumber,sample_id:Number(sampleId),aliquot_id:aliquotId?Number(aliquotId):null,product_id:Number(productId),sample_quantity:Number(quantity),
        test_standard:testStandard,test_type:testType,stress_conditions:conditions,planned_duration_hours:Number(duration),
        planned_observation_hours:planned,specification_revision:spec.specification_revision,
        equipment_id:Number(equipmentId),method_document_id:Number(methodId),
        method_version:methods.find(x=>String(x.id)===methodId)?.current_version,
      })});
      await loadStudies();
      setSelectedStudyId(String(item.id));setStudyNumber('');
    }catch(e){setError(e instanceof Error?e.message:'创建可靠性试验失败');}
    finally{setBusy(false);}
  }
  async function action(path:string, body?:Record<string,unknown>){
    setBusy(true);setError('');
    try{
      await api('/api/laboratory/reliability/'+path,token,{method:'POST',...(body?{body:JSON.stringify(body)}:{})});
      await loadStudies();
      if(selectedStudyId){await loadDetail(selectedStudyId);await loadReports(selectedStudyId);}
    }catch(e){setError(e instanceof Error?e.message:'操作失败');}
    finally{setBusy(false);}
  }

  async function downloadReportPdf(id:number,filename:string){
    setBusy(true);setError('');
    try{
      const response=await fetch((import.meta.env.VITE_API_BASE??'')+'/api/laboratory/reliability/reports/'+id+'/pdf',{headers:{Authorization:'Bearer '+token}});
      if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(body.detail??'报告 PDF 下载失败');}
      const blob=await response.blob();const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download=filename;link.click();URL.revokeObjectURL(url);
    }catch(e){setError(e instanceof Error?e.message:'报告 PDF 下载失败');}
    finally{setBusy(false);}
  }
  async function downloadDeliveryPdf(reportId:number,deliveryId:number,filename:string){
    setBusy(true);setError('');
    try{
      const response=await fetch((import.meta.env.VITE_API_BASE??'')+'/api/laboratory/reliability/reports/'+reportId+'/deliveries/'+deliveryId+'/pdf',{headers:{Authorization:'Bearer '+token}});
      if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(body.detail??'交付原始 PDF 下载失败');}
      const blob=await response.blob();const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download=filename;link.click();URL.revokeObjectURL(url);
    }catch(e){setError(e instanceof Error?e.message:'交付原始 PDF 下载失败');}
    finally{setBusy(false);}
  }
  async function previewImport(event:React.FormEvent){
    event.preventDefault();
    if(!file||!selectedStudyId)return;
    setBusy(true);setError('');setPreview(null);
    try{
      const form=new FormData();form.append('file',file);form.append('column_mapping',mapping||'{}');
      const response=await fetch((import.meta.env.VITE_API_BASE??'')+'/api/laboratory/reliability/studies/'+selectedStudyId+'/imports/preview',{
        method:'POST',headers:{Authorization:'Bearer '+token},body:form,
      });
      const body=await response.json().catch(()=>({}));
      if(!response.ok)throw new Error(body.detail??'可靠性文件预览失败');
      setPreview(body as Preview);
    }catch(e){setError(e instanceof Error?e.message:'可靠性文件预览失败');}
    finally{setBusy(false);}
  }
  async function commitImport(){
    if(!preview)return;
    setBusy(true);setError('');
    try{
      await api('/api/laboratory/reliability/imports/'+preview.id+'/commit',token,{method:'POST'});
      setPreview(null);setFile(null);await loadDetail(selectedStudyId);
    }catch(e){setError(e instanceof Error?e.message:'确认导入失败');}
    finally{setBusy(false);}
  }
  async function downloadSource(id:number,filename:string){
    setBusy(true);setError('');
    try{
      const response=await fetch((import.meta.env.VITE_API_BASE??'')+'/api/laboratory/reliability/imports/'+id+'/source',{headers:{Authorization:'Bearer '+token}});
      if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(body.detail??'下载原始文件失败');}
      const blob=await response.blob();const url=URL.createObjectURL(blob);const link=document.createElement('a');
      link.href=url;link.download=filename;document.body.appendChild(link);link.click();link.remove();URL.revokeObjectURL(url);
    }catch(e){setError(e instanceof Error?e.message:'下载原始文件失败');}
    finally{setBusy(false);}
  }
  const selected=studies.find(x=>String(x.id)===selectedStudyId);
  const availableForSelectedAllocation=aliquotId?allocations?.aliquots.find(x=>String(x.id)===aliquotId)?.available_quantity??0:allocations?.unaliquoted_available_quantity??0;
  return <div className="dashboard-grid">
    {error&&<div className="error-banner wide" role="alert">{error}<button onClick={()=>setError('')}>关闭</button></div>}
    <article className="panel wide">
      <div className="panel-head"><div><h2>客户样品可靠性试验计划</h2><p>独立实验室任务，不使用生产批次作为客户样品；先建立受控方案，再启动试验</p></div></div>
      <form className="form-grid" onSubmit={createStudy}>
        <label>试验编号<input required minLength={3} value={studyNumber} onChange={e=>setStudyNumber(e.target.value)} placeholder="REL-2026-001"/></label>
        <label>客户送检样品<select required value={sampleId} onChange={e=>{setSampleId(e.target.value);setAliquotId('');const item=samples.find(x=>String(x.id)===e.target.value);setQuantity(String(item?.quantity??1));const match=products.find(x=>x.product_code.toLowerCase()===item?.model.toLowerCase()||x.product_name.toLowerCase()===item?.model.toLowerCase());setProductId(match?String(match.id):'');}}><option value="">选择已验收样品</option>{samples.filter(x=>x.receipt_status==='accepted'&&['accepted_for_testing','in_testing'].includes(x.status)).map(x=><option key={x.id} value={x.id}>#{x.id} · {x.sample_code} · {x.model} · {x.quantity}颗</option>)}</select></label>
        <label>光耦产品目录<select required value={productId} onChange={e=>setProductId(e.target.value)}><option value="">选择产品型号</option>{products.map(x=><option key={x.id} value={x.id}>{x.product_code} · {x.product_name}</option>)}</select></label>
        <label>可靠性试验实物分样<select value={aliquotId} onChange={e=>{setAliquotId(e.target.value);const available=e.target.value?allocations?.aliquots.find(x=>String(x.id)===e.target.value)?.available_quantity:allocations?.unaliquoted_available_quantity;setQuantity(String(Math.max(1,Math.min(Number(quantity)||1,available??1))));}} disabled={!allocations}><option value="">母样品未分样部分（可用 {allocations?.unaliquoted_available_quantity??'—'} pcs）</option>{(allocations?.aliquots??[]).map(x=><option key={x.id} value={x.id} disabled={x.available_quantity<=0}>{x.aliquot_code} · {x.purpose} · 可用 {x.available_quantity}/{x.quantity} pcs · {x.storage_location}</option>)}</select><small className="muted">仅可分配未被其他可靠性试验或留样计划占用的实物数量</small></label>
        <label>试验样品数量<input type="number" min="1" max={aliquotId?allocations?.aliquots.find(x=>String(x.id)===aliquotId)?.available_quantity??1:allocations?.unaliquoted_available_quantity??1} value={quantity} onChange={e=>setQuantity(e.target.value)} required/></label>
        <label>试验标准<input required value={testStandard} onChange={e=>setTestStandard(e.target.value)}/></label>
        <label>可靠性项目<select value={testType} onChange={e=>setTestType(e.target.value)}>{[['high_temperature_storage','高温贮存'],['high_temperature_operating','高温工作'],['temperature_cycle','温度循环'],['thermal_shock','热冲击'],['damp_heat','湿热'],['humidity_bias','湿热偏压'],['life_test','寿命试验'],['other','其他']].map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></label>
        <label>计划总时长（小时）<input type="number" min="0.1" step="0.1" required value={duration} onChange={e=>setDuration(e.target.value)}/></label>
        <label>观察时间点 JSON<input required value={schedule} onChange={e=>setSchedule(e.target.value)}/><small className="muted">例如 [0,168,500,1000]</small></label>
        <label className="wide">应力条件 JSON<textarea rows={2} required value={stress} onChange={e=>setStress(e.target.value)}/></label>
        <label>试验设备<select required value={equipmentId} onChange={e=>setEquipmentId(e.target.value)}><option value="">选择设备</option>{equipment.map(x=><option key={x.id} value={x.id}>{x.equipment_code} · {x.name} · {x.status}</option>)}</select></label>
        <label>受控试验方法<select required value={methodId} onChange={e=>setMethodId(e.target.value)}><option value="">选择有效方法</option>{methods.map(x=><option key={x.id} value={x.id}>{x.document_code} · {x.title} · v{x.current_version}</option>)}</select></label>
        <p className="muted wide">规格版本：{spec?.specification_revision??'请选择产品读取已批准规格'}（{spec?.status??'未加载'}）</p>
        {allocations&&availableForSelectedAllocation<=0&&<p className="muted wide">当前没有可分配样品：请检查分样数量、留样计划及既有可靠性试验占用。</p>}
        <button className="primary" type="submit" disabled={!canManage||busy||!sampleId||!productId||!equipmentId||!methodId||!allocations||availableForSelectedAllocation<=0||Number(quantity)>availableForSelectedAllocation||spec?.status!=='approved'}>创建可靠性试验计划</button>
      </form>
      {!canManage&&<p className="muted">当前账号没有可靠性试验计划管理权限。</p>}
    </article>
    <article className="panel wide">
      <div className="panel-head"><div><h2>可靠性试验任务</h2><p>查看计划、进度、异常和数据导入记录</p></div><button className="secondary" onClick={()=>void loadStudies().catch(e=>setError(e.message))}>刷新任务</button></div>
      <div className="table-wrap"><table><thead><tr><th>编号</th><th>样品 ID</th><th>试验类型</th><th>标准</th><th>数量</th><th>观察点</th><th>状态</th><th>操作</th></tr></thead><tbody>{studies.map(x=><tr key={x.id}><td>{x.study_number}</td><td>{x.sample_id}{x.aliquot_id ? ` / 分样 #${x.aliquot_id}` : ' / 母样未分样'}</td><td>{x.test_type}</td><td>{x.test_standard}</td><td>{x.sample_quantity}</td><td>{x.planned_observation_hours.join(', ')}</td><td>{x.status}</td><td><button className="secondary" onClick={()=>setSelectedStudyId(String(x.id))}>详情</button></td></tr>)}</tbody></table></div><p>已加载 {studies.length} / {studyTotal} 条可靠性试验任务。</p>{studyHasMore&&<button type="button" className="secondary" disabled={loadingMoreStudies} onClick={()=>void loadMoreStudies()}>{loadingMoreStudies?'加载中…':'加载更多任务'}</button>}
      {selected&&<div className="stack">
        <h3>试验详情：{selected.study_number}</h3>
        <p className="muted">客户样品 #{selected.sample_id} · 规格 {selected.specification_revision} · 设备 #{selected.equipment_id} · 方法 #{selected.method_document_id} v{selected.method_version}</p>
        {selected.status==='planned'&&canExecute&&<button className="primary" disabled={busy} onClick={()=>void action('studies/'+selected.id+'/start')}>启动试验</button>}
        {selected.status==='in_progress'&&canExecute&&<div className="form-actions"><button className="secondary" disabled={busy} onClick={()=>{const reason=window.prompt('填写中断原因（至少 10 个字符），例如设备故障、停电、环境条件异常或样品异常');if(reason?.trim())void action('studies/'+selected.id+'/pause',{reason:reason.trim()});}}>登记中断并暂停</button><button className="primary" disabled={busy} onClick={()=>void action('studies/'+selected.id+'/complete')}>完成试验（检查全部观察点）</button></div>}
        {selected.status==='paused'&&canExecute&&<button className="primary" disabled={busy} onClick={()=>{const reason=window.prompt('填写恢复依据（至少 10 个字符），说明异常已排除及设备/环境恢复情况');if(reason?.trim())void action('studies/'+selected.id+'/resume',{reason:reason.trim()});}}>核验后恢复试验</button>}
 
       {selected.status==='completed'&&canCreateReport&&reports.length===0&&<button className="primary" disabled={busy} onClick={()=>void action('studies/'+selected.id+'/reports')}>生成不可覆盖的报告快照</button>}
       {reports.length>0&&<section className="stack"><h4>可靠性报告审核与批准</h4>{reports.map(report=><div key={report.id} className="panel"><p><strong>{report.report_code} v{report.version}</strong> · {report.status} · SHA-256 {report.snapshot_sha256}</p>{report.revision_reason&&<p>审核意见：{report.revision_reason}</p>}{lineages[report.id]&&<div className="muted"><p>版本链与快照完整性：{lineages[report.id].integrity_status==='consistent'?'核验一致':'需要检查'} · 链中版本数 {lineages[report.id].reports.length}</p>{lineages[report.id].warnings.length>0&&<ul>{lineages[report.id].warnings.map((warning,index)=><li key={warning.code+'-'+warning.report_id+'-'+index}>{warning.code} · 报告 #{warning.report_id}{warning.related_report_id?' · 关联报告 #'+warning.related_report_id:''}{warning.related_report_ids?' · 关联报告 '+warning.related_report_ids.map(id=>'#'+id).join(', '):''}</li>)}</ul>}</div>}
         {report.status==='draft'&&canCreateReport&&<button className="secondary" disabled={busy} onClick={()=>void action('reports/'+report.id+'/submit-technical-review')}>提交技术审核</button>}
         {report.status==='technical_review'&&canReviewReport&&<div className="form-actions"><button className="secondary" disabled={busy} onClick={()=>{const notes=window.prompt('填写技术审核意见（至少 3 个字符）');if(notes?.trim())void action('reports/'+report.id+'/technical-review',{decision:'accepted',notes:notes.trim()});}}>审核通过</button><button className="secondary" disabled={busy} onClick={()=>{const notes=window.prompt('填写退回修改意见（至少 3 个字符）');if(notes?.trim())void action('reports/'+report.id+'/technical-review',{decision:'rejected',notes:notes.trim()});}}>退回修改</button></div>}
         {report.status==='technically_reviewed'&&canApproveReport&&<button className="primary" disabled={busy} onClick={()=>void action('reports/'+report.id+'/approve')}>独立批准报告</button>}
         {['approved','superseded'].includes(report.status)&&canReadReports&&<button className="secondary" disabled={busy} onClick={()=>void downloadReportPdf(report.id,report.report_code+'-v'+report.version+'.pdf')}>{report.status==='superseded'?'下载历史版本 PDF（已被替代）':'下载正式 PDF'}</button>}
          {report.status==='approved'&&canCreateReport&&<button className="secondary" disabled={busy||!detail?.observations.length} onClick={async()=>{const obsId=window.prompt('输入需要更正的观察记录 ID（可在下方观察记录表查看）');if(!obsId||!/^\d+$/.test(obsId))return;const observation=detail?.observations.find(item=>item.id===Number(obsId));if(!observation){setError('该观察记录不属于当前试验');return;}const field=window.prompt('更正字段：result、notes 或 measurements.字段名','measurements.CTR');if(!field?.trim())return;const current=field==='result'?observation.result:field==='notes'?observation.notes:field.startsWith('measurements.')?observation.measurements[field.slice(13)]:undefined;if(current===undefined&&field!=='notes'){setError('无法读取原值，请确认字段名');return;}const valueText=window.prompt('输入拟更正值（JSON 格式），当前原值：'+JSON.stringify(current),JSON.stringify(current));if(valueText===null)return;let proposed:unknown;try{proposed=JSON.parse(valueText);}catch{setError('拟更正值必须是有效 JSON');return;}const reason=window.prompt('填写更正原因（至少 10 个字符）');if(!reason?.trim()||reason.trim().length<10){setError('更正原因至少填写 10 个字符');return;}const evidence=window.prompt('填写原始文件、复核记录或其他可追溯证据引用');if(!evidence?.trim())return;setBusy(true);setError('');try{await api('/api/laboratory/reliability/reports/'+report.id+'/corrections',token,{method:'POST',body:JSON.stringify({observation_id:Number(obsId),field_name:field.trim(),proposed_value:proposed,reason:reason.trim(),evidence_reference:evidence.trim()})});await loadReports(selectedStudyId);}catch(e){setError(e instanceof Error?e.message:'申请数据更正失败');}finally{setBusy(false);}}}>申请观察数据更正</button>}
          {(corrections[report.id]??[]).length>0&&<div className="wide"><strong>受控数据更正记录</strong><ul>{(corrections[report.id]??[]).map(item=><li key={item.id}>申请 #{item.id} · 观察 #{item.observation_id} · {item.field_name}：{JSON.stringify(item.original_value)} → {JSON.stringify(item.proposed_value)} · {item.status} · 原因：{item.reason} · 证据：{item.evidence_reference} · 影响评估：{({awaiting_approval:'待批准',pending_assessment:'待评估',not_required:'无需技术影响评估',assessed_no_additional_nc:'已评估：无需新增不符合项',assessed_existing_nc:'已评估：由现有不符合项覆盖',follow_up_required:'已评估：需后续跟进',nc_created:'已创建关联不符合项'} as Record<string,string>)[item.impact_assessment_status]??item.impact_assessment_status}{item.nonconformity_id?' · 不符合项 #'+item.nonconformity_id:''}{item.impact_assessment_evidence_reference?' · 评估证据：'+item.impact_assessment_evidence_reference:''}{item.status==='pending_review'&&canReviewReport&&<button className="secondary" disabled={busy} onClick={()=>{const notes=window.prompt('填写数据更正技术审核意见');if(notes?.trim())void action('corrections/'+item.id+'/review',{decision:'accepted',notes:notes.trim()});}}>审核通过</button>}{item.status==='pending_review'&&canReviewReport&&<button className="secondary" disabled={busy} onClick={()=>{const notes=window.prompt('填写数据更正退回/拒绝原因');if(notes?.trim())void action('corrections/'+item.id+'/review',{decision:'rejected',notes:notes.trim()});}}>拒绝更正</button>}{item.status==='reviewed'&&canApproveReport&&<button className="primary" disabled={busy} onClick={()=>{const notes=window.prompt('填写独立批准意见');if(notes?.trim())void action('corrections/'+item.id+'/approve',{decision:'accepted',notes:notes.trim()});}}>独立批准更正</button>}{item.status==='approved'&&item.impact_assessment_status==='pending_assessment'&&canManageNonconformities&&<button className="secondary" disabled={busy} onClick={()=>{const decision=window.prompt('影响评估结论只能填写：no_additional_nc / existing_nc_sufficient / follow_up_required / new_nc_required',item.nonconformity_id?'existing_nc_sufficient':'no_additional_nc');if(!decision||!['no_additional_nc','existing_nc_sufficient','follow_up_required','new_nc_required'].includes(decision.trim())){if(decision!==null)setError('影响评估结论无效');return;}const notes=window.prompt('填写技术影响、现有不符合项覆盖情况或后续跟进措施（至少 10 个字符）');if(!notes?.trim()||notes.trim().length<10){setError('影响评估说明至少填写 10 个字符');return;}const evidence=window.prompt('填写规格复核、调查记录或其他可追溯证据编号');if(!evidence?.trim())return;void action('corrections/'+item.id+'/impact-assessment',{decision:decision.trim(),notes:notes.trim(),evidence_reference:evidence.trim()});}}>记录影响评估</button>}</li>)}</ul></div>}
          {report.status==='approved'&&report.version===Math.max(...reports.map(item=>item.version))&&canCreateReport&&<button className="secondary" disabled={busy} onClick={()=>{const reason=window.prompt('填写本次报告修订原因（至少 10 个字符）；本操作会创建新版本，不会修改旧报告');if(reason?.trim()&&reason.trim().length>=10)void action('reports/'+report.id+'/revisions',{reason:reason.trim()});else if(reason!==null)setError('报告修订原因至少填写 10 个字符');}}>发起受控修订</button>}
          {report.supersedes_report_id&&<p>本版本替代报告记录 #{report.supersedes_report_id}；旧版仍保留完整历史。</p>}
{report.status==='approved'&&canDeliverReport&&<button className="primary" disabled={busy} onClick={async()=>{const recipient=window.prompt('客户接收人/部门');if(!recipient?.trim())return;const channel=window.prompt('交付方式：email / portal / physical','portal');if(!channel?.trim())return;const normalized=channel.trim().toLowerCase();if(!['email','portal','physical'].includes(normalized)){setError('交付方式只能是 email、portal 或 physical');return;}const email=normalized==='email'?window.prompt('客户接收邮箱'):null;if(normalized==='email'&&!email?.trim())return;const evidence=window.prompt('交付凭证编号或可追溯位置（必填）');if(!evidence?.trim())return;const notes=window.prompt('交付备注（可选）')??'';setBusy(true);setError('');try{await api<ReliabilityDelivery>('/api/laboratory/reliability/reports/'+report.id+'/deliveries',token,{method:'POST',body:JSON.stringify({recipient_name:recipient.trim(),channel:normalized,recipient_email:email?.trim()||null,evidence_reference:evidence.trim(),notes:notes.trim()||null})});await loadReports(selectedStudyId);}catch(e){setError(e instanceof Error?e.message:'登记可靠性报告交付失败');}finally{setBusy(false);}}}>登记客户交付</button>}
{(notices[report.id]??[]).length>0&&<div className="wide"><strong>被替代报告客户通知与确认</strong><ul>{(notices[report.id]??[]).map(item=><li key={item.id}>通知 #{item.id} · 原报告 #{item.original_report_id} → 新报告 #{item.replacement_report_id} · {item.recipient_name}{item.recipient_email?'（'+item.recipient_email+'）':''} · 状态：{({pending_notification:'待通知客户',notified:'已登记通知，待客户确认',acknowledged:'客户已确认'} as Record<string,string>)[item.status]??item.status} · {item.notification_evidence_reference?'通知凭证：'+item.notification_evidence_reference:''} · {item.acknowledgement_reference?'客户确认：'+item.acknowledgement_reference:''}{item.status==='pending_notification'&&canDeliverReport&&<button className="secondary" disabled={busy} onClick={()=>{const evidence=window.prompt('填写向客户发送旧报告替代/停止使用通知的凭证编号');if(!evidence?.trim())return;const notes=window.prompt('通知备注（可选）')??'';void action('notices/'+item.id+'/notify',{evidence_reference:evidence.trim(),notes:notes.trim()||null});}}>登记已通知客户</button>}{(item.status==='notified'||item.status==='acknowledged')&&!item.replacement_delivery_id&&canDeliverReport&&<button className="primary" disabled={busy} onClick={()=>{const evidence=window.prompt('填写新版报告重新交付凭证编号');if(!evidence?.trim())return;void action('notices/'+item.id+'/replacement-delivery',{recipient_name:item.recipient_name,channel:item.channel,recipient_email:item.recipient_email,evidence_reference:evidence.trim(),notes:'依据报告替代通知重新交付新版报告'});}}>登记新版报告重新交付</button>}{item.replacement_delivery_id&&<span> · 新版交付记录 #{item.replacement_delivery_id}</span>}{item.status==='notified'&&canDeliverReport&&<button className="secondary" disabled={busy} onClick={()=>{const evidence=window.prompt('填写客户确认收到通知的邮件/门户回执/签收凭证');if(!evidence?.trim())return;const notes=window.prompt('客户确认备注（可选）')??'';void action('notices/'+item.id+'/acknowledge',{acknowledgement_reference:evidence.trim(),notes:notes.trim()||null});}}>登记客户确认</button>}</li>)}</ul><small className="muted">“已登记通知”仅表示已录入发送凭证，不代表系统自动发送邮件；“客户已确认”须有客户回执证据。</small></div>}
          {(deliveries[report.id]??[]).length>0&&<div className="wide"><strong>客户交付留痕</strong><ul>{(deliveries[report.id]??[]).map(item=><li key={item.id}>{new Date(item.delivered_at).toLocaleString()} · {({email:'邮件',portal:'客户门户',physical:'纸质/现场'} as Record<string,string>)[item.channel]??item.channel} · {item.recipient_name}{item.recipient_email?'（'+item.recipient_email+'）':''} · 凭证：{item.evidence_reference} · 登记人 #{item.delivered_by} <button className="secondary" disabled={busy} onClick={()=>void downloadDeliveryPdf(report.id,item.id,report.report_code+'-v'+report.version+'-delivery-'+item.id+'.pdf')}>下载该次交付原始 PDF</button></li>)}</ul><small className="muted">新登记的交付会保存当时实际发出的 PDF 原件及 SHA-256；较早的历史交付若未留存原件，下载时会明确提示档案缺失。</small></div>}
       </div>)}</section>}
       {detail&&<><h4>试验生命周期与中断记录</h4><div className="table-wrap"><table><thead><tr><th>时间</th><th>事件</th><th>操作人 ID</th><th>原因 / 恢复依据</th></tr></thead><tbody>{detail.events.map(event=><tr key={event.id}><td>{new Date(event.created_at).toLocaleString()}</td><td>{({started:'启动',paused:'中断并暂停',resumed:'核验后恢复'} as Record<string,string>)[event.event_type]??event.event_type}</td><td>{event.actor_user_id}</td><td>{event.reason??'—'}</td></tr>)}</tbody></table></div><h4>观察记录与时间节点</h4><div className="table-wrap"><table><thead><tr><th>单颗编号</th><th>时间点(h)</th><th>判定</th><th>测量数据</th><th>导入批次</th><th>源文件行</th><th>记录时间</th></tr></thead><tbody>{detail.observations.map(x=><tr key={x.id}><td>{x.unit_identifier}</td><td>{x.observation_time_hours}</td><td>{x.result.toUpperCase()}</td><td><code>{JSON.stringify(x.measurements)}</code></td><td>{x.import_batch_id??'人工记录'}</td><td>{x.source_file_row??'—'}</td><td>{new Date(x.observed_at).toLocaleString()}</td></tr>)}</tbody></table></div>
        <h4>测试系统文件导入（CSV / XLSX / XLS）</h4>
        {selected.status==='in_progress'&&canExecute&&<form className="form-grid" onSubmit={previewImport}>
          <label className="wide">选择可靠性测试系统导出文件<input type="file" accept=".csv,.xlsx,.xls" required onChange={e=>{setFile(e.target.files?.[0]??null);setPreview(null);}}/><small className="muted">原始文件会保留并计算 SHA-256；预览校验通过后才能提交。</small></label>
          <label className="wide">列标题映射 JSON<textarea rows={2} value={mapping} onChange={e=>setMapping(e.target.value)}/><small className="muted">必需字段：unit_identifier、observation_time_hours、result；可选字段：measurements（JSON）、notes、observed_at（带时区 ISO 8601）。</small></label>
          <button className="primary" type="submit" disabled={busy||!file}>预览并校验文件</button>
        </form>}
        {preview&&<div className="stack"><p>文件：{preview.original_filename} · {preview.valid_count}/{preview.row_count} 行有效 · SHA-256：{preview.sha256}</p><div className="table-wrap"><table><thead><tr><th>源行</th><th>单颗</th><th>时间点(h)</th><th>判定</th><th>测量数据</th><th>校验</th></tr></thead><tbody>{preview.rows.map((x,i)=><tr key={i}><td>{x.source_row}</td><td>{x.unit_identifier}</td><td>{x.observation_time_hours??'—'}</td><td>{x.result??'—'}</td><td><code>{JSON.stringify(x.measurements)}</code></td><td>{x.errors.join('；')||'通过'}</td></tr>)}</tbody></table></div><button className="primary" disabled={busy||preview.invalid_count>0||preview.valid_count!==preview.row_count} onClick={()=>void commitImport()}>确认导入 {preview.valid_count} 条观察记录</button></div>}
        <h4>原始导入批次</h4><ul>{detail.import_batches.map(x=><li key={x.id}>#{x.id} · {x.original_filename} · {x.valid_count}/{x.row_count} · {x.status} · SHA-256 {x.sha256} <button className="secondary" type="button" disabled={busy} onClick={()=>void downloadSource(x.id,x.original_filename)}>下载原始文件</button></li>)}</ul>
        </>}
      </div>}
    </article>
  </div>;
}
