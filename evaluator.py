from itertools import combinations
from collections import Counter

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
