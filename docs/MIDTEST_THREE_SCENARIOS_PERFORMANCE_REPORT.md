# Mid_Test 三 Scenario 全量真实验收与耗时统计报告

日期：2026-11-24（WSL 本地时间 10:12–11:10）
分支：`feature/lightweight-execution` @ `0877d60`（工作树干净起步；本轮仅新增测试脚本与证据，未改业务代码）
模型：**真实 HKGAI**（请求模型 `t2_hkgai-v3_fp8_1m_e7`，网关实际服务 `t2_hkgai-v3_fp8_1m_e10`，reasoning；base_url `https://api1.hkgai.net/v1`；开跑前 PROBE PASS，最小请求延迟 ~16s）
模式确认：Coordinator 以 `demo_start.sh --real` 启动（env 覆盖 .env，磁盘 .env 仍为 mock）；全程无 mock LLM 参与；`MAS_STRICT_APPROVALS` 未设置（lite 默认预授权策略）。
老师原始材料：`C:\Users\18449\Downloads\Mid_Test.zip`，**SHA256 = e104fedbb6db46399936c69251ca2843dfa1e5845441f0a17af6e1af88cf25f2**；本轮全新解压至 `D:\5202nlp课程project\work\midtest_final\zip_extract`；ZIP 未做任何修改；9 个源文件与仓库 `artifacts/mid_test_local/teacher_source/` 逐字节一致（sha256 全 MATCH）；6 个任务 goal 与 ZIP 内 ```text 块逐字一致（6/6 MATCH），执行所用 goal 文件直接由本次解压内容生成（`scripts/final_cmp_goals.py`）。
任务数量以 ZIP 为准：每 Scenario 2 个 Task（02_task_1.md / 03_task_2.md），共 **6 个 Task**。

## 0. 测试前检查结论

| 检查项 | 结果 |
|---|---|
| 分支 / Commit | feature/lightweight-execution @ 0877d60，工作树 0 改动 |
| 遗留进程 | 无（pgrep agent_ecosystem/mock_llm 为空；8000/8100/9100 端口空闲） |
| 只停本项目服务 | 是（仅 demo_stop.sh / group-stop，未触碰其他项目进程） |
| Docker | daemon 运行中，镜像 agent-sandbox-py:3.12-v1 存在，无残留容器 |
| .env / 真实凭据 | 磁盘 .env=mock；.env.hkgai.bak 提供真实 key（日志/报告中从不打印） |
| REAL 模式确认 | 启动日志 "LLM backend: https://api1.hkgai.net/v1"；probe 返回真实 usage（reasoning_tokens） |
| ZIP 定位与哈希 | 见上；缺失路径风险：无（文件存在且哈希已记录） |

## 1. 总表（6 个 Task，全部真实 HKGAI）

| Scenario | Task | 总耗时(墙钟) | Agent 数量 | LLM 调用(估) | 工具调用 | 审批(人工/自动审计) | 澄清 | 重试 | 最终结果 |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| S1 | Task 1 | 247.1s (4m07s) | 4 | 49 | 58 | 0 / 10 | 0 | 0 | COMPLETED（独立验证 PASS；缺口：USAGE.md 未落盘） |
| S1 | Task 2 | 320.9s (5m21s) | 4 | 41 | 57 | 0 / 10 | 0 | 0 | COMPLETED（**PARTIAL**：代码功能经操作员独立验证 PASS；agent 侧未做运行时验证） |
| S2 | Task 1 | 345.0s (5m45s) | 4 | 51 | 72 | 0 / 2 | 0 | 0 | COMPLETED（独立验证 PASS） |
| S2 | Task 2 | 259.2s (4m19s) | 4 | 40 | 65 | 0 / 3 | 0 | 0 | COMPLETED（独立验证 PASS） |
| S3 | Task 1 | 829.2s (13m49s，其中人工澄清等待 509s) | 4 | 24 | 39 | 0 / 1 | 1（操作员代确认，已披露） | 0 | COMPLETED（独立验证 PASS，含披露缺口） |
| S3 | Task 2 | 295.5s (4m56s) | 4 | 41 | 71 | 0 / 2 | 0 | 0 | COMPLETED（浏览器实测 PASS） |

机器可读版：`artifacts/midtest_lightweight_final/performance.csv`（含 plan_s、model_wait_est_s、tool_time_est_s、sched_overhead_s、agent_exec_s、parallel_overlap_s、human_wait_s、budget_exhausted_nodes、dup_blocked 等列）。

## 2. 时间分解（模型等待 / 工具执行 / 调度 / 人工，单位秒）

| Task | 墙钟 | Planner(次数/耗时) | 模型等待(估) | 工具执行(估) | 调度开销(估) | 并行节省 | 人工等待 |
|---|---:|---|---:|---:|---:|---:|---:|
| S1T1 | 247.1 | 1 次 / 7.2 | 117.0 | 72.0 | 63.0 | 49.8 | 0 |
| S1T2 | 320.9 | 1 次 / 6.5 | 196.0 | 64.0 | 0.0 | 0 | 0 |
| S2T1 | 345.0 | 1 次 / 5.7 | 115.0 | 107.0 | 31.2 | 0 | 0 |
| S2T2 | 259.2 | 1 次 / 5.4 | 112.0 | 103.0 | 0.0 | 137.9 | 0 |
| S3T1 | 829.2 | 1 次 / 7.1 | 658.0* | 44.0 | 42.8 | 0 | 509.0 |
| S3T2 | 295.5 | 2 次(1次修复) / 13.8 | 155.0 | 66.0 | 0.0 | 46.2 | 0 |

\* S3T1 的 model_wait 估计值包含 509s 澄清挂起间隔（估算器把 suspend→resume 的间隔计入了 LLM 间隙）；扣除人工等待后真实模型等待 ≈ 149s。human_wait_s 列单独记录了澄清 created→answered 的 509s。

团队创建（/groups/plan 单次 LLM + provision 起进程）：S1 22s、S2 27s、S3 40s（已计入各 Scenario 总耗时）。

## 3. 各 Scenario 执行细节

### Scenario 1（软件工程，group team-68c839122c214bbf9bec3108df19415f）
- 角色（老师原文 verbatim 4/4 内容级校验）：lead / dev / qa / release；profiles research/coding/coding/coding。
- 每 Agent 的 Skills 与 MCP 工具清单见 `scenario_1/group_proposal.json`、`group_manifest.json`（如 dev: filesystem_code 读写+edit、sandbox create/run_python/run_pytest、git 只读；qa 同 coding profile + calculator；lead/release 按 research/analysis 派生）。
- Task1 DAG：build(dev) → [verify(qa) ∥ usage_guide(release)] → synthesis(lead)；**verify 与 usage_guide 真并行（重叠 49.8s）**。
- Task2 DAG：analytics(dev) → dashboard-ui(dev) → verify(qa) → synthesis(lead)；Task2 复用 Task1 的 group/workspace（booking.py 等文件直接继承）。
- 独立验证（`scenario_1/task1_independent_verification.md`、`task2_independent_verification.md`）：
  - T1：干净环境运行 agent 的 test_all.py → 24 项 PASS/exit 0；demo.py → 双订拒绝/取消释放/重订成功；操作员手写 CLI 冒烟（book→double-book rc=2→availability 排除忙室→cancel→bookings --all 保留 cancelled 记录）全对。
  - T2：手工播种 5 条已知数据，analytics --json 全部统计与手算一致（270min/4.5h、cancellation_rate 0.2、busiest Mon/Tue、09:00 桶=2 等）；dashboard.py 起真 HTTP 服务 GET / →200（5993B HTML）、/api/analytics 返回正确 JSON。
  - 缺口如实记录：T1 的 USAGE.md 未落盘（usage 节点 12 轮预算耗尽，综合节点如实声明）；T2 agent 侧因跨沙箱隔离未跑成运行时验证（综合节点自报 "DELIVERED AS CODE, NOT VERIFIED AT RUNTIME"），由操作员独立补验。

### Scenario 2（新闻编辑室，group team-7e1015916a9c4a8c98b61cec2c0213f4）
- 角色 verbatim 4/4：chief-editor / reporter / fact-checker / editor。
- Task1 DAG：story_research → fact_check → write_report → channel_variants → synthesis；Task2 DAG：[research_accuracy ∥ research_institutional] → write_factcheck → synthesis（**并行重叠 137.9s**）。
- 交付：`ai-hkust-ai-common-core-report.md` + channel variants；`factcheck-ai-writing-detectors-article.md`（15.7KB）。
- 独立验证（`scenario_2/independent_verification.md`）：报道核心事实与活源 https://hkustprovost.hkust.edu.hk/haic-horizon 一致（"six dedicated credits … beginning in 2026–27"）；核查文章引用 7 处研究 + 5 URL，抽验 Vanderbilt 链接为活链且内容匹配；Task2 在同一 group/workspace 继承 Task1 文件与记忆。

### Scenario 3（证券基金，group team-159c697d16244b10a362853a20fb7617）
- 角色 verbatim 4/4：fund-manager / research / risk / marketing。
- Task1 DAG：market_research → allocation(fund-manager) → risk_assessment(risk) → client_intro(marketing) → synthesis；Task2 DAG：research_landscape → [quant_risk ∥ investment_judgments] → build_html_deck(marketing) → synthesis（**并行重叠 46.2s**）。
- 交付：`client_introduction.md`（落盘、读回验证）+ 内联完整配置/风险报告；`deck_semiconductors_2026.html`（27.8KB，11 页）。
- 独立验证（`scenario_3/independent_verification.md`）：配置数学全对（权重和 100%、金额和 HKD 1,000,000、−50%×88%≈−43%、汇率换算 127,536.6 USD）；25% 尾部被截断后由 risk 重建并**显式标注 RECONSTRUCTED**；HTML 用真实浏览器验证：11 页、Prev/Next 与键盘翻页生效、首页 KPI 卡渲染完整、标签闭合平衡、零外部依赖（空白截图经诊断为离屏捕获动画节流伪影，CSS 淡入仅 0.28s）。
- 澄清事件（合规处理）：synthesis 于 10:52:48 提出真实关键问题（期限/最大回撤）→ 逐字转达用户（AskUserQuestion）→ 用户会话内未回复 → 11:01:14 由**测试操作员**确认方案自述默认值，答复文本与综合报告均披露"非用户一手偏好"；等待 509s 计入墙钟并单列。未伪造任何用户回答。

## 4. 汇总统计

- 各 Scenario 总耗时（含建组）：S1 = 590.0s (9m50s)；S2 = 631.2s (10m31s)；S3 = 1164.7s (19m25s，含 509s 人工等待；纯系统 655.7s ≈ 10m56s)。
- 全部任务总墙钟 = **2385.9s ≈ 39m46s**（含 509s 人工澄清等待；纯系统 ≈ 31m17s）。
- 通过率：workflow 级 **6/6 COMPLETED**；质量级 **5 PASS + 1 PARTIAL（S1T2）** + 2 个带披露缺口的 PASS（S1T1 无 USAGE.md 文件、S3T1 尾部重建）→ 无任何 FAIL、无谎报。
- 平均单任务墙钟（扣除人工等待）= 1787.9s / 6 ≈ **298.0s ≈ 4m58s**。
- 最慢 Task：S3T1（829.2s），瓶颈 = **509s 人工澄清等待**（非系统）；扣除后最慢为 S2T1（345.0s，瓶颈为真实网络检索 + 模型推理：model_wait 115s + tool_time 107s）。
- 并行执行：S1T1（verify ∥ usage_guide，49.8s）、S2T2（双研究线，137.9s）、S3T2（quant ∥ judgments，46.2s）。
- HITL：人工审批 **0 次**（全部 6 个 Task；共 28 条参数绑定的 auto_approved 审计行）；人工澄清 1 次（S3T1，真实转达+操作员代确认，已披露）。
- 重试：0 次（全部 Task retries=0；S3T2 planner 1 次结构化修复，属正常有界修复）。
- 预算耗尽：S1T1 4 节点、S1T2 3、S2T1 3、S2T2 1、S3T2 1（均为诚实 best-effort 收尾，综合节点如实声明缺口；S3T1 为 0）。重复调用拦截生效：S1T1 1 次、S1T2 4 次、S2T1 2 次、S3T2 1 次。

## 5. 对比

| 对照 | 旧版基线（RUN2 S1T1，真实 HKGAI） | 本轮 lite S1T1 | 上轮 lite S2T1（调参前） | 本轮 S2T1 |
|---|---|---|---|---|
| 结果 | 53min 后 FAILED（级联） | 247.1s COMPLETED | 9.9min COMPLETED（写手饥饿） | 345.0s COMPLETED |
| 节点 | 6/8 | 4/4 | 5/5 | 5/5 |
| LLM/工具 | 77 / 108 | 49 / 58 | 36 / 45 | 51 / 72 |
| 人工审批 | 27 | 0 | 0 | 0 |
| 超时级联 | 2 次 A2A -32603 | 0 | 0 | 0 |

三 Scenario 全量（6 Task）总墙钟 ≈ 40 分钟，其中约 8.5 分钟是一次真实人工澄清等待；纯系统时间 ≈ 31 分钟完成老师全部 6 个任务——旧架构单是 S1T1 一个任务就要 53 分钟且失败。

## 6. 现场演示适配性结论

**达到演示要求**：单任务典型 4–6 分钟、零人工审批打断、终端一条命令可见建组/分配/工具调用/结果/总耗时；S2/S3 展示真实联网检索与真实浏览器可放的 HTML 幻灯片；失败/缺口一律如实声明（不会在台上谎报 COMPLETED）。
建议演示脚本：S2T1（~6 分钟，产出新闻包）或 S3T2（~5 分钟，产出可翻页 HTML deck，视觉冲击最强）。

## 7. 仍存在的问题（如实列出）

1. **12 轮节点预算偏紧**：6 个 Task 中 12 个节点以 budget-exhausted 收尾；多数不影响交付，但 S1T1 的 USAGE.md、S1T2 的 agent 侧运行时验证因此缺失。提高预算会拉长最坏耗时，属权衡而非缺陷；本轮按规则未临时改配置。
2. **跨沙箱文件不可见**：QA 自建沙箱无法 import dev 沙箱目录的模块（S1T2 根因）。缓解办法（QA 直接对 dev 的 sandbox_id 跑 run_python）依赖模型自觉；可考虑后续把"共享项目目录"作为产品能力（本轮不改代码）。
3. **research/analysis profile 无写权限**：研究类节点的长文只能内联传递（4000 字上限），偶发截断（S3T1 的 25% 尾部）。系统已用"显式标注 RECONSTRUCTED"诚实兜底。
4. **model_wait 估算器**会把澄清挂起间隔计入模型等待（S3T1 658s 中 509s 实为人工等待）；CSV 同时提供 human_wait_s 列，报告中已扣除说明。
5. IAB/离屏截图对 0.28s 淡入动画存在节流伪影（S3T2 验证时已用 DOM/命中测试/合成事件交叉确认，非产品缺陷）。

## 8. 最终判定

**PARTIAL** —— 6/6 工作流 COMPLETED、0 失败、0 谎报；质量级 5 PASS + 1 PARTIAL（S1T2：交付物功能经独立验证正确，但 agent 团队自身未完成运行时验证并已在综合报告中自报）。无 BLOCKED、无 FAIL。

证据清单（`artifacts/midtest_lightweight_final/`）：performance.csv、每 Scenario 的 group_proposal/group_manifest/group_verbatim_checks/group_agent_health、task{1,2}_driver_console.log、task{1,2}_events.jsonl、task{1,2}_audit.json、task{1,2}_approvals.json、task{1,2}_clarifications.json、task{1,2}_workflow_final.json、task{1,2}_metrics.json、task{1,2}_group_workspace/（最终交付文件）、task{1,2}_software/、独立验证 md（S1 两份、S2/S3 各一份）、teacher_role_prompts.json（ZIP 原文）。
