'use strict'
const downloadAutomation=(()=>{
 let archive='',history=[],busy=false
 const note=$('autoMessage'),log=$('sortHistory')
 const labels={waiting:'跟踪中',ready:'待整理',review:'待确认',done:'已处理',skipped:'已跳过',uncertain:'待核对',failed:'失败'}
 const dir=(id,name)=>{archive=id||'';$('archiveDir').replaceChildren(icon('folder'),archive?(name||'目录')+' · '+archive:'原地改名')}
 const controls=()=>{
   const writable=!!config.account&&config.writable
   $('sortFields').hidden=$('sortPolicy').value==='off'
   $('hookCustom').disabled=!$('hookOn').checked||busy
   $('hookOn').disabled=!config.automation?.has_token||!writable||busy
   $('hookGenerate').disabled=$('saveAuto').disabled=$('sortPolicy').disabled=!writable||busy
   $('hookRevoke').disabled=busy
   $('hookRevoke').hidden=!config.automation?.has_token
   $('hookGenerate').textContent=config.automation?.has_token?'重新生成令牌':'生成令牌'
   $('hookState').textContent=config.automation?.hook?'已启用':config.automation?.has_token?'令牌已生成，接入未启用':'未启用'
   $('hookExample').textContent='POST '+location.origin+'/webhook/offline\nAuthorization: Bearer <独立令牌>\nContent-Type: application/json\n\n'+
     JSON.stringify({request_id:'demo-001',urls:['https://example.org/sample.zip'],...($('hookCustom').checked?{save_dir_id:'123'}:{})},null,2)+
     '\n\nGET /webhook/offline?request_id=demo-001\nGET /webhook/offline  （配额）\n查询时请使用相同的 Authorization 请求头。'
 }
 function hide(){
   $('hookSecret').hidden=true;$('hookValue').type='password';$('hookValue').value='';$('hookCopy').textContent='复制令牌'
 }
 function reset(){
   hide();history=[];$('sortLog').replaceChildren()
   if(log.open)log.close()
 }
 function fill(){
   hide()
   const rules=config.automation||{}
   $('dlLog').disabled=!config.account
   $('sortPolicy').value=rules.mode||'off'
   dir(rules.archive,rules.archive_name)
   $('sortTemplate').value=rules.template||'{name}'
   $('sortMin').value=rules.minimum||0
   $('sortExt').value=rules.extensions||''
   $('hookOn').checked=!!rules.hook
   $('hookCustom').checked=!!rules.custom_dir
   note.textContent=config.writable?'':'请先扫码连接 115 并开启手动写入。'
   controls()
 }
 $('archiveDir').onclick=()=>offline.chooseFolder(row=>dir(row.cid,row.name),true)
 for(const key of ['sortPolicy','hookOn','hookCustom'])$(key).onchange=controls
 async function update(action){
   if(busy)return
   busy=true;controls();note.textContent='正在处理…'
   const account=config.account
   try{
     if(action==='save'){
       const mode=$('sortPolicy').value
       const minimum=$('sortMin')
       if(mode!=='off'&&!minimum.reportValidity())throw Error('请检查最小文件大小。')
       if(mode==='auto'&&!confirm('下载完成后将自动移动或改名，无需逐项确认。确定保存？')){note.textContent='未保存。';return}
       const rules=await call('offline/rules','PUT',{account,mode,archive,template:$('sortTemplate').value.trim()||'{name}',
          extensions:$('sortExt').value,minimum:Number(minimum.value),hook:$('hookOn').checked,custom_dir:$('hookCustom').checked})
       if(config.account!==account)return
       config.automation=rules
       note.textContent='设置已保存。新任务将使用这些规则。'
     }else{
       if(config.automation?.has_token&&!confirm('旧令牌会立即失效并停用接入，确定继续？')){note.textContent='未更改令牌。';return}
       hide()
       const data=await call('offline/token','POST',{account,action})
       if(config.account!==account)return
       config.automation=data.settings;$('hookOn').checked=false
       if(data.token&&active==='settings'){
         $('hookValue').value=data.token;$('hookSecret').hidden=false
         note.textContent='请先复制令牌，再勾选启用并保存。'
       }else note.textContent='已撤销令牌。'
     }
   }catch(e){note.textContent=e.message}
   finally{busy=false;controls()}
 }
 $('hookGenerate').onclick=()=>update('rotate')
 $('hookRevoke').onclick=()=>update('revoke')
 $('saveAuto').onclick=()=>update('save')
 $('hookHide').onclick=hide
 $('hookCopy').onclick=async()=>{
   try{await navigator.clipboard.writeText($('hookValue').value);$('hookCopy').textContent='已复制'}
   catch{$('hookValue').type='text';$('hookValue').select();$('hookCopy').textContent='请手动复制'}
 }
 function render(){
   const area=$('sortLog'),filter=$('historyFilter').value
   area.replaceChildren()
   for(const row of history){
     const group={uncertain:'failed',ready:'waiting'}[row.state]||row.state
     if(filter&&filter!==group)continue
     const entry=document.createElement('div'),meta=document.createElement('small'),title=document.createElement('b')
     const detail=document.createElement('p'),buttons=document.createElement('div')
     buttons.className='right'
     meta.textContent=localTime(row.at)+' · '+(row.source?'Webhook / '+row.source:'网页')+' · '+labels[row.state]+(row.state==='waiting'?' '+Math.round(row.percent||0)+'%':'')
     title.textContent=(row.name||row.hash||'第 '+row.line+' 行')+(row.after&&row.after!==row.name?' → '+row.after:'')
     const destination=row.destination!==row.cid&&row.rules?.archive_name?row.rules.archive_name+'（'+row.destination+'）':row.destination
     detail.textContent=(row.destination?'目录 '+row.cid+(row.destination===row.cid?' 原地改名':' → '+destination)+' · ':'')+row.note
     for(const [action,label] of [['apply','确认整理'],['skip','跳过']]){
       if(!config.writable||!['review','ready','waiting'].includes(row.state)||action==='apply'&&row.state!=='review')continue
       const b=document.createElement('button');b.textContent=label
       b.onclick=()=>{if(confirm('确认'+label+'「'+(row.name||row.hash)+'」？'))load(action,row.id)}
       buttons.append(b)
     }
     entry.append(meta,title,detail,buttons);area.append(entry)
   }
   if(!area.childElementCount)area.textContent='暂无匹配的记录。开启整理后，新提交的任务会在这里显示。'
 }
 async function load(action='',id=''){
   const account=config.account
   $('sortNote').textContent='正在读取记录…'
   $('sortLog').inert=true;$('sortReload').disabled=$('sortCheck').disabled=true
   try{
     const data=action?await call('offline/history','POST',{action,id,account}):
       await call('offline/history?'+new URLSearchParams({account}),'GET')
     if(!log.open||config.account!==account)return
     history=data.rows||[]
     $('sortNote').textContent=data.error||(data.checked?'最近检查 '+localTime(data.checked)+' · ':'')+'每 30 秒检查一页，单次最多整理一个结果。'
     render()
   }catch(e){$('sortNote').textContent=e.message}
   finally{$('sortLog').inert=false;$('sortReload').disabled=false;$('sortCheck').disabled=!config.writable}
 }
 $('dlLog').onclick=()=>{
   if(!config.account)return feedback('请先扫码连接 115。')
   $('sortLog').replaceChildren();$('historyFilter').value='';log.showModal();load()
 }
 $('sortClose').onclick=()=>log.close()
 $('sortReload').onclick=()=>load()
 $('sortCheck').onclick=()=>load('check')
 $('historyFilter').onchange=render
 return {fill,reset,hide}
})()
