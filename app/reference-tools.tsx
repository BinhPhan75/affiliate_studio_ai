'use client';
import {useState} from 'react';
export type Character={id:string;code:string;name:string;species:string;profile:string;voice:string};
export type Asset={id:string;character_id:string|null;project_id:string|null;scene_id:string;kind:string;action:string;expression:string;angle:string;path:string;approved:boolean};
export const angles=['FRONT','BACK','LEFT','RIGHT','FRONT_45_L','FRONT_45_R','BACK_45_L','BACK_45_R','TOP','LOW'];
export const expressions=['NEUTRAL','HAPPY','LAUGH','SAD','ANGRY','SCARED','SURPRISED','CONFUSED','SLEEPY','CONFIDENT','GRIN','BORED','TIRED','CRY','SHY','SUSPICIOUS'];
export const actions=['STAND','SIT','WALK','RUN','JUMP','EAT','SLEEP','TALK','HOLD','POINT','DANCE','CHASE','DIG','GROWL','TURN','CHASE_READY','ROAR','STEP_BACK','RUN_AWAY','CLIMB','LIE','SWIM','FIGHT','FALL'];
const labels:Record<string,string>={FRONT:'Chính diện',BACK:'Phía sau',LEFT:'Nghiêng trái',RIGHT:'Nghiêng phải',FRONT_45_L:'Chếch trước trái 45°',FRONT_45_R:'Chếch trước phải 45°',BACK_45_L:'Chếch sau trái 45°',BACK_45_R:'Chếch sau phải 45°',TOP:'Từ trên xuống',LOW:'Góc máy thấp',NEUTRAL:'Bình thường',HAPPY:'Vui vẻ',LAUGH:'Cười lớn',SAD:'Buồn',ANGRY:'Tức giận',SCARED:'Sợ hãi',SURPRISED:'Ngạc nhiên',CONFUSED:'Bối rối',SLEEPY:'Buồn ngủ',CONFIDENT:'Tự tin, lì lợm',GRIN:'Cười đắc ý',BORED:'Chán nản',TIRED:'Mệt mỏi',CRY:'Khóc',SHY:'Xấu hổ',SUSPICIOUS:'Nghi ngờ',STAND:'Đứng',SIT:'Ngồi',WALK:'Đi bộ',RUN:'Chạy',JUMP:'Nhảy',EAT:'Ăn',SLEEP:'Ngủ',TALK:'Nói chuyện',HOLD:'Cầm đồ vật',POINT:'Chỉ tay',DANCE:'Nhảy múa',CHASE:'Đuổi bắt',DIG:'Đào đất',GROWL:'Gầm gừ',TURN:'Xoay người',CHASE_READY:'Thủ thế',ROAR:'Gầm lớn',STEP_BACK:'Lùi lại',RUN_AWAY:'Chạy trốn',CLIMB:'Leo trèo',LIE:'Nằm',SWIM:'Bơi',FIGHT:'Chiến đấu',FALL:'Ngã',IMAGE:'Ảnh',VIDEO:'Video',AUDIO:'Âm thanh'};
export function viLabel(code:string){return Object.prototype.hasOwnProperty.call(labels,code.toUpperCase())?labels[code.toUpperCase()]:code;}
export function nextCode(species:string,chars:Character[]){
 const prefixes:Record<string,string>={'khỉ':'MON','sư tử':'LIO','voi':'ELE','mèo':'CAT','chó':'DOG','cá sấu':'CRO','thỏ':'RAB','gấu':'BEA','vịt':'DUC','lửng mật':'HBD','honey badger':'HBD','lửng mật (honey badger)':'HBD','linh cẩu':'HYE','báo hoa mai':'LEO'};
 const p=prefixes[species.trim().toLowerCase()]||'ANI';
 let n=1;while(chars.some(c=>c.code===p+String(n).padStart(3,'0')))n++;
 return p+String(n).padStart(3,'0');
}
export function ReferenceTools({character,assets}:{character:Character;assets:Asset[]}){
 const [group,setGroup]=useState('angle'),[choice,setChoice]=useState(''),[notice,setNotice]=useState('');
 const options=group==='angle'?angles:group==='expression'?expressions:actions;
 const approved=assets.filter(a=>a.character_id===character.id&&a.approved&&a.kind==='image');
 const selected=choice||options[0];
 const prompt='Create a single full-body original 3D cartoon character reference image. Preserve the exact identity, colors, anatomy and proportions of the attached approved master reference. Character: '+character.code+' '+character.name+'. Identity: '+character.profile+'. '+group+': '+selected+'. Neutral studio background, no text, no other characters. Do not redesign the character.';
 return <div className="panel stack"><h3>Bộ ảnh chuẩn và câu lệnh AI</h3><p className="muted">Chỉ tính ảnh đã duyệt. Đính kèm ảnh gốc khi sử dụng câu lệnh ở công cụ AI bên ngoài.</p><div className="grid">{([['angle',angles,'Góc nhìn'],['expression',expressions,'Biểu cảm'],['action',actions,'Hành động']] as const).map(([key,values,label])=>{const list=values;const count=list.filter(v=>approved.some(a=>a[key as 'angle'|'expression'|'action']===v)).length;return <div key={String(key)}><b>{label}: {count}/{list.length}</b><progress value={count} max={list.length}/></div>})}</div><label>Nhóm<select value={group} onChange={e=>{setGroup(e.target.value);setChoice('');setNotice('')}}><option value="angle">Góc nhìn</option><option value="expression">Biểu cảm</option><option value="action">Hành động</option></select></label><label>Thuộc tính<select value={selected} onChange={e=>{setChoice(e.target.value);setNotice('')}}>{options.map(v=><option key={v} value={v}>{viLabel(v)}</option>)}</select></label><textarea readOnly rows={5} value={prompt}/><button type="button" onClick={async()=>{try{await navigator.clipboard.writeText(prompt);setNotice('Đã sao chép câu lệnh')}catch{setNotice('Không sao chép được, hãy chọn văn bản thủ công')}}}>Sao chép câu lệnh tạo ảnh</button>{notice&&<p role="status">{notice}</p>}</div>
}
