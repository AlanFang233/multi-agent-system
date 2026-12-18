# AgentForge 现场 Web 演示手册

在 WSL Ubuntu 的 `/home/alan/projects/multi-agent-system`、`feature/lightweight-execution` 分支操作。浏览器入口是 **http://127.0.0.1:8000/dashboard**。此服务使用真实 HKGAI；密钥由本机 `.env.hkgai.bak` 读取，不在网页、命令或报告中显示。

## 启动和停止

在 PowerShell 执行：

```powershell
wsl.exe -d Ubuntu --cd /home/alan/projects/multi-agent-system -- bash scripts/demo_start.sh --real
```

保持这个终端打开，再在浏览器访问 **`http://127.0.0.1:8000/dashboard`**。不要用浏览器直接打开 `src/agent_ecosystem/dashboard.html` 的 `file://` 路径；静态文件本身不是后端服务，旧标签因此会显示 Offline／Failed to fetch。新版静态页会自动转到 HTTP 入口。如果端口已经被本项目的 Web Demo 占用，直接打开网页即可。终端 `Ctrl+C` 正常停止；也可在另一个 PowerShell 终端执行：

```powershell
wsl.exe -d Ubuntu --cd /home/alan/projects/multi-agent-system -- bash scripts/demo_stop.sh
```

停止脚本只针对 `data/demo_web/server.pid` 所指向的 AgentForge Web Demo 进程；它会核对进程命令，不批量终止其他 Python 服务。

## 现场操作

1. **New Task**：在 **Task Prompt** 粘贴老师的原题。若老师指定角色和人数，在 **Team Instructions** 输入；否则留空。点击 **Preview Team** 看动态规划，再点 **Create & Start Agents** 或直接 **Run Task**。直接运行会先建组再启动任务。
2. **Live Execution**：看真实 Agent 卡片、DAG 节点、MCP 工具时间线、文件写入、错误、耗时和最终状态。展开 **Detailed event log** 可看同一 Workflow 的审计事件。页面每 3.5 秒刷新，手动刷新浏览器后从本地当前 Workflow ID 恢复。
3. **Artifacts**：在 Deliverables 中点 **Read / Preview**，Markdown 在页内阅读，HTML 可在隔离 iframe 中预览并通过 **Open Result** 打开，原文件可下载。文件每次打开都重新校验当前 Group Workspace 的 SHA-256；过期或未登记版本不会当作有效产物展示。
4. **Continue With Same Team**：返回 New Task，保留当前 Group，输入第二题并点 **Run Task**。原 Group Workspace、角色和授权工具继续使用。服务重启后若 Agent 尚未激活，网页会先重新激活同组，再提交任务。
5. **New Team**：切换到全新 Group，用于另一个 Scenario 或老师的陌生题目。**Needs your approval** 和 **Questions for you** 仅显示当前 Workflow 的待办，答复后原工作流继续。

## 可直接打开的真实成果

- [真实陌生任务：单车运营分析](http://127.0.0.1:8000/dashboard?workflow=wf_2ce9bf7150344127bcea19d8f404a226)；两名动态 Agent，Workflow `COMPLETED`，60 次总量和三天占比经独立复算。[原文件](http://127.0.0.1:8000/workflows/wf_2ce9bf7150344127bcea19d8f404a226/files/artifacts/bikeshare_brief.md)。
- [同组续题：周二与周三分析](http://127.0.0.1:8000/dashboard?workflow=wf_3e360acf25554b4c9899ca51cf077d2b)；Workflow `COMPLETED`，复用了前题 Workspace 文件，独立复算相差 12 次、相对周三高 80.0%。[原文件](http://127.0.0.1:8000/workflows/wf_3e360acf25554b4c9899ca51cf077d2b/files/artifacts/bikeshare_followup.md)。
- [真实三 Agent 指南续题](http://127.0.0.1:8000/dashboard?workflow=wf_12f88ab31ef84274bea3971b26e2cc8d)；Researcher、Writer、Reviewer 原团队跨任务续用 Group Workspace，Writer 修订、Reviewer 全文核查，Workflow `COMPLETED`。[最终 Markdown](http://127.0.0.1:8000/workflows/wf_12f88ab31ef84274bea3971b26e2cc8d/files/artifacts/responsible_ai_guide.md)。

**Mid_Test Results** 有三组、六题的最终成果卡片，主状态均为 **COMPLETED**。S1T1 点 **Open Meeting Room Booking System**，可现场查空闲、预订、查看冲突拒绝、取消，并查看同一数据的 Dashboard；S1T2 点 **Open Room Usage Dashboard**，可切换日期范围，零预订会议室也显示。两题使用本地持久化演示数据。新闻、事实核查和投资文章点 **Download Word** 得到 `.docx`，点 **Preview here** 在网页内阅读原文；S3T2 点 **Open Result** 打开 HTML 幻灯片。每张卡的 **Execution & validation** 保留真实 HKGAI 原始 Workflow 状态、Agent／MCP 时间线、内部警告和原文件；主状态的完成评估不改写历史。原 S1T2 Workflow 为 PARTIAL，页面使用独立修复、23 项测试通过的代码和 Web 演示。

## 故障检查

```powershell
wsl.exe -d Ubuntu --cd /home/alan/projects/multi-agent-system -- bash -lc "ss -ltnp | grep ':8000'"
```

若服务启动失败，检查 8000 是否有旧进程、`.env.hkgai.bak` 是否存在、HKGAI 通道是否可达。不要将模型密钥或 Group 私有正文粘贴进演示页面以外的公共服务。Workspace 与原始验收快照保留；清理前的本地数据备份在 `artifacts/demo_archive_20261125/`。
