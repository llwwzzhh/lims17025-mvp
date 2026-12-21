import { useEffect, useMemo, useRef, useState } from 'react';
import LaboratoryReliabilityWorkspace from './LaboratoryReliabilityWorkspace';
import PersonnelWorkspace from './PersonnelWorkspace';
import QualityManagementWorkspace from './QualityManagementWorkspace';
import QualityObjectivesWorkspace from './QualityObjectivesWorkspace';
import LaboratoryRiskWorkspace from './LaboratoryRiskWorkspace';
import MethodValidationWorkspace from './MethodValidationWorkspace';
import MethodChangeImpactWorkspace from './MethodChangeImpactWorkspace';
import MeasurementUncertaintyWorkspace from './MeasurementUncertaintyWorkspace';
import EnvironmentalConditionsWorkspace from './EnvironmentalConditionsWorkspace';
import DocumentReadingWorkspace from './DocumentReadingWorkspace';
import ControlledDocumentsWorkspace from './ControlledDocumentsWorkspace';
import CalibrationImpactWorkspace from './CalibrationImpactWorkspace';
import EquipmentDueWorkspace from './EquipmentDueWorkspace';
import EquipmentHistoryWorkspace from './EquipmentHistoryWorkspace';
import SampleHistoryWorkspace from './SampleHistoryWorkspace';
import UsersWorkspace from './UsersWorkspace';
import AuditLogWorkspace from './AuditLogWorkspace';
import ElectricalMeasurementWorkspace from './ElectricalMeasurementWorkspace';
import SemiconductorQualityWorkspace from './SemiconductorQualityWorkspace';
import ExternalProvidersWorkspace from './ExternalProvidersWorkspace';
import ExternalResultsWorkspace from './ExternalResultsWorkspace';
import ProficiencyTestingWorkspace from './ProficiencyTestingWorkspace';
import TaskSupervisorWorkspace from './TaskSupervisorWorkspace';
import { api, type Contract, type Customer, type Equipment, type Nonconformity, type RawData, type Report, type Sample, type Task, type Template, type User, type ExternalProvider, type SampleCustodyTransfer, type SampleCustodian, type SampleAliquot, type SamplePreparationMethod, type SampleRetentionPlan, type SampleDisposition, type LaboratoryTechnicalScope, type LaboratoryComplaint, type LaboratoryComplaintEvent, type LaboratoryOptocouplerTestRecord, type LabOptoCorrection, label } from './api';

type Section = 'overview' | 'auditLogs' | 'customers' | 'contracts' | 'samples' | 'tasks' | 'equipment' | 'reports' | 'quality' | 'impartiality' | 'confidentiality' | 'scope' | 'complaints' | 'sampleOptoTests' | 'reliability' | 'optocouplers' | 'personnel' | 'qualityManagement' | 'qualityObjectives' | 'laboratoryRisk' | 'methodValidation' | 'measurementUncertainty' | 'environmentalConditions' | 'documentReading' | 'controlledDocuments' | 'methodChangeImpact' | 'calibrationImpact' | 'electrical' | 'users' | 'externalProviders' | 'proficiencyTesting' | 'semiconductorQuality';
type LoginResponse = { access_token: string; token_type: string };
type NonconformityEventRow = { id: number; event_type: string; details: Record<string, unknown>; actor_id: number; created_at: string };
type CAPAActionRow = { id:number; nonconformity_id:number; action_type:string; description:string; owner_id:number; due_at:string; status:string; proposed_by:number };
type CAPADueExtensionRow = { id:number; action_id:number; previous_due_at:string; requested_due_at:string; reason:string; evidence_reference:string; status:string; requested_by:number; requested_at:string; reviewed_by:number|null; reviewed_at:string|null; review_notes:string|null };
type NonconformityEvidenceRow = { id: number; nonconformity_id: number; event_id: number | null; original_filename: string; media_type: string; size_bytes: number; sha256: string; evidence_type: string; description: string | null; uploaded_by: number; uploaded_at: string };
type CAPAEvidenceLinkRow = { id:number; action_id:number; evidence_id:number; link_type:string; note:string|null; linked_by:number; linked_at:string; original_filename:string; media_type:string; size_bytes:number; sha256:string; evidence_type:string };
type CAPAEscalationRow = { action_id:number; nonconformity_id:number; description:string; owner_id:number; due_at:string; days_overdue:number; status:string };
type CAPAReminderRow = { id:number; action_id:number; recipient_id:number; reminder_type:string; due_at_snapshot:string; message:string; created_at:string; read_at:string|null };


const sections: { key: Section; title: string; permission?: string }[] = [
  { key: 'overview', title: '工作台' },
  { key: 'users', title: '用户与角色管理', permission: 'users.read' },
  { key: 'auditLogs', title: '系统审计日志', permission: 'audit.read' },
  { key: 'customers', title: '客户', permission: 'contracts.read' },
  { key: 'contracts', title: '合同', permission: 'contracts.read' },
  { key: 'samples', title: '样品', permission: 'samples.read' },
  { key: 'tasks', title: '试验任务', permission: 'tasks.read' },
  { key: 'equipment', title: '设备', permission: 'equipment.read' },
  { key: 'calibrationImpact', title: '设备校准影响处置', permission: 'equipment.read' },
  { key: 'personnel', title: '人员能力与授权', permission: 'personnel.read' },
  { key: 'qualityManagement', title: '内部审核与管理评审', permission: 'laboratory.audit.read' },
  { key: 'qualityObjectives', title: '质量目标与 KPI', permission: 'laboratory.quality_objectives.read' },
  { key: 'laboratoryRisk', title: '实验室风险与机遇', permission: 'laboratory.risk.read' },
  { key: 'methodValidation', title: '检测方法确认与验证', permission: 'laboratory.methods.read' },
  { key: 'methodChangeImpact', title: '检测方法变更影响分析', permission: 'laboratory.methods.read' },
  { key: 'measurementUncertainty', title: '测量不确定度', permission: 'laboratory.uncertainty.read' },
  { key: 'environmentalConditions', title: '环境设施条件监控', permission: 'laboratory.environment.read' },
  { key: 'documentReading', title: '受控文件阅读确认', permission: 'documents.read' },
  { key: 'controlledDocuments', title: '受控文件台账与废止', permission: 'documents.read' },
  { key: 'reports', title: '报告', permission: 'reports.read' },
  { key: 'quality', title: '质量管理', permission: 'nonconformities.read' },
  { key: 'impartiality', title: '公正性风险', permission: 'laboratory.impartiality.read' },
  { key: 'confidentiality', title: '保密管理', permission: 'laboratory.confidentiality.read' },
  { key: 'scope', title: '检测能力范围', permission: 'laboratory.scope.read' },
  { key: 'externalProviders', title: '外部服务商控制', permission: 'laboratory.providers.read' },
  { key: 'proficiencyTesting', title: '能力验证与实验室间比对', permission: 'laboratory.pt_ilc.read' },
  { key: 'complaints', title: '客户投诉与申诉', permission: 'laboratory.complaints.read' },
  { key: 'sampleOptoTests', title: '客户样品光耦检测', permission: 'laboratory.opto_tests.read' },
  { key: 'reliability', title: '客户样品可靠性试验', permission: 'laboratory.reliability.read' },
  { key: 'electrical', title: '电气检测', permission: 'ic.read' },
  { key: 'semiconductorQuality', title: '封装检查与失效分析', permission: 'ic.read' },
  { key: 'optocouplers', title: '光耦检测', permission: 'ic.read' },
];

function Login({ onLogin }: { onLogin: (token: string, user: User) => void }) {
  const [username, setUsername] = useState(''); const [password, setPassword] = useState('');
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const token = await api<LoginResponse>('/api/auth/token', '', { method: 'POST', body: JSON.stringify({ username, password }) });
      const user = await api<User>('/api/auth/me', token.access_token);
      onLogin(token.access_token, user);
    } catch (e) { setError(e instanceof Error ? e.message : '登录失败'); }
    finally { setBusy(false); }
  }
  return <main className="login-wrap"><form className="login-card" onSubmit={submit}>
    <div className="brand-mark">L</div><p className="eyebrow">LABORATORY QUALITY SYSTEM</p><h1>登录实验室 LIMS</h1>
    <label>用户名<input autoComplete="username" required value={username} onChange={e => setUsername(e.target.value)} /></label>
    <label>密码<input type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} /></label>
    {error && <p className="error" role="alert">{error}</p>}<button className="primary full" disabled={busy}>{busy ? '登录中…' : '安全登录'}</button>
    <p className="muted small">访问凭证仅保存在当前标签页内存中。</p>
  </form></main>;
}

function App() {
  const [token, setToken] = useState(''); const [user, setUser] = useState<User | null>(null);
  const [section, setSection] = useState<Section>('overview'); const [refresh, setRefresh] = useState(0);
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const [customers, setCustomers] = useState<Customer[]>([]); const [contracts, setContracts] = useState<Contract[]>([]);
  const [samples, setSamples] = useState<Sample[]>([]); const [tasks, setTasks] = useState<Task[]>([]);
  const [equipment, setEquipment] = useState<Equipment[]>([]); const [templates, setTemplates] = useState<Template[]>([]); const [externalProviders, setExternalProviders] = useState<ExternalProvider[]>([]);
  const [reports, setReports] = useState<Report[]>([]); const [ncs, setNcs] = useState<Nonconformity[]>([]); const [rawData, setRawData] = useState<RawData[]>([]);
  const [modal, setModal] = useState<Section | null>(null);
  const [selectedNcId, setSelectedNcId] = useState('');
  const [ncEvents, setNcEvents] = useState<NonconformityEventRow[]>([]);
  const [ncEventsTotal, setNcEventsTotal] = useState(0);
  const [ncEventsHasMore, setNcEventsHasMore] = useState(false);
  const [ncEventsLoadingMore, setNcEventsLoadingMore] = useState(false);
  const [ncEvidence, setNcEvidence] = useState<NonconformityEvidenceRow[]>([]);
  const [ncEvidenceTotal, setNcEvidenceTotal] = useState(0);
  const [ncEvidenceHasMore, setNcEvidenceHasMore] = useState(false);
  const [ncEvidenceLoadingMore, setNcEvidenceLoadingMore] = useState(false);
  const [ncEvidenceFile, setNcEvidenceFile] = useState<File | null>(null);
  const [ncEvidenceType, setNcEvidenceType] = useState('investigation');
  const [ncEvidenceDescription, setNcEvidenceDescription] = useState('');
  const [capaActionsForNc, setCapaActionsForNc] = useState<CAPAActionRow[]>([]);
  const [selectedCapaActionId, setSelectedCapaActionId] = useState('');
  const [linkedCapaEvidence, setLinkedCapaEvidence] = useState<CAPAEvidenceLinkRow[]>([]);
  const [capaEvidenceId, setCapaEvidenceId] = useState('');
  const [capaEvidenceType, setCapaEvidenceType] = useState('implementation');
  const [capaEvidenceNote, setCapaEvidenceNote] = useState('');
  const [overdueCapa, setOverdueCapa] = useState<CAPAActionRow[]>([]);
  const [pendingCapaExtensions, setPendingCapaExtensions] = useState<CAPADueExtensionRow[]>([]);
  const [capaReminders, setCapaReminders] = useState<CAPAReminderRow[]>([]);
  const [capaEscalations, setCapaEscalations] = useState<CAPAEscalationRow[]>([]);
  const [capaExtensionActionId, setCapaExtensionActionId] = useState('');
  const [capaExtensionDueAt, setCapaExtensionDueAt] = useState('');
  const [capaExtensionReason, setCapaExtensionReason] = useState('');
  const [capaExtensionEvidence, setCapaExtensionEvidence] = useState('');
  const [capaForm, setCapaForm] = useState({ immediate_action: '', root_cause: '', corrective_action: '', effectiveness_check: '', status: 'investigating' });


  async function loadNcEvents() {
    if (!selectedNcId) { setNcEvents([]); setNcEventsTotal(0); setNcEventsHasMore(false); return; }
    const page = await api<{items: NonconformityEventRow[]; total: number; has_more: boolean}>(`/api/nonconformities/${selectedNcId}/events/paged?limit=100&offset=0`, token);
    setNcEvents(page.items); setNcEventsTotal(page.total); setNcEventsHasMore(page.has_more);
  }

  async function loadMoreNcEvents() {
    if (!selectedNcId || !ncEventsHasMore || ncEventsLoadingMore) return;
    setNcEventsLoadingMore(true);
    try {
      const page = await api<{items: NonconformityEventRow[]; total: number; has_more: boolean}>(`/api/nonconformities/${selectedNcId}/events/paged?limit=100&offset=${ncEvents.length}`, token);
      setNcEvents(current => [...current, ...page.items]); setNcEventsTotal(page.total); setNcEventsHasMore(page.has_more);
    } catch (e) { setError(e instanceof Error ? e.message : '加载不符合项时间线失败'); }
    finally { setNcEventsLoadingMore(false); }
  }

  async function loadNcEvidence() {
    if (!selectedNcId) { setNcEvidence([]); setNcEvidenceTotal(0); setNcEvidenceHasMore(false); return; }
    const page = await api<{items: NonconformityEvidenceRow[]; total: number; has_more: boolean}>(`/api/nonconformities/${selectedNcId}/evidence/paged?limit=100&offset=0`, token);
    setNcEvidence(page.items); setNcEvidenceTotal(page.total); setNcEvidenceHasMore(page.has_more);
  }

  async function loadMoreNcEvidence() {
    if (!selectedNcId || !ncEvidenceHasMore || ncEvidenceLoadingMore) return;
    setNcEvidenceLoadingMore(true);
    try {
      const page = await api<{items: NonconformityEvidenceRow[]; total: number; has_more: boolean}>(`/api/nonconformities/${selectedNcId}/evidence/paged?limit=100&offset=${ncEvidence.length}`, token);
      setNcEvidence(current => [...current, ...page.items]); setNcEvidenceTotal(page.total); setNcEvidenceHasMore(page.has_more);
    } catch (e) { setError(e instanceof Error ? e.message : '加载不符合项证据失败'); }
    finally { setNcEvidenceLoadingMore(false); }
  }

  async function saveCapa() {
    if (!selectedNcId) { setError('请先选择一条不符合项'); return; }
    setBusy(true); setError('');
    try {
      await api<Nonconformity>(`/api/nonconformities/${selectedNcId}`, token, {
        method: 'PATCH', body: JSON.stringify(capaForm),
      });
      const updated = await api<Nonconformity[]>('/api/nonconformities', token);
      setNcs(updated);
      if (selectedNcId) await loadNcEvents();
      setError('质量异常处置记录已保存，已追加到不符合项时间线。');
    } catch (e) { setError(e instanceof Error ? e.message : '保存质量处置失败'); }
    finally { setBusy(false); }
  }

  useEffect(() => {
    if (!token || !selectedNcId) { setNcEvents([]); setNcEventsTotal(0); setNcEventsHasMore(false); setNcEvidence([]); setNcEvidenceTotal(0); setNcEvidenceHasMore(false); setCapaActionsForNc([]); setSelectedCapaActionId(''); return; }
    let cancelled = false;
    Promise.all([
      loadNcEvents(),
      loadNcEvidence(),
      api<CAPAActionRow[]>(`/api/nonconformities/${selectedNcId}/capa-actions`, token),
     ]).then(([, , actions]) => {
      if (cancelled) return;
      setCapaActionsForNc(actions);
      setSelectedCapaActionId(actions[0] ? String(actions[0].id) : '');
    }).catch(() => { if (!cancelled) { setNcEvents([]); setNcEvidence([]); setCapaActionsForNc([]); setSelectedCapaActionId(''); } });
    return () => { cancelled = true; };
  }, [token, selectedNcId, refresh]);

  useEffect(() => {
    if (!token || !selectedCapaActionId) { setLinkedCapaEvidence([]); return; }
    let cancelled = false;
    api<CAPAEvidenceLinkRow[]>(`/api/capa-actions/${selectedCapaActionId}/evidence`, token)
      .then(rows => { if (!cancelled) setLinkedCapaEvidence(rows); })
      .catch(() => { if (!cancelled) setLinkedCapaEvidence([]); });
    return () => { cancelled = true; };
  }, [token, selectedCapaActionId, refresh]);
  useEffect(() => {
    if (!token) { setCapaReminders([]); return; }
    let cancelled = false;
    api<CAPAReminderRow[]>('/api/capa-reminders/mine', token)
      .then(rows => { if (!cancelled) setCapaReminders(rows); })
      .catch(() => { if (!cancelled) setCapaReminders([]); });
    return () => { cancelled = true; };
  }, [token, refresh]);

  useEffect(() => {
    if (!token) { setOverdueCapa([]); setPendingCapaExtensions([]); return; }
    let cancelled = false;
    Promise.all([
      api<CAPAActionRow[]>('/api/capa-actions/overdue', token),
      api<CAPADueExtensionRow[]>('/api/capa-due-date-extensions/pending', token),
    ]).then(([overdue, pending]) => {
      if (!cancelled) { setOverdueCapa(overdue); setPendingCapaExtensions(pending); }
    }).catch(() => { if (!cancelled) { setOverdueCapa([]); setPendingCapaExtensions([]); } });
    return () => { cancelled = true; };
  }, [token, refresh]);

  useEffect(() => {
    if (!token || !user?.roles.includes('quality_manager')) { setCapaEscalations([]); return; }
    let cancelled = false;
    api<CAPAEscalationRow[]>('/api/capa-actions/escalation-queue', token)
      .then(rows => { if (!cancelled) setCapaEscalations(rows); })
      .catch(() => { if (!cancelled) setCapaEscalations([]); });
    return () => { cancelled = true; };
  }, [token, user, refresh]);

  async function reviewCapaEscalation(actionId:number) {
    const assessment = window.prompt('质量风险评估（至少20字，包含影响范围和客户/检测风险）');
    if (!assessment || assessment.trim().length < 20) return;
    const actionPlan = window.prompt('立即处置计划（至少10字，需明确措施和责任跟进）');
    if (!actionPlan || actionPlan.trim().length < 10) return;
    const riskLevel = window.prompt('风险等级：low / medium / high / critical', 'high');
    if (!riskLevel || !['low','medium','high','critical'].includes(riskLevel.trim())) { setError('风险等级请选择：低、中、高或严重'); return; }
    setBusy(true); setError('');
    try {
      await api('/api/capa-actions/'+actionId+'/escalation-review', token, {method:'POST', body:JSON.stringify({risk_level:riskLevel.trim(),assessment:assessment.trim(),action_plan:actionPlan.trim()})});
      setCapaEscalations(await api<CAPAEscalationRow[]>('/api/capa-actions/escalation-queue',token));
      if (selectedNcId) await loadNcEvents();
      setError('质量负责人升级评审已追加到不符合项时间线。');
    } catch(e) { setError(e instanceof Error ? e.message : '升级评审提交失败'); }
    finally { setBusy(false); }
  }

  async function generateCapaReminders() {
    setBusy(true); setError('');
    try {
      const result = await api<{created:number; evaluated_actions:number}>('/api/capa-reminders/sweep', token, {method:'POST'});
      setCapaReminders(await api<CAPAReminderRow[]>('/api/capa-reminders/mine',token));
      setError(`提醒扫描完成：检查 ${result.evaluated_actions} 项 CAPA，新增 ${result.created} 条站内提醒。`);
    } catch(e) { setError(e instanceof Error ? e.message : '提醒生成失败'); }
    finally { setBusy(false); }
  }

  async function markCapaReminderRead(id:number) {
    setBusy(true); setError('');
    try {
      await api<CAPAReminderRow>(`/api/capa-reminders/${id}/read`,token,{method:'POST',body:JSON.stringify({read:true})});
      setCapaReminders(await api<CAPAReminderRow[]>('/api/capa-reminders/mine',token));
    } catch(e) { setError(e instanceof Error ? e.message : '提醒状态更新失败'); }
    finally { setBusy(false); }
  }

  async function requestCapaExtension() {
    if (!capaExtensionActionId || !capaExtensionDueAt || capaExtensionReason.trim().length < 10 || capaExtensionEvidence.trim().length < 3) {
      setError('请填写 CAPA 编号、新期限、延期原因（至少10字）和证据引用'); return;
    }
    setBusy(true); setError('');
    try {
      await api<CAPADueExtensionRow>(`/api/capa-actions/${capaExtensionActionId}/due-date-extensions`, token, {
        method:'POST', body:JSON.stringify({requested_due_at:new Date(capaExtensionDueAt).toISOString(),reason:capaExtensionReason,evidence_reference:capaExtensionEvidence})
      });
      setCapaExtensionActionId(''); setCapaExtensionDueAt(''); setCapaExtensionReason(''); setCapaExtensionEvidence('');
      const [overdue,pending] = await Promise.all([api<CAPAActionRow[]>('/api/capa-actions/overdue',token),api<CAPADueExtensionRow[]>('/api/capa-due-date-extensions/pending',token)]);
      setOverdueCapa(overdue); setPendingCapaExtensions(pending);
      if (selectedNcId) await loadNcEvents();
      setError('延期申请已提交，原执行期限保持不变，等待独立审核。');
    } catch(e) { setError(e instanceof Error ? e.message : '延期申请失败'); }
    finally { setBusy(false); }
  }

  async function reviewCapaExtension(id:number,decision:'approved'|'rejected') {
    const notes = window.prompt(decision==='approved'?'填写批准理由':'填写拒绝理由');
    if (!notes || notes.trim().length < 5) return;
    setBusy(true); setError('');
    try {
      await api<CAPADueExtensionRow>(`/api/capa-due-date-extensions/${id}/review`,token,{method:'POST',body:JSON.stringify({decision,notes})});
      const [overdue,pending] = await Promise.all([api<CAPAActionRow[]>('/api/capa-actions/overdue',token),api<CAPADueExtensionRow[]>('/api/capa-due-date-extensions/pending',token)]);
      setOverdueCapa(overdue); setPendingCapaExtensions(pending);
      if(selectedNcId) await loadNcEvents();
    } catch(e) { setError(e instanceof Error ? e.message : '延期审核失败'); }
    finally { setBusy(false); }
  }

  async function uploadNcEvidence() {
    if (!selectedNcId || !ncEvidenceFile) { setError('请选择不符合项和证据文件'); return; }
    setBusy(true); setError('');
    try {
      const form = new FormData(); form.append('upload', ncEvidenceFile);
      form.append('evidence_type', ncEvidenceType); form.append('description', ncEvidenceDescription);
      const response = await fetch((import.meta.env.VITE_API_BASE ?? '') + `/api/nonconformities/${selectedNcId}/evidence`, {
        method: 'POST', headers: { Authorization: 'Bearer ' + token }, body: form,
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail ?? '证据上传失败');
      setNcEvidenceFile(null); setNcEvidenceDescription('');
      await loadNcEvidence();
      await loadNcEvents();
    } catch (e) { setError(e instanceof Error ? e.message : '证据上传失败'); }
    finally { setBusy(false); }
  }

  async function linkEvidenceToCapa() {
    if (!selectedCapaActionId || !capaEvidenceId) { setError('请选择 CAPA 措施和调查证据'); return; }
    setBusy(true); setError('');
    try {
      await api<CAPAEvidenceLinkRow>(`/api/capa-actions/${selectedCapaActionId}/evidence`, token, {
        method: 'POST', body: JSON.stringify({ evidence_id: Number(capaEvidenceId), link_type: capaEvidenceType, note: capaEvidenceNote.trim() || null }),
      });
      setCapaEvidenceId(''); setCapaEvidenceNote('');
      setLinkedCapaEvidence(await api<CAPAEvidenceLinkRow[]>(`/api/capa-actions/${selectedCapaActionId}/evidence`, token));
      if (selectedNcId) await loadNcEvents();
      setError('证据已关联到 CAPA；原始附件未复制或修改，关联记录保留审计轨迹。');
    } catch (e) { setError(e instanceof Error ? e.message : '关联 CAPA 证据失败'); }
    finally { setBusy(false); }
  }

  async function downloadNcEvidence(item: NonconformityEvidenceRow) {
    if (!selectedNcId) return;
    setBusy(true); setError('');
    try {
      const response = await fetch((import.meta.env.VITE_API_BASE ?? '') + `/api/nonconformities/${selectedNcId}/evidence/${item.id}/download`, { headers: { Authorization: 'Bearer ' + token } });
      if (!response.ok) { const body = await response.json().catch(() => ({})); throw new Error(body.detail ?? '证据下载失败或完整性校验未通过'); }
      const blob = await response.blob(); const url = URL.createObjectURL(blob); const link = document.createElement('a');
      link.href = url; link.download = item.original_filename; document.body.appendChild(link); link.click(); link.remove(); URL.revokeObjectURL(url);
    } catch (e) { setError(e instanceof Error ? e.message : '证据下载失败'); }
    finally { setBusy(false); }
  }

  function login(value: string, account: User) { setToken(value); setUser(account); setError(''); }
  function logout() { setToken(''); setUser(null); setSection('overview'); }
  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    setBusy(true); setError('');
    Promise.allSettled([
      api<Customer[]>('/api/customers', token), api<Contract[]>('/api/contracts', token), api<Sample[]>('/api/samples', token),
      api<Task[]>('/api/tasks', token), api<Equipment[]>('/api/equipment', token), api<Template[]>('/api/test-templates', token), api<ExternalProvider[]>('/api/laboratory/external-providers', token),
      api<Report[]>('/api/reports', token), api<Nonconformity[]>('/api/nonconformities', token), api<RawData[]>('/api/raw-data', token),
    ]).then(results => {
      if (cancelled) return;
      const setters = [setCustomers, setContracts, setSamples, setTasks, setEquipment, setTemplates, setExternalProviders, setReports, setNcs, setRawData] as const;
      results.forEach((result, index) => { if (result.status === 'fulfilled') setters[index](result.value as never); });
      const failures = results.filter(r => r.status === 'rejected');
      if (failures.length === results.length) setError('无法加载数据，请检查服务连接或账户权限。');
      setBusy(false);
    });
    return () => { cancelled = true; };
  }, [token, refresh]);

  const stats = useMemo(() => [
    { title: '客户', value: customers.length, color: 'blue' }, { title: '待评审合同', value: contracts.filter(x => x.review_status === 'pending').length, color: 'orange' },
    { title: '在检样品', value: samples.filter(x => !['released', 'returned'].includes(x.status)).length, color: 'green' },
    { title: '进行中任务', value: tasks.filter(x => x.status === 'in_progress').length, color: 'purple' },
    { title: '开放不符合项', value: ncs.filter(x => x.status !== 'closed').length, color: 'red' },
  ], [customers, contracts, samples, tasks, ncs]);

  if (!user) return <Login onLogin={login} />;
  const can = (permission: string) => user.permissions.includes('*') || user.permissions.includes(permission);
  const visibleSections = sections.filter(item => !item.permission || can(item.permission));
  const createPermissions: Partial<Record<Section, string>> = {
    customers: 'contracts.manage', contracts: 'contracts.manage', samples: 'samples.manage',
    tasks: 'tasks.manage', equipment: 'equipment.manage', reports: 'reports.create',
  };
  const canCreate = !!createPermissions[section] && can(createPermissions[section]!);
  return <div className="app-shell">
    <aside className="sidebar"><a className="brand" href="#home" onClick={e => { e.preventDefault(); setSection('overview'); }}><span className="brand-mark small-mark">L</span><span><b>LabFlow</b><small>QUALITY SYSTEM</small></span></a>
      <p className="nav-caption">工作空间</p><nav>{visibleSections.map(item => <button key={item.key} className={section === item.key ? 'nav-item active' : 'nav-item'} onClick={() => setSection(item.key)}><span className="nav-dot" />{item.title}{item.key === 'quality' && ncs.some(x => x.status !== 'closed') && <i className="nav-badge">{ncs.filter(x => x.status !== 'closed').length}</i>}</button>)}</nav>
      <div className="sidebar-bottom"><span className="online-dot" />系统运行中 <small>API v0.1.0</small></div>
    </aside>
    <main className="main-area"><header className="topbar"><div><span className="breadcrumb">实验室 / </span><b>{sections.find(s => s.key === section)?.title}</b></div><div className="account"><span className="avatar">{user.full_name.slice(0, 1)}</span><span><b>{user.full_name}</b><small>{user.roles.join(' · ') || '用户'}</small></span><button className="logout" onClick={logout}>退出</button></div></header>
      <section className="page-content"><div className="page-heading"><div><p className="eyebrow">LAB OPERATIONS</p><h1>{section === 'overview' ? `你好，${user.full_name}` : sections.find(s => s.key === section)?.title}</h1><p className="muted">{section === 'overview' ? '实验室质量管理与检测流程一览。' : `管理${sections.find(s => s.key === section)?.title}业务记录及工作流程。`}</p></div><div className="heading-actions"><button className="secondary" onClick={() => setRefresh(x => x + 1)}>刷新</button>{section !== 'overview' && section !== 'quality' && canCreate && <button className="primary" onClick={() => setModal(section)}>＋ 新建记录</button>}</div></div>
        {error && <div className="error-banner" role="alert">{error}<button onClick={() => setError('')}>关闭</button></div>}
        {busy && <div className="loading">正在载入实验室记录…</div>}
        {section === 'overview' && <><div className="stats-grid">{stats.map(x => <article className="stat-card" key={x.title}><div className={`stat-icon ${x.color}`} /><p>{x.title}</p><strong>{x.value}</strong></article>)}</div><div className="dashboard-grid"><article className="panel"><div className="panel-head"><div><h2>近期任务</h2><p>检测执行状态</p></div>{can('tasks.read') && <button className="text-button" onClick={() => setSection('tasks')}>查看全部 →</button>}</div><DataTable columns={['任务编号', '样品', '状态', '创建时间']} rows={tasks.slice(0, 5).map(x => [x.task_code, String(x.sample_id), label(x.status), new Date(x.created_at).toLocaleDateString()])} empty="暂无任务记录" /></article><article className="panel"><div className="panel-head"><div><h2>待关注事项</h2><p>质量管理提示</p></div></div><div className="attention-list"><div><span className="attention-icon amber">!</span><p><b>{contracts.filter(x => x.review_status === 'pending').length} 份合同待评审</b><small>通过评审后方可登记样品</small></p></div><div><span className="attention-icon rose">!</span><p><b>{ncs.filter(x => x.status !== 'closed').length} 个开放不符合项</b><small>需跟进调查与纠正措施</small></p></div><div><span className="attention-icon mint">✓</span><p><b>{equipment.filter(x => x.status === 'available').length} 台设备可用</b><small>创建任务前请核对校准有效期</small></p></div></div></article></div></>}
        {section === 'customers' && <DataTable columns={['客户编号', '客户名称', '联系人', '邮箱', '电话']} rows={customers.map(x => [x.customer_code, x.name, x.contact_name ?? '—', x.email ?? '—', x.phone ?? '—'])} empty="暂无客户，请创建一条记录" />}
        {section === 'contracts' && <ContractReviewWorkspace token={token} canReview={can('contracts.review')} contracts={contracts} onReviewed={() => setRefresh(value => value + 1)} />}
        {section === 'samples' && <><SampleReceiptWorkspace token={token} canManage={can('samples.manage')} samples={samples} userId={user?.id ?? 0} onReviewed={() => setRefresh(value => value + 1)} /><SampleHistoryWorkspace token={token} samples={samples} /></>}
        {section === 'tasks' && <><DataTable columns={['任务编号', '样品 ID', '模板 ID', '外部服务商', '状态', '创建时间']} rows={tasks.map(x => [x.task_code, String(x.sample_id), String(x.template_id), externalProviders.find(p => p.id === x.external_provider_id)?.provider_name ?? '内部执行', label(x.status), new Date(x.created_at).toLocaleDateString()])} empty="暂无试验任务" /><TaskSupervisorWorkspace token={token} canManage={can('tasks.manage')} /><ExternalResultsWorkspace token={token} tasks={tasks} canSubmit={can('laboratory.external_results.submit')} canReview={can('laboratory.external_results.review')} canManageDeadline={can('tasks.manage')} canManageNonconformities={can('nonconformities.manage')} /></>}
        {section === 'personnel' && <PersonnelWorkspace token={token} canManage={can('personnel.manage')} />}
        {section === 'users' && <UsersWorkspace token={token} canManage={can('users.manage')} currentUserId={user.id} />}
        {section === 'auditLogs' && <AuditLogWorkspace token={token} />}
        {section === 'qualityManagement' && <QualityManagementWorkspace token={token} canAudit={can('laboratory.audit.manage')} canReview={can('laboratory.management_review.manage')} canConvert={can('nonconformities.manage')} />}
        {section === 'proficiencyTesting' && <ProficiencyTestingWorkspace token={token} canManage={can('laboratory.pt_ilc.manage')} canSubmit={can('laboratory.pt_ilc.submit')} canEvaluate={can('laboratory.pt_ilc.evaluate')} canReview={can('laboratory.pt_ilc.review')} />}
        {section === 'qualityObjectives' && <QualityObjectivesWorkspace token={token} canManage={can('laboratory.quality_objectives.manage')} />}
        {section === 'laboratoryRisk' && <LaboratoryRiskWorkspace token={token} canManage={can('laboratory.risk.manage')} canReview={can('laboratory.risk.review')} /> }
        {section === 'methodValidation' && <MethodValidationWorkspace token={token} canManage={can('laboratory.methods.manage')} canReview={can('laboratory.methods.review')} />}
        {section === 'methodChangeImpact' && <MethodChangeImpactWorkspace token={token} canManage={can('laboratory.methods.manage')} canReview={can('laboratory.methods.review')} />}
        {section === 'measurementUncertainty' && <MeasurementUncertaintyWorkspace token={token} canManage={can('laboratory.uncertainty.manage')} canReview={can('laboratory.uncertainty.review')} />}
        {section === 'environmentalConditions' && <EnvironmentalConditionsWorkspace token={token} canManage={can('laboratory.environment.manage')} canReview={can('laboratory.environment.review')} />}
        {section === 'documentReading' && <DocumentReadingWorkspace token={token} canManage={can('documents.manage')} />}
        {section === 'controlledDocuments' && <ControlledDocumentsWorkspace token={token} canManage={can('documents.manage')} canApprove={can('documents.approve')} />}
        {section === 'calibrationImpact' && <CalibrationImpactWorkspace token={token} equipment={equipment} canManage={can('equipment.manage')} canApprove={can('reports.approve')} canExecute={can('laboratory.opto_tests.execute')} />}
        {section === 'equipment' && <><DataTable columns={['设备编号', '设备名称', '状态', '校准到期']} rows={equipment.map(x => [x.equipment_code, x.name, label(x.status), x.calibration_due_at ? new Date(x.calibration_due_at).toLocaleDateString() : '未设置'])} empty="暂无设备" /><EquipmentDueWorkspace token={token} /><EquipmentHistoryWorkspace token={token} equipment={equipment} /></>}
        {section === 'reports' && <DataTable columns={['报告编号', '任务 ID', '版本', '状态', '创建时间']} rows={reports.map(x => [x.report_code, String(x.task_id), `v${x.version}`, label(x.status), new Date(x.created_at).toLocaleDateString()])} empty="暂无报告" />}
        {section === 'impartiality' && <ImpartialityWorkspace token={token} canManage={can('laboratory.impartiality.manage')} canReview={can('laboratory.impartiality.review')} />}
        {section === 'confidentiality' && <ConfidentialityWorkspace token={token} canManage={can('laboratory.confidentiality.manage')} canReview={can('laboratory.confidentiality.review')} />}
        {section === 'sampleOptoTests' && <LaboratoryOptocouplerTestWorkspace token={token} canExecute={can('laboratory.opto_tests.execute')} userId={user.id} canReadReport={can('reports.read')} canCreateReport={can('reports.create')} canReviewReport={can('reports.review')} canApproveReport={can('reports.approve')} canDeliverReport={can('reports.deliver')} canReadComplaints={can('laboratory.complaints.read')} canManageComplaints={can('laboratory.complaints.manage')} canReviewCorrection={can('laboratory.complaints.review')} canReadImportTemplates={can('laboratory.opto_import_templates.read')} canManageImportTemplates={can('laboratory.opto_import_templates.manage')} />}
        {section === 'reliability' && <LaboratoryReliabilityWorkspace token={token} canManage={can('laboratory.reliability.manage')} canManageNonconformities={can('nonconformities.manage')} canExecute={can('laboratory.reliability.execute')} canCreateReport={can('reports.create')} canReviewReport={can('reports.review')} canApproveReport={can('reports.approve')} canReadReports={can('reports.read')} canDeliverReport={can('reports.deliver')} />}
        {section === 'scope' && <LaboratoryTechnicalScopeWorkspace token={token} canManage={can('laboratory.scope.manage')} canApprove={can('laboratory.scope.approve')} />}
        {section === 'externalProviders' && <ExternalProvidersWorkspace token={token} canManage={can('laboratory.providers.manage')} canApprove={can('laboratory.providers.approve')} canEvaluate={can('laboratory.providers.evaluate')} />}
        {section === 'complaints' && <LaboratoryComplaintWorkspace token={token} customers={customers} samples={samples} userId={user.id} canManage={can('laboratory.complaints.manage')} canInvestigate={can('laboratory.complaints.investigate')} canReview={can('laboratory.complaints.review')} canClose={can('laboratory.complaints.close')} canReopen={can('laboratory.complaints.reopen')} />}
        {section === 'electrical' && <ElectricalMeasurementWorkspace token={token} canExecute={can('ic.execute')} />}
        {section === 'semiconductorQuality' && <SemiconductorQualityWorkspace token={token} canExecute={can('ic.execute')} canManage={can('ic.manage')} canApproveProfile={can('ic.specifications.approve')} canReadReports={can('reports.read')} canCreateReport={can('reports.create')} canReviewReport={can('reports.review')} canApproveReport={can('reports.approve')} />}
        {section === 'optocouplers' && <OptocouplerWorkspace token={token} canManage={can('ic.manage')} canExecute={can('ic.execute')} canApproveSpec={can('ic.specifications.approve')} canManageQuality={can('nonconformities.manage')} canCreateReport={can('reports.create')} canReviewReport={can('reports.review')} canApproveReport={can('reports.approve')} />}
        {section === 'quality' && <div className="dashboard-grid">
          <article className="panel">
            <div className="panel-head"><div><h2>不符合项与光耦异常</h2><p>检测 FAIL 自动生成质量异常；处置记录按阶段留痕</p></div></div>
            <DataTable columns={['编号','来源','标题','光耦检测记录','可靠性观察','状态','创建时间']} rows={ncs.map(x => [x.nc_code,x.source ?? '—',x.title,x.optocoupler_test_record_id ? '#'+x.optocoupler_test_record_id : '—',x.laboratory_reliability_observation_id ? '#'+x.laboratory_reliability_observation_id : '—',label(x.status),new Date(x.created_at).toLocaleDateString()])} empty="暂无不符合项" />
            <div className="form-grid" style={{marginTop:20}}>
              <label className="wide">选择待处理异常<select value={selectedNcId} onChange={e=>{const id=e.target.value;setSelectedNcId(id);const item=ncs.find(x=>String(x.id)===id);setCapaForm({immediate_action:item?.immediate_action??'',root_cause:item?.root_cause??'',corrective_action:item?.corrective_action??'',effectiveness_check:item?.effectiveness_check??'',status:item?.status??'investigating'});}}><option value="">请选择不符合项</option>{ncs.map(x=><option key={x.id} value={x.id}>{x.nc_code} · {x.title} · {label(x.status)}</option>)}</select></label>
              {selectedNcId && <><label className="wide">立即措施 / 遏制措施<textarea rows={2} value={capaForm.immediate_action} onChange={e=>setCapaForm({...capaForm,immediate_action:e.target.value})} placeholder="记录隔离范围、停止放行、风险评估及责任人"/></label>
              <label className="wide">根本原因分析<textarea rows={2} value={capaForm.root_cause} onChange={e=>setCapaForm({...capaForm,root_cause:e.target.value})} placeholder="记录分析证据和确认的根因"/></label>
              <label className="wide">纠正措施<textarea rows={2} value={capaForm.corrective_action} onChange={e=>setCapaForm({...capaForm,corrective_action:e.target.value})} placeholder="记录针对根因采取的纠正措施"/></label>
              <label className="wide">有效性验证<textarea rows={2} value={capaForm.effectiveness_check} onChange={e=>setCapaForm({...capaForm,effectiveness_check:e.target.value})} placeholder="记录验证方法、样本范围、结果和证据"/></label>
              <label>处理阶段<select value={capaForm.status} onChange={e=>setCapaForm({...capaForm,status:e.target.value})}><option value="open">开放</option><option value="investigating">调查中</option><option value="action_pending">待采取措施</option><option value="effectiveness_check">效果确认</option><option value="closed">已关闭</option></select></label>
              <div className="wide"><button className="primary" disabled={!can('nonconformities.manage') || busy || ncs.find(x=>String(x.id)===selectedNcId)?.status==='closed'} onClick={saveCapa}>保存质量处置</button>{!can('nonconformities.manage') && <p className="muted">当前账号没有质量异常管理权限。</p>}</div></>}
            </div>
          </article>
          <article className="panel"><div className="panel-head"><div><h2>不符合项调查与 CAPA 时间线</h2><p>{selectedNcId ? `异常 #${selectedNcId} · 已加载 ${ncEvents.length} / ${ncEventsTotal} 条追加记录` : '选择一条不符合项查看调查、措施和验证历史'}</p></div></div>
            <DataTable columns={['时间','事件','操作人 ID','记录详情']} rows={ncEvents.map(x=>[new Date(x.created_at).toLocaleString(),({created:'创建异常',updated:'更新处置',reopened:'重新开启',effectiveness_verified:'有效性验证',capa_action_proposed:'提出 CAPA',capa_action_reviewed:'CAPA 审核',capa_action_implemented:'CAPA 实施',capa_action_verified:'CAPA 验证',evidence_uploaded:'上传调查证据'} as Record<string,string>)[x.event_type] ?? x.event_type,String(x.actor_id),JSON.stringify(x.details)])} empty="该不符合项暂无时间线记录" />
            {ncEventsHasMore && <button type="button" className="secondary" disabled={ncEventsLoadingMore} onClick={() => void loadMoreNcEvents()}>{ncEventsLoadingMore ? '正在加载…' : '加载更多时间线记录'}</button>}
            <p className="muted">时间线为追加式记录；原调查、处置及验证历史不会因后续修改而覆盖。</p>
          </article>
          <article className="panel wide"><div className="panel-head"><div><h2>CAPA 逾期跟踪与期限变更审批</h2><p>只统计已批准或已实施且超过当前批准期限的措施；延期必须有理由、证据并经独立人员批准</p></div></div>
            <div className="panel">
              <div className="panel-head"><div><h3>我的 CAPA 期限提醒</h3><p>责任人和提出人收到站内提醒；未读提醒可在此确认</p></div><button className="secondary" disabled={busy || !can('nonconformities.manage')} onClick={()=>void generateCapaReminders()}>立即扫描并生成提醒</button></div>
              <DataTable columns={['CAPA','提醒级别','提醒内容','生成时间','状态','操作']} rows={capaReminders.map(x=>[x.action_id,({due_soon:'提前3天',due_today:'今日到期',overdue:'已逾期',overdue_escalated:'逾期升级（质量负责人）'} as Record<string,string>)[x.reminder_type] ?? x.reminder_type,x.message,new Date(x.created_at).toLocaleString(),x.read_at?'已读':'未读',x.read_at?'—':<button className="secondary" disabled={busy} onClick={()=>void markCapaReminderRead(x.id)}>标记已读</button>])} empty="暂无 CAPA 期限提醒"/>
            </div>
            {user.roles.includes('quality_manager') && <section className="panel">
              <div className="panel-head"><div><h3>质量负责人逾期升级评审</h3><p>CAPA 逾期满 3 天进入队列；评审记录追加到关联不符合项时间线，未评审前禁止关闭异常</p></div><button className="secondary" disabled={busy} onClick={()=>setRefresh(x=>x+1)}>刷新队列</button></div>
              <DataTable columns={['CAPA','不符合项','责任人','逾期天数','当前期限','状态','操作']} rows={capaEscalations.map(x=>[x.action_id,x.nonconformity_id,x.owner_id,String(x.days_overdue),new Date(x.due_at).toLocaleString(),x.status,<button className="primary" disabled={busy} onClick={()=>void reviewCapaEscalation(x.action_id)}>填写风险评估并评审</button>])} empty="暂无待质量负责人评审的升级 CAPA" />
            </section>}

            <DataTable columns={['CAPA编号','不符合项','责任人','当前期限','状态']} rows={overdueCapa.map(x=>[x.id,x.nonconformity_id,x.owner_id,new Date(x.due_at).toLocaleString(),x.status])} empty="当前没有逾期 CAPA" />
            <div className="form-grid">
              <label>CAPA 编号<input value={capaExtensionActionId} onChange={e=>setCapaExtensionActionId(e.target.value)} placeholder="输入措施编号"/></label>
              <label>申请新期限<input type="datetime-local" value={capaExtensionDueAt} onChange={e=>setCapaExtensionDueAt(e.target.value)}/></label>
              <label className="wide">延期原因<textarea rows={2} value={capaExtensionReason} onChange={e=>setCapaExtensionReason(e.target.value)} placeholder="说明延期原因、风险控制和对客户/检测活动的影响"/></label>
              <label className="wide">支持证据引用<input value={capaExtensionEvidence} onChange={e=>setCapaExtensionEvidence(e.target.value)} placeholder="填写调查记录、附件编号或受控文件引用"/></label>
              <div className="wide"><button className="primary" disabled={busy || !can('nonconformities.manage')} onClick={()=>void requestCapaExtension()}>提交延期申请</button></div>
            </div>
            <h3>待独立审核的延期申请</h3>
            <DataTable columns={['申请编号','CAPA','原期限','申请期限','申请人','原因/证据','操作']} rows={pendingCapaExtensions.map(x=>[x.id,x.action_id,new Date(x.previous_due_at).toLocaleString(),new Date(x.requested_due_at).toLocaleString(),x.requested_by,`${x.reason} / ${x.evidence_reference}`,<span><button className="secondary" disabled={busy || !can('nonconformities.manage')} onClick={()=>void reviewCapaExtension(x.id,'approved')}>批准</button> <button className="secondary" disabled={busy || !can('nonconformities.manage')} onClick={()=>void reviewCapaExtension(x.id,'rejected')}>拒绝</button></span>])} empty="暂无待审核延期申请"/>
          </article>
          <article className="panel wide"><div className="panel-head"><div><h2>不符合项调查证据</h2><p>{selectedNcId ? `异常 #${selectedNcId} · ${ncEvidence.length} / ${ncEvidenceTotal} 份原始证据` : '选择不符合项后上传调查材料'}</p></div></div>
            {selectedNcId && <><div className="form-grid">
              <label>证据类型<select value={ncEvidenceType} onChange={e=>setNcEvidenceType(e.target.value)}><option value="investigation">调查证据</option><option value="containment">遏制措施</option><option value="root_cause">根因分析</option><option value="corrective_action">纠正措施</option><option value="effectiveness">有效性验证</option><option value="other">其他</option></select></label>
              <label>选择文件<input type="file" accept=".pdf,.png,.jpg,.jpeg,.xls,.xlsx,.csv,.txt" onChange={e=>setNcEvidenceFile(e.target.files?.[0] ?? null)} /></label>
              <label className="wide">说明<textarea rows={2} value={ncEvidenceDescription} onChange={e=>setNcEvidenceDescription(e.target.value)} placeholder="说明文件来源、调查步骤或证据用途"/></label>
              <div className="wide"><button className="primary" disabled={!can('nonconformities.manage') || busy || !ncEvidenceFile || ncs.find(x=>String(x.id)===selectedNcId)?.status==='closed'} onClick={()=>void uploadNcEvidence()}>上传并登记证据</button><p className="muted">支持 PDF、PNG/JPEG、Excel、CSV、TXT；服务端计算 SHA-256，原件只读保存。文件大小受服务器配置限制。</p></div>
            </div>
            <DataTable columns={['文件','类型','大小','SHA-256','上传人','上传时间','操作']} rows={ncEvidence.map(x=>[x.original_filename,x.evidence_type,Math.ceil(x.size_bytes/1024)+' KB',x.sha256,x.uploaded_by,new Date(x.uploaded_at).toLocaleString(),<button className="secondary" disabled={busy} onClick={()=>void downloadNcEvidence(x)}>校验并下载</button>])} empty="尚未上传调查证据" />
            {ncEvidenceHasMore && <button type="button" className="secondary" disabled={ncEvidenceLoadingMore} onClick={() => void loadMoreNcEvidence()}>{ncEvidenceLoadingMore ? "正在加载…" : "加载更多调查证据"}</button>}
            <div className="wide panel">
              <h3>将调查原件关联到 CAPA 措施</h3>
              <p className="muted">先在上方上传不符合项证据，再选择同一不符合项下已批准或已实施的 CAPA。系统只建立关联，不复制、不覆盖原始文件。</p>
              <div className="form-grid">
                <label>CAPA 措施<select value={selectedCapaActionId} onChange={e=>setSelectedCapaActionId(e.target.value)}><option value="">选择 CAPA 措施</option>{capaActionsForNc.filter(x=>['approved','implemented'].includes(x.status)).map(x=><option key={x.id} value={x.id}>#{x.id} · {x.description.slice(0,80)} · {x.status}</option>)}</select></label>
                <label>原始调查证据<select value={capaEvidenceId} onChange={e=>setCapaEvidenceId(e.target.value)}><option value="">选择证据文件</option>{ncEvidence.map(x=><option key={x.id} value={x.id}>#{x.id} · {x.original_filename} · {x.sha256.slice(0,12)}</option>)}</select></label>
                <label>关联用途<select value={capaEvidenceType} onChange={e=>setCapaEvidenceType(e.target.value)}><option value="root_cause">根因分析</option><option value="implementation">措施实施</option><option value="effectiveness">有效性验证</option><option value="other">其他</option></select></label>
                <label>说明<input value={capaEvidenceNote} onChange={e=>setCapaEvidenceNote(e.target.value)} placeholder="说明该文件支持哪项结论或活动"/></label>
                <div className="wide"><button className="primary" disabled={busy || !can('nonconformities.manage') || !selectedCapaActionId || !capaEvidenceId} onClick={()=>void linkEvidenceToCapa()}>建立证据关联</button></div>
              </div>
              <DataTable columns={['CAPA','证据 ID','原始文件','关联用途','SHA-256','关联时间','操作']} rows={linkedCapaEvidence.map(x=>[x.action_id,x.evidence_id,x.original_filename,x.link_type,x.sha256,new Date(x.linked_at).toLocaleString(),<button className="secondary" disabled={busy} onClick={()=>{const ev=ncEvidence.find(e=>e.id===x.evidence_id);if(ev)void downloadNcEvidence(ev);}}>校验并下载</button>])} empty="当前 CAPA 尚未关联调查证据"/>
            </div>
          </>}
          </article>
          <FailureAnalysisWorkspace token={token} nonconformities={ncs} canManage={can('nonconformities.manage')} initialNcId={selectedNcId} userId={user.id} />
          <article className="panel"><div className="panel-head"><div><h2>原始数据</h2><p>检测记录数量 {rawData.length}</p></div></div><DataTable columns={['记录 ID','任务 ID','类型','记录时间']} rows={rawData.slice(0,8).map(x=>[String(x.id),String(x.task_id),x.record_type,new Date(x.recorded_at).toLocaleString()])} empty="暂无原始数据" /></article>
        </div>}
      </section>
    </main>
    {modal && <CreateModal section={modal} token={token} customers={customers} contracts={contracts} samples={samples} templates={templates} externalProviders={externalProviders} onClose={() => setModal(null)} onCreated={() => { setModal(null); setRefresh(x => x + 1); }} />}
  </div>;
}

function DataTable({ columns, rows, empty }: { columns: string[]; rows: (string | number | React.ReactNode)[][]; empty: string }) {
  if (!rows.length) return <div className="empty-state"><span>▤</span><p>{empty}</p></div>;
  return <div className="table-wrap"><table><thead><tr>{columns.map(c => <th key={c}>{c}</th>)}</tr></thead><tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{j === 3 && typeof cell === 'string' && ['待评审', '进行中', '开放', '已批准', '已通过'].includes(cell) ? <span className="status-chip">{cell}</span> : cell}</td>)}</tr>)}</tbody></table></div>;
}

type CreateModalProps = { section: Section; token: string; customers: Customer[]; contracts: Contract[]; samples: Sample[]; templates: Template[]; externalProviders: ExternalProvider[]; onClose: () => void; onCreated: () => void };
function CreateModal({ section, token, customers, contracts, samples, templates, externalProviders, onClose, onCreated }: CreateModalProps) {
  const modalRef = useRef<HTMLFormElement>(null);
  useEffect(() => {
    const dialog = modalRef.current;
    if (!dialog) return;
    const focusable = () => Array.from(dialog.querySelectorAll<HTMLElement>('a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])'));
    focusable()[0]?.focus();
    function handleDialogKeys(event: KeyboardEvent) {
      if (event.key === 'Escape') { event.preventDefault(); onClose(); return; }
      if (event.key !== 'Tab') return;
      const items = focusable();
      if (!items.length) { event.preventDefault(); return; }
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    }
    document.addEventListener('keydown', handleDialogKeys);
    return () => document.removeEventListener('keydown', handleDialogKeys);
  }, [onClose]);
  const [values, setValues] = useState<Record<string, string>>({}); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const fields: Record<string, { key: string; label: string; type?: string; required?: boolean; options?: { value: string; label: string }[] }[]> = {
    customers: [{ key: 'customer_code', label: '客户编号', required: true }, { key: 'name', label: '客户名称', required: true }, { key: 'contact_name', label: '联系人' }, { key: 'email', label: '邮箱', type: 'email' }, { key: 'phone', label: '电话' }, { key: 'address', label: '地址' }],
    contracts: [{ key: 'contract_code', label: '合同编号', required: true }, { key: 'customer_id', label: '客户', type: 'select', required: true, options: customers.map(x => ({ value: String(x.id), label: `${x.customer_code} — ${x.name}` })) }, { key: 'scope', label: '检测范围', type: 'textarea', required: true }],
    samples: [{ key: 'sample_code', label: '样品编号', required: true }, { key: 'customer_id', label: '客户', type: 'select', required: true, options: customers.map(x => ({ value: String(x.id), label: x.name })) }, { key: 'contract_id', label: '已通过合同', type: 'select', required: true, options: contracts.filter(x => x.review_status === 'accepted').map(x => ({ value: String(x.id), label: x.contract_code })) }, { key: 'model', label: '产品型号', required: true }, { key: 'manufacturer', label: '制造商' }, { key: 'lot_number', label: '批次号' }, { key: 'serial_number', label: '序列号' }, { key: 'quantity', label: '数量', type: 'number', required: true }, { key: 'condition_on_receipt', label: '接收状态' }],
    tasks: [{ key: 'task_code', label: '任务编号', required: true }, { key: 'sample_id', label: '样品', type: 'select', required: true, options: samples.map(x => ({ value: String(x.id), label: x.sample_code })) }, { key: 'template_id', label: '试验模板', type: 'select', required: true, options: templates.filter(x => x.is_active).map(x => ({ value: String(x.id), label: x.name })) }, { key: 'external_provider_id', label: '执行方式 / 外部服务商（可选）', type: 'select', options: [{ value: '', label: '内部实验室执行' }, ...externalProviders.filter(x => x.status === 'approved').map(x => ({ value: String(x.id), label: x.provider_code + ' — ' + x.provider_name }))] }, { key: 'notes', label: '备注', type: 'textarea' }],
    equipment: [{ key: 'equipment_code', label: '设备编号', required: true }, { key: 'name', label: '设备名称', required: true }, { key: 'model', label: '型号' }, { key: 'serial_number', label: '序列号' }, { key: 'location', label: '位置' }, { key: 'calibration_due_at', label: '校准到期时间', type: 'datetime-local' }, { key: 'notes', label: '备注', type: 'textarea' }],
    reports: [{ key: 'report_code', label: '报告编号', required: true }, { key: 'task_id', label: '已审核任务', type: 'select', required: true, options: tasksForReport(samples, templates) }],
  };
  function tasksForReport(_samples: Sample[], _templates: Template[]) { return []; }
  const endpoints: Partial<Record<Section, string>> = { customers: '/api/customers', contracts: '/api/contracts', samples: '/api/samples', tasks: '/api/tasks', equipment: '/api/equipment', reports: '/api/reports' };
  const schema = fields[section] ?? [];
  async function submit(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    const body: Record<string, unknown> = { ...values };
    for (const key of ['customer_id', 'contract_id', 'quantity', 'sample_id', 'template_id', 'task_id']) if (body[key]) body[key] = Number(body[key]);
    if (section === 'contracts') body.method_requirements = {};
    if (section === 'reports') body.content = { notes: values.notes ?? '' };
    if (section === 'tasks') { delete body.notes; body.notes = values.notes || null; body.external_provider_id = values.external_provider_id ? Number(values.external_provider_id) : null; }
    try { await api(endpoints[section]!, token, { method: 'POST', body: JSON.stringify(body) }); onCreated(); }
    catch (e) { setError(e instanceof Error ? e.message : '创建失败'); }
    finally { setBusy(false); }
  }
  return <div className="modal-backdrop" role="presentation" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}><form ref={modalRef} className="modal" role="dialog" aria-modal="true" aria-labelledby="create-modal-title" onSubmit={submit}>
    <div className="modal-head"><div><p className="eyebrow">新建记录</p><h2 id="create-modal-title">新建{sections.find(x => x.key === section)?.title}</h2></div><button type="button" className="icon-button" onClick={onClose} aria-label="关闭">×</button></div>
    <div className="form-grid">{schema.map(field => <label key={field.key} className={field.type === 'textarea' ? 'wide' : ''}>{field.label}{field.type === 'select' ? <select required={field.required} value={values[field.key] ?? ''} onChange={e => setValues({ ...values, [field.key]: e.target.value })}><option value="">请选择</option>{field.options?.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}</select> : field.type === 'textarea' ? <textarea required={field.required} value={values[field.key] ?? ''} onChange={e => setValues({ ...values, [field.key]: e.target.value })} /> : <input required={field.required} type={field.type ?? 'text'} min={field.type === 'number' ? '1' : undefined} value={values[field.key] ?? ''} onChange={e => setValues({ ...values, [field.key]: e.target.value })} />}</label>)}</div>
    {error && <p className="error" role="alert">{error}</p>}<div className="modal-actions"><button type="button" className="secondary" onClick={onClose}>取消</button><button className="primary" disabled={busy}>{busy ? '提交中…' : '创建记录'}</button></div>
  </form></div>;
}


type ICProductRow = { id: number; product_code: string; product_name: string; device_family: string; package_type?: string | null; lifecycle_status: string };
type ICLotRow = { id: number; lot_number: string; product_id: number; quantity: number; sample_stage: string; status: string; hold_nc_id?: number | null; hold_reason?: string | null; held_at?: string | null; hold_previous_status?: string | null; release_reason?: string | null; released_at?: string | null; quality_release_reason?: string | null; quality_released_at?: string | null; quality_released_by?: number | null };
type OptoTestRow = { id: number; product_id: number; lot_id: number; unit_identifier: string; parameter_code: string; measured_value: number; unit: string; lower_limit?: number | null; upper_limit?: number | null; verdict: string; specification_revision: string; measured_at: string };
type OptoRetestRow = { id: number; original_test_record_id: number; retest_test_record_id: number; reason: string; initiated_by: number; created_at: string; revision_reason?: string | null; supersedes_report_id?: number | null };
type OptoStatisticRow = { product_id: number; lot_id: number; parameter_code: string; specification_revision: string; unit: string; total_count: number; pass_count: number; fail_count: number; below_limit_count: number; within_limit_count: number; above_limit_count: number; mean_value: number; min_value: number; max_value: number; yield_percent: number };
type OptoReportRow = { id: number; report_code: string; version: number; product_id: number; lot_id: number; specification_revision: string; status: string; content: { summary?: { total?: number; pass?: number; fail?: number }; lot?: { lot_number?: string }; product?: { product_code?: string } }; revision_reason?: string | null; created_by: number; technical_reviewed_by?: number | null; approved_by?: number | null; created_at: string };
type OptoIssueStatisticRow = { product_id: number; lot_id: number; parameter_code: string; total_count: number; fail_count: number; issue_count: number; open_issue_count: number; retest_count: number; retest_pass_count: number; retest_pass_rate: number | null };
type ReliabilityStudyRow = { id: number; study_number: string; product_id: number; lot_id: number; test_type: string; sample_quantity: number; planned_duration_hours: number; planned_observation_hours: number[]; status: string };
type ReliabilityScheduleRow = { unit_identifier: string; observation_time_hours: number; status: 'recorded' | 'due' | 'upcoming'; result?: string | null; observation_id?: number | null; observed_at?: string | null };
type ReliabilitySchedule = { study_id: number; elapsed_hours: number; sample_quantity: number; observed_unit_count: number; unassigned_sample_count: number; missing_due_count: number; checkpoints: ReliabilityScheduleRow[] };
type ReliabilityReportRow = { id: number; report_code: string; version: number; study_id: number; status: string; content: { study?: { study_number?: string }; summary?: { sample_count?: number; observation_count?: number; pass_count?: number; fail_count?: number; invalid_count?: number } }; created_by: number; technical_reviewed_by?: number | null; approved_by?: number | null; created_at: string; revision_reason?: string | null; supersedes_report_id?: number | null };
type PackageInspectionProfileRow = { id:number; profile_code:string; revision:string; package_type:string; inspection_items:{code:string;name:string;unit:string;acceptance_criteria:Record<string,unknown>;criteria_document_id:number;criteria_document_version:string;required:boolean}[]; change_reason:string; status:string; created_by:number; approved_by?:number|null };
type ControlledMethodOption = { id: number; document_code: string; title: string; document_type: string; current_version: string; status: string };
type PackageInspectionRow = { id: number; product_id: number; lot_id: number; unit_identifier: string; package_type: string; inspection_item: string; result: string; defect_code?: string | null; method_document_id?: number | null; method_version?: string | null; equipment_id?: number | null; nonconformity_id?: number | null; inspected_at: string; disposition: string };
type PackageInspectionReportRow = { id:number; report_code:string; version:number; lot_id:number; status:string; created_by:number; technical_reviewed_by?:number|null; approved_by?:number|null; revision_reason?:string|null; supersedes_report_id?:number|null };
type FailureCaseRow = { id: number; case_number: string; product_id: number; lot_id?: number | null; unit_identifier: string; failure_symptom: string; failure_mode?: string | null; root_cause?: string | null; corrective_action?: string | null; status: string };
type FAEventRow = { id: number; event_type: string; event_data: Record<string, unknown>; actor_user_id: number; created_at: string };
type FAAttachmentRow = { id: number; case_id: number; original_filename: string; media_type: string; size_bytes: number; sha256: string; uploaded_by: number; uploaded_at: string };

function OptocouplerWorkspace({ token, canManage, canExecute, canApproveSpec, canManageQuality, canCreateReport, canReviewReport, canApproveReport }: { token: string; canManage: boolean; canExecute: boolean; canApproveSpec: boolean; canManageQuality: boolean; canCreateReport: boolean; canReviewReport: boolean; canApproveReport: boolean }) {
  const [products, setProducts] = useState<ICProductRow[]>([]);
  const [lots, setLots] = useState<ICLotRow[]>([]);
  const [qualityNcs, setQualityNcs] = useState<Nonconformity[]>([]);
  const [holdForm, setHoldForm] = useState({ lot_id: '', nonconformity_id: '', reason: '' });
  const [releaseReason, setReleaseReason] = useState('');
  const [qualityReleaseReason, setQualityReleaseReason] = useState('');
  const [records, setRecords] = useState<OptoTestRow[]>([]);
  const [statistics, setStatistics] = useState<OptoStatisticRow[]>([]);
  const [issueStatistics, setIssueStatistics] = useState<OptoIssueStatisticRow[]>([]);
  const [retests, setRetests] = useState<OptoRetestRow[]>([]);
  const [retestForm, setRetestForm] = useState({ original_record_id: '', retest_test_record_id: '', reason: '' });
  const [studies, setStudies] = useState<ReliabilityStudyRow[]>([]);
  const [reliabilitySchedule, setReliabilitySchedule] = useState<ReliabilitySchedule | null>(null);
  const [reliabilityReports, setReliabilityReports] = useState<ReliabilityReportRow[]>([]);
  const [reliabilityReportForm, setReliabilityReportForm] = useState({study_id:'',report_code:''});
  const [faCases, setFaCases] = useState<FailureCaseRow[]>([]);
  const [packageInspections, setPackageInspections] = useState<PackageInspectionRow[]>([]);
  const [packageProfiles, setPackageProfiles] = useState<PackageInspectionProfileRow[]>([]);
  const [packageReports, setPackageReports] = useState<PackageInspectionReportRow[]>([]);
  const [packageReportForm, setPackageReportForm] = useState({report_code:'',lot_id:''});
  const [packageProfileForm, setPackageProfileForm] = useState({profile_code:'OPTO-DIP4',revision:'A',package_type:'DIP-4',change_reason:'初版封装检查标准',inspection_items:'[]'});
  const [packageMethods, setPackageMethods] = useState<SamplePreparationMethod[]>([]);
  const [packageEquipment, setPackageEquipment] = useState<Equipment[]>([]);
  const [packageForm, setPackageForm] = useState({product_id:'',lot_id:'',unit_identifier:'',package_type:'DIP-4',inspection_item:'外观检查',result:'pass',defect_code:'',evidence_reference:'',inspection_data:'{}',method_document_id:'',method_version:'',equipment_id:'',profile_id:''});
  const [faEvents, setFaEvents] = useState<FAEventRow[]>([]);
  const [faAttachments, setFaAttachments] = useState<FAAttachmentRow[]>([]);
  const [faUploadFile, setFaUploadFile] = useState<File | null>(null);
  const [optoReports, setOptoReports] = useState<OptoReportRow[]>([]);
  const [reportForm, setReportForm] = useState({ report_code: '', lot_id: '', specification_revision: '' });
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [product, setProduct] = useState({ product_code: '', product_name: '', device_family: 'optocoupler', package_type: 'DIP-4' });
  const [lot, setLot] = useState({ lot_number: '', product_id: '', quantity: '1', sample_stage: 'package' });
  const [spec, setSpec] = useState({ product_id: '', specification_revision: 'A', acceptance_limits: '{}', required_test_parameters: '', required_sample_quantity: '' });
  const [completionForm, setCompletionForm] = useState({ lot_id: '', specification_revision: 'A' });
  const [test, setTest] = useState({ product_id: '', lot_id: '', unit_identifier: '', parameter_code: 'CTR', measured_value: '', unit: '%', specification_revision: 'A', method_document_id: '', method_version: '', equipment_id: '' });
  const [ctrConditions, setCtrConditions] = useState({ led_forward_current_ma: '', collector_emitter_voltage_v: '', ambient_temperature_c: '' });
  const [batchText, setBatchText] = useState('');
  const [tab, setTab] = useState<'overview' | 'retest' | 'product' | 'lot' | 'spec' | 'test' | 'package' | 'packageProfiles' | 'reliability' | 'fa' | 'reports'>('overview');
  const [studyForm, setStudyForm] = useState({study_number:'',product_id:'',lot_id:'',test_standard:'',test_type:'temperature_cycle',sample_quantity:'1',planned_duration_hours:'100',planned_observation_hours:'24, 72, 100',stress_conditions:'{}',equipment_id:'',method_document_id:'',method_version:''});
  const [observation, setObservation] = useState({study_id:'',observation_time_hours:'',unit_identifier:'',result:'pass',measurements:'{}',notes:''});
  const [faForm, setFaForm] = useState({case_number:'',product_id:'',lot_id:'',unit_identifier:'',failure_symptom:''});
  const [faEdit, setFaEdit] = useState({case_id:'',failure_mode:'',analysis_method:'',root_cause:'',corrective_action:'',evidence_references:'[]'});

  async function load() {
    const results = await Promise.all([
      api<ICProductRow[]>('/api/ic/products', token),
      api<ICLotRow[]>('/api/ic/lots', token),
      api<OptoTestRow[]>('/api/ic/optocouplers/test-records', token),
      api<OptoStatisticRow[]>('/api/ic/optocouplers/test-records/statistics', token),
      api<OptoIssueStatisticRow[]>('/api/ic/optocouplers/quality/issue-statistics', token),
      api<ReliabilityStudyRow[]>('/api/ic/quality/reliability-studies', token),
      api<FailureCaseRow[]>('/api/ic/quality/failure-cases', token),
    ]);
    setProducts(results[0].filter(x => x.device_family.toLowerCase().includes("opto"))); setLots(results[1]); setRecords(results[2]); setStatistics(results[3]); setIssueStatistics(results[4]); setStudies(results[5]); setFaCases(results[6]);
    setPackageInspections(await api<PackageInspectionRow[]>('/api/ic/quality/package-inspections', token).catch(() => []));
    setPackageProfiles(await api<PackageInspectionProfileRow[]>('/api/ic/quality/package-inspection-profiles', token).catch(() => []));
    setPackageReports(await api<PackageInspectionReportRow[]>('/api/ic/quality/package-inspection-reports', token).catch(() => []));
    const methodRows = await api<ControlledMethodOption[]>('/api/documents', token).catch(() => []);
    setPackageMethods(methodRows.filter(x => x.status === 'active' && /method|procedure|test/i.test(x.document_type + ' ' + x.document_code)));
    setPackageEquipment(await api<Equipment[]>('/api/equipment', token).catch(() => []));
    const reliabilityReportRows = await api<ReliabilityReportRow[]>('/api/ic/quality/reliability-reports', token).catch(() => []);
    setReliabilityReports(reliabilityReportRows);
    const ncRows = await api<Nonconformity[]>('/api/nonconformities', token).catch(() => []);
    setQualityNcs(ncRows);
    const reportRows = await api<OptoReportRow[]>('/api/ic/optocouplers/reports', token).catch(() => []);
    setOptoReports(reportRows);
  }
  useEffect(() => { load().catch(e => setError(e instanceof Error ? e.message : '加载光耦数据失败')); }, [token]);

  async function loadReliabilitySchedule(studyId: string) {
    if (!studyId) { setReliabilitySchedule(null); return; }
    try { setReliabilitySchedule(await api<ReliabilitySchedule>(`/api/ic/quality/reliability-studies/${studyId}/schedule`, token)); }
    catch (e) { setError(e instanceof Error ? e.message : '加载可靠性观察时点失败'); }
  }

  async function createReliabilityReport() {
    if (!reliabilityReportForm.study_id || !reliabilityReportForm.report_code.trim()) { setError('请选择已完成试验并填写报告编号'); return; }
    setBusy(true); setError('');
    try {
      await api(`/api/ic/quality/reliability-studies/${reliabilityReportForm.study_id}/reports`, token, {
        method: 'POST', body: JSON.stringify({ report_code: reliabilityReportForm.report_code.trim() }),
      });
      setReliabilityReportForm(value => ({ ...value, report_code: '' }));
      await load();
      setError('可靠性报告快照已生成；原始观察数据不会随之后的记录变化而覆盖。');
    } catch (e) { setError(e instanceof Error ? e.message : '生成可靠性报告失败'); }
    finally { setBusy(false); }
  }

  async function actOnReliabilityReport(reportId: number, action: 'technical-review' | 'approve') {
    setBusy(true); setError('');
    try {
      await api(`/api/ic/quality/reliability-reports/${reportId}/${action}`, token, { method: 'POST' });
      await load();
      setError(action === 'technical-review' ? '可靠性报告技术审核已完成。' : '可靠性报告已最终批准。');
    } catch (e) { setError(e instanceof Error ? e.message : '可靠性报告审批操作失败'); }
    finally { setBusy(false); }
  }

  async function createReliabilityReportRevision(reportId: number) {
    const reason = window.prompt('请输入本次报告修订原因（必填）');
    if (!reason || reason.trim().length < 5) { setError('修订已取消：请填写至少 5 个字符的修订原因。'); return; }
    setBusy(true); setError('');
    try {
      await api(`/api/ic/quality/reliability-reports/${reportId}/revisions`, token, {
        method: 'POST', body: JSON.stringify({ revision_reason: reason.trim() }),
      });
      await load();
      setError('已创建新的可靠性报告修订草稿；原批准版本保持不变。');
    } catch (e) { setError(e instanceof Error ? e.message : '创建可靠性报告修订失败'); }
    finally { setBusy(false); }
  }

  async function downloadReliabilityReportPdf(row: ReliabilityReportRow) {
    setBusy(true); setError('');
    try {
      const response = await fetch('/api/ic/quality/reliability-reports/' + row.id + '/pdf', {
        headers: { Authorization: 'Bearer ' + token },
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || 'PDF 导出失败 (' + response.status + ')');
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = row.report_code + '-v' + row.version + '.pdf';
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (e) { setError(e instanceof Error ? e.message : '可靠性报告 PDF 导出失败'); }
    finally { setBusy(false); }
  }

  async function submitBatchTests() {
    const rows = batchText.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
    if (!rows.length) { setError('请至少输入一行单颗编号和实测值'); return; }
    const parsed = rows.map((line, index) => {
      const parts = line.split(/[，,\t;]/).map(value => value.trim());
      if (parts.length !== 2 || !parts[0] || !Number.isFinite(Number(parts[1]))) {
        throw new Error(`第 ${index + 1} 行格式错误，应为：单颗编号,实测值`);
      }
      return { unit_identifier: parts[0], measured_value: Number(parts[1]) };
    });
    if (new Set(parsed.map(row => row.unit_identifier)).size !== parsed.length) {
      setError('批量数据中存在重复单颗编号，请检查后再提交'); return;
    }
    setBusy(true); setError('');
    let saved = 0;
    try {
      for (const row of parsed) {
        await api('/api/ic/optocouplers/test-records', token, {
          method: 'POST',
          body: JSON.stringify({
            product_id: Number(test.product_id), lot_id: Number(test.lot_id),
            unit_identifier: row.unit_identifier, parameter_code: test.parameter_code,
            measured_value: row.measured_value, unit: test.unit,
            specification_revision: test.specification_revision,
            method_document_id: Number(test.method_document_id), method_version: test.method_version,
            equipment_id: test.equipment_id ? Number(test.equipment_id) : null,
            test_conditions: test.parameter_code === 'CTR' ? {
              led_forward_current_ma: Number(ctrConditions.led_forward_current_ma),
              collector_emitter_voltage_v: Number(ctrConditions.collector_emitter_voltage_v),
              ambient_temperature_c: Number(ctrConditions.ambient_temperature_c),
            } : {},
          }),
        });
        saved += 1;
      }
      setBatchText('');
      await load();
      setError(`批量录入完成：成功保存 ${saved} 条检测记录。每颗样品均独立保存和审计。`);
    } catch (e) {
      setError(`批量录入中断：已成功保存 ${saved}/${parsed.length} 条。请检查失败原因后，仅补录未成功的样品。原因：${e instanceof Error ? e.message : '未知错误'}`);
      await load().catch(() => undefined);
    } finally { setBusy(false); }
  }

  async function exportTests() {
    setBusy(true); setError('');
    try {
      const response = await fetch('/api/ic/optocouplers/test-records/export.csv', {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) throw new Error('检测记录导出失败 (' + response.status + ')');
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = 'optocoupler-test-records.csv';
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (e) { setError(e instanceof Error ? e.message : '检测记录导出失败'); }
    finally { setBusy(false); }
  }

  function eligibleRetestRecords() {
    const original = records.find(x => x.id === Number(retestForm.original_record_id));
    if (!original) return [];
    return records.filter(x =>
      x.id !== original.id &&
      x.product_id === original.product_id &&
      x.lot_id === original.lot_id &&
      x.unit_identifier === original.unit_identifier &&
      x.parameter_code === original.parameter_code &&
      x.unit === original.unit &&
      new Date(x.measured_at).getTime() >= new Date(original.measured_at).getTime()
    );
  }

  async function loadRetests(originalRecordId: string) {
    setRetestForm(value => ({ ...value, original_record_id: originalRecordId }));
    if (!originalRecordId) { setRetests([]); return; }
    try {
      const rows = await api<OptoRetestRow[]>(`/api/ic/optocouplers/test-records/${originalRecordId}/retests`, token);
      setRetests(rows);
    } catch (e) { setError(e instanceof Error ? e.message : '加载复测历史失败'); }
  }

  async function submitRetestLink() {
    if (!retestForm.original_record_id || !retestForm.retest_test_record_id || !retestForm.reason.trim()) {
      setError('请选择初测不合格记录，并填写复测记录 ID 和复测原因'); return;
    }
    setBusy(true); setError('');
    try {
      await api(`/api/ic/optocouplers/test-records/${retestForm.original_record_id}/retests`, token, {
        method: 'POST',
        body: JSON.stringify({ retest_test_record_id: Number(retestForm.retest_test_record_id), reason: retestForm.reason }),
      });
      const rows = await api<OptoRetestRow[]>(`/api/ic/optocouplers/test-records/${retestForm.original_record_id}/retests`, token);
      setRetests(rows);
      setRetestForm(value => ({ ...value, retest_test_record_id: '', reason: '' }));
      setError('复测关联已保存，初测记录保持不变。');
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : '复测关联失败'); }
    finally { setBusy(false); }
  }

  async function placeLotHold() {
    if (!holdForm.lot_id || !holdForm.nonconformity_id || holdForm.reason.trim().length < 5) { setError('请选择批次、关联未关闭异常，并填写至少 5 个字符的冻结原因'); return; }
    setBusy(true); setError('');
    try {
      await api(`/api/ic/lots/${holdForm.lot_id}/hold`, token, { method: 'POST', body: JSON.stringify({ nonconformity_id: Number(holdForm.nonconformity_id), reason: holdForm.reason.trim() }) });
      setError('批次已进入质量 HOLD，检测录入和测试流程将被阻止。');
      setHoldForm({ lot_id: '', nonconformity_id: '', reason: '' });
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : '批次冻结失败'); }
    finally { setBusy(false); }
  }

  async function releaseLotHold(lotId: number) {
    if (releaseReason.trim().length < 5) { setError('请填写至少 5 个字符的解冻审核依据'); return; }
    setBusy(true); setError('');
    try {
      await api(`/api/ic/lots/${lotId}/release-hold`, token, { method: 'POST', body: JSON.stringify({ reason: releaseReason.trim() }) });
      setReleaseReason('');
      setError('批次 HOLD 已解除，已恢复冻结前的批次状态。');
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : '批次解冻失败'); }
    finally { setBusy(false); }
  }

  async function qualityReleaseLot(lotId: number) {
    if (qualityReleaseReason.trim().length < 5) { setError('请填写至少 5 个字符的最终质量放行依据'); return; }
    setBusy(true); setError('');
    try {
      await api(`/api/ic/lots/${lotId}/quality-release`, token, { method: 'POST', body: JSON.stringify({ reason: qualityReleaseReason.trim() }) });
      setQualityReleaseReason('');
      setError('批次已完成最终质量放行，后续检测录入和测试启动将被锁定。');
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : '最终质量放行失败'); }
    finally { setBusy(false); }
  }

  async function completeManualTesting() {
    if (!completionForm.lot_id || !completionForm.specification_revision.trim()) { setError('请选择批次并填写已批准的规格版本'); return; }
    setBusy(true); setError('');
    try {
      const result = await api<{completed_sample_quantity:number;required_sample_quantity:number;required_parameters:string[]}>(
        `/api/ic/optocouplers/lots/${completionForm.lot_id}/complete-manual-testing`,
        token,
        { method: 'POST', body: JSON.stringify({ specification_revision: completionForm.specification_revision.trim() }) },
      );
      setError(`人工检测完成：完整样本 ${result.completed_sample_quantity}/${result.required_sample_quantity}，参数 ${result.required_parameters.join('、')}。批次已进入待最终质量放行状态。`);
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : '人工检测完成确认失败'); }
    finally { setBusy(false); }
  }

  async function createOptoReport() {
    if (!reportForm.report_code.trim() || !reportForm.lot_id || !reportForm.specification_revision.trim()) {
      setError('请填写报告编号、批次和已批准规格版本'); return;
    }
    setBusy(true); setError('');
    try {
      await api('/api/ic/optocouplers/reports', token, {
        method: 'POST',
        body: JSON.stringify({
          report_code: reportForm.report_code.trim(),
          lot_id: Number(reportForm.lot_id),
          specification_revision: reportForm.specification_revision.trim(),
        }),
      });
      setReportForm({ report_code: '', lot_id: '', specification_revision: '' });
      await load();
      setError('报告快照已创建，等待独立技术审核和最终批准。');
    } catch (e) { setError(e instanceof Error ? e.message : '创建光耦检测报告失败'); }
    finally { setBusy(false); }
  }

  async function actOnOptoReport(reportId: number, action: 'technical-review' | 'approve') {
    setBusy(true); setError('');
    try {
      await api(`/api/ic/optocouplers/reports/${reportId}/${action}`, token, { method: 'POST' });
      await load();
      setError(action === 'approve' ? '报告已正式批准。' : '技术审核已完成，等待独立批准。');
    } catch (e) { setError(e instanceof Error ? e.message : '报告流程操作失败'); }
    finally { setBusy(false); }
  }

  async function downloadOptoReport(reportId: number, reportCode: string, version: number) {
    setBusy(true); setError('');
    try {
      const response = await fetch(`/api/ic/optocouplers/reports/${reportId}/pdf`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail ?? `PDF 导出失败 (${response.status})`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = `${reportCode}-v${version}.pdf`;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (e) { setError(e instanceof Error ? e.message : 'PDF 导出失败'); }
    finally { setBusy(false); }
  }

  async function reviseOptoReport(reportId: number) {
    const reason = window.prompt('请输入报告修订原因（至少 5 个字符）');
    if (!reason || reason.trim().length < 5) return;
    setBusy(true); setError('');
    try {
      await api(`/api/ic/optocouplers/reports/${reportId}/revisions`, token, {
        method: 'POST', body: JSON.stringify({ revision_reason: reason.trim() }),
      });
      await load();
      setError('已创建新的报告修订版，原已批准版本仍保留。');
    } catch (e) { setError(e instanceof Error ? e.message : '创建报告修订版失败'); }
    finally { setBusy(false); }
  }

  async function loadFaAttachments(caseId: string) {
    if (!caseId) { setFaAttachments([]); return; }
    setFaAttachments(await api<FAAttachmentRow[]>('/api/ic/quality/failure-cases/' + caseId + '/attachments', token));
  }

  async function uploadFaAttachment() {
    if (!faEdit.case_id || !faUploadFile) return;
    if (faUploadFile.size > 20 * 1024 * 1024) { setError('附件不能超过 20 MB'); return; }
    setBusy(true); setError('');
    try {
      const form = new FormData();
      form.append('upload', faUploadFile);
      const response = await fetch('/api/ic/quality/failure-cases/' + faEdit.case_id + '/attachments', {
        method: 'POST',
        headers: { Authorization: 'Bearer ' + token },
        body: form,
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || '附件上传失败 (' + response.status + ')');
      }
      setFaUploadFile(null);
      const picker = document.getElementById('fa-evidence-file') as HTMLInputElement | null;
      if (picker) picker.value = '';
      await loadFaAttachments(faEdit.case_id);
      await load();
      setError('证据附件已上传并完成 SHA-256 登记。');
    } catch (e) { setError(e instanceof Error ? e.message : '附件上传失败'); }
    finally { setBusy(false); }
  }

  async function downloadFaAttachment(item: FAAttachmentRow) {
    setBusy(true); setError('');
    try {
      const response = await fetch('/api/ic/quality/failure-cases/' + item.case_id + '/attachments/' + item.id + '/download', {
        headers: { Authorization: 'Bearer ' + token },
      });
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail || '附件下载失败 (' + response.status + ')');
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement('a');
      anchor.href = url;
      anchor.download = item.original_filename;
      anchor.click();
      URL.revokeObjectURL(url);
    } catch (e) { setError(e instanceof Error ? e.message : '附件下载失败'); }
    finally { setBusy(false); }
  }

  async function createPackageProfile() {
    let items: PackageInspectionProfileRow['inspection_items'];
    try { items = JSON.parse(packageProfileForm.inspection_items); if (!Array.isArray(items) || items.length===0) throw new Error(); }
    catch { setError('检查项目必须是有效的非空 JSON 数组'); return; }
    setBusy(true); setError('');
    try {
      await api('/api/ic/quality/package-inspection-profiles', token, {method:'POST',body:JSON.stringify({...packageProfileForm,inspection_items:items})});
      await load(); setError('封装检查标准草稿已建立，需由另一名有批准权限的人员批准后才能生效。');
    } catch(e) { setError(e instanceof Error ? e.message : '创建封装检查标准失败'); }
    finally { setBusy(false); }
  }

  async function approvePackageProfile(id:number) {
    setBusy(true); setError('');
    try { await api('/api/ic/quality/package-inspection-profiles/'+id+'/approve',token,{method:'POST'}); await load(); setError('封装检查标准已批准并生效，旧的同代码有效版本已转为 superseded。'); }
    catch(e) { setError(e instanceof Error ? e.message : '批准封装检查标准失败'); }
    finally { setBusy(false); }
  }


  async function createPackageInspectionReport() {
    if (!packageReportForm.report_code.trim() || !packageReportForm.lot_id) { setError('请填写封装检查报告编号并选择批次'); return; }
    setBusy(true); setError('');
    try {
      await api('/api/ic/quality/package-inspection-reports', token, {method:'POST',body:JSON.stringify({report_code:packageReportForm.report_code.trim(),lot_id:Number(packageReportForm.lot_id)})});
      setPackageReportForm(v=>({...v,report_code:''})); await load();
      setError('封装检查报告快照已生成，后续原始记录变化不会覆盖该报告。');
    } catch(e) { setError(e instanceof Error ? e.message : '生成封装检查报告失败'); }
    finally { setBusy(false); }
  }

  async function actOnPackageReport(reportId:number, action:'technical-review'|'approve') {
    setBusy(true); setError('');
    try { await api('/api/ic/quality/package-inspection-reports/'+reportId+'/'+action,token,{method:'POST'}); await load(); setError(action==='technical-review'?'封装检查报告技术审核已完成。':'封装检查报告已最终批准。'); }
    catch(e) { setError(e instanceof Error ? e.message : '封装检查报告审批失败'); }
    finally { setBusy(false); }
  }

  async function createPackageReportRevision(row:PackageInspectionReportRow) {
    const reason = window.prompt('请填写本次报告修订原因（至少 10 个字符）');
    if (!reason?.trim() || reason.trim().length < 10) return;
    setBusy(true); setError('');
    try {
      await api<PackageInspectionReportRow>('/api/ic/quality/package-inspection-reports/'+row.id+'/revision',token,{
        method:'POST',body:JSON.stringify({revision_reason:reason.trim()}),
      });
      await load();
      setError('已建立新的报告修订草稿；原已批准版本保持不变，新版本须重新完成技术审核和最终批准。');
    } catch(e) { setError(e instanceof Error ? e.message : '创建报告修订版失败'); }
    finally { setBusy(false); }
  }

  async function downloadPackageReportPdf(row:PackageInspectionReportRow) {
    setBusy(true); setError('');
    try {
      const response=await fetch('/api/ic/quality/package-inspection-reports/'+row.id+'/pdf',{headers:{Authorization:'Bearer '+token}});
      if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(body.detail||'PDF 导出失败 ('+response.status+')');}
      const blob=await response.blob(); const url=URL.createObjectURL(blob); const anchor=document.createElement('a');
      anchor.href=url; anchor.download=row.report_code+'-v'+row.version+'.pdf'; anchor.click(); URL.revokeObjectURL(url);
    } catch(e) { setError(e instanceof Error ? e.message : '封装检查报告 PDF 导出失败'); }
    finally { setBusy(false); }
  }

  async function createPackageInspection() {
    if (!packageForm.product_id || !packageForm.lot_id || !packageForm.profile_id || !packageForm.method_document_id || !packageForm.method_version.trim()) {
      setError('请完整选择产品、批次、受控方法和方法版本'); return;
    }
    let inspectionData: Record<string, unknown>;
    try { inspectionData = JSON.parse(packageForm.inspection_data); if (!inspectionData || Array.isArray(inspectionData) || typeof inspectionData !== 'object') throw new Error(); }
    catch { setError('检查数据必须是有效的 JSON 对象'); return; }
    if (packageForm.result === 'fail') {
      if (!packageForm.defect_code.trim()) { setError('FAIL 必须填写缺陷代码'); return; }
      if (!packageForm.evidence_reference.trim() && Object.keys(inspectionData).length === 0) {
        setError('FAIL 必须提供证据引用或非空结构化检查数据'); return;
      }
    }
    setBusy(true); setError('');
    try {
      await api('/api/ic/quality/package-inspections', token, { method: 'POST', body: JSON.stringify({
        product_id:Number(packageForm.product_id), lot_id:Number(packageForm.lot_id),
        unit_identifier:packageForm.unit_identifier, package_type:packageForm.package_type,
        inspection_item:packageForm.inspection_item, result:packageForm.result,
        defect_code:packageForm.defect_code || null, evidence_reference:packageForm.evidence_reference || null,
        inspection_data:inspectionData, profile_id:Number(packageForm.profile_id), method_document_id:Number(packageForm.method_document_id),
        method_version:packageForm.method_version, equipment_id:packageForm.equipment_id ? Number(packageForm.equipment_id) : null,
      })});
      setPackageForm(v=>({...v,unit_identifier:'',defect_code:'',evidence_reference:'',inspection_data:'{}'}));
      await load();
      setError(packageForm.result==='fail'?'封装检查 FAIL 已记录；系统已自动创建不符合项并隔离批次。':'封装检查记录已保存。');
    } catch(e) { setError(e instanceof Error ? e.message : '保存封装检查失败'); }
    finally { setBusy(false); }
  }

  async function submit(path: string, body: Record<string, unknown>, method = 'POST') {
    setBusy(true); setError('');
    try { await api(path, token, { method, body: JSON.stringify(body) }); await load(); setTab('overview'); }
    catch (e) { setError(e instanceof Error ? e.message : '提交失败'); }
    finally { setBusy(false); }
  }
  return <div className="opto-workspace">
    <div className="opto-tabs">
      {(['overview','retest','product','lot','spec','test','package','packageProfiles','reliability','fa','reports'] as const).map(key => <button key={key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>{({overview:'业务总览',retest:'异常复测',product:'产品建档',lot:'批次登记',spec:'规格版本',test:'单颗检测',package:'封装检查',packageProfiles:'封装标准库',reliability:'可靠性试验',fa:'失效分析 FA',reports:'检测报告'})[key]}</button>)}
    </div>
    {error && <div className="error-banner" role="alert">{error}<button onClick={() => setError('')}>关闭</button></div>}
    {tab === 'reports' && <article className="panel opto-form">
      <h2>光耦正式检测报告</h2>
      <p className="muted">报告内容以生成时的产品、批次、批准规格、单颗检测原始记录、CTR 条件、方法版本和设备信息形成快照。编制、技术审核和最终批准必须由不同人员完成。批准后如需修订，创建新版本，不覆盖旧报告。</p>
      {canCreateReport && <><div className="form-grid">
        <label>报告编号<input value={reportForm.report_code} onChange={e=>setReportForm({...reportForm,report_code:e.target.value})} placeholder="例如 OPTO-TR-2026-0001"/></label>
        <label>检测批次<select value={reportForm.lot_id} onChange={e=>setReportForm({...reportForm,lot_id:e.target.value})}><option value="">请选择已完成检测批次</option>{lots.filter(x=>['tested','released'].includes(x.status)).map(x=><option key={x.id} value={x.id}>{x.lot_number} · {label(x.status)}</option>)}</select></label>
        <label>批准规格版本<input value={reportForm.specification_revision} onChange={e=>setReportForm({...reportForm,specification_revision:e.target.value})} placeholder="例如 A"/></label>
      </div><button className="primary" disabled={busy || !reportForm.report_code.trim() || !reportForm.lot_id || !reportForm.specification_revision.trim()} onClick={createOptoReport}>生成报告快照</button></>}
      <h3 style={{marginTop:24}}>报告版本台账</h3>
      <DataTable columns={['报告编号','版本','批次','规格版本','记录数','PASS / FAIL','状态','创建时间']} rows={optoReports.map(x=>[x.report_code,`v${x.version}`,x.content?.lot?.lot_number ?? String(x.lot_id),x.specification_revision,String(x.content?.summary?.total ?? 0),`${x.content?.summary?.pass ?? 0} / ${x.content?.summary?.fail ?? 0}`,label(x.status),new Date(x.created_at).toLocaleString()])} empty="暂无光耦检测报告"/>
      <div className="stack-list" style={{marginTop:16}}>
        {optoReports.map(x=><div className="form-grid" key={x.id} style={{alignItems:'center',padding:'10px 0',borderBottom:'1px solid var(--line)'}}>
          <div><b>{x.report_code} · v{x.version}</b><div className="muted small">编制人 #{x.created_by} · 技术审核人 #{x.technical_reviewed_by ?? '—'} · 批准人 #{x.approved_by ?? '—'}</div>{x.revision_reason && <div className="muted small">修订原因：{x.revision_reason}</div>}</div>
          {canReviewReport && x.status==='draft' && <button className="secondary" disabled={busy} onClick={()=>actOnOptoReport(x.id,'technical-review')}>技术审核</button>}
          {canApproveReport && x.status==='technical_reviewed' && <button className="primary" disabled={busy} onClick={()=>actOnOptoReport(x.id,'approve')}>最终批准</button>}
          {canCreateReport && x.status==='approved' && <button className="secondary" disabled={busy} onClick={()=>reviseOptoReport(x.id)}>创建修订版</button>}
          <button className="secondary" disabled={busy || x.status!=='approved'} onClick={()=>downloadOptoReport(x.id,x.report_code,x.version)}>{x.status==='approved'?'导出正式 PDF':'批准后导出 PDF'}</button>
        </div>)}
      </div>
    </article>}
    {tab === 'retest' && <article className="panel opto-form">
      <h2>异常复测管理</h2>
      <p className="muted">先在「单颗检测」中按原产品、批次、单颗编号、参数和规格版本录入一条新的复测测量记录，再在这里关联。原始不合格记录不会被覆盖；若产品规格已换版，复测可使用当前批准版本，系统保留两个版本供审核比较。</p>
      <div className="form-grid">
        <label className="wide">初测不合格记录<select value={retestForm.original_record_id} onChange={e=>loadRetests(e.target.value)}><option value="">请选择不合格记录</option>{records.filter(x=>x.verdict==='fail').map(x=><option key={x.id} value={x.id}>记录 #{x.id} · 批次 {x.lot_id} · {x.unit_identifier} · {x.parameter_code} · {x.measured_value} {x.unit} · 规格 {x.specification_revision}</option>)}</select></label>
        <label>复测测量记录<select value={retestForm.retest_test_record_id} onChange={e=>setRetestForm({...retestForm,retest_test_record_id:e.target.value})}><option value="">请选择已录入的复测记录</option>{eligibleRetestRecords().map(x=><option key={x.id} value={x.id}>记录 #{x.id} · {x.measured_at ? new Date(x.measured_at).toLocaleString() : ''} · {x.measured_value} {x.unit} · 规格 {x.specification_revision} · {x.verdict.toUpperCase()}</option>)}</select></label>
        <label className="wide">复测原因<textarea rows={3} value={retestForm.reason} onChange={e=>setRetestForm({...retestForm,reason:e.target.value})} placeholder="例如：设备/夹具检查后按受控方法重新测量，记录偏差调查依据"/></label>
      </div>
      <button className="primary" disabled={!canExecute || busy || !retestForm.original_record_id || !retestForm.retest_test_record_id || retestForm.reason.trim().length<3} onClick={submitRetestLink}>保存复测关联</button>
      {!canExecute && <p className="muted">当前账号没有检测执行权限，不能建立复测关联。</p>}
      <h3>复测历史</h3>
      <DataTable columns={['关联 ID','复测记录 ID','复测判定','复测值','规格版本','复测原因','关联时间']} rows={retests.map(x => { const r=records.find(v=>v.id===x.retest_test_record_id); return [String(x.id),String(x.retest_test_record_id),r?.verdict ? label(r.verdict) : '记录待刷新',r ? String(r.measured_value)+' '+r.unit : '—',r?.specification_revision ?? '—',x.reason,new Date(x.created_at).toLocaleString()]; })} empty="请选择一条初测不合格记录查看复测历史" />
    </article>}
    {tab === 'overview' && <>
      <div className="stats-grid opto-stats"><article className="stat-card"><p>光耦型号</p><strong>{products.length}</strong></article><article className="stat-card"><p>检测批次</p><strong>{lots.length}</strong></article><article className="stat-card"><p>单颗检测记录</p><strong>{records.length}</strong></article><article className="stat-card"><p>检测不合格</p><strong>{records.filter(x => x.verdict === 'fail').length}</strong></article></div>
      <article className="panel opto-panel"><div className="panel-head"><div><h2>质量异常与复测效果</h2><p>按产品批次和参数统计；复测合格率仅基于已关联复测记录，不代表初测良率</p></div></div><DataTable columns={['批次 ID','参数','检测数','初测 FAIL','异常单','未关闭异常','复测数','复测 PASS','复测合格率']} rows={issueStatistics.map(x=>[String(x.lot_id),x.parameter_code,String(x.total_count),String(x.fail_count),String(x.issue_count),String(x.open_issue_count),String(x.retest_count),String(x.retest_pass_count),x.retest_pass_rate===null?'—':x.retest_pass_rate.toFixed(2)+'%'])} empty="暂无异常或复测统计数据" /></article>
      <article className="panel"><div className="panel-head"><div><h2>光耦产品档案</h2><p>产品型号与封装信息</p></div></div><DataTable columns={['型号编码','产品名称','产品族','封装','生命周期']} rows={products.map(x => [x.product_code,x.product_name,x.device_family,x.package_type ?? '—',label(x.lifecycle_status)])} empty="暂无光耦型号，请先进行产品建档" /></article>
      <article className="panel opto-panel"><div className="panel-head"><div><h2>批次参数质量统计</h2><p>按批次、参数、规格版本分组；良率仅基于已录入的单项检测记录计算，不等同于整批最终良率</p></div></div><DataTable columns={['批次 ID','参数','规格版本','记录数','PASS','FAIL','低于限值','限值内','高于限值','单项通过率','均值','最小值','最大值','单位']} rows={statistics.map(x => [String(x.lot_id),x.parameter_code,x.specification_revision,String(x.total_count),String(x.pass_count),String(x.fail_count),String(x.below_limit_count),String(x.within_limit_count),String(x.above_limit_count),x.yield_percent.toFixed(2)+'%',Number(x.mean_value).toFixed(4),Number(x.min_value).toFixed(4),Number(x.max_value).toFixed(4),x.unit])} empty="暂无足够的检测数据用于统计" /></article>
      <article className="panel opto-panel"><div className="panel-head"><div><h2>最近单颗检测</h2><p>依据产品规格修订版保存检测限值</p></div></div><DataTable columns={['记录 ID','批次 ID','单颗编号','参数','实测值','单位','规格版本','判定']} rows={records.slice(0,20).map(x => [String(x.id),String(x.lot_id),x.unit_identifier,x.parameter_code,String(x.measured_value),x.unit,x.specification_revision,label(x.verdict)])} empty="暂无检测记录" /></article>
    </>}
    {tab === 'product' && <article className="panel opto-form"><h2>光耦产品建档</h2><p className="muted">先建立产品型号，再登记生产批次和规格版本。</p><div className="form-grid">
      <label>产品型号编码<input value={product.product_code} onChange={e=>setProduct({...product,product_code:e.target.value})}/></label><label>产品名称<input value={product.product_name} onChange={e=>setProduct({...product,product_name:e.target.value})}/></label><label>产品族<input value={product.device_family} onChange={e=>setProduct({...product,device_family:e.target.value})}/></label><label>封装类型<input value={product.package_type} onChange={e=>setProduct({...product,package_type:e.target.value})}/></label>
    </div><button className="primary" disabled={!canManage || busy || !product.product_code || !product.product_name} onClick={()=>submit('/api/ic/products',{...product,lifecycle_status:'production'})}>保存产品</button>{!canManage && <p className="muted">当前账号没有产品管理权限。</p>}</article>}
    {tab === 'lot' && <div className="dashboard-grid">
      <article className="panel opto-form"><h2>光耦批次登记</h2><div className="form-grid">
        <label>产品型号<select value={lot.product_id} onChange={e=>setLot({...lot,product_id:e.target.value})}><option value="">请选择产品</option>{products.map(x=><option key={x.id} value={x.id}>{x.product_code} — {x.product_name}</option>)}</select></label><label>批次号<input value={lot.lot_number} onChange={e=>setLot({...lot,lot_number:e.target.value})}/></label><label>数量<input type="number" min="1" value={lot.quantity} onChange={e=>setLot({...lot,quantity:e.target.value})}/></label><label>样品阶段<select value={lot.sample_stage} onChange={e=>setLot({...lot,sample_stage:e.target.value})}><option value="package">封装成品</option><option value="engineering_sample">工程样品</option><option value="production_sample">量产样品</option><option value="wafer">晶圆</option></select></label>
      </div><button className="primary" disabled={!canManage || busy || !lot.product_id || !lot.lot_number} onClick={()=>submit('/api/ic/lots',{...lot,product_id:Number(lot.product_id),quantity:Number(lot.quantity),traceability_data:{}})}>登记批次</button></article>
      <article className="panel opto-form"><h2>批次质量冻结 / 解冻</h2><p className="muted">冻结必须关联本批次未关闭的光耦质量异常。解冻必须先关闭关联异常，并由不同于异常创建人和关闭人的质量负责人批准。</p>
        <div className="form-grid">
          <label>待冻结批次<select value={holdForm.lot_id} onChange={e=>setHoldForm({...holdForm,lot_id:e.target.value,nonconformity_id:''})}><option value="">请选择批次</option>{lots.filter(x=>x.status!=='hold').map(x=><option key={x.id} value={x.id}>{x.lot_number} · {label(x.status)}</option>)}</select></label>
          <label>关联未关闭异常<select value={holdForm.nonconformity_id} onChange={e=>setHoldForm({...holdForm,nonconformity_id:e.target.value})}><option value="">请选择异常单</option>{qualityNcs.filter(n=>n.status!=='closed' && n.optocoupler_test_record_id && records.some(r=>r.id===n.optocoupler_test_record_id && r.lot_id===Number(holdForm.lot_id))).map(n=><option key={n.id} value={n.id}>{n.nc_code} · {n.title}</option>)}</select></label>
          <label className="wide">冻结原因<textarea rows={2} value={holdForm.reason} onChange={e=>setHoldForm({...holdForm,reason:e.target.value})} placeholder="说明风险、隔离范围、批次数量和影响评估"/></label>
        </div>
        <button className="primary" disabled={!canManageQuality || busy || !holdForm.lot_id || !holdForm.nonconformity_id || holdForm.reason.trim().length<5} onClick={placeLotHold}>执行批次 HOLD</button>
        {!canManageQuality && <p className="muted">需要质量异常管理权限才能冻结或解冻批次。</p>}
        <h3>批次状态与解冻</h3>
        <DataTable columns={['批次号','状态','冻结关联异常','冻结原因','冻结时间','最终放行时间','最终放行依据']} rows={lots.map(x=>[x.lot_number,label(x.status),x.status==='hold' ? (qualityNcs.find(n=>n.id===Number(x.hold_nc_id))?.nc_code ?? '已关联异常') : '—',x.status==='hold' ? (x.hold_reason ?? '—') : '—',x.status==='hold' && x.held_at ? new Date(x.held_at).toLocaleString() : '—',x.quality_released_at ? new Date(x.quality_released_at).toLocaleString() : '—',x.quality_release_reason ?? '—'])} empty="暂无批次"/>
        {lots.filter(x=>x.status==='hold').map(x=><div className="form-grid" key={x.id} style={{marginTop:12}}><label>解冻批次 {x.lot_number}<input value={releaseReason} onChange={e=>setReleaseReason(e.target.value)} placeholder="填写质量审核依据"/></label><button className="secondary" disabled={!canManageQuality || busy || releaseReason.trim().length<5} onClick={()=>releaseLotHold(x.id)}>审核解冻</button></div>)}
        <h3>人工检测完成确认</h3><p className="muted">系统按已批准规格中的必测参数和最小样本数核对每颗样品的完整记录。此步骤仅把批次标记为已检测，不代替质量放行。</p><div className="form-grid"><label>待完成批次<select value={completionForm.lot_id} onChange={e=>setCompletionForm({...completionForm,lot_id:e.target.value})}><option value="">请选择批次</option>{lots.filter(x=>['received','in_testing','tested'].includes(x.status)).map(x=><option key={x.id} value={x.id}>{x.lot_number} · {label(x.status)}</option>)}</select></label><label>已批准规格版本<input value={completionForm.specification_revision} onChange={e=>setCompletionForm({...completionForm,specification_revision:e.target.value})}/></label></div><button className="secondary" disabled={!canExecute || busy || !completionForm.lot_id || !completionForm.specification_revision.trim()} onClick={completeManualTesting}>核对记录并完成检测</button><h3>最终质量放行</h3>
        <p className="muted">仅允许已完成检测、无未关闭异常且所有 FAIL 均有已关闭异常记录的批次放行。审批人必须独立于关联异常的创建人和关闭人。</p>
        {lots.filter(x=>x.status==='tested').map(x=><div className="form-grid" key={x.id} style={{marginTop:12}}><label>放行批次 {x.lot_number}<input value={qualityReleaseReason} onChange={e=>setQualityReleaseReason(e.target.value)} placeholder="填写最终放行依据、风险评估和授权信息"/></label><button className="primary" disabled={!canManageQuality || busy || qualityReleaseReason.trim().length<5} onClick={()=>qualityReleaseLot(x.id)}>最终质量放行</button></div>)}
      </article>
    </div>}
    {tab === 'spec' && <article className="panel opto-form"><h2>产品规格版本</h2><p className="muted">规格版本一经创建不可覆盖。请按已批准的产品规格、客户要求和受控方法录入判定限值；不要直接套用示例值。</p><div className="form-grid"><label>产品型号<select value={spec.product_id} onChange={e=>setSpec({...spec,product_id:e.target.value})}><option value="">请选择产品</option>{products.map(x=><option key={x.id} value={x.id}>{x.product_code}</option>)}</select></label><label>规格修订号<input value={spec.specification_revision} onChange={e=>setSpec({...spec,specification_revision:e.target.value})}/></label><label className="wide">判定限值 JSON<textarea rows={5} value={spec.acceptance_limits} onChange={e=>setSpec({...spec,acceptance_limits:e.target.value})}/></label><label>必测参数（逗号分隔）<input value={spec.required_test_parameters} onChange={e=>setSpec({...spec,required_test_parameters:e.target.value})} placeholder="CTR,VF,ICEO"/></label><label>最小完整样本数<input type="number" min="1" value={spec.required_sample_quantity} onChange={e=>setSpec({...spec,required_sample_quantity:e.target.value})}/></label></div><button className="primary" disabled={!canManage || busy || !spec.product_id || !spec.required_test_parameters.trim() || Number(spec.required_sample_quantity)<1} onClick={()=>{try{submit('/api/ic/optocouplers/'+spec.product_id+'/specification',{specification_revision:spec.specification_revision,acceptance_limits:JSON.parse(spec.acceptance_limits),required_test_parameters:spec.required_test_parameters.split(',').map(x=>x.trim().toUpperCase()).filter(Boolean),required_sample_quantity:Number(spec.required_sample_quantity)},'PUT');}catch{setError('判定限值 JSON 格式错误');}}}>创建规格修订版</button><button className="secondary" disabled={!canApproveSpec || busy || !spec.product_id || !spec.specification_revision} onClick={()=>submit('/api/ic/optocouplers/'+spec.product_id+'/specification/'+encodeURIComponent(spec.specification_revision)+'/approve',{})}>质量负责人批准该版本</button>{!canApproveSpec && <p className="muted">需由具有规格批准权限的质量负责人完成批准。</p>}</article>}
    {tab === 'test' && <article className="panel opto-form"><h2>光耦单颗检测录入</h2><p className="muted">系统根据指定产品规格版本自动取得限值并判定，检测人员不能自行修改限值。</p><div className="form-grid">
      <label>产品型号<select value={test.product_id} onChange={e=>setTest({...test,product_id:e.target.value,lot_id:''})}><option value="">请选择产品</option>{products.map(x=><option key={x.id} value={x.id}>{x.product_code}</option>)}</select></label><label>批次<select value={test.lot_id} onChange={e=>setTest({...test,lot_id:e.target.value})}><option value="">请选择批次</option>{lots.filter(x=>x.product_id===Number(test.product_id)).map(x=><option key={x.id} value={x.id}>{x.lot_number}</option>)}</select></label><label>单颗编号<input value={test.unit_identifier} onChange={e=>setTest({...test,unit_identifier:e.target.value})}/></label><label>检测参数<select value={test.parameter_code} onChange={e=>setTest({...test,parameter_code:e.target.value,unit:e.target.value==='CTR'?'%':e.target.value==='VF'?'V':e.target.value==='ICEO'?'µA':e.target.value==='VCE_SAT'?'V':e.target.value==='TR'||e.target.value==='TF'?'µs':''})}><option value="CTR">CTR 电流传输比</option><option value="VF">VF 正向电压</option><option value="ICEO">ICEO 暗电流</option><option value="VCE_SAT">VCE(sat) 饱和电压</option><option value="TR">TR 上升时间</option><option value="TF">TF 下降时间</option><option value="CMTI">CMTI 共模瞬态抗扰度</option><option value="IR_ISO">绝缘电阻</option><option value="CIO">输入输出电容</option></select></label><label>实测值<input type="number" step="any" value={test.measured_value} onChange={e=>setTest({...test,measured_value:e.target.value})}/></label><label>单位<input value={test.unit} onChange={e=>setTest({...test,unit:e.target.value})}/></label><label>规格修订号<input value={test.specification_revision} onChange={e=>setTest({...test,specification_revision:e.target.value})}/></label><label>受控方法文件 ID<input type="number" value={test.method_document_id} onChange={e=>setTest({...test,method_document_id:e.target.value})}/></label><label>方法版本<input value={test.method_version} onChange={e=>setTest({...test,method_version:e.target.value})}/></label><label>设备 ID（可选）<input type="number" value={test.equipment_id} onChange={e=>setTest({...test,equipment_id:e.target.value})}/></label>
    </div>{test.parameter_code==='CTR' && <section className="wide"><h3>CTR 测试条件（必填）</h3><p className="muted">请按已批准检测方法填写，不要直接使用默认值作为实际条件。</p><div className="form-grid"><label>LED 正向电流 IF（mA）<input type="number" min="0.000001" step="any" value={ctrConditions.led_forward_current_ma} onChange={e=>setCtrConditions({...ctrConditions,led_forward_current_ma:e.target.value})}/></label><label>集电极-发射极电压 VCE（V）<input type="number" min="0.000001" step="any" value={ctrConditions.collector_emitter_voltage_v} onChange={e=>setCtrConditions({...ctrConditions,collector_emitter_voltage_v:e.target.value})}/></label><label>环境温度（°C）<input type="number" step="any" value={ctrConditions.ambient_temperature_c} onChange={e=>setCtrConditions({...ctrConditions,ambient_temperature_c:e.target.value})}/></label></div></section>}<section className="wide batch-entry"><h3>批量录入（每行：单颗编号,实测值）</h3><p className="muted">使用当前产品、批次、参数、单位、规格版本、方法和设备设置；每颗样品分别提交，若中途失败会显示已保存数量。</p><textarea rows={5} placeholder={'U001,102.5\
U002,98.7\
U003,105.1'} value={batchText} onChange={e=>setBatchText(e.target.value)} /><button type="button" className="secondary" disabled={!canExecute || busy || !test.product_id || !test.lot_id || !test.method_document_id || !test.method_version || !test.specification_revision || (test.parameter_code==='CTR' && Object.values(ctrConditions).some(v=>v.trim()==='' || !Number.isFinite(Number(v))))} onClick={()=>{submitBatchTests().catch(e=>setError(e instanceof Error ? e.message : '批量数据格式错误'));}}>批量提交检测数据</button></section><button className="primary" disabled={!canExecute || busy || !test.product_id || !test.lot_id || !test.unit_identifier || !test.method_document_id || !test.method_version || !test.measured_value || (test.parameter_code==='CTR' && Object.values(ctrConditions).some(v=>v.trim()==='' || !Number.isFinite(Number(v))))} onClick={()=>submit('/api/ic/optocouplers/test-records',{product_id:Number(test.product_id),lot_id:Number(test.lot_id),unit_identifier:test.unit_identifier,parameter_code:test.parameter_code,measured_value:Number(test.measured_value),unit:test.unit,specification_revision:test.specification_revision,method_document_id:Number(test.method_document_id),method_version:test.method_version,equipment_id:test.equipment_id?Number(test.equipment_id):null,test_conditions:test.parameter_code==='CTR'?{led_forward_current_ma:Number(ctrConditions.led_forward_current_ma),collector_emitter_voltage_v:Number(ctrConditions.collector_emitter_voltage_v),ambient_temperature_c:Number(ctrConditions.ambient_temperature_c)}:{}})}>提交检测结果</button><button type="button" className="secondary" disabled={busy} onClick={exportTests}>导出检测 CSV</button></article>}

    {tab === 'reliability' && <>
      <article className="panel opto-form"><h2>新建可靠性试验</h2><p className="muted">记录受控标准、样品数量、应力条件、计划时长及试验设备。开始试验前系统校验人员授权、方法版本和设备状态。</p><div className="form-grid">
        <label>试验编号<input value={studyForm.study_number} onChange={e=>setStudyForm({...studyForm,study_number:e.target.value})}/></label>
        <label>产品型号<select value={studyForm.product_id} onChange={e=>setStudyForm({...studyForm,product_id:e.target.value,lot_id:''})}><option value="">请选择</option>{products.map(x=><option key={x.id} value={x.id}>{x.product_code}</option>)}</select></label>
        <label>生产批次<select value={studyForm.lot_id} onChange={e=>setStudyForm({...studyForm,lot_id:e.target.value})}><option value="">请选择</option>{lots.filter(x=>x.product_id===Number(studyForm.product_id)).map(x=><option key={x.id} value={x.id}>{x.lot_number}</option>)}</select></label>
        <label>试验类型<select value={studyForm.test_type} onChange={e=>setStudyForm({...studyForm,test_type:e.target.value})}><option value="temperature_cycle">温度循环</option><option value="high_temperature_storage">高温储存</option><option value="damp_heat">高温高湿</option><option value="operating_life">工作寿命</option><option value="other">其他</option></select></label>
        <label>受控标准 / 方法<input value={studyForm.test_standard} onChange={e=>setStudyForm({...studyForm,test_standard:e.target.value})}/></label>
        <label>样品数量<input type="number" min="1" value={studyForm.sample_quantity} onChange={e=>setStudyForm({...studyForm,sample_quantity:e.target.value})}/></label>
        <label>计划时长（小时）<input type="number" min="0.1" step="any" value={studyForm.planned_duration_hours} onChange={e=>setStudyForm({...studyForm,planned_duration_hours:e.target.value})}/></label>
        <label>计划观察时点（小时，逗号分隔）<input value={studyForm.planned_observation_hours} onChange={e=>setStudyForm({...studyForm,planned_observation_hours:e.target.value})} placeholder="例如 24, 72, 100"/></label>
        <label>设备 ID<input type="number" value={studyForm.equipment_id} onChange={e=>setStudyForm({...studyForm,equipment_id:e.target.value})}/></label>
        <label>受控方法文件 ID<input type="number" value={studyForm.method_document_id} onChange={e=>setStudyForm({...studyForm,method_document_id:e.target.value})}/></label>
        <label>方法版本<input value={studyForm.method_version} onChange={e=>setStudyForm({...studyForm,method_version:e.target.value})}/></label>
        <label className="wide">应力条件 JSON<textarea rows={3} value={studyForm.stress_conditions} onChange={e=>setStudyForm({...studyForm,stress_conditions:e.target.value})}/></label>
      </div><button className="primary" disabled={!canManage || busy || !studyForm.study_number || !studyForm.product_id || !studyForm.lot_id || !studyForm.method_document_id || !studyForm.method_version} onClick={()=>{try{submit('/api/ic/quality/reliability-studies',{...studyForm,product_id:Number(studyForm.product_id),lot_id:Number(studyForm.lot_id),sample_quantity:Number(studyForm.sample_quantity),planned_duration_hours:Number(studyForm.planned_duration_hours),planned_observation_hours:studyForm.planned_observation_hours.split(/[,，\\s]+/).filter(Boolean).map(Number),equipment_id:studyForm.equipment_id?Number(studyForm.equipment_id):null,method_document_id:Number(studyForm.method_document_id),stress_conditions:JSON.parse(studyForm.stress_conditions)});}catch{setError('应力条件 JSON 格式错误');}}}>创建试验计划</button></article>
      <article className="panel opto-form"><h2>可靠性试验观察记录</h2><div className="form-grid">
        <label>试验计划<select value={observation.study_id} onChange={e=>{setObservation({...observation,study_id:e.target.value});loadReliabilitySchedule(e.target.value);}}> <option value="">请选择进行中的试验</option>{studies.filter(x=>x.status==='in_progress').map(x=><option key={x.id} value={x.id}>{x.study_number}</option>)}</select></label>
        <label>观察时点（小时）<select value={observation.observation_time_hours} onChange={e=>setObservation({...observation,observation_time_hours:e.target.value})}><option value="">请选择已批准时点</option>{(studies.find(x=>String(x.id)===observation.study_id)?.planned_observation_hours??[]).map(point=><option key={point} value={point}>{point} h</option>)}</select></label>
        <label>样品单颗编号<input value={observation.unit_identifier} onChange={e=>setObservation({...observation,unit_identifier:e.target.value})}/></label>
        <label>结果<select value={observation.result} onChange={e=>setObservation({...observation,result:e.target.value})}><option value="pass">通过</option><option value="fail">失效</option><option value="invalid">无效</option></select></label>
        <label className="wide">测量数据 JSON<textarea rows={3} value={observation.measurements} onChange={e=>setObservation({...observation,measurements:e.target.value})}/></label>
        <label className="wide">备注<input value={observation.notes} onChange={e=>setObservation({...observation,notes:e.target.value})}/></label>
      </div><button className="primary" disabled={!canExecute || busy || !observation.study_id || !observation.unit_identifier || !observation.observation_time_hours} onClick={()=>{try{submit('/api/ic/quality/reliability-studies/'+observation.study_id+'/observations',{...observation,observation_time_hours:Number(observation.observation_time_hours),measurements:JSON.parse(observation.measurements)});}catch{setError('测量数据 JSON 格式错误');}}}>保存观察记录</button></article>
      <article className="panel opto-panel"><div className="panel-head"><div><h2>可靠性试验台账</h2><p>开始、执行、观察及完成状态</p></div></div><DataTable columns={['试验编号','产品 ID','批次 ID','类型','样品数','计划时长 h','计划观察时点 h','状态','操作']} rows={studies.map(x=>[x.study_number,String(x.product_id),String(x.lot_id),label(x.test_type),String(x.sample_quantity),String(x.planned_duration_hours),(x.planned_observation_hours??[]).join(' / '),label(x.status),x.status==='planned'?'待启动':x.status==='in_progress'?'进行中':'已完成'])} empty="暂无可靠性试验计划"/>
        {reliabilitySchedule && <section className="panel opto-panel" style={{marginTop:16}}>
          <div className="panel-head"><div><h3>观察时点进度 · {reliabilitySchedule.elapsed_hours.toFixed(1)} h</h3><p>已覆盖样品 {reliabilitySchedule.observed_unit_count}/{reliabilitySchedule.sample_quantity} · 待补样品 {reliabilitySchedule.unassigned_sample_count} · 到期未记录 {reliabilitySchedule.missing_due_count}</p></div><button className="secondary" onClick={()=>loadReliabilitySchedule(String(reliabilitySchedule.study_id))}>刷新</button></div>
          <DataTable columns={['单颗编号','计划时点 h','状态','结果','观察记录 ID']} rows={reliabilitySchedule.checkpoints.map(row=>[row.unit_identifier,String(row.observation_time_hours),row.status==='recorded'?'已记录':row.status==='due'?'到期缺失':'未到时点',row.result?label(row.result):'—',row.observation_id?String(row.observation_id):'—'])} empty="尚无样品观察记录"/>
        </section>}
        <section className="panel opto-form" style={{marginTop:16}}>
          <h3>可靠性报告快照与审批</h3>
          <p className="muted">仅已完成且观察时点完整的试验可生成报告。报告保存生成时的试验条件、方法版本及逐条观察数据；编制、技术审核、最终批准由三名不同人员完成。</p>
          {canCreateReport && <div className="form-grid">
            <label>已完成试验<select value={reliabilityReportForm.study_id} onChange={e=>setReliabilityReportForm({...reliabilityReportForm,study_id:e.target.value})}><option value="">请选择</option>{studies.filter(row=>row.status==='completed').map(row=><option key={row.id} value={row.id}>{row.study_number}</option>)}</select></label>
            <label>报告编号<input value={reliabilityReportForm.report_code} onChange={e=>setReliabilityReportForm({...reliabilityReportForm,report_code:e.target.value})} placeholder="例如 REL-2026-0001"/></label>
            <div><button className="primary" disabled={busy || !reliabilityReportForm.study_id || !reliabilityReportForm.report_code.trim()} onClick={createReliabilityReport}>生成报告快照</button></div>
          </div>}
          <DataTable columns={['报告编号','版本','试验','样品数','观察数','PASS / FAIL','状态','创建时间']} rows={reliabilityReports.map(row=>[row.report_code,`v${row.version}`,row.content?.study?.study_number??String(row.study_id),String(row.content?.summary?.sample_count??0),String(row.content?.summary?.observation_count??0),`${row.content?.summary?.pass_count??0} / ${row.content?.summary?.fail_count??0}`,label(row.status),new Date(row.created_at).toLocaleString()])} empty="暂无可靠性报告"/>
          <div className="stack-list" style={{marginTop:12}}>
            {reliabilityReports.map(row=><div key={row.id} className="form-grid" style={{alignItems:'center',padding:'10px 0',borderBottom:'1px solid var(--line)'}}>
              <div><b>{row.report_code} · v{row.version}</b><div className="muted small">编制人 #{row.created_by} · 技术审核人 #{row.technical_reviewed_by??'—'} · 批准人 #{row.approved_by??'—'}</div></div>
              {canReviewReport && row.status==='draft' && <button className="secondary" disabled={busy} onClick={()=>actOnReliabilityReport(row.id,'technical-review')}>技术审核</button>}
              {canApproveReport && row.status==='technical_reviewed' && <button className="primary" disabled={busy} onClick={()=>actOnReliabilityReport(row.id,'approve')}>最终批准</button>}
              {row.status==='approved' && <button className="secondary" disabled={busy} onClick={()=>downloadReliabilityReportPdf(row)}>导出 PDF</button>}
              {canCreateReport && row.status==='approved' && <button className="secondary" disabled={busy} onClick={()=>createReliabilityReportRevision(row.id)}>创建修订版</button>}
              {row.revision_reason && <div className="muted small wide">修订原因：{row.revision_reason} · 来源版本报告 ID：{row.supersedes_report_id??'—'}</div>}
            </div>)}
          </div>
        </section>
        <div className="form-grid"><label>选择试验 ID<input type="number" value={observation.study_id} onChange={e=>{setObservation({...observation,study_id:e.target.value});loadReliabilitySchedule(e.target.value);}}/></label></div><div className="opto-tabs"><button disabled={!canExecute || busy || !observation.study_id || !studies.some(x=>x.id===Number(observation.study_id)&&x.status==='planned')} onClick={()=>submit('/api/ic/quality/reliability-studies/'+observation.study_id+'/start',{})}>启动试验</button><button disabled={!canExecute || busy || !observation.study_id || !studies.some(x=>x.id===Number(observation.study_id)&&x.status==='in_progress')} onClick={()=>submit('/api/ic/quality/reliability-studies/'+observation.study_id+'/complete',{})}>完成试验</button></div>
      </article>
    </>}
    {tab === 'packageProfiles' && <>
      <article className="panel opto-form"><h2>光耦封装检查标准库</h2><p className="muted">按封装类型建立受控检查项目和验收准则。创建者不能批准自己的标准；每个项目必须引用当前有效的受控产品规范/检验规范文件 ID 与版本，并填写明确验收准则；系统不会预设未经确认的尺寸或共面度限值。只有批准后状态为 active 的版本才能作为有效标准。修改标准请创建新 revision，批准后旧版本自动 superseded。</p><div className="form-grid">
        <label>标准代码<input value={packageProfileForm.profile_code} onChange={e=>setPackageProfileForm({...packageProfileForm,profile_code:e.target.value})}/></label>
        <label>版本<input value={packageProfileForm.revision} onChange={e=>setPackageProfileForm({...packageProfileForm,revision:e.target.value})}/></label>
        <label>封装类型<input value={packageProfileForm.package_type} onChange={e=>setPackageProfileForm({...packageProfileForm,package_type:e.target.value})}/></label>
        <label>变更原因<input value={packageProfileForm.change_reason} onChange={e=>setPackageProfileForm({...packageProfileForm,change_reason:e.target.value})}/></label>
        <label className="wide">检查项目、验收准则及其受控来源（JSON 数组）<textarea rows={8} value={packageProfileForm.inspection_items} onChange={e=>setPackageProfileForm({...packageProfileForm,inspection_items:e.target.value})}/></label>
      </div><button className="primary" disabled={!canManage || busy} onClick={createPackageProfile}>保存标准草稿</button></article>
      <article className="panel"><h3>标准版本台账</h3><DataTable columns={['ID','标准代码','版本','封装类型','检查项目数','状态','创建人','批准人']} rows={packageProfiles.map(x=>[String(x.id),x.profile_code,x.revision,x.package_type,String(x.inspection_items?.length??0),label(x.status),String(x.created_by),x.approved_by?String(x.approved_by):'—'])} empty="暂无封装检查标准"/>
      {packageProfiles.filter(x=>x.status==='draft').map(x=><div className="form-actions" key={x.id}><span>{x.profile_code} / {x.revision} · {x.package_type}</span><button disabled={!canApproveSpec || busy} onClick={()=>approvePackageProfile(x.id)}>批准并生效</button></div>)}
      </article>
    </>}
    {tab === 'package' && <>
      <article className="panel opto-form">
        <h2>光耦封装检查</h2>
        <p className="muted">每条检查记录必须关联当前有效的受控方法版本及具备有效授权的检查人员；设备如有使用，系统校验设备可用状态、校准和维护期限。FAIL 将自动创建不符合项并触发批次 HOLD。</p>
        <div className="form-grid">
          <label>产品型号<select value={packageForm.product_id} onChange={e=>setPackageForm({...packageForm,product_id:e.target.value,lot_id:''})}><option value="">请选择</option>{products.map(x=><option key={x.id} value={x.id}>{x.product_code} — {x.product_name}</option>)}</select></label>
          <label>生产批次<select value={packageForm.lot_id} onChange={e=>setPackageForm({...packageForm,lot_id:e.target.value})}><option value="">请选择</option>{lots.filter(x=>x.product_id===Number(packageForm.product_id)&&!['hold','released','scrapped'].includes(x.status)).map(x=><option key={x.id} value={x.id}>{x.lot_number} · {label(x.status)}</option>)}</select></label>
          <label>单颗编号<input value={packageForm.unit_identifier} onChange={e=>setPackageForm({...packageForm,unit_identifier:e.target.value})}/></label>
          <label>已批准封装标准<select value={packageForm.profile_id} onChange={e=>{const p=packageProfiles.find(x=>x.id===Number(e.target.value));setPackageForm({...packageForm,profile_id:e.target.value,package_type:p?.package_type??'',inspection_item:p?.inspection_items?.[0]?.name??''});}}><option value="">请选择有效标准</option>{packageProfiles.filter(x=>x.status==='active').map(x=><option key={x.id} value={x.id}>{x.profile_code} / {x.revision} · {x.package_type}</option>)}</select></label>
          <label>封装类型<input readOnly value={packageForm.package_type}/></label>
          <label>检查项目<select value={packageForm.inspection_item} onChange={e=>setPackageForm({...packageForm,inspection_item:e.target.value})}><option value="">请选择标准项目</option>{(packageProfiles.find(x=>x.id===Number(packageForm.profile_id))?.inspection_items??[]).map(x=><option key={x.code} value={x.name}>{x.code} · {x.name} ({x.unit})</option>)}</select></label>
          <label>检查结果<select value={packageForm.result} onChange={e=>setPackageForm({...packageForm,result:e.target.value})}><option value="pass">PASS</option><option value="fail">FAIL</option><option value="conditional">条件接收</option><option value="not_applicable">不适用</option></select></label>
          <label>缺陷代码<input value={packageForm.defect_code} onChange={e=>setPackageForm({...packageForm,defect_code:e.target.value})}/></label>
          {packageForm.result==='fail'&&<p className="muted">FAIL 记录必须填写缺陷代码，并提供证据引用或非空结构化检查数据；系统会自动创建 NCR 并隔离批次。</p>}
          <label>证据引用<input value={packageForm.evidence_reference} onChange={e=>setPackageForm({...packageForm,evidence_reference:e.target.value})}/></label>
          <label>受控方法<select value={packageForm.method_document_id} onChange={e=>{const doc=packageMethods.find(x=>x.id===Number(e.target.value));setPackageForm({...packageForm,method_document_id:e.target.value,method_version:doc?.current_version??''});}}><option value="">请选择已批准方法</option>{packageMethods.map(x=><option key={x.id} value={x.id}>{x.document_code} · {x.title} · v{x.current_version}</option>)}</select></label>
          <label>方法版本<input readOnly value={packageForm.method_version} placeholder="选择方法后自动带入"/></label>
          <label>检查设备（可选）<select value={packageForm.equipment_id} onChange={e=>setPackageForm({...packageForm,equipment_id:e.target.value})}><option value="">不使用设备 / 手工检查</option>{packageEquipment.filter(x=>x.status==='available').map(x=><option key={x.id} value={x.id}>{x.equipment_code} · {x.name} · {label(x.status)}</option>)}</select></label>
          <label className="wide">检查数据（JSON）<textarea rows={3} value={packageForm.inspection_data} onChange={e=>setPackageForm({...packageForm,inspection_data:e.target.value})} placeholder='例如 {"lead_coplanarity_um":12.5,"visual":"pass"}'/></label>
        </div>
        <button className="primary" disabled={!canExecute || busy || !packageForm.unit_identifier.trim() || !packageForm.inspection_item.trim() || !packageForm.product_id || !packageForm.lot_id || !packageForm.method_document_id || !packageForm.method_version.trim()} onClick={createPackageInspection}>保存封装检查记录</button>
        {!canExecute && <p className="muted">当前账号没有检测执行权限。</p>}
      </article>
      <article className="panel"><h3>封装检查记录台账</h3><DataTable columns={['记录 ID','批次','单颗编号','封装','检查项目','结果','方法版本','设备 ID','不符合项 ID','记录时间']} rows={packageInspections.map(x=>[String(x.id),String(x.lot_id),x.unit_identifier,x.package_type,x.inspection_item,label(x.result),x.method_version??'历史记录',x.equipment_id?String(x.equipment_id):'—',x.nonconformity_id?String(x.nonconformity_id):'—',new Date(x.inspected_at).toLocaleString()])} empty="暂无封装检查记录"/></article>
    </>}

      <article className="panel opto-form"><h3>封装检查正式报告</h3>
        <p className="muted">按批次生成不可覆盖的检查记录快照。报告编制、技术审核、最终批准必须由不同人员完成；只有最终批准后才能导出正式 PDF。</p>
        <div className="form-grid">
          <label>报告编号<input value={packageReportForm.report_code} onChange={e=>setPackageReportForm({...packageReportForm,report_code:e.target.value})} placeholder="例如 PKG-2026-0001"/></label>
          <label>检测批次<select value={packageReportForm.lot_id} onChange={e=>setPackageReportForm({...packageReportForm,lot_id:e.target.value})}><option value="">请选择有封装检查记录的批次</option>{lots.filter(l=>packageInspections.some(p=>p.lot_id===l.id)).map(l=><option key={l.id} value={l.id}>{l.lot_number}</option>)}</select></label>
        </div>
        <button className="primary" disabled={!canCreateReport || busy} onClick={createPackageInspectionReport}>生成报告快照</button>
        <DataTable columns={['报告编号','版本','批次 ID','状态','编制人','技术审核人','批准人']} rows={packageReports.map(x=>[x.report_code,'v'+x.version,String(x.lot_id),label(x.status),String(x.created_by),x.technical_reviewed_by?String(x.technical_reviewed_by):'—',x.approved_by?String(x.approved_by):'—'])} empty="暂无封装检查报告"/>
        {packageReports.map(x=><div className="form-actions" key={x.id}>
          <span>{x.report_code} v{x.version} · {label(x.status)}</span>
          {x.status==='draft' && canReviewReport && <button disabled={busy} onClick={()=>actOnPackageReport(x.id,'technical-review')}>技术审核</button>}
          {x.status==='technical_reviewed' && canApproveReport && <button disabled={busy} onClick={()=>actOnPackageReport(x.id,'approve')}>最终批准</button>}
          {x.status==='approved' && <button disabled={busy} onClick={()=>downloadPackageReportPdf(x)}>下载 PDF</button>}
          {x.status==='approved' && packageReports.every(y=>y.report_code!==x.report_code || y.version<=x.version) && canCreateReport && <button className="secondary" disabled={busy} onClick={()=>createPackageReportRevision(x)}>创建修订版</button>}
        </div>)}
      </article>
    {tab === 'fa' && <>
      <article className="panel opto-form"><h2>新建失效分析案件</h2><div className="form-grid">
        <label>案件编号<input value={faForm.case_number} onChange={e=>setFaForm({...faForm,case_number:e.target.value})}/></label>
        <label>产品型号<select value={faForm.product_id} onChange={e=>setFaForm({...faForm,product_id:e.target.value,lot_id:''})}><option value="">请选择</option>{products.map(x=><option key={x.id} value={x.id}>{x.product_code}</option>)}</select></label>
        <label>生产批次<select value={faForm.lot_id} onChange={e=>setFaForm({...faForm,lot_id:e.target.value})}><option value="">可选批次</option>{lots.filter(x=>x.product_id===Number(faForm.product_id)).map(x=><option key={x.id} value={x.id}>{x.lot_number}</option>)}</select></label>
        <label>失效单颗编号<input value={faForm.unit_identifier} onChange={e=>setFaForm({...faForm,unit_identifier:e.target.value})}/></label>
        <label className="wide">失效现象 / 客诉描述<textarea rows={3} value={faForm.failure_symptom} onChange={e=>setFaForm({...faForm,failure_symptom:e.target.value})}/></label>
      </div><button className="primary" disabled={!canManage || busy || !faForm.case_number || !faForm.product_id || !faForm.unit_identifier || !faForm.failure_symptom} onClick={()=>submit('/api/ic/quality/failure-cases',{...faForm,product_id:Number(faForm.product_id),lot_id:faForm.lot_id?Number(faForm.lot_id):null})}>创建 FA 案件</button></article>
      <article className="panel opto-form"><h2>调查结果与纠正措施</h2><div className="form-grid">
        <label>FA 案件<select value={faEdit.case_id} onChange={async e=>{const id=e.target.value;setFaEdit({...faEdit,case_id:id});if(id){try{setFaEvents(await api<FAEventRow[]>('/api/ic/quality/failure-cases/'+id+'/events',token));await loadFaAttachments(id);}catch{setFaEvents([]);setFaAttachments([]);}}else{setFaEvents([]);setFaAttachments([]);}}}><option value="">请选择案件</option>{faCases.map(x=><option key={x.id} value={x.id}>{x.case_number} — {x.unit_identifier}</option>)}</select></label>
        <label>失效模式<input value={faEdit.failure_mode} onChange={e=>setFaEdit({...faEdit,failure_mode:e.target.value})}/></label>
        <label>分析方法<input value={faEdit.analysis_method} onChange={e=>setFaEdit({...faEdit,analysis_method:e.target.value})}/></label>
        <label className="wide">根因分析<textarea rows={3} value={faEdit.root_cause} onChange={e=>setFaEdit({...faEdit,root_cause:e.target.value})}/></label>
        <label className="wide">纠正 / 预防措施<textarea rows={3} value={faEdit.corrective_action} onChange={e=>setFaEdit({...faEdit,corrective_action:e.target.value})}/></label>
        <label className="wide">证据引用 JSON 数组<textarea rows={2} value={faEdit.evidence_references} onChange={e=>setFaEdit({...faEdit,evidence_references:e.target.value})}/></label>
      </div><div className="opto-tabs"><button className="primary" disabled={!canManage || busy || !faEdit.case_id} onClick={()=>{try{submit('/api/ic/quality/failure-cases/'+faEdit.case_id,{failure_mode:faEdit.failure_mode,analysis_method:faEdit.analysis_method,root_cause:faEdit.root_cause,corrective_action:faEdit.corrective_action,evidence_references:JSON.parse(faEdit.evidence_references)},'PATCH');}catch{setError('证据引用必须是 JSON 数组');}}}>保存调查结果</button><button disabled={!canManage || busy || !faEdit.case_id || !faEdit.root_cause || !faEdit.corrective_action} onClick={()=>submit('/api/ic/quality/failure-cases/'+faEdit.case_id+'/close',{})}>关闭 FA 案件</button></div><p className="muted">关闭后案件只读，关闭前必须填写根因和纠正措施。</p>
      <section className="fa-attachments">
        <h3>失效分析证据附件</h3>
        <p className="muted">支持 PDF、PNG、JPEG，单文件最大 20 MB。文件上传后生成 SHA-256 摘要；下载时服务器会重新校验完整性。</p>
        <div className="fa-upload-row">
          <input id="fa-evidence-file" type="file" accept=".pdf,.png,.jpg,.jpeg,application/pdf,image/png,image/jpeg" onChange={e=>setFaUploadFile(e.target.files?.[0] ?? null)} />
          <button type="button" className="primary" disabled={!canManage || busy || !faEdit.case_id || !faUploadFile || faCases.find(x=>x.id===Number(faEdit.case_id))?.status==='closed'} onClick={uploadFaAttachment}>上传证据附件</button>
        </div>
        <DataTable columns={['文件名','类型','大小','SHA-256','上传时间','操作']} rows={faAttachments.map(item=>[
          item.original_filename,item.media_type,(item.size_bytes/1024).toFixed(1)+' KB',item.sha256,
          new Date(item.uploaded_at).toLocaleString(),
          <button type="button" className="secondary" disabled={busy} onClick={()=>downloadFaAttachment(item)}>下载并校验</button>
        ])} empty="当前案件暂无上传附件"/>
      </section>
      <h3>调查事件历史</h3><DataTable columns={['时间','事件','操作人','事件数据']} rows={faEvents.map(x=>[new Date(x.created_at).toLocaleString(),label(x.event_type),String(x.actor_user_id),JSON.stringify(x.event_data)])} empty="选择案件查看调查历史"/>
      </article>
      <article className="panel opto-panel"><div className="panel-head"><div><h2>FA 案件台账</h2><p>失效现象、根因、纠正措施及状态</p></div></div><DataTable columns={['案件编号','产品 ID','单颗编号','失效现象','失效模式','状态']} rows={faCases.map(x=>[x.case_number,String(x.product_id),x.unit_identifier,x.failure_symptom,x.failure_mode??'—',label(x.status)])} empty="暂无 FA 案件"/></article>
    </>}
    <div className="panel opto-panel"><div className="panel-head"><div><h2>批次追溯</h2><p>产品型号与生产批次关联</p></div></div><DataTable columns={['批次号','产品 ID','数量','阶段','状态']} rows={lots.map(x=>[x.lot_number,String(x.product_id),String(x.quantity),label(x.sample_stage),label(x.status)])} empty="暂无批次" /></div>
  </div>;
}

type ImpartialityRiskRow = {
  id: number; risk_code: string; category: string; activity_scope: string;
  risk_source: string; risk_description: string; affected_party: string | null;
  inherent_likelihood: number; inherent_impact: number; existing_controls: string;
  proposed_actions: string | null; residual_likelihood: number | null; residual_impact: number | null;
  status: string; owner_user_id: number | null; created_by: number;
  reviewed_by: number | null; review_decision: string | null; review_notes: string | null;
  reviewed_at: string | null; created_at: string;
};

function ImpartialityWorkspace({ token, canManage, canReview }: { token: string; canManage: boolean; canReview: boolean }) {
  const [items, setItems] = useState<ImpartialityRiskRow[]>([]);
  const [total,setTotal]=useState(0);const [hasMore,setHasMore]=useState(false);const [loadingMore,setLoadingMore]=useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [form, setForm] = useState({
    risk_code: '', category: 'customer_relationship', activity_scope: 'Optocoupler testing',
    risk_source: '', risk_description: '', affected_party: '',
    inherent_likelihood: '3', inherent_impact: '3', existing_controls: '',
    proposed_actions: '', owner_user_id: '',
  });
  const [review, setReview] = useState({ id: '', decision: 'controlled', residual_likelihood: '1', residual_impact: '1', review_notes: '' });
  async function load() {
    try { const page=await api<{items:ImpartialityRiskRow[];total:number;has_more:boolean}>('/api/laboratory/impartiality-risks/paged?limit=100&offset=0', token);setItems(page.items);setTotal(page.total);setHasMore(page.has_more); }
    catch (e) { setError(e instanceof Error ? e.message : '无法加载公正性风险'); }
  }
  useEffect(() => { void load(); }, [token]);
  async function loadMore(){if(loadingMore||!hasMore)return;setLoadingMore(true);setError('');try{const page=await api<{items:ImpartialityRiskRow[];total:number;has_more:boolean}>('/api/laboratory/impartiality-risks/paged?limit=100&offset='+items.length,token);setItems(current=>[...current,...page.items]);setTotal(page.total);setHasMore(page.has_more);}catch(e){setError(e instanceof Error?e.message:'加载更多公正性风险失败');}finally{setLoadingMore(false);}}
  async function createRisk(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api<ImpartialityRiskRow>('/api/laboratory/impartiality-risks', token, {
        method: 'POST',
        body: JSON.stringify({
          ...form, inherent_likelihood: Number(form.inherent_likelihood),
          inherent_impact: Number(form.inherent_impact),
          owner_user_id: form.owner_user_id ? Number(form.owner_user_id) : null,
        }),
      });
      setForm({ risk_code: '', category: 'customer_relationship', activity_scope: 'Optocoupler testing', risk_source: '', risk_description: '', affected_party: '', inherent_likelihood: '3', inherent_impact: '3', existing_controls: '', proposed_actions: '', owner_user_id: '' });
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : '创建风险记录失败'); }
    finally { setBusy(false); }
  }
  async function submitReview(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api<ImpartialityRiskRow>(`/api/laboratory/impartiality-risks/${review.id}/review`, token, {
        method: 'POST',
        body: JSON.stringify({
          decision: review.decision,
          residual_likelihood: Number(review.residual_likelihood),
          residual_impact: Number(review.residual_impact),
          review_notes: review.review_notes,
        }),
      });
      setReview({ id: '', decision: 'controlled', residual_likelihood: '1', residual_impact: '1', review_notes: '' });
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : '风险评审失败'); }
    finally { setBusy(false); }
  }
  return <div className="dashboard-grid">
    {error && <div className="error-banner" role="alert">{error}<button onClick={() => setError('')}>关闭</button></div>}
    <article className="panel opto-form">
      <h2>实验室公正性风险识别</h2>
      <p className="muted">围绕独立检测实验室的实际活动识别风险，例如客户压力、经济利益、人员关系、外包活动、咨询关系或结果偏倚。请按本实验室真实情况填写，不要直接照搬示例。</p>
      <form className="form-grid" onSubmit={createRisk}>
        <label>风险编号<input required value={form.risk_code} onChange={e=>setForm({...form,risk_code:e.target.value})} placeholder="IMP-001"/></label>
        <label>风险类别<select value={form.category} onChange={e=>setForm({...form,category:e.target.value})}><option value="customer_relationship">客户关系 / 客户压力</option><option value="financial_interest">经济利益</option><option value="personnel_relationship">人员关系</option><option value="outsourcing">外包活动</option><option value="consultancy">咨询 / 关联服务</option><option value="management_pressure">管理层压力</option><option value="other">其他</option></select></label>
        <label>涉及实验室活动<input required value={form.activity_scope} onChange={e=>setForm({...form,activity_scope:e.target.value})}/></label>
        <label>风险来源<input required value={form.risk_source} onChange={e=>setForm({...form,risk_source:e.target.value})}/></label>
        <label className="wide">风险描述<textarea required rows={3} value={form.risk_description} onChange={e=>setForm({...form,risk_description:e.target.value})}/></label>
        <label>受影响方（可选）<input value={form.affected_party} onChange={e=>setForm({...form,affected_party:e.target.value})}/></label>
        <label>责任人用户 ID（可选）<input type="number" min="1" value={form.owner_user_id} onChange={e=>setForm({...form,owner_user_id:e.target.value})}/></label>
        <label>固有可能性（1–5）<select value={form.inherent_likelihood} onChange={e=>setForm({...form,inherent_likelihood:e.target.value})}>{[1,2,3,4,5].map(v=><option key={v}>{v}</option>)}</select></label>
        <label>固有影响程度（1–5）<select value={form.inherent_impact} onChange={e=>setForm({...form,inherent_impact:e.target.value})}>{[1,2,3,4,5].map(v=><option key={v}>{v}</option>)}</select></label>
        <label className="wide">现有控制措施<textarea required rows={3} value={form.existing_controls} onChange={e=>setForm({...form,existing_controls:e.target.value})}/></label>
        <label className="wide">拟采取的进一步措施<textarea rows={2} value={form.proposed_actions} onChange={e=>setForm({...form,proposed_actions:e.target.value})}/></label>
        <button className="primary" type="submit" disabled={!canManage || busy}>登记公正性风险</button>
      </form>
      {!canManage && <p className="muted">当前账号没有风险登记权限。</p>}
    </article>
    <article className="panel">
      <div className="panel-head"><div><h2>公正性风险台账</h2><p>已加载 {items.length} / {total} 条；独立评审、控制措施和残余风险记录</p></div><button className="secondary" onClick={()=>void load()}>刷新</button></div>
      <DataTable columns={['编号','类别','活动范围','固有分值','残余分值','状态','责任人','审核人']} rows={items.map(x=>[
        x.risk_code,x.category,x.activity_scope,`${x.inherent_likelihood}×${x.inherent_impact}=${x.inherent_likelihood*x.inherent_impact}`,
        x.residual_likelihood!==null && x.residual_impact!==null ? `${x.residual_likelihood}×${x.residual_impact}=${x.residual_likelihood*x.residual_impact}` : '待评审',
        label(x.status),x.owner_user_id?String(x.owner_user_id):'—',x.reviewed_by?String(x.reviewed_by):'—'
      ])} empty="暂无公正性风险记录"/>
      {hasMore&&<button className="secondary" onClick={()=>void loadMore()} disabled={loadingMore}>{loadingMore?'加载中…':'加载更多公正性风险'}</button>}
      {items.map(x=><div className="form-actions" key={x.id}>
        <span><b>{x.risk_code}</b> · {x.risk_description}</span>
        {(x.status==='identified' || x.status==='action_required') && canReview && <button className="secondary" onClick={()=>setReview({id:String(x.id),decision:'controlled',residual_likelihood:String(x.residual_likelihood??x.inherent_likelihood),residual_impact:String(x.residual_impact??x.inherent_impact),review_notes:''})}>独立评审</button>}
      </div>)}
    </article>
    {review.id && <article className="panel opto-form">
      <h2>独立评审：{items.find(x=>String(x.id)===review.id)?.risk_code}</h2>
      <form className="form-grid" onSubmit={submitReview}>
        <label>评审结论<select value={review.decision} onChange={e=>setReview({...review,decision:e.target.value})}><option value="controlled">控制措施有效 / 风险受控</option><option value="action_required">需要进一步采取措施</option><option value="accepted">经论证接受残余风险</option></select></label>
        <label>残余可能性（1–5）<select value={review.residual_likelihood} onChange={e=>setReview({...review,residual_likelihood:e.target.value})}>{[1,2,3,4,5].map(v=><option key={v}>{v}</option>)}</select></label>
        <label>残余影响程度（1–5）<select value={review.residual_impact} onChange={e=>setReview({...review,residual_impact:e.target.value})}>{[1,2,3,4,5].map(v=><option key={v}>{v}</option>)}</select></label>
        <label className="wide">独立评审依据与结论<textarea required rows={3} value={review.review_notes} onChange={e=>setReview({...review,review_notes:e.target.value})}/></label>
        <button className="primary" type="submit" disabled={!canReview || busy}>提交独立评审</button>
      </form>
    </article>}
  </div>;
}

type ConfidentialityRow = {
  id: number; record_code: string; record_type: string; subject_name: string;
  subject_reference: string | null; information_scope: string; purpose_or_legal_basis: string | null;
  evidence_reference: string; effective_at: string; expires_at: string | null;
  status: string; created_by: number; approved_by: number | null; approved_at: string | null;
  review_notes: string | null; created_at: string;
};

function ConfidentialityWorkspace({ token, canManage, canReview }: { token: string; canManage: boolean; canReview: boolean }) {
  const [items, setItems] = useState<ConfidentialityRow[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [form, setForm] = useState({
    record_code: '', record_type: 'personnel_undertaking', subject_name: '',
    subject_reference: '', information_scope: '', purpose_or_legal_basis: '',
    evidence_reference: '', effective_at: new Date().toISOString().slice(0,16), expires_at: '',
  });
  async function load() {
    try { setItems(await api<ConfidentialityRow[]>('/api/laboratory/confidentiality-records', token)); }
    catch (e) { setError(e instanceof Error ? e.message : '无法加载保密记录'); }
  }
  useEffect(() => { void load(); }, [token]);
  async function createRecord(event: React.FormEvent) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      await api<ConfidentialityRow>('/api/laboratory/confidentiality-records', token, {
        method: 'POST',
        body: JSON.stringify({
          ...form,
          effective_at: new Date(form.effective_at).toISOString(),
          expires_at: form.expires_at ? new Date(form.expires_at).toISOString() : null,
          subject_reference: form.subject_reference || null,
          purpose_or_legal_basis: form.purpose_or_legal_basis || null,
        }),
      });
      setForm({record_code:'',record_type:'personnel_undertaking',subject_name:'',subject_reference:'',information_scope:'',purpose_or_legal_basis:'',evidence_reference:'',effective_at:new Date().toISOString().slice(0,16),expires_at:''});
      await load();
    } catch (e) { setError(e instanceof Error ? e.message : '创建保密记录失败'); }
    finally { setBusy(false); }
  }
  async function reviewRecord(item: ConfidentialityRow, decision: 'approved'|'rejected') {
    const notes = window.prompt(decision==='approved'?'填写批准依据':'填写拒绝原因');
    if (!notes?.trim()) return;
    setBusy(true); setError('');
    try {
      await api<ConfidentialityRow>(`/api/laboratory/confidentiality-records/${item.id}/review`,token,{
        method:'POST',body:JSON.stringify({decision,review_notes:notes.trim()}),
      });
      await load();
    } catch(e) { setError(e instanceof Error ? e.message : '保密记录评审失败'); }
    finally { setBusy(false); }
  }
  return <div className="dashboard-grid">
    {error && <div className="error-banner" role="alert">{error}<button onClick={()=>setError('')}>关闭</button></div>}
    <article className="panel opto-form">
      <h2>保密承诺与信息披露授权</h2>
      <p className="muted">登记人员保密承诺、客户保密约定和经授权的信息披露。请关联已签署文件或正式授权文件的受控编号；此处只登记证据索引，不上传或展示客户机密内容。</p>
      <form className="form-grid" onSubmit={createRecord}>
        <label>记录编号<input required value={form.record_code} onChange={e=>setForm({...form,record_code:e.target.value})} placeholder="CONF-2026-001"/></label>
        <label>记录类型<select value={form.record_type} onChange={e=>setForm({...form,record_type:e.target.value})}><option value="personnel_undertaking">人员保密承诺</option><option value="customer_confidentiality_agreement">客户保密约定</option><option value="authorized_disclosure">授权信息披露</option></select></label>
        <label>承诺人 / 客户 / 接收方<input required value={form.subject_name} onChange={e=>setForm({...form,subject_name:e.target.value})}/></label>
        <label>关联编号（可选）<input value={form.subject_reference} onChange={e=>setForm({...form,subject_reference:e.target.value})}/></label>
        <label className="wide">保密信息范围<textarea required rows={3} value={form.information_scope} onChange={e=>setForm({...form,information_scope:e.target.value})}/></label>
        <label className="wide">披露目的 / 法律依据（授权披露必填）<textarea rows={2} value={form.purpose_or_legal_basis} onChange={e=>setForm({...form,purpose_or_legal_basis:e.target.value})}/></label>
        <label>签署 / 授权证据编号<input required value={form.evidence_reference} onChange={e=>setForm({...form,evidence_reference:e.target.value})}/></label>
        <label>生效时间<input type="datetime-local" required value={form.effective_at} onChange={e=>setForm({...form,effective_at:e.target.value})}/></label>
        <label>到期时间（可选）<input type="datetime-local" value={form.expires_at} onChange={e=>setForm({...form,expires_at:e.target.value})}/></label>
        <button className="primary" type="submit" disabled={!canManage || busy}>登记保密记录</button>
      </form>
      {!canManage && <p className="muted">当前账号没有保密记录登记权限。</p>}
    </article>
    <article className="panel">
      <div className="panel-head"><div><h2>保密记录台账</h2><p>人员承诺、客户约定、授权披露及独立审批</p></div><button className="secondary" onClick={()=>void load()}>刷新</button></div>
      <DataTable columns={['编号','类型','主体','信息范围','证据编号','状态','审批人']} rows={items.map(x=>[
        x.record_code,label(x.record_type),x.subject_name,x.information_scope,x.evidence_reference,label(x.status),x.approved_by?String(x.approved_by):'—'
      ])} empty="暂无保密记录"/>
      {items.filter(x=>x.status==='draft').map(x=><div className="form-actions" key={x.id}>
        <span><b>{x.record_code}</b> · {x.subject_name}</span>
        {canReview && <><button className="secondary" disabled={busy} onClick={()=>reviewRecord(x,'approved')}>独立批准</button><button disabled={busy} onClick={()=>reviewRecord(x,'rejected')}>退回</button></>}
      </div>)}
    </article>
  </div>;
}

const contractReviewChecks = [
  ['scope_defined', '检测范围、项目和样品数量/批次已明确'],
  ['method_and_version_available', '适用检测方法及受控版本可获得且适用'],
  ['personnel_authorized', '拟安排人员具备当前有效的项目授权'],
  ['equipment_and_calibration_available', '所需设备可用，校准/核查状态满足要求'],
  ['sample_requirements_defined', '样品数量、状态、制备及留样要求已明确'],
  ['decision_rule_agreed', '符合性声明及判定规则已与客户约定（如适用）'],
  ['subcontracting_addressed', '分包需求、能力和客户告知/批准已处理（如适用）'],
  ['turnaround_agreed', '周期、交付物和报告语言/格式已确认'],
  ['deviations_and_customer_requirements_recorded', '偏离、特殊要求和沟通记录已登记'],
] as const;

type ContractReviewItem = {
  id: number; contract_code: string; customer_id: number; scope: string;
  review_status: string; review_notes: string | null; review_checklist: Record<string, boolean>;
  created_by: number; created_at: string;
};

function ContractReviewWorkspace({ token, canReview, contracts, onReviewed }: { token: string; canReview: boolean; contracts: Contract[]; onReviewed: () => void }) {
  const [selected, setSelected] = useState('');
  const [decision, setDecision] = useState('accepted');
  const [notes, setNotes] = useState('');
  const [checks, setChecks] = useState<Record<string, boolean>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const pending = contracts.filter(x => x.review_status === 'pending' || x.review_status === 'needs_clarification');
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true); setError('');
    try {
      await api<ContractReviewItem>(`/api/contracts/${selected}/review`, token, {
        method: 'POST',
        body: JSON.stringify({status: decision, notes, checklist: checks}),
      });
      setSelected(''); setNotes(''); setChecks({});
      onReviewed();
    } catch (e) { setError(e instanceof Error ? e.message : '合同评审提交失败'); }
    finally { setBusy(false); }
  }
  return <div className="dashboard-grid">
    <article className="panel">
      <div className="panel-head"><div><h2>委托合同与技术评审</h2><p>独立检测实验室受理前确认能力、方法、资源和客户要求</p></div></div>
      <DataTable columns={['合同编号','客户 ID','委托检测范围','评审状态','创建时间']} rows={contracts.map(x=>[x.contract_code,String(x.customer_id),x.scope,label(x.review_status),new Date(x.created_at).toLocaleDateString()])} empty="暂无合同记录"/>
      <p className="muted">只有完成适用性评审的合同才能用于登记样品。评审人必须独立于合同创建人。客户或合同有重大变更时，应重新评审并保留变更沟通证据。</p>
    </article>
    <article className="panel opto-form">
      <h2>合同受理评审清单</h2>
      {error && <p className="error" role="alert">{error}</p>}
      {!canReview && <p className="muted">当前账号没有合同评审权限。</p>}
      <form className="form-grid" onSubmit={submit}>
        <label className="wide">选择待评审合同<select required value={selected} onChange={e=>{setSelected(e.target.value);setChecks({});setNotes('');}}><option value="">请选择合同</option>{pending.map(x=><option key={x.id} value={x.id}>{x.contract_code} · {x.scope.slice(0,90)}</option>)}</select></label>
        <div className="wide">
          <p><b>评审项目</b></p>
          {contractReviewChecks.map(([key,title])=><label key={key} className="check-row"><input type="checkbox" checked={checks[key]===true} onChange={e=>setChecks({...checks,[key]:e.target.checked})}/>{title}</label>)}
        </div>
        <label>评审结论<select value={decision} onChange={e=>setDecision(e.target.value)}><option value="accepted">接受委托</option><option value="needs_clarification">待客户澄清</option><option value="rejected">不接受委托</option></select></label>
        <label className="wide">评审意见 / 与客户沟通记录<textarea rows={3} value={notes} onChange={e=>setNotes(e.target.value)} placeholder="记录能力边界、方法适用性、偏离/特殊要求、客户确认等"/></label>
        <button className="primary" type="submit" disabled={!canReview || busy || !selected || !notes.trim() || (decision==='accepted' && contractReviewChecks.some(([key])=>checks[key]!==true))}>{busy?'提交中…':'提交合同评审'}</button>
      </form>
    </article>
  </div>;
}

type ReceiptDecision = 'accepted' | 'conditional' | 'rejected';
function SampleReceiptWorkspace({ token, canManage, samples, userId, onReviewed }: { token: string; canManage: boolean; samples: Sample[]; userId: number; onReviewed: () => void }) {
  const [sampleId, setSampleId] = useState('');
  const [quantity, setQuantity] = useState('1');
  const [packaging, setPackaging] = useState('intact');
  const [seal, setSeal] = useState('intact');
  const [identificationMatch, setIdentificationMatch] = useState(true);
  const [decision, setDecision] = useState<ReceiptDecision>('accepted');
  const [conditionNotes, setConditionNotes] = useState('');
  const [discrepancyNotes, setDiscrepancyNotes] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [transfers, setTransfers] = useState<SampleCustodyTransfer[]>([]);
  const [custodians, setCustodians] = useState<SampleCustodian[]>([]);
  const [aliquots, setAliquots] = useState<SampleAliquot[]>([]);
  const [retentionPlans, setRetentionPlans] = useState<SampleRetentionPlan[]>([]);
  const [dispositions, setDispositions] = useState<SampleDisposition[]>([]);
  const [dispositionAction, setDispositionAction] = useState<'return_to_customer'|'destroy'>('return_to_customer');
  const [dispositionAliquotId, setDispositionAliquotId] = useState('');
  const [dispositionReason, setDispositionReason] = useState('');
  const [authorizationReference, setAuthorizationReference] = useState('');
  const [dispositionMethod, setDispositionMethod] = useState('');
  const [customerRecipient, setCustomerRecipient] = useState('');
  const [witnessId, setWitnessId] = useState('');
  const [completionDispositionId, setCompletionDispositionId] = useState('');
  const [completionEvidence, setCompletionEvidence] = useState('');
  const [dispositionRejectReason, setDispositionRejectReason] = useState('');
  const [retentionDue, setRetentionDue] = useState<SampleRetentionPlan[]>([]);
  const [retentionDueTotal, setRetentionDueTotal] = useState(0);
  const [retentionDueHasMore, setRetentionDueHasMore] = useState(false);
  const [retentionDueLoadingMore, setRetentionDueLoadingMore] = useState(false);
  const [retentionUntil, setRetentionUntil] = useState('');
  const [retentionAliquotId, setRetentionAliquotId] = useState('');
  const [retentionLocation, setRetentionLocation] = useState('');
  const [retentionConditions, setRetentionConditions] = useState('');
  const [retentionOwnerId, setRetentionOwnerId] = useState('');
  const [retentionReason, setRetentionReason] = useState('');
  const [retentionReleaseReason, setRetentionReleaseReason] = useState('');
  const [retentionReleaseRequestEvidence, setRetentionReleaseRequestEvidence] = useState('');
  const [retentionReleaseApprovalEvidence, setRetentionReleaseApprovalEvidence] = useState('');
  const [retentionReleaseRejectionReason, setRetentionReleaseRejectionReason] = useState('');
  const [prepMethods, setPrepMethods] = useState<SamplePreparationMethod[]>([]);
  const [aliquotCode, setAliquotCode] = useState('');
  const [aliquotQuantity, setAliquotQuantity] = useState('1');
  const [aliquotPurpose, setAliquotPurpose] = useState('');
  const [prepMethodId, setPrepMethodId] = useState('');
  const [prepMethodVersion, setPrepMethodVersion] = useState('');
  const [prepCondition, setPrepCondition] = useState('');
  const [aliquotStorage, setAliquotStorage] = useState('');
  const [fromLocation, setFromLocation] = useState('');
  const [toLocation, setToLocation] = useState('');
  const [recipientId, setRecipientId] = useState('');
  const [dispatchCondition, setDispatchCondition] = useState('');
  const [selectedTransferId, setSelectedTransferId] = useState('');
  const [receivedCondition, setReceivedCondition] = useState('');
  const [transferDecision, setTransferDecision] = useState<'accepted'|'rejected'>('accepted');
  const [transferNotes, setTransferNotes] = useState('');
  const selected = samples.find(x=>String(x.id)===sampleId);
  useEffect(() => {
    if (canManage) api<SampleCustodian[]>('/api/sample-custodians',token).then(setCustodians).catch(()=>setCustodians([]));
    api<SamplePreparationMethod[]>('/api/sample-preparation-methods',token).then(setPrepMethods).catch(()=>setPrepMethods([]));
    api<{items:SampleRetentionPlan[];total:number;has_more:boolean}>('/api/sample-retention-due/paged?within_days=30&limit=100&offset=0',token).then(page=>{setRetentionDue(page.items);setRetentionDueTotal(page.total);setRetentionDueHasMore(page.has_more);}).catch(()=>{setRetentionDue([]);setRetentionDueTotal(0);setRetentionDueHasMore(false);});
  }, [token, canManage]);
  useEffect(() => {
    if (!sampleId) { setTransfers([]); setAliquots([]); setRetentionPlans([]); setDispositions([]); return; }
    api<SampleCustodyTransfer[]>('/api/samples/'+sampleId+'/custody-transfers',token)
      .then(setTransfers).catch(e=>setError(e instanceof Error ? e.message : '加载样品交接记录失败'));
    api<SampleAliquot[]>('/api/samples/'+sampleId+'/aliquots',token)
      .then(setAliquots).catch(e=>setError(e instanceof Error ? e.message : '加载样品分样记录失败'));
    api<SampleRetentionPlan[]>('/api/samples/'+sampleId+'/retention-plans',token)
      .then(setRetentionPlans).catch(e=>setError(e instanceof Error ? e.message : '加载样品留存计划失败'));
    api<SampleDisposition[]>('/api/samples/'+sampleId+'/dispositions',token)
      .then(setDispositions).catch(e=>setError(e instanceof Error ? e.message : '加载样品处置记录失败'));
  }, [sampleId, token]);
  async function refreshTransfers() {
    if (!sampleId) return;
    setTransfers(await api<SampleCustodyTransfer[]>('/api/samples/'+sampleId+'/custody-transfers',token));
  }
  const reviewable = samples.filter(x=>x.receipt_status!=='accepted');
  async function submit(event: React.FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/receipt-inspections',token,{
        method:'POST',
        body:JSON.stringify({
          quantity_received:Number(quantity), packaging_condition:packaging,
          seal_condition:seal, identification_match:identificationMatch,
          decision, condition_notes:conditionNotes || null,
          discrepancy_notes:discrepancyNotes || null,
        }),
      });
      setSampleId(''); setConditionNotes(''); setDiscrepancyNotes('');
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '样品接收检验提交失败'); }
    finally { setBusy(false); }
  }
  async function dispatchCustody(event: React.FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/custody-transfers',token,{
        method:'POST', body:JSON.stringify({
          from_location:fromLocation, to_location:toLocation,
          recipient_user_id:Number(recipientId), dispatch_condition:dispatchCondition,
        }),
      });
      setToLocation(''); setRecipientId(''); setDispatchCondition('');
      await refreshTransfers(); onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '发起样品交接失败'); }
    finally { setBusy(false); }
  }
  async function confirmCustody(event: React.FormEvent) {
    event.preventDefault();
    if (!selected || !selectedTransferId) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/custody-transfers/'+selectedTransferId+'/confirm',token,{
        method:'POST', body:JSON.stringify({
          decision:transferDecision, received_condition:receivedCondition,
          decision_notes:transferNotes || null,
        }),
      });
      setSelectedTransferId(''); setReceivedCondition(''); setTransferNotes('');
      await refreshTransfers(); onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '确认样品交接失败'); }
    finally { setBusy(false); }
  }

  async function createAliquot(event: React.FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/aliquots',token,{
        method:'POST', body:JSON.stringify({
          aliquot_code:aliquotCode, quantity:Number(aliquotQuantity), unit:'pcs',
          purpose:aliquotPurpose, preparation_method_document_id:Number(prepMethodId),
          preparation_method_version:prepMethodVersion, preparation_condition:prepCondition,
          storage_location:aliquotStorage,
        }),
      });
      setAliquotCode(''); setAliquotQuantity('1'); setAliquotPurpose('');
      setPrepCondition(''); setAliquotStorage('');
      setAliquots(await api<SampleAliquot[]>('/api/samples/'+selected.id+'/aliquots',token));
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '样品分样登记失败'); }
    finally { setBusy(false); }
  }
  async function approveAliquot(aliquotId: number) {
    if (!selected) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/aliquots/'+aliquotId+'/approve',token,{method:'POST'});
      setAliquots(await api<SampleAliquot[]>('/api/samples/'+selected.id+'/aliquots',token));
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '样品分样复核失败'); }
    finally { setBusy(false); }
  }


  async function createDisposition(event: React.FormEvent) {
    event.preventDefault();
    if (!selected) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/dispositions',token,{
        method:'POST', body:JSON.stringify({
          aliquot_id:dispositionAliquotId ? Number(dispositionAliquotId) : null,
          action:dispositionAction, reason:dispositionReason,
          customer_authorization_reference:authorizationReference,
          disposition_method:dispositionAction==='destroy'?dispositionMethod:null,
          customer_recipient_name:dispositionAction==='return_to_customer'?customerRecipient:null,
          witness_user_id:dispositionAction==='destroy'?Number(witnessId):null,
        }),
      });
      setDispositionReason(''); setAuthorizationReference(''); setDispositionMethod(''); setCustomerRecipient(''); setWitnessId('');
      setDispositions(await api<SampleDisposition[]>('/api/samples/'+selected.id+'/dispositions',token));
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '样品处置申请失败'); }
    finally { setBusy(false); }
  }
  async function approveDisposition(id: number) {
    if (!selected) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/dispositions/'+id+'/approve',token,{method:'POST'});
      setDispositions(await api<SampleDisposition[]>('/api/samples/'+selected.id+'/dispositions',token));
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '样品处置审批失败'); }
    finally { setBusy(false); }
  }
  async function rejectDisposition(id: number) {
    if (!selected || !dispositionRejectReason.trim()) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/dispositions/'+id+'/reject',token,{
        method:'POST', body:JSON.stringify({reason:dispositionRejectReason}),
      });
      setDispositionRejectReason('');
      setDispositions(await api<SampleDisposition[]>('/api/samples/'+selected.id+'/dispositions',token));
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '样品处置申请驳回失败'); }
    finally { setBusy(false); }
  }
  async function completeDisposition(event: React.FormEvent) {
    event.preventDefault();
    if (!selected || !completionDispositionId) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/dispositions/'+completionDispositionId+'/complete',token,{
        method:'POST', body:JSON.stringify({completion_evidence:completionEvidence}),
      });
      setCompletionDispositionId(''); setCompletionEvidence('');
      setDispositions(await api<SampleDisposition[]>('/api/samples/'+selected.id+'/dispositions',token));
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '样品处置完成确认失败'); }
    finally { setBusy(false); }
  }
  async function createRetentionPlan(event: React.FormEvent) {
    event.preventDefault();
    if (!selected || !retentionUntil) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/retention-plans',token,{
        method:'POST', body:JSON.stringify({
          aliquot_id:retentionAliquotId ? Number(retentionAliquotId) : null,
          retention_until:new Date(retentionUntil).toISOString(),
          storage_location:retentionLocation, storage_conditions:retentionConditions,
          responsible_user_id:Number(retentionOwnerId), change_reason:retentionReason,
        }),
      });
      setRetentionUntil(''); setRetentionLocation(''); setRetentionConditions(''); setRetentionReason('');
      setRetentionPlans(await api<SampleRetentionPlan[]>('/api/samples/'+selected.id+'/retention-plans',token));
      await refreshRetentionDue();
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '样品留存计划创建失败'); }
    finally { setBusy(false); }
  }
  async function approveRetentionPlan(planId: number) {
    if (!selected) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/retention-plans/'+planId+'/approve',token,{method:'POST'});
      setRetentionPlans(await api<SampleRetentionPlan[]>('/api/samples/'+selected.id+'/retention-plans',token));
      await refreshRetentionDue();
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '样品留存计划批准失败'); }
    finally { setBusy(false); }
  }
  async function refreshRetentionDue() {
    const page = await api<{items:SampleRetentionPlan[];total:number;has_more:boolean}>('/api/sample-retention-due/paged?within_days=30&limit=100&offset=0',token);
    setRetentionDue(page.items);
    setRetentionDueTotal(page.total);
    setRetentionDueHasMore(page.has_more);
  }

  async function requestRetentionRelease(planId: number) {
    if (!selected || !retentionReleaseReason.trim() || !retentionReleaseRequestEvidence.trim()) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/retention-plans/'+planId+'/request-release',token,{
        method:'POST', body:JSON.stringify({reason:retentionReleaseReason,evidence_reference:retentionReleaseRequestEvidence}),
      });
      setRetentionReleaseReason(''); setRetentionReleaseRequestEvidence('');
      setRetentionPlans(await api<SampleRetentionPlan[]>('/api/samples/'+selected.id+'/retention-plans',token));
      await refreshRetentionDue();
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '留样释放申请失败'); }
    finally { setBusy(false); }
  }
  async function approveRetentionRelease(planId: number) {
    if (!selected || !retentionReleaseApprovalEvidence.trim()) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/retention-plans/'+planId+'/approve-release',token,{
        method:'POST', body:JSON.stringify({evidence_reference:retentionReleaseApprovalEvidence}),
      });
      setRetentionReleaseApprovalEvidence('');
      setRetentionPlans(await api<SampleRetentionPlan[]>('/api/samples/'+selected.id+'/retention-plans',token));
      await refreshRetentionDue();
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '留样释放批准失败'); }
    finally { setBusy(false); }
  }
  async function rejectRetentionRelease(planId: number) {
    if (!selected || !retentionReleaseRejectionReason.trim()) return;
    setBusy(true); setError('');
    try {
      await api('/api/samples/'+selected.id+'/retention-plans/'+planId+'/reject-release',token,{
        method:'POST', body:JSON.stringify({reason:retentionReleaseRejectionReason}),
      });
      setRetentionReleaseRejectionReason('');
      setRetentionPlans(await api<SampleRetentionPlan[]>('/api/samples/'+selected.id+'/retention-plans',token));
      await refreshRetentionDue();
      onReviewed();
    } catch(e) { setError(e instanceof Error ? e.message : '留样释放驳回失败'); }
    finally { setBusy(false); }
  }
  const incomingPending = transfers.filter(x=>x.status==='pending' && x.recipient_user_id===userId);
  const aliquotAllocated = aliquots.reduce((total,x)=>total+x.quantity,0);
  const aliquotRemaining = selected ? selected.quantity-aliquotAllocated : 0;
  return <div className="dashboard-grid">
    <article className="panel">
      <div className="panel-head"><div><h2>实验室样品接收台账</h2><p>登记信息与独立接收检验分开，保留接收判定证据</p></div></div>
      <DataTable columns={['样品编号','型号','申报数量','接收检验','样品状态','当前保管位置']} rows={samples.map(x=>[x.sample_code,x.model,String(x.quantity),label(x.receipt_status),label(x.status),x.current_location || '尚未登记'])} empty="暂无样品记录"/>
      <p className="muted">样品必须由不同于登记人的人员完成接收检验并作出接受判定，才允许创建检测任务。条件接收样品进入隔离状态，不能开始检测。</p>
    </article>
    <article className="panel opto-form">
      <h2>样品接收检验与判定</h2>
      {error && <p className="error" role="alert">{error}</p>}
      {!canManage && <p className="muted">当前账号没有样品接收管理权限。</p>}
      <form className="form-grid" onSubmit={submit}>
        <label className="wide">选择待检样品<select required value={sampleId} onChange={e=>{const id=e.target.value;setSampleId(id);const item=samples.find(x=>String(x.id)===id);setQuantity(String(item?.quantity??1));setPackaging('intact');setSeal('intact');setIdentificationMatch(true);setDecision('accepted');setConditionNotes('');setDiscrepancyNotes('');}}><option value="">请选择样品</option>{reviewable.map(x=><option key={x.id} value={x.id}>{x.sample_code} · {x.model} · {label(x.receipt_status)}</option>)}</select></label>
        {selected && <p className="muted wide">合同申报数量：{selected.quantity}；样品由独立接收人员核对。</p>}
        <label>实际接收数量<input type="number" min="1" required value={quantity} onChange={e=>setQuantity(e.target.value)}/></label>
        <label>外包装状态<select value={packaging} onChange={e=>setPackaging(e.target.value)}><option value="intact">完好</option><option value="damaged">破损</option><option value="unknown">无法确认</option></select></label>
        <label>封签状态<select value={seal} onChange={e=>setSeal(e.target.value)}><option value="intact">完好</option><option value="broken">破损</option><option value="missing">缺失</option><option value="not_applicable">不适用</option><option value="unknown">无法确认</option></select></label>
        <label className="check-row"><input type="checkbox" checked={identificationMatch} onChange={e=>setIdentificationMatch(e.target.checked)}/> 样品标识与委托资料一致</label>
        <label>接收判定<select value={decision} onChange={e=>setDecision(e.target.value as ReceiptDecision)}><option value="accepted">接受，可安排检测</option><option value="conditional">条件接受，隔离待处理</option><option value="rejected">拒收</option></select></label>
        <label className="wide">样品外观 / 状态描述<textarea rows={2} value={conditionNotes} onChange={e=>setConditionNotes(e.target.value)} placeholder="记录外观、包装、标识、ESD防护、受潮或其他观察"/></label>
        <label className="wide">差异、异常及客户沟通记录{decision!=='accepted'?'（必填）':'（如有未解决差异请改为条件接受）'}<textarea rows={3} value={discrepancyNotes} onChange={e=>setDiscrepancyNotes(e.target.value)} placeholder="数量差异、封签异常、型号/批次不符、损坏及客户确认情况"/></label>
        <button className="primary" type="submit" disabled={!canManage || busy || !selected || (decision!=='accepted' && !discrepancyNotes.trim()) || (decision==='accepted' && (Number(quantity)!==selected.quantity || packaging!=='intact' || seal==='broken' || !identificationMatch || !!discrepancyNotes.trim()))}>{busy?'提交中…':'保存接收检验判定'}</button>
      </form>
    </article>

    <article className="panel opto-form wide">
      <h2>样品保管位置与双人交接</h2>
      <p className="muted">交接发起人记录发出位置、目标位置和样品状态；指定接收人本人确认后，系统才更新当前保管位置。交接未确认期间，不会提前变更保管位置。</p>
      <label className="wide">选择已接收样品<select value={sampleId} onChange={e=>{const id=e.target.value;setSampleId(id);const item=samples.find(x=>String(x.id)===id);setFromLocation(item?.current_location || '');setToLocation('');setRecipientId('');setDispatchCondition('');setSelectedTransferId('');setReceivedCondition('');setTransferNotes('');}}><option value="">请选择样品</option>{samples.filter(x=>x.receipt_status==='accepted').map(x=><option key={x.id} value={x.id}>{x.sample_code} · {x.model} · {x.current_location || '未登记位置'}</option>)}</select></label>
      {selected && <>
        <form className="form-grid" onSubmit={dispatchCustody}>
          <label>发出位置<input required maxLength={200} value={fromLocation} onChange={e=>setFromLocation(e.target.value)} placeholder="如：样品接收区 A 柜"/></label>
          <label>目标位置<input required maxLength={200} value={toLocation} onChange={e=>setToLocation(e.target.value)} placeholder="如：可靠性实验室 2 号柜"/></label>
          <label>指定接收人<select required value={recipientId} onChange={e=>setRecipientId(e.target.value)}><option value="">选择实验室接收人员</option>{custodians.filter(x=>x.id!==userId).map(x=><option key={x.id} value={x.id}>{x.full_name}（{x.username}）</option>)}</select></label>
          <label className="wide">发出时样品状态<textarea required rows={2} maxLength={2000} value={dispatchCondition} onChange={e=>setDispatchCondition(e.target.value)} placeholder="记录数量、包装、封签、ESD 防护、样品外观及附件"/></label>
          <button className="primary" type="submit" disabled={!canManage || busy || !fromLocation.trim() || !toLocation.trim() || !recipientId || Number(recipientId)===userId || !dispatchCondition.trim()}>发起双人交接</button>
        </form>
        <div className="table-wrap"><DataTable columns={['交接编号','起点','终点','发出人','接收人','状态','发出时状态','接收时状态']} rows={transfers.map(x=>[String(x.id),x.from_location,x.to_location,String(x.sender_user_id),String(x.recipient_user_id),label(x.status),x.dispatch_condition,x.received_condition || '待接收确认'])} empty="该样品暂无交接记录"/></div>
        {incomingPending.length>0 && <form className="form-grid" onSubmit={confirmCustody}>
          <h3 className="wide">待你本人确认的交接</h3>
          <label className="wide">选择交接<select required value={selectedTransferId} onChange={e=>setSelectedTransferId(e.target.value)}><option value="">请选择待确认交接</option>{incomingPending.map(x=><option key={x.id} value={x.id}>#{x.id}：{x.from_location} → {x.to_location}</option>)}</select></label>
          <label>接收判定<select value={transferDecision} onChange={e=>setTransferDecision(e.target.value as 'accepted'|'rejected')}><option value="accepted">接收</option><option value="rejected">拒绝接收</option></select></label>
          <label className="wide">实际接收时样品状态<textarea required rows={2} maxLength={2000} value={receivedCondition} onChange={e=>setReceivedCondition(e.target.value)} placeholder="核对数量、封签、包装、ESD 防护和样品外观"/></label>
          <label className="wide">拒收原因 / 差异说明<textarea rows={2} maxLength={2000} value={transferNotes} onChange={e=>setTransferNotes(e.target.value)} placeholder="拒收时必填，记录差异和处理意见"/></label>
          <button className="primary" type="submit" disabled={busy || !selectedTransferId || !receivedCondition.trim() || (transferDecision==='rejected' && !transferNotes.trim())}>确认交接结果</button>
        </form>}
      </>}
    </article>

    <article className="panel opto-form wide">
      <h2>样品分样 / 制样及独立复核</h2>
      <p className="muted">每个分样单元追溯原始样品、数量、用途、受控制样方法版本、制样条件和存放位置。分样先保存为草稿，由另一名实验室人员复核批准后才可使用。草稿同样占用母样数量，避免重复分配。</p>
      {selected && <p className="muted">母样申报数量：{selected.quantity} pcs；已分配：{aliquotAllocated} pcs；剩余未分配：{aliquotRemaining} pcs。</p>}
      {selected && <form className="form-grid" onSubmit={createAliquot}>
        <label>分样编号<input required maxLength={100} value={aliquotCode} onChange={e=>setAliquotCode(e.target.value)} placeholder="如：SAMPLE-001-A"/></label>
        <label>分样数量（pcs）<input type="number" min="1" max={Math.max(1,aliquotRemaining)} required value={aliquotQuantity} onChange={e=>setAliquotQuantity(e.target.value)}/></label>
        <label className="wide">分样用途<input required maxLength={240} value={aliquotPurpose} onChange={e=>setAliquotPurpose(e.target.value)} placeholder="如：CTR 初测、可靠性试验、FA 留样"/></label>
        <label>受控制样方法<select required value={prepMethodId} onChange={e=>{setPrepMethodId(e.target.value);const m=prepMethods.find(x=>String(x.id)===e.target.value);setPrepMethodVersion(m?.current_version || '');}}><option value="">选择有效受控文件</option>{prepMethods.map(x=><option key={x.id} value={x.id}>{x.document_code} · {x.title} · {x.current_version}</option>)}</select></label>
        <label>方法版本<input required readOnly value={prepMethodVersion} placeholder="选择方法后自动带出"/></label>
        <label className="wide">制样条件 / 操作记录<textarea required rows={2} maxLength={2000} value={prepCondition} onChange={e=>setPrepCondition(e.target.value)} placeholder="按受控方法记录操作步骤、环境条件、防静电及异常情况"/></label>
        <label className="wide">分样存放位置<input required maxLength={200} value={aliquotStorage} onChange={e=>setAliquotStorage(e.target.value)} placeholder="如：ESD 样品柜 B-02"/></label>
        <button className="primary" type="submit" disabled={!canManage || busy || !aliquotCode.trim() || !aliquotPurpose.trim() || !prepMethodId || !prepMethodVersion || !prepCondition.trim() || !aliquotStorage.trim() || Number(aliquotQuantity)<1 || Number(aliquotQuantity)>aliquotRemaining}>保存分样草稿</button>
      </form>}
      <DataTable columns={['分样编号','数量','用途','受控制样方法','版本','存放位置','状态','制样人','复核人']} rows={aliquots.map(x=>[x.aliquot_code,String(x.quantity)+' '+x.unit,x.purpose,String(x.preparation_method_document_id),x.preparation_method_version,x.storage_location,label(x.status),String(x.prepared_by),x.approved_by?String(x.approved_by):'待独立复核'])} empty="该样品尚未分样"/>
      {aliquots.filter(x=>x.status==='draft' && x.prepared_by!==userId).map(x=><button key={x.id} className="secondary" disabled={!canManage || busy} onClick={()=>approveAliquot(x.id)}>独立复核并批准 {x.aliquot_code}</button>)}
      {!selected && <p className="muted">请先在上方选择已通过接收检验的样品。</p>}
      {selected && prepMethods.length===0 && <p className="muted">当前账号无法读取受控文件，或尚无有效受控文件；请先建立并批准适用的制样方法。</p>}
    </article>
    <article className="panel opto-form wide">
      <h2>样品留存期限与到期预警</h2>
      <p className="muted">留存计划按母样或已批准分样单元管理。每次调整生成新修订版，原有效版本保留；制订人与批准人必须分离。到期预警显示已过期及未来 30 天内到期的有效计划。</p>
      {selected && <form className="form-grid" onSubmit={createRetentionPlan}>
        <label>留存对象<select value={retentionAliquotId} onChange={e=>setRetentionAliquotId(e.target.value)}><option value="">母样整体</option>{aliquots.filter(x=>x.status==='available').map(x=><option key={x.id} value={x.id}>{x.aliquot_code} · {x.quantity} pcs</option>)}</select></label>
        <label>留存截止时间<input type="datetime-local" required value={retentionUntil} onChange={e=>setRetentionUntil(e.target.value)}/></label>
        <label>保管责任人<select required value={retentionOwnerId} onChange={e=>setRetentionOwnerId(e.target.value)}><option value="">选择责任人</option>{custodians.map(x=><option key={x.id} value={x.id}>{x.full_name}（{x.username}）</option>)}</select></label>
        <label>存放位置<input required maxLength={200} value={retentionLocation} onChange={e=>setRetentionLocation(e.target.value)} placeholder="样品柜 / ESD 区 / 冷藏柜"/></label>
        <label className="wide">保管条件<textarea required rows={2} maxLength={2000} value={retentionConditions} onChange={e=>setRetentionConditions(e.target.value)} placeholder="按合同/方法要求记录温湿度、ESD、防潮、防尘、避光等"/></label>
        <label className="wide">设定 / 变更原因<textarea required rows={2} maxLength={2000} value={retentionReason} onChange={e=>setRetentionReason(e.target.value)} placeholder="记录合同约定、客户要求或变更依据"/></label>
        <button className="primary" type="submit" disabled={!canManage || busy || !retentionUntil || !retentionOwnerId || !retentionLocation.trim() || !retentionConditions.trim() || !retentionReason.trim()}>提交留存计划草稿</button>
      </form>}
      <DataTable columns={['修订','对象','留存截止','位置','保管责任人','状态','制订人','批准人']} rows={retentionPlans.map(x=>[String(x.revision),x.aliquot_id?('分样 #'+x.aliquot_id):'母样',new Date(x.retention_until).toLocaleString(),x.storage_location,String(x.responsible_user_id),label(x.status),String(x.created_by),x.approved_by?String(x.approved_by):'待独立批准'])} empty="尚未建立留存计划"/>
      {retentionPlans.filter(x=>x.status==='draft' && x.created_by!==userId).map(x=><button key={x.id} className="secondary" disabled={!canManage || busy} onClick={()=>approveRetentionPlan(x.id)}>独立批准留存计划 R{x.revision}</button>)}
      {retentionPlans.filter(x=>x.status==='active' && new Date(x.retention_until).getTime()<=Date.now() && x.created_by!==userId && x.approved_by!==userId).map(x=><div className="form-grid" key={'release-request-'+x.id}>
        <p className="wide muted">留样计划 R{x.revision} 已到期。释放申请需由非计划制订人、非原批准人提出，并附申请依据。</p>
        <label className="wide">释放申请原因<textarea rows={2} maxLength={2000} value={retentionReleaseReason} onChange={e=>setRetentionReleaseReason(e.target.value)} placeholder="说明留样期满及拟释放原因"/></label>
        <label className="wide">申请证据引用<input maxLength={1000} value={retentionReleaseRequestEvidence} onChange={e=>setRetentionReleaseRequestEvidence(e.target.value)} placeholder="客户确认、合同条款或批准记录编号"/></label>
        <button className="secondary" disabled={!canManage || busy || !retentionReleaseReason.trim() || !retentionReleaseRequestEvidence.trim()} onClick={()=>requestRetentionRelease(x.id)}>提交释放审核 R{x.revision}</button>
      </div>)}
      {retentionPlans.filter(x=>x.status==='release_requested' && x.created_by!==userId && x.approved_by!==userId && x.release_requested_by!==userId).map(x=><div className="form-grid" key={'release-review-'+x.id}>
        <p className="wide muted">释放申请待独立审核：原因 {x.release_request_reason || '—'}；申请依据 {x.release_request_evidence || '—'}；申请人 #{x.release_requested_by}</p>
        <label className="wide">批准证据引用<input maxLength={1000} value={retentionReleaseApprovalEvidence} onChange={e=>setRetentionReleaseApprovalEvidence(e.target.value)} placeholder="独立审核记录 / 客户授权编号"/></label>
        <button className="secondary" disabled={!canManage || busy || !retentionReleaseApprovalEvidence.trim()} onClick={()=>approveRetentionRelease(x.id)}>独立批准释放 R{x.revision}</button>
        <label className="wide">驳回原因<textarea rows={2} maxLength={2000} value={retentionReleaseRejectionReason} onChange={e=>setRetentionReleaseRejectionReason(e.target.value)} placeholder="说明不批准释放的原因"/></label>
        <button className="secondary" disabled={!canManage || busy || !retentionReleaseRejectionReason.trim()} onClick={()=>rejectRetentionRelease(x.id)}>驳回释放申请 R{x.revision}</button>
      </div>)}
      <h3>未来 30 天到期 / 已逾期计划</h3>
      <DataTable columns={['样品 ID','计划修订','留存截止','存放位置','责任人','状态']} rows={retentionDue.map(x=>[String(x.sample_id),'R'+x.revision,new Date(x.retention_until).toLocaleString(),x.storage_location,String(x.responsible_user_id),new Date(x.retention_until).getTime()<Date.now()?'已逾期':'即将到期'])} empty="暂无即将到期或逾期的有效留存计划"/>
      <div className="form-actions"><span className="muted">已加载 {retentionDue.length} / {retentionDueTotal} 条到期计划</span>{retentionDueHasMore&&<button className="secondary" type="button" disabled={retentionDueLoadingMore} onClick={async()=>{setRetentionDueLoadingMore(true);try{const page=await api<{items:SampleRetentionPlan[];total:number;has_more:boolean}>('/api/sample-retention-due/paged?within_days=30&limit=100&offset='+retentionDue.length,token);setRetentionDue(current=>[...current,...page.items]);setRetentionDueTotal(page.total);setRetentionDueHasMore(page.has_more);}catch(e){setError(e instanceof Error?e.message:'加载更多到期留样计划失败');}finally{setRetentionDueLoadingMore(false);}}}>{retentionDueLoadingMore?'加载中…':'加载更多到期计划'}</button>}</div>
      {!selected && <p className="muted">请选择样品以制定或查看其留存计划。</p>}
    </article>

    <article className="panel opto-form wide">
      <h2>样品归还 / 销毁与客户授权</h2>
      <p className="muted">归还或销毁必须有客户授权依据；申请、审批、实际执行分别留痕。整份母样处置前，所有已制备分样必须先完成各自处置，且不能存在未完成检测任务。销毁须指定独立见证人。</p>
      {selected && <form className="form-grid" onSubmit={createDisposition}>
        <label>处置对象<select value={dispositionAliquotId} onChange={e=>setDispositionAliquotId(e.target.value)}><option value="">整份母样</option>{aliquots.filter(x=>x.status==='available').map(x=><option key={x.id} value={x.id}>{x.aliquot_code} · {x.quantity} pcs</option>)}</select></label>
        <label>处置方式<select value={dispositionAction} onChange={e=>setDispositionAction(e.target.value as 'return_to_customer'|'destroy')}><option value="return_to_customer">归还客户</option><option value="destroy">销毁</option></select></label>
        <label className="wide">客户授权依据<input required maxLength={500} value={authorizationReference} onChange={e=>setAuthorizationReference(e.target.value)} placeholder="客户邮件编号、签字确认、合同条款或授权文件编号"/></label>
        <label className="wide">处置原因<textarea required rows={2} maxLength={2000} value={dispositionReason} onChange={e=>setDispositionReason(e.target.value)} placeholder="如：合同留存期满、客户书面要求提前归还"/></label>
        {dispositionAction==='return_to_customer' ? <label className="wide">客户接收人姓名<input required maxLength={200} value={customerRecipient} onChange={e=>setCustomerRecipient(e.target.value)}/></label> : <>
          <label>销毁方式<input required maxLength={500} value={dispositionMethod} onChange={e=>setDispositionMethod(e.target.value)} placeholder="按实验室批准的销毁程序"/></label>
          <label>独立见证人<select required value={witnessId} onChange={e=>setWitnessId(e.target.value)}><option value="">选择见证人</option>{custodians.filter(x=>x.id!==userId).map(x=><option key={x.id} value={x.id}>{x.full_name}（{x.username}）</option>)}</select></label>
        </>}
        <button className="primary" type="submit" disabled={!canManage || busy || !authorizationReference.trim() || !dispositionReason.trim() || (dispositionAction==='destroy' && (!dispositionMethod.trim() || !witnessId)) || (dispositionAction==='return_to_customer' && !customerRecipient.trim())}>提交处置申请</button>
      </form>}
      <DataTable columns={['编号','对象','方式','授权依据','申请人','审批人','状态','执行人','执行证据']} rows={dispositions.map(x=>[String(x.id),x.aliquot_id?('分样 #'+x.aliquot_id):'母样',x.action==='destroy'?'销毁':'归还客户',x.customer_authorization_reference,String(x.requested_by),x.approved_by?String(x.approved_by):'待审批',label(x.status),x.completed_by?String(x.completed_by):'待执行',x.completion_evidence||'—'])} empty="暂无样品处置记录"/>
      {dispositions.filter(x=>x.status==='requested' && x.requested_by!==userId).map(x=><div className="form-grid" key={'disposition-review-'+x.id}>
        <button className="secondary" disabled={!canManage || busy} onClick={()=>approveDisposition(x.id)}>独立审批处置申请 #{x.id}</button>
        <label className="wide">驳回原因<textarea rows={2} maxLength={2000} value={dispositionRejectReason} onChange={e=>setDispositionRejectReason(e.target.value)} placeholder="说明授权、样品状态或处置依据不符合要求的原因"/></label>
        <button className="secondary" disabled={!canManage || busy || !dispositionRejectReason.trim()} onClick={()=>rejectDisposition(x.id)}>驳回处置申请 #{x.id}</button>
      </div>)}
      {dispositions.filter(x=>x.status==='rejected').map(x=><p className="muted" key={'disposition-rejected-'+x.id}>处置申请 #{x.id} 已驳回：{x.rejection_reason || '未提供原因'}（审核人 #{x.rejected_by}）</p>)}
      {selected && <form className="form-grid" onSubmit={completeDisposition}>
        <label className="wide">选择已批准的处置申请<select required value={completionDispositionId} onChange={e=>setCompletionDispositionId(e.target.value)}><option value="">选择待执行申请</option>{dispositions.filter(x=>x.status==='approved' && x.requested_by!==userId && x.approved_by!==userId && (!x.witness_user_id || x.witness_user_id!==userId)).map(x=><option key={x.id} value={x.id}>#{x.id} · {x.action==='destroy'?'销毁':'归还客户'} · {x.aliquot_id?'分样 #'+x.aliquot_id:'母样'}</option>)}</select></label>
        <label className="wide">实际执行证据<input required maxLength={1000} value={completionEvidence} onChange={e=>setCompletionEvidence(e.target.value)} placeholder="签收单编号、销毁证明、照片/附件受控引用等"/></label>
        <button className="primary" type="submit" disabled={busy || !completionDispositionId || !completionEvidence.trim()}>记录实际处置完成</button>
      </form>}
    </article>
  </div>;
}



type TechnicalScopeForm = {
  scope_code:string;revision:string;product_family:string;test_stage:string;test_item:string;
  parameter_code:string;method_document_id:string;method_version:string;range_min:string;range_max:string;
  unit:string;facility:string;measurement_uncertainty:string;decision_rule:string;change_reason:string;
};
function LaboratoryTechnicalScopeWorkspace({token,canManage,canApprove}:{token:string;canManage:boolean;canApprove:boolean}){
  const empty:TechnicalScopeForm={scope_code:'OPTO-FINAL',revision:'1',product_family:'Optocoupler',test_stage:'final',test_item:'',parameter_code:'CTR',method_document_id:'',method_version:'',range_min:'',range_max:'',unit:'',facility:'',measurement_uncertainty:'',decision_rule:'',change_reason:'首次建立实验室检测能力范围'};
  const [form,setForm]=useState<TechnicalScopeForm>(empty);const [items,setItems]=useState<LaboratoryTechnicalScope[]>([]);
  const [busy,setBusy]=useState(false);const [error,setError]=useState('');
  async function load(){setItems(await api<LaboratoryTechnicalScope[]>('/api/laboratory/technical-scopes',token));}
  useEffect(()=>{void load().catch(e=>setError(e instanceof Error?e.message:'加载检测能力范围失败'));},[token]);
  async function create(event:React.FormEvent){event.preventDefault();setBusy(true);setError('');try{
    await api<LaboratoryTechnicalScope>('/api/laboratory/technical-scopes',token,{method:'POST',body:JSON.stringify({
      ...form,revision:Number(form.revision),method_document_id:Number(form.method_document_id),
      range_min:form.range_min===''?null:Number(form.range_min),range_max:form.range_max===''?null:Number(form.range_max),
      measurement_uncertainty:form.measurement_uncertainty||null,
    })});setForm(empty);await load();
  }catch(e){setError(e instanceof Error?e.message:'创建能力范围失败');}finally{setBusy(false);}}
  async function approve(item:LaboratoryTechnicalScope){setBusy(true);setError('');try{
    await api<LaboratoryTechnicalScope>('/api/laboratory/technical-scopes/'+item.id+'/approve',token,{method:'POST'});await load();
  }catch(e){setError(e instanceof Error?e.message:'批准能力范围失败');}finally{setBusy(false);}}
  return <div className="dashboard-grid">
    {error&&<div className="error-banner wide" role="alert">{error}<button onClick={()=>setError('')}>关闭</button></div>}
    <article className="panel opto-form"><h2>独立实验室检测能力范围</h2>
      <p className="muted">按产品族、检测阶段、检测项目、参数、方法版本、测量范围、检测地点和判定规则建立受控能力范围。这里只记录实验室已确认的能力，不自动宣称 CNAS 认可；量程与不确定度须依据实际验证数据填写。</p>
      <form className="form-grid" onSubmit={create}>
        <label>范围编号<input required value={form.scope_code} onChange={e=>setForm({...form,scope_code:e.target.value})}/></label>
        <label>修订版<input type="number" min="1" required value={form.revision} onChange={e=>setForm({...form,revision:e.target.value})}/></label>
        <label>产品族<input required value={form.product_family} onChange={e=>setForm({...form,product_family:e.target.value})}/></label>
        <label>检测阶段<select value={form.test_stage} onChange={e=>setForm({...form,test_stage:e.target.value})}><option value="final">Final</option><option value="reliability">Reliability</option><option value="fa">FA</option><option value="electrical">Electrical</option><option value="package">Package</option><option value="other">Other</option></select></label>
        <label>检测项目<input required value={form.test_item} onChange={e=>setForm({...form,test_item:e.target.value})}/></label>
        <label>参数代码<input required value={form.parameter_code} onChange={e=>setForm({...form,parameter_code:e.target.value})} placeholder="CTR / VF / VCE_SAT / ICEO"/></label>
        <label>受控方法文件 ID<input type="number" min="1" required value={form.method_document_id} onChange={e=>setForm({...form,method_document_id:e.target.value})}/></label>
        <label>方法版本<input required value={form.method_version} onChange={e=>setForm({...form,method_version:e.target.value})}/></label>
        <label>范围下限<input type="number" step="any" value={form.range_min} onChange={e=>setForm({...form,range_min:e.target.value})}/></label>
        <label>范围上限<input type="number" step="any" value={form.range_max} onChange={e=>setForm({...form,range_max:e.target.value})}/></label>
        <label>单位<input required value={form.unit} onChange={e=>setForm({...form,unit:e.target.value})}/></label>
        <label>检测地点<input required value={form.facility} onChange={e=>setForm({...form,facility:e.target.value})}/></label>
        <label className="wide">测量不确定度说明<textarea rows={2} value={form.measurement_uncertainty} onChange={e=>setForm({...form,measurement_uncertainty:e.target.value})} placeholder="仅填写已评定并批准的不确定度说明"/></label>
        <label className="wide">判定规则<textarea required rows={2} value={form.decision_rule} onChange={e=>setForm({...form,decision_rule:e.target.value})} placeholder="记录适用的判定规则及符合性声明方式"/></label>
        <label className="wide">建立 / 修订原因<textarea required rows={2} value={form.change_reason} onChange={e=>setForm({...form,change_reason:e.target.value})}/></label>
        <button className="primary" type="submit" disabled={!canManage||busy}>{busy?'保存中…':'保存能力范围草稿'}</button>
      </form>{!canManage&&<p className="muted">当前账号没有能力范围管理权限。</p>}
    </article>
    <article className="panel"><div className="panel-head"><div><h2>能力范围版本台账</h2><p>批准人须与建立人分离；新修订批准后旧版自动转为 superseded</p></div><button className="secondary" onClick={()=>void load()}>刷新</button></div>
      <DataTable columns={['范围编号','版本','产品族','阶段','参数','量程','方法','地点','状态']} rows={items.map(x=>[x.scope_code,'R'+x.revision,x.product_family,x.test_stage,x.parameter_code,(x.range_min??'未声明')+' ～ '+(x.range_max??'未声明')+' '+x.unit,x.method_version,x.facility,label(x.status)])} empty="暂无能力范围记录"/>
      {items.filter(x=>x.status==='draft').map(x=><div className="form-actions" key={x.id}><b>{x.scope_code} R{x.revision} · {x.parameter_code}</b>{canApprove&&<button className="secondary" disabled={busy} onClick={()=>void approve(x)}>独立批准</button>}</div>)}
    </article>


  </div>;
}


function LaboratoryComplaintWorkspace({token,customers,samples,userId,canManage,canInvestigate,canReview,canClose,canReopen}:{token:string;customers:Customer[];samples:Sample[];userId:number;canManage:boolean;canInvestigate:boolean;canReview:boolean;canClose:boolean;canReopen:boolean}){
  const now=new Date().toISOString().slice(0,16);
  const [items,setItems]=useState<LaboratoryComplaint[]>([]);
  const [total,setTotal]=useState(0);const [hasMore,setHasMore]=useState(false);const [loadingMore,setLoadingMore]=useState(false);
  const [code,setCode]=useState('');const [customerId,setCustomerId]=useState('');const [sampleId,setSampleId]=useState('');
  const [reportId,setReportId]=useState('');const [laboratoryReportId,setLaboratoryReportId]=useState('');const [source,setSource]=useState('customer');const [subject,setSubject]=useState('');
  const [description,setDescription]=useState('');const [receivedAt,setReceivedAt]=useState(now);
  const [selectedId,setSelectedId]=useState('');const [assignee,setAssignee]=useState('');const [assignmentNotes,setAssignmentNotes]=useState('');const [events,setEvents]=useState<LaboratoryComplaintEvent[]>([]);const [eventTotal,setEventTotal]=useState(0);const [eventHasMore,setEventHasMore]=useState(false);const [loadingMoreEvents,setLoadingMoreEvents]=useState(false);
  const [investigation,setInvestigation]=useState({investigation_summary:'',root_cause:'',corrective_action:'',proposed_response:''});
  const [reviewNotes,setReviewNotes]=useState('');const [delivery,setDelivery]=useState('email');const [evidence,setEvidence]=useState('');
  const [dispatchNotes,setDispatchNotes]=useState('');const [closureNotes,setClosureNotes]=useState('');const [reopenReason,setReopenReason]=useState('');
  const [busy,setBusy]=useState(false);const [error,setError]=useState('');
  const selected=items.find(x=>String(x.id)===selectedId);
  async function load(){const page=await api<{items:LaboratoryComplaint[];total:number;has_more:boolean}>('/api/laboratory/complaints/paged?limit=100&offset=0',token);setItems(page.items);setTotal(page.total);setHasMore(page.has_more);}
  async function loadMore(){if(loadingMore||!hasMore)return;setLoadingMore(true);setError('');try{const page=await api<{items:LaboratoryComplaint[];total:number;has_more:boolean}>('/api/laboratory/complaints/paged?limit=100&offset='+items.length,token);setItems(current=>[...current,...page.items]);setTotal(page.total);setHasMore(page.has_more);}catch(e){setError(e instanceof Error?e.message:'加载更多投诉记录失败');}finally{setLoadingMore(false);}}
  useEffect(()=>{if(!selectedId){setEvents([]);setEventTotal(0);setEventHasMore(false);return;}let active=true;api<{items:LaboratoryComplaintEvent[];total:number;has_more:boolean}>('/api/laboratory/complaints/'+selectedId+'/events/paged?limit=100&offset=0',token).then(page=>{if(active){setEvents(page.items);setEventTotal(page.total);setEventHasMore(page.has_more);}}).catch(e=>{if(active)setError(e instanceof Error?e.message:'加载投诉处理轨迹失败')});return()=>{active=false};},[selectedId,token]);
  async function loadMoreEvents(){if(loadingMoreEvents||!eventHasMore||!selectedId)return;setLoadingMoreEvents(true);setError('');try{const page=await api<{items:LaboratoryComplaintEvent[];total:number;has_more:boolean}>('/api/laboratory/complaints/'+selectedId+'/events/paged?limit=100&offset='+events.length,token);setEvents(current=>[...current,...page.items]);setEventTotal(page.total);setEventHasMore(page.has_more);}catch(e){setError(e instanceof Error?e.message:'加载更多投诉处理轨迹失败');}finally{setLoadingMoreEvents(false);}}
  useEffect(()=>{void load().catch(e=>setError(e instanceof Error?e.message:'加载投诉台账失败'));},[token]);
  async function create(event:React.FormEvent){event.preventDefault();setBusy(true);setError('');try{
    await api<LaboratoryComplaint>('/api/laboratory/complaints',token,{method:'POST',body:JSON.stringify({
      complaint_code:code,customer_id:Number(customerId),sample_id:sampleId?Number(sampleId):null,
      report_id:reportId?Number(reportId):null,laboratory_report_id:laboratoryReportId?Number(laboratoryReportId):null,source,subject,description,received_at:new Date(receivedAt).toISOString(),
    })});setCode('');setSubject('');setDescription('');setSampleId('');setReportId('');setLaboratoryReportId('');await load();
  }catch(e){setError(e instanceof Error?e.message:'登记投诉失败');}finally{setBusy(false);}}
  async function action(path:string,body:unknown){if(!selected)return;setBusy(true);setError('');try{
    await api<LaboratoryComplaint>('/api/laboratory/complaints/'+selected.id+'/'+path,token,{method:'POST',body:JSON.stringify(body)});
    await load();
  }catch(e){setError(e instanceof Error?e.message:'投诉流程操作失败');}finally{setBusy(false);}}
  return <div className="dashboard-grid">
    {error&&<div className="error-banner wide" role="alert">{error}<button onClick={()=>setError('')}>关闭</button></div>}
    <article className="panel opto-form"><h2>登记客户投诉 / 检测申诉</h2>
      <p className="muted">适用于客户对检测过程、样品处理、报告内容或服务提出的投诉/申诉。投诉登记、调查、回复审核、客户回复和关闭分岗留痕。</p>
      <form className="form-grid" onSubmit={create}>
        <label>投诉编号<input required value={code} onChange={e=>setCode(e.target.value)} placeholder="CMP-2026-001"/></label>
        <label>客户<select required value={customerId} onChange={e=>{setCustomerId(e.target.value);setSampleId('');}}><option value="">选择客户</option>{customers.map(x=><option key={x.id} value={x.id}>{x.customer_code} · {x.name}</option>)}</select></label>
        <label>关联样品（可选）<select value={sampleId} onChange={e=>setSampleId(e.target.value)}><option value="">不关联样品</option>{samples.filter(x=>!customerId||x.customer_id===Number(customerId)).map(x=><option key={x.id} value={x.id}>{x.sample_code} · {x.model}</option>)}</select></label>
        <label>关联报告 ID（可选）<input type="number" min="1" value={reportId} onChange={e=>setReportId(e.target.value)}/></label>
        <label>关联光耦实验室报告 ID（可选，须已批准并交付）<input type="number" min="1" value={laboratoryReportId} onChange={e=>setLaboratoryReportId(e.target.value)}/></label>
        <label>来源<select value={source} onChange={e=>setSource(e.target.value)}><option value="customer">客户</option><option value="regulatory">监管 / 认可相关方</option><option value="other">其他</option></select></label>
        <label>收到时间<input type="datetime-local" required value={receivedAt} onChange={e=>setReceivedAt(e.target.value)}/></label>
        <label className="wide">投诉 / 申诉主题<input required value={subject} onChange={e=>setSubject(e.target.value)}/></label>
        <label className="wide">事实描述<textarea required minLength={5} rows={3} value={description} onChange={e=>setDescription(e.target.value)}/></label>
        <button className="primary" type="submit" disabled={!canManage||busy||!customerId}>{busy?'保存中…':'登记投诉'}</button>
      </form>{!canManage&&<p className="muted">当前账号没有投诉登记权限。</p>}
    </article>
    <article className="panel"><div className="panel-head"><div><h2>投诉 / 申诉台账</h2><p>已加载 {items.length} / {total} 条记录</p></div><button className="secondary" onClick={()=>void load()}>刷新</button></div>
      <DataTable columns={['编号','客户 ID','主题','关联样品','关联报告','状态','调查人']} rows={items.map(x=>[x.complaint_code,String(x.customer_id),x.subject,x.sample_id?String(x.sample_id):'—',x.laboratory_report_id?('光耦报告 #'+x.laboratory_report_id):x.report_id?('通用报告 #'+x.report_id):'—',label(x.status),x.assigned_to?String(x.assigned_to):'待分派'])} empty="暂无投诉记录"/>{hasMore&&<button className="secondary" onClick={()=>void loadMore()} disabled={loadingMore}>{loadingMore?"加载中…":"加载更多投诉记录"}</button>}
      <label className="wide">选择处理记录<select value={selectedId} onChange={e=>setSelectedId(e.target.value)}><option value="">请选择投诉</option>{items.map(x=><option key={x.id} value={x.id}>{x.complaint_code} · {x.subject} · {label(x.status)}</option>)}</select></label>
      {selected&&<>
        <p className="muted">登记人用户 ID：{selected.created_by}；当前状态：{label(selected.status)}</p>
        <div className="wide"><h3>投诉处理轨迹（已加载 {events.length} / {eventTotal} 条）</h3><DataTable columns={['时间','操作','状态变化','操作人','记录']} rows={events.map(x=>[new Date(x.occurred_at).toLocaleString(),label(x.action),(x.from_status||'—')+' → '+label(x.to_status),String(x.actor_user_id),x.notes])} empty="暂无处理轨迹"/>{eventHasMore&&<button className="secondary" onClick={()=>void loadMoreEvents()} disabled={loadingMoreEvents}>{loadingMoreEvents?"加载中…":"加载更多处理轨迹"}</button>}</div>
        {selected.status==='received'&&canManage&&<div className="form-grid">
          <label>指定调查人用户 ID<input type="number" min="1" value={assignee} onChange={e=>setAssignee(e.target.value)}/></label>
          <label className="wide">分派说明<textarea rows={2} value={assignmentNotes} onChange={e=>setAssignmentNotes(e.target.value)} placeholder="说明调查范围、时限和保密要求"/></label>
          <button className="primary" disabled={busy||!assignee||!assignmentNotes.trim()||Number(assignee)===selected.created_by} onClick={()=>void action('assign',{assigned_to:Number(assignee),assignment_notes:assignmentNotes})}>分派调查</button>
        </div>}
        {selected.status==='investigating'&&canInvestigate&&selected.assigned_to===userId&&<div className="form-grid">
          <label className="wide">调查摘要<textarea rows={2} value={investigation.investigation_summary} onChange={e=>setInvestigation({...investigation,investigation_summary:e.target.value})}/></label>
          <label className="wide">根本原因<textarea rows={2} value={investigation.root_cause} onChange={e=>setInvestigation({...investigation,root_cause:e.target.value})}/></label>
          <label className="wide">纠正措施<textarea rows={2} value={investigation.corrective_action} onChange={e=>setInvestigation({...investigation,corrective_action:e.target.value})}/></label>
          <label className="wide">拟回复客户内容<textarea rows={2} value={investigation.proposed_response} onChange={e=>setInvestigation({...investigation,proposed_response:e.target.value})}/></label>
          <button className="primary" disabled={busy||Object.values(investigation).some(v=>!v.trim())} onClick={()=>void action('investigation',investigation)}>提交调查结果</button>
        </div>}
        {selected.status==='response_review'&&canReview&&<div className="form-grid">
          <label className="wide">回复审核意见<textarea rows={2} value={reviewNotes} onChange={e=>setReviewNotes(e.target.value)}/></label>
          <button className="primary" disabled={busy||!reviewNotes.trim()} onClick={()=>void action('response-review',{decision:'approved',review_notes:reviewNotes})}>批准回复</button>
          <button disabled={busy||!reviewNotes.trim()} onClick={()=>void action('response-review',{decision:'rejected',review_notes:reviewNotes})}>退回调查</button>
        </div>}
        {selected.status==='response_approved'&&canManage&&<div className="form-grid">
          <label>回复方式<select value={delivery} onChange={e=>setDelivery(e.target.value)}><option value="email">电子邮件</option><option value="customer_portal">客户门户</option><option value="letter">书面函件</option><option value="other">其他</option></select></label>
          <label>发送证据编号<input value={evidence} onChange={e=>setEvidence(e.target.value)}/></label>
          <label className="wide">发送记录<textarea rows={2} value={dispatchNotes} onChange={e=>setDispatchNotes(e.target.value)}/></label>
          <button className="primary" disabled={busy||!evidence.trim()||!dispatchNotes.trim()} onClick={()=>void action('send-response',{delivery_method:delivery,evidence_reference:evidence,dispatch_notes:dispatchNotes})}>登记已回复客户</button>
        </div>}
        {selected.status==='closed'&&<div className="form-grid">
          <p className="muted wide">该投诉已关闭。重新开启将保留原关闭周期的事件和审计记录，并清空当前处理字段，重新进入分派调查流程。</p>
          <label className="wide">重新开启原因（至少 10 个字符）<textarea rows={2} value={reopenReason} onChange={e=>setReopenReason(e.target.value)} placeholder="例如：收到客户补充证据，需要重新评估原根因和纠正措施"/></label>
          <button className="secondary" disabled={!canReopen||busy||reopenReason.trim().length<10||selected.closed_by===userId||selected.created_by===userId||selected.assigned_to===userId||selected.response_reviewed_by===userId||selected.response_sent_by===userId} onClick={()=>void action('reopen',{reason:reopenReason})}>独立质量负责人重新开启</button>
          {!canReopen&&<p className="muted wide">当前账号没有投诉重新开启权限。</p>}
        </div>}
        {selected.status==='response_sent'&&canClose&&<div className="form-grid">
          <label className="wide">独立关闭确认<textarea rows={2} value={closureNotes} onChange={e=>setClosureNotes(e.target.value)} placeholder="确认回复证据、后续措施及关闭依据"/></label>
          <button className="primary" disabled={busy||!closureNotes.trim()||selected.created_by===userId||selected.assigned_to===userId||selected.response_reviewed_by===userId||selected.response_sent_by===userId} onClick={()=>void action('close',{closure_notes:closureNotes})}>独立关闭投诉</button>
        </div>}
      </>}
    </article>
  </div>;
}


type LabSampleOption = {id:number;sample_code:string;model:string;quantity:number;receipt_status:string;status:string};
type LabProductOption = {id:number;product_code:string;product_name:string;device_family:string};
type LabEquipmentOption = {id:number;equipment_code:string;name:string;status:string;calibration_due_at:string|null;maintenance_due_at:string|null};
type LabMethodOption = {id:number;document_code:string;title:string;current_version:string;status:string};
type LabOptoSpecification = {specification_revision:string;status:string;acceptance_limits:Record<string,{lower?:number|null;upper?:number|null;unit:string}>;required_test_parameters:string[]};

type LabOptoReport = {id:number;report_code:string;version:number;sample_id:number;status:string;content:Record<string,any>;created_by:number;technical_reviewed_by:number|null;approved_by:number|null;revision_reason:string|null;supersedes_report_id?:number|null;created_at:string};
type LabOptoDelivery = {id:number;report_id:number;channel:string;recipient_name:string;recipient_email:string|null;delivered_at:string;evidence_reference:string;notes:string|null;delivered_by:number;replaces_delivery_id?:number|null};
type LabOptoNotice = {id:number;original_report_id:number;replacement_report_id:number|null;original_delivery_id:number;replacement_delivery_id:number|null;notice_type:string;channel:string;recipient_name:string;recipient_email:string|null;notified_at:string;evidence_reference:string;notes:string|null;notified_by:number};
type LabOptoFollowUpEvent = {id:number;notice_id:number;event_type:string;response_due_at:string|null;evidence_reference:string|null;notes:string;recorded_by:number;recorded_at:string};
type LabOptoTraceability = {integrity_status:string;consistency_warnings:Array<Record<string,unknown>>;customer_follow_up:Array<{notice_id:number;notice_type:string;recipient_name:string;status:string;response_due_at:string|null;response_event_id:number|null;escalation_event_id:number|null;escalation_evidence_reference:string|null}>;dispute_quality_links?:Array<{follow_up_event_id:number;complaint_id:number}>};
type LabOptoLineageIntegrity = {integrity_status:string;warnings:Array<Record<string,unknown>>;reports:Array<{report_id:number;report_code:string;version:number;status:string;supersedes_report_id:number|null;created_at:string}>};

type LabOptoImportBatch = {id:number;original_filename:string;file_format:string;file_size:number;sha256:string;sample_id:number;source_headers:string[];template_id?:number|null;template_snapshot?:{id:number;template_code:string;name:string;source_system:string;file_format:string;version:number};retest_of_record_id?:number|null;retest_reason?:string|null;row_count:number;valid_count:number;invalid_count:number;status:string;rows:Array<{source_row:number;unit_identifier:string;parameter_code:string;measured_value:number|null;unit:string;verdict:string|null;source_verdict?:string|null;valid?:boolean;errors:string[]}>};
type LabOptoImportTemplate = {id:number;template_code:string;name:string;source_system:string;file_format:string;version:number;column_mapping:Record<string,string>;status:string};
type LabOptoRetestHistory = {record_id:number;is_original_failed_record:boolean;retests:Array<{id:number;original_test_record_id:number;retest_test_record_id:number;reason:string;initiated_by:number;created_at:string;original_verdict:string|null;retest_verdict:string|null;retest_measured_value:number|null;retest_unit:string|null;retest_import_batch_id:number|null;retest_source_file_row:number|null}>};

function LaboratoryOptocouplerTestWorkspace({token,canExecute,userId,canReadReport,canCreateReport,canReviewReport,canApproveReport,canDeliverReport,canReadComplaints,canManageComplaints,canReviewCorrection,canReadImportTemplates,canManageImportTemplates}:{token:string;canExecute:boolean;userId:number;canReadReport:boolean;canCreateReport:boolean;canReviewReport:boolean;canApproveReport:boolean;canDeliverReport:boolean;canReadComplaints:boolean;canManageComplaints:boolean;canReviewCorrection:boolean;canReadImportTemplates:boolean;canManageImportTemplates:boolean}){
  const [samples,setSamples]=useState<LabSampleOption[]>([]);
  const [products,setProducts]=useState<LabProductOption[]>([]);
  const [equipment,setEquipment]=useState<LabEquipmentOption[]>([]);
  const [methods,setMethods]=useState<LabMethodOption[]>([]);
  const [records,setRecords]=useState<LaboratoryOptocouplerTestRecord[]>([]);
  const [reports,setReports]=useState<LabOptoReport[]>([]);
  const reportRequestId=useRef(0);
  const [reportTotal,setReportTotal]=useState(0);
  const [reportHasMore,setReportHasMore]=useState(false);
  const [reportLoadingMore,setReportLoadingMore]=useState(false);
  const [deliveries,setDeliveries]=useState<Record<number,LabOptoDelivery[]>>({});
  const [notices,setNotices]=useState<Record<number,LabOptoNotice[]>>({});
  const [followUpEvents,setFollowUpEvents]=useState<Record<number,LabOptoFollowUpEvent[]>>({});
  const [followUpTotals,setFollowUpTotals]=useState<Record<number,number>>({});
  const [followUpHasMore,setFollowUpHasMore]=useState<Record<number,boolean>>({});
  const [followUpLoading,setFollowUpLoading]=useState<Record<number,boolean>>({});
  const [reportTraceability,setReportTraceability]=useState<Record<number,LabOptoTraceability>>({});
  const [reportLineage,setReportLineage]=useState<Record<number,LabOptoLineageIntegrity>>({});
  const [reportLineageLoading,setReportLineageLoading]=useState<Record<number,boolean>>({});
  const [corrections,setCorrections]=useState<LabOptoCorrection[]>([]);
  const [complaints,setComplaints]=useState<LaboratoryComplaint[]>([]);
  const [correctionForm,setCorrectionForm]=useState({reportId:'',complaintId:'',recordId:'',value:'',reason:'',evidenceReference:''});
  const [reportCode,setReportCode]=useState('');
  const [sampleId,setSampleId]=useState('');
  const [productId,setProductId]=useState('');
  const [spec,setSpec]=useState<LabOptoSpecification|null>(null);
  const [parameter,setParameter]=useState('CTR');
  const [unitIdentifier,setUnitIdentifier]=useState('');
  const [measuredValue,setMeasuredValue]=useState('');
  const [rawReadingInput,setRawReadingInput]=useState('');
  const [importFile,setImportFile]=useState<File|null>(null);
  const [importBatch,setImportBatch]=useState<LabOptoImportBatch|null>(null);
  const [importHistory,setImportHistory]=useState<LabOptoImportBatch[]>([]);
  const [importHistoryTotal,setImportHistoryTotal]=useState(0);
  const [importHistoryHasMore,setImportHistoryHasMore]=useState(false);
  const [importHistoryLoadingMore,setImportHistoryLoadingMore]=useState(false);
  const [importTemplates,setImportTemplates]=useState<LabOptoImportTemplate[]>([]);
  const [selectedImportTemplateId,setSelectedImportTemplateId]=useState('');
  const [selectedRetestRecordId,setSelectedRetestRecordId]=useState('');
  const [retestReason,setRetestReason]=useState('');
  const [retestHistory,setRetestHistory]=useState<LabOptoRetestHistory|null>(null);
  const [templateCode,setTemplateCode]=useState('');
  const [templateName,setTemplateName]=useState('');
  const [templateSourceSystem,setTemplateSourceSystem]=useState('');
  const [templateFileFormat,setTemplateFileFormat]=useState('any');
  const [importColumnMapping,setImportColumnMapping]=useState('{}');
  const [equipmentId,setEquipmentId]=useState('');
  const [methodId,setMethodId]=useState('');
  const [conditions,setConditions]=useState('{"led_forward_current_ma":10,"collector_emitter_voltage_v":5,"ambient_temperature_c":25}');
  const [busy,setBusy]=useState(false);const [error,setError]=useState('');
  const availableSamples=samples.filter(x=>x.receipt_status==='accepted' && ['accepted_for_testing','in_testing'].includes(x.status));
  const optoProducts=products.filter(x=>x.device_family.toLowerCase().includes('opto'));
  const selectedLimit=spec?.acceptance_limits?.[parameter];
  const selectedMethod=methods.find(x=>String(x.id)===methodId);
  async function loadRecords(id:string){setRecords(id?await api<LaboratoryOptocouplerTestRecord[]>('/api/laboratory/optocoupler-tests?sample_id='+id,token):[]);}
  async function loadMoreNoticeFollowUpEvents(noticeId:number) {
    if (!followUpHasMore[noticeId] || followUpLoading[noticeId]) return;
    setFollowUpLoading(current=>({...current,[noticeId]:true}));
    try {
      const offset=(followUpEvents[noticeId]??[]).length;
      const page=await api<{items:LabOptoFollowUpEvent[];total:number;has_more:boolean}>(`/api/laboratory/optocoupler-tests/reports/notices/${noticeId}/follow-up-events/paged?limit=100&offset=${offset}`,token);
      setFollowUpEvents(current=>({...current,[noticeId]:[...(current[noticeId]??[]),...page.items]}));
      setFollowUpTotals(current=>({...current,[noticeId]:page.total}));
      setFollowUpHasMore(current=>({...current,[noticeId]:page.has_more}));
    } catch(e) { setError(e instanceof Error?e.message:'加载客户通知跟进历史失败'); }
    finally { setFollowUpLoading(current=>({...current,[noticeId]:false})); }
  }
  async function loadMoreReports(){if(!sampleId||!canReadReport||reportLoadingMore||!reportHasMore)return;const requestId=reportRequestId.current;const offset=reports.length;setReportLoadingMore(true);try{const page=await api<{items:LabOptoReport[];total:number;has_more:boolean}>('/api/laboratory/optocoupler-tests/reports/paged?sample_id='+sampleId+'&limit=100&offset='+offset,token);if(requestId!==reportRequestId.current)return;setReports(current=>[...current,...page.items]);setReportTotal(page.total);setReportHasMore(page.has_more);const history:Record<number,LabOptoDelivery[]>={};const noticeHistory:Record<number,LabOptoNotice[]>={};const followUpHistory:Record<number,LabOptoFollowUpEvent[]>={};const followUpTotalHistory:Record<number,number>={};const followUpMoreHistory:Record<number,boolean>={};const traceabilityHistory:Record<number,LabOptoTraceability>={};const correctionRows:LabOptoCorrection[]=[];await Promise.all(page.items.map(async item=>{try{history[item.id]=await api<LabOptoDelivery[]>('/api/laboratory/optocoupler-tests/reports/'+item.id+'/deliveries',token);}catch{history[item.id]=[];}try{noticeHistory[item.id]=await api<LabOptoNotice[]>('/api/laboratory/optocoupler-tests/reports/'+item.id+'/notices',token);}catch{noticeHistory[item.id]=[];}await Promise.all((noticeHistory[item.id]??[]).map(async notice=>{try{const events=await api<{items:LabOptoFollowUpEvent[];total:number;has_more:boolean}>('/api/laboratory/optocoupler-tests/reports/notices/'+notice.id+'/follow-up-events/paged?limit=100&offset=0',token);followUpHistory[notice.id]=events.items;followUpTotalHistory[notice.id]=events.total;followUpMoreHistory[notice.id]=events.has_more;}catch{followUpHistory[notice.id]=[];}}));try{traceabilityHistory[item.id]=await api<LabOptoTraceability>('/api/laboratory/optocoupler-tests/reports/'+item.id+'/quality-traceability',token);}catch{}try{correctionRows.push(...await api<LabOptoCorrection[]>('/api/laboratory/optocoupler-tests/corrections?report_id='+item.id,token));}catch{}}));setDeliveries(current=>({...current,...history}));setNotices(current=>({...current,...noticeHistory}));setFollowUpEvents(current=>({...current,...followUpHistory}));setFollowUpTotals(current=>({...current,...followUpTotalHistory}));setFollowUpHasMore(current=>({...current,...followUpMoreHistory}));setReportTraceability(current=>({...current,...traceabilityHistory}));setCorrections(current=>[...current,...correctionRows]);}catch(e){if(requestId===reportRequestId.current)setError(e instanceof Error?e.message:'加载更多检测报告失败');}finally{if(requestId===reportRequestId.current)setReportLoadingMore(false);}}

  async function inspectReportLineage(reportId:number) {
    setReportLineageLoading(current=>({...current,[reportId]:true}));
    try {
      const result=await api<LabOptoLineageIntegrity>('/api/laboratory/optocoupler-tests/reports/'+reportId+'/lineage-integrity',token);
      setReportLineage(current=>({...current,[reportId]:result}));
    } catch(e) {
      setError(e instanceof Error?e.message:'报告版本链完整性检查失败');
    } finally {
      setReportLineageLoading(current=>({...current,[reportId]:false}));
    }
  }

  async function loadReports(id:string){const requestId=++reportRequestId.current;setReportLoadingMore(false);if(!canReadReport){setReports([]);setReportTotal(0);setReportHasMore(false);setDeliveries({});setNotices({});setFollowUpEvents({});setFollowUpTotals({});setFollowUpHasMore({});setFollowUpLoading({});setReportTraceability({});setCorrections([]);return;}const page=id?await api<{items:LabOptoReport[];total:number;has_more:boolean}>('/api/laboratory/optocoupler-tests/reports/paged?sample_id='+id+'&limit=100&offset=0',token):{items:[],total:0,has_more:false};if(requestId!==reportRequestId.current)return;const items=page.items;setReports(items);setReportTotal(page.total);setReportHasMore(page.has_more);const history:Record<number,LabOptoDelivery[]>={};const noticeHistory:Record<number,LabOptoNotice[]>={};const followUpHistory:Record<number,LabOptoFollowUpEvent[]>={};const followUpTotalHistory:Record<number,number>={};const followUpMoreHistory:Record<number,boolean>={};const traceabilityHistory:Record<number,LabOptoTraceability>={};const correctionRows:LabOptoCorrection[]=[];await Promise.all(items.map(async item=>{try{history[item.id]=await api<LabOptoDelivery[]>('/api/laboratory/optocoupler-tests/reports/'+item.id+'/deliveries',token);}catch{history[item.id]=[];}try{noticeHistory[item.id]=await api<LabOptoNotice[]>('/api/laboratory/optocoupler-tests/reports/'+item.id+'/notices',token);}catch{noticeHistory[item.id]=[];}await Promise.all((noticeHistory[item.id]??[]).map(async notice=>{try{const page=await api<{items:LabOptoFollowUpEvent[];total:number;has_more:boolean}>('/api/laboratory/optocoupler-tests/reports/notices/'+notice.id+'/follow-up-events/paged?limit=100&offset=0',token);followUpHistory[notice.id]=page.items;followUpTotalHistory[notice.id]=page.total;followUpMoreHistory[notice.id]=page.has_more;}catch{followUpHistory[notice.id]=[];}}));try{traceabilityHistory[item.id]=await api<LabOptoTraceability>('/api/laboratory/optocoupler-tests/reports/'+item.id+'/quality-traceability',token);}catch{}try{correctionRows.push(...await api<LabOptoCorrection[]>('/api/laboratory/optocoupler-tests/corrections?report_id='+item.id,token));}catch{}}));setDeliveries(history);setNotices(noticeHistory);setFollowUpEvents(followUpHistory);setFollowUpTotals(followUpTotalHistory);if(requestId!==reportRequestId.current)return;setFollowUpHasMore(followUpMoreHistory);setReportTraceability(traceabilityHistory);setCorrections(correctionRows);}
  async function downloadReportPdf(id:number,code:string,version:number){setBusy(true);setError('');try{const response=await fetch((import.meta.env.VITE_API_BASE??'')+'/api/laboratory/optocoupler-tests/reports/'+id+'/pdf',{headers:{Authorization:'Bearer '+token}});if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(body.detail??'下载报告 PDF 失败');}const blob=await response.blob();const url=URL.createObjectURL(blob);const anchor=document.createElement('a');anchor.href=url;anchor.download=code+'-v'+version+'.pdf';document.body.appendChild(anchor);anchor.click();anchor.remove();URL.revokeObjectURL(url);}catch(e){setError(e instanceof Error?e.message:'下载报告 PDF 失败');}finally{setBusy(false);}}
  async function loadSpec(id:string){
    setSpec(null);setParameter('CTR');
    if(!id)return;
    try{const value=await api<LabOptoSpecification>('/api/ic/optocouplers/'+id+'/specification',token);setSpec(value);const first=value.required_test_parameters?.[0]??Object.keys(value.acceptance_limits??{})[0]??'CTR';setParameter(first);}
    catch(e){setError(e instanceof Error?e.message:'该型号尚无有效规格版本');}
  }
  useEffect(()=>{setImportBatch(null);setSelectedRetestRecordId('');setRetestReason('');setRetestHistory(null);},[sampleId,productId,equipmentId,methodId,spec?.specification_revision]);
  useEffect(()=>{if(!canReadImportTemplates)return;api<LabOptoImportTemplate[]>('/api/laboratory/optocoupler-tests/imports/templates',token).then(setImportTemplates).catch(e=>setError(e instanceof Error?e.message:'加载导入模板失败'));},[token,canReadImportTemplates]);
  useEffect(()=>{if(!selectedRetestRecordId){setRetestHistory(null);return;}api<LabOptoRetestHistory>('/api/laboratory/optocoupler-tests/retests/'+selectedRetestRecordId,token).then(setRetestHistory).catch(e=>setError(e instanceof Error?e.message:'加载复测历史失败'));},[token,selectedRetestRecordId]);
  useEffect(()=>{
    Promise.all([
      api<LabSampleOption[]>('/api/samples',token),
      api<LabProductOption[]>('/api/ic/products',token),
      api<LabEquipmentOption[]>('/api/equipment',token),
      api<LabMethodOption[]>('/api/documents',token),
    ]).then(([s,p,e,m])=>{setSamples(s);setProducts(p);setEquipment(e);setMethods(m.filter(x=>x.status==='active'));})
      .catch(e=>setError(e instanceof Error?e.message:'加载独立实验室检测资源失败'));
  },[token]);
  useEffect(()=>{void loadRecords(sampleId).catch(e=>setError(e instanceof Error?e.message:'加载样品检测记录失败'));void loadImportHistory(sampleId).catch(e=>setError(e instanceof Error?e.message:'加载文件导入历史失败'));if(canReadReport)void loadReports(sampleId).catch(e=>setError(e instanceof Error?e.message:'加载样品检测报告失败'));},[sampleId,token,canReadReport]);
  useEffect(()=>{if(!canReadComplaints)return;api<LaboratoryComplaint[]>('/api/laboratory/complaints',token).then(setComplaints).catch(e=>setError(e instanceof Error?e.message:'加载投诉记录失败'));},[token,canReadComplaints]);
  async function submit(event:React.FormEvent){
    event.preventDefault();
    if(!sampleId||!productId||!spec||!selectedLimit||!equipmentId||!selectedMethod)return;
    setBusy(true);setError('');
    try{
      let parsed:Record<string,unknown>={};
      try{parsed=conditions.trim()?JSON.parse(conditions):{};}catch{throw new Error('CTR/测试条件必须是有效 JSON');}
      const rawReadings=rawReadingInput.trim()?rawReadingInput.split(/[，,\s]+/).filter(Boolean).map(value=>Number(value)):[];
      if(rawReadings.some(value=>!Number.isFinite(value)))throw new Error('原始读数必须全部为有效数字，请用逗号分隔');
      if(rawReadings.length>100)throw new Error('单条记录最多录入100个原始读数');
      await api<LaboratoryOptocouplerTestRecord>('/api/laboratory/optocoupler-tests',token,{method:'POST',body:JSON.stringify({
        sample_id:Number(sampleId),product_id:Number(productId),unit_identifier:unitIdentifier.trim(),
        parameter_code:parameter,measured_value:Number(measuredValue),raw_readings:rawReadings,unit:selectedLimit.unit,
        test_conditions:parsed,equipment_id:Number(equipmentId),method_document_id:Number(methodId),
        method_version:selectedMethod.current_version,specification_revision:spec.specification_revision,
      })});
      setMeasuredValue('');setRawReadingInput('');setUnitIdentifier('');await loadRecords(sampleId);
    }catch(e){setError(e instanceof Error?e.message:'保存光耦检测结果失败');}
    finally{setBusy(false);}
  }
  async function loadImportHistory(id:string){
    if(!id){setImportHistory([]);setImportHistoryTotal(0);setImportHistoryHasMore(false);return;}
    const page=await api<{items:LabOptoImportBatch[];total:number;has_more:boolean}>('/api/laboratory/optocoupler-tests/imports/paged?sample_id='+id+'&limit=100&offset=0',token);
    setImportHistory(page.items);setImportHistoryTotal(page.total);setImportHistoryHasMore(page.has_more);
  }
  async function loadMoreImportHistory(){
    if(!sampleId||!importHistoryHasMore||importHistoryLoadingMore)return;
    setImportHistoryLoadingMore(true);
    try{
      const page=await api<{items:LabOptoImportBatch[];total:number;has_more:boolean}>('/api/laboratory/optocoupler-tests/imports/paged?sample_id='+sampleId+'&limit=100&offset='+importHistory.length,token);
      setImportHistory(current=>[...current,...page.items]);setImportHistoryTotal(page.total);setImportHistoryHasMore(page.has_more);
    }catch(e){setError(e instanceof Error?e.message:'加载历史导入批次失败');}
    finally{setImportHistoryLoadingMore(false);}
  }
  async function saveImportTemplate(){
    setBusy(true);setError('');
    try{
      let mapping:Record<string,string>;
      try{mapping=JSON.parse(importColumnMapping||'{}');}catch{throw new Error('列映射必须是有效 JSON 对象');}
      if(!templateCode.trim()||!templateName.trim()||!templateSourceSystem.trim())throw new Error('请填写模板编码、名称和测试系统名称');
      const saved=await api<LabOptoImportTemplate>('/api/laboratory/optocoupler-tests/imports/templates',token,{method:'POST',body:JSON.stringify({template_code:templateCode.trim(),name:templateName.trim(),source_system:templateSourceSystem.trim(),file_format:templateFileFormat,column_mapping:mapping})});
      setImportTemplates(items=>[saved,...items]);
      setImportColumnMapping(JSON.stringify(saved.column_mapping,null,2));
      setSelectedImportTemplateId(String(saved.id));
      setError('导入模板已保存并启用：'+saved.name+' v'+saved.version);
    }catch(e){setError(e instanceof Error?e.message:'保存导入模板失败');}
    finally{setBusy(false);}
  }
  async function previewExportImport(event:React.FormEvent){
    event.preventDefault();
    if(!importFile||!sampleId||!productId||!spec||!equipmentId||!selectedMethod)return;
    setBusy(true);setError('');setImportBatch(null);
    try{
      const form=new FormData();
      form.append('file',importFile);form.append('sample_id',sampleId);form.append('product_id',productId);
      form.append('equipment_id',equipmentId);form.append('method_document_id',methodId);
      form.append('method_version',selectedMethod.current_version);form.append('specification_revision',spec.specification_revision);
      form.append('column_mapping',importColumnMapping||'{}');
      if(selectedImportTemplateId)form.append('template_id',selectedImportTemplateId);
      if(selectedRetestRecordId){form.append('retest_of_record_id',selectedRetestRecordId);form.append('retest_reason',retestReason.trim());}
      const response=await fetch((import.meta.env.VITE_API_BASE??'')+'/api/laboratory/optocoupler-tests/imports/preview',{method:'POST',headers:{Authorization:'Bearer '+token},body:form});
      const body=await response.json().catch(()=>({}));
      if(!response.ok)throw new Error(body.detail??'测试系统文件预览失败');
      setImportBatch(body as LabOptoImportBatch);
    }catch(e){setError(e instanceof Error?e.message:'测试系统文件预览失败');}
    finally{setBusy(false);}
  }
  async function commitExportImport(){
    if(!importBatch)return;
    setBusy(true);setError('');
    try{
      const result=await api<LabOptoImportBatch>('/api/laboratory/optocoupler-tests/imports/'+importBatch.id+'/commit',token,{method:'POST'});
      setImportBatch(result);await loadRecords(sampleId);
    }catch(e){setError(e instanceof Error?e.message:'确认导入失败');}
    finally{setBusy(false);}
  }
  async function downloadImportSourceById(id:number,filename:string){
    setBusy(true);setError('');
    try{
      const response=await fetch((import.meta.env.VITE_API_BASE??'')+'/api/laboratory/optocoupler-tests/imports/'+id+'/source',{headers:{Authorization:'Bearer '+token}});
      if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(body.detail??'下载原始导出文件失败');}
      const blob=await response.blob();const url=URL.createObjectURL(blob);const anchor=document.createElement('a');
      anchor.href=url;anchor.download=filename;document.body.appendChild(anchor);anchor.click();anchor.remove();URL.revokeObjectURL(url);
    }catch(e){setError(e instanceof Error?e.message:'下载原始导出文件失败');}
    finally{setBusy(false);}
  }
  async function downloadImportSource(){if(importBatch)await downloadImportSourceById(importBatch.id,importBatch.original_filename);}
  return <div className="dashboard-grid">
    {error&&<div className="error-banner wide" role="alert">{error}<button onClick={()=>setError('')}>关闭</button></div>}
    <article className="panel opto-form">
      <h2>客户送检样品 · 光耦电性检测</h2>
      <p className="muted">此流程面向独立实验室客户送检样品。检测结果可由测试系统导出 CSV、XLSX 或 XLS 后批量导入，也支持受控人工补录；不要求连接 ATE、制造 MES 或生产线。只有收样检验已接受的样品可以进入检测；检测失败生成实验室不符合项，不会自动宣告客户整批报废或执行制造端批次 HOLD。</p>
      <form className="form-grid" onSubmit={submit}>
        <label>客户样品编号<select required value={sampleId} onChange={e=>setSampleId(e.target.value)}><option value="">选择已接收样品</option>{availableSamples.map(x=><option key={x.id} value={x.id}>{x.sample_code} · {x.model} · {x.quantity} pcs</option>)}</select></label>
        <label>实验室产品目录<select required value={productId} onChange={e=>{setProductId(e.target.value);void loadSpec(e.target.value);}}><option value="">选择光耦型号</option>{optoProducts.map(x=><option key={x.id} value={x.id}>{x.product_code} · {x.product_name}</option>)}</select></label>
        {spec&&<p className="muted wide">采用已批准规格版本：{spec.specification_revision} · {label(spec.status)}</p>}
        <label>检测参数<select required value={parameter} onChange={e=>setParameter(e.target.value)} disabled={!spec}>{Object.keys(spec?.acceptance_limits??{}).map(code=><option key={code} value={code}>{code}</option>)}</select></label>
        <label>规格单位<input readOnly value={selectedLimit?.unit??''}/></label>
        <label>单颗编号<input required maxLength={120} value={unitIdentifier} onChange={e=>setUnitIdentifier(e.target.value)} placeholder="客户提供的序列号/实验室单颗号"/></label>
        <label>最终实测值<input type="number" step="any" required value={measuredValue} onChange={e=>setMeasuredValue(e.target.value)}/></label>
        <label className="wide">原始读数（人工抄录，可选）<input value={rawReadingInput} onChange={e=>setRawReadingInput(e.target.value)} placeholder="例如：124.8, 125.1, 125.0"/><small className="muted">手工录入的原始读数可选；测试系统导出数据请使用下方批量导入，以保留原始文件、哈希值和源文件行号。</small></label>
        <label>检测设备（人工操作仪器）<select required value={equipmentId} onChange={e=>setEquipmentId(e.target.value)}><option value="">选择在校准有效期内的设备</option>{equipment.filter(x=>x.status==='available').map(x=><option key={x.id} value={x.id}>{x.equipment_code} · {x.name}</option>)}</select></label>
        <label>受控检测方法<select required value={methodId} onChange={e=>setMethodId(e.target.value)}><option value="">选择有效方法</option>{methods.map(x=><option key={x.id} value={x.id}>{x.document_code} · {x.title} · {x.current_version}</option>)}</select></label>
        <label className="wide">测试条件 JSON<textarea rows={3} value={conditions} onChange={e=>setConditions(e.target.value)} placeholder='CTR 需记录 {"led_forward_current_ma":10,"collector_emitter_voltage_v":5,"ambient_temperature_c":25}'/></label>
        <button className="primary" type="submit" disabled={!canExecute||busy||!selectedLimit||!spec||spec.status!=='approved'||!unitIdentifier.trim()||!measuredValue||!selectedMethod}>{busy?'保存中…':'保存客户样品检测结果'}</button>
      </form>
      {!canExecute&&<p className="muted">当前账号没有客户样品光耦检测执行权限。</p>}
      {spec&&spec.status!=='approved'&&<p className="muted">当前规格尚未批准，禁止录入正式检测结果。</p>}
    </article>
    <article className="panel wide">
      <div className="panel-head"><div><h2>测试系统导出文件批量导入</h2><p>支持 CSV、Excel XLSX 和旧版 XLS；先预览校验，再由授权检测人员确认写入</p></div></div>
      <form className="form-grid" onSubmit={previewExportImport}>
        <label className="wide">选择测试系统导出文件<input type="file" accept=".csv,.xlsx,.xls" required onChange={e=>{setImportFile(e.target.files?.[0]??null);setImportBatch(null);}}/><small className="muted">最大 20 MiB；保留原始文件内容及 SHA-256 摘要。</small></label>
        <label className="wide">复测关联（首次结果为 FAIL 时选择；普通首次检测留空）<select value={selectedRetestRecordId} onChange={e=>{setSelectedRetestRecordId(e.target.value);setRetestHistory(null);}}><option value="">首次检测 / 非复测导入</option>{records.filter(x=>x.verdict==='fail').map(x=><option key={x.id} value={x.id}>首次失败记录 #{x.id} · {x.unit_identifier} · {x.parameter_code} · {x.measured_value} {x.unit}</option>)}</select><small className="muted">选择后，本次导入文件必须只包含同一单颗编号、同一检测参数的一条复测结果；首次 FAIL 记录不会被覆盖。</small></label>
        {selectedRetestRecordId&&<label className="wide">复测原因（至少 10 个字符）<textarea rows={2} minLength={10} maxLength={1000} required value={retestReason} onChange={e=>setRetestReason(e.target.value)} placeholder="例如：首次测试发现超出规格，按批准的复测方案重新装夹并复测，记录环境及操作差异"/></label>}

        <label className="wide">列标题映射 JSON（可选）<textarea rows={2} value={importColumnMapping} onChange={e=>{setImportColumnMapping(e.target.value);setSelectedImportTemplateId('');}} placeholder='例如 {"unit_identifier":"序列号","parameter_code":"测试项目","measured_value":"测量值","unit":"单位"}'/><small className="muted">默认识别 unit_identifier、parameter_code、measured_value、unit；可将系统实际列标题映射到这些字段。测试条件列可使用 test_conditions JSON，或映射各条件字段；可将 verdict 映射到测试系统 PASS/FAIL 列，系统会与批准规格计算结果交叉校验；若映射 measured_at，源时间必须带时区偏移（ISO 8601），否则系统会明确标记为导入时间。</small></label>
        <label className="wide">套用已有测试系统模板<select value={selectedImportTemplateId} onChange={e=>{const item=importTemplates.find(x=>String(x.id)===e.target.value);setSelectedImportTemplateId(e.target.value);if(item){setImportColumnMapping(JSON.stringify(item.column_mapping,null,2));setTemplateCode(item.template_code);setTemplateName(item.name);setTemplateSourceSystem(item.source_system);setTemplateFileFormat(item.file_format);}}}><option value="">选择已保存模板（不改变当前映射）</option>{importTemplates.filter(x=>x.status==='active'&&(x.file_format==='any'||!importFile||x.file_format===importFile.name.split('.').pop()?.toLowerCase())).map(item=><option key={item.id} value={item.id}>{item.source_system} · {item.name} v{item.version} · {item.file_format.toUpperCase()}</option>)}</select></label>
        {canManageImportTemplates&&<><label>模板编码<input value={templateCode} onChange={e=>setTemplateCode(e.target.value)} placeholder="tester_a_optical"/></label><label>模板名称<input value={templateName} onChange={e=>setTemplateName(e.target.value)} placeholder="光耦电性测试系统 A"/></label><label>测试系统名称<input value={templateSourceSystem} onChange={e=>setTemplateSourceSystem(e.target.value)} placeholder="设备/软件系统名称"/></label><label>模板文件格式<select value={templateFileFormat} onChange={e=>setTemplateFileFormat(e.target.value)}><option value="any">不限格式</option><option value="xlsx">Excel XLSX</option><option value="xls">Excel XLS</option><option value="csv">CSV</option></select></label><button className="secondary" type="button" disabled={busy} onClick={()=>void saveImportTemplate()}>保存为版本化导入模板</button></>}
        <button className="primary" type="submit" disabled={!canExecute||busy||!importFile||!sampleId||!productId||!spec||spec.status!=='approved'||!equipmentId||!selectedMethod}>预览并校验导出文件</button>
      </form>
      {importBatch&&<div className="stack">
        <p><b>批次 #{importBatch.id}</b> · {importBatch.original_filename} · {Math.ceil(importBatch.file_size/1024)} KB</p>
        <p className="muted">SHA-256：{importBatch.sha256}</p>{importBatch.retest_of_record_id&&<p className="muted">复测批次：关联首次失败记录 #{importBatch.retest_of_record_id} · 原因：{importBatch.retest_reason}</p>}<p className="muted">识别到的列标题：{importBatch.source_headers?.join('、')||'无'}</p><p className="muted">映射模板：{importBatch.template_snapshot?.name?importBatch.template_snapshot.source_system+' · '+importBatch.template_snapshot.name+' v'+importBatch.template_snapshot.version:'手工列映射'}</p>
        <p>共 {importBatch.row_count} 行；有效 {importBatch.valid_count} 行；异常 {importBatch.invalid_count} 行；状态：{importBatch.status==='committed'?'已导入':'待确认'}</p>
        <DataTable columns={['源文件行','单颗编号','参数','实测值','单位','系统判定','LIMS判定','校验结果']} rows={importBatch.rows.map(row=>[String(row.source_row),row.unit_identifier,row.parameter_code,String(row.measured_value??'—'),row.unit,row.source_verdict?.toUpperCase()??'—',row.verdict??'待计算',row.errors?.join('；')||'通过'])} empty="文件中没有可预览的检测行"/>
        <div className="form-actions">
          <button className="secondary" type="button" disabled={busy} onClick={()=>void downloadImportSource()}>下载原始文件</button>
          {importBatch.status==='previewed'&&<button className="primary" type="button" disabled={busy||importBatch.invalid_count>0||importBatch.valid_count!==importBatch.row_count||!canExecute} onClick={()=>void commitExportImport()}>确认导入 {importBatch.valid_count} 条检测记录</button>}
        </div>
        {importBatch.invalid_count>0&&<p className="muted">存在校验异常，系统禁止提交。请修正源文件或列映射后重新预览。</p>}
      </div>}
      {importHistory.length>0&&<div className="stack"><h3>历史导入批次 · 已加载 {importHistory.length} / {importHistoryTotal} 条</h3>{importHistory.map(batch=><div className="form-actions" key={batch.id}><div className="stack"><span><b>#{batch.id}</b> · {batch.original_filename} · {batch.valid_count}/{batch.row_count} 行 · {batch.retest_of_record_id?'复测→记录 #'+batch.retest_of_record_id+' · ':''}{batch.template_snapshot?.name?batch.template_snapshot.name+' v'+batch.template_snapshot.version:'手工列映射'} · {batch.status==='committed'?'已导入':'待确认'}</span><small className="muted">SHA-256：{batch.sha256}</small></div><button className="secondary" type="button" disabled={busy} onClick={()=>void downloadImportSourceById(batch.id,batch.original_filename)}>下载原始文件</button></div>)}{importHistoryHasMore&&<button type="button" className="secondary" disabled={importHistoryLoadingMore} onClick={()=>void loadMoreImportHistory()}>{importHistoryLoadingMore?'正在加载…':'加载更多导入批次'}</button>}</div>}
    </article>
    <article className="panel">
      <div className="panel-head"><div><h2>客户样品检测记录</h2><p>原始记录只追加，不覆盖</p></div><button className="secondary" onClick={()=>void loadRecords(sampleId)}>刷新</button></div>
      <DataTable columns={['记录 ID','样品 ID','单颗编号','参数','最终值','原始读数','来源批次','源文件行','时间依据','系统判定','单位','限值','判定','方法版本','时间']} rows={records.map(x=>[String(x.id),String(x.sample_id),x.unit_identifier,x.parameter_code,String(x.measured_value),x.raw_readings?.join(', ')||'—',x.import_batch_id?String(x.import_batch_id):'人工补录',x.source_file_row?String(x.source_file_row):'—',x.measurement_time_basis==='source_export'?'测试系统时间':x.measurement_time_basis==='import_time_fallback'?'导入时间（源时间缺失）':'人工录入时间',x.source_verdict?.toUpperCase()??'—',x.unit,(x.lower_limit??'—')+' ～ '+(x.upper_limit??'—'),x.verdict.toUpperCase(),x.method_version,new Date(x.measured_at).toLocaleString()])} empty="请选择样品查看检测记录"/>
      {selectedRetestRecordId&&retestHistory&&<div className="stack wide"><h3>首次失败与复测历史 · 记录 #{selectedRetestRecordId}</h3><DataTable columns={['首次记录','复测记录','复测原因','首次判定','复测判定','复测值','来源批次','源文件行','时间']} rows={retestHistory.retests.map(x=>[String(x.original_test_record_id),String(x.retest_test_record_id),x.reason,x.original_verdict?.toUpperCase()??'—',x.retest_verdict?.toUpperCase()??'—',String(x.retest_measured_value??'—')+' '+(x.retest_unit??''),x.retest_import_batch_id?String(x.retest_import_batch_id):'—',String(x.retest_source_file_row??'—'),new Date(x.created_at).toLocaleString()])} empty="该首次失败记录尚无复测记录"/></div>}

    </article>
    <article className="panel opto-form">
      <div className="panel-head"><div><h2>客户样品正式检测报告</h2><p>以样品检测原始记录生成快照；报告编制、技术审核和批准分岗执行</p></div><button className="secondary" onClick={()=>void loadReports(sampleId)} disabled={!sampleId||!canReadReport}>刷新报告</button></div>
      {canCreateReport && <form className="form-grid" onSubmit={async event=>{
        event.preventDefault();if(!sampleId||!reportCode.trim()||records.length===0)return;
        setBusy(true);setError('');
        try{await api<LabOptoReport>('/api/laboratory/optocoupler-tests/reports',token,{method:'POST',body:JSON.stringify({report_code:reportCode.trim(),sample_id:Number(sampleId)})});setReportCode('');await loadReports(sampleId);}
        catch(e){setError(e instanceof Error?e.message:'生成客户样品检测报告失败');}
        finally{setBusy(false);}
      }}>
        <label>报告编号<input required maxLength={80} value={reportCode} onChange={e=>setReportCode(e.target.value)} placeholder="OPTO-LAB-2026-0001"/></label>
        <p className="muted">当前样品原始检测记录：{records.length} 条；必须先选择客户样品并完成至少一条检测记录。</p>
        <button className="primary" type="submit" disabled={busy||!sampleId||records.length===0||!reportCode.trim()}>生成报告草稿</button>
      </form>}
      {canReadReport?<DataTable columns={['报告编号','版本','检测记录','PASS / FAIL','状态','编制人','技术审核人','批准人']} rows={reports.map(x=>[
        x.report_code,'v'+x.version,String(x.content?.observation_count??0),(x.content?.pass_count??0)+' / '+(x.content?.fail_count??0),
        ({draft:'草稿',technical_review:'待技术审核',technically_reviewed:'技术审核通过',approved:'已批准',superseded:'已被更正版本替代'} as Record<string,string>)[x.status]??x.status,
        String(x.created_by),x.technical_reviewed_by?String(x.technical_reviewed_by):'—',x.approved_by?String(x.approved_by):'—'
      ])} empty="请选择客户样品查看报告版本"/>:<p className="muted">当前账号没有报告读取权限。</p>}
      {canReadReport&&sampleId&&<div className="form-actions"><span className="muted">已加载 {reports.length} / {reportTotal} 份报告</span>{reportHasMore&&<button className="secondary" type="button" disabled={reportLoadingMore} onClick={()=>void loadMoreReports()}>{reportLoadingMore?'加载中…':'加载更多报告'}</button>}</div>}
      {reports.map(report=><div className="form-actions" key={report.id}>
        <span><b>{report.report_code} v{report.version}</b> · {report.content?.sample?.sample_code??'客户样品'} · {report.status}</span>
        <button className="secondary" type="button" disabled={!!reportLineageLoading[report.id]} onClick={()=>void inspectReportLineage(report.id)}>{reportLineageLoading[report.id]?'检查中…':reportLineage[report.id]?'重新检查版本链':'检查版本链'}</button>
        {reportLineage[report.id]&&<div className="wide panel">
          <h4>报告版本链：{reportLineage[report.id].integrity_status==='consistent'?'一致':'需要关注'}</h4>
          <DataTable columns={['版本','报告状态','前序报告 ID','创建时间']} rows={reportLineage[report.id].reports.map(item=>['v'+item.version,item.status,item.supersedes_report_id===null?'—':String(item.supersedes_report_id),new Date(item.created_at).toLocaleString()])} empty="没有版本记录"/>
          {(reportLineage[report.id].warnings??[]).length>0&&<DataTable columns={['异常代码','关联记录']} rows={reportLineage[report.id].warnings.map(item=>[String(item.code??'unknown'),JSON.stringify(item)])} empty="版本链无异常"/>}
        </div>}
        {reportTraceability[report.id]&&<div className="wide panel">
          <h4>报告质量追溯状态：{reportTraceability[report.id].integrity_status==='consistent'?'一致':'需要关注'}</h4>
          <DataTable columns={['客户通知接收人','通知类型','跟进状态','确认截止时间','升级凭证']} rows={(reportTraceability[report.id].customer_follow_up??[]).map(item=>[
            item.recipient_name,item.notice_type==='recalled'?'召回':'替代',
            ({not_opened:'未启动',pending:'等待确认',overdue:'已逾期',escalated:'已升级',acknowledged:'已确认',disputed:'客户异议'} as Record<string,string>)[item.status]??item.status,
            item.response_due_at?new Date(item.response_due_at).toLocaleString():'—',
            item.escalation_evidence_reference??'—'
          ])} empty="暂无客户通知跟进记录"/>
          {(reportTraceability[report.id].consistency_warnings??[]).length>0&&<DataTable columns={['完整性风险代码','记录详情']} rows={reportTraceability[report.id].consistency_warnings.map(item=>[String(item.code??'unknown'),JSON.stringify(item)])} empty="无追溯完整性风险"/>}
        </div>}
        {report.content?.technical_scope_assessment&&<div className="wide panel">
          <h3>内部技术能力范围核查</h3>
          <p>已覆盖 {report.content.technical_scope_assessment.covered_record_count??0} 条；未覆盖 {report.content.technical_scope_assessment.uncovered_record_count??0} 条；共 {report.content.technical_scope_assessment.observation_count??report.content.technical_scope_assessment.observations?.length??0} 条</p>
          <DataTable columns={['记录 ID','检测阶段','参数','实测值','核查结果','匹配范围','重新核查时间','操作人 ID']} rows={(report.content.technical_scope_assessment.observations??[]).map((row:any)=>[
            String(row.record_id),row.test_stage??'—',row.parameter_code??'—',String(row.measured_value??'—')+' '+(row.unit??''),
            row.reassessment_required?'需重新核查':row.covered?'已匹配':'未匹配',
            (row.matched_scopes??[]).map((scope:any)=>scope.scope_code+' r'+scope.revision+' · '+scope.test_item).join('；')||'无匹配范围',
            row.reassessed_at?new Date(row.reassessed_at).toLocaleString():'—',row.reassessed_by?String(row.reassessed_by):'—'
          ])} empty="无范围核查明细"/>
          {report.content.technical_scope_assessment.superseded_assessment&&<><h4>历史核查快照（更正前）</h4><DataTable columns={['记录 ID','原核查结果','原匹配范围']} rows={(report.content.technical_scope_assessment.superseded_assessment.observations??[]).map((row:any)=>[
            String(row.record_id),row.covered?'已匹配':'未匹配',(row.matched_scopes??[]).map((scope:any)=>scope.scope_code+' r'+scope.revision+' · '+scope.test_item).join('；')||'无匹配范围'
          ])} empty="无历史核查记录"/></>}
          {report.content.technical_scope_assessment.assessment_status==='reassessed'&&<p className="muted">最近重新核查：{report.content.technical_scope_assessment.reassessment_note??'已完成'}；操作人和逐条核查时间记录在报告快照中。</p>}
          <p className="muted">仅供实验室内部技术能力匹配参考，不代表 CNAS 或其他认可机构的认可范围或认可资格。</p>
          {report.status==='draft'&&report.supersedes_report_id&&canCreateReport&&(report.content.technical_scope_assessment.observations??[]).some((row:any)=>row.reassessment_required)&&<button className="primary" type="button" disabled={busy} onClick={async()=>{if(!window.confirm('将按当前有效的内部技术能力范围重新核查更正后的检测记录，并更新修订报告快照。继续？'))return;setBusy(true);setError('');try{await api<LabOptoReport>('/api/laboratory/optocoupler-tests/reports/'+report.id+'/reassess-technical-scope',token,{method:'POST'});await loadReports(sampleId);}catch(e){setError(e instanceof Error?e.message:'重新核查技术能力范围失败');}finally{setBusy(false);}}}>重新核查能力范围</button>}
        </div>}
        {report.status==='draft' && report.created_by===userId && canCreateReport && <button className="secondary" disabled={busy} onClick={async()=>{setBusy(true);setError('');try{await api<LabOptoReport>('/api/laboratory/optocoupler-tests/reports/'+report.id+'/submit-technical-review',token,{method:'POST'});await loadReports(sampleId);}catch(e){setError(e instanceof Error?e.message:'提交技术审核失败');}finally{setBusy(false);}}}>提交技术审核</button>}
        {report.status==='technical_review' && canReviewReport && report.created_by!==userId && <button className="secondary" disabled={busy} onClick={async()=>{const notes=window.prompt('填写技术审核依据、检查内容和结论');if(!notes?.trim())return;setBusy(true);setError('');try{await api<LabOptoReport>('/api/laboratory/optocoupler-tests/reports/'+report.id+'/technical-review',token,{method:'POST',body:JSON.stringify({decision:'accepted',notes:notes.trim()})});await loadReports(sampleId);}catch(e){setError(e instanceof Error?e.message:'技术审核失败');}finally{setBusy(false);}}}>技术审核通过</button>}
        {report.status==='technically_reviewed' && canApproveReport && report.created_by!==userId && report.technical_reviewed_by!==userId && <button className="primary" disabled={busy} onClick={async()=>{if(!window.confirm('确认批准该客户样品检测报告？'))return;setBusy(true);setError('');try{await api<LabOptoReport>('/api/laboratory/optocoupler-tests/reports/'+report.id+'/approve',token,{method:'POST'});await loadReports(sampleId);}catch(e){setError(e instanceof Error?e.message:'批准报告失败');}finally{setBusy(false);}}}>批准正式报告</button>}
        {['approved','superseded'].includes(report.status) && canReadReport && <button className="secondary" disabled={busy} onClick={()=>void downloadReportPdf(report.id,report.report_code,report.version)}>下载正式 PDF</button>}
        {report.status==='approved'&&canApproveReport&&(deliveries[report.id]??[]).length>0&&<button className="secondary" disabled={busy} onClick={async()=>{
          const reason=window.prompt('报告召回原因（至少10个字符，说明发现的问题和潜在影响）');if(!reason||reason.trim().length<10)return;
          if(!window.confirm('确认召回该已交付报告？召回后需要逐一通知所有原始接收人并跟踪客户确认。'))return;
          setBusy(true);setError('');
          try{await api<LabOptoReport>('/api/laboratory/optocoupler-tests/reports/'+report.id+'/recall',token,{method:'POST',body:JSON.stringify({reason:reason.trim()})});await loadReports(sampleId);}
          catch(e){setError(e instanceof Error?e.message:'报告召回失败');}
          finally{setBusy(false);}
        }}>发起报告召回</button>}
        {report.status==='approved' && canDeliverReport && <button className="primary" disabled={busy} onClick={async()=>{
          const priorDeliveries=report.supersedes_report_id?deliveries[report.supersedes_report_id]??[]:[];
          let replacesDeliveryId:number|null=null;
          if(report.supersedes_report_id){
            if(!priorDeliveries.length){setError('旧报告没有交付记录，无法建立更正版交付关系');return;}
            const choices=priorDeliveries.map(x=>'#'+x.id+' '+x.recipient_name+' '+(x.recipient_email??'')+' ['+x.channel+']').join('\n');
            const chosen=window.prompt('输入本次要替代的旧版交付记录 ID：\n'+choices,String(priorDeliveries[0].id));
            if(chosen===null)return;
            replacesDeliveryId=Number(chosen);
            if(!Number.isInteger(replacesDeliveryId)||!priorDeliveries.some(x=>x.id===replacesDeliveryId)){setError('所选旧版交付记录不属于该报告');return;}
          }
          const prior=priorDeliveries.find(x=>x.id===replacesDeliveryId);
          const recipient=prior?.recipient_name??window.prompt('填写客户接收人/部门');
          if(!recipient?.trim())return;
          const channel=window.prompt('交付方式：email / portal / physical',prior?.channel??'portal');if(!channel?.trim())return;
          const email=channel.trim().toLowerCase()==='email'?(prior?.recipient_email??window.prompt('填写接收邮箱')):prior?.recipient_email??null;
          if(channel.trim().toLowerCase()==='email'&&!email?.trim())return;
          if(prior&&channel.trim().toLowerCase()==='email'&&!prior.recipient_email){setError('旧版交付未留存接收邮箱，不能凭空为更正版建立邮件交付关系；请使用可追溯的门户或纸质/现场渠道');return;}
          const evidence=window.prompt('填写交付凭证编号或可追溯位置（必填）');if(!evidence?.trim())return;
          const notes=window.prompt('交付备注（可选）')??'';
          setBusy(true);setError('');
          try{await api<LabOptoDelivery>('/api/laboratory/optocoupler-tests/reports/'+report.id+'/deliveries',token,{method:'POST',body:JSON.stringify({recipient_name:recipient.trim(),channel:channel.trim().toLowerCase(),recipient_email:email?.trim()||null,evidence_reference:evidence.trim(),notes:notes.trim()||null,replaces_delivery_id:replacesDeliveryId})});await loadReports(sampleId);}
          catch(e){setError(e instanceof Error?e.message:'登记报告交付失败');}
          finally{setBusy(false);}
        }}>{report.supersedes_report_id?'登记更正报告交付':'登记客户交付'}</button>}


      </div>)}
      {reports.filter(report=>(deliveries[report.id]??[]).length>0).map(report=><div className="wide" key={'delivery-'+report.id}>
        <h3>{report.report_code} v{report.version} · 客户交付记录</h3>
        <DataTable columns={['交付时间','方式','接收人','邮箱','凭证/位置','登记人']} rows={(deliveries[report.id]??[]).map(item=>[new Date(item.delivered_at).toLocaleString(),({email:'邮件',portal:'客户门户',physical:'纸质/现场'} as Record<string,string>)[item.channel]??item.channel,item.recipient_name,item.recipient_email??'—',item.evidence_reference,String(item.delivered_by)])} empty="暂无交付记录"/>
      </div>)}
      {reports.filter(report=>['superseded','recalled'].includes(report.status)&&(deliveries[report.id]??[]).length>0).map(original=>{
        const replacement=reports.find(x=>x.supersedes_report_id===original.id&&x.status==='approved');
        return <div className="wide panel" key={'notice-'+original.id}>
          <h3>{original.report_code} v{original.version} · {original.status==='recalled'?'客户报告召回通知':'客户旧报告替代通知'}</h3>
          {replacement&&<p className="muted">替代版本：{replacement.report_code} v{replacement.version}。每位旧版接收人需先收到新版本，再单独登记旧版替代通知。</p>}
          <DataTable columns={['旧版交付 ID','客户接收人','通知类型','通知状态','通知凭证']} rows={(deliveries[original.id]??[]).map(old=>{
            const notice=(notices[original.id]??[]).find(x=>x.original_delivery_id===old.id);
            const events=notice?(followUpEvents[notice.id]??[]):[];
            const latest=events[events.length-1];
            const due=events.find(x=>x.event_type==='opened')?.response_due_at;
            const followStatus=!notice?'待通知':!latest?'待启动跟进':latest.event_type==='acknowledged'?'客户已确认':latest.event_type==='disputed'?'客户有异议':latest.event_type==='escalated'?'已升级处理':due&&new Date(due).getTime()<=Date.now()?'客户确认逾期':'等待客户确认';
            return [String(old.id),old.recipient_name,notice?(notice.notice_type==='recalled'?'召回':'替代'):'—',followStatus,notice?.evidence_reference??'—'];
          })} empty="暂无旧版接收人"/>
          {(deliveries[original.id]??[]).map(old=>{
            const notice=(notices[original.id]??[]).find(x=>x.original_delivery_id===old.id);
            const next=(replacement?deliveries[replacement.id]??[]:[]).find(x=>x.replaces_delivery_id===old.id);
            const events=notice?(followUpEvents[notice.id]??[]):[];
            const latest=events[events.length-1];
            const due=events.find(x=>x.event_type==='opened')?.response_due_at;
            const overdue=latest?.event_type==='opened'&&!!due&&new Date(due).getTime()<=Date.now();
            const canCreateNotice=original.status==='recalled'||(!!replacement&&!!next);
            return <div className="form-actions" key={'notice-actions-'+old.id}>
              {!notice&&canDeliverReport&&canCreateNotice&&<button className="secondary" disabled={busy} onClick={async()=>{
                const channel=window.prompt('通知渠道：email / portal / physical',old.channel);if(!channel?.trim())return;
                if(channel.trim().toLowerCase()==='email'&&!old.recipient_email){setError('原始交付没有留存接收邮箱，不能登记邮件通知');return;}
                const evidence=window.prompt('通知发送/送达凭证编号或可追溯位置');if(!evidence?.trim())return;
                const notes=window.prompt('通知备注（可选）')??'';
                setBusy(true);setError('');
                try{
                  if(original.status==='recalled'){
                    await api<LabOptoNotice>('/api/laboratory/optocoupler-tests/reports/'+original.id+'/recall-notices',token,{method:'POST',body:JSON.stringify({original_delivery_id:old.id,channel:channel.trim().toLowerCase(),evidence_reference:evidence.trim(),notes:notes.trim()||null})});
                  }else{
                    await api<LabOptoNotice>('/api/laboratory/optocoupler-tests/reports/'+original.id+'/supersession-notices',token,{method:'POST',body:JSON.stringify({replacement_report_id:replacement!.id,original_delivery_id:old.id,channel:channel.trim().toLowerCase(),evidence_reference:evidence.trim(),notes:notes.trim()||null})});
                  }
                  await loadReports(sampleId);
                }catch(e){setError(e instanceof Error?e.message:'登记客户报告通知失败');}
                finally{setBusy(false);}
              }}>登记{original.status==='recalled'?'召回':'替代'}通知：交付 #{old.id}</button>}
              {notice&&canDeliverReport&&!events.length&&<button className="secondary" disabled={busy} onClick={async()=>{
                const dueInput=window.prompt('客户确认截止时间（ISO 8601，必须包含时区）',new Date(Date.now()+3*86400000).toISOString());if(!dueInput)return;
                const deadline=new Date(dueInput);if(!Number.isFinite(deadline.getTime())){setError('截止时间格式无效');return;}
                const notes=window.prompt('跟进说明（至少10个字符）','请客户确认已收到报告召回/替代通知');if(!notes||notes.trim().length<10)return;
                setBusy(true);setError('');
                try{await api<LabOptoFollowUpEvent>('/api/laboratory/optocoupler-tests/reports/notices/'+notice.id+'/follow-up-events',token,{method:'POST',body:JSON.stringify({event_type:'opened',response_due_at:deadline.toISOString(),evidence_reference:null,notes:notes.trim()})});await loadReports(sampleId);}
                catch(e){setError(e instanceof Error?e.message:'启动客户确认跟进失败');}
                finally{setBusy(false);}
              }}>启动客户确认跟进</button>}
              {notice&&canDeliverReport&&overdue&&<button className="secondary" disabled={busy} onClick={async()=>{
                const evidence=window.prompt('内部升级单号/质量负责人任务编号');if(!evidence?.trim())return;
                const notes=window.prompt('升级原因和处置要求（至少10个字符）');if(!notes||notes.trim().length<10)return;
                setBusy(true);setError('');
                try{await api<LabOptoFollowUpEvent>('/api/laboratory/optocoupler-tests/reports/notices/'+notice.id+'/follow-up-events',token,{method:'POST',body:JSON.stringify({event_type:'escalated',response_due_at:null,evidence_reference:evidence.trim(),notes:notes.trim()})});await loadReports(sampleId);}
                catch(e){setError(e instanceof Error?e.message:'升级客户通知跟进失败');}
                finally{setBusy(false);}
              }}>逾期升级</button>}
              {notice&&latest?.event_type==='disputed'&&canManageComplaints&&!(reportTraceability[original.id]?.dispute_quality_links??[]).some(link=>link.follow_up_event_id===latest.id)&&<button className="secondary" disabled={busy} onClick={async()=>{
                const complaintId=window.prompt('关联客户投诉/申诉编号 ID');if(!complaintId)return;
                const nonconformityId=window.prompt('关联不符合项 ID（可留空）','');
                const capaActionId=window.prompt('关联 CAPA 措施 ID（可留空）','');
                const reason=window.prompt('说明客户异议与投诉/NCR/CAPA的关联依据（至少10个字符）');if(!reason||reason.trim().length<10)return;
                const parseOptionalId=(value:string|null)=>value?.trim()?Number(value):null;
                const complaintNumber=Number(complaintId);
                const ncId=parseOptionalId(nonconformityId), actionId=parseOptionalId(capaActionId);
                if(!Number.isInteger(complaintNumber)||complaintNumber<=0||(ncId!==null&&(!Number.isInteger(ncId)||ncId<=0))||(actionId!==null&&(!Number.isInteger(actionId)||actionId<=0))){setError('投诉、不符合项和 CAPA 编号必须为正整数');return;}
                setBusy(true);setError('');
                try{await api('/api/laboratory/optocoupler-tests/reports/notices/'+notice.id+'/follow-up-events/'+latest!.id+'/quality-links',token,{method:'POST',body:JSON.stringify({complaint_id:complaintNumber,nonconformity_id:ncId,capa_action_id:actionId,linkage_reason:reason.trim()})});await loadReports(sampleId);}
                catch(e){setError(e instanceof Error?e.message:'关联客户异议质量流程失败');}
                finally{setBusy(false);}
              }}>关联投诉 / NCR / CAPA</button>}
              {notice&&canDeliverReport&&latest&&['opened','escalated'].includes(latest.event_type)&&<><button className="secondary" disabled={busy} onClick={async()=>{
                const evidence=window.prompt('客户确认凭证（邮件编号、门户回执等）');if(!evidence?.trim())return;
                const notes=window.prompt('客户确认内容（至少10个字符）');if(!notes||notes.trim().length<10)return;
                setBusy(true);setError('');
                try{await api<LabOptoFollowUpEvent>('/api/laboratory/optocoupler-tests/reports/notices/'+notice.id+'/follow-up-events',token,{method:'POST',body:JSON.stringify({event_type:'acknowledged',response_due_at:null,evidence_reference:evidence.trim(),notes:notes.trim()})});await loadReports(sampleId);}
                catch(e){setError(e instanceof Error?e.message:'登记客户确认失败');}
                finally{setBusy(false);}
              }}>客户已确认</button><button className="secondary" disabled={busy} onClick={async()=>{
                const evidence=window.prompt('客户异议凭证编号或可追溯位置');if(!evidence?.trim())return;
                const notes=window.prompt('客户异议内容（至少10个字符）');if(!notes||notes.trim().length<10)return;
                setBusy(true);setError('');
                try{await api<LabOptoFollowUpEvent>('/api/laboratory/optocoupler-tests/reports/notices/'+notice.id+'/follow-up-events',token,{method:'POST',body:JSON.stringify({event_type:'disputed',response_due_at:null,evidence_reference:evidence.trim(),notes:notes.trim()})});await loadReports(sampleId);}
                catch(e){setError(e instanceof Error?e.message:'登记客户异议失败');}
                finally{setBusy(false);}
              }}>客户提出异议</button></>}
              {notice&&events.length>0&&<span className="muted">跟进事件：{events.map(x=>x.event_type).join(' → ')}；最近记录：{new Date(latest?.recorded_at??'').toLocaleString()}</span>}
              {notice&&followUpHasMore[notice.id]&&<button type="button" className="secondary" disabled={!!followUpLoading[notice.id]} onClick={()=>void loadMoreNoticeFollowUpEvents(notice.id)}>{followUpLoading[notice.id]?'正在加载…':`加载更多跟进事件（${events.length}/${followUpTotals[notice.id]??0}）`}</button>}
            </div>;
          })}
        </div>;
      })}
      <section className="wide panel">
        <div className="panel-head"><div><h3>报告数据更正与版本替代</h3><p>必须先完成客户异议调查和独立回复审核；更正原始检测记录不覆盖历史数据。</p></div></div>
        {canCreateReport&&<form className="form-grid" onSubmit={async event=>{
          event.preventDefault();const report=reports.find(x=>String(x.id)===correctionForm.reportId);const complaint=complaints.find(x=>String(x.id)===correctionForm.complaintId);if(!report||!complaint)return;
          setBusy(true);setError('');
          try{await api<LabOptoCorrection>('/api/laboratory/optocoupler-tests/corrections',token,{method:'POST',body:JSON.stringify({report_id:report.id,complaint_id:complaint.id,test_record_id:Number(correctionForm.recordId),corrected_measured_value:Number(correctionForm.value),reason:correctionForm.reason,evidence_reference:correctionForm.evidenceReference})});setCorrectionForm({reportId:'',complaintId:'',recordId:'',value:'',reason:'',evidenceReference:''});await loadReports(sampleId);}
          catch(e){setError(e instanceof Error?e.message:'提交检测数据更正申请失败');}finally{setBusy(false);}
        }}>
          <label>被更正的已批准报告<select required value={correctionForm.reportId} onChange={e=>setCorrectionForm({...correctionForm,reportId:e.target.value,complaintId:'',recordId:''})}><option value="">选择报告</option>{reports.filter(x=>x.status==='approved').map(x=><option key={x.id} value={x.id}>{x.report_code} v{x.version}</option>)}</select></label>
          <label>关联客户异议<select required value={correctionForm.complaintId} onChange={e=>setCorrectionForm({...correctionForm,complaintId:e.target.value})}><option value="">选择已完成调查并审核的异议</option>{complaints.filter(c=>c.laboratory_report_id===Number(correctionForm.reportId)&&['response_approved','response_sent','closed'].includes(c.status)).map(c=><option key={c.id} value={c.id}>{c.complaint_code} · {c.subject} · {label(c.status)}</option>)}</select></label>
          <label>报告中的原始检测记录<select required value={correctionForm.recordId} onChange={e=>setCorrectionForm({...correctionForm,recordId:e.target.value})}><option value="">选择待更正记录</option>{(reports.find(x=>String(x.id)===correctionForm.reportId)?.content?.observations??[]).map((row:any)=><option key={row.record_id} value={row.record_id}>记录 #{row.record_id} · {row.unit_identifier} · {row.parameter_code} · 原值 {row.measured_value} {row.unit}</option>)}</select></label>
          <label>更正后的实测值<input type="number" step="any" required value={correctionForm.value} onChange={e=>setCorrectionForm({...correctionForm,value:e.target.value})}/></label>
          <label className="wide">更正依据与原因<textarea required minLength={5} rows={2} value={correctionForm.reason} onChange={e=>setCorrectionForm({...correctionForm,reason:e.target.value})} placeholder="引用原始仪器日志、复核证据或录入差错调查结论"/></label>
          <label className="wide">原始证据编号 / 可追溯位置<input required minLength={3} maxLength={1000} value={correctionForm.evidenceReference} onChange={e=>setCorrectionForm({...correctionForm,evidenceReference:e.target.value})} placeholder="例如：仪器原始日志文件编号、复核记录编号或受控附件位置"/></label>
          <button className="primary" type="submit" disabled={busy||!correctionForm.reportId||!correctionForm.complaintId||!correctionForm.recordId||!correctionForm.value||!correctionForm.reason.trim()||!correctionForm.evidenceReference.trim()}>提交数据更正申请</button>
        </form>}
        <DataTable columns={['申请 ID','报告 ID','异议 ID','原始记录 ID','原值 → 更正值','状态','申请人','审核人']} rows={corrections.map(c=>[String(c.id),String(c.report_id),String(c.complaint_id),String(c.test_record_id),String(c.previous_values.measured_value)+' → '+String(c.corrected_values.measured_value),label(c.status),String(c.requested_by),c.reviewed_by?String(c.reviewed_by):'待审核'])} empty="暂无数据更正申请"/>
        {corrections.map(c=><div className="form-actions" key={'correction-'+c.id}>
          <span>更正申请 #{c.id} · {c.reason}</span>
          {c.status==='pending'&&canReviewCorrection&&c.requested_by!==userId&&<button className="secondary" disabled={busy} onClick={async()=>{const notes=window.prompt('填写原始数据证据核验、限值重算及审核结论');if(!notes?.trim())return;setBusy(true);setError('');try{await api<LabOptoCorrection>('/api/laboratory/optocoupler-tests/corrections/'+c.id+'/review',token,{method:'POST',body:JSON.stringify({decision:'approved',notes:notes.trim()})});await loadReports(sampleId);}catch(e){setError(e instanceof Error?e.message:'审核更正申请失败');}finally{setBusy(false);}}}>批准更正申请</button>}
          {c.status==='approved'&&canCreateReport&&<button className="primary" disabled={busy||!reports.some(x=>x.id===c.report_id&&x.status==='approved')} onClick={async()=>{const reason=window.prompt('填写新报告修订说明（将基于已批准更正数据重新生成快照）');if(!reason?.trim())return;setBusy(true);setError('');try{await api<LabOptoReport>('/api/laboratory/optocoupler-tests/reports/'+c.report_id+'/revisions',token,{method:'POST',body:JSON.stringify({reason:reason.trim(),correction_request_id:c.id})});await loadReports(sampleId);}catch(e){setError(e instanceof Error?e.message:'生成更正报告草稿失败');}finally{setBusy(false);}}}>生成更正报告草稿</button>}
        </div>)}
        {!canCreateReport&&!canReviewCorrection&&<p className="muted">当前账号没有更正申请或审批权限。</p>}
      </section>
      {!canCreateReport&&!canReviewReport&&!canApproveReport&&<p className="muted">当前账号没有报告编制、技术审核或批准权限。</p>}
    </article>
  </div>;
}

export default App;


type FailureAnalysisEvent = {id:number;nonconformity_id:number;event_type:string;actor_id:number;created_at:string;details:Record<string,unknown>};
type FailureEvidenceOption = {id:number;original_filename:string;sha256:string;evidence_type:string};
function FailureAnalysisWorkspace({token,nonconformities,canManage,initialNcId,userId}:{token:string;nonconformities:Nonconformity[];canManage:boolean;initialNcId:string;userId:number}){
  const [ncId,setNcId]=useState(initialNcId);
  const [events,setEvents]=useState<FailureAnalysisEvent[]>([]);
  const [evidence,setEvidence]=useState<FailureEvidenceOption[]>([]);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  const [form,setForm]=useState({analysis_method:'electrical_characterization',failure_mode:'',observed_evidence:'',root_cause_hypothesis:'',hypothesis_verification:'',conclusion:'',evidence_ids:[] as number[]});
  const [reviewNotes,setReviewNotes]=useState<Record<number,string>>({});
  const [reviewDecision,setReviewDecision]=useState<Record<number,string>>({});
  const [capaActions,setCapaActions]=useState<CAPAActionRow[]>([]);
  const [selectedCapaId,setSelectedCapaId]=useState('');
  const [capaLinkNote,setCapaLinkNote]=useState('');
  const selected=nonconformities.find(x=>String(x.id)===ncId);
  const eligible=nonconformities.filter(x=>x.optocoupler_test_record_id||x.laboratory_optocoupler_test_record_id||x.laboratory_reliability_observation_id);
  async function load(){
    if(!ncId){setEvents([]);setEvidence([]);return;}
    const [ev,files,actions]=await Promise.all([
      api<{items: FailureAnalysisEvent[]}>('/api/nonconformities/'+ncId+'/events/paged?limit=100&offset=0',token),
      api<{items: FailureEvidenceOption[]}>('/api/nonconformities/'+ncId+'/evidence/paged?limit=100&offset=0',token),
      api<CAPAActionRow[]>('/api/nonconformities/'+ncId+'/capa-actions',token),
    ]);
    setEvents(ev.items);setEvidence(files.items);setCapaActions(actions);
    if(!selectedCapaId&&actions.length)setSelectedCapaId(String(actions.find(x=>['proposed','approved','implemented'].includes(x.status))?.id??''));
  }
  useEffect(()=>{if(initialNcId)setNcId(initialNcId)},[initialNcId]);
  useEffect(()=>{let live=true;if(!ncId){setEvents([]);setEvidence([]);setCapaActions([]);setSelectedCapaId('');return()=>{live=false}}Promise.all([
    api<{items: FailureAnalysisEvent[]}>('/api/nonconformities/'+ncId+'/events/paged?limit=100&offset=0',token),
    api<FailureEvidenceOption[]>('/api/nonconformities/'+ncId+'/evidence',token),
    api<CAPAActionRow[]>('/api/nonconformities/'+ncId+'/capa-actions',token),
  ]).then(([ev,files,actions])=>{if(live){setEvents(ev.items);setEvidence(files);setCapaActions(actions);setSelectedCapaId(String(actions.find(x=>['proposed','approved','implemented'].includes(x.status))?.id??''))}}).catch(e=>{if(live)setError(e instanceof Error?e.message:'FA 记录加载失败')});return()=>{live=false}},[token,ncId]);
  const submissions=events.filter(x=>x.event_type==='structured_failure_analysis_submitted');
  const reviews=events.filter(x=>x.event_type==='structured_failure_analysis_reviewed');
  async function submit(e:React.FormEvent){
    e.preventDefault();if(!ncId)return;setBusy(true);setError('');
    try{
      await api('/api/nonconformities/'+ncId+'/failure-analysis',token,{method:'POST',body:JSON.stringify({...form,evidence_ids:form.evidence_ids})});
      setForm({analysis_method:'electrical_characterization',failure_mode:'',observed_evidence:'',root_cause_hypothesis:'',hypothesis_verification:'',conclusion:'',evidence_ids:[]});
      await load();setError('结构化 FA 分析记录已追加，历史记录未覆盖。');
    }catch(e){setError(e instanceof Error?e.message:'提交 FA 分析失败')}finally{setBusy(false)}
  }
  async function linkLatestAnalysisToCapa(){
    const latest=submissions[submissions.length-1];
    if(!latest||!selectedCapaId||capaLinkNote.trim().length<10){setError('请选择有效 CAPA，并填写至少10字的关联说明');return}
    const accepted=reviews.some(r=>Number(r.details?.source_event_id)===latest.id&&r.details?.decision==='accepted');
    if(!accepted){setError('最新 FA 分析尚未获得独立接受，不能关联 CAPA');return}
    setBusy(true);setError('');
    try{await api('/api/capa-actions/'+selectedCapaId+'/failure-analysis-links',token,{method:'POST',body:JSON.stringify({source_event_id:latest.id,note:capaLinkNote.trim()})});setCapaLinkNote('');await load();setError('已将最新且审核接受的 FA 结论关联到 CAPA 时间线。')}
    catch(e){setError(e instanceof Error?e.message:'FA 与 CAPA 关联失败')}finally{setBusy(false)}
  }
  async function review(eventId:number){
    const notes=reviewNotes[eventId]??'';const decision=reviewDecision[eventId]??'accepted';
    if(notes.trim().length<10){setError('审核意见至少填写 10 个字符');return}
    setBusy(true);setError('');
    try{await api('/api/nonconformities/'+ncId+'/failure-analysis/'+eventId+'/review',token,{method:'POST',body:JSON.stringify({decision,notes})});await load();setError('独立审核结果已追加到时间线。')}
    catch(e){setError(e instanceof Error?e.message:'FA 审核失败')}finally{setBusy(false)}
  }
  return <article className="panel wide">
    <div className="panel-head"><div><h2>光电耦合器失效分析（FA）工作台</h2><p>记录失效模式、客观物理/电气证据、根因假设与验证结论；分析提交后由非作者独立审核。</p></div><button className="secondary" disabled={busy||!ncId} onClick={()=>void load()}>刷新</button></div>
    {error&&<p className="error" role="status">{error}</p>}
    <label>选择关联不符合项<select value={ncId} onChange={e=>setNcId(e.target.value)}><option value="">选择光耦检测或可靠性异常</option>{eligible.map(x=><option key={x.id} value={x.id}>{x.nc_code} · {x.title} · {x.status}</option>)}</select></label>
    {selected&&<p className="muted">当前异常：{selected.nc_code} · {selected.title} · {selected.status}</p>}
    {selected&&selected.status!=='closed'&&canManage&&<form className="form-grid" onSubmit={submit}>
      <label>分析方法<select value={form.analysis_method} onChange={e=>setForm({...form,analysis_method:e.target.value})}>
        <option value="visual_inspection">外观检查</option><option value="electrical_characterization">电气特性分析</option><option value="curve_tracing">曲线追踪</option><option value="thermal_analysis">热分析</option><option value="xray">X-ray</option><option value="decapsulation">开封分析</option><option value="microscopy">显微分析</option><option value="cross_section">切片分析</option><option value="material_analysis">材料分析</option><option value="other">其他</option>
      </select></label>
      <label>失效模式<input required minLength={5} maxLength={1000} value={form.failure_mode} onChange={e=>setForm({...form,failure_mode:e.target.value})} placeholder="例如：CTR 低于规格下限、暗电流超限、绝缘失效"/></label>
      <label className="wide">观察到的客观证据<textarea required minLength={20} rows={3} value={form.observed_evidence} onChange={e=>setForm({...form,observed_evidence:e.target.value})} placeholder="记录测量值、样品编号、测试条件、照片/X-ray/曲线等可复核事实"/></label>
      <label className="wide">根因假设<textarea required minLength={20} rows={3} value={form.root_cause_hypothesis} onChange={e=>setForm({...form,root_cause_hypothesis:e.target.value})} placeholder="写明具体物理机制及其与失效现象的因果关系，不要只写“材料异常”等结论"/></label>
      <label className="wide">假设验证过程<textarea required minLength={20} rows={3} value={form.hypothesis_verification} onChange={e=>setForm({...form,hypothesis_verification:e.target.value})} placeholder="说明采用何种对比、复测、切片或分析方法排除/支持假设"/></label>
      <label className="wide">分析结论<textarea required minLength={20} rows={3} value={form.conclusion} onChange={e=>setForm({...form,conclusion:e.target.value})} placeholder="说明证据支持程度、局限性及尚未排除的可能原因"/></label>
      <label className="wide">关联原始调查证据（可多选）
        <select multiple value={form.evidence_ids.map(String)} onChange={e=>setForm({...form,evidence_ids:Array.from(e.target.selectedOptions).map(o=>Number(o.value))})}>
          {evidence.map(x=><option key={x.id} value={x.id}>#{x.id} · {x.original_filename} · {x.evidence_type} · {x.sha256.slice(0,12)}</option>)}
        </select>
      </label>
      <button className="primary" disabled={busy}>提交结构化 FA 分析</button>
    </form>}
    {!canManage&&<p className="muted">当前账号没有 FA 记录管理权限。</p>}
    <h3>分析记录与独立审核</h3>
    {submissions.map(x=>{
      const d=x.details??{};const reviewed=reviews.some(r=>Number(r.details?.source_event_id)===x.id);
      return <section className="panel" key={x.id}>
        <p><strong>分析记录 #{x.id}</strong> · {new Date(x.created_at).toLocaleString()} · 分析人 ID {x.actor_id}</p>
        <p>方法：{String(d.analysis_method??'')}；失效模式：{String(d.failure_mode??'')}</p>
        <p>客观证据：{String(d.observed_evidence??'')}</p><p>根因假设：{String(d.root_cause_hypothesis??'')}</p>
        <p>假设验证：{String(d.hypothesis_verification??'')}</p><p>分析结论：{String(d.conclusion??'')}</p>
        <p>证据附件 ID：{Array.isArray(d.evidence_ids)?d.evidence_ids.join(', '):'无'}</p>
        {reviewed&&<div className="status-chip">审核结论：{({accepted:'接受',rejected:'拒绝',needs_more_evidence:'要求补充证据'} as Record<string,string>)[String(reviews.find(r=>Number(r.details?.source_event_id)===x.id)?.details?.decision??'')]??'已审核'}；审核人 ID {reviews.find(r=>Number(r.details?.source_event_id)===x.id)?.actor_id??'—'}<p>{String(reviews.find(r=>Number(r.details?.source_event_id)===x.id)?.details?.notes??'')}</p></div>}{!reviewed&&canManage&&selected&&x.actor_id!==userId&&<div className="form-grid">
          <label>审核结论<select value={reviewDecision[x.id]??'accepted'} onChange={e=>setReviewDecision({...reviewDecision,[x.id]:e.target.value})}><option value="accepted">接受分析结论</option><option value="rejected">拒绝分析结论</option><option value="needs_more_evidence">要求补充证据</option></select></label>
          <label className="wide">审核依据<textarea rows={2} minLength={10} value={reviewNotes[x.id]??''} onChange={e=>setReviewNotes({...reviewNotes,[x.id]:e.target.value})} placeholder="核对原始证据、方法适用性、根因逻辑及验证充分性"/></label>
          <button className="secondary" disabled={busy} onClick={()=>void review(x.id)}>提交独立审核</button>
        </div>}
      </section>
    })}
    {!submissions.length&&<p className="muted">该不符合项尚无结构化失效分析记录。</p>}
    {submissions.length>0&&<section className="panel">
      <h3>关联已接受的 FA 结论到 CAPA</h3>
      <p className="muted">仅允许关联最新一份且已由独立审核人接受的结构化分析；关联记录写入不符合项追加时间线。</p>
      <div className="form-grid">
        <label>CAPA 措施<select value={selectedCapaId} onChange={e=>setSelectedCapaId(e.target.value)}><option value="">请选择有效 CAPA</option>{capaActions.filter(x=>['proposed','approved','implemented'].includes(x.status)).map(x=><option key={x.id} value={x.id}>#{x.id} · {x.description.slice(0,70)} · {x.status}</option>)}</select></label>
        <label className="wide">关联说明<input value={capaLinkNote} onChange={e=>setCapaLinkNote(e.target.value)} placeholder="说明该 FA 结论如何支持 CAPA 根因调查（至少10字）"/></label>
        <div className="wide"><button className="primary" disabled={busy||!canManage||!selectedCapaId||!submissions.length||!reviews.some(r=>Number(r.details?.source_event_id)===submissions[submissions.length-1].id&&r.details?.decision==='accepted')} onClick={()=>void linkLatestAnalysisToCapa()}>关联最新已接受 FA 结论</button></div>
      </div>
      <DataTable columns={['关联时间','CAPA','FA 记录','失效模式','关联说明','操作人']} rows={events.filter(x=>x.event_type==='capa_failure_analysis_linked').map(x=>[new Date(x.created_at).toLocaleString(),String(x.details.action_id??''),String(x.details.source_event_id??''),String(x.details.failure_mode??''),String(x.details.note??''),String(x.actor_id)])} empty="尚无 FA 与 CAPA 关联记录"/>
    </section>}
  </article>;
}
