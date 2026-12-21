import { useEffect, useState } from 'react';
import { api, type User } from './api';

type Role = { id:number; key:string; name:string; permissions:string[] };

export default function UsersWorkspace({token,canManage,currentUserId}:{token:string;canManage:boolean;currentUserId:number}) {
  const [users,setUsers]=useState<User[]>([]);
  const [roles,setRoles]=useState<Role[]>([]);
  const [draftRoles,setDraftRoles]=useState<Record<number,string[]>>({});
  const [draftActive,setDraftActive]=useState<Record<number,boolean>>({});
  const [username,setUsername]=useState('');
  const [fullName,setFullName]=useState('');
  const [password,setPassword]=useState('');
  const [newRoles,setNewRoles]=useState<string[]>([]);
  const [error,setError]=useState('');
  const [busy,setBusy]=useState(false);
  async function load(){
    const [u,r]=await Promise.all([api<User[]>('/api/users',token),api<Role[]>('/api/roles',token)]);
    setUsers(u);setRoles(r);
    setDraftRoles(Object.fromEntries(u.map(x=>[x.id,x.roles])));
    setDraftActive(Object.fromEntries(u.map(x=>[x.id,x.is_active])));
  }
  useEffect(()=>{let live=true;Promise.all([api<User[]>('/api/users',token),api<Role[]>('/api/roles',token)]).then(([u,r])=>{if(live){setUsers(u);setRoles(r);setDraftRoles(Object.fromEntries(u.map(x=>[x.id,x.roles])));setDraftActive(Object.fromEntries(u.map(x=>[x.id,x.is_active])))}}).catch(e=>{if(live)setError(e instanceof Error?e.message:'用户与角色加载失败')});return()=>{live=false}},[token]);
  async function createUser(event:React.FormEvent){event.preventDefault();setBusy(true);setError('');try{await api<User>('/api/users',token,{method:'POST',body:JSON.stringify({username,full_name:fullName,password,role_keys:newRoles})});setUsername('');setFullName('');setPassword('');setNewRoles([]);await load();setError('用户已创建并记录审计日志。')}catch(e){setError(e instanceof Error?e.message:'创建用户失败')}finally{setBusy(false)}}
  async function saveUser(item:User){setBusy(true);setError('');try{await api<User>('/api/users/'+item.id,token,{method:'PATCH',body:JSON.stringify({role_keys:draftRoles[item.id]??[],is_active:draftActive[item.id]??item.is_active})});await load();setError('用户权限和账号状态已更新，变更已写入审计日志。')}catch(e){setError(e instanceof Error?e.message:'更新用户失败')}finally{setBusy(false)}}
  return <article className="panel wide">
    <div className="panel-head"><div><h2>用户与角色管理</h2><p>岗位权限按角色授予；账号停用和角色调整均保留审计记录。</p></div><button className="secondary" disabled={busy} onClick={()=>void load()}>刷新</button></div>
    {error&&<p className="error" role="status">{error}</p>}
    {canManage&&<form className="form-grid" onSubmit={createUser}>
      <h3 className="wide">创建实验室用户</h3>
      <label>登录用户名<input required minLength={3} maxLength={80} pattern="[a-zA-Z0-9._-]+" value={username} onChange={e=>setUsername(e.target.value)}/></label>
      <label>姓名<input required maxLength={160} value={fullName} onChange={e=>setFullName(e.target.value)}/></label>
      <label>初始密码（至少12位）<input type="password" required minLength={12} maxLength={128} value={password} onChange={e=>setPassword(e.target.value)}/></label>
      <label>分配角色<select multiple value={newRoles} onChange={e=>setNewRoles(Array.from(e.target.selectedOptions).map(x=>x.value))}>{roles.map(r=><option key={r.key} value={r.key}>{r.name} · {r.key}</option>)}</select></label>
      <button className="primary" disabled={busy}>创建用户</button>
    </form>}
    <h3>现有用户与权限</h3>
    <div className="table-wrap"><table><thead><tr><th>用户</th><th>角色</th><th>账号状态</th><th>操作</th></tr></thead><tbody>{users.map(item=><tr key={item.id}>
      <td><b>{item.full_name}</b><small>{item.username} · #{item.id}</small></td>
      <td>{canManage?<select multiple value={draftRoles[item.id]??item.roles} onChange={e=>setDraftRoles({...draftRoles,[item.id]:Array.from(e.target.selectedOptions).map(x=>x.value)})}>{roles.map(r=><option key={r.key} value={r.key}>{r.name}</option>)}</select>:item.roles.join('、')||'未分配'}</td>
      <td>{canManage?<label className="inline"><input type="checkbox" checked={draftActive[item.id]??item.is_active} disabled={item.id===currentUserId} onChange={e=>setDraftActive({...draftActive,[item.id]:e.target.checked})}/>{(draftActive[item.id]??item.is_active)?'启用':'停用'}</label>:(item.is_active?'启用':'停用')}</td>
      <td>{canManage?<button className="secondary" disabled={busy||item.id===currentUserId&&((draftRoles[item.id]??item.roles).join('|')!==item.roles.join('|'))} onClick={()=>void saveUser(item)}>保存变更</button>:'只读'}</td>
    </tr>)}</tbody></table></div>
    {!canManage&&<p className="muted">当前账号仅有用户查看权限，不能创建用户或调整角色。</p>}
    <h3>系统角色权限矩阵</h3>
    <div className="table-wrap"><table><thead><tr><th>角色</th><th>角色代码</th><th>授权权限</th></tr></thead><tbody>{roles.map(role=><tr key={role.key}><td>{role.name}</td><td><code>{role.key}</code></td><td><small>{role.permissions.length?role.permissions.join(' · '):'未配置权限'}</small></td></tr>)}</tbody></table></div>
    <p className="muted small">安全限制：不能停用当前登录账号；最后一个有效管理员不能被停用或移除管理员角色。角色定义由系统维护，页面只允许给用户分配现有角色。</p>
  </article>;
}
