"""Static pages for the independent BridgeChat grant broker. No analytics or scripts."""
import base64
import hashlib

STYLE = """
*{box-sizing:border-box}
body{background:#f3f6f9;color:#1a293d;font:16px/1.8 system-ui,"Microsoft YaHei",sans-serif;margin:0}
main{width:min(560px,92%);margin:6vh auto;background:white;border:1px solid #e0e7ed;
border-radius:18px;padding:clamp(21px,5vw,44px);box-shadow:0 14px 40px #283b5210}
header{display:flex;align-items:center;gap:11px;font-size:17px;letter-spacing:-.2px}
header b{color:white;background:#185dcc;padding:0 9px;border-radius:10px;line-height:36px;font-size:15px}
header small{color:#64758b;font-size:13px;margin-left:auto}
h1{font-size:26px;line-height:1.35;margin:28px 0 14px;letter-spacing:-.5px}
h2{font-size:17px;margin:20px 0 6px}p{margin:9px 0 18px;color:#43536a;font-size:15px}
code{font:600 clamp(22px,7vw,32px) ui-monospace,monospace;background:#edf4ff;color:#154995;
letter-spacing:.2em;display:block;text-align:center;padding:14px 10px;border-radius:10px}
a{color:#1656b8;text-underline-offset:4px}a[href="/confirm"]{display:block;padding:12px 8px;
text-align:center;border-radius:10px;background:#185dcc;color:white;text-decoration:none;font-weight:600}
a[href="/confirm"]:hover{background:#144da9}a:focus-visible{outline:3px solid #f2b538;outline-offset:4px}
footer{border-top:1px solid #e1e7ed;color:#64758b;font-size:13px;padding-top:16px;margin-top:25px}
"""
HASH = base64.b64encode(hashlib.sha256(STYLE.encode()).digest()).decode()
CSP = ("default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'; "
       "style-src 'sha256-" + HASH + "'")


def shell(title, message):
    # Caller uses fixed messages and an optional 8-character lowercase hex code only.
    return ("<!doctype html><html lang='zh-CN'><head><meta charset='UTF-8'>"
            "<meta name='viewport' content='width=device-width,initial-scale=1'>"
            "<meta name='referrer' content='no-referrer'><meta name='robots' content='noindex'>"
            "<title>BridgeChat · " + title + "</title><style>" + STYLE + "</style></head>"
            "<body><main><header><b>BC</b><strong>BridgeChat</strong><small>Windows 独立版</small></header>"
            "<h1>" + title + "</h1>" + message +
            "<footer>这是独立的第三方应用。只在 WorkBuddy 官方页面登录，切勿向他人提供验证码或令牌。</footer>"
            "</main></body></html>")


def landing(ready, privacy):
    if privacy:
        return shell("授权与数据处理", """
<p>BridgeChat 让你从 Windows 工作台向本人已登录的 WorkBuddy 本地助理发起任务。
授权服务只负责登录与续期。请在信任部署方及其托管环境时继续。</p>
<h2>你授予哪些权限</h2>
<p>读取本地助理的在线状态、消息历史，以及向助理发送消息。这些权限覆盖本地助理的共享会话。
本应用不申请个人资料、联系方式、积分或云任务权限。</p>
<h2>谁能接触数据</h2>
<p>Windows 直接与 WorkBuddy 通信。选用共同讨论时，相关内容还会传给你选择的其他助手。
授权服务不接收聊天正文。它处理一次性授权码和令牌，托管平台负责 HTTPS 接入并可能处理网络元数据。
免费托管试用部署位于新加坡，授权信息可能跨境传输。请遵守所在单位的数据管理要求。</p>
<h2>如何保存与清除</h2>
<p>浏览器核对信息最多有效 10 分钟。完成换票后，待领取结果最多保留 5 分钟。
服务端加密保存续期令牌，每张最长 60 天，平台轮换时替换。为防重复续期，短期访问令牌会加密缓存最多 30 秒。
设备凭证与访问令牌由 Windows 当前用户加密保存。服务的应用日志不记录票据或请求正文。</p>
<p>如需停用，请在 WorkBuddy 撤销该应用授权，再在 BridgeChat 清除本机授权。
仅删除本机配置无法撤销平台已发放的访问令牌。服务端记录在成功解绑、确认授权失效或到期时清除。
如需协助，请联系为你开通试用的管理员，不要公开提交个人数据。</p>""")
    state = ("授权服务已配置。请从本机 BridgeChat 的 WorkBuddy 设置发起授权。"
             if ready else "正在准备开放平台接入，暂未开放登录。请等待应用审核和接入验证完成。")
    return shell("WorkBuddy 本地助理", "<p>" + state + "</p>"
                 "<p>使用自己的账号授权后，BridgeChat 可以查询助理在线状态、发送任务并读取回复。"
                 "日常续期自动进行。授权失效、平台要求重新确认或服务数据丢失时，需要再次登录。</p>"
                 "<p><a href='/privacy'>查看授权与数据处理说明</a></p>")
