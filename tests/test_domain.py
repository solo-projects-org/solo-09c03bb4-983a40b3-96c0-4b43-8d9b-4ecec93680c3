"""核心组合数学的穷举对照与不变量测试（不依赖 FastAPI）。"""

from __future__ import annotations

import itertools
import random
from fractions import Fraction

import pytest

from app.domain import (
    MAX_BOXES,
    ObservationInput,
    SamplingError,
    build_probabilities,
    compute_ht_estimate,
    count_combinations_containing,
    count_no_adjacent,
    draw_positions,
    draw_sample,
    find_unsamplable,
    max_sample_size_containing,
    plan_observation_matching,
    validate_k,
)


def all_legal_combinations(n: int, k: int) -> list[tuple[int, ...]]:
    out = []
    for combo in itertools.combinations(range(1, n + 1), k):
        if all(b - a >= 2 for a, b in zip(combo, combo[1:])):
            out.append(combo)
    return out


@pytest.mark.parametrize("n", range(1, 10))
@pytest.mark.parametrize("k", range(1, 10))
def test_count_matches_exhaustive_enumeration(n, k):
    expected = all_legal_combinations(n, k)
    assert count_no_adjacent(n, k) == len(expected)
    assert count_no_adjacent(n, k) == (
        __import__("math").comb(n - k + 1, k) if k <= (n + 1) // 2 else 0
    )


@pytest.mark.parametrize(
    "n,k",
    [(n, k) for n in range(1, 9) for k in range(1, (n + 1) // 2 + 1)],
)
def test_probabilities_match_enumeration(n, k):
    boxes = [f"B{i:02d}" for i in range(1, n + 1)]
    rows, total = build_probabilities(boxes, k)
    legal = all_legal_combinations(n, k)
    assert total == len(legal)
    assert len(rows) == n

    for pos, row in enumerate(rows, start=1):
        hits = sum(1 for combo in legal if pos in combo)
        assert row["containing_combinations"] == hits
        assert row["numerator"] == Fraction(hits, len(legal)).numerator
        assert row["denominator"] == Fraction(hits, len(legal)).denominator
        assert row["probability"] == pytest.approx(hits / len(legal))

    # 边际概率之和恒等于 k（每个组合恰好 k 个盒）
    assert sum(Fraction(r["numerator"], r["denominator"]) for r in rows) == k


def test_known_case_n4_k2():
    boxes = ["甲", "乙", "丙", "丁"]
    rows, total = build_probabilities(boxes, 2)
    assert total == 3  # {1,3},{1,4},{2,4}
    assert [r["inclusion_probability"] for r in rows] == [
        "2/3", "1/3", "1/3", "2/3"
    ]
    assert [r["box_no"] for r in rows] == boxes


def test_unsamplable_n3_k2_points_middle_box():
    boxes = ["盒A", "盒B", "盒C"]
    assert find_unsamplable(boxes, 2) == [
        {"position": 2, "box_no": "盒B", "max_sample_size": 1}
    ]
    with pytest.raises(SamplingError) as ei:
        draw_sample(boxes, 2, seed=1)
    assert ei.value.code == "UNSAMPLABLE_BOXES"
    assert ei.value.extra["unsamplable_boxes"] == ["盒B"]
    assert ei.value.extra["unsamplable_positions"] == [2]


def test_unsamplable_n5_k3_points_positions_2_and_4():
    boxes = ["A", "B", "C", "D", "E"]
    dead = find_unsamplable(boxes, 3)
    assert [d["position"] for d in dead] == [2, 4]
    assert [d["box_no"] for d in dead] == ["B", "D"]
    # 唯一合法组合是 {1,3,5}
    rows, total = build_probabilities(boxes, 3)
    assert total == 1
    assert [r["inclusion_probability"] for r in rows] == [
        "1", "0", "1", "0", "1"
    ]


def test_single_box():
    rows, total = build_probabilities(["唯一盒"], 1)
    assert total == 1
    assert rows[0]["inclusion_probability"] == "1"
    assert draw_sample(["唯一盒"], 1, seed=1)["sampled_boxes"] == ["唯一盒"]


def test_validate_k_bounds():
    assert validate_k(100, 50) == 50
    with pytest.raises(SamplingError) as ei:
        validate_k(3, 3)
    assert ei.value.code == "NO_VALID_COMBINATION"
    assert ei.value.extra["max_feasible_k"] == 2
    with pytest.raises(SamplingError):
        validate_k(4, 0)
    with pytest.raises(SamplingError):
        validate_k(4, "2")  # type: ignore[arg-type]


def test_draw_is_legal_and_seed_reproducible():
    n, k = 12, 4
    rng1 = random.Random(20261206)
    p1 = draw_positions(n, k, rng1)
    rng2 = random.Random(20261206)
    p2 = draw_positions(n, k, rng2)
    assert p1 == p2
    assert p1 == sorted(p1)
    assert all(b - a >= 2 for a, b in zip(p1, p1[1:]))
    assert all(1 <= p <= n for p in p1)


def test_draw_distribution_is_uniform_over_all_combos():
    n, k = 6, 3
    legal = set(all_legal_combinations(n, k))  # 4 组
    counts = {c: 0 for c in legal}
    rng = random.Random(424242)
    trials = 40000
    for _ in range(trials):
        combo = tuple(draw_positions(n, k, rng))
        assert combo in counts
        counts[combo] += 1
    expected = trials / len(legal)
    for combo, c in counts.items():
        # 蒙特卡洛容差：±5 个标准差左右
        assert abs(c - expected) < 4.5 * math_sqrt(expected)
    assert sum(counts.values()) == trials


def math_sqrt(x: float) -> float:
    import math

    return math.sqrt(x)


def test_large_n100_k50_exact_counts_and_draw():
    boxes = [f"X{i}" for i in range(1, MAX_BOXES + 1)]
    k = 50
    rows, total = build_probabilities(boxes, k)
    assert total == __import__("math").comb(51, 50) == 51  # C(n-k+1,k)=C(51,50)
    assert sum(Fraction(r["numerator"], r["denominator"]) for r in rows) == k
    sample = draw_sample(boxes, k, seed=99)
    assert len(sample["sampled_positions"]) == 50
    assert all(b - a >= 2 for a, b in zip(
        sample["sampled_positions"], sample["sampled_positions"][1:]
    ))
    assert not find_unsamplable(boxes, k)


def test_count_containing_identity():
    # 所有位置的 containing 计数之和 = k * T（每个组合贡献 k 个含盒关系）
    n, k = 8, 3
    _, total = build_probabilities(list(range(n)), k)
    assert sum(count_combinations_containing(n, k, p) for p in range(1, n + 1)) == k * total
    for p in range(1, n + 1):
        assert max_sample_size_containing(n, p) >= 1


# ---------------------------------------------------------------------------
# 同号盒 HT 估计：匹配规划与精确上下界（对穷举配法）
# ---------------------------------------------------------------------------

# n=6,k=3 的 4 个合法组合：{1,3,5},{1,3,6},{1,4,6},{2,4,6}
# 底册 ["A","B","DUP","C","DUP","F"]：同号盒 DUP 在位置 3、5
DUP_BOXES = ["A", "B", "DUP", "C", "DUP", "F"]
DUP_SAMPLED_POSITIONS = [1, 3, 5]
DUP_SAMPLED_BOXES = ["A", "DUP", "DUP"]
DUP_ORDER_NO = "SP-TEST-DUP"


def _probs_by_position(boxes=DUP_BOXES, k=3):
    rows, _ = build_probabilities(boxes, k)
    return {r["position"]: r["fraction"] for r in rows}


def _obs(box_no, value, position=None, index=1):
    return ObservationInput(box_no=box_no, value=Fraction(value), position=position, index=index)


def _all_totals(observations, *, positions=DUP_SAMPLED_POSITIONS, boxes=DUP_SAMPLED_BOXES):
    """枚举所有合法配法下的 HT 总量（精确分数集合）。"""
    box_at = dict(zip(positions, boxes))
    probs = _probs_by_position(DUP_BOXES)
    fixed, free_obs, used = {}, [], set()
    for obs in observations:
        if obs.position is not None:
            fixed[obs.position] = obs.value
            used.add(obs.position)
        else:
            free_obs.append(obs)
    free_positions = [p for p in positions if p not in used]
    totals = set()
    for perm in itertools.permutations(free_positions):
        if any(box_at[pos] != obs.box_no for pos, obs in zip(perm, free_obs)):
            continue
        total = sum((v / probs[pos] for pos, v in fixed.items()), Fraction(0, 1))
        total += sum(
            (obs.value / probs[pos] for pos, obs in zip(perm, free_obs)), Fraction(0, 1)
        )
        totals.add(total)
    return totals


def test_plan_position_must_match_original_order():
    # 位置不是抽中位置
    with pytest.raises(SamplingError) as ei:
        plan_observation_matching(
            [_obs("A", 1, 2), _obs("DUP", 1, 3), _obs("DUP", 0, 5)],
            sampled_positions=DUP_SAMPLED_POSITIONS,
            sampled_boxes=DUP_SAMPLED_BOXES,
            order_no=DUP_ORDER_NO,
        )
    assert ei.value.code == "OBSERVATION_POSITION_NOT_SAMPLED"

    # 位置与盒号不符（位置 1 原单是 A，却报 DUP）
    with pytest.raises(SamplingError) as ei:
        plan_observation_matching(
            [_obs("DUP", 1, 1), _obs("DUP", 1, 3), _obs("DUP", 0, 5)],
            sampled_positions=DUP_SAMPLED_POSITIONS,
            sampled_boxes=DUP_SAMPLED_BOXES,
            order_no=DUP_ORDER_NO,
        )
    assert ei.value.code == "OBSERVATION_POSITION_BOX_MISMATCH"
    assert ei.value.extra["expected_box_no"] == "A"

    # 盒号不在抽中集合
    with pytest.raises(SamplingError) as ei:
        plan_observation_matching(
            [_obs("B", 1), _obs("DUP", 1, 3), _obs("DUP", 0, 5)],
            sampled_positions=DUP_SAMPLED_POSITIONS,
            sampled_boxes=DUP_SAMPLED_BOXES,
            order_no=DUP_ORDER_NO,
        )
    assert ei.value.code == "BOX_NOT_IN_SAMPLE"


def test_plan_duplicate_judged_by_position_not_box_no():
    # 两个同号盒各自带不同位置：合法（旧实现会误报 DUPLICATE_OBSERVATION）
    plan = plan_observation_matching(
        [_obs("A", 1, 1), _obs("DUP", 1, 3, 2), _obs("DUP", 0, 5, 3)],
        sampled_positions=DUP_SAMPLED_POSITIONS,
        sampled_boxes=DUP_SAMPLED_BOXES,
        order_no=DUP_ORDER_NO,
    )
    assert set(plan["fixed"]) == {1, 3, 5}
    assert plan["ambiguous_groups"] == []

    # 同一位置重复 -> DUPLICATE_OBSERVATION
    with pytest.raises(SamplingError) as ei:
        plan_observation_matching(
            [_obs("A", 1, 1), _obs("DUP", 1, 3, 2), _obs("DUP", 0, 3, 3)],
            sampled_positions=DUP_SAMPLED_POSITIONS,
            sampled_boxes=DUP_SAMPLED_BOXES,
            order_no=DUP_ORDER_NO,
        )
    assert ei.value.code == "DUPLICATE_OBSERVATION"
    assert ei.value.extra["position"] == 3


def test_plan_every_sampled_position_gets_exactly_one_observation():
    # 少一条 -> MISSING_AUDIT_OBSERVATIONS
    with pytest.raises(SamplingError) as ei:
        plan_observation_matching(
            [_obs("A", 1, 1), _obs("DUP", 1, 3)],
            sampled_positions=DUP_SAMPLED_POSITIONS,
            sampled_boxes=DUP_SAMPLED_BOXES,
            order_no=DUP_ORDER_NO,
        )
    assert ei.value.code == "MISSING_AUDIT_OBSERVATIONS"
    assert ei.value.extra["expected_observations"] == 3
    assert ei.value.extra["received_observations"] == 2

    # 同号盒报超次数 -> OBSERVATION_BOX_OVERLOADED
    with pytest.raises(SamplingError) as ei:
        plan_observation_matching(
            [_obs("A", 1), _obs("DUP", 1), _obs("DUP", 0), _obs("DUP", 0)],
            sampled_positions=DUP_SAMPLED_POSITIONS,
            sampled_boxes=DUP_SAMPLED_BOXES,
            order_no=DUP_ORDER_NO,
        )
    assert ei.value.code == "OBSERVATION_BOX_OVERLOADED"
    assert ei.value.extra["overloaded"][0]["box_no"] == "DUP"


def test_plan_mixed_box_only_and_position_observations():
    # 混报：DUP 一个带位置、一个不带；A 只填盒号（候选位置唯一，自动固定）
    plan = plan_observation_matching(
        [_obs("A", 1), _obs("DUP", 1, 3, 2), _obs("DUP", 0, index=3)],
        sampled_positions=DUP_SAMPLED_POSITIONS,
        sampled_boxes=DUP_SAMPLED_BOXES,
        order_no=DUP_ORDER_NO,
    )
    # 空位只剩 5，自动固定；不存在真正的歧义分组
    assert set(plan["fixed"]) == {1, 3, 5}
    assert plan["ambiguous_groups"] == []


def test_compute_ht_unique_matching_uses_position_probabilities():
    observations = [_obs("A", 1, 1), _obs("DUP", 1, 3, 2), _obs("DUP", 0, 5, 3)]
    plan = plan_observation_matching(
        observations,
        sampled_positions=DUP_SAMPLED_POSITIONS,
        sampled_boxes=DUP_SAMPLED_BOXES,
        order_no=DUP_ORDER_NO,
    )
    result = compute_ht_estimate(
        plan, probability_by_position=_probs_by_position(), n=6
    )
    # 位置 3 的 p=1/2（不是旧实现 dict 覆盖后的 1/4）：1/(1/2)=2，A: 1/(3/4)=4/3
    assert result["matching"] == "unique"
    assert result["estimated_total"] == "10/3"
    assert result["estimated_rate"] == "5/9"
    assert {row["position"] for row in result["weighted"]} == {1, 3, 5}
    by_pos = {row["position"]: row for row in result["weighted"]}
    assert by_pos[3]["inclusion_probability"] == "1/2"
    assert by_pos[5]["inclusion_probability"] == "1/4"


def test_compute_ht_bounded_matches_brute_force_enumeration():
    observations = [_obs("A", 1), _obs("DUP", 1, index=2), _obs("DUP", 0, index=3)]
    plan = plan_observation_matching(
        observations,
        sampled_positions=DUP_SAMPLED_POSITIONS,
        sampled_boxes=DUP_SAMPLED_BOXES,
        order_no=DUP_ORDER_NO,
    )
    result = compute_ht_estimate(
        plan, probability_by_position=_probs_by_position(), n=6
    )
    totals = _all_totals(observations)
    lo, hi = min(totals), max(totals)
    assert result["matching"] == "bounded"
    assert result["estimated_total_min"] == f"{lo.numerator}/{lo.denominator}"
    assert result["estimated_total_max"] == f"{hi.numerator}/{hi.denominator}"
    assert Fraction(result["estimated_rate_min"]) == lo / 6
    assert Fraction(result["estimated_rate_max"]) == hi / 6
    amb = result["ambiguous_boxes"]
    assert len(amb) == 1 and amb[0]["box_no"] == "DUP"
    assert amb[0]["positions_to_fill"] == [3, 5]
    assert amb[0]["legal_matchings"] == "2"


def test_compute_ht_invariant_when_same_number_values_equal():
    observations = [_obs("A", 1), _obs("DUP", 1, index=2), _obs("DUP", 1, index=3)]
    plan = plan_observation_matching(
        observations,
        sampled_positions=DUP_SAMPLED_POSITIONS,
        sampled_boxes=DUP_SAMPLED_BOXES,
        order_no=DUP_ORDER_NO,
    )
    result = compute_ht_estimate(
        plan, probability_by_position=_probs_by_position(), n=6
    )
    totals = _all_totals(observations)
    assert len(totals) == 1  # 两种配法同值
    assert result["matching"] == "invariant"
    assert Fraction(result["estimated_total"]) == totals.pop()
    assert "estimated_total_min" not in result  # 照原格式返回单值


def test_compute_ht_three_same_number_boxes_six_matchings():
    # 同号盒 D 位于不相邻位置 1/3/5，抽中 [1,3,5] 时三个观测全是同号盒
    boxes = ["D", "B", "D", "C", "D", "F"]
    rows, _ = build_probabilities(boxes, 3)
    probs = {r["position"]: r["fraction"] for r in rows}
    observations = [_obs("D", 1), _obs("D", 0.5, index=2), _obs("D", 0, index=3)]
    plan = plan_observation_matching(
        observations,
        sampled_positions=[1, 3, 5],
        sampled_boxes=["D", "D", "D"],
        order_no=DUP_ORDER_NO,
    )
    result = compute_ht_estimate(plan, probability_by_position=probs, n=6)
    totals = _all_totals(
        observations, positions=[1, 3, 5], boxes=["D", "D", "D"]
    )
    assert len(totals) == 6
    assert result["matching"] == "bounded"
    assert Fraction(result["estimated_total_min"]) == min(totals)
    assert Fraction(result["estimated_total_max"]) == max(totals)
    assert result["ambiguous_boxes"][0]["legal_matchings"] == "6"
    # 补全位置后唯一配法
    plan_fixed = plan_observation_matching(
        [_obs("D", 1, 1), _obs("D", 0.5, 3, 2), _obs("D", 0, 5, 3)],
        sampled_positions=[1, 3, 5],
        sampled_boxes=["D", "D", "D"],
        order_no=DUP_ORDER_NO,
    )
    fixed_result = compute_ht_estimate(
        plan_fixed, probability_by_position=probs, n=6
    )
    assert fixed_result["matching"] == "unique"
    assert Fraction(fixed_result["estimated_total"]) in totals
