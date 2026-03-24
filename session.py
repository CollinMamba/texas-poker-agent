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
    memory: list = field(default_factory=list)   # 最近 10 条对话记录
    hand_log: list = field(default_factory=list)  # 本手牌动作记录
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
