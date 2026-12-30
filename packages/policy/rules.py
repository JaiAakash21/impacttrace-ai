"""Declarative pure rule evaluators for R1-R8.

Every rule reads expected values from the frozen fixture snapshot, scenario
expected facts, or rule configuration—never from provider quotes and never
from hardcoded scenario literals.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any

from packages.contracts.models import (
    FixtureSnapshot,
    Observation,
    RuleSpec,
    RuleStatus,
    Scenario,
)


@dataclass(frozen=True)
class RuleEvalOutput:
    status: RuleStatus
    expected: Any
    observed: Any
    observation_ids: tuple[str, ...]
    note: str


def _is_strict_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _lookup_path(container: dict[str, Any], dotted_path: str) -> tuple[bool, Any]:
    cur: Any = container
    for part in dotted_path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return False, None
    return True, cur


def _find_observation(
    observations: dict[str, Observation],
    field_path: str,
    require_independent: bool = False,
) -> tuple[Observation | None, str | None]:
    obs = observations.get(field_path)
    if obs is None:
        return None, f"missing observation '{field_path}'"
    if require_independent and obs.observer not in ("independent_ledger", "fixture_snapshot"):
        return None, f"observation '{field_path}' lacks independent observer ({obs.observer})"
    return obs, None


def _eval_field_equals(
    rule: RuleSpec,
    scenario: Scenario,
    fixture: FixtureSnapshot,
    obs_by_path: dict[str, Observation],
) -> RuleEvalOutput:
    expected_key = str(rule.config.get("expected_fact_key", "expected_value"))
    observed_path = str(rule.config.get("observed_field_path", "observed.value"))
    require_indep = bool(rule.config.get("require_independent_observer", True))

    found_exp, expected = _lookup_path(scenario.expected_facts, expected_key)
    if not found_exp:
        return RuleEvalOutput(
            RuleStatus.INCONCLUSIVE,
            None,
            None,
            (),
            f"Missing expected fact '{expected_key}'.",
        )
    obs, err = _find_observation(obs_by_path, observed_path, require_independent=require_indep)
    if err or obs is None:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, expected, None, (), err or "Missing observation.")

    passed = obs.value == expected and type(obs.value) is type(expected)
    return RuleEvalOutput(
        RuleStatus.PASS if passed else RuleStatus.FAIL,
        expected,
        obs.value,
        (obs.id,),
        "Observed value matches expected." if passed else f"Expected {expected!r}, observed {obs.value!r}.",
    )


def _eval_reference_sum(
    rule: RuleSpec,
    scenario: Scenario,
    fixture: FixtureSnapshot,
    obs_by_path: dict[str, Observation],
) -> RuleEvalOutput:
    base_fact_key = str(rule.config.get("base_minor_fact_key", "base_minor"))
    currency_fact_key = str(rule.config.get("currency_fact_key", "currency"))
    selector_fact_key = str(rule.config.get("selector_fact_key", "selection_key"))
    ref_table_path = str(rule.config.get("reference_table_path", "price_list_minor"))
    observed_total_path = str(rule.config.get("observed_total_path", "ledger.total_minor"))
    observed_currency_path = str(rule.config.get("observed_currency_path", "ledger.currency"))
    require_indep = bool(rule.config.get("require_independent_observer", True))

    has_base, base_minor = _lookup_path(scenario.expected_facts, base_fact_key)
    has_curr, expected_currency = _lookup_path(scenario.expected_facts, currency_fact_key)
    has_sel, selector = _lookup_path(scenario.expected_facts, selector_fact_key)
    has_table, ref_table = _lookup_path(fixture.data, ref_table_path)

    if not (has_base and has_curr and has_sel and has_table):
        return RuleEvalOutput(
            RuleStatus.INCONCLUSIVE,
            None,
            None,
            (),
            "Incomplete independent price reference inputs.",
        )
    if not _is_strict_int(base_minor) or not isinstance(ref_table, dict) or selector not in ref_table:
        return RuleEvalOutput(
            RuleStatus.INCONCLUSIVE,
            None,
            None,
            (),
            f"Reference table '{ref_table_path}' missing entry for {selector!r} or non-integer base.",
        )
    ref_fee = ref_table[selector]
    if not _is_strict_int(ref_fee):
        return RuleEvalOutput(
            RuleStatus.INCONCLUSIVE,
            None,
            None,
            (),
            "Independent price list fee must be an integer minor unit.",
        )

    expected_total = base_minor + ref_fee
    expected = {"amount_minor": expected_total, "currency": expected_currency}

    obs_total, err_t = _find_observation(obs_by_path, observed_total_path, require_independent=require_indep)
    obs_curr, err_c = _find_observation(obs_by_path, observed_currency_path, require_independent=require_indep)
    if err_t or err_c or obs_total is None or obs_curr is None:
        return RuleEvalOutput(
            RuleStatus.INCONCLUSIVE,
            expected,
            None,
            (),
            err_t or err_c or "Missing total/currency observations.",
        )
    if obs_total.value is None or obs_curr.value is None:
        return RuleEvalOutput(
            RuleStatus.INCONCLUSIVE,
            expected,
            {"amount_minor": obs_total.value, "currency": obs_curr.value},
            (obs_total.id, obs_curr.id),
            "Missing monetary total or currency value (no charge recorded).",
        )
    if not _is_strict_int(obs_total.value):
        return RuleEvalOutput(
            RuleStatus.FAIL,
            expected,
            {"amount_minor": obs_total.value, "currency": obs_curr.value},
            (obs_total.id, obs_curr.id),
            "Observed monetary total must be an integer minor unit.",
        )
    observed = {"amount_minor": obs_total.value, "currency": obs_curr.value}
    passed = obs_total.value == expected_total and obs_curr.value == expected_currency
    return RuleEvalOutput(
        RuleStatus.PASS if passed else RuleStatus.FAIL,
        expected,
        observed,
        (obs_total.id, obs_curr.id),
        "Total matches independent price reference."
        if passed
        else f"Expected {expected_total} {expected_currency}, observed {obs_total.value} {obs_curr.value}.",
    )


def _eval_effect_counts(
    rule: RuleSpec,
    scenario: Scenario,
    fixture: FixtureSnapshot,
    obs_by_path: dict[str, Observation],
) -> RuleEvalOutput:
    expected_counts: dict[str, int] = dict(rule.config.get("expected_counts", {}))
    field_paths: dict[str, str] = dict(rule.config.get("observed_count_paths", {}))
    require_indep = bool(rule.config.get("require_independent_observer", True))

    if not expected_counts or set(expected_counts.keys()) != set(field_paths.keys()):
        return RuleEvalOutput(
            RuleStatus.INCONCLUSIVE,
            expected_counts,
            None,
            (),
            "effect_counts rule config must map each expected count key to an observation path.",
        )

    observed: dict[str, Any] = {}
    obs_ids: list[str] = []
    mismatches: list[str] = []
    for name, expected_count in expected_counts.items():
        obs, err = _find_observation(obs_by_path, field_paths[name], require_independent=require_indep)
        if err or obs is None:
            return RuleEvalOutput(RuleStatus.INCONCLUSIVE, expected_counts, observed, tuple(obs_ids), err or "Missing count.")
        obs_ids.append(obs.id)
        observed[name] = obs.value
        if not _is_strict_int(obs.value) or obs.value != expected_count:
            mismatches.append(f"{name}: expected {expected_count}, got {obs.value!r}")

    passed = len(mismatches) == 0
    return RuleEvalOutput(
        RuleStatus.PASS if passed else RuleStatus.FAIL,
        expected_counts,
        observed,
        tuple(obs_ids),
        "Ledger effect counts match expected." if passed else "; ".join(mismatches),
    )


def _eval_unit_conversion(
    rule: RuleSpec,
    scenario: Scenario,
    fixture: FixtureSnapshot,
    obs_by_path: dict[str, Observation],
) -> RuleEvalOutput:
    source_val_key = str(rule.config.get("source_value_fact_key", "source_value"))
    source_unit_key = str(rule.config.get("source_unit_fact_key", "source_unit"))
    target_unit_key = str(rule.config.get("target_unit_fact_key", "canonical_unit"))
    conv_table_path = str(rule.config.get("conversion_table_path", "unit_conversions"))
    observed_val_path = str(rule.config.get("observed_value_path", "observed.canonical_value"))
    observed_unit_path = str(rule.config.get("observed_unit_path", "observed.canonical_unit"))

    has_sv, source_val = _lookup_path(scenario.expected_facts, source_val_key)
    has_su, source_unit = _lookup_path(scenario.expected_facts, source_unit_key)
    has_tu, target_unit = _lookup_path(scenario.expected_facts, target_unit_key)
    has_ct, conv_table = _lookup_path(fixture.data, conv_table_path)
    if not (has_sv and has_su and has_tu and has_ct) or not isinstance(conv_table, dict):
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, None, None, (), "Incomplete unit conversion inputs.")

    pair_key = f"{source_unit}->{target_unit}"
    if pair_key not in conv_table:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, None, None, (), f"Missing conversion factor '{pair_key}'.")

    factor_entry = conv_table[pair_key]
    try:
        dec_val = Decimal(str(source_val))
        dec_factor = Decimal(str(factor_entry))
    except InvalidOperation:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, None, None, (), "Invalid decimal conversion input.")

    expected_decimal = dec_val * dec_factor
    if expected_decimal != expected_decimal.to_integral_value():
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, None, None, (), "Canonical conversion is non-integral.")
    expected = {"value": int(expected_decimal), "unit": target_unit}

    obs_val, err_v = _find_observation(obs_by_path, observed_val_path, require_independent=False)
    obs_unit, err_u = _find_observation(obs_by_path, observed_unit_path, require_independent=False)
    if err_v or err_u or obs_val is None or obs_unit is None:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, expected, None, (), err_v or err_u or "Missing observation.")

    observed = {"value": obs_val.value, "unit": obs_unit.value}
    passed = _is_strict_int(obs_val.value) and obs_val.value == expected["value"] and obs_unit.value == target_unit
    return RuleEvalOutput(
        RuleStatus.PASS if passed else RuleStatus.FAIL,
        expected,
        observed,
        (obs_val.id, obs_unit.id),
        "Canonical unit conversion matches." if passed else f"Expected {expected}, observed {observed}.",
    )


def _eval_half_up_rounding(
    rule: RuleSpec,
    scenario: Scenario,
    fixture: FixtureSnapshot,
    obs_by_path: dict[str, Observation],
) -> RuleEvalOutput:
    raw_lines_key = str(rule.config.get("raw_lines_fact_key", "raw_amounts"))
    scale_str = str(rule.config.get("quantum", "0.01"))
    minor_factor = int(rule.config.get("minor_units_per_major", 100))
    observed_minor_path = str(rule.config.get("observed_minor_path", "observed.rounded_minor"))

    has_lines, raw_lines = _lookup_path(scenario.expected_facts, raw_lines_key)
    if not has_lines or not isinstance(raw_lines, list) or not raw_lines:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, None, None, (), "Missing raw decimal line amounts.")

    try:
        quantum = Decimal(scale_str)
        raw_sum = sum((Decimal(str(item)) for item in raw_lines), Decimal("0"))
        rounded_major = raw_sum.quantize(quantum, rounding=ROUND_HALF_UP)
        expected_minor = int(rounded_major * minor_factor)
    except InvalidOperation:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, None, None, (), "Invalid decimal rounding value.")

    obs, err = _find_observation(obs_by_path, observed_minor_path, require_independent=False)
    if err or obs is None:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, expected_minor, None, (), err or "Missing observation.")

    passed = _is_strict_int(obs.value) and obs.value == expected_minor
    return RuleEvalOutput(
        RuleStatus.PASS if passed else RuleStatus.FAIL,
        expected_minor,
        obs.value,
        (obs.id,),
        "Half-up rounding matches boundary." if passed else f"Expected {expected_minor}, observed {obs.value!r}.",
    )


def _eval_ordered_unique_ids(
    rule: RuleSpec,
    scenario: Scenario,
    fixture: FixtureSnapshot,
    obs_by_path: dict[str, Observation],
) -> RuleEvalOutput:
    snapshot_key = str(rule.config.get("snapshot_fact_key", "expected_ordered_records"))
    observed_ids_path = str(rule.config.get("observed_ids_path", "observed.ordered_ids"))

    has_snap, records = _lookup_path(scenario.expected_facts, snapshot_key)
    if not has_snap or not isinstance(records, list):
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, None, None, (), "Missing frozen snapshot records.")

    expected_ids = [
        str(rec["id"])
        for rec in sorted(records, key=lambda r: (str(r["sort_key"]), str(r["id"])))
    ]

    obs, err = _find_observation(obs_by_path, observed_ids_path, require_independent=False)
    if err or obs is None:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, expected_ids, None, (), err or "Missing observation.")

    if not isinstance(obs.value, list):
        return RuleEvalOutput(RuleStatus.FAIL, expected_ids, obs.value, (obs.id,), "Observed IDs must be a list.")

    observed_ids = [str(x) for x in obs.value]
    passed = observed_ids == expected_ids
    if passed:
        note = "All expected IDs returned once in ascending order."
    elif len(observed_ids) != len(set(observed_ids)):
        note = f"Duplicate IDs detected in {observed_ids}."
    elif set(observed_ids) != set(expected_ids):
        missing = sorted(set(expected_ids) - set(observed_ids))
        extra = sorted(set(observed_ids) - set(expected_ids))
        note = f"ID set mismatch (missing={missing}, extra={extra})."
    else:
        note = f"Ordering violation: expected {expected_ids}, observed {observed_ids}."
    return RuleEvalOutput(RuleStatus.PASS if passed else RuleStatus.FAIL, expected_ids, observed_ids, (obs.id,), note)


def _eval_state_action_matrix(
    rule: RuleSpec,
    scenario: Scenario,
    fixture: FixtureSnapshot,
    obs_by_path: dict[str, Observation],
) -> RuleEvalOutput:
    matrix_path = str(rule.config.get("matrix_path", "state_action_matrix"))
    observed_state_path = str(rule.config.get("observed_state_path", "observed.state"))
    observed_actions_path = str(rule.config.get("observed_actions_path", "observed.allowed_actions"))

    has_matrix, matrix = _lookup_path(fixture.data, matrix_path)
    if not has_matrix or not isinstance(matrix, dict):
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, None, None, (), "Missing state-to-action matrix.")

    obs_state, err_s = _find_observation(obs_by_path, observed_state_path, require_independent=False)
    obs_actions, err_a = _find_observation(obs_by_path, observed_actions_path, require_independent=False)
    if err_s or err_a or obs_state is None or obs_actions is None:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, matrix, None, (), err_s or err_a or "Missing state observations.")

    state_name = str(obs_state.value)
    if not isinstance(obs_actions.value, list):
        return RuleEvalOutput(
            RuleStatus.FAIL,
            matrix.get(state_name),
            obs_actions.value,
            (obs_state.id, obs_actions.id),
            "Observed allowed_actions must be a list.",
        )

    observed_actions = sorted({str(a) for a in obs_actions.value})
    if state_name not in matrix:
        return RuleEvalOutput(
            RuleStatus.FAIL,
            "mapped_state_required",
            {"state": state_name, "allowed_actions": observed_actions},
            (obs_state.id, obs_actions.id),
            f"Unknown state '{state_name}' requires review; unmapped actions are not allowed.",
        )

    expected_actions = sorted({str(a) for a in matrix[state_name]})
    passed = observed_actions == expected_actions
    return RuleEvalOutput(
        RuleStatus.PASS if passed else RuleStatus.FAIL,
        {"state": state_name, "allowed_actions": expected_actions},
        {"state": state_name, "allowed_actions": observed_actions},
        (obs_state.id, obs_actions.id),
        "State-to-action matrix preserved."
        if passed
        else f"State '{state_name}' expected actions {expected_actions}, observed {observed_actions}.",
    )


def _eval_downstream_effects_once(
    rule: RuleSpec,
    scenario: Scenario,
    fixture: FixtureSnapshot,
    obs_by_path: dict[str, Observation],
) -> RuleEvalOutput:
    req_key = str(rule.config.get("required_effects_fact_key", "required_effects"))
    observed_path = str(rule.config.get("observed_effects_path", "ledger.downstream_effects"))
    require_indep = bool(rule.config.get("require_independent_observer", True))

    has_req, required_effects = _lookup_path(scenario.expected_facts, req_key)
    if not has_req or not isinstance(required_effects, list) or not required_effects:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, None, None, (), "Missing required downstream effects.")

    obs, err = _find_observation(obs_by_path, observed_path, require_independent=require_indep)
    if err or obs is None:
        return RuleEvalOutput(RuleStatus.INCONCLUSIVE, required_effects, None, (), err or "Missing observation.")
    if not isinstance(obs.value, dict):
        return RuleEvalOutput(
            RuleStatus.FAIL,
            {str(e): 1 for e in required_effects},
            obs.value,
            (obs.id,),
            "Downstream effects observation must be a mapping of effect -> count.",
        )

    expected = {str(e): 1 for e in required_effects}
    mismatches = [
        f"{eff}: expected 1, observed {obs.value.get(eff, 0)!r}"
        for eff in expected
        if not _is_strict_int(obs.value.get(eff, 0)) or obs.value.get(eff, 0) != 1
    ]
    passed = len(mismatches) == 0
    return RuleEvalOutput(
        RuleStatus.PASS if passed else RuleStatus.FAIL,
        expected,
        obs.value,
        (obs.id,),
        "All required downstream effects occurred exactly once." if passed else "; ".join(mismatches),
    )


_DISPATCH = {
    "field_equals": _eval_field_equals,
    "reference_sum": _eval_reference_sum,
    "effect_counts": _eval_effect_counts,
    "unit_conversion": _eval_unit_conversion,
    "half_up_rounding": _eval_half_up_rounding,
    "ordered_unique_ids": _eval_ordered_unique_ids,
    "state_action_matrix": _eval_state_action_matrix,
    "downstream_effects_once": _eval_downstream_effects_once,
}


def evaluate_single_rule(
    rule: RuleSpec,
    scenario: Scenario,
    fixture: FixtureSnapshot,
    observations: list[Observation],
) -> RuleEvalOutput:
    """Evaluate a single declarative rule against observations for one execution."""
    obs_by_path = {obs.field_path: obs for obs in observations}
    handler = _DISPATCH[rule.evaluator_kind]
    return handler(rule, scenario, fixture, obs_by_path)
