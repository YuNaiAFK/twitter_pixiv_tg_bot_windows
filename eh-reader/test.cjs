// Run with Miniflare 4 installed.
const {Miniflare}=require("miniflare")
const fs=require("node:fs")
const assert=require("node:assert/strict")
async function test(){
 const token=crypto.randomUUID()
 const mf=new Miniflare({modules:true,scriptPath:"worker.mjs",compatibilityDate:"2025-10-01",d1Databases:["DB"],bindings:{WRITE_TOKEN:token}})
 try {
  await (await mf.getD1Database("DB")).exec(fs.readFileSync("schema.sql","utf8").trim())
  const post=(content,route="createPage",key=token)=>mf.dispatchFetch("https://reader.example/"+route,{method:"POST",body:new URLSearchParams({access_token:key,title:"沿岸散步 <春>",content})})
  const content=JSON.stringify([{tag:"h3",children:["沿岸散步"]},{tag:"p",children:[{tag:"em",children:["海辺の散歩"]}]},{tag:"img",attrs:{src:"https://example.org/01.jpg"}}])
  assert.equal((await post(content,"createPage","bad")).status,403)
  assert.equal((await post('[{"tag":"script"}]')).status,400)
  assert.equal((await post(JSON.stringify(["漢".repeat(44000)]))).status,413)
  const {result}=await (await post(content)).json()
  const html=await (await mf.dispatchFetch(result.url)).text()
  assert.match(html,/沿岸散步 &lt;春&gt;/)
  assert.match(html,/01.jpg/)
  const app = 'https://reader.example/app'
  const opened = await mf.dispatchFetch(app+'?tgWebAppStartParam='+result.path)
  assert.equal(await opened.text(),html)
  assert.match(opened.headers.get('Content-Security-Policy'),/web.telegram.org/)
  assert.match(await (await mf.dispatchFetch(app)).text(),/從聊天開啟畫廊/)
  assert.match(await (await mf.dispatchFetch(app+'?tgWebAppStartParam=bad')).text(),/找不到這份畫廊/)
  assert.ok(!html.includes(token))
  if(process.env.PREVIEW) fs.writeFileSync(process.env.PREVIEW,html)
  assert.equal((await post(content.replace("01.jpg","02.jpg"),"editPage/"+result.path)).status,200)
  assert.match(await (await mf.dispatchFetch(result.url)).text(),/02.jpg/)
  console.log("Worker + D1 OK")
 }finally{await mf.dispose()}
}
test().catch(e=>{console.error(e);process.exitCode=1})
