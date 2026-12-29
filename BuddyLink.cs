using System;
using NativeUI;
using System.Runtime.InteropServices;
using System.IO;
using System.Diagnostics;
using System.Collections.Generic;
using System.Threading;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Web.Script.Serialization;
using A = NativeUI.IUIAutomationElement;

// Target only the installed WorkBuddy desktop client. No clipboard, command entry, or generic text sender.
internal static class BuddyLink {
    [DllImport("user32.dll")] static extern bool SetProcessDPIAware();
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr hwnd,int cmd);
    [DllImport("user32.dll")] static extern bool SetCursorPos(int x,int y);
    [DllImport("user32.dll")] static extern void mouse_event(uint f,uint x,uint y,uint d,UIntPtr e);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd,out uint pid);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(POINT pt);
    [StructLayout(LayoutKind.Sequential)] struct POINT { public int x,y; }
    [StructLayout(LayoutKind.Explicit,Size=40)]
    struct INPUT {
        [FieldOffset(0)] public uint kind;
        [FieldOffset(10)] public ushort scan;
        [FieldOffset(12)] public uint flags;
    }
    [DllImport("user32.dll")] static extern uint SendInput(uint count, INPUT[] keys, int size);
    [DllImport("user32.dll")] static extern short GetAsyncKeyState(int key);
    static void TypeCommand(A edit,string command){
        // Chromium contenteditable fields need real text events. Never touch the clipboard or simulate Enter.
        Check(edit.CurrentHasKeyboardFocus!=0&&Same(ui.GetFocusedElement(),edit),"输入框已失去焦点，未发口令。");
        var keys=new List<INPUT>();
        foreach(char c in command){
            keys.Add(new INPUT{kind=1,scan=c,flags=4});
            keys.Add(new INPUT{kind=1,scan=c,flags=6});
        }
        Check(new[]{16,17,18,91,92}.All(k=>(GetAsyncKeyState(k)&0x8000)==0),"请松开键盘后重试。");
        Watch();
        Check(SendInput((uint)keys.Count,keys.ToArray(),40)==keys.Count,"无法完整输入值班口令，请检查输入框。");
    }
    static IntPtr hwnd;
    static A root;
    static int pid;
    static string stage="窗口";
    static bool sent;
    static readonly JavaScriptSerializer js=new JavaScriptSerializer();
    sealed class Stopped:Exception { public Stopped(string s):base(s){} }
    static void Check(bool ok,string label) { if(!ok)throw new Stopped(label); }
    static void Watch() {
        uint id;
        GetWindowThreadProcessId(hwnd,out id);
        Check(hwnd==GetForegroundWindow() && id==pid,"WorkBuddy 不在前台，请保持窗口可见后重试。");
    }
    static IUIAutomation ui;
    static class ControlType {
        public const int Button=50000, Edit=50004, ListItem=50007, Menu=50009, MenuItem=50011, TabItem=50019, Text=50020, Group=50026;
    }
    static string Name(A e){return e.CurrentName??"";}
    static A[] Items(A scope,int t,string text=null){
        var cond=ui.CreatePropertyCondition(30003,t);
        if(text!=null)cond=ui.CreateAndCondition(cond,ui.CreatePropertyCondition(30005,text));
        var set=scope.FindAll((TreeScope)4,cond);
        return Enumerable.Range(0,set.Length).Select(i=>set.GetElement(i)).ToArray();
    }
    static bool Same(A a,A b){return a!=null&&b!=null&&ui.CompareElements(a,b)!=0;}
    static bool Pattern(A e,int id,out object value){
        value=e.GetCurrentPattern(id);
        return value!=null;
    }
    static A One(A[] a){return a.Length==1?a[0]:null;}
    static A Wait(Func<A> query,int ms=2400,bool required=true){
        var sw=Stopwatch.StartNew();
        do {
            Watch();
            try{var e=query();if(e!=null)return e;}catch(COMException){}
            Thread.Sleep(85);
        }while(sw.ElapsedMilliseconds<ms);
        if(required)throw new Stopped("未识别到"+stage+"，请确认 WorkBuddy 已登录且没有弹窗。");
        return null;
    }
    static void Activate(string launcher) {
        Check(Path.GetFileName(launcher).Equals("WorkBuddy.exe",StringComparison.OrdinalIgnoreCase)&&File.Exists(launcher),"请先安装 WorkBuddy 桌面版。");
        string dir=Path.GetDirectoryName(Path.GetFullPath(launcher))+Path.DirectorySeparatorChar;
        for(int i=0;i<80;i++){
            var wins=new List<Process>();
            foreach(var name in new[]{"WorkBuddy-app","WorkBuddy"})
                foreach(var p in Process.GetProcessesByName(name)){
                    try{
                        if(p.MainWindowHandle==IntPtr.Zero||!p.MainWindowTitle.Contains("WorkBuddy"))continue;
                        string path=p.MainModule.FileName;
                        if(path.Equals(launcher,StringComparison.OrdinalIgnoreCase)||
                           (path.StartsWith(dir+"versions\\",StringComparison.OrdinalIgnoreCase)&&
                            Path.GetFileName(path).Equals("WorkBuddy-app.exe",StringComparison.OrdinalIgnoreCase)))wins.Add(p);
                    }catch(Exception){}
                }
            Check(wins.Count<=1,"检测到多个 WorkBuddy 窗口，请只保留要使用的窗口。");
            if(wins.Count==1){pid=wins[0].Id;hwnd=wins[0].MainWindowHandle;break;}
            Thread.Sleep(150);
        }
        Check(hwnd!=IntPtr.Zero,"没有找到 WorkBuddy 窗口，请打开桌面版后重试。");
        if(IsIconic(hwnd))ShowWindow(hwnd,9);
        ui=new CUIAutomation();root=ui.ElementFromHandle(hwnd);
        if(GetForegroundWindow()!=hwnd)SetForegroundWindow(hwnd);
        Thread.Sleep(220);
        if(GetForegroundWindow()!=hwnd){
            try{root.SetFocus();}catch(InvalidOperationException){}
            Thread.Sleep(270);
        }
        Watch();
    }
    static void PointAt(A e, bool click){
        Watch();
        var rect=e.CurrentBoundingRectangle;
        Check(rect.right-rect.left>1&&rect.bottom-rect.top>1&&e.CurrentIsEnabled!=0,"当前选项不可操作。");
        var pt=new POINT{x=(rect.left+rect.right)/2,y=(rect.top+rect.bottom)/2};
        uint id;
        GetWindowThreadProcessId(WindowFromPoint(pt),out id);
        Check(id==pid,"WorkBuddy 被遮挡，请移开覆盖窗口后重试。");
        SetCursorPos(pt.x,pt.y);
        if(!click)return;
        Thread.Sleep(55);
        Watch();
        var hit=ui.ElementFromPoint(new tagPOINT{x=pt.x,y=pt.y});
        for(int i=0;i<8&&hit!=null&&!Same(hit,e);i++)hit=ui.ControlViewWalker.GetParentElement(hit);
        Check(hit!=null&&Same(hit,e),"控件位置发生变化，已停止操作。");
        Watch();
        mouse_event(2,0,0,0,UIntPtr.Zero);mouse_event(4,0,0,0,UIntPtr.Zero);
        Thread.Sleep(180);
    }
    static void Click(A e){
        Watch();object inv;
        Check(e!=null&&e.CurrentIsEnabled!=0,"当前操作不可用。");
        if(Pattern(e,10000,out inv)){
            ((IUIAutomationInvokePattern)inv).Invoke();Thread.Sleep(210);
        }else PointAt(e,true);
    }
    static bool ModelControl(A e){return Name(e).StartsWith("Select model: ",StringComparison.Ordinal);}
    static A Trigger(){return One(Items(root,ControlType.Button).Where(ModelControl).ToArray());}
    static A Menu(){return One(Items(root,ControlType.Menu).Where(ModelControl).ToArray());}
    static string Selected(){return Name(Wait(Trigger)).Substring("Select model: ".Length).Trim();}
    static A OpenMenu(){
        stage="模型菜单";
        if(Menu()==null)Click(Wait(Trigger));
        return Wait(Menu);
    }
    static void CloseMenu(){
        if(Menu()!=null){
            var tab=One(Items(root,ControlType.TabItem,"新建任务"));
            if(tab!=null)PointAt(tab,false);
            var b=Trigger();
            if(b!=null)PointAt(b,true);
        }
    }
    static Dictionary<string,A> ListModels(A menu){
        var list=new Dictionary<string,A>();
        foreach(var e in Items(menu,ControlType.ListItem)){
            var first=Items(e,ControlType.Text).FirstOrDefault();
            if(first==null||e.CurrentIsEnabled==0)continue;
            var n=Name(first).Trim();
            if(n.Length>0&&n.Length<=84&&!n.Any(Char.IsControl)&&!list.ContainsKey(n))list.Add(n,e);
        }
        Check(list.Count>0,"模型菜单未加载，请重试。");
        return list;
    }
    static A Editor(){
        return One(Items(root,ControlType.Edit).Where(e=>e.CurrentIsEnabled!=0&&e.CurrentIsPassword==0&&e.CurrentIsOffscreen==0).ToArray());
    }
    static A SendButton(){return One(Items(root,ControlType.Button,"发送"));}
    static string Value(A edit){
        object v;
        Check(Pattern(edit,10002,out v),"无法核对输入框内容，已停止。");
        return ((IUIAutomationValuePattern)v).CurrentValue.Replace("\ufeff","").Replace("\u200b","").Trim();
    }
    static void Empty(A edit){
        var val=Value(edit);
        Check((val==""||val=="今天帮你做些什么？@ 添加上下文，/调用技能与指令")&&
              SendButton()!=null&&SendButton().CurrentIsEnabled==0,"输入区已有内容或附件，请先保留草稿。");
    }
    static A Blank(){
        stage="空白新任务";
        var e=Wait(Editor);
        Empty(e);
        Check(Items(root,ControlType.MenuItem,"选择分组").Length==1,"当前不是空白新任务，已停止。");
        return e;
    }
    static A Card(A menu,string model){
        return Items(menu,ControlType.Group).FirstOrDefault(g=>{
            var first=Items(g,ControlType.Text).FirstOrDefault();
            return first!=null&&Name(first)==model;
        });
    }
    static string[] Strength(A menu,A row,string model,string want){
        stage="思考强度";
        object scroll;
        if(Pattern(row,10017,out scroll))
            ((IUIAutomationScrollItemPattern)scroll).ScrollIntoView();
        Thread.Sleep(200);
        PointAt(row,false);
        var card=Wait(()=>Card(menu,model),2000,false);
        if(card==null)return new string[0];
        var fields=Items(card,ControlType.Text);
        var idx=Array.FindIndex(fields,t=>Name(t)=="思考强度");
        if(idx<0||idx+1>=fields.Length)return new string[0];
        var choice=fields[idx+1];
        string current=Name(choice);
        PointAt(choice,false);
        var fly=Wait(()=>Items(card,ControlType.Group).FirstOrDefault(g=>Items(g,ControlType.Text).Any(x=>Name(x)=="思考强度"||Name(x)=="思考模式")),1550,false);
        if(fly==null)return new string[0];
        var toggle=One(Items(fly,ControlType.Button,"思考模式"));
        var levels=Items(fly,ControlType.Text).Where(t=>Regex.IsMatch(Name(t),@"^(关闭|开启|极低|低|中|高|较高|超高|极高|极致|自动|标准|深度|快速|最高|普通|轻量|最大)$")).ToArray();
        var options=toggle!=null?new[]{"关闭","开启"}:levels.Select(Name).Distinct().ToArray();
        if(want!=""){
            Check(options.Contains(want),"此模型不再支持所选思考程度。");
            if(current!=want){
                if(toggle!=null){
                    Check(current=="开启"||current=="关闭","无法确认原开关状态。");Click(toggle);
                }else PointAt(levels.Single(t=>Name(t)==want),true);
                Thread.Sleep(200);
            }
        }
        return options;
    }
    static void VerifyStrength(string model,string effort){
        if(effort=="")return;
        var menu=OpenMenu();
        var row=ListModels(menu)[model];
        object scroll;
        if(Pattern(row,10017,out scroll))((IUIAutomationScrollItemPattern)scroll).ScrollIntoView();
        Thread.Sleep(190);
        PointAt(row,false);
        var card=Wait(()=>Card(menu,model));
        var texts=Items(card,ControlType.Text).Select(Name).ToArray();
        int i=Array.IndexOf(texts,"思考强度");
        Check(i>=0&&i+1<texts.Length&&texts[i+1]==effort,"思考程度未生效，未发送口令。");
        CloseMenu();
    }
    static object Run(Dictionary<string,string> p) {
        string action=p["action"],model=p["model"],effort=p["effort"],shift=p["shift"];
        bool start=action=="start";
        Check(action=="workbuddy"||action=="efforts"||(start&&Regex.IsMatch(shift,"^[a-f0-9]{16}$")),"操作无效。");
        Activate(p["launch"]);
        stage="新建任务按钮";
        var tab=Wait(()=>One(Items(root,ControlType.TabItem,"新建任务")),6500);
        if(Menu()!=null)CloseMenu();
        if(start||Trigger()==null){
            var edit=Editor();
            if(edit!=null)Empty(edit);
            Click(tab);Thread.Sleep(340);
            Blank();
        }
        stage="当前模型";
        string active=Selected();
        var menu=OpenMenu();
        var models=ListModels(menu);
        var free=models.Where(kv=>Name(kv.Value).Contains("限时免费")&&Name(kv.Value).Contains("0.00x")).Select(kv=>kv.Key).ToArray();
        var levels=new string[0];
        if(model!=""){
            Check(models.ContainsKey(model),"所选模型不再可用，请刷新列表。");
            var row=models[model];
            if(action=="efforts"||effort!=""){
                levels=Strength(menu,row,model,start?effort:"");
                Check(!start||effort==""||levels.Contains(effort),"无法核对思考强度，未发送口令。");
            }
            if(start){
                stage="指定模型";
                if(Menu()!=null){
                    row=ListModels(Menu())[model];
                    object scroll;
                    if(Pattern(row,10017,out scroll))((IUIAutomationScrollItemPattern)scroll).ScrollIntoView();
                    Thread.Sleep(200);
                    Click(row);
                }
                if(Menu()!=null)CloseMenu();
                Check(Selected()==model,"模型切换未生效，未发送口令。");
                VerifyStrength(model,effort);
                active=model;
            }
        }
        if(Menu()!=null)CloseMenu();
        if(start){
            stage="值班口令输入框";
            Check(Selected()==active,"模型已变更，未发口令。");
            var edit=Blank();Watch();
            string command="请现在使用 bridgechat_win 的 bridgechat_standby 持续值班。每次调用都必须传参数 shift=\""+shift+"\"，不指定专家、团队或连接器。收到任务仅按提供的文字答复，用 bridgechat_deliver 交回结果，然后继续用同一 shift 等待。收到 waiting 继续等，收到 end 或我叫停时结束。";
            PointAt(edit,true);
            edit.SetFocus();Thread.Sleep(130);Watch();
            Empty(edit);
            stage="发送按钮";
            TypeCommand(edit,command);
            Thread.Sleep(360);
            var send=Wait(()=>{var b=SendButton();return b!=null&&b.CurrentIsEnabled!=0?b:null;},2000);
            Check(Same(edit,Editor()),"输入框已改变，已停止。");
            stage="完整值班口令";
            Check(Wait(()=>Value(edit)==command?edit:null,4200,false)!=null,"输入内容与口令不符，已停止。");
            Check(Selected()==active,"发送前模型已变更，已停止。");
            Check(Items(root,ControlType.MenuItem,"选择分组").Length==1,"新任务已变更，已停止。");
            Watch();
            Check(Same(send,SendButton())&&Value(edit)==command,"发送目标发生变化，已停止。");
            sent=true;
            Click(send);
            // Match only a rejection attached to the newly posted command. Never repeat the action.
            var sw=Stopwatch.StartNew();
            while(sw.ElapsedMilliseconds<5800&&GetForegroundWindow()==hwnd){
                try{
                    if(Items(root,ControlType.Text,"积分已用完，请购买积分或升级套餐").Length>0&&
                        Items(root,ControlType.Text,"任务被中断").Length>0&&Items(root,ControlType.Text,command).Length==1)
                        return new {ok=false,sent=true,rejected=true,error=free.Contains(active)
                            ?"WorkBuddy 提示积分已用完，限时免费模型也未接单。请等额度恢复后再开启值班。"
                            :"WorkBuddy 提示积分已用完，未开启值班。请等额度恢复，或在「模型与思考」查看免费选项。"};
                }catch(COMException){break;}
                Thread.Sleep(320);
            }
        }
        return new {ok=true,models=models.Keys.ToArray(),free=free,current=active,efforts=levels,sent=sent};
    }
    [MTAThread]
    static void Main(){
        SetProcessDPIAware();
        Console.InputEncoding=new UTF8Encoding(false);Console.OutputEncoding=new UTF8Encoding(false);
        try {
            var p=js.Deserialize<Dictionary<string,string>>(Console.ReadLine());
            Console.WriteLine(js.Serialize(Run(p)));
        }catch(Exception ex){
            Console.WriteLine(js.Serialize(new {ok=false,sent=sent,error=ex is Stopped?ex.Message:stage+"操作未完成（"+ex.GetType().Name+"）。请检查 WorkBuddy 桌面状态。"}));
        }finally{
            if(hwnd!=IntPtr.Zero&&GetForegroundWindow()==hwnd){
                try {
                    var apps=Process.GetProcessesByName("BridgeChat").Where(b=>b.MainWindowHandle!=IntPtr.Zero&&
                        Path.GetDirectoryName(b.MainModule.FileName)==AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\')).ToArray();
                    if(apps.Length==1)SetForegroundWindow(apps[0].MainWindowHandle);
                } catch(Exception){}
            }
        }
    }
}
