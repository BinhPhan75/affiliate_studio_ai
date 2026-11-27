import {makeZip,ZipEntry} from './zip-store';
import {viLabel} from './reference-tools';
type Role={character_id:string;action:string;expression:string;angle:string};
type Scene={scene_id:string;duration:number;description:string;dialogue:string;image_prompt:string;video_prompt:string;characters:Role[]};
type Character={id:string;code:string;name:string;profile:string;voice:string};
type Asset={id:string;character_id:string|null;kind:string;approved:boolean;action:string;expression:string;angle:string;path:string};
type Script={title:string;scenes:Scene[]};
const safe=(s:string)=>s.replace(/[^a-zA-Z0-9_-]/g,'_').slice(0,80)||'item';
export function scoreReference(a:Asset,r:Role){return Number(a.action===r.action.toUpperCase())*4+Number(a.expression===r.expression.toUpperCase())*2+Number(a.angle===r.angle.toUpperCase())}
export function imagePrompt(s:Scene,chars:Character[]){
 return s.image_prompt+'\nVertical 9:16. Preserve the exact identity of each attached character reference; do not merge or redesign characters. Maintain consistent environment, lighting and relative character scale across scenes.\n'+s.characters.map(r=>{const c=chars.find(x=>x.code===r.character_id);return r.character_id+' — '+(c?.name||'')+': '+(c?.profile||'')+'; action '+r.action+'; expression '+r.expression+'; view '+r.angle}).join('\n');
}
export async function exportProduction({script,chars,assets,download,onProgress}:{script:Script;chars:Character[];assets:Asset[];download:(path:string)=>Promise<Blob>;onProgress:(message:string)=>void}){
 const entries:ZipEntry[]=[],enc=new TextEncoder(),warnings:string[]=[],manifest:object[]=[],cache=new Map<string,Uint8Array>();
 let bytes=0;
 function add(name:string,data:Uint8Array){bytes+=data.length;if(bytes>150*1024*1024)throw Error('Bộ tài nguyên vượt 150 MB. Hãy giảm kích thước ảnh tham chiếu.');entries.push({name,data})}
 function txt(name:string,value:string){add(name,enc.encode(value))}
 txt('script.json',JSON.stringify(script,null,2));
 for(const [i,s] of script.scenes.entries()){
  onProgress('Đang chuẩn bị cảnh '+(i+1)+'/'+script.scenes.length+': '+s.scene_id);
  const folder=String(i+1).padStart(2,'0')+'_'+safe(s.scene_id);
  txt(folder+'/image_prompt.txt',imagePrompt(s,chars));
  txt(folder+'/video_prompt.txt',s.video_prompt+'\nTarget duration: '+s.duration+' seconds. Vertical 9:16. Use the approved scene image as the starting frame; keep character identity consistent.');
  txt(folder+'/dialogue.txt',s.dialogue);
  const lines=[s.scene_id+' — '+s.duration+' giây',s.description,'', 'Tên ảnh đầu ra: '+s.scene_id+'_V01.png','Tên video đầu ra: '+s.scene_id+'_V01.mp4','Tên âm thanh đầu ra: '+s.scene_id+'_V01.mp3',''];
  for(const [j,r] of s.characters.entries()){
   const c=chars.find(x=>x.code===r.character_id);
   const ranked=c?assets.filter(a=>a.character_id===c.id&&a.kind==='image'&&a.approved).map(a=>({a,score:scoreReference(a,r)})).sort((x,y)=>y.score-x.score||x.a.id.localeCompare(y.a.id)):[];
   const best=ranked[0];
   const prefix=s.scene_id+' / '+r.character_id;
   lines.push(r.character_id+' — '+(c?.name||'')+' | '+[r.action,r.expression,r.angle].map(viLabel).join(' · '),'Giọng nói: '+(c?.voice||'Chưa thiết lập'));
   if(!best){warnings.push(prefix+': Không có ảnh đã duyệt.');lines.push('Không có ảnh đã duyệt.','');manifest.push({scene:s.scene_id,role:r,status:'missing'});continue}
   const {a,score}=best;
   const ext=(a.path.match(/\.([a-zA-Z0-9]+)$/)?.[1]||'').toLowerCase();
   const name=folder+'/'+String(j+1).padStart(2,'0')+'_'+safe(r.character_id)+'_reference.'+(['png','jpg','jpeg','webp','gif','avif','bmp'].includes(ext)?ext:'bin');
   let data=cache.get(a.path);
   try{if(!data){const blob=await download(a.path);data=new Uint8Array(await blob.arrayBuffer());if(!data.length)throw Error('Tệp rỗng');cache.set(a.path,data)}}
   catch(e){warnings.push(prefix+': Không tải được ảnh tham chiếu — '+String((e as {message?:string})?.message||e));lines.push('Không tải được ảnh tham chiếu.','');manifest.push({scene:s.scene_id,role:r,status:'download_failed'});continue}
   add(name,data);
   const status=score===7?'exact':'nearest';
   if(score!==7)warnings.push(prefix+': Dùng ảnh gần nhất ('+score+'/7).');
   lines.push('Ảnh: '+name.split('/').pop()+' — '+(score===7?'Khớp đầy đủ':'Ảnh tham chiếu gần nhất')+'; thuộc tính thực tế: '+[a.action,a.expression,a.angle].map(viLabel).join(' · '),'');
   manifest.push({scene:s.scene_id,role:r,status,score,reference:name,asset_id:a.id,actual:{action:a.action,expression:a.expression,angle:a.angle}});
  }
  txt(folder+'/huong_dan.txt',lines.join('\n'));
 }
 txt('manifest.json',JSON.stringify({title:script.title,references:manifest,warnings},null,2));
 txt('HUONG_DAN.txt',['BỘ TÀI NGUYÊN SẢN XUẤT — '+script.title,'Giải nén ZIP. Với mỗi cảnh, đính kèm ảnh reference và dùng image_prompt.txt để tạo ảnh dọc 9:16. Dùng ảnh cảnh và video_prompt.txt để tạo video. Lồng tiếng theo dialogue.txt.','Đặt tên đầu ra theo huong_dan.txt rồi tải hàng loạt vào dự án.','Chỉ xuất ảnh nhân vật đã duyệt; ảnh gần nhất không đảm bảo khớp đủ tư thế.','Không chứa video hoàn chỉnh hoặc ảnh phân cảnh mới.','', 'CẢNH BÁO ('+warnings.length+')',...warnings].join('\n'));
 onProgress('Đang đóng gói ZIP…');
 return {blob:makeZip(entries),warnings,count:manifest.filter(m=>'reference' in m).length};
}
