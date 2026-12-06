"""档架不相邻盒抽样的核心领域逻辑（仅用标准库，便于独立测试）。

模型
----
单个档架有 ``n`` 个盒，按摆放顺序编号为位置 ``1..n``（位置即数组下标 +1）。
一次抽查给定盒数 ``k``，合法样本是一个 ``k`` 元位置子集，且任意两个被选位置
都不相邻（``|x_i - x_j| >= 2``）。

关键双射
~~~~~~~~
把不相邻组合 ``x_1 < ... < x_k``（``x_{j+1} >= x_j + 2``）映射为普通组合::

    y_j = x_j - (j - 1)          # j 从 1 开始

则 ``1 <= y_1 < ... < y_k <= n - k + 1``，是 ``[1, n-k+1]`` 的一个普通
``k`` 元组合；逆映射 ``x_j = y_j + (j - 1)``。因此在 ``[1, n-k+1]`` 上
均匀抽一个普通 ``k`` 组合，再逆映射，就得到所有合法组合上的等概率抽样。

合法组合总数为 ``C(n-k+1, k)``。
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Sequence

MAX_BOXES = 100
MAX_BOX_NO_LEN = 64


class SamplingError(Exception):
    """业务规则校验失败；携带机器可读 code 与附加字段。"""

    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 422,
        **extra: Any,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra


# ---------------------------------------------------------------------------
# 盒号规范化与底册校验
# ---------------------------------------------------------------------------

def coerce_box_no(value: Any, *, index: int | None = None) -> str:
    """把 JSON 中可能出现的字符串/整数盒号规范化为非空字符串。"""
    where = f"第 {index} 个盒号" if index is not None else "盒号"
    if isinstance(value, bool):  # bool 是 int 的子类，先排除
        raise SamplingError(
            "INVALID_BOX_NO", f"{where}不能是布尔值",
            received=str(value),
        )
    if isinstance(value, int):
        text = str(value)
    elif isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer():
            raise SamplingError(
                "INVALID_BOX_NO", f"{where}若是数字必须是整数",
                received=repr(value),
            )
        text = str(int(value))
    elif isinstance(value, str):
        text = value.strip()
    else:
        raise SamplingError(
            "INVALID_BOX_NO", f"{where}必须是字符串或整数",
            received_type=type(value).__name__,
        )
    if not text:
        raise SamplingError("EMPTY_BOX_NO", f"{where}为空")
    if len(text) > MAX_BOX_NO_LEN:
        raise SamplingError(
            "BOX_NO_TOO_LONG",
            f"{where}长度超过 {MAX_BOX_NO_LEN} 个字符",
            box_no=text,
        )
    return text


def coerce_box_list(value: Any) -> list[str]:
    """接受 ``["A", 1]`` 或 ``[{"box_no": "A"}, ...]`` 形式的有序盒号列表。"""
    if not isinstance(value, list):
        raise SamplingError(
            "INVALID_ROSTER", "box_numbers 必须是按摆放顺序排列的盒号数组",
            received_type=type(value).__name__,
        )
    if len(value) == 0:
        raise SamplingError(
            "EMPTY_ROSTER", "盒号列表不能为空：单个档架至少需要 1 个盒",
        )
    if len(value) > MAX_BOXES:
        raise SamplingError(
            "TOO_MANY_BOXES",
            f"单个档架最多接收 {MAX_BOXES} 盒，本次提交 {len(value)} 盒",
            max_boxes=MAX_BOXES,
            received_count=len(value),
        )
    boxes: list[str] = []
    for idx, item in enumerate(value, start=1):
        if isinstance(item, dict):
            picked = None
            for key in ("box_no", "boxNumber", "box_nos", "no", "number", "id"):
                if key in item and item[key] is not None:
                    picked = item[key]
                    break
            if picked is None:
                raise SamplingError(
                    "INVALID_BOX_NO",
                    f"第 {idx} 个盒号对象缺少 box_no 字段",
                    index=idx,
                )
            boxes.append(coerce_box_no(picked, index=idx))
        else:
            boxes.append(coerce_box_no(item, index=idx))
    return boxes


def validate_k(n: int, k: Any) -> int:
    if isinstance(k, bool) or not isinstance(k, int):
        raise SamplingError(
            "INVALID_K", "抽取盒数 k 必须是整数",
            received_type=type(k).__name__,
        )
    if k < 1:
        raise SamplingError(
            "INVALID_K", "抽取盒数 k 必须 >= 1", k=k,
        )
    max_feasible = (n + 1) // 2  # 长度 n 的路径上最大独立集大小
    if k > max_feasible:
        raise SamplingError(
            "NO_VALID_COMBINATION",
            f"架上共 {n} 盒，不含相邻盒的组合最多只能抽 {max_feasible} 盒；"
            f"给定 k={k} 时不存在任何合法组合",
            n=n,
            k=k,
            max_feasible_k=max_feasible,
        )
    return k


# ---------------------------------------------------------------------------
# 组合计数与精确入样概率
# ---------------------------------------------------------------------------

def count_no_adjacent(length: int, k: int) -> int:
    """长度为 ``length`` 的位置序列中，选 ``k`` 个互不相邻位置的组合数。

    经典公式 ``C(length - k + 1, k)``；非法参数返回 0。
    """
    if length < 0 or k < 0:
        return 0
    if k == 0:
        return 1
    if k > length:
        return 0
    return math.comb(length - k + 1, k)


def count_combinations_containing(n: int, k: int, position: int) -> int:
    """包含指定位置（1-based）的合法 k 组合数量（精确大整数）。"""
    if not (1 <= position <= n):
        raise ValueError(f"position {position} 超出 1..{n}")
    # 与 position 至少隔一个位置：左侧可用段为 1..position-2，右侧为 position+2..n
    left_len = max(0, position - 2)
    right_len = max(0, n - position - 1)
    total = 0
    for left_pick in range(k):  # 左侧选 left_pick 个，右侧选 k-1-left_pick 个
        right_pick = k - 1 - left_pick
        total += (
            count_no_adjacent(left_len, left_pick)
            * count_no_adjacent(right_len, right_pick)
        )
    return total


def max_sample_size_containing(n: int, position: int) -> int:
    """包含 ``position`` 的最大合法样本量（判断该盒是否“永远抽不到”）。"""
    left_len = max(0, position - 2)
    right_len = max(0, n - position - 1)
    return 1 + (left_len + 1) // 2 + (right_len + 1) // 2


def build_probabilities(box_numbers: Sequence[str], k: int) -> tuple[list[dict[str, Any]], int]:
    """返回每盒的精确入样概率列表与合法组合总数。

    每个元素含 ``position``（1-based 摆放位）、``box_no``、
    ``fraction``（Fraction）、``numerator``/``denominator``（约分后）、
    ``probability``（float，仅供展示）与 ``inclusion_probability``（"p/q" 字符串）。
    """
    n = len(box_numbers)
    total = count_no_adjacent(n, k)
    if total <= 0:  # 理论上 validate_k 已拦截，这里双保险
        max_feasible = (n + 1) // 2
        raise SamplingError(
            "NO_VALID_COMBINATION",
            f"k={k} 对 n={n} 不存在不含相邻盒的组合（最大可抽 {max_feasible} 盒）",
            n=n, k=k, max_feasible_k=max_feasible,
        )
    rows: list[dict[str, Any]] = []
    for position, box_no in enumerate(box_numbers, start=1):
        containing = count_combinations_containing(n, k, position)
        frac = Fraction(containing, total)
        rows.append(
            {
                "position": position,
                "box_no": box_no,
                "containing_combinations": containing,
                "total_combinations": total,
                "fraction": frac,
                "numerator": frac.numerator,
                "denominator": frac.denominator,
                "probability": float(frac),
                "inclusion_probability": _fraction_text(frac),
                "ht_weight": _fraction_text(Fraction(frac.denominator, frac.numerator))
                if frac.numerator > 0
                else None,
            }
        )
    return rows, total


def _fraction_text(frac: Fraction) -> str:
    if frac.denominator == 1:
        return str(frac.numerator)
    return f"{frac.numerator}/{frac.denominator}"


def find_unsamplable(
    box_numbers: Sequence[str], k: int
) -> list[dict[str, Any]]:
    """找出在给定 k 下入样概率严格为 0 的盒（永远抽不到）。"""
    rows, _ = build_probabilities(box_numbers, k)
    dead: list[dict[str, Any]] = []
    for row in rows:
        if row["fraction"] == 0:
            dead.append(
                {
                    "position": row["position"],
                    "box_no": row["box_no"],
                    "max_sample_size": max_sample_size_containing(
                        len(box_numbers), row["position"]
                    ),
                }
            )
    return dead


# ---------------------------------------------------------------------------
# 等概率抽样
# ---------------------------------------------------------------------------

def make_rng(seed: int | str | bytes | None) -> random.Random:
    if seed is None:
        return random.Random()  # 系统熵
    return random.Random(seed)


def draw_positions(n: int, k: int, rng: random.Random) -> list[int]:
    """均匀抽取一组互不相邻位置（1-based，升序）。

    通过上述双射在 ``k`` 元普通组合上做 ``rng.sample``；
    因为 ``n <= 100``，映射域 ``n-k+1 <= 100``，无需枚举天文数字的组合数。
    """
    transformed_size = n - k + 1  # y 的取值上界 m
    ys = sorted(rng.sample(range(1, transformed_size + 1), k))
    positions = [y + offset for offset, y in enumerate(ys)]
    # 不变量自检（开销极小）
    assert len(positions) == k
    assert all(1 <= p <= n for p in positions)
    assert all(b - a >= 2 for a, b in zip(positions, positions[1:]))
    return positions


def draw_sample(
    box_numbers: Sequence[str],
    k: int,
    seed: int | str | None = None,
) -> dict[str, Any]:
    """完成一次完整抽单：校验 -> 概率 -> 等概率抽组。"""
    n = len(box_numbers)
    validate_k(n, k)
    prob_rows, total = build_probabilities(box_numbers, k)
    dead = [r for r in prob_rows if r["fraction"] == 0]
    if dead:
        # 由服务层转换为 SamplingError；这里也直接给出结构化结果
        details = [
            {"position": r["position"], "box_no": r["box_no"]} for r in dead
        ]
        raise SamplingError(
            "UNSAMPLABLE_BOXES",
            f"给定 k={k} 时，{len(details)} 个盒在所有不含相邻盒的组合中"
            f"入样概率为 0（永远抽不到），已退回："
            + "、".join(f"第{d['position']}位《{d['box_no']}》" for d in details),
            unsamplable_boxes=[d["box_no"] for d in details],
            unsamplable_positions=[d["position"] for d in details],
            unsamplable=details,
            max_feasible_k=(n + 1) // 2,
        )
    rng = make_rng(seed)
    positions = draw_positions(n, k, rng)
    sampled_boxes = [box_numbers[p - 1] for p in positions]
    return {
        "n": n,
        "k": k,
        "total_combinations": total,
        "probability_rows": prob_rows,
        "sampled_positions": positions,
        "sampled_boxes": sampled_boxes,
        "seed": None if seed is None else str(seed),
    }


# ---------------------------------------------------------------------------
# Horvitz-Thompson 回推整架错录率（支持底册同号盒）
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class ObservationInput:
    """一条审计观测的规范化结果：盒号 + 可选位置 + 实测值（Fraction）。"""

    box_no: str
    value: Fraction
    position: int | None = None
    index: int = 0  # 在请求中的序号（1-based），便于报错定位


def plan_observation_matching(
    observations: Sequence[ObservationInput],
    *,
    sampled_positions: Sequence[int],
    sampled_boxes: Sequence[str],
    order_no: str,
) -> dict[str, Any]:
    """校验观测并按“原单抽中位置”规划匹配，兼容底册中的同号盒。

    规则：
    * 盒号必须属于原单抽中集合；
    * 带位置的观测：位置必须是原单抽中位置，且该位置原单盒号必须与观测盒号一致；
    * 同一抽中位置最多一条观测（按位置判重，而非按盒号判重）；
    * 每个抽中位置恰好对应一条观测：观测总数必须等于抽中数，
      且每个盒号的观测条数不得超过原单中该盒号被抽中的次数；
    * 只填盒号的观测可以在该盒号的多个抽中位置之间任意匹配，
      形成“合法配法”集合，交由 :func:`compute_ht_estimate` 求解；
      候选位置唯一时（普通盒号，或同号盒只剩一个空位）直接自动固定。

    返回固定分配（位置 → 观测）与按盒号分组的待匹配（盒号 → 候选位置/观测）；
    ``ambiguous_groups`` 中只保留存在两种及以上合法配法的同号盒分组。
    """
    sampled_positions = list(sampled_positions)
    sampled_boxes = list(sampled_boxes)
    box_at_position: dict[int, str] = dict(zip(sampled_positions, sampled_boxes))
    positions_by_box: dict[str, list[int]] = {}
    for pos, box_no in box_at_position.items():
        positions_by_box.setdefault(box_no, []).append(pos)
    for positions in positions_by_box.values():
        positions.sort()
    sampled_box_set = set(sampled_boxes)

    fixed: dict[int, ObservationInput] = {}
    pinned_by_box: dict[str, list[ObservationInput]] = {}
    unpinned_by_box: dict[str, list[ObservationInput]] = {}

    for obs in observations:
        box_no = obs.box_no
        if box_no not in sampled_box_set:
            raise SamplingError(
                "BOX_NOT_IN_SAMPLE",
                f"盒《{box_no}》不在抽查单 {order_no} 的抽中集合中，"
                f"HT 估计只需对抽中盒录入实测结果",
                order_no=order_no,
                sampled_boxes=sampled_boxes,
                sampled_positions=sampled_positions,
                box_no=box_no,
            )
        if obs.position is not None:
            position = obs.position
            if position not in box_at_position:
                raise SamplingError(
                    "OBSERVATION_POSITION_NOT_SAMPLED",
                    f"盒《{box_no}》填报的位置 {position} 不在抽查单 {order_no} "
                    f"的抽中位置 {sampled_positions} 中",
                    order_no=order_no,
                    box_no=box_no,
                    position=position,
                    sampled_positions=sampled_positions,
                )
            if box_at_position[position] != box_no:
                raise SamplingError(
                    "OBSERVATION_POSITION_BOX_MISMATCH",
                    f"位置 {position} 在抽查单 {order_no} 上的盒号是"
                    f"《{box_at_position[position]}》，与观测填报的盒号《{box_no}》不符；"
                    f"位置与盒号须与原单一致",
                    order_no=order_no,
                    position=position,
                    expected_box_no=box_at_position[position],
                    received_box_no=box_no,
                )
            if position in fixed:
                prior = fixed[position]
                raise SamplingError(
                    "DUPLICATE_OBSERVATION",
                    f"抽中位置 {position}（盒《{box_no}》）的实测结果重复提交"
                    + (f"（第 {prior.index} 条与第 {obs.index} 条观测）" if prior else ""),
                    box_no=box_no,
                    position=position,
                )
            fixed[position] = obs
            pinned_by_box.setdefault(box_no, []).append(obs)
        else:
            unpinned_by_box.setdefault(box_no, []).append(obs)

    # 每个盒号的观测条数不能超过原单中该盒号的抽中次数
    overloaded: list[dict[str, Any]] = []
    for box_no, group in positions_by_box.items():
        given = len(pinned_by_box.get(box_no, [])) + len(unpinned_by_box.get(box_no, []))
        if given > len(group):
            overloaded.append(
                {
                    "box_no": box_no,
                    "observations": given,
                    "sampled_positions": list(group),
                    "max_allowed": len(group),
                }
            )
    if overloaded:
        raise SamplingError(
            "OBSERVATION_BOX_OVERLOADED",
            "同号盒的观测条数超过其在原单中的抽中次数："
            + "；".join(
                f"《{d['box_no']}》填报 {d['observations']} 条，"
                f"原单仅在位置 {d['sampled_positions']} 抽中 {d['max_allowed']} 次"
                for d in overloaded
            ),
            order_no=order_no,
            overloaded=overloaded,
        )

    # 总数必须配平：每个抽中位置恰好一条观测
    if len(observations) != len(sampled_positions):
        counts = [
            {
                "box_no": box_no,
                "sampled_positions": list(group),
                "observations": len(pinned_by_box.get(box_no, []))
                + len(unpinned_by_box.get(box_no, [])),
            }
            for box_no, group in positions_by_box.items()
        ]
        raise SamplingError(
            "MISSING_AUDIT_OBSERVATIONS",
            f"Horvitz-Thompson 估计需要每个抽中位置恰好一条观测："
            f"原单抽中 {len(sampled_positions)} 个位置，本次仅收到 "
            f"{len(observations)} 条观测，请补齐或核对同号盒的位置填报",
            order_no=order_no,
            expected_observations=len(sampled_positions),
            received_observations=len(observations),
            sampled_positions=sampled_positions,
            sampled_boxes=sampled_boxes,
            observation_counts=counts,
        )

    # 只填盒号但候选位置唯一（普通盒号，或同号盒的空位已被带位置观测占得只剩一个）
    # 的观测直接固定到该位置；只有真正存在多种合法配法的同号盒才进入 ambiguous_groups。
    ambiguous_groups: list[dict[str, Any]] = []
    for box_no, group in positions_by_box.items():
        unpinned = list(unpinned_by_box.get(box_no, []))
        if not unpinned:
            continue
        free_positions = [pos for pos in group if pos not in fixed]
        if len(free_positions) == 1:
            # 配平校验已保证此时 unpinned 恰为 1 条
            fixed[free_positions[0]] = unpinned[0]
            continue
        ambiguous_groups.append(
            {
                "box_no": box_no,
                "candidate_positions": list(group),
                "free_positions": free_positions,
                "pinned_positions": [pos for pos in group if pos in fixed],
                "observations": unpinned,
            }
        )
    ambiguous_groups.sort(key=lambda g: g["box_no"])
    return {
        "fixed": fixed,
        "ambiguous_groups": ambiguous_groups,
        "positions_by_box": positions_by_box,
    }


def _weighted_row(position: int, box_no: str, value: Fraction, p: Fraction) -> dict[str, Any]:
    contribution = value / p
    return {
        "position": position,
        "box_no": box_no,
        "value": _fraction_text(value),
        "inclusion_probability": _fraction_text(p),
        "weighted_contribution": _fraction_text(contribution),
        "weighted_contribution_float": float(contribution),
    }


def compute_ht_estimate(
    plan: dict[str, Any],
    *,
    probability_by_position: dict[int, Fraction],
    n: int,
) -> dict[str, Any]:
    """按匹配计划计算 HT 估计；同号盒未填位置时给出精确可达上下界。

    对每个同号盒分组，未填位置的观测可在该盒号空闲抽中位置之间任意一一配对。
    由重排不等式（HT 权重 1/p 随 p 递减）：实测值升序配概率升序取得和的下界、
    实测值降序配概率升序取得上界；因此无需枚举阶乘量级的配法即可得到精确上下界，
    且两个界都分别可由某个合法配法达到。
    """
    fixed: dict[int, ObservationInput] = plan["fixed"]
    groups: list[dict[str, Any]] = plan["ambiguous_groups"]

    total_min = Fraction(0, 1)
    total_max = Fraction(0, 1)
    weighted_fixed: list[dict[str, Any]] = []
    for position, obs in sorted(fixed.items()):
        p = probability_by_position[position]
        total_min += obs.value / p
        total_max += obs.value / p
        weighted_fixed.append(_weighted_row(position, obs.box_no, obs.value, p))

    ambiguities: list[dict[str, Any]] = []
    weighted_min = list(weighted_fixed)
    weighted_max = list(weighted_fixed)
    canonical_extra: list[dict[str, Any]] = []
    is_unique = not groups

    for group in groups:
        box_no = group["box_no"]
        free_positions: list[int] = list(group["free_positions"])
        observations: list[ObservationInput] = list(group["observations"])
        # 配平校验已在 plan 阶段保证二者等长
        m = len(free_positions)
        probs = [(pos, probability_by_position[pos]) for pos in free_positions]
        values = [obs.value for obs in observations]

        # 重排不等式：权重 1/p 随 p 递减。
        # 最小值 = 小值配小概率（大权重）；最大值 = 大值配小概率（大权重）。
        probs_asc = sorted(probs, key=lambda item: item[1])
        values_asc = sorted(values)
        values_desc = list(reversed(values_asc))
        min_pairs = list(zip(values_asc, probs_asc))
        max_pairs = list(zip(values_desc, probs_asc))

        group_min = sum((value / p for value, (_, p) in min_pairs), Fraction(0, 1))
        group_max = sum((value / p for value, (_, p) in max_pairs), Fraction(0, 1))
        total_min += group_min
        total_max += group_max

        for value, (position, p) in min_pairs:
            weighted_min.append(_weighted_row(position, box_no, value, p))
        for value, (position, p) in max_pairs:
            weighted_max.append(_weighted_row(position, box_no, value, p))

        # 规范配法：观测按请求顺序、空闲位置按升序一一配对（单值场景直接采用）
        for obs, position in zip(observations, free_positions):
            p = probability_by_position[position]
            canonical_extra.append(_weighted_row(position, box_no, obs.value, p))

        matchings = math.factorial(m)
        same_values = len(set(values)) <= 1 or group_min == group_max
        ambiguities.append(
            {
                "box_no": box_no,
                "candidate_positions": list(group["candidate_positions"]),
                "pinned_positions": list(group["pinned_positions"]),
                "positions_to_fill": list(free_positions),
                "observations_to_match": m,
                "legal_matchings": str(matchings),
                "invariant": bool(same_values),
                "group_min": _fraction_text(group_min),
                "group_max": _fraction_text(group_max),
            }
        )

    weighted_min.sort(key=lambda row: row["position"])
    weighted_max.sort(key=lambda row: row["position"])

    if total_min == total_max:
        # 所有合法配法得到同一估计值：按原格式返回单值
        if is_unique:
            matching = "unique"
            weighted = weighted_fixed
        else:
            matching = "invariant"
            weighted = sorted(weighted_fixed + canonical_extra, key=lambda row: row["position"])
        rate = total_min / n
        return {
            "estimator": "Horvitz-Thompson",
            "matching": matching,
            "estimated_total": _fraction_text(total_min),
            "estimated_total_float": float(total_min),
            "shelf_size_n": n,
            "estimated_rate": _fraction_text(rate),
            "estimated_rate_float": float(rate),
            "weighted": weighted,
            "ambiguous_boxes": ambiguities,
        }

    # 配法不同结果不同：返回精确可达上下界，并指出需要补位置的同号盒
    rate_min = total_min / n
    rate_max = total_max / n
    return {
        "estimator": "Horvitz-Thompson",
        "matching": "bounded",
        "estimated_total_min": _fraction_text(total_min),
        "estimated_total_min_float": float(total_min),
        "estimated_total_max": _fraction_text(total_max),
        "estimated_total_max_float": float(total_max),
        "shelf_size_n": n,
        "estimated_rate_min": _fraction_text(rate_min),
        "estimated_rate_min_float": float(rate_min),
        "estimated_rate_max": _fraction_text(rate_max),
        "estimated_rate_max_float": float(rate_max),
        "weighted_min": weighted_min,
        "weighted_max": weighted_max,
        "ambiguous_boxes": ambiguities,
        "resolution_hint": (
            "存在同号盒只填了盒号、未填抽中位置；不同合法配法得到不同估计值。"
            "请按 ambiguous_boxes[].positions_to_fill 为相应观测补填 position 后重试。"
        ),
    }
