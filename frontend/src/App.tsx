import { useEffect, useMemo, useState } from 'react';
import { api, type Contract, type Customer, type Equipment, type Nonconformity, type RawData, type Report, type Sample, type Task, type Template, type User, label } from './api';

type Section = 'overview' | 'customers' | 'contracts' | 'samples' | 'tasks' | 'equipment' | 'reports' | 'quality' | 'optocouplers';
type LoginResponse = { access_token: string; token_type: string };

const sections: { key: Section; title: string; permission?: string }[] = [
  { key: 'overview', title: '工作台' },
  { key: 'customers', title: '客户', permission: 'contracts.read' },
  { key: 'contracts', title: '合同', permission: 'contracts.read' },
  { key: 'samples', title: '样品', permission: 'samples.read' },
  { key: 'tasks', title: '试验任务', permission: 'tasks.read' },
  { key: 'equipment', title: '设备', permission: 'equipment.read' },
  { key: 'reports', title: '报告', permission: 'reports.read' },
  { key: 'quality', title: '质量管理', permission: 'nonconformities.read' },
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
  const [equipment, setEquipment] = useState<Equipment[]>([]); const [templates, setTemplates] = useState<Template[]>([]);
  const [reports, setReports] = useState<Report[]>([]); const [ncs, setNcs] = useState<Nonconformity[]>([]); const [rawData, setRawData] = useState<RawData[]>([]);
  const [modal, setModal] = useState<Section | null>(null);

  function login(value: string, account: User) { setToken(value); setUser(account); setError(''); }
  function logout() { setToken(''); setUser(null); setSection('overview'); }
  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    setBusy(true); setError('');
    Promise.allSettled([
      api<Customer[]>('/api/customers', token), api<Contract[]>('/api/contracts', token), api<Sample[]>('/api/samples', token),
      api<Task[]>('/api/tasks', token), api<Equipment[]>('/api/equipment', token), api<Template[]>('/api/test-templates', token),
      api<Report[]>('/api/reports', token), api<Nonconformity[]>('/api/nonconformities', token), api<RawData[]>('/api/raw-data', token),
    ]).then(results => {
      if (cancelled) return;
      const setters = [setCustomers, setContracts, setSamples, setTasks, setEquipment, setTemplates, setReports, setNcs, setRawData] as const;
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
        {section === 'contracts' && <DataTable columns={['合同编号', '客户 ID', '检测范围', '评审状态', '创建时间']} rows={contracts.map(x => [x.contract_code, String(x.customer_id), x.scope, label(x.review_status), new Date(x.created_at).toLocaleDateString()])} empty="暂无合同记录" />}
        {section === 'samples' && <DataTable columns={['样品编号', '型号', '数量', '合同 ID', '状态', '接收时间']} rows={samples.map(x => [x.sample_code, x.model, String(x.quantity), String(x.contract_id), label(x.status), new Date(x.received_at).toLocaleDateString()])} empty="暂无样品记录" />}
        {section === 'tasks' && <DataTable columns={['任务编号', '样品 ID', '模板 ID', '状态', '创建时间']} rows={tasks.map(x => [x.task_code, String(x.sample_id), String(x.template_id), label(x.status), new Date(x.created_at).toLocaleDateString()])} empty="暂无试验任务" />}
        {section === 'equipment' && <DataTable columns={['设备编号', '设备名称', '状态', '校准到期']} rows={equipment.map(x => [x.equipment_code, x.name, label(x.status), x.calibration_due_at ? new Date(x.calibration_due_at).toLocaleDateString() : '未设置'])} empty="暂无设备" />}
        {section === 'reports' && <DataTable columns={['报告编号', '任务 ID', '版本', '状态', '创建时间']} rows={reports.map(x => [x.report_code, String(x.task_id), `v${x.version}`, label(x.status), new Date(x.created_at).toLocaleDateString()])} empty="暂无报告" />}
        {section === 'optocouplers' && <OptocouplerWorkspace token={token} canManage={can('ic.manage')} canExecute={can('ic.execute')} canApproveSpec={can('ic.specifications.approve')} />}
        {section === 'quality' && <div className="dashboard-grid"><article className="panel"><div className="panel-head"><div><h2>不符合项</h2><p>纠正与预防措施跟踪</p></div></div><DataTable columns={['编号', '标题', '状态', '创建时间']} rows={ncs.map(x => [x.nc_code, x.title, label(x.status), new Date(x.created_at).toLocaleDateString()])} empty="暂无不符合项" /></article><article className="panel"><div className="panel-head"><div><h2>原始数据</h2><p>检测记录数量 {rawData.length}</p></div></div><DataTable columns={['记录 ID', '任务 ID', '类型', '记录时间']} rows={rawData.slice(0, 8).map(x => [String(x.id), String(x.task_id), x.record_type, new Date(x.recorded_at).toLocaleString()])} empty="暂无原始数据" /></article></div>}
      </section>
    </main>
    {modal && <CreateModal section={modal} token={token} customers={customers} contracts={contracts} samples={samples} templates={templates} onClose={() => setModal(null)} onCreated={() => { setModal(null); setRefresh(x => x + 1); }} />}
  </div>;
}

function DataTable({ columns, rows, empty }: { columns: string[]; rows: string[][]; empty: string }) {
  if (!rows.length) return <div className="empty-state"><span>▤</span><p>{empty}</p></div>;
  return <div className="table-wrap"><table><thead><tr>{columns.map(c => <th key={c}>{c}</th>)}</tr></thead><tbody>{rows.map((row, i) => <tr key={i}>{row.map((cell, j) => <td key={j}>{j === 3 && ['待评审', '进行中', '开放', '已批准', '已通过'].includes(cell) ? <span className="status-chip">{cell}</span> : cell}</td>)}</tr>)}</tbody></table></div>;
}

type CreateModalProps = { section: Section; token: string; customers: Customer[]; contracts: Contract[]; samples: Sample[]; templates: Template[]; onClose: () => void; onCreated: () => void };
function CreateModal({ section, token, customers, contracts, samples, templates, onClose, onCreated }: CreateModalProps) {
  const [values, setValues] = useState<Record<string, string>>({}); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const fields: Record<string, { key: string; label: string; type?: string; required?: boolean; options?: { value: string; label: string }[] }[]> = {
    customers: [{ key: 'customer_code', label: '客户编号', required: true }, { key: 'name', label: '客户名称', required: true }, { key: 'contact_name', label: '联系人' }, { key: 'email', label: '邮箱', type: 'email' }, { key: 'phone', label: '电话' }, { key: 'address', label: '地址' }],
    contracts: [{ key: 'contract_code', label: '合同编号', required: true }, { key: 'customer_id', label: '客户', type: 'select', required: true, options: customers.map(x => ({ value: String(x.id), label: `${x.customer_code} — ${x.name}` })) }, { key: 'scope', label: '检测范围', type: 'textarea', required: true }],
    samples: [{ key: 'sample_code', label: '样品编号', required: true }, { key: 'customer_id', label: '客户', type: 'select', required: true, options: customers.map(x => ({ value: String(x.id), label: x.name })) }, { key: 'contract_id', label: '已通过合同', type: 'select', required: true, options: contracts.filter(x => x.review_status === 'accepted').map(x => ({ value: String(x.id), label: x.contract_code })) }, { key: 'model', label: '产品型号', required: true }, { key: 'manufacturer', label: '制造商' }, { key: 'lot_number', label: '批次号' }, { key: 'serial_number', label: '序列号' }, { key: 'quantity', label: '数量', type: 'number', required: true }, { key: 'condition_on_receipt', label: '接收状态' }],
    tasks: [{ key: 'task_code', label: '任务编号', required: true }, { key: 'sample_id', label: '样品', type: 'select', required: true, options: samples.map(x => ({ value: String(x.id), label: x.sample_code })) }, { key: 'template_id', label: '试验模板', type: 'select', required: true, options: templates.filter(x => x.is_active).map(x => ({ value: String(x.id), label: x.name })) }, { key: 'notes', label: '备注', type: 'textarea' }],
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
    if (section === 'tasks') { delete body.notes; body.notes = values.notes || null; }
    try { await api(endpoints[section]!, token, { method: 'POST', body: JSON.stringify(body) }); onCreated(); }
    catch (e) { setError(e instanceof Error ? e.message : '创建失败'); }
    finally { setBusy(false); }
  }
  return <div className="modal-backdrop" role="presentation" onMouseDown={e => { if (e.target === e.currentTarget) onClose(); }}><form className="modal" onSubmit={submit}>
    <div className="modal-head"><div><p className="eyebrow">NEW RECORD</p><h2>新建{sections.find(x => x.key === section)?.title}</h2></div><button type="button" className="icon-button" onClick={onClose} aria-label="关闭">×</button></div>
    <div className="form-grid">{schema.map(field => <label key={field.key} className={field.type === 'textarea' ? 'wide' : ''}>{field.label}{field.type === 'select' ? <select required={field.required} value={values[field.key] ?? ''} onChange={e => setValues({ ...values, [field.key]: e.target.value })}><option value="">请选择</option>{field.options?.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}</select> : field.type === 'textarea' ? <textarea required={field.required} value={values[field.key] ?? ''} onChange={e => setValues({ ...values, [field.key]: e.target.value })} /> : <input required={field.required} type={field.type ?? 'text'} min={field.type === 'number' ? '1' : undefined} value={values[field.key] ?? ''} onChange={e => setValues({ ...values, [field.key]: e.target.value })} />}</label>)}</div>
    {error && <p className="error" role="alert">{error}</p>}<div className="modal-actions"><button type="button" className="secondary" onClick={onClose}>取消</button><button className="primary" disabled={busy}>{busy ? '提交中…' : '创建记录'}</button></div>
  </form></div>;
}


type ICProductRow = { id: number; product_code: string; product_name: string; device_family: string; package_type?: string | null; lifecycle_status: string };
type ICLotRow = { id: number; lot_number: string; product_id: number; quantity: number; sample_stage: string; status: string };
type OptoTestRow = { id: number; product_id: number; lot_id: number; unit_identifier: string; parameter_code: string; measured_value: number; unit: string; lower_limit?: number | null; upper_limit?: number | null; verdict: string; specification_revision: string; measured_at: string };

function OptocouplerWorkspace({ token, canManage, canExecute, canApproveSpec }: { token: string; canManage: boolean; canExecute: boolean; canApproveSpec: boolean }) {
  const [products, setProducts] = useState<ICProductRow[]>([]);
  const [lots, setLots] = useState<ICLotRow[]>([]);
  const [records, setRecords] = useState<OptoTestRow[]>([]);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [product, setProduct] = useState({ product_code: '', product_name: '', device_family: 'optocoupler', package_type: 'DIP-4' });
  const [lot, setLot] = useState({ lot_number: '', product_id: '', quantity: '1', sample_stage: 'package' });
  const [spec, setSpec] = useState({ product_id: '', specification_revision: 'A', acceptance_limits: '{}' });
  const [test, setTest] = useState({ product_id: '', lot_id: '', unit_identifier: '', parameter_code: 'CTR', measured_value: '', unit: '%', specification_revision: 'A', method_document_id: '', method_version: '', equipment_id: '' });
  const [tab, setTab] = useState<'overview' | 'product' | 'lot' | 'spec' | 'test'>('overview');

  async function load() {
    const results = await Promise.all([
      api<ICProductRow[]>('/api/ic/products', token),
      api<ICLotRow[]>('/api/ic/lots', token),
      api<OptoTestRow[]>('/api/ic/optocouplers/test-records', token),
    ]);
    setProducts(results[0].filter(x => x.device_family.toLowerCase().includes("opto"))); setLots(results[1]); setRecords(results[2]);
  }
  useEffect(() => { load().catch(e => setError(e instanceof Error ? e.message : '加载光耦数据失败')); }, [token]);

  async function submit(path: string, body: Record<string, unknown>) {
    setBusy(true); setError('');
    try { await api(path, token, { method: path.endsWith('/specification') ? 'PUT' : 'POST', body: JSON.stringify(body) }); await load(); setTab('overview'); }
    catch (e) { setError(e instanceof Error ? e.message : '提交失败'); }
    finally { setBusy(false); }
  }
  return <div className="opto-workspace">
    <div className="opto-tabs">
      {(['overview','product','lot','spec','test'] as const).map(key => <button key={key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>{({overview:'业务总览',product:'产品建档',lot:'批次登记',spec:'规格版本',test:'单颗检测'})[key]}</button>)}
    </div>
    {error && <div className="error-banner" role="alert">{error}<button onClick={() => setError('')}>关闭</button></div>}
    {tab === 'overview' && <>
      <div className="stats-grid opto-stats"><article className="stat-card"><p>光耦型号</p><strong>{products.length}</strong></article><article className="stat-card"><p>检测批次</p><strong>{lots.length}</strong></article><article className="stat-card"><p>单颗检测记录</p><strong>{records.length}</strong></article><article className="stat-card"><p>检测不合格</p><strong>{records.filter(x => x.verdict === 'fail').length}</strong></article></div>
      <article className="panel"><div className="panel-head"><div><h2>光耦产品档案</h2><p>产品型号与封装信息</p></div></div><DataTable columns={['型号编码','产品名称','产品族','封装','生命周期']} rows={products.map(x => [x.product_code,x.product_name,x.device_family,x.package_type ?? '—',label(x.lifecycle_status)])} empty="暂无光耦型号，请先进行产品建档" /></article>
      <article className="panel opto-panel"><div className="panel-head"><div><h2>最近单颗检测</h2><p>依据产品规格修订版保存检测限值</p></div></div><DataTable columns={['批次 ID','单颗编号','参数','实测值','单位','规格版本','判定']} rows={records.slice(0,20).map(x => [String(x.lot_id),x.unit_identifier,x.parameter_code,String(x.measured_value),x.unit,x.specification_revision,label(x.verdict)])} empty="暂无检测记录" /></article>
    </>}
    {tab === 'product' && <article className="panel opto-form"><h2>光耦产品建档</h2><p className="muted">先建立产品型号，再登记生产批次和规格版本。</p><div className="form-grid">
      <label>产品型号编码<input value={product.product_code} onChange={e=>setProduct({...product,product_code:e.target.value})}/></label><label>产品名称<input value={product.product_name} onChange={e=>setProduct({...product,product_name:e.target.value})}/></label><label>产品族<input value={product.device_family} onChange={e=>setProduct({...product,device_family:e.target.value})}/></label><label>封装类型<input value={product.package_type} onChange={e=>setProduct({...product,package_type:e.target.value})}/></label>
    </div><button className="primary" disabled={!canManage || busy || !product.product_code || !product.product_name} onClick={()=>submit('/api/ic/products',{...product,lifecycle_status:'production'})}>保存产品</button>{!canManage && <p className="muted">当前账号没有产品管理权限。</p>}</article>}
    {tab === 'lot' && <article className="panel opto-form"><h2>光耦批次登记</h2><div className="form-grid">
      <label>产品型号<select value={lot.product_id} onChange={e=>setLot({...lot,product_id:e.target.value})}><option value="">请选择产品</option>{products.map(x=><option key={x.id} value={x.id}>{x.product_code} — {x.product_name}</option>)}</select></label><label>批次号<input value={lot.lot_number} onChange={e=>setLot({...lot,lot_number:e.target.value})}/></label><label>数量<input type="number" min="1" value={lot.quantity} onChange={e=>setLot({...lot,quantity:e.target.value})}/></label><label>样品阶段<select value={lot.sample_stage} onChange={e=>setLot({...lot,sample_stage:e.target.value})}><option value="package">封装成品</option><option value="engineering_sample">工程样品</option><option value="production_sample">量产样品</option><option value="wafer">晶圆</option></select></label>
    </div><button className="primary" disabled={!canManage || busy || !lot.product_id || !lot.lot_number} onClick={()=>submit('/api/ic/lots',{...lot,product_id:Number(lot.product_id),quantity:Number(lot.quantity),traceability_data:{}})}>登记批次</button></article>}
    {tab === 'spec' && <article className="panel opto-form"><h2>产品规格版本</h2><p className="muted">规格版本一经创建不可覆盖。请按已批准的产品规格、客户要求和受控方法录入判定限值；不要直接套用示例值。</p><div className="form-grid"><label>产品型号<select value={spec.product_id} onChange={e=>setSpec({...spec,product_id:e.target.value})}><option value="">请选择产品</option>{products.map(x=><option key={x.id} value={x.id}>{x.product_code}</option>)}</select></label><label>规格修订号<input value={spec.specification_revision} onChange={e=>setSpec({...spec,specification_revision:e.target.value})}/></label><label className="wide">判定限值 JSON<textarea rows={5} value={spec.acceptance_limits} onChange={e=>setSpec({...spec,acceptance_limits:e.target.value})}/></label></div><button className="primary" disabled={!canManage || busy || !spec.product_id} onClick={()=>{try{submit('/api/ic/optocouplers/'+spec.product_id+'/specification',{specification_revision:spec.specification_revision,acceptance_limits:JSON.parse(spec.acceptance_limits)});}catch{setError('判定限值 JSON 格式错误');}}}>创建规格修订版</button><button className="secondary" disabled={!canApproveSpec || busy || !spec.product_id || !spec.specification_revision} onClick={()=>submit('/api/ic/optocouplers/'+spec.product_id+'/specification/'+encodeURIComponent(spec.specification_revision)+'/approve',{})}>质量负责人批准该版本</button>{!canApproveSpec && <p className="muted">需由具有规格批准权限的质量负责人完成批准。</p>}</article>}
    {tab === 'test' && <article className="panel opto-form"><h2>光耦单颗检测录入</h2><p className="muted">系统根据指定产品规格版本自动取得限值并判定，检测人员不能自行修改限值。</p><div className="form-grid">
      <label>产品型号<select value={test.product_id} onChange={e=>setTest({...test,product_id:e.target.value,lot_id:''})}><option value="">请选择产品</option>{products.map(x=><option key={x.id} value={x.id}>{x.product_code}</option>)}</select></label><label>批次<select value={test.lot_id} onChange={e=>setTest({...test,lot_id:e.target.value})}><option value="">请选择批次</option>{lots.filter(x=>x.product_id===Number(test.product_id)).map(x=><option key={x.id} value={x.id}>{x.lot_number}</option>)}</select></label><label>单颗编号<input value={test.unit_identifier} onChange={e=>setTest({...test,unit_identifier:e.target.value})}/></label><label>检测参数<input value={test.parameter_code} onChange={e=>setTest({...test,parameter_code:e.target.value.toUpperCase()})}/></label><label>实测值<input type="number" step="any" value={test.measured_value} onChange={e=>setTest({...test,measured_value:e.target.value})}/></label><label>单位<input value={test.unit} onChange={e=>setTest({...test,unit:e.target.value})}/></label><label>规格修订号<input value={test.specification_revision} onChange={e=>setTest({...test,specification_revision:e.target.value})}/></label><label>受控方法文件 ID<input type="number" value={test.method_document_id} onChange={e=>setTest({...test,method_document_id:e.target.value})}/></label><label>方法版本<input value={test.method_version} onChange={e=>setTest({...test,method_version:e.target.value})}/></label><label>设备 ID（可选）<input type="number" value={test.equipment_id} onChange={e=>setTest({...test,equipment_id:e.target.value})}/></label>
    </div><button className="primary" disabled={!canExecute || busy || !test.product_id || !test.lot_id || !test.unit_identifier || !test.method_document_id || !test.method_version || !test.measured_value} onClick={()=>submit('/api/ic/optocouplers/test-records',{product_id:Number(test.product_id),lot_id:Number(test.lot_id),unit_identifier:test.unit_identifier,parameter_code:test.parameter_code,measured_value:Number(test.measured_value),unit:test.unit,specification_revision:test.specification_revision,method_document_id:Number(test.method_document_id),method_version:test.method_version,equipment_id:test.equipment_id?Number(test.equipment_id):null,test_conditions:{}})}>提交检测结果</button></article>}
    <div className="panel opto-panel"><div className="panel-head"><div><h2>批次追溯</h2><p>产品型号与生产批次关联</p></div></div><DataTable columns={['批次号','产品 ID','数量','阶段','状态']} rows={lots.map(x=>[x.lot_number,String(x.product_id),String(x.quantity),label(x.sample_stage),label(x.status)])} empty="暂无批次" /></div>
  </div>;
}

export default App;
