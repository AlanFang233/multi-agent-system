# Mid_Test 真实验收报告

日期 2026-11-25（亚洲／上海）。分支 `feature/lightweight-execution`。以下结果区分真实 Workflow 状态和独立验收结论，测试过程中生成的材料未人工补写。

## 原始材料与执行

原始 `/mnt/c/Users/18449/Downloads/Mid_Test.zip` 的 SHA-256 为 `e104fedbb6db46399936c69251ca2843dfa1e5845441f0a17af6e1af88cf25f2`。真实执行器从原 ZIP 提取角色 Markdown 和 Task 的 text 块，启动单独的 HKGAI Coordinator 和 SQLite，保留阶段状态、日志、权限审批、Agent 原始工具返回、文件 SHA-256 及每个任务新增或修改的文件。每个成功启动的 Scenario 是新四角色 Group，其 Task 2 复用本 Scenario 的 Group 和 Workspace。测试组之间串行。原有 8000 端口服务、历史结果、老师 ZIP 保留。

旧脚本依靠 CLI 文本和正则提取 Group、状态，无实际产物快照或单任务时限。新执行器使用已有 API 读取权威状态，并保留完整现场证据。它不会批准操作或回答澄清。超时或长时间无人回应时保留原始状态和原因。

## 已证实的根因与修复

| 实际根因 | 修复 |
|---|---|
| 只配置 Artifact 工具的 Group 没有代码文件系统配置。Runner 错用该配置根来决定是否记录写入，旧 S3T1 有 17 次成功 Artifact 保存而没有当前任务文件回执，S2 和 S3T2 同样受影响 | 使用 Group 自己的 Workspace 和真实工具回执获取路径、文件大小和 SHA-256。收尾补读同工作流任务审计，以保留传输错误前已写出的成果。没有合法写入证据的历史文件仍不能满足本任务交付 |
| S2T2 将正确的 15 位 SHA-256 前缀当作完整哈希比较。另有 Agent 把 Artifact 名误当作 Workspace 相对路径 | 同一个真实哈希的受限长度前缀可读，每页仍校验磁盘并返回完整哈希。Artifact 名称仅在原路径不存在时解析至组内 artifacts 目录。存在真实换版或损坏时拒绝读取旧版本 |
| 文件生产主要靠自然语言催促。多轮只读、重复确认及工具预算耗尽时没有成稿。部分计划要求没有写权限的 Agent 负责写入 | Planner 按有权限的角色安排一次写入所有权，区分最终交付和中间证据。Worker 显示未落盘目标及近期错误，按固定轮次切换到授权写工具，持久化前绑定计划中的具体路径，拦截明显占位、未完成提示或无法解析的 Python。文档成果写入后保留有限完善机会，必要测试仍要求真实执行 |
| 新真实 S1/S2 在组队时返回 422。一组模型提议 Profile 外可选工具，另一组为 Skill 加入注释字段 | 对已知可选工具按选定 Profile 收敛，Skill 提案只接受现有指令字段。未知工具、非法角色组或无合法 Profile 仍拒绝。正式 Provision 使用同一白名单再次验证 |
| 新 S3T1 已写出全部文件，但综合响应为空，导致状态 PARTIAL | 无正文时最多追加一次 45 秒以内的无工具总结请求。仍没有判定则列出已核验文件并保留 PARTIAL。正常综合不增加调用 |
| 新 S3T2 的研究和风险节点完成写入后反复回读或修订，撞到预算上限。新 S1T1 的 QA 真正跑完 pytest 后也持续调用 | 写作和研究节点完成承诺文件后只保留有界完善轮次。只有明确计划的全部 pytest 文件真实通过、需要写入的文件齐备时，QA 才进入简短总结。预算告警和验证缺口仍写入最终证据 |
| S3T1 的正式 Fund Manager 节点嵌套派发风控及营销，额外执行了 20 次 SDK 请求与 34 次工具。第一个风控稿长 7,534 字节，正式节点执行时又将路径覆盖成 1 字符探针及 80 字节延迟保存说明 | 已编排节点仅执行自己的 DAG 任务。Coordinator 仍通过 A2A 派发各节点，独立 Agent 的直接 A2A 委托保留。计划内 Markdown 拦截现场复现的空壳和覆盖方式，使用真实 Artifact MCP 测试确认实稿保持原样。 |

保留现有轻量 DAG、MCP、Group 隔离、Docker 限制、HITL、调用上限、取消及重试边界。没有专门针对 Scenario 生成答案或替换 Agent 的产物。
现有预算配置继续使用快速 Research 8 轮、深度研究 12 轮、实现 16 轮、QA 和文档 14 轮。快速 Research 无延长，其余仅在已有真实进展时获一次有界延长，总上限 20 轮。程序新增的收尾策略既不延长这些额度，也不把有错或有缺口的执行写成 COMPLETED。

## 代码范围

- Team Builder、Planner、数据模型和工作流收尾。 `src/agent_ecosystem/orchestration/{team_builder,planner,models,service}.py`
- Worker 的执行节奏、工具元数据和文件追踪。 `src/agent_ecosystem/{a2a_server,tool_agent,artifact_mcp_server}.py`、`src/agent_ecosystem/memory/runner.py`
- 真实验收运行器与回归。 `scripts/final_real_acceptance.py`、`tests/{test_artifact_handoff,test_team_builder,test_agent_delegation_tool_loop}.py`


## 全量回归与首批六任务真实结果

本地全量 pytest **291 通过，0 失败，0 跳过**，42 秒量级，包含真实 MCP 和 Docker、只配置 Artifact server、短哈希和新旧版本、S2/S3 草稿填充、A2A、权限及 CLI。最新补充的占位识别通过 Artifact 定向回归。最终代码版本另行记录全量结果。

首批组队的 S1、S2 分别因软件 Lead 的可选工具和新闻组 Skill 元字段返回 422。保留这两次响应后，仅在 attempt_02 重试 S1、S2。S3 先在 attempt_01 完成两个真实 Workflow。以下表格覆盖原始六任务各自的首次真实执行。模型请求是任务规划请求加 Worker 在发起 SDK 请求前记录的次数，SDK 内部 HTTP 重试和组队请求另计。工具事件包含成功与失败，重复拦截另列。

| 原始任务 | 证据 | Workflow | 墙钟秒 | 模型请求 | 工具事件／错误 | 重复拦截／预算用尽 | 独立验收 |
|---|---|---|---:|---:|---:|---:|---|
| S1T1 | [attempt_02](../artifacts/final_real_acceptance/attempt_02/scenario_1/task1/) | PARTIAL | 269.53 | 40 | 40／0 | 0／1 | 预订流程通过。QA 实测 16 项通过，工作流保留其预算告警 |
| S1T2 | [attempt_02](../artifacts/final_real_acceptance/attempt_02/scenario_1/task2/) | PARTIAL | 197.04 | 33 | 36／2 | 1／1 | FAILED。没有实际 Dashboard |
| S2T1 | [attempt_02](../artifacts/final_real_acceptance/attempt_02/scenario_2/task1/) | PARTIAL | 478.90 | 53 | 81／5 | 0／1 | PARTIAL。报道核心有官方支持，未齐独立多渠道稿和核查交接 |
| S2T2 | [attempt_02](../artifacts/final_real_acceptance/attempt_02/scenario_2/task2/) | PARTIAL | 269.50 | 35 | 52／5 | 2／0 | PARTIAL。文章生成并抽验来源，Fact-Checker 文件仅为占位 |
| S3T1 | [attempt_01](../artifacts/final_real_acceptance/attempt_01/scenario_3/task1/) | PARTIAL | 380.17 | 33 | 54／0 | 0／0 | PARTIAL。总额与权重通过，费用文字冲突，综合无正文 |
| S3T2 | [attempt_01](../artifacts/final_real_acceptance/attempt_01/scenario_3/task2/) | PARTIAL | 432.73 | 51 | 71／3 | 0／2 | 10 页离线 Chromium 实测翻页通过，研究完整性仍有缺口 |

首批六任务墙钟合计 **2,027.87 秒（33 分 48 秒）**，旧日志六任务为 **2,940.20 秒（49 分 00 秒）**。组队与独立验收不计入这两组数。S1T1 与 S1T2 反而耗时更高，不能把合计耗时下降归因于所有阶段都已改善。

### 首批实际产物

| 任务 | 由 Agent 写入的主要文件 |
|---|---|
| S1T1 | `booking_system/booking_system.py`、`booking_system/test_booking_system.py`、`artifacts/usage_guide.md` |
| S1T2 | `artifacts/evidence/dashboard_verification.md` 记录阻塞，`booking_system/test_dashboard_verification.py` 保存。无 Dashboard |
| S2T1 | `artifacts/hkust_ai_channel_versions.md` 实为报道正文。`artifacts/hkust_ai_report.md` 仅占位 |
| S2T2 | `artifacts/ai_detector_factcheck_article.md`。独立核查文件 `artifacts/detector_claim_check.md` 仅占位 |
| S3T1 | `artifacts/{portfolio_proposal,risk_assessment,client_introduction,research_brief}.md` |
| S3T2 | `artifacts/semiconductor_outlook_slides.html`，以及研究、风险和投资影响文稿 |

上述路径均相对于对应任务证据目录的 `workspace/`。源文档、单任务文件清单、哈希、独立核验和原始执行状态分别保存在表中链接下。

`87de229` 阶段的定向复现覆盖首次产物恰好在临界轮次写入、合法内容遭存根覆盖、正式 DAG 节点重复委托。该阶段记录为 293 通过，43.04 秒。最终版本全量回归为 **292 通过、1 跳过、0 失败，50.81 秒**，日志见 [pytest_latest.log](../artifacts/final_real_acceptance/pytest_latest.log)。唯一跳过项是 `tests/test_team_builder.py:242` 的嵌入式 JavaScript 检查：当前 WSL 环境没有 Node.js。另以 `pytest -q -rs` 复核，292 通过、1 跳过、0 失败，46.96 秒。

## S3 定向真实复测

[attempt_03](../artifacts/final_real_acceptance/attempt_03/) 从新的四角色 Group 开始，四个角色对应原始 Fund Manager、Research Analyst、Risk Manager 和 Marketing Manager（动态 ID 为 fund-manager、research、risk、marketing），组队 56.4 秒。用当前 Workflow 的任务和节点 ID 可在 Agent SQLite 查询工具调用和返回。首份核心产物时间按合法写入事件至 Workflow 创建的耗时计算；S3T1 表中采用投资方案首稿，研究简报在 116.82 秒已先落盘。模型请求包括规划和 Worker SDK 调用，不含客户端内部 HTTP 重试，组队调用另计。

| 任务 | 状态 | 墙钟秒 | 模型请求 | 工具事件／错误 | 重复拦截／预算耗尽 | 首份核心实稿秒 | 实际交付与独立检查 |
|---|---|---:|---:|---:|---:|---:|---|
| S3T1 | PARTIAL | 597.31 | 69（含 20 次嵌套） | 109／4（含 34 次嵌套） | 2／2 | 197.82 | `artifacts/investment_proposal.md`、`artifacts/us_equity_research_brief.md`、`artifacts/client_introduction.md` 为实稿。正式节点最后留下的 `artifacts/risk_assessment.md` 是存根。100%／HKD 1,000,000／USD 127,520 复算一致。费率表 0.09% 和复算 0.048% 冲突。真实 Synthesis 有正文并标出风险缺口。[独立验收](../artifacts/final_real_acceptance/attempt_03/scenario_3/task1/independent.md) |
| S3T2 | PARTIAL | 456.68 | 50 | 64／3 | 1／1 | 364.48 | `artifacts/semiconductor_outlook_2026_slides.html` 15 页，离线 Chromium 逐页验证通过。三份引用文稿实际在盘。独立抽核 TSMC 指标有官方数据支持，行业规模主预测遗漏 WSTS 之后的大幅更新。HTML 节点仍触及预算。[独立验收](../artifacts/final_real_acceptance/attempt_03/scenario_3/task2/independent.md) |

S3T1 的专项修复在该场景真实复测后完成，因此此轮未对 S3 再消耗一次完整真实额度。最终实现的回归和其后的 S1、S2 真实复测均保留在报告。

## S1、S2 定向真实复测

[attempt_04](../artifacts/final_real_acceptance/attempt_04/) 以 `87de229` 串行运行 S1、S2，各使用独立的四 Agent Group。S1 组队 57.2 秒，S2 组队 82.4 秒。Task 1 和 Task 2 在同组延续，证据快照仅纳入当前任务新增或修改的文件。

| 任务 | 状态 | 墙钟秒 | 模型请求 | 工具事件／错误 | 重复拦截／预算耗尽／无进展 | 首份核心实稿秒 | 实际交付与独立检查 |
|---|---|---:|---:|---:|---:|---:|---|
| S1T1 | PARTIAL | 394.08 | 44 | 45／5 | 0／1／0 | 142.19 | `booking_system.py`、`tests/test_booking_system.py` 和 Dev 交接稿。独立 Docker 验证主要预订行为通过。Agent QA 实际执行失败，原样独立重跑 12 通过、1 失败，断言把刚预订的时段视为空闲。指南和 QA 报告仅存根。[独立验收](../artifacts/final_real_acceptance/attempt_04/scenario_1/task1/independent.md) |
| S1T2 | PARTIAL | 301.55 | 38 | 41／8 | 0／1／1 | 86.08 | `booking_dashboard.py`、`tests/test_dashboard.py` 与 Dev 交接稿。Agent QA 在独立 Sandbox 跑了 13 项通过，其入口运行退出 2。独立 Docker 和离线 Chromium 证明同组预订数据能正确渲染、统计和切换日期。完全未使用的配置房间被隐藏，QA 报告也缺失。[独立验收](../artifacts/final_real_acceptance/attempt_04/scenario_1/task2/independent.md) |
| S2T1 | PARTIAL | 343.94 | 44 | 58／9 | 2／1／0 | 305.06 | `artifacts/ai_hkust_report.md` 为 9,405 字节网页报道和社交短稿，另有选题、研究实稿。HKUST 的日期、六学分、适用入学年、课程级 AI 规则均由官方原件核对，事实核查笔记仅 23 字节占位。记者未获得学生独立访谈。[独立验收](../artifacts/final_real_acceptance/attempt_04/scenario_2/task1/independent.md) |
| S2T2 | PARTIAL | 297.59 | 34 | 47／5 | 0／1／0 | 251.08（仅占位） | `artifacts/ai_detector_factcheck_article.md` 为 227 字节存根，核查 brief 为 170 字节存根。研究简报有 9,981 字节，但缺少核心文章。独立结论为 FAILED 核心交付。[独立验收](../artifacts/final_real_acceptance/attempt_04/scenario_2/task2/independent.md) |

S1 早先 Dashboard 核心代码缺失的问题在复测中未再出现。S2T1 报道、渠道短稿及研究简报实际存在。S2T2 在约定的一次定向复测后仍缺核心文章，进一步扩充了计划内 Markdown 的占位内容拦截，并通过真实 Artifact MCP 的定向回归。这项补充在 S2T2 真实复测之后，没有新的老师场景付费复测验证它。未再消耗 Scenario 真正 API 复测次数。Task 1 的 Dev 与 QA 实际分别使用 `6067c9a8680d40eb8188e7b1c3e347c6` 和 `b1986170b5ec42a9bca6be6f63ca8d2a` 的 Sandbox。Task 2 的 QA 以 `79b49bf4c4354cd995cc7e21a3904f83` 运行 `/workspace/tests/test_dashboard.py`。独立测试与 Agent 各自记录，原始工作流始终保留 PARTIAL。

## 耗时与剩余风险

六题第一次真实工作流合计 2,027.87 秒（33 分 48 秒），旧失败现场为 2,940.20 秒（49 分 00 秒），合计缩短约 31.0%。这是不同运行条件下的墙钟对照，不能证明每个任务都变快。S1T1、S1T2 实际增加耗时，且 6 题首次验收均为 PARTIAL。定向复测的四题另用 1,337.16 秒（22 分 17 秒），S3 两题另用 1,053.99 秒（17 分 34 秒）。建组、独立核验和实际 API 通道内部重试不计入上述工作流时间。首次模型请求合计 245 次、工具事件 334 次。S3 复测的嵌套 A2A 另增 20 次请求及 34 次工具，后续已从正式 DAG 节点移除。

目前最影响现场成功率的是模型仍会在计划交付路径写空壳、Fact-Checker 及 QA 读写效率较低、个别节点碰到有界预算上限。工具回执只能证明合法写盘及哈希，不能单凭字节校验认定内容充分。交付物检查维持 PARTIAL，独立核验具体见各题证据。真实测试没有获得全部六题 COMPLETED，因此不得将这轮视为完整通过老师验收。

## 新任务现场能力抽验

[unknown_task](../artifacts/final_real_acceptance/unknown_task/) 使用原始三场景以外的大学图书馆服务计数题，真实 HKGAI 动态建立 Operations Analyst 和 Quality Reviewer 两个 Agent，组队 16.97 秒。Coordinator 生成写作、独立复核、综合三个节点，Group 产物 `artifacts/library-ops-brief.md` 1,246 字节，任务墙钟 42.28 秒，Workflow **COMPLETED**。工作流发起 9 次模型请求（含一次规划）和 13 次工具事件，无错误、预算耗尽或重试。独立复算 17+9+4+10=40，四项比例合计 100%，最高为 Circulation。Reviewer 的三次 calculator:add 与一次完整 Artifact 读取都可在任务 SQLite 核查。正式交付检查中的 verification 数组为空，因为此任务没有 Sandbox 执行，独立计算和文件审阅的真实工具事件已在 [独立验收](../artifacts/final_real_acceptance/unknown_task/task/independent.md) 记录。

## 现场演示入口

PowerShell 执行下列命令进入 WSL 项目，确认 Coordinator 为当前项目的真实 HKGAI 进程且 Docker Sandbox 基础镜像可用。启动脚本发现 8000 已被占用会退出。若需换版本，先用 `ss -ltnp 'sport = :8000'` 核对监听 PID 和进程工作目录，只停止确认属于本项目且空闲的旧 Coordinator。

```powershell
wsl.exe -d Ubuntu --cd /home/alan/projects/multi-agent-system
```

在 WSL 项目中：

```bash
docker image inspect agent-sandbox-py:3.12-v1 --format '{{.Id}}'
bash scripts/demo_start.sh --real
```

在另一 WSL 终端运行。老师现场给出任务后，将角色提示词和任务正文保存为输入文件，再用 CLI 显示动态组队、DAG、工具执行和最终状态。

```bash
.venv/bin/python -m agent_ecosystem.cli demo --team-file /tmp/demo-team.md --task-file /tmp/demo-task.md --yes
# 同场续题时使用 CLI 输出的真实 Group ID。
.venv/bin/python -m agent_ecosystem.cli demo --group "$group_id" --task-file /tmp/demo-followup.md
```

`--yes` 仅确认建组。高风险审批和需要本人决定的澄清按 CLI 提示处理。保存最终状态及实际交付文件路径。正式原题复现使用新的输出目录，并由隔离端口 18000 运行：

```bash
.venv/bin/python scripts/final_real_acceptance.py --zip /mnt/c/Users/18449/Downloads/Mid_Test.zip --out artifacts/final_real_acceptance/reproduction
```

## 提交与验证边界

最终代码修复提交 `9263982`（报告入库前 HEAD）。本报告所在最新提交请在该分支运行 `git rev-parse --short HEAD` 查询。测试使用本地真实 MCP、Docker 和 FakeLLM 回归，另有上文列出的真实 HKGAI 运行。没有部署到外部环境，也没有 Push 或修改 main。最后一次占位内容拦截于 S2T2 真题复测之后提交，仅由定向及全量回归验证；本轮按约定停止老师原题再次付费复测。

## 最后一轮定向修复与真实结果（2026-11-25）

本节是前文历史结果之后的增量记录，不覆盖旧证据。所有尝试使用新 Group；同场 Task 2 继承本次 Task 1 的 Group 和 Workspace。未人工补写 Agent 交付物。每题有单次 540 秒上限，S1 因现场复现新缺陷追加一次有界重试。完整六题未重跑，因为最新 S1T1、S1T2、S2T1、S3T1 仍为 PARTIAL。

### 代码修复

1. `artifact_mcp_server.py` 更新已有 Artifact 前，核对 manifest 与实际旧文件 SHA-256；当完整 Markdown/HTML 被明显的短占位稿替换时拒绝写入，保留原文件和版本。真实 S3T1 新风险报告为 14,562 字节，未发生短稿覆盖。
2. `memory/runner.py` 将 pytest 的非零退出码记为“已执行且失败”的验证证据，允许 QA 在写完必需文件后及时总结真实失败。进度上下文显示已有测试结果，提醒未修改代码或测试前不要重跑。失败不会被记作通过。
3. 新 S1T2 发现 QA 写入 `placeholder-to-be-replaced` 和仅 `import pytest` 的测试桩。计划内写入及 Workflow 中 `test_*.py` 现在要求有效 Python 且至少一个真实测试定义、测试类或断言。后一条在 S1 最后一次真实复测后加入，已通过确定性和全量回归，但尚无新一次付费 S1 验证。

涉及 `src/agent_ecosystem/artifact_mcp_server.py`、`src/agent_ecosystem/memory/runner.py`、`tests/test_artifact_handoff.py`。定向回归 **71 通过**，最终全量 pytest **295 通过、1 跳过、0 失败，50.25 秒**。唯一跳过仍为缺 Node.js 的嵌入式 JavaScript 检查。Prompt-Driven、A2A、MCP、Skills、安全权限及预算测试包含在全量回归内。没有提高预算上限或改造 DAG。

### 六题最新真实 Workflow 与交付物

模型请求计数包含规划；工具事件包含成功与失败。详情和当前 Workflow 的合法写入哈希见各目录的 `results.json`、`metrics.json`、`integrity_checks.json` 与原始 SQLite。表中状态是程序真实状态，非综合文本自称状态。

| 任务／本轮尝试 | 状态 | 秒 | 模型请求／工具事件／错误 | 预算用尽 | 核心文件和内容检查 |
|---|---|---:|---:|---:|---|
| [S1T1 attempt_07](../artifacts/final_real_acceptance/attempt_07/scenario_1/task1/) | PARTIAL | 281.54 | 38／35／3 | 1 | `booking_system/meeting_room_booking.py` 20,656 B、`README.md` 5,497 B，均为实稿；QA 报告缺失，验证节点未完整收尾。先前 [attempt_06](../artifacts/final_real_acceptance/attempt_06/scenario_1/task1/) 的独立 Sandbox pytest 为 **21 通过**，但实现节点预算用尽，Workflow 仍为 PARTIAL。 |
| [S1T2 attempt_07](../artifacts/final_real_acceptance/attempt_07/scenario_1/task2/) | PARTIAL | 201.05 | 40／44／6 | 2 | `booking_system/room_dashboard.py` 27,979 B；`test_room_dashboard.py` 仅 14 B、只有 `import pytest`，QA 未运行测试。原样保留此失败；最后的测试桩拦截只经离线验证。 |
| [S2T1 attempt_05](../artifacts/final_real_acceptance/attempt_05/scenario_2/task1/) | PARTIAL | 169.00 | 24／35／7 | 0 | `artifacts/ai_hkust_report.md` 9,524 B、研究简报 5,803 B；计划中的事实核查笔记缺失，第二独立具名信源未确认。 |
| [S2T2 attempt_05](../artifacts/final_real_acceptance/attempt_05/scenario_2/task2/) | **COMPLETED** | 172.92 | 32／44／4 | 0 | `artifacts/ai_detector_article.md` 9,402 B、核查稿 5,670 B、证据稿 6,632 B，三份均为可读实稿。文章采用核查稿对 14 个工具准确率、非英语母语者误判和厂商条件性费率的限定；部分 2023 年研究不能直接推广到当前所有工具，文中已说明。未由 Codex 代写。 |
| [S3T1 attempt_08](../artifacts/final_real_acceptance/attempt_08/scenario_3/task1/) | PARTIAL | 293.69 | 30／41／3 | 0 | 提案 19,659 B、风险报告 14,562 B、客户引言 11,593 B、研究 10,570 B。独立复算权重 80+10+10=100%、金额 800,000+100,000+100,000=1,000,000 HKD；美元分项因逐项舍入与总数差 1 美元。实时估值和若干费率、税务依据仍未验证，程序维持 PARTIAL。 |
| [S3T2 attempt_08](../artifacts/final_real_acceptance/attempt_08/scenario_3/task2/) | **COMPLETED** | 368.15 | 43／79／9 | 0 | `artifacts/semiconductor_outlook_slides.html` 37,468 B、14 页；研究和风险稿均在盘。HTML 含前后页按钮及键盘切换代码。当前 WSL 缺 `libnspr4.so`，本次 Chromium 启动失败，故**未声称本次浏览器实测通过**。上轮不同版本的 15 页 HTML 曾离线浏览器逐页通过。 |

最新六题是 **2 COMPLETED、4 PARTIAL、0 FAILED**；各取上述最新尝试的 Workflow 墙钟合计 **1,486.35 秒（24 分 46 秒）**，并非一次完整六题连续运行，建组和独立核验未计入。S1 仍有预算耗尽及 QA 无效阅读循环；S2T2 和 S3 本轮无预算耗尽。不存在凭占位内容宣称通过的任务：S1T2 的 14 B 测试桩明确导致 PARTIAL。S3T1 的研究、风险和提案已有完整实稿，但输入证据缺口仍需补齐。

对 S3T2 的独立来源抽核发现另一项内容限制：幻灯片沿用 WSTS 春季预测的 2026 年约 1.51 万亿美元、2027 年约 1.9 万亿美元；[WSTS 较新的 Q2 实际值更新](https://www.wsts.org/76/Global-Semiconductor-Market-records-exceptional-growth-in-Q2-2026)给出基于 Q2 实际值的计算约 1.655 万亿和 2.1 万亿美元，并说明这不是重新建模的正式新预测。两组数字应标为不同时间点和口径，不能把旧春季预测当作最新市场测算。因此 S3T2 虽为 Workflow COMPLETED，独立内容验收仍有待修订项。NVIDIA 115.8B／数据中心 107.6B 可由[公司原始财报](https://investor.nvidia.com/news/press-release-details/2026/NVIDIA-Announces-Financial-Results-for-Third-Quarter-Fiscal-2027/)核对。

### 演示准备和边界

当前隔离真实服务的 `/dashboard` 返回 HTTP 200，页面入口、启动、Group 续题、查看 Workspace 和停止方法见 [现场手册](FINAL_DEMO_RUNBOOK.md)。上轮不在老师题库中的图书馆新任务确由真实 HKGAI 动态建成两 Agent 并以 COMPLETED 结束；本轮全量回归覆盖动态组队，但**未再付费运行第二个未知任务**。推荐现场先展示边界清楚、输入完整、可计算复核的短任务，并将已验收的未知任务作为备用案例。未部署外部环境，未 Push，未修改 main。最新本地提交请在本分支运行 `git rev-parse --short HEAD` 核对。

## Web Demo 交付与后续真实复测（2026-11-25）

网页指南 Workflow `wf_97422918db644b88b14ec36a08088d9d` 的 FAILED 为交付路径误判：Writer／Researcher 实际在 Group Workspace 的 `artifacts/` 下写入 6,543 B／10,873 B，并有 MCP 哈希回执；Planner 却声明裸文件名，终验未识别。路径规范修复后，同组真实续题 `wf_12f88ab31ef84274bea3971b26e2cc8d` 经 Writer 修订、Reviewer 全文读取并 **COMPLETED**。旧 DAG 递归 UI 重复画多父依赖的同一 Synthesis 节点；新 Web 用真实节点 ID 扁平呈现，并提供文件哈希校验后的阅读入口。完整根因、代码范围、备份与 Web 证据见[最终 Web Demo 报告](AGENTFORGE_FINAL_DEMO_REPORT.md)。

原 ZIP 的新组全六题 [`attempt_09`](../artifacts/final_real_acceptance/attempt_09/) 状态仍为 **6 PARTIAL**（496.74、439.40、281.66、277.44、470.72、438.34 秒）。S1T1 有三个主要文件，独立 Docker pytest 11 通过，但实现节点预算耗尽；S1T2 有 Dashboard 实稿但 QA 未完整执行，且零预订会议室仍缺；S2T1 的事实核查仅 593 B 占位；S2T2 的文章 10,781 B 和证据文件在盘，旧综合清单漏列本次文件；S3T1 四份实稿在盘，旧综合同样误报缺失；S3T2 HTML 在盘，但 HTML 节点预算耗尽且本轮未浏览器逐页检查。详细数值与实际缺口见最终报告，不能把文件存在当作六题通过。

修正综合清单后再次用全新 Group 定向运行 Scenario 2：[`attempt_10`](../artifacts/final_real_acceptance/attempt_10/) 的 S2T1 **PARTIAL／319.75 秒**，核查文件只剩 7 B `initial`；S2T2 **PARTIAL／158.90 秒**，最终文章 13,736 B 实写并哈希校验，但核查中间稿缺失、Verifier 无进展。现在程序准确报告真正缺口。极短计划交付拦截已加入后续代码并离线回归，未将本轮旧进程追溯记为修复通过。另有 Scenario 1 定向复测结果在最终报告记录。

## 最终可用成果评估（2026-11-25）

这是对保留快照加独立修复结果的**新评估**，不改写表中任何历史 Workflow 状态，也不声称重新完成六次 HKGAI 运行。S1T1 的 `attempt_11` 为真实 HKGAI **COMPLETED／239.41 秒**，独立 Sandbox 12/12 测试通过。S1T2 历史 `attempt_09` 仍为 PARTIAL，但零预订房间和错误测试数据格式已在独立源码版本修复，21 个原生测试及两个 HTTP 集成测试通过；浏览器实测预订、冲突拒绝、取消和 Dashboard 指标联动。S2T1/S2T2、S3T1 的核心文章和报告实际存在，按核心交付规则为完成并附内部证据警告；S3T2 采用较早且真实 COMPLETED 的 `attempt_08` HTML 幻灯片。六张 Web 主卡片均为 **COMPLETED 的最终成果展示**，原状态在展开详情中可核对。

| 任务 | 原始 Workflow | 最终展示入口 |
|---|---|---|
| S1T1 | COMPLETED，attempt_11 | [可操作的会议预订网页](http://127.0.0.1:8000/midtest/demo/meeting-room)、代码与 Word 使用说明 |
| S1T2 | PARTIAL，attempt_09 | [已修复的日期统计 Dashboard](http://127.0.0.1:8000/midtest/demo/meeting-room#dashboard)、Python 源码与 Word 指南 |
| S2T1 | PARTIAL，attempt_10 | Word 新闻稿与页内文章预览；内部核查存根仍列为警告 |
| S2T2 | PARTIAL，attempt_10 | Word 事实核查文章与页内预览；内部核查交接缺失仍列为警告 |
| S3T1 | PARTIAL，attempt_09 | 四份 Word 投资文稿与页内预览；估值和税费的未核实项继续提示 |
| S3T2 | COMPLETED，attempt_08 | [可打开的 HTML 幻灯片](http://127.0.0.1:8000/midtest/results/3-2/files/artifacts/semiconductor_outlook_slides.html) |

结果页修复了历史文件链接的直接根因：原 API 读可变的实时 Group Workspace，Task 2 和后续运行会改变其中的文件，导致 SHA-256 不匹配。现在每个入口从相应不可变任务快照读取并再次校验路径和哈希。当前六题的 13 个核心历史文件链接全部返回 200 且哈希正确，八份 Word 端点也全部返回 200。Word 转换保持原文内容，8/8 结构与词项完整性检查通过；随附 LibreOffice 在本机缺失，尚未逐页做视觉版面验收。此次没有再运行完整六题付费验收。详见 [`AGENTFORGE_FINAL_DEMO_REPORT.md`](AGENTFORGE_FINAL_DEMO_REPORT.md) 与[现场手册](FINAL_DEMO_RUNBOOK.md)。

真实网页陌生题组队与同组续题分别为 **COMPLETED／57 秒**和 **COMPLETED／60.55 秒**，两名动态 Agent 实际使用计算器和 Artifact MCP，结果文件在浏览器可读。新演示 DB 只保留这些当前成功任务及指南续题；三场景六题以原始状态的快照卡片展示。旧失败流程、澄清、Agent Memory 在备份后移出默认展示，历史证据仍在本地。最终全量 pytest 与最新提交见最终 Web Demo 报告。
