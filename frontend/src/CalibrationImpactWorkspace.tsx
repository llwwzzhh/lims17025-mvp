import { useEffect, useState } from 'react';
import { api, type Equipment, label } from './api';

type Calibration = { id:number; certificate_number:string; calibrated_at:string; valid_until:string; result:string; certificate_reference:string|null };
type Assessment = { id:number; equipment_id:number; calibration_id:number; candidate_test_record_ids:number[]; candidate_reliability_study_ids:number[]; affected_report_ids:number[]; affected_reliability_report_ids:number[]; assessment_rationale:string; evidence_reference:string; status:string; disposition:string|null; review_notes:string|null; created_at:string };
type ReportAction = { id:number; assessment_id:number; report_id:number; report_code:string; report_version:number; report_status:string; action_type:string; status:string; rationale:string; evidence_reference:string|null; replacement_report_id:number|null };
type RetestWork = { id:number; report_action_id:number; report_id:number; original_test_record_id:number; assigned_to:number; reason:string; status:string; retest_test_record_id:number|null; import_batch_id:number|null; review_notes:string|null };
type Restriction = { id:number; report_action_id:number; report_id:number; restriction_scope:string; reason:string; effective_at:string; expires_at:string|null; status:string; created_by:number; approved_by:number|null; approval_notes:string|null; release_reason:string|null };
type RestrictionNotice = { id:number; restriction_id:number; original_delivery_id:number; channel:string; recipient_name:string; recipient_email:string|null; sent_at:string; evidence_reference:string; notes:string|null; acknowledged_at:string|null; acknowledged_by_name:string|null; acknowledgement_reference:string|null };
type OriginalDelivery = { id:number; channel:string; recipient_name:string; recipient_email:string|null; delivered_at:string; evidence_reference:string };
type Props = { token:string; equipment:Equipment[]; canManage:boolean; canApprove:boolean; canExecute:boolean };
const dispositions = ['no_impact','retest_required','report_restriction','report_revision','report_withdrawal'];
const actionByDisposition: Record<string,string> = { no_impact:'no_action', retest_required:'retest', report_restriction:'restrict', report_revision:'revise', report_withdrawal:'withdraw' };

export default function CalibrationImpactWorkspace({token,equipment,canManage,canApprove,canExecute}:Props) {
  const [equipmentId,setEquipmentId]=useState('');
  const [calibrations,setCalibrations]=useState<Calibration[]>([]); const [calibrationId,setCalibrationId]=useState(''); const [calibrationHasMore,setCalibrationHasMore]=useState(false); const [calibrationLoadingMore,setCalibrationLoadingMore]=useState(false);
  const [assessments,setAssessments]=useState<Assessment[]>([]); const [assessmentHasMore,setAssessmentHasMore]=useState(false); const [assessmentLoadingMore,setAssessmentLoadingMore]=useState(false);
  const [assessmentId,setAssessmentId]=useState('');
  const [actions,setActions]=useState<ReportAction[]>([]);
  const [retests,setRetests]=useState<RetestWork[]>([]);
  const [restrictions,setRestrictions]=useState<Restriction[]>([]); const [selectedRestrictionId,setSelectedRestrictionId]=useState(''); const [restrictionNotices,setRestrictionNotices]=useState<RestrictionNotice[]>([]);
  const [restrictionTotal,setRestrictionTotal]=useState(0); const [restrictionHasMore,setRestrictionHasMore]=useState(false); const [restrictionLoadingMore,setRestrictionLoadingMore]=useState(false);
  const [busy,setBusy]=useState(false); const [error,setError]=useState('');
  const [restrictionFilter,setRestrictionFilter]=useState('pending');
  async function loadCalibrations(id=equipmentId) {
    if(!id){setCalibrations([]);setCalibrationId('');setCalibrationHasMore(false);return;}
    const page=await api<{items:Calibration[];total:number;has_more:boolean}>(`/api/equipment/${id}/calibrations/paged?limit=100&offset=0`,token);
    setCalibrations(page.items);setCalibrationHasMore(page.has_more);
    if(!page.items.some(x=>String(x.id)===calibrationId))setCalibrationId(page.items.find(x=>x.result!=='pass')?String(page.items.find(x=>x.result!=='pass')!.id):'');
  }
  async function loadMoreCalibrations(){
    if(!equipmentId||!calibrationHasMore||calibrationLoadingMore)return;
    setCalibrationLoadingMore(true);
    try{const page=await api<{items:Calibration[];total:number;has_more:boolean}>(`/api/equipment/${equipmentId}/calibrations/paged?limit=100&offset=${calibrations.length}`,token);setCalibrations(current=>[...current,...page.items]);setCalibrationHasMore(page.has_more);}
    catch(e){setError(e instanceof Error?e.message:'加载更多校准记录失败');}finally{setCalibrationLoadingMore(false);}
  }
  async function loadAssessments(id=equipmentId) {
    if(!id){setAssessments([]);setAssessmentHasMore(false);return;}
    const page=await api<{items:Assessment[];total:number;has_more:boolean}>(`/api/equipment/${id}/calibration-impact-assessments/paged?limit=100&offset=0`,token);
    setAssessments(page.items);setAssessmentHasMore(page.has_more);
    if(!page.items.some(x=>String(x.id)===assessmentId))setAssessmentId(page.items[0]?String(page.items[0].id):'');
  }
  async function loadMoreAssessments(){
    if(!equipmentId||!assessmentHasMore||assessmentLoadingMore)return;
    setAssessmentLoadingMore(true);
    try{const page=await api<{items:Assessment[];total:number;has_more:boolean}>(`/api/equipment/${equipmentId}/calibration-impact-assessments/paged?limit=100&offset=${assessments.length}`,token);setAssessments(current=>[...current,...page.items]);setAssessmentHasMore(page.has_more);}
    catch(e){setError(e instanceof Error?e.message:'加载更多影响评估失败');}finally{setAssessmentLoadingMore(false);}
  }
  async function loadDetails(id=assessmentId) {
    if(!id){setActions([]);setRetests([]);return;}
    const [a,r]=await Promise.all([
      api<{actions:ReportAction[]}>(`/api/equipment/calibration-impact-assessments/${id}/report-actions`,token),
      api<RetestWork[]>(`/api/equipment/calibration-impact-assessments/${id}/retest-work-items`,token),
    ]);
    setActions(a.actions);setRetests(r);
  }
  async function loadRestrictions(status=restrictionFilter) {
    const page=await api<{items:Restriction[];total:number;has_more:boolean}>('/api/equipment/calibration-report-restrictions/paged?status='+status+'&limit=100&offset=0',token);
    setRestrictions(page.items);setRestrictionTotal(page.total);setRestrictionHasMore(page.has_more);
    if(!page.items.some(x=>String(x.id)===selectedRestrictionId))setSelectedRestrictionId(page.items[0]?String(page.items[0].id):'');
  }
  async function loadMoreRestrictions() {
    if(!restrictionHasMore||restrictionLoadingMore)return;
    setRestrictionLoadingMore(true);setError('');
    try {
      const page=await api<{items:Restriction[];total:number;has_more:boolean}>('/api/equipment/calibration-report-restrictions/paged?status='+restrictionFilter+'&limit=100&offset='+restrictions.length,token);
      setRestrictions(current=>[...current,...page.items]);setRestrictionTotal(page.total);setRestrictionHasMore(page.has_more);
    } catch(e) { setError(e instanceof Error?e.message:'加载报告限制记录失败'); }
    finally { setRestrictionLoadingMore(false); }
  }
  async function loadRestrictionNotices(id=selectedRestrictionId) {
    if(!id){setRestrictionNotices([]);return;}
    const rows=await api<RestrictionNotice[]>('/api/equipment/calibration-report-restrictions/'+id+'/notices',token);
    setRestrictionNotices(rows);
  }
  async function run(task:()=>Promise<unknown>,message:string) {
    setBusy(true);setError('');
    try{await task();await Promise.all([loadAssessments(),loadDetails(),loadRestrictions()]);setError(message);}
    catch(e){setError(e instanceof Error?e.message:'操作失败');}
    finally{setBusy(false);}
  }
  useEffect(()=>{if(!equipmentId){setAssessments([]);setAssessmentId('');setCalibrations([]);setCalibrationId('');return;}Promise.all([loadAssessments(equipmentId),loadCalibrations(equipmentId)]).catch(e=>setError(e.message));},[equipmentId,token]);
  useEffect(()=>{loadDetails().catch(e=>setError(e.message));},[assessmentId,token]);
  useEffect(()=>{loadRestrictions().catch(e=>setError(e.message));},[restrictionFilter,token]);
  useEffect(()=>{loadRestrictionNotices().catch(e=>setError(e.message));},[selectedRestrictionId,token]);
  const selected=assessments.find(x=>String(x.id)===assessmentId);
  async function createAssessment(){
    if(!equipmentId||!calibrationId)return;
    const rationale=window.prompt('校准异常影响评估依据（至少10字）');
    const evidence=window.prompt('校准证书/原始记录证据引用');
    if(!rationale||rationale.trim().length<10||!evidence||evidence.trim().length<3)return;
    await run(()=>api(`/api/equipment/${equipmentId}/calibrations/${calibrationId}/impact-assessments`,token,{method:'POST',body:JSON.stringify({assessment_rationale:rationale.trim(),evidence_reference:evidence.trim()})}),'校准影响评估已建立，等待独立技术评审。');
  }
  async function reviewAssessment(a:Assessment){
    const disposition=window.prompt('评估结论：'+dispositions.join(' / '),'no_impact');
    if(!disposition||!dispositions.includes(disposition))return;
    const notes=window.prompt('技术评审意见（说明测量影响、风险与证据）');
    if(!notes||notes.trim().length<10)return;
    await run(()=>api(`/api/equipment/calibration-impact-assessments/${a.id}/review`,token,{method:'POST',body:JSON.stringify({disposition,review_notes:notes.trim()})}),'校准影响评估已提交独立评审。');
  }
  async function addAction(){
    if(!selected)return;
    const actionType=selected.disposition ? actionByDisposition[selected.disposition] : undefined;
    if(!actionType){setError('该评估尚无有效处置结论，请先完成独立评审。');return;}
    const candidates=selected.affected_report_ids ?? [];
    if(!candidates.length){setError('该评估没有受影响报告候选项，无需建立报告处置任务。');return;}
    const reportId=window.prompt(`受影响报告 ID（仅可选本评估候选项）：${candidates.join(', ')}`);
    const parsedReportId=Number(reportId);
    if(!reportId||!Number.isInteger(parsedReportId)||!candidates.includes(parsedReportId)){setError('报告 ID 不在本次评估的受影响报告候选清单中。');return;}
    const rationale=window.prompt('处置理由（至少10字）');
    if(!rationale||rationale.trim().length<10)return;
    await run(()=>api(`/api/equipment/calibration-impact-assessments/${selected.id}/report-actions`,token,{method:'POST',body:JSON.stringify({report_id:parsedReportId,action_type:actionType,rationale:rationale.trim()})}),'报告处置任务已建立。');
  }
  async function completeAction(a:ReportAction){
    const evidence=window.prompt('完成证据引用（至少3字）');
    if(!evidence||evidence.trim().length<3)return;
    const replacement=a.action_type==='revise'?window.prompt('已批准替代报告 ID'):null;
    if(a.action_type==='revise'&&!replacement)return;
    await run(()=>api(`/api/equipment/calibration-impact-report-actions/${a.id}/complete`,token,{method:'POST',body:JSON.stringify({evidence_reference:evidence.trim(),replacement_report_id:replacement?Number(replacement):null})}),'处置完成请求已提交；请核对客户交付及通知闭环条件。');
  }
  async function createRestriction(a:ReportAction){
    const scope=window.prompt('限制范围（明确禁止/允许的用途）');
    const reason=window.prompt('限制原因（至少10字）');
    const effective=window.prompt('生效时间（ISO格式，例如 2026-12-03T09:00:00+08:00）');
    if(!scope||scope.trim().length<10||!reason||reason.trim().length<10||!effective)return;
    await run(()=>api(`/api/equipment/calibration-impact-report-actions/${a.id}/restriction`,token,{method:'POST',body:JSON.stringify({restriction_scope:scope,reason,effective_at:effective})}),'报告限制提案已建立，等待独立批准。');
  }
  async function approveRestriction(r:Restriction){
    const notes=window.prompt('独立批准意见');
    if(!notes)return;
    await run(()=>api(`/api/equipment/calibration-report-restrictions/${r.id}/approve`,token,{method:'POST',body:JSON.stringify({approval_notes:notes})}),'报告限制已提交批准。');
  }
  async function releaseRestriction(r:Restriction){
    const reason=window.prompt('解除限制原因（至少10字）');
    const evidence=window.prompt('解除证据引用');
    if(!reason||reason.trim().length<10||!evidence)return;
    await run(()=>api(`/api/equipment/calibration-report-restrictions/${r.id}/release`,token,{method:'POST',body:JSON.stringify({release_reason:reason,release_evidence:evidence})}),'解除限制申请已提交。');
  }
  async function recordRestrictionNotice(r:Restriction){
    const deliveries=await api<OriginalDelivery[]>('/api/laboratory/optocoupler-tests/reports/'+r.report_id+'/deliveries',token);
    if(!deliveries.length){setError('该报告没有原始客户交付记录，不能登记限制通知。');return;}
    const options=deliveries.map(d=>'#'+d.id+' '+d.recipient_name+' '+(d.recipient_email||'无邮箱')+' '+d.channel).join('\\n');
    const choice=window.prompt('选择原始交付 ID（客户/邮箱/渠道）：\\n'+options);
    const delivery=deliveries.find(d=>String(d.id)===choice);
    if(!delivery){setError('必须选择该报告已有的原始交付 ID。');return;}
    const channel=window.prompt('实际通知渠道：email / portal / physical',delivery.recipient_email?'email':'portal');
    if(!channel||!['email','portal','physical'].includes(channel))return;
    if(channel==='email'&&!delivery.recipient_email){setError('原始交付没有客户邮箱，不能登记邮件通知。');return;}
    const evidence=window.prompt('实际通知送达凭据（邮件回执、门户记录或签收单编号）');
    if(!evidence||evidence.trim().length<3)return;
    await run(()=>api('/api/equipment/calibration-report-restrictions/'+r.id+'/notices',token,{method:'POST',body:JSON.stringify({original_delivery_id:delivery.id,channel,sent_at:new Date().toISOString(),evidence_reference:evidence.trim()})}),'客户限制通知已登记。');
    setSelectedRestrictionId(String(r.id));
    await loadRestrictionNotices(String(r.id));
  }
  async function acknowledgeRestrictionNotice(n:RestrictionNotice){
    const name=window.prompt('客户确认联系人姓名');
    const reference=window.prompt('客户确认凭据（邮件回复/门户确认/签字文件编号）');
    if(!name||name.trim().length<2||!reference||reference.trim().length<3)return;
    const acknowledgedAt=window.prompt('客户实际确认时间（ISO格式）',new Date().toISOString());
    if(!acknowledgedAt)return;
    await run(()=>api('/api/equipment/calibration-report-restriction-notices/'+n.id+'/acknowledge',token,{method:'POST',body:JSON.stringify({acknowledged_by_name:name.trim(),acknowledged_at:acknowledgedAt,acknowledgement_reference:reference.trim()})}),'客户确认已登记。');
    await loadRestrictionNotices(String(n.restriction_id));
  }
  async function createRetest(a:ReportAction){
    const record=window.prompt('原始失败测试记录 ID（需属于该评估）');
    const assignee=window.prompt('复测执行人用户 ID');
    const reason=window.prompt('复测要求与条件');
    if(!record||!assignee||!reason||reason.trim().length<10)return;
    await run(()=>api(`/api/equipment/calibration-impact-report-actions/${a.id}/retest-work-items`,token,{method:'POST',body:JSON.stringify({original_test_record_id:Number(record),assigned_to:Number(assignee),reason})}),'复测工作项已分配。');
  }
  async function attachRetest(w:RetestWork){
    const batch=window.prompt('复测测试系统导入批次 ID');
    if(!batch)return;
    await run(()=>api(`/api/equipment/calibration-retest-work-items/${w.id}/attach-result?import_batch_id=${Number(batch)}`,token,{method:'POST'}),'复测导入结果已关联，等待独立审核。');
  }
  async function reviewRetest(w:RetestWork){
    const notes=window.prompt('复测结果独立技术审核意见');
    if(!notes)return;
    await run(()=>api(`/api/equipment/calibration-retest-work-items/${w.id}/review`,token,{method:'POST',body:JSON.stringify({review_notes:notes})}),'复测结果已提交独立审核。');
  }
  return <div className="opto-workspace">
    <section className="panel opto-form">
      <div className="panel-head"><div><h2>设备校准影响评估</h2><p>追溯校准异常时间窗内的测试记录、客户报告与后续处置</p></div></div>
      <label>选择设备<select value={equipmentId} onChange={e=>setEquipmentId(e.target.value)}><option value="">请选择设备</option>{equipment.map(x=><option key={x.id} value={x.id}>{x.equipment_code} · {x.name}</option>)}</select></label>
      <label>异常校准记录<select value={calibrationId} onChange={e=>setCalibrationId(e.target.value)}><option value="">请选择 fail / limited 校准</option>{calibrations.filter(x=>x.result!=='pass').map(x=><option key={x.id} value={x.id}>证书 {x.certificate_number} · {label(x.result)} · {new Date(x.calibrated_at).toLocaleDateString()}</option>)}</select></label>{calibrationHasMore&&<button type="button" className="secondary" disabled={calibrationLoadingMore} onClick={()=>void loadMoreCalibrations()}>{calibrationLoadingMore?'正在加载…':'加载更多校准记录'}</button>}
      {canManage&&calibrationId&&<button className="secondary" disabled={busy} onClick={createAssessment}>＋ 建立影响评估</button>}
      <label>影响评估<select value={assessmentId} onChange={e=>setAssessmentId(e.target.value)}><option value="">请选择评估</option>{assessments.map(x=><option key={x.id} value={x.id}>评估 #{x.id} · {label(x.status)} · 校准 #{x.calibration_id}</option>)}</select></label>{assessmentHasMore&&<button type="button" className="secondary" disabled={assessmentLoadingMore} onClick={()=>void loadMoreAssessments()}>{assessmentLoadingMore?'正在加载…':'加载更多影响评估'}</button>}
      {selected&&<div className="stats-grid opto-stats"><article className="stat-card"><p>候选测试记录</p><strong>{selected.candidate_test_record_ids.length}</strong></article><article className="stat-card"><p>可靠性试验</p><strong>{selected.candidate_reliability_study_ids?.length??0}</strong></article><article className="stat-card"><p>受影响报告</p><strong>{selected.affected_report_ids.length}</strong></article><article className="stat-card"><p>可靠性报告</p><strong>{selected.affected_reliability_report_ids?.length??0}</strong></article><article className="stat-card"><p>评估状态</p><strong>{label(selected.status)}</strong></article><article className="stat-card"><p>处置结论</p><strong>{selected.disposition?label(selected.disposition):'待评审'}</strong></article></div>}
      {selected&&<p className="muted">评估依据：{selected.assessment_rationale}；证据：{selected.evidence_reference}；受影响光耦报告候选 ID：{selected.affected_report_ids.join(', ')||'无'}；受影响可靠性报告 ID：{(selected.affected_reliability_report_ids??[]).join(', ')||'无'}；纳入的可靠性试验 ID：{(selected.candidate_reliability_study_ids??[]).join(', ')||'无'}</p>}
      {selected&&canManage&&selected.status==='pending'&&<button className="primary" disabled={busy} onClick={()=>reviewAssessment(selected)}>独立评审评估</button>}
      {selected&&canManage&&selected.status==='reviewed'&&<button className="primary" disabled={busy} onClick={addAction}>＋ 建立报告处置任务</button>}
    </section>
    <section className="panel opto-form"><div className="panel-head"><div><h2>报告处置任务</h2><p>修订、撤回、限制使用、复测或无需处置</p></div></div>
      <div className="table-wrap"><table><thead><tr><th>报告</th><th>处置</th><th>状态</th><th>操作</th></tr></thead><tbody>{actions.map(a=><tr key={a.id}><td>{a.report_code} v{a.report_version} (#{a.report_id})</td><td>{label(a.action_type)}</td><td>{label(a.status)}</td><td>{a.status==='planned'&&<>{a.action_type==='restrict'&&canManage&&<button className="secondary" onClick={()=>createRestriction(a)}>拟定限制</button>}{a.action_type==='retest'&&canManage&&<button className="secondary" onClick={()=>createRetest(a)}>分配复测</button>}{canManage&&<button className="secondary" disabled={busy} onClick={()=>completeAction(a)}>完成处置</button>}</>}</td></tr>)}</tbody></table>{!actions.length&&<div className="empty-state">选择评估后显示报告处置任务</div>}</div>
    </section>
    <section className="panel opto-form"><div className="panel-head"><div><h2>复测工作项</h2><p>由指定人员导入测试系统结果，再由独立人员审核</p></div></div>
      <div className="table-wrap"><table><thead><tr><th>工作项</th><th>原始记录</th><th>执行人</th><th>状态</th><th>操作</th></tr></thead><tbody>{retests.map(w=><tr key={w.id}><td>#{w.id}</td><td>#{w.original_test_record_id}</td><td>用户 #{w.assigned_to}</td><td>{label(w.status)}</td><td>{w.status==='assigned'&&canExecute&&<button className="secondary" onClick={()=>attachRetest(w)}>关联导入批次</button>}{w.status==='result_imported'&&canApprove&&<button className="secondary" onClick={()=>reviewRetest(w)}>独立审核</button>}</td></tr>)}</tbody></table>{!retests.length&&<div className="empty-state">暂无复测工作项</div>}</div>
    </section>
    <section className="panel opto-form"><div className="panel-head"><div><h2>报告使用限制</h2><p>提案、独立批准、客户通知、客户确认与解除均保留记录</p></div><select value={restrictionFilter} onChange={e=>setRestrictionFilter(e.target.value)}><option value="pending">待批准</option><option value="active">生效中</option><option value="released">已解除</option></select></div>
      <p className="muted">已加载 {restrictions.length} / {restrictionTotal} 条</p>
      <div className="table-wrap"><table><thead><tr><th>报告 ID</th><th>限制范围</th><th>状态</th><th>原因</th><th>操作</th></tr></thead><tbody>{restrictions.map(r=><tr key={r.id}><td>#{r.report_id}</td><td>{r.restriction_scope}</td><td>{label(r.status)}</td><td>{r.reason}</td><td><button className="secondary" onClick={()=>setSelectedRestrictionId(String(r.id))}>查看通知</button>{r.status==='pending'&&canApprove&&<button className="secondary" disabled={busy} onClick={()=>approveRestriction(r)}>独立批准</button>}{r.status==='active'&&canManage&&<button className="secondary" disabled={busy} onClick={()=>recordRestrictionNotice(r)}>登记客户通知</button>}{r.status==='active'&&canApprove&&<button className="secondary" onClick={()=>releaseRestriction(r)}>解除限制</button>}</td></tr>)}</tbody></table>{!restrictions.length&&<div className="empty-state">当前筛选条件下没有限制记录</div>}</div>
      {restrictionHasMore&&<button type="button" className="secondary" disabled={restrictionLoadingMore} onClick={()=>void loadMoreRestrictions()}>{restrictionLoadingMore?'正在加载…':'加载更多限制记录'}</button>}
    </section>
    {selectedRestrictionId&&<section className="panel opto-form"><div className="panel-head"><div><h2>客户通知与确认记录</h2><p>限制记录 #{selectedRestrictionId} · 按原始交付逐份留痕</p></div></div><div className="table-wrap"><table><thead><tr><th>通知</th><th>客户</th><th>渠道</th><th>送达时间</th><th>送达凭据</th><th>客户确认</th><th>操作</th></tr></thead><tbody>{restrictionNotices.map(n=><tr key={n.id}><td>#{n.id} / 原始交付 #{n.original_delivery_id}</td><td>{n.recipient_name}<br/>{n.recipient_email||'无邮箱'}</td><td>{label(n.channel)}</td><td>{new Date(n.sent_at).toLocaleString()}</td><td>{n.evidence_reference}</td><td>{n.acknowledged_at? n.acknowledged_by_name+' · '+new Date(n.acknowledged_at).toLocaleString()+' · '+n.acknowledgement_reference:'待客户确认'}</td><td>{!n.acknowledged_at&&canApprove&&<button className="secondary" disabled={busy} onClick={()=>acknowledgeRestrictionNotice(n)}>登记客户确认</button>}</td></tr>)}</tbody></table>{!restrictionNotices.length&&<div className="empty-state">尚无客户通知记录；请先登记实际送达凭据</div>}</div></section>}
    {error&&<div className="error-banner" role="status">{error}<button onClick={()=>setError('')}>关闭</button></div>}
    {busy&&<div className="loading">正在提交并刷新工作台…</div>}
  </div>;
}
