// Run with node --test test_torrent.cjs. No network or actual media required.
const test=require('node:test')
const assert=require('node:assert/strict')
const {createHash,webcrypto}=require('node:crypto')
const source=require('node:fs').readFileSync(__dirname+'/torrent.js','utf8')
const parse=require('node:vm').runInNewContext(source.split('const selection=')[0]+';parseTorrent',
  {crypto:webcrypto,Uint8Array,TextDecoder})
const files=['part1.mp4','readme.txt','part2.mkv']
const entries=files.map(name=>'d6:lengthi1e4:pathl'+name.length+':'+name+'ee').join('')
const info='d5:filesl'+entries+'e4:name4:Demo12:piece lengthi16384e6:pieces20:01234567890123456789e'
test('seed preserves source ordering and original info bytes',async()=>{
  const result=await parse(Buffer.from('d4:info'+info+'e'))
  assert.equal(result.link,'magnet:?xt=urn:btih:'+createHash('sha1').update(info).digest('hex'))
  assert.equal(result.files.length,3)
  assert.equal(result.files[2].path,'part2.mkv')
  assert.equal(result.files[2].index,2)
})
test('private, damaged or unsafe torrent',async()=>{
  for(const value of [info.slice(0,-1)+'7:privatei1ee',info.slice(0,-1),info.replace('part1.mp4','../a1.mp4'),info.replace('6:pieces','6:broken')]){
    await assert.rejects(parse(Buffer.from('d4:info'+value+'e')))
  }
})
test('single file',async()=>{
  const result=await parse(Buffer.from('d4:infod6:lengthi3e4:name8:film.mp412:piece lengthi16384e6:pieces20:01234567890123456789ee'))
  assert.equal(result.files[0].path,'film.mp4')
  assert.equal(result.files[0].size,3)
})
