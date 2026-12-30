'use strict'
const offline=(()=>{
 const dialog=$('dlDialog'),picker=$('dlFolders'),input=$('dlLinks')
 const defaultDir={cid:'',name:'115 默认离线目录'}
 const states={waiting:'排队中',running:'下载中',done:'已完成',failed:'已失败',paused:'已暂停',unknown:'状态未知'}
 const actions={pause:'暂停',resume:'继续',retry:'重试',remove:'移除'}
 let timer,revision=0,folderRevision=0,page=1,pages=1,filter='all',rows=[],loading=false,scanning=false
 let target,preview=null,phase='edit',pending=false,quota=null,total=0
 const dirText=dir=>dir.name+(dir.cid?' · '+dir.cid:'')
 const savedDir=()=>config.offline_dir?.name?config.offline_dir:defaultDir
 const interval=$('dlInterval')
 restorePref(interval,localStorage.getItem('venus.dlInterval'))
 interval.onchange=()=>localStorage.setItem('venus.dlInterval',interval.value)
 function settings(){
   downloadAutomation.fill()
   $('dlPrefDir').replaceChildren(icon('folder'),config.account?dirText(savedDir()):'请先扫码登录 115')
   $('dlPrefDir').disabled=!config.account
   $('dlPrefNote').textContent=''
 }
 function leave(){
   clearTimeout(timer);revision++;loading=false;scanning=false
 }
 function reset(){
   downloadAutomation.reset()
   leave();folderRevision++;page=pages=1;filter='all';rows=[];quota=null
   $('dlRows').replaceChildren();$('dlSearch').value='';$('dlStatus').textContent=''
   if(dialog.open)dialog.close()
   if(picker.open)picker.close()
   input.value='';preview=null;target=null
 }
 function enter(){
   const logged=!!config.account
   $('dlLog').disabled=!logged
   $('dlIntro').hidden=logged;$('dlPanel').hidden=!logged;$('dlAdd').disabled=!logged||!config.writable
   if(!logged)return
   $('dlDefault').textContent=dirText(savedDir())
   $('dlEnable').hidden=config.writable
   $('dlAccess').textContent=config.writable?'允许手动操作':'当前只读'
   return refreshList(true)
 }
 function schedule(){
   clearTimeout(timer)
   if(active!=='downloads'||document.hidden||!config?.account||!Number(interval.value))return
   timer=setTimeout(()=>{
     if(document.querySelector('dialog[open]')||loading)schedule()
     else refreshList(false)
   },Number(interval.value)*1000)
 }
 document.addEventListener('visibilitychange',schedule)
 function buttons(){
   $('dlRefresh').disabled=loading
   $('dlSearch').disabled=scanning
   $('dlFind').disabled=loading&&!scanning
   $('dlFind').textContent=scanning?'停止查找':'跨页查找'
   $('dlPrev').disabled=loading||page<=1
   $('dlNext').disabled=loading||page>=pages
   for(const btn of $('dlTabs').children){
     btn.classList.toggle('on',filter===btn.dataset.filter)
     btn.setAttribute('aria-pressed',filter===btn.dataset.filter)
     btn.disabled=loading
   }
 }
 async function refreshList(withQuota=false,message=''){
   if(active!=='downloads'||!config.account)return
   leave()
   const n=revision,account=config.account
   loading=true;buttons()
   $('dlStatus').textContent=message||'正在读取云下载任务…'
   try{
     const data=await call('offline?'+new URLSearchParams({account,page,status:filter,quota:withQuota}),'GET')
     if(n!==revision||account!==config.account)return
     if(data.account!==account)throw Error('账号已更换，请重新打开云下载。')
     pages=data.pages
     if(page>pages){page=pages;return refreshList(withQuota,message)}
     rows=data.rows;total=data.total
     if(withQuota||data.left!=null)quota={left:data.left,limit:data.limit??quota?.limit}
     $('dlQuota').textContent=(quota?.left??'—')+' / '+(quota?.limit??'—')
     render()
     $('dlStatus').textContent=message||'已更新于 '+new Date().toLocaleTimeString('zh-CN',{hour12:false})
   }catch(e){
     if(n!==revision)return
     $('dlStatus').textContent=[message,e.message,'请手动刷新。'].filter(Boolean).join(' ')
     if(!quota)$('dlQuota').textContent='暂不可用'
     rows=[];total=0;$('dlRows').replaceChildren();$('dlCount').textContent=''
     return
   }finally{if(n===revision){loading=false;buttons()}}
   schedule()
 }
 function render(){
   const body=$('dlRows'),q=$('dlSearch').value.trim().toLowerCase()
   body.replaceChildren()
   $('dlFind').hidden=!q||pages<=1
   const visible=rows.filter(row=>matches(row,q))
   for(const row of visible){
     const entry=document.createElement('article'),name=document.createElement('div'),meta=document.createElement('small')
     const title=document.createElement('b'),status=document.createElement('div'),ops=document.createElement('div')
     title.textContent=row.name
     meta.textContent=[sizeText(row.size),row.at?localTime(row.at):'',row.status==='running'&&row.rate?sizeText(row.rate)+'/s':''].filter(Boolean).join(' · ')
     name.append(title,meta)
     status.className='dlProgress '+row.status
     status.textContent=states[row.status]+(['running','paused'].includes(row.status)?' · '+Number(row.percent.toFixed(1))+'%':'')
     const progress=document.createElement('progress')
     progress.max=100;progress.value=row.percent;progress.setAttribute('aria-label',row.name+' 的进度')
     status.append(progress)
     ops.className='right'
     if(row.cid)ops.append(link('打开目录',()=>row.cid==='0'?goRoot():goPlace({id:row.cid,name:'目录 '+row.cid})))
     if(row.hash&&config.writable){
       const op={waiting:'pause',running:'pause',paused:'resume',failed:'retry'}[row.status]
       if(op)ops.append(link(actions[op],()=>change(row,op)))
       ops.append(link('移除',()=>change(row,'remove')))
     }
     entry.append(name,status,ops);body.append(entry)
   }
   if(!visible.length){
     const empty=document.createElement('div')
     empty.className='empty';empty.textContent=q?'本页没有匹配的任务':'暂无'+(filter==='all'?'':states[filter])+'任务'
     body.append(empty)
   }
   $('dlCount').textContent=(q?'本页匹配 '+visible.length+' 项 · ':'')+'共 '+total+' 项 · 第 '+page+' / '+pages+' 页'
 }
 function matches(row,q){return row.name.toLowerCase().includes(q)||row.hash.toLowerCase().includes(q)}
 $('dlFind').onclick=async()=>{
   if(scanning){
     leave();buttons();schedule();$('dlStatus').textContent='已停止查找。';return
   }
   const q=$('dlSearch').value.trim().toLowerCase()
   if(loading||!q||pages<=1)return
   leave()
   const n=revision,account=config.account,last=pages
   loading=scanning=true;buttons()
   try{
     for(let i=1;i<last;i++){
       const next=(page+i-1)%last+1
       $('dlStatus').textContent='正在查找第 '+next+' / '+last+' 页…'
       if(i>1)await new Promise(resolve=>setTimeout(resolve,850))
       if(n!==revision||document.hidden)return
       const data=await call('offline?'+new URLSearchParams({account,page:next,status:filter}),'GET')
       if(n!==revision)return
       if(data.account!==account||data.pages!==last)throw Error('账号或任务页数已变化，请刷新。')
       if(data.rows.some(row=>matches(row,q))){
         page=next;total=data.total;rows=data.rows;render()
         $('dlStatus').textContent='已定位到第 '+page+' 页，可继续跨页查找。'
         return
       }
     }
     $('dlStatus').textContent='其余页面没有匹配的任务。'
   }catch(e){if(n===revision)$('dlStatus').textContent=e.message}
   finally{if(n===revision){loading=scanning=false;buttons();schedule()}}
 }
 $('dlSearch').onkeydown=e=>{if(e.key==='Enter'&&!$('dlFind').hidden)$('dlFind').click()}
 async function goRoot(){await pane('cloud',false);if(config.account)await navigate([rootFolder])}
 async function change(row,action){
   if(loading||!rows.includes(row))return
   const note=action==='remove'?'移除后将取消未完成的下载或移除记录，保留已下载文件。':action==='retry'?'重新提交可能会消耗配额。':''
   if(!confirm('确认'+actions[action]+'「'+row.name+'」？\n'+note))return
   leave()
   const n=revision
   loading=true;buttons();$('dlStatus').textContent='正在提交…'
   try{
     await call('offline/action','POST',{account:config.account,hash:row.hash,action})
     if(n===revision)await refreshList(true,'已提交'+actions[action]+'请求。')
   }catch(e){
     if(n===revision){loading=false;buttons();$('dlStatus').textContent=e.message+' 请刷新核对。'}
   }
 }
 for(const btn of $('dlTabs').children)btn.onclick=()=>{
   filter=btn.dataset.filter;page=1;rows=[];$('dlRows').replaceChildren()
   refreshList()
 }
 $('dlPrev').onclick=()=>{page--;refreshList()}
 $('dlNext').onclick=()=>{page++;refreshList()}
 $('dlRefresh').onclick=()=>refreshList(true)
 $('dlSearch').oninput=render
 $('dlGo').onclick=()=>task(()=>pane('downloads'))
 $('dlLogin').onclick=()=>$('sign115').click()
 $('dlSettings').onclick=()=>task(async()=>{await pane('settings');settingsCategory('offline')})
 $('dlEnable').onclick=()=>task(async()=>{
   await pane('settings');settingsCategory('source')
   $('writable').focus();feedback('勾选「允许手动修改 115 网盘」并保存，即可创建和管理云下载。')
 })
 function chooseFolder(callback,archive=false){
   const account=config.account,area=$('dlDirs'),path=$('dlPath'),places=$('dlPlaces')
   const choose=dir=>{picker.close();folderRevision++;return callback(dir)}
   const shortcut=dir=>link(dir.name,()=>choose(dir))
   places.replaceChildren(shortcut(archive?{cid:'',name:'原地改名'}:defaultDir),shortcut({cid:'0',name:'根目录'}))
   if(folder().id!=='0')places.append(shortcut({cid:folder().id,name:'当前目录 · '+folder().name}))
   const root={id:'0',name:'根目录'}
   async function load(dirs,start=0){
     const seq=++folderRevision,current=dirs.at(-1)
     area.textContent='正在读取目录…'
     $('dlChoose').disabled=$('dlBefore').disabled=$('dlAfter').disabled=true
     path.replaceChildren()
     dirs.forEach((dir,i)=>{if(i)path.append('/');path.append(link(dir.name,()=>load(dirs.slice(0,i+1))))})
     try{
       const data=await call('files?'+new URLSearchParams({cid:current.id,kind:'folder',offset:start,limit:50}),'GET')
       if(seq!==folderRevision||!picker.open)return
       if(data.account!==account)throw Error('账号已更换，请刷新。')
       area.replaceChildren()
       for(const row of data.rows.filter(r=>r.folder)){
         const btn=link(row.name,()=>load([...dirs,row]))
         btn.prepend(icon('folder'));area.append(btn)
       }
       if(!area.childElementCount)area.textContent='本页没有子目录'
       $('dlChoose').disabled=false
       $('dlChoose').onclick=()=>task(()=>choose({cid:current.id,name:current.name}))
       $('dlBefore').disabled=!start;$('dlBefore').onclick=()=>load(dirs,start-50)
       $('dlAfter').disabled=start+data.rows.length>=data.total||!data.rows.length
       $('dlAfter').onclick=()=>load(dirs,start+50)
     }catch(e){if(seq===folderRevision)area.textContent=e.message}
   }
   picker.showModal();load([root])
 }
 $('dlCancelFolder').onclick=()=>picker.close()
 $('dlDefault').onclick=$('dlPrefDir').onclick=()=>chooseFolder(async dir=>{
   const account=config.account
   const result=await call('offline/default','PUT',{account,cid:dir.cid})
   if(config.account!==account)return
   config.offline_dir=result;settings()
   $('dlDefault').textContent=dirText(result)
   $('dlPrefNote').textContent='默认保存目录已更新。'
 })
 function showTarget(){$('dlTarget').replaceChildren(icon('folder'),dirText(target))}
 function mode(next){
   phase=next
   $('dlDraft').hidden=next!=='edit';$('dlReview').hidden=next==='edit'
   $('dlEdit').hidden=next!=='preview'
   $('dlSubmit').textContent={edit:'预览任务',preview:'确认提交到 115',done:'完成'}[next]
   $('dlHeading').textContent={edit:'添加云下载',preview:'核对任务',done:'提交结果'}[next]
   $('dlNote').textContent=''
   $('dlSummary').textContent=quota?.left!=null?'剩余配额 '+quota.left+' 个':''
 }
 function create(dir){
   if(!config.account)return $('sign115').click()
   if(!config.writable){
     return task(async()=>{await pane('downloads');feedback('当前只读。开启手动写入后才可添加任务。')})
   }
   target=dir?{cid:dir.id,name:dir.id==='0'?'根目录':dir.name}:savedDir()
   preview=null;showTarget();mode('edit');dialog.showModal();input.focus()
 }
 $('dlAdd').onclick=()=>create()
 $('addHere').onclick=()=>create(folder())
 $('dlTarget').onclick=()=>chooseFolder(dir=>{target=dir;showTarget()})
 $('dlClose').onclick=()=>dialog.close()
 dialog.oncancel=e=>{if(pending)e.preventDefault()}
 dialog.onclose=()=>{
   selection.reset()
   input.value='';preview=null;$('dlReview').replaceChildren()
   if(phase==='done')task(async()=>{
     filter='all';page=1;$('dlSearch').value=''
     if(active==='downloads')await refreshList(true)
     else await pane('downloads')
   })
 }
 $('dlEdit').onclick=()=>{preview=null;mode('edit')}
 function lock(value){
   pending=value
   for(const el of dialog.querySelectorAll('button:not(#seedBox button),textarea'))el.disabled=value
   $('seedBox').inert=value
 }
 $('dlSubmit').onclick=async()=>{
   if(pending)return
   if(phase==='done'){dialog.close();return}
   if(phase==='edit'&&!input.hidden&&!input.value.trim()){$('dlNote').textContent='请先填写下载链接。';input.focus();return}
   const area=$('dlReview'),account=config.account
   lock(true)
   try{
     if(phase==='edit'){
       $('dlNote').textContent='正在检查链接和目录…'
       const seed=selection.draft()
       preview=await call('offline/preview','POST',{account,cid:target.cid,...(seed||{text:input.value})})
       mode('preview')
       const title=document.createElement('b')
       title.textContent='保存到 '+dirText(preview.target)
       const lines=input.value.split(/\r\n|\n|\r/)
       area.replaceChildren(title)
       if(seed)selection.preview(area)
       else for(const row of preview.rows){
         const entry=document.createElement('div')
         entry.textContent='第 '+row.line+' 行 · '+row.kind.toUpperCase()+' · '+lines[row.line-1].trim()
         area.append(entry)
       }
       $('dlNote').textContent='将向 115 提交 '+preview.rows.length+' 个任务，合并重复链接 '+preview.duplicates+' 条。可能消耗账号配额。预览有效期 2 分钟。'+(seed?' 不支持选片时不会改为整包下载。':'')
     }else{
       $('dlNote').textContent='正在提交，请勿重复操作…'
       const data=await call('offline/confirm','POST',{account,token:preview.token})
       mode('done');area.replaceChildren()
       const failed=[]
       for(const row of data.rows){
         const entry=document.createElement('div')
         entry.textContent='第 '+row.line+' 行 · '+row.note
         entry.className=row.status;area.append(entry)
         if(row.status==='failed')failed.push(row.line)
       }
       const count=data.rows.filter(r=>r.status==='accepted').length
       $('dlNote').textContent='已受理 '+count+' 项，未受理 '+failed.length+' 项，待核对 '+(data.rows.length-count-failed.length)+' 项。请以 115 任务列表为准。'
       $('dlSummary').textContent=''
       if(failed.length&&!preview.wanted){
         const lines=input.value.split(/\r\n|\n|\r/)
         const copy=link('复制未受理的链接',async()=>{
           try{await navigator.clipboard.writeText(failed.map(n=>lines[n-1]).join('\n'));copy.textContent='已复制'}
           catch{copy.textContent='无法访问剪贴板'}
         })
         area.append(copy)
       }
     }
   }catch(e){
     if(phase==='preview'){mode('edit');preview=null}
     $('dlNote').textContent=e.message
   }finally{lock(false)}
 }
 function appendLinks(text){
   if(!dialog.open||phase!=='edit'||pending)return
   input.value=[input.value.trim(),text.trim()].filter(Boolean).join('\n')
   input.focus()
 }
 $('dlPaste').onclick=async()=>{
   try{appendLinks(await navigator.clipboard.readText())}
   catch{$('dlNote').textContent='无法读取剪贴板，请在输入框中手动粘贴。'}
 }
 return {enter,leave,reset,settings,create,chooseFolder}
})()
