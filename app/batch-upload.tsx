'use client';
import {useState,useRef} from 'react';
import {actions,expressions,angles,viLabel} from './reference-tools';
export type Metadata={action:string;expression:string;angle:string};
type Row=Metadata&{file:File;id:number;problem:string;status:'pending'|'done'|'failed';detail:string};
export function parseName(name:string,code:string):Metadata{
 const stem=name.replace(/\.[^.]+$/,'').replace(/^\d+_/,'').toUpperCase();
 const m=stem.match(/^(.+)-([A-Z0-9_]+)-([A-Z0-9_]+)-([A-Z0-9_]+)-V\d+$/);
 if(!m)throw Error('Tên tệp không đúng mẫu.');
 if(m[1]!==code.toUpperCase())throw Error('Mã nhân vật '+m[1]+' không khớp '+code+'.');
 const [action,expression,angle]=m.slice(2).map(v=>v==='UNCLASSIFIED'?'':v);
 if(![actions,expressions,angles].every((list,i)=>{const v=[action,expression,angle][i];return !v||list.includes(v)}))throw Error('Có mã thuộc tính không thuộc danh mục.');
 return {action,expression,angle};
}
export function BatchUpload({code,existing,upload,onRefresh,busy}:{code:string;existing:string[];upload:(file:File,metadata:Metadata)=>Promise<void>;onRefresh:()=>Promise<void>;busy:boolean}){
 const [rows,setRows]=useState<Row[]>([]),[working,setWorking]=useState(false),[message,setMessage]=useState('');
 const lock=useRef(false);
 const input=useRef<HTMLInputElement>(null);
 function choose(files:FileList|null){
  if(!files)return;
  if(files.length>30){setMessage('Chỉ chọn tối đa 30 ảnh mỗi lượt.');return;}
  const seen=new Set(existing.map(x=>x.toUpperCase()));
  setRows(Array.from(files).map((file,id)=>{
   let metadata:Metadata={action:'',expression:'',angle:''},problem='';
   try{if(!file.size||!file.type.startsWith('image/'))throw Error('Không phải tệp ảnh hợp lệ.');metadata=parseName(file.name,code);if(seen.has(file.name.toUpperCase()))throw Error('Tên tệp đã có trong kho hoặc trong lượt chọn.');seen.add(file.name.toUpperCase());}catch(e){problem=e instanceof Error?e.message:String(e);}
   return {...metadata,file,id,problem,status:'pending' as const,detail:''};
  }));
  setMessage('');
 }
 function change(id:number,key:keyof Metadata,value:string){setRows(old=>old.map(r=>r.id===id?{...r,[key]:value}:r))}
 async function submit(){
  if(lock.current||busy)return;
  lock.current=true;setWorking(true);setMessage('');
  const pending=rows.filter(r=>!r.problem&&r.status!=='done');
  let ok=0,fail=0;
  try{
   for(const row of pending){
    try{await upload(row.file,{action:row.action,expression:row.expression,angle:row.angle});ok++;setRows(old=>old.map(r=>r.id===row.id?{...r,status:'done',detail:'Đã tải lên — chờ duyệt'}:r));}
    catch(e){fail++;setRows(old=>old.map(r=>r.id===row.id?{...r,status:'failed',detail:e instanceof Error?e.message:String((e as {message?:string})?.message||e)}:r));}
   }
   try{await onRefresh();setMessage('Thành công: '+ok+'; lỗi: '+fail+'. Ảnh đã thành công sẽ không được tải lại khi thử lại.');}
   catch{setMessage('Thành công: '+ok+'; lỗi: '+fail+'. Chưa làm mới được kho, hãy tải lại trang.');}
  }finally{lock.current=false;setWorking(false)}
 }
 const pending=rows.filter(r=>!r.problem&&r.status!=='done').length;
 return <div className="stack" style={{marginBottom:20}}><h3>Tải ảnh hàng loạt theo tên tệp</h3><p className="muted">Chọn tối đa 30 ảnh đã giải nén. Mẫu: {code}-STAND-NEUTRAL-FRONT-V01.png (có thể có số thứ tự 01_ ở đầu). Kiểm tra từng ảnh trước khi tải lên.</p><input ref={input} type="file" multiple accept="image/*" disabled={working||busy} onChange={e=>choose(e.target.files)}/>{rows.length>0&&<><p>{pending} ảnh sẵn sàng tải lên · {rows.filter(r=>r.problem).length} ảnh bị chặn</p><div style={{overflowX:'auto'}}><table style={{width:'100%',borderCollapse:'collapse'}}><thead><tr>{['Tên tệp','Hành động','Biểu cảm','Góc nhìn','Trạng thái'].map(t=><th key={t} style={{textAlign:'left',padding:6}}>{t}</th>)}</tr></thead><tbody>{rows.map(r=><tr key={r.id}><td style={{overflowWrap:'anywhere',minWidth:160,padding:6}}>{r.file.name}</td>{([['action',actions],['expression',expressions],['angle',angles]] as const).map(([key,list])=><td key={key} style={{padding:4,minWidth:130}}><select aria-label={key==='action'?'Hành động':key==='expression'?'Biểu cảm':'Góc nhìn'} value={r[key]} disabled={working||busy||!!r.problem||r.status==='done'} onChange={e=>change(r.id,key,e.target.value)}><option value="">Chưa phân loại</option>{list.map(v=><option key={v} value={v}>{viLabel(v)}</option>)}</select></td>)}<td style={{padding:6,minWidth:120,color:r.problem||r.status==='failed'?'#b42318':undefined}}>{r.problem||r.detail||'Sẵn sàng'}{r.status!=='done'&&<button type="button" className="secondary" disabled={working||busy} onClick={()=>setRows(old=>old.filter(x=>x.id!==r.id))}>Bỏ khỏi lượt tải</button>}</td></tr>)}</tbody></table></div><button type="button" disabled={working||busy||!pending} onClick={submit}>{working?'Đang tải ảnh…':'Tải '+pending+' ảnh hợp lệ / thử lại ảnh lỗi'}</button><button type="button" className="secondary" disabled={working||busy} onClick={()=>{setRows([]);setMessage('');if(input.current)input.current.value=''}}>Xóa danh sách chọn</button></>}{message&&<p role="status">{message}</p>}</div>
}
