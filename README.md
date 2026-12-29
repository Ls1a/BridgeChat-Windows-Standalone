# BridgeChat Windows 独立版

在同一台 Windows 电脑上，把一个问题交给 Codex 与 WorkBuddy。默认由 Codex 起草，WorkBuddy 复核，Codex 在原频道汇总。也可以交换主讲、单独提问或让第二位直接交稿。

**[下载 Windows x64 安装包](https://github.com/Ls1a/BridgeChat-Windows-Standalone/releases/latest/download/BridgeChat-Windows-x64-Setup.exe)**　·　[查看版本和校验值](https://github.com/Ls1a/BridgeChat-Windows-Standalone/releases/latest)　·　[使用说明](使用说明.txt)

![读书会通知双人讨论示例，全部回复均为模拟](docs/preview.png)

## 第一次使用

1. 在普通 Windows 10 或 11 x64 账户下双击安装包。工作台随安装启动，在默认浏览器打开本机页面。安装包未做 Windows Authenticode 签名，请核对来源、发行页校验值和单位软件安装规定。
2. 点「助手」。缺少工具时，点「一起安装所缺工具」并确认。请预留 1.5 GB。已有兼容版本可以直接使用。
3. 分别点击「登录 Codex」与「登录 WorkBuddy Code」，用自己的账号在官方窗口确认登录。已登录且有相应权益时可跳过。
4. 在「双人讨论」里写一条简短要求，按 Enter。看到初稿、复核和汇总三条回复，就完成了一轮实际验收。

自动讨论需要 [Codex CLI](https://developers.openai.com/codex/noninteractive/) 及 [WorkBuddy Code CLI](https://www.codebuddy.cn/docs/cli/headless) 等可用的接单通道。腾讯提供的 [Windows 原生安装方式](https://www.workbuddy.cn/docs/cli/quickstart) 目前标为 Beta。请自行确认账号、网络和 [使用额度](https://www.workbuddy.cn/docs/workbuddy/Pricing)。普通桌面登录、MCP 已注册或握手都不能证明模型已经接单。客户端调用可能产生费用。

## 2.2 的原生会话与协作

- **原生会话**。默认保留两个命令行客户端的会话，按频道、单聊与双人讨论分开。取得新 Codex 会话编号时，默认通过[官方应用链接](https://developers.openai.com/codex/app/commands/#deep-links)请求在桌面打开一次。侧栏显示以本机客户端为准。在「原生会话」可以关闭自动打开、重新打开或重新开始。切换账号前建议重新开始。只重置关联，不清除任一服务的历史。
- **WorkBuddy 的两个入口**。想在桌面对话中看到回复，优先在希望接单的那段对话中开启值班，或选用已授权的[本地助理](https://open.workbuddy.cn/docs/openapi)。[本地助理](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Assistant)的远程入口共用记录。普通 [WorkBuddy Code](https://www.codebuddy.cn/docs/cli/cli-reference) 只保证按返回的会话编号请求在命令行续接。「仅原生会话」会阻止退回 WorkBuddy Code 或临时 Codex 对话，仍需在实际客户端核实是否显示。
- **专家与连接器**。可以手动登记、在 Windows 明确点击扫描本机 CodeBuddy 插件缓存，或导入 [WorkBuddy 专家](https://open.workbuddy.cn/docs/expert) / [专家团](https://open.workbuddy.cn/docs/expert-team)的清单或 ZIP，只解析展示资料。缓存条目可能已停用。本机目录并非完整在线商城。多位专家命中时，Codex 先发言可从至多四名候选中建议一名。若有同名同类型的桌面值班申报，可派给对应 MCP 会话。否则只参考资料或提示缺少通道。要用真正的专家，需在 [WorkBuddy 桌面](https://www.codebuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Expert-Center)召唤并声明值班。值班身份由客户端报告，工作台无法读取对话窗口进行核实。
- **只读申请**。需在 WorkBuddy 里完成[连接器授权](https://www.workbuddy.cn/docs/workbuddy/From-Beginner-to-Expert-Guide/Function-Description/Connector)，再在工作台逐项允许。选中或在本次问题中点名后，最多向 WorkBuddy 申请使用三项。连接器可能将查询发给相应服务，结果会进入该频道和本轮讨论。权限由原生服务实施，本工作台只限制所发请求，不能保证模型一定调用或核验第三方执行。请仅使用已授予只读权限的账号并核实来源。
- **双端互调**。在 BridgeChat 发起讨论无需额外开关。若要从两端自己的主会话主动找对方，需本人在「原生会话」开启「双端互调」，默认关闭。开启后，已接入的本机客户端可通过 MCP 检索目录、向对方委派和获取结果。默认共享频道可见任务与回帖，同一时间只接受一次互调，每端每小时最多 12 次，不能继续转交。是否选择工具及是否需额外确认由原生客户端控制。升级后如工具列表未更新，请重启对应客户端。

## 可用助手

| 助手 | 用法 |
| --- | --- |
| Codex、WorkBuddy | 主要接单组合。单发、接力、1 到 3 轮讨论，对应 1、2、3 至 7 次调用。 |
| WorkBuddy 桌面 | 可选择本人授权的[本地助理](https://open.workbuddy.cn/docs/openapi)，或先在专用对话里开启限时 MCP 值班。值班要保持会话，最长约半小时或 60 次等待。 |
| Antigravity、Grok Build | 另行安装并登录兼容的官方 CLI 后可单独提问。 |
| OpenAI、DeepSeek | 用自己的 API 密钥独立设置。仅在选中相应服务时发送。 |
| Grok Bot、Grok 网页、Meta Muse、ChatGPT 网页 | 通过独立入口使用，答复由用户选择录入，带有手动标记。 |

工作台支持多频道、引用、检索、24 个专家模板、标记结论、群主便签、交接单、Markdown 导出和浅深主题。当前以文字协作为主，不包含设备接续、远程控制、私人资料库或个人浏览器登录态。

## 检查更新、自动更新与热更新

在「助手」中查看版本，点击「检查更新」即可手动检查。「自动检查」和「自动安装」默认打开，可分别关闭。小时级轮询只读取本仓库的 GitHub 正式版。检查和下载无需 GitHub 登录。

- 打开工作台后检查一次，随后每 6 小时复查。只接受更新版本的正式发布，验证清单的发布签名与文件哈希。
- 后台程序一致时，可热加载签名界面包。后台和对话保持运行，页面在安全时刷新。
- 后台程序变化时，使用新安装包。自动安装需页面在前台，空闲约 1 分钟，任务已结束且没有正在编辑的草稿或弹窗。安装后工作台会重新打开。也可在设置页确认安装。
- 离线或校验失败会保留原版。首次完整安装需要下载安装程序，发行页中的界面包和清单供更新器使用。单独推送代码不会触发更新。

## 数据和权限

- 本机数据保存在 `%LOCALAPPDATA%\BridgeChatWin\data`。默认频道允许已接入的本机 MCP 客户端读取。新增独立频道不会通过默认房间的读取工具公开。发送任务时会向所选服务提供问题、引用或同组上次问答节选以及本次讨论前文。不要输入敏感或未获授权的内容。
- 工作台在修改客户端配置前备份已有文件，保留其他连接。通过「助手」查看与撤销本版的 `bridgechat_win` 接入。命令行登录由原服务管理。可选 API 凭据使用当前 Windows 用户的 DPAPI 保存。
- 关闭页面且无任务约 10 分钟后服务退出。也可点工作台的「退出」。卸载保留本机消息、配置备份、第三方登录和另行安装的命令行工具。

## 验证范围与维护

提供[构建、测试和发布说明](构建与测试.md)。当前的本地验证覆盖包内文件、独立配置、模拟助手讨论、MCP 进程、浏览器交互和签名更新流程。截图为隔离预览。Windows 安装界面、系统权限、真实账号接单和自动重启仍需实机验证。提交问题时请勿附上账号、配置备份、凭据或聊天数据。
