<div align="center">

# 🪂 Wingsuit 翼装

### 动嘴就行，它来点击。每分钟 300 次操作。

**OpenAI Skydive 的开源复刻：一个实时、语音驱动的电脑操控 Agent，代码全公开，现在就能 fork、能跑。**

[English](README.md) · **简体中文** · [日本語](README.ja.md)

![tests](https://img.shields.io/badge/tests-125%20passing-2ecc71) ![python](https://img.shields.io/badge/python-3.10%2B-4f8cff) ![core deps](https://img.shields.io/badge/core%20dependencies-0-ff9f43) ![license](https://img.shields.io/badge/license-MIT-lightgrey) ![speed](https://img.shields.io/badge/Fastest%20mode-300%20actions%2Fmin-c56cf0)

<img src="docs/demo.gif" alt="Wingsuit 在虚拟桌面上猜数字、写邮件、画流程图" width="640">

*猜数字 → 写邮件 → 画流程图：Skydive 发布会上演示的三个任务，Wingsuit 不用任何 API Key 现场跑完。*

</div>

---

**2026 年 12 月 14 日**，OpenAI 发布了 **Skydive**：你开口说话，ChatGPT 实时操控你的电脑。速度快、体验顺，但它**闭源，只支持 macOS，只给 Pro 用户，只能走云端**。

**两天后，Wingsuit 来了。** Skydive 的每一个公开细节，包括流式动作、速度档位、两阶段实时安全审查、用量计算，以及"随时可以叫停"的承诺，我们都拿来**用纯 Python 把整套架构开源重建**了一遍。Windows 优先，**核心依赖为零**。

> Skydive 只是从飞机上跳下去。**Wingsuit 能飞。** 🪂

## ⚡ 为什么值得一看

| | OpenAI Skydive | 🪂 **Wingsuit** |
|---|---|---|
| 源代码 | 闭源 | **100% 开源，MIT 协议** |
| 平台 | macOS（Windows 说是"很快"） | **Windows 现在就能用**，macOS / Linux 通过 pyautogui 支持 |
| 门槛 | ChatGPT Pro 订阅 | **`pip install` 一行** |
| 模型 | 只能用自家的 | **自带模型**：OpenAI、Claude，或者完全离线 |
| 最快档 | 约 300 次点击/分钟 | **300 次操作/分钟，强制限速并有测试覆盖**（端到端实测 310/分钟） |
| 模型还没说完就开始动手 | ✅ | ✅ **流式执行器**：第 2 个动作还没生成完，第 1 个已经执行了 |
| 两阶段实时安全审查 | ✅ 激活探针 + 推理复核 | ✅ 一阶段探针**中位数 2.9 µs**，二阶段按用户意图复核 |
| 随时叫停 | ✅ | ✅ **300 ms 以内**，跨线程，等待节拍时也能打断，支持中英日（"stop" · "停" · "やめて"） |
| 中途改指令 | ✅ | ✅ 打字或说一句"算了，改成……"，下一个动作就重新规划 |
| 会保存你的屏幕吗？ | 不会 | **不会**，日志模块会**直接拒收**截图和音频 |
| 没账号能试吗？ | ❌ | ✅ **`wingsuit demo`**：内置虚拟桌面，不用 Key，不用任何权限 |

## 🚀 60 秒起飞

```bash
git clone https://github.com/AlbertAlchemist/wingsuit && cd wingsuit
pip install -e .            # 核心零依赖
wingsuit demo               # 打开演示窗口：虚拟桌面 + HUD，不需要 API Key
wingsuit demo --headless --yes --speed fastest   # 同样的演示，在终端里跑
```

想让它接管你的**真实电脑**？

```bash
pip install -e ".[desktop,anthropic]"      # 或 [desktop,openai]
set WINGSUIT_PROVIDER=anthropic            # 默认 claude-opus-5-5，low effort
wingsuit hud --speed fast                  # 悬浮置顶 HUD，按 Esc 立即停止
wingsuit run "打开记事本，写一首关于跳伞的俳句" --speed fast
```

## 🧠 为什么能这么快

```
 你 ─▶ 文字/语音 ─▶ 本地快捷命令? ──是──▶ 1 ms 内执行（"打开 Mail"、"向下滚动"、"复制"）
                       │ 否
                       ▼
          规划器流式输出 token ─▶ 解析器在 "}" 到达的那一刻吐出动作
                                          │
                    安全审查(µs) ─▶ 节拍器(速度档) ─▶ 执行 ─▶ 下一个动作
                                          ▲
                stop() · steer() · 调速 ──┘（全部线程安全，立即生效）
```

* **流式执行**：`ActionStreamParser` 每秒解析约 **13.1 万个动作**。token 怎么切分都不影响结果，有随机切分的性质测试保证。
* **零模型快捷通道**：中英日三语的简单指令根本不经过大模型。
* **速度档位按公开数据标定**：Default 100 次/分钟，Fast 约 171 次/分钟，Fastest **300 次/分钟**。
* **用量计量和官方额度对得上**：Pro 100 / 200 / 500 每周分别 5 / 10 / 25 小时，最高速只有 **2.7 小时**。没错，这条成本曲线是我们反推出来的。

## 🛡️ 跟得上每分钟 300 次操作的安全审查

Skydive 团队公开说过：逐条 prompt 审查对实时场景来说太慢了。我们同意，所以照着他们的两阶段结构做了一套：

1. **第一阶段 · `RiskProbe`**：**每一个**动作都会过，耗时约 **3 µs**。它会识别"提交类"动词（send、pay、delete、发送、削除……）、敏感应用、**能通过 Luhn 校验的银行卡号**、密钥、`rm -rf /`、危险组合键。
2. **第二阶段 · 复核器**：只处理被标记的动作，把它和**你实际说过的话**对照。让它写邮件不等于允许它发送；付款**永远**需要人点头；泄露密钥和破坏性命令**一律**拦截。也可以用 `LLMReviewer` 接任何大模型，出故障时默认偏向安全，绝不放行。

## 🧪 用数据说话

```
$ pytest -q
125 passed in 14.41s

$ wingsuit bench
stream parser      : 131,192 actions/s  (7.6 µs/action, 7-char chunks)
safety probe       : median 2.9 µs, p99 30.9 µs
launch demo Default : 54 actions in 31.00s =   105 actions/min
launch demo Fast    : 54 actions in 18.31s =   177 actions/min
launch demo Fastest : 54 actions in 10.44s =   310 actions/min
weekly budget pro500: 25.0 h Default · 8.3 h Fast · 2.7 h Fastest
```
*（作者的 Windows 11 机器 + 离线规划器实测；接云端大模型时还要加上模型本身的延迟。）*

## 📐 设计蓝图

完整的拆解与重建过程都写在 **[docs/DESIGN.md](docs/DESIGN.md)** 里：架构、动作协议、流式执行器、安全栈、速度与用量标定、测试矩阵，一份记录了踩坑和修复的构建日志，还有一份"目前**还做不到**什么"的诚实清单。

## 🗺️ 路线图

- [ ] 真实桌面接入 Windows UI Automation / macOS AX 无障碍树
- [ ] 持续监听、流式语音识别和语音回复
- [ ] 多显示器支持，以及用 WebRTC 远程控制其他机器
- [ ] 一个小型微调的本地动作模型

## ⚖️ 说在前面

Wingsuit 是一个**独立的非官方**项目，**灵感来自** OpenAI Skydive 的公开报道。本项目**与 OpenAI 没有任何关联，也未获其认可**，不含任何 OpenAI 的代码或素材。"Skydive"、"ChatGPT" 是各自所有者的商标。Skydive 背后是前沿模型和重量级基础设施；Wingsuit 提供的是开源的 Agent 架构，模型由你自己接入。请只在你自己的电脑上使用，手别离 **Esc** 太远。

<div align="center">

**如果看完你也在想"等等，这居然是开源的？"，点个 ⭐ 让更多人看到它。**

MIT © 2026 AlbertAlchemist

</div>
