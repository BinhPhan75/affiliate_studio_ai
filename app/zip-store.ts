// ZIP32, store mode (no compression). Media is already compressed.
export type ZipEntry={name:string;data:Uint8Array};
const crcTable=Uint32Array.from({length:256},(_,i)=>{let c=i;for(let j=0;j<8;j++)c=(c&1)?0xedb88320^(c>>>1):c>>>1;return c>>>0});
function crc32(data:Uint8Array){let c=0xffffffff;for(const b of data)c=crcTable[(c^b)&255]^(c>>>8);return (c^0xffffffff)>>>0}
export function makeZip(entries:ZipEntry[]):Blob{
 const parts:BlobPart[]=[],central:BlobPart[]=[];let offset=0,centralSize=0;
 const names=new Set<string>(),enc=new TextEncoder();
 if(entries.length>65535)throw Error('Quá nhiều tệp ZIP.');
 for(const entry of entries){
  if(names.has(entry.name)||entry.name.startsWith('/')||entry.name.split('/').some(p=>!p||p==='.'||p==='..'))throw Error('Tên tệp ZIP không hợp lệ hoặc trùng: '+entry.name);
  names.add(entry.name);
  const name=enc.encode(entry.name),data=entry.data,crc=crc32(data);
  if(name.length>65535||offset+data.length+name.length+30>0xffffffff)throw Error('Vượt giới hạn ZIP32.');
  const local=new Uint8Array(30+name.length),l=new DataView(local.buffer);
  l.setUint32(0,0x04034b50,true);l.setUint16(4,20,true);l.setUint16(6,0x800,true);l.setUint16(12,33,true);l.setUint32(14,crc,true);l.setUint32(18,data.length,true);l.setUint32(22,data.length,true);l.setUint16(26,name.length,true);local.set(name,30);
  const head=new Uint8Array(46+name.length),h=new DataView(head.buffer);
  h.setUint32(0,0x02014b50,true);h.setUint16(4,20,true);h.setUint16(6,20,true);h.setUint16(8,0x800,true);h.setUint16(14,33,true);h.setUint32(16,crc,true);h.setUint32(20,data.length,true);h.setUint32(24,data.length,true);h.setUint16(28,name.length,true);h.setUint32(42,offset,true);head.set(name,46);
  parts.push(local.buffer,new Uint8Array(data).buffer);central.push(head.buffer);offset+=local.length+data.length;centralSize+=head.length;
 }
 if(offset+centralSize+22>0xffffffff)throw Error('Vượt giới hạn ZIP32.');
 const end=new Uint8Array(22),e=new DataView(end.buffer);e.setUint32(0,0x06054b50,true);e.setUint16(8,entries.length,true);e.setUint16(10,entries.length,true);e.setUint32(12,centralSize,true);e.setUint32(16,offset,true);
 return new Blob([...parts,...central,end.buffer],{type:'application/zip'});
}
