"""Interactive offline demonstration. Excluded from the installer."""
import argparse
from pathlib import Path
import json, tempfile, subprocess, secrets, sys, hashlib, time
args=argparse.ArgumentParser()
args.add_argument("--installer",type=Path)
args.add_argument("--empty",action="store_true")
params=args.parse_args()
base=Path(__file__).resolve().parents[1]
tmp=base.parent/"tmp"
tmp.mkdir(exist_ok=True)
with tempfile.TemporaryDirectory(dir=tmp,prefix="showcase-") as sandbox:
    root=Path(sandbox)
    if params.installer:
        subprocess.run(["7zz","x","-y","-o"+sandbox,str(params.installer.resolve())],check=True,stdout=subprocess.DEVNULL)
        bundle=root/"$PLUGINSDIR/bundle"
        manifest=json.loads((bundle/"BridgeChatWin.manifest.json").read_bytes())
        assert all(hashlib.sha256((bundle/k).read_bytes()).hexdigest()==v for k,v in manifest.items())
        source=bundle/"app"
    else:
        bundle=root/"install"
        for k in ("runtime/python.exe","app/bridge.py"):
            f=bundle/k
            f.parent.mkdir(parents=True)
            f.touch()
        source=base
    sys.path.insert(0,str(source))
    import desk
    from providers import Providers
    from connections import Manager
    from turns import NAMES,PEERS
    home=root/"示例用户"
    data=root/"示例数据"
    for actor in ("workbuddy","codex"):
        (home/("."+actor)).mkdir(parents=True)
    manager=Manager(home,home/"Local",home/"Roaming",data,bundle,native=False)
    notice="帮我拟一条周三下午的读书会通知。请两位讨论一下，别写没确定的时间和地点。"
    class Example(Providers):
        preview=True
        def inspect(self):
            all_agents=super().inspect()
            for actor,item in all_agents.items():
                item.update(available=actor not in PEERS,detail="离线演示 · 未连接真实账号",url="")
            return all_agents
        def select(self,actors):
            return {a:("demo","模拟") for a in actors}
        def call(self,actor,route,prompt,cancel,jid):
            if prompt.startswith("【BridgeChat 会话记录】"):
                import re
                marker=re.search(r"\n(BC_ACK_[0-9a-f]{16})$",prompt)
                if marker:
                    return marker[1]
                cancel.wait(.25)
                task=prompt.rsplit("【本次任务】",1)[-1]
                if "讨论结论" in task or "接力定稿" in task:
                    return "演示结论 · 周三下午举行读书会，具体时间和地点另行通知。请大家自愿携书参加。"
                if "复核" in task:
                    return "演示复核 · 建议注明具体时间、地点另行通知，也可自愿带书。"
                return "演示起草 · 周三下午将举办读书会，欢迎大家分享阅读心得。"
            payload=json.loads(prompt.split("\n",1)[1])
            prev=payload.get("本次讨论的前文",[])
            cancel.wait(.08 if payload["本次要求"]==notice else 1.2)
            if payload["本次要求"]==notice and len(prev)<3:
                return ["建议先发一条预告，让大家留出时间。\n\n本周三下午将举办读书会，欢迎大家带一本喜欢的书，和同事们分享阅读心得。",
                        "建议补一句“具体时间和地点另行通知”。把带书写成自愿，也让没准备分享的同事放心参加。",
                        "读书会预告\n\n各位同事，本周三下午将举办读书会，具体时间和地点另行通知。欢迎大家来听听同事们的读书心得，也可以带一本喜欢的书，和大家分享。"][len(prev)]
            text=payload["本次要求"][:90]
            if "讨论结论" in prompt.split("\n",1)[0] or "接力定稿" in prompt.split("\n",1)[0]:
                return "演示结论 · 双方已完成交接，结果会显示在这一条消息中。当前预览只演示流程，没有调用真实模型。"
            if prev:
                return "演示复核 · 已收到"+prev[-1]["发言人"]+"的上一条发言，正在演示如何把建议交回主讲。"
            return "演示回复 · "+NAMES[actor]+" 已收到“"+text+"”。此处展示接单流程。"
    def make(*a):
        w=desk.Workspace(*a,apps=lambda:set(),launch=lambda *a:None,provider_factory=Example)
        for kind,name,description,tags in [
            ("expert","公文审阅","核对通知的对象、时间、地点和措辞。",["通知","写作"]),
            ("team","会议纪要","梳理议题、决议和待办事项。",["会议","整理"]),
            ("connector","示例日历","只读演示，不连接任何真实日历。",["日程"])]:
            w.api("collab",dict(op="add",entry=dict(name=name,kind=kind,description=description,tags=tags)))
        if not params.empty:
            for room in ("材料审阅","会议纪要"):
                w.api("room",dict(action="new",name=room))
            w.api("send",dict(text=notice,request_id="sample1",mode="discuss"))
            worker=w.studio.worker
            if worker:
                worker.join(4)
        return w
    route="/demo-"+secrets.token_urlsafe(22)
    original=desk.Handler.do_GET
    def get(self):
        if self.same_host() and self.path==route:
            self.send_response(302)
            self.send_header("Cache-Control","no-store")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Location","/#"+self.server.desk.key)
            self.end_headers()
            return
        return original(self)
    desk.Handler.do_GET=get
    desk.start(data,lambda:manager,factory=make,show=lambda url:print(url.split("/#")[0]+route,flush=True))
