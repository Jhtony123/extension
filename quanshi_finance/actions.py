"""泉市财务管理插件 — action 工具（管理页与 Agent 共用同一执行器）。

统一返回 {ok, status, summary, data}。
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

_PLUGIN_DIR = Path(__file__).resolve().parent
if str(_PLUGIN_DIR) not in sys.path:
    sys.path.insert(0, str(_PLUGIN_DIR))

import compute  # noqa: E402
import seed_mock  # noqa: E402
from storage import db_path, read_connection, rows, write_connection  # noqa: E402

PLUGIN = "quanshi_finance"


def _ok(summary: str, data: Any = None) -> dict:
    return {"ok": True, "status": "completed", "summary": summary, "data": data or {}}


def _err(message: str, code: str = "bad_request") -> dict:
    return {"ok": False, "status": "failed", "summary": message, "error": {"code": code, "message": message}}


def _ensure_seed(conn: sqlite3.Connection) -> None:
    n = conn.execute("SELECT COUNT(*) FROM ext_qsfin_params").fetchone()[0]
    if not n:
        seed_mock.seed_all(conn, reset=False)
    else:
        seed_mock._migrate(conn)  # 增量补齐新版本新增的参数键（不覆盖已有值）


def _load_core(conn: sqlite3.Connection) -> tuple[dict, dict, list[dict], list[dict]]:
    meta = {r["key"]: r["value"] for r in rows(conn, "SELECT key,value FROM ext_qsfin_meta")}
    params = rows(conn, "SELECT * FROM ext_qsfin_params ORDER BY group_name, sort")
    channels = rows(conn, "SELECT * FROM ext_qsfin_channels ORDER BY sort")
    cuts = rows(conn, "SELECT * FROM ext_qsfin_cuts ORDER BY sort")
    return meta, compute.param_map(params), channels, cuts


# ------------------------------------------------------------------ 总览
def overview() -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        meta, pm, channels, cuts = _load_core(conn)
        params = rows(conn, "SELECT * FROM ext_qsfin_params ORDER BY group_name, sort")
        model, _pms_o, _ms_o = _group_all(conn, pm, channels)

        cash = rows(conn, "SELECT light, COUNT(*) n, COALESCE(SUM(diff),0) diff, COALESCE(SUM(receivable),0) recv FROM ext_qsfin_cash_daily GROUP BY light")
        beef = rows(conn, "SELECT light, COUNT(*) n FROM ext_qsfin_beef_daily GROUP BY light")
        beef_avg = conn.execute("SELECT COALESCE(AVG(loss_rate),0) a, COALESCE(AVG(yield_dev),0) b FROM ext_qsfin_beef_daily").fetchone()
        goods = conn.execute("SELECT COALESCE(SUM(face_amount),0) f, COALESCE(SUM(paid_amount),0) p, COALESCE(SUM(service_fee),0) s, COALESCE(SUM(talent_fee),0) t, COALESCE(SUM(net),0) n, COALESCE(SUM(qty),0) q, COALESCE(SUM(bank_diff),0) d FROM ext_qsfin_vouchers").fetchone()
        rng = conn.execute("SELECT MIN(date) a, MAX(date) b, COUNT(DISTINCT date) d FROM ext_qsfin_beef_daily").fetchone()

        def light_map(lst):
            m = {"绿": 0, "黄": 0, "红": 0}
            for r in lst:
                m[r["light"]] = int(r["n"])
            return m

        cash_light = light_map(cash)
        beef_light = light_map(beef)
        cash_diff = sum(float(r["diff"] or 0) for r in cash)

        reds = []
        for r in rows(conn, "SELECT date,channel,receivable,received,diff,light,reason,status FROM ext_qsfin_cash_daily WHERE light='红' ORDER BY date DESC LIMIT 6"):
            r["kind"] = "资金"
            reds.append(r)
        for r in rows(conn, "SELECT date,cut,loss_rate,yield_dev,light,note FROM ext_qsfin_beef_daily WHERE light='红' ORDER BY date DESC LIMIT 6"):
            reds.append({"date": r["date"], "channel": r["cut"], "diff": None, "light": "红", "reason": r["note"] or f"损耗率 {r['loss_rate']*100:.1f}% / 出成偏差 {r['yield_dev']*100:.1f}pt", "status": "待处置", "kind": "食材"})

        calibration = sum(1 for p in params if "待实测" in (p["status"] or ""))
        dd = conn.execute("SELECT COUNT(*) t, SUM(CASE WHEN status!='待填' THEN 1 ELSE 0 END) done FROM ext_qsfin_dd").fetchone()

        return _ok(
            "经营总览已计算",
            {
                "meta": meta,
                "kpis": {
                    "monthly_revenue": model["base"]["monthly_revenue"],
                    "cm_rate": model["cm_rate"],
                    "fixed_total": model["fixed_total"],
                    "bep_accounting": model["bep_accounting"]["monthly_revenue"],
                    "bep_cash": model["bep_cash"]["monthly_revenue"],
                    "bep_channel": model["channel_checks"]["bep_channel"],
                    "profit": model["profit"],
                    "safety_margin": model["safety_margin"],
                    "daily_guests": model["base"]["daily_guests"],
                },
                "channel_rows": model["channels"],
                "channel_checks": model["channel_checks"],
                "cash": {"light": cash_light, "diff": compute.r2(cash_diff)},
                "beef": {"light": beef_light, "avg_loss_rate": compute.r4(beef_avg["a"]), "avg_yield_dev": compute.r4(beef_avg["b"])},
                "vouchers": {
                    "face_amount": compute.r2(goods["f"]),
                    "paid_amount": compute.r2(goods["p"]),
                    "service_fee": compute.r2(goods["s"]),
                    "talent_fee": compute.r2(goods["t"]),
                    "net": compute.r2(goods["n"]),
                    "qty": int(goods["q"] or 0),
                    "bank_diff": compute.r2(goods["d"]),
                },
                "range": {"start": rng["a"], "end": rng["b"], "days": int(rng["d"] or 0)},
                "reds": reds,
                "calibration": {"pending": calibration, "total": len(params)},
                "dd": {"total": int(dd["t"] or 0), "done": int(dd["done"] or 0)},
            },
        )


# ------------------------------------------------------------------ 参数
# 参数分两层，各自独立管理（不互相覆盖）：
#   集团参数：ext_qsfin_params 中 supply / wholecow / threshold 三组
#   门店参数：ext_qsfin_store_params，每个门店一套完整的 base / fixed / variable / cashflow 四组
GROUP_PARAM_GROUPS = ("supply", "wholecow", "threshold")
STORE_PARAM_GROUPS = ("base", "fixed", "variable", "cashflow")
STORE_COST_KEYS = ("rent", "labor", "other_fixed")  # 门店参数里与门店信息表同步的 3 项


def _store_param_map(conn: sqlite3.Connection, store_code: str) -> dict:
    return {r["key"]: float(r["value"]) for r in rows(conn, "SELECT key, value FROM ext_qsfin_store_params WHERE store_code=?", (store_code,))}


def _store_full_pm(conn: sqlite3.Connection, pm_group: dict, store_row: Any) -> dict:
    """门店独立参数 = 集团参数（提供 supply / wholecow / threshold 背景值） + 本门店自己的一整套门店参数。"""
    eff = dict(pm_group)
    eff.update(_store_param_map(conn, store_row["code"]))
    return eff


def _store_model(conn: sqlite3.Connection, pm_group: dict, channels: list[dict], store_row: Any) -> tuple[dict, dict]:
    eff = _store_full_pm(conn, pm_group, store_row)
    return eff, compute.compute_model(eff, channels)


def _group_all(conn: sqlite3.Connection, pm_group: dict, channels: list[dict]) -> tuple[dict, list[dict], list[dict]]:
    """返回 (集团模型, 各店生效参数列表, 各店模型列表)。集团模型 = 各门店模型加总。"""
    stores = rows(conn, "SELECT * FROM ext_qsfin_stores ORDER BY sort")
    pms, models = [], []
    for st in stores:
        eff, m = _store_model(conn, pm_group, channels, st)
        pms.append(eff)
        models.append(m)
    return compute.group_model_from_stores(models, pms, channels), pms, models


def get_params(group: str = "", store_code: str = "") -> dict:
    """经营参数（两层独立）。store_code 为空=集团参数（supply/wholecow/threshold）+ 集团汇总模型；
    传 store_code=该门店自己的整套门店参数（base/fixed/variable/cashflow）+ 门店模型。"""
    with write_connection() as conn:
        _ensure_seed(conn)
        meta, pm, channels, cuts = _load_core(conn)
        stores_all = rows(conn, "SELECT * FROM ext_qsfin_stores ORDER BY sort")
        stores_brief = [{"code": x["code"], "name": x["name"], "area": x["area"], "status": x["status"]} for x in stores_all]
        gmark = ",".join("?" * len(GROUP_PARAM_GROUPS))
        smark = ",".join("?" * len(STORE_PARAM_GROUPS))
        if not store_code:
            if group and group in STORE_PARAM_GROUPS:
                return _err(f"「{group}」属于门店参数，请传 store_code（每家门店各自一套）")
            if group:
                ps = rows(conn, "SELECT * FROM ext_qsfin_params WHERE group_name=? ORDER BY sort", (group,))
            else:
                ps = rows(conn, f"SELECT * FROM ext_qsfin_params WHERE group_name IN ({gmark}) ORDER BY CASE group_name WHEN 'supply' THEN 1 WHEN 'wholecow' THEN 2 ELSE 3 END, sort", GROUP_PARAM_GROUPS)
            gmodel, _pms, gmodels = _group_all(conn, pm, channels)
            return _ok(
                f"集团参数 {len(ps)} 项 · 管辖 {len(gmodels)} 家门店",
                {
                    "scope": "group", "params": ps, "meta": meta, "model": gmodel,
                    "stores": stores_brief, "store": None, "store_model": None,
                    "group_groups": list(GROUP_PARAM_GROUPS), "store_groups": list(STORE_PARAM_GROUPS),
                    "store_table_keys": list(STORE_COST_KEYS),
                    "stores_summary": [
                        {"code": st["code"], "name": st["name"], "monthly_revenue": m["base"]["monthly_revenue"],
                         "fixed_total": m["fixed_total"], "cm_rate": m["cm_rate"],
                         "bep_accounting": m["bep_accounting"]["monthly_revenue"], "profit": m["profit"]}
                        for st, m in zip(stores_all, gmodels)
                    ],
                },
            )
        sr = next((x for x in stores_all if x["code"] == store_code), None)
        if sr is None:
            return _err(f"未找到门店：{store_code}", "not_found")
        base = rows(conn, f"SELECT * FROM ext_qsfin_params WHERE group_name IN ({smark}) ORDER BY CASE group_name WHEN 'base' THEN 1 WHEN 'fixed' THEN 2 WHEN 'variable' THEN 3 ELSE 4 END, sort", STORE_PARAM_GROUPS)
        smap = {r["key"]: r for r in rows(conn, "SELECT key, value, note FROM ext_qsfin_store_params WHERE store_code=?", (store_code,))}
        ps = []
        for p in base:
            r0 = smap.get(p["key"])
            p = dict(p)
            if r0 is not None:
                p["value"] = float(r0["value"])
                if r0["note"]:
                    p["note"] = r0["note"]
            p["from_store_table"] = p["key"] in STORE_COST_KEYS
            p["store_param"] = True
            ps.append(p)
        if group:
            ps = [p for p in ps if p["group_name"] == group]
        eff, smodel = _store_model(conn, pm, channels, sr)
        return _ok(
            f"门店 {sr['code']} 参数 {len(ps)} 项（独立一套）",
            {
                "scope": "store", "params": ps, "meta": meta, "model": None, "stores": stores_brief,
                "store": {k: sr[k] for k in sr.keys()}, "store_model": smodel,
                "group_groups": list(GROUP_PARAM_GROUPS), "store_groups": list(STORE_PARAM_GROUPS),
                "store_table_keys": list(STORE_COST_KEYS),
            },
        )


def set_store_param(store_code: str = "", key: str = "", value: Any = None, note: str = "") -> dict:
    """修改某门店自己的参数（门店层四组：base/fixed/variable/cashflow）。不影响集团参数和其他门店。
    rent / labor / other_fixed 会同步写回门店信息表；集团参数（supply/wholecow/threshold）请用 set_param。"""
    store_code = (store_code or "").strip()
    key = (key or "").strip()
    if not store_code or not key:
        return _err("请提供 store_code 与 key")
    if value is None or str(value).strip() == "":
        return _err("请提供数值 value")
    try:
        v = float(value)
    except Exception:
        return _err(f"参数值必须是数字：{value}")
    with write_connection() as conn:
        _ensure_seed(conn)
        sr = conn.execute("SELECT * FROM ext_qsfin_stores WHERE code=?", (store_code,)).fetchone()
        if not sr:
            return _err(f"未找到门店：{store_code}", "not_found")
        pr = conn.execute("SELECT label, group_name, unit FROM ext_qsfin_params WHERE key=?", (key,)).fetchone()
        if not pr:
            return _err(f"未知参数：{key}", "not_found")
        if pr["group_name"] in GROUP_PARAM_GROUPS:
            return _err(f"「{pr['label']}」属于集团参数，请用 set_param 修改集团参数（所有门店共用）")
        exists = conn.execute("SELECT 1 FROM ext_qsfin_store_params WHERE store_code=? AND key=?", (store_code, key)).fetchone()
        if exists:
            conn.execute("UPDATE ext_qsfin_store_params SET value=?, note=? WHERE store_code=? AND key=?", (v, note, store_code, key))
        else:
            conn.execute("INSERT INTO ext_qsfin_store_params(store_code,key,value,note) VALUES(?,?,?,?)", (store_code, key, v, note))
        if key in STORE_COST_KEYS:
            conn.execute(f"UPDATE ext_qsfin_stores SET {key}=? WHERE code=?", (v, store_code))
        _m, pm, channels, _c = _load_core(conn)
        eff, model_s = _store_model(conn, pm, channels, sr)
        return _ok(f"{store_code}「{pr['label']}」= {v:g} {pr['unit']}", {"store_code": store_code, "key": key, "value": v, "model": model_s})


def set_param(key: str = "", value: Any = None) -> dict:
    """修改集团参数（supply / wholecow / threshold）。门店参数请用 set_store_param。"""
    if not key or value is None or value == "":
        return _ok("请提供参数 key 与 value", {"need_params": ["key", "value"]})
    try:
        v = float(value)
    except Exception:
        return _err(f"参数值必须是数字：{value}")
    with write_connection() as conn:
        _ensure_seed(conn)
        pr = conn.execute("SELECT label, unit, group_name FROM ext_qsfin_params WHERE key=?", (key,)).fetchone()
        if not pr:
            return _err(f"未知参数：{key}", "not_found")
        if pr["group_name"] not in GROUP_PARAM_GROUPS:
            return _err(f"「{pr['label']}」属于门店参数，请用 set_store_param 按门店修改（每家门店各自一套）")
        conn.execute("UPDATE ext_qsfin_params SET value=? WHERE key=?", (v, key))
        _meta, pm, channels, _cuts = _load_core(conn)
        gmodel, _pms, _ms = _group_all(conn, pm, channels)
        return _ok(f"已更新集团参数「{pr['label']}」= {v:g} {pr['unit']}", {"key": key, "value": v, "model": gmodel})


def reset_mock(days: int = 75) -> dict:
    with write_connection() as conn:
        info = seed_mock.seed_all(conn, reset=True, days=max(3, min(int(days or 75), 180)))
    return _ok("已重置为演示数据（mock）", info)


# ------------------------------------------------------------------ 标准成本
def get_bom() -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        cuts = rows(conn, "SELECT * FROM ext_qsfin_cuts ORDER BY sort")
        bom = rows(conn, "SELECT * FROM ext_qsfin_bom ORDER BY sort")
        rows_bom = compute.bom_rows(bom, cuts)
        avg_cost_rate = sum(r["cost"] / r["sell_price"] for r in rows_bom if r["sell_price"]) / len(rows_bom) if rows_bom else 0
        return _ok(
            f"{len(rows_bom)} 道鲜切菜品，平均食材成本率 {avg_cost_rate*100:.1f}%",
            {"cuts": cuts, "bom": rows_bom, "avg_cost_rate": compute.r4(avg_cost_rate)},
        )


def update_cut(name: str = "", price: Any = None, net_rate: Any = None, plate_g: Any = None,
               tolerance_g: Any = None, price_menu: Any = None, exp_coef: Any = None, cow_kg: Any = None) -> dict:
    if not name:
        return _ok("请提供部位名称 name 与要修改的字段", {"need_params": ["name"]})
    fields = {"price": price, "net_rate": net_rate, "plate_g": plate_g, "tolerance_g": tolerance_g,
              "price_menu": price_menu, "exp_coef": exp_coef, "cow_kg": cow_kg}
    sets, args = [], []
    sync_plate = None
    sync_price = None
    for k, v in fields.items():
        if v is None or v == "":
            continue
        try:
            fv = float(v)
        except Exception:
            return _err(f"{k} 必须是数字")
        if k == "net_rate" and not (0 < fv <= 1):
            return _err("净料率须在 (0, 1] 之间")
        sets.append(f"{k}=?")
        args.append(fv)
        if k == "plate_g":
            sync_plate = fv
        if k == "price_menu":
            sync_price = fv
    if not sets:
        return _err("没有可更新字段")
    with write_connection() as conn:
        _ensure_seed(conn)
        args.append(name)
        cur = conn.execute(f"UPDATE ext_qsfin_cuts SET {', '.join(sets)} WHERE name=?", args)
        if cur.rowcount == 0:
            return _err(f"未找到部位：{name}", "not_found")
        # 部位摆盘克重 / 参考售价同步到该部位的 BOM 菜品，保证单份成本与毛利率一致
        if sync_plate is not None:
            conn.execute("UPDATE ext_qsfin_bom SET plate_g=? WHERE cut=?", (sync_plate, name))
        if sync_price is not None:
            conn.execute("UPDATE ext_qsfin_bom SET sell_price=? WHERE cut=?", (sync_price, name))
    return _ok(f"已更新部位「{name}」参数")


def add_cut(name: str = "", price: Any = 0, net_rate: Any = 1, plate_g: Any = 0, price_menu: Any = 0,
            cow_kg: Any = 0, tolerance_g: Any = 4, exp_coef: Any = 1.0, status: str = "【图谱补录·待实测】") -> dict:
    """补录一个图谱参考部位（如脖仁 / 三花趾 / 牛尾 / 牛骨 / 牛油）到经营参数。"""
    name = (name or "").strip()
    if not name:
        return _err("请提供部位名称 name")
    try:
        nr = float(net_rate)
        if not (0 < nr <= 1):
            return _err("净料率须在 (0, 1] 之间")
        vals = (float(price or 0), nr, float(plate_g or 0), float(tolerance_g or 4), float(price_menu or 0), float(exp_coef or 1), float(cow_kg or 0))
    except Exception as exc:
        return _err(f"参数须为数字：{exc}")
    with write_connection() as conn:
        _ensure_seed(conn)
        if conn.execute("SELECT 1 FROM ext_qsfin_cuts WHERE name=?", (name,)).fetchone():
            return _err(f"部位已存在：{name}", "exists")
        sort = int(conn.execute("SELECT COALESCE(MAX(sort),0)+1 FROM ext_qsfin_cuts").fetchone()[0])
        conn.execute(
            "INSERT INTO ext_qsfin_cuts(name,price,net_rate,plate_g,tolerance_g,price_menu,exp_coef,cow_kg,status,sort) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (name, vals[0], vals[1], vals[2], vals[3], vals[4], vals[5], vals[6], status, sort),
        )
    return _ok(f"已补录部位「{name}」到经营参数（{status}）")


def get_recipes() -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        recipe = rows(conn, "SELECT * FROM ext_qsfin_recipe ORDER BY sort")
        cuts = rows(conn, "SELECT * FROM ext_qsfin_cuts ORDER BY sort")
        offcuts = rows(conn, "SELECT * FROM ext_qsfin_offcuts ORDER BY sort")
        summary = compute.recipe_summary(recipe, seed_mock.RECIPE_PRICES)
        return _ok(f"{len(summary)} 个多料配方", {"recipes": summary, "cuts": cuts, "offcuts": offcuts})


def get_wholecow() -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        _meta, pm, _ch, cuts = _load_core(conn)
        offcuts = rows(conn, "SELECT * FROM ext_qsfin_offcuts ORDER BY sort")
        wc = compute.whole_cow(pm, cuts, offcuts)
        case = compute.whole_cow_case(cuts, 24000.0, 120.0, offcuts, wc)
        return _ok(f"整牛待分摊净成本 {wc['allocable']:,.0f} 元", {**wc, "case": case})


def cut_atlas(cut: str = "") -> dict:
    """牛体部位图谱：部位参数 + BOM 菜品 + 整牛分摊合并视图。"""
    with write_connection() as conn:
        _ensure_seed(conn)
        meta, pm, _ch, cuts = _load_core(conn)
        bom = rows(conn, "SELECT * FROM ext_qsfin_bom ORDER BY sort")
        offcuts = rows(conn, "SELECT * FROM ext_qsfin_offcuts ORDER BY sort")
    cards = compute.bom_rows(bom, cuts)
    wc = compute.whole_cow(pm, cuts, offcuts)
    whole_map = {r["name"]: r for r in wc["rows"]}
    dishes_by_cut: dict[str, list] = {}
    for r in cards:
        dishes_by_cut.setdefault(r["cut"], []).append(r)
    out = []
    for c in cuts:
        ds = dishes_by_cut.get(c["name"], [])
        out.append({**c, "dishes": ds, "card": ds[0] if ds else None, "whole": whole_map.get(c["name"])})
    if cut:
        out = [c for c in out if c["name"] == cut]
        if not out:
            return _err(f"未找到部位：{cut}", "not_found")
    return _ok(
        f"{len(out)} 个部位图谱数据",
        {
            "cuts": out,
            "meta": meta,
            "totals": {"carcass_weight": wc["carcass_weight"], "total_cost": wc["total_cost"], "allocable": wc["allocable"], "parts_kg": wc["parts_kg"]},
        },
    )


# ------------------------------------------------------------------ 日清
def get_cash_daily(date_from: str = "", date_to: str = "", channel: str = "", light: str = "", limit: int = 2000) -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        sql = "SELECT * FROM ext_qsfin_cash_daily WHERE 1=1"
        args: list = []
        if date_from:
            sql += " AND date>=?"
            args.append(date_from)
        if date_to:
            sql += " AND date<=?"
            args.append(date_to)
        if channel:
            sql += " AND channel=?"
            args.append(channel)
        if light:
            sql += " AND light=?"
            args.append(light)
        sql += " ORDER BY date DESC, id ASC LIMIT ?"
        args.append(int(limit or 2000))
        rs = rows(conn, sql, args)
        # 汇总 / 灯号分布同样遵守全局期间（summary 不受 channel 自身筛选影响；lights 受 channel 筛选影响）
        df, da = "", []
        if date_from:
            df += " AND date>=?"
            da.append(date_from)
        if date_to:
            df += " AND date<=?"
            da.append(date_to)
        sm_cond, sm_args = df + (" AND light=?" if light else ""), da + ([light] if light else [])
        summary = rows(
            conn,
            "SELECT channel, COUNT(*) n, ROUND(SUM(receivable),2) receivable, ROUND(SUM(received),2) received, ROUND(SUM(diff),2) diff, "
            "SUM(CASE WHEN light='绿' THEN 1 ELSE 0 END) g, SUM(CASE WHEN light='黄' THEN 1 ELSE 0 END) y, SUM(CASE WHEN light='红' THEN 1 ELSE 0 END) r "
            f"FROM ext_qsfin_cash_daily WHERE 1=1{sm_cond} GROUP BY channel ORDER BY diff ASC",
            sm_args,
        )
        lt_cond, lt_args = df + (" AND channel=?" if channel else ""), da + ([channel] if channel else [])
        lights = rows(conn, f"SELECT light, COUNT(*) n FROM ext_qsfin_cash_daily WHERE 1=1{lt_cond} GROUP BY light", lt_args)
        dates = [r["date"] for r in rows(conn, "SELECT DISTINCT date FROM ext_qsfin_cash_daily ORDER BY date")]
        channels = [r["channel"] for r in rows(conn, "SELECT DISTINCT channel FROM ext_qsfin_cash_daily ORDER BY channel")]
        return _ok(f"{len(rs)} 条资金日清", {"rows": rs, "summary": summary, "lights": lights, "dates": dates, "channels": channels})


def get_beef_daily(date_from: str = "", date_to: str = "", cut: str = "", light: str = "", limit: int = 3000) -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        sql = "SELECT * FROM ext_qsfin_beef_daily WHERE 1=1"
        args: list = []
        if date_from:
            sql += " AND date>=?"
            args.append(date_from)
        if date_to:
            sql += " AND date<=?"
            args.append(date_to)
        if cut:
            sql += " AND cut=?"
            args.append(cut)
        if light:
            sql += " AND light=?"
            args.append(light)
        sql += " ORDER BY date DESC, id ASC LIMIT ?"
        args.append(int(limit or 3000))
        rs = rows(conn, sql, args)
        df, da = "", []
        if date_from:
            df += " AND date>=?"
            da.append(date_from)
        if date_to:
            df += " AND date<=?"
            da.append(date_to)
        sm_cond, sm_args = df + (" AND light=?" if light else ""), da + ([light] if light else [])
        summary = rows(
            conn,
            "SELECT cut, COUNT(*) n, ROUND(SUM(in_kg),1) in_kg, ROUND(SUM(std_net_kg),1) std_net_kg, ROUND(SUM(actual_kg),1) actual_kg, "
            "ROUND(SUM(loss_kg),2) loss_kg, ROUND(AVG(loss_rate),4) loss_rate, ROUND(AVG(yield_dev),4) yield_dev, "
            "SUM(CASE WHEN light='绿' THEN 1 ELSE 0 END) g, SUM(CASE WHEN light='黄' THEN 1 ELSE 0 END) y, SUM(CASE WHEN light='红' THEN 1 ELSE 0 END) r "
            f"FROM ext_qsfin_beef_daily WHERE 1=1{sm_cond} GROUP BY cut ORDER BY loss_rate DESC",
            sm_args,
        )
        lt_cond, lt_args = df + (" AND cut=?" if cut else ""), da + ([cut] if cut else [])
        lights = rows(conn, f"SELECT light, COUNT(*) n FROM ext_qsfin_beef_daily WHERE 1=1{lt_cond} GROUP BY light", lt_args)
        dates = [r["date"] for r in rows(conn, "SELECT DISTINCT date FROM ext_qsfin_beef_daily ORDER BY date")]
        cuts = [r["cut"] for r in rows(conn, "SELECT DISTINCT cut FROM ext_qsfin_beef_daily ORDER BY cut")]
        return _ok(f"{len(rs)} 条食材日清", {"rows": rs, "summary": summary, "lights": lights, "dates": dates, "cuts": cuts})


def get_vouchers(platform: str = "", limit: int = 500, date_from: str = "", date_to: str = "") -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        sql = "SELECT * FROM ext_qsfin_vouchers WHERE 1=1"
        args: list = []
        if platform:
            sql += " AND platform=?"
            args.append(platform)
        if date_from:
            sql += " AND date>=?"
            args.append(date_from)
        if date_to:
            sql += " AND date<=?"
            args.append(date_to)
        sql += " ORDER BY date DESC, id DESC LIMIT ?"
        args.append(int(limit or 500))
        rs = rows(conn, sql, args)
        cond2, args2 = "", []
        if date_from:
            cond2 += " AND date>=?"
            args2.append(date_from)
        if date_to:
            cond2 += " AND date<=?"
            args2.append(date_to)
        summary = rows(
            conn,
            "SELECT platform, coupon, SUM(qty) qty, ROUND(SUM(face_amount),2) face_amount, ROUND(SUM(paid_amount),2) paid_amount, "
            "ROUND(SUM(service_fee),2) service_fee, ROUND(SUM(talent_fee),2) talent_fee, ROUND(SUM(net),2) net, ROUND(SUM(bank_diff),2) bank_diff "
            f"FROM ext_qsfin_vouchers WHERE 1=1{cond2} GROUP BY platform, coupon ORDER BY paid_amount DESC",
            args2,
        )
        return _ok(f"{len(rs)} 条核销记录", {"rows": rs, "summary": summary})


# ------------------------------------------------------------------ 渠道
def get_channels() -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        _meta, pm, channels, _cuts = _load_core(conn)
        model, _pms_c, _ms_c = _group_all(conn, pm, channels)
        return _ok("渠道穿透结构已计算", {"channels": model["channels"], "checks": model["channel_checks"]})


def update_channel(name: str = "", share: Any = None, discount: Any = None, commission: Any = None,
                   traffic: Any = None, food_rate: Any = None, packaging: Any = None, tax: Any = None) -> dict:
    if not name:
        return _ok("请提供渠道名称 name 与要修改的字段", {"need_params": ["name"]})
    fields = {"share": share, "discount": discount, "commission": commission, "traffic": traffic,
              "food_rate": food_rate, "packaging": packaging, "tax": tax}
    sets, args = [], []
    for k, v in fields.items():
        if v is None or v == "":
            continue
        try:
            fv = float(v)
        except Exception:
            return _err(f"{k} 必须是数字")
        if fv < 0 or fv > 1:
            return _err(f"{k} 取值为 0–1 的小数（如 21% 填 0.21）")
        sets.append(f"{k}=?")
        args.append(fv)
    if not sets:
        return _err("没有可更新字段")
    with write_connection() as conn:
        _ensure_seed(conn)
        args.append(name)
        cur = conn.execute(f"UPDATE ext_qsfin_channels SET {', '.join(sets)} WHERE name=?", args)
        if cur.rowcount == 0:
            return _err(f"未找到渠道：{name}", "not_found")
        _meta, pm, channels, _cuts = _load_core(conn)
        model, _pms_c, _ms_c = _group_all(conn, pm, channels)
        return _ok(f"已更新渠道「{name}」", {"channels": model["channels"], "checks": model["channel_checks"]})


# ------------------------------------------------------------------ BEP
def get_bep() -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        _meta, pm, channels, _cuts = _load_core(conn)
        stores = rows(conn, "SELECT * FROM ext_qsfin_stores ORDER BY sort")
        pms, models = [], []
        for st in stores:
            eff, model_s = _store_model(conn, pm, channels, st)
            pms.append(eff)
            models.append(model_s)
        model = compute.group_model_from_stores(models, pms, channels)
        sens = compute.sensitivity(compute.group_params_from_stores(pms, models), channels)
        sd = rows(conn, "SELECT store_code, COUNT(DISTINCT date) d, SUM(revenue) rev, SUM(guests) g FROM ext_qsfin_store_daily GROUP BY store_code")
        sd_map = {r["store_code"]: r for r in sd}
        store_rows = []
        for st, eff, model_s in zip(stores, pms, models):
            rows_s = compute.store_bep_three([st], eff, model_s, sd_map)
            for r in rows_s:
                r["cm_rate"] = model_s["cm_rate"]
                r["fixed_total"] = model_s["fixed_total"]
            store_rows.extend(rows_s)
        return _ok("三种 BEP 与敏感性矩阵已计算（含单店三视图）", {"model": model, "sensitivity": sens, "stores": store_rows})


# ------------------------------------------------------------------ 尽调
def get_dd(status: str = "", priority: str = "", dimension: str = "") -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        sql = "SELECT * FROM ext_qsfin_dd WHERE 1=1"
        args: list = []
        for col, val in (("status", status), ("priority", priority), ("dimension", dimension)):
            if val:
                sql += f" AND {col}=?"
                args.append(val)
        sql += " ORDER BY seq"
        rs = rows(conn, sql, args)
        allr = rows(conn, "SELECT dimension, status, risk_level FROM ext_qsfin_dd")
        by_status: dict[str, int] = {}
        by_risk: dict[str, int] = {}
        for r in allr:
            by_status[r["status"]] = by_status.get(r["status"], 0) + 1
            by_risk[r["risk_level"]] = by_risk.get(r["risk_level"], 0) + 1
        return _ok(f"{len(rs)} 项尽调事项", {"rows": rs, "by_status": by_status, "by_risk": by_risk})


def update_dd(item_id: int = 0, status: str = "", finding: str = "", risk_level: str = "",
              action: str = "", owner: str = "", due_date: str = "") -> dict:
    try:
        iid = int(item_id or 0)
    except Exception:
        return _err("item_id 必须是整数")
    sets, args = [], []
    for k, v in (("status", status), ("finding", finding), ("risk_level", risk_level), ("action", action), ("owner", owner), ("due_date", due_date)):
        if v is not None and v != "":
            sets.append(f"{k}=?")
            args.append(v)
    if not sets:
        return _err("没有可更新字段")
    with write_connection() as conn:
        _ensure_seed(conn)
        args.append(iid)
        cur = conn.execute(f"UPDATE ext_qsfin_dd SET {', '.join(sets)} WHERE id=?", args)
        if cur.rowcount == 0:
            return _err("未找到尽调事项", "not_found")
    return _ok("已更新尽调记录")


# ------------------------------------------------------------------ 数据对接
def get_sources() -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        src = rows(conn, "SELECT * FROM ext_qsfin_sources ORDER BY id")
        logs = rows(conn, "SELECT * FROM ext_qsfin_import_log ORDER BY id DESC LIMIT 30")
        meta = {r["key"]: r["value"] for r in rows(conn, "SELECT key,value FROM ext_qsfin_meta")}
        return _ok("数据源与导入记录", {"sources": src, "logs": logs, "meta": meta})


def _f(x: Any, default: float = 0.0) -> float:
    try:
        s = str(x).strip().replace(",", "").replace("，", "")
        if s.endswith("%"):
            return float(s[:-1]) / 100.0
        return float(s) if s != "" else default
    except Exception:
        return default


def import_csv(dataset: str = "", csv_text: str = "", mode: str = "replace") -> dict:
    dataset = (dataset or "").strip()
    text = (csv_text or "").strip()
    if not dataset or not text:
        return _ok("请提供 dataset 与 CSV 文本", {"need_params": ["dataset", "csv_text"]})
    try:
        rdr = csv.DictReader(io.StringIO(text))
        recs = [dict(r) for r in rdr]
    except Exception as exc:
        return _err(f"CSV 解析失败：{exc}")
    recs = [{ (k or "").strip(): (v or "").strip() for k, v in r.items()} for r in recs]
    if not recs:
        return _err("CSV 没有数据行")

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with write_connection() as conn:
            _ensure_seed(conn)
            pm = compute.param_map(rows(conn, "SELECT * FROM ext_qsfin_params"))
            n = 0
            if dataset == "params":
                for r in recs:
                    if r.get("key"):
                        conn.execute("UPDATE ext_qsfin_params SET value=? WHERE key=?", (_f(r.get("value")), r["key"]))
                        n += 1
            elif dataset == "channels":
                for r in recs:
                    if r.get("name"):
                        conn.execute(
                            "UPDATE ext_qsfin_channels SET share=?,discount=?,commission=?,traffic=?,food_rate=?,packaging=?,tax=? WHERE name=?",
                            (_f(r.get("share")), _f(r.get("discount")), _f(r.get("commission")), _f(r.get("traffic")), _f(r.get("food_rate"), 0.41), _f(r.get("packaging")), _f(r.get("tax")), r["name"]),
                        )
                        n += 1
            elif dataset == "cuts":
                for r in recs:
                    if r.get("name"):
                        conn.execute(
                            "INSERT OR REPLACE INTO ext_qsfin_cuts(name,price,net_rate,plate_g,tolerance_g,price_menu,exp_coef,cow_kg,status,sort) VALUES(?,?,?,?,?,?,?,?,?,COALESCE((SELECT sort FROM ext_qsfin_cuts WHERE name=?),99))",
                            (r["name"], _f(r.get("price")), _f(r.get("net_rate"), 1), _f(r.get("plate_g"), 120), _f(r.get("tolerance_g"), 4), _f(r.get("price_menu")), _f(r.get("exp_coef"), 1), _f(r.get("cow_kg")), "【已导入·待复核】", r["name"]),
                        )
                        n += 1
            elif dataset == "cash_daily":
                if mode == "replace":
                    conn.execute("DELETE FROM ext_qsfin_cash_daily")
                for r in recs:
                    recv = _f(r.get("receivable"))
                    paid = _f(r.get("received"), recv)
                    diff = round(paid - recv, 2)
                    rate = diff / recv if recv else 0
                    light = "绿" if diff == 0 else ("黄" if abs(diff) <= pm.get("cash_yellow_max", 50) or abs(rate) <= pm.get("cash_yellow_rate", 0.003) else "红")
                    conn.execute(
                        "INSERT INTO ext_qsfin_cash_daily(date,shift,channel,receivable,received,diff,diff_rate,light,cashier,reviewer,reason,status,memo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (r.get("date", ""), r.get("shift", "晚班"), r.get("channel", ""), recv, paid, diff, round(rate, 5), light, r.get("cashier", ""), r.get("reviewer", ""), r.get("reason", ""), r.get("status", "已核对"), r.get("memo", "")),
                    )
                    n += 1
            elif dataset == "beef_daily":
                if mode == "replace":
                    conn.execute("DELETE FROM ext_qsfin_beef_daily")
                for r in recs:
                    cut = r.get("cut", "")
                    crow = conn.execute("SELECT net_rate FROM ext_qsfin_cuts WHERE name=?", (cut,)).fetchone()
                    std_rate = _f(r.get("std_rate"), float(crow["net_rate"]) if crow else 1.0)
                    in_kg = _f(r.get("in_kg"))
                    std_net = _f(r.get("std_net_kg"), round(in_kg * std_rate, 2))
                    actual = _f(r.get("actual_kg"))
                    y_rate = actual / in_kg if in_kg else 0
                    y_dev = round(y_rate - std_rate, 4)
                    theory = _f(r.get("theory_kg"))
                    close_kg = _f(r.get("close_kg"))
                    open_kg = _f(r.get("open_kg"))
                    loss = round(open_kg + std_net - close_kg - theory, 2)
                    loss_rate = loss / std_net if std_net else 0
                    if loss_rate > pm.get("beef_loss_yellow", 0.03) or abs(y_dev) > pm.get("yield_dev_yellow", 0.05):
                        light = "红"
                    elif loss_rate > pm.get("beef_loss_green", 0.015) or abs(y_dev) > pm.get("yield_dev_green", 0.02):
                        light = "黄"
                    else:
                        light = "绿"
                    conn.execute(
                        "INSERT INTO ext_qsfin_beef_daily(date,cut,open_kg,in_kg,doc_no,std_rate,std_net_kg,actual_kg,yield_rate,yield_dev,theory_kg,close_kg,loss_kg,loss_rate,light,note,reviewer) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (r.get("date", ""), cut, open_kg, in_kg, r.get("doc_no", ""), std_rate, std_net, actual, round(y_rate, 4), y_dev, theory, close_kg, loss, round(loss_rate, 4), light, r.get("note", ""), r.get("reviewer", "")),
                    )
                    n += 1
            elif dataset == "vouchers":
                if mode == "replace":
                    conn.execute("DELETE FROM ext_qsfin_vouchers")
                for r in recs:
                    face = _f(r.get("face"))
                    paid = _f(r.get("paid"))
                    qty = int(_f(r.get("qty"), 0))
                    srate = _f(r.get("service_rate"))
                    trate = _f(r.get("talent_rate"))
                    paid_amount = _f(r.get("paid_amount"), face * qty)
                    fee = round(paid_amount * srate, 2)
                    talent = round(paid_amount * trate, 2)
                    net = round(paid_amount - fee - talent, 2)
                    bank = _f(r.get("bank_received"), net)
                    diff = round(bank - net, 2)
                    conn.execute(
                        "INSERT INTO ext_qsfin_vouchers(date,platform,coupon,face,paid,discount,qty,face_amount,paid_amount,service_rate,service_fee,talent_rate,talent_fee,net,bank_received,bank_diff,light) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (r.get("date", ""), r.get("platform", ""), r.get("coupon", ""), face, paid, round(1 - paid / face, 4) if face else 0, qty, round(face * qty, 2), round(paid_amount, 2), srate, fee, trate, talent, net, bank, diff, "绿" if abs(diff) <= 1 else ("黄" if abs(diff) <= 10 else "红")),
                    )
                    n += 1
            elif dataset == "dd":
                for r in recs:
                    seq = r.get("seq")
                    if seq and seq.isdigit():
                        conn.execute(
                            "UPDATE ext_qsfin_dd SET status=?, finding=?, risk_level=?, action=?, owner=?, due_date=? WHERE seq=?",
                            (r.get("status", "待填") or "待填", r.get("finding", ""), r.get("risk_level", "待评") or "待评", r.get("action", ""), r.get("owner", ""), r.get("due_date", ""), int(seq)),
                        )
                        n += 1
            elif dataset == "store_daily":
                if mode == "replace":
                    conn.execute("DELETE FROM ext_qsfin_store_daily")
                for r in recs:
                    if r.get("store_code") and r.get("date"):
                        rev = _f(r.get("revenue"))
                        gs = int(_f(r.get("guests"), 0)) or (int(round(rev / 105)) if rev > 0 else 0)
                        conn.execute(
                            "INSERT INTO ext_qsfin_store_daily(date,store_code,revenue,guests,note) VALUES(?,?,?,?,?) "
                            "ON CONFLICT(date,store_code) DO UPDATE SET revenue=excluded.revenue, guests=excluded.guests, note=excluded.note",
                            (r["date"], r["store_code"], round(rev, 2), gs, r.get("note", "") or "CSV 导入"),
                        )
                        n += 1
            elif dataset == "purchases":
                # purchases: batch_no,date,supplier,carcass_kg,unit_price,碎肉/边角料（可选）
                for r in recs:
                    if not r.get("date"):
                        continue
                    bn = r.get("batch_no") or f"TZ-{r['date'].replace('-', '')[2:]}-{n + 1}"
                    ck = _f(r.get("carcass_kg"))
                    up = _f(r.get("unit_price"))
                    off = _f(r.get("offcut_kg"))
                    _prrow = conn.execute("SELECT value FROM ext_qsfin_params WHERE key='sc_processing_rate'").fetchone()
                    _pdef = float(_prrow[0]) if _prrow else 0.0
                    prate = _f(r.get("processing_rate"), _pdef) if r.get("processing_rate") not in (None, "") else _pdef
                    pfee = _f(r.get("processing_fee"), round(ck * prate, 2)) if r.get("processing_fee") not in (None, "") else round(ck * prate, 2)
                    conn.execute(
                        "INSERT INTO ext_qsfin_sc_purchases(batch_no,date,supplier,supplier_code,carcass_kg,unit_price,total_cost,processing_rate,processing_fee,offcut_kg,meatball_kg,note) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(batch_no) DO UPDATE SET date=excluded.date, supplier=excluded.supplier, supplier_code=excluded.supplier_code, "
                        "carcass_kg=excluded.carcass_kg, unit_price=excluded.unit_price, total_cost=excluded.total_cost, "
                        "processing_rate=excluded.processing_rate, processing_fee=excluded.processing_fee, "
                        "offcut_kg=excluded.offcut_kg, meatball_kg=excluded.meatball_kg, note=excluded.note",
                        (bn, r["date"], r.get("supplier", "") or "临安屠宰场", r.get("supplier_code", ""), ck, up, round(ck * up, 2), prate, pfee, off, off, r.get("note", "") or "CSV 导入"),
                    )
                    n += 1
            elif dataset == "cut_output":
                # cut_output: batch_no,cut,kg
                for r in recs:
                    if r.get("batch_no") and r.get("cut"):
                        kg = _f(r.get("kg"))
                        conn.execute("DELETE FROM ext_qsfin_sc_cut_output WHERE batch_no=? AND cut=?", (r["batch_no"], r["cut"]))
                        conn.execute("INSERT INTO ext_qsfin_sc_cut_output(batch_no,cut,kg) VALUES(?,?,?)", (r["batch_no"], r["cut"], round(kg, 2)))
                        n += 1
            else:
                return _err(f"不支持的数据集：{dataset}（可选 params/channels/cuts/cash_daily/beef_daily/vouchers/store_daily/purchases/cut_output/dd）")

            conn.execute("INSERT INTO ext_qsfin_import_log(ts,dataset,rows,mode,note) VALUES(?,?,?,?,?)", (now, dataset, n, mode, "管理页 CSV 导入"))
            src = conn.execute("SELECT id FROM ext_qsfin_sources WHERE dataset=?", (dataset,)).fetchone()
            if src:
                conn.execute("UPDATE ext_qsfin_sources SET last_import=?, rows=?, status='已导入' WHERE id=?", (now, n, src["id"]))
        return _ok(f"已导入 {dataset}：{n} 行（{mode}）", {"dataset": dataset, "rows": n, "mode": mode})
    except Exception as exc:
        return _err(f"导入失败：{exc}", "import_failed")


# ================================================================== 供应链视角
def _supply_rows(conn: sqlite3.Connection) -> tuple[list[dict], float]:
    """配送明细 + 内部结算单价 = 整牛分摊单位成本（相对售价法） × (1 + 加价率)。
    手打牛肉丸按「碎肉/边角料」的整牛分摊单位成本计。"""
    pm = compute.param_map(rows(conn, "SELECT * FROM ext_qsfin_params"))
    markup = pm.get("sc_markup", 0.10)
    cuts = rows(conn, "SELECT * FROM ext_qsfin_cuts ORDER BY sort")
    offcuts = rows(conn, "SELECT * FROM ext_qsfin_offcuts ORDER BY sort")
    wc = compute.whole_cow(pm, cuts, offcuts)
    unit_cost = {r["name"]: float(r["unit_cost_rel"]) for r in wc["rows"]}
    ds = rows(conn, "SELECT * FROM ext_qsfin_deliveries ORDER BY date, id")
    price_cache: dict[str, float] = {}
    for d in ds:
        name = "碎肉/边角料" if d["cut"] == "手打牛肉丸" else d["cut"]
        if name not in price_cache:
            price_cache[name] = round(unit_cost.get(name, 0) * (1 + markup), 2)
        d["unit_price"] = price_cache[name]
        d["amount"] = round(float(d["kg"]) * d["unit_price"], 2)
    return ds, markup


def sc_overview(date_from: str = "", date_to: str = "") -> dict:
    """供应链视角总览：整牛采购 → 分割出成 → 边角料制丸 → 每日三配 → 内部结算损益。支持全局期间 date_from/date_to。"""
    cond, args = "", []
    if date_from:
        cond += " AND date>=?"
        args.append(date_from)
    if date_to:
        cond += " AND date<=?"
        args.append(date_to)
    with write_connection() as conn:
        _ensure_seed(conn)
        pm = compute.param_map(rows(conn, "SELECT * FROM ext_qsfin_params"))
        pur = conn.execute(
            "SELECT COUNT(*) n, ROUND(SUM(carcass_kg),1) carcass, ROUND(SUM(total_cost),2) cost, ROUND(AVG(unit_price),2) unit_price, "
            f"ROUND(SUM(offcut_kg),1) offcut, ROUND(COALESCE(SUM(processing_fee),0),2) proc, MIN(date) d0, MAX(date) d1, COUNT(DISTINCT date) days FROM ext_qsfin_sc_purchases WHERE 1=1{cond}",
            args,
        ).fetchone()
        cut_out = rows(
            conn,
            "SELECT o.cut, ROUND(SUM(o.kg),1) kg FROM ext_qsfin_sc_cut_output o "
            f"JOIN ext_qsfin_sc_purchases p ON p.batch_no=o.batch_no WHERE 1=1{cond.replace('date', 'p.date')} GROUP BY o.cut ORDER BY kg DESC",
            args,
        )
        parts_kg = sum(float(r["kg"]) for r in cut_out)
        ds_all, markup = _supply_rows(conn)
        ds = [r for r in ds_all if (not date_from or r["date"] >= date_from) and (not date_to or r["date"] <= date_to)]
        revenue = sum(r["amount"] for r in ds)
        meatball_kg = sum(float(r["kg"]) for r in ds if r["cut"] == "手打牛肉丸")
        meatball_rev = sum(r["amount"] for r in ds if r["cut"] == "手打牛肉丸")
        trips = len({(r["date"], r["slot"]) for r in ds})  # 每条线路（日期×时段）算 1 趟冷链
        trips = int(trips)
        stores_n = conn.execute("SELECT COUNT(*) FROM ext_qsfin_stores").fetchone()[0]
        bypro = conn.execute("SELECT ROUND(COALESCE(SUM(kg*price),0),2) FROM ext_qsfin_offcuts WHERE item NOT LIKE '%碎肉%'").fetchone()[0]
        byproduct_per_cow = float(bypro or 0)
        stores_all = rows(conn, "SELECT code, name, area, seats, status, sort FROM ext_qsfin_stores ORDER BY sort")
        agg: dict[str, dict] = {}
        for r in ds:
            a = agg.setdefault(r["store_code"], {"kg": 0.0, "dates": set()})
            a["kg"] += float(r["kg"])
            a["dates"].add(r["date"])
        by_store = [
            {"code": s["code"], "name": s["name"], "area": s["area"], "seats": s["seats"], "status": s["status"],
             "kg": compute.r2(agg.get(s["code"], {}).get("kg", 0)), "days": len(agg.get(s["code"], {}).get("dates", ()))}
            for s in stores_all
        ]
        slot_agg: dict[str, dict] = {}
        for r in ds:
            a = slot_agg.setdefault(r["slot"], {"slot": r["slot"], "n": 0, "kg": 0.0})
            a["n"] += 1
            a["kg"] += float(r["kg"])
        by_slot = [{"slot": s, "n": slot_agg.get(s, {}).get("n", 0), "kg": compute.r2(slot_agg.get(s, {}).get("kg", 0))} for s in ("早", "午", "晚") if s in slot_agg]

    cows = int(pur["n"] or 0)
    # 采购按「整牛头数」折算：mock 每批次 1 头
    byproduct_rev = byproduct_per_cow * cows  # 牛骨/牛油/筋腱等副产品对外收入
    processing = float(pur["proc"] or 0)  # 各批次加工费合计（元/kg × 胴体，批次可单独维护）
    logistics = int(trips) * pm.get("sc_logistics_trip", 0)
    cost = float(pur["cost"] or 0)
    gross = (revenue + byproduct_rev) - cost - processing - logistics
    return _ok(
        "供应链视角已计算",
        {
            "purchases": {
                "batches": cows,
                "carcass_kg": compute.r2(pur["carcass"] or 0),
                "cost": compute.r2(cost),
                "avg_unit_price": compute.r2(pur["unit_price"] or 0),
                "offcut_kg": compute.r2(pur["offcut"] or 0),
                "days": int(pur["days"] or 0),
                "start": pur["d0"],
                "end": pur["d1"],
            },
            "outputs": {
                "parts_kg": compute.r2(parts_kg),
                "cuts": cut_out,
                "yield_rate": compute.r4(parts_kg / float(pur["carcass"] or 1)),
                "meatball_kg": compute.r2(meatball_kg),
                "meatball_rev": compute.r2(meatball_rev),
            },
            "delivery": {"stores": stores_n, "trips": int(trips), "slots": by_slot, "by_store": by_store},
            "pnl": {
                "revenue": compute.r2(revenue),
                "purchase_cost": compute.r2(cost),
                "byproduct_rev": compute.r2(byproduct_rev),
                "processing": compute.r2(processing),
                "logistics": compute.r2(logistics),
                "gross": compute.r2(gross),
                "margin_rate": compute.r4(gross / (revenue + byproduct_rev)) if (revenue + byproduct_rev) else 0,
                "markup": markup,
                "per_cow_revenue": compute.r2((revenue + byproduct_rev) / cows) if cows else 0,
                "per_cow_gross": compute.r2(gross / cows) if cows else 0,
            },
            "params": {k: pm.get(k, 0) for k in ("sc_processing_rate", "sc_logistics_trip", "sc_markup")},
        },
    )


def sc_batches(date_from: str = "", limit: int = 60, date_to: str = "") -> dict:
    """整牛采购批次与分割出成明细。"""
    with write_connection() as conn:
        _ensure_seed(conn)
        sql = "SELECT * FROM ext_qsfin_sc_purchases WHERE 1=1"
        args: list = []
        if date_from:
            sql += " AND date>=?"
            args.append(date_from)
        if date_to:
            sql += " AND date<=?"
            args.append(date_to)
        sql += " ORDER BY date DESC, batch_no DESC LIMIT ?"
        args.append(int(limit or 60))
        batches = rows(conn, sql, args)
        out_rows = rows(conn, "SELECT batch_no, cut, kg FROM ext_qsfin_sc_cut_output")
        by_batch: dict[str, list] = {}
        for r in out_rows:
            by_batch.setdefault(r["batch_no"], []).append(r)
        for b in batches:
            b["outputs"] = by_batch.get(b["batch_no"], [])
            b["parts_kg"] = compute.r2(sum(x["kg"] for x in b["outputs"]))
            b["yield_rate"] = compute.r4(b["parts_kg"] / b["carcass_kg"]) if b["carcass_kg"] else 0
        return _ok(f"{len(batches)} 个采购批次", {"batches": batches})


def sc_deliveries(date_from: str = "", date_to: str = "", store_code: str = "", slot: str = "", cut: str = "", limit: int = 800) -> dict:
    """每日三配（早/午/晚）配送明细与按门店 / 时段 / 部位汇总。"""
    with write_connection() as conn:
        _ensure_seed(conn)
        ds, _markup = _supply_rows(conn)
        rs = ds
        if date_from:
            rs = [r for r in rs if r["date"] >= date_from]
        if date_to:
            rs = [r for r in rs if r["date"] <= date_to]
        if store_code:
            rs = [r for r in rs if r["store_code"] == store_code]
        if slot:
            rs = [r for r in rs if r["slot"] == slot]
        if cut:
            rs = [r for r in rs if r["cut"] == cut]
        rs = rs[: int(limit or 800)]
        stores = rows(conn, "SELECT code, name FROM ext_qsfin_stores ORDER BY sort")
        dates = [r["date"] for r in rows(conn, "SELECT DISTINCT date FROM ext_qsfin_deliveries ORDER BY date")]
        return _ok(
            f"{len(rs)} 条配送明细",
            {
                "rows": rs,
                "stores": stores,
                "dates": dates,
                "summary_store": rows(conn, "SELECT store_code, ROUND(SUM(kg),1) kg, COUNT(*) n FROM ext_qsfin_deliveries GROUP BY store_code ORDER BY store_code"),
                "summary_slot": rows(conn, "SELECT slot, ROUND(SUM(kg),1) kg FROM ext_qsfin_deliveries GROUP BY slot ORDER BY CASE slot WHEN '早' THEN 1 WHEN '午' THEN 2 ELSE 3 END"),
            },
        )


def list_stores(date_from: str = "", date_to: str = "") -> dict:
    """多门店列表：每店接货量、内部结算额、估算月营收、门店 BEP 与安全边际。支持全局期间。"""
    with write_connection() as conn:
        _ensure_seed(conn)
        pm = compute.param_map(rows(conn, "SELECT * FROM ext_qsfin_params"))
        channels = rows(conn, "SELECT * FROM ext_qsfin_channels ORDER BY sort")
        model, _pms_l, _ms_l = _group_all(conn, pm, channels)
        stores = rows(conn, "SELECT * FROM ext_qsfin_stores ORDER BY sort")
        store_models = {}
        for st in stores:
            _eff, _ms = _store_model(conn, pm, channels, st)
            store_models[st["code"]] = (_eff, _ms)
        ds_all, _markup = _supply_rows(conn)
        ds = [r for r in ds_all if (not date_from or r["date"] >= date_from) and (not date_to or r["date"] <= date_to)]
        days_n = len({r["date"] for r in ds}) or 1
        sd_cond, sd_args = " WHERE 1=1", []
        if date_from:
            sd_cond += " AND date>=?"
            sd_args.append(date_from)
        if date_to:
            sd_cond += " AND date<=?"
            sd_args.append(date_to)
        sd = rows(conn, f"SELECT store_code, COUNT(DISTINCT date) d, SUM(revenue) rev, SUM(guests) g FROM ext_qsfin_store_daily{sd_cond} GROUP BY store_code", sd_args)
        sd_map = {r["store_code"]: r for r in sd}
        for s in stores:
            mine = [r for r in ds if r["store_code"] == s["code"]]
            kg = sum(float(r["kg"]) for r in mine)
            amt = sum(r["amount"] for r in mine)
            daily_amt = amt / days_n
            row_sd = sd_map.get(s["code"])
            if row_sd and row_sd["d"]:
                monthly_rev = float(row_sd["rev"]) / float(row_sd["d"]) * 30
            else:
                monthly_rev = float(s["seats"]) * pm.get("turnover", 2.5) * pm.get("avg_ticket", 105) * 30
            eff, ms = store_models.get(s["code"], (pm, model))
            fixed = ms["fixed_total"]
            cm_s = ms["cm_rate"]
            bep = fixed / cm_s if cm_s > 0 else 0
            s.update(
                {
                    "cm_rate": compute.r4(cm_s),
                    "beef_food_rate_eff": compute.r4(eff.get("beef_food_rate", 0)),
                }
            )
            s.update(
                {
                    "kg": compute.r2(kg),
                    "amount": compute.r2(amt),
                    "daily_kg": compute.r2(kg / days_n),
                    "daily_amount": compute.r2(daily_amt),
                    "monthly_settlement": compute.r2(daily_amt * 30),
                    "monthly_revenue": compute.r2(monthly_rev),
                    "fixed_total": compute.r2(fixed),
                    "bep": compute.r2(bep),
                    "safety_margin": compute.r4((monthly_rev - bep) / monthly_rev) if monthly_rev else 0,
                    "food_cost_ratio": compute.r4((daily_amt * 30) / monthly_rev) if monthly_rev else 0,
                }
            )
        return _ok(f"{len(stores)} 家门店", {"stores": stores, "days": days_n, "cm_rate": model["cm_rate"]})


def store_detail(store_code: str = "", date_from: str = "", date_to: str = "") -> dict:
    """单店经营视角：接货结构（部位 / 时段 / 日趋势）+ 门店 BEP。支持全局期间。"""
    if not store_code:
        return _err("请提供 store_code")
    with write_connection() as conn:
        _ensure_seed(conn)
        st = conn.execute("SELECT * FROM ext_qsfin_stores WHERE code=?", (store_code,)).fetchone()
        if not st:
            return _err(f"未找到门店：{store_code}", "not_found")
        ds_all, _markup = _supply_rows(conn)
        mine = [r for r in ds_all if r["store_code"] == store_code
                and (not date_from or r["date"] >= date_from) and (not date_to or r["date"] <= date_to)]
        by_cut: dict[str, dict] = {}
        by_slot: dict[str, dict] = {}
        by_date: dict[str, float] = {}
        for r in mine:
            c = by_cut.setdefault(r["cut"], {"cut": r["cut"], "kg": 0.0, "amount": 0.0})
            c["kg"] += float(r["kg"])
            c["amount"] += r["amount"]
            sl = by_slot.setdefault(r["slot"], {"slot": r["slot"], "kg": 0.0, "amount": 0.0})
            sl["kg"] += float(r["kg"])
            sl["amount"] += r["amount"]
            by_date[r["date"]] = by_date.get(r["date"], 0.0) + r["amount"]
        cuts = sorted(by_cut.values(), key=lambda x: -x["amount"])
        slots = sorted(by_slot.values(), key=lambda x: ["早", "午", "晚"].index(x["slot"]))
        trend = [{"date": k, "amount": compute.r2(v)} for k, v in sorted(by_date.items())]
        pm_all = compute.param_map(rows(conn, "SELECT * FROM ext_qsfin_params"))
        _chs = rows(conn, "SELECT * FROM ext_qsfin_channels ORDER BY sort")
        pm, _ms_s = _store_model(conn, pm_all, _chs, st)
        days_n = len(by_date) or 1
        total_amt = sum(x["amount"] for x in mine)
        sd_cond, sd_args = " AND store_code=?", [store_code]
        if date_from:
            sd_cond += " AND date>=?"
            sd_args.append(date_from)
        if date_to:
            sd_cond += " AND date<=?"
            sd_args.append(date_to)
        sd = conn.execute(f"SELECT COUNT(DISTINCT date) d, COALESCE(SUM(revenue),0) rev, COALESCE(SUM(guests),0) g FROM ext_qsfin_store_daily WHERE 1=1{sd_cond}", sd_args).fetchone()
        if sd and sd["d"]:
            monthly_rev = float(sd["rev"]) / float(sd["d"]) * 30
        else:
            monthly_rev = float(st["seats"]) * pm.get("turnover", 2.5) * pm.get("avg_ticket", 105) * 30
        fixed = float(st["rent"]) + float(st["labor"]) + float(st["other_fixed"]) + pm.get("depreciation", 0)
        return _ok(
            f"{st['name']} 门店视角",
            {
                "store": dict(st),
                "summary": {
                    "kg": compute.r2(sum(x["kg"] for x in mine)),
                    "amount": compute.r2(total_amt),
                    "days": days_n,
                    "daily_amount": compute.r2(total_amt / days_n),
                    "monthly_settlement": compute.r2(total_amt / days_n * 30),
                    "monthly_revenue": compute.r2(monthly_rev),
                    "fixed_total": compute.r2(fixed),
                    "food_cost_ratio": compute.r4((total_amt / days_n * 30) / monthly_rev) if monthly_rev else 0,
                },
                "by_cut": [{"cut": c["cut"], "kg": compute.r2(c["kg"]), "amount": compute.r2(c["amount"])} for c in cuts],
                "by_slot": [{"slot": s["slot"], "kg": compute.r2(s["kg"]), "amount": compute.r2(s["amount"])} for s in slots],
                "trend": trend,
            },
        )


# ================================================================== 期间维度（年 / 月 / 日）
def _parse_period(period: str) -> tuple[str, str, str, bool]:
    """返回 (start, end, label, is_day)。period: 'YYYY' | 'YYYY-MM' | 'YYYY-MM-DD'。"""
    p = (period or "").strip()
    if len(p) == 4 and p.isdigit():
        return f"{p}-01-01", f"{p}-12-31", f"{p}年", False
    if len(p) == 7 and p[4] == "-":
        return f"{p}-01", f"{p}-31", f"{p[:4]}年{p[5:]}月", False
    if len(p) == 10:
        return p, p, p, True
    return "0000-00-00", "9999-12-31", "全部期间", False


def period_list() -> dict:
    """可选期间：有数据的年 / 月 / 日。"""
    with write_connection() as conn:
        _ensure_seed(conn)
        days = [r["date"] for r in rows(conn, "SELECT DISTINCT date FROM ext_qsfin_store_daily ORDER BY date")]
        months = sorted({d[:7] for d in days})
        years = sorted({d[:4] for d in days})
        return _ok("期间列表", {"years": years, "months": months, "days": days, "default": months[-1] if months else ""})


def period_overview(period: str = "") -> dict:
    """总览（年/月/日维度）：集团营业、供应链采购/配送/毛利、门店对比。"""
    with write_connection() as conn:
        _ensure_seed(conn)
        if not (period or "").strip():
            last = conn.execute("SELECT MAX(date) d FROM ext_qsfin_store_daily").fetchone()[0] or ""
            period = last[:7] if last else "2026-12"
        d0, d1, label, is_day = _parse_period(period)
        pm = compute.param_map(rows(conn, "SELECT * FROM ext_qsfin_params"))
        channels = rows(conn, "SELECT * FROM ext_qsfin_channels ORDER BY sort")
        stores = rows(conn, "SELECT * FROM ext_qsfin_stores ORDER BY sort")
        _pms_po, _ms_po = [], []
        for _st in stores:
            _eff0, _m0 = _store_model(conn, pm, channels, _st)
            _pms_po.append(_eff0)
            _ms_po.append(_m0)
        _store_ms = dict(zip([_st["code"] for _st in stores], _ms_po))
        model = compute.group_model_from_stores(_ms_po, _pms_po, channels)
        sd = rows(conn, "SELECT * FROM ext_qsfin_store_daily WHERE date>=? AND date<=? ORDER BY date", (d0, d1))
        ds, markup = _supply_rows(conn)
        dd = [r for r in ds if d0 <= r["date"] <= d1]

        ds_dates = rows(conn, "SELECT MIN(date) a, MAX(date) b FROM ext_qsfin_store_daily WHERE date>=? AND date<=?", (d0, d1))[0]
        # 数据实际区间（月/年维度下数据可能不完整，用实际数据区间）
        actual_days = len({r["date"] for r in sd})
        a_start = min([r["date"] for r in sd], default=d0)
        a_end = max([r["date"] for r in sd], default=d1)
        # 数据覆盖区间（实际）：period 截取到已有数据
        sd = [r for r in sd if a_start <= r["date"] <= a_end]
        dd = [r for r in dd if a_start <= r["date"] <= a_end] or dd

        revenue = sum(float(r["revenue"]) for r in sd)
        guests = sum(int(r["guests"]) for r in sd)
        ticket = revenue / guests if guests else 0

        purch = rows(conn, "SELECT * FROM ext_qsfin_sc_purchases WHERE date>=? AND date<=? ORDER BY date", (a_start, a_end))
        cows = len(purch)
        carcass_kg = sum(float(p["carcass_kg"]) for p in purch)
        purchase_cost = sum(float(p["total_cost"]) for p in purch)
        offcut_kg = sum(float(p["offcut_kg"]) for p in purch)
        out_kg = conn.execute(
            "SELECT COALESCE(SUM(o.kg),0) k FROM ext_qsfin_sc_cut_output o JOIN ext_qsfin_sc_purchases p ON p.batch_no=o.batch_no "
            "WHERE p.date>=? AND p.date<=?", (a_start, a_end)).fetchone()[0]

        settle = sum(r["amount"] for r in dd)
        dlv_kg = sum(float(r["kg"]) for r in dd)
        byproduct = sum(float(o["kg"]) * float(o["price"]) for o in rows(conn, "SELECT * FROM ext_qsfin_offcuts WHERE item NOT LIKE '%碎肉%'")) * cows
        processing = sum(float(p.get("processing_fee") or 0) for p in purch)
        trips = len({(r["date"], r["slot"]) for r in dd})
        logistics = trips * pm.get("sc_logistics_trip", 0)
        sc_gross = settle + byproduct - purchase_cost - processing - logistics

        fixed_total = sum(float(s["rent"]) + float(s["labor"]) + float(s["other_fixed"]) for s in stores) + pm.get("depreciation", 0) * len(stores)
        # 日趋势 / 月趋势
        if is_day:
            trend_keys = [a_start]
        elif len(period) == 4:
            trend_keys = sorted({r["date"][:7] for r in sd})
        else:
            trend_keys = sorted({r["date"] for r in sd})
        rev_by_key: dict[str, float] = {}
        for r in sd:
            k = r["date"][:7] if len(period) == 4 else r["date"]
            rev_by_key[k] = rev_by_key.get(k, 0.0) + float(r["revenue"])
        trend = [{"key": k, "revenue": compute.r2(rev_by_key.get(k, 0))} for k in trend_keys]

        store_rows = []
        for s in stores:
            code = s["code"]
            s_rev = sum(float(r["revenue"]) for r in sd if r["store_code"] == code)
            s_guests = sum(int(r["guests"]) for r in sd if r["store_code"] == code)
            s_amt = sum(r["amount"] for r in dd if r["store_code"] == code)
            s_kg = sum(float(r["kg"]) for r in dd if r["store_code"] == code)
            days_n = len({r["date"] for r in sd if r["store_code"] == code}) or 1
            ms_s = _store_ms.get(code, model)
            fixed = ms_s["fixed_total"]
            monthly_rev = s_rev / days_n * 30
            bep = fixed / ms_s["cm_rate"] if ms_s["cm_rate"] > 0 else 0
            store_rows.append({
                "code": code, "name": s["name"], "region": s["area"], "status": s["status"],
                "seats": s["seats"], "area_m2": s["area_m2"],
                "revenue": compute.r2(s_rev), "guests": s_guests,
                "avg_ticket": compute.r2(s_rev / s_guests) if s_guests else 0,
                "daily_revenue": compute.r2(s_rev / days_n),
                "kg": compute.r2(s_kg), "settlement": compute.r2(s_amt),
                "settlement_monthly": compute.r2(s_amt / days_n * 30),
                "revenue_monthly": compute.r2(monthly_rev),
                "fixed": compute.r2(fixed), "bep": compute.r2(bep),
                "safety_margin": compute.r4((monthly_rev - bep) / monthly_rev) if monthly_rev else 0,
                "beef_cost_ratio": compute.r4(s_amt / s_rev) if s_rev else 0,
            })

        return _ok(f"{label} 总览", {
            "period": period, "label": label, "is_day": is_day,
            "range": {"start": a_start, "end": a_end, "days": actual_days},
            "kpi": {
                "revenue": compute.r2(revenue), "guests": guests, "avg_ticket": compute.r2(ticket),
                "daily_revenue": compute.r2(revenue / actual_days) if actual_days else 0,
                "store_count": len(stores), "cm_rate": model["cm_rate"],
                "purchase_cost": compute.r2(purchase_cost), "cows": cows,
                "carcass_kg": compute.r2(carcass_kg), "cut_kg": compute.r2(float(out_kg or 0)),
                "offcut_kg": compute.r2(offcut_kg),
                "settlement": compute.r2(settle), "delivery_kg": compute.r2(dlv_kg),
                "supply_gross": compute.r2(sc_gross),
                "supply_margin_rate": compute.r4(sc_gross / (settle + byproduct)) if (settle + byproduct) else 0,
                "store_fixed_month": compute.r2(fixed_total),
                "settlement_ratio": compute.r4(settle / revenue) if revenue else 0,
            },
            "trend": trend,
            "stores": store_rows,
        })


# ================================================================== 基础数据：门店 / 日录入
def update_store(code: str = "", name: str = "", region: str = "", address: str = "", area_m2: Any = None,
                 seats: Any = None, tables: Any = None, rent: Any = None, labor: Any = None,
                 other_fixed: Any = None, decoration: Any = None, deposit: Any = None,
                 status: str = "", manager: str = "", open_date: str = "") -> dict:
    """修改门店基础信息（名称/地址/面积/餐位/桌数/租金/人工/其他固定/装修/押金/状态/店长/开业日）。"""
    code = (code or "").strip()
    if not code:
        return _err("请提供门店编码 code")
    text_fields = {"name": name, "area": region, "address": address, "status": status, "manager": manager, "open_date": open_date}
    num_fields = {"area_m2": area_m2, "seats": seats, "tables": tables, "rent": rent, "labor": labor,
                  "other_fixed": other_fixed, "decoration": decoration, "deposit": deposit}
    sets, args = [], []
    for k, v in text_fields.items():
        if v:
            sets.append(f"{k}=?")
            args.append(v)
    for k, v in num_fields.items():
        if v is not None and v != "":
            try:
                sets.append(f"{k}=?")
                args.append(float(v))
            except Exception:
                return _err(f"{k} 必须是数字")
    if not sets:
        return _err("没有可更新字段")
    with write_connection() as conn:
        _ensure_seed(conn)
        args.append(code)
        cur = conn.execute(f"UPDATE ext_qsfin_stores SET {', '.join(sets)} WHERE code=?", args)
        if cur.rowcount == 0:
            return _err(f"未找到门店：{code}", "not_found")
        # 门店参数表与门店信息表的 rent / labor / other_fixed 保持同步（门店参数是唯一计算来源）
        for k in ("rent", "labor", "other_fixed"):
            if k in num_fields and num_fields[k] is not None and num_fields[k] != "":
                conn.execute(
                    "INSERT INTO ext_qsfin_store_params(store_code,key,value,note) VALUES(?,?,?,?) "
                    "ON CONFLICT(store_code,key) DO UPDATE SET value=excluded.value",
                    (code, k, float(num_fields[k]), ""),
                )
    return _ok(f"已更新门店「{code}」基础信息")


def get_store_daily(date_from: str = "", date_to: str = "", store_code: str = "", limit: int = 400) -> dict:
    """门店日报（日维度）：日期、门店、营业额、客流。"""
    with write_connection() as conn:
        _ensure_seed(conn)
        sql = "SELECT d.*, s.name store_name FROM ext_qsfin_store_daily d LEFT JOIN ext_qsfin_stores s ON s.code=d.store_code WHERE 1=1"
        args: list = []
        if date_from:
            sql += " AND d.date>=?"
            args.append(date_from)
        if date_to:
            sql += " AND d.date<=?"
            args.append(date_to)
        if store_code:
            sql += " AND d.store_code=?"
            args.append(store_code)
        sql += " ORDER BY d.date DESC, d.store_code LIMIT ?"
        args.append(int(limit or 400))
        rs = rows(conn, sql, args)
        stores = rows(conn, "SELECT code, name FROM ext_qsfin_stores ORDER BY sort")
        return _ok(f"{len(rs)} 条门店日报", {"rows": rs, "stores": stores})


def upsert_store_daily(store_code: str = "", date: str = "", revenue: Any = None, guests: Any = None, note: str = "") -> dict:
    """门店日录入：按 (日期, 门店) 写入或覆盖 营业额 / 客流。"""
    if not store_code or not date:
        return _err("请提供 store_code 与 date（YYYY-MM-DD）")
    if revenue is None or revenue == "":
        return _err("请提供 revenue")
    try:
        rev = float(revenue)
        gs = int(float(guests)) if guests not in (None, "") else 0
    except Exception:
        return _err("revenue / guests 必须是数字")
    with write_connection() as conn:
        _ensure_seed(conn)
        if not conn.execute("SELECT 1 FROM ext_qsfin_stores WHERE code=?", (store_code,)).fetchone():
            return _err(f"未找到门店：{store_code}", "not_found")
        if not gs and rev > 0:
            gs = int(round(rev / 105))
        conn.execute(
            "INSERT INTO ext_qsfin_store_daily(date,store_code,revenue,guests,note) VALUES(?,?,?,?,?) "
            "ON CONFLICT(date,store_code) DO UPDATE SET revenue=excluded.revenue, guests=excluded.guests, note=excluded.note",
            (date, store_code, round(rev, 2), gs, note or "手动录入"),
        )
    return _ok(f"已保存 {date} {store_code} 门店日报：营业额 ¥{rev:,.0f} / 客流 {gs} 人次")


def upsert_purchase(batch_no: str = "", date: str = "", supplier: str = "", carcass_kg: Any = None,
                    unit_price: Any = None, outputs: Any = None, note: str = "", supplier_code: str = "",
                    processing_rate: Any = None) -> dict:
    """采购日录入：整牛采购批次 + 分割出成（outputs 为 [{cut, kg}] 或 {'吊龙': 5.5, ...}）。
    processing_rate = 屠宰分割加工费（元/kg 胴体），留空取集团参数 sc_processing_rate；加工费另计为批次附加成本（total_cost 仍为胴体采购价）。"""
    date = (date or "").strip()
    if not date:
        return _err("请提供 date（YYYY-MM-DD）")
    try:
        ck = float(carcass_kg or 0)
        up = float(unit_price or 0)
    except Exception:
        return _err("carcass_kg / unit_price 必须是数字")
    if not batch_no:
        batch_no = f"TZ-{date.replace('-', '')[2:]}-{datetime.now().strftime('%H%M%S')}"
    try:
        if isinstance(outputs, str):
            outputs = json.loads(outputs) if outputs.strip() else {}
        out_map: dict[str, float] = {}
        if isinstance(outputs, dict):
            out_map = {str(k): float(v) for k, v in outputs.items() if str(k).strip()}
        elif isinstance(outputs, list):
            out_map = {str(x.get("cut")): float(x.get("kg") or 0) for x in outputs if x.get("cut")}
    except Exception as exc:
        return _err(f"outputs 解析失败：{exc}")

    offcut = out_map.pop("碎肉/边角料", None)
    if offcut is None:
        offcut = out_map.pop("碎肉", None)
    with write_connection() as conn:
        _ensure_seed(conn)
        # 供应商主数据联动：优先 supplier_code，其次按名称匹配；整牛采购只允许「屠宰分割」类供应商（口径统一）
        scode = (supplier_code or "").strip()
        if scode:
            sr = conn.execute("SELECT code, name, supplier_type FROM ext_qsfin_suppliers WHERE code=?", (scode,)).fetchone()
            if sr:
                if sr["supplier_type"] != "屠宰分割":
                    return _err(f"整牛采购仅限「屠宰分割」类供应商：{sr['name']} 属于「{sr['supplier_type']}」，不能用于整牛采购批次")
                supplier = sr["name"]
        elif supplier:
            sr = conn.execute("SELECT code, name, supplier_type FROM ext_qsfin_suppliers WHERE name=?", (supplier,)).fetchone()
            if sr:
                if sr["supplier_type"] != "屠宰分割":
                    return _err(f"整牛采购仅限「屠宰分割」类供应商：{sr['name']} 属于「{sr['supplier_type']}」，不能用于整牛采购批次")
                scode = sr["code"]
        conn.execute("DELETE FROM ext_qsfin_sc_cut_output WHERE batch_no=?", (batch_no,))
        total = round(ck * up, 2)
        # 加工费（元/kg 胴体）：未传则取集团参数「屠宰分割加工费」；单独计为附加成本，不改 total_cost（采购价）
        if processing_rate is None or str(processing_rate).strip() == "":
            pr_row = conn.execute("SELECT value FROM ext_qsfin_params WHERE key='sc_processing_rate'").fetchone()
            prate = float(pr_row[0]) if pr_row else 0.0
        else:
            try:
                prate = float(processing_rate)
            except Exception:
                return _err(f"加工费必须是数字：{processing_rate}")
            if prate < 0:
                return _err("加工费不能为负数")
        pfee = round(ck * prate, 2)
        conn.execute(
            "INSERT INTO ext_qsfin_sc_purchases(batch_no,date,supplier,supplier_code,carcass_kg,unit_price,total_cost,processing_rate,processing_fee,offcut_kg,meatball_kg,note) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(batch_no) DO UPDATE SET date=excluded.date, supplier=excluded.supplier, "
            "supplier_code=excluded.supplier_code, carcass_kg=excluded.carcass_kg, unit_price=excluded.unit_price, total_cost=excluded.total_cost, "
            "processing_rate=excluded.processing_rate, processing_fee=excluded.processing_fee, "
            "offcut_kg=excluded.offcut_kg, meatball_kg=excluded.meatball_kg, note=excluded.note",
            (batch_no, date, supplier or "临安屠宰场", scode, ck, up, total, prate, pfee, float(offcut or 0), float(offcut or 0), note or "手动录入"),
        )
        for cut_name, kg in out_map.items():
            if kg > 0:
                conn.execute("INSERT INTO ext_qsfin_sc_cut_output(batch_no,cut,kg) VALUES(?,?,?)", (batch_no, cut_name, round(kg, 2)))
        parts = sum(v for v in out_map.values() if v > 0)
    return _ok(
        f"已保存采购批次 {batch_no}：胴体 {ck:g}kg × ¥{up:g} = 采购价 {total:,.2f} 元，加工费 ¥{prate:g}/kg（{pfee:,.2f} 元），出肉 {parts:g}kg，边角料 {float(offcut or 0):g}kg",
        {"batch_no": batch_no, "total_cost": total, "processing_rate": prate, "processing_fee": pfee,
         "batch_total": round(total + pfee, 2)},
    )


# ================================================================== 梯队矩阵 / 双层 BOM 穿透 / 灯号看板
def tier_matrix() -> dict:
    """A-D 部位毛利贡献梯队：每头牛可出品份数 × 单份毛利 = 每头毛利贡献，累计占比分档。"""
    with write_connection() as conn:
        _ensure_seed(conn)
        _meta, pm, _ch, cuts = _load_core(conn)
        bom = rows(conn, "SELECT * FROM ext_qsfin_bom ORDER BY sort")
        offcuts = rows(conn, "SELECT * FROM ext_qsfin_offcuts ORDER BY sort")
        wc = compute.whole_cow(pm, cuts, offcuts)
    t = compute.tier_matrix(cuts, bom, wc)
    return _ok(
        f"{len(t['rows'])} 个部位已分档 · 每头贡献毛利 {t['total_gross_per_cow']:,.0f} 元",
        {**t, "basis": "部位单位成本取整牛相对售价法分摊；售价取 BOM 参考价（待 POS 校准）；份数 = 每头出成 × 净料率 ÷ 摆盘克重"},
    )


def bom_bridge(date_from: str = "", date_to: str = "", cut: str = "") -> dict:
    """双层 BOM 差异穿透：供应链层（采购价差 + 分割出成量差） × 门店层（切配出成量差 + 损耗量差 + 非销售耗用剥离）。
    正数 = 有利（多出成 / 采购低于预算），负数 = 不利（成本泄漏）。"""
    cond, args = "", []
    if date_from:
        cond += " AND {t}date>=?"
        args.append(date_from)
    if date_to:
        cond += " AND {t}date<=?"
        args.append(date_to)
    try:
        with write_connection() as conn:
            _ensure_seed(conn)
            _meta, pm, _ch, cuts = _load_core(conn)
            offcuts = rows(conn, "SELECT * FROM ext_qsfin_offcuts ORDER BY sort")
            wc = compute.whole_cow(pm, cuts, offcuts)
            pur = rows(conn, "SELECT * FROM ext_qsfin_sc_purchases WHERE 1=1" + cond.format(t=""), args)
            cut_out = rows(
                conn,
                "SELECT o.cut, o.kg FROM ext_qsfin_sc_cut_output o JOIN ext_qsfin_sc_purchases p ON p.batch_no=o.batch_no WHERE 1=1"
                + cond.format(t="p."),
                args,
            )
            beef_sql = "SELECT * FROM ext_qsfin_beef_daily WHERE 1=1" + cond.format(t="")
            bargs = list(args)
            if cut:
                beef_sql += " AND cut=?"
                bargs.append(cut)
            beef = rows(conn, beef_sql + " ORDER BY date", bargs)
            ns = rows(conn, "SELECT * FROM ext_qsfin_non_sales WHERE 1=1" + cond.format(t=""), args)
            if cut:
                ns = [r for r in ns if r["cut"] == cut]
            markup = pm.get("sc_markup", 0.10)
            unit_cost = {r["name"]: float(r["unit_cost_rel"]) for r in wc["rows"]}
            price_by_cut = {k: round(v * (1 + markup), 2) for k, v in unit_cost.items()}
            std_price = pm.get("cow_std_unit_price") or (pm.get("cow_total_cost", 0) / (pm.get("cow_weight_kg") or 1))
            sup = compute.supply_bridge(pur, cut_out, cuts, offcuts, wc, std_price)
            sto = compute.store_bridge(beef, price_by_cut, pm.get("beef_loss_green", 0.015), ns)
        return _ok(
            f"双层差异穿透：供应链 {sup['total_impact']:,.0f} 元 · 门店 {sto['total_impact']:,.0f} 元",
            {
                "supply": sup,
                "store": sto,
                "non_sales": ns,
                "params": {"sc_markup": markup, "beef_loss_green": pm.get("beef_loss_green", 0.015), "cow_std_unit_price": std_price},
                "notes": [
                    "供应链价差 =（实际胴体均价 − 标准胴体价）× 胴体 kg，负数为超预算采购",
                    "供应链量差 =（实际分割出成 − 标准出成）× 该部位单位成本，正数为多出成",
                    "门店出成量差 =（实际出成 − 标准净料）× 内部结算价；损耗量差只把超出绿灯阈值的部分计入异常",
                    "两项门店量差分别衡量「切配出成」与「盘点损耗」；若门店盘点以实际出成为基础，两者存在交叉，需按实际口径取其一",
                ],
            },
        )
    except Exception as exc:  # noqa: BLE001
        return _err(f"差异穿透计算失败：{exc}", "bridge_failed")


def add_non_sales(date: str = "", cut: str = "", kind: str = "报损", kg: Any = None, note: str = "") -> dict:
    """登记非销售耗用（福利 / 招待 / 报损），从异常损耗中剥离。"""
    if not date or not cut or kg is None or kg == "":
        return _err("请提供 date / cut / kind / kg")
    try:
        kgv = float(kg)
    except Exception:
        return _err("kg 必须是数字")
    if kgv <= 0:
        return _err("kg 必须大于 0")
    with write_connection() as conn:
        _ensure_seed(conn)
        conn.execute(
            "INSERT INTO ext_qsfin_non_sales(date,cut,kind,kg,note) VALUES(?,?,?,?,?)",
            (date, cut, kind or "报损", round(kgv, 2), note or ""),
        )
    return _ok(f"已登记非销售耗用：{cut} {kgv} kg（{kind}）")


def delete_non_sales(id: int = 0) -> dict:
    try:
        iid = int(id or 0)
    except Exception:
        return _err("id 必须是整数")
    with write_connection() as conn:
        _ensure_seed(conn)
        cur = conn.execute("DELETE FROM ext_qsfin_non_sales WHERE id=?", (iid,))
        if cur.rowcount == 0:
            return _err("未找到该条非销售耗用记录", "not_found")
    return _ok("已删除非销售耗用记录")


def light_board(date_from: str = "", date_to: str = "") -> dict:
    """日清红黄绿灯看板：按日 × 三维度（资金 / 食材 / 券核销）灯号矩阵 + 红灯明细。"""
    cond, args = "", []
    if date_from:
        cond += " AND date>=?"
        args.append(date_from)
    if date_to:
        cond += " AND date<=?"
        args.append(date_to)
    with write_connection() as conn:
        _ensure_seed(conn)
        def counts(table: str) -> dict[str, dict]:
            out: dict[str, dict] = {}
            for r in rows(
                conn,
                f"SELECT date, SUM(CASE WHEN light='绿' THEN 1 ELSE 0 END) g, SUM(CASE WHEN light='黄' THEN 1 ELSE 0 END) y, "
                f"SUM(CASE WHEN light='红' THEN 1 ELSE 0 END) r FROM {table} WHERE 1=1{cond} GROUP BY date",
                args,
            ):
                out[r["date"]] = {"g": int(r["g"] or 0), "y": int(r["y"] or 0), "r": int(r["r"] or 0)}
            return out

        cash, beef, vou = counts("ext_qsfin_cash_daily"), counts("ext_qsfin_beef_daily"), counts("ext_qsfin_vouchers")
        # 券核销按「平台×券种×日期」一行，不是按张；灯号统计仍按行计
        days = sorted(set(cash) | set(beef) | set(vou))

        def worst(c: dict) -> str:
            if c.get("r"):
                return "红"
            if c.get("y"):
                return "黄"
            return "绿"

        rows_out = []
        for d in days:
            c, b, v = cash.get(d, {"g": 0, "y": 0, "r": 0}), beef.get(d, {"g": 0, "y": 0, "r": 0}), vou.get(d, {"g": 0, "y": 0, "r": 0})
            rows_out.append({"date": d, "cash": c, "beef": b, "voucher": v, "worst": worst({"r": c["r"] + b["r"] + v["r"], "y": c["y"] + b["y"] + v["y"]})})

        reds = []
        for r in rows(conn, f"SELECT date, '资金' kind, channel dim, COALESCE(diff,0) amt, light, reason, status FROM ext_qsfin_cash_daily WHERE light='红'{cond} ORDER BY date DESC LIMIT 30", args):
            reds.append(r)
        for r in rows(conn, f"SELECT date, '食材' kind, cut dim, loss_kg amt, light, note reason, '待处置' status FROM ext_qsfin_beef_daily WHERE light='红'{cond} ORDER BY date DESC LIMIT 30", args):
            reds.append(r)
        for r in rows(conn, f"SELECT date, '券核销' kind, platform || '·' || coupon dim, bank_diff amt, light, '' reason, '待核对' status FROM ext_qsfin_vouchers WHERE light='红'{cond} ORDER BY date DESC LIMIT 30", args):
            reds.append(r)
        reds.sort(key=lambda r: r["date"], reverse=True)
        allc = {"g": sum(x["cash"]["g"] for x in rows_out) + sum(x["beef"]["g"] for x in rows_out) + sum(x["voucher"]["g"] for x in rows_out),
                "y": sum(x["cash"]["y"] for x in rows_out) + sum(x["beef"]["y"] for x in rows_out) + sum(x["voucher"]["y"] for x in rows_out),
                "r": sum(x["cash"]["r"] for x in rows_out) + sum(x["beef"]["r"] for x in rows_out) + sum(x["voucher"]["r"] for x in rows_out)}
        return _ok(f"{len(rows_out)} 天灯号矩阵 · 红灯 {allc['r']} 条", {"days": rows_out, "totals": allc, "reds": reds[:60]})


# ================================================================== 供应商主数据
SUPPLIER_FIELDS = (
    "name", "supplier_type", "main_items", "contact", "phone", "address", "settlement", "credit_days",
    "invoice_type", "tax_rate", "tax_no", "bank_account", "contract_no", "contract_start", "contract_end",
    "status", "rating", "owner", "first_deal_date", "note",
)


def _supplier_spend(conn: sqlite3.Connection) -> dict[str, dict]:
    """按供应商汇总采购台账（当前只有整牛采购批次：sc_purchases）。"""
    out: dict[str, dict] = {}
    for r in rows(
        conn,
        "SELECT COALESCE(NULLIF(supplier_code,''), '') code, supplier name, COUNT(*) batches, "
        "ROUND(COALESCE(SUM(carcass_kg),0),1) carcass_kg, ROUND(COALESCE(SUM(total_cost),0),2) amount, MAX(date) last_date "
        "FROM ext_qsfin_sc_purchases GROUP BY COALESCE(NULLIF(supplier_code,''), supplier)",
    ):
        out[r["code"] or f"name:{r['name']}"] = r
    return out


def list_suppliers(supplier_type: str = "", status: str = "", q: str = "") -> dict:
    """供应商主数据清单：全部类型（屠宰分割 / 牛肉批发 / 蔬菜 / 酒水 / 包材 / 设备 / 物业 …），
    附采购台账统计（批次 / 胴体 / 金额）与类型、状态分布。"""
    with write_connection() as conn:
        _ensure_seed(conn)
        sql = "SELECT * FROM ext_qsfin_suppliers WHERE 1=1"
        args: list = []
        if supplier_type:
            sql += " AND supplier_type=?"
            args.append(supplier_type)
        if status:
            sql += " AND status=?"
            args.append(status)
        if q:
            sql += " AND (name LIKE ? OR code LIKE ? OR main_items LIKE ? OR contact LIKE ? OR phone LIKE ?)"
            like = f"%{q}%"
            args += [like, like, like, like, like]
        sql += " ORDER BY sort, code"
        rs = rows(conn, sql, args)
        spend = _supplier_spend(conn)
        for r in rs:
            sp = spend.get(r["code"]) or spend.get(f"name:{r['name']}") or {}
            r["batches"] = int(sp.get("batches") or 0)
            r["carcass_kg"] = float(sp.get("carcass_kg") or 0)
            r["amount"] = float(sp.get("amount") or 0)
            r["last_date"] = sp.get("last_date") or ""
        types = rows(conn, "SELECT supplier_type name, COUNT(*) n FROM ext_qsfin_suppliers GROUP BY supplier_type ORDER BY n DESC")
        sts = rows(conn, "SELECT status name, COUNT(*) n FROM ext_qsfin_suppliers GROUP BY status ORDER BY n DESC")
        tot = conn.execute("SELECT COUNT(*) n, COALESCE(SUM(CASE WHEN status='合作中' THEN 1 ELSE 0 END),0) active FROM ext_qsfin_suppliers").fetchone()
        return _ok(
            f"{len(rs)} 家供应商",
            {
                "suppliers": rs,
                "by_type": types,
                "by_status": sts,
                "totals": {"n": int(tot["n"]), "active": int(tot["active"]), "spend": round(sum(x["amount"] for x in rs), 2)},
                "types": list(SUPPLIER_FIELDS),
                "type_options": ["屠宰分割", "牛肉批发", "蔬菜配送", "冻品丸滑", "丸滑豆制品", "调味干货", "酒水饮料", "包材耗材", "冷链物流", "设备维修", "布草洗涤", "物业服务", "系统服务", "服务耗材", "其他"],
                "status_options": ["合作中", "备选", "首次合作", "暂停", "淘汰"],
                "settlement_options": ["现结", "周结", "半月结", "月结", "季付", "年付"],
            },
        )


def upsert_supplier(code: str = "", **fields: Any) -> dict:
    """新增或修改供应商（code 留空则自动生成 S0xx）。可传字段：
    name, supplier_type, main_items, contact, phone, address, settlement, credit_days, invoice_type, tax_rate,
    tax_no, bank_account, contract_no, contract_start, contract_end, status, rating, owner, first_deal_date, note"""
    name = str(fields.get("name") or "").strip()
    with write_connection() as conn:
        _ensure_seed(conn)
        code = (code or "").strip()
        if code:
            cur = conn.execute("SELECT * FROM ext_qsfin_suppliers WHERE code=?", (code,)).fetchone()
            if not cur:
                code = ""
            elif not name:
                name = cur["name"]
        if not code:
            # 新建：必须有名称
            if not name:
                return _err("请提供 name（供应商名称），或传入已存在的 code")
            mx = conn.execute("SELECT COALESCE(MAX(CAST(SUBSTR(code, 2) AS INTEGER)), 0) m FROM ext_qsfin_suppliers WHERE code LIKE 'S%'").fetchone()["m"]
            code = f"S{int(mx) + 1:03d}"
            conn.execute(
                "INSERT INTO ext_qsfin_suppliers(code, name, supplier_type, status, sort) VALUES(?,?,?,?,?)",
                (code, name, str(fields.get("supplier_type") or "其他"), str(fields.get("status") or "合作中"), int(mx) + 1),
            )
        sets, args = [], []
        for k in SUPPLIER_FIELDS:
            if k in fields and fields[k] is not None and str(fields[k]) != "":
                sets.append(f"{k}=?")
                args.append(fields[k])
        if sets:
            args.append(code)
            conn.execute(f"UPDATE ext_qsfin_suppliers SET {', '.join(sets)} WHERE code=?", args)
        row = conn.execute("SELECT * FROM ext_qsfin_suppliers WHERE code=?", (code,)).fetchone()
        return _ok(f"已保存供应商 {code} · {row['name']}", {"supplier": dict(row)})


def delete_supplier(code: str = "") -> dict:
    code = (code or "").strip()
    if not code:
        return _err("请提供 code")
    with write_connection() as conn:
        _ensure_seed(conn)
        used = conn.execute("SELECT COUNT(*) FROM ext_qsfin_sc_purchases WHERE supplier_code=?", (code,)).fetchone()[0]
        if used:
            return _err(f"该供应商已被 {used} 个采购批次引用，不能删除；请把 status 改为「淘汰」或「暂停」")
        cur = conn.execute("DELETE FROM ext_qsfin_suppliers WHERE code=?", (code,))
        if cur.rowcount == 0:
            return _err(f"未找到供应商：{code}", "not_found")
    return _ok(f"已删除供应商 {code}")
