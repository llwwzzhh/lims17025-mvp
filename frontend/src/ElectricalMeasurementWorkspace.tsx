import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { api } from './api';

type Product = { id:number; product_code:string; product_name:string };
type Lot = { id:number; product_id:number; lot_number:string; status:string; quantity:number };
type Equipment = { id:number; equipment_code:string; name:string; status:string; calibration_due_at?:string|null; maintenance_due_at?:string|null };
type Method = { id:number; document_code:string; title:string; status:string; current_version:string };
type Specification = { id:number; specification_revision:string; status:string; acceptance_limits:Record<string,{unit?:string;lower?:number|null;upper?:number|null}> };
type Measurement = { id:number; product_id:number; lot_id:number|null; unit_identifier:string; parameter_code:string; parameter_name:string; measured_value:number; unit:string; lower_limit:number|null; upper_limit:number|null; specification_revision:string; verdict:string; test_conditions:Record<string,unknown>; equipment_id:number|null; method_document_id:number|null; method_version:string|null; recorded_by:number; measured_at:string };

const empty = {productId:'',lotId:'',unitIdentifier:'',parameterCode:'',parameterName:'',value:'',unit:'',revision:'',methodId:'',methodVersion:'',equipmentId:'',conditions:'{}'};

export default function ElectricalMeasurementWorkspace({token,canExecute}:{token:string;canExecute:boolean}) {
  const [products,setProducts]=useState<Product[]>([]);
  const [lots,setLots]=useState<Lot[]>([]);
  const [equipment,setEquipment]=useState<Equipment[]>([]);
  const [methods,setMethods]=useState<Method[]>([]);
  const [specifications,setSpecifications]=useState<Specification[]>([]);
  const [rows,setRows]=useState<Measurement[]>([]);
  const [form,setForm]=useState(empty);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);

  async function loadRows() {
    try { setRows(await api<Measurement[]>('/api/ic/quality/electrical-measurements',token)); }
    catch(e) { setError(e instanceof Error?e.message:'刷新电气检测记录失败'); }
  }
  useEffect(()=>{
    let live=true;
    Promise.allSettled([
      api<Product[]>('/api/ic/products',token),
      api<Lot[]>('/api/ic/lots',token),
      api<Equipment[]>('/api/equipment',token),
      api<Method[]>('/api/documents',token),
      api<Measurement[]>('/api/ic/quality/electrical-measurements',token),
    ] as const).then(results=>{if(!live)return;
      const [p,l,e,m,r]=results;
      if(p.status==='fulfilled')setProducts(p.value);else setError(p.reason instanceof Error?p.reason.message:'产品列表加载失败');
      if(l.status==='fulfilled')setLots(l.value);
      if(e.status==='fulfilled')setEquipment(e.value);
      if(m.status==='fulfilled')setMethods(m.value);
      if(r.status==='fulfilled')setRows(r.value);
    });
    return ()=>{live=false};
  },[token]);
  useEffect(()=>{
    if(!form.productId){setSpecifications([]);return}
    let live=true;
    api<Specification[]>(`/api/ic/optocouplers/${form.productId}/specifications`,token)
      .then(rows=>{if(live)setSpecifications(rows.filter(x=>x.status==='approved'))})
      .catch(e=>{if(live){setSpecifications([]);setError(e instanceof Error?e.message:'加载产品规格失败')}});
    return ()=>{live=false};
  },[token,form.productId]);
  const productLots=useMemo(()=>lots.filter(x=>x.product_id===Number(form.productId)),[lots,form.productId]);
  const activeMethods=methods.filter(x=>x.status==='active');
  const availableEquipment=equipment.filter(x=>x.status==='available'&&!!x.calibration_due_at&&Date.parse(x.calibration_due_at)>=Date.now()&&(!x.maintenance_due_at||Date.parse(x.maintenance_due_at)>=Date.now()));
  const selectedSpecification=specifications.find(x=>x.specification_revision===form.revision);
  const allowedParameters=Object.entries(selectedSpecification?.acceptance_limits??{});
  function set<K extends keyof typeof empty>(key:K,value:string){setForm(old=>({...old,[key]:value}));}
  async function submit(event:FormEvent){
    event.preventDefault();
    if(!canExecute)return;
    setBusy(true);setError('');
    try{
      const conditions=JSON.parse(form.conditions||'{}');
      if(!conditions||Array.isArray(conditions)||typeof conditions!=='object')throw new Error('测试条件必须是 JSON 对象');
      await api('/api/ic/quality/electrical-measurements',token,{method:'POST',body:JSON.stringify({
        product_id:Number(form.productId),lot_id:form.lotId?Number(form.lotId):null,
        unit_identifier:form.unitIdentifier.trim(),parameter_code:form.parameterCode.trim(),
        parameter_name:form.parameterName.trim(),measured_value:Number(form.value),unit:form.unit.trim(),
        specification_revision:form.revision,test_conditions:conditions,
        method_document_id:Number(form.methodId),method_version:form.methodVersion,
        equipment_id:form.equipmentId?Number(form.equipmentId):null,
      })});
      setForm(empty);await loadRows();setError('电气检测记录已保存，判定值由已批准规格限值自动计算。');
    }catch(e){setError(e instanceof Error?e.message:'保存电气检测记录失败');}
    finally{setBusy(false);}
  }
  return <article className="panel wide">
    <div className="panel-head"><div><h2>半导体电气检测记录</h2><p>适用于光电耦合器电气参数人工检测结果录入；系统按已批准规格限值自动判定，不连接 ATE。</p></div><button className="secondary" disabled={busy} onClick={()=>void loadRows()}>刷新</button></div>
    {error&&<p className="status-chip" role="status">{error}</p>}
    {canExecute&&<form className="form-grid" onSubmit={submit}>
      <label>产品<select required value={form.productId} onChange={e=>setForm({...empty,productId:e.target.value})}><option value="">选择产品</option>{products.map(p=><option key={p.id} value={p.id}>{p.product_code} · {p.product_name}</option>)}</select></label>
      <label>批次（可选）<select value={form.lotId} onChange={e=>set('lotId',e.target.value)}><option value="">不关联批次</option>{productLots.map(l=><option key={l.id} value={l.id}>{l.lot_number} · {l.status} · 数量 {l.quantity}</option>)}</select></label>
      <label>单颗编号<input required maxLength={120} value={form.unitIdentifier} onChange={e=>set('unitIdentifier',e.target.value)} placeholder="例如 U001"/></label>
      <label>批准规格版本<select required value={form.revision} onChange={e=>set('revision',e.target.value)}><option value="">选择已批准规格</option>{specifications.map(s=><option key={s.id} value={s.specification_revision}>{s.specification_revision}</option>)}</select></label>
      <label>规格参数代码<select required value={form.parameterCode} onChange={e=>{const entry=allowedParameters.find(([key])=>key===e.target.value);setForm(old=>({...old,parameterCode:e.target.value,unit:entry?.[1]?.unit??old.unit}))}}><option value="">选择规格中定义的参数</option>{allowedParameters.map(([code,limit])=><option key={code} value={code}>{code} · {limit.lower??'—'} 至 {limit.upper??'—'} {limit.unit??''}</option>)}</select></label>
      <label>参数名称<input required maxLength={200} value={form.parameterName} onChange={e=>set('parameterName',e.target.value)} placeholder="例如 电流传输比"/></label>
      <label>实测值<input required type="number" step="any" value={form.value} onChange={e=>set('value',e.target.value)}/></label>
      <label>单位<input required maxLength={40} value={form.unit} onChange={e=>set('unit',e.target.value)} placeholder="%、V、µA"/></label>
      <label>受控检测方法<select required value={form.methodId} onChange={e=>{const m=activeMethods.find(x=>String(x.id)===e.target.value);setForm(old=>({...old,methodId:e.target.value,methodVersion:m?.current_version??''}))}}><option value="">选择有效方法</option>{activeMethods.map(m=><option key={m.id} value={m.id}>{m.document_code} · {m.title} · {m.current_version}</option>)}</select></label>
      <label>方法版本<input required value={form.methodVersion} onChange={e=>set('methodVersion',e.target.value)}/></label>
      <label>设备（可选）<select value={form.equipmentId} onChange={e=>set('equipmentId',e.target.value)}><option value="">不指定设备</option>{availableEquipment.map(x=><option key={x.id} value={x.id}>{x.equipment_code} · {x.name}</option>)}</select></label>
      <label className="wide">测试条件 JSON<textarea rows={3} value={form.conditions} onChange={e=>set('conditions',e.target.value)} placeholder='{"temperature_c":25,"humidity_rh":50}'/></label>
      <button className="primary" disabled={busy||!form.productId||!form.revision||!form.methodId||!form.value.trim()}>保存电气检测记录</button>
    </form>}
    {!canExecute&&<p className="muted">当前账号没有电气检测执行权限。</p>}
    <h3>电气检测历史记录</h3>
    <div className="table-wrap"><table><thead><tr><th>时间</th><th>产品/批次</th><th>单颗编号</th><th>参数</th><th>实测值</th><th>规格范围</th><th>判定</th><th>方法/设备</th></tr></thead><tbody>
      {rows.map(r=><tr key={r.id}><td>{new Date(r.measured_at).toLocaleString()}</td><td>{products.find(p=>p.id===r.product_id)?.product_code??r.product_id} / {lots.find(l=>l.id===r.lot_id)?.lot_number??'—'}</td><td>{r.unit_identifier}</td><td>{r.parameter_code} · {r.parameter_name}</td><td>{r.measured_value} {r.unit}</td><td>{r.lower_limit??'—'} 至 {r.upper_limit??'—'} {r.unit}</td><td><span className="status-chip">{r.verdict}</span></td><td>{methods.find(m=>m.id===r.method_document_id)?.document_code??r.method_document_id} · {r.method_version??'—'} / {equipment.find(x=>x.id===r.equipment_id)?.equipment_code??'—'}</td></tr>)}
      {!rows.length&&<tr><td colSpan={8} className="muted">暂无电气检测记录</td></tr>}
    </tbody></table></div>
  </article>;
}
