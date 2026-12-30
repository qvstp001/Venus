'use strict'

// Decode only metadata. The original encoded info bytes determine the BT v1 identifier.
async function parseTorrent(bytes){
 const invalid=()=>{throw Error('种子损坏或不支持，请导入公开的 BT v1 种子。')}
 if(!bytes.length||bytes.length>8*1024*1024)invalid()
 let pos=0,nodes=0,infoStart,infoEnd
 const utf8=new TextDecoder()
 const digit=()=>bytes[pos]>=48&&bytes[pos]<=57
 function integer(){
   const start=pos
   let value=0
   while(digit()){
     value=value*10+bytes[pos++]-48
     if(!Number.isSafeInteger(value))invalid()
   }
   if(start===pos||(pos>start+1&&bytes[start]===48))invalid()
   return value
 }
 function str(){
   const len=integer()
   if(bytes[pos++]!==58||pos+len>bytes.length)invalid()
   const value=bytes.subarray(pos,pos+len)
   pos+=len
   return value
 }
 function read(depth=0){
   if(++nodes>200000||depth>48||pos>=bytes.length)invalid()
   if(digit())return str()
   const type=bytes[pos++]
   let value
   if(type===105){
     const neg=bytes[pos]===45
     if(neg)pos++
     value=integer()*(neg?-1:1)
   }else if(type===108){
     value=[]
     while(bytes[pos]!==101)value.push(read(depth+1))
   }else if(type===100){
     value=Object.create(null)
     while(bytes[pos]!==101){
       const key=utf8.decode(str())
       if(Object.hasOwn(value,key))invalid()
       const start=pos
       value[key]=read(depth+1)
       if(!depth&&key==='info'){infoStart=start;infoEnd=pos}
     }
   }else invalid()
   if(bytes[pos++]!==101)invalid()
   return value
 }
 const info=read().info
 if(pos!==bytes.length||!info||info.private||!(info.pieces instanceof Uint8Array)||
    !info.pieces.length||info.pieces.length%20)invalid()
 const part=value=>{
   if(!(value instanceof Uint8Array)||!value.length||value.length>2048)invalid()
   const text=utf8.decode(value)
   if(/[/\\\0]/.test(text)||text==='.'||text==='..')invalid()
   return text
 }
 const name=part(info['name.utf-8']??info.name)
 const rows=info.files??[{path:[info['name.utf-8']??info.name],length:info.length}]
 if(!Array.isArray(rows)||!rows.length||rows.length>10000)invalid()
 let sum=0,characters=0
 const files=rows.map((item,index)=>{
   const parts=item['path.utf-8']??item.path
   if(!Array.isArray(parts)||!parts.length||!Number.isSafeInteger(item.length)||item.length<0)invalid()
   const path=parts.map(part).join('/')
   sum+=item.length;characters+=path.length
   if(!Number.isSafeInteger(sum)||characters>2000000)invalid()
   return {index,path,size:item.length}
 })
 if(!crypto.subtle)throw Error('请在本机或 HTTPS 页面导入种子。')
 const digest=new Uint8Array(await crypto.subtle.digest('SHA-1',bytes.subarray(infoStart,infoEnd)))
 const hash=Array.from(digest,b=>b.toString(16).padStart(2,'0')).join('')
 return {files,name,link:'magnet:?xt=urn:btih:'+hash}
}

const selection=(()=>{
 let seed=null,page=0,revision=0
 const chosen=new Set()
 function reset(){
   revision++;seed=null;chosen.clear()
   $('seedBox').hidden=true;$('seedRows').replaceChildren()
   $('dlLinks').hidden=$('dlPaste').hidden=$('dlTorrent').hidden=$('dlHint').hidden=false
   $('seedSearch').value='';$('seedTitle').textContent=''
 }
 function summary(){
   const size=seed.files.reduce((n,f)=>n+(chosen.has(f.index)?f.size:0),0)
   return '已选 '+chosen.size+' / '+seed.files.length+' 个文件 · '+sizeText(size)
 }
 function filtered(){
   const q=$('seedSearch').value.trim().toLowerCase()
   return seed.files.filter(item=>item.path.toLowerCase().includes(q))
 }
 function render(){
   const rows=filtered(),body=$('seedRows')
   body.replaceChildren()
   for(const file of rows.slice(page*50,page*50+50)){
     const line=document.createElement('label'),box=document.createElement('input')
     const path=document.createElement('span'),size=document.createElement('small')
     path.textContent=file.path;size.textContent=sizeText(file.size)
     box.type='checkbox';box.checked=chosen.has(file.index)
     box.onchange=()=>{
       if(box.checked)chosen.add(file.index);else chosen.delete(file.index)
       $('seedTotal').textContent=summary()
     }
     line.append(box,path,size);body.append(line)
   }
   if(!rows.length)body.textContent='没有匹配的文件'
   $('seedPrev').disabled=!page;$('seedNext').disabled=page*50+50>=rows.length
   $('seedPage').textContent=(page+1)+' / '+Math.max(1,Math.ceil(rows.length/50))
   $('seedTotal').textContent=summary()
 }
 $('seedSearch').oninput=()=>{page=0;render()}
 $('seedPrev').onclick=()=>{page--;render()}
 $('seedNext').onclick=()=>{page++;render()}
 $('seedAll').onclick=()=>{filtered().forEach(f=>chosen.add(f.index));render()}
 $('seedClear').onclick=()=>{chosen.clear();render()}
 $('seedVideo').onclick=()=>{
   chosen.clear()
   filtered().filter(f=>/\.(mp4|mkv|m4v|avi|mov|wmv|ts|m2ts|webm|flv|mpg|mpeg|rmvb|iso)$/i.test(f.path)).forEach(f=>chosen.add(f.index))
   render()
 }
 $('seedRemove').onclick=()=>{reset();$('dlNote').textContent='';$('dlLinks').focus()}
 $('dlTorrent').onclick=()=>$('torrentFile').click()
 $('torrentFile').onchange=async e=>{
   const file=e.target.files[0];e.target.value=''
   if(!file)return
   const current=++revision
   try{
     if(file.size>8*1024*1024)throw Error('种子文件不能超过 8 MiB。')
     const data=await parseTorrent(new Uint8Array(await file.arrayBuffer()))
     if(current!==revision||!$('dlDialog').open||$('dlDraft').hidden||$('dlSubmit').disabled)return
     seed=data;page=0;chosen.clear()
     seed.files.forEach(f=>chosen.add(f.index))
     $('seedTitle').textContent=seed.name
     $('dlLinks').hidden=$('dlPaste').hidden=$('dlTorrent').hidden=$('dlHint').hidden=true
     $('seedBox').hidden=false
     $('dlNote').textContent='本次只提交勾选的种子文件，原输入框中的其他链接不会一起提交。'
     render()
   }catch(e){if(current===revision)$('dlNote').textContent=e.message}
 }
 function draft(){
   if(!seed)return null
   if(!chosen.size)throw Error('请至少勾选一个文件。')
   return {text:seed.link,wanted:[...chosen].sort((a,b)=>a-b),file_count:seed.files.length}
 }
 function preview(area){
   const info=document.createElement('p')
   info.textContent=seed.name+' · '+summary();area.append(info)
   for(const file of seed.files){
     if(!chosen.has(file.index))continue
     const row=document.createElement('div')
     row.textContent=file.path+' · '+sizeText(file.size);area.append(row)
   }
 }
 return {reset,draft,preview}
})()
