"""pH 区间判定、区间切换与回执认领测试。"""
from __future__ import annotations

from datetime import datetime

import pytest


@pytest.fixture
def ph(store):
    """使用与 store 同一轮装载的 ph_interval 模块（conftest 会重载 app 包）。"""
    import app.ph_interval
    return app.ph_interval


@pytest.fixture
def rule_service(store):
    from app.services.alert_rule import AlertRuleService
    return AlertRuleService()


@pytest.fixture
def event_service(store):
    from app.services.alert_event import AlertEventService
    return AlertEventService()


class TestPhIntervalEvaluation:
    """闭区间判定：上下限本身都算正常。"""

    @pytest.mark.parametrize("value,expected", [
        (6.5, "正常"),
        (8.5, "正常"),
        (7.5, "正常"),
        (6.49, "偏低"),
        (8.51, "偏高"),
    ])
    def test_boundaries_are_normal(self, ph, value, expected):
        verdict = ph.evaluate_ph(value, 6.5, 8.5)
        assert verdict["判定结论"] == expected
        assert verdict["是否超标"] is (expected != "正常")

    def test_exact_boundary_with_effective_rule(self, engine, store):
        """示例南段区间 6.0–9.0，边界值 6.0 / 9.0 均正常。"""
        quality = {"id": 99, "pH值": "9.0", "河段": "长江南京段南段",
                   "采样日期": "2026-11-20"}
        trial = engine.trial_ph_interval(quality, at="2026-11-20 08:00:00")
        assert trial["ok"] is True
        assert trial["判定结论"] == "正常"
        assert trial["是否超标"] is False


class TestPhRuleUniqueness:
    """同一时间同一河段只能有一套生效区间。"""

    def test_overlapping_rule_cannot_be_confirmed(self, store, rule_service):
        rule, missing = rule_service.create_entry({
            "指标名称": "pH值", "河段": "长江南京段南段",
            "下限": 6.5, "上限": 8.5,
            "生效起始": "2026-11-26 00:00:00", "触发等级": "黄色预警",
        })
        assert rule is not None and not missing
        entry, message = rule_service.run_action(rule["id"], "配置规则")
        assert entry is None
        assert "同一时间同一河段只能有一套生效区间" in message

    def test_adjacent_versions_do_not_overlap(self, ph, store, rule_service):
        previous, new_rule, message = rule_service.switch_interval(
            "长江南京段南段", 6.5, 8.5, "2026-11-25 12:00:00",
        )
        assert new_rule is not None, message
        assert previous["生效截止"] == "2026-11-25 12:00:00"
        before = ph.find_effective_ph_rule(
            store.rows("alert_rule"), "长江南京段南段",
            datetime(2026, 11, 25, 11, 59, 59),
        )
        at_boundary = ph.find_effective_ph_rule(
            store.rows("alert_rule"), "长江南京段南段",
            datetime(2026, 11, 25, 12, 0, 0),
        )
        assert ph.rule_upper(before) == 9.0
        assert ph.rule_upper(at_boundary) == 8.5

    def test_invalid_interval_rejected(self, store, rule_service):
        rule, errors = rule_service.create_entry({
            "指标名称": "pH值", "河段": "测试段",
            "下限": 9.0, "上限": 6.0, "生效起始": "2026-12-01",
        })
        assert rule is None
        assert any("下限必须小于上限" in error for error in errors)


class TestPhTrialReceipts:
    """试算回执冻结当时依据，规则切换后仍可核验。"""

    def test_trial_freezes_rule_snapshot(self, engine, store):
        quality = store.find("water_quality", 9)  # pH 8.7 南段
        trial = engine.trial_ph_interval(quality)
        assert trial["ok"] is True
        receipt = trial["回执"]
        assert receipt["下限"] == 6.0 and receipt["上限"] == 9.0
        assert receipt["规则版号"] == "PH-长江南京段南段-v1"
        assert receipt["检测记录"] == 9
        assert trial["判定结论"] == "正常"

    def test_old_receipt_verifiable_after_switch(self, ph, store, engine, rule_service):
        quality = store.find("water_quality", 9)
        trial = engine.trial_ph_interval(quality)
        receipt = trial["回执"]

        rule_service.switch_interval(
            "长江南京段南段", 6.5, 8.5, "2026-11-25 12:00:00")
        verification = ph.verify_receipt(receipt, store.rows("alert_rule"))
        assert verification["有效"] is True
        assert verification["规则快照一致"] is True
        assert verification["回执规则当前仍生效"] is False
        assert verification["具备签发资格"] is False  # 当时判为正常

    def test_receipt_content_tamper_detected(self, ph, store):
        receipt = ph.receipt_registry.get("PHJ-2026-0001")
        tampered = dict(receipt, 上限=8.5)
        verification = ph.verify_receipt(tampered, store.rows("alert_rule"))
        assert verification["有效"] is False
        assert verification["校验码匹配"] is False

    def test_same_value_differs_by_section_after_switch(self, engine, store, rule_service):
        rule_service.switch_interval(
            "长江南京段南段", 6.5, 8.5, "2026-11-25 12:00:00")
        south = engine.trial_ph_interval(
            store.find("water_quality", 7), at="2026-11-25 12:00:00")
        north = engine.trial_ph_interval(
            store.find("water_quality", 8), at="2026-11-25 12:00:00")
        assert south["判定结论"] == "偏高" and south["是否超标"] is True
        assert north["判定结论"] == "正常" and north["是否超标"] is False


class TestAlertEventReceiptClaim:
    """预警事件用回执认领，签发后保留当时依据。"""

    def test_draft_with_normal_receipt_cannot_be_signed(self, store, event_service):
        entry, message = event_service.run_action(5, "签发预警")
        assert entry is None
        assert "不具备签发资格" in message

    def test_sign_without_receipt_rejected(self, store, event_service):
        rows = store.rows("alert_event")
        rows.append({
            "id": 99, "status": "待确认", "pending": True, "abnormal": True,
            "超标指标": "pH值", "实测数值": "8.7", "所属水域": "长江南京段",
        })
        entry, message = event_service.run_action(99, "签发预警")
        assert entry is None
        assert "缺少区间判定回执" in message

    def test_claim_and_sign_event_from_receipt(self, engine, store, event_service, rule_service):
        rule_service.switch_interval(
            "长江南京段南段", 6.5, 8.5, "2026-11-25 12:00:00")
        trial = engine.trial_ph_interval(
            store.find("water_quality", 7), at="2026-11-25 12:00:00")
        event, message = event_service.create_from_receipt(
            trial["回执"], operator="陈九")
        assert event is not None, message
        assert event["区间判定回执"] == ""

        signed, message = event_service.run_action(event["id"], "签发预警")
        assert signed is not None, message
        assert signed["status"] == "已确认"
        assert signed["区间判定回执"] == trial["回执"]["回执编号"]
        assert signed["下限"] == 6.5 and signed["上限"] == 8.5
        assert signed["规则版号"] == "PH-长江南京段南段-v2"
        assert signed["检测记录"] == 7
        assert signed["实测数值"] == "8.7"

        # 再次签发不应重复认领
        again, message = event_service.run_action(event["id"], "签发预警")
        assert again is None and "重复签发" in message

    def test_signed_event_keeps_receipt_after_later_switch(
        self, engine, store, event_service, rule_service):
        rule_service.switch_interval(
            "长江南京段南段", 6.5, 8.5, "2026-11-25 12:00:00")
        trial = engine.trial_ph_interval(
            store.find("water_quality", 7), at="2026-11-25 12:00:00")
        event, _ = event_service.create_from_receipt(trial["回执"])
        signed, _ = event_service.run_action(event["id"], "签发预警")

        rule_service.switch_interval(
            "长江南京段南段", 6.8, 8.2, "2026-12-01 00:00:00")
        assert signed["下限"] == 6.5
        assert signed["规则版号"] == "PH-长江南京段南段-v2"
        assert signed["区间判定回执"] == trial["回执"]["回执编号"]


class TestPhBusinessApi:
    """pH 区间相关的业务接口。"""

    def test_trial_endpoint(self, client):
        response = client.post("/api/biz/ph-interval/trial/9", json={})
        assert response.status_code == 200
        data = response.json()
        assert data["回执"]["回执编号"]
        assert data["判定结论"] == "正常"

    def test_switch_and_effective_endpoint(self, client):
        response = client.post("/api/biz/ph-interval/switch", json={
            "section": "长江南京段南段", "lower": 6.5, "upper": 8.5,
            "effective_at": "2026-11-25 12:00:00",
        })
        assert response.status_code == 200
        at_boundary = client.get("/api/biz/ph-interval/effective", params={
            "section": "长江南京段南段", "at": "2026-11-25 12:00:00"})
        assert at_boundary.json()["rule"]["上限"] == 8.5

    def test_switch_keeps_single_active_version(self, client):
        response = client.post("/api/biz/ph-interval/switch", json={
            "section": "长江南京段南段", "lower": 6.5, "upper": 8.5,
            "effective_at": "2026-11-26 12:00:00",
        })
        assert response.status_code == 200
        # 再次切换会把当前版本在交界时点截止，不会出现两套并存
        response = client.post("/api/biz/ph-interval/switch", json={
            "section": "长江南京段南段", "lower": 6.6, "upper": 8.4,
            "effective_at": "2026-11-27 12:00:00",
        })
        assert response.status_code == 200
        assert response.json()["previous_rule"]["生效截止"] == "2026-11-27 12:00:00"
        at = client.get("/api/biz/ph-interval/effective", params={
            "section": "长江南京段南段", "at": "2026-11-27 12:00:00"})
        assert at.json()["rule"]["上限"] == 8.4

    def test_receipt_verify_endpoint(self, client):
        response = client.get("/api/biz/ph-receipt/PHJ-2026-0001")
        assert response.status_code == 200
        data = response.json()
        assert data["verification"]["有效"] is True
        assert data["verification"]["具备签发资格"] is False
