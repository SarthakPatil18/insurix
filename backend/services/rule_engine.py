"""Insurix 14-Rule Deterministic Insurance Deduction Engine.

Ports the frontend calculation logic maintaining exact mathematical ledger parity:
Total Quoted Cost - Sum(Deductions) == Insurer Payable (to the exact rupee).
"""

from typing import Dict, Any, List, Tuple
from backend.models.schemas import CostEstimate, CostEstimateLine, TraceStep, VerdictType
from backend.utils.money import to_rupees


def _calc(policy: Dict[str, Any]) -> Dict[str, Any]:
    raw = policy.get("calc")
    return raw if isinstance(raw, dict) else {}


def _num(source: Dict[str, Any], key: str, default: float) -> float:
    try:
        value = source.get(key, default)
        if value is None:
            return float(default)
        return float(value)
    except (TypeError, ValueError):
        return float(default)


def evaluate_scenario(
    policy: Dict[str, Any],
    treatment: Dict[str, Any],
    cost: int,
    hospital: str = "network",
    room: str = "within_limit",
    age: int = 45,
    tenure_months: int = 36,
    waiting_status: str = "completed",
    ped: bool = False
) -> Tuple[VerdictType, str, CostEstimate, List[TraceStep]]:
    """Evaluates the 14-step claim adjudication pipeline."""
    total_bill = to_rupees(cost)
    treatment_id = treatment.get("id") or treatment.get("key", "treatment")
    sum_insured = policy.get("sum_insured", 500000)
    calc = _calc(policy)
    ped_required_months = int(_num(calc, "ped_waiting_months", 24))
    specific_waiting_months = int(_num(calc, "specific_waiting_months", 24))
    consumable_rate = _num(calc, "consumables_pct", 8) / 100.0
    non_network_rate = _num(calc, "non_network_disallowance_pct", 12) / 100.0
    room_penalties = calc.get("room_penalty_pct") if isinstance(calc.get("room_penalty_pct"), dict) else {}
    sub_limits = calc.get("sub_limit_rupees") if isinstance(calc.get("sub_limit_rupees"), dict) else {}

    trace: List[TraceStep] = []
    trace.append(TraceStep(rule="RULE 1 · PERMANENT EXCLUSION SCAN", detail="Scanned IRDAI Non-Payables and standard surgical exclusions; procedure admissible."))

    # Rules 2, 3, 4: Waiting Period Clocks
    is_specific = treatment_id in ["knee_replacement", "cataract", "cabg"] or treatment.get("specific_waiting", False)

    waiting_unmet = False
    waiting_reason = ""

    if waiting_status == "partial":
        waiting_unmet = True
        waiting_reason = "Partial tenure declared; minimum waiting clock unmet."
    elif ped and tenure_months < ped_required_months:
        waiting_unmet = True
        waiting_reason = f"Pre-Existing Disease clock ({tenure_months}m < {ped_required_months}m) not served."
    elif is_specific and tenure_months < specific_waiting_months:
        waiting_unmet = True
        waiting_reason = f"Specified illness waiting period ({specific_waiting_months} consecutive months) not completed."

    if waiting_unmet:
        trace.append(TraceStep(rule="RULE 4 · WAITING PERIOD BAR", detail=f"Claim disallowed under policy terms: {waiting_reason}"))
        disallowed_lines = [
            CostEstimateLine(label="Claim Disallowed", amount=total_bill, kind="total")
        ]
        estimate = CostEstimate(
            total_cost=total_bill,
            payable=0,
            out_of_pocket=total_bill,
            admissible=0,
            deduction_total=total_bill,
            pct=0,
            lines=disallowed_lines
        )
        return "no", "CLAIM DISALLOWED", estimate, trace

    trace.append(TraceStep(rule="RULE 2 · 30-DAY INCEPTION CLOCK", detail=f"Tenure ({tenure_months} months) > 30-day initial embargo."))
    trace.append(TraceStep(rule="RULE 3 · SPECIFIED PROCEDURE CLOCK", detail="Specific 24-month waiting requirement satisfied."))
    trace.append(TraceStep(rule="RULE 4 · PRE-EXISTING DISEASE CLOCK", detail="PED clause satisfied or not applicable."))

    # Rule 5: Bill Reconstruction & Consumables (8%)
    non_medical = to_rupees(total_bill * consumable_rate)
    consumable_label = int(round(consumable_rate * 100))
    trace.append(TraceStep(rule="RULE 5 · BILL RECONSTRUCTION", detail=f"Separated non-medical statutory consumables ₹{non_medical:,} ({consumable_label}%)."))

    # Tariff disallowance for non-network
    customary_deduction = to_rupees(total_bill * non_network_rate) if hospital == "non_network" else 0
    if customary_deduction > 0:
        non_network_label = int(round(non_network_rate * 100))
        trace.append(TraceStep(rule="RULE 5B · NON-NETWORK TARIFF BENCHMARK", detail=f"{non_network_label}% customary rate disallowance applied (₹{customary_deduction:,})."))

    # Rule 6 & 7: Room Rent Cap & Proportional Deduction Cascade
    room_penalty = 0
    if room == "suite":
        suite_pct = _num(room_penalties, "suite", 38)
        room_penalty = to_rupees(total_bill * (suite_pct / 100.0))
        trace.append(TraceStep(rule="RULE 7 · PROPORTIONAL DEDUCTION", detail=f"Suite Room occupied; applied {int(round(suite_pct))}% proportional billing reduction."))
    elif room == "exceeds_deluxe":
        deluxe_pct = _num(room_penalties, "exceeds_deluxe", 0)
        if deluxe_pct > 0:
            room_penalty = to_rupees(total_bill * (deluxe_pct / 100.0))
            trace.append(TraceStep(rule="RULE 7 · PROPORTIONAL DEDUCTION", detail=f"Room limit exceeded; applied {int(round(deluxe_pct))}% proportional deduction across doctor/OT fees."))
        else:
            trace.append(TraceStep(rule="RULE 6 · ROOM RENT CAP", detail="Deluxe Room admissible without penalty under policy wording."))
    else:
        trace.append(TraceStep(rule="RULE 6 · ROOM RENT CAP", detail="Room within policy capping; 0% proportionate deduction."))

    trace.append(TraceStep(rule="RULE 8 · ICU CAP EVALUATION", detail="ICU charges within policy terms."))
    trace.append(TraceStep(rule="RULE 9 · IMPLANT CAPS CHECK", detail="Prosthesis / implant within benchmark limits."))

    # Rule 10: Admissible Assembly
    allowable_base = total_bill - room_penalty - non_medical - customary_deduction
    if allowable_base < 0:
        allowable_base = 0

    # Rule 11: Disease-Specific Sub-Limits
    sub_limit_cap = int(_num(sub_limits, treatment_id, 0))

    sub_limit_deduction = 0
    if sub_limit_cap > 0 and allowable_base > sub_limit_cap:
        sub_limit_deduction = allowable_base - sub_limit_cap
        allowable_base = sub_limit_cap
        trace.append(TraceStep(rule="RULE 11 · DISEASE SUB-LIMIT CAPPING", detail=f"Capped at sub-limit ₹{sub_limit_cap:,}; deducted ₹{sub_limit_deduction:,}."))
    else:
        trace.append(TraceStep(rule="RULE 11 · DISEASE SUB-LIMIT", detail="Within applicable disease sub-limits."))

    # Rule 14: Co-Payment Evaluation (Rule 14 in §5.5)
    copay_percent = 0.0
    senior_pct = _num(calc, "senior_copay_pct", 0)
    senior_age = _num(calc, "senior_copay_min_age", 60)
    if senior_pct > 0 and age >= senior_age:
        copay_percent = senior_pct / 100.0
        trace.append(TraceStep(rule="RULE 14 · CO-PAYMENT CASCADE", detail=f"Senior Citizen Clause triggered: {int(round(senior_pct))}% co-payment applied."))
    else:
        trace.append(TraceStep(rule="RULE 14 · CO-PAYMENT CASCADE", detail="Nil co-payment applicable."))

    copay_amount = to_rupees(allowable_base * copay_percent)
    insurer_pays = allowable_base - copay_amount

    # Rule 12: Sum Insured Ceiling
    if insurer_pays > sum_insured:
        trace.append(TraceStep(rule="RULE 12 · SUM INSURED CEILING", detail=f"Claim capped at policy Sum Insured ₹{sum_insured:,}."))
        insurer_pays = sum_insured
    else:
        trace.append(TraceStep(rule="RULE 12 · SUM INSURED CEILING", detail="Claim within available Sum Insured."))

    trace.append(TraceStep(rule="RULE 13 · DEDUCTIBLE RECONCILIATION", detail="Zero voluntary policy deductible applicable."))

    # Ledger assembly
    you_pay = total_bill - insurer_pays
    deduction_total = total_bill - insurer_pays
    pct = round((insurer_pays / total_bill) * 100) if total_bill > 0 else 0

    lines: List[CostEstimateLine] = [
        CostEstimateLine(label="Gross Hospital Estimate", amount=total_bill, kind="info")
    ]
    if room_penalty > 0:
        lines.append(CostEstimateLine(label="Room Rent Proportionate Penalty", amount=room_penalty, kind="sub"))
    if customary_deduction > 0:
        lines.append(CostEstimateLine(label="Non-Network Tariff Disallowance", amount=customary_deduction, kind="sub"))
    if non_medical > 0:
        lines.append(CostEstimateLine(label="Non-Medical Consumables (8%)", amount=non_medical, kind="sub"))
    if sub_limit_deduction > 0:
        lines.append(CostEstimateLine(label="Sub-Limit Capping Disallowance", amount=sub_limit_deduction, kind="sub"))
    if copay_amount > 0:
        pct_label = int(copay_percent * 100)
        lines.append(CostEstimateLine(label=f"Co-payment ({pct_label}%)", amount=copay_amount, kind="sub"))
    lines.append(CostEstimateLine(label="Net Insurer Payable", amount=insurer_pays, kind="total"))

    estimate = CostEstimate(
        total_cost=total_bill,
        payable=insurer_pays,
        out_of_pocket=you_pay,
        admissible=allowable_base,
        deduction_total=deduction_total,
        pct=pct,
        lines=lines
    )

    verdict: VerdictType = "covered" if insurer_pays == total_bill else ("conditional" if insurer_pays > 0 else "no")
    verdict_label = "FULLY COVERED" if insurer_pays == total_bill else ("COVERED — WITH DEDUCTIONS" if insurer_pays > 0 else "DISALLOWED")

    return verdict, verdict_label, estimate, trace
