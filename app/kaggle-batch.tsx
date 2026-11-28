'use client';
import {useState,useEffect,useRef} from 'react';
import type {SupabaseClient} from '@supabase/supabase-js';
import {makeZip,ZipEntry} from './zip-store';
type Scene={scene_id:string;duration:number;video_prompt:string};
type Asset={id:string;project_id:string|null;scene_id:string;kind:string;approved:boolean;path:string};
export function KaggleBatch({projectId,scenes,assets,busy,onWorking,download,db}:{projectId:string;scenes:Scene[];assets:Asset[];busy:boolean;onWorking:(v:boolean)=>void;download:(p:string)=>Promise<Blob>;db:SupabaseClient}){
 const [selected,setSelected]=useState<Record<string,string>>({}),[excluded,setExcluded]=useState<Record<string,boolean>>({}),[notice,setNotice]=useState('');
 const [batches,setBatches]=useState<{id:string;status:string;detail:string;created_at:string}[]>([]),[queueError,setQueueError]=useState('');
 const lock=useRef(false);
 async function refresh(){const {data,error}=await db.from('kaggle_batches').select('id,status,detail,created_at').eq('project_id',projectId).order('created_at',{ascending:false}).limit(10);if(error){setQueueError(error.message);return}setQueueError('');setBatches(data||[])}
 useEffect(()=>{void refresh();const t=setInterval(()=>void refresh(),10000);return()=>clearInterval(t)},[projectId,db]);
 const active=batches.some(b=>['queued','running','needs_review'].includes(b.status));
 const own=assets.filter(a=>a.project_id===projectId);
 const images=(s:Scene)=>own.filter(a=>a.scene_id===s.scene_id&&a.kind==='image'&&a.approved);
 const chosen=(s:Scene)=>images(s).find(a=>a.id===selected[s.scene_id])||images(s)[0];
 const eligible=(s:Scene)=>!!chosen(s)&&/^[A-Za-z0-9_-]{1,60}$/.test(s.scene_id)&&!!s.video_prompt.trim();
 const included=(s:Scene)=>eligible(s)&&!(excluded[s.scene_id]??own.some(a=>a.scene_id===s.scene_id&&a.kind==='video'));
 async function enqueue(){if(busy||lock.current||active||queueError)return;const list=scenes.filter(included);if(!list.length)return;if(!window.confirm('Gửi '+list.length+' cảnh sang Kaggle qua cầu nối? Sẽ sử dụng hạn mức GPU khi cầu nối nhận việc.'))return;lock.current=true;onWorking(true);try{
 const jobs=list.map(s=>{const a=chosen(s)!;return {scene_id:s.scene_id,asset_id:a.id,prompt:s.video_prompt+' Preserve character identity. Stable lighting. No captions.',duration:s.duration}});
 const {error}=await db.from('kaggle_batches').insert({project_id:projectId,payload:{schema:1,project_id:projectId,preset:'LTX_STD_8S_VERTICAL',jobs}});
 if(error)throw error;setNotice('Đã đưa lô vào hàng đợi. Mở cầu nối Windows để nhận việc.');await refresh();
 }catch(e){setNotice(String((e as {message?:string})?.message||e))}finally{lock.current=false;onWorking(false)}}
 async function pack(){if(busy)return;onWorking(true);setNotice('');try{
 const entries:ZipEntry[]=[],enc=new TextEncoder(),jobs=[];let bytes=0;
 for(const s of scenes.filter(included)){
 const a=chosen(s)!;const data=new Uint8Array(await (await download(a.path)).arrayBuffer());bytes+=data.length;if(!data.length||bytes>150*1024*1024)throw Error('Ảnh rỗng hoặc vượt 150 MB.');
 const name=s.scene_id+'_input'+(a.path.match(/\.(png|jpe?g|webp)$/i)?.[0]||'.png');
 entries.push({name,data});jobs.push({scene_id:s.scene_id,image:name,prompt:s.video_prompt+' Preserve character identity. Stable lighting. No captions.',duration:s.duration,asset_id:a.id});
 setNotice('Đã chuẩn bị '+jobs.length+' cảnh');
 }
 if(!jobs.length)throw Error('Chưa chọn cảnh hợp lệ.');
 entries.push({name:'jobs.json',data:enc.encode(JSON.stringify({schema:1,project_id:projectId,preset:'LTX_STD_8S_VERTICAL',jobs},null,2))});
 const u=URL.createObjectURL(makeZip(entries)),a=document.createElement('a');a.href=u;a.download='Kaggle_batch.zip';document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),30000);setNotice('Đã chuẩn bị '+jobs.length+' cảnh. Chạy cầu nối Kaggle trên máy Windows để gửi lô.');
 }catch(e){setNotice(String(e))}finally{onWorking(false)}}
 return <div className="panel stack"><h3>Kaggle AI — LTX 8 giây</h3><p>704 × 1280 · 24 FPS · 193 frames · 8 steps. Gửi tác vụ qua Supabase, cầu nối Windows gọi Kaggle API bằng tài khoản đã xác thực.</p><a href="https://github.com/BinhPhan75/affiliate_studio_ai/tree/main/kaggle-worker" target="_blank" rel="noreferrer">Mã nguồn và hướng dẫn cầu nối Windows</a>{scenes.map(s=><div key={s.scene_id}><label><input type="checkbox" disabled={busy||!eligible(s)} checked={included(s)} onChange={e=>setExcluded(o=>({...o,[s.scene_id]:!e.target.checked}))}/> {s.scene_id} · {s.duration}s · {own.some(a=>a.scene_id===s.scene_id&&a.kind==='video')?'Đã có video':'Chưa có video'}</label>{images(s).length?<select disabled={busy} value={chosen(s)?.id} onChange={e=>setSelected(o=>({...o,[s.scene_id]:e.target.value}))}>{images(s).map(a=><option key={a.id} value={a.id}>{a.path.split('/').pop()}</option>)}</select>:<p>Thiếu ảnh cảnh đã duyệt</p>}</div>)}<button disabled={busy||active||!!queueError||!scenes.some(included)} onClick={()=>void enqueue()}>Đưa cảnh đã chọn vào hàng đợi Kaggle</button>{queueError&&<p className="error">Chưa đọc được hàng đợi: {queueError}. Kiểm tra migration V0.4.2.</p>}<button className="secondary" disabled={busy} onClick={()=>void refresh()}>Làm mới trạng thái</button>{batches.map(b=><div key={b.id}><b>{({queued:'Chờ cầu nối',running:'Đang xử lý',completed:'Hoàn thành',failed:'Lỗi',needs_review:'Cần kiểm tra Kaggle',cancelled:'Đã hủy'} as Record<string,string>)[b.status]||b.status}</b> · {new Date(b.created_at).toLocaleString('vi-VN')}<p style={{overflowWrap:'anywhere'}}>{b.detail}</p>{b.status==='needs_review'&&<button className="secondary" disabled={busy} onClick={async()=>{if(!window.confirm('Chỉ xác nhận sau khi đã kiểm tra Kaggle và file kết quả, bảo đảm lô không còn chạy. Đánh dấu kết thúc để có thể tạo lô mới?'))return;const {error}=await db.from('kaggle_batches').update({status:'failed',updated_at:new Date().toISOString()}).eq('id',b.id).eq('status','needs_review');if(error)setNotice(error.message);await refresh()}}>Đã kiểm tra — đóng lô lỗi</button>}{b.status==='queued'&&<button className="secondary" disabled={busy} onClick={async()=>{const {error}=await db.from('kaggle_batches').update({status:'cancelled',updated_at:new Date().toISOString()}).eq('id',b.id).eq('status','queued');if(error)setNotice(error.message);await refresh()}}>Hủy lô đang chờ</button>}</div>)}<button className="secondary" disabled={busy||!scenes.some(included)} onClick={()=>void pack()}>Xuất lô ảnh và prompt cho Kaggle</button>{notice&&<p role="status">{notice}</p>}</div>
}
