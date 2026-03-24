import json
import asyncio
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from session import AgentSession, get_session, set_session
from intent import parse_intent
from loops import rule_loop, autonomous_loop

app = FastAPI(title="Texas Poker Agent Service")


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

            # 更新或创建 session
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
            "type": "reply",
            "content": content,
            "status": {
                "mode": session.mode,
                "active": session.active,
                "rule": session.rule,
                "style": session.style_description,
            }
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
