"""pH 区间判定领域逻辑。

本模块把「按河段 + 生效时段维护 pH 上下限」和「区间判定回执」放在一起：

* 预警规则里的 pH 规则不再只有一个下限阈值，而是携带
  ``河段 / 下限 / 上限 / 生效起始 / 生效截止 / 规则版号``。
* 同一河段在同一时刻只允许一套已确认的区间（生效时段按左闭右开处理，
  相邻版本可以在交界时点无缝切换）。
* 每次试算都会冻结当时的河段、上下限、规则版号和检测记录，生成一张
  不可变回执；签发预警只能依据回执快照，不会再去读取"当前"规则。
* 上下限本身都算正常（闭区间），只有严格越过边界才判为异常。
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Any

PH_INDICATOR = "pH值"
DEFAULT_SECTION = "通用"
RECEIPT_TYPE = "pH区间判定"

TIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d",
)

# 回执指纹覆盖的字段：任一字段被改动，核验时都无法复现。
FINGERPRINT_FIELDS = (
    "回执编号",
    "类型",
    "河段",
    "指标名称",
    "下限",
    "上限",
    "实测数值",
    "检测记录",
    "判定时刻",
    "规则ID",
    "规则版号",
    "判定结论",
    "是否超标",
    "生成人",
    "生成时刻",
)


def parse_numeric(value: Any) -> float | None:
    """把字符串或数字转成浮点数，失败返回 None。"""
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def parse_time(value: Any) -> datetime | None:
    """解析业务时间；只给日期时按当天 00:00:00 处理。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value
    text = str(value).strip()
    for fmt in TIME_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def format_time(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")


def rule_section(rule: dict[str, Any]) -> str:
    """规则所属河段；没有河段字段的旧规则归入通用区间。"""
    return str(rule.get("河段") or DEFAULT_SECTION).strip() or DEFAULT_SECTION


def rule_is_ph(rule: dict[str, Any]) -> bool:
    return str(rule.get("指标名称", "")).strip() == PH_INDICATOR


def rule_lower(rule: dict[str, Any]) -> float | None:
    """pH 区间下限；兼容旧规则里只有"预警阈值"作为下限的写法。"""
    lower = parse_numeric(rule.get("下限"))
    if lower is None:
        lower = parse_numeric(rule.get("预警阈值"))
    return lower


def rule_upper(rule: dict[str, Any]) -> float | None:
    return parse_numeric(rule.get("上限"))


def rule_version(rule: dict[str, Any]) -> str:
    version = str(rule.get("规则版号") or "").strip()
    if version:
        return version
    return str(rule.get("生效版本") or f"rule-{rule.get('id', '?')}").strip()


def rule_start(rule: dict[str, Any]) -> datetime | None:
    return parse_time(rule.get("生效起始"))


def rule_end(rule: dict[str, Any]) -> datetime | None:
    # 空字符串表示长期有效
    return parse_time(rule.get("生效截止"))


def rule_has_interval(rule: dict[str, Any]) -> bool:
    return rule_is_ph(rule) and rule_lower(rule) is not None and rule_upper(rule) is not None


def rule_is_effective_at(rule: dict[str, Any], at: datetime) -> bool:
    """已确认的 pH 区间在 ``at`` 是否生效（左闭右开）。"""
    if not rule_has_interval(rule):
        return False
    if rule.get("status") != "已确认":
        return False
    start = rule_start(rule) or datetime.min
    end = rule_end(rule)
    return start <= at and (end is None or at < end)


def find_effective_ph_rule(
    rules: list[dict[str, Any]], section: str, at: datetime
) -> dict[str, Any] | None:
    """找出某河段在指定时刻唯一生效的 pH 区间。

    正常数据下最多一条；若历史上留下了重叠配置，取生效起始最晚的一条，
    但重叠本身会在规则确认时被拦截。
    """
    candidates = [
        rule for rule in rules
        if rule_is_ph(rule)
        and rule_section(rule) == section
        and rule_is_effective_at(rule, at)
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda rule: rule_start(rule) or datetime.min)
    return candidates[-1]


def evaluate_ph(value: float, lower: float, upper: float) -> dict[str, Any]:
    """按闭区间判定 pH；上下限本身都算正常。"""
    if value < lower:
        return {
            "判定结论": "偏低",
            "是否超标": True,
            "偏离方向": "低于下限",
            "偏离量": round(lower - value, 6),
        }
    if value > upper:
        return {
            "判定结论": "偏高",
            "是否超标": True,
            "偏离方向": "高于上限",
            "偏离量": round(value - upper, 6),
        }
    return {
        "判定结论": "正常",
        "是否超标": False,
        "偏离方向": "",
        "偏离量": 0.0,
    }


def normalize_interval_values(values: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """校验并规范化一条 pH 区间规则输入。"""
    errors: list[str] = []
    section = str(values.get("河段") or "").strip()
    if not section:
        errors.append("缺少必填字段：河段")

    lower = parse_numeric(values.get("下限"))
    upper = parse_numeric(values.get("上限"))
    if lower is None:
        errors.append("下限必须是数值")
    if upper is None:
        errors.append("上限必须是数值")
    if lower is not None and upper is not None and lower >= upper:
        errors.append("下限必须小于上限")

    start_raw = values.get("生效起始")
    start = parse_time(start_raw)
    if not str(start_raw or "").strip():
        errors.append("缺少必填字段：生效起始")
    elif start is None:
        errors.append("生效起始格式应为 YYYY-MM-DD HH:MM:SS")

    end_raw = values.get("生效截止")
    end = parse_time(end_raw)
    if str(end_raw or "").strip() and end is None:
        errors.append("生效截止格式应为 YYYY-MM-DD HH:MM:SS")
    if start is not None and end is not None and end <= start:
        errors.append("生效截止必须晚于生效起始")

    if errors:
        return {}, errors

    assert lower is not None and upper is not None and start is not None
    normalized = {
        "指标名称": PH_INDICATOR,
        "河段": section,
        "下限": str(lower),
        "上限": str(upper),
        # 保留预警阈值字段，兼容只读取单阈值的旧页面/导出。
        "预警阈值": str(lower),
        "生效起始": format_time(start),
        "生效截止": format_time(end) if end else "",
        "触发等级": str(values.get("触发等级") or "黄色预警"),
        "通知对象": str(values.get("通知对象") or ""),
        "负责人": str(values.get("负责人") or ""),
        "生效版本": str(values.get("生效版本") or "v1"),
        "备注说明": str(values.get("备注说明") or ""),
    }
    if str(values.get("规则版号") or "").strip():
        normalized["规则版号"] = str(values["规则版号"]).strip()
    return normalized, []


def validate_rule_interval(rule: dict[str, Any]) -> list[str]:
    """校验一条已存在的 pH 规则是否具备完整区间。"""
    if not rule_is_ph(rule):
        return []
    lowered = dict(rule)
    lowered.setdefault("上限", rule.get("上限"))
    _, errors = normalize_interval_values(lowered)
    return errors


def intervals_overlap(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """两条左闭右开生效时段是否重叠；首尾相接不算重叠。"""
    a_start = rule_start(a)
    b_start = rule_start(b)
    if a_start is None or b_start is None:
        return False
    a_end = rule_end(a)
    b_end = rule_end(b)
    # 以"结束为闭"的方式比较：a.start < b.end 且 b.start < a.end
    a_before_b_end = b_end is None or a_start < b_end
    b_before_a_end = a_end is None or b_start < a_end
    return a_before_b_end and b_before_a_end


def find_overlapping_rules(
    rules: list[dict[str, Any]], candidate: dict[str, Any]
) -> list[dict[str, Any]]:
    """返回同河段、同时段内与候选规则重叠的已确认规则。"""
    if not rule_has_interval(candidate):
        return []
    section = rule_section(candidate)
    result = []
    for rule in rules:
        if rule.get("id") == candidate.get("id"):
            continue
        if rule.get("status") != "已确认":
            continue
        if not rule_has_interval(rule) or rule_section(rule) != section:
            continue
        if intervals_overlap(rule, candidate):
            result.append(rule)
    return result


def receipt_fingerprint(receipt: dict[str, Any]) -> str:
    payload = "|".join(str(receipt.get(field, "")) for field in FINGERPRINT_FIELDS)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]


def build_receipt(
    *,
    receipt_id: str,
    section: str,
    value: float,
    lower: float,
    upper: float,
    quality_id: int | None,
    at: datetime,
    rule: dict[str, Any],
    operator: str,
    generated_at: datetime | None = None,
) -> dict[str, Any]:
    """冻结一次区间判定的全部依据。"""
    verdict = evaluate_ph(value, lower, upper)
    receipt = {
        "回执编号": receipt_id,
        "类型": RECEIPT_TYPE,
        "河段": section,
        "指标名称": PH_INDICATOR,
        "下限": lower,
        "上限": upper,
        "实测数值": value,
        "检测记录": quality_id,
        "判定时刻": format_time(at),
        "规则ID": rule.get("id"),
        "规则版号": rule_version(rule),
        "判定结论": verdict["判定结论"],
        "是否超标": verdict["是否超标"],
        "偏离方向": verdict["偏离方向"],
        "偏离量": verdict["偏离量"],
        "生成人": operator,
        "生成时刻": format_time(generated_at or datetime.now()),
        "回执状态": "有效",
    }
    receipt["校验码"] = receipt_fingerprint(receipt)
    return receipt


class ReceiptRegistry:
    """内存回执登记簿。

    回执一经生成就视为不可变；这里只做追加和读取。与 store 的示例数据
    一样，属于当前进程内的轻量实现，真实项目可换成持久化回执表。
    """

    def __init__(self) -> None:
        self._items: dict[str, dict[str, Any]] = {}
        self._counter = 0

    def load(self, receipts: list[dict[str, Any]]) -> None:
        for receipt in receipts:
            self.add(dict(receipt))

    def add(self, receipt: dict[str, Any]) -> dict[str, Any]:
        receipt.setdefault("类型", RECEIPT_TYPE)
        receipt.setdefault("回执状态", "有效")
        if not receipt.get("校验码"):
            receipt["校验码"] = receipt_fingerprint(receipt)
        self._items[str(receipt["回执编号"])] = receipt
        return receipt

    def get(self, receipt_id: str) -> dict[str, Any] | None:
        receipt = self._items.get(str(receipt_id))
        return dict(receipt) if receipt is not None else None

    def next_id(self, year: int | None = None) -> str:
        year = year or int(datetime.now().strftime("%Y"))
        while True:
            self._counter += 1
            candidate = f"PHJ-{year}-{self._counter:04d}"
            if candidate not in self._items:
                return candidate


receipt_registry = ReceiptRegistry()


def _rule_reference(receipt: dict[str, Any], rules: list[dict[str, Any]]) -> dict[str, Any] | None:
    rule_id = receipt.get("规则ID")
    for rule in rules:
        if rule.get("id") == rule_id:
            return rule
    return None


def verify_receipt(
    receipt: dict[str, Any], rules: list[dict[str, Any]], now: datetime | None = None
) -> dict[str, Any]:
    """核验回执真实性，并判断它现在是否仍具备签发资格。

    资格只看回执自己的快照：规则切换后旧回执仍可复算；但如果当时判的是
    "正常"，它永远不能用来签发预警。规则若被改写（版号或上下限对不上），
    回执会判为无效。
    """
    now = now or datetime.now()
    value = parse_numeric(receipt.get("实测数值"))
    lower = parse_numeric(receipt.get("下限"))
    upper = parse_numeric(receipt.get("上限"))
    fingerprint_ok = str(receipt.get("校验码", "")) == receipt_fingerprint(receipt)

    verdict_ok = False
    recomputed: dict[str, Any] | None = None
    if value is not None and lower is not None and upper is not None:
        recomputed = evaluate_ph(value, lower, upper)
        verdict_ok = (
            recomputed["判定结论"] == receipt.get("判定结论")
            and bool(recomputed["是否超标"]) == bool(receipt.get("是否超标"))
        )

    rule = _rule_reference(receipt, rules)
    rule_exists = rule is not None
    rule_snapshot_ok = bool(
        rule is not None
        and rule_version(rule) == receipt.get("规则版号")
        and _same_number(rule_lower(rule), lower)
        and _same_number(rule_upper(rule), upper)
        and rule_section(rule) == receipt.get("河段")
    )
    rule_currently_effective = bool(rule is not None and rule_is_effective_at(rule, now))
    current_rule = find_effective_ph_rule(rules, str(receipt.get("河段") or ""), now)

    valid = fingerprint_ok and verdict_ok and rule_exists and rule_snapshot_ok
    eligible = valid and bool(receipt.get("是否超标"))

    reasons: list[str] = []
    if not fingerprint_ok:
        reasons.append("回执校验码不匹配，内容可能被改动")
    if not verdict_ok:
        reasons.append("按回执快照无法复现当时的判定结论")
    if not rule_exists:
        reasons.append("回执引用的规则版本已不存在")
    elif not rule_snapshot_ok:
        reasons.append("回执快照与规则版本不一致（河段或上下限被改写）")
    if not verdict_ok and receipt.get("是否超标"):
        reasons.append("判定结论与快照不符，不能作为签发依据")
    if verdict_ok and not receipt.get("是否超标"):
        reasons.append("回执判定为正常，未构成超标，不具备签发资格")
    if eligible:
        reasons.append("回执有效且判定超标，具备签发资格")
    if valid and not rule_currently_effective:
        reasons.append("规则已切换，但回执按冻结快照仍可核验")

    return {
        "回执编号": receipt.get("回执编号"),
        "有效": valid,
        "校验码匹配": fingerprint_ok,
        "判定可复现": verdict_ok,
        "按快照复算结论": recomputed,
        "规则存在": rule_exists,
        "规则快照一致": rule_snapshot_ok,
        "回执规则当前仍生效": rule_currently_effective,
        "当前生效规则版号": rule_version(current_rule) if current_rule else None,
        "具备签发资格": eligible,
        "核验说明": reasons,
    }


def _same_number(a: Any, b: Any) -> bool:
    left = parse_numeric(a)
    right = parse_numeric(b)
    if left is None or right is None:
        return left is right
    return abs(left - right) < 1e-9
