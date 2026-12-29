"""Rolling, local forecasts of unbooked daily spending. Inputs are signed net EUR."""
from calendar import monthrange
from collections import defaultdict
from decimal import Decimal
from statistics import mean, median


def compare_windows(covered, selected, activity, window, labels=None):
    """Replay start-of-month averages on a shared set of completed months.

    Activity is per spending purpose. Selected amounts already contain only
    the requested subtrees, without scheduled costs or identified one-offs.
    """
    months = sorted(set(covered))
    if len(months) < 6 or not selected:
        return None
    windows = sorted({window, *range(1, min(12, len(months) - 2) + 1)})
    errors = {w: [] for w in windows}
    omitted = {key: [] for key in (labels or {})}
    targets = []
    for i, target in enumerate(months):
        ages = {m: (target.year - m.year) * 12 + target.month - m.month for m in months[:i]}
        if sum(age <= 3 for age in ages.values()) < 2 or 1 not in ages.values():
            continue
        # Include occasional spending in the outcome so missed categories
        # cannot artificially improve a shorter forecast.
        actual = sum(selected.get(target, {}).values(), Decimal(0))
        targets.append(target.isoformat()[:7])
        for w in windows:
            train = [m for m, age in ages.items() if age <= w]
            support = [m for m, age in ages.items() if age <= max(3, w)]
            eligible = {key for key, values in activity.items()
                        if sum(sum(values.get(m, {}).values()) > 0 for m in support) >= 2}
            total = sum((amount for m in train for key, amount in selected.get(m, {}).items()
                         if key in eligible), Decimal(0))
            errors[w].append(abs(actual - max(Decimal(0), total / len(train))))
            if w == window:
                # Keep actual spending fixed even when testing omission.
                for key, losses in omitted.items():
                    part = sum(selected.get(m, {}).get(key, 0) for m in train) if key in eligible else 0
                    losses.append(abs(actual - max(Decimal(0), (total - part) / len(train))))
    if len(targets) < 4:
        return None
    scores = {w: mean(values) for w, values in errors.items()}
    best = min(windows, key=lambda w: (scores[w], w != window, w))
    # Do not recommend a change for negligible differences or one lucky month.
    wins = sum(a < b for a, b in zip(errors[best], errors[window]))
    recommend = wins >= 2 and scores[window] - scores[best] >= max(Decimal(1), scores[window] / 20)
    return {
        "months": targets, "recommended": best if recommend else None,
        "scores": [{"window": w, "mae": format(scores[w], ".2f")} for w in windows],
        "impact": [
            {"path": labels[key], "without": format(mean(losses), ".2f"),
             "delta": format(mean(losses) - scores[window], ".2f")}
            for key, losses in sorted(omitted.items(), key=lambda item: (-mean(item[1]), labels[item[0]]))
        ],
    }


def days(month):
    return monthrange(month.year, month.month)[1]


def regular_activity(series, support, month, elapsed):
    prior = [m for m in support if sum(series[m].values()) > 0]
    if len(prior) >= 2:
        return True
    if not prior or (month.year-prior[0].year)*12 + month.month-prior[0].month != 1:
        return False
    # Multiple debits on one visit only provide one day of evidence.
    observed = [v for d, v in series[month].items() if d <= elapsed]
    return (sum(observed) > 0 and
            sum(v > 0 for v in observed) + sum(v > 0 for v in series[prior[0]].values()) >= 3)


def adjust_pace(estimate, month, elapsed, history, series):
    """Pool the current partial month with prior months of exposure."""
    # Early purchases can be front-loaded. Wait for a third of the month.
    if elapsed * 3 < days(month) or not estimate:
        return estimate
    events = [x for m in history for x in series[m].values() if x > 0]
    if len(events) < 3:
        return estimate
    cap = 3 * median(events)
    spent = max(0, sum(min(x, cap) for d, x in series[month].items() if d <= elapsed))
    weight = elapsed / (sum(days(m) for m in history) + elapsed)
    return estimate*(1-weight) + spent/elapsed*(days(month)-elapsed)*weight


def candidates(month, elapsed, history, series):
    """History runs newest first. Only the observed prefix of month is visible."""
    n = len(history)
    length = days(month)
    left = length - elapsed
    fraction = left / length
    totals = [max(0, sum(series[m].values())) for m in history]
    avg = mean(totals)
    base = avg * fraction
    recent = sum(x * (n-i) for i, x in enumerate(totals)) / (n*(n+1)/2)
    smooth = totals[-1]
    for x in reversed(totals[:-1]):
        smooth = 0.6*x + 0.4*smooth
    suffix = mean(sum(x for d, x in series[m].items() if d > round(elapsed * days(m) / length))
                  for m in history)
    # Shrink sparse weekday estimates towards the time-only baseline.
    amounts, counts = [0.0]*7, [0]*7
    events = []
    for m in history:
        for d in range(1, days(m)+1):
            w = m.replace(day=d).weekday()
            counts[w] += 1
            value = series[m].get(d, 0)
            amounts[w] += value
            if value > 0:
                events.append(value)
    weekday = sum((amounts[w] + 3*avg/length)/(counts[w]+3)
                  for w in (month.replace(day=d).weekday() for d in range(elapsed+1, length+1)))
    # Update shopping-day frequency and basket size independently. A large
    # purchase cannot by itself exhaust the rest of the month's allowance.
    current = [x for d, x in series[month].items() if d <= elapsed and x > 0]
    typical = median(events) if events else 0
    basket = mean(events) if events else 0
    size = (4*basket + sum(min(x, 3*typical) for x in current))/(4+len(current))
    rate = (len(events)/n + len(current))/(length+elapsed)
    pace = size * rate * left
    robust = median(totals) * fraction if n >= 3 else base
    return {
        "Calendar": base, "Recent months": recent*fraction, "Smoothing": smooth*fraction,
        "Typical month": robust, "Weekday mix": max(0, weekday),
        "Shopping pace": pace, "Month pattern": max(0, suffix),
        "Blend": median([base, recent*fraction, weekday, pace, max(0, suffix)]),
    }


def choose(errors):
    if len(errors) < 4:
        return "Calendar"
    scores = {name: mean(abs(row[name]) for row in errors) for name in errors[0]}
    best = min(scores, key=scores.get)
    # Require both a meaningful reduction in error and consistent wins.
    if (scores[best] + 0.5 < scores["Calendar"] * .90
            and sum(abs(r[best]) < abs(r["Calendar"]) for r in errors) > len(errors)/2):
        return best
    return "Calendar"


def forecast_living(month, through, history, covered, window, series, active):
    elapsed = through.day if through else 0
    remaining_days = days(month)-elapsed
    errors = defaultdict(list)
    totals = []
    # Recreate each earlier forecast using only preceding covered months.
    # Older months are for scoring only, never added to the user's averaging window.
    for target in sorted(covered):
        prior = {m: (target.year-m.year)*12+target.month-m.month for m in covered if m < target}
        train = sorted((m for m, age in prior.items() if age <= window), reverse=True)
        support = [m for m, age in prior.items() if age <= max(3, window)]
        if len(train) != len(history) or len(support) < 2:
            continue
        cut = round(elapsed * days(target)/days(month))
        basic = adaptive = 0
        used = False
        for key, values in series.items():
            observed = sum(x for d, x in values[target].items() if d > cut)
            if not regular_activity(values, support, target, cut):
                # A missed routine is a zero forecast, not a zero outcome.
                basic += observed
                adaptive += observed
                continue
            used = True
            estimates = candidates(target, cut, train, values)
            diff = {name: observed - adjust_pace(x, target, cut, train, values)
                    for name, x in estimates.items()}
            basic += diff["Calendar"]
            adaptive += diff[choose(errors[key])]
            errors[key].append(diff)
        if used or basic:
            totals.append((basic, adaptive))
    # Do not keep using the adaptive policy if its walk-forward error is worse.
    allow = (sum(abs(b) < abs(a) for a, b in totals) >= 2
             and sum(abs(b) for _, b in totals) < sum(abs(a) for a, _ in totals))
    rows = []
    total = Decimal(0)
    for key, values in series.items():
        if key not in active:
            continue
        name = choose(errors[key]) if allow else "Calendar"
        scores = candidates(month, elapsed, history, values)
        adjusted = adjust_pace(scores[name], month, elapsed, history, values)
        amount = Decimal(str(round(adjusted, 2)))
        total += amount
        rows.append({"path": list(key), "method": name, "remaining": format(amount, ".2f"),
                     "spent": format(sum(v for d, v in values[month].items() if d <= elapsed), ".2f"),
                     "pace_adjusted": adjusted != scores[name], "tested_months": len(errors[key])})
    detail = {"through": through.isoformat() if through else None, "days": remaining_days,
              "rows": sorted(rows, key=lambda r: -float(r["remaining"])),
              "samples": len(totals)}
    if len(totals) >= 4 and remaining_days:
        # Past absolute errors give a planning range, not a probability guarantee.
        residuals = sorted(abs(b if allow else a) for a, b in totals)
        width = Decimal(str(round(residuals[int(.75*(len(residuals)-1))], 2)))
        detail.update(low=format(max(Decimal(0), total-width), ".2f"), high=format(total+width, ".2f"),
                      mae=format(mean(residuals), ".2f"))
    return total, detail
