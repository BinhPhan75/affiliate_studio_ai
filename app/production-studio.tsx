'use client';
import {useState,useRef} from 'react';
type Scene={scene_id:string;duration:number;characters:{character_id:string;action:string;expression:string;angle:string}[]};
type Character={id:string;code:string};
type Asset={character_id:string|null;project_id:string|null;scene_id:string;kind:string;approved:boolean;action:string;expression:string;angle:string;path:string};
type Kind='image'|'video'|'audio';
type Row={id:number;file:File;scene:string;kind:Kind;error:string;done:boolean;detail:string};
export function parseSceneFile(name:string,ids:string[]){
 const m=name.match(/^(.+)[_-]V\d+\.(png|jpe?g|webp|mp4|webm|mov|mp3|wav|m4a)$/i);
 if(!m)throw Error('Tên tệp không đúng mẫu mã cảnh_V01.đuôi tệp.');
 const matches=ids.filter(id=>id.toUpperCase()===m[1].toUpperCase());
 if(matches.length!==1)throw Error('Không tìm được mã phân cảnh duy nhất: '+m[1]);
 const ext=m[2].toLowerCase();
 const kind:Kind=['png','jpg','jpeg','webp'].includes(ext)?'image':['mp4','webm','mov'].includes(ext)?'video':'audio';
 return {scene:matches[0],kind};
}
export function ProductionStudio({projectId,scenes,chars,assets,busy,onUpload,onRefresh,onWorking,mode='all'}:{projectId:string;scenes:Scene[];chars:Character[];assets:Asset[];busy:boolean;onUpload:(file:File,scene:string,kind:Kind)=>Promise<void>;onRefresh:()=>Promise<void>;onWorking:(v:boolean)=>void;mode?:'all'|'overview'|Kind}){
 const [rows,setRows]=useState<Row[]>([]),[working,setWorking]=useState(false),[notice,setNotice]=useState('');
 const lock=useRef(false);
 const own=assets.filter(a=>a.project_id===projectId);
 const approved=(s:string,k:Kind)=>own.some(a=>a.scene_id===s&&a.kind===k&&a.approved);
 const count=(k:Kind)=>scenes.filter(s=>approved(s.scene_id,k)).length;
 const kindLabel={image:'Ảnh',video:'Video',audio:'Âm thanh'};
 function choose(files:FileList|null){
  if(!files)return;
  if(files.length>30){setNotice('Tối đa 30 tệp mỗi lượt.');return;}
  const seen=new Set(own.map(a=>(a.path.split('/').pop()||'').toUpperCase()));
  setRows(Array.from(files).map((file,id)=>{
   let scene='',kind:Kind='image',error='';
   try{const parsed=parseSceneFile(file.name,scenes.map(s=>s.scene_id));scene=parsed.scene;kind=parsed.kind;if(mode!=='all'&&mode!==kind)throw Error('Tệp không thuộc loại tài nguyên của bước này.');
    if(!file.size||!file.type.startsWith(kind+'/'))throw Error('Loại tệp không phù hợp hoặc tệp rỗng.');
    if(seen.has(file.name.toUpperCase()))throw Error('Tên tệp đã tồn tại trong dự án hoặc lượt chọn.');
    seen.add(file.name.toUpperCase());
   }catch(e){error=e instanceof Error?e.message:String(e)}
   return {id,file,scene,kind,error,done:false,detail:''};
  }));setNotice('');
 }
 async function submit(){
  if(lock.current||busy)return;lock.current=true;setWorking(true);onWorking(true);setNotice('');
  let ok=0,failed=0;
  try{
   for(const row of rows.filter(r=>!r.done&&!r.error)){
    try{await onUpload(row.file,row.scene,row.kind);ok++;setRows(old=>old.map(r=>r.id===row.id?{...r,done:true,detail:'Đã tải — chờ duyệt'}:r));}
    catch(e){failed++;setRows(old=>old.map(r=>r.id===row.id?{...r,detail:e instanceof Error?e.message:String((e as {message?:string})?.message||e)}:r));}
   }
   try{await onRefresh();setNotice('Thành công: '+ok+'; lỗi: '+failed+'. Có thể thử lại các tệp lỗi.');}catch{setNotice('Thành công: '+ok+'; lỗi: '+failed+'. Chưa làm mới được kho, hãy tải lại trang.');}
  }finally{lock.current=false;setWorking(false);onWorking(false)}
 }
 const pending=rows.filter(r=>!r.done&&!r.error).length;
 return <div className="panel stack"><h3>{mode==='overview'?'Kiểm tra tài nguyên sản xuất':mode==='all'?'Xưởng sản xuất phân cảnh':'Tiến độ '+kindLabel[mode].toLowerCase()}</h3><p>{scenes.length} phân cảnh · {scenes.reduce((n,s)=>n+s.duration,0)} giây theo kịch bản</p><div className="grid">{(['image','video','audio'] as const).map(k=><div key={k}><b>{kindLabel[k]} đã duyệt: {count(k)}/{scenes.length}</b><progress value={count(k)} max={scenes.length}/></div>)}</div><div style={{overflowX:'auto'}}><table style={{width:'100%',textAlign:'left'}}><thead><tr>{['Cảnh','Ảnh tham chiếu','Ảnh cảnh','Video','Âm thanh'].map(t=><th key={t}>{t}</th>)}</tr></thead><tbody>{scenes.map(s=>{const missing=s.characters.filter(r=>{const c=chars.find(c=>c.code===r.character_id);return !c||!assets.some(a=>a.character_id===c.id&&a.kind==='image'&&a.approved&&a.action===r.action.toUpperCase()&&a.expression===r.expression.toUpperCase()&&a.angle===r.angle.toUpperCase())});return <tr key={s.scene_id}><td>{s.scene_id}</td><td>{missing.length?('Thiếu khớp đầy đủ: '+missing.map(r=>r.character_id).join(', ')):'Khớp đầy đủ'}</td>{(['image','video','audio'] as const).map(k=><td key={k}>{approved(s.scene_id,k)?'Đã duyệt':own.some(a=>a.scene_id===s.scene_id&&a.kind===k)?'Chờ duyệt':'Chưa có'}</td>)}</tr>})}</tbody></table></div>{mode!=='overview'&&<><hr/><h3>Tải hàng loạt theo mã phân cảnh</h3><p className="muted">Ví dụ S01_V01.png, S02_V01.mp4, S03_V01.mp3. Tối đa 30 tệp; tự phân loại theo mã cảnh và định dạng. Tệp cùng tên bị chặn.</p><input type="file" multiple accept={mode==="all"?"image/*,video/*,audio/*":mode+"/*"} disabled={busy||working} onChange={e=>{choose(e.target.files);e.target.value=''}}/>{rows.length>0&&<><div style={{overflowX:'auto'}}><table style={{width:'100%',textAlign:'left'}}><thead><tr><th>Tệp</th><th>Phân cảnh</th><th>Loại</th><th>Kết quả</th></tr></thead><tbody>{rows.map(r=><tr key={r.id}><td>{r.file.name}</td><td>{r.scene||'—'}</td><td>{r.error?'—':kindLabel[r.kind]}</td><td>{r.error||r.detail||'Sẵn sàng'}</td></tr>)}</tbody></table></div><button disabled={busy||working||!pending} onClick={()=>void submit()}>{working?'Đang tải…':'Tải '+pending+' tệp hợp lệ / thử lại tệp lỗi'}</button><button className="secondary" disabled={busy||working} onClick={()=>{setRows([]);setNotice('')}}>Xóa danh sách chọn</button></>}{notice&&<p role="status">{notice}</p>}</>}</div>
}
