"""Rate stats and Savant-style percentiles.

Percentiles are always 'higher = better' (a 90 ERA percentile means a LOW ERA),
just like the red/blue bars on Baseball Savant.
"""

# stat key -> (label, higher_is_better, needs)
STATS = {
    "era":        ("ERA", False, ("er", "outs")),
    "fip":        ("FIP", False, ("hr", "bb", "so", "outs")),
    "whip":       ("WHIP", False, ("h", "bb", "outs")),
    "k_pct":      ("K%", True, ("so", "bf")),
    "bb_pct":     ("BB%", False, ("bb", "bf")),
    "k_bb_pct":   ("K-BB%", True, ("so", "bb", "bf")),
    "k9":         ("K/9", True, ("so", "outs")),
    "bb9":        ("BB/9", False, ("bb", "outs")),
    "h9":         ("H/9", False, ("h", "outs")),
    "hr9":        ("HR/9", False, ("hr", "outs")),
    "opp_avg":    ("Opp AVG", False, ("h", "ab")),
    "strike_pct": ("Strike%", True, ("strikes", "pitches")),
    "p_per_bf":   ("Pitches/PA", False, ("pitches", "bf")),
}

FIP_CONSTANT_DEFAULT = 3.2


def rates(t, fip_c=FIP_CONSTANT_DEFAULT):
    """Rate stats from a dict of season totals. Missing inputs -> None."""
    def g(k):
        v = t.get(k)
        return None if v is None else float(v)

    outs, bf = g("outs"), g("bf")
    ip = outs / 3 if outs else None
    out = {}
    out["era"] = g("er") * 9 / ip if ip and g("er") is not None else None
    out["whip"] = (g("h") + g("bb")) / ip if ip and g("h") is not None and g("bb") is not None else None
    if ip and None not in (g("hr"), g("bb"), g("so")):
        out["fip"] = (13 * g("hr") + 3 * (g("bb") + (g("hbp") or 0)) - 2 * g("so")) / ip + fip_c
    else:
        out["fip"] = None
    for key, src in (("k9", "so"), ("bb9", "bb"), ("h9", "h"), ("hr9", "hr")):
        out[key] = g(src) * 9 / ip if ip and g(src) is not None else None
    if bf:
        out["k_pct"] = g("so") / bf if g("so") is not None else None
        out["bb_pct"] = g("bb") / bf if g("bb") is not None else None
        out["k_bb_pct"] = (g("so") - g("bb")) / bf if None not in (g("so"), g("bb")) else None
    else:
        out["k_pct"] = out["bb_pct"] = out["k_bb_pct"] = None
    out["opp_avg"] = g("h") / g("ab") if g("ab") else None
    pitches = g("pitches")
    out["strike_pct"] = g("strikes") / pitches if pitches and g("strikes") is not None else None
    out["p_per_bf"] = pitches / bf if pitches and bf else None
    return out


def fip_constant(pool_totals):
    """League FIP constant so league FIP == league ERA for this pool."""
    tot = {k: sum((p.get(k) or 0) for p in pool_totals) for k in ("er", "hr", "bb", "hbp", "so", "outs")}
    if not tot["outs"]:
        return FIP_CONSTANT_DEFAULT
    ip = tot["outs"] / 3
    lg_era = tot["er"] * 9 / ip
    return lg_era - (13 * tot["hr"] + 3 * (tot["bb"] + tot["hbp"]) - 2 * tot["so"]) / ip


def percentile(value, pool_values, higher_is_better):
    """Share of the pool this value beats (ties count half). 0-100."""
    vals = [v for v in pool_values if v is not None]
    if value is None or not vals:
        return None
    if higher_is_better:
        worse = sum(1 for v in vals if v < value)
    else:
        worse = sum(1 for v in vals if v > value)
    ties = sum(1 for v in vals if v == value)
    pct = (worse + 0.5 * ties) / len(vals) * 100
    return max(0, min(100, round(pct)))


def build_percentiles(players, pool, min_pool=25):
    """players: [{player_id, season, totals}], pool: [totals...] (already qualified).

    Returns rows for the `percentiles` table (without the pool name)."""
    c = fip_constant(pool)
    pool_rates = [rates(p, c) for p in pool]
    rows = []
    for p in players:
        r = rates(p["totals"], c)
        for stat, (_, hib, _) in STATS.items():
            vals = [pr[stat] for pr in pool_rates if pr[stat] is not None]
            if len(vals) < min_pool or r[stat] is None:
                continue
            rows.append({
                "player_id": p["player_id"],
                "season": p["season"],
                "stat": stat,
                "value": round(r[stat], 4),
                "percentile": percentile(r[stat], vals, hib),
                "pool_size": len(vals),
            })
    return rows
