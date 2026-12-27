"""Private, read-only explanations of the monthly ledger."""

import json
import re
import statistics as st
import subprocess
import sys
from calendar import monthrange
from collections import defaultdict
from datetime import date
from decimal import ROUND_HALF_UP
from decimal import Decimal as D
from pathlib import Path
from random import Random
from threading import Lock

from ..config import get_settings
from ..taxonomy import DINING, LEISURE, GROCERIES
from .monthly import month_report, monthly_balance_summary, shift_month

LOCK = Lock()
ZERO = D(0)


def eur(value):
    if value is None:
        return "unavailable"
    amount = D(value).quantize(D("0.01"), rounding=ROUND_HALF_UP)
    return f"{amount:,.2f}".translate(str.maketrans(",.", ".,")) + " €"


def covered(report):
    dates = sorted(t["date"] for t in report["transactions"])
    year, month = map(int, report["month"].split("-"))
    return report["forecast"]["closed_month"] and (
        report["assumptions"]["coverage_confirmed"]
        or bool(
            dates
            and int(dates[0][-2:]) <= 5
            and int(dates[-1][-2:]) >= monthrange(year, month)[1] - 4
        )
    )


def parts(rows, flexible=False):
    totals = defaultdict(D)
    evidence = defaultdict(list)
    for tx in rows:
        for part in tx["allocations"]:
            key = part["path"][0]
            if flexible and (
                part["bucket"] == "commitments"
                or part["priority"] == "essential"
                or (key not in (DINING, LEISURE) and part["priority"] != "reducible")
                or re.search(
                    r"amazon|amzn", (tx["merchant_name"] or "") + " " + tx["description"], re.I
                )
            ):
                continue
            totals[key] += D(part["net"])
            evidence[key].append(tx)
    return totals, evidence


def model_path():
    settings = get_settings()
    hub = settings.model_directory / "huggingface" / "hub"
    snapshots = hub / ("models--" + settings.teacher_model.replace("/", "--")) / "snapshots"
    return next(
        (
            p
            for p in sorted(snapshots.glob("*"))
            if (p / "config.json").is_file() and any(p.glob("*.safetensors"))
        ),
        None,
    )


def behaviour(rows, history, add):
    # Compare purchases within the same category, excluding fixed costs and credits.
    def purchases(items):
        return [
            t
            for t in items
            if len(t["allocations"]) == 1
            and t["allocations"][0]["bucket"] != "commitments"
            and D(t["amount"]) < 0
        ]

    previous = purchases(history)
    current = purchases(rows)
    if len(previous) < 30 or not current:
        return
    import numpy as np
    from sklearn.cluster import KMeans
    from sklearn.ensemble import IsolationForest
    from threadpoolctl import threadpool_limits

    def features(items):
        return np.array(
            [
                [np.log1p(float(-D(t["amount"]))), date.fromisoformat(t["date"]).weekday() / 6]
                for t in items
            ]
        )

    x, y = features(previous), features(current)
    if len(np.unique(x, axis=0)) < 3:
        return
    with threadpool_limits(limits=1):
        clusters = KMeans(n_clusters=3, random_state=17, n_init=5).fit(x)
        top = int(clusters.cluster_centers_[:, 0].argmax())
        large = [t for t, label in zip(current, clusters.predict(y), strict=True) if label == top]
        flags = (
            IsolationForest(random_state=17, n_estimators=60, contamination=0.05).fit(x).predict(y)
        )
    if large:
        total = sum(-D(t["amount"]) for t in large)
        add(
            "behaviour",
            "Your biggest purchases",
            f"Your {len(large)} larger purchases added up to {eur(total)} before refunds. The largest was {eur(max(-D(t['amount']) for t in large))}. Check these receipts before cutting everyday spending.",
            "K-means groups single-category purchases by log amount and weekday. Credits and scheduled bills are excluded.",
            large,
            confidence="Moderate",
            impact=total,
        )
    for tx, flag in sorted(zip(current, flags, strict=True), key=lambda pair: D(pair[0]["amount"])):
        if flag != -1 or any(
            t.get("refund_of") == tx["id"]
            or (t["type"] == "refund" and D(t["amount"]) == -D(tx["amount"]))
            for t in rows
        ):
            continue
        category = tx["allocations"][0]["path"][0]
        peers = [t for t in previous if t["allocations"][0]["path"][0] == category]
        if len(peers) < 8:
            continue
        values = [-D(t["amount"]) for t in peers]
        mid = st.median(values)
        mad = st.median(abs(v - mid) for v in values)
        if -D(tx["amount"]) > mid + max(D(10), 5 * mad):
            add(
                "unusual",
                "Unusual purchase",
                f"{category} · {eur(-D(tx['amount']))} compared with a typical purchase of {eur(mid)}. Check the receipt.",
                "Isolation Forest flag plus a gap above the category median exceeding both €10 and five median absolute deviations.",
                [tx, *peers],
                "risk",
                "Moderate",
                -D(tx["amount"]),
            )
            break


def purchase_comparison(category, rows, history, through):
    def purchases(items):
        result = []
        for tx in items:
            if through and int(tx["date"][-2:]) > through:
                continue
            amount = sum(
                (
                    D(p["net"])
                    for p in tx["allocations"]
                    if p["path"][0] == category and p["bucket"] != "commitments"
                ),
                ZERO,
            )
            if amount > 0:
                result.append((tx, amount))
        return result

    current = purchases(rows)
    previous = [purchases(h["transactions"]) for h in history[-3:]]
    if not current or sum(bool(group) for group in previous) < 2:
        return None
    prior = [item for group in previous for item in group]
    total = sum(v for _, v in current)
    prior_total = sum(v for _, v in prior)
    avg = prior_total / len(previous)
    price, old_price = total / len(current), prior_total / len(prior)
    count = D(len(prior)) / len(previous)
    period = "the full month" if not through else f"days 1–{through}"
    gap = total - avg
    change = (
        f"{abs(gap / avg):.0%} {'more' if gap > 0 else 'less'}"
        if abs(gap / avg) >= D("0.01")
        else "about the same"
    )
    frequency = "fewer" if len(current) < count else "more" if len(current) > count else "as many"
    size = "larger" if price > old_price else "smaller" if price < old_price else "similar"
    title = f"{category} · {frequency} purchases, {size} amounts"
    text = (
        f"You spent {eur(total)} on {category.lower()} during {period}, {change} compared with "
        f"{eur(avg)} on average in the same period of the previous {len(previous)} covered months. "
        f"You made {len(current)} purchases compared with {count:.1f} on average. "
        f"Each averaged {eur(price)}, previously {eur(old_price)}."
    )
    biggest = max(current, key=lambda x: x[1])
    shop = (biggest[0]["merchant_name"] or "").split("/")[0].strip()
    if shop and len(shop) < 32 and biggest[1] >= total * D(".25"):
        text += f" The largest was {eur(biggest[1])} at {shop}."
    return title, text, [t for t, _ in current + prior], gap


def installment_changes(outlook, upcoming, add):
    for before, after in zip(outlook, outlook[1:]):
        old, new = upcoming[before["month"]], upcoming[after["month"]]
        reduction = sum(old.values(), ZERO) - sum(new.values(), ZERO)
        fixed_delta = D(before["fixed"]) - D(after["fixed"])
        if reduction <= 0 or fixed_delta <= 0:
            continue
        removed = [f"{k} ({eur(v)})" for k, v in sorted(old.items()) if k not in new]
        if not removed:
            continue
        label = date.fromisoformat(after["month"] + "-01").strftime("%B")
        prev = date.fromisoformat(before["month"] + "-01").strftime("%B")
        add(
            "relief" + after["month"],
            f"{eur(fixed_delta)} less in fixed payments in {label}",
            f"Fixed payments drop from {eur(before['fixed'])} in {prev} to {eur(after['fixed'])} in {label}. "
            f"These installments are due in {prev} but not in {label}: {', '.join(removed)}. "
            f"Installments fall by {eur(reduction)} overall."
            + (
                f" Other fixed bills {'rise' if reduction > fixed_delta else 'fall'} by {eur(abs(reduction - fixed_delta))}."
                if reduction != fixed_delta
                else ""
            ),
            "The headline compares all fixed payments across these two months. Other bills can also shift between months. Check the schedule before committing the difference.",
            confidence="Estimate",
            impact=fixed_delta,
        )


def insights(db, month, today):
    current = today.replace(day=1)
    report = month_report(db, month, today, private=True)
    actual, forecast, assumptions = report["actual"], report["forecast"], report["assumptions"]
    rows = report["transactions"]
    balance = monthly_balance_summary(db, month, today, forecast)
    history = [
        month_report(db, shift_month(month, -i), today, private=True) for i in range(6, 0, -1)
    ]
    history = [r for r in history if covered(r)]
    past = [tx for r in history for tx in r["transactions"]]
    cards = []
    evidence = {}

    def add(key, title, text, method, sources=(), group="insight", confidence="High", impact=None):
        ids = list(dict.fromkeys(t["id"] for t in sources))
        for tx in sources:
            evidence[tx["id"]] = dict(
                date=tx["date"], label=tx["merchant_name"] or tx["description"], amount=tx["amount"]
            )
        cards.append(
            dict(
                id=key,
                title=title,
                text=text,
                method=method,
                sources=ids,
                group=group,
                confidence=confidence,
                impact=str(impact) if impact is not None else None,
                importance="High"
                if group == "risk" or (impact is not None and abs(impact) >= 100)
                else "Normal",
            )
        )

    closed = forecast["closed_month"]
    through = max((int(t["date"][-2:]) for t in rows), default=today.day)
    projected = forecast["surplus"]
    summary = f"You received {eur(actual['income'])} and spent {eur(actual['net'])} after refunds."
    if not rows:
        summary = "No income or spending has been imported for this month."
    elif not closed:
        summary = f"Through {month.strftime('%B')} {through}, you received {eur(actual['income'])} and spent {eur(actual['net'])} after refunds."
    if not closed:
        if projected is None:
            summary += " Set income and living estimates to complete your forecast."
        else:
            remaining = D(forecast["remaining_income"])
            if remaining:
                summary += f" You expect another {eur(remaining)} in income."
            items = [
                (forecast["remaining_living"], "everyday costs"),
                (forecast["scheduled_expenses"], "unpaid bills"),
                (assumptions["planned_one_off"], "one-off plans"),
            ]
            breakdown = " and ".join(f"{eur(v)} for {label}" for v, label in items if D(v) > 0)
            if D(forecast["remaining_cashback"]):
                summary += f" You expect {breakdown or 'no further expenses'}, with {eur(forecast['remaining_cashback'])} cashback still to come."
            elif breakdown:
                summary += f" You still expect to spend {eur(forecast['remaining_expenses'])} — {breakdown}."
            if D(projected) > 0:
                summary += f" An extra unplanned expense above {eur(projected)} would put this month’s spending above income."
            elif D(projected) < 0:
                summary += (
                    f" You would need {eur(-D(projected))} from existing savings to cover the gap."
                )
    if rows:
        add(
            "health",
            "Monthly cash flow",
            summary,
            "Finalized EUR entries. Refunds and cashback reduce spending. Transfers are excluded.",
            rows,
        )
    if not closed and projected is not None:
        add(
            "forecast",
            "Month-end outlook",
            f"Projected monthly result: {eur(projected)}. Estimated closing balance: {eur(balance['month_end'])}.",
            "The closing balance applies only unpaid expenses and remaining income to known balances.",
            rows,
            "risk" if D(projected) < 0 else "insight",
            "Estimate",
            D(projected),
        )
    living = [t for t in rows if any(p["bucket"] == "living" for p in t["allocations"])]
    if rows or assumptions["living_estimate"] is not None:
        add(
            "living",
            "Living expenses",
            f"{eur(actual['living'])} spent on everyday costs. Monthly estimate: {eur(assumptions['living_estimate'])}. Still expected: {eur(forecast['remaining_living'])}.",
            ("Only the unused part of your manual estimate is added."
             if assumptions.get("living_override") is not None else
             "The forecast estimates remaining days separately for regular living costs. Linked commitments and one-offs are excluded."),
            living,
            confidence="Estimate",
            impact=D(actual["living"]),
        )
    for idx, category in enumerate((GROCERIES, DINING)):
        comparison = purchase_comparison(category, rows, history, None if closed else through)
        if comparison:
            title, text, support, gap = comparison
            add(
                f"category{idx}",
                title,
                text,
                "Purchases before refunds. Each receipt counts once, using only the amount in this category. Fixed payments are excluded.",
                support,
                confidence="Moderate",
                impact=gap,
            )
    totals, sources = parts(rows)
    largest = sorted(((k, v) for k, v in totals.items() if v > 0), key=lambda x: -x[1])[:3]
    if largest:
        add(
            "largest",
            "Where most of your money went",
            "Your largest expenses by category were "
            + ", ".join(f"{k} ({eur(v)})" for k, v in largest)
            + ".",
            "Net spending by category. Refunds without a linked purchase reduce total spending separately.",
            [t for k, _ in largest for t in sources[k]],
        )
    for index, bonus in enumerate(forecast["cashbacks"]):
        state = bonus["status"]
        details = {
            "received": "Cashback received. It has already reduced your recorded spending.",
            "expected": "Cashback expected. It reduces your projected spending only.",
            "ambiguous": "Multiple matches are possible. Check your statement before relying on this cashback.",
            "missing": "Cashback is overdue. Check the latest import. This credit is excluded from the forecast.",
            "unconfirmed": "The original charge is not yet confirmed. No cashback is assumed.",
        }
        add(
            f"cashback{index}",
            f"{bonus['name']} · {eur(bonus['amount'])} cashback",
            f"{bonus['date']} · {details[state]}",
            "Matches use the payment account, cashback amount and expected credit date within one day.",
            [t for t in rows if t["id"] in (bonus["transaction_id"], bonus["payment_id"])],
            "insight" if state in ("received", "expected") else "risk",
            confidence="Estimate" if state == "expected" else "High",
        )
    if forecast["matched"] or forecast["due"]:
        linked = {x["transaction_id"] for x in forecast["matched"]}
        add(
            "fixed",
            "Recurring payments",
            f"You paid {eur(actual['recurring'])} in recurring costs after refunds. "
            + (
                f"Still due this month: "
                + ", ".join(
                    f"{b['name']} ({eur(b['amount'])} on {date.fromisoformat(b['due']).strftime('%b %d')})"
                    for b in forecast["due"]
                )
                + "."
                if forecast["due"]
                else "No further payments are included for this month."
            ),
            "Confirmed schedules minus linked payments. Bookings count in the month they post.",
            [t for t in rows if t["id"] in linked],
            impact=D(actual["recurring"]),
        )
        for i, bill in enumerate(forecast["matched"]):
            if (
                bill.get("scheduled_amount")
                and abs(D(bill["amount"]) - D(bill["scheduled_amount"])) >= 1
            ):
                add(
                    f"price{i}",
                    f"{bill['name']} differs from your plan by {eur(abs(D(bill['amount']) - D(bill['scheduled_amount'])))}",
                    f"You paid {eur(bill['amount'])}, but your plan says {eur(bill['scheduled_amount'])}. This month already uses the actual payment. If the new price continues, update the plan for future months.",
                    "Booked amount compared with the current plan. A difference does not establish a permanent price change.",
                    [t for t in rows if t["id"] == bill["transaction_id"]],
                    "risk",
                    "High",
                    D(bill["amount"]) - D(bill["scheduled_amount"]),
                )
    unclear = [t for t in rows if any(p["path"][0] == "Uncategorized" for p in t["allocations"])]
    pending = [b["name"] for b in forecast["due"] if b.get("ambiguous") or b["overdue"]]
    same_day = defaultdict(list)
    for tx in rows:
        if tx["type"] in ("expense", "fee") and tx["merchant_name"]:
            same_day[tx["date"], tx["merchant_name"], tx["amount"]].append(tx)
    repeated = [t for group in same_day.values() if len(group) > 1 for t in group]
    if repeated:
        add(
            "duplicates",
            "Similar payments to check",
            f"{len(repeated)} entries share a date, merchant and amount with another payment. They may be separate purchases.",
            "Compare the original receipts and accounts. No entries are removed from the totals.",
            repeated,
            "risk",
            "Exploratory",
        )
    if unclear or pending:
        add(
            "quality",
            "Review the records",
            (
                f"{len(unclear)} entries worth {eur(sum((D(p['net']) for t in unclear for p in t['allocations'] if p['path'][0] == 'Uncategorized'), ZERO))} have no category. They already count toward spending. "
                if unclear
                else ""
            )
            + (
                f"Check whether you already paid {', '.join(pending)}. The forecast still includes these bills."
                if pending
                else ""
            ),
            "Check for missing imports or already paid bills before changing your plan.",
            unclear,
            "risk",
        )
    if len(history) >= 2:
        if rows:
            samples = [
                [t for t in h["transactions"] if closed or int(t["date"][-2:]) <= through]
                for h in history[-3:]
            ]
            avg_in = st.mean(
                sum(
                    (
                        D(t["amount"])
                        for t in sample
                        if t["type"] == "income" and D(t["amount"]) > 0
                    ),
                    ZERO,
                )
                for sample in samples
            )
            avg_out = st.mean(sum(parts(sample)[0].values(), ZERO) for sample in samples)
            diff = D(actual["surplus"]) - (avg_in - avg_out)
            add(
                "change",
                "Why your surplus changed",
                f"Compared with the same period in the last {len(samples)} covered months, you have {eur(abs(diff))} {'more' if diff >= 0 else 'less'} left. You received {eur(abs(D(actual['income']) - avg_in))} {'more' if D(actual['income']) >= avg_in else 'less'} and spent {eur(abs(D(actual['net']) - avg_out))} {'more' if D(actual['net']) >= avg_out else 'less'}. Pay dates can affect this comparison.",
                f"Comparison with {len(samples)} covered months "
                + (
                    "in full."
                    if closed
                    else f"through day {through}, the last imported activity. Pay dates may differ."
                ),
                [*rows, *(t for sample in samples for t in sample)],
                confidence="Moderate",
                impact=diff,
            )
        incomes = [D(h["actual"]["income"]) for h in history]
        add(
            "income",
            "How reliable is your income average?",
            f"Your income averaged {eur(st.mean(incomes))} over {len(incomes)} months. "
            + (
                f"No income was recorded in {incomes.count(ZERO)} of them. If you started a new job, use only months with your current pay in Forecast settings."
                if ZERO in incomes
                else f"Your lowest month brought in {eur(min(incomes))} and your highest {eur(max(incomes))}."
            ),
            "Covered months only. Zero-income months are included.",
            [t for t in past if t["type"] == "income"],
            confidence="Moderate",
        )
        flex = [parts(h["transactions"], True) for h in history[-3:]]
        options = []
        for key in set().union(*(a.keys() for a, _ in flex)):
            values = [a[key] for a, _ in flex]
            if sum(v > 0 for v in values) >= 2:
                options.append((st.mean(values), key))
        for i, (avg, key) in enumerate(sorted(options, reverse=True)[:3]):
            if avg <= 0:
                continue
            saving = avg * D("0.20")
            already = parts(rows, True)[0][key]
            action = (
                f" You have {eur(avg - saving - already)} left under that limit this month."
                if not closed and ZERO <= already < avg - saving
                else ""
            )
            add(
                f"save{i}",
                f"Save {eur(saving)} a month on {key.lower()}",
                f"You spent an average of {eur(avg)} a month on {key.lower()} over {len(flex)} covered months. Try a monthly limit of {eur(avg - saving)}. That’s a 20% cut, worth {eur(saving * 12)} a year if repeated."
                + action,
                "Illustration using up to three covered months. Only repeated flexible categories, excluding commitments, essentials and Amazon.",
                [t for _, refs in flex for t in refs[key]],
                "action",
                "Estimate",
                saving,
            )
        behaviour(rows, past, add)
        if len(history) >= 4:
            x = [int(r["month"][:4]) * 12 + int(r["month"][-2:]) for r in history]
            slope = st.linear_regression(x, [float(r["actual"]["living"]) for r in history]).slope
            pay = st.linear_regression(x, list(map(float, incomes))).slope
            add(
                "trend",
                "Lifestyle trend",
                f"Across {len(history)} months, everyday costs {'rose' if slope >= 0 else 'fell'} by about {eur(str(abs(slope)))} per month. Income {'rose' if pay >= 0 else 'fell'} by about {eur(str(abs(pay)))} per month. A change of job or a gap in imports can distort this comparison.",
                "Linear slopes across covered months. Category settings and irregular income can affect both trends.",
                past,
                confidence="Moderate",
            )

    outlook = []
    if month == current:
        installments = defaultdict(lambda: defaultdict(D))
        cash = (
            balance["current"]
            if balance["current_known_accounts"] == balance["owned_accounts"]
            else None
        )
        closing = D(cash) if cash is not None else None
        for offset in range(6):
            r = (
                report
                if not offset
                else month_report(db, shift_month(month, offset), today, private=True)
            )
            f = r["forecast"]
            names = {
                entry["name"]
                for entry in r["commitments"]
                if entry["kind"] == "installment" and entry["end_mode"] in ("date", "installments")
            }
            for bill in f["due"] + f["matched"]:
                if bill["name"] in names:
                    installments[r["month"]][bill["name"]] += D(bill["amount"])
            if closing is not None and f["surplus"] is not None:
                closing += D(f["remaining_income"]) - D(f["remaining_expenses"])
            else:
                closing = None
            outlook.append(
                dict(
                    month=r["month"],
                    fixed=str(
                        D(f["scheduled_expenses"])
                        + D(r["actual"]["recurring"])
                        - D(f["remaining_cashback"])
                    ),
                    surplus=f["surplus"],
                    balance=str(closing) if closing is not None else None,
                )
            )
        installment_changes(outlook, installments, add)
        low = next((x for x in outlook if x["balance"] and D(x["balance"]) < 0), None)
        if low:
            add(
                "shortfall",
                "Projected shortfall",
                f"First negative closing balance in this projection: {low['month']} at {eur(low['balance'])}.",
                "Current portfolio plus cumulative unbooked cash flows. Check bill timing separately.",
                group="risk",
                confidence="Estimate",
                impact=D(low["balance"]),
            )
        if cash is not None and assumptions["living_estimate"] is not None:
            cost = D(assumptions["living_estimate"]) + st.mean([D(x["fixed"]) for x in outlook[1:]])
            if cost > 0:
                add(
                    "runway",
                    "How long could your savings cover your bills?",
                    f"{eur(cash)} covers about {max(ZERO, D(cash)) / cost:.1f} months at {eur(cost)} per month without new income.",
                    "Current balances divided by this month’s living estimate plus average scheduled costs over the next five months. Excludes unexpected purchases.",
                    confidence="Estimate",
                )
        if len(history) >= 5 and outlook[-1]["balance"] is not None:
            # Bootstrap paired residuals, keeping the planned schedule intact.
            draws = [D(r["actual"]["income"]) - D(r["actual"]["living"]) for r in history]
            mean = st.mean(draws)
            rng = Random(42)
            failures = 0
            for _ in range(1000):
                noise = ZERO
                for item in outlook[1:]:
                    noise += rng.choice(draws) - mean
                    if D(item["balance"]) + noise < 0:
                        failures += 1
                        break
            add(
                "risk",
                "Could your balance fall below zero?",
                (
                    f"In {failures} out of 1,000 simulated scenarios, your balance fell below zero at least once over the next five months."
                    if failures
                    else "Your projected balance stayed above zero or broke even in all 1,000 simulations. Unexpected expenses could still use up that buffer."
                ),
                "Monte Carlo resampling of historical income minus living costs, centered on the plan. Small sample, fixed bills unchanged. This is not a calibrated probability.",
                past,
                "risk" if failures else "insight",
                "Exploratory",
            )
    return dict(
        month=report["month"],
        summary=summary,
        history=[h["month"] for h in history],
        cards=cards,
        evidence=evidence,
        outlook=outlook,
        model=model_path() is not None,
        actual=actual,
        projected=projected,
        balance=balance["month_end"],
    )


def validated(raw, facts):
    result = json.loads(raw)
    ids = result["ids"]
    comment = result["comment"]
    if (
        not isinstance(ids, list)
        or not 1 <= len(ids) <= 3
        or any(k not in facts for k in ids)
        or not isinstance(comment, str)
        or not 1 <= len(comment) <= 500
        or re.search(r"[\d€$%£<>]|https?://", comment)
    ):
        return None
    return dict(ids=list(dict.fromkeys(ids)), comment=comment, model=True)


def answer(report, question, use_model):
    facts = {c["id"]: c["text"] for c in report["cards"]}
    q = question.casefold().translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٫", "0123456789."))
    if any(
        w in q
        for w in (
            "cut to save",
            "could i cut",
            "save more",
            "spend less",
            "حذف",
            "صرفه",
            "پس‌انداز بیشتر",
            "پس انداز بیشتر",
        )
    ):
        # A large bill or an anomaly is not evidence that it is safe to cut.
        facts = {k: v for k, v in facts.items() if k.startswith("save")}
        if not facts:
            return dict(
                ids=[],
                model=False,
                comment="No repeated flexible spending found across at least two covered months.",
            )
    numbers = re.findall(r"(?<![\d.,])\d{1,10}(?:[.,]\d{1,2})?(?![\d.,])", q)
    number = numbers[0] if len(numbers) == 1 else None
    if any(w in q for w in ("installment", "قسط", "اقساط")) and any(
        k.startswith("relief") for k in facts
    ):
        return dict(ids=[k for k in facts if k.startswith("relief")][:3], model=False, comment="")
    if number and any(
        k in q
        for k in ("buy", "afford", "خرید", "بخر", "کم", "کاهش", "drop", "less", "lower", "fall")
    ):
        amount = D(number.replace(",", "."))
        if any(k in q for k in ("income", "salary", "درآمد", "درامد", "حقوق")):
            if report["projected"] is not None and report["outlook"]:
                return dict(
                    ids=["forecast"],
                    model=False,
                    comment=f"If monthly income were {eur(amount)} lower, the monthly result would be {eur(D(report['projected']) - amount)}. Other costs held constant.",
                )
        elif report["outlook"] and any(k in q for k in ("buy", "afford", "خرید", "بخر")):
            first = next(
                (r for r in report["outlook"] if r["balance"] and D(r["balance"]) >= amount), None
            )
            msg = (
                f"First projected month end covering {eur(amount)}: {first['month']}. After purchase: {eur(D(first['balance']) - amount)}. No emergency reserve assumed."
                if first
                else "No month with a known sufficient closing balance in this projection."
            )
            return dict(ids=["forecast"] if "forecast" in facts else [], model=False, comment=msg)
    path = model_path()
    if use_model and path and facts and LOCK.acquire(blocking=False):
        try:
            run = subprocess.run(
                [sys.executable, str(Path(__file__).with_name("insight_worker.py"))],
                input=json.dumps(
                    dict(path=str(path.resolve()), context=dict(question=question, facts=facts))
                ).encode(),
                capture_output=True,
                timeout=150,
                check=True,
            )
            result = validated(
                run.stdout.decode().strip().removeprefix("```json").removesuffix("```"), facts
            )
            if result:
                return result
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError):
            pass
        finally:
            LOCK.release()
    intents = [
        (("cashback", "cash back", "کش بک", "کش‌بک"), ("cashback",)),
        (("why", "چرا"), ("change", "category", "trend")),
        (("save", "cut", "spend less", "پس انداز", "پس‌انداز", "حذف", "صرفه"), ("save",)),
        (("rent", "fixed", "subscription", "قسط", "اجاره", "ثابت"), ("fixed", "price", "relief")),
        (("income", "salary", "درآمد", "درامد", "حقوق"), ("income",)),
        (("runway", "بدون"), ("runway",)),
        (("risk", "ریسک", "خطر"), ("risk", "shortfall", "quality", "duplicates")),
        (("living", "زندگی"), ("living", "trend")),
        (("spend", "خرج", "هزینه"), ("category", "largest", "unusual")),
        (("forecast", "balance", "موجودی", "پیش"), ("forecast", "runway")),
        (("summary", "خلاصه"), ("health", "forecast", "fixed")),
    ]
    ids = [
        k
        for words, prefixes in intents
        if any(w in q for w in words)
        for prefix in prefixes
        for k in facts
        if k.startswith(prefix)
    ]
    ids += [c["id"] for c in report["cards"] if c["id"] in facts and c["title"].casefold() in q]
    return dict(
        ids=list(dict.fromkeys(ids))[:3],
        model=False,
        comment=""
        if ids
        else "I could not ground this question in the available records. Try spending, income, recurring costs or runway.",
    )
