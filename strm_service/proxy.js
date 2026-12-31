'use strict'
const proxyPage=(()=>{
 const route='emby-proxy', form=$('proxyPrefs')
 const message=(text='',warn=false)=>{
   $('pxNote').textContent=text
   $('pxNote').className=warn?'warn':''
 }
 function mapping({prefix='',cid=''}={}){
   const row=document.createElement('div')
   row.className='pxRow'
   row.innerHTML='<label>Emby 目录<input required maxlength="512" placeholder="/movies"></label><label>115 文件夹 ID<input required inputmode="numeric" pattern="0|[1-9][0-9]{0,19}" placeholder="例如 12345"></label><button type="button">移除</button>'
   const inputs=row.querySelectorAll('input')
   inputs[0].value=prefix;inputs[1].value=cid
   row.querySelector('button').onclick=()=>row.remove()
   $('pxRows').append(row)
   return inputs[0]
 }
 function stats(data){
   $('pxState').textContent=data.enabled?'已启用':'未启用'
   $('pxState').classList.toggle('running',data.enabled)
   $('pxStats').textContent='本次启动 · 跳转 '+data.redirects+' 次 · 缓存命中 '+data.hits+' 次 · 回退 '+data.fallbacks+' 次'
   $('pxBinding').textContent=!config.account?'尚未连接 115，启用后仅转发到 Emby。扫码后请重新保存反代设置。':
     data.bound?'已绑定当前 115 账号。切换账号后需重新保存。':'保存并启用直链将绑定当前 115 账号。'
 }
 function toggle(){
   $('pxRules').hidden=!$('pxDirect').checked
   for(const el of $('pxRules').querySelectorAll('input'))el.disabled=$('pxRules').hidden
   $('pxOrigin').required=$('pxEnabled').checked
 }
 function fill(data){
   stats(data)
   $('pxEnabled').checked=data.enabled
   $('pxOrigin').value=data.origin
   $('pxUse').disabled=!config.emby
   $('pxDirect').checked=data.direct
   $('pxTtl').value=data.ttl
   $('pxUrl').value='http://'+location.hostname+':8788'
   $('pxRows').replaceChildren()
   data.mappings.forEach(mapping)
   toggle()
 }
 async function action(button,fn){
   button.disabled=true;message()
   try{await fn()}catch(e){message(e.message,true)}
   finally{button.disabled=false}
 }
 $('pxUse').onclick=()=>{$('pxOrigin').value=config.emby.replace(/\/emby\/?$/i,'')}
 $('pxEnabled').onchange=$('pxDirect').onchange=toggle
 $('pxAdd').onclick=()=>mapping().focus()
 $('pxTest').onclick=()=>action($('pxTest'),async()=>{
   const data=await call(route+'/test','POST',{origin:$('pxOrigin').value.trim()})
   message('已连接 Emby '+data.version+'，尚未更改配置。')
 })
 $('pxRefresh').onclick=()=>action($('pxRefresh'),async()=>stats(await call(route,'GET')))
 form.onsubmit=e=>{
   e.preventDefault()
   action($('pxSave'),async()=>{
     const mappings=Array.from($('pxRows').children,row=>{
       const [path,id]=row.querySelectorAll('input')
       return {prefix:path.value.trim(),cid:id.value.trim()}
     })
     const data=await call(route,'PUT',{enabled:$('pxEnabled').checked,origin:$('pxOrigin').value.trim(),
       account:config.account,direct:$('pxDirect').checked,ttl:Number($('pxTtl').value),mappings})
     fill(data)
     message(data.enabled?(data.bound?'已保存，原画直链已启用。':'已保存，当前仅转发到 Emby。'):'已保存，反代已关闭。')
   })
 }
 return {async load(){
   message();$('pxSave').disabled=true
   try{fill(await call(route,'GET'));$('pxSave').disabled=false}
   catch(e){message(e.message,true)}
 }}
})()
