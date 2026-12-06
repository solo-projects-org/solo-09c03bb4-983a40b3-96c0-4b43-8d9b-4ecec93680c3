"""业务编排：把领域计算与 SQLite 持久化组合成用例。"""

from __future__ import annotations

from fractions import Fraction
from typing import Any

from . import db
from .domain import (
    ObservationInput,
    SamplingError,
    coerce_box_no,
    compute_ht_estimate,
    draw_sample,
    plan_observation_matching,
)


def issue_order(
    conn,
    *,
    box_numbers: list[str],
    k: int,
    seed: int | str | None = None,
    shelf_id: str | None = None,
    roster_version: int | None = None,
    source: str = "inline",
) -> dict[str, Any]:
    """计算并落库一张抽查单，返回可直接序列化的单据字典。

    盒号顺序与概率在发单瞬间固化为快照；之后底册换报不影响本单。
    """
    result = draw_sample(box_numbers, k, seed=seed)
    prob_rows = result["probability_rows"]

    # 落库前把 Fraction 等不可 JSON 化对象去掉，保留精确分子分母与文本
    probabilities_snapshot = [
        {
            "position": row["position"],
            "box_no": row["box_no"],
            "containing_combinations": row["containing_combinations"],
            "total_combinations": row["total_combinations"],
            "numerator": row["numerator"],
            "denominator": row["denominator"],
            "inclusion_probability": row["inclusion_probability"],
            "probability": row["probability"],
            "ht_weight": row["ht_weight"],
        }
        for row in prob_rows
    ]

    record = {
        "order_no": db.generate_order_no(conn),
        "shelf_id": shelf_id,
        "roster_version": roster_version,
        "status": "issued",
        "n": result["n"],
        "k": result["k"],
        "seed": result["seed"],
        "total_combinations": result["total_combinations"],
        "box_numbers": list(box_numbers),
        "probabilities": probabilities_snapshot,
        "sampled_positions": result["sampled_positions"],
        "sampled_boxes": result["sampled_boxes"],
        "source": source,
        "created_at": db.now_iso(),
    }
    return db.insert_order(conn, record)


def replace_roster(
    conn, shelf_id: str, box_numbers: list[str], *, source: str = "api"
) -> dict[str, Any]:
    return db.replace_roster(conn, shelf_id, box_numbers, source=source)


def get_order_or_404(conn, order_no: str) -> dict[str, Any]:
    order = db.get_order(conn, order_no)
    if order is None:
        raise SamplingError(
            "ORDER_NOT_FOUND", f"抽查单 {order_no} 不存在或未发出",
            status_code=404, order_no=order_no,
        )
    return order


def _observation_value(item: Any, box_no: str) -> Fraction:
    """从一条观测请求中解析 [0,1] 内的盒级实测值（精确 Fraction）。"""
    if item.value is not None:
        value = Fraction(str(item.value))
        if value < 0 or value > 1:
            # 约定 value 为比率/指示量，限定 [0,1]
            raise SamplingError(
                "INVALID_OBSERVATION_VALUE",
                f"盒《{box_no}》的 value 应在 [0,1] 之间（错录指示或错录率）",
                box_no=box_no, value=item.value,
            )
        return value
    if item.misrecorded is not None:
        return Fraction(1 if item.misrecorded else 0, 1)
    if item.error_records is not None and item.records_checked is not None:
        if item.error_records > item.records_checked:
            raise SamplingError(
                "INVALID_AUDIT_COUNTS",
                f"盒《{box_no}》错录记录数不能大于检查记录数",
                box_no=box_no,
                error_records=item.error_records,
                records_checked=item.records_checked,
            )
        return Fraction(item.error_records, item.records_checked)
    raise SamplingError(
        "MISSING_OBSERVATION_VALUE",
        f"盒《{box_no}》必须提供 value、misrecorded 或 "
        "error_records+records_checked 之一",
        box_no=box_no,
    )


def estimate_from_payload(order: dict[str, Any], payload: Any) -> dict[str, Any]:
    """校验审计请求并计算 Horvitz-Thompson 整架错录率估计。

    底册允许同号盒：观测可只填盒号，或同时填报盒号与发单时的抽中位置。
    匹配与上下界计算全部基于发单快照的抽中位置和每位置精确入样概率，
    底册事后换报不影响本单（快照语义）。
    """
    sampled_positions: list[int] = list(order["sampled_positions"])
    sampled_boxes: list[str] = list(order["sampled_boxes"])

    # 发单快照中每个抽中位置的精确入样概率（按位置取，同号盒不会互相覆盖）
    sampled_position_set = set(sampled_positions)
    probability_by_position: dict[int, Fraction] = {
        int(p["position"]): Fraction(p["numerator"], p["denominator"])
        for p in order["probabilities"]
        if int(p["position"]) in sampled_position_set
    }

    observations: list[ObservationInput] = []
    for index, item in enumerate(payload.observations, start=1):
        box_no = coerce_box_no(item.box_no)
        value = _observation_value(item, box_no)
        observations.append(
            ObservationInput(
                box_no=box_no,
                value=value,
                position=item.position,
                index=index,
            )
        )

    plan = plan_observation_matching(
        observations,
        sampled_positions=sampled_positions,
        sampled_boxes=sampled_boxes,
        order_no=order["order_no"],
    )
    return compute_ht_estimate(
        plan,
        probability_by_position=probability_by_position,
        n=order["n"],
    )
