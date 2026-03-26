import httpx
from typing import Optional
from config import TP_API_BASE


class TokenExpiredError(Exception):
    pass


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
    }


async def get_state(token: str, table_id: str) -> Optional[dict]:
    """
    获取当前手牌状态。
    返回包含 actionSeat, holeCards, boardCards, pot, callAmount,
    myStack, minRaise, street, dealerSeat 等字段的 dict。
    """
    url = f"{TP_API_BASE}/api/v1/games/{table_id}/state"
    async with httpx.AsyncClient(timeout=5.0) as client:
        for attempt in range(3):
            try:
                resp = await client.get(url, headers=_headers(token))
                if resp.status_code == 401:
                    raise TokenExpiredError("Token expired")
                if resp.status_code == 200:
                    body = resp.json()
                    # ApiResponse wrapper: unwrap if present
                    if isinstance(body, dict) and "data" in body:
                        return body["data"]
                    return body
                return None
            except TokenExpiredError:
                raise
            except Exception:
                if attempt == 2:
                    return None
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
    url = f"{TP_API_BASE}/api/v1/games/{table_id}/action"
    async with httpx.AsyncClient(timeout=5.0) as client:
        for attempt in range(3):
            try:
                resp = await client.post(url, json=body, headers=_headers(token))
                if resp.status_code == 401:
                    raise TokenExpiredError("Token expired")
                if resp.status_code in (200, 204):
                    return True
                if resp.status_code == 409:
                    # 不是我的回合，忽略
                    return False
                # Log unexpected errors so we can diagnose silent failures
                print(f"[skills] action failed status={resp.status_code} body={resp.text[:200]}", flush=True)
                return False
            except TokenExpiredError:
                raise
            except Exception as e:
                print(f"[skills] action exception attempt={attempt}: {e}", flush=True)
                if attempt == 2:
                    return False
    return False
