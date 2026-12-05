"""Handoff criterion for 胶印油墨调配字段选择."""


RULE = {"metric": 'holdout_density_mae', "operator": '<=', "threshold": 0.2,
        "success_action": 'publish_ink_adjustment_channels', "fallback_action": 'recheck_ink_drawdown_signals'}


def handoff(result):
    value = result["metrics"][RULE["metric"]]
    eligible = value <= RULE["threshold"]
    return {
        **RULE, "observed": value, "eligible": eligible,
        "action": RULE["success_action"] if eligible else RULE["fallback_action"],
        "review_ids": [row["id"] for row in result["records"] if row["review"]],
    }
