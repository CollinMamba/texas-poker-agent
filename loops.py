import asyncio
import json
from skills import get_state, fold, call, check, raise_, TokenExpiredError
from session import AgentSession
from evaluator import best_five_strength
from decision import get_decision


async def _push(session: AgentSession, msg_type: str, content: str, action: str = None):
    """向前端 WebSocket 推送消息"""
    if session.ws is None:
        return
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
                        await _push(session, "action", "已帮你 check（无需跟注）", action="check")
                    else:
                        await fold(session.token, session.table_id)
                        await _push(session, "action", f"已帮你 fold（需跟注 {call_amount}）", action="fold")

                elif session.rule == "always_call":
                    await call(session.token, session.table_id)
                    await _push(session, "action", f"已帮你 call {call_amount}", action="call")

                elif session.rule == "allin":
                    stack = state.get("myStack", 0)
                    await raise_(session.token, session.table_id, stack)
                    await _push(session, "action", f"已帮你 allin {stack}", action="allin")

        except TokenExpiredError:
            await _push(session, "warning", "Token 已过期，请重新登录。托管已停止。")
            session.active = False
            session.mode = "idle"
            return
        except Exception:
            pass  # 网络抖动，继续下次轮询

        await asyncio.sleep(2)


async def autonomous_loop(session: AgentSession) -> None:
    """
    自主 AI 托管主循环：轮到我时调用 Claude Haiku 决策。
    """
    while session.active and session.mode == "autonomous":
        try:
            state = await get_state(session.token, session.table_id)

            if state and state.get("actionSeat") == session.my_seat:
                hole_cards = state.get("holeCards") or []
                board_cards = state.get("boardCards") or []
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
