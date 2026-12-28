const escape = s => s.replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;')
const fail = (error, status=400) => Response.json({ok:false,error},{status})
const validId = /^[a-f0-9]{32}$/

// Only the node subset produced by the gallery publisher is accepted.
function render(nodes, state, depth=0) {
  if (!Array.isArray(nodes) || depth > 8) throw Error()
  return nodes.map(n => {
    if (typeof n === 'string') return escape(n)
    if (n.tag === 'img') {
      const src = new URL(n.attrs.src)
      if (src.protocol !== 'https:' || src.username || src.password) throw Error()
      const i = ++state.count
      return '<figure><img src="'+escape(src.href)+'" alt="第 '+i+' 頁" decoding="async" loading="'+(i===1?'eager':'lazy')+'"><figcaption>'+i+'</figcaption></figure>'
    }
    if (!['p','em','strong','h3'].includes(n.tag)) throw Error()
    return '<'+n.tag+'>'+render(n.children,state,depth+1)+'</'+n.tag+'>'
  }).join('')
}

function article(title,nodes,notice=false) {
  const state = {count:0}
  const body = render(nodes[0]?.tag==='h3'?nodes.slice(1):nodes,state)
  const name = escape(title)
  return `<!doctype html><html lang="zh-Hant"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>${name}</title>
<style>
:root{color-scheme:light dark;--paper:#f7f6f2;--ink:#232420;--muted:#656760;--line:#d9d9cf}
@media(prefers-color-scheme:dark){:root{--paper:#121413;--ink:#eeeae1;--muted:#b3b6ac;--line:#393d38}}
body{margin:auto;max-width:960px;background:var(--paper);color:var(--ink);font:16px/1.6 system-ui;overflow-wrap:anywhere}
header,p,footer{margin:0 5%}header{padding-top:clamp(28px,6vw,72px)}
small,footer{display:flex;justify-content:space-between;color:var(--muted);letter-spacing:.12em;font-size:13px}
small{border-bottom:1px solid var(--line);padding-bottom:12px}
h1{font:700 clamp(26px,4vw,42px)/1.35 serif;margin:24px 0 8px}
p{color:var(--muted)}em{font-style:normal}
figure{margin:24px 0 0}img{display:block;margin:auto;max-width:100%;height:auto}
figcaption{text-align:center;font:13px monospace;color:var(--muted);margin-top:10px}
footer{border-top:1px solid var(--line);padding:18px 0 48px;margin-top:32px}a{color:inherit}
</style><header id="top"><small>畫廊閱讀室<span>${notice?'Telegram':('共 '+state.count+' 頁')}</span></small><h1>${name}</h1></header>
<main>${body}</main><footer>${notice?'':'全篇完<a href="#top">回到頂端 ↑</a>'}</footer></html>`
}

export default {
  async fetch(req, env) {
    const {pathname,origin,searchParams} = new URL(req.url)
    const [,action,id] = pathname.split('/')
    const app = pathname==='/app' || pathname==='/app/'
    const key = app ? searchParams.get('tgWebAppStartParam') : action
    if (['GET','HEAD'].includes(req.method) && (app || (validId.test(key) && pathname==='/'+key))) {
      const row = validId.test(key) ? await env.DB.prepare('SELECT title,content FROM pages WHERE id=?').bind(key).first() : null
      if (!row && !app) return fail('PAGE_NOT_FOUND',404)
      const html = row ? article(row.title,JSON.parse(row.content)) : article(
        key ? '找不到這份畫廊' : '從聊天開啟畫廊',
        [{tag:'p',children:[key ? '請回到解析訊息，點選「原始網頁」或重新解析。' : '在 Telegram 的解析結果中點選作品名稱，即可在這裡閱讀。']}],true)
      const frames = app ? 'https://web.telegram.org https://*.web.telegram.org' : "'none'"
      return new Response(req.method==='HEAD'?null:html,{headers:{
        'Content-Type':'text/html; charset=utf-8','Referrer-Policy':'no-referrer',
        'X-Robots-Tag':'noindex, nofollow','Cache-Control':'no-store',
        'Content-Security-Policy':"default-src 'none'; img-src https:; style-src 'unsafe-inline'; frame-ancestors "+frames+"; base-uri 'none'"
      }})
    }
    const create = pathname==='/createPage'
    if (req.method!=='POST'||(!create && !(validId.test(id)&&pathname==='/editPage/'+id))) return fail('NOT_FOUND',404)
    if (!env.WRITE_TOKEN || env.WRITE_TOKEN.length<32) return fail('NOT_CONFIGURED',503)
    if (Number(req.headers.get('content-length'))>524288) return fail('CONTENT_TOO_BIG',413)
    let form
    try { form = await req.formData() } catch { return fail('INVALID_FORM') }
    if (form.get('access_token')!==env.WRITE_TOKEN) return fail('ACCESS_TOKEN_INVALID',403)
    const title = form.get('title'), content = form.get('content')
    if(typeof title!=='string'||!title.trim()||[...title].length>256||typeof content!=='string') return fail('INVALID_PAGE')
    if(new TextEncoder().encode(content).length>131072) return fail('CONTENT_TOO_BIG',413)
    try { render(JSON.parse(content),{count:0}) } catch { return fail('CONTENT_INVALID') }
    const path = create?crypto.randomUUID().replaceAll('-',''):id
    const sql = create?'INSERT INTO pages(title,content,id) VALUES(?,?,?)':'UPDATE pages SET title=?,content=? WHERE id=?'
    const result = await env.DB.prepare(sql).bind(title,content,path).run()
    if(!result.meta.changes) return fail('PAGE_NOT_FOUND',404)
    return Response.json({ok:true,result:{path,url:origin+'/'+path,title}})
  }
}
