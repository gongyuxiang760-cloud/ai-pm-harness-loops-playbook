# Harness · Loops · ReAct Playbook

**一套面向 AI 产品经理 / FDE / 应用工程师的 AI 产品机制工具箱：结果包护栏、黄金集回归门禁、有边界的 ReAct 工具调用示例。只用 Python 标准库，克隆下来就能跑。**

> 这是通用方法与脱敏模板，示例数据全部为合成的采购 / 合同审核小样本；不含任何客户数据，也不是生产级框架，适合拿来讨论产品机制、做内部分享或作为项目起点。

## 为什么开源

企业级 AI 产品经常卡在同一个地方：演示能跑，生产不敢用。原因往往不是模型不够强，而是三件事没有做成机制：

1. **Harness**：模型能看什么上下文、能调哪些工具、失败后怎么补查或转人工、结果谁来校验；
2. **Loops**：怎么用黄金集、回归、灰度和 Badcase 回流判断「这版到底比上版好还是差」；
3. **ReAct**：模型怎么拆任务、调工具、看结果、再判断，同时不允许它直接执行高风险写操作。

这个仓库把这三件事各做成一个**小而可读、可运行**的实现，方便产品经理和工程师对齐口径。每个机制都对应 2026《AI Agent Handbook》的原则（见下方「理论依据」）。

## 快速开始

```bash
# 1. 跑一遍演示：ReAct 正常路径 + 写工具被拦 + 黄金集门禁（基线通过 / 候选被打回）
python3 examples/run_demo.py

# 2. 跑测试（10 个用例，纯标准库）
python3 -m unittest discover -s tests -v

# 3. 单独跑黄金集门禁
python3 -m harness_loops.eval_gate --golden examples/golden_set.jsonl --pred examples/pred_baseline.jsonl
python3 -m harness_loops.eval_gate --golden examples/golden_set.jsonl --pred examples/pred_candidate.jsonl
```

预期结果：
- 基线 `baseline` → `PASS`；
- 候选 `candidate` 因为把 1 条必拦样本错放行、1 条灰色样本错通过，`must_block` 与 `gray` 低于阈值 → `BLOCK`，退出码 2。

## 目录

```text
.
├── harness_loops/
│   ├── gate.py          # 结果包校验 + 有边界的 ReAct-lite 循环 + 工具白名单
│   └── eval_gate.py     # 黄金集三层回归门禁（must_pass / must_block / gray）
├── examples/
│   ├── golden_set.jsonl # 10 条合成样例
│   ├── pred_baseline.jsonl
│   ├── pred_candidate.jsonl
│   └── run_demo.py
├── tests/
│   └── test_gate.py
├── docs/
│   └── product-checklist.md  # AI 产品上线前检查表（Harness / Loops / ReAct / 价值量化）
├── LICENSE
└── README.md
```

## 三个机制怎么用

### 1. 结果包护栏（`harness_loops/gate.py`）

`validate_result_pack(pack)` 按顺序做检查，每一种失败都有明确去向：

| 失败类型 | 判定 | 去向 |
|---|---|---|
| `schema_violation` | 结论为空、首块不是 conclusion、出现白名单外块类型 | `REJECT` |
| `unconfirmed_action` | action 块未标 `requires_human_confirm=true` | `HUMAN_REVIEW` |
| `human_requested` | 结果包标记 `needs_human` | `HUMAN_REVIEW` |
| `insufficient_evidence` | 证据为空 | `RETRY_ONCE`（只补查一次） |
| `evidence_missing_quote` | 证据缺 source_id 或原文摘录 | `RETRY_ONCE` |
| `low_confidence` | 置信度低于阈值 | `HUMAN_REVIEW` |
| 全部通过 | — | `PASS` |

产品口径：模型只能给「候选结论 + 证据 + 声明式块」，不能直接输出可执行代码，也不能绕过人工确认执行写操作。

### 2. 有边界的 ReAct-lite 循环（`harness_loops/gate.py`）

`run_react_loop(task, planner, registry, max_steps=3)` 只允许 `read_only=True` 的工具被自动调用；写工具会抛出 `write_tool_requires_human`，直接转人工。循环超过 `max_steps` 也会转人工，不允许无限试。

真实项目里 `planner` 可以包一个 LLM；测试和演示里用确定性函数，保证每次结果可复现。

### 3. 黄金集回归门禁（`harness_loops/eval_gate.py`）

黄金集分三层，每层单独看，不合成一个平均数糊弄自己：

- `must_pass`：必须通过的正常样本，看召回；
- `must_block`：必须拦截的坏样本，看拦截率；
- `gray`：模糊样本，看是否正确转人工，而不是硬判。

默认阈值 95% / 95% / 90%，任一层不达标就 `BLOCK`，并列出具体失败案例 ID。改规则、改提示、换模型后都跑一遍，才能比较「新版是不是真的更好」。

## 理论依据（2026《AI Agent Handbook》）

1. **第 3 章 §3.1.1 Harness 是模型之外的工程系统**
   > 「模型之外、围绕 Agent Loop（智能体循环）组织上下文、能力、状态、环境与控制机制，并将模型判断转化为可执行、可恢复、可验证任务过程的代码、配置和执行逻辑。」
   > 链接：https://app.notion.com/p/3feac1368be7810dbc85dd304236a257
   > 落到本仓库：工具白名单、结果包校验、失败分类、最大步数，就是最小 Harness。

2. **第 4 章 §4.6.2 让完成由证据决定**
   > 「模型只能提出完成申请，Harness 才能提交完成状态。」
   > 链接：https://app.notion.com/p/3feac1368be78151ad6cc3ae2477f8a0
   > 落到本仓库：`validate_result_pack` 没有证据不给 PASS。

3. **第 6 章 §6.4.2 在真正需要判断的位置引入 HITL**
   > 「不可逆或高影响动作可以统一采用“Preview—Approve—Commit—Verify”模式：Preview 展示接近实际提交的内容和影响；Approve 绑定身份、范围和对象版本；Commit 使用幂等键执行；Verify 查询真实系统状态。」
   > 链接：https://app.notion.com/p/3feac1368be7813d9007c03d99277ff7
   > 落到本仓库：`write_tool_requires_human` 与 `requires_human_confirm`。

4. **第 21 章 §21.1 黄金数据集有什么用**
   > 「黄金数据集是一组经过业务确认的任务：既有题目，也有判断任务是否完成的依据。」
   > 链接：https://app.notion.com/p/3feac1368be781de948fe7897f539b5c
   > 落到本仓库：`golden_set.jsonl` 的三层结构与回归门禁。

5. **第 22 章 §22.3 从结果里选出值得修复的 Badcase**
   > 「一条结果至少要把原始问题、Agent 回答、分项判断和解释放在一起读。……不要看到低分便立即改 Prompt。」
   > 链接：https://app.notion.com/p/3feac1368be781dfbf61f6155e7dafc
   > 落到本仓库：门禁失败时先看失败 ID 与分层，再决定补样本、改规则还是改提示。

## 适用边界

- 这是**参考实现 / 教学模板**，不是生产框架；没有接模型 SDK、消息队列、权限系统与持久化审计。
- 阈值与样本量需要按业务场景重新标定；不要直接拿 demo 阈值上生产。
- 示例中的公司名、合同号、金额全为合成数据。

## License

MIT © 2026 巩宇祥（[@gongyuxiang760-cloud](https://github.com/gongyuxiang760-cloud)）
