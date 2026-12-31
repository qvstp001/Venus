'use strict'

// Local preferences never contain account information, filenames or server settings.
const preferences=[...$('preferences').querySelectorAll('input,select')]
const readPref=el=>el.type==='checkbox'?el.checked:el.value
const defaults=new Map(preferences.map(el=>[el,readPref(el)]))
function restorePref(el,value){
 if(el.type==='checkbox')el.checked=value===true
 else if([...el.options].some(o=>o.value===value))el.value=value
}
function savedJSON(key,fallback){
 try{return JSON.parse(localStorage.getItem('venus.'+key))??fallback}
 catch{return fallback}
}
function saveOrder(){
 if(!$('rememberOrder').checked){localStorage.removeItem('venus.order');return}
 const {sort,asc,first,limit}=view
 if(sort)localStorage.setItem('venus.order',JSON.stringify({sort,asc,first,limit}))
}
const darkMode=matchMedia('(prefers-color-scheme: dark)')
let lastUse=Date.now()
function applyPreferences(){
 const theme=$('theme').value
 document.documentElement.classList.toggle('dark',theme==='dark'||theme==='auto'&&darkMode.matches)
 $('fileTable').dataset.size=$('gridSize').value
}
function persistPreferences(){
 localStorage.setItem('venus.prefs',JSON.stringify(Object.fromEntries(preferences.map(el=>[el.id,readPref(el)]))))
 applyPreferences();saveOrder()
}
const saved=savedJSON('prefs',{})
for(const el of preferences){
 if(Object.hasOwn(saved,el.id))restorePref(el,saved[el.id])
 el.onchange=persistPreferences
}
if($('rememberOrder').checked){
 const order=savedJSON('order',{})
 restorePref($('sort'),order.sort)
 restorePref($('perPage'),String(order.limit))
 $('direction').value=order.asc===false?'desc':'asc'
 $('foldersFirst').checked=order.first!==false
}
applyPreferences()
darkMode.onchange=applyPreferences
$('resetPreferences').onclick=()=>{
 for(const [el,value] of defaults)restorePref(el,value)
 persistPreferences()
 feedback('已恢复本浏览器的外观、安全和文件显示偏好。')
}
function checkIdle(){
 const minutes=Number($('idleLock').value)
 if(!$('screenVideo').paused&&!$('screenVideo').ended)lastUse=Date.now()
 if(auth&&minutes&&Date.now()-lastUse>=minutes*60000){
   $('lock').click();return true
 }
 return false
}
for(const event of ['pointerdown','pointermove','keydown','wheel','touchstart']){
 document.addEventListener(event,()=>{if(!checkIdle())lastUse=Date.now()},{passive:true})
}
document.addEventListener('visibilitychange',checkIdle)
$('screenVideo').addEventListener('pause',()=>{lastUse=Date.now()})
setInterval(checkIdle,10000)

function settingsCategory(category,query=''){
 if(category)$('settingsSearch').value=''
 for(const btn of $('settingTabs').children){
   const selected=btn.dataset.category===category
   btn.classList.toggle('on',selected);btn.setAttribute('aria-pressed',selected)
 }
 const text=query.trim().toLowerCase()
 for(const section of document.querySelectorAll('#settings [data-section]')){
   const title=section.querySelector('h2').textContent.toLowerCase()
   const labels=[...section.querySelectorAll('label,small')].filter(el=>!el.closest('#libraryPicker'))
   section.hidden=text?!title.includes(text)&&!labels.some(el=>el.textContent.toLowerCase().includes(text)):
     section.dataset.section!==category
 }
 const groups=['options','preferences','dlPrefs','proxyPrefs']
 for(const id of groups)$(id).hidden=!$(id).querySelector('article:not([hidden])')
 $('noSettings').hidden=groups.some(id=>!$(id).hidden)
}
for(const btn of $('settingTabs').children)btn.onclick=()=>settingsCategory(btn.dataset.category)
$('settingsSearch').oninput=e=>settingsCategory(e.target.value.trim()?'':'source',e.target.value)
$('options').addEventListener('invalid',e=>{
 const section=e.target.closest('article')
 if(section.hidden)settingsCategory(section.dataset.section)
},true)

const toolList=[
 ['downloads','云下载','服务','download','批量提交离线链接，查看任务进度、保存目录和本月配额。'],
 ['random','随机播放视频','媒体','play','按路径、画质和大小筛选，随机播放检查结果中的视频。','video'],
 ['duplicate','文件夹排重','文件夹','copy','按 SHA1 和大小分组，找出重复文件并选取每组首个视频。','duplicate'],
 ['empty','空文件夹检查','文件夹','folder','查找整棵子树为空的目录，可只看最外层。','empty'],
 ['csv','SHA1 清单','文件夹','list','筛选文件并导出包含大小、时长和画质的 CSV。','all'],
 ['strm','STRM 生成','媒体','layers','扫描来源，预览新增链接并跟踪入库任务。'],
 ['sync','定时增量同步','服务','clock','配置同步间隔、文件后缀、大小和排除目录。'],
 ['dav','WebDAV 管理','服务','drive','配置挂载目录、独立口令和客户端写入权限。'],
 ['media','媒体库连接','服务','settings','连接 MDC-NG 与 Emby，检查刮削和入库配置。'],
 ['proxy','Emby 302 反代','服务','layers','设置播放器入口、115 路径映射和原画直链缓存。'],
 ['undo','移动记录','文件夹','move','查看最近 50 批记录，预览并确认撤销移动。']
]
let toolGroup='全部'
const clipPins=savedJSON('toolPins',[])
const toolPins=new Set(toolList.map(t=>t[0]).filter(id=>Array.isArray(clipPins)&&clipPins.includes(id)))
async function openTool([key,title,,,,type]){
 if(type){
   reviewMode(type,title)
   await pane('reviewPane')
   if(!config.account)feedback('请先在「全部文件」扫码连接 115，再选择要检查的目录。')
   else if(reviewDir&&!report&&!reviewBusy)$('reviewStatus').textContent='确认上方目录后点击「开始检查」。'+(key==='random'?'检查结束后可筛选并随机播放。':'')
   return
 }
 if(key==='downloads')return pane('downloads')
 if(key==='strm')return pane('desk')
 if(key==='undo'){
   await pane('cloud')
   if(active!=='cloud')return
   if(config.account)$('history').click()
   else feedback('请先扫码连接 115，再查看移动记录。')
   return
 }
 await pane('settings')
 if(active==='settings')settingsCategory(key==='sync'?'source':key)
}
function drawTools(){
 const grid=$('toolGrid'),shortcuts=$('toolPins'),q=$('toolSearch').value.trim().toLowerCase()
 grid.replaceChildren();shortcuts.replaceChildren()
 for(const tool of toolList){
   const [key,title,category,symbol,description]=tool,fixed=toolPins.has(key)
   if(fixed){
     const item=link(title,()=>openTool(tool))
     item.prepend(icon(symbol));shortcuts.append(item)
   }
   if(toolGroup!=='全部'&&!(toolGroup==='已固定'?fixed:category===toolGroup))continue
   if(![title,category,description].join(' ').toLowerCase().includes(q))continue
   const card=document.createElement('article'),open=link('',()=>openTool(tool))
   const heading=document.createElement('b'),note=document.createElement('small')
   heading.textContent=title;note.textContent=description
   open.append(icon(symbol),heading,note);open.setAttribute('aria-label','打开'+title)
   const pin=link('',()=>{
     if(fixed)toolPins.delete(key);else toolPins.add(key)
     localStorage.setItem('venus.toolPins',JSON.stringify([...toolPins]))
     drawTools()
   })
   pin.title=(fixed?'取消固定':'固定到侧栏')+' · '+title
   pin.setAttribute('aria-label',pin.title);pin.setAttribute('aria-pressed',fixed)
   pin.append(icon('pin'));card.dataset.category=category;card.append(open,pin);grid.append(card)
 }
 $('noTools').hidden=!!grid.childElementCount
 $('noTools').textContent=toolGroup==='已固定'&&!toolPins.size?'点击工具右上角的图钉，将常用工具固定到侧栏。':'没有匹配的工具。'
}
for(const btn of $('toolTabs').children)btn.onclick=()=>{
 toolGroup=btn.textContent
 for(const tab of $('toolTabs').children)tab.classList.toggle('on',tab===btn)
 drawTools()
}
$('toolSearch').oninput=drawTools
drawTools()

// Only request a fresh playback URL after the user starts or retries a video.
const player=$('player'),video=$('screenVideo')
let playRevision=0
function stopVideo(){
 playRevision++;video.onerror=video.onplaying=null
 video.pause();video.removeAttribute('src');video.load()
}
player.onclose=()=>{
 stopVideo()
 $('shuffleNext').onclick=$('retryPlay').onclick=null
 $('nowPlaying').textContent=''
}
$('closePlayer').onclick=()=>player.close()
function playFile(row){startPlayer([row],{query:view})}
$('shuffle').onclick=()=>startPlayer(results.filter(row=>row.video),{review:report.token})
function startPlayer(rows,source){
 if(!rows.length)return
 const account=config.account
 let queue=[],current
 player.showModal()
 $('shuffleNext').hidden=rows.length<2
 async function load(){
   stopVideo()
   const revision=playRevision
   const message=$('playerStatus')
   $('nowPlaying').textContent=current.path||current.name
   message.textContent='正在获取原画地址…'
   $('retryPlay').disabled=true
   try{
     const data=await call('files/play','POST',{account,id:current.id,...source})
     if(revision!==playRevision||!player.open)return
     video.onerror=()=>{message.textContent='无法播放，请检查浏览器格式支持或重试获取直链。'}
     video.onplaying=()=>{message.textContent=[current.quality,sizeText(current.size)].filter(Boolean).join(' · ')}
     message.textContent='加载中，如未自动开始请点击播放。'
     video.src=data.url
     $('retryPlay').disabled=false
     await video.play()
   }catch(e){
     if(revision===playRevision&&!video.error)message.textContent=e.name==='NotAllowedError'?'请点击视频播放。':e.message
   }finally{if(revision===playRevision)$('retryPlay').disabled=false}
 }
 function next(){
   if(!queue.length)queue=rows.slice()
   let index=Math.floor(Math.random()*queue.length)
   if(queue.length>1&&queue[index]===current)index=(index+1)%queue.length
   current=queue.splice(index,1)[0];load()
 }
 $('shuffleNext').onclick=next;$('retryPlay').onclick=load;next()
}
