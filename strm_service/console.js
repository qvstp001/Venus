'use strict'
let config, ticket, offset=0, listing={rows:[]}, search='', reqNumber=0
let trail=[{id:'0',name:'全部文件'}]
const folder=()=>trail.at(-1)
const picks=new Set()
function feedback(text='',warning=false){
 $('feedback').hidden=!text
 $('feedback').className=warning?'warn':''
 $('feedback').textContent=text
 if(text&&!$('settings').hidden)$('feedback').scrollIntoView({block:'nearest'})
}
async function task(fn){
 feedback()
 try{await fn()}catch(e){feedback(e.message,true)}
}
function clearPlan(){
 plan=null;selected.clear();$('message').textContent='';tab(false)
}
function showPlayHelp(){
 const cloud=$('mode').value==='cloud'
 $('cidField').hidden=!cloud
 $('playHelp').textContent=cloud?'填写 Emby 能访问的 Venus 地址。播放时按播放器请求实时获取 115 原画直链并返回 302。手机或容器内的 127.0.0.1 仅指向它自身。':'填写 Emby 可读的挂载路径或长期可用的 HTTP 地址。'
}
function fillSettings(){
 for(const name of ['mode','cid','base','poll'])$(name).value=config[name]
 $('mode').querySelector('[value=mount]').disabled=!config.mount
 $('exclude').value=config.exclude.join('|')
 $('extensions').value=config.extensions.join(', ')
 for(const k of ['min_mb','max_mb'])$(k).value=config[k]
 for(const name of ['recursive','writable'])$(name).checked=config[name]
 $('writable').disabled=!config.account
 $('syncMinutes').value=config.sync_minutes
 $('davOn').disabled=!config.account
 $('davOn').checked=config.dav
 $('davCid').value=config.dav_cid
 $('davWrite').checked=config.dav_write
 $('davUrl').value=location.origin+'/dav/'
 $('davKey').value=''
 $('davKey').placeholder=config.has_dav_key?'已保存，留空沿用':'请输入独立口令'
 updateDavFields()
 $('mdcUrl').value=config.mdc
 $('mdcInbox').value=config.mdc_inbox
 $('mdcUser').value=config.mdc_user
 $('mdcPassword').value=''
 $('mdcPassword').placeholder=config.has_mdc_password?'已保存，留空沿用':'可选'
 $('embyPath').value=config.emby_path
 $('libraryPicker').hidden=true
 $('embyKey').value=''
 $('embyKey').placeholder=config.has_key?'已保存，留空沿用':'未设置'
 $('embyUrl').value=config.emby
 $('libraryId').value=config.library_id
 $('mounts').textContent='待刮削　'+config.inbox+'　 ·　成品　'+config.library
 showPlayHelp()
}
const icons={
 download:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',plus:'M12 5v14M5 12h14',
 play:'M6 4v16l14-8Z', pin:'m14 3 7 7-3 1-4 5-1 4-9-9 4-1 5-4ZM8 16l-6 6',
 drive:'M5 19h14a4.5 4.5 0 0 0 .2-9A7.5 7.5 0 0 0 5 10a4.5 4.5 0 0 0 0 9Z',
 lock:'M5 10h14v11H5zM8 10V7a4 4 0 0 1 8 0v3M12 14v3',
 star:'m12 3 2.9 6 6.6 1-4.8 4.6 1.2 6.5-5.9-3.2-5.9 3.2 1.2-6.5L2.5 10l6.6-1Z',
 clock:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
 layers:'m12 3 10 5-10 5L2 8Zm-10 9 10 5 10-5M2 16l10 5 10-5',
 settings:'M10 3h4l.8 2.6 2 .9 2.4-1 2 3.5-2 2v2l2 2-2 3.5-2.4-1-2 .9L14 21h-4l-.8-2.6-2-.9-2.4 1-2-3.5 2-2v-2l-2-2 2-3.5 2.4 1 2-.9ZM15 12a3 3 0 1 1-6 0 3 3 0 1 1 6 0',
 more:'M5 12h.1M12 12h.1M19 12h.1',search:'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0Zm-2 5 6 6',
 x:'m6 6 12 12M6 18 18 6', back:'m10 5-7 7 7 7M3 12h18',
 refresh:'M20 10a8.3 8.3 0 1 0-1 6M20 4v6h-6',sort:'M3 5h12M3 10h9M3 15h6M18 8v12m-4-4 4 4 4-4',
 qr:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h3v3h4v4M14 20h1M21 14v.2',
 add:'M21 11v8H3V5h7l2 3h9zM12 11v5m-2.5-2.5h5',grid:'M4 4h6v6H4zM14 4h6v6h-6zM4 14h6v6H4zM14 14h6v6h-6z',
 list:'M8 5h13M8 12h13M8 19h13M3 5h.5M3 12h.5M3 19h.5',edit:'m4 15 12-12 5 5L9 20l-6 1ZM13 6l5 5',
 move:'M5 15V5h6l3 3h7v11h-8M2 18h8l-3-3m3 3-3 3',target:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 2v5M12 17v5M2 12h5m10 0h5M12 12h.1',
 check:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM8 12l3 3 5-6',
 copy:'M8 8h12v13H8zM4 16V3h12',info:'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 11v5M12 7v.5',
 folder:'M3 6h7l2 2h9v11H3Z',file:'M6 3h8l5 5v13H6ZM14 3v6h5M10 13h5m-5 4h5',
 video:'M3 5h18v14H3Zm7 4 5 3-5 3Z',audio:'M10 17V6l10-2v11M10 17a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0M20 15a3 2.5 0 1 1-6 0 3 2.5 0 1 1 6 0',
 image:'M3 4h18v16H3ZM3 17l6-6 5 5 3-3 4 4M15 8h1'
}
function icon(name){
 const svg=document.createElementNS('http://www.w3.org/2000/svg','svg')
 svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('aria-hidden','true')
 svg.setAttribute('class','ico '+(name==='search'?'magnifier':name))
 const line=document.createElementNS(svg.namespaceURI,'path')
 line.setAttribute('d',icons[name]);svg.append(line)
 return svg
}
document.querySelectorAll('[data-i]').forEach(el=>el.prepend(icon(el.dataset.i)))
let pins=[],recent=[],active='',view={},grid=localStorage.getItem('venus.grid')==='1'
const rootFolder={id:'0',name:'全部文件'}
function accountView(){
 const logged=!!config.account
 $('identity').textContent=logged?'账号 '+config.account+' · '+config.device+' 端 · '+(config.writable?'允许手动写入':'只读'):'尚未扫码登录'
 $('accountName').textContent=logged?config.account:'未连接 115'
 $('accountInfo').textContent=logged?config.device+' 端 · '+(config.writable?'可写':'只读'):'扫码登录'
 $('leave115').hidden=!logged
 $('reconnect').textContent=logged?'重新扫码':'扫码登录'
}
function drawPlaces(){
 const add=(parent,row,full)=>{
   const item=link(row.name,()=>goPlace(row))
   item.prepend(icon('folder'));item.title=row.name+' · '+row.id
   const line=document.createElement('div')
   line.append(item)
   if(full){
     const toggle=link('',()=>togglePin(row))
     toggle.append(icon('star'));toggle.classList.toggle('saved',pinned(row))
     toggle.title=pinned(row)?'移出常用目录':'加入常用目录'
     line.append(toggle)
   }
   parent.append(line)
 }
 $('shortcuts').replaceChildren()
 if(pins.length){
   $('shortcuts').textContent='快速访问'
   pins.slice(0,6).forEach(row=>add($('shortcuts'),row,false))
 }
 const isPins=active==='pins', items=isPins?pins:recent
 $('placeRows').replaceChildren()
 $('placeNote').textContent=!config.account?'请先连接 115 账号。':isPins?
    '点击目录旁的星标即可添加。常用目录只保存在 Venus。':'仅显示本次解锁后访问过的目录。'
 items.forEach(row=>add($('placeRows'),row,true))
 if(!items.length)$('placeRows').textContent=isPins?'暂无常用目录':'暂无访问记录'
}
async function goPlace(row){
 await pane('cloud',false)
 if(config.account)await navigate([rootFolder,row])
}
const pinned=row=>pins.some(x=>x.id===row.id)
async function togglePin(row){
 pins=await call('pins','PUT',{account:config.account,id:row.id,name:row.name,pinned:!pinned(row)})
 drawPlaces();drawFiles()
}
async function pane(name,load=true){
 if(active==='settings')downloadAutomation.hide()
 if(active==='downloads')offline.leave()
 active=name
 const isCloud=name==='cloud', isPlace=name==='pins'||name==='recent'
 for(const el of $('menu').children)el.classList.toggle('on',el.dataset.pane===name)
 for(const key of ['desk','cloud','settings','reviewPane','toolbox','downloads'])$(key).hidden=key!==name
 $('cloud').hidden=!isCloud&&!isPlace
 $('cloudTitle').textContent={cloud:'全部文件',pins:'常用目录',recent:'最近访问'}[name]||''
 if(name==='desk'){await task(loadSchedule);return}
 if(name==='toolbox'){drawTools();return}
 const previous=config?.account
 config=await call('settings','GET')
 if(active!==name)return
 if(previous!==config.account)resetDrive()
 accountView()
 if(name==='downloads')return offline.enter()
 if(name==='reviewPane'){prepareReview();return}
 if(name==='settings'){
   fillSettings()
   offline.settings()
   proxyPage.load()
   settingsCategory('source')
   if(config.warning)feedback(config.warning,true)
   return
 }
 const logged=!!config.account
 $('files').hidden=$('findBox').hidden=!logged||!isCloud
 $('places').hidden=!isPlace||!logged
 $('intro').hidden=logged
 if(logged){
   pins=await call('pins','GET')
   if(active!==name)return
   if(isCloud&&load){drawFiles();await task(()=>loadFiles())}
 }
 drawPlaces()
}
async function initConsole(){
 config=await call('settings','GET')
 $('side').hidden=false
 accountView()
 await pane(!config.account&&(config.token_available||config.mode==='mount')?'desk':'cloud')
 if(config.warning)feedback(config.warning,true)
}
for(const el of $('menu').children)el.onclick=()=>task(async()=>{
 if(active==='cloud'&&el.dataset.pane==='cloud'&&config.account)return navigate([rootFolder])
 if(el.dataset.pane==='reviewPane')reviewMode('all','目录检查')
 await pane(el.dataset.pane)
})
$('profile').onclick=()=>config.account?$('account').showModal():$('sign115').click()
$('closeAccount').onclick=()=>$('account').close()
$('reconnect').onclick=()=>{$('account').close();$('sign115').click()}
$('mode').onchange=showPlayHelp
$('options').onsubmit=e=>{
 e.preventDefault()
 task(async()=>{
   $('save').disabled=true
   try{
     config=await call('settings','PUT',{
       account:config.account,mode:$('mode').value,cid:$('cid').value.trim(),base:$('base').value.trim(),
       extensions:$('extensions').value.split(/[,，\s|]+/).filter(Boolean),
       min_mb:Number($('min_mb').value),max_mb:Number($('max_mb').value),
       sync_minutes:Number($('syncMinutes').value),dav:$('davOn').checked,dav_cid:$('davCid').value.trim()||'0',
       dav_key:$('davOn').checked?$('davKey').value:'',dav_write:$('davWrite').checked,
       poll:Number($('poll').value),recursive:$('recursive').checked,exclude:$('exclude').value.split('|'),
       writable:$('writable').checked,emby:$('embyUrl').value.trim(),library_id:$('libraryId').value.trim(),
       mdc:$('mdcUrl').value.trim(),mdc_inbox:$('mdcInbox').value.trim(),
       mdc_user:$('mdcUser').value.trim(),mdc_password:$('mdcPassword').value,
       emby_path:$('embyPath').value.trim(),emby_key:$('embyKey').value.trim()
     })
     clearPlan();resetReview();fillSettings();accountView();await refresh()
     feedback('设置已保存。下次扫描使用新配置。')
   }finally{$('save').disabled=false}
 })
}
for(const id of ['embyUrl','embyKey']) $(id).oninput=()=>{$('libraryPicker').hidden=true}
$('readLibraries').onclick=()=>task(async()=>{
 const address=$('embyUrl').value.trim(),key=$('embyKey').value.trim()
 const libraries=await call('emby/libraries','POST',{address,key})
 if(address!==$('embyUrl').value.trim()||key!==$('embyKey').value.trim())return
 const picker=$('libraryOptions')
 picker.replaceChildren(new Option('请选择媒体库和成品目录',''))
 for(const lib of libraries){
  for(const path of lib.locations.length?lib.locations:['']){
   picker.add(new Option(lib.name+' · '+(path||lib.id),JSON.stringify([lib.id,path])))
  }
 }
 $('libraryPicker').hidden=!libraries.length
 feedback(libraries.length?'选中后将填入库 ID 和成品目录，请核对后保存。':'没有找到可用媒体库。')
})
$('libraryOptions').onchange=e=>{
 if(!e.target.value)return
 const [id,path]=JSON.parse(e.target.value)
 $('libraryId').value=id
 $('embyPath').value=path
}
$('check').onclick=()=>task(async()=>{
 feedback('正在检查已保存的配置…')
 const checks=await call('check')
 feedback(Object.entries(checks).map(([k,v])=>k+(v?' ✓':' 未通过')).join('　·　'),Object.values(checks).includes(false))
})
function cancelQR(){
 const pending=ticket
 ticket=null
 if(pending?.id)call('qr/cancel/'+pending.id).catch(()=>{})
 $('qrImage').hidden=true
 $('qrImage').removeAttribute('src')
}
$('qr').onclose=cancelQR
$('closeQR').onclick=()=>$('qr').close()
$('sign115').onclick=()=>{
 $('qrStatus').textContent='请选择登录端后获取二维码。'
 $('qr').showModal();$('getQR').click()
}
for(const el of $('devices').children)el.onclick=()=>{
 if(el.dataset.device===$('device').value)return
 for(const b of $('devices').children)b.classList.toggle('on',el===b)
 $('device').value=el.dataset.device
 cancelQR();$('getQR').disabled=false;$('getQR').click()
}
$('getQR').onclick=async()=>{
 cancelQR()
 const current={}
 ticket=current
 $('qrStatus').textContent='正在获取二维码…'
 $('getQR').disabled=true
 try{
   const data=await call('qr/start/'+$('device').value)
   if(ticket!==current){await call('qr/cancel/'+data.id);return}
   current.id=data.id
   $('qrImage').src=data.image
   $('qrImage').hidden=false
   $('qrStatus').textContent='请打开 115 App 扫码'
   $('getQR').lastChild.textContent='刷新二维码'
   $('getQR').disabled=false
   while(ticket===current){
     await new Promise(resolve=>setTimeout(resolve,1800))
     if(ticket!==current)return
     const answer=await call('qr/status/'+current.id)
     if(ticket!==current)return
     if(answer.status==='connected'){
       ticket=null;$('qr').close();resetDrive();clearPlan()
       await task(async()=>{await refresh();await pane('cloud');feedback('已连接 115。网盘写入默认关闭。')})
       return
     }
     if(['expired','cancelled'].includes(answer.status)){
       cancelQR();$('qrStatus').textContent=answer.status==='expired'?'二维码已过期，请刷新。':'已取消登录。';return
     }
     if(answer.status==='scanned')$('qrStatus').textContent='已扫码，请在手机上确认'
   }
 }catch(e){if(ticket===current){cancelQR();$('qrStatus').textContent=e.message}}
 finally{if(!ticket||ticket===current)$('getQR').disabled=false}
}
$('leave115').onclick=()=>task(async()=>{
 if(!confirm('从 Venus 清除 115 登录会话和扫描目录 ID？断开后依赖该会话的 STRM 将暂时无法播放。'))return
 await call('disconnect');$('account').close();resetDrive();clearPlan();await refresh();await pane('cloud')
})
function resetDrive(){
 offline.reset()
 past.length=future.length=0;returnId=anchor=null;dragged=null
 pickingReview=false
 if($('player').open)$('player').close()
 $('sortTray').hidden=true;$('sortTargets').replaceChildren();$('moveList').replaceChildren()
 resetReview()
 pins=[];recent=[];drawPlaces();view={};$('kind').value='all'
 reqNumber++;trail=trail.slice(0,1);search='';$('term').value='';picks.clear();offset=0
 listing={rows:[]};$('driveRows').replaceChildren()
}
function sizeText(bytes){
 if(bytes==null)return '—'
 const unit=['B','KB','MB','GB','TB'];let n=0
 while(bytes>=1024&&n<4){bytes/=1024;n++}
 return bytes.toFixed(n?1:0)+' '+unit[n]
}
function link(name,click){
 const el=document.createElement('button')
 el.textContent=name;el.className='link';el.onclick=()=>task(click)
 return el
}
function fileIcon(row){
 const suffix=row.folder?'':row.name.split('.').pop().toLowerCase()
 const type=row.folder?'folder':row.video?'video':/^(jpg|jpeg|png|gif|webp)$/.test(suffix)?'image':
   /^(mp3|flac|wav|aac|ogg)$/.test(suffix)?'audio':'file'
 const el=icon(type);el.classList.add('itemIcon');return el
}
function stamp(row){
 if(!row.modified)return '—'
 const n=Number(row.modified)
 const date=n?new Date(n<1e12?n*1000:n):new Date(row.modified)
 if(!isFinite(date))return '—'
 if($('timeStyle').value==='relative'){
   const seconds=(Date.now()-date)/1000
   if(seconds>=0&&seconds<60)return '刚刚'
   for(const [unit,scale] of [['天',86400],['小时',3600],['分钟',60]]){
     if(seconds>=scale&&seconds<2592000)return Math.floor(seconds/scale)+unit+'前'
   }
 }
 return date.toLocaleString('sv-SE').slice(0,16)
}
const picked=()=>listing.rows.filter(r=>picks.has(r.id))
function fileActions(){
 const disabled=!config.writable||!!search||listing.account!==config.account
 const rows=picked(), videos=rows.filter(r=>r.video)
 const any=!!rows.length
 $('mkdir').disabled=disabled
 $('mkdir').hidden=$('useFolder').hidden=any
 $('inspectDir').hidden=any||folder().id==='0'||!!search
 $('rename').hidden=$('move').hidden=$('invert').hidden=$('unpick').hidden=!any
 $('rename').disabled=$('move').disabled=disabled
 $('quick').disabled=any?!videos.length:folder().id==='0'||!!search
 $('quick').title=any?'仅处理已选视频':'扫描当前目录，使用系统设置中的递归和排除规则'
 $('every').checked=any&&rows.length===listing.rows.length
 $('every').indeterminate=any&&!$('every').checked
 $('every').disabled=!listing.rows.length
 $('fileHint').textContent=any?'已选 '+rows.length+' 项，其中 '+videos.length+' 个视频 · '+sizeText(rows.reduce((n,r)=>n+r.size,0)):
 search?'搜索结果只读 · 点击文件夹进入目录，点击文件查看详情':
 !config.writable?'当前只读 · 可在系统设置中开启手动写入':''
}
function drawFiles(){
 $('trail').replaceChildren()
 trail.forEach((f,i)=>{
   if(i)$('trail').append(' / ')
   $('trail').append(link(f.name,()=>navigate(trail.slice(0,i+1))))
 })
 if(search)$('trail').append(' / 搜索「'+search+'」')
 $('currentId').textContent='目录 ID　'+folder().id
 $('backdir').disabled=trail.length<2&&!search
 $('goBack').disabled=!past.length
 $('goNext').disabled=!future.length
 $('useFolder').disabled=folder().id==='0'||!!search
 $('pinDir').hidden=folder().id==='0'||!!search
 $('pinDir').classList.toggle('saved',pinned(folder()))
 $('pinDir').title=pinned(folder())?'移出常用目录':'加入常用目录'
 $('fileTable').classList.toggle('grid',grid)
 $('gridMode').classList.toggle('on',grid)
 $('listMode').classList.toggle('on',!grid)
 $('kind').disabled=$('order').disabled=!!search
 for(const b of document.querySelectorAll('[data-order]')){
   b.disabled=!!search
   b.dataset.arrow=!search&&b.dataset.order===$('sort').value?($('direction').value==='asc'?' ↑':' ↓'):''
 }
 $('driveRows').replaceChildren()
 drawTray()
 for(const [index,row] of listing.rows.entries()){
   const tr=$('driveRows').insertRow()
   tr.classList.toggle('returnDir',$('highlight').checked&&row.folder&&row.id===returnId)
   dragSource(tr,row)
   const box=document.createElement('input')
   box.type='checkbox';box.checked=picks.has(row.id)
   box.setAttribute('aria-label','选择 '+row.name)
   tr.classList.toggle('selected',box.checked)
   const choose=(shift,checked)=>{
     const start=shift&&anchor!==null?anchor:index
     for(let i=Math.min(start,index);i<=Math.max(start,index);i++){
       const id=listing.rows[i].id, line=$('driveRows').rows[i]
       if(checked)picks.add(id);else picks.delete(id)
       line.querySelector('input').checked=checked
       line.classList.toggle('selected',checked)
     }
     anchor=index;fileActions()
   }
   box.onclick=e=>choose(e.shiftKey,box.checked)
   tr.insertCell().append(box)
   const open=()=>row.folder?navigate([...trail,{id:row.id,name:row.name}]):row.video&&$('videoClick').value==='play'?playFile(row):showInfo(row)
   const cell=tr.insertCell(), title=link(row.name,open)
   title.prepend(fileIcon(row));title.title=row.name;cell.append(title)
   if(row.video&&$('showMeta').checked&&(row.quality||row.seconds)){
     const meta=document.createElement('small');meta.className='videoMeta'
     meta.textContent=[row.quality,row.seconds?videoLength(row.seconds):''].filter(Boolean).join(' · ')
     cell.append(meta)
   }
   tr.insertCell().textContent=row.folder?'文件夹':sizeText(row.size)
   tr.insertCell().textContent=stamp(row)
   const tools=tr.insertCell()
   if(row.video){
     const play=link('',()=>playFile(row));play.title='播放原画';play.setAttribute('aria-label','播放 '+row.name)
     play.append(icon('play'));tools.append(play)
   }
   if(row.folder){
     const star=link('',()=>togglePin(row));star.classList.toggle('saved',pinned(row))
     star.title=pinned(row)?'移出常用目录':'加入常用目录';star.append(icon('star'));tools.append(star)
   }
   const more=link('',()=>{});more.title='更多操作';more.setAttribute('aria-label',row.name+' 的操作')
   more.append(icon('more'));tools.append(more)
   more.onclick=e=>{e.stopPropagation();const r=more.getBoundingClientRect();rowMenu(row,r.right,r.bottom,open)}
   tr.oncontextmenu=e=>{e.preventDefault();rowMenu(row,e.clientX,e.clientY,open)}
   tr.onclick=e=>{if(!e.target.closest('input,button'))choose(e.shiftKey,!box.checked)}
 }
 if(!listing.rows.length){
   const cell=$('driveRows').insertRow().insertCell();cell.className='empty';cell.colSpan=5
   cell.textContent=search||$('kind').value!=='all'?'没有匹配文件':'此目录为空'
 }
 const limit=view.limit||50,pages=Math.max(1,Math.ceil((listing.total||0)/limit))
 $('pageNo').value=offset/limit+1;$('pageNo').max=pages
 $('fileCount').textContent='共 '+(listing.total||0)+' 项 · 第 '+$('pageNo').value+' / '+pages+' 页'
 $('lastFiles').disabled=offset===0
 $('moreFiles').disabled=offset+listing.rows.length>=listing.total||!listing.rows.length
 fileActions()
}
function showInfo(row){
 const details=$('details')
 details.replaceChildren()
 for(const [key,val] of Object.entries({'名称':row.name,'类型':row.folder?'文件夹':row.video?'视频':'文件','大小':row.folder?'—':sizeText(row.size),'修改时间':stamp(row),'文件 ID':row.id,'上级目录 ID':row.parent})){
   const a=document.createElement('dt'),b=document.createElement('dd')
   a.textContent=key;b.textContent=val;details.append(a,b)
 }
 if(!row.folder){
   for(const [key,value] of [['时长',videoLength(row.seconds)],['画质',row.quality||'—'],['SHA1',row.sha1||'—']]){
     const a=document.createElement('dt'),b=document.createElement('dd')
     a.textContent=key;b.textContent=value;details.append(a,b)
   }
 }
 $('copyId').lastChild.textContent='复制 ID'
 $('copyId').onclick=async()=>{
   try{await navigator.clipboard.writeText(row.id);$('copyId').lastChild.textContent='已复制'}
   catch{$('copyId').lastChild.textContent='请手动复制上方 ID'}
 }
 $('info').showModal()
}
$('closeInfo').onclick=()=>$('info').close()
function hideMenus(){$('context').hidden=$('orderPanel').hidden=true}
function rowMenu(row,x,y,open){
 hideMenus()
 const menu=$('context')
 menu.replaceChildren()
 function add(label,symbol,fn,disabled=false){
   const b=link(label,()=>{hideMenus();return fn()})
   b.prepend(icon(symbol));b.disabled=disabled;menu.append(b)
 }
 if(search&&/^\d+$/.test(row.parent))add('打开所在目录','target',()=>navigate(row.parent==='0'?[rootFolder]:[rootFolder,{id:row.parent,name:'目录 '+row.parent}]))
 if(row.video)add('播放原画','play',()=>playFile(row))
 if(row.folder){
   add('打开目录','folder',open)
   add('云下载到此目录','download',()=>offline.create(row))
   add('加入快捷整理','move',async()=>{
     if(!pinned(row))await togglePin(row)
     $('sortTray').hidden=false;drawTray()
   })
   add('目录检查与查重','check',()=>reviewFolder(row))
   add(pinned(row)?'移出常用目录':'加入常用目录','star',()=>togglePin(row))
   add('设为扫描目录','target',()=>useFolder(row))
   add('预览目录 STRM','layers',()=>quickPreview(row,[]))
 }else if(row.video)add('预览 STRM','layers',()=>quickPreview(folder(),[row.id]))
 add('查看详情','info',()=>showInfo(row))
 for(const [name,op,symbol] of [['重命名','rename','edit'],['移动到','move','move']]){
   add(name,symbol,()=>{picks.clear();picks.add(row.id);drawFiles();openChange(op)},!!search||!config.writable)
 }
 menu.hidden=false
 menu.style.left=Math.max(6,Math.min(x,innerWidth-menu.offsetWidth-8))+'px'
 menu.style.top=Math.max(6,Math.min(y,innerHeight-menu.offsetHeight-8))+'px'
}
$('order').onclick=()=>{$('orderPanel').hidden=!$('orderPanel').hidden}
document.addEventListener('click',e=>{if(!e.target.closest('.popupAnchor'))hideMenus()})
window.addEventListener('resize',hideMenus)
document.addEventListener('keydown',e=>{
 if(e.key==='Escape')hideMenus()
 if(document.querySelector('dialog[open]')||$('cloud').hidden||$('files').hidden||!auth)return
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='k'){e.preventDefault();$('term').select();$('term').focus()}
 if(e.target.matches('input:not([type=checkbox]),select,textarea'))return
 if((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==='a'){e.preventDefault();$('every').click()}
 if(e.key==='F2'&&picks.size&&!$('rename').disabled){e.preventDefault();openChange('rename')}
 if(e.key==='Escape')$('unpick').click()
})
const past=[],future=[]
let returnId=null,anchor=null
function restoreView(request){
 $('sort').value=request.sort;$('direction').value=request.asc?'asc':'desc'
 $('foldersFirst').checked=request.first;$('perPage').value=request.limit
 $('term').value=request.q;$('kind').value=request.kind;searchHint()
}
async function loadFiles(next=offset,path=trail,term=search,kind=$('kind').value,historyStack=null){
 const serial=++reqNumber
 const request=historyStack?{...historyStack.at(-1).view}:{cid:path.at(-1).id,offset:next,q:term,limit:Number($('perPage').value),sort:$('sort').value,
    first:$('foldersFirst').checked,asc:$('direction').value==='asc',kind:term?'all':kind}
 if(historyStack)path=historyStack.at(-1).trail
 const read=()=>call('files?'+new URLSearchParams(request),'GET')
 $('fileHint').textContent='正在读取目录…'
 try{
   let data=await read()
   if(serial!==reqNumber)return
   if(request.offset&&request.offset>=data.total){
     request.offset=Math.max(0,Math.ceil(data.total/request.limit)-1)*request.limit
     data=await read()
   }
   if(serial!==reqNumber)return
   if(data.account!==config.account)throw Error('账号已变更，请刷新页面。')
   const changed=view.cid&&Object.keys(request).some(k=>view[k]!==request[k])
   if(historyStack||changed){
     const stack=historyStack===past?future:past
     stack.push({view,trail})
     if(stack.length>50)stack.shift()
     if(historyStack)historyStack.pop();else future.length=0
   }
   returnId=request.cid!==view.cid?view.cid:null
   if(data.crumbs?.length){
     const known=new Map(path.map(f=>[f.id,f.name]))
     path=[rootFolder,...data.crumbs.map(f=>({id:f.id,name:f.name||known.get(f.id)||'目录 '+f.id}))]
   }
   view=request;listing=data;offset=request.offset;search=request.q;trail=path;picks.clear();anchor=null
   restoreView(view);saveOrder()
   if(folder().id!=='0')recent=[folder(),...recent.filter(x=>x.id!==folder().id)].slice(0,30)
   drawFiles()
   if(changed&&active==='cloud'){
     const mark=$('driveRows').querySelector('.returnDir')
     if(mark)mark.scrollIntoView({block:'center'})
     else $('cloud').scrollIntoView({block:'start'})
   }
 }catch(e){if(serial===reqNumber){if(view.cid)restoreView(view);$('fileHint').textContent='读取失败，请刷新。';throw e}}
}
function searchHint(){
 $('resetFiles').hidden=!$('term').value&&!search
 $('keyHint').hidden=!$('resetFiles').hidden
}
$('term').oninput=searchHint
function navigate(path){return loadFiles(0,path,'','all')}
$('pinDir').onclick=()=>task(()=>togglePin(folder()))
$('unpick').onclick=()=>{anchor=null;picks.clear();drawFiles()}
$('invert').onclick=()=>{
 anchor=null
 for(const {id} of listing.rows){if(picks.has(id))picks.delete(id);else picks.add(id)}
 drawFiles()
}
$('reloadFiles').onclick=()=>task(()=>loadFiles())
const revisit=stack=>task(()=>loadFiles(offset,trail,search,view.kind,stack))
$('goBack').onclick=()=>revisit(past)
$('goNext').onclick=()=>revisit(future)
$('backdir').onclick=()=>{
 const parent=search?folder():trail.at(-2)
 if(past.at(-1)?.view.cid===parent.id&&!past.at(-1).view.q)return revisit(past)
 task(()=>navigate(search?trail:trail.slice(0,-1)))
}
$('lastFiles').onclick=()=>task(()=>loadFiles(offset-view.limit))
$('moreFiles').onclick=()=>task(()=>loadFiles(offset+view.limit))
$('pages').onsubmit=e=>{e.preventDefault();task(()=>loadFiles((Number($('pageNo').value)-1)*view.limit))}
$('searchFiles').onclick=()=>task(()=>loadFiles(0,trail,$('term').value.trim()))
$('term').onkeydown=e=>{if(e.key==='Enter')$('searchFiles').click()}
$('resetFiles').onclick=()=>task(()=>navigate(trail))
$('every').onchange=()=>{
 anchor=null;picks.clear()
 if($('every').checked)listing.rows.forEach(r=>picks.add(r.id))
 drawFiles()
}
for(const id of ['kind','sort','direction','foldersFirst','perPage'])$(id).onchange=()=>task(()=>loadFiles(0))
for(const b of document.querySelectorAll('[data-order]'))b.onclick=()=>{
 if(b.dataset.order===$('sort').value)$('direction').value=$('direction').value==='asc'?'desc':'asc'
 $('sort').value=b.dataset.order;task(()=>loadFiles(0))
}
for(const id of ['gridMode','listMode'])$(id).onclick=()=>{
 grid=id==='gridMode';localStorage.setItem('venus.grid',grid?'1':'0');drawFiles()
}
$('quick').onclick=()=>quickPreview(folder(),picked().filter(r=>r.video).map(r=>r.id))
function quickPreview(dir,ids){
 if(busy)return
 if(config.mode!=='cloud'||!config.base){
   return task(async()=>{
     await pane('settings')
     $('mode').value='cloud'
     if(config.mode==='mount'||!$('base').value)$('base').value=location.origin
     showPlayHelp();$('base').focus()
     feedback('请先确认 Emby 能访问的播放根地址并保存，再回网盘预览 STRM。',true)
   })
 }
 const query=ids.length?view:{cid:dir.id}
 const account=config.account
 pane('desk')
 return act(async()=>{
   clearPlan()
   plan=await call('files/strm','POST',{account,query,ids})
   selected=new Set(plan.rows.filter(r=>r.action==='create').map(r=>r.target));tab(true)
   return (ids.length?'所选视频':'目录「'+dir.name+'」')+' · 可生成 '+selected.size+' 项，规则过滤 '+plan.filtered+' 项，未修改默认扫描目录。'
 })
}
$('useFolder').onclick=()=>task(()=>useFolder(folder()))
async function useFolder(chosen){
 await pane('settings')
 $('mode').value='cloud';$('cid').value=chosen.id
 if(config.mode==='mount'||!$('base').value)$('base').value=location.origin
 showPlayHelp()
 feedback('已选「'+chosen.name+'」。请确认播放地址，保存设置后生效。')
}

function field(title,value=''){
 const label=document.createElement('label'), input=document.createElement('input')
 label.append(title,input);input.value=value
 $('inputs').append(label)
 return input
}
function chooseDestination(account){
 const area=document.createElement('div'), destination=field('目标目录 ID')
 destination.inputMode='numeric'
 $('inputs').append(area)
 let revision=0
 destination.oninput=()=>{revision++;area.replaceChildren()}
 async function visit(path,start=0){
   const n=++revision, current=path.at(-1)
   destination.value=''
   area.textContent='正在读取目录…'
   try{
     const data=await call('files?cid='+current.id+'&offset='+start,'GET')
     if(n!==revision)return
     if(data.account!==account)throw Error('账号已更换，请刷新。')
     destination.value=current.id
     area.replaceChildren()
     path.forEach((dir,index)=>area.append(' / ',link(dir.name,()=>visit(path.slice(0,index+1)))))
     const dirs=data.rows.filter(row=>row.folder)
     if(!dirs.length)area.append(document.createElement('br'),'本页没有子目录')
     for(const row of dirs)area.append(document.createElement('br'),link('▸　'+row.name,()=>visit([...path,row])))
     area.append(document.createElement('br'))
     if(start)area.append(link('上一页',()=>visit(path,start-50)),'　')
     if(start+data.rows.length<data.total)area.append(link('下一页',()=>visit(path,start+50)))
   }catch(e){if(n===revision)area.textContent=e.message}
 }
 visit(trail.slice(0,1))
 return destination
}
function openChange(op,preset=null,reverse=null){
 const modal=$('change'), submit=$('confirmChange'), note=$('changeNote'), diff=$('difference')
 const source=folder(),account=config.account, rows=listing.rows.filter(row=>picks.has(row.id))
 let name,targets,destination,proposal=reverse
 $('inputs').hidden=false;$('inputs').replaceChildren();diff.replaceChildren()
 $('changeTitle').textContent={mkdir:'新建目录',rename:'重命名',move:'移动到'}[op]
 note.textContent='所在目录　'+source.name+'（'+source.id+'）'
 submit.textContent='预览改动';submit.disabled=false
 if(op==='mkdir')name=field('目录名称')
 if(op==='rename'){
   if(rows.length>1){
     const rules=document.createElement('div')
     rules.className='renameRules'
     const find=field('查找文字'),replacement=field('替换为'),prefix=field('前缀'),suffix=field('后缀')
     rules.append(...[find,replacement,prefix,suffix].map(el=>el.parentNode))
     const number=field('起始编号（可选）')
     number.inputMode='numeric';number.placeholder='如 001'
     const apply=link('应用到原名称',()=>{
       const start=number.value.trim()
       if(start&&!/^\d{1,8}$/.test(start)){note.textContent='编号请使用 1 至 8 位数字。';return}
       targets.forEach((input,i)=>{
         const row=rows[i], dot=row.folder?-1:row.name.lastIndexOf('.')
         const base=dot>0?row.name.slice(0,dot):row.name,ext=dot>0?row.name.slice(dot):''
         const seq=start?String(Number(start)+i).padStart(start.length,'0')+' ':''
         const name=find.value?base.split(find.value).join(replacement.value):base
         input.value=prefix.value+seq+name+suffix.value+ext
       })
       note.textContent='已按当前列表顺序处理 '+rows.length+' 项，预览前仍可逐项调整。'
     })
     rules.append(number.parentNode,apply)
     $('inputs').append(rules)
   }
   targets=rows.map(row=>field(row.name,row.name))
 }
 if(reverse){
   $('changeTitle').textContent='撤销移动'
   for(const row of reverse.rows){
     const line=document.createElement('div')
     line.textContent=row.before+' → 原目录 '+reverse.destination;diff.append(line)
   }
   note.textContent='确认后将把以上 '+reverse.rows.length+' 项移回原目录。预览有效期 2 分钟。'
   submit.textContent='确认撤销移动'
 }else if(preset){
   destination={value:preset.id}
   $('inputs').textContent='目标目录　'+preset.name+'（'+preset.id+'）'
 }else if(op==='move')destination=chooseDestination(account)
 modal.showModal()
 submit.onclick=async()=>{
   submit.disabled=true
   $('closeChange').disabled=true
   try{
     if(!proposal){
       if(op==='move'&&!destination.value.trim())throw Error('请先选定目标目录。')
       const items=op==='mkdir'?[]:rows.map((row,i)=>({id:row.id,name:row.name,target:targets?.[i].value}))
         .filter(x=>op!=='rename'||x.target!==x.name)
       if(op==='rename'&&!items.length)throw Error('请先修改名称。')
       proposal=await call('files/preview','POST',{op,account,cid:source.id,name:name?.value.trim(),items,destination:destination?.value.trim()})
       $('inputs').hidden=true
       for(const row of proposal.rows){
         const line=document.createElement('div')
         line.textContent=op==='move'?row.before+' → 目录 '+proposal.destination:
            op==='mkdir'?source.name+' / '+row.after:row.before+' → '+row.after
         if(preset)line.textContent=row.before+' → '+preset.name+'（'+preset.id+'）'
         diff.append(line)
       }
       note.textContent='确认后将修改 115 网盘中的 '+proposal.rows.length+' 项。预览有效期 2 分钟。'
       submit.textContent='确认写入 115'
     }else{
       const result=await call('files/confirm/'+proposal.id)
       modal.close();clearPlan();resetReview()
       await task(async()=>{await loadFiles();feedback('已向 115 提交 '+result.submitted+' 项改动。')})
     }
   }catch(e){
     note.textContent=e.message
     if(reverse){submit.hidden=true;modal.onclose=()=>{submit.hidden=false;modal.onclose=null};return}
     if(proposal){proposal=null;diff.replaceChildren();$('inputs').hidden=false;submit.textContent='重新预览'}
   }finally{submit.disabled=false;$('closeChange').disabled=false}
 }
}
$('change').oncancel=e=>{if($('closeChange').disabled)e.preventDefault()}
$('closeChange').onclick=()=>$('change').close()
for(const op of ['mkdir','rename','move'])$(op).onclick=()=>openChange(op)

let reviewDir=null, report=null, reviewEpoch=0, reviewPage=0, group='all', results=[]
let reviewBusy=false
const chosenVideos=new Set()
const reviewFields=['reviewExt','reviewKeyword','reviewQuality','reviewMin','reviewMax']
function resetReview(){
 reviewEpoch++;reviewBusy=false;report=reviewDir=null;chosenVideos.clear();results=[]
 $('reviewData').hidden=true;$('reviewRows').replaceChildren();$('reviewStatus').textContent=''
}
function prepareReview(){
 if(!reviewDir&&config.account){
   if(folder().id!=='0')reviewDir=folder()
   else if(config.cid)reviewDir={id:config.cid,name:'默认扫描目录'}
 }
 $('reviewName').textContent=reviewDir?reviewDir.name:'尚未选择目录'
 $('useCurrent').hidden=!config.account||reviewBusy||folder().id==='0'||reviewDir?.id===folder().id
 $('useCurrent').textContent='改用「'+folder().name+'」'
 $('reviewScope').textContent=reviewDir?'目录 ID '+reviewDir.id+' · 只读检查，不修改 115 文件':'在网盘打开一个子目录，点击「目录检查」。'
 if(!report&&!reviewBusy&&!$('reviewStatus').textContent)$('reviewStatus').textContent='检查重复文件和空目录，按时长、画质或大小筛选视频。'
 $('reviewRun').disabled=!reviewDir||reviewBusy
 $('reviewStop').hidden=!reviewBusy
 $('deep').disabled=reviewBusy
 $('reviewRun').lastChild.textContent=report?'重新检查':'开始检查'
}
let initialGroup='all'
function reviewMode(type,title){
 pickingReview=false
 initialGroup=type
 $('reviewTitle').textContent=title
 if(report)switchGroup(type)
}
async function reviewFolder(row){
 resetReview()
 reviewMode('all','目录检查')
 reviewDir={id:row.id,name:row.name}
 await pane('reviewPane')
}
let pickingReview=false
$('pickReview').onclick=()=>task(async()=>{
 pickingReview=true
 await pane('cloud')
 if(active==='cloud'&&config.account)feedback('进入目标文件夹后，点击「目录检查」即可选择。')
})
function chooseReviewDir(){
 pickingReview=false;resetReview();reviewDir=folder()
 return pane('reviewPane')
}
$('useCurrent').onclick=()=>task(chooseReviewDir)
$('inspectDir').onclick=()=>task(()=>pickingReview?chooseReviewDir():reviewFolder(folder()))
$('reviewStop').onclick=()=>{
 reviewEpoch++;reviewBusy=false;prepareReview()
 $('reviewStatus').textContent='已停止。未生成文件。'
}
$('reviewRun').onclick=async()=>{
 if(!reviewDir||reviewBusy)return
 const epoch=++reviewEpoch
 reviewBusy=true;report=null;prepareReview()
 $('reviewData').hidden=true;$('reviewStatus').textContent='正在读取目录…'
 try{
   let data=await call('review','POST',{cid:reviewDir.id,account:config.account,recursive:$('deep').checked})
   while(epoch===reviewEpoch&&!data.done){
     $('reviewStatus').textContent='已检查 '+data.scanned+' 个目录，发现 '+data.count+' 个文件 · 还有 '+data.pending+' 个目录待检查'
     await new Promise(resolve=>setTimeout(resolve,400))
     if(epoch!==reviewEpoch)return
     data=await call('review/'+data.token+'/next')
   }
   if(epoch!==reviewEpoch)return
   report=data
   const dup=report.rows.filter(r=>r.copies>1)
   const keys=new Set(dup.map(keyFor))
   const missing=report.rows.filter(r=>!r.sha1||r.size==null).length
   $('reviewStatus').textContent='已检查 '+data.scanned+' 个目录，发现 '+keys.size+' 组重复文件。跳过 '+data.skipped+' 个目录或异常条目，'+missing+' 个文件缺少查重信息。'
   const counts={all:data.count,video:data.rows.filter(r=>r.video).length,duplicate:dup.length,empty:data.empty.length}
   for(const el of $('reviewTypes').children)el.querySelector('b').textContent=counts[el.dataset.group]
   $('reviewData').hidden=false;switchGroup(initialGroup)
 }catch(e){if(epoch===reviewEpoch)$('reviewStatus').textContent=e.message}
 finally{if(epoch===reviewEpoch){reviewBusy=false;prepareReview()}}
}
function keyFor(row){return row.copies>1?row.sha1+':'+row.size:'id:'+row.id}
function switchGroup(type){
 group=type
 $('outerField').hidden=group!=='empty'
 $('shuffle').hidden=group==='empty'
 for(const el of $('reviewTypes').children)el.classList.toggle('on',el.dataset.group===type)
 for(const id of reviewFields){$(id).value='';$(id).hidden=group==='empty'&&id!=='reviewKeyword'}
 $('reviewSort').value=group==='duplicate'?'hash':'name'
 $('reviewSort').hidden=$('reviewExport').hidden=$('reviewPreview').hidden=group==='empty'
 $('reviewChoose').parentNode.hidden=group==='empty'
 $('reviewUnique').hidden=group!=='duplicate'
 filterReview()
}
for(const el of $('reviewTypes').children)el.onclick=()=>switchGroup(el.dataset.group)
$('reviewReset').onclick=()=>{$('outerOnly').checked=true;switchGroup(group)}
for(const id of [...reviewFields,'reviewSort','outerOnly'])$(id).oninput=filterReview
function filterReview(){
 if(!report)return
 reviewPage=0;chosenVideos.clear()
 const exts=$('reviewExt').value.toLowerCase().split(/[,，|\s]+/).filter(Boolean).map(s=>'.'+s.replace(/^\.+/,''))
 const q=$('reviewKeyword').value.trim().toLowerCase(), quality=$('reviewQuality').value
 const lo=Number($('reviewMin').value)*1048576,hi=Number($('reviewMax').value)*1048576
 results=(group==='empty'?report.empty:report.rows).filter(row=>{
   if(!row.path.toLowerCase().includes(q))return false
   if(row.folder)return !$('outerOnly').checked||row.outer
   if(group==='video'&&!row.video||group==='duplicate'&&row.copies<2)return false
   if(quality&&(!row.video||(row.quality||'未知')!==quality))return false
   if(exts.length&&!exts.some(ext=>row.name.toLowerCase().endsWith(ext)))return false
   return !(lo||hi)||row.size!=null&&row.size>=lo&&(!hi||row.size<=hi)
 })
 const order=$('reviewSort').value
 const collator=new Intl.Collator('zh-CN',{numeric:true})
 results.sort((a,b)=>{
   if(order==='hash'&&keyFor(a)!==keyFor(b))return keyFor(a)<keyFor(b)?-1:1
   if(order==='size'&&a.size!==b.size)return (b.size??-1)-(a.size??-1)
   if(['seconds','short'].includes(order)&&a.seconds!==b.seconds){
     if(!a.seconds||!b.seconds)return a.seconds?-1:1
     return order==='short'?a.seconds-b.seconds:b.seconds-a.seconds
   }
   return collator.compare(a.path,b.path)
 })
 renderReview()
}
function videoLength(n){
 if(!n)return '—'
 return [Math.floor(n/3600),Math.floor(n/60)%60,n%60].map(x=>String(x).padStart(2,'0')).join(':')
}
function selectionText(){
 $('reviewPreview').disabled=!chosenVideos.size
 $('reviewPreview').lastChild.textContent='预览 STRM · '+chosenVideos.size
 $('reviewClear').disabled=!chosenVideos.size
}
function renderReview(){
 const body=$('reviewRows');body.replaceChildren()
 const empty=group==='empty', dup=group==='duplicate'
 $('reviewNote').textContent=empty?'包含整棵子树都没有文件的目录。跳过的子目录按非空处理。点击路径打开，不会删除。':
 dup?'同一 SHA1 且大小相同的文件归为一组。「每组仅选一个」按当前排序选取每组首个视频。':
 '切换筛选或排序会清空勾选。导出包含全部筛选结果，STRM 仅处理勾选的视频。'
 $('reviewExport').disabled=!results.length
 $('shuffle').disabled=$('reviewChoose').disabled=$('reviewUnique').disabled=!results.some(row=>row.video)
 for(const row of results.slice(reviewPage*50,reviewPage*50+50)){
   const tr=body.insertRow(), control=tr.insertCell()
   if(row.video){
     const box=document.createElement('input')
     box.type='checkbox';box.checked=chosenVideos.has(row.id);box.setAttribute('aria-label',row.path)
     box.onchange=()=>{if(box.checked)chosenVideos.add(row.id);else chosenVideos.delete(row.id);selectionText()}
     control.append(box)
   }
   const name=tr.insertCell()
   if(!row.folder)name.dataset.meta=[sizeText(row.size),row.seconds?videoLength(row.seconds):'',row.quality].filter(Boolean).join(' · ')
   const title=empty&&row.path==='.'?reviewDir.name:row.path
   const item=link(title,()=>row.folder?goPlace({id:row.id,name:title}):showInfo(row))
   item.prepend(fileIcon(row));name.append(item)
   if(row.copies>1){
     const s=document.createElement('small')
     s.textContent='SHA1 '+row.sha1.slice(0,10)+'…';s.title=row.sha1;name.append(s)
   }
   tr.insertCell().textContent=sizeText(row.size)
   tr.insertCell().textContent=videoLength(row.seconds)
   tr.insertCell().textContent=row.quality||'—'
   const status=tr.insertCell()
   status.textContent=empty?'空目录':row.copies>1?row.copies+' 份相同':row.copies?'未重复':'信息不足'
   if(row.video){
     const play=link('播放',()=>startPlayer([row],{review:report.token}))
     status.append(play)
   }
   if(row.copies>1)status.className='copies'
 }
 if(!results.length){
   const cell=body.insertRow().insertCell();cell.colSpan=6;cell.className='empty';cell.textContent='没有符合条件的条目'
 }
 $('reviewPrev').disabled=reviewPage===0
 $('reviewNext').disabled=(reviewPage+1)*50>=results.length
 $('reviewCount').textContent='共 '+results.length+' 项 · 第 '+(reviewPage+1)+' / '+Math.max(1,Math.ceil(results.length/50))+' 页'
 selectionText()
}
$('reviewPrev').onclick=()=>{reviewPage--;renderReview()}
$('reviewNext').onclick=()=>{reviewPage++;renderReview()}
$('reviewClear').onclick=()=>{chosenVideos.clear();renderReview()}
function chooseVideos(unique){
 chosenVideos.clear()
 const seen=new Set()
 for(const row of results){
   if(!row.video||unique&&seen.has(keyFor(row)))continue
   chosenVideos.add(row.id);seen.add(keyFor(row))
 }
 renderReview()
}
$('reviewChoose').onclick=()=>chooseVideos(false)
$('reviewUnique').onclick=()=>chooseVideos(true)
$('reviewPreview').onclick=()=>{
 if(!report||busy||!chosenVideos.size)return
 const token=report.token, ids=[...chosenVideos]
 pane('desk')
 return act(async()=>{
   clearPlan()
   plan=await call('review/'+token+'/strm','POST',{ids})
   selected=new Set(plan.rows.filter(r=>r.action==='create').map(r=>r.target));tab(true)
   return '目录检查 · 可生成 '+selected.size+' 项，已登记 '+(plan.counts.tracked||0)+' 项，冲突 '+(plan.counts.conflict||0)+' 项，规则过滤 '+plan.filtered+' 项。'
 })
}
$('reviewExport').onclick=()=>{
 const quote=value=>{
   const s=String(value??'')
   return '"'+(/^\s*[=+@-]/.test(s)?"'":'')+s.replaceAll('"','""')+'"'
 }
 const csv=['相对路径,大小（字节）,SHA1,时长（秒）,画质',...results.map(row=>
   [row.path,row.size,row.sha1,row.seconds||'',row.quality].map(quote).join(','))]
 const url=URL.createObjectURL(new Blob(['\uFEFF',csv.join('\r\n')],{type:'text/csv;charset=utf-8'}))
 const a=document.createElement('a');a.href=url;a.download='Venus-'+reviewDir.id+'-SHA1.csv'
 a.click();setTimeout(()=>URL.revokeObjectURL(url),10000)
}

function updateDavFields(){
 const enabled=$('davOn').checked
 $('davFields').hidden=!enabled
 $('davKey').disabled=$('davCid').disabled=!enabled
 $('davKey').required=enabled&&!config.has_dav_key
 $('davWrite').disabled=!enabled||!$('writable').checked
 if($('davWrite').disabled)$('davWrite').checked=false
}
$('davOn').onchange=$('writable').onchange=updateDavFields
const localTime=seconds=>new Date(seconds*1000).toLocaleString('zh-CN',{hour12:false})
function runLabel(row){
 return row.error||('新增 '+row.written+' · 已登记 '+row.tracked+' · 冲突 '+row.conflicts+' · 过滤 '+row.filtered+' · 跳过 '+row.skipped+' · 失败 '+row.failed)
}
async function loadSchedule(){
 const status=await call('increment','GET')
 $('nextRun').textContent=status.running?'正在同步…':status.minutes?'每 '+status.minutes+' 分钟 · 下次 '+localTime(status.due):'未开启定时同步'
 $('logSummary').textContent=status.rows.length?'最近运行 · '+localTime(status.rows[0].at)+' · '+runLabel(status.rows[0]):'暂无同步记录'
 $('runList').replaceChildren()
 for(const row of status.rows){
   const item=document.createElement('div')
   item.textContent=localTime(row.at)+(row.manual?' · 手动 · ':' · 定时 · ')+runLabel(row)
   if(row.error||row.failed)item.className='warn'
   $('runList').append(item)
 }
}
$('scheduleEdit').onclick=()=>task(async()=>{
 await pane('settings');$('syncMinutes').focus()
})
$('increment').onclick=()=>{
 if(!confirm('立即按已保存的扫描设置生成全部新增 STRM？仅写入待刮削目录，不覆盖已有文件。'))return
 act(async()=>{
   clearPlan()
   try{return runLabel(await call('increment'))}finally{await loadSchedule()}
 })
}

let dragged=null
function drawTray(){
 const targets=$('sortTargets')
 targets.replaceChildren()
 const blocked=!config.writable||!!search||listing.account!==config.account
 $('sortHelp').textContent=!pins.length?'右键文件夹选「加入快捷整理」，或点星标添加目标目录。':
   blocked?'开启手动写入并退出搜索后，可使用快捷整理。':'拖放到常用目录，或勾选后点击目标。预览确认后才会移动。'
 for(const dir of pins){
   const btn=link(dir.name,()=>{
     if(!picks.size)throw Error('请先勾选要移动的文件或文件夹。')
     openChange('move',dir)
   })
   btn.prepend(icon('folder'));btn.title=dir.name+' · '+dir.id
   btn.disabled=blocked||dir.id===folder().id
   btn.ondragover=e=>{
     if(!dragged||btn.disabled)return
     e.preventDefault();e.dataTransfer.dropEffect='move';btn.classList.add('dropping')
   }
   btn.ondragleave=()=>btn.classList.remove('dropping')
   btn.ondrop=e=>{
     e.preventDefault();btn.classList.remove('dropping')
     if(btn.disabled||!dragged||dragged.list!==listing)return
     picks.clear();dragged.ids.forEach(id=>picks.add(id));dragged=null
     drawFiles();openChange('move',dir)
   }
   targets.append(btn)
 }
}
$('showSort').onclick=()=>{$('sortTray').hidden=!$('sortTray').hidden;drawTray()}
$('closeSort').onclick=()=>{$('sortTray').hidden=true}
function dragSource(tr,row){
 tr.draggable=!!config.writable&&!search
 tr.ondragstart=e=>{
   if(!tr.draggable||listing.account!==config.account){e.preventDefault();return}
   dragged={list:listing,ids:picks.has(row.id)?[...picks]:[row.id]}
   e.dataTransfer.effectAllowed='move';e.dataTransfer.setData('application/x-venus','move')
   if($('sortTray').hidden){$('sortTray').hidden=false;drawTray()}
 }
 tr.ondragend=()=>{dragged=null;document.querySelectorAll('.dropping').forEach(b=>b.classList.remove('dropping'))}
}
$('history').onclick=()=>task(async()=>{
 const records=await call('moves','GET')
 $('moveAlert').textContent=''
 $('moveList').replaceChildren()
 if(!records.length)$('moveList').textContent='还没有移动记录。'
 for(const row of records){
   const entry=document.createElement('div'), meta=document.createElement('small'), names=document.createElement('div'), b=document.createElement('button')
   meta.textContent=localTime(row.at)+' · '+row.origin+' · 目录 '+row.source+' → '+row.destination
   names.textContent=row.items.slice(0,3).map(x=>x.name).join('、')+'（共 '+row.items.length+' 项）'
   b.textContent={moved:'撤销移动',undone:'已提交撤销',superseded:'已再次移动'}[row.status]
   b.disabled=row.status!=='moved'||!config.writable
   b.onclick=async()=>{
     b.disabled=true;$('moveAlert').textContent='正在核对目录…'
     try{
       const reverse=await call('moves/'+row.id+'/undo')
       $('moveHistory').close()
       openChange('move',null,reverse)
     }catch(e){$('moveAlert').textContent=e.message}
     finally{b.disabled=false}
   }
   entry.append(meta,names,b);$('moveList').append(entry)
 }
 if(!config.writable)$('moveAlert').textContent='撤销需要先在系统设置中允许手动写入。'
 $('moveHistory').showModal()
})
$('closeHistory').onclick=()=>$('moveHistory').close()
