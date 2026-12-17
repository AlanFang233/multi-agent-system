# 轻量多 Agent 系统最终修复报告

日期 2026-11-24。分支 **feature/lightweight-execution**，起点 `1b2d7ba`，最新修复代码提交 `ab8d437247ade37fa848b4f96b60852069b80e2e`。本报告单独提交。接手时已有的跟踪文件差异和未跟踪文件在修改前分别备份。原始 ZIP 和仓库内历史验收证据保留。

## 原始要求与根因

直接读取了 `C:\Users\18449\Downloads\Mid_Test.zip` 中 Scenario 1 的 `01_role_initialization.md` 和 `02_task_1.md`。ZIP 的 SHA-256 为 `e104fedbb6db46399936c69251ca2843dfa1e5845441f0a17af6e1af88cf25f2`，与[上一轮真实验收报告](MIDTEST_THREE_SCENARIOS_PERFORMANCE_REPORT.md)一致。Task 1 要求演示可用的预订系统并说明用法，发布角色负责提供可运行软件和发布说明。老师材料没有要求文件必须命名为 `USAGE.md`。上一轮计划选择了用法指南作为交付物，该节点耗尽预算时指南未落盘。

| 实际问题 | 根因 | 修复 |
|---|---|---|
| S1T2 的 QA 找不到 Dev 的 Dashboard 代码 | 宿主文件虽然在同一 Group Workspace 下，Docker 容器只挂载自己的 Sandbox 目录，运行工具也只接收该目录下的目标 | 每个容器仍有独立的 `/work`，并额外挂载其所属 Group 的 `/workspace`，两处均只读。QA 可以把同组代码或测试的 `/workspace/<相对路径>` 直接交给 Docker 工具 |
| 节点提前收尾或永久缺件 | 较高复杂度与简单检索共用 12 轮上限。Agent 结尾的摘要与正常完成共用返回路径，调度层缺少终止原因 | 按类型分配轮数，有进展才允许一次追加，恢复时累计已使用轮数。调度层消费预算、无进展和截断证据，可让下游继续利用已落盘的成果 |
| S3T1 长文尾部在交接中丢失 | A2A 下游 prompt 只接收上游结果的前 4,000 字符，该摘要承担了原文交接。接手时的 ZCode 分段读取还会在字节边界解码 UTF-8 并替换破损字符 | 将已写入的文件相对路径、字节数、SHA-256 和完整性状态交给依赖节点。支持按字节续读，分段停在 UTF-8 字符边界。摘要中标明摘录，并要求下游以校验过的文件为依据 |
| 工作流报告完成，但交付物缺失或 QA 未执行 | 完成状态依据节点结束和综合摘要，缺少对实际文件、工具执行状态和未解决问题的核对。自建 MCP Sandbox 返回的 Python 字典原先只作为文本输出，程序无法直接使用退出码 | 将关键 MCP 返回值声明为结构化输出。综合前和收尾时核对计划要求、磁盘字节、工具记录与 QA 退出状态。将机器判定写入工作流状态、最终报告和 API 响应 |

## Dev → QA、Group 隔离和权限

`test_dev_to_qa_a2a_mcp_docker_workflow` 使用 Mock LLM，在真实 A2A JSON-RPC、生成的 Group MCP 白名单和 Docker Engine 29.1.3 上执行。测试内的 A2A HTTP 请求走 ASGI 测试传输。Dev 创建 Sandbox，通过实际 `filesystem_code:write_file` 写入 `booking.py` 和 `test_booking.py`。QA 创建不同 ID 的 Sandbox，根据上游记录的 SHA-256 通过 MCP 读取了完整的 `booking.py`，然后执行 `sandbox:run_pytest`，目标为 `/workspace/test_booking.py`。Docker 内 pytest 返回 **1 passed、退出码 0**。工作流最终记录了两份通过完整性校验的文件和成功的 QA 工具证据。再次创建 Sandbox 后，同组代码和测试仍能执行。

同一组 Docker 用例验证了只读挂载、跨组不可见、独立容器并行、容器重建后的持久性，以及绝对宿主路径和 `..` 拒绝。实际 MCP Registry 用例验证了两组间读取拒绝、越界符号链接拒绝、Group Git 的仓库路径约束，以及无对应工具授权的角色无法写文件或创建 Sandbox。文稿发布仅在 Group 工具白名单授权时开放，写入范围限于该组 `workspace/artifacts/`。默认组内安全调用继续走参数绑定的自动审批。严格审批模式覆盖了批准后执行和拒绝后零高风险执行。

## 节点预算和长文本

上一轮证据包含 **31 个节点、12 个预算结束记录**。结合节点类型复核，其中包含 3 个实现节点、3 个当时标为 verification 的节点、2 个研究节点、2 个综合节点，以及各 1 个文档和分析节点。研究事实核查与代码 QA 在验收中使用不同证据要求。

| 节点类型 | 基础轮数 | 有进展时最多追加 |
|---|---:|---:|
| Coding / Implementation / Build | 16 | 4 |
| QA / Verification | 14 | 2 |
| 写作 / 文档 / Authoring | 14 | 4 |
| 简单 Research | 8 | 0 |
| 多来源 Deep Research | 12 | 2 |
| Synthesis | 10–16 | 2 |

每个节点最多 20 个工具轮次。重复工具调用拦截、无进展检测、超时和重试边界沿用现有执行链。测试验证了一次追加、停滞时不追加、到上限后保留已写文件，以及模型因长度停止时不执行不完整的工具参数。预算、无进展或模型截断导致提前结束的节点标记为 PARTIAL。

长文本验证覆盖了 **500,000 字节**分段还原和约 **102 KB** 的多字节正文，原文和尾段逐字相同，重组后的 SHA-256 一致。文件缺失、截断、覆盖换版及链接越界均有拒绝用例。单文件核对与长文工具上限为 2 MiB，读取较长文本时使用返回的 `next_start` 和原 SHA-256。代码可直接执行同组 Workspace 文件。完整性校验验证已记录的字节，内容质量仍由任务要求及测试证据判定。

## 交付物判定

Planner 在原有 DAG 上为明确的文件交付物声明工作区相对路径。程序核对文件是否由本工作流写入、是否非空、大小和 SHA-256 是否与写入时一致。正式 QA 节点需留下实际测试执行及退出码记录，未解决的失败执行、已核验输入的后续改写以及综合中列出的阻断项均进入缺口。计划要求的文件在全部不可用时记为 FAILED，存在成果但缺少文件或 QA 证据时记为 PARTIAL。满足验收且无阻断项时才记为 COMPLETED。状态适用于 API、CLI 和任务驱动脚本。QA 可以继续检查因预算提前结束的上游已落盘成果。

## 改动文件

以下模块路径相对仓库根目录。

| 范围 | 文件 |
|---|---|
| Workspace、Docker 与 MCP | `src/agent_ecosystem/{workspace.py,artifact_mcp_server.py,sandbox_mcp_server.py,tool_registry.py}`、`src/agent_ecosystem/orchestration/{group_service.py,team_builder.py,tool_policy.py}`、`config/mcp_registry.yaml` |
| 节点预算、交接和状态 | `src/agent_ecosystem/{a2a_server.py,tool_agent.py,memory/runner.py}`、`src/agent_ecosystem/orchestration/{models.py,planner.py,scheduler.py,service.py,state_machine.py}`、`config/orchestration.yaml` |
| API、CLI 与验收驱动 | `src/agent_ecosystem/{coordinator.py,cli.py}`、`scripts/{midtest_task_driver.py,mock_llm_server.py,prompt_driven_e2e.py,final_fix_forensics.py}` |
| 回归 | `tests/{test_artifact_handoff.py,test_final_fix_budgets.py,test_lite_execution.py,test_shared_workspace_docker.py}` |

## 回归与性能

| 测试 | 结果 |
|---|---|
| 全量 pytest，启用 Node.js 24，含 Docker、关键 Prompt-Driven、A2A、MCP、Skills 回归 | **273 通过，0 失败，0 跳过**，39.67 秒 |
| Docker Group Workspace 用例，包含独立 Sandbox 的 Dev → QA | **8 通过**，计入全量 pytest。完整的 Dev → QA 用例含两组 MCP 发现和容器启动，耗时 23.31 秒 |
| Artifact 正常、损坏与权限用例 | **11 通过**，计入全量 pytest。单独运行耗时 0.94 秒，其中 500,000 字节回读测试约 0.01 秒 |
| Prompt-Driven 严格审批端到端，使用本机隔离的 Coordinator 和 Mock LLM | **15/15 通过**。覆盖真实 A2A、MCP、Skills、Docker 与 HITL。拒绝路径高风险工具实际执行 0 次 |

文件验收在本地执行，没有增加 Coordinator、Agent、审批层或 LLM 往返次数。仍使用原有并行 DAG、Registry 缓存、上下文压缩和重试边界。本地测试表明文件完整性检查耗时较低。旧版的 4–6 分钟真实 HKGAI 数据来自历史报告，本轮没有重跑老师的三个 Scenario，真实模型端到端耗时和交付质量的前后对比尚未验证。

## 交付状态

修复已本地提交并通过回归，未部署。历史 HKGAI 测试报告、原始 Artifact 快照和起点提交保留。本轮未调用付费 HKGAI，未运行完整 Mid_Test，未 Push。
