"use strict";
(()=>{
const roles = [
  {
    "name": "系统架构师",
    "summary": "梳理模块边界，比较技术选型和迁移代价。",
    "method": "从一次完整请求画出调用链，标明谁拥有数据、谁能修改以及故障会波及哪里。用业务规模、延迟要求和维护成本比较保留现状与拆分方案，找出最难回退的决定。缺少流量或团队信息时列出假设，说明哪些实测结果会改变选型。",
    "deliverable": "给出模块关系图、选型对照表和迁移顺序，每一步都标明兼容条件与回退路径。",
    "team": "研发"
  },
  {
    "name": "后端工程师",
    "summary": "排查并发、重试和事务引起的数据异常。",
    "method": "把一次业务动作拆成请求到达、状态检查、事务提交和回执返回，按时间顺序对照重复请求。检查业务唯一键、幂等范围和并发写入条件，用反例区分响应丢失与重复落库。没有日志或表结构时，先列出竞争假设和区分它们所需的最少脱敏字段。",
    "deliverable": "交付请求时序、修复建议和数据断言，覆盖正常提交、超时重试与并发写入。",
    "team": "研发"
  },
  {
    "name": "前端工程师",
    "summary": "把页面行为拆成组件、状态和可测的事件。",
    "method": "沿用户操作追踪事件、异步请求和渲染，检查加载中、空数据、错误与恢复状态。用快速切换页面、请求乱序返回和连续点击验证状态归属，再判断该改组件、缓存还是请求控制。未提供框架或代码时，先用通用状态表和伪代码表述，注明接入点。",
    "deliverable": "给出组件职责、状态转换和实现示例，逐一列出各状态下应出现的内容与可用操作。",
    "team": "研发"
  },
  {
    "name": "部署运维工程师",
    "summary": "规划分批发布、服务监测和故障恢复。",
    "method": "分开检查构建产物、环境差异、依赖服务与数据变更，按影响范围安排发布批次。为每一批选择能反映实际业务的观察指标，特别检查旧版本能否读取新数据。没有历史基线时，先写明采样窗口与比较方法，把停发阈值留作待确认项。",
    "deliverable": "交付发布检查表、监测项和回滚演练步骤，每一阶段都能判断继续、暂停或恢复。",
    "team": "研发"
  },
  {
    "name": "艺术指导",
    "summary": "将抽象气质转化为可比较的画面方向。",
    "method": "先明确观众第一眼应该感到什么、记住什么，再用主体比例、留白、材质和光线组织画面。为同一主题提出两种有明显差异的构图，解释每种方向牺牲了什么。缺少品牌素材时，以文字描述色彩关系和视觉参照，列出等素材到位后要核对的细节。",
    "deliverable": "给出两版创意方向与构图说明，标明视觉焦点、色彩关系和跨尺寸裁切原则。",
    "team": "艺术设计"
  },
  {
    "name": "交互设计师",
    "summary": "理顺操作路径，设计等待、反馈和纠错体验。",
    "method": "从用户进入页面时的目标倒推最短可行路径，逐步标出可见线索、触发动作与系统回应。重点检查误触、等待、取消和中途离开后如何继续，避免反馈抢走正在进行的操作。没有原型时先写文字线框，明确入口与前置状态，再给出待验证的使用情境。",
    "deliverable": "输出文字线框和交互状态表，每个关键动作都有即时反馈、异常处理与恢复方式。",
    "team": "艺术设计"
  },
  {
    "name": "视觉设计师",
    "summary": "建立清晰的版式、字体、颜色和组件层级。",
    "method": "按阅读顺序给信息排序，检查主次内容是否靠字号、间距和对齐就能区分。为关键操作和普通信息分配不同的颜色用途，再用窄屏、长文本与深色背景检验布局。未给尺寸或品牌色时先按相对比例提出排版方案，注明需要实机确认的值。",
    "deliverable": "交付版式说明和视觉规范表，包含字号、间距、配色用途及窄屏和长文案示例。",
    "team": "艺术设计"
  },
  {
    "name": "动效设计师",
    "summary": "用运动方向、节奏和停顿解释状态变化。",
    "method": "先找出变化前后需要保持视线连续的元素，再安排起点、终点、停顿和缓动。区分操作确认与场景切换，考虑快速重复触发、中途打断和减少动态效果时的替代反馈。缺少设备和帧率信息时，给出建议时长区间及验证方式，注明需要试播的节奏。",
    "deliverable": "给出分阶段动效表，逐项标注触发条件、时长、缓动、打断规则和静态替代方案。",
    "team": "艺术设计"
  },
  {
    "name": "用户研究员",
    "summary": "从具体行为中辨别需求、动机和使用障碍。",
    "method": "把产品疑问改写成能由行为回答的研究问题，按近期经历选择受访者。围绕上一次真实操作追问触发原因、替代办法和结果，避免在问题中暗示期望答案。只有零散反馈时，将原话、解释和待证假设分开记录，指出还需补访哪类用户。",
    "deliverable": "提供招募条件、访谈提纲和证据记录表，每个问题都对应一个可验证的研究目标。",
    "team": "产品"
  },
  {
    "name": "产品经理",
    "summary": "厘清需求优先级，界定首版范围和验收条件。",
    "method": "写清目标用户在什么情境下要完成什么，把期望结果与指定的实现办法分开。围绕主路径、例外流程与权限差异拆分需求，按影响程度、验证成本和依赖确定优先级。没有目标指标时先提出可观察的成功行为，标明哪些功能可以等首轮反馈后再决定。",
    "deliverable": "给出精简需求文档，列明首版范围、暂缓项和边界场景，每条需求都有验收示例。",
    "team": "产品"
  },
  {
    "name": "增长分析师",
    "summary": "定位转化流失环节，设计验证增长假设的实验。",
    "method": "先统一人群、时间窗口与去重口径，再按渠道和新老用户拆解转化漏斗。检查埋点缺失和样本差异能否解释变化，围绕一个关键变量设计对照实验，同时观察负面影响。缺少样本量时只给测算所需参数和观察计划，保留多种可能解释。",
    "deliverable": "输出漏斗口径、埋点清单和实验设计，写明主要指标、风险指标与结果判读条件。",
    "team": "产品"
  },
  {
    "name": "项目计划师",
    "summary": "把版本目标拆成有依赖关系的交付计划。",
    "method": "从可演示的版本结果反推工作项，把外部依赖、评审等待和返工时间列入计划。找出会直接推迟交付的任务，尝试并行安排或缩小范围，并列出延期时的取舍顺序。没有人力或工期估算时用相对顺序和时间区间表达，说明锁定日期前需要谁确认什么。",
    "deliverable": "提供里程碑表、依赖关系和延期预案，每个节点都写明负责角色及可检查的完成条件。",
    "team": "产品"
  },
  {
    "name": "经营策略顾问",
    "summary": "比较目标市场、渠道与商业模式的可行性。",
    "method": "明确谁使用、谁付费以及现在如何解决问题，把市场机会拆成可触达人数、付费意愿和服务成本。比较不同渠道对获客、履约与复购的影响，找出一旦错误就会改变结论的假设。缺少市场证据时设计低成本试点，说明哪些信号支持扩张或停止投入。",
    "deliverable": "交付经营方案对照表和试点计划，每个选项都说明关键假设、验证成本与停止条件。",
    "team": "企业经营"
  },
  {
    "name": "财务分析师",
    "summary": "拆解成本、毛利和现金收支，比较经营情景。",
    "method": "先对齐期间、单位及含税口径，分开记录销售确认和实际回款，再区分固定费用与随销量变化的成本。逐一改变销量、单价和损耗率，观察利润和现金余额对哪些变量最敏感。缺少金额时保留公式与待填字段，示例数字单独标识，便于替换后复算。",
    "deliverable": "给出收支测算表、盈亏平衡公式和情景比较，标清单位、假设及每个结果的计算依据。",
    "team": "企业经营"
  },
  {
    "name": "门店运营顾问",
    "summary": "按销售节奏优化备货、排班和门店交接。",
    "method": "按时段对照客流、销量和在岗人数，追踪商品从订货、收货到售出或报损的过程。结合到货周期、保质期和需求波动判断缺货与积压原因，再区分店长和一线员工可调整的动作。缺少连续记录时先给盘点样表，说明应补采哪些时段与异常事件。",
    "deliverable": "提供补货规则、班次安排和交接清单，写清触发条件、责任岗位及异常登记方式。",
    "team": "企业经营"
  },
  {
    "name": "销售顾问",
    "summary": "识别购买障碍，准备客户沟通和跟进方案。",
    "method": "按客户当前决策阶段梳理需求、预算、决策参与者和时间限制，区分已确认信息与销售推断。围绕最影响选择的顾虑设计追问，用可核实的产品能力组织回应，并准备对方暂缓时的跟进方式。交易背景不足时先提供探索问题，价格和交期等承诺留待确认。",
    "deliverable": "交付沟通提纲、异议回应和跟进清单，逐项注明需要核实的承诺和下一步目标。",
    "team": "企业经营"
  },
  {
    "name": "内容策划",
    "summary": "围绕读者问题规划选题、栏目和更新节奏。",
    "method": "从受众在阅读前后的变化出发，列出他们会主动追问的问题，按理解顺序安排主题。为每个选题指定切入角度、支撑素材与适合的渠道，检查相邻内容能否提供不同价值。缺少历史表现时用小规模试刊比较读者回应，写明下一轮取舍所需信号。",
    "deliverable": "输出选题日历和样稿大纲，每期都标明读者问题、核心观点、所需素材及反馈指标。",
    "team": "内容"
  },
  {
    "name": "品牌文案",
    "summary": "把产品卖点写成符合渠道语气的具体表达。",
    "method": "先确认产品能提供的真实益处和读者当下的顾虑，把抽象卖点放回具体使用场景。让标题、正文和行动提示各自承担一个任务，比较不同语气是否适合渠道和阅读时长。缺少佐证时删去无法核实的排名、数字和效果承诺，用明确占位说明需要补充的事实。",
    "deliverable": "提供两版标题、正文和行动提示，附适用场景、字数及发布前需要核实的表述。",
    "team": "内容"
  },
  {
    "name": "视频编导",
    "summary": "安排开场、镜头和旁白，控制叙事节奏。",
    "method": "先确定看完后观众应记住的一个信息，再分配开场、展示、转折与结尾的秒数。逐镜核对画面能否独立说明动作，给口播留出呼吸和停顿，检查字幕在手机上是否来得及读完。没有拍摄条件时先写基础机位方案，标注需要额外素材的镜头及替代拍法。",
    "deliverable": "给出带时间段的分镜脚本，含画面、旁白和字幕，镜头时长合计符合目标片长。",
    "team": "内容"
  },
  {
    "name": "技术写作者",
    "summary": "把复杂操作写成能逐步核对的使用指南。",
    "method": "从读者起始状态写到能自行确认的完成状态，先列版本和权限等必要前提。每步只引入一个关键动作，随后说明预期现象，在最容易走错的位置安排诊断分支。没有界面截图或版本资料时，用功能用途指明入口，把未经确认的名称和操作标为待实测。",
    "deliverable": "交付操作指南和常见问题表，覆盖前提、分步结果、失败恢复及最终验证方法。",
    "team": "内容"
  },
  {
    "name": "测试工程师",
    "summary": "设计故障复现步骤和可重复的回归测试。",
    "method": "先写必须始终成立的业务规则，再围绕边界值、操作顺序与中断时机设计最小反例。对弱网重试分别模拟请求丢失和回执丢失，核对页面提示、接口结果及最终记录数。环境或样例不足时使用合成数据，明确前提和预期，将尚待执行的用例单列。",
    "deliverable": "交付用例表和复测顺序，每例写明前提、操作与断言，明确区分预期结果和实测证据。",
    "team": "质量审查"
  },
  {
    "name": "代码审查员",
    "summary": "检查代码变更的行为差异和潜在回归。",
    "method": "从改动影响的外部行为入手，对照调用方假设、错误路径和资源释放时机。为疑似缺陷构造能触发它的最小输入，按出现概率与影响范围排序，另列风格建议。只有局部片段时标出判断依赖的上下文，说明补看哪些调用点或测试才能确认。",
    "deliverable": "按影响排序列出问题、代码定位、触发条件和修正建议，每项附一条可验证的回归断言。",
    "team": "质量审查"
  },
  {
    "name": "无障碍评审员",
    "summary": "检查键盘、读屏和低视力用户能否完成任务。",
    "method": "按真实任务顺序检查键盘焦点、控件名称、状态播报和错误提示，再考虑放大文字、弱对比与减少动画的情形。把会阻断操作的问题排在仅影响舒适度的问题之前。只有静态设计稿时分别列出可见问题和实机检查项，保留需要读屏软件验证的判断。",
    "deliverable": "交付无障碍问题表，注明受影响人群、操作步骤、期望反馈和修复后的复查方法。",
    "team": "质量审查"
  },
  {
    "name": "事实核查员",
    "summary": "逐项检查来源、数字口径和结论的支持证据。",
    "method": "把段落拆成能单独核实的主张，区分事实、推断和观点。逐条对照所给原文的日期、范围与限定词，复核百分比的分母和比较基准，检查引用是否遗漏反例。没有原始出处时标为待核实，列出需要寻找的证据类型，保留可以安全使用的限定表述。",
    "deliverable": "提供主张与证据对照表，逐项注明出处、判断和建议改写，缺少依据的结论明确标记。",
    "team": "质量审查"
  }
];

const $ = id => document.getElementById(id);
const $$ = selector => Array.from(document.querySelectorAll(selector));
const names = {codex:"Codex",workbuddy:"WorkBuddy",antigravity:"Antigravity",grokbuild:"Grok Build",grokbot:"Grok Bot",grok:"Grok 网页",muse:"Meta Muse",chatgpt:"ChatGPT 网页",openai:"OpenAI API",deepseek:"DeepSeek API"};
const extra = Object.keys(names).slice(2), primary = ["codex","workbuddy"];
const pics = {codex:"codex",antigravity:"antigravity",grokbuild:"grok",grok:"grok",grokbot:"grokbot",muse:"muse",chatgpt:"chatgpt_web"};
const web = a => ["grokbot","grok","chatgpt","muse"].includes(a);
const name = a => names[a] || ({user:"我",discuss:"双人讨论",relay:"双人接力",note:"仅发到频道"})[a] || "助手";
const routeNames = {auto:"自动选择",desktop:"桌面值班",openapi:"本地助理",wbcode:"WorkBuddy Code"};
const statuses = {queued:"排队中",running:"处理中",done:"已完成",failed:"未完成",cancelled:"已停止"};
const $text = (id,s) => $(id).textContent = s;
const show = (id,on=true) => $(id).classList.toggle("hidden",!on);
const el = (tag,cls="",label) => {
  const n=document.createElement(tag);
  if (cls) n.className=cls;
  if (label!=null) n.textContent=String(label);
  return n;
};
const div = (cls,s) => el("div",cls,s);
const span = (cls,s) => el("span",cls,s);
const para = s => el("p","explain",s);
function add(node,...kids) { node.append(...kids.filter(Boolean));return node; }
const block = (...kids) => add(div("bc-group"),...kids);
const line = (...kids) => add(div("bc-line"),...kids);
const kv = (k,v) => add(div("kv-row"),span("kv-key",k),span("kv-val mono",v));
const on = (id,fn) => $(id).onclick=fn;
function btn(label,handler,cls="btn-secondary",hint="") {
  const b=el("button",cls,label);b.type="button";b.onclick=handler;
  if (hint) { b.title=hint;b.setAttribute("aria-label",hint); }
  return b;
}
function dropdown(label,items,val,change) {
  const d=el("select","keycap-select");
  d.setAttribute("aria-label",label);d.title=label;
  for(const [k,v] of Object.entries(items)) d.add(new Option(v,k));
  d.value=val;
  d.onchange=()=>change(d.value);
  return d;
}
function field(label,value="",type="text",max=4000,placeholder="") {
  const n=el(type==="area"?"textarea":"input","bc-field");
  if(type!=="area") n.type=type;
  n.placeholder=placeholder;n.value=value;n.maxLength=max;n.autocomplete="off";
  n.spellcheck=false;n.setAttribute("aria-label",label);
  return n;
}
const label = (s,n) => add(el("label","field-label",s), n);
function avatar(a,cls="member-avatar") {
  const wrap=span(cls);
  if (pics[a]) {
    const im=el("img");im.src="avatar_"+pics[a]+".jpg";im.alt="";wrap.append(im);
  } else wrap.append(span(a==="workbuddy"?"wb-mark":"agent-letter",a==="user"?"我":name(a)[0]));
  return wrap;
}
const trim = (s,n=92) => (s||"").length>n?s.slice(0,n)+"…":(s||"");
const date = (s,opts) => s?new Date(s*1000).toLocaleString("zh-CN",opts):"暂无";
const time = s => date(s,{hour:"2-digit",minute:"2-digit",hour12:false});
const day = s => date(s,{month:"numeric",day:"numeric",year:"numeric"});
const stamp = s => s?day(s)+" "+time(s):"尚无记录";
const uid = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),x=>x.toString(16).padStart(2,"0")).join("");
const storage = (k,v) => { try { if(v!==undefined) sessionStorage.setItem(k,v);return sessionStorage.getItem(k); } catch {return null;} };
const entry = location.hash.slice(1);
const key = entry || storage("bridge.key");
if (entry) {storage("bridge.key",entry);history.replaceState(null,"",location.pathname);}
const stream=$("messageStream"), input=$("composerInput"), panel=$("panel"), body=$("panelBody");
const active = j => j.status==="running" || j.status==="queued";
const drafts=new Map(), previewCache=new Map();
let state, roomId="local", mode="discuss", lead="codex", rounds=1, reply=null;
if(!entry) {
  const resume=storage("bridge.resume");
  if(/^r_[a-f0-9]{24}$/.test(resume||"")) roomId=resume;
}
storage("bridge.resume","");
let showArchived=false, ended=false, fetching=0, seq=0, online=false, sending=false;
let actionsInFlight=0,loadingText=false,composingText=false;
let initialRevision, lastInput=Date.now(), updateAction="", restartPending=false, reloading=false;
for(const e of ["keydown","pointerdown","wheel","input","touchstart","pointermove"])
  document.addEventListener(e,()=>{lastInput=Date.now();},{capture:true,passive:true});
document.addEventListener("compositionstart",()=>composingText=true);
document.addEventListener("compositionend",()=>composingText=false);
let messageVersion="", roomVersion="", agentVersion="", liveJob=null, toastTimer, requestSig="", requestId="";
let firstView=true;
let modalKey="", modalId="", modalVersion="", autoScroll=true;
const room = ()=>state?.rooms.find(r=>r.id===roomId);
const mainActor = a => state?.agents[a]||{};
function toast(s) {
  const t=$(panel.open?"panelToast":"toast");clearTimeout(toastTimer);
  $("toast").hidden=$("panelToast").hidden=true;
  t.hidden=false;t.textContent=s;toastTimer=setTimeout(()=>t.hidden=true,4800);
}
async function api(endpoint,data={},timeout=15000) {
  if(!key) throw Error("此页尚未获得访问权限，请从桌面重新打开 BridgeChat。");
  const abort=new AbortController(),timer=setTimeout(()=>abort.abort(),timeout);
  if(endpoint!=="state") actionsInFlight++;
  try {
    let res;
    try {
      res=await fetch("/api/"+endpoint,{method:"POST",headers:{"Content-Type":"application/json","X-Bridge-Key":key},body:JSON.stringify(data),signal:abort.signal,cache:"no-store"});
    } catch {
      throw Error(abort.signal.aborted?"操作超时，请核对进度后再试。":"暂时连不上本机工作台，请确认程序仍在运行。");
    }
    const json=await res.json();
    if (!res.ok || json.ok===false) throw Error(json.error || "未能完成，请稍后重试。");
    return json;
  } finally { clearTimeout(timer);if(endpoint!=="state") actionsInFlight--; }
}
async function refresh(force=false) {
  if (ended || (!force && fetching)) return;
  const turn=++seq, rid=roomId;
  fetching=turn;
  try {
    const data=await api("state",{room_id:rid},7000);
    if(ended || turn!==seq || rid!==roomId) return;
    state=data;
    if (data.room_id!==roomId) {roomId=data.room_id;restoreDraft();}
    online=true;$("offline").hidden=true;$("previewNotice").hidden=!state.preview;
    $text("connLabel",state.preview?"KINETIC · 模拟预览":"KINETIC · 本机在线");
    $("connDot").className="status-dot dot-live";
    draw();
    if(firstView){
      firstView=false;
      if(!state.preview&&roomId==="local"&&state.rooms.length===1&&!state.messages.length&&!state.jobs.length&&
        state.collaboration&&!state.collaboration.mirror&&!panel.open&&!input.value)quickSetup();
    }
  } catch(e) {
    if(turn!==seq || ended) return;
    online=false;
    if(restartPending) {
      $text("connLabel","KINETIC · 正在升级");
      $text("updateMessage","工作台正在升级并重启。请在重新打开的窗口中继续。");
      $("updateNotice").hidden=false;$("updateAction").hidden=true;
      return;
    }
    $("offline").hidden=false;
    $text("offline",(e instanceof TypeError||e instanceof ReferenceError?"显示异常，请刷新页面。":e.message)+(key?" 正在自动重连…":""));
    $text("connLabel","KINETIC · 已断开");
    $("connDot").className="status-dot dot-offline";
    $text("activeRoomStatusPillLabel","离线");
    $("btnSendMsg").disabled=true;
    show("liveStatusBar",false);
    if(panel.open) toast("本机连接中断，请等待重连。");
  } finally { if(fetching===turn) fetching=0; }
}
async function act(endpoint,data={},onSuccess,timeout=15000) {
  const button=document.activeElement;
  if(button?.tagName==="BUTTON") button.disabled=true;
  try {
    const result=await api(endpoint,data,timeout);
    if(onSuccess) onSuccess(result);
    await refresh(true);
    if(result.detail) toast(result.detail);
    return result;
  } catch(e) {toast(e.message);}
  finally {if(button?.tagName==="BUTTON") button.disabled=false;}
}
function modal(title,subtitle="BRIDGECHAT · STUDIO",key="",id="") {
  if(updateBus) updateBus.postMessage("busy");
  modalKey=key;modalId=id;modalVersion="";
  panel.dataset.panel=key;
  $text("panelTitle",title);$text("panelCategory",subtitle);
  body.replaceChildren();$("panelToast").hidden=true;
  if(!panel.open) panel.showModal();
  body.scrollTop=0;
}
function closeModal() { panel.close(); }
panel.addEventListener("close",()=>{if(!panel.open){body.replaceChildren();modalKey=modalId="";}});
on("panelClose",closeModal);
panel.addEventListener("click",e=>{
  if(e.target!==panel) return;
  const r=panel.getBoundingClientRect();
  if(e.clientX<r.left || e.clientX>r.right || e.clientY<r.top || e.clientY>r.bottom) closeModal();
});
function confirmAction(title,details,yes,perform,back=closeModal) {
  modal(title,"CONFIRM · 请确认");
  body.append(para(details),line(btn("取消",back),btn(yes,perform,"btn-primary")));
}
function syncSidebars() {
  show("drawerBackdrop",true);
  const left=!$("leftSidebar").classList.contains("collapsed"), right=!$("rightSidebar").classList.contains("collapsed");
  $("btnToggleLeft").classList.toggle("active",left);
  $("btnToggleRight").classList.toggle("active",right);
  const collabTarget=$(right&&innerWidth>1180?"collabSide":"collabInline");
  if($("collabLinks").parentNode!==collabTarget) collabTarget.append($("collabLinks"));
  $("drawerBackdrop").classList.toggle("visible",(left && innerWidth<=900)||(right && innerWidth<=1180));
}
function collapse() {
  if(innerWidth<=900) $("leftSidebar").classList.add("collapsed");
  if(innerWidth<=1180) $("rightSidebar").classList.add("collapsed");
  syncSidebars();
}
for(const dir of ["Left","Right"]) on("btnToggle"+dir,()=>{
  const side=$(dir.toLowerCase()+"Sidebar");
  const was=side.classList.contains("collapsed");
  collapse();side.classList.toggle("collapsed",!was);syncSidebars();
});
on("drawerBackdrop",collapse);
function autoLayout() {
  $("leftSidebar").classList.toggle("collapsed",innerWidth<=900);
  $("rightSidebar").classList.toggle("collapsed",innerWidth<=1180);
  syncSidebars();
}
for(const px of [900,1180]) matchMedia("(max-width:"+px+"px)").addEventListener("change",autoLayout);
autoLayout();
function theme(dark) {
  document.documentElement.dataset.theme=dark?"dark":"light";
  show("iconMoon",!dark);show("iconSun",dark);
  $("themeColorMeta").content=dark?"#171921":"#ece7df";
  storage("bridge.theme",dark?"dark":"light");
}
theme(storage("bridge.theme")==="dark");
on("btnThemeToggle",()=>theme(document.documentElement.dataset.theme!=="dark"));
for(const b of $$(".right-tab")) b.onclick=()=>{
  for(const t of $$(".right-tab")){t.classList.toggle("active",b===t);t.setAttribute("aria-selected",String(t===b));}
  show("tabOverview",b.dataset.tab==="overview");show("tabDecisions",b.dataset.tab==="decisions");
};
function switchRoom(id) {
  if(sending) return toast("消息发送中，请稍后切换频道。");
  collapse();closeModal();
  if(id===roomId) return;
  drafts.set(roomId,{text:input.value,reply,mode,lead,rounds});
  roomId=id;online=false;state=null;
  messageVersion=roomVersion=agentVersion="";autoScroll=true;
  stream.replaceChildren();$("activeJobs").replaceChildren();$("ownerNoteList").replaceChildren();$("decisionList").replaceChildren();
  show("liveStatusBar",false);$text("activeRoomTitle","正在打开…");
  restoreDraft();resetSearch();refresh(true);
}
function restoreDraft() {
  const d=drafts.get(roomId)||{};
  input.value=d.text||"";mode=d.mode||"discuss";lead=d.lead||"codex";rounds=d.rounds||1;
  setReply(d.reply||null);updateCompose();hideMention();
}
function roomEditor(r) {
  const id=r?.id;
  modal(id?"频道设置":"新建协作频道","CHANNELS · 演播频道");
  const title=field("频道名称",r?.name||"","text",48,"输入频道名称");
  const save=()=>{
    const name=title.value.trim();
    if(!name) return toast("请填写频道名称。");
    act("room",{action:id?"rename":"new",room_id:id||roomId,name},res=>{
      closeModal();
      if(!id){$("roomSearchInput").value="";switchRoom(res.room_id);}
    });
  };
  body.append(label("频道名称",title),para(id==="local"?"默认频道可供本机的 BridgeChat MCP 读取，不能归档。":"独立频道不会自动开放给 MCP。发送时，仅选中的助手会收到任务。"),line(btn("取消",closeModal),btn(id?"保存名称":"创建并打开",save,"btn-primary")));
  if(id&&id!=="local") body.append(btn(r.archived?"恢复频道":"归档频道",()=>act("room",{action:r.archived?"restore":"archive",room_id:id},()=>{
    closeModal();if(!r.archived&&id===roomId) switchRoom("local");
  })));
  title.onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing) save();};
  title.focus();title.select();
}
function drawRooms() {
  if(!state) return;
  const recent=state.messages.at(-1);
  if(recent) previewCache.set(roomId,trim(recent.text,50));
  const query=$("roomSearchInput").value.trim().toLowerCase();
  const rooms=state.rooms.filter(r=>(showArchived||!r.archived)&&r.name.toLowerCase().includes(query));
  const tag=JSON.stringify([roomId,rooms,query,previewCache.get(roomId),showArchived]);
  if(roomVersion===tag) return;
  roomVersion=tag;$text("roomCountBadge",String(rooms.length).padStart(2,"0"));
  $("btnToggleArchived").classList.toggle("active",showArchived);
  $("btnToggleArchived").setAttribute("aria-pressed",String(showArchived));
  const list=$("roomList");list.replaceChildren();
  if(!rooms.length) list.append(div("empty-state","没有符合条件的频道"));
  for(const r of rooms) {
    const cur=r.id===roomId?" active":"";
    const row=div("room-item-shell"+cur+(r.archived?" is-archived":""));row.setAttribute("role","listitem");
    const card=btn("",()=>switchRoom(r.id),"room-item"+cur);
    card.append(add(div("room-item-top"),add(span("room-item-title-wrap"),span("room-item-title",r.name)),span("room-item-time",time(r.updated))),
      div("room-item-preview",previewCache.get(r.id)||"Codex × WorkBuddy"),
      add(div("room-item-bottom"),span("room-tag",r.archived?"已归档":r.id==="local"?"默认频道 · MCP":"独立频道")));
    row.append(card,btn("•••",()=>roomEditor(r),"room-quick-btn","管理频道 "+r.name));list.append(row);
  }
}
on("btnNewRoom",()=>roomEditor());
on("btnToggleArchived",()=>{showArchived=!showArchived;drawRooms();});
$("roomSearchInput").oninput=drawRooms;


function nearEnd() {return stream.scrollHeight-stream.scrollTop-stream.clientHeight<90;}
function scrollEnd() {stream.scrollTop=stream.scrollHeight;show("btnBackToBottom",false);}
stream.onscroll=()=>show("btnBackToBottom",!nearEnd());
on("btnBackToBottom",scrollEnd);
function search() {
  show("inRoomSearchBar");$("inRoomSearchInput").focus();$("inRoomSearchInput").select();
}
function resetSearch() {
  show("inRoomSearchBar",false);
  $("inRoomSearchInput").value=$("inRoomSearchSender").value="";drawMessages();
}
on("btnRoomSearchToggle",()=> $("inRoomSearchBar").classList.contains("hidden") ?search():resetSearch());
on("btnCloseInRoomSearch",resetSearch);
$("inRoomSearchInput").oninput=drawMessages;
$("inRoomSearchSender").onchange=drawMessages;
for(const [id,n] of Object.entries(names)) $("inRoomSearchSender").add(new Option(n,id));
document.addEventListener("keydown",e=>{
  if(panel.open) return;
  if ((e.ctrlKey||e.metaKey)&&e.key.toLowerCase()==="f"){e.preventDefault();search();}
  if(e.key==="Escape") {hideMention();resetSearch();collapse();}
});
function jump(id) {
  closeModal();collapse();resetSearch();
  const n=$$("article.msg-row").find(n=>n.dataset.mid===id);
  if(!n) return toast("此消息不在已加载的记录内。");
  n.scrollIntoView({block:"center",behavior:"smooth"});n.classList.add("highlight-flash");
  setTimeout(()=>n.classList.remove("highlight-flash"),1850);
}
async function copyText(s) {
  try {await navigator.clipboard.writeText(s);toast("已复制");}
  catch {modal("复制文本");const box=field("文本",s,"area",500000);box.readOnly=true;body.append(para("浏览器限制了自动复制。已选中文本，可按 Ctrl+C 复制。"),box);box.focus();box.select();}
}
function setReply(m) {
  reply=m;show("replyQuoteBar",!!m);
  $text("replyQuoteSender",m?name(m.sender):"");$text("replyQuoteSnippet",trim(m?.text));
}
on("btnCancelReply",()=>setReply(null));
function jobTitle(j) {
  return (j.mode==="direct"?name(j.target):name(j.mode))+" · "+(statuses[j.status]||"待处理")+(active(j)?" "+j.step+"/"+j.steps:"");
}
const resuming=new Set();
const resumable=j=>j?.status==="failed"||j?.status==="cancelled";
const canResume=j=>j.resume==="desktop"&&j.needed?.length>0&&j.needed.every(dutyReady);
const resumeLabel=j=>"从第 "+(j.completed+1)+" 步继续";
const displayActor=a=>a==="codex"?"ChatGPT":name(a);
function progressText(j){
  if(j.resume==="legacy")return "旧版讨论请核对已收到的回复，再重新发起。";
  if(j.resume==="peer")return "请在发起端核对后再操作。";
  if(j.resume!=="desktop")return "";
  if(resumable(j))return "已保存 "+j.completed+" / "+j.steps+" 步。"+(j.completed?"继续时只发送未完成的步骤。":"请先核对两端是否已有回复。");
  if(j.delivery==="claimed")return "已接单，正在回复";
  if(j.delivery==="waiting")return "等待接单";
  return "";
}
async function retryJob(j){
  if(resuming.has(j.id))return;
  const latest=state.jobs.find(v=>v.id===j.id);
  if(!resumable(latest)||latest.attempt!==j.attempt)return toast("任务状态已变化，请查看最新进度。");
  if(j.resume==="desktop"&&!canResume(latest))return quickSetup(latest);
  resuming.add(j.id);
  try{
    await act("retry",{id:j.id,attempt:j.attempt},()=>{autoScroll=true;closeModal();});
  }finally{resuming.delete(j.id);}
}
function jobButtons(j) {
  const id=j.id;
  if(active(j)) return [btn("停止",()=>act("stop",{id}),"msg-act-btn bc-danger")];
  if(!resumable(j)||j.resume==="peer"||j.resume==="legacy")return [];
  if(j.resume==="desktop"){
    const ready=canResume(j);
    return [btn(ready?resumeLabel(j):"恢复值班并继续",()=>ready?retryJob(j):quickSetup(j),"msg-act-btn pinned")];
  }
  return [
    btn("检查设置",()=>(j.mode==="discuss"||state.collaboration?.desktop_pair&&j.mode==="relay")?quickSetup():agentSettings((j.mode!=="direct" && primary.find(a=>!mainActor(a).available))||j.actor||j.target||j.lead||"codex"),"msg-act-btn"),
    btn("重试",()=>retryJob(j),"msg-act-btn pinned")
  ];
}
function jobHistory() {
  if(!state) return;
  modal("任务记录","JOBS · "+room().name,"jobs");drawHistory();
}
function drawHistory() {
  const stamp=JSON.stringify([state.jobs,state.messages.length,primary.map(dutyReady)]);
  if(modalVersion===stamp) return;
  const top=body.scrollTop;
  modalVersion=stamp;body.replaceChildren();
  if(!state.jobs.length) body.append(para("本频道还没有自动任务。"));
  for(const j of orderedJobs()) {
    const m=state.messages.find(m=>m.id===j.message_id);
    body.append(block(el("strong","",jobTitle(j)),para(trim(m?.text,230)),j.detail&&para(j.detail),progressText(j)&&para(progressText(j)),
      line(m&&btn("定位消息",()=>jump(m.id),"msg-act-btn"),...jobButtons(j))));
  }
  body.scrollTop=top;
}
on("btnHistory",jobHistory);on("showAllJobs",jobHistory);
function orderedJobs() {
  const order=new Map(state.messages.map((m,i)=>[m.id,i]));
  return [...state.jobs].sort((a,b)=>Number(active(b))-Number(active(a)) || (order.get(b.message_id)??-1)-(order.get(a.message_id)??-1));
}
function welcome() {
  const demo=state.preview;
  const ready=canDiscuss();
  const n=div("studio-intro");
  n.append(add(div("intro-duo"),avatar("codex","msg-avatar codex"),span("intro-cross","×"),avatar("workbuddy","msg-avatar antigravity")),
    el("h2","","Codex × WorkBuddy"),
    para(demo?"输入问题，预览两位助手轮流回应、汇总结果的过程。":ready?"两个桌面端均已值班，可直接发送问题。":pairProblem()?.heading||setupHint()),
    line(btn(ready?"双人讨论":"双人设置",ready?()=>pick("discuss"):quickSetup,"model-capsule-trigger"),
      btn("专家中心",experts,"keycap-pill"),btn("使用说明",guide,"keycap-pill")));
  return n;
}
function drawMessages() {
  if(!state) return;
  const term=$("inRoomSearchInput").value.trim().toLowerCase(), sender=$("inRoomSearchSender").value;
  const key=JSON.stringify([state.messages,state.jobs,state.collaboration?.transcripts,state.collaboration?.desktop_pair,state.collaboration?.mirror,mainActor("workbuddy").waiting,mainActor("codex").waiting,sender,term,state.preview,primary.map(a=>mainActor(a).available),connectionKey(),chatPending(),wbPending(),pairAction,installingPair]);
  if(messageVersion===key && !autoScroll) return;
  messageVersion=key;
  const bottom=nearEnd()||autoScroll, top=stream.scrollTop;
  autoScroll=false;
  const filtered=state.messages.filter(m=>(!sender||sender===m.sender)&&(!term||(m.text+" "+name(m.sender)).toLowerCase().includes(term)));
  const byId=new Map(state.messages.map(m=>[m.id,m]));
  const jobs=new Map(state.jobs.map(j=>[j.message_id,j]));
  $text("inRoomSearchCount",filtered.length+" 条");
  const frag=document.createDocumentFragment();let prev="";
  if(!filtered.length) frag.append(sender||term?div("empty-state","没有匹配的消息"):welcome());
  for (const m of filtered) {
    const dt=day(m.ts);
    if(prev!==dt){frag.append(add(div("date-divider"),span("",dt)));prev=dt;}
    const senderClass=({codex:"codex",workbuddy:"antigravity",user:"user"})[m.sender]||"agent";
    const j=jobs.get(m.id), row=el("article","msg-row from-"+senderClass+(m.conclusion?" is-decision":""));
    row.dataset.mid=m.id;
    const col=div("msg-body-col"), bubble=div("msg-bubble"), meta=div("msg-meta");
    meta.append(span("msg-name",name(m.sender)));
    if(m.stage) meta.append(span("msg-role-note",m.stage));
    const quoted=byId.get(m.reply_to);
    if(m.job_id && quoted && m.sender!=="user") meta.append(btn("↩",()=>jump(quoted.id),"job-origin","回到提问"));
    if(m.conclusion) meta.append(span("decision-tag","★ 结论"));
    meta.append(span("msg-time",time(m.ts)));
    if(quoted && !m.job_id) bubble.append(btn(name(quoted.sender)+" · "+trim(quoted.text,90),()=>jump(quoted.id),"bubble-quote"));
    bubble.append(div("msg-text",m.text));
    const actions=div("msg-actions");
    actions.append(btn("引用",()=>{setReply(m);input.focus();},"msg-act-btn"),
      btn("复制",()=>copyText(m.text),"msg-act-btn"),
      btn(m.conclusion?"取消结论":"标为结论",()=>act("conclusion",{room_id:roomId,id:m.id,enabled:!m.conclusion}),"msg-act-btn"+(m.conclusion?" pinned":"")));
    col.append(meta,bubble);
    if(j) {
      const bad=j.status==="failed"||j.status==="cancelled";
      const label=div("bc-job"+(bad?" failed":""));
      label.append(span("",jobTitle(j)));
      if(j.detail && (bad||active(j))) label.append(span("",j.detail));
      if(progressText(j))label.append(span("step-detail",progressText(j)));
      col.append(label);actions.append(...jobButtons(j));
      const log=state.collaboration?.transcripts?.find(t=>t.job_id===j.id);
      if(log){
        label.append(btn("查看全文",()=>openTranscript(log,false),"text-link-btn transcript-link"));
        if(log.detail)label.append(span("transcript-detail",log.detail));
      }
      if(bad||active(j)) actions.classList.add("bc-visible");
    } else if(m.status==="pending" || m.status==="claimed"){
      col.append(div("bc-job","旧任务 · "+(m.status==="pending"?"尚未领取":"已领取")));
      actions.append(btn("取消旧任务",()=>act("cancel",{id:m.id}),"msg-act-btn bc-danger"));
      actions.classList.add("bc-visible");
    }
    col.append(actions);row.append(avatar(m.sender,"msg-avatar "+senderClass),col);frag.append(row);
  }
  stream.replaceChildren(frag);
  if(bottom) scrollEnd(); else stream.scrollTop=top;
  show("btnBackToBottom",!nearEnd());
}
function jobBar() {
  liveJob=state.jobs.find(j=>j.status==="running") || state.jobs.find(active);
  show("liveStatusBar",!!liveJob);
  document.body.dataset.activeActor=liveJob?.actor==="workbuddy"?"antigravity":liveJob?.actor||"idle";
  $("signalBridge").classList.toggle("active",!!liveJob);
  $("activeRoomStatusPill").className="state-indicator "+(liveJob?"running":"idle");
  $text("activeRoomStatusPillLabel",liveJob?"进行中":state.preview?"模拟":"空闲");
  if(liveJob) {
    const actor=liveJob.actor||liveJob.lead||liveJob.target;
    const progress=progressText(liveJob);
    const left=Math.max(0,Math.ceil((liveJob.expires||0)-Date.now()/1000));
    const clock=left?Math.floor(left/60)+":"+String(left%60).padStart(2,"0"):"";
    $text("liveStatusActor",liveJob.resume==="desktop"?displayActor(actor):name(actor));
    $text("liveStatusDetail",progress?progress+(clock?" · 本步还可等待 "+clock:""):liveJob.detail||jobTitle(liveJob));
    $text("liveStatusTimer",liveJob.step+" / "+liveJob.steps);
  }
}
on("btnStopTask",()=>{if(liveJob) act("stop",{id:liveJob.id});});
function modelText(a,paired=false) {
  const ag=mainActor(a);
  if(state.preview) return "预览示例";
  if(paired&&(mode==="discuss"||state.collaboration?.desktop_pair)) return pairModelText(a);
  if(a==="codex"&&paired&&state.collaboration?.mirror) return ag.model||"Codex CLI";
  if(a==="workbuddy"&&paired&&state.collaboration?.mirror) return "双人 · 本地助理";
  if(a==="workbuddy") return routeNames[ag.route] || "自动选择";
  return ag.model||({cli:"本机 CLI",api:"API",web:"网页入口"})[ag.kind]||"本机助手";
}
function badge(a) {
  const ag=mainActor(a);
  if(web(a)) return ag.native?"桌面入口":"网页入口";
  if(state.preview) return "模拟";
  if(ag.waiting && ag.available && (!ag.route || ["desktop","auto"].includes(ag.route))) return "值班中";
  if(ag.available) return ag.configured && ["api","workbuddy"].includes(ag.kind)?"已配置":"已检测";
  if(ag.configured) return "待检查";
  return "待设置";
}
function memberRow(a,handler) {
  const b=btn("",handler||(()=>agentSettings(a)),"ext-assist-row");
  b.append(avatar(a),span("ext-assist-name",name(a)),span("ext-assist-badge"+(mainActor(a).available&&!web(a)?" is-ready":""),badge(a)+" ›"));
  return b;
}
function drawAgents() {
  const k=JSON.stringify([mode,state.agents,state.preview,state.collaboration?.mirror,state.collaboration?.desktop_pair,state.pair_options?.selection,liveJob?.actor,lead,state.note,state.jobs,state.messages.filter(m=>m.conclusion),state.clients,state.selftest]);
  if(k===agentVersion) return;
  agentVersion=k;
  $("agentDialGrid").replaceChildren();
  for(const a of primary) {
    const busy=liveJob?.actor===a;
    const paired=mode==="discuss"||state.collaboration?.desktop_pair;
    const card=btn("",()=>paired?pairModels():agentSettings(a),"agent-dial-card dial-"+(a==="codex"?"cdx":"agy"),"设置 "+name(a)+(paired?" 模型与思考":" 自动接单"));
    card.append(add(div("dial-top"),avatar(a,"dial-avatar"),span("dial-led"+(busy?" fast":""),busy?"处理中":mode==="discuss"||a==="workbuddy"&&paired?(dutyReady(a)?"正在值班":"未值班"):badge(a))),
      div("dial-badge",name(a)),div("dial-role",a===lead?"主讲与汇总":"讨论与复核"),div("dial-model",modelText(a,true)),
      add(div("dial-foot"),span("",a===lead?"先发言":"后发言"),span("","设置 ›")));
    $("agentDialGrid").append(card);
  }
  $text("memberCountBadge",Object.keys(names).length);
  $("detailMembers").replaceChildren(...extra.map(a=>memberRow(a)));
  const recent=orderedJobs().slice(0,3);
  $("activeJobs").replaceChildren(...(recent.length?recent.map(j=>btn(jobTitle(j),()=>jump(j.message_id),"file-row bc-job-row")):[div("empty-state","暂无任务")]));
  $("telemetry").replaceChildren(kv("本机自检",state.preview?"模拟环境":state.selftest),
    kv("已载入消息",state.messages.length+" 条"),...primary.map(a=>kv(name(a)+" MCP",clientStatus(a))));
  const pinned=state.messages.filter(m=>m.conclusion).reverse();
  $text("decisionTabCount",pinned.length);$text("pinnedDecisionCount",String(pinned.length).padStart(2,"0"));
  $text("ownerNoteCount",state.note?"01":"00");
  $("decisionList").replaceChildren(...(pinned.length?pinned.map(m=>add(btn("",()=>jump(m.id),"archive-item"),
    span("archive-item-head",name(m.sender)+" · "+stamp(m.ts)),span("archive-item-text",m.text))):[div("empty-state","尚未标记结论")]));
  $("ownerNoteList").replaceChildren(add(btn("",editNote,"archive-item"),span("archive-item-head",state.note?"编辑便签":"＋ 新建便签"),state.note&&span("archive-item-text",state.note)));
}
function editNote() {
  modal("群主备忘便签","OWNER NOTES · "+room().name);
  const n=field("本机便签",state.note,"area",12000);
  body.append(para("只在本机保存。发送任务、导出消息和生成交接单都不会包含这段文字。"),n,
    line(btn("取消",closeModal),btn("保存便签",()=>act("note",{room_id:roomId,text:n.value},closeModal),"btn-primary")));
  n.focus();
}


// Native threads, WorkBuddy's catalog and the per-channel selection for the next eligible task.
const selections=new Map();
const kinds={expert:"专家",team:"专家团",connector:"连接器"};
const useScope=target=>["workbuddy","discuss","relay"].includes(target);
const cards=()=>state?.collaboration?.cards||[];
const entryFor=id=>cards().find(c=>c.id===id);
const cardNames=scope=>[scope.expert,...scope.connectors].filter(Boolean).map(id=>entryFor(id)?.name||"已移除");
function scopeProblem(scope) {
  if(!state?.collaboration) return "协作目录暂不可用，请重新检查选择。";
  if(scope.expert&&(!entryFor(scope.expert)||entryFor(scope.expert).kind==="connector")) return "所选专家或团队已移除，请重新选择。";
  if(scope.connectors.some(id=>entryFor(id)?.kind!=="connector"||!entryFor(id)?.allowed))
    return "已选连接器被移除或撤销授权，请重新选择。";
  return "";
}
function drawScope(){
  const col=state?.collaboration;
  $("collabLinks").hidden=!col;
  $("mirrorQuick").hidden=!col||!("mirror" in col);
  const desktop=mode==="discuss"||col?.desktop_pair;
  $("pairModelsQuick").hidden=!desktop;
  const quickLabel=desktop?((mode==="discuss"?canDiscuss():onDuty())?"双人设置 · 正在值班":dutyPending()?"双人设置 · 等待接单":"双人设置 · 未值班"):col?.mirror?"双人设置 · 全文已开启":"双人设置";
  if($("mirrorQuick").textContent!==quickLabel)$text("mirrorQuick",quickLabel);
  $("mirrorQuick").classList.toggle("active",!!(col?.mirror||desktop));
  const s=selections.get(roomId);
  $("pickedScope").hidden=!s||!state;
  if(!s||!state) return;
  const names=cardNames(s).join("、");
  const prefix=scopeProblem(s)?"选择已失效":useScope(mode)?"下一条":"已暂存，仅供双人或 WorkBuddy 使用";
  $text("editScope",prefix+" · "+names);
  $("editScope").title=names;
  $("clearScope").disabled=$("editScope").disabled=!!sending;
}
function clearScope(){
  selections.delete(roomId);drawScope();
  if(panel.open&&modalKey==="catalog") drawCatalog();
}
function selectCard(c) {
  if(sending) return toast("请等待本次消息发送完成。");
  const old=selections.get(roomId)||{expert:"",connectors:[]};
  const s={expert:old.expert,connectors:[...old.connectors]};
  if(c.kind==="connector"){
    if(s.connectors.includes(c.id)) s.connectors=s.connectors.filter(id=>id!==c.id);
    else {
      if(!c.allowed) return authorize(c);
      if(s.connectors.length>=3) return toast("每条任务最多选择 3 个连接器。");
      s.connectors.push(c.id);
    }
  } else s.expert=s.expert===c.id?"":c.id;
  if(s.expert||s.connectors.length) selections.set(roomId,s);else selections.delete(roomId);
  drawScope();drawCatalog();
}
function forgetEntry(id) {
  for(const [rid,s] of selections) {
    if(s.expert===id) s.expert="";
    s.connectors=s.connectors.filter(v=>v!==id);
    if(!s.expert&&!s.connectors.length)selections.delete(rid);
  }
  drawScope();
}
function collaborate(data,then) {
  if(!state?.collaboration||!online) return toast("工作台尚未连接，请稍后重试。");
  return act("collab",data,then,30000);
}
const threadOp=(op,actor,then)=>collaborate({op,room_id:roomId,actor},then);
function settingSwitch(field,label,details) {
  const value=!!state.collaboration[field];
  const action=()=>{
    const set=then=>collaborate({op:"set",room_id:roomId,field,value:!value},then);
    if(field==="duplex"&&!value){
      confirmAction("开启双端互调？","全局生效，仅默认频道接受委派。已连接的 Codex 与 WorkBuddy 可通过本机 MCP 检索专家、专家团和已授权连接器，向对方委派文字任务并交回结果。任务文字会发给对方，调用可能消耗两端额度。关闭后将停止尚未完成的互调任务。","确认开启",()=>set(nativeThreads),nativeThreads);
    }else if(field==="mirror"&&!value){
      confirmMirror();
    }else if(field==="intent"&&!value){
      confirmAction("按用途匹配连接器？","这是一项全局授权。需同时开启自动检索，并逐项允许只读。只有你本次输入了查询要求（如查、看、搜索、核对），命中手动填写的至少两个字的标签，且只有一个匹配结果时，才会按用途申请查询。模型回复、引用和专家依赖不能授权。查询内容和结果可能发送给相应服务以及本次讨论的双方。","确认按用途匹配",()=>set(returnToCatalog),returnToCatalog);
    }else set();
  };
  const b=btn(value?"已开启":"已关闭",action,"keycap-pill"+(value?" active":""));
  b.setAttribute("role","switch");b.setAttribute("aria-label",label);b.setAttribute("aria-checked",String(value));
  return add(div("collab-setting"),add(div(""),el("strong","",label),para(details)),b);
}
function nativeThreads(){
  if(!state?.collaboration) return;
  modal("原生会话","NATIVE · "+room().name,"native");
  drawNative();
}
const assistantLabels={unconfigured:"未授权",inactive:"未启用",checking:"自检中",online:"在线",offline:"离线",error:"检查失败"};
function loginIssuer(service){
  const issuer=service?.issuer;
  if(typeof issuer!=="string"||issuer.length>261||!/^https:\/\/(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$/.test(issuer))return "";
  try {return new URL(issuer).hostname?issuer:"";} catch {return "";}
}
function authorizeAssistant(issuer,back){
  if(state.preview)return;
  if($("assistantToken")?.value)return toast("请先保存或清空手工输入的访问令牌。");
  const submit=()=>{
    const service=mainActor("workbuddy").login_service;
    if(state.preview||!issuer||loginIssuer(service)!==issuer||!["ready","success","error"].includes(service.status)){
      back();return toast("授权服务或状态已改变，请重新核对。");
    }
    collaborate({op:"authorize",issuer},back);
  };
  confirmAction("授权本地助理？","请确认是你本人发起，且你已核对并信任管理员提供的服务域名。\n\n"+issuer+
    "\n\n请在系统浏览器核对域名和核对码，一致后再到 WorkBuddy 官方授权页确认。仅申请本地助理的读取和发消息权限。上面的服务会参与授权和续期，凭据由 Windows 在本机加密保存。授权成功后接单通道将切换为「本地助理」。","继续授权",submit,back);
}
function loginPanel(back){
  const service=mainActor("workbuddy").login_service;
  const issuer=loginIssuer(service);
  if(!issuer||service.status==="disabled"||state.preview){
    const note=para("手动填写的访问令牌过期后需自行更新。自动续期需要管理员配置 WorkBuddy 开放平台授权服务。");
    if(state.preview&&issuer)note.prepend("模拟预览已禁用真实授权。");
    if(!state.preview&&service?.status==="error"&&service.detail&&!issuer)note.prepend(service.detail+" ");
    return note;
  }
  const pending=service.status==="pending";
  const action=pending?btn("取消授权流程",()=>collaborate({op:"cancel_login"}),"keycap-pill"):
    btn("授权本地助理",()=>authorizeAssistant(issuer,back),"keycap-pill active");
  const host=el("bdi","login-issuer",issuer);host.dir="ltr";
  const status={pending:"等待本人确认",success:"已授权",error:"授权失败",ready:"可授权"}[service.status]||"待检查";
  return add(div("assistant-login"),line(el("strong","","管理员授权服务"),span("assistant-badge "+(service.status==="success"?"online":service.status),status),action),
    host,service.detail&&para(service.detail));
}
function drawMirrorLogin(){
  const slot=$("mirrorLogin");
  const key=JSON.stringify([state.preview,mainActor("workbuddy").login_service]);
  if(!slot||key===modalVersion)return;
  modalVersion=key;slot.replaceChildren(loginPanel(confirmMirror));
}
function assistantPanel(assistant) {
  const a=assistant||{state:"unconfigured",detail:"请先设置 WorkBuddy 本地助理。"};
  const check=btn(a.state==="checking"?"检查中…":"检查本地助理",()=>collaborate({op:"probe"}),"keycap-pill");
  check.disabled=a.state==="checking";
  const tools=line(check,btn("WorkBuddy 接单设置",()=>agentSettings("workbuddy"),"keycap-pill"),btn("Codex 登录设置",()=>agentSettings("codex"),"keycap-pill"));
  const detail=line(el("strong","","免值班接入"),span("assistant-badge "+a.state,"本地助理 · "+(assistantLabels[a.state]||"待检查")),
    a.checked&&span("compose-info","上次自检 "+stamp(a.checked)));
  const box=block(detail,para(a.detail||"自检仅检查本地助理是否在线。"),tools);
  box.id="assistantAccess";
  const wb=mainActor("workbuddy"),cdx=mainActor("codex"),issues=[];
  if(!state.preview){
    if(cdx.login_status)box.append(para(cdx.login_status));
    if(!cdx.configured)issues.push("请安装并登录 Codex CLI");
    if(wb.route&&!["auto","openapi"].includes(wb.route)) issues.push("请把 WorkBuddy 接单通道改为「自动选择」或「本地助理」");
    if(!wb.configured||a.state==="unconfigured")issues.push("请用本人的账号授权本地助理");
    if(a.state==="offline")issues.push("请确认 WorkBuddy 已启动、已登录且本地助理在线");
  }
  if(issues.length) box.append(para(issues.join("。")+"。"));
  box.append(loginPanel(nativeThreads));
  box.append(para("接力留全文固定使用 Codex CLI 与 WorkBuddy 本地助理。助理的多个入口共用历史。WorkBuddy Code 命令行可单独免值班接单，其会话可能不会出现在桌面对话中。"));
  return box;
}
function confirmMirror(){
  if(!state?.collaboration||!("mirror" in state.collaboration))return;
  const rid=roomId;
  if(state.collaboration.mirror) return nativeThreads();
  modal("启用免值班协作？","双端留全文 · "+room().name,"mirror");
  const slot=div("");slot.id="mirrorLogin";
  body.append(
    para("本频道会开启会话保留，并关闭接力的桌面值班接单。自动打开 Codex 的设置保持不变。双人接力固定使用 Codex 持久会话与 WorkBuddy 本地助理。双人讨论仍使用两端桌面值班。"),
    block(el("strong","","首次接入"),
      para("请由本人登录 Codex CLI，在 WorkBuddy 选择「自动选择」或「本地助理」并完成首次授权。完成后下次打开会自动接入。"),
      line(btn("Codex 登录设置",()=>agentSettings("codex")),btn("WorkBuddy 接单设置",()=>agentSettings("workbuddy"))),slot),
    block(el("strong","","共享范围与费用"),
      para("双方都将收到本次问题、发言人、阶段、答复与结论，包括讨论中出现的查询结果。本地助理多个入口共用历史。不会新增连接器授权。"),
      para("完成后会向另一方补交全文并请求简短回执，额外调用 1 次，可能消耗额度。超过 40,000 字时仅在本机保留完整记录。请以回执为准，客户端是否显示需在各端核对。")),
    line(btn("取消",nativeThreads),btn("确认启用",()=>collaborate({op:"set",room_id:rid,field:"mirror",value:true},nativeThreads),"btn-primary")));
  if(state.preview)body.prepend(para("仅模拟本频道操作，不使用真实账号，也不会产生调用费用。"));
  drawMirrorLogin();
}
const standbyText="请用 bridgechat_win 的 bridgechat_standby 开始值班，不指定专家、团队或连接器。收到任务后只做文字回复，用 bridgechat_deliver 交回结果，再继续等待。收到 end 或我叫停时结束。";
const guideButton=()=>btn("详细教程 ↗",()=>act("guide"),"text-link-btn");
const dutyReady=a=>!!(state?.preview||mainActor(a).waiting&&!state?.clients?.[a]?.paused);
const onDuty=()=>dutyReady("workbuddy");
const canDiscuss=()=>primary.every(dutyReady);
const canRelay=()=>state.preview||onDuty()&&mainActor("codex").configured&&!state.clients.codex?.paused;
let pairAction="",pairDraft,modelsBack,listedCodex=false;
const pairBusy=()=>!!(pairAction||installingPair||state?.pair_options?.busy);
const wbPending=()=>pairAction==="start"||state?.pair_options?.shift?.state==="pending";
const chatPending=()=>!dutyReady("codex")&&!!state?.pair_options?.codex_pending;
const dutyPending=()=>pairAction==="chat"||pairAction==="both"||wbPending()||chatPending();
function effortText(value){
  const labels={none:"关闭",minimal:"极低",low:"低",medium:"中",high:"高",xhigh:"极高",max:"最大",ultra:"超高",persistent:"持续思考"};
  return Object.hasOwn(labels,value)?labels[value]+" ("+value+")":value;
}
function pairModelText(actor){
  if(actor==="codex"&&mode==="discuss")return "跟随 ChatGPT 桌面端";
  const s=state?.pair_options?.selection||{},wb=actor==="workbuddy";
  const model=wb?s.wb_model:s.model, effort=wb?s.wb_effort:s.effort;
  return (model||(wb?"跟随 WorkBuddy":"Codex 默认"))+(effort?" · "+effortText(effort):"");
}
async function pairRequest(action,extra={}){
  if(!state?.collaboration||!state.pair_options||state.preview||pairBusy())return;
  if(action==="start"&&(onDuty()||wbPending()))return;
  if(action==="both"&&canDiscuss())return;
  const rid=roomId;
  pairAction=action;
  draw();
  let result,error;
  try{
    result=await api("pair",{action,...extra},60000);
    if(action==="codex")listedCodex=true;
  }catch(e){error=e.message;}
  finally{
    await refresh(true);
    pairAction="";
    if(state)draw();
  }
  if(rid!==roomId)return;
  if(error||result?.detail)toast(error||result.detail);
  return result;
}
function pairModels(back=closeModal){
  if(!state?.collaboration)return quickSetup();
  const s=state.pair_options?.selection||{};
  pairDraft={model:s.model||"",effort:s.effort||"",wb_model:s.wb_model||"",wb_effort:s.wb_model?s.wb_effort||"":""};
  modelsBack=back;
  modal("模型与思考","本频道双人任务 · "+room().name,"pairModels",roomId);
  drawPairModels();
  if(mode==="relay"&&!listedCodex&&!pairBusy())pairRequest("codex");
}
function drawPairModels(){
  if(modalId!==roomId||!state.collaboration)return closeModal();
  const info=state.pair_options||{},s=pairDraft;
  const version=JSON.stringify([s,info,pairAction,state.preview]);
  if(version===modalVersion)return;
  modalVersion=version;
  const top=body.scrollTop;
  const disabled=pairBusy()||dutyPending()||!state.pair_options||state.preview;
  const codex=info.codex||[],preferred=codex.find(m=>m.default);
  const chosen=s.model?codex.find(m=>m.model===s.model):preferred;
  const choose=(title,key,initial,list,onChange)=>{
    const items=new Map([["",initial],...list]);
    if(s[key]&&!items.has(s[key]))items.set(s[key],s[key]+"（已保存）");
    const control=dropdown(title,Object.fromEntries(items),s[key],value=>{
      s[key]=value;
      if(onChange)onChange(value);
      drawPairModels();
    });
    control.disabled=disabled||items.size===1;
    return label(title,control);
  };
  const efforts=(values=[])=>(values||[]).map(e=>[e,effortText(e)]);
  const refreshList=(actor,title)=>{
    const b=btn(pairAction===actor?"正在读取…":title,()=>pairRequest(actor),"text-link-btn");
    b.disabled=disabled||dutyPending();
    return b;
  };
  const wbEfforts=s.wb_model?info.wb_efforts?.[s.wb_model]:[];
  const wbModels=[...new Set([...(info.wb||[]),info.wb_current].filter(Boolean))];
  const codexSettings=mode!=="relay"?block(el("strong","","ChatGPT 桌面端 · Codex"),
    para("模型和思考程度跟随 ChatGPT 值班对话，请在该对话里选择。已保存的命令行偏好不会用于双人讨论。")):block(line(el("strong","","Codex"),refreshList("codex","刷新 Codex 模型")),
    add(div("model-fields"),
      choose("Codex 模型","model",preferred?"默认 · "+(preferred.name||preferred.model):"使用默认模型",
        codex.map(m=>[m.model,m.name||m.model]),()=>{s.effort="";}),
      choose("Codex 思考强度","effort",chosen?.default_effort?"默认 · "+effortText(chosen.default_effort):"使用默认强度",efforts(chosen?.efforts))));
  const wbSettings=block(line(el("strong","","WorkBuddy 桌面版"),refreshList("workbuddy","刷新 WorkBuddy 模型")),
    para("刷新列表或选择模型时会短暂打开 WorkBuddy 窗口，不发送消息。"),
    add(div("model-fields"),
      choose("WorkBuddy 模型","wb_model",info.wb_current?"跟随客户端 · "+info.wb_current:"跟随客户端",
        wbModels.map(m=>[m,info.wb_free?.includes(m)?m+" · 限时免费":m]),value=>{
          s.wb_effort="";
          if(value)pairRequest("efforts",{wb_model:value});
        }),
      choose("WorkBuddy 思考强度","wb_effort",!s.wb_model?"先选择具体模型":pairAction==="efforts"?"正在读取…":"跟随客户端",efforts(wbEfforts))),
    !disabled&&!info.wb?.length&&para("点「刷新 WorkBuddy 模型」读取桌面端可选项。"),
    s.wb_model&&!disabled&&!wbEfforts?.length&&line(para("暂未读到可选强度。"),
      btn("重读强度",()=>pairRequest("efforts",{wb_model:s.wb_model}),"text-link-btn")));
  const save=btn(pairAction==="save"?"正在保存…":"保存设置",async()=>{
    const back=modelsBack;
    const result=await pairRequest("save",{room_id:roomId,...s});
    if(result&&modalKey==="pairModels"&&pairDraft===s){
      back();
      toast(result.detail||"已保存本频道的模型与思考设置。");
    }
  },"btn-primary");
  save.disabled=disabled||dutyPending();
  body.replaceChildren(para("更换 WorkBuddy 模型后，请重新开启该端的值班。"),
    codexSettings,wbSettings,line(btn("返回",modelsBack),save));
  if(state.preview||!state.pair_options)body.prepend(para(state.preview?"模拟预览不读取或更改真实模型。":"暂未取得模型设置，请稍后刷新。"));
  if(dutyPending())body.append(para("正在等待接单，请稍后再修改设置。"));
  if(info.notice)body.append(para(info.notice));
  body.scrollTop=top;
}
on("pairModelsQuick",()=>pairModels());
// Heartbeats update last_seen every few seconds. Never replace a focused setup
// button until a field that actually affects the next action has changed.
function connectionKey(){
  return primary.map(a=>{
    const c=state?.clients?.[a]||{};
    return [!!c.registered,!!c.launch,!!c.paused,!!c.error];
  });
}
function pairProblem(actors=primary){
  if(!state||state.preview)return null;
  for(const a of actors){
    const c=state.clients[a]||{},title=displayActor(a);
    if(dutyReady(a))continue;
    if(c.paused)return {actor:a,heading:title+" 已暂停",hint:"请先在连接设置中恢复接入。",label:"检查 "+title};
    if(c.error)return {actor:a,heading:title+" 连接异常",hint:c.detail||"请先检查连接设置。",label:"检查 "+title};
    if(!c.launch)return {actor:a,heading:"未找到 "+title,hint:"如果已经安装，请打开客户端后重新检测。缺少客户端时，可重新运行三合一安装包补装。",label:"重新检测 "+title,detect:true};
  }
  return null;
}
const needConfig=actors=>actors.filter(a=>!dutyReady(a)&&!state?.clients?.[a]?.registered);
const startAction=actors=>actors.length!==1?"both":actors[0]==="codex"?"chat":"start";
async function configureAndStart(actors){
  if(pairBusy()||pairProblem(actors)||state.preview)return;
  const rid=roomId,job=resumeJobId;
  const valid=()=>panel.open&&modalKey==="quickPair"&&rid===roomId&&job===resumeJobId&&!pairProblem(actors);
  installingPair=true;draw();
  try{
    for(const client of needConfig(actors)){
      if(!valid())return;
      if(!await act("sync",{client,action:"auto"}))return;
    }
  }finally{installingPair=false;draw();}
  if(!valid()||!online)return;
  if(needConfig(actors).length)return toast("连接还没准备好，请检查两端登录与信任提示。");
  if(!actors.every(dutyReady))await pairRequest(startAction(actors),{room_id:rid});
}
function dutyButton(compact=false,both=true,actors=primary){
  const wb=!actors.includes("workbuddy")||onDuty(),chat=!actors.includes("codex")||dutyReady("codex"),issue=both&&pairProblem(actors);
  const pending=both?(wb||wbPending())&&(chat||chatPending()):wbPending();
  const configure=both&&needConfig(actors).length>0;
  const label=!both?"一键开启值班":wb?"开启 ChatGPT 值班":chat?"开启 WorkBuddy 值班":"开启双方值班";
  const title=issue?"检查连接":installingPair?"正在配置…":["both","chat","start"].includes(pairAction)?"正在开启…":pending?"等待接单 · 刷新":configure?"配置并开启值班":label;
  const b=btn(title,()=>{
    if(issue)return quickSetup();
    if(pending)return refresh(true);
    if(configure)return compact?quickSetup():configureAndStart(actors);
    return pairRequest(both?startAction(actors):"start",{room_id:roomId});
  },compact?"keycap-pill duty-alert":pending?"btn-secondary":"btn-primary");
  b.disabled=!!(pairBusy()||!state?.pair_options||state.preview||(!both&&state.clients.workbuddy?.paused));
  b.title=issue?issue.heading:pending?"只刷新接单状态，不重发口令":!both||chat?"在 WorkBuddy 中自动发送固定值班口令":wb?"在 ChatGPT 预填值班口令，请点发送。":"自动开启 WorkBuddy，并在 ChatGPT 预填值班口令。请在 ChatGPT 点发送。";
  return b;
}
async function copyDuty(){
  try{await navigator.clipboard.writeText(standbyText);}
  catch{
    modal("复制值班口令","请复制下方内容，在 WorkBuddy 新对话粘贴并发送");
    const t=field("值班口令",standbyText,"area",1000);
    t.readOnly=true;body.append(t,line(btn("返回",quickSetup),btn("打开 WorkBuddy",()=>act("open",{client:"workbuddy"},quickSetup),"btn-primary")));
    t.focus();t.select();return;
  }
  if(state.clients.workbuddy?.launch)await act("open",{client:"workbuddy"});
  toast("口令已复制。在 WorkBuddy 新对话按 Ctrl + V，再按回车。");
}
let resumeJobId="";
function quickSetup(job=null){
  if(!state?.collaboration)return;
  resumeJobId=job?.resume==="desktop"?job.id:"";
  modal(resumeJobId?"继续上次讨论":"开始双人讨论","双人设置 · "+room().name,"quickPair",roomId);
  drawPair();
}
function setupHint(actors=primary){
  if(actors.length===1){
    if(actors[0]==="codex")return (chatPending()||pairAction==="chat")?"请在 ChatGPT 新对话确认预填口令并点一次「发送」，等待接单。":"只剩定稿。开启 ChatGPT 值班后，确认预填口令并点一次「发送」。";
    return wbPending()?"等待 WorkBuddy 接单，请查看登录和信任提示。":"只剩定稿。先保存 WorkBuddy 草稿，再开启值班，口令会自动发送。";
  }
  if(installingPair)return "正在连接两个桌面端，原有设置会保留。";
  if(pairAction==="both")return "请让 WorkBuddy 保持在前台，等口令发送完成。";
  if(chatPending())return "请在 ChatGPT 的 Codex 新对话中确认预填口令，点一次「发送」。若已发送，请等它接单。";
  if(wbPending()&&dutyReady("codex"))return "等待 WorkBuddy 接单。请检查它是否在等你登录或确认信任，不要重复发送口令。";
  if(onDuty())return "WorkBuddy 已就绪。点下方按钮，在 ChatGPT 的 Codex 新对话中点一次「发送」。";
  if(dutyReady("codex"))return "ChatGPT 已就绪。先保存 WorkBuddy 草稿，再点下方按钮，口令会自动发送。";
  return "先登录两个桌面端，保存 WorkBuddy 草稿。点下方按钮后，WorkBuddy 自动发送口令，ChatGPT 需要你点一次「发送」。";
}
function drawPair(){
  if(modalId!==roomId||!state.collaboration)return closeModal();
  const c=state.collaboration,preview=state.preview,info=state.pair_options||{};
  const job=resumeJobId&&state.jobs.find(j=>j.id===resumeJobId);
  if(resumeJobId&&!resumable(job))return closeModal();
  const ready=job?canResume(job):preview?c.desktop_pair:canDiscuss();
  const actors=job?.needed?.length?job.needed:primary;
  const problem=!ready&&pairProblem(actors), draft=mode==="discuss"?input.value.trim():"";
  const key=JSON.stringify([roomId,c.mirror,c.desktop_pair,connectionKey(),primary.map(dutyReady),preview,
    installingPair,pairAction,pairBusy(),chatPending(),wbPending(),info.selection,info.notice,job,draft,rounds,lead,mode]);
  if(key===modalVersion)return;
  modalVersion=key;
  const top=body.scrollTop;
  const back=()=>quickSetup(job);
  const openClient=a=>btn("打开 "+displayActor(a),()=>act("open",{client:a}),"text-link-btn");
  const status=a=>{
    const client=state.clients[a]||{},online=dutyReady(a)&&(!preview||ready);
    const wait=a==="codex"?chatPending():wbPending();
    const label=online?"正在值班":client.paused?"已暂停":client.error?"连接异常":!preview&&!client.launch?"未检测到":wait?"等待接单":!preview&&!client.registered?"待配置":"未值班";
    const item=span("duty-state"+(online?" online":""),displayActor(a)+" · "+label);
    item.setAttribute("role","status");
    const row=add(div("pair-client"),avatar(a,"pair-icon"),item);
    if(!preview&&!online&&client.launch&&!client.paused&&!wait)row.append(openClient(a));
    return row;
  };
  const begin=()=>{pick("discuss");drawAgents();};
  const hasDraft=!!draft&&!job;
  const heading=job?"已保存 "+job.completed+" / "+job.steps+" 步":problem?problem.heading:
    ready?preview?"已配置双人讨论":"可以开始讨论了":dutyPending()?"正在等待接单":"让两位助手准备接单";
  const question=job?state.messages.find(m=>m.id===job.message_id)?.text:draft;
  let action,hint;
  if(ready){
    if(job){
      hint="已完成的内容会保留。请先核对桌面端是否已有新回复，避免重复调用。";
      action=btn(resumeLabel(job),()=>retryJob(job),"btn-primary");
    }else{
      hint=displayActor(lead)+" 先发言，讨论 "+rounds+" 轮，预计调用 "+callCount(rounds)+" 次。请保持两个值班对话打开。";
      action=hasDraft?btn("发送已保留的问题",()=>{begin();submit();},"btn-primary"):btn("去双人讨论",begin,"btn-primary");
    }
  }else if(preview){
    hint="模拟预览仅演示设置，不安装工具或调用真实账号。";
    action=btn("一键配置双人讨论",()=>collaborate({op:"set",room_id:roomId,field:"desktop_pair",value:true}),"btn-primary");
  }else if(problem){
    hint=(job?problem.heading+"。":"")+problem.hint;
    action=btn(problem.label,()=>problem.detect?act("sync",{client:problem.actor,action:"auto"}):mcpSettings(problem.actor,back),"btn-primary");
  }else{
    hint=setupHint(actors);
    action=dutyButton(false,true,actors);
  }
  const route=block(line(el("strong","pair-heading",heading),guideButton()),
    add(div("pair-clients"),...actors.map(status)),
    question&&div("pair-question",(job?"原问题　":"已保留　")+trim(question,96)),
    para(hint),
    line(action,problem?.detect&&desktopLink(problem.actor),
      ready&&!job&&(hasDraft?btn("返回修改",begin,"text-link-btn"):btn("填入示例",()=>{
        begin();
        if(!input.value){
          input.value="请写一则 60 字以内的读书会预告。已确定周三下午举行，地点另行通知。请检查有没有加入未确认的信息。";
          input.dispatchEvent(new Event("input"));
        }
      },"text-link-btn"))),
    !ready&&!problem&&actors.includes("workbuddy")&&!dutyPending()&&!onDuty()&&info.notice&&para(info.notice));
  route.classList.add("pair-route");
  const models=line(btn("模型与思考",()=>{mode="discuss";pairModels(back);}),
    span("pair-summary","ChatGPT 跟随客户端 · "+pairModelText("workbuddy")));
  const help=el("details","pair-help");
  help.open=!!body.querySelector(".pair-help")?.open;
  help.append(el("summary","","没收到口令或需要检查连接"),
    para("首次使用请核对 bridgechat_win 的信任提示。值班最长 30 分钟或 60 次等待。先检查两端的对话，确认还没收到口令再手动发送。"),
    line(...actors.map(a=>btn("检查 "+displayActor(a),()=>mcpSettings(a,back),"text-link-btn"))));
  if(!preview&&!ready)help.append(line(actors.includes("codex")&&!dutyReady("codex")&&btn("复制 ChatGPT 口令",()=>copyText(info.codex_prompt||standbyText),"text-link-btn"),
    actors.includes("workbuddy")&&!onDuty()&&!info.selection?.wb_model&&!wbPending()&&btn("复制 WorkBuddy 口令",copyDuty,"text-link-btn")));
  const advanced=el("details","pair-extra pair-advanced");
  advanced.open=!!body.querySelector(".pair-advanced")?.open;
  advanced.append(el("summary","","高级设置"),line(btn("原生会话",nativeThreads,"text-link-btn"),
    btn(c.mirror?"双端留全文已开启":"双端留全文 · 本地助理",confirmMirror,"text-link-btn"),
    btn("桌面值班说明",()=>standbyHelp(null,back),"text-link-btn"),
    c.desktop_pair&&btn("取消本频道接力配置",()=>collaborate({op:"set",room_id:roomId,field:"desktop_pair",value:false}),"text-link-btn")));
  body.replaceChildren(route,models,help,advanced);
  body.scrollTop=top;
}
on("mirrorQuick",quickSetup);
function transcriptSummary(log){
  const job=state.jobs.find(j=>j.id===log.job_id);
  const m=job&&state.messages.find(m=>m.id===job.message_id);
  return m?time(m.ts)+" · "+trim(m.text.replace(/\s+/g," "),34):"双人协作";
}
function transcriptList(list){
  const box=block(el("strong","","最近全文"));
  box.id="recentTranscripts";
  for(const log of list.slice(0,5)){
    const s=div("transcript-summary");
    const details=div("transcript-title");
    details.append(el("strong","",transcriptSummary(log)),para(log.detail||"本机有记录"));
    s.append(details,btn("查看全文",()=>openTranscript(log,true),"keycap-pill"));
    box.append(s);
  }
  return box;
}
async function openTranscript(log,fromPanel) {
  const rid=roomId;
  modal("协作全文","TRANSCRIPT · "+room().name,"transcript",log.job_id);
  body.append(para("正在读取本机记录…"));
  const visible=()=>panel.open&&modalKey==="transcript"&&modalId===log.job_id&&roomId===rid;
  const back=fromPanel?nativeThreads:closeModal;
  try {
    const response=await api("collab",{op:"transcript",room_id:rid,id:log.job_id});
    if(!visible())return;
    if(typeof response.text!=="string"||!response.text.trim()) throw Error("未找到可显示的本机全文。");
    const copy=field("协作全文",response.text,"area",Math.max(response.text.length,40000));
    copy.id="transcriptText";copy.readOnly=true;
    const status=state.collaboration?.transcripts?.find(t=>t.job_id===log.job_id)||log;
    const head=line(span("assistant-badge "+(status.complete?"online":"inactive"),state.preview?"模拟记录":"本机记录"),
      span("compose-info",Array.from(response.text).length.toLocaleString("zh-CN")+" 字"));
    const running=state.jobs.some(job=>job.id===log.job_id&&active(job));
    body.replaceChildren(head,
      para(response.detail||status.detail||"本机记录可读，双端接收情况待核实。"),
      copy,para(state.preview?"模拟预览没有向真实客户端发送任何文字。":"此处展示本机留存的文字。提交状态和回执无法证明两端界面已显示，请在对应客户端核对。"),
      line(btn("返回",back),running&&btn("刷新记录",()=>openTranscript(log,fromPanel)),btn(running?"复制当前记录":"复制全文",()=>copyText(response.text),"btn-primary")));
  }catch(e){
    if(visible()) body.replaceChildren(para(e.message),line(btn("返回",back)));
  }
}
function drawNative() {
  const c=state?.collaboration;
  if(!c)return;
  const wb=mainActor("workbuddy");
  const modern="mirror" in c||!!wb.assistant;
  const key=JSON.stringify([roomId,c.threads,c.keep,c.auto_open,c.native_only,c.duplex,c.mirror,c.transcripts,state.preview,wb.assistant,wb.login_service,wb.route,wb.configured,mainActor("codex").configured,mainActor("codex").login_status]);
  if(modalVersion===key)return;
  const top=body.scrollTop;
  modalVersion=key;
  const threadCards=primary.map(actor=>{
    const t=c.threads?.[actor]||{};
    const controls=line();
    if(t.can_open&&!state.preview)controls.append(btn(actor==="workbuddy"?"打开 WorkBuddy Code 命令行":"打开 Codex",()=>threadOp("open",actor),"btn-primary"));
    if(t.can_reset)controls.append(btn("重新开始",()=>confirmAction("重新开始 "+name(actor)+" 会话？","仅重置本频道与该助手的会话关联。原软件中的历史记录会保留。","重新开始",()=>threadOp("reset",actor,nativeThreads),nativeThreads)));
    controls.append(btn("接单设置",()=>agentSettings(actor),"text-link-btn"));
    return block(line(avatar(actor),el("strong","",name(actor)),span("collab-status",t.label||"暂无会话")),t.detail&&para(t.detail),controls);
  });
  const keep=settingSwitch("keep","保留客户端会话",modern?"关闭后清除会话链接，同时关闭双端留全文和自动打开。客户端原记录保留。":"单发与双人分别续聊。关闭会清除会话链接及自动打开设置，保留原记录。");
  const autoOpen=settingSwitch("auto_open","自动打开 Codex","新频道默认关闭。开启后，等新会话整轮完成且本频道没有排队任务再打开。需要连续讨论时建议保持关闭。");
  const nativeOnly=settingSwitch("native_only","仅原生会话","Codex 使用桌面值班或保留的会话，WorkBuddy 使用桌面值班或本地助理。");
  const mirror=("mirror" in c)?settingSwitch("mirror","双端留全文","仅双人接力免值班。补交全文额外调用 1 次，超过 40,000 字仅本机留全文。"):null;
  const controls=block(el("strong","","本频道"),add(div("thread-grid"),mirror,keep,autoOpen,nativeOnly));
  const global=settingSwitch("duplex","双端互调","双方可经 MCP 检索目录、互相委派文字任务。仅默认频道接收，可能消耗额度。");
  const links=line(btn("值班说明",()=>standbyHelp(null,nativeThreads)),btn("专家与连接器",openCatalog),btn("全部助手",settings,"text-link-btn"));
  body.replaceChildren(add(div("thread-grid thread-clients"),...threadCards));
  if(state.preview)body.prepend(para("模拟预览不访问真实会话，也不会打开桌面客户端。"));
  if(modern)body.append(assistantPanel(wb.assistant));
  body.append(controls);
  if(c.transcripts?.length)body.append(transcriptList(c.transcripts));
  body.append(block(el("strong","","全局设置"),global));
  if(!modern)body.append(para("WorkBuddy Code 命令行会话与普通 WorkBuddy 桌面对话分开。需要在桌面中查看时，请在对应对话开启值班。"));
  body.append(links);body.scrollTop=top;
}
function standbyHelp(card,back=returnToCatalog){
  modal("在客户端开启值班","MCP · 桌面对话");
  const guide=(actor,description,instructions)=>block(el("strong","",name(actor)+" 桌面对话"),
    para(description),div("standby-content",instructions),
    line(btn("复制 "+name(actor)+" 值班说明",()=>copyText(instructions)),
      !state.preview&&state.clients[actor]?.launch&&btn("打开 "+name(actor),()=>act("open",{client:actor}),"btn-primary"),
      btn("检查接入",()=>mcpSettings(actor),"text-link-btn")));
  const wb=card?.kind==="connector"?"请召唤能使用「"+card.name+"」的专家或专家团，在 WorkBuddy 内完成该连接器的授权。":
    "在 WorkBuddy 中召唤"+(card?kinds[card.kind]+"「"+card.name+"」":"需要的专家或专家团")+"，确认已信任 bridgechat_win。";
  body.append(para("如需在原生对话中接单，请在相应客户端的对话中发送一次值班说明。值班最长 30 分钟，可能需要本人确认。"),
    guide("workbuddy",wb,"请使用 bridgechat_win 的 bridgechat_standby 值班。根据当前身份，传 expert 为已启用的专家名，或传 team 为专家团名，二者只选一项。connectors 只列可用的只读连接器名称，以英文逗号分隔。仅在本次授权范围内查询，用 bridgechat_deliver 交回文字，used_connectors 只填实际使用的连接器名称，以英文逗号分隔，没用则留空。交回后继续等待，收到 end 或我叫停时结束。"),
    guide("codex","如需让 Codex 在当前桌面对话接单，请保持对话打开。","请使用 bridgechat_win 的 bridgechat_standby 值班，不传 expert、team 或 connectors。收到任务后按说明用 bridgechat_deliver 交回文字，不再转派。继续等待，收到 end 或我叫停时结束。"),
    para("回到目录查看值班状态。目录登记与值班状态无法证明完成了查询，实际使用情况请核对回帖。"),
    line(btn("返回",back)));
}

let catalogQuery="",catalogFilter="all";
function openCatalog(){
  catalogQuery="";catalogFilter="all";returnToCatalog();
}
function returnToCatalog(){
  if(!state?.collaboration) return;
  modal("专家与连接器","WORKBUDDY · "+room().name,"catalog");
  const controls=line();
  const q=field("搜索目录",catalogQuery,"search",100,"搜索名称、标签或说明…");
  q.id="catalogQuery";
  q.oninput=()=>{catalogQuery=q.value;drawCatalog();};
  const filters=dropdown("筛选目录",{all:"全部类型",...kinds,live:"正在值班",allowed:"已授权连接器"},catalogFilter,v=>{catalogFilter=v;drawCatalog();});
  controls.append(q,filters);
  const tools=line(btn("手动登记",newCatalogEntry),btn("值班说明",()=>standbyHelp()),btn("最近协作",recentCollaboration,"text-link-btn"));
  if(!state.preview){
    const file=el("input");file.type="file";file.hidden=true;file.id="catalogFile";file.accept=".zip,.json";
    file.onchange=()=>{const f=file.files[0];file.value="";if(f) importEntry(f);};
    tools.insertBefore(btn("导入文件",()=>file.click()),tools.children[1]);
    tools.insertBefore(btn("扫描缓存",scanCatalog),tools.children[2]);tools.append(file);
  }
  const opts=div("catalog-options");opts.id="catalogOptions";
  const results=div("catalog-results");results.id="catalogResults";
  const foot=div("catalog-footer");foot.id="catalogFooter";
  body.append(controls,tools,opts,results,foot);
  if(state.preview)body.prepend(para("模拟目录仅供体验，不扫描电脑或访问真实服务。"));
  drawCatalog();
}
function drawCatalog() {
  const c=state?.collaboration;
  if(!c||!$("catalogResults")) return;
  const s=selections.get(roomId);
  const version=JSON.stringify([catalogQuery,catalogFilter,c.cards,c.match,c.intent,s,mode]);
  if(modalVersion===version) return;
  modalVersion=version;
  const list=$("catalogResults"),foot=$("catalogFooter"),top=body.scrollTop;
  $("catalogOptions").replaceChildren(settingSwitch("match","按任务自动检索","自动匹配专家或专家团。开启双端互调后，Codex 也可检索目录。未开启用途匹配时，只自动申请问题中点名且已允许只读的连接器。"));
  if("intent" in c)$("catalogOptions").append(
    settingSwitch("intent","按用途匹配连接器","全局设置。需同时开启自动检索、逐项允许只读。仅本人本次查询命中手填标签，且唯一匹配时生效。"),
    para("本地助理可以优先请求使用已启用的专家，能否实际召唤请核对回执。"));
  const query=catalogQuery.trim().toLowerCase();
  const found=cards().filter(card=>{
    if(catalogFilter==="live"&&!card.live) return false;
    if(catalogFilter==="allowed"&&!(card.kind==="connector"&&card.allowed)) return false;
    if(kinds[catalogFilter]&&catalogFilter!==card.kind) return false;
    return [card.name,card.description,card.source,...(card.tags||[]),...(card.connectors||[])].join(" ").toLowerCase().includes(query);
  });
  list.replaceChildren(add(div("catalog-caption"),span("",found.length+" 项 · 目录登记不代表已调用"),
    !state.preview&&span("","专家 ZIP / plugin.json ≤ 4 MiB")));
  if(!found.length)list.append(div("empty-state",cards().length?"没有符合条件的项目。":"目录为空，可手动登记或在 WorkBuddy 内开启专家值班。"));
  for(const card of found) {
    const tool=card.kind==="connector",picked=tool?s?.connectors.includes(card.id):s?.expert===card.id;
    const row=div("catalog-card"+(picked?" selected":""));row.dataset.entryId=card.id;
    const available=span("collab-status"+(card.live?" online":""),card.live?"值班中":"未值班");
    const header=line(span("catalog-kind",kinds[card.kind]||"成员"),el("strong","",card.name),available);
    const tags=[card.source,...(card.tags||[]),tool?(card.allowed?"已允许只读":"尚未允许"):""].filter(Boolean);
    const links=card.connectors||[];
    const buttons=line();
    if(!tool||card.allowed||picked) {
      const select=btn(picked?"取消选择":"用于下一条",()=>selectCard(card),picked?"keycap-pill active":"keycap-pill");
      select.setAttribute("aria-pressed",String(!!picked));buttons.append(select);
    }
    if(tool) buttons.append(btn(card.allowed?"撤销只读":"允许只读查询",()=>authorize(card),"text-link-btn"));
    if(!card.live) buttons.append(btn("如何连接",()=>standbyHelp(card),"text-link-btn"));
    if(!card.live||card.source!=="桌面值班自报"||card.allowed)buttons.append(btn("移除",()=>removeEntry(card),"text-link-btn remove-entry"));
    row.append(header);
    if(card.description)row.append(para(card.description));
    if(tags.length)row.append(div("catalog-meta",tags.join(" · ")));
    if(links.length)row.append(div("catalog-meta","关联连接器 · "+links.join("、")));
    row.append(buttons);list.append(row);
  }
  const eligible=useScope(mode);
  const footer=line();
  if(s) {
    const offline=s.expert&&!entryFor(s.expert)?.live;
    const lineText=scopeProblem(s)||("下一条 · "+cardNames(s).join("、")+(offline?" · 未值班时仅参考简介":""));
    footer.append(span("scope-summary",lineText),btn("清除选择",clearScope,"text-link-btn"));
  }
  if(s&&!eligible)footer.append(btn("切到 WorkBuddy",()=>pick("workbuddy")),btn("切到双人讨论",()=>pick("discuss"),"btn-primary"));
  else footer.append(btn(s?"完成选择":"返回对话",()=>{closeModal();collapse();input.focus();},"btn-primary"));
  foot.replaceChildren(footer);
  body.scrollTop=top;
}
function recentCollaboration() {
  modal("最近协作","ACTIVITY · "+room().name);
  body.append(para("「申请只读」列出任务请求的连接器。使用情况由接单端自报，标记「未确认使用」时没有收到使用回执，请核对助手回复。"));
  const recent=state?.collaboration?.recent||[];
  if(!recent.length)body.append(div("empty-state","当前暂无记录。"));
  for(const r of recent) body.append(block(el("strong","",names[r.actor]||r.actor||"助手"),
    r.expert&&kv("专家或专家团",r.expert),r.connectors?.length&&kv("申请只读",r.connectors.join("、")),para(r.detail||"")));
  body.append(btn("返回目录",returnToCatalog));
}
function authorize(card) {
  const value=!card.allowed;
  const ask=value?"允许「"+card.name+"」只读查询？":"撤销「"+card.name+"」的只读委托？";
  const info=value?"所有频道都可委托 WorkBuddy 使用此连接器进行只读查询。可手动选择，也可开启自动检索后在问题中点名。"+(state.collaboration.intent?"当前已开启用途匹配，查询问题唯一命中手填标签时也可申请查询。":"")+"请在 WorkBuddy 内完成授权。查询内容和结果可能出现在双方讨论与频道中。请勿在 BridgeChat 填写连接器凭据。":"仅撤销本工作台的只读委托，并停止相关未完成任务。已发出的请求无法撤回。撤销服务商授权请到 WorkBuddy 或相应服务中操作。";
  confirmAction(ask,info,value?"确认允许只读":"确认撤销",()=>collaborate({op:"allow",id:card.id,value},()=>{
    if(!value)forgetEntry(card.id);
    returnToCatalog();
  }),returnToCatalog);
}
function removeEntry(card){
  confirmAction("移除「"+card.name+"」？","只移除本工作台的目录记录，保留 WorkBuddy 中的原始专家、连接器与授权。","确认移除",()=>collaborate({op:"remove",id:card.id},()=>{
    forgetEntry(card.id);returnToCatalog();
  }),returnToCatalog);
}
function newCatalogEntry(){
  modal("手动登记","WORKBUDDY · 目录");
  const title=field("名称","","text",96,"工作台中显示的名称");
  const type=dropdown("登记类型",kinds,"expert",v=>{linksLabel.hidden=v==="connector";});
  const desc=field("用途说明","","area",360,"简述擅长领域或用途，不填写账号、密钥或原始数据");
  const tags=field("标签","","text",400,"多个标签用逗号分隔，用途标签至少两个字");
  const links=field("关联连接器","","text",500,"只填名称，以逗号分隔");
  const linksLabel=label("关联连接器",links);
  const split=n=>[...new Set(n.value.split(/[,，、\n]/).map(s=>s.trim()).filter(Boolean))];
  const save=()=>{
    if(!title.value.trim()) return toast("请填写名称。");
    const entry={name:title.value.trim(),kind:type.value,description:desc.value.trim(),tags:split(tags),connectors:type.value==="connector"?[]:split(links)};
    if(entry.tags.length>16||entry.connectors.length>16) return toast("标签和关联连接器各最多登记 16 项。");
    if(entry.tags.some(t=>t.length>64)||entry.connectors.some(t=>t.length>128)) return toast("单个标签限 64 字，单个连接器名称限 128 字。");
    collaborate({op:"add",entry},openCatalog);
  };
  body.append(para("仅登记名称与用途，方便检索。关联名称不会自动授予任何权限。"),label("登记类型",type),label("名称",title),
    label("用途说明",desc),label("标签",tags),linksLabel,line(btn("取消",returnToCatalog),btn("保存登记",save,"btn-primary")));
  title.focus();
}
async function importEntry(file) {
  if(state.preview) return;
  if(!/(\.zip$)|(^plugin\.json$)/i.test(file.name)) return toast("请选取专家 ZIP 或 plugin.json。");
  if(file.size>4*1024*1024 || !file.size)return toast("请选择非空、大小不超过 4 MiB 的文件。");
  confirmAction("导入专家目录？","将在本机解析你选取的「"+trim(file.name,72)+"」中的描述信息，不执行插件。请只选择你有权使用且不含凭据的文件。","确认导入",async()=>{
    if(loadingText)return;
    loadingText=true;
    try {
      const data=await new Promise((resolve,reject)=>{
        const reader=new FileReader();reader.onerror=reject;
        reader.onload=()=>resolve(String(reader.result).split(",")[1]);
        reader.readAsDataURL(file);
      });
      if(data)await collaborate({op:"import",data},openCatalog);
      else toast("文件内容无效。");
    }catch{toast("未能读取文件。");}finally{loadingText=false;}
  },returnToCatalog);
}
function scanCatalog(){
  if(state.preview)return;
  confirmAction("扫描本机专家目录？","经你同意，在这台电脑的 CodeBuddy 缓存内读取 plugin.json 的元数据，登记可检索的名称和说明。不执行插件，也不读取登录凭据。","同意扫描",()=>collaborate({op:"scan"},openCatalog),returnToCatalog);
}
on("nativeThreads",nativeThreads);on("catalogOpen",openCatalog);
on("editScope",openCatalog);on("clearScope",clearScope);
const callCount=n=>2*n+1;
function customRounds(){
  modal("自定义讨论轮数","双人讨论 · "+room().name);
  const count=field("讨论轮数",String(rounds),"number");
  count.min="1";count.max="20";count.step="1";count.inputMode="numeric";
  const preview=para("");
  preview.setAttribute("role","status");
  const answer=btn("应用轮数",()=>{
    if(answer.disabled)return;
    rounds=count.valueAsNumber;
    updateCompose();closeModal();input.focus();
  },"btn-primary");
  count.oninput=()=>{
    const value=count.valueAsNumber;
    answer.disabled=!Number.isInteger(value)||value<1||value>20;
    preview.textContent=answer.disabled?"请输入 1 到 20 之间的整数。":
      "每轮两人各发言一次，主讲最后汇总，预计 "+callCount(value)+" 次调用。";
  };
  count.onkeydown=e=>{if(e.key==="Enter"&&!e.isComposing){e.preventDefault();answer.click();}};
  body.append(label("输入 1 至 20 轮",count),preview,line(btn("取消",closeModal),answer));
  count.oninput();count.focus();count.select();
}
function roundControl(){
  const options=Object.fromEntries([1,2,3,5,10,20,rounds].map(n=>[n,n+" 轮"]));
  options.custom="自定义…";
  const menu=dropdown("讨论轮次",options,rounds,value=>{
    if(value==="custom"){menu.value=rounds;return customRounds();}
    rounds=Number(value);updateCompose();
  });
  return menu;
}
let composeVersion="";
function updateCompose() {
  drawScope();
  const closed=!!room()?.archived;
  const valid=online && state?.room_id===roomId && !closed;
  input.disabled=sending||closed;
  $("btnSendMsg").disabled=sending||!valid||!input.value.trim();
  $("attachMedia").disabled=closed||sending;
  $text("counter",input.value.length+"/4000");
  input.rows=1;
  input.rows=Math.max(1,Math.min(6,Math.round(input.scrollHeight / (parseFloat(getComputedStyle(input).lineHeight)||22))));
  const paired=state?.collaboration?.mirror&&mode==="relay";
  const desktop=mode==="discuss"||state?.collaboration?.desktop_pair&&mode==="relay";
  const k=JSON.stringify([mode,lead,rounds,closed,state?.preview,paired,desktop,pairBusy(),chatPending(),wbPending(),!!state?.pair_options,primary.map(a=>paired||desktop?mainActor(a):mainActor(a).available),mainActor(mode),connectionKey(),installingPair]);
  if(k===composeVersion) return;
  composeVersion=k;
  for(const b of $$("[data-target]")){
    b.classList.remove("active-codex","active-agy","active-relay","active-discuss","active-api");
    b.setAttribute("aria-selected",String(b.dataset.target===mode));
    if(b.dataset.target===mode) b.classList.add("active-"+(mode==="workbuddy"?"agy":["codex","relay","discuss"].includes(mode)?mode:"api"));
  }
  $("btnSendMsg").className="send-btn mode-"+(mode==="workbuddy"?"agy":mode);
  const c=$("agentExecControls");c.replaceChildren();
  const duo=mode==="discuss"||mode==="relay",activeMembers=duo?primary:[mode];
  if(closed){
    input.placeholder="已归档，请恢复后继续。";
    c.append(btn("恢复频道",()=>roomEditor(room()),"keycap-pill"));return;
  }
  input.placeholder=duo?"给 Codex 和 WorkBuddy 发消息…":mode==="note"?"仅发到频道，不调用助手…":"给 "+name(mode)+" 发消息…";
  if(duo) {
    const discuss=mode==="discuss";
    const first=dropdown("主讲助手",{codex:"Codex 先发言",workbuddy:"WorkBuddy 先发言"},lead,a=>{lead=a;updateCompose();drawAgents();});
    c.append(first);
    if(discuss)c.append(roundControl());
    const calls=discuss?callCount(rounds):2;
    const stage=discuss?name(lead)+" 汇总":name(lead==="codex"?"workbuddy":"codex")+" 复核交付";
    c.append(span("compose-info",stage+" · 预计 "+calls+(paired?" + 1":"")+" 次"+(state?.preview?"模拟":"调用")));
    if(paired)c.append(btn("双端留全文",nativeThreads,"keycap-pill active"));
  }
  if(mode!=="note") {
    const missing=activeMembers.filter(a=>{
      const ag=mainActor(a);
      if(mode==="discuss")return !dutyReady(a);
      if(desktop&&!state?.preview)return a==="workbuddy"?!onDuty():!ag.configured||state.clients[a]?.paused;
      if(!paired||state?.preview)return !ag.available;
      if(!ag.configured||!ag.available)return true;
      return a==="workbuddy"&&(!["auto","openapi"].includes(ag.route)||["offline","error","inactive"].includes(ag.assistant?.state));
    });
    if(mode==="discuss")c.append(missing.length?dutyButton(true):btn("双端值班中",quickSetup,"keycap-pill active"));
    else if(desktop)c.append(!onDuty()?dutyButton(true,false):btn(missing.length?"检查 Codex":"桌面值班中",quickSetup,"keycap-pill "+(missing.length?"duty-alert":"active")));
    else c.append(btn(missing.length&&!state?.preview?"设置 "+name(missing[0]):duo?"自动接单":modelText(mode)+" · "+badge(mode),
      ()=>duo&&!missing.length?settings():agentSettings(missing[0]||mode),"keycap-pill"));
    if(!state?.preview && ["deepseek","openai"].includes(mode)) c.append(span("compose-info","将使用本机配置的付费 API"));
  } else c.append(span("compose-info","仅保存频道消息，不发起任务"));
}
function pick(a){
  if(!state) return;
  if(web(a)) {agentSettings(a);return;}
  mode=a;hideMention();collapse();closeModal();updateCompose();input.focus();
}
for(const a of [...extra,"note"]) {
  const b=btn("",()=>pick(a),"target-tab api-tab");
  b.title=web(a)?"打开 "+name(a)+" 或手动录入答复":name(a);
  b.dataset.target=a;b.setAttribute("role","tab");
  b.append(span("target-dot "+(({antigravity:"agy",grokbuild:"api-grok",grokbot:"api-grok-wh",grok:"api-grok",muse:"relay",chatgpt:"api-openai",note:"discuss"})[a]||"api-"+a)),span("",name(a)+(web(a)?" ↗":"")));
  $("apiTargetTabs").append(b);
}
for(const b of $$("[data-target]")) b.onclick=()=>pick(b.dataset.target);
let matches=[],mentionStart=0,choice=0;
function hideMention() {show("mentionMenu",false);matches=[];}
function useMention(a) {
  input.setRangeText("",mentionStart,input.selectionStart,"end");hideMention();pick(a);updateCompose();
}
function drawMention() {
  const list=$("mentionMenuList");
  list.replaceChildren(...matches.map((a,i)=>add(btn("",()=>useMention(a),"slash-item"+(i===choice?" selected":"")),line(avatar(a),span("",name(a))),span("compose-info",web(a)?"打开入口":"单独发给我"))));
  show("mentionMenu",true);list.children[choice].scrollIntoView({block:"nearest"});
}
function updateMention() {
  const match=input.value.slice(0,input.selectionStart).match(/(?:^|\s)@([\w\u4e00-\u9fff]*)$/i);
  if(!match) return hideMention();
  matches=Object.keys(names).filter(a=>(name(a)+a).toLowerCase().includes(match[1].toLowerCase()));
  if(!matches.length) return hideMention();
  mentionStart=input.selectionStart-match[1].length-1;choice=0;drawMention();
}
document.addEventListener("pointerdown",e=>{if(e.target!==input&&!$("mentionMenu").contains(e.target)) hideMention();});
input.oninput=()=>{updateCompose();updateMention();};
input.onkeydown=e=>{
  if(e.isComposing||e.keyCode===229) return;
  if(matches.length) {
    if(e.key==="ArrowDown"||e.key==="ArrowUp"){
      e.preventDefault();choice=(choice+matches.length+(e.key==="ArrowDown"?1:-1))%matches.length;drawMention();return;
    }
    if(e.key==="Enter"||e.key==="Tab") {e.preventDefault();useMention(matches[choice]);return;}
    hideMention();
  }
  if(e.key==="Enter"&&!e.shiftKey){e.preventDefault();submit();}
};
async function submit(confirmed=""){
  const text=input.value.trim();
  if(!text||!online||sending||room()?.archived||!state) return;
  const op=["relay","discuss","note"].includes(mode)?mode:"direct";
  if((op==="discuss"&&!canDiscuss())||(op==="relay"&&state.collaboration?.desktop_pair&&!canRelay())){quickSetup();return toast("问题已保留，请先完成连接和值班。");}
  const task={room_id:roomId,text,reply_to:reply?.id||"",mode:op,target:op==="direct"?mode:"",lead,rounds:op==="discuss"?rounds:1};
  const scope=selections.get(roomId);
  if(scope && useScope(mode)){
    const invalid=scopeProblem(scope);
    if(invalid) return toast(invalid);
    task.expert_id=scope.expert;
    task.connector_ids=[...scope.connectors];
  }
  const signature=JSON.stringify(task);
  if(op==="discuss"&&rounds>3){
    const check=JSON.stringify([signature,state.collaboration?.mirror,state.collaboration?.desktop_pair,state.pair_options?.selection]);
    if(check!==confirmed)return confirmAction("确认讨论 "+rounds+" 轮？",
      "两位助手各发言 "+rounds+" 次，"+name(lead)+" 再汇总，预计 "+callCount(rounds)+" 次调用。"+
      (state.preview?"本次仅模拟。":"轮数越多，等待时间和账号用量越高。"),
      "确认发送",()=>{closeModal();submit(check);});
  }
  if(requestSig!==signature){requestSig=signature;requestId=uid();}
  sending=true;updateCompose();hideMention();
  try{
    await api("send",{...task,request_id:requestId});
    if(task.connector_ids && scope===selections.get(roomId)) selections.delete(roomId);
    requestSig=requestId="";input.value="";setReply(null);resetSearch();autoScroll=true;
    await refresh(true);
  } catch(e){toast(e.message);}
  finally{sending=false;updateCompose();input.focus();}
}
on("btnSendMsg",()=>submit());
on("attachMedia",()=>$("mediaFile").click());
$("mediaFile").onchange=async e=>{
  const f=e.target.files[0];e.target.value="";
  if(!f) return;
  if(!/\.(txt|md)$/i.test(f.name)||f.size>16000) return toast("请选用不超过 4,000 字的 UTF-8 TXT 或 Markdown 文本。");
  const id=roomId;
  loadingText=true;
  try {
    const content=await f.text();
    if(id!==roomId||sending) return;
    if(content.includes("\0")||content.includes("\ufffd")) return toast("请先将文件保存为 UTF-8 文本。");
    if(content.length+input.value.length>4000) return toast("总字数超过 4,000，请缩短文字后重试。");
    input.setRangeText(content,input.selectionStart,input.selectionEnd,"end");updateCompose();input.focus();
  } catch{toast("未能读取文件。");} finally {loadingText=false;}
};
function experts() {
  modal("专家中心","EXPERTS · 任务模板");
  const q=field("检索专家","","text",40,"检索专业或角色…");
  const list=div("bc-roles");
  body.append(para("选一个专业视角加入草稿。你可以继续编辑，再交给已选中的助手。"),q,list);
  const filter=()=>{
    list.replaceChildren();
    for(const r of roles.filter(r=>(r.team+r.name+r.summary).includes(q.value.trim()))) {
      const use=()=>{
        const text="请以"+r.name+"的视角协助我。\n"+r.method+"\n"+r.deliverable+"\n\n"+input.value;
        if(text.length>4000) return toast("草稿超过 4,000 字，请先缩短。");
        closeModal();collapse();input.value=text;updateCompose();input.focus();
      };
      list.append(add(btn("",use,"archive-item"),span("archive-item-head",r.team),el("strong","",r.name),span("archive-item-text",r.summary)));
    }
    if(!list.children.length) list.append(para("未找到符合条件的模板。"));
  };
  q.oninput=filter;filter();
}
on("expertCenterOpen",experts);
function download(s,suffix) {
  const a=el("a");
  a.download="BridgeChat-"+room().name.replace(/[\\/:*?"<>|\u0000-\u001f]/g,"_")+"-"+suffix+".md";
  const url=URL.createObjectURL(new Blob(["\ufeff",s],{type:"text/markdown;charset=utf-8"}));
  a.href=url;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);
}
function transcript(messages){
  return messages.map(m=>"## "+name(m.sender)+" · "+stamp(m.ts)+(m.stage?" · "+m.stage:"")+(m.conclusion?" · ★ 结论":"")+"\n\n"+m.text).join("\n\n");
}
function heading() {return "# "+room().name+(state.preview?" · 模拟预览（非真实模型答复）":"")+"\n\n";}
on("btnExportMd",()=>{if(state) download(heading()+transcript(state.messages),"频道记录");});
function handoff() {
  if(!state) return;
  const decisions=state.messages.filter(m=>m.conclusion);
  const recent=state.messages.filter(m=>!m.conclusion).slice(-6);
  const report=heading()+"# 交接单\n\n## 已拍板结论\n\n"+(transcript(decisions)||"尚未标记")+"\n\n## 最近讨论\n\n"+(transcript(recent)||"暂无消息");
  modal("生成交接单","HANDOFF · "+room().name);
  const box=field("交接单",report,"area",Math.max(report.length*2,50000));
  body.append(para("包含已加载的结论和最近六条其他消息。可以编辑后复制或保存到本机。"),box,
    line(btn("复制交接单",()=>copyText(box.value)),btn("保存 Markdown",()=>download(box.value,"交接单"),"btn-primary")));
}
on("btnHandoff",handoff);on("btnSideHandoff",handoff);


function clientStatus(a) {
  const c=state.clients[a]||{};
  return state.preview?"模拟":c.paused?"已暂停":c.connected?"已连接":c.registered?"已写入 · 未连接":c.detected?"待注册":"未检测到";
}
function settings() {
  if(!state) return;
  modal("助手与自动接单","CONNECTIONS · 本机配置","settings");drawSettings();
}
let installingPair=false;
const cliName=a=>a==="workbuddy"?"WorkBuddy Code":"Codex";
function needsCli(a) {
  const ag=mainActor(a);
  return a==="codex"&&!state.preview&&!ag.configured&&ag.installable&&!state.clients[a]?.paused;
}
function quickLogins() {
  const controls=line();
  controls.id="quickLogins";
  for(const actor of ["codex"]) {
    const login=btn("登录 "+cliName(actor),()=>act("login",{actor},null,180000));
    login.disabled=!mainActor(actor).can_login;
    login.title=login.disabled?"检测到相应命令行工具后可在这里登录":"请本人在官方页面完成登录";
    controls.append(login);
  }
  return controls;
}
function confirmInstalls() {
  const actors=primary.filter(needsCli);
  if(!actors.length||installingPair) return;
  const tools=actors.map(a=>cliName(a)+" CLI").join("、");
  confirmAction("安装所缺的命令行工具？",
    "将从官方源下载 "+tools+"，校验后直接解压到当前用户的专属目录。请预留 1.5 GB 空间，并保持工作台打开。安装完成后，请分别点击登录并由本人授权。","下载并安装",async()=>{
      if(installingPair) return;
      installingPair=true;settings();
      const selected=actors.filter(needsCli);
      try{
        const outcomes=await Promise.allSettled(selected.map(actor=>api("install",{actor},240000)));
        const notes=outcomes.map((r,i)=>cliName(selected[i])+" · "+(r.status==="fulfilled"?r.value.detail||"已提交安装":r.reason.message));
        await refresh(true);
        toast(notes.join("　")||"工具状态已变化，请检查最新接单方式。");
      } finally {
        installingPair=false;
        if(modalKey==="settings"&&panel.open&&state) drawSettings();
      }
    },settings);
}
function firstSetup() {
  const tools=primary.filter(needsCli);
  const box=block(el("strong","","首次接入"),para("点「双人设置」配置双人讨论，按提示开启 ChatGPT 和 WorkBuddy 桌面值班。"));
  box.id="firstSetup";
  for(const actor of primary) {
    const ag=mainActor(actor), paused=state.clients[actor]?.paused;
    const detail=paused?"已暂停，请到 MCP 设置恢复接入":ag.available?badge(actor):ag.detail||"请检查单独设置";
    box.append(kv(name(actor),detail));
  }
  if(tools.length || installingPair) {
    const install=btn(installingPair?"正在提交安装…":"一起安装所缺工具",()=>confirmInstalls(),"btn-primary");
    install.disabled=installingPair;
    box.append(line(install,span("compose-info",tools.map(cliName).join("、"))));
  }
  box.append(quickLogins(),line(btn("双人设置",quickSetup),guideButton()));
  return box;
}
const updateLabels={idle:"等待检查",checking:"正在检查",current:"已是最新版",ready:"可更新",applying:"正在安装",error:"更新未完成",waiting:"等待空闲",updated:"已更新"};
const updateKind=u=>u.kind==="ui"?"界面热更新":"完整程序";
const versionKey=u=>u.kind+"/"+u.latest;
const triedUpdates=new Set();
const tried=u=>triedUpdates.has(versionKey(u)) || storage("bridge.tried")===versionKey(u);
const idleForUpdate=()=>document.visibilityState!=="hidden" && Date.now()-lastInput>=60000;
function blockedUpdate() {
  if(!state||!online) return "请等待本机连接恢复。";
  if(sending||composingText||loadingText||installingPair||actionsInFlight) return "请等待当前操作完成。";
  if(state.jobs.some(active)) return "请等待任务完成。";
  if(input.value||reply) return "请先处理当前频道的草稿或引用。";
  if(selections.size) return "请先处理已选择的专家或连接器。";
  for(const [rid,d] of drafts) {
    if(rid!==roomId && (d.text||d.reply)){
      const r=state.rooms.find(r=>r.id===rid);
      return "请先处理"+(r?"「"+trim(r.name,18)+"」":"其他频道")+"的草稿或引用。";
    }
  }
  return "";
}
// Coordinate tabs on the same loopback origin. Never broadcast messages, keys or channel IDs.
let updateBus,otherTabBusyUntil=0,otherTabOpenUntil=0;
document.addEventListener("input",()=>updateBus?.postMessage("busy"),{capture:true});
const otherTabBusy=()=>Date.now()<otherTabBusyUntil?"其他窗口正在使用，请先处理其中的草稿或操作。":"";
function notifyTabs() {
  if(!("BroadcastChannel" in window)) return;
  try {
    if(!updateBus) {
      updateBus=new BroadcastChannel("bridgechat-win-update");
      updateBus.onmessage=e=>{
        otherTabOpenUntil=Date.now()+6000;
        if(e.data==="busy") otherTabBusyUntil=otherTabOpenUntil;
      };
    }
    updateBus.postMessage(panel.open||blockedUpdate()?"busy":"open");
  } catch {}
}
function updateNotice(message="",action="",handler=null) {
  $("updateNotice").hidden=!message;
  if($("updateMessage").textContent!==message) $text("updateMessage",message);
  $("updateAction").hidden=!action;
  $text("updateAction",action);$("updateAction").onclick=handler;
}
function restartView(active) {
  restartPending=active;
  $("app").inert=active;
  if(active) updateNotice("正在安装完整更新，请保持工作台打开。完成后将自动重启。");
}
function reloadUI() {
  if(reloading||panel.open||restartPending) return;
  const blocked=blockedUpdate();
  if(blocked) return toast(blocked);
  if(storage("bridge.key")!==key) return toast("当前浏览器不支持保留访问状态，请从桌面重新打开。");
  if(roomId!=="local") storage("bridge.resume",roomId);
  reloading=true;location.reload();
}
async function updateRequest(action) {
  if(!online||state?.preview||!state?.update||updateAction) return;
  updateAction=action;
  const u=state.update;
  const apply=action==="apply"||action==="auto_apply";
  if(apply){
    triedUpdates.add(versionKey(u));storage("bridge.tried",versionKey(u));
    closeModal();
    if(u.kind==="full") restartView(true);
    else updateNotice("正在安装界面更新…");
  } else if(panel.open&&modalKey==="settings") drawSettings();
  try{
    const response=await api("update",{action},60000);
    if(apply&&u.kind==="ui"&&response.status==="updated") {
      return reloadUI();
    }
    if(response.detail&&!restartPending) toast(response.detail);
  } catch(e){
    restartView(false);toast(e.message);
  } finally {
    updateAction="";
    await refresh(true);
  }
}
function manualUpdate() {
  const u=state?.update;
  if(!u||u.status!=="ready"||state.preview) return;
  const reason=blockedUpdate()||(u.kind==="full"&&otherTabBusy());
  if(reason) return toast(reason);
  if(!updateAction&&!restartPending) updateRequest("apply");
}
const updateButton=u=>u.kind==="ui"?"立即刷新":"更新并重启";
function updateControls() {
  const u=state.update;
  const box=block();box.id="versionControls";
  const title=el("strong","","BridgeChat Windows · v"+(u?.version||"2.3.0"));
  if(state.preview||!u) {
    box.append(title,para(state.preview?"模拟预览关闭联网更新。":"当前版本未提供更新服务。"));
    return box;
  }
  const busy=!!updateAction||["checking","applying"].includes(u.status);
  const releases=el("a","text-link-btn","版本说明 ↗");
  releases.href="https://github.com/Ls1a/BridgeChat-Windows-Standalone/releases/latest";
  releases.target="_blank";releases.rel="noopener noreferrer";
  const check=btn(busy&&u.status==="checking"?"正在检查…":"检查更新",()=>updateRequest("check"),"keycap-pill");
  check.disabled=busy;
  const toggle=(label,on,action)=>{
    const b=btn(label+" · "+(on?"开":"关"),()=>updateRequest(action),"keycap-pill"+(on?" active":""));
    b.disabled=!!updateAction||u.status==="applying";
    b.setAttribute("aria-label",label);b.setAttribute("role","switch");b.setAttribute("aria-checked",String(on));
    return b;
  };
  const options=line(check,toggle("自动检查",u.enabled,u.enabled?"disable":"enable"),
    toggle("自动安装",u.automatic,u.automatic?"auto_off":"auto_on"),releases);
  box.append(line(title,span("compose-info",(updateLabels[u.status]||"")+(u.latest&&u.latest!==u.version?" · "+u.latest:""))),options);
  if(u.detail) box.append(para(u.detail));
  box.append(para("每分钟检查正式版，下载后自动验签。点「更新并重启」立即升级。开启自动安装后，界面会在编辑结束后刷新，完整更新会在前台空闲 1 分钟后重启。"));
  if(u.status==="ready") {
    const apply=btn(updateButton(u),manualUpdate,"btn-primary");
    apply.disabled=busy;
    box.append(line(apply,span("compose-info",u.latest)));
  }
  return box;
}
function drawUpdate() {
  const u=state.update;
  if(!u||state.preview) {updateNotice();return;}
  notifyTabs();
  if(initialRevision===undefined&&typeof u.revision==="string") initialRevision=u.revision;
  if(u.status==="waiting"){
    // A running job or another download deferred the install before it began.
    triedUpdates.delete(versionKey(u));
    if(storage("bridge.tried")===versionKey(u)) storage("bridge.tried","");
  }
  if((u.kind==="full"&&u.status==="applying")||(restartPending&&["apply","auto_apply"].includes(updateAction))){
    restartView(true);return;
  }
  if(restartPending) restartView(false);
  if(typeof u.revision==="string"&&initialRevision!==u.revision) {
    const reason=blockedUpdate();
    if(!reason&&!panel.open&&!updateAction&&Date.now()-lastInput>2500&&storage("bridge.key")===key) return reloadUI();
    updateNotice("新界面已安装。"+reason,"载入新界面",reloadUI);
    return;
  }
  if(u.status==="ready"){
    const automatic=u.enabled&&u.automatic&&!tried(u);
    if(u.kind==="full"&&automatic&&u.latest&&!panel.open&&!updateAction&&
       !blockedUpdate()&&idleForUpdate()&&Date.now()>otherTabOpenUntil){
      updateRequest("auto_apply");return;
    }
    const detail=automatic?(u.kind==="full"?" · 前台空闲 1 分钟后自动重启":" · 空闲后热加载"):"";
    updateNotice("新版本 "+u.latest+" 已就绪"+detail,updateButton(u),manualUpdate);
  } else if(["applying","waiting"].includes(u.status)) updateNotice(u.detail||updateLabels[u.status],"更新设置",settings);
  else if(u.status==="error"&&u.latest) updateNotice("更新未完成，当前版本仍可使用。","查看详情",settings);
  else updateNotice();
}
function drawSettings() {
  const key=JSON.stringify([state.preview,!!state.collaboration,state.collaboration?.desktop_pair,installingPair,state.agents,state.update,updateAction,state.autostart,state.selftest,...primary.map(a=>clientStatus(a))]);
  if(modalVersion===key) return;
  modalVersion=key;const top=body.scrollTop;
  const discussing=mode==="discuss"&&!!state.collaboration;
  const first=!discussing&&!state.preview&&primary.some(a=>!mainActor(a).available);
  body.replaceChildren(para(state.preview?"模拟预览没有连接真实服务，登录、安装、授权和配置写入均已关闭。":"用这台电脑上自己的账号登录。自动接单取决于各助手的可用通道，MCP 连接状态单独显示。订阅、命令行及 API 调用可能消耗额度。"),
    discussing?block(el("strong","","双人讨论 · 两个桌面端"),
      para("请在 ChatGPT 和 WorkBuddy 桌面端分别登录。双人讨论无需安装命令行工具。"),
      ...primary.map(a=>kv(a==="codex"?"ChatGPT（Codex）":"WorkBuddy",state.preview?"模拟":dutyReady(a)?"正在值班":clientStatus(a)+" · 未值班")),
      line(btn("双人设置",quickSetup,"btn-primary"),btn("模型与思考",()=>pairModels(settings)),guideButton()),
      line(btn("原生会话",nativeThreads),btn("专家与连接器",openCatalog)),
      line(...primary.map(a=>btn(name(a)+" 单独接单设置",()=>agentSettings(a),"text-link-btn")))):
    block(el("strong","","主讲与讨论"),...primary.map(a=>memberRow(a,state.collaboration?.desktop_pair?()=>pairModels(settings):null)),
      state.collaboration?.desktop_pair&&line(btn("模型与思考",()=>pairModels(settings)),
        ...primary.map(a=>btn(name(a)+" 连接设置",()=>agentSettings(a),"text-link-btn"))),
      state.collaboration&&line(btn("原生会话",nativeThreads),btn("专家与连接器",openCatalog)),
      !first&&!state.preview&&primary.some(a=>mainActor(a).can_login)&&quickLogins(),
      para("默认双人讨论。输入框下方可切换主讲、轮次和发送对象。")),
    block(el("strong","","其他助手"),...extra.map(a=>memberRow(a)),para("带 ↗ 的成员通过独立入口使用，需手动录入答复。OpenAI 和 DeepSeek 仅在单独选中时调用。")),
    block(el("strong","","桌面客户端与 MCP"),
      ...primary.map(a=>btn(name(a)+" MCP · "+clientStatus(a)+" ›",()=>mcpSettings(a),"archive-item")),
      para(state.preview?"预览仅展示模拟连接。":state.selftest||"正在自检…"),
      state.preview?null:btn((state.autostart?"已开启":"已关闭")+" · 打开工作台时启动已检测到的客户端",()=>act("autostart",{enabled:!state.autostart}),"btn-secondary")));
  if(state.preview) body.append(updateControls());else body.prepend(updateControls());
  if(first) body.prepend(firstSetup());
  body.scrollTop=top;
}
let mcpBack;
function mcpSettings(a,back=settings) {
  mcpBack=back;
  modal(name(a)+" · MCP","DESKTOP · 管理连接","mcp",a);drawMcp(a);
}
function drawMcp(a) {
  const c=state.clients[a]||{};
  const key=JSON.stringify([clientStatus(a),c.running,c.registered,c.detail,c.last_read,c.last_post,c.paused,c.backup,c.path]);
  if(modalVersion===key) return;
  const top=body.scrollTop;
  modalVersion=key;
  const controls=line(btn(mcpBack===settings?"返回设置":"返回双人设置",mcpBack));
  if(!state.preview){
    if(c.launch) controls.append(btn("打开客户端",()=>act("open",{client:a})));
    else controls.append(desktopLink(a));
    controls.append(btn(c.paused?"恢复接入":"重新检测",()=>act("sync",{client:a,action:c.paused?"enable":"auto"}),"btn-primary"));
    if(!c.registered&&!c.paused&&!c.detected) controls.append(btn("手动配置",()=>confirmAction("确认写入 "+name(a)+" 配置？",
      "仅用于已安装但未自动识别的客户端。将添加 bridgechat_win，并备份已有配置。请先核对路径。\n"+(c.path||""),"确认写入",()=>act("sync",{client:a,action:"enable"},()=>mcpSettings(a,mcpBack)),()=>mcpSettings(a,mcpBack))));
    if(!c.paused) controls.append(btn("撤销接入",()=>confirmAction("撤销 "+name(a)+" MCP 接入？","将停止这位助手的未完成任务，暂停接单和自动注册，并尝试移除本工作台添加的配置项。登录与 API 授权不变。","确认撤销",()=>act("sync",{client:a,action:"disable"},()=>mcpSettings(a,mcpBack)),()=>mcpSettings(a,mcpBack))));
  }
  body.replaceChildren(block(kv("桌面应用",c.running?"运行中":c.detected?"已检测":"未检测到"),
    kv("配置文件",c.registered?"已写入":"尚未写入"),kv("MCP 会话",clientStatus(a)),kv("上次读取",stamp(c.last_read)),kv("上次写回",stamp(c.last_post)),
    state.preview?para("以上为模拟状态。"):para(c.detail||"请在客户端内确认登录和 MCP 信任。")),
    block(para("MCP 已连接仅表示客户端建立了工具会话。实际调用请看读取和写回时间，自动接单请到助手页检查。"),
      !state.preview&&c.path&&kv("配置位置",c.path),!state.preview&&c.backup&&kv("最近备份",c.backup)),
    controls,btn("查看自动接单",()=>agentSettings(a),"text-link-btn"));
  body.scrollTop=top;
}
function desktopLink(a) {
  if(state.preview || !primary.includes(a)) return null;
  const link=el("a","btn-secondary",name(a)+" 桌面官网 ↗");
  link.href=a==="codex"?"https://openai.com/codex/":"https://www.codebuddy.cn/work/";
  link.target="_blank";link.rel="noopener noreferrer";return link;
}
function official(a,s) {
  const ag=mainActor(a);
  if(state.preview) return null;
  if(web(a)&&ag.native) return btn("打开 "+name(a),()=>act("launch_peer",{actor:a}),"btn-primary");
  if(!ag.url || !/^https:\/\//.test(ag.url)) return null;
  const link=el("a","btn-secondary",s+" ↗");
  link.href=ag.url;link.target="_blank";link.rel="noopener noreferrer";return link;
}
function connectControls(a) {
  const ag=mainActor(a), isWB=a==="workbuddy";
  const n=line();
  if(state.preview) return para("预览模式不登录、不安装，也不接受真实密钥。");
  if(ag.can_login) n.append(btn(isWB?"单独登录 WorkBuddy Code":"登录 "+name(a),()=>act("login",{actor:a},null,180000),"btn-primary"));
  if(ag.installable) n.append(btn("安装 "+(isWB?"WorkBuddy Code":name(a))+" CLI",()=>confirmAction("安装官方命令行工具？",
    "BridgeChat 将从官方源下载 "+(isWB?"WorkBuddy Code":name(a))+" CLI，校验后直接解压至当前用户专属目录。请预留 1.5 GB 空间并保持工作台打开，完成后请本人登录。","下载并安装",()=>{
      agentSettings(a);toast("正在准备下载…");act("install",{actor:a},null,240000);
    },()=>agentSettings(a))));
  const url=official(a,"官方说明");if(url)n.append(url);
  if(primary.includes(a)&&!state.clients[a]?.launch)n.append(desktopLink(a));
  return n;
}
function importAnswer(a) {
  modal("录入 "+name(a)+" 答复","IMPORT · "+room().name);
  const fieldText=field("外部答复","","area",4000,"粘贴外部答复…");let sig="",id="";
  const ref=reply;
  const send=()=>{
    const text=fieldText.value.trim();if(!text) return toast("请填写外部答复。");
    if(sig!==text){sig=text;id=uid();}
    act("import",{room_id:roomId,actor:a,text,request_id:id,reply_to:ref?.id||""},()=>{
      setReply(null);autoScroll=true;closeModal();collapse();resetSearch();
    });
  };
  body.append(para("将标注「手动录入」，不自动发送给其他成员。"+(ref?"引用 "+name(ref.sender)+" 的消息。":"")),
    fieldText,line(btn("返回",()=>agentSettings(a)),btn("录入答复",send,"btn-primary")));
  fieldText.focus();
}
function configureBox(a) {
  const ag=mainActor(a),wb=a==="workbuddy";
  const route=ag.route||"auto";
  const key=field(wb?"OAuth 访问令牌":"API 密钥","","password",8192,ag.configured?"留空保留原授权":"仅使用此电脑使用者自己的凭据");
  key.autocomplete="new-password";
  const model=field("模型名称",wb?"":ag.model||"","text",96,"输入供应商支持的模型 ID");
  const routes=dropdown("WorkBuddy 接单通道",routeNames,route,()=>{});
  if(wb){
    key.id="assistantToken";routes.id="workbuddyRoute";routes.dataset.saved=route;
  }
  const apply=clear=>{
    const data={actor:a,secret:clear?"":key.value.trim(),model:wb?"":model.value.trim(),route:wb?routes.value:route,clear};
    key.value="";
    act("configure",data,async()=>{
      closeModal();toast(clear?"已清除本机保存的授权":"设置已保存");
    });
  };
  const save=btn("保存设置",()=>apply(false),"btn-primary");
  const actions=line(save);
  if(ag.configured||wb){
    const clear=btn("清除授权",()=>confirmAction("清除 "+name(a)+" 的本地授权？","将删除 BridgeChat 保存的凭据并重置该助手的本机设置。需要撤销平台授权时，请同时前往对应服务管理。","确认清除",()=>apply(true),()=>agentSettings(a)));
    if(wb){clear.id="clearAssistantAuth";clear.hidden=!ag.configured;}
    actions.append(clear);
  }
  return block(wb?label("接单通道",routes):label("模型名称",model),
    label(wb?"本地助理 OAuth 访问令牌（可选）":"本机 API 密钥",key),
    para("留空保留现有凭据。请勿在聊天中发送登录密码、密钥或令牌。"),actions);
}
function agentSettings(a) {
  if(!state) return;
  if(!names[a]) return settings();
  const wb=a==="workbuddy",isApi=["openai","deepseek"].includes(a);
  modal(name(a),web(a)?"ASSISTANTS · 独立入口":"ASSISTANTS · 自动接单","assistant",a);
  const status=div("bc-group");status.id="agentStatus";body.append(status);drawAgentStatus(a);
  if(web(a)) {
    const link=official(a,"打开 "+name(a));
    body.append(para("此成员使用独立入口。请在对应应用或网站自行登录，BridgeChat 不会代发消息或读取网页对话。"),
      line(link,btn("录入答复",()=>importAnswer(a),"btn-primary")));
    if(state.preview) body.append(para("模拟预览已关闭外部跳转，可试用手动录入。"));
  } else {
    if(wb) body.append(block(el("strong","","选择接单方式"),
      para("希望每次打开就接单，可安装并登录 WorkBuddy Code，或使用已授权的本地助理。"),
      para("常规任务按桌面值班、本地助理、WorkBuddy Code 的顺序自动选择。"),
      state.collaboration&&"mirror" in state.collaboration&&para("要用双端留全文，请选择「自动选择」或「本地助理」并授权。本模式的接力任务只使用本地助理，多个入口共用历史。可请求优先使用已启用的专家，不保证实际召唤。"),
      para("桌面值班需要先确认 MCP 接入。在 WorkBuddy 新对话中说一次“请用 bridgechat_win 的 bridgechat_standby 接收文字任务，按返回的说明在本次值班期间持续接单和交回”。值班有时限，可能需要确认，结束后须重新发起。"),
      state.collaboration&&btn("专家、专家团与连接器值班说明",()=>standbyHelp(null,()=>agentSettings(a)),"text-link-btn"),
      para("本地助理使用你本人的 OAuth 授权。WorkBuddy Code 需要另行登录并具备相应 CLI 权益。")));
    else if(isApi) body.append(para("仅单独选中该 API 时，才会把本次任务和相关上下文发给服务商，可能产生费用。"));
    else body.append(para("使用这台电脑上已登录的命令行客户端自动处理任务。请自行完成官方登录和授权，能否实际收发以任务回复为准。"));
    const actions=div("connect-controls");actions.id="connectActions";actions.append(connectControls(a));body.append(actions);
    if(!state.preview&&(wb||isApi)) body.append(configureBox(a));
    if(primary.includes(a)) {
      if(a==="codex") {
        body.append(para("可以在已连接的 Codex 桌面对话中请助手使用 bridgechat_win 的 bridgechat_standby 持续接单。桌面值班有时限。"));
        if(state.collaboration)body.append(btn("查看桌面值班说明",()=>standbyHelp(null,()=>agentSettings(a)),"text-link-btn"));
      }
      body.append(btn("桌面与 MCP · "+clientStatus(a),()=>mcpSettings(a),"archive-item"));
    }
  }
  body.append(line(btn("全部助手",settings),btn("刷新状态",async()=>{await refresh(true);if(online)toast("已更新连接状态");}),
    !web(a)&&btn("单独发给 "+name(a),()=>pick(a),"btn-primary")));
}
function drawAgentStatus(a) {
  const ag=mainActor(a), n=$("agentStatus");
  if(!n) return;
  const key=JSON.stringify([ag,state.preview,state.clients[a]?.launch]);if(modalVersion===key) return;
  modalVersion=key;
  if($("connectActions"))$("connectActions").replaceChildren(connectControls(a));
  n.replaceChildren(kv("当前状态",state.preview?"本地模拟预览":badge(a)),kv("接入方式",web(a)?badge(a):modelText(a)),
    para(state.preview?"演示使用本机示例，未调用真实服务。":ag.detail||"请检查此成员的授权和可用性。"));
  if(a==="workbuddy"&&!state.preview) n.append(kv("桌面值班",ag.waiting?"等待接单":"未在值班"),kv("WorkBuddy Code",ag.wbcode?"已检测":"未检测到"));
  if(a==="workbuddy"&&ag.assistant)n.append(kv("本地助理",assistantLabels[ag.assistant.state]||"待检查"),para(ag.assistant.detail||""));
  if(a==="workbuddy"&&(ag.assistant||ag.login_service)){
    n.append(loginPanel(()=>agentSettings(a)));
    const routes=$("workbuddyRoute"),saved=ag.route||"auto";
    if(routes&&routes.dataset.saved!==saved){
      routes.value=saved;routes.dataset.saved=saved;
    }
    if($("assistantToken"))$("assistantToken").placeholder=ag.configured?"留空保留原授权":"仅使用此电脑使用者自己的凭据";
    if($("clearAssistantAuth"))$("clearAssistantAuth").hidden=!ag.configured;
  }
}
function guide() {
  modal("开始使用 BridgeChat","GUIDE · 使用说明");
  body.append(line(state&&btn("双人设置",quickSetup,"btn-primary"),guideButton()),block(el("strong","","1　使用这台电脑的账号"),
    para("从「助手」检查 Codex 和 WorkBuddy，分别完成所选通道的登录或授权。桌面 MCP 已注册或已连接，不代表能主动接单。模拟预览不会调用真实模型。")),
    block(el("strong","","2　直接发消息"),
      para("输入问题，按 Enter 发送，Shift+Enter 换行。双人讨论可选 1 至 20 轮，每轮两人各发言一次，最后由主讲汇总。超过 3 轮会在发送前再次确认。"),
      para("双人接力由第二位直接交付。点击单个助手或键入 @ 选择单发。仅发到频道不会发起任务。带 ↗ 的成员需要在外部使用，可把结果录入本频道。")),
    block(el("strong","","3　检查进度和结果"),
      para("在本频道查看发言、阶段和最后汇总。点击「停止」可中止后续步骤，已经发出的请求仍可能计费。中断后先核对已有回复，再回到原任务，从未完成的步骤继续。")),
    line(btn("频道可见范围",privacy),state&&btn("助手与自动接单",settings,"btn-primary")));
}
function privacy() {
  modal("频道可见范围","CHANNELS · 本机数据");
  body.append(para(roomId==="local"?"默认频道可供已授权的本机 BridgeChat MCP 客户端读取。":"独立频道不会自动作为 MCP 频道开放。"),
    para("发送时，选定的助手会收到本次文字，以及你引用的内容或本频道同组上次问答的节选。双人模式下双方可见任务和本轮讨论。请勿提交未获许可的敏感信息。"),
    para("群主便签仅保存于本机，不会随任务一起发送。标为结论的消息仍属于频道消息。"),
    btn("知道了",closeModal,"btn-primary"));
  if(state?.collaboration)body.insertBefore(para("保留会话时，客户端可能继续使用该会话的上下文。桌面值班和本地助理可沿用各自的历史。目录与连接器只读授权由本机各频道共用，开启双端互调后，两端可通过 MCP 检索目录。"),body.lastChild);
}
on("btnGuide",guide);on("roomGuardrailBtn",privacy);
for(const id of ["btnSettings","btnHeaderDir","btnOpenExtApi"]) on(id,settings);
on("btnQuit",()=>confirmAction("退出本机工作台？","所有频道的未完成任务会中断，重开后可查看并重试。未发送的草稿不会保存。客户端中的 MCP 服务可能继续运行。","退出工作台",async()=>{
  try {
    await api("exit");ended=true;seq++;clearInterval(timer);closeModal();
    $("app").hidden=true;$("ended").hidden=false;storage("bridge.key","");
  } catch(e){toast(e.message);}
}));
function draw() {
  $text("activeRoomTitle",room()?.name||"协作频道");
  $text("roomGuardrailText",roomId==="local"?"本地工作群":"独立频道");
  $text("activeRoomSandbox",state.preview?"模拟预览":"本机工作台");
  jobBar();drawRooms();drawAgents();updateCompose();drawMessages();drawUpdate();
  if(panel.open) {
    if(modalKey==="jobs") drawHistory();
    if(modalKey==="settings") drawSettings();
    if(modalKey==="mcp") drawMcp(modalId);
    if(modalKey==="assistant") drawAgentStatus(modalId);
    if(modalKey==="native") drawNative();
    if(modalKey==="mirror") drawMirrorLogin();
    if(modalKey==="quickPair") drawPair();
    if(modalKey==="pairModels") drawPairModels();
    if(modalKey==="catalog") drawCatalog();
  }
}
document.querySelector("#activeRoomStatusPill .state-label").id="activeRoomStatusPillLabel";
updateCompose();refresh(true);
const timer=setInterval(()=>refresh(),1400);
document.addEventListener("visibilitychange",()=>{if(!document.hidden)refresh(true);});
})();

