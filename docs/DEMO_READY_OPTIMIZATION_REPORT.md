# 演示前轻量化优化报告

日期 2026-11-25（亚洲／上海）。分支 `feature/lightweight-execution`，起点 `fb71a97`，最新代码提交 `b85f2fbf53ea7de21810201c1238123ba07856a7`。本报告单独提交。两轮本地验收目录和历史证据保留原状。

## 日志核查与对应修复

| 真实记录 | 确认的原因 | 本轮处理 |
|---|---|---|
| S1T1，590.9 秒，PARTIAL | QA 审计有 25 次 Workspace 读取但没有独立测试执行。用法、验收报告及独立测试文件缺失 | Planner 给 QA 指定实测目标和负责角色，提示优先执行、按结果定向读取。使用计划文件路径、持久化写入回执以及真实退出码评价交付 |
| S1T2，278.3 秒，FAILED | 实现、QA 和交付整理反复目录探测。上一个工作流的文件没有可供下一个工作流直接引用的清单，嵌套文档保存被旧 Artifact 路径规则拒绝 | 向同组后续任务提供最多 30 个现有路径，保留现有文件。统一组内相对路径、组内宿主路径和 Docker `/workspace/` 表示。已有 Artifact 保存和代码写入支持组内嵌套目录 |
| S2T1／T2，341.1／480.8 秒，均 PARTIAL | 工作者重复读取 Memory，存在引用属于其他节点和分页参数错误。T2 的 CLI 打印了混入旧任务的工具日志，SQLite 本任务记录是 30 次 Memory 回读。写作、研究和审阅责任在同能力 Agent 间偏移 | 使用角色 Prompt 和实际工具作为 Planner 信息。合法的首选负责人优先，能力覆盖仍由代码校验。分页结果保留完整 JSON 和实际续读位置，缓存相同成功或失败调用。保存的近期文件指纹保留在模型上下文 |
| S3T1，组队约 50 秒后 HTTP 422。S3T2 无 Group ID | 模型把研究能力、分析 Profile 和不兼容的工具放在一个角色。原校验仅要求模型重写，合法替代方案没有在程序侧尝试 | 保留角色、数量和老师 Prompt，先尝试覆盖所需能力和工具的已有 Profile。无单一 Profile 时，仅在已有队友合法覆盖的情况下去掉冗余能力及随之而来的不兼容工具。剩余不合法组合仍失败并返回原因 |
| 真实冒烟的独立 QA 两次尝试均未启动 pytest | QA 把 `-v` 拼进 `target`，MCP SDK 吞掉了工具的校验错误细节 | MCP 返回可执行的纠错消息。只清理参数末尾固定的输出显示选项，Docker 自己决定实际 pytest 参数。未真正启动的无效调用保留在审计内，有效测试仍必须执行并通过 |

记录来自 [第一轮本地日志](../artifacts/local_midtest_20261124_222358/) 和 [第二轮本地日志](../artifacts/local_remaining_20261124_230606/)。旧的真实全量耗时参照见 [Mid_Test 性能报告](MIDTEST_THREE_SCENARIOS_PERFORMANCE_REPORT.md)。

## 优化前后的执行路径

- 原流程在组队不匹配时依赖模型重做，任务分配主要以能力交集和名字排序，角色职责和工具集在决策中的区分有限。执行阶段会反复传回完整写入参数、切片后的工具输出和过期引用。最终综合节点也可能启动新的工具循环。
- 本轮沿用 Coordinator、动态创建、A2A、Skills、MCP Registry、并行 DAG、Sandbox、Group Workspace、Memory 和 HITL。组队后先用代码收敛权限组合，现有 Planner 提出职责匹配的负责人并校验覆盖。Agent 按具体路径执行和保存产物。组内综合用一个无工具的总结节点，从已记录的文件和测试证据汇总。已有预算和审批边界继续生效。
- CLI 显示团队、实际授权工具和 Skills、节点和依赖、工具进度与本次产物。工具事件按工作流和角色过滤，重复进度折叠，Agent 日志与 SQLite 审计仍保留。实际退出码为 COMPLETED 0，PARTIAL、FAILED、团队规划失败均非零。可审计的部分产物继续可用。

## 改动文件

路径相对仓库根目录。

| 范围 | 文件 |
|---|---|
| 团队与任务 | `config/capability_catalog.yaml`、`src/agent_ecosystem/orchestration/{team_builder,assignment,group_service,models,planner,service,tool_policy}.py`、`src/agent_ecosystem/coordinator.py` |
| 文件、权限和执行 | `src/agent_ecosystem/{workspace,artifact_mcp_server,sandbox_mcp_server,tool_registry,a2a_server,tool_agent}.py` |
| 工具循环与 CLI | `src/agent_ecosystem/memory/{context,runner,store}.py`、`src/agent_ecosystem/cli.py` |
| 回归 | `tests/{test_artifact_handoff,test_demo_cli,test_lite_execution,test_shared_workspace_docker,test_team_builder}.py` |

## 本地回归与安全控制

- 三个老师团队及一个全新的未知角色团队，**4/4** FakeLLM 规划及真实 Bundle 生成通过。三个老师团队使用老师原始角色材料和历史模型返回的提案作为基础，S3 注入日志里出现的 Profile 冲突。每组一次模型返回即可生成，角色与原始角色正文保留，每个 Agent 获得合法 Skills 与 MCP 白名单。这四项验证不使用真实模型生成新的老师团队。
- 真实 MCP 与 Docker 的 Dev → QA 回归通过，覆盖嵌套文件创建、SHA 校验后的共享读取、独立 Sandbox 执行、回放带 `-v` 的目标及拒绝未知选项。长文回归覆盖 UTF-8 多字节正文、嵌套文档、SHA 校验、分段续读。相同失败参数只执行一次，工具回读游标按实际返回正文推进。CLI 用例验证了退出码与旧任务工具事件隔离。
- Group 隔离、禁止路径越界和符号链接绕过、基于角色的 MCP 授权、Docker 无网络及只读挂载继续有效。合法 Profile 只能使用已定义的工具白名单，既有高风险工具审批仍经原有 HITL。
- 全量 pytest **284 通过，0 失败，0 跳过**，42.64 秒，启用 Node.js 24 和 Docker。严格说，真实冒烟仍有若干合理的源码读取；测试确认了重复请求受阻，未证明复杂未知任务中的所有无效检索都已消失。

## 唯一一次真实 HKGAI 冒烟

未知任务为离线拣货数量汇总。真实 HKGAI 动态创建了 Picklist Builder 和 Acceptance Examiner，角色分别负责实现及独立验收。在约 **10 秒**得到团队方案，约 **12 秒**完成启动，整次 CLI **126.1 秒**，A2A 调用 3 次，节点重试 0 次，人工审批与澄清 0 次。综合节点工具事件为 0。

真实运行状态 **PARTIAL**，CLI 退出码 **1**。两个正式文件已生成且通过交接哈希校验。实现节点的 Docker Python 冒烟成功。QA 读到了实现、写出了独立测试，但两次把 `-v` 拼进路径，测试程序未启动。工作流 ID 为 `wf_8e7dfa78396e4b1d9fba9221b49d4169`，Group 为 `team-f6fcaf97316145c180ee083e537479de`。本轮只使用此一次真实模型流程。

| 真实生成的文件 | 字节 | SHA-256 |
|---|---:|---|
| `picklist/summary.py` | 3066 | `7bf0e5b3b0c6586b99ce9d8dda1ae453d0e2ccda5d9dbef7b956e9c85b52cd73` |
| `tests/test_picklist.py` | 5412 | `ab7797fbb75eaad9d3f9442833bd3db6354f909e501d183ec9910286774edec8` |

修复后，使用同一 QA 身份、其原始 Sandbox ID、审计里原样的 `/workspace/tests/test_picklist.py -v` 和同一对未改动的文件，经真实 MCP 重新执行 Docker，得到 **15 passed in 0.04s、退出码 0**。这一步没有使用 LLM，历史真实工作流仍为 PARTIAL。**修复后新的真实模型端到端运行标记为 NOT VERIFIED**。CLI 日志与回放结果保存在 WSL 的 `/tmp/mas-demo-hkgai.aUIz82/`，生成文件与 Agent 日志保存在仓库 `mcp_workspace/sandboxes/team-f6fcaf97316145c180ee083e537479de/`。

## 现场启动和执行

从 PowerShell 进入 WSL。

~~~powershell
wsl.exe -d Ubuntu --cd /home/alan/projects/multi-agent-system
~~~

在 WSL 中确认镜像和启动真实模式。默认端口为 8000。如果端口仍被上一轮服务占用，确认它属于本项目且无正在执行的任务后，再使用本项目的 `bash scripts/demo_stop.sh` 清理并启动。

~~~bash
git status -sb
docker image inspect agent-sandbox-py:3.12-v1 --format '{{.Id}}'
bash scripts/demo_start.sh --real
curl -fsS http://127.0.0.1:8000/health
~~~

将老师现场给出的角色说明与任务分别保存为 UTF-8 文件，运行下面的命令。需要审阅团队时省略 `--yes`。任务 2 可以按上一单打印的 Group ID 复用原有目录。

~~~bash
.venv/bin/python -m agent_ecosystem.cli demo \
  --team-file /tmp/demo-team.md --task-file /tmp/demo-task.md --yes

group_id='team-替换为上一单的实际完整ID'
.venv/bin/python -m agent_ecosystem.cli demo \
  --group "$group_id" --task-file /tmp/demo-next-task.md
~~~

终端给出实际组目录和本次验证过的产物路径。需要定位 PARTIAL 或 FAILED 时，使用终端给出的工作流 ID 和 Group 日志查看缺口。

## 剩余风险

- HKGAI 网关、额度和外部 MCP 数据源会影响现场响应。本次约两分钟的数据只代表该短任务。中等任务的 5–10 分钟目标和修复后的完整六任务结果均未验证。
- 复杂任务的角色匹配仍取决于角色描述及模型提出的分工。工具权限无合法组合时会明确失败。仅消费上游研究证据的审阅角色不承担再次检索。
- 现场建议把明确的长文、代码和测试要求写入任务，综合节点只整合现有可验证信息。缺文件或缺实际测试时将明确标为 PARTIAL 或 FAILED。

本轮只做本地代码和测试，没有部署替换默认 Coordinator。没有推送 GitHub、修改 `main`、重跑六个 Mid_Test 任务或修改老师 ZIP。
