import json
import re
import traceback
from anthropic import AsyncAnthropic
from config import DECISION_MODEL

_client = AsyncAnthropic()


def build_decision_prompt(session, state: dict, hand_strength: dict) -> str:
    hole = " ".join(state.get("holeCards") or [])
    board = " ".join(state.get("boardCards") or [])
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
    print(f"\n[decision] ===== PROMPT =====\n{prompt}\n==================", flush=True)
    try:
        resp = await _client.messages.create(
            model=DECISION_MODEL,
            max_tokens=256,
            messages=[{"role": "user", "content": prompt}],
        )
        raw = resp.content[0].text.strip()
        print(f"[decision] raw response: {repr(raw)}", flush=True)
        # Extract first JSON object from response (handles markdown fences and extra text)
        match = re.search(r'\{.*\}', raw, re.DOTALL)
        if not match:
            raise ValueError(f"No JSON object found in response: {repr(raw)}")
        clean = match.group(0)
        print(f"[decision] cleaned: {repr(clean)}", flush=True)
        decision = json.loads(clean)
        # 校验 raise amount
        if decision.get("action") == "raise":
            min_raise = state.get("minRaise", 0)
            decision["amount"] = max(decision.get("amount", min_raise), min_raise)
        return decision
    except Exception as e:
        print(f"[decision] ERROR: {e}\n{traceback.format_exc()}", flush=True)
        if state.get("callAmount", 0) == 0:
            return {"action": "check", "reason": f"LLM 解析失败：{e}"}
        else:
            return {"action": "fold", "reason": f"LLM 解析失败：{e}"}
