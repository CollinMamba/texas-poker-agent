import re
import json
from typing import Optional
from anthropic import AsyncAnthropic
from config import INTENT_MODEL

_client = AsyncAnthropic()

# ─── 第一级：关键词匹配 ────────────────────────────────────────────────

def keyword_parse(text: str) -> Optional[dict]:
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
            model=INTENT_MODEL,
            max_tokens=128,
            system=_SYSTEM_PROMPT,
            messages=context_msgs,
        )
        raw = resp.content[0].text.strip()
        match = re.search(r'\{.*\}', raw, re.DOTALL)
        if not match:
            return {"action": "unknown"}
        return json.loads(match.group(0))
    except Exception:
        return {"action": "unknown"}


async def parse_intent(text: str, history: list[dict]) -> dict:
    """主入口：先关键词，后 LLM"""
    result = keyword_parse(text)
    if result is not None:
        return result
    return await llm_parse(text, history)
