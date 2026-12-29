"""泉市财务管理插件 — 纯计算模型（BEP / 渠道穿透 / BOM / 整牛分摊 / 敏感性）。"""
from __future__ import annotations

from typing import Any


def r2(x: float) -> float:
    return round(float(x or 0) + 1e-12, 2)


def r4(x: float) -> float:
    return round(float(x or 0) + 1e-12, 4)


def param_map(rows: list[dict]) -> dict[str, float]:
    return {r["key"]: float(r.get("value") or 0) for r in rows}


# ---------------------------------------------------------------- BEP 主模型
def channel_rows(channels: list[dict], base_food_rate: float = 0.41) -> list[dict]:
    out = []
    for c in channels:
        share = float(c["share"] or 0)
        discount = float(c["discount"] or 0)
        food = float(c.get("food_rate") or base_food_rate)
        food_adj = food / (1 - discount) if discount < 1 else food
        vcr = food_adj + float(c["commission"] or 0) + float(c["traffic"] or 0) + float(c["packaging"] or 0) + float(c["tax"] or 0)
        cm = 1 - vcr
        out.append(
            {
                "name": c["name"],
                "share": r4(share),
                "discount": r4(discount),
                "commission": r4(c["commission"] or 0),
                "traffic": r4(c["traffic"] or 0),
                "food_rate": r4(food),
                "food_adj": r4(food_adj),
                "packaging": r4(c["packaging"] or 0),
                "tax": r4(c["tax"] or 0),
                "vcr": r4(vcr),
                "cm": r4(cm),
                "weighted_cm": r4(share * cm),
            }
        )
    return out


def compute_model(p: dict[str, float], channels: list[dict]) -> dict[str, Any]:
    days = p.get("days", 30) or 30
    seats = p.get("seats", 80)
    turnover = p.get("turnover", 2.5)
    ticket = p.get("avg_ticket", 105)

    daily_guests = seats * turnover
    monthly_revenue = ticket * daily_guests * days

    fixed_items = ["rent", "property_utilities", "labor", "marketing_fixed", "depreciation", "other_fixed"]
    fixed_total = sum(p.get(k, 0) for k in fixed_items)

    variable_items = ["beef_food_rate", "other_food_rate", "packaging_rate", "platform_commission_rate", "traffic_rate", "tax_rate"]
    variable_total = sum(p.get(k, 0) for k in variable_items)
    cm_rate = 1 - variable_total

    cashflow_items = ["loan_repayment", "lease_installment", "arrears_monthly", "shareholder_loan", "capex"]
    cashflow_total = sum(p.get(k, 0) for k in cashflow_items)

    dep = p.get("depreciation", 0)
    cash_fixed = fixed_total - dep + cashflow_total

    bep_acct = fixed_total / cm_rate if cm_rate > 0 else 0
    bep_cash = cash_fixed / cm_rate if cm_rate > 0 else 0
    profit = monthly_revenue * cm_rate - fixed_total
    cash_surplus = monthly_revenue * cm_rate - cash_fixed
    safety_margin = (monthly_revenue - bep_acct) / monthly_revenue if monthly_revenue else 0

    ch = channel_rows(channels, p.get("channel_base_food_rate", 0.41))
    shares_sum = sum(c["share"] for c in ch)
    weighted_cm = sum(c["weighted_cm"] for c in ch)
    bep_channel = fixed_total / weighted_cm if weighted_cm > 0 else 0
    cross_gap = abs(weighted_cm - cm_rate)

    return {
        "base": {
            "days": days,
            "seats": seats,
            "turnover": turnover,
            "avg_ticket": ticket,
            "daily_guests": r2(daily_guests),
            "monthly_revenue": r2(monthly_revenue),
        },
        "fixed_total": r2(fixed_total),
        "variable_total": r4(variable_total),
        "cm_rate": r4(cm_rate),
        "cashflow_total": r2(cashflow_total),
        "cash_fixed": r2(cash_fixed),
        "bep_accounting": {
            "monthly_revenue": r2(bep_acct),
            "daily_revenue": r2(bep_acct / days if days else 0),
            "daily_guests": r2(bep_acct / days / ticket if days and ticket else 0),
            "turnover": r2(bep_acct / days / ticket / seats if days and ticket and seats else 0),
        },
        "bep_cash": {
            "monthly_revenue": r2(bep_cash),
            "gap_vs_accounting": r2(bep_cash - bep_acct),
        },
        "profit": r2(profit),
        "cash_surplus": r2(cash_surplus),
        "safety_margin": r4(safety_margin),
        "channels": ch,
        "channel_checks": {
            "shares_sum": r4(shares_sum),
            "shares_ok": abs(shares_sum - 1) <= 0.005,
            "weighted_cm": r4(weighted_cm),
            "cross_gap_pp": r4(cross_gap),
            "cross_ok": cross_gap <= 0.02,
            "bep_channel": r2(bep_channel),
        },
        "calibration": {
            "variable_total": r4(variable_total),
            "cm_rate": r4(cm_rate),
        },
    }


# ---------------------------------------------------------------- 敏感性矩阵
def sensitivity(p: dict[str, float], channels: list[dict]) -> dict[str, Any]:
    days = p.get("days", 30) or 30
    seats = p.get("seats", 80)
    ticket = p.get("avg_ticket", 105)
    variable_total = sum(
        p.get(k, 0) for k in ["beef_food_rate", "other_food_rate", "packaging_rate", "platform_commission_rate", "traffic_rate", "tax_rate"]
    )
    beef = p.get("beef_food_rate", 0.33)
    other_var = variable_total - beef
    fixed_total = sum(p.get(k, 0) for k in ["rent", "property_utilities", "labor", "marketing_fixed", "depreciation", "other_fixed"])
    cashflow_total = sum(p.get(k, 0) for k in ["loan_repayment", "lease_installment", "arrears_monthly", "shareholder_loan", "capex"])
    cash_fixed = fixed_total - p.get("depreciation", 0) + cashflow_total

    turnovers = [1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5]
    beef_rates = [0.28, 0.30, 0.32, 0.34, 0.36, 0.38, 0.40, 0.42]
    tickets = [70, 75, 80, 85, 90, 95, 100, 105, 110, 115, 120]

    profit_matrix = []
    cash_matrix = []
    for t in turnovers:
        rev = ticket * seats * t * days
        profit_matrix.append([round(rev * (1 - b - other_var) - fixed_total) for b in beef_rates])
        cash_matrix.append([round(rev * (1 - b - other_var) - cash_fixed) for b in beef_rates])

    bep_turnover = []
    for tk in tickets:
        row = []
        for b in beef_rates:
            cm = 1 - b - other_var
            need = fixed_total / cm if cm > 0 else 0
            row.append(round(need / (tk * seats * days), 2) if tk and seats else 0)
        bep_turnover.append(row)

    return {
        "turnovers": turnovers,
        "beef_rates": beef_rates,
        "tickets": tickets,
        "profit": profit_matrix,
        "bep_turnover": bep_turnover,
        "cash": cash_matrix,
        "current": {"turnover": p.get("turnover", 2.5), "beef_rate": beef, "ticket": ticket},
    }


# ---------------------------------------------------------------- BOM 标准成本
def bom_rows(bom: list[dict], cuts: list[dict]) -> list[dict]:
    cut_map = {c["name"]: c for c in cuts}
    out = []
    for b in bom:
        c = cut_map.get(b["cut"], {})
        net_rate = float(c.get("net_rate") or 1) or 1
        price_kg = float(c.get("price") or 0)
        plate = float(b.get("plate_g") or 0)
        tol = float(c.get("tolerance_g") or 0)
        sell = float(b.get("sell_price") or 0)
        gross_g = plate / net_rate
        cost = gross_g / 1000 * price_kg
        upper_cost = (plate + tol) / net_rate / 1000 * price_kg
        margin = sell - cost
        # 外卖口径：标价 = 堂食价*1.15 向上取整，平台佣金 12%，包材 1.5 元/份
        list_price = float(round(sell * 1.15))
        take = list_price * (1 - 0.12)
        cost_out = cost + 1.5
        out.append(
            {
                "code": b["code"],
                "name": b["name"],
                "cut": b["cut"],
                "plate_g": plate,
                "net_rate": r4(net_rate),
                "gross_g": r2(gross_g),
                "price_kg": r2(price_kg),
                "cost": r2(cost),
                "sell_price": r2(sell),
                "margin": r2(margin),
                "margin_rate": r4(margin / sell if sell else 0),
                "upper_cost": r2(upper_cost),
                "upper_margin_rate": r4((sell - upper_cost) / sell if sell else 0),
                "takeout_list": list_price,
                "takeout_take": r2(take),
                "takeout_cost": r2(cost_out),
                "takeout_margin": r2(take - cost_out),
                "takeout_margin_rate": r4((take - cost_out) / take if take else 0),
            }
        )
    return out


def recipe_summary(recipe: list[dict], prices: dict[str, float]) -> list[dict]:
    groups: dict[str, dict] = {}
    for it in recipe:
        g = groups.setdefault(it["code"], {"code": it["code"], "name": it["name"], "items": [], "cost": 0.0})
        c = it["grams"] / 1000 * it["price_per_kg"]
        g["items"].append({"ingredient": it["ingredient"], "grams": it["grams"], "price_per_kg": it["price_per_kg"], "cost": r2(c)})
        g["cost"] += c
    out = []
    for g in groups.values():
        sell = prices.get(g["code"], 0)
        g["cost"] = r2(g["cost"])
        g["sell_price"] = sell
        g["margin"] = r2(sell - g["cost"])
        g["margin_rate"] = r4((sell - g["cost"]) / sell) if sell else 0
        out.append(g)
    out.sort(key=lambda x: x["code"])
    return out


# ---------------------------------------------------------------- 整牛分割分摊
def whole_cow(p: dict[str, float], cuts: list[dict], offcuts: list[dict]) -> dict[str, Any]:
    total_cost = p.get("cow_total_cost", 0)
    weight = p.get("cow_weight_kg", 0)
    offcut_total = sum(float(o["kg"] or 0) * float(o["price"] or 0) for o in offcuts)
    allocable = total_cost - offcut_total

    parts = [c for c in cuts if float(c.get("cow_kg") or 0) > 0]
    rel_total = sum(float(c["cow_kg"]) * float(c["price_menu"] or 0) for c in parts) or 1
    coef_total = sum(float(c["cow_kg"]) * float(c["exp_coef"] or 0) for c in parts) or 1

    rows = []
    tot_kg = sum(float(c["cow_kg"]) for c in parts)
    for c in parts:
        kg = float(c["cow_kg"])
        rel = kg * float(c["price_menu"] or 0)
        coef = kg * float(c["exp_coef"] or 0)
        alloc_rel = allocable * rel / rel_total
        alloc_coef = allocable * coef / coef_total
        rows.append(
            {
                "name": c["name"],
                "cow_kg": r2(kg),
                "kg_share": r4(kg / tot_kg if tot_kg else 0),
                "price_menu": r2(c["price_menu"]),
                "exp_coef": r4(c["exp_coef"]),
                "rel_value": r2(rel),
                "alloc_rel": r2(alloc_rel),
                "unit_cost_rel": r2(alloc_rel / kg if kg else 0),
                "alloc_coef": r2(alloc_coef),
                "unit_cost_coef": r2(alloc_coef / kg if kg else 0),
                "ref_price": r2(c["price"]),
                "gap_vs_ref": r2((alloc_rel / kg if kg else 0) - float(c["price"] or 0)),
            }
        )

    return {
        "total_cost": r2(total_cost),
        "carcass_weight": r2(weight),
        "carcass_unit_price": r2(total_cost / weight if weight else 0),
        "offcut_total": r2(offcut_total),
        "allocable": r2(allocable),
        "parts_kg": r2(tot_kg),
        "rows": rows,
        "offcuts": offcuts,
    }


# ---------------------------------------------------------------- A-D 部位毛利贡献梯队
def tier_matrix(cuts: list[dict], bom: list[dict], wc: dict[str, Any]) -> dict[str, Any]:
    """每个部位取首个 BOM 菜品，算「每头牛可出品份数 × 单份毛利 = 每头毛利贡献」，
    再按贡献累计排序分 A/B/C/D 梯队（D = 单份毛利≤0 或毛利率<20%）。"""
    wc_map = {r["name"]: r for r in wc.get("rows", [])}
    dish_map: dict[str, dict] = {}
    for b in bom:
        dish_map.setdefault(b["cut"], b)
    rows = []
    for c in cuts:
        kg = float(c.get("cow_kg") or 0)
        if kg <= 0:
            continue
        w = wc_map.get(c["name"], {})
        unit_cost = float(w.get("unit_cost_rel") or 0)
        dish = dish_map.get(c["name"])
        if dish:
            plate = float(dish.get("plate_g") or c.get("plate_g") or 0)
            sell = float(dish.get("sell_price") or 0)
            dish_name = dish["name"]
            dish_code = dish["code"]
        else:
            plate = float(c.get("plate_g") or 0)
            sell = 0.0
            dish_name = f"{c['name']}（无 BOM 菜品）"
            dish_code = ""
        net_rate = float(c.get("net_rate") or 1) or 1
        gross_g = plate / net_rate if net_rate else 0
        cost_plate = gross_g / 1000 * unit_cost
        gross_plate = sell - cost_plate
        margin_rate = gross_plate / sell if sell else 0
        plates_per_cow = kg * net_rate * 1000 / plate if plate else 0
        rows.append(
            {
                "cut": c["name"],
                "dish": dish_name,
                "code": dish_code,
                "cow_kg": r2(kg),
                "net_rate": r4(net_rate),
                "plate_g": plate,
                "sell": r2(sell),
                "unit_cost": r2(unit_cost),
                "cost_plate": r2(cost_plate),
                "gross_plate": r2(gross_plate),
                "margin_rate": r4(margin_rate),
                "plates_per_cow": r2(plates_per_cow),
                "revenue_per_cow": r2(plates_per_cow * sell),
                "gross_per_cow": r2(plates_per_cow * gross_plate),
            }
        )
    total = sum(r["gross_per_cow"] for r in rows) or 1
    rows.sort(key=lambda r: -r["gross_per_cow"])
    cum = 0.0
    for r in rows:
        cum += r["gross_per_cow"]
        r["contrib_share"] = r4(r["gross_per_cow"] / total) if total else 0
        r["cum_share"] = r4(cum / total) if total else 0
        if r["sell"] <= 0 or r["gross_plate"] <= 0:
            r["tier"], r["tier_reason"] = "D", "单份毛利 ≤ 0（亏本/无定价）"
        elif r["margin_rate"] < 0.20:
            r["tier"], r["tier_reason"] = "D", "毛利率 < 20%"
        elif r["cum_share"] <= 0.70:
            r["tier"], r["tier_reason"] = "A", "累计贡献前 70%"
        elif r["cum_share"] <= 0.90:
            r["tier"], r["tier_reason"] = "B", "累计贡献 70%–90%"
        else:
            r["tier"], r["tier_reason"] = "C", "累计贡献后 10%"
    summary = []
    for t in ("A", "B", "C", "D"):
        g = [r for r in rows if r["tier"] == t]
        summary.append(
            {
                "tier": t,
                "n": len(g),
                "cuts": [r["cut"] for r in g],
                "gross_per_cow": r2(sum(r["gross_per_cow"] for r in g)),
                "share": r4(sum(r["gross_per_cow"] for r in g) / total) if total else 0,
            }
        )
    return {"rows": rows, "summary": summary, "total_gross_per_cow": r2(sum(r["gross_per_cow"] for r in rows))}


# ---------------------------------------------------------------- 双层 BOM 差异穿透
def supply_bridge(purchases: list[dict], cut_out: list[dict], cuts: list[dict], offcuts: list[dict],
                  wc: dict[str, Any], std_unit_price: float) -> dict[str, Any]:
    """供应链层（采购 → 分割）：价差 = (实际胴体均价 − 标准胴体价) × 胴体 kg；
    量差 = (实际出成 − 标准出成) × 该部位单位成本。正数=有利，负数=不利（成本增加）。"""
    wc_map = {r["name"]: r for r in wc.get("rows", [])}
    cows = len(purchases)
    kg = sum(float(p.get("carcass_kg") or 0) for p in purchases)
    cost = sum(float(p.get("total_cost") or 0) for p in purchases)
    avg_price = cost / kg if kg else 0
    price_var = (avg_price - std_unit_price) * kg   # 正 = 比标准贵 = 不利 → 取负号表示对利润的影响
    price_var_impact = -price_var

    actual_map: dict[str, float] = {}
    for o in cut_out:
        actual_map[o["cut"]] = actual_map.get(o["cut"], 0.0) + float(o.get("kg") or 0)
    # 边角料不经过分割出成表，实际以采购批次的 offcut_kg（过磅）为准
    actual_map["碎肉/边角料"] = sum(float(p.get("offcut_kg") or 0) for p in purchases)
    rows = []
    total_var = 0.0
    for c in cuts:
        ck = float(c.get("cow_kg") or 0)
        if ck <= 0:
            continue
        std = ck * cows
        act = actual_map.get(c["name"], 0.0)
        unit_cost = float(wc_map.get(c["name"], {}).get("unit_cost_rel") or 0)
        var_kg = act - std
        impact = var_kg * unit_cost  # 正 = 多出成 = 有利
        total_var += impact
        rows.append(
            {
                "cut": c["name"],
                "std_kg": r2(std),
                "actual_kg": r2(act),
                "var_kg": r2(var_kg),
                "var_rate": r4(var_kg / std) if std else 0,
                "unit_cost": r2(unit_cost),
                "impact": r2(impact),
            }
        )
    rows.sort(key=lambda r: r["impact"])
    bypro_per_cow = sum(float(o.get("kg") or 0) * float(o.get("price") or 0) for o in offcuts)
    return {
        "cows": cows,
        "carcass_kg": r2(kg),
        "purchase_cost": r2(cost),
        "avg_unit_price": r2(avg_price),
        "std_unit_price": r2(std_unit_price),
        "price_var_total": r2(price_var),
        "price_var_impact": r2(price_var_impact),
        "cut_var_impact": r2(total_var),
        "byproduct_offset": r2(bypro_per_cow * cows),
        "rows": rows,
        "total_impact": r2(price_var_impact + total_var),
    }


def store_bridge(beef: list[dict], price_by_cut: dict[str, float], green_rate: float,
                 non_sales: list[dict]) -> dict[str, Any]:
    """门店层（切配 → 出菜）：
    - 出成量差 = (实际出成 − 标准净料) × 内部结算价  （切配环节多切/少切）
    - 损耗量差 = 损耗 kg × 内部结算价，其中 正常损耗（≤绿灯阈值）与 异常损耗 分开；
      异常损耗再与「非销售耗用」调拨单（福利/招待/报损）对冲，剩余为「待归因」。"""
    ns_map: dict[str, float] = {}
    for n in non_sales:
        ns_map[n["cut"]] = ns_map.get(n["cut"], 0.0) + float(n.get("kg") or 0)
    agg: dict[str, dict] = {}
    for r in beef:
        a = agg.setdefault(r["cut"], {"cut": r["cut"], "in_kg": 0.0, "std_net": 0.0, "actual": 0.0, "theory": 0.0, "loss": 0.0, "normal_loss": 0.0, "abnormal": 0.0})
        a["in_kg"] += float(r.get("in_kg") or 0)
        a["std_net"] += float(r.get("std_net_kg") or 0)
        a["actual"] += float(r.get("actual_kg") or 0)
        a["theory"] += float(r.get("theory_kg") or 0)
        a["loss"] += float(r.get("loss_kg") or 0)
        # 阈值按「日 × 部位」逐行判定，再汇总（否则多日平均会把单日异常抹平）
        day_std = float(r.get("std_net_kg") or 0)
        day_limit = day_std * green_rate
        day_loss = float(r.get("loss_kg") or 0)
        a["normal_loss"] += min(day_loss, day_limit)
        a["abnormal"] += max(0.0, day_loss - day_limit)
    rows = []
    for cut, a in agg.items():
        price = float(price_by_cut.get(cut, 0))
        yield_var_kg = a["actual"] - a["std_net"]
        normal_limit = a["std_net"] * green_rate
        normal_loss = min(a["normal_loss"], normal_limit)
        abnormal = a["abnormal"]
        ns_kg = min(abnormal, ns_map.get(cut, 0.0))
        pending = abnormal - ns_kg
        rows.append(
            {
                "cut": cut,
                "price": r2(price),
                "std_net": r2(a["std_net"]),
                "actual": r2(a["actual"]),
                "yield_var_kg": r2(yield_var_kg),
                "yield_impact": r2(yield_var_kg * price),
                "loss_kg": r2(a["loss"]),
                "normal_loss_kg": r2(normal_loss),
                "abnormal_loss_kg": r2(abnormal),
                "abnormal_impact": r2(-abnormal * price),
                "non_sales_kg": r2(ns_kg),
                "pending_kg": r2(pending),
                "pending_impact": r2(-pending * price),
            }
        )
    rows.sort(key=lambda r: (r["yield_impact"] + r["abnormal_impact"]))
    tot = {k: sum(r[k] for r in rows) for k in ("yield_impact", "abnormal_impact", "pending_impact", "non_sales_kg", "normal_loss_kg", "abnormal_loss_kg")}
    return {
        "rows": rows,
        "yield_impact_total": r2(tot["yield_impact"]),
        "abnormal_impact_total": r2(tot["abnormal_impact"]),
        "pending_impact_total": r2(tot["pending_impact"]),
        "abnormal_kg_total": r2(tot["abnormal_loss_kg"]),
        "pending_kg_total": r2(sum(r["pending_kg"] for r in rows)),
        "total_impact": r2(tot["yield_impact"] + tot["abnormal_impact"]),
        "green_rate": r4(green_rate),
    }


# ---------------------------------------------------------------- 整牛对照案例（24,000 元 / 240 斤）
def whole_cow_case(cuts: list[dict], total_cost: float, net_kg: float, offcuts: list[dict], wc_base: dict[str, Any]) -> dict[str, Any]:
    """活牛 24,000 元/头、分割出可售部位 240 斤（120 kg）的对照案例：按相对售价法分摊，
    与基线（cow_total_cost / cow_weight_kg）逐部位对比单位成本与菜品毛利率。"""
    parts = [c for c in cuts if float(c.get("cow_kg") or 0) > 0]
    base_total_kg = sum(float(c["cow_kg"]) for c in parts) or 1
    rel_total = sum(float(c["cow_kg"]) * float(c.get("price_menu") or 0) for c in parts) or 1
    base_map = {r["name"]: r for r in wc_base.get("rows", [])}
    rows = []
    for c in parts:
        kg = net_kg * float(c["cow_kg"]) / base_total_kg
        rel = float(c["cow_kg"]) * float(c.get("price_menu") or 0)
        alloc = total_cost * rel / rel_total
        unit = alloc / kg if kg else 0
        b = base_map.get(c["name"], {})
        rows.append(
            {
                "name": c["name"],
                "kg": r2(kg),
                "price_menu": r2(c.get("price_menu") or 0),
                "alloc": r2(alloc),
                "unit_cost": r2(unit),
                "base_unit_cost": r2(b.get("unit_cost_rel") or 0),
                "net_rate": r4(c.get("net_rate") or 1),
                "plate_g": r2(c.get("plate_g") or 120),
            }
        )
    dishes = []
    for r in rows:
        rate = r["net_rate"] or 1
        plate = r["plate_g"] or 120
        sell = r["price_menu"]
        cost = plate / rate / 1000 * r["unit_cost"]
        dishes.append({"name": r["name"], "cost_plate": r2(cost), "sell": r2(sell), "gross_plate": r2(sell - cost),
                       "margin_rate": r4((sell - cost) / sell) if sell else 0})
    bypro = sum(float(o.get("kg") or 0) * float(o.get("price") or 0) for o in offcuts)
    avg = total_cost / net_kg if net_kg else 0
    return {
        "assumption": "活牛采购 24,000 元/头 ÷ 可售部位净肉 240 斤（120 kg）= 平均 200 元/kg；按相对售价法分摊到各部位（案例口径，非实测）",
        "total_cost": r2(total_cost),
        "net_kg": r2(net_kg),
        "net_jin": r2(net_kg * 2),
        "avg_unit_cost": r2(avg),
        "base_avg_unit_cost": r2(wc_base.get("carcass_unit_price") or 0),
        "byproduct_per_cow": r2(bypro),
        "rows": rows,
        "dishes": dishes,
        "negative_margin_dishes": [d["name"] for d in dishes if d["gross_plate"] <= 0],
    }


# ---------------------------------------------------------------- 单店 BEP 三视图
def store_bep_three(stores: list[dict], pm: dict[str, float], model: dict[str, Any],
                    sd_map: dict[str, dict]) -> list[dict]:
    """单店 会计 / 现金流 / 渠道穿透 三种 BEP + 渠道净贡献（团购 / 外卖单列）。"""
    cm = model["cm_rate"]
    weighted_cm = model["channel_checks"]["weighted_cm"]
    dep = pm.get("depreciation", 0)
    cashflow_total = model["cashflow_total"]
    ch_rows = model["channels"]
    out = []
    for s in stores:
        fixed_acct = float(s.get("rent") or 0) + float(s.get("labor") or 0) + float(s.get("other_fixed") or 0) + dep
        fixed_cash = fixed_acct - dep + cashflow_total
        sd = sd_map.get(s["code"])
        if sd and sd["d"]:
            rev = float(sd["rev"]) / float(sd["d"]) * 30
            basis = f"门店日报 {int(sd['d'])} 天日均 × 30"
        else:
            rev = float(s.get("seats") or 0) * pm.get("turnover", 2.5) * pm.get("avg_ticket", 105) * 30
            basis = "餐位 × 翻台 × 客单价（无日报）"
        bep_acct = fixed_acct / cm if cm > 0 else 0
        bep_cash = fixed_cash / cm if cm > 0 else 0
        bep_ch = fixed_acct / weighted_cm if weighted_cm > 0 else 0
        groupon_cm = sum(c["share"] * c["cm"] for c in ch_rows if "团购" in c["name"])
        takeout_cm = sum(c["share"] * c["cm"] for c in ch_rows if "外卖" in c["name"])
        dine_cm = sum(c["share"] * c["cm"] for c in ch_rows if "堂食" in c["name"])
        out.append(
            {
                "code": s["code"],
                "name": s["name"],
                "monthly_revenue": r2(rev),
                "revenue_basis": basis,
                "fixed_acct": r2(fixed_acct),
                "fixed_cash": r2(fixed_cash),
                "bep_acct": r2(bep_acct),
                "bep_cash": r2(bep_cash),
                "bep_channel": r2(bep_ch),
                "safety_acct": r4((rev - bep_acct) / rev) if rev else 0,
                "safety_cash": r4((rev - bep_cash) / rev) if rev else 0,
                "channel_net_total": r2(rev * weighted_cm),
                "channel_dinein": r2(rev * dine_cm),
                "channel_groupon": r2(rev * groupon_cm),
                "channel_takeout": r2(rev * takeout_cm),
                "cash_surplus": r2(rev * cm - fixed_cash),
            }
        )
    return out


# ---------------------------------------------------------------- 集团汇总模型（= 各门店模型之和）
def group_model_from_stores(store_models: list[dict], pms: list[dict], channels: list[dict]) -> dict[str, Any]:
    """集团层不另设一套经营参数：集团模型 = 各门店独立模型加总（营收 / 固定费用 / 现金流），
    边际贡献率按营收加权；渠道结构仍取集团渠道表。"""
    if not store_models:
        return compute_model({}, channels)
    rev = sum(m["base"]["monthly_revenue"] for m in store_models)
    fixed = sum(m["fixed_total"] for m in store_models)
    cash_fixed = sum(m["cash_fixed"] for m in store_models)
    cashflow_total = sum(m["cashflow_total"] for m in store_models)
    wcm = sum(m["base"]["monthly_revenue"] * m["cm_rate"] for m in store_models) / rev if rev else 0
    cm = r4(wcm)
    variable_total = r4(1 - cm)
    days = pms[0].get("days", 30) if pms else 30
    seats = sum(p.get("seats", 0) for p in pms)
    daily_guests = sum(m["base"]["daily_guests"] for m in store_models)
    ticket = rev / (daily_guests * days) if daily_guests and days else 0
    turnover = daily_guests / seats if seats else 0
    bep_acct = fixed / cm if cm > 0 else 0
    bep_cash = cash_fixed / cm if cm > 0 else 0
    profit = rev * cm - fixed
    cash_surplus = rev * cm - cash_fixed
    safety = (rev - bep_acct) / rev if rev else 0
    base_food_rate = pms[0].get("channel_base_food_rate", 0.41) if pms else 0.41
    ch = channel_rows(channels, base_food_rate)
    shares_sum = sum(c["share"] for c in ch)
    weighted_cm = sum(c["weighted_cm"] for c in ch)
    bep_channel = fixed / weighted_cm if weighted_cm > 0 else 0
    cross_gap = abs(weighted_cm - cm)
    return {
        "base": {
            "days": days, "seats": seats, "turnover": r4(turnover), "avg_ticket": r2(ticket),
            "daily_guests": r2(daily_guests), "monthly_revenue": r2(rev),
        },
        "fixed_total": r2(fixed),
        "variable_total": variable_total,
        "cm_rate": cm,
        "cashflow_total": r2(cashflow_total),
        "cash_fixed": r2(cash_fixed),
        "bep_accounting": {
            "monthly_revenue": r2(bep_acct),
            "daily_revenue": r2(bep_acct / days if days else 0),
            "daily_guests": r2(bep_acct / days / ticket if days and ticket else 0),
            "turnover": r2(bep_acct / days / ticket / seats if days and ticket and seats else 0),
        },
        "bep_cash": {"monthly_revenue": r2(bep_cash), "gap_vs_accounting": r2(bep_cash - bep_acct)},
        "profit": r2(profit),
        "cash_surplus": r2(cash_surplus),
        "safety_margin": r4(safety),
        "channels": ch,
        "channel_checks": {
            "shares_sum": r4(shares_sum),
            "shares_ok": abs(shares_sum - 1) <= 0.005,
            "weighted_cm": r4(weighted_cm),
            "cross_gap_pp": r4(cross_gap),
            "cross_ok": cross_gap <= 0.02,
            "bep_channel": r2(bep_channel),
        },
        "calibration": {"variable_total": variable_total, "cm_rate": cm},
        "store_count": len(store_models),
    }


def group_params_from_stores(pms: list[dict], store_models: list[dict]) -> dict[str, float]:
    """敏感性矩阵用：把各门店参数按营收加权的「集团等效参数」（费用类求和、比率类加权）。"""
    if not pms:
        return {}
    total_rev = sum(m["base"]["monthly_revenue"] for m in store_models) or 1
    sum_keys = ["rent", "property_utilities", "labor", "marketing_fixed", "depreciation", "other_fixed",
                "loan_repayment", "lease_installment", "arrears_monthly", "shareholder_loan", "capex", "seats"]
    rate_keys = ["beef_food_rate", "other_food_rate", "packaging_rate", "platform_commission_rate", "traffic_rate", "tax_rate"]
    out: dict[str, float] = {}
    for k in sum_keys:
        out[k] = sum(float(p.get(k, 0)) for p in pms)
    for k in rate_keys:
        out[k] = sum(float(p.get(k, 0)) * m["base"]["monthly_revenue"] for p, m in zip(pms, store_models)) / total_rev
    days = pms[0].get("days", 30) or 30
    rev = total_rev
    guests = sum(m["base"]["daily_guests"] for m in store_models) or 1
    out["days"] = days
    out["avg_ticket"] = rev / (guests * days) if guests and days else 0
    out["turnover"] = guests / out["seats"] if out["seats"] else 0
    out["channel_base_food_rate"] = pms[0].get("channel_base_food_rate", 0.41)
    return out
