import {useEffect,useState} from 'react';
import {api} from './api';

type AuditLog={id:number;actor_user_id:number|null;action:string;entity_type:string;entity_id:string|null;details:Record<string,unknown>;created_at:string};
type Page<T>={items:T[];total:number;limit:number;offset:number;has_more:boolean};

export default function AuditLogWorkspace({token}:{token:string}){
 const [items,setItems]=useState<AuditLog[]>([]);
 const [total,setTotal]=useState(0);
 const [hasMore,setHasMore]=useState(false);
 const [busy,setBusy]=useState(false);
 const [error,setError]=useState('');
 const [filters,setFilters]=useState({entity_type:'',entity_id:'',action:'',actor_user_id:'',since:'',until:''});
 function query(offset:number){
  const params=new URLSearchParams({limit:'100',offset:String(offset)});
  Object.entries(filters).forEach(([key,value])=>{if(value.trim())params.set(key,value.trim())});
  return '/api/audit-logs/paged?'+params.toString();
 }
 async function load(){
  setBusy(true);setError('');
  try{const page=await api<Page<AuditLog>>(query(0),token);setItems(page.items);setTotal(page.total);setHasMore(page.has_more);}
  catch(e){setError(e instanceof Error?e.message:'审计日志加载失败');}
  finally{setBusy(false);}
 }
 async function loadMore(){
  if(busy||!hasMore)return;
  setBusy(true);setError('');
  try{const page=await api<Page<AuditLog>>(query(items.length),token);setItems(current=>[...current,...page.items]);setTotal(page.total);setHasMore(page.has_more);}
  catch(e){setError(e instanceof Error?e.message:'加载更多审计日志失败');}
  finally{setBusy(false);}
 }
 useEffect(()=>{let live=true;setBusy(true);setError('');
  api<Page<AuditLog>>(query(0),token).then(page=>{if(live){setItems(page.items);setTotal(page.total);setHasMore(page.has_more);}})
   .catch(e=>{if(live)setError(e instanceof Error?e.message:'审计日志加载失败');})
   .finally(()=>{if(live)setBusy(false)});
  return()=>{live=false};
 },[token,filters.entity_type,filters.entity_id,filters.action,filters.actor_user_id,filters.since,filters.until]);
 const fields:[keyof typeof filters,string][]=[['entity_type','对象类型'],['entity_id','对象 ID'],['action','操作'],['actor_user_id','操作人 ID'],['since','开始时间'],['until','结束时间']];
 return <section className="workspace">
  <div className="section-heading"><div><p className="eyebrow">TRACEABILITY & ACCOUNTABILITY</p><h2>系统审计日志</h2><p className="muted">只读查询；按时间倒序展示，保留原始审计事件。</p></div><button onClick={load} disabled={busy}>刷新</button></div>
  <div className="form-grid">{fields.map(([key,title])=><label key={key}>{title}<input value={filters[key]} type={key==='since'||key==='until'?'datetime-local':'text'} onChange={e=>setFilters(current=>({...current,[key]:e.target.value}))}/></label>)}</div>
  {error&&<p className="error" role="alert">{error}</p>}
  <p className="muted small">已加载 {items.length} / {total} 条审计记录</p>
  <div className="table-wrap"><table><thead><tr><th>时间</th><th>操作人</th><th>操作</th><th>对象类型</th><th>对象 ID</th><th>详情</th></tr></thead><tbody>
   {items.map(item=><tr key={item.id}><td>{new Date(item.created_at).toLocaleString()}</td><td>{item.actor_user_id??'系统'}</td><td>{item.action}</td><td>{item.entity_type}</td><td>{item.entity_id??'—'}</td><td><details><summary>查看</summary><pre>{JSON.stringify(item.details,null,2)}</pre></details></td></tr>)}
   {!items.length&&<tr><td colSpan={6}>{busy?'加载中…':'暂无审计记录'}</td></tr>}
  </tbody></table></div>
  {hasMore&&<button onClick={loadMore} disabled={busy}>{busy?'加载中…':'加载更多审计记录'}</button>}
 </section>;
}
