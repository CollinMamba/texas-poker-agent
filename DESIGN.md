# Texas Poker AI Agent — 设计文档

> 版本：v1.0 | 日期：2026-03-20 | 作者：Collin

---

## 一、背景与目标

### 1.1 平台现状

Texas Poker 平台由以下技术栈构成：

| 层级 | 技术栈 |
|------|--------|
| 前端 | React + Vite + TypeScript |
| 后端 | Spring Boot 微服务（game-service、table-service 等） |
| 通信 | REST API + WebSocket |
| 认证 | JWT Bearer Token |

### 1.2 目标

引入 **AI Agent 托管能力**，允许玩家通过自然语言对话，将当前牌局委托给 AI Agent 代为操作。

核心价值：
- 玩家在无法专心操作时，可快速开启规则托管（check/fold、always call）
- 有经验的玩家可开启自主模式，让 AI 按指定风格（激进/保守/均衡）自动决策
- 降低上手门槛，新玩家可观察 AI 决策过程学习策略

### 1.3 托管模式

| 模式 | 描述 |
|------|------|
| `rule_based` | 按固定规则执行（check/fold、always call、allin），无 LLM 参与 |
| `autonomous` | AI 根据手牌强度、底池、位置、风格描述自主决策，调用 Claude Haiku |
| `idle` | 未托管，Agent 待机 |

---

## 二、功能需求

### 2.1 用户故事

| # | 用户输入（自然语言） | 系统行为 | 托管模式 |
|---|---------------------|----------|----------|
| 1 | "帮我托管，check/fold" | 开启 rule_based，规则为 check_fold | `rule_based` |
| 2 | "帮我打，激进风格" | 开启 autonomous，style="激进，多加注" | `autonomous` |
| 3 | "今晚手气差，保守一点" | 开启 autonomous，style="保守，多fold" | `autonomous` |
| 4 | "停" / "停止托管" | 取消所有托管，回归 idle | `idle` |
| 5 | "我在托管吗？" | 返回当前状态（模式/规则/风格） | 查询 |
| 6 | "帮我 fold" | 执行一次性 fold，不开启持续托管 | 单次动作 |
| 7 | "帮我 call" | 执行一次性 call | 单次动作 |
| 8 | "帮我 check" | 执行一次性 check | 单次动作 |
| 9 | "帮我 raise 200" | 执行一次性 raise 200 | 单次动作 |
| 10 | "一直跟注" | 开启 rule_based，规则为 always_call | `rule_based` |

### 2.2 功能边界

- Agent 仅在该用户的座位轮到行动时才执行操作
- 单次动作执行后不开启持续托管，不影响后续手牌
- 托管期间玩家可随时通过"停"指令中断
- Token 过期时立即停止托管并通知前端

---

## 三、技术架构

### 3.1 系统架构图

```
┌─────────────────────────────────────────────────────────────────────┐
│                           Browser (React)                           │
│                                                                     │
│   ┌──────────────────┐          ┌──────────────────────────────┐   │
│   │  PokerTable.tsx   │          │      AgentChatPanel.tsx       │   │
│   │  (action bar)     │          │  (floating chat panel)        │   │
│   └────────┬─────────┘          └──────────────┬───────────────┘   │
│            │  🤖 button click                   │  useAgentChat.ts  │
└────────────┼───────────────────────────────────┼───────────────────┘
             │                                   │
             │                          WebSocket │ ws://.../agent/ws/{userId}
             │                                   │
             │                    ┌──────────────▼───────────────────┐
             │                    │        Agent Service              │
             │                    │     (Python 3.11 + FastAPI)       │
             │                    │                                   │
             │                    │  ┌─────────┐  ┌──────────────┐  │
             │                    │  │intent.py│  │  loops.py    │  │
             │                    │  │keyword  │  │  rule_loop   │  │
             │                    │  │matching │  │  auto_loop   │  │
             │                    │  └────┬────┘  └──────┬───────┘  │
             │                    │       │               │           │
             │                    │  ┌────▼───────────────▼───────┐  │
             │                    │  │        decision.py          │  │
             │                    │  │   Claude Haiku (fallback    │  │
             │                    │  │   intent + decision)        │  │
             │                    │  └────────────────────────────┘  │
             │                    │                                   │
             │                    │  ┌─────────────────────────────┐ │
             │                    │  │         skills.py            │ │
             │                    │  │  httpx async → TP REST API  │ │
             │                    │  └──────────────┬──────────────┘ │
             │                    └─────────────────┼────────────────┘
             │                                      │
             │                    ┌─────────────────▼────────────────┐
             │                    │        TP Backend (Spring Boot)   │
             │                    │                                   │
             │                    │  game-service    table-service    │
             │                    │  POST /actions   GET  /state      │
             │                    │         Bearer {JWT Token}        │
             │                    └──────────────────────────────────┘
             │
      ┌──────▼──────────┐
      │  Claude API      │
      │  (haiku-4-5)     │
      │  Intent parsing  │
      │  + Decisions     │
      └──────────────────┘
```

### 3.2 技术选型

| 组件 | 选型 | 理由 |
|------|------|------|
| Agent Service 框架 | Python 3.11 + FastAPI | 异步支持好，WebSocket 原生支持，生态丰富 |
| Intent 解析（快速路径） | 关键词匹配（Python regex） | 零延迟，无费用，覆盖 80% 场景 |
| Intent 解析（复杂语义） | `claude-haiku-4-5` | 低延迟（~300ms），低成本，语义理解强 |
| 决策引擎 | `claude-haiku-4-5-20251001` | 同上，用于自主模式的策略决策 |
| 手牌评估器 | Python 移植（JS evaluator） | 与前端逻辑一致，免外部依赖 |
| HTTP 客户端 | `httpx`（async） | 原生异步，比 requests 更适合 FastAPI |
| WebSocket | FastAPI 原生 | 无需额外依赖 |
| Session 存储 | 内存 dict | 内测阶段，简单可靠，重启清空可接受 |
| 前端新增组件 | React + TypeScript | 复用现有技术栈 |

### 3.3 端口规划

| 环境 | Agent Service 端口 | Nginx 路由 |
|------|-------------------|------------|
| 开发（dev） | `8085` | 直连 |
| 生产（prod） | `8005` | `/agent/` → `localhost:8005` |

---

## 四、Agent Service 详细设计

### 4.1 目录结构

```
texas-poker-agent/
├── main.py           # FastAPI 入口 + WebSocket 路由
├── session.py        # AgentSession dataclass + 全局 session 存储
├── intent.py         # 关键词匹配 + Claude Haiku fallback
├── skills.py         # 所有 TP API 调用：get_state/fold/call/check/raise
├── loops.py          # rule_loop + autonomous_loop (asyncio tasks)
├── decision.py       # prompt 构建 + Claude Haiku 决策调用
├── evaluator.py      # 手牌强度计算（best 5 from 7）
├── config.py         # API base URL、端口、模型名称
├── requirements.txt  # 依赖清单
└── DESIGN.md         # 本文档
```

### 4.2 AgentSession 数据结构

```python
# session.py
from dataclasses import dataclass, field
from typing import Literal, Optional
import asyncio

@dataclass
class AgentSession:
    user_id: str
    token: str
    table_id: str
    my_seat: int
    mode: Literal["idle", "rule_based", "autonomous"] = "idle"
    rule: str = ""                        # check_fold / always_call / allin
    style_description: str = "均衡风格"  # 自主模式使用
    memory: list[dict] = field(default_factory=list)   # 最近 10 条对话记录
    hand_log: list[str] = field(default_factory=list)  # 本手牌动作记录
    loop_task: Optional[asyncio.Task] = None
    active: bool = False
    ws: object = None  # WebSocket 连接引用

# 全局 session 存储（内测阶段用内存 dict）
_sessions: dict[str, AgentSession] = {}

def get_session(user_id: str) -> Optional[AgentSession]:
    return _sessions.get(user_id)

def set_session(user_id: str, session: AgentSession) -> None:
    _sessions[user_id] = session

def remove_session(user_id: str) -> None:
    _sessions.pop(user_id, None)
```

### 4.3 Intent 解析逻辑

采用两级解析策略：

**第一级：关键词匹配（快速路径，无 LLM）**

```python
# intent.py
import re
import json
from anthropic import AsyncAnthropic

_client = AsyncAnthropic()

# ─── 第一级：关键词匹配 ────────────────────────────────────────────────

def keyword_parse(text: str) -> dict | None:
    t = text.strip().lower()

    # 停止托管
    if re.search(r"停(止)?|stop|取消托管|不用了", t):
        return {"action": "stop"}

    # 状态查询
    if re.search(r"托管吗|状态|在托管|帮我打了吗", t):
        return {"action": "status"}

    # check/fold 模式
    if re.search(r"check.*fold|check\s*或\s*fold|check/fold|保守托管|帮我托管", t):
        return {"action": "managed", "mode": "check_fold"}

    # always call 模式
    if re.search(r"一直跟|always.?call|全部跟注|跟到底", t):
        return {"action": "managed", "mode": "always_call"}

    # allin 模式
    if re.search(r"allin|all.?in|全压|梭哈|押注全部", t):
        return {"action": "allin"}

    # 激进风格自主模式
    if re.search(r"激进|aggressive|多加注|aggressiv", t):
        return {"action": "autonomous", "style": "激进风格，多加注，少fold"}

    # 保守风格自主模式
    if re.search(r"保守|conservative|稳一点|手气差|谨慎", t):
        return {"action": "autonomous", "style": "保守风格，手牌不好就fold，少加注"}

    # 均衡风格自主模式
    if re.search(r"帮我打|自动.*打|ai.*打|智能托管", t):
        return {"action": "autonomous", "style": "均衡风格，根据手牌强度灵活决策"}

    # 单次动作：fold
    if re.search(r"^(帮我)?\s*fold$|^弃牌$", t):
        return {"action": "fold"}

    # 单次动作：call
    if re.search(r"^(帮我)?\s*call$|^跟注$", t):
        return {"action": "call"}

    # 单次动作：check
    if re.search(r"^(帮我)?\s*check$|^过牌$", t):
        return {"action": "check"}

    # 单次动作：raise + 金额
    m = re.search(r"raise\s+(\d+)|加注\s*(\d+)|raise到\s*(\d+)", t)
    if m:
        amount = int(m.group(1) or m.group(2) or m.group(3))
        return {"action": "raise", "amount": amount}

    return None  # 关键词匹配失败，交给 LLM


# ─── 第二级：Claude Haiku fallback ────────────────────────────────────

_SYSTEM_PROMPT = """\
你是一个德州扑克 AI 助手的意图解析器。
根据用户输入，输出严格的 JSON，不要有任何多余文字。

支持的 action 及格式：
- {"action": "stop"}                                      # 停止托管
- {"action": "status"}                                    # 查询状态
- {"action": "managed", "mode": "check_fold"}             # check/fold 规则托管
- {"action": "managed", "mode": "always_call"}            # 一直跟注规则托管
- {"action": "allin"}                                     # allin 托管
- {"action": "autonomous", "style": "<风格描述>"}         # 自主 AI 托管
- {"action": "fold"}                                      # 单次 fold
- {"action": "call"}                                      # 单次 call
- {"action": "check"}                                     # 单次 check
- {"action": "raise", "amount": <int>}                    # 单次 raise
- {"action": "unknown"}                                   # 无法识别

只输出 JSON，不要 markdown，不要解释。
"""

async def llm_parse(text: str, history: list[dict]) -> dict:
    """使用 Claude Haiku 解析复杂意图，带最近 3 条对话上下文"""
    context_msgs = []
    for msg in history[-3:]:
        context_msgs.append({
            "role": msg["role"],
            "content": msg["content"]
        })
    context_msgs.append({"role": "user", "content": text})

    try:
        resp = await _client.messages.create(
            model="claude-haiku-4-5",
            max_tokens=128,
            system=_SYSTEM_PROMPT,
            messages=context_msgs,
        )
        raw = resp.content[0].text.strip()
        return json.loads(raw)
    except Exception:
        return {"action": "unknown"}


async def parse_intent(text: str, history: list[dict]) -> dict:
    """主入口：先关键词，后 LLM"""
    result = keyword_parse(text)
    if result is not None:
        return result
    return await llm_parse(text, history)
```

### 4.4 手牌评估器

移植自前端 `App.tsx` 中的 `bestFiveFrom7` 逻辑：

```python
# evaluator.py
from itertools import combinations

RANK_MAP = {
    "2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8,
    "9": 9, "T": 10, "J": 11, "Q": 12, "K": 13, "A": 14,
}
HAND_LABELS = [
    "高牌", "一对", "两对", "三条", "顺子",
    "同花", "葫芦", "四条", "同花顺", "皇家同花顺",
]

def parse_card(notation: str) -> tuple[int, str]:
    """'Ah' → (14, 'h'), 'Tc' → (10, 'c')"""
    rank_str = notation[:-1]
    suit = notation[-1]
    return RANK_MAP[rank_str.upper()], suit

def score_hand5(cards: list[tuple[int, str]]) -> int:
    """对 5 张牌打分，分数越高越好"""
    ranks = sorted([c[0] for c in cards], reverse=True)
    suits = [c[1] for c in cards]
    is_flush = len(set(suits)) == 1
    rank_set = sorted(set(ranks), reverse=True)

    # 顺子检测（含 A-low 顺子 A2345）
    is_straight = False
    straight_high = 0
    if len(rank_set) == 5 and rank_set[0] - rank_set[4] == 4:
        is_straight = True
        straight_high = rank_set[0]
    elif rank_set == [14, 5, 4, 3, 2]:
        is_straight = True
        straight_high = 5

    from collections import Counter
    cnt = Counter(ranks)
    freq = sorted(cnt.values(), reverse=True)  # e.g. [2,2,1] for 两对

    if is_straight and is_flush:
        rank_type = 9 if straight_high == 14 else 8  # 皇家同花顺 / 同花顺
    elif freq[0] == 4:
        rank_type = 7  # 四条
    elif freq == [3, 2]:
        rank_type = 6  # 葫芦
    elif is_flush:
        rank_type = 5  # 同花
    elif is_straight:
        rank_type = 4  # 顺子
    elif freq[0] == 3:
        rank_type = 3  # 三条
    elif freq[:2] == [2, 2]:
        rank_type = 2  # 两对
    elif freq[0] == 2:
        rank_type = 1  # 一对
    else:
        rank_type = 0  # 高牌

    # 组合成可比较的分数
    score = rank_type * (15 ** 5)
    for i, r in enumerate(ranks):
        score += r * (15 ** (4 - i))
    return score

def best_five_strength(
    hole_cards: list[str],
    board_cards: list[str],
) -> dict:
    """
    从 hole_cards + board_cards（共 5-7 张）中找最强 5 张。
    返回 {"score": int, "rank": 0-9, "label": str}
    """
    all_cards = [parse_card(c) for c in hole_cards + board_cards]
    if len(all_cards) < 5:
        return {"score": 0, "rank": 0, "label": "高牌"}

    best_score = -1
    for combo in combinations(all_cards, 5):
        s = score_hand5(list(combo))
        if s > best_score:
            best_score = s

    rank = best_score // (15 ** 5)
    return {
        "score": best_score,
        "rank": rank,
        "label": HAND_LABELS[rank],
    }
```

### 4.5 决策 Prompt 构建

```python
# decision.py
import json
from anthropic import AsyncAnthropic

_client = AsyncAnthropic()

def build_decision_prompt(session, state: dict, hand_strength: dict) -> str:
    hole = " ".join(state.get("holeCards", []))
    board = " ".join(state.get("boardCards", []))
    street = state.get("street", "preflop")
    pot = state.get("pot", 0)
    my_stack = state.get("myStack", 0)
    call_amount = state.get("callAmount", 0)
    can_check = call_amount == 0
    min_raise = state.get("minRaise", call_amount * 2)
    active_opponents = state.get("activeOpponents", 1)

    # 位置推断（简化逻辑）
    dealer_seat = state.get("dealerSeat", 0)
    total_seats = state.get("totalSeats", 6)
    seat_diff = (session.my_seat - dealer_seat) % total_seats
    if seat_diff == 0:
        position = "庄家位（BTN）"
    elif seat_diff == 1:
        position = "小盲位（SB）"
    elif seat_diff == 2:
        position = "大盲位（BB）"
    elif seat_diff <= total_seats // 2:
        position = "前位（Early）"
    else:
        position = "后位（Late）"

    recent_actions = "\n".join(session.hand_log[-3:]) if session.hand_log else "（本手牌开始）"

    prompt = f"""你是一个德州扑克 AI，正在以"{session.style_description}"代替玩家做决策。

## 当前局面

- 阶段（Street）：{street}
- 我的手牌：{hole}
- 公共牌（Board）：{board if board else "（尚无公共牌）"}
- 手牌强度评估：{hand_strength["label"]}（评分 {hand_strength["rank"]}/9）
- 底池（Pot）：{pot}
- 我的筹码（Stack）：{my_stack}
- 跟注需要（Call Amount）：{call_amount}
- 是否可以过牌（Can Check）：{"是" if can_check else "否"}
- 最小加注额（Min Raise）：{min_raise}
- 我的位置：{position}
- 活跃对手数：{active_opponents}

## 近期行动记录

{recent_actions}

## 决策要求

请根据上述信息和风格描述，给出一个决策。
只输出 JSON，格式如下：

{{"action": "fold" | "call" | "check" | "raise" | "allin", "amount": <int（仅 raise 时需要）>, "reason": "<一句话说明理由>"}}

注意：
- raise 时 amount 必须 >= {min_raise}
- 若 can_check 为是，优先考虑 check 而非 fold
- reason 用中文，一句话以内
- 只输出 JSON，不要 markdown，不要多余解释
"""
    return prompt


async def get_decision(session, state: dict, hand_strength: dict) -> dict:
    """调用 Claude Haiku 获取决策，解析失败时 fallback 到保守操作"""
    prompt = build_decision_prompt(session, state, hand_strength)
    try:
        resp = await _client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = resp.content[0].text.strip()
        decision = json.loads(raw)
        # 校验 raise amount
        if decision.get("action") == "raise":
            min_raise = state.get("minRaise", 0)
            decision["amount"] = max(decision.get("amount", min_raise), min_raise)
        return decision
    except Exception as e:
        # LLM 解析失败：保守 fallback
        if state.get("callAmount", 0) == 0:
            return {"action": "check", "reason": "LLM 解析失败，默认过牌"}
        else:
            return {"action": "fold", "reason": "LLM 解析失败，默认弃牌"}
```

### 4.6 Rule Loop

```python
# loops.py（rule_loop 部分）
import asyncio
from skills import get_state, fold, call, check, raise_, TokenExpiredError
from session import AgentSession

async def rule_loop(session: AgentSession) -> None:
    """
    规则托管主循环：每 2 秒轮询一次，轮到我时按规则执行。
    """
    while session.active and session.mode == "rule_based":
        try:
            state = await get_state(session.token, session.table_id)

            if state and state.get("actionSeat") == session.my_seat:
                call_amount = state.get("callAmount", 0)

                if session.rule == "check_fold":
                    if call_amount == 0:
                        await check(session.token, session.table_id)
                        await _push(session, "action", "已帮你 check（无需跟注）")
                    else:
                        await fold(session.token, session.table_id)
                        await _push(session, "action", f"已帮你 fold（需跟注 {call_amount}）")

                elif session.rule == "always_call":
                    await call(session.token, session.table_id)
                    await _push(session, "action", f"已帮你 call {call_amount}")

                elif session.rule == "allin":
                    stack = state.get("myStack", 0)
                    await raise_(session.token, session.table_id, stack)
                    await _push(session, "action", f"已帮你 allin {stack}")

        except TokenExpiredError:
            await _push(session, "warning", "Token 已过期，请重新登录。托管已停止。")
            session.active = False
            session.mode = "idle"
            return
        except Exception:
            pass  # 网络抖动，继续下次轮询

        await asyncio.sleep(2)
```

### 4.7 Autonomous Loop

```python
# loops.py（autonomous_loop 部分）
from evaluator import best_five_strength
from decision import get_decision

async def autonomous_loop(session: AgentSession) -> None:
    """
    自主 AI 托管主循环：轮到我时调用 Claude Haiku 决策。
    """
    while session.active and session.mode == "autonomous":
        try:
            state = await get_state(session.token, session.table_id)

            if state and state.get("actionSeat") == session.my_seat:
                hole_cards = state.get("holeCards", [])
                board_cards = state.get("boardCards", [])
                hand_strength = best_five_strength(hole_cards, board_cards)

                decision = await get_decision(session, state, hand_strength)
                action = decision.get("action", "fold")
                reason = decision.get("reason", "")

                # 执行动作
                success = False
                if action == "fold":
                    success = await fold(session.token, session.table_id)
                elif action == "call":
                    success = await call(session.token, session.table_id)
                elif action == "check":
                    success = await check(session.token, session.table_id)
                elif action in ("raise", "allin"):
                    amount = decision.get("amount", state.get("myStack", 0))
                    success = await raise_(session.token, session.table_id, amount)

                if success:
                    # 记录到手牌日志
                    log_entry = f"[{state.get('street', '?')}] 我: {action}"
                    if action == "raise":
                        log_entry += f" {decision.get('amount')}"
                    session.hand_log.append(log_entry)
                    if len(session.hand_log) > 20:
                        session.hand_log = session.hand_log[-20:]

                    msg = f"已帮你 {action} — {reason}"
                    await _push(session, "action", msg, action=action)

        except TokenExpiredError:
            await _push(session, "warning", "Token 已过期，请重新登录。托管已停止。")
            session.active = False
            session.mode = "idle"
            return
        except Exception:
            pass

        await asyncio.sleep(2)


async def _push(session: AgentSession, msg_type: str, content: str, action: str = None):
    """向前端 WebSocket 推送消息"""
    if session.ws is None:
        return
    import json
    payload = {
        "type": msg_type,
        "content": content,
        "status": {
            "mode": session.mode,
            "active": session.active,
            "rule": session.rule,
            "style": session.style_description,
        }
    }
    if action:
        payload["action"] = action
    try:
        await session.ws.send_text(json.dumps(payload, ensure_ascii=False))
    except Exception:
        pass
```

### 4.8 WebSocket 接口

**连接 URL：** `ws://{host}/agent/ws/{user_id}`

#### 前端 → Agent Service（消息格式）

```json
{
  "type": "chat",
  "message": "帮我托管，check/fold",
  "token": "eyJhbGciOiJI...",
  "tableId": "550e8400-e29b-41d4-a716-446655440000",
  "mySeat": 3
}
```

#### Agent Service → 前端（消息类型）

| type | 说明 | 示例 payload |
|------|------|-------------|
| `reply` | 对用户指令的文字回复 | `{"type":"reply","content":"✅ 已开启 check/fold 托管","status":{...}}` |
| `action` | AI 执行了某个动作 | `{"type":"action","content":"已帮你 check — 手牌较弱","action":"check","status":{...}}` |
| `warning` | 警告（如 token 过期） | `{"type":"warning","content":"⚠️ Token 已过期，请重新登录"}` |

#### status 对象结构

```json
{
  "mode": "rule_based",
  "active": true,
  "rule": "check_fold",
  "style": ""
}
```

#### main.py WebSocket 路由概览

```python
# main.py
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from session import get_session, set_session, AgentSession
from intent import parse_intent
from loops import rule_loop, autonomous_loop
import json, asyncio

app = FastAPI()

@app.get("/health")
async def health():
    return {"status": "ok"}

@app.websocket("/agent/ws/{user_id}")
async def ws_endpoint(websocket: WebSocket, user_id: str):
    await websocket.accept()
    session = get_session(user_id)

    try:
        while True:
            raw = await websocket.receive_text()
            data = json.loads(raw)

            if data.get("type") != "chat":
                continue

            # 更新 session
            if session is None:
                session = AgentSession(
                    user_id=user_id,
                    token=data["token"],
                    table_id=data["tableId"],
                    my_seat=data["mySeat"],
                    ws=websocket,
                )
                set_session(user_id, session)
            else:
                session.token = data["token"]
                session.ws = websocket

            message = data.get("message", "")
            session.memory.append({"role": "user", "content": message})
            if len(session.memory) > 10:
                session.memory = session.memory[-10:]

            intent = await parse_intent(message, session.memory)
            await handle_intent(session, intent, websocket)

    except WebSocketDisconnect:
        if session:
            session.ws = None


async def handle_intent(session: AgentSession, intent: dict, ws: WebSocket):
    action = intent.get("action")

    async def reply(content: str):
        await ws.send_text(json.dumps({
            "type": "reply", "content": content,
            "status": {"mode": session.mode, "active": session.active,
                       "rule": session.rule, "style": session.style_description}
        }, ensure_ascii=False))

    if action == "stop":
        session.active = False
        session.mode = "idle"
        if session.loop_task:
            session.loop_task.cancel()
            session.loop_task = None
        await reply("✅ 已停止托管，回归手动模式。")

    elif action == "status":
        if session.mode == "idle":
            await reply("当前未托管，您在手动操作。")
        elif session.mode == "rule_based":
            await reply(f"正在托管中（规则：{session.rule}）。")
        else:
            await reply(f"正在 AI 自主托管（风格：{session.style_description}）。")

    elif action == "managed":
        _start_rule_loop(session, intent.get("mode", "check_fold"))
        await reply(f"✅ 已开启 {intent.get('mode', 'check_fold')} 托管模式。")

    elif action == "allin":
        _start_rule_loop(session, "allin")
        await reply("✅ 已开启 allin 托管模式，请谨慎！")

    elif action == "autonomous":
        session.style_description = intent.get("style", "均衡风格")
        _start_autonomous_loop(session)
        await reply(f"✅ 已开启 AI 自主托管（{session.style_description}）。")

    elif action in ("fold", "call", "check", "raise"):
        from skills import fold as _fold, call as _call, check as _check, raise_ as _raise
        if action == "fold":
            await _fold(session.token, session.table_id)
            await reply("已帮你 fold。")
        elif action == "call":
            await _call(session.token, session.table_id)
            await reply("已帮你 call。")
        elif action == "check":
            await _check(session.token, session.table_id)
            await reply("已帮你 check。")
        elif action == "raise":
            amount = intent.get("amount", 0)
            await _raise(session.token, session.table_id, amount)
            await reply(f"已帮你 raise {amount}。")

    else:
        await reply("抱歉，没有理解您的指令。试试说「帮我托管」或「停止」。")


def _start_rule_loop(session: AgentSession, rule: str):
    if session.loop_task:
        session.loop_task.cancel()
    session.mode = "rule_based"
    session.rule = rule
    session.active = True
    session.loop_task = asyncio.create_task(rule_loop(session))


def _start_autonomous_loop(session: AgentSession):
    if session.loop_task:
        session.loop_task.cancel()
    session.mode = "autonomous"
    session.active = True
    session.loop_task = asyncio.create_task(autonomous_loop(session))
```

### 4.9 错误处理

| 错误场景 | HTTP 状态 / 异常 | 处理策略 |
|----------|-----------------|----------|
| Token 过期 | 401 | 抛出 `TokenExpiredError`，停止循环，向前端发 `warning` |
| 不是我的回合 | 409 / 正常响应 | 忽略，继续轮询 |
| 服务不可达 | 503 / timeout | 重试 3 次，仍失败则 `warning` 通知前端 |
| LLM 输出格式错误 | JSON parse error | fallback：can_check → check，否则 fold |
| raise 金额过低 | 业务校验 | clamp 到 minRaise，再发请求 |
| WebSocket 断开 | `WebSocketDisconnect` | 保留 session，置 `ws = None`，loop 继续但静默 |

---

## 五、前端详细设计

### 5.1 新增组件

| 文件 | 类型 | 职责 |
|------|------|------|
| `src/components/AgentChatPanel.tsx` | React 组件 | 浮动聊天面板 UI |
| `src/hooks/useAgentChat.ts` | Custom Hook | WebSocket 连接管理、消息收发 |

### 5.2 AgentChatPanel UI 设计

```
┌────────────────────────────────┐
│  🤖 AI 助手              [×]   │
│  ────────────────────────────  │
│  [🟢 托管中: check/fold] [停止] │  ← 仅托管时显示
│  ────────────────────────────  │
│                                │
│  你: 帮我托管                  │
│  🤖: ✅ 已开启 check/fold 模式  │
│  🤖: 已帮你 check（Flop）      │
│  🤖: 已帮你 check（Turn）      │
│                                │
│  ────────────────────────────  │
│  [输入指令...]         [发送]  │
└────────────────────────────────┘
```

**位置与尺寸：**
- 浮动面板，定位于操作栏中 🤖 按钮的正上方
- 默认尺寸：宽 320px，高 400px
- 支持拖拽/可收起

**消息样式：**
- 用户消息：右对齐，蓝色气泡
- AI reply：左对齐，灰色气泡
- AI action：左对齐，绿色气泡（含动作图标）
- warning：左对齐，橙色/红色气泡

### 5.3 Action Bar 修改

在 `PokerTable.tsx` 的操作栏（RAISE 按钮右侧）新增 🤖 按钮：

```tsx
// PokerTable.tsx（操作栏部分）
<div className="action-bar">
  <button onClick={handleFold}>FOLD</button>
  <button onClick={handleCall}>CALL</button>
  <button onClick={handleCheck}>CHECK</button>
  <button onClick={() => handleRaise(raiseAmount)}>RAISE</button>
  {/* 新增：AI Agent 按钮，始终可用 */}
  <button
    className={`agent-btn ${agentPanelOpen ? 'active' : ''}`}
    onClick={() => setAgentPanelOpen(!agentPanelOpen)}
    title="AI 助手托管"
  >
    🤖
  </button>
</div>

{agentPanelOpen && (
  <AgentChatPanel
    userId={currentUser.id}
    tableId={tableId}
    mySeat={mySeat}
    token={authToken}
    onClose={() => setAgentPanelOpen(false)}
  />
)}
```

### 5.4 useAgentChat Hook

```typescript
// src/hooks/useAgentChat.ts
import { useState, useEffect, useRef, useCallback } from 'react';

export interface ChatMessage {
  id: string;
  type: 'user' | 'reply' | 'action' | 'warning';
  content: string;
  action?: string;
  timestamp: number;
}

export interface AgentStatus {
  active: boolean;
  mode: 'idle' | 'rule_based' | 'autonomous';
  rule: string;
  style: string;
}

export function useAgentChat(
  userId: string,
  tableId: string,
  mySeat: number,
  token: string,
) {
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [agentStatus, setAgentStatus] = useState<AgentStatus>({
    active: false, mode: 'idle', rule: '', style: '',
  });
  const [isConnected, setIsConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  // 从 VITE_API_BASE_URL 推导 WebSocket URL
  const getWsUrl = useCallback(() => {
    const base = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8080';
    const wsBase = base.replace(/^http/, 'ws').replace(/^https/, 'wss');
    // nginx 代理路径：/agent/ws/{userId}
    return `${wsBase}/agent/ws/${userId}`;
  }, [userId]);

  const connect = useCallback(() => {
    if (wsRef.current?.readyState === WebSocket.OPEN) return;

    const ws = new WebSocket(getWsUrl());
    wsRef.current = ws;

    ws.onopen = () => setIsConnected(true);

    ws.onmessage = (event) => {
      const data = JSON.parse(event.data);
      const msg: ChatMessage = {
        id: `${Date.now()}-${Math.random()}`,
        type: data.type,
        content: data.content,
        action: data.action,
        timestamp: Date.now(),
      };
      setMessages(prev => [...prev.slice(-99), msg]);
      if (data.status) setAgentStatus(data.status);
    };

    ws.onclose = () => {
      setIsConnected(false);
      // 3 秒后自动重连
      reconnectTimer.current = setTimeout(connect, 3000);
    };

    ws.onerror = () => ws.close();
  }, [getWsUrl]);

  useEffect(() => {
    connect();
    return () => {
      reconnectTimer.current && clearTimeout(reconnectTimer.current);
      wsRef.current?.close();
    };
  }, [connect]);

  const sendMessage = useCallback((text: string) => {
    if (!wsRef.current || wsRef.current.readyState !== WebSocket.OPEN) return;

    // 追加到本地消息列表
    const userMsg: ChatMessage = {
      id: `${Date.now()}-user`,
      type: 'user',
      content: text,
      timestamp: Date.now(),
    };
    setMessages(prev => [...prev.slice(-99), userMsg]);

    wsRef.current.send(JSON.stringify({
      type: 'chat',
      message: text,
      token,
      tableId,
      mySeat,
    }));
  }, [token, tableId, mySeat]);

  return { messages, agentStatus, sendMessage, isConnected };
}
```

### 5.5 AgentChatPanel 状态管理

```typescript
// src/components/AgentChatPanel.tsx（状态部分）
const AgentChatPanel: React.FC<Props> = ({ userId, tableId, mySeat, token, onClose }) => {
  const { messages, agentStatus, sendMessage, isConnected } = useAgentChat(
    userId, tableId, mySeat, token
  );
  const [inputText, setInputText] = useState('');
  const messagesEndRef = useRef<HTMLDivElement>(null);

  // 自动滚动到底部
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [messages]);

  const handleSend = () => {
    if (inputText.trim()) {
      sendMessage(inputText.trim());
      setInputText('');
    }
  };

  const handleStopAgent = () => sendMessage('停止托管');

  // ... render JSX
};
```

---

## 六、TP Skill Layer（skills.py）

```python
# skills.py
import httpx
from config import TP_API_BASE

class TokenExpiredError(Exception):
    pass

_HEADERS_TEMPLATE = lambda token: {
    "Authorization": f"Bearer {token}",
    "Content-Type": "application/json",
}

async def get_state(token: str, table_id: str) -> dict | None:
    """
    获取当前手牌状态。
    返回包含 actionSeat, holeCards, boardCards, pot, callAmount,
    myStack, minRaise, street, dealerSeat 等字段的 dict。
    """
    url = f"{TP_API_BASE}/api/v1/games/{table_id}/state"
    async with httpx.AsyncClient(timeout=5.0) as client:
        for attempt in range(3):
            try:
                resp = await client.get(url, headers=_HEADERS_TEMPLATE(token))
                if resp.status_code == 401:
                    raise TokenExpiredError("Token expired")
                if resp.status_code == 200:
                    return resp.json()
                return None
            except TokenExpiredError:
                raise
            except Exception:
                if attempt == 2:
                    return None

async def fold(token: str, table_id: str) -> bool:
    """执行 FOLD 动作"""
    return await _post_action(token, table_id, {"action": "FOLD"})

async def call(token: str, table_id: str) -> bool:
    """执行 CALL 动作"""
    return await _post_action(token, table_id, {"action": "CALL"})

async def check(token: str, table_id: str) -> bool:
    """执行 CHECK 动作"""
    return await _post_action(token, table_id, {"action": "CHECK"})

async def raise_(token: str, table_id: str, amount: int) -> bool:
    """执行 RAISE 动作，amount 为加注总额"""
    return await _post_action(token, table_id, {"action": "RAISE", "amount": amount})

async def _post_action(token: str, table_id: str, body: dict) -> bool:
    url = f"{TP_API_BASE}/api/v1/games/{table_id}/actions"
    async with httpx.AsyncClient(timeout=5.0) as client:
        for attempt in range(3):
            try:
                resp = await client.post(url, json=body, headers=_HEADERS_TEMPLATE(token))
                if resp.status_code == 401:
                    raise TokenExpiredError("Token expired")
                if resp.status_code in (200, 204):
                    return True
                if resp.status_code == 409:
                    # 不是我的回合，忽略
                    return False
                return False
            except TokenExpiredError:
                raise
            except Exception:
                if attempt == 2:
                    return False
    return False
```

---

## 七、部署设计

### 7.1 进程管理脚本（agent-svc.sh）

参照现有 `api-svc.sh` 和 `web-svc.sh` 模式：

```bash
#!/usr/bin/env bash
# agent-svc.sh — Texas Poker Agent Service 管理脚本

APP_BASE="/Users/collinmamba/apps/texas-poker"
PID_FILE="$APP_BASE/run/agent.pid"
LOG_FILE="$APP_BASE/logs/agent/agent.log"
AGENT_DIR="$APP_BASE/texas-poker-agent"
PORT="${AGENT_PORT:-8005}"

start() {
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        echo "Agent service already running (PID: $(cat "$PID_FILE"))"
        return 1
    fi
    mkdir -p "$(dirname "$PID_FILE")" "$(dirname "$LOG_FILE")"
    cd "$AGENT_DIR" || exit 1
    source .venv/bin/activate
    nohup uvicorn main:app --host 0.0.0.0 --port "$PORT" >> "$LOG_FILE" 2>&1 &
    echo $! > "$PID_FILE"
    echo "Agent service started (PID: $!, Port: $PORT)"
}

stop() {
    if [ ! -f "$PID_FILE" ]; then
        echo "Agent service not running"
        return 1
    fi
    PID=$(cat "$PID_FILE")
    kill "$PID" && rm -f "$PID_FILE"
    echo "Agent service stopped (PID: $PID)"
}

status() {
    if [ -f "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
        echo "Agent service running (PID: $(cat "$PID_FILE"), Port: $PORT)"
    else
        echo "Agent service not running"
    fi
}

health() {
    curl -sf "http://127.0.0.1:${PORT}/health" && echo " — healthy" || echo "health check failed"
}

case "$1" in
    start)   start   ;;
    stop)    stop    ;;
    restart) stop; sleep 1; start ;;
    status)  status  ;;
    health)  health  ;;
    *)
        echo "Usage: $0 {start|stop|restart|status|health}"
        exit 1
        ;;
esac
```

### 7.2 Nginx 配置追加

在 `/Users/collinmamba/apps/texas-poker/nginx/conf/nginx.conf` 的 `server` 块中追加：

```nginx
# AI Agent Service（追加到 server 块内）
location /agent/ {
    proxy_pass         http://127.0.0.1:8005/;
    proxy_http_version 1.1;
    proxy_set_header   Upgrade    $http_upgrade;
    proxy_set_header   Connection "upgrade";
    proxy_set_header   Host       $host;
    proxy_set_header   X-Real-IP  $remote_addr;
    proxy_read_timeout 86400;      # WebSocket 长连接保活
}
```

> 注意：`proxy_pass` 末尾有 `/`，将 `/agent/` 前缀去除后转发给 FastAPI。

### 7.3 环境变量（.env）

```dotenv
# texas-poker-agent/.env

# Claude API
ANTHROPIC_API_KEY=sk-ant-xxxxxxxxxxxxx

# Texas Poker Backend
TP_API_BASE=http://127.0.0.1:8888   # 生产环境
# TP_API_BASE=http://localhost:8080  # 开发环境

# Agent Service 端口
AGENT_PORT=8005   # 生产
# AGENT_PORT=8085  # 开发
```

```python
# config.py
import os
from dotenv import load_dotenv

load_dotenv()

TP_API_BASE = os.getenv("TP_API_BASE", "http://localhost:8080")
AGENT_PORT = int(os.getenv("AGENT_PORT", "8085"))
INTENT_MODEL = "claude-haiku-4-5"
DECISION_MODEL = "claude-haiku-4-5-20251001"
```

### 7.4 requirements.txt

```
fastapi>=0.111.0
uvicorn[standard]>=0.29.0
httpx>=0.27.0
anthropic>=0.28.0
python-dotenv>=1.0.0
websockets>=12.0
```

---

## 八、实现路径

| 阶段 | 内容 | 预计耗时 |
|------|------|---------|
| **Phase 1** | FastAPI 骨架 + WebSocket 路由 + Session 管理 + ping/pong 联调 | 0.5 天 |
| **Phase 2** | `intent.py` 关键词匹配 + Haiku fallback + 单元测试 | 0.5 天 |
| **Phase 3** | `skills.py` + `evaluator.py` + 本地 TP API 联调测试 | 0.5 天 |
| **Phase 4** | `loops.py` rule_loop + asyncio task 管理 + 托管启停测试 | 0.5 天 |
| **Phase 5** | 前端 `AgentChatPanel.tsx` + `useAgentChat.ts` Hook | 0.5 天 |
| **Phase 6** | 全链路集成测试 + Token 过期测试 + Nginx 配置 + 部署脚本 | 0.5 天 |
| **Phase 7** | `autonomous_loop` + `decision.py` + 风格解析 + LLM fallback 调优 | 1 天 |
| **合计** | | **~4 天** |

### 阶段里程碑

```
Phase 1 ──► WebSocket 能收发 JSON，session 能创建
Phase 2 ──► "帮我托管" 正确解析为 managed intent
Phase 3 ──► skills.py 能成功 call/fold TP API
Phase 4 ──► rule_loop 能在沙箱牌桌自动 check/fold
Phase 5 ──► 前端浮动面板能收发消息
Phase 6 ──► 生产环境 /agent/ 路由通，Token 过期正确告警
Phase 7 ──► 自主模式能按激进/保守风格打完一局
```

---

## 九、边界与限制

| 项目 | 当前限制 | 说明 |
|------|---------|------|
| Session 持久化 | 内存存储，重启清空 | 内测阶段可接受；正式版需 Redis |
| 决策质量 | 取决于 Haiku + prompt 质量 | 无法保证最优策略，为辅助工具 |
| 并发规模 | 内测 5-10 人无压力 | 每个 session 一个 asyncio task，轻量 |
| LLM 决策延迟 | Haiku 单次 < 1s | 在 60s 行动超时内完全可接受 |
| Token 费用 | 每局预计 < $0.01 | intent 解析 + 决策，token 用量极少 |
| 手牌评估 | 基于规则，非 Monte Carlo | 无需估算赢率，当前强度打分已足够 |
| 多桌支持 | 每 user_id 一个 session，单桌 | 多桌托管需扩展 session key |

---

## 十、未来扩展

| 方向 | 描述 |
|------|------|
| **Session 持久化** | 迁移到 Redis，支持服务重启后恢复托管状态 |
| **多模型支持** | 用户可选 Haiku（快/便宜）/ Sonnet（更强策略） |
| **AI 决策历史回顾** | 前端展示每手牌的决策记录和胜负统计 |
| **Bot 账号系统** | 独立 Bot 账号，可在无人时自动入桌练习 |
| **对手行为分析** | 记录对手历史加注/fold 行为，动态调整策略 |
| **Range 分析** | 基于对手行为推断对手 range，辅助 AI 决策 |
| **多桌托管** | 支持同时在多张牌桌托管，session key 扩展为 `userId:tableId` |

---

*文档结束*
