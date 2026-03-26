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
                    players = state.get("players") or []
                    my_player = next((p for p in players if p.get("seatNo") == session.my_seat), {})
                    stack = my_player.get("stack", 0)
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
    last_acted_seat_turn = None  # (actionSeat, street) — avoid retrying same turn after failure
    while session.active and session.mode == "autonomous":
        try:
            state = await get_state(session.token, session.table_id)

            seat_turn_key = (state.get("actionSeat"), state.get("street")) if state else None
            # 轮到别人时重置，确保轮回来时能再次决策
            if state and state.get("actionSeat") != session.my_seat:
                last_acted_seat_turn = None
            if state and state.get("actionSeat") == session.my_seat and seat_turn_key != last_acted_seat_turn:
                # Extract player-specific fields from players[] (they are NOT top-level)
                players = state.get("players") or []
                my_player = next((p for p in players if p.get("seatNo") == session.my_seat), {})
                hole_cards = (my_player.get("holeCards") or "").split() if my_player.get("holeCards") else []
                my_stack = my_player.get("stack", 0)
                my_current_bet = my_player.get("currentBet", 0)

                # Enrich state with extracted fields so build_decision_prompt can read them
                state["holeCards"] = hole_cards
                state["myStack"] = my_stack
                state["myCurrentBet"] = my_current_bet
                state["activeOpponents"] = sum(
                    1 for p in players
                    if not p.get("folded") and p.get("seatNo") != session.my_seat
                )

                board_cards = state.get("boardCards") or []
                hand_strength = best_five_strength(hole_cards, board_cards)
                print(
                    f"[loop] street={state.get('street')} "
                    f"hole={hole_cards} board={board_cards} "
                    f"strength={hand_strength['label']}({hand_strength['rank']}/9) "
                    f"stack={my_stack} call={state.get('callAmount')} pot={state.get('pot')}",
                    flush=True
                )

                decision = await get_decision(session, state, hand_strength)
                action = decision.get("action", "fold")
                reason = decision.get("reason", "")

                # 执行动作
                call_amount = state.get("callAmount", 0)
                min_raise = state.get("minRaise", 0)
                # 兜底1：can_check 时不允许 fold，改为 check
                if action == "fold" and call_amount == 0:
                    action = "check"
                    reason = reason + "（无需跟注，改为过牌）"
                # 兜底2：allin/raise 但筹码不够完成合法加注，改为 call
                elif action in ("allin", "raise") and my_stack < min_raise:
                    action = "call"
                    reason = reason + "（筹码不足最小加注，改为跟注）"

                success = False
                if action == "fold":
                    success = await fold(session.token, session.table_id)
                elif action == "call":
                    success = await call(session.token, session.table_id)
                elif action == "check":
                    success = await check(session.token, session.table_id)
                elif action in ("raise", "allin"):
                    amount = decision.get("amount", my_stack)
                    success = await raise_(session.token, session.table_id, amount)
                    if not success:
                        # 加注被后端拒绝，兜底改为 call，避免死循环
                        print(f"[loop] raise({amount}) rejected, falling back to call", flush=True)
                        action = "call"
                        reason = reason + "（加注失败，改为跟注）"
                        success = await call(session.token, session.table_id)

                # 无论成功与否都标记本轮已处理，避免同一轮无限重试
                last_acted_seat_turn = seat_turn_key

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
                else:
                    print(f"[loop] action={action} failed after fallback", flush=True)

        except TokenExpiredError:
            await _push(session, "warning", "Token 已过期，请重新登录。托管已停止。")
            session.active = False
            session.mode = "idle"
            return
        except Exception:
            pass

        await asyncio.sleep(2)
