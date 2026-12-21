import {useEffect,useState} from 'react';
import {api} from './api';

type ReportSettings={
  id:number;laboratory_name:string;laboratory_address:string;contact_phone:string;contact_email:string;
  report_code_prefix:string;report_code_pattern:string;header_text:string;footer_text:string;
  signer_name:string;signer_title:string;signer_contact:string;
  accreditation_mark_placeholder_enabled:boolean;updated_by:number|null;updated_at:string;
};
type ReportSettingsForm=Omit<ReportSettings,'id'|'updated_by'|'updated_at'>;

const empty:ReportSettingsForm={
  laboratory_name:'',laboratory_address:'',contact_phone:'',contact_email:'',
  report_code_prefix:'LIMS',report_code_pattern:'{prefix}-{YYYY}-{sequence:04d}',
  header_text:'',footer_text:'',signer_name:'',signer_title:'',signer_contact:'',
  accreditation_mark_placeholder_enabled:false,
};

export default function ReportSettingsWorkspace({token,canManage}:{token:string;canManage:boolean}){
  const [form,setForm]=useState<ReportSettingsForm>(empty);
  const [code,setCode]=useState('');
  const [updatedAt,setUpdatedAt]=useState('');
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState('');

  useEffect(()=>{
    let active=true;
    api<ReportSettings>('/api/report-settings',token).then(value=>{
      if(!active)return;
      const {id,updated_by,updated_at,...settings}=value;
      setForm(settings);setUpdatedAt(updated_at);
    }).catch(e=>{if(active)setError(e instanceof Error?e.message:'报告模板设置加载失败');});
    return()=>{active=false;};
  },[token]);

  async function save(event:React.FormEvent){
    event.preventDefault();setBusy(true);setError('');
    try{
      const value=await api<ReportSettings>('/api/report-settings',token,{method:'PUT',body:JSON.stringify(form)});
      const {id,updated_by,updated_at,...settings}=value;
      setForm(settings);setUpdatedAt(updated_at);setError('报告模板设置已保存；后续新生成的报告 PDF 使用新设置，既有报告 PDF 保持不可变。');
    }catch(e){setError(e instanceof Error?e.message:'报告模板设置保存失败');}
    finally{setBusy(false);}
  }

  async function allocateCode(){
    setBusy(true);setError('');
    try{
      const result=await api<{report_code:string;sequence:number;generated_at:string}>('/api/report-settings/next-code',token,{method:'POST'});
      setCode(result.report_code);setError('已分配新的报告编号。请在创建对应报告时使用；未使用的编号不会自动回收。');
    }catch(e){setError(e instanceof Error?e.message:'报告编号生成失败');}
    finally{setBusy(false);}
  }

  return <div className="dashboard-grid">
    <article className="panel wide">
      <div className="panel-head"><div><h2>实验室报告模板设置</h2><p>设置用于后续新生成的报告 PDF。既有已签发报告及其 PDF 快照不会被设置变更覆盖。</p></div></div>
      {error&&<p role="status" className="error-banner">{error}</p>}
      <form className="form-grid" onSubmit={save}>
        <h3 className="wide">实验室信息</h3>
        <label className="wide">实验室名称<input maxLength={240} value={form.laboratory_name} disabled={!canManage||busy} onChange={e=>setForm({...form,laboratory_name:e.target.value})}/></label>
        <label className="wide">实验室地址<textarea rows={2} maxLength={2000} value={form.laboratory_address} disabled={!canManage||busy} onChange={e=>setForm({...form,laboratory_address:e.target.value})}/></label>
        <label>联系电话<input maxLength={80} value={form.contact_phone} disabled={!canManage||busy} onChange={e=>setForm({...form,contact_phone:e.target.value})}/></label>
        <label>联系邮箱<input type="email" maxLength={254} value={form.contact_email} disabled={!canManage||busy} onChange={e=>setForm({...form,contact_email:e.target.value})}/></label>

        <h3 className="wide">报告编号规则</h3>
        <label>编号前缀<input required maxLength={24} value={form.report_code_prefix} disabled={!canManage||busy} onChange={e=>setForm({...form,report_code_prefix:e.target.value})}/></label>
        <label className="wide">编号格式<input required maxLength={120} value={form.report_code_pattern} disabled={!canManage||busy} onChange={e=>setForm({...form,report_code_pattern:e.target.value})}/></label>
        <p className="muted wide">可用变量：{'{prefix}'}、{'{YYYY}'}、{'{YY}'}、{'{MM}'}、{'{DD}'}、{'{sequence:04d}'}。必须且只能出现一个 sequence。编号序列为全局连续分配，已分配编号不回收。</p>
        <div className="form-actions wide">
          <button type="button" className="secondary" disabled={busy||!canManage} onClick={()=>void allocateCode()}>生成下一个报告编号</button>
          {code&&<output aria-label="已分配报告编号"><strong>{code}</strong></output>}
        </div>

        <h3 className="wide">页眉与页脚</h3>
        <label className="wide">页眉文字<input maxLength={500} value={form.header_text} disabled={!canManage||busy} onChange={e=>setForm({...form,header_text:e.target.value})}/></label>
        <label className="wide">页脚文字<textarea rows={2} maxLength={1000} value={form.footer_text} disabled={!canManage||busy} onChange={e=>setForm({...form,footer_text:e.target.value})}/></label>

        <h3 className="wide">签发人信息</h3>
        <label>签发人姓名<input maxLength={160} value={form.signer_name} disabled={!canManage||busy} onChange={e=>setForm({...form,signer_name:e.target.value})}/></label>
        <label>职务/职称<input maxLength={160} value={form.signer_title} disabled={!canManage||busy} onChange={e=>setForm({...form,signer_title:e.target.value})}/></label>
        <label className="wide">签发人联系方式<input maxLength={254} value={form.signer_contact} disabled={!canManage||busy} onChange={e=>setForm({...form,signer_contact:e.target.value})}/></label>
        <p className="muted wide">签发人信息仅作为报告模板中的配置展示，不替代报告编制、技术审核、批准流程或任何依法/依程序要求的签名。</p>

        <h3 className="wide">认可标识预留位置</h3>
        <p className="error-banner wide">严禁仿制、上传或使用 CNAS/其他认可机构标识。未取得相应认可及书面使用授权前，不得启用或在任何对外报告中使用认可标识。系统仅提供不含图案的空白位置占位。</p>
        <label className="wide"><input type="checkbox" checked={form.accreditation_mark_placeholder_enabled} disabled={!canManage||busy} onChange={e=>setForm({...form,accreditation_mark_placeholder_enabled:e.target.checked})}/> 在后续 PDF 中显示“认可标识预留位置”文字占位（不是标志）</label>
        {canManage&&<button className="primary" disabled={busy} type="submit">保存报告模板设置</button>}
        {!canManage&&<p className="muted wide">当前账号仅可查看设置；需要 reports.settings.manage 权限才能修改。</p>}
      </form>
      {updatedAt&&<p className="muted">最近更新：{new Date(updatedAt).toLocaleString()}</p>}
    </article>
  </div>;
}
