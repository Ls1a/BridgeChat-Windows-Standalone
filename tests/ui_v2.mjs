/* From the project root source work/env.sh, then run node work/studio/tests/ui_v2.mjs.
 * Isolated loopback HTTP, real task engine, deterministic fake agents. */
import {createRequire} from 'node:module';
import {dirname,join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {spawn} from 'node:child_process';
import {createInterface} from 'node:readline';
import fs from 'node:fs/promises';
import assert from 'node:assert/strict';
const studio = dirname(dirname(fileURLToPath(import.meta.url)));
const work = dirname(studio);
const {chromium} = createRequire(join(work,'tools','package.json'))('playwright-core');
const tmp=join(work,'tmp');
await fs.mkdir(tmp,{recursive:true});
const folder=await fs.mkdtemp(join(tmp,'ui-v2-'));
const env={HOME:folder,PATH:process.env.PATH,TEMP:folder,TMP:folder,TMPDIR:folder,LANG:'en_US.UTF-8',PYTHONNOUSERSITE:'1'};
Object.assign(process.env,{HOME:folder,TMPDIR:folder});
const fixture=String.raw`
import sys,secrets,threading,json,time
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from desk import LocalHTTP, ASSETS
from room import Room
from turns import Studio,NAMES,PEERS
for key in ("antigravity","muse","grokbot","grok","chatgpt_web"):
    ASSETS["avatar_"+key+".jpg"]="image/jpeg"
class Local:
    preview=True
    key=secrets.token_urlsafe(32)
    last_request=0
    stopped=threading.Event()
    failed=False
    def stop_watch(self): pass
    def inspect(self):
        return {a:dict(available=True,kind="web" if a in PEERS else "demo",model="",configured=False,
            route="auto",can_login=True,installable=True,url="",detail="示例接单方式") for a in NAMES if a!="user"}
    def select(self,actors):
        return {a:("demo","模拟") for a in actors}
    def call(self,actor,route,prompt,cancel,jid):
        if "测试停止" in prompt and not self.failed:
            self.failed=True
            cancel.wait(7)
        elif "发生错误" in prompt and self.failed:
            self.failed=False
            raise RuntimeError("模拟未登录")
        cancel.wait(.1)
        return NAMES[actor]+" 示例答复"
    def api(self,op,p):
        if op=="state":
            result=room.state()
            result.update(autostart=True,selftest="本机自检通过")
            return app.state(result,p.get("room_id","local"))
        if op=="exit":
            self.stopped.set()
            return {}
        if op=="configure":
            assert p.get("route")=="wbcode" and not p.get("secret")
            return {"detail":"模拟保存成功"}
        return app.action(op,p)
f=Local()
room=Room(Path.cwd()/"demo")
app=Studio(room,f)
with LocalHTTP(f) as service:
    print(service.url,flush=True)
    while not f.stopped.is_set():
        service.handle_request()
app.close()
`.replaceAll('\r','');


let ctx, page, svc, origin;
const errors=[],payload=[];
const click=id=>page.locator('#'+id).click();
const btn=(s,sel='body')=>page.locator(sel).getByRole('button',{name:s,exact:true});
const seen=(selector,text)=>page.locator(selector).filter({hasText:text}).first().waitFor({state:'visible'});
const shot=async label=>{await page.mouse.move(2,2);await page.screenshot({path:join(tmp,'v2-'+label+'.png'),animations:'disabled'});};
const send=async s=>{await page.fill('#composerInput',s);await page.press('#composerInput','Enter');await seen('.msg-text',s);};
const size=async (width,height)=>{await page.setViewportSize({width,height});await page.waitForTimeout(400);};
const layout=async ()=>{
  const bad=await page.evaluate(()=>[...document.querySelectorAll('.chat-header,.composer-card,.composer-toolbar,.msg-body-col,.chat-main,.sidebar:not(.collapsed),.studio-modal-body')].filter(n=>n.clientWidth&&n.scrollWidth>n.clientWidth+2).map(n=>n.className));
  assert.deepEqual(bad,[]);
};
try{
 svc=spawn('python3',['-I','-B','-c',fixture,studio],{env,stdio:['ignore','pipe','inherit'],cwd:folder});
 const {value:url}=await createInterface({input:svc.stdout})[Symbol.asyncIterator]().next();
 origin=new URL(url).origin;
 assert.match(origin,/^http:\/\/127\.0\.0\.1:\d+$/);
 ctx=await chromium.launchPersistentContext(join(folder,'profile'),{
   env,headless:true,executablePath:process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
   args:['--disable-background-networking','--disable-extensions','--disable-sync','--no-first-run',
     '--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1','--proxy-server=http://127.0.0.1:0','--proxy-bypass-list=127.0.0.1'],
   serviceWorkers:'block',colorScheme:'light',locale:'zh-CN',viewport:{width:1366,height:768}
 });
 let offline=false,preview=true,installed=false,loggedIn=false;
 let onboarding=false;
 const cliReady={codex:false,workbuddy:false},setupActions=[];
 await ctx.route('**/*',async route=>{
   const req=route.request();
   if(new URL(req.url()).origin!==origin){errors.push('network outside fixture');return route.abort();}
   if(req.url().endsWith('/api/state')) {
     if(offline)return route.abort();
     if(!preview){
       const res=await route.fetch(),state=await res.json();
       Object.assign(state.agents.codex,{can_login:installed,available:installed,installable:!installed});
       if(onboarding)for(const [a,ready] of Object.entries(cliReady)){
         Object.assign(state.agents[a],{can_login:ready,available:ready,installable:!ready,
           detail:ready?'已检测到命令行工具':'尚未检测到命令行工具。'});
       }
       return route.fulfill({response:res,json:{...state,preview:false}});
     }
   }
   if(req.url().endsWith('/api/install')||req.url().endsWith('/api/login')){
     assert(!preview);
     if(onboarding){
       const actor=req.postDataJSON().actor;
       assert(Object.hasOwn(cliReady,actor));
       const action=req.url().endsWith('/api/install')?'install':'login';
       setupActions.push(action+':'+actor);
       if(action==='install')cliReady[actor]=true;
       return route.fulfill({status:200,json:{ok:true,detail:'模拟'+action+' '+actor}});
     }
     assert.deepEqual(req.postDataJSON(),{actor:'codex'});
     if(req.url().endsWith('/api/install')) installed=true;
     else loggedIn=true;
     return route.fulfill({status:200,json:{ok:true,detail:'模拟安装与登录'}});
   }
   if(req.url().endsWith('/api/send'))payload.push(req.postDataJSON());
   return route.continue();
 });
 await ctx.addInitScript(()=>{
   let text='';
   Object.defineProperty(navigator,'clipboard',{value:{readText:async()=>text,writeText:async value=>{text=value}}});
 });
 page=await ctx.newPage();page.setDefaultTimeout(5000);
 page.on('pageerror',e=>errors.push(e.message));
 page.on('console',m=>{if(m.type()==='error'&&!m.text().includes('Failed to load resource')) errors.push(m.text());});
 await page.goto(url);
 await seen('#connLabel','模拟预览');
 assert(!page.url().includes('#'));
 await shot('clean');
 await layout();
 assert.equal(await page.locator('#detailMembers button').count(),8);
 assert.equal(await page.locator('[aria-selected=true][data-target]').getAttribute('data-target'),'discuss');
 await send('请两位讨论一下如何组织一次项目会议。');
 await seen('.bc-job','已完成');
 assert.equal(await page.locator('article.msg-row').count(),4);
 await shot('discuss');await layout();
 await click('btnSettings');await shot('settings');
 assert.equal(await page.locator('#firstSetup,#quickLogins').count(),0);
 await page.locator('#panelBody .ext-assist-row').nth(1).click();
 assert.equal(await page.locator('[type=password]').count(),0);
 await click('panelClose');
 await page.locator('[aria-label="主讲助手"]').selectOption('workbuddy');
 await page.locator('[aria-label="讨论轮次"]').selectOption('2');
 await send('调换顺序讨论两轮');
 await page.locator('.bc-job').last().getByText(/已完成/).waitFor();
 assert.equal(await page.locator('article.msg-row').count(),10);
 assert.equal(payload.at(-1).lead,'workbuddy');assert.equal(payload.at(-1).rounds,2);
 await click('targetRelay');await send('请接力组织提纲');
 await page.locator('.bc-job').last().getByText(/已完成/).waitFor();
 assert.equal(payload.at(-1).mode,'relay');
 await click('targetCodex');await send('测试停止');
 await click('btnStopTask');await seen('.bc-job','已停止');
 await btn('重试').click();await page.locator('.bc-job').last().getByText(/已完成/).waitFor();
 await click('targetWorkBuddy');await send('发生错误');
 await seen('.bc-job','未完成');
 await shot('failed');
 await btn('重试').click();await page.locator('.bc-job').last().getByText(/已完成/).waitFor();
 await page.locator('[data-target=chatgpt]').click();await btn('录入答复','#panelBody').click();
 await page.fill('#panelBody textarea','<img src=x onerror=alert(1)> 录入');
 await btn('录入答复','#panelBody').click();await seen('.msg-role-note','手动录入');
 assert.equal(await page.locator('.msg-text img').count(),0);
 await click('btnThemeToggle');await shot('dark');
 await click('btnRoomSearchToggle');await page.fill('#inRoomSearchInput','组织一次项目');
 assert.equal(await page.locator('article.msg-row').count(),1);
 await click('btnCloseInRoomSearch');
 await page.locator('[data-tab=decisions]').click();await page.locator('#ownerNoteList button').click();
 await page.fill('#panelBody textarea','只给本人看的便签');
 await btn('保存便签','#panelBody').click();await seen('#ownerNoteList','只给本人看的便签');
 await click('btnHandoff');assert(!(await page.inputValue('#panelBody textarea')).includes('只给本人'));
 await click('panelClose');
 await click('btnNewRoom');await page.fill('#panelBody input','独立频道样例');await btn('创建并打开','#panelBody').click();
 await seen('#activeRoomTitle','独立频道样例');
 assert.equal(await page.locator('.msg-text').count(),0);
 await click('expertCenterOpen');assert((await page.locator('.bc-roles button').count())>10);
 await page.locator('.bc-roles button').first().click();assert((await page.inputValue('#composerInput')).includes('系统架构师'));
 await page.fill('#composerInput','@gro');await page.press('#composerInput','Enter');
 assert.equal(await page.locator('[aria-selected=true][data-target]').getAttribute('data-target'),'grokbuild');
 await send('单独发送给 Grok Build');await seen('.bc-job','已完成');
 assert.equal(payload.at(-1).target,'grokbuild');
 await page.locator('.room-item-shell.active .room-quick-btn').click();await btn('归档频道','#panelBody').click();
 await seen('#messageStream','录入');await click('btnToggleArchived');
 await page.locator('.room-item-shell.is-archived .room-quick-btn').click();await btn('恢复频道','#panelBody').click();
 await page.locator('.room-item-shell.is-archived').waitFor({state:'detached'});
 await page.reload();await seen('#messageStream','录入');
 await size(1024,670);await layout();await shot('compact');await click('btnToggleRight');
 await page.locator('#rightSidebar .agent-dial-card').first().click();await seen('#panelTitle','Codex');await click('panelClose');
 await page.mouse.click(25,450);
 await size(430,780);await layout();await shot('narrow');
 await size(1420,920);
 offline=true;await page.locator('#offline').waitFor({state:'visible'});
 offline=false;preview=false;await page.locator('#offline').waitFor({state:'hidden'});
 await click('btnSettings');await page.locator('#panelBody .ext-assist-row').nth(1).click();
 await page.locator('[aria-label="WorkBuddy 接单通道"]').selectOption('wbcode');
 await shot('wb');await btn('保存设置','#panelBody').click();
 await seen('#toast','模拟保存成功');
 await click('btnSettings');await page.locator('#panelBody .ext-assist-row').first().click();
 assert.equal(await page.locator('#connectActions a').getAttribute('href'),'https://openai.com/codex/');
 await btn('安装 Codex CLI','#panelBody').click();
 assert(!installed);await seen('#panelBody','1.5 GB');
 await btn('下载并安装','#panelBody').click();
 await btn('登录 Codex','#panelBody').waitFor();
 assert(installed);assert.equal(await btn('安装 Codex CLI','#panelBody').count(),0);
 await btn('登录 Codex','#panelBody').click();await seen('#panelToast','模拟安装与登录');
 assert(loggedIn);await click('panelClose');
 await click('btnSettings');await page.locator('#panelBody .ext-assist-row').nth(1).click();
 assert.equal(await page.locator('#connectActions a').getAttribute('href'),'https://www.codebuddy.cn/work/');
 await click('panelClose');
 onboarding=true;
 await page.reload();await seen('#connLabel','本机在线');await click('btnSettings');
 assert.equal(await page.locator('#firstSetup button:disabled').count(),2);
 await shot('first-setup');
 await btn('一起安装所缺工具').click();
 await seen('#panelBody','Codex CLI、WorkBuddy Code CLI');await seen('#panelBody','1.5 GB');
 await btn('取消','#panelBody').click();assert.deepEqual(setupActions,[]);
 await btn('一起安装所缺工具').click();await btn('下载并安装','#panelBody').click();
 await page.locator('#firstSetup').waitFor({state:'detached'});
 await btn('登录 Codex','#quickLogins').waitFor();
 assert.deepEqual([...setupActions].sort(),['install:codex','install:workbuddy']);
 await btn('登录 Codex','#quickLogins').click();await seen('#panelToast','模拟login codex');
 await btn('登录 WorkBuddy Code','#quickLogins').click();await seen('#panelToast','模拟login workbuddy');
 assert.deepEqual(setupActions.slice(2),['login:codex','login:workbuddy']);
 cliReady.workbuddy=false;
 await btn('一起安装所缺工具').click();
 await seen('#panelBody','WorkBuddy Code CLI');
 assert(!(await page.locator('#panelBody').innerText()).includes('Codex CLI'));
 await btn('下载并安装','#panelBody').click();
 await page.locator('#firstSetup').waitFor({state:'detached'});
 await btn('登录 WorkBuddy Code','#quickLogins').waitFor();
 assert.deepEqual(setupActions.slice(4),['install:workbuddy']);
 await click('panelClose');
 await click('btnQuit');await btn('退出工作台','#panelBody').click();await seen('#ended','已退出');
 assert.deepEqual(errors,[]);
 console.log('PASS ui_v2, isolated agent fixtures; '+payload.length+' sends.');
} catch (e){
 if(page)await shot('error');
 console.error(errors);
 throw e;
} finally {
 if(ctx)await ctx.close();if(svc&&svc.exitCode===null) svc.kill();
 await fs.rm(folder,{recursive:true,force:true});
}

