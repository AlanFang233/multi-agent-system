# AgentForge Web Demo 最终交付记录

日期：2026-11-25（北京时间）。分支：`feature/lightweight-execution`。这份记录区分程序修复、真实模型运行、独立检查和仍未通过的原题；历史 PARTIAL 不改写为成功。

## 最新网页失败的实际根因

原 Workflow `wf_97422918db644b88b14ec36a08088d9d`、Group `team-232d8ebbb58f4906a7bb4621265b9212` 的 Writer **确实写入**了 `artifacts/responsible_ai_guide.md`（6,543 B），Researcher 写入 `artifacts/research_notes.md`（10,873 B），Group Memory 的 MCP 回执及 Workspace SHA-256 可核对。Planner 却把所需路径记为不带 `artifacts/` 的裸文件名；Artifact MCP 按约定写入 `artifacts/`，最终检查按字面路径比较，于是把真实文件误判为不存在并返回 FAILED。Reviewer 已读取并检查文件，节点 `completed` 代表 A2A 子任务结束，不等于最终交付验收。综合节点实际只有一个；旧网页沿多父依赖递归绘制 DAG，重复显示同一节点。旧网页也没有经过权限及哈希校验的文件浏览入口，所以用户看不到产物。最终状态与执行记录不一致是路径规范和 UI 呈现共同造成的。

修复后，裸文件名只在**本工作流确有该 `artifacts/` 文件的合法写入且现场大小、SHA-256 一致**时解析至真实路径。不同 Group 的旧文件不能补足本次任务要求。综合检查现在直接列出本工作流文件及完整 SHA-256，不再只展示历史 manifest 中的文件；无独立 QA 节点本身也不被误当作必需测试缺失。短的明确存根、标题空壳、预算缺口和真实测试失败仍阻止 COMPLETED。

同一指南任务真实 HKGAI 复测：首次新 Group 已写成实稿、Reviewer 通过，但综合节点未返回标准判定，诚实保持 PARTIAL；第二次写成实稿却被 `- MISSING: none` 误判，已修复解析；同组续题曾因缺 SHA-256 交接而读文件失败，现给续题 Prompt 注入组内现有文件的路径、大小和哈希。最后的同组真实续题 `wf_12f88ab31ef84274bea3971b26e2cc8d` 为 **COMPLETED**，Writer 修订、Reviewer 全文校验，文件可在 Web 中打开。具体浏览器入口见[现场手册](FINAL_DEMO_RUNBOOK.md)。

## 实现范围

- `src/agent_ecosystem/orchestration/service.py`：交付路径规范、工作流实际写入清单、综合判定提示、续题文件哈希、预算已耗尽但下游独立 Sandbox QA 真正通过时保留告警并允许完成。无进展、未测试、损坏或显式存根仍保持 PARTIAL／FAILED。
- `src/agent_ecosystem/memory/runner.py`：完善 QA 与写入提示；计划内短稿若包含 `Status: DRAFT`、禁止发布等明显未完成标记，拒绝当作初稿。
- `src/agent_ecosystem/sandbox_mcp_server.py`：`run_python` 用单独、有限长度的 `arguments` 传 CLI 参数，避免模型把参数拼进脚本路径；继续使用网络禁用、只读 Group Workspace 和 `/tmp` 运行时输出。
- `src/agent_ecosystem/coordinator.py`、`src/agent_ecosystem/midtest_demo.py`、`src/agent_ecosystem/dashboard.html`、`config/midtest_demo.json`：重做英文 Web 工作台，加入真实 Agent/Skills/MCP 卡片、单份 DAG、工作流事件与工具时间线、网页 HITL、续题、六题历史卡片、交付文件预览和下载。文件接口只开放当前 Workflow 有合法回执的路径，或历史快照列出的路径，且每次读取重新校验哈希和路径边界。
- `scripts/demo_web_server.py`、`scripts/demo_start.sh`、`scripts/demo_stop.sh`：真实 HKGAI 本机服务、独立演示 SQLite 与安全 PID 停止；服务只监听 `127.0.0.1:8000`。
- `.gitignore`：排除本地历史备份，避免将旧数据库和 Group 正文纳入提交。

## 真实运行与验收边界

原始老师 ZIP SHA-256 为 `e104fedbb6db46399936c69251ca2843dfa1e5845441f0a17af6e1af88cf25f2`。`attempt_09` 从原 ZIP 重建三组四 Agent Team，同场 Task 2 复用 Task 1 的 Group，独立 SQLite、真实 HKGAI、真实 A2A/MCP/Docker，无 FakeLLM 冒充。每题上限 600 秒，不自动批准或回答 HITL。六题结果如下；这是**修复综合清单和短存根识别前启动的进程**，所以不能用它宣称后续代码已真实通过。

| 任务 | Workflow | 秒 | 已落盘事实与剩余缺口 |
|---|---|---:|---|
| S1T1 | PARTIAL | 496.74 | `booking_system.py` 28,287 B、`test_booking_system.py` 9,491 B、使用指南 7,048 B；独立 Docker pytest 11 通过。实现节点在写成实稿后预算用尽，旧综合判定将其视为阻塞；新规则只在下游实际 QA 通过时降为可见告警。|
| S1T2 | PARTIAL | 439.40 | Dashboard 27,078 B、测试 6,605 B、指南 9,782 B。Agent QA 未完成独立测试；生成测试独立重跑 8 通过、1 因数据 fixture 格式错误而失败。代码的 `room_usage_summary` 仍仅遍历预订记录，未覆盖零预订会议室；不能宣称通过。|
| S2T1 | PARTIAL | 281.66 | 新闻正文 7,211 B、研究 8,638 B；事实核查文件仅 593 B、显式 DRAFT 占位。写入和验收均已增补阻拦，仍需真实重跑验证内容。|
| S2T2 | PARTIAL | 277.44 | 文章 10,781 B、证据简报与核查笔记均在盘，四节点完成。旧综合检查漏列这三个当前 Workflow 文件并虚构缺失；文章确有未独立核实的部分数字，文内已标明不确定性。|
| S3T1 | PARTIAL | 470.72 | 投资方案 13,281 B、风险报告 17,485 B、客户引言 8,698 B、研究 8,377 B 均在盘，旧综合又误报其中两份不存在。权重 60+15+15+7+3=100%，港币金额合计 1,000,000；实时估值与税费依据仍有明确未核实项。|
| S3T2 | PARTIAL | 438.34 | HTML 幻灯片 34,188 B、研究和风险资料在盘；HTML 节点预算耗尽，未完成本轮浏览器逐页验证。|

六题同次墙钟合计 **2,404.30 秒（40 分 04 秒）**，含真模型、组内串行执行，不含建组。这个运行未显示明显速度改善；复杂题仍需数分钟。因六题不具备通过条件，没有把 PARTIAL 改成 COMPLETED。完整工作流、文件快照、SHA-256、Agent 日志和工具事件见 [`attempt_09`](../artifacts/final_real_acceptance/attempt_09/)。

修正综合清单后，按原 ZIP、全新四 Agent Group 再定向运行 Scenario 2，见 [`attempt_10`](../artifacts/final_real_acceptance/attempt_10/)。S2T1 **PARTIAL／319.75 秒**：新闻正文 8,200 B、研究 10,345 B，但核查 Agent 在多次占位写入被拒后仍留下 7 字节 `initial`，并耗尽预算。该现场促成更严格的计划内极短稿拦截；它在这次启动的进程中尚未加载。S2T2 **PARTIAL／158.90 秒**：最终事实核查文章 13,736 B、证据简报 7,943 B 均实写且验证；核查交接稿未落盘，Verifier 无进展提前停止，综合节点正确指出这个缺口。新清单修复消除了“已写文件在检查中不可见”的误报，但未掩盖真正缺失。Task 2 时间较旧运行缩短，单次随机运行不能证明总体性能稳定提高。

## Web 与未知任务真实验证

在浏览器从 **New Task** 提交未预置的校园单车题，HKGAI 动态建立两 Agent（运营简报撰写、独立核查），分配 Skills/MCP，实际运行计算器和 Artifact 工具。`wf_2ce9bf7150344127bcea19d8f404a226` 为 **COMPLETED**，57 秒，`artifacts/bikeshare_brief.md` 973 B，独立复算 18+27+15=60，比例 30%／45%／25%。同一 Group 在网页继续任务，`wf_3e360acf25554b4c9899ca51cf077d2b` 为 **COMPLETED**，60.55 秒，复用前题文件，独立复算周二比周三多 12 次、80%。浏览器实测了实时 MCP 时间线、六题卡片、Markdown 预览和下载链接；文件打开时服务器重新核验 SHA-256。网页批准与澄清接口沿用现有机制，未在这两个无需 HITL 的真实任务中触发，因此不声称已做真实人工交互验收。

演示服务 `/health`、`/dashboard`、`/midtest/results` 和当前 Workflow 文件索引均返回 200。曾停启服务并验证 PID 限定停止。默认当前执行列表只保留三个实际 COMPLETED 的演示 Workflow；六题历史从独立快照读取，卡片逐项显示原状态及可核对文件。旧生产 DB、事件及非展示 Group 在删除前保存到 `artifacts/demo_archive_20261125/`（SQLite 备份、Group tar、备份清单），旧失败澄清与无关 Agent Memory 不再污染当前演示。历史验收证据未删。服务没有外部部署、没有 GitHub Push、没有修改 main。

## 测试与未解决项

最终全量回归包括 Prompt-Driven 组队、A2A、MCP、Skills、Group 隔离、真实 Docker 跨 Sandbox、文件哈希和路径越权、预算/QA 收尾、Web API 等：**306 通过、1 跳过、0 失败，50.94 秒**。JavaScript 通过 `node --check`，浏览器实际打开了历史新闻 Markdown。离线测试不能替代六题模型内容验收。

原始六题 Workflow 没有 6/6 全部 COMPLETED；历史状态保持原样。最终展示按核心交付重新评估，并对 S1T2 实际修复、独立测试后提供可运行成果。S2T1 的内部事实核查存根及 S3T2 较早版本的资料时效仍在执行详情中呈现为警告。没有用这次代码修改伪称新的六题 HKGAI 完整重跑。现场陌生题仍建议边界明确、可计算复核的短任务。

## 最终成果统一展示与 Word 交付

用户反馈后，结果页六张卡片统一显示 **COMPLETED** 的最终成果评估；历史 Workflow 状态、原任务、Agent/MCP 时间线与原文件在每张卡片的 **Execution & validation** 中继续可见。这里的 6/6 指现有成果和独立修复后的交付评估，不代表六次历史 HKGAI Workflow 均已重新运行成功。当前选择的原始快照为：S1T1 `attempt_11` COMPLETED，S1T2 `attempt_09` PARTIAL，S2T1/S2T2 `attempt_10` PARTIAL，S3T1 `attempt_09` PARTIAL，S3T2 `attempt_08` COMPLETED。

S1T2 真实缺陷是原 `room_usage_summary` 仅从预订记录构造会议室行，零预订房间被遗漏；原生成测试又把纯数组写进预订系统要求的 `{rooms,bookings}` 数据格式。保留原 HKGAI 快照，在 [`demo_results/scenario_1`](../demo_results/scenario_1/) 中从 `attempt_09` 同组 Task 1 的 `booking_system.py` 与 Task 2 的 `dashboard.py` 构建修复版，按会议室目录初始化统计，并用真实数据格式修正测试。当前卡片的 `attempt_11` S1T1 原始代码仍独立保留。预订与统计的原生测试 **21/21 通过**；HTTP 集成另有 **2 个**测试覆盖空闲查询、实际预订、冲突拒绝、取消后恢复空闲、零预订房间及日期范围。浏览器在真实本机服务上依次完成了预订、重复预订被拒、取消、空闲恢复和 Dashboard 指标更新。页面入口为 [Meeting Room Booking System](http://127.0.0.1:8000/midtest/demo/meeting-room) 与同页 [Room Usage Dashboard](http://127.0.0.1:8000/midtest/demo/meeting-room#dashboard)。记录持久化在演示专用 `data/demo_web/meeting_rooms.json`，不写入历史 Group Workspace。

八份面向阅读的核心 Markdown 生成 Word `.docx`，包括两份软件使用指南、两篇新闻／核查文章和四份投资文稿。每份在转换前对原始快照 SHA-256 校验，转换后对 Word SHA-256、结构及正文词项覆盖进行检查，**8/8 的独有正文词项覆盖率为 100%**；八个 HTTP Word 下载端点全部返回 200。页面优先展示 Word 下载，原 Markdown 用于页内预览和历史溯源。代码仍为 Python，可运行成果仍为网页／HTML。转换脚本、逐项 manifest 和 Word 文件在 [`demo_results/word`](../demo_results/word/)；原始验收快照没有修改。

本机 Codex documents 技能要求使用其随附 LibreOffice 渲染器逐页检查 PNG，但当前加载的运行时没有 `soffice.exe`，`render_docx.py` 因此无法出图。Word 文件已通过压缩包、OOXML 读取和全部正文词项检查，**尚未完成逐页视觉版面验收**；此限制不影响原始内容哈希与网页阅读预览。快速定向回归 **66 通过**，最终全量 pytest **311 通过、1 跳过、0 失败，52.73 秒**，另有八份 Word 结构／完整性校验。新 Web 页面和转换没有再次调用付费 HKGAI，也没有进行几十分钟的六题重跑。

本地最终提交号在提交完成后以 `git rev-parse --short HEAD` 记录；现场命令、打开产物和停止见[现场手册](FINAL_DEMO_RUNBOOK.md)。
