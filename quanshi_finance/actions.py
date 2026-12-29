"""泉市财务管理插件 — action 工具（管理页与 Agent 共用同一执行器）。

统一返回 {ok, status, summary, data}。
"""
from __future__ import annotations

import csv
import io
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta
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
    try:
        _animals_backfill(conn)   # 牛只台账：首次为空时按 PO/验收/送宰/批次补齐（幂等）
    except sqlite3.OperationalError:
        pass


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


def _link_purchase_docs(conn: sqlite3.Connection, batch_no: str, date: str, scode: str,
                       po_no: str = "", slaughter_no: str = "") -> dict | None:
    """把屠宰批次挂到 PO / 送宰单。未传时自动匹配尚未分割完的送宰单。"""
    po_no = (po_no or "").strip()
    slaughter_no = (slaughter_no or "").strip()
    auto = False
    if slaughter_no and not po_no:
        sl = conn.execute(
            "SELECT po_no FROM ext_qsfin_slaughter_order WHERE slaughter_no=?", (slaughter_no,)
        ).fetchone()
        if sl:
            po_no = sl["po_no"] or ""
    elif po_no and not slaughter_no:
        sl = conn.execute(
            "SELECT slaughter_no FROM ext_qsfin_slaughter_order WHERE po_no=? ORDER BY date, slaughter_no LIMIT 1",
            (po_no,),
        ).fetchone()
        if sl:
            slaughter_no = sl["slaughter_no"] or ""
    elif not po_no and not slaughter_no:
        existing = conn.execute(
            "SELECT po_no, slaughter_no FROM ext_qsfin_sc_purchases WHERE batch_no=?", (batch_no,)
        ).fetchone()
        if existing and ((existing["po_no"] or "") or (existing["slaughter_no"] or "")):
            po_no = existing["po_no"] or ""
            slaughter_no = existing["slaughter_no"] or ""
        else:
            match_sql = (
                "SELECT o.slaughter_no, o.po_no, o.slaughter_house_code, o.date, o.head_count "
                "FROM ext_qsfin_slaughter_order o "
                "WHERE o.date <= ? "
                "AND (o.slaughter_house_code = ? OR ? = '') "
                "AND (o.head_count > (SELECT COUNT(*) FROM ext_qsfin_sc_purchases p WHERE p.slaughter_no = o.slaughter_no)) "
            )
            row = conn.execute(
                match_sql
                + "AND NOT EXISTS (SELECT 1 FROM ext_qsfin_sc_purchases p2 WHERE p2.po_no = o.po_no) "
                "ORDER BY o.date ASC, o.slaughter_no ASC LIMIT 1",
                (date, scode, scode),
            ).fetchone()
            if not row:
                row = conn.execute(
                    match_sql + "ORDER BY o.date ASC, o.slaughter_no ASC LIMIT 1",
                    (date, scode, scode),
                ).fetchone()
            if row:
                po_no = row["po_no"] or ""
                slaughter_no = row["slaughter_no"] or ""
                auto = True
    if po_no or slaughter_no:
        conn.execute(
            "UPDATE ext_qsfin_sc_purchases SET po_no=?, slaughter_no=? WHERE batch_no=?",
            (po_no, slaughter_no, batch_no),
        )
        return {"po_no": po_no, "slaughter_no": slaughter_no, "auto": auto}
    return None


def upsert_purchase(batch_no: str = "", date: str = "", supplier: str = "", carcass_kg: Any = None,
                    unit_price: Any = None, outputs: Any = None, note: str = "", supplier_code: str = "",
                    processing_rate: Any = None, po_no: str = "", slaughter_no: str = "",
                    source_code: str = "", slaughter_house_code: str = "",
                    animal_weights: Any = "") -> dict:
    """采购日录入：整牛采购批次 + 分割出成（outputs 为 [{cut, kg}] 或 {'吊龙': 5.5, ...}）。
    processing_rate = 屠宰分割加工费（元/kg 胴体），留空取集团参数 sc_processing_rate；加工费另计为批次附加成本（total_cost 仍为胴体采购价）。
    animal_weights（可选）= 逐头胴体重：[{"carcass_kg":33},…] 或 "33,34"；不传则批次胴体重在该批牛只间平均分配。"""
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
        linked = _link_purchase_docs(conn, batch_no, date, scode, po_no, slaughter_no)
        if linked and linked.get("po_no"):
            po_row = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (linked["po_no"],)).fetchone()
            if po_row:
                _po_status(conn, po_row)
        src = (source_code or "").strip()
        shc = (slaughter_house_code or "").strip()
        link_po = (linked or {}).get("po_no") or (po_no or "").strip()
        # 牛只台账：把该送宰单的几头挂到本批次（逐头胴体重给了就按给的，否则平均分）
        an_linked = 0
        an_err = ""
        if link_po:
            _animals_sync(conn, link_po)
            an_linked, an_err = _animals_assign_batch(
                conn, link_po, (linked or {}).get("slaughter_no") or (slaughter_no or "").strip(),
                batch_no, ck, animal_weights)
        if not src and link_po:
            po_src = conn.execute("SELECT supplier_code, supplier FROM ext_qsfin_po WHERE po_no=?", (link_po,)).fetchone()
            if po_src:
                src = po_src["supplier_code"] or ""
        if not shc and scode:
            hs = conn.execute("SELECT supplier_type FROM ext_qsfin_suppliers WHERE code=?", (scode,)).fetchone()
            if hs and hs["supplier_type"] == "屠宰分割":
                shc = scode
        src_name = ""
        if src:
            sn = conn.execute("SELECT name FROM ext_qsfin_suppliers WHERE code=?", (src,)).fetchone()
            src_name = (sn["name"] if sn else "") or ""
        try:
            conn.execute(
                "UPDATE ext_qsfin_sc_purchases SET source_code=?, source_name=?, slaughter_house_code=? WHERE batch_no=?",
                (src, src_name, shc, batch_no),
            )
        except sqlite3.OperationalError:
            pass
    link_txt = ""
    if linked and linked.get("po_no"):
        link_txt = f"，关联 {linked['po_no']}" + ("（自动）" if linked.get("auto") else "")
    return _ok(
        f"已保存采购批次 {batch_no}：胴体 {ck:g}kg × ¥{up:g} = 采购价 {total:,.2f} 元，加工费 ¥{prate:g}/kg（{pfee:,.2f} 元），出肉 {parts:g}kg，边角料 {float(offcut or 0):g}kg{link_txt}"
        + (f" · 挂牛只 {an_linked} 头" if an_linked else "")
        + (f" ⚠ {an_err}" if an_err else ""),
        {"batch_no": batch_no, "total_cost": total, "processing_rate": prate, "processing_fee": pfee,
         "batch_total": round(total + pfee, 2), "linked": linked,
         "source_code": src, "slaughter_house_code": shc, "animals": an_linked, "animal_error": an_err},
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
                "type_options": ["活牛养殖", "活牛批发", "屠宰分割", "牛肉批发", "蔬菜配送", "冻品丸滑", "丸滑豆制品", "调味干货", "酒水饮料", "包材耗材", "冷链物流", "设备维修", "布草洗涤", "物业服务", "系统服务", "服务耗材", "其他"],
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


# ------------------------------------------------------------------ 采购闭环 P1
PO_STATUS = ["ORDERED", "RECEIVED", "AT_SLAUGHTER", "CUT_DONE", "FEE_CONFIRMED", "IN_STOCK", "SETTLED", "CLOSED"]
PO_STATUS_LABEL = {
    "ORDERED": "已下单", "RECEIVED": "已验收", "AT_SLAUGHTER": "在屠",
    "CUT_DONE": "已分割", "FEE_CONFIRMED": "费用已确认",
    "IN_STOCK": "已入库", "SETTLED": "已结算", "CLOSED": "已关闭",
}
LIVE_SUPPLIER_TYPES = {"活牛养殖", "活牛批发", "牛肉批发"}
# 采购订单类型：LIVE=活牛采购订单（验收→送宰→分割→加工费→入库→结算 全链路）
#              MATERIAL=物料采购订单（配菜/酱料/包材/酒水等，只有 已下单 → 已结算，靠明细行金额）
PO_TYPE_LIVE = "LIVE"
PO_TYPE_MATERIAL = "MATERIAL"
PO_TYPE_LABEL = {"LIVE": "活牛", "MATERIAL": "物料"}


def _po_is_material(po: Any) -> bool:
    return (_asdict(po).get("po_type") or PO_TYPE_LIVE) == PO_TYPE_MATERIAL


def _po_items_parse(items: Any) -> tuple[list[dict] | None, str]:
    """解析物料明细 JSON 数组 → [{item,spec,unit,qty,unit_price,amount,note}]。"""
    if items in (None, ""):
        return [], ""
    data = items
    if isinstance(items, str):
        try:
            data = json.loads(items)
        except Exception:
            return None, "items 须为 JSON 数组"
    if not isinstance(data, list):
        return None, "items 须为 JSON 数组"
    out = []
    for i, it in enumerate(data):
        if not isinstance(it, dict):
            return None, f"第 {i + 1} 行明细格式不对"
        name = str(it.get("item") or "").strip()
        qty = _f(it.get("qty"), 0)
        up = _f(it.get("unit_price"), 0)
        if not name:
            return None, f"第 {i + 1} 行缺物料名称"
        if qty <= 0:
            return None, f"第 {i + 1} 行数量必须大于 0"
        if up < 0:
            return None, f"第 {i + 1} 行单价不能为负"
        out.append({
            "item": name, "spec": str(it.get("spec") or "").strip(),
            "unit": str(it.get("unit") or "kg").strip() or "kg",
            "qty": round(qty, 3), "unit_price": round(up, 2),
            "amount": round(qty * up, 2), "note": str(it.get("note") or "").strip(),
        })
    return out, ""


def _po_items_get(conn: sqlite3.Connection, po_no: str) -> list[dict]:
    try:
        return rows(conn, "SELECT * FROM ext_qsfin_po_item WHERE po_no=? ORDER BY line_no", (po_no,))
    except sqlite3.OperationalError:
        return []


def _po_items_save(conn: sqlite3.Connection, po_no: str, items: list[dict]) -> None:
    conn.execute("DELETE FROM ext_qsfin_po_item WHERE po_no=?", (po_no,))
    for i, it in enumerate(items, start=1):
        conn.execute(
            "INSERT INTO ext_qsfin_po_item(po_no,line_no,item,spec,unit,qty,unit_price,amount,note) VALUES(?,?,?,?,?,?,?,?,?)",
            (po_no, i, it["item"], it["spec"], it["unit"], it["qty"], it["unit_price"], it["amount"], it["note"]),
        )
PAY_KINDS = {"DEPOSIT", "BALANCE", "PROC", "FREIGHT", "OTHER"}
PAY_KIND_LABEL = {"DEPOSIT": "定金", "BALANCE": "尾款", "PROC": "加工费", "FREIGHT": "运费", "OTHER": "其他"}
_NO_TABLES = {
    ("PO", "ext_qsfin_po", "po_no"),
    ("YS", "ext_qsfin_po_receive", "recv_no"),
    ("SZ", "ext_qsfin_slaughter_order", "slaughter_no"),
    ("FK", "ext_qsfin_payment", "pay_no"),
}


def _asdict(row: Any) -> dict:
    return dict(row) if row is not None else {}


def _is_ymd(s: str) -> bool:
    try:
        datetime.strptime(str(s or "").strip(), "%Y-%m-%d")
        return True
    except Exception:
        return False


def _i(x: Any, default: int = 0) -> int:
    try:
        return int(float(str(x).strip().replace(",", "")))
    except Exception:
        return default


def _today() -> str:
    return date.today().isoformat()


def _next_no(conn: sqlite3.Connection, prefix: str, table: str, col: str) -> str:
    """PO-261229-01 形式；当日已有编号 +1。"""
    if (prefix, table, col) not in _NO_TABLES:
        raise ValueError("非法单号参数")
    day = datetime.now().strftime("%y%m%d")
    like = f"{prefix}-{day}-%"
    mx = 0
    for r in conn.execute(f"SELECT {col} FROM {table} WHERE {col} LIKE ?", (like,)).fetchall():
        try:
            mx = max(mx, int(str(r[0]).rsplit("-", 1)[-1]))
        except Exception:
            pass
    return f"{prefix}-{day}-{mx + 1:02d}"


def _paid_sum(conn: sqlite3.Connection, doc_no: str, kinds: tuple[str, ...] | None = None) -> float:
    sql = "SELECT COALESCE(SUM(amount),0) FROM ext_qsfin_payment WHERE doc_no=? AND status='已付'"
    args: list[Any] = [doc_no]
    if kinds:
        sql += f" AND kind IN ({','.join('?' * len(kinds))})"
        args.extend(kinds)
    return float(conn.execute(sql, args).fetchone()[0] or 0)


def _payable_of(conn: sqlite3.Connection, doc_no: str) -> dict:
    po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (doc_no,)).fetchone()
    if not po:
        return {
            "live": 0, "freight": 0, "proc": 0, "total_due": 0, "paid": 0, "total_balance": 0,
            "live_paid": 0, "freight_paid": 0, "proc_paid": 0,
            "live_balance": 0, "freight_balance": 0, "proc_balance": 0,
            "due": 0, "balance": 0,
        }
    live = float(po["amount"] or 0)
    freight = float(conn.execute(
        "SELECT COALESCE(SUM(freight),0) FROM ext_qsfin_slaughter_order WHERE po_no=?", (doc_no,)
    ).fetchone()[0] or 0)
    proc = float(conn.execute(
        "SELECT COALESCE(SUM(processing_fee),0) FROM ext_qsfin_sc_purchases WHERE po_no=?", (doc_no,)
    ).fetchone()[0] or 0)
    live_paid = _paid_sum(conn, doc_no, ("DEPOSIT", "BALANCE", "OTHER"))
    freight_paid = _paid_sum(conn, doc_no, ("FREIGHT",))
    proc_paid = _paid_sum(conn, doc_no, ("PROC",))
    paid = _paid_sum(conn, doc_no)
    due = live + freight + proc
    live_bal = live - live_paid
    freight_bal = freight - freight_paid
    proc_bal = proc - proc_paid
    total_balance = due - paid
    return {
        "live": round(live, 2), "freight": round(freight, 2), "proc": round(proc, 2),
        "total_due": round(due, 2), "paid": round(paid, 2), "total_balance": round(total_balance, 2),
        "live_paid": round(live_paid, 2), "freight_paid": round(freight_paid, 2), "proc_paid": round(proc_paid, 2),
        "live_balance": round(live_bal, 2), "freight_balance": round(freight_bal, 2), "proc_balance": round(proc_bal, 2),
        "due": round(due, 2), "balance": round(total_balance, 2),
    }


def _has_row(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> bool:
    try:
        return conn.execute(sql, args).fetchone() is not None
    except sqlite3.OperationalError:
        return False


def _batch_heads_map(conn: sqlite3.Connection, po_no: str) -> dict[str, int]:
    """某张 PO 下「批次 → 头数」。
    优先用牛只台账逐头数（P18：每头牛挂到批次上，有几头就是几头）；
    没有台账的批次退回按送宰单头数在批次间分摊；再没有就 1 头/批兜底。"""
    out: dict[str, int] = {}
    batches = rows(conn, "SELECT batch_no, slaughter_no FROM ext_qsfin_sc_purchases WHERE po_no=? ORDER BY batch_no", (po_no,))
    try:
        booked = {r["batch_no"]: int(r["n"] or 0) for r in rows(
            conn, "SELECT batch_no, COUNT(*) n FROM ext_qsfin_animal WHERE batch_no<>'' AND batch_no IN "
                  "(SELECT batch_no FROM ext_qsfin_sc_purchases WHERE po_no=?) GROUP BY batch_no", (po_no,))}
    except sqlite3.OperationalError:
        booked = {}
    if booked:
        # 有逐头台账就以台账为准：挂了几头就是几头，未挂的批次按 1 头兜底（不重复摊整单头数）
        return {b["batch_no"]: (booked.get(b["batch_no"]) or 1) for b in batches}
    orders = {r["slaughter_no"]: int(r["head_count"] or 0)
              for r in rows(conn, "SELECT slaughter_no, head_count FROM ext_qsfin_slaughter_order WHERE po_no=?", (po_no,))}
    rest = [b for b in batches if not booked.get(b["batch_no"])]
    by_sl: dict[str, list[str]] = {}
    for b in rest:
        by_sl.setdefault(b["slaughter_no"] or "", []).append(b["batch_no"])
    for sl, blist in by_sl.items():
        hc = orders.get(sl, 0) if sl else 0
        if hc <= 0:
            for bn in blist:
                out[bn] = 1
            continue
        base, rem = divmod(hc, len(blist))
        for i, bn in enumerate(blist):
            out[bn] = base + (1 if i < rem else 0)
    for bn, n in booked.items():
        if n > 0:
            out[bn] = n
    return out


def _po_houses(conn: sqlite3.Connection, po_no: str) -> list[dict]:
    """该 PO 实际送宰过的屠宰场（多头分送多家时为多行）。"""
    return rows(
        conn,
        "SELECT s.slaughter_house_code AS code, COALESCE(NULLIF(sup.name,''), s.slaughter_house_code) AS name,"
        "       COALESCE(SUM(s.head_count),0) AS heads, COUNT(DISTINCT s.slaughter_no) AS orders,"
        "       MIN(s.date) AS first_date, MAX(s.date) AS last_date"
        "  FROM ext_qsfin_slaughter_order s LEFT JOIN ext_qsfin_suppliers sup ON sup.code = s.slaughter_house_code"
        " WHERE s.po_no=? GROUP BY s.slaughter_house_code ORDER BY heads DESC, code",
        (po_no,),
    )


def _po_progress(conn: sqlite3.Connection, po: Any) -> dict:
    """按「头数」推导订单进度：部分验收 / 分批送宰 / 部分分割入库。
    status 取最远一个已有进展的阶段；is_partial=该阶段头数 < 订单头数。
    物料单（po_type=MATERIAL）只有 已下单 → 已结算（付清）。"""
    po = _asdict(po)
    no = po["po_no"]
    ordered = int(po.get("head_count") or 0)
    if _po_is_material(po):
        pay = _payable_of(conn, no)
        due = float(pay["total_due"] or 0)
        done = due > 0.004 and float(pay["total_balance"] or 0) <= 0.004
        base = "SETTLED" if done else "ORDERED"
        stages = [
            {"key": "ordered", "label": "已下单", "heads": 1, "ordered": 1, "started": True, "done": True, "partial": False},
            {"key": "settled", "label": "已结算", "heads": 1 if done else 0, "ordered": 1,
             "started": done, "done": done, "partial": False},
        ]
        return {
            "po_type": "MATERIAL", "ordered_heads": 0, "received_heads": 0, "slaughtered_heads": 0,
            "cut_heads": 0, "fee_heads": 0, "stock_heads": 0, "stages": stages,
            "is_partial": False, "status": base, "status_label": PO_STATUS_LABEL.get(base, base),
            "text": PO_STATUS_LABEL.get(base, base),
        }

    rec_h, _rec_kg, _rec_amt = _recv_totals(conn, no)
    sl_h = _sl_heads(conn, no)
    bmap = _batch_heads_map(conn, no)
    cut_h = sum(bmap.values()) if bmap else 0
    fee_h = stock_h = 0
    if bmap:
        fee_b = {r["batch_no"] for r in rows(conn,
                 "SELECT batch_no FROM ext_qsfin_sc_purchases WHERE po_no=? AND processing_fee>0", (no,))}
        stk_b = {r["batch_no"] for r in rows(conn,
                 "SELECT DISTINCT batch_no FROM ext_qsfin_sc_cut_output WHERE batch_no IN "
                 "(SELECT batch_no FROM ext_qsfin_sc_purchases WHERE po_no=?)", (no,))}
        fee_h = sum(h for bn, h in bmap.items() if bn in fee_b)
        stock_h = sum(h for bn, h in bmap.items() if bn in stk_b)

    pay = _payable_of(conn, no)
    if ordered > 0 and stock_h >= ordered and float(pay["total_balance"] or 0) <= 0.004:
        base = "SETTLED"
    elif stock_h > 0:
        base = "IN_STOCK"
    elif fee_h > 0:
        base = "FEE_CONFIRMED"
    elif cut_h > 0:
        base = "CUT_DONE"
    elif sl_h > 0:
        base = "AT_SLAUGHTER"
    elif rec_h > 0:
        base = "RECEIVED"
    else:
        base = "ORDERED"

    cur_qty = {"ORDERED": ordered, "RECEIVED": rec_h, "AT_SLAUGHTER": sl_h, "CUT_DONE": cut_h,
               "FEE_CONFIRMED": fee_h, "IN_STOCK": stock_h, "SETTLED": ordered, "CLOSED": ordered}.get(base, ordered)
    is_partial = base not in ("ORDERED", "SETTLED", "CLOSED") and ordered > 0 and cur_qty < ordered

    def _st(key: str, label: str, qty: int) -> dict:
        started = qty > 0 or (key == "ordered" and ordered > 0)
        return {"key": key, "label": label, "heads": int(qty), "ordered": ordered, "started": started,
                "done": ordered > 0 and qty >= ordered, "partial": ordered > 0 and 0 < qty < ordered}

    stages = [
        _st("ordered", "已下单", ordered), _st("received", "验收", rec_h), _st("slaughter", "送宰", sl_h),
        _st("cut", "分割", cut_h), _st("fee", "加工费", fee_h), _st("stock", "入库", stock_h),
        _st("settled", "结算", ordered if base == "SETTLED" else (stock_h if base == "IN_STOCK" else 0)),
    ]
    label = PO_STATUS_LABEL.get(base, base)
    text = f"{label} {cur_qty}/{ordered} 头" if is_partial else label
    return {
        "po_type": "LIVE", "ordered_heads": ordered, "received_heads": rec_h, "slaughtered_heads": sl_h,
        "cut_heads": cut_h, "fee_heads": fee_h, "stock_heads": stock_h, "stages": stages,
        "is_partial": is_partial, "status": base, "status_label": label, "text": text,
        "current_heads": cur_qty,
    }


def _po_status(conn: sqlite3.Connection, po: Any) -> str:
    po = _asdict(po)
    no = po["po_no"]
    if po.get("status") == "CLOSED":
        return "CLOSED"
    base = _po_progress(conn, po)["status"]
    conn.execute("UPDATE ext_qsfin_po SET status=? WHERE po_no=? AND status<>?", (base, no, base))
    return base


def _po_stage(status: str) -> dict:
    rank = {
        "ORDERED": 0, "RECEIVED": 1, "AT_SLAUGHTER": 2, "CUT_DONE": 3,
        "FEE_CONFIRMED": 3, "IN_STOCK": 4, "SETTLED": 5, "CLOSED": 5,
    }.get(status, 0)
    keys = ["ordered", "received", "at_slaughter", "cut_done", "in_stock", "settled"]
    out = {k: rank >= i for i, k in enumerate(keys)}
    out["current"] = status
    out["label"] = PO_STATUS_LABEL.get(status, status)
    out["rank"] = rank
    return out


def _supplier_row(conn: sqlite3.Connection, code: str) -> dict | None:
    row = conn.execute("SELECT * FROM ext_qsfin_suppliers WHERE code=?", (code,)).fetchone()
    return dict(row) if row else None


# ------------------------------------------------------------------ 牛只台账（逐头，P18）
ANIMAL_STATUS = ["TRANSIT", "WAITING", "SLAUGHTER", "CUT", "STOCK"]
ANIMAL_STATUS_LABEL = {"TRANSIT": "在途", "WAITING": "待宰", "SLAUGHTER": "在屠", "CUT": "已分割", "STOCK": "已入库"}
_ANIMAL_SQL = (
    "SELECT a.*, p.supplier AS supplier, p.date AS po_date, p.price AS po_price,"
    "       p.pricing_mode AS pricing_mode, p.agreed_proc_rate AS agreed_proc_rate,"
    "       COALESCE(sl.slaughter_house_code, '') AS slaughter_house_code,"
    "       CASE WHEN a.batch_no <> '' AND EXISTS (SELECT 1 FROM ext_qsfin_sc_cut_output c WHERE c.batch_no = a.batch_no) THEN 'STOCK'"
    "            WHEN a.batch_no <> '' THEN 'CUT'"
    "            WHEN a.slaughter_no <> '' THEN 'SLAUGHTER'"
    "            WHEN a.recv_no <> '' THEN 'WAITING'"
    "            ELSE 'TRANSIT' END AS status"
    "  FROM ext_qsfin_animal a"
    "  LEFT JOIN ext_qsfin_po p ON p.po_no = a.po_no"
    "  LEFT JOIN ext_qsfin_slaughter_order sl ON sl.slaughter_no = a.slaughter_no"
)


def _animal_parse(arg: Any, expected: int, what: str, num_key: str = "") -> tuple[list[dict] | None, str]:
    """解析逐头参数：JSON 数组，元素可以是字符串（耳标号/编号）或对象 {ear_tag, animal_no, live_weight_kg, carcass_kg}。
    num_key 非空时（如 carcass_kg），纯数字元素按该字段解析（animal_weights=["290", 270] → 逐头胴体重）。"""
    if arg in (None, ""):
        return [], ""
    data = arg
    if isinstance(arg, str):
        s = arg.strip()
        if not s:
            return [], ""
        try:
            data = json.loads(s)
        except Exception:
            data = None
            if num_key:
                # 纯数字文本：animal_weights="290,270" → 逐头胴体重
                try:
                    data = [float(x) for x in s.replace("，", ",").replace("\n", ",").replace(" ", ",").split(",") if x.strip()]
                except Exception:
                    data = None
            if data is None:
                # 容忍「每行一条」的文本：耳标号[ 活重]
                data = []
                for line in s.replace("，", ",").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    parts = [x for x in line.replace("\t", ",").replace(" ", ",").split(",") if x.strip()]
                    row: dict[str, Any] = {"ear_tag": parts[0].strip()}
                    if len(parts) > 1:
                        try:
                            row["live_weight_kg"] = float(parts[1])
                        except Exception:
                            pass
                    data.append(row)
    if isinstance(data, (int, float)):
        data = [data]
    if not isinstance(data, list):
        return None, f"{what} 须为数组"
    out = []
    for i, it in enumerate(data):
        if isinstance(it, str):
            if num_key:
                try:
                    it = {num_key: float(it)}
                except Exception:
                    it = {"ear_tag": it}
            else:
                it = {"ear_tag": it}
        elif isinstance(it, (int, float)):
            it = {num_key or "live_weight_kg": float(it)}
        if not isinstance(it, dict):
            return None, f"{what} 第 {i + 1} 条格式不对"
        out.append(it)
    if expected and len(out) != expected:
        return None, f"{what} 条数 {len(out)} 与头数 {expected} 不一致"
    return out, ""


def _animals_sync(conn: sqlite3.Connection, po_no: str) -> int:
    """按 PO 头数补齐占位牛只（PO-261214-01-01 …），多次调用幂等。返回该 PO 的牛只数。"""
    po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (po_no,)).fetchone()
    if not po or _po_is_material(po):
        return 0
    heads = int(po["head_count"] or 0)
    exist = {r["seq"]: r for r in rows(conn, "SELECT seq, animal_no, recv_no, slaughter_no, batch_no FROM ext_qsfin_animal WHERE po_no=?", (po_no,))}
    for i in range(1, heads + 1):
        if i not in exist:
            conn.execute(
                "INSERT OR IGNORE INTO ext_qsfin_animal(animal_no,po_no,seq) VALUES(?,?,?)",
                (f"{po_no}-{i:02d}", po_no, i),
            )
    for seq, r in exist.items():
        if seq > heads and not (r["recv_no"] or r["slaughter_no"] or r["batch_no"]):
            conn.execute("DELETE FROM ext_qsfin_animal WHERE animal_no=?", (r["animal_no"],))
    return int(conn.execute("SELECT COUNT(*) FROM ext_qsfin_animal WHERE po_no=?", (po_no,)).fetchone()[0] or 0)


def _animals_pick(conn: sqlite3.Connection, po_no: str, arg: list[dict], where: str, args: tuple, limit: int) -> list[dict]:
    """从候选牛只里选出本单的几头：给了 animal_no/ear_tag 就按指定挑，否则按 seq 顺序取前 limit 头。"""
    cand = rows(conn, f"SELECT * FROM ext_qsfin_animal WHERE po_no=? AND {where} ORDER BY seq", (po_no, *args))
    if not arg:
        return cand[:limit]
    keys = {str(x.get("animal_no") or x.get("ear_tag") or "").strip() for x in arg}
    keys -= {""}
    picked = [c for c in cand if c["animal_no"] in keys or (c["ear_tag"] and c["ear_tag"] in keys)]
    if len(picked) < len(arg):
        rest = [c for c in cand if c not in picked]
        picked += rest[: len(arg) - len(picked)]
    return picked[:limit]


def _animals_assign_recv(conn: sqlite3.Connection, po_no: str, recv_no: str, arg: Any) -> tuple[int, str]:
    """验收：把本张验收单的几头登记为「已验收」（逐头活重 / 耳标可选）。"""
    recv = conn.execute("SELECT * FROM ext_qsfin_po_receive WHERE recv_no=?", (recv_no,)).fetchone()
    if not recv:
        return 0, ""
    heads = int(recv["head_count"] or 0)
    per, msg = _animal_parse(arg, 0, "animals")
    if per is None:
        return 0, msg
    if per and len(per) != heads:
        return 0, f"逐头登记条数 {len(per)} 与验收头数 {heads} 不一致"
    # 先撤掉本验收单之前挂的牛只（改单重排），再重新分配
    conn.execute("UPDATE ext_qsfin_animal SET recv_no='', live_weight_kg=0 WHERE recv_no=? AND (slaughter_no='' AND batch_no='')", (recv_no,))
    cand = rows(conn, "SELECT * FROM ext_qsfin_animal WHERE po_no=? AND recv_no='' AND batch_no='' ORDER BY seq", (po_no,))
    picks = cand[:heads]
    live = float(recv["live_weight_kg"] or 0)
    each = round(live / heads, 2) if heads else 0.0
    for i, a in enumerate(picks):
        it = per[i] if per else {}
        ear = str(it.get("ear_tag") or "").strip()
        lw = _f(it.get("live_weight_kg"), 0) if it.get("live_weight_kg") not in (None, "") else each
        if ear:
            dup = conn.execute("SELECT animal_no FROM ext_qsfin_animal WHERE ear_tag=? AND animal_no<>?", (ear, a["animal_no"])).fetchone()
            if dup:
                return 0, f"耳标号 {ear} 已登记在 {dup['animal_no']} 上，不能重复"
        conn.execute(
            "UPDATE ext_qsfin_animal SET recv_no=?, live_weight_kg=?, ear_tag=CASE WHEN ?<>'' THEN ? ELSE ear_tag END WHERE animal_no=?",
            (recv_no, round(lw, 2), ear, ear, a["animal_no"]),
        )
    return len(picks), ""


def _animals_assign_slaughter(conn: sqlite3.Connection, po_no: str, slaughter_no: str, arg: Any) -> int:
    sl = conn.execute("SELECT * FROM ext_qsfin_slaughter_order WHERE slaughter_no=?", (slaughter_no,)).fetchone()
    if not sl:
        return 0
    heads = int(sl["head_count"] or 0)
    per, _msg = _animal_parse(arg, 0, "animals")
    conn.execute("UPDATE ext_qsfin_animal SET slaughter_no='' WHERE slaughter_no=? AND batch_no=''", (slaughter_no,))
    picks = _animals_pick(conn, po_no, per or [], "recv_no<>'' AND slaughter_no=''", (), heads)
    for a in picks:
        conn.execute("UPDATE ext_qsfin_animal SET slaughter_no=? WHERE animal_no=?", (slaughter_no, a["animal_no"]))
    return len(picks)


def _animals_assign_batch(conn: sqlite3.Connection, po_no: str, slaughter_no: str, batch_no: str,
                          carcass_kg: float, weights_arg: Any = "") -> tuple[int, str]:
    """分割：把该送宰单的牛只挂到批次上，胴体重按逐头（给了就按给的）或平均分配。
    默认一批 = 1 头（现场一批就是一头胴体）；一批多头的场景传 animal_weights，条数 = 该批头数。"""
    cut = rows(conn, "SELECT * FROM ext_qsfin_animal WHERE batch_no=?", (batch_no,))
    heads = len(cut)
    per, msg = _animal_parse(weights_arg, 0, "animal_weights", "carcass_kg")
    if per is None:
        return 0, msg
    if not heads:
        if not po_no:
            return 0, ""
        cand = rows(conn, "SELECT * FROM ext_qsfin_animal WHERE po_no=? AND slaughter_no=? AND batch_no='' ORDER BY seq", (po_no, slaughter_no or "")) \
            if slaughter_no else rows(conn, "SELECT * FROM ext_qsfin_animal WHERE po_no=? AND slaughter_no<>'' AND batch_no='' ORDER BY seq", (po_no,))
        if not cand:
            return 0, ""
        heads = len(per) if per else 1
        cand = cand[:heads]
        heads = len(cand)
        each = round(carcass_kg / heads, 2) if heads else 0.0
        for i, a in enumerate(cand):
            cw = _f(per[i].get("carcass_kg"), 0) if per and per[i].get("carcass_kg") not in (None, "") else each
            conn.execute("UPDATE ext_qsfin_animal SET batch_no=?, carcass_kg=? WHERE animal_no=?", (batch_no, round(cw, 2), a["animal_no"]))
        return heads, ""
    if per and len(per) != heads:
        return 0, f"逐头胴体重条数 {len(per)} 与该批次牛只数 {heads} 不一致"
    each = round(carcass_kg / heads, 2) if heads else 0.0
    for i, a in enumerate(sorted(cut, key=lambda x: x["seq"])):
        cw = _f(per[i].get("carcass_kg"), 0) if per and per[i].get("carcass_kg") not in (None, "") else each
        conn.execute("UPDATE ext_qsfin_animal SET carcass_kg=? WHERE animal_no=?", (round(cw, 2), a["animal_no"]))
    return heads, ""


def _animals_backfill(conn: sqlite3.Connection) -> int:
    """旧库 / 演示库首次补台账：按 PO 生成占位牛只，再按 验收→送宰→批次(日期顺序) 逐张单子分配。"""
    n = int(conn.execute("SELECT COUNT(*) FROM ext_qsfin_animal").fetchone()[0] or 0)
    if n:
        return n
    pos = rows(conn, "SELECT po_no FROM ext_qsfin_po WHERE COALESCE(po_type,'LIVE')='LIVE'")
    if not pos:
        return 0
    for p in pos:
        _animals_sync(conn, p["po_no"])
        for rv in rows(conn, "SELECT recv_no FROM ext_qsfin_po_receive WHERE po_no=? ORDER BY date, recv_no", (p["po_no"],)):
            _animals_assign_recv(conn, p["po_no"], rv["recv_no"], "")
        for sl in rows(conn, "SELECT slaughter_no FROM ext_qsfin_slaughter_order WHERE po_no=? ORDER BY date, slaughter_no", (p["po_no"],)):
            _animals_assign_slaughter(conn, p["po_no"], sl["slaughter_no"], "")
        for bt in rows(conn, "SELECT batch_no, slaughter_no, carcass_kg FROM ext_qsfin_sc_purchases WHERE po_no=? ORDER BY date, batch_no", (p["po_no"],)):
            _animals_assign_batch(conn, p["po_no"], bt["slaughter_no"] or "", bt["batch_no"], float(bt["carcass_kg"] or 0))
    return int(conn.execute("SELECT COUNT(*) FROM ext_qsfin_animal").fetchone()[0] or 0)


def _animal_list_data(conn: sqlite3.Connection, po_no: str = "", status: str = "", q: str = "") -> dict:
    sql = _ANIMAL_SQL + " WHERE 1=1"
    args: list[Any] = []
    if po_no:
        sql += " AND a.po_no=?"
        args.append(po_no)
    if q:
        sql += " AND (a.animal_no LIKE ? OR a.ear_tag LIKE ? OR a.po_no LIKE ? OR a.batch_no LIKE ?)"
        like = f"%{q}%"
        args += [like, like, like, like]
    sql += " ORDER BY (a.po_no) DESC, a.seq"
    rs = rows(conn, sql, args)
    counts = {k: 0 for k in ANIMAL_STATUS}
    out = []
    for r in rs:
        st = r["status"]
        counts[st] = counts.get(st, 0) + 1
        if status and st != status:
            continue
        # 单头成本估算：活重×单价（按活重计价）或 单价（按头）+ 该头胴体重×约定加工费
        price = float(r.get("po_price") or 0)
        live_part = float(r["live_weight_kg"] or 0) * price if (r.get("pricing_mode") or "") != "per_head" else price
        proc_part = float(r["carcass_kg"] or 0) * float(r.get("agreed_proc_rate") or 0)
        r["status_label"] = ANIMAL_STATUS_LABEL.get(st, st)
        r["live_cost"] = round(live_part, 2)
        r["cost_est"] = round(live_part + proc_part, 2)
        out.append(r)
    return {
        "rows": out, "total": len(out), "counts": counts,
        "counts_label": {ANIMAL_STATUS_LABEL[k]: v for k, v in counts.items()},
        "statuses": [{"key": k, "label": ANIMAL_STATUS_LABEL[k], "count": counts[k]} for k in ANIMAL_STATUS],
    }


def _animal_rows_for_po(conn: sqlite3.Connection, po_no: str) -> list[dict]:
    rs = rows(conn, _ANIMAL_SQL + " WHERE a.po_no=? ORDER BY a.seq", (po_no,))
    for r in rs:
        r["status_label"] = ANIMAL_STATUS_LABEL.get(r["status"], r["status"])
    return rs


def animal_list(po_no: str = "", status: str = "", q: str = "") -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        d = _animal_list_data(conn, po_no, (status or "").strip().upper(), q)
        c = d["counts_label"]
        msg = f"牛只台账 {d['total']} 头 · 在途 {c['在途']} · 待宰 {c['待宰']} · 在屠 {c['在屠']} · 已分割 {c['已分割']} · 已入库 {c['已入库']}"
        return _ok(msg, d)


def animal_update(animal_no: str = "", ear_tag: str = "", live_weight_kg: Any = "", carcass_kg: Any = "",
                  note: str = "") -> dict:
    """改单头信息：耳标号 / 逐头活重 / 逐头胴体重 / 备注。只改传入的字段。"""
    animal_no = (animal_no or "").strip()
    if not animal_no:
        return _err("请提供 animal_no")
    with write_connection() as conn:
        _ensure_seed(conn)
        a = conn.execute("SELECT * FROM ext_qsfin_animal WHERE animal_no=?", (animal_no,)).fetchone()
        if not a:
            return _err(f"未找到牛只：{animal_no}", "not_found")
        tag = (ear_tag or "").strip()
        if tag and tag != (a["ear_tag"] or ""):
            dup = conn.execute("SELECT animal_no FROM ext_qsfin_animal WHERE ear_tag=? AND animal_no<>?", (tag, animal_no)).fetchone()
            if dup:
                return _err(f"耳标号 {tag} 已登记在 {dup['animal_no']} 上，不能重复")
        lw = a["live_weight_kg"] if live_weight_kg in (None, "") else round(_f(live_weight_kg, 0), 2)
        cw = a["carcass_kg"] if carcass_kg in (None, "") else round(_f(carcass_kg, 0), 2)
        conn.execute(
            "UPDATE ext_qsfin_animal SET ear_tag=?, live_weight_kg=?, carcass_kg=?, note=? WHERE animal_no=?",
            (tag if ear_tag not in (None, "") else (a["ear_tag"] or ""), lw, cw,
             (note if note not in (None, "") else (a["note"] or "")).strip(), animal_no),
        )
        row = rows(conn, _ANIMAL_SQL + " WHERE a.animal_no=?", (animal_no,))[0]
        row["status_label"] = ANIMAL_STATUS_LABEL.get(row["status"], row["status"])
        return _ok(f"已更新牛只 {animal_no}（耳标 {row['ear_tag'] or '—'}）· 活重 {row['live_weight_kg']:g} kg · 胴体 {row['carcass_kg']:g} kg", row)


def _recv_totals(conn: sqlite3.Connection, po_no: str, exclude_recv: str = "") -> tuple[int, float, float]:
    sql = "SELECT COALESCE(SUM(head_count),0), COALESCE(SUM(live_weight_kg),0), COALESCE(SUM(amount),0) FROM ext_qsfin_po_receive WHERE po_no=?"
    args: list[Any] = [po_no]
    if exclude_recv:
        sql += " AND recv_no<>?"
        args.append(exclude_recv)
    r = conn.execute(sql, args).fetchone()
    return int(r[0] or 0), float(r[1] or 0), float(r[2] or 0)


def _sl_heads(conn: sqlite3.Connection, po_no: str, exclude_no: str = "") -> int:
    sql = "SELECT COALESCE(SUM(head_count),0) FROM ext_qsfin_slaughter_order WHERE po_no=?"
    args: list[Any] = [po_no]
    if exclude_no:
        sql += " AND slaughter_no<>?"
        args.append(exclude_no)
    return int(conn.execute(sql, args).fetchone()[0] or 0)


def _refresh_po_receive(conn: sqlite3.Connection, po_no: str) -> dict:
    po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (po_no,)).fetchone()
    heads, live, amt = _recv_totals(conn, po_no)
    est = float(po["est_weight_kg"] or 0) if po else 0
    diff = round((live - est) / est, 4) if est else 0.0
    # 订单金额：全部验收完 → 按实收；只验收一部分 → 已验收部分按实收 + 未验收部分按订单预估
    order_heads = int(po["head_count"] or 0) if po else 0
    order_amt = 0.0
    if po:
        pr = float(po["price"] or 0)
        order_amt = heads * pr if (po["pricing_mode"] or "") == "per_head" else est * pr
    po_amount = amt if (not order_heads or heads >= order_heads) else round(amt + order_amt * (order_heads - heads) / order_heads, 2)
    conn.execute(
        "UPDATE ext_qsfin_po SET amount=?, live_weight_kg=? WHERE po_no=?",
        (round(po_amount, 2), round(live, 2), po_no),
    )
    conn.execute("UPDATE ext_qsfin_po_receive SET weight_diff_rate=? WHERE po_no=?", (diff, po_no))
    return {"heads": heads, "live": live, "amount": amt, "po_amount": po_amount, "weight_diff_rate": diff}


def po_list(date_from: str = "", date_to: str = "", status: str = "", q: str = "") -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        sql = "SELECT * FROM ext_qsfin_po WHERE 1=1"
        args: list[Any] = []
        if date_from:
            sql += " AND date>=?"
            args.append(date_from)
        if date_to:
            sql += " AND date<=?"
            args.append(date_to)
        if q:
            sql += " AND (po_no LIKE ? OR supplier LIKE ? OR supplier_code LIKE ? OR note LIKE ?)"
            like = f"%{q}%"
            args += [like, like, like, like]
        sql += " ORDER BY date DESC, po_no DESC"
        out = []
        for raw in rows(conn, sql, args):
            st = _po_status(conn, raw)
            if status and st != status:
                continue
            rec_h, rec_kg, rec_amt = _recv_totals(conn, raw["po_no"])
            pay = _payable_of(conn, raw["po_no"])
            item = dict(raw)
            item["status"] = st
            item["status_label"] = PO_STATUS_LABEL.get(st, st)
            item["received_heads"] = rec_h
            item["live_weight_kg"] = round(rec_kg or float(raw.get("live_weight_kg") or 0), 2)
            item["actual_amount"] = round(rec_amt or float(raw.get("amount") or 0), 2)
            item["paid_amount"] = pay["paid"]
            item["payable_balance"] = pay["total_balance"]
            item["stage"] = _po_stage(st)
            prog = _po_progress(conn, raw)
            item["po_type"] = prog["po_type"]
            item["po_type_label"] = PO_TYPE_LABEL.get(prog["po_type"], prog["po_type"])
            item["progress"] = prog
            item["is_partial"] = prog["is_partial"]
            item["status_text"] = prog["text"]
            item["houses"] = _po_houses(conn, raw["po_no"]) if prog["po_type"] == "LIVE" else []
            out.append(item)
        heads = sum(int(x["head_count"] or 0) for x in out)
        est_amt = round(sum(float(x["amount"] or 0) for x in out), 2)
        paid = round(sum(float(x["paid_amount"] or 0) for x in out), 2)
        unpaid = round(sum(float(x["payable_balance"] or 0) for x in out), 2)
        return _ok(
            f"{len(out)} 张采购订单",
            {"pos": out, "summary": {"n": len(out), "heads": heads, "amount": est_amt, "paid": paid, "unpaid": unpaid}},
        )


def po_get(po_no: str = "") -> dict:
    po_no = (po_no or "").strip()
    if not po_no:
        return _err("请提供 po_no")
    with write_connection() as conn:
        _ensure_seed(conn)
        po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (po_no,)).fetchone()
        if not po:
            return _err(f"未找到采购订单：{po_no}", "not_found")
        st = _po_status(conn, po)
        po_d = dict(po)
        po_d["status"] = st
        po_d["status_label"] = PO_STATUS_LABEL.get(st, st)
        rec_h, rec_kg, rec_amt = _recv_totals(conn, po_no)
        po_d["received_heads"] = rec_h
        po_d["live_weight_kg"] = rec_kg
        po_d["actual_amount"] = rec_amt or float(po["amount"] or 0)
        pay = _payable_of(conn, po_no)
        po_d["paid_amount"] = pay["paid"]
        po_d["payable_balance"] = pay["total_balance"]
        po_d["stage"] = _po_stage(st)
        prog = _po_progress(conn, po)
        po_d["po_type"] = prog["po_type"]
        po_d["po_type_label"] = PO_TYPE_LABEL.get(prog["po_type"], prog["po_type"])
        po_d["progress"] = prog
        po_d["is_partial"] = prog["is_partial"]
        po_d["status_text"] = prog["text"]
        receives = rows(conn, "SELECT * FROM ext_qsfin_po_receive WHERE po_no=? ORDER BY date, recv_no", (po_no,))
        sls = rows(conn, "SELECT * FROM ext_qsfin_slaughter_order WHERE po_no=? ORDER BY date, slaughter_no", (po_no,))
        pays = rows(conn, "SELECT * FROM ext_qsfin_payment WHERE doc_no=? ORDER BY date, pay_no", (po_no,))
        batches = rows(conn, "SELECT * FROM ext_qsfin_sc_purchases WHERE po_no=? ORDER BY date, batch_no", (po_no,))
        for _b in batches:
            _pk = float(conn.execute(
                "SELECT COALESCE(SUM(kg),0) FROM ext_qsfin_sc_cut_output WHERE batch_no=?", (_b["batch_no"],)
            ).fetchone()[0] or 0)
            _b["parts_kg"] = round(_pk, 2)
            _b["yield_rate"] = round(_pk / float(_b["carcass_kg"]), 4) if _b["carcass_kg"] else 0
        return _ok(
            f"{po_no} · {prog['text']}",
            {
                "po": po_d,
                "receives": receives,
                "slaughter_orders": sls,
                "payments": pays,
                "batches": batches,
                "items": _po_items_get(conn, po_no),
                "houses": _po_houses(conn, po_no) if prog["po_type"] == "LIVE" else [],
                "animals": _animal_rows_for_po(conn, po_no) if prog["po_type"] == "LIVE" else [],
                "payable": pay,
            },
        )


def po_upsert(po_no: str = "", date: str = "", supplier_code: str = "", head_count: Any = None,
              est_weight_kg: Any = None, pricing_mode: str = "per_kg_live", price: Any = None,
              slaughter_house_code: str = "", agreed_proc_rate: Any = 0, freight_bearer: str = "我方",
              deposit_ratio: Any = 0.3, credit_days: Any = 7, operator: str = "", source_no: str = "",
              note: str = "", po_type: str = PO_TYPE_LIVE, items: Any = "") -> dict:
    """采购订单：LIVE=活牛（头数/活重/单价 + 验收送宰分割链路）；MATERIAL=物料（items 明细行，只有下单/结算）。
    追加参数 po_type / items 不影响旧调用（缺省 = 活牛单）。"""
    date = (date or "").strip()
    supplier_code = (supplier_code or "").strip()
    po_no = (po_no or "").strip()
    ptype = (po_type or PO_TYPE_LIVE).strip().upper()
    if ptype in ("活牛", "活牛采购", "LIVE_CATTLE"):
        ptype = PO_TYPE_LIVE
    elif ptype in ("物料", "物料采购", "配菜", "辅料", "MATERIAL_PO"):
        ptype = PO_TYPE_MATERIAL
    if ptype not in (PO_TYPE_LIVE, PO_TYPE_MATERIAL):
        return _err("po_type 只能是 LIVE（活牛）或 MATERIAL（物料）")
    if not _is_ymd(date):
        return _err("请提供 date（YYYY-MM-DD）")
    if not supplier_code:
        return _err("请提供 supplier_code")
    dep = _f(deposit_ratio, 0.3)
    if dep < 0 or dep > 1:
        return _err("定金比例须在 0–1 之间")
    cred = _i(credit_days, 7)
    if cred < 0:
        return _err("账期天数不能为负")
    house = (slaughter_house_code or "").strip()
    mode = (pricing_mode or "per_kg_live").strip() or "per_kg_live"
    if mode not in ("per_kg_live", "per_head"):
        return _err("计价方式只能是 per_kg_live 或 per_head")

    if ptype == PO_TYPE_MATERIAL:
        li, msg = _po_items_parse(items)
        if li is None:
            return _err(msg)
        if not li:
            return _err("物料采购订单至少需要 1 行物料明细（items：名称 / 数量 / 单价）")
        amount = round(sum(x["amount"] for x in li), 2)
        heads, est, pr, house = 0, 0.0, 0.0, ""
    else:
        li = []
        heads = _i(head_count, 0)
        est = _f(est_weight_kg, 0)
        pr = _f(price, 0)
        if heads <= 0:
            return _err("头数必须大于 0")
        if est <= 0:
            return _err("预估活重必须大于 0")
        if pr <= 0:
            return _err("单价必须大于 0")
        amount = round(heads * pr if mode == "per_head" else est * pr, 2)

    with write_connection() as conn:
        _ensure_seed(conn)
        sup = _supplier_row(conn, supplier_code)
        if not sup:
            return _err(f"未找到供应商：{supplier_code}", "not_found")
        existing = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (po_no,)).fetchone() if po_no else None
        if existing and (existing["po_type"] or PO_TYPE_LIVE) != ptype:
            return _err(f"订单 {po_no} 类型是「{PO_TYPE_LABEL.get(existing['po_type'] or PO_TYPE_LIVE)}」，不能改成「{PO_TYPE_LABEL[ptype]}」")
        if ptype == PO_TYPE_MATERIAL:
            if sup.get("supplier_type") in LIVE_SUPPLIER_TYPES:
                return _err("物料采购订单的供应商不能是活牛类；活牛采购请用「活牛」类型")
        else:
            if sup.get("supplier_type") not in LIVE_SUPPLIER_TYPES:
                return _err("活牛采购订单的供应商必须是「活牛养殖 / 活牛批发 / 牛肉批发」类；配菜/酱料/包材等用「物料」类型")
            if house:
                hs = _supplier_row(conn, house)
                if not hs:
                    return _err(f"未找到屠宰场：{house}", "not_found")
                if hs.get("supplier_type") != "屠宰分割":
                    return _err("约定屠宰场必须是「屠宰分割」类供应商")
        if not po_no:
            po_no = _next_no(conn, "PO", "ext_qsfin_po", "po_no")
        if ptype == PO_TYPE_LIVE and existing:
            rec_h, _rec_kg, rec_amt = _recv_totals(conn, po_no)
            if rec_h and heads:
                # 已验收的头按实收金额，未验收的头仍按订单预估（部分验收不把整单金额缩成已收部分）
                amount = round(rec_amt + amount * max(0, heads - rec_h) / heads, 2)
        fields = (
            date, supplier_code, sup["name"], heads, est, mode, pr, amount,
            house, _f(agreed_proc_rate, 0), (freight_bearer or "我方").strip() or "我方",
            dep, cred, (operator or "").strip(), (source_no or "").strip(), (note or "").strip(), ptype,
        )
        if existing:
            conn.execute(
                "UPDATE ext_qsfin_po SET date=?, supplier_code=?, supplier=?, head_count=?, est_weight_kg=?, pricing_mode=?,"
                "price=?, amount=?, slaughter_house_code=?, agreed_proc_rate=?, freight_bearer=?, deposit_ratio=?,"
                "credit_days=?, operator=?, source_no=?, note=?, po_type=? WHERE po_no=?",
                (*fields, po_no),
            )
        else:
            conn.execute(
                "INSERT INTO ext_qsfin_po(po_no,date,supplier_code,supplier,head_count,est_weight_kg,pricing_mode,price,amount,"
                "slaughter_house_code,agreed_proc_rate,freight_bearer,deposit_ratio,credit_days,status,operator,source_no,note,po_type) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'ORDERED', ?,?,?,?)",
                (po_no, *fields),
            )
        _po_items_save(conn, po_no, li)
        if ptype == PO_TYPE_LIVE:
            _animals_sync(conn, po_no)   # 牛只台账：按头数补齐占位牛只（PO 号-01…）
        row = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (po_no,)).fetchone()
        st = _po_status(conn, row)
        tail = f"{heads} 头 · 金额 ¥{amount:,.0f}" if ptype == PO_TYPE_LIVE else f"{len(li)} 行物料 · 金额 ¥{amount:,.0f}"
        return _ok(
            f"已保存采购订单 {po_no}（{PO_TYPE_LABEL[ptype]}）· {tail} · {PO_STATUS_LABEL.get(st, st)}",
            {"po_no": po_no, "status": st, "amount": amount, "po_type": ptype},
        )


def po_delete(po_no: str = "") -> dict:
    po_no = (po_no or "").strip()
    if not po_no:
        return _err("请提供 po_no")
    with write_connection() as conn:
        _ensure_seed(conn)
        po = conn.execute("SELECT po_no FROM ext_qsfin_po WHERE po_no=?", (po_no,)).fetchone()
        if not po:
            return _err(f"未找到采购订单：{po_no}", "not_found")
        n_r = conn.execute("SELECT COUNT(*) FROM ext_qsfin_po_receive WHERE po_no=?", (po_no,)).fetchone()[0]
        n_s = conn.execute("SELECT COUNT(*) FROM ext_qsfin_slaughter_order WHERE po_no=?", (po_no,)).fetchone()[0]
        n_p = conn.execute("SELECT COUNT(*) FROM ext_qsfin_payment WHERE doc_no=?", (po_no,)).fetchone()[0]
        if n_r or n_s or n_p:
            return _err("该采购订单已有验收 / 送宰 / 付款记录，不能删除")
        conn.execute("DELETE FROM ext_qsfin_po WHERE po_no=?", (po_no,))
    return _ok(f"已删除采购订单 {po_no}", {"deleted": True})


def receive_upsert(recv_no: str = "", po_no: str = "", date: str = "", head_count: Any = None,
                   live_weight_kg: Any = None, price: Any = None, quarantine_no: str = "", note: str = "",
                   animals: Any = "") -> dict:
    """活牛验收。animals（可选）= 逐头登记：[{"ear_tag":"耳标号","live_weight_kg":485}, …] 或 "每行 耳标号 活重"；
    不传则按头数顺序挂占位牛只、活重平均分配。"""
    po_no = (po_no or "").strip()
    recv_no = (recv_no or "").strip()
    date = (date or "").strip() or _today()
    if not po_no:
        return _err("请提供 po_no")
    if not _is_ymd(date):
        return _err("请提供 date（YYYY-MM-DD）")
    heads = _i(head_count, 0)
    live = _f(live_weight_kg, 0)
    if heads <= 0:
        return _err("验收头数必须大于 0")
    if live <= 0:
        return _err("验收活重必须大于 0")
    with write_connection() as conn:
        _ensure_seed(conn)
        po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (po_no,)).fetchone()
        if not po:
            return _err(f"未找到采购订单：{po_no}", "not_found")
        if _po_is_material(po):
            return _err("物料采购订单不做活牛验收（只有 已下单 / 已结算 两个阶段）")
        existing = conn.execute("SELECT * FROM ext_qsfin_po_receive WHERE recv_no=?", (recv_no,)).fetchone() if recv_no else None
        if existing and existing["po_no"] != po_no:
            return _err("验收单号已挂在其他采购订单上")
        prev_h, _, _ = _recv_totals(conn, po_no, exclude_recv=recv_no if existing else "")
        if prev_h + heads > int(po["head_count"] or 0):
            return _err(f"累计验收头数 {prev_h + heads} 超过采购订单头数 {int(po['head_count'] or 0)}")
        pr = _f(price, 0) if price not in (None, "") else float(po["price"] or 0)
        if pr <= 0:
            return _err("单价必须大于 0")
        mode = po["pricing_mode"] or "per_kg_live"
        amount = round(heads * pr if mode == "per_head" else live * pr, 2)
        if not recv_no:
            recv_no = _next_no(conn, "YS", "ext_qsfin_po_receive", "recv_no")
        if existing:
            conn.execute(
                "UPDATE ext_qsfin_po_receive SET date=?, head_count=?, live_weight_kg=?, price=?, amount=?,"
                "quarantine_no=?, note=? WHERE recv_no=?",
                (date, heads, live, pr, amount, (quarantine_no or "").strip(), (note or "").strip(), recv_no),
            )
        else:
            conn.execute(
                "INSERT INTO ext_qsfin_po_receive(recv_no,po_no,date,head_count,live_weight_kg,price,amount,quarantine_no,weight_diff_rate,note) "
                "VALUES(?,?,?,?,?,?,?,?,0,?)",
                (recv_no, po_no, date, heads, live, pr, amount, (quarantine_no or "").strip(), (note or "").strip()),
            )
        tot = _refresh_po_receive(conn, po_no)
        _animals_sync(conn, po_no)
        n_an, an_err = _animals_assign_recv(conn, po_no, recv_no, animals)
        if an_err:
            conn.rollback()
            return _err(an_err)
        row = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (po_no,)).fetchone()
        st = _po_status(conn, row)
        diff = float(tot["weight_diff_rate"] or 0)
        summary = f"已验收 {recv_no} · {po_no} · {heads} 头 / {live:g} kg · 金额 ¥{amount:,.0f} · {PO_STATUS_LABEL.get(st, st)}"
        if abs(diff) > 0.03:
            summary += f" ⚠ 活重差异 {diff * 100:.1f}% 超阈值"
        return _ok(summary, {"recv_no": recv_no, "po_no": po_no, "weight_diff_rate": diff, "amount": tot["amount"], "status": st, "animals": n_an})


def slaughter_upsert(slaughter_no: str = "", date: str = "", po_no: str = "", head_count: Any = None,
                     slaughter_house_code: str = "", carrier: str = "", freight: Any = 0,
                     eta_time: str = "", note: str = "", animals: Any = "") -> dict:
    """送宰登记。animals（可选）= 指定送这几头：[{"animal_no":"…"} 或 耳标号]；不传按验收顺序取头数。"""
    po_no = (po_no or "").strip()
    slaughter_no = (slaughter_no or "").strip()
    date = (date or "").strip() or _today()
    house = (slaughter_house_code or "").strip()
    if not po_no:
        return _err("请提供 po_no")
    if not _is_ymd(date):
        return _err("请提供 date（YYYY-MM-DD）")
    heads = _i(head_count, 0)
    if heads <= 0:
        return _err("送宰头数必须大于 0")
    fr = _f(freight, 0)
    if fr < 0:
        return _err("运费不能为负")
    if not house:
        return _err("请提供 slaughter_house_code")
    with write_connection() as conn:
        _ensure_seed(conn)
        po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (po_no,)).fetchone()
        if not po:
            return _err(f"未找到采购订单：{po_no}", "not_found")
        if _po_is_material(po):
            return _err("物料采购订单不做送宰（只有 已下单 / 已结算 两个阶段）")
        rec_h, _, _ = _recv_totals(conn, po_no)
        if rec_h <= 0:
            return _err("该采购订单尚未验收，不能送宰")
        hs = _supplier_row(conn, house)
        if not hs or hs.get("supplier_type") != "屠宰分割":
            return _err("屠宰场必须是「屠宰分割」类供应商")
        existing = conn.execute("SELECT * FROM ext_qsfin_slaughter_order WHERE slaughter_no=?", (slaughter_no,)).fetchone() if slaughter_no else None
        if existing and existing["po_no"] != po_no:
            return _err("送宰单号已挂在其他采购订单上")
        prev = _sl_heads(conn, po_no, exclude_no=slaughter_no if existing else "")
        if prev + heads > rec_h:
            return _err(f"累计送宰头数 {prev + heads} 超过验收头数 {rec_h}")
        if not slaughter_no:
            slaughter_no = _next_no(conn, "SZ", "ext_qsfin_slaughter_order", "slaughter_no")
        vals = (date, po_no, heads, house, (carrier or "").strip(), fr, (eta_time or "").strip(), (note or "").strip())
        if existing:
            conn.execute(
                "UPDATE ext_qsfin_slaughter_order SET date=?, po_no=?, head_count=?, slaughter_house_code=?, carrier=?,"
                "freight=?, eta_time=?, note=? WHERE slaughter_no=?",
                (*vals, slaughter_no),
            )
        else:
            conn.execute(
                "INSERT INTO ext_qsfin_slaughter_order(slaughter_no,date,po_no,head_count,slaughter_house_code,carrier,freight,eta_time,status,note) "
                "VALUES(?,?,?,?,?,?,?,?,'已送宰',?)",
                (slaughter_no, *vals),
            )
        st = _po_status(conn, po)
        n_an = _animals_assign_slaughter(conn, po_no, slaughter_no, animals)
        return _ok(
            f"已登记送宰 {slaughter_no} · {po_no} · {heads} 头 · {PO_STATUS_LABEL.get(st, st)}",
            {"slaughter_no": slaughter_no, "po_no": po_no, "status": st, "animals": n_an},
        )


def _resolve_pay_po(conn: sqlite3.Connection, kind: str, doc_no: str) -> tuple[dict | None, str]:
    doc_no = (doc_no or "").strip()
    po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (doc_no,)).fetchone()
    if po:
        return dict(po), doc_no
    if kind == "FREIGHT":
        sl = conn.execute("SELECT * FROM ext_qsfin_slaughter_order WHERE slaughter_no=?", (doc_no,)).fetchone()
        if sl:
            po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (sl["po_no"],)).fetchone()
            return (dict(po) if po else None), sl["po_no"]
    if kind == "PROC":
        try:
            fee = conn.execute("SELECT * FROM ext_qsfin_proc_fee WHERE fee_no=?", (doc_no,)).fetchone()
        except sqlite3.OperationalError:
            fee = None
        batch_no = ""
        if fee:
            batch_no = fee["batch_no"]
            if fee["slaughter_no"]:
                sl = conn.execute("SELECT po_no FROM ext_qsfin_slaughter_order WHERE slaughter_no=?", (fee["slaughter_no"],)).fetchone()
                if sl:
                    po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (sl["po_no"],)).fetchone()
                    return (dict(po) if po else None), sl["po_no"]
        b = conn.execute("SELECT * FROM ext_qsfin_sc_purchases WHERE batch_no=?", (batch_no or doc_no,)).fetchone()
        if b and (b["po_no"] or ""):
            po = conn.execute("SELECT * FROM ext_qsfin_po WHERE po_no=?", (b["po_no"],)).fetchone()
            return (dict(po) if po else None), b["po_no"]
    return None, doc_no


def payment_list(date_from: str = "", date_to: str = "", payee_type: str = "", kind: str = "",
                 status: str = "", doc_no: str = "") -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        sql = "SELECT * FROM ext_qsfin_payment WHERE 1=1"
        args: list[Any] = []
        if date_from:
            sql += " AND date>=?"
            args.append(date_from)
        if date_to:
            sql += " AND date<=?"
            args.append(date_to)
        if payee_type:
            sql += " AND payee_type=?"
            args.append(payee_type)
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        if status:
            sql += " AND status=?"
            args.append(status)
        if doc_no:
            sql += " AND (doc_no=? OR pay_no LIKE ? OR payee_name LIKE ?)"
            args += [doc_no, f"%{doc_no}%", f"%{doc_no}%"]
        sql += " ORDER BY date DESC, pay_no DESC"
        rs = rows(conn, sql, args)
        by_kind = {k: 0.0 for k in ("DEPOSIT", "BALANCE", "PROC", "FREIGHT", "OTHER")}
        total = 0.0
        for r in rs:
            if r.get("status") == "已冲销":
                continue
            amt = float(r.get("amount") or 0)
            total += amt
            k = r.get("kind") or "OTHER"
            by_kind[k] = by_kind.get(k, 0) + amt
        by_kind = {k: round(v, 2) for k, v in by_kind.items()}
        return _ok(
            f"{len(rs)} 笔付款 · 合计 ¥{total:,.0f}",
            {"rows": rs, "summary": {"n": len(rs), "total": round(total, 2), "by_kind": by_kind}},
        )


def payment_upsert(pay_no: str = "", date: str = "", payee_type: str = "supplier", payee_code: str = "",
                   payee_name: str = "", kind: str = "DEPOSIT", doc_no: str = "", amount: Any = None,
                   method: str = "银行转账", bank_ref: str = "", status: str = "已付",
                   operator: str = "", note: str = "") -> dict:
    pay_no = (pay_no or "").strip()
    date = (date or "").strip() or _today()
    kind = (kind or "").strip().upper()
    doc_no = (doc_no or "").strip()
    if not _is_ymd(date):
        return _err("请提供 date（YYYY-MM-DD）")
    if kind not in PAY_KINDS:
        return _err("付款类型只能是 DEPOSIT / BALANCE / PROC / FREIGHT / OTHER")
    if not doc_no:
        return _err("请提供关联单据 doc_no")
    amt = _f(amount, 0)
    if amt <= 0:
        return _err("付款金额必须大于 0")
    st = (status or "已付").strip() or "已付"
    if st in ("已支付", "已付"):
        st = "已付"
    if st not in ("已付", "已冲销"):
        return _err("付款状态只能是「已付」或「已冲销」")
    ptype = (payee_type or "supplier").strip() or "supplier"
    if ptype not in ("supplier", "slaughter", "logistics"):
        return _err("收款方类型只能是 supplier / slaughter / logistics")
    with write_connection() as conn:
        _ensure_seed(conn)
        po, po_no = _resolve_pay_po(conn, kind, doc_no)
        if not po:
            return _err(f"关联单据不存在：{doc_no}", "not_found")
        existing = conn.execute("SELECT * FROM ext_qsfin_payment WHERE pay_no=?", (pay_no,)).fetchone() if pay_no else None
        pay = _payable_of(conn, po_no)
        if existing and existing["status"] == "已付" and existing["doc_no"] == po_no:
            # 覆盖时先把原金额加回对应余额
            ek = existing["kind"]
            ea = float(existing["amount"] or 0)
            if ek in ("DEPOSIT", "BALANCE", "OTHER"):
                pay["live_balance"] = round(pay["live_balance"] + ea, 2)
            elif ek == "FREIGHT":
                pay["freight_balance"] = round(pay["freight_balance"] + ea, 2)
            elif ek == "PROC":
                pay["proc_balance"] = round(pay["proc_balance"] + ea, 2)
            pay["total_balance"] = round(pay["total_balance"] + ea, 2)
        if st == "已付":
            if kind in ("DEPOSIT", "BALANCE", "OTHER"):
                bal = pay["live_balance"]
            elif kind == "FREIGHT":
                bal = pay["freight_balance"]
            else:
                bal = pay["proc_balance"]
            if amt - bal > 0.004:
                return _err(f"付款金额超过应付余额（余额 ¥{bal:,.2f}）")
        if not payee_code:
            if ptype == "slaughter":
                payee_code = po.get("slaughter_house_code") or ""
            elif ptype == "supplier":
                payee_code = po.get("supplier_code") or ""
        if payee_code and not payee_name:
            sr = _supplier_row(conn, payee_code)
            payee_name = (sr or {}).get("name") or payee_name
        if not payee_name:
            payee_name = po.get("supplier") or ""
        if not pay_no:
            pay_no = _next_no(conn, "FK", "ext_qsfin_payment", "pay_no")
        vals = (
            date, ptype, (payee_code or "").strip(), (payee_name or "").strip(), kind, po_no, round(amt, 2),
            (method or "银行转账").strip() or "银行转账", (bank_ref or "").strip(), st,
            (operator or "").strip(), (note or "").strip(),
        )
        if existing:
            conn.execute(
                "UPDATE ext_qsfin_payment SET date=?, payee_type=?, payee_code=?, payee_name=?, kind=?, doc_no=?,"
                "amount=?, method=?, bank_ref=?, status=?, operator=?, note=? WHERE pay_no=?",
                (*vals, pay_no),
            )
        else:
            conn.execute(
                "INSERT INTO ext_qsfin_payment(pay_no,date,payee_type,payee_code,payee_name,kind,doc_no,amount,method,bank_ref,status,operator,note) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pay_no, *vals),
            )
        _po_status(conn, po)
        after = _payable_of(conn, po_no)
        return _ok(
            f"已登记付款 {pay_no} · {PAY_KIND_LABEL.get(kind, kind)} ¥{amt:,.0f} · 余额 ¥{after['total_balance']:,.0f}",
            {"pay_no": pay_no, "doc_no": po_no, "payable_balance": after["total_balance"], "payable": after},
        )


def procurement_cockpit(date_from: str = "", date_to: str = "") -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        sql = "SELECT * FROM ext_qsfin_po WHERE 1=1"
        args: list[Any] = []
        if date_from:
            sql += " AND date>=?"
            args.append(date_from)
        if date_to:
            sql += " AND date<=?"
            args.append(date_to)
        sql += " ORDER BY date DESC, po_no DESC"
        pos = rows(conn, sql, args)
        today = date.today()
        in_transit = waiting = at_sl = overdue_n = 0
        payable_total = 0.0
        alerts: list[dict] = []
        for raw in pos:
            st = _po_status(conn, raw)
            po_no = raw["po_no"]
            rec_h, rec_kg, _ = _recv_totals(conn, po_no)
            sl_h = _sl_heads(conn, po_no)
            pay = _payable_of(conn, po_no)
            payable_total += pay["total_balance"]
            if st == "ORDERED":
                in_transit += int(raw["head_count"] or 0)
            if rec_h:
                waiting += max(rec_h - sl_h, 0)
            if st == "AT_SLAUGHTER":
                at_sl += sl_h
            try:
                due = datetime.strptime(raw["date"], "%Y-%m-%d").date() + timedelta(days=int(raw["credit_days"] or 0))
            except Exception:
                due = today
            if pay["total_balance"] > 0.004 and due < today:
                overdue_n += 1
                alerts.append({
                    "level": "danger", "kind": "应付超期", "doc_no": po_no,
                    "party": raw["supplier"], "amount": round(pay["total_balance"], 2),
                    "due_date": due.isoformat(),
                    "message": f"{raw['supplier']} 应付余额 ¥{pay['total_balance']:,.0f}，账期至 {due.isoformat()}",
                })
            for rv in rows(conn, "SELECT recv_no, weight_diff_rate FROM ext_qsfin_po_receive WHERE po_no=?", (po_no,)):
                diff = abs(float(rv["weight_diff_rate"] or 0))
                if diff > 0.03:
                    alerts.append({
                        "level": "danger" if diff > 0.06 else "warn",
                        "kind": "活重差异", "doc_no": po_no,
                        "party": raw["supplier"], "rate": round(float(rv["weight_diff_rate"] or 0), 4),
                        "message": f"{rv['recv_no']} 活重差异 {float(rv['weight_diff_rate']) * 100:.1f}%",
                    })
            if st in ("CUT_DONE", "FEE_CONFIRMED", "IN_STOCK", "SETTLED"):
                live = rec_kg or float(raw.get("live_weight_kg") or 0)
                carcass = float(conn.execute(
                    "SELECT COALESCE(SUM(carcass_kg),0) FROM ext_qsfin_sc_purchases WHERE po_no=?", (po_no,)
                ).fetchone()[0] or 0)
                if live > 0 and carcass / live < 0.62:
                    alerts.append({
                        "level": "warn", "kind": "屠宰率", "doc_no": po_no,
                        "party": raw["supplier"], "rate": round(carcass / live, 4),
                        "message": f"屠宰率 {carcass / live * 100:.1f}% 低于 62%",
                    })
        stock_kg = float(conn.execute("SELECT COALESCE(SUM(kg),0) FROM ext_qsfin_sc_cut_output").fetchone()[0] or 0)
        # 红灯每类最多 10 条，danger 优先
        yv = _yield_variance_data(conn, date_from, date_to)
        for row in yv.get("rows") or []:
            if row.get("level") not in ("orange", "red"):
                continue
            alerts.append({
                "level": "danger" if row["level"] == "red" else "warn",
                "kind": "出肉异常",
                "doc_no": row["batch_no"],
                "party": row.get("source_name") or "",
                "sub": row.get("slaughter_house_name") or "",
                "date": row.get("date") or "",
                "rate": round(float(row.get("var_rate") or 0), 4),
                "amount": round(float(row.get("amount_impact") or 0), 2),
                "message": (
                    f"{row['batch_no']} 综合出成 {float(row.get('actual_rate') or 0):.1%}，"
                    f"理论 {float((yv.get('std') or {}).get('std_rate') or 0):.1%}，"
                    f"差异 {float(row['var_kg']):+.1f}kg（{float(row['var_rate']):+.1%}）"
                    f"约 {float(row.get('amount_impact') or 0):+,.0f} 元"
                ),
            })
        grouped: dict[str, list[dict]] = {}
        for a in alerts:
            grouped.setdefault(a["kind"], []).append(a)
        alerts_out: list[dict] = []
        alert_groups: list[dict] = []
        for kind in ("出肉异常", "应付超期", "活重差异", "屠宰率"):
            items = grouped.get(kind) or []
            if not items:
                continue
            if kind == "出肉异常":
                # 同级别内差异越负（越亏）越靠前
                items.sort(key=lambda x: (0 if x["level"] == "danger" else 1, float(x.get("amount") or 0)))
            else:
                items.sort(key=lambda x: (0 if x["level"] == "danger" else 1, -float(x.get("amount") or 0)))
            n_d = sum(1 for x in items if x["level"] == "danger")
            n_w = len(items) - n_d
            alert_groups.append({
                "kind": kind,
                "count": len(items),
                "danger": n_d,
                "warn": n_w,
                "level": "danger" if n_d else "warn",
                "amount": round(sum(abs(float(x.get("amount") or 0)) for x in items if x["level"] == "danger"), 2),
                "items": items[:50],
            })
            alerts_out.extend(items[:10])
        alert_summary = {
            "total": len(alerts),
            "danger": sum(1 for a in alerts if a["level"] == "danger"),
            "warn": sum(1 for a in alerts if a["level"] != "danger"),
            "kinds": len(alert_groups),
        }
        start30 = (today - timedelta(days=30)).isoformat()
        mix_live = mix_freight = mix_proc = mix_other = mix_material = 0.0
        mix_heads = 0
        for raw in pos:
            if _po_is_material(raw):
                if raw["date"] >= start30:
                    mix_material += float(raw["amount"] or 0)
                continue
            rec_h, _, rec_amt = _recv_totals(conn, raw["po_no"])
            if not rec_h:
                continue
            rec_dates = [r["date"] for r in rows(conn, "SELECT date FROM ext_qsfin_po_receive WHERE po_no=?", (raw["po_no"],))]
            if rec_dates and max(rec_dates) < start30 and raw["date"] < start30:
                continue
            mix_live += rec_amt or float(raw["amount"] or 0)
            mix_freight += _payable_of(conn, raw["po_no"])["freight"]
            mix_proc += _payable_of(conn, raw["po_no"])["proc"]
            mix_other += _paid_sum(conn, raw["po_no"], ("OTHER",))
            mix_heads += rec_h
        mix_total = mix_live + mix_freight + mix_proc + mix_other
        kpis = {
            "in_transit_heads": in_transit,
            "waiting_slaughter_heads": waiting,
            "at_slaughter_heads": at_sl,
            "stock_kg": round(stock_kg, 2),
            "payable_total": round(payable_total, 2),
            "overdue_count": overdue_n,
        }
        cost_mix = {
            "live": round(mix_live, 2), "freight": round(mix_freight, 2),
            "proc": round(mix_proc, 2), "other": round(mix_other, 2),
            "material": round(mix_material, 2),
            "per_head_avg": round(mix_total / mix_heads, 2) if mix_heads else 0,
        }
        inv = _inventory_balance_data(conn)
        pipe = _pipeline_data(conn, date_from, date_to)
        payable = _payable_by_supplier_data(conn, date_to or today.isoformat())
        live_pos = [p for p in pos if not _po_is_material(p)]
        mat_pos = [p for p in pos if _po_is_material(p)]
        heads = sum(int(p["head_count"] or 0) for p in live_pos)
        purch_amt = 0.0
        for raw in live_pos:
            rec_h, _, rec_amt = _recv_totals(conn, raw["po_no"])
            purch_amt += rec_amt if rec_h else float(raw["amount"] or 0)
        purch_amt = round(purch_amt, 2)
        material_amt = round(sum(float(p["amount"] or 0) for p in mat_pos), 2)
        per_head = round(purch_amt / heads, 2) if heads else 0.0
        pt = payable.get("totals") or {}
        stock_kg = float((inv.get("totals") or {}).get("balance_kg") or 0)
        stock_amt = float((inv.get("totals") or {}).get("amount") or 0)
        overdue_amt = float(pt.get("overdue_amount") or 0)
        overdue_n = int(pt.get("overdue_count") or overdue_n)
        payable_bal = float(pt.get("balance") or payable_total)
        period = (date_from or "")[:7] or (date_to or "")[:7] or today.strftime("%Y-%m")
        hero = {
            "period": period, "heads": heads, "amount": purch_amt, "per_head": per_head,
            "material_amount": material_amt, "material_count": len(mat_pos),
            "payable": round(payable_bal, 2), "opening": float(pt.get("opening") or 0),
            "current_due": float(pt.get("current_due") or 0), "current_paid": float(pt.get("current_paid") or 0),
            "overdue_count": overdue_n, "overdue_amount": round(overdue_amt, 2), "stock_kg": round(stock_kg, 2),
        }
        kpis = {
            "purchase_amount": purch_amt, "material_amount": material_amt, "heads": heads, "per_head": per_head,
            "payable_balance": round(payable_bal, 2), "payable_opening": float(pt.get("opening") or 0),
            "payable_current_due": float(pt.get("current_due") or 0), "payable_paid": float(pt.get("current_paid") or 0),
            "overdue_count": overdue_n, "overdue_amount": round(overdue_amt, 2),
            "stock_kg": round(stock_kg, 2), "stock_amount": round(stock_amt, 2),
            "in_transit_heads": in_transit, "waiting_slaughter_heads": waiting, "at_slaughter_heads": at_sl,
            "payable_total": round(payable_bal, 2),
        }
        yv_cockpit = dict(yv)
        yv_cockpit["rows"] = (yv.get("rows") or [])[:50]
        return _ok(
            f"采购驾驶舱 · 本期 {heads} 头 · 应付 ¥{payable_bal:,.0f} · 超期 {overdue_n} 笔",
            {
                "hero": hero, "kpis": kpis, "pipeline": pipe, "payable": payable,
                "alerts": alerts_out, "alert_groups": alert_groups, "alert_summary": alert_summary,
                "cost_mix": cost_mix, "yield": yv_cockpit,
                "animals": _animal_list_data(conn, "", "", "")["counts"],
            },
        )


OPENING_SUPPLIER_TYPES = {"活牛养殖", "活牛批发", "牛肉批发", "屠宰分割"}
PIPE_NODES = [
    ("po", "买牛 PO", "po"),
    ("receive", "活牛验收", "po"),
    ("slaughter", "送宰", "po"),
    ("cut", "屠宰分割", "po"),
    ("fee", "加工费", "po"),
    ("stock", "入库", "supply"),
    ("settled", "结算", "po"),
]


def _po_node_flags(conn: sqlite3.Connection, po: dict) -> dict:
    """节点是否「走完」：以头数为准（该节点头数 ≥ 订单头数），而不是「有无一条记录」。
    这样 3 头的单只验收了 1 头时，在验收节点算「卡住 2 头」而不是已完成。"""
    no = po["po_no"]
    rec_h, rec_kg, rec_amt = _recv_totals(conn, no)
    prog = _po_progress(conn, po)
    heads = int(prog["ordered_heads"] or po.get("head_count") or 0)

    def _full(q: int) -> bool:
        return heads > 0 and q >= heads

    has_recv = _full(prog["received_heads"])
    has_sl = _full(prog["slaughtered_heads"])
    has_cut = _full(prog["cut_heads"])
    has_fee = _full(prog["fee_heads"])
    has_stock = _full(prog["stock_heads"])
    st = prog["status"]
    pay = _payable_of(conn, no)
    settled = st in ("SETTLED", "CLOSED") or (has_stock and pay["total_balance"] <= 0.004)
    amount = rec_amt if prog["received_heads"] else float(po.get("amount") or 0)
    return {
        "po": True, "receive": has_recv, "slaughter": has_sl, "cut": has_cut,
        "fee": has_fee, "stock": has_stock, "settled": settled,
        "heads": heads, "recv_heads": int(prog["received_heads"] or 0), "amount": amount, "status": st,
        "po_no": no, "date": po.get("date") or "", "supplier": po.get("supplier") or "",
        # 各节点还差多少头（用于「卡 N 头」的准确口径）
        "remain": {
            "receive": max(0, heads - int(prog["received_heads"] or 0)),
            "slaughter": max(0, heads - int(prog["slaughtered_heads"] or 0)),
            "cut": max(0, heads - int(prog["cut_heads"] or 0)),
            "fee": max(0, heads - int(prog["fee_heads"] or 0)),
            "stock": max(0, heads - int(prog["stock_heads"] or 0)),
            "settled": 0 if settled else heads,
        },
    }


def _pipeline_data(conn: sqlite3.Connection, date_from: str = "", date_to: str = "") -> dict:
    # 管线是「买牛 → 验收 → 送宰 → 分割 → 加工费 → 入库 → 结算」的活牛闭环，物料采购单不入户
    sql = "SELECT * FROM ext_qsfin_po WHERE COALESCE(po_type,'LIVE')='LIVE'"
    args: list[Any] = []
    if date_from:
        sql += " AND date>=?"
        args.append(date_from)
    if date_to:
        sql += " AND date<=?"
        args.append(date_to)
    pos = rows(conn, sql, args)
    flags = [_po_node_flags(conn, p) for p in pos]
    keys = [k for k, _, _ in PIPE_NODES]
    nodes = []
    hints = {
        "receive": "已下单未验收",
        "slaughter": "已验收未送宰",
        "cut": "已送宰未分割",
        "fee": "已分割未计加工费",
        "stock": "已分割未入库",
        "settled": "已入库未结算",
    }
    for i, (key, label, go) in enumerate(PIPE_NODES):
        done_fs = [f for f in flags if f[key]]
        if i == 0:
            stuck_fs = []
        else:
            prev = keys[i - 1]
            stuck_fs = [f for f in flags if f[prev] and not f[key]]
        heads_done = sum(f["recv_heads"] if key != "po" and f["recv_heads"] else f["heads"] for f in done_fs)
        heads_stuck = sum(int((f.get("remain") or {}).get(key) or f["heads"]) for f in stuck_fs)
        hint = ""
        if stuck_fs:
            hint = f"{heads_stuck} 头{hints.get(key, '卡住')} · {len(stuck_fs)} 批"
        def _brief(f: dict) -> dict:
            return {
                "po_no": f["po_no"], "date": f["date"], "supplier": f["supplier"],
                "heads": int(f["heads"] or 0), "recv_heads": int(f["recv_heads"] or 0),
                "amount": round(float(f["amount"] or 0), 2), "status": f["status"],
            }

        nodes.append({
            "key": key, "label": label, "go": go,
            "done": len(done_fs), "stuck": len(stuck_fs),
            "heads_done": heads_done, "heads_stuck": heads_stuck,
            "amount": round(sum(f["amount"] for f in done_fs), 2),
            "hint": hint,
            # 卡片抽屉明细：已进入该节点的 PO、卡在该节点的 PO（按日期倒序）
            "items_done": [_brief(f) for f in sorted(done_fs, key=lambda x: x["date"], reverse=True)],
            "items_stuck": [_brief(f) for f in sorted(stuck_fs, key=lambda x: x["date"], reverse=True)],
            "stuck_hint": hints.get(key, ""),
        })
    unlinked = int(conn.execute(
        "SELECT COUNT(*) FROM ext_qsfin_sc_purchases WHERE po_no='' OR po_no IS NULL"
    ).fetchone()[0] or 0)
    return {
        "nodes": nodes,
        "summary": {
            "total_po": len(pos),
            "total_heads": sum(int(p["head_count"] or 0) for p in pos),
            "amount": round(sum(float(p["amount"] or 0) for p in pos), 2),
        },
        "unlinked_batches": unlinked,
    }


def procurement_pipeline(date_from: str = "", date_to: str = "") -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        data = _pipeline_data(conn, date_from, date_to)
        return _ok(f"采购管线 · {data['summary']['total_po']} 张 PO", data)


def _inventory_balance_data(conn: sqlite3.Connection, warehouse: str = "", store_code: str = "", item: str = "") -> dict:
    in_rows = rows(conn, "SELECT cut item, COALESCE(SUM(kg),0) kg FROM ext_qsfin_sc_cut_output GROUP BY cut")
    # 边角料制丸即入库「手打牛肉丸」（meatball_kg），三配按此品项出库
    mb = float(conn.execute("SELECT COALESCE(SUM(meatball_kg),0) FROM ext_qsfin_sc_purchases").fetchone()[0] or 0)
    in_map = {r["item"]: float(r["kg"] or 0) for r in in_rows}
    if mb > 0:
        in_map["手打牛肉丸"] = in_map.get("手打牛肉丸", 0) + mb
    deliv_sql = "SELECT cut item, COALESCE(SUM(kg),0) kg FROM ext_qsfin_deliveries WHERE 1=1"
    dargs: list[Any] = []
    if store_code:
        deliv_sql += " AND store_code=?"
        dargs.append(store_code)
    deliv_sql += " GROUP BY cut"
    out_map = {r["item"]: float(r["kg"] or 0) for r in rows(conn, deliv_sql, dargs)}

    # 批次单位成本加权
    batches = rows(conn, "SELECT batch_no, total_cost, processing_fee, offcut_kg FROM ext_qsfin_sc_purchases")
    cost_num = cost_den = 0.0
    batch_cost: dict[str, float] = {}
    for b in batches:
        outs = rows(conn, "SELECT COALESCE(SUM(kg),0) kg FROM ext_qsfin_sc_cut_output WHERE batch_no=?", (b["batch_no"],))
        kg = float((outs[0]["kg"] if outs else 0) or 0) + float(b.get("offcut_kg") or 0)
        total = float(b.get("total_cost") or 0) + float(b.get("processing_fee") or 0)
        uc = (total / kg) if kg > 0 else 0.0
        batch_cost[b["batch_no"]] = uc
        cost_num += total
        cost_den += kg
    avg_cost = (cost_num / cost_den) if cost_den else 0.0

    items = sorted(set(in_map) | set(out_map))
    if item:
        items = [x for x in items if x == item]
    out_rows = []
    tot_kg = tot_amt = 0.0
    for name in items:
        inn = round(in_map.get(name, 0.0), 2)
        outv = round(out_map.get(name, 0.0), 2)
        bal = round(inn - outv, 2)
        if abs(bal) < 0.5:  # 演示/四舍五入尾差归零（<0.5kg）
            bal = 0.0
        amt = round(bal * avg_cost, 2)
        out_rows.append({
            "item": name, "in_kg": inn, "out_kg": outv, "balance_kg": bal,
            "unit_cost": round(avg_cost, 4), "amount": amt,
        })
        tot_kg += bal
        tot_amt += amt
    out_rows.sort(key=lambda r: -abs(r["balance_kg"]))
    latest = conn.execute("SELECT MAX(date) FROM ext_qsfin_sc_purchases").fetchone()[0] or ""
    return {
        "rows": out_rows,
        "by_item": {r["item"]: r for r in out_rows},
        "totals": {
            "balance_kg": round(tot_kg, 2), "amount": round(tot_amt, 2),
            "top": out_rows[:5],
        },
        "days": {"in_latest": latest, "note": "结存 = 分割出成 − 三配出库；不写 inventory_move"},
        "warehouse": warehouse or "总仓",
    }


def inventory_balance(warehouse: str = "", store_code: str = "", item: str = "") -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        data = _inventory_balance_data(conn, warehouse, store_code, item)
        t = data["totals"]
        return _ok(f"总仓结存 {t['balance_kg']:g} kg · 估值 ¥{t['amount']:,.0f}", data)


def opening_list() -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        types = tuple(OPENING_SUPPLIER_TYPES)
        ph = ",".join("?" * len(types))
        sups = rows(
            conn,
            f"SELECT code, name, supplier_type FROM ext_qsfin_suppliers WHERE supplier_type IN ({ph}) ORDER BY supplier_type, code",
            types,
        )
        opens = {r["supplier_code"]: r for r in rows(conn, "SELECT * FROM ext_qsfin_payable_opening")}
        out = []
        for s in sups:
            o = opens.get(s["code"]) or {}
            out.append({
                "supplier_code": s["code"], "supplier_name": s["name"], "supplier_type": s["supplier_type"],
                "opening_amount": float(o.get("opening_amount") or 0),
                "opening_date": o.get("opening_date") or "",
                "note": o.get("note") or "",
                "updated_at": o.get("updated_at") or "",
            })
        return _ok(f"{len(out)} 家可维护期初的供应商", {"rows": out})


def opening_upsert(supplier_code: str = "", opening_amount: Any = 0, opening_date: str = "", note: str = "") -> dict:
    supplier_code = (supplier_code or "").strip()
    if not supplier_code:
        return _err("请提供 supplier_code")
    amt = _f(opening_amount, 0)
    with write_connection() as conn:
        _ensure_seed(conn)
        sr = _supplier_row(conn, supplier_code)
        if not sr:
            return _err(f"未找到供应商：{supplier_code}", "not_found")
        if sr.get("supplier_type") not in OPENING_SUPPLIER_TYPES:
            return _err("期初应付仅可维护活牛养殖 / 活牛批发 / 牛肉批发 / 屠宰分割类供应商")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        od = (opening_date or "").strip()
        if od and not _is_ymd(od):
            return _err("opening_date 须为 YYYY-MM-DD")
        conn.execute(
            "INSERT INTO ext_qsfin_payable_opening(supplier_code,supplier_name,opening_amount,opening_date,note,updated_at) "
            "VALUES(?,?,?,?,?,?) ON CONFLICT(supplier_code) DO UPDATE SET supplier_name=excluded.supplier_name, "
            "opening_amount=excluded.opening_amount, opening_date=excluded.opening_date, note=excluded.note, updated_at=excluded.updated_at",
            (supplier_code, sr["name"], round(amt, 2), od, (note or "").strip(), now),
        )
        return _ok(
            f"已保存 {sr['name']} 期初应付 ¥{amt:,.0f}",
            {"supplier_code": supplier_code, "opening_amount": round(amt, 2)},
        )


def _payable_by_supplier_data(conn: sqlite3.Connection, as_of: str = "") -> dict:
    as_of = (as_of or "").strip() or date.today().isoformat()
    today = date.today()
    try:
        as_of_d = datetime.strptime(as_of, "%Y-%m-%d").date()
    except Exception:
        as_of_d = today
        as_of = today.isoformat()
    pos = rows(conn, "SELECT * FROM ext_qsfin_po WHERE date<=?", (as_of,))
    opens = {r["supplier_code"]: r for r in rows(conn, "SELECT * FROM ext_qsfin_payable_opening")}
    by: dict[str, dict] = {}

    def _slot(code: str, name: str, typ: str) -> dict:
        if code not in by:
            op = opens.get(code) or {}
            by[code] = {
                "supplier_code": code, "supplier_name": name or (op.get("supplier_name") or code),
                "supplier_type": typ, "opening": float(op.get("opening_amount") or 0),
                "current_due": 0.0, "current_paid": 0.0, "balance": 0.0,
                "overdue_amount": 0.0, "oldest_due": "", "po_count": 0,
                "aging": {"not_due": 0.0, "d1_30": 0.0, "d31_60": 0.0, "d60_plus": 0.0},
            }
        return by[code]

    for po in pos:
        code = po.get("supplier_code") or ""
        sr = _supplier_row(conn, code) if code else None
        slot = _slot(code or po.get("supplier") or "?", po.get("supplier") or "", (sr or {}).get("supplier_type") or "")
        pay = _payable_of(conn, po["po_no"])
        slot["current_due"] += float(pay.get("total_due") or pay.get("due") or 0)
        slot["current_paid"] += float(pay.get("paid") or 0)
        slot["po_count"] += 1
        try:
            due_d = datetime.strptime(po["date"], "%Y-%m-%d").date() + timedelta(days=int(po.get("credit_days") or 0))
        except Exception:
            due_d = as_of_d
        bal = float(pay["total_balance"] or 0)
        if bal > 0.004:
            if due_d >= today:
                slot["aging"]["not_due"] += bal
            else:
                days_od = (today - due_d).days
                if days_od <= 30:
                    slot["aging"]["d1_30"] += bal
                elif days_od <= 60:
                    slot["aging"]["d31_60"] += bal
                else:
                    slot["aging"]["d60_plus"] += bal
        if bal > 0.004 and due_d < today:
            slot["overdue_amount"] += bal
            od = due_d.isoformat()
            if not slot["oldest_due"] or od < slot["oldest_due"]:
                slot["oldest_due"] = od

    for code, op in opens.items():
        if code not in by:
            sr = _supplier_row(conn, code) or {}
            _slot(code, sr.get("name") or op.get("supplier_name") or code, sr.get("supplier_type") or "")

    rows_out = []
    totals = {"opening": 0.0, "current_due": 0.0, "current_paid": 0.0, "balance": 0.0, "overdue_amount": 0.0, "overdue_count": 0}
    overdue_count = 0
    for slot in by.values():
        slot["current_due"] = round(slot["current_due"], 2)
        slot["current_paid"] = round(slot["current_paid"], 2)
        slot["opening"] = round(slot["opening"], 2)
        slot["balance"] = round(slot["opening"] + slot["current_due"] - slot["current_paid"], 2)
        slot["overdue_amount"] = round(slot["overdue_amount"], 2)
        slot["aging"] = {k: round(float(slot["aging"].get(k) or 0), 2) for k in ("not_due", "d1_30", "d31_60", "d60_plus")}
        rows_out.append(slot)
        totals["opening"] += slot["opening"]
        totals["current_due"] += slot["current_due"]
        totals["current_paid"] += slot["current_paid"]
        totals["balance"] += slot["balance"]
        totals["overdue_amount"] += slot["overdue_amount"]
        if slot["overdue_amount"] > 0.004:
            overdue_count += 1
    # 超期笔数按 PO 计更贴近首页「超期 N 笔」
    po_overdue = 0
    for po in pos:
        pay = _payable_of(conn, po["po_no"])
        try:
            due_d = datetime.strptime(po["date"], "%Y-%m-%d").date() + timedelta(days=int(po.get("credit_days") or 0))
        except Exception:
            continue
        if pay["total_balance"] > 0.004 and due_d < today:
            po_overdue += 1
    totals = {k: round(v, 2) if isinstance(v, float) else v for k, v in totals.items()}
    totals["overdue_count"] = po_overdue
    aging_tot = {"not_due": 0.0, "d1_30": 0.0, "d31_60": 0.0, "d60_plus": 0.0}
    for slot in rows_out:
        for k in aging_tot:
            aging_tot[k] += float((slot.get("aging") or {}).get(k) or 0)
    totals["aging"] = {k: round(v, 2) for k, v in aging_tot.items()}
    rows_out.sort(key=lambda r: -r["balance"])
    return {"rows": rows_out, "totals": totals, "as_of": as_of}


def payable_by_supplier(as_of: str = "") -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        data = _payable_by_supplier_data(conn, as_of)
        t = data["totals"]
        return _ok(f"应付余额 ¥{t['balance']:,.0f} · 期初 ¥{t['opening']:,.0f}", data)


YIELD_OFFCUT = "碎肉/边角料"
YIELD_LEVEL_LABEL = {"green": "正常", "yellow": "关注", "orange": "预警", "red": "异常"}
YIELD_LEVEL_RANK = {"red": 0, "orange": 1, "yellow": 2, "green": 3}


def _yield_thresholds(conn: sqlite3.Connection) -> dict:
    pm = {r["key"]: float(r["value"] or 0) for r in rows(conn, "SELECT key, value FROM ext_qsfin_params")}
    return {
        "green": float(pm.get("yield_var_green", 0.015)),
        "yellow": float(pm.get("yield_var_yellow", 0.03)),
        "red": float(pm.get("yield_var_red", 0.05)),
        "min_kg": float(pm.get("yield_var_min_kg", 0.5)),
    }


def _yield_level(var_kg: float, var_rate: float, th: dict) -> str:
    a = abs(float(var_kg or 0))
    r = abs(float(var_rate or 0))
    if a < float(th.get("min_kg") or 0):
        return "green"
    if r <= float(th.get("green") or 0):
        return "green"
    if r <= float(th.get("yellow") or 0):
        return "yellow"
    if r <= float(th.get("red") or 0):
        return "orange"
    return "red"


def _yield_direction(var_kg: float, level: str) -> str:
    if level == "green":
        return ""
    return "少出" if float(var_kg or 0) < 0 else "多出"


COST_ALLOC_METHODS = {
    1: ("coef", "系数法（经验系数 exp_coef，默认）"),
    2: ("rel", "售价法（按部位售价 price_menu 分摊）"),
    3: ("avg", "均摊法（按出成 kg 平均分摊）"),
}


def _yield_std(conn: sqlite3.Connection) -> tuple[dict, list[dict], dict]:
    """标准口径 + 三种成本分摊下的部位单位成本（元/kg）。
    分摊方法由集团参数 cost_alloc_method 决定：1 系数法 / 2 售价法 / 3 均摊法。
    系数法：部位单位成本 = 可分摊成本 ÷ Σ(cow_kg×exp_coef) × exp_coef。"""
    _meta, pm, _ch, cuts = _load_core(conn)
    cow_w = float(pm.get("cow_weight_kg") or 65) or 65.0
    meat_cuts = [c for c in cuts if c.get("name") != YIELD_OFFCUT and float(c.get("cow_kg") or 0) > 0]
    std_cut = sum(float(c.get("cow_kg") or 0) for c in meat_cuts)
    std_rate = std_cut / cow_w if cow_w else 0.0
    offcuts = rows(conn, "SELECT * FROM ext_qsfin_offcuts ORDER BY sort")
    wc = compute.whole_cow(pm, cuts, offcuts)
    wrows = wc.get("rows") or []
    rel_map = {r["name"]: float(r.get("unit_cost_rel") or 0) for r in wrows}
    coef_map_u = {r["name"]: float(r.get("unit_cost_coef") or 0) for r in wrows}
    coef_of = {r["name"]: float(r.get("exp_coef") or 0) for r in wrows}
    avg_u = (float(wc.get("allocable") or 0) / float(wc.get("parts_kg") or 0)) if wc.get("parts_kg") else 0.0
    avg_map = {k: avg_u for k in rel_map}
    try:
        method_no = int(float(pm.get("cost_alloc_method") or 1))
    except Exception:
        method_no = 1
    if method_no not in COST_ALLOC_METHODS:
        method_no = 1
    method_key, method_label = COST_ALLOC_METHODS[method_no]
    cost_map = {"coef": coef_map_u, "rel": rel_map, "avg": avg_map}[method_key]
    std = {"cow_weight_kg": cow_w, "std_cut_kg": round(std_cut, 2), "std_rate": round(std_rate, 4),
           "cost_method": method_no, "cost_method_key": method_key, "cost_method_label": method_label,
           "unit_cost_coef": coef_map_u, "unit_cost_rel": rel_map, "unit_cost_avg": round(avg_u, 2)}
    return std, meat_cuts, cost_map


def _yield_batch_row(batch: dict, cuts_out: dict, meat_cuts: list[dict], std: dict, cost_map: dict, th: dict,
                     heads: int = 1) -> tuple[dict, list[dict]]:
    carcass = float(batch.get("carcass_kg") or 0)
    cow_w = float(std["cow_weight_kg"] or 65) or 65.0
    theory = carcass * float(std["std_rate"] or 0)
    actual = 0.0
    amount = 0.0
    cut_rows = []
    for c in meat_cuts:
        name = c["name"]
        std_cut_rate = (float(c.get("cow_kg") or 0) / cow_w) if cow_w else 0.0   # 标准出肉率（占胴体）
        theory_cut = carcass * std_cut_rate
        actual_cut = float(cuts_out.get(name) or 0)
        act_cut_rate = (actual_cut / carcass) if carcass else 0.0                # 实际出肉率（占胴体）
        var_cut = actual_cut - theory_cut
        rate_cut = (var_cut / theory_cut) if theory_cut else 0.0
        lvl = _yield_level(var_cut, rate_cut, th)
        uc = float(cost_map.get(name) or 0)
        impact = var_cut * uc
        actual += actual_cut
        amount += impact
        cut_rows.append({
            "cut": name, "theory_kg": round(theory_cut, 2), "actual_kg": round(actual_cut, 2),
            "theory_rate": round(std_cut_rate, 4), "actual_rate": round(act_cut_rate, 4),
            "rate_gap_pp": round((act_cut_rate - std_cut_rate) * 100, 2),
            "var_kg": round(var_cut, 2), "var_rate": round(rate_cut, 4),
            "level": lvl, "level_label": YIELD_LEVEL_LABEL[lvl],
            "exp_coef": round(float(c.get("exp_coef") or 0), 2),
            "unit_cost": round(uc, 2),
            "theory_cost": round(theory_cut * uc, 2), "actual_cost": round(actual_cut * uc, 2),
            "amount_impact": round(impact, 2),
        })
    var_kg = actual - theory
    var_rate = (var_kg / theory) if theory else 0.0
    level = _yield_level(var_kg, var_rate, th)
    actual_rate = (actual / carcass) if carcass else 0.0
    theory_rate = float(std["std_rate"] or 0)
    # ---- 成本口径：一头牛买进来多少钱、摊到每 kg 实际出成是多少 ----
    n_heads = max(1, int(heads or 1))
    unit_price = float(batch.get("unit_price") or 0)
    purchase_cost = float(batch.get("total_cost") or 0) or carcass * unit_price
    proc_fee = float(batch.get("processing_fee") or 0)
    total_cost = purchase_cost + proc_fee
    cost_per_head = total_cost / n_heads
    cost_per_kg_carcass = (total_cost / carcass) if carcass else 0.0
    cost_per_kg_actual = (total_cost / actual) if actual else 0.0
    cost_per_kg_theory = (total_cost / theory) if theory else 0.0
    row = {
        "batch_no": batch["batch_no"], "date": batch.get("date") or "",
        "supplier": batch.get("supplier") or "", "supplier_code": batch.get("supplier_code") or "",
        "po_no": batch.get("po_no") or "", "carcass_kg": round(carcass, 2),
        "heads": n_heads, "carcass_per_head": round(carcass / n_heads, 2),
        "theory_kg": round(theory, 2), "actual_kg": round(actual, 2),
        "theory_rate": round(theory_rate, 4), "actual_rate": round(actual_rate, 4),
        "rate_gap_pp": round((actual_rate - theory_rate) * 100, 2),
        "var_kg": round(var_kg, 2), "var_rate": round(var_rate, 4),
        "level": level, "level_label": YIELD_LEVEL_LABEL[level],
        "direction": _yield_direction(var_kg, level),
        "amount_impact": round(amount, 2),
        # 成本金额（单头口径 + 每 kg 口径）
        "unit_price": round(unit_price, 2),
        "purchase_cost": round(purchase_cost, 2),
        "processing_fee": round(proc_fee, 2),
        "total_cost": round(total_cost, 2),
        "cost_per_head": round(cost_per_head, 2),
        "cost_per_kg_carcass": round(cost_per_kg_carcass, 2),
        "cost_per_kg_actual": round(cost_per_kg_actual, 2),
        "cost_per_kg_theory": round(cost_per_kg_theory, 2),
        "cost_gap_per_kg": round(cost_per_kg_actual - cost_per_kg_theory, 2),
        "offcut_kg": float(batch.get("offcut_kg") or 0),
        # 非绿灯部位名（用于「部位汇总行 → 批次明细」联动筛选）
        "cuts_bad": [cr["cut"] for cr in cut_rows if cr["level"] != "green"],
    }
    cut_rows.sort(key=lambda x: x["var_kg"])
    return row, cut_rows


def _yield_heads_map(conn: sqlite3.Connection) -> dict[str, int]:
    """每批牛只数：挂 PO 的按「送宰单头数 → 该单名下批次」分摊（见 _batch_heads_map），
    未挂 PO 的批次按 1 头。修正了旧口径「整张 PO 头数在全部批次间均摊」——
    那样 3 头的单只切了 1 批时，会把 3 头都压在 1 个批次上，单头成本被摊成 1/3。"""
    out: dict[str, int] = {}
    by_po: dict[str, list[str]] = {}
    for r in rows(conn, "SELECT batch_no, po_no FROM ext_qsfin_sc_purchases ORDER BY batch_no"):
        no = r.get("po_no") or ""
        out[r["batch_no"]] = 1
        if no:
            by_po.setdefault(no, []).append(r["batch_no"])
    for no, blist in by_po.items():
        m = _batch_heads_map(conn, no)
        for bno in blist:
            out[bno] = max(1, int(m.get(bno) or 1))
    return out


YIELD_CHANNEL = {"活牛养殖": "活牛养殖直采", "活牛批发": "活牛批发", "牛肉批发": "牛肉批发"}


def _yield_attr_maps(conn: sqlite3.Connection) -> tuple[dict, dict, dict]:
    po_map = {r["po_no"]: r for r in rows(conn, "SELECT po_no, supplier_code, supplier FROM ext_qsfin_po")}
    sl_map = {r["slaughter_no"]: r.get("slaughter_house_code") or "" for r in rows(conn, "SELECT slaughter_no, slaughter_house_code FROM ext_qsfin_slaughter_order")}
    sup_map = {r["code"]: r for r in rows(conn, "SELECT code, name, supplier_type FROM ext_qsfin_suppliers")}
    return po_map, sl_map, sup_map


def _yield_attr(batch: dict, po_map: dict, sl_map: dict, sup_map: dict) -> dict:
    po = po_map.get(batch.get("po_no") or "") or {}
    source_code = (po.get("supplier_code") or "") or (batch.get("source_code") or "")
    src = sup_map.get(source_code) or {}
    source_name = src.get("name") or po.get("supplier") or batch.get("source_name") or "未归属"
    source_type = src.get("supplier_type") or "未归属"
    channel = YIELD_CHANNEL.get(source_type, "未归属")
    sh = ""
    sl_no = batch.get("slaughter_no") or ""
    if sl_no and sl_map.get(sl_no):
        sh = sl_map[sl_no]
    if not sh:
        sh = batch.get("slaughter_house_code") or ""
    if not sh:
        sc = batch.get("supplier_code") or ""
        if (sup_map.get(sc) or {}).get("supplier_type") == "屠宰分割":
            sh = sc
    sh_name = (sup_map.get(sh) or {}).get("name") or "未指定"
    return {
        "source_code": source_code, "source_name": source_name, "source_type": source_type,
        "channel": channel, "slaughter_house_code": sh, "slaughter_house_name": sh_name,
    }


def _yield_group(all_rows: list[dict], key_fn, th: dict, extra_fn=None) -> list[dict]:
    groups: dict[str, dict] = {}
    for r in all_rows:
        key = key_fn(r) or "未归属"
        g = groups.get(key)
        if not g:
            extra = extra_fn(r) if extra_fn else {}
            g = {
                "key": key, "name": extra.get("name") or key, "type": extra.get("type") or "",
                "channel": extra.get("channel") or "",
                "batches": 0, "heads": 0, "carcass_kg": 0.0, "theory_kg": 0.0, "actual_kg": 0.0,
                "amount_impact": 0.0, "total_cost": 0.0,
                "counts": {"green": 0, "yellow": 0, "orange": 0, "red": 0},
            }
            groups[key] = g
        g["batches"] += 1
        g["heads"] += int(r.get("heads") or 1)
        g["carcass_kg"] += float(r.get("carcass_kg") or 0)
        g["theory_kg"] += float(r.get("theory_kg") or 0)
        g["actual_kg"] += float(r.get("actual_kg") or 0)
        g["amount_impact"] += float(r.get("amount_impact") or 0)
        g["total_cost"] += float(r.get("total_cost") or 0)
        lvl = r.get("level") or "green"
        g["counts"][lvl] = g["counts"].get(lvl, 0) + 1
    out = []
    for g in groups.values():
        theory = g["theory_kg"]
        actual = g["actual_kg"]
        var_kg = actual - theory
        var_rate = (var_kg / theory) if theory else 0.0
        level = _yield_level(var_kg, var_rate, th)
        out.append({
            "key": g["key"], "name": g["name"], "type": g["type"], "channel": g["channel"],
            "batches": g["batches"], "heads": g["heads"], "carcass_kg": round(g["carcass_kg"], 2),
            "theory_kg": round(theory, 2), "actual_kg": round(actual, 2),
            "var_kg": round(var_kg, 2), "var_rate": round(var_rate, 4),
            "level": level, "level_label": YIELD_LEVEL_LABEL[level],
            "amount_impact": round(g["amount_impact"], 2), "counts": g["counts"],
            "total_cost": round(g["total_cost"], 2),
            "cost_per_head": round(g["total_cost"] / g["heads"], 2) if g["heads"] else 0.0,
            "cost_per_kg_actual": round(g["total_cost"] / actual, 2) if actual else 0.0,
        })
    out.sort(key=lambda x: x["amount_impact"])
    return out


def _yield_variance_data(conn: sqlite3.Connection, date_from: str = "", date_to: str = "",
                         level: str = "", batch_no: str = "") -> dict:
    th = _yield_thresholds(conn)
    std, meat_cuts, cost_map = _yield_std(conn)
    sql = "SELECT * FROM ext_qsfin_sc_purchases WHERE 1=1"
    args: list[Any] = []
    if date_from:
        sql += " AND date>=?"
        args.append(date_from)
    if date_to:
        sql += " AND date<=?"
        args.append(date_to)
    if batch_no:
        sql += " AND batch_no=?"
        args.append(batch_no)
    batches = rows(conn, sql, args)
    out_rows = rows(conn, "SELECT batch_no, cut, kg FROM ext_qsfin_sc_cut_output")
    by_batch: dict[str, dict[str, float]] = {}
    for r in out_rows:
        by_batch.setdefault(r["batch_no"], {})[r["cut"]] = float(r["kg"] or 0)

    po_map, sl_map, sup_map = _yield_attr_maps(conn)
    heads_map = _yield_heads_map(conn)
    all_rows = []
    cut_acc: dict[str, dict] = {c["name"]: {"theory": 0.0, "actual": 0.0, "impact": 0.0} for c in meat_cuts}
    for b in batches:
        row, cut_rows = _yield_batch_row(b, by_batch.get(b["batch_no"]) or {}, meat_cuts, std, cost_map, th,
                                         heads_map.get(b["batch_no"], 1))
        row.update(_yield_attr(b, po_map, sl_map, sup_map))
        all_rows.append(row)
        for cr in cut_rows:
            acc = cut_acc[cr["cut"]]
            acc["theory"] += cr["theory_kg"]
            acc["actual"] += cr["actual_kg"]
            acc["impact"] += cr["amount_impact"]

    level = (level or "").strip().lower()
    filtered = [r for r in all_rows if (not level or r["level"] == level)]
    filtered.sort(key=lambda r: (YIELD_LEVEL_RANK.get(r["level"], 9), -abs(r["var_kg"])))
    counts = {"green": 0, "yellow": 0, "orange": 0, "red": 0}
    for r in all_rows:
        counts[r["level"]] = counts.get(r["level"], 0) + 1
    theory_kg = sum(r["theory_kg"] for r in all_rows)
    actual_kg = sum(r["actual_kg"] for r in all_rows)
    carcass_kg = sum(r["carcass_kg"] for r in all_rows)
    heads_total = sum(int(r.get("heads") or 1) for r in all_rows)
    var_kg = actual_kg - theory_kg
    var_rate = (var_kg / theory_kg) if theory_kg else 0.0
    actual_rate = (actual_kg / carcass_kg) if carcass_kg else 0.0
    amount_impact = sum(r["amount_impact"] for r in all_rows)
    worst = sorted(all_rows, key=lambda r: r["var_kg"])[:5]
    cut_summary = []
    for c in meat_cuts:
        acc = cut_acc[c["name"]]
        t, a = acc["theory"], acc["actual"]
        vk = a - t
        vr = (vk / t) if t else 0.0
        lvl = _yield_level(vk, vr, th)
        std_cut_rate = (float(c.get("cow_kg") or 0) / float(std["cow_weight_kg"] or 65)) if std["cow_weight_kg"] else 0.0
        act_cut_rate = (a / carcass_kg) if carcass_kg else 0.0
        uc = float(cost_map.get(c["name"]) or 0)
        cut_summary.append({
            "cut": c["name"], "theory_kg": round(t, 2), "actual_kg": round(a, 2),
            "theory_rate": round(std_cut_rate, 4), "actual_rate": round(act_cut_rate, 4),
            "rate_gap_pp": round((act_cut_rate - std_cut_rate) * 100, 2),
            "var_kg": round(vk, 2), "var_rate": round(vr, 4),
            "level": lvl, "level_label": YIELD_LEVEL_LABEL[lvl],
            "exp_coef": round(float(c.get("exp_coef") or 0), 2),
            "unit_cost": round(uc, 2),
            "theory_cost": round(t * uc, 2), "actual_cost": round(a * uc, 2),
            "amount_impact": round(acc["impact"], 2),
        })
    cut_summary.sort(key=lambda x: x["amount_impact"])
    sum_purchase = sum(float(r.get("purchase_cost") or 0) for r in all_rows)
    sum_proc = sum(float(r.get("processing_fee") or 0) for r in all_rows)
    sum_cost = sum(float(r.get("total_cost") or 0) for r in all_rows)
    summary = {
        "batches": len(all_rows), "heads": heads_total, "carcass_kg": round(carcass_kg, 2),
        "carcass_per_head": round(carcass_kg / heads_total, 2) if heads_total else 0.0,
        "theory_kg": round(theory_kg, 2), "actual_kg": round(actual_kg, 2),
        "var_kg": round(var_kg, 2), "var_rate": round(var_rate, 4),
        "std_rate": std["std_rate"], "actual_rate": round(actual_rate, 4),
        "rate_gap_pp": round((actual_rate - float(std["std_rate"])) * 100, 1),
        "amount_impact": round(amount_impact, 2),
        # 成本合计与单头/每 kg 口径
        "purchase_cost": round(sum_purchase, 2),
        "processing_fee": round(sum_proc, 2),
        "total_cost": round(sum_cost, 2),
        "cost_per_head": round(sum_cost / heads_total, 2) if heads_total else 0.0,
        "cost_per_kg_actual": round(sum_cost / actual_kg, 2) if actual_kg else 0.0,
        "cost_per_kg_theory": round(sum_cost / theory_kg, 2) if theory_kg else 0.0,
        "counts": counts,
        "cost_method": std["cost_method"], "cost_method_key": std["cost_method_key"],
        "cost_method_label": std["cost_method_label"], "unit_cost_avg": std["unit_cost_avg"],
        "worst": [{k: w[k] for k in ("batch_no", "date", "var_kg", "var_rate", "level", "amount_impact")} for w in worst],
    }
    by_source = _yield_group(
        all_rows, lambda r: r.get("source_code") or "未归属", th,
        lambda r: {"name": r.get("source_name") or "未归属", "type": r.get("source_type") or "", "channel": r.get("channel") or ""},
    )
    by_channel = _yield_group(
        all_rows, lambda r: r.get("channel") or "未归属", th,
        lambda r: {"name": r.get("channel") or "未归属", "type": "", "channel": r.get("channel") or "未归属"},
    )
    by_slaughter = _yield_group(
        all_rows, lambda r: r.get("slaughter_house_code") or "未指定", th,
        lambda r: {"name": r.get("slaughter_house_name") or "未指定", "type": "屠宰分割", "channel": ""},
    )
    worst_src = by_source[0] if by_source else None
    summary["by_source_worst"] = (
        {"name": worst_src["name"], "var_rate": worst_src["var_rate"], "level": worst_src["level"]}
        if worst_src else None
    )
    return {
        "thresholds": th, "std": std, "summary": summary,
        "rows": filtered[:300], "rows_total": len(filtered),
        "cut_summary": cut_summary,
        "by_source": by_source, "by_channel": by_channel, "by_slaughter": by_slaughter,
        "cost_alloc_methods": [{"no": k, "key": v[0], "label": v[1]} for k, v in COST_ALLOC_METHODS.items()],
    }


def yield_variance(date_from: str = "", date_to: str = "", level: str = "", batch_no: str = "") -> dict:
    with write_connection() as conn:
        _ensure_seed(conn)
        data = _yield_variance_data(conn, date_from, date_to, level, batch_no)
        s = data["summary"]
        c = s["counts"]
        text = (
            f"出肉量差异 · {s['batches']} 批 · 差异 {s['var_kg']:+.1f}kg（{s['var_rate']:+.1%}）"
            f" · 红 {c.get('red', 0)} / 橙 {c.get('orange', 0)} · 金额影响 {s['amount_impact']:+,.0f} 元"
        )
        return _ok(text, data)


def yield_variance_detail(batch_no: str = "") -> dict:
    batch_no = (batch_no or "").strip()
    if not batch_no:
        return _err("请提供 batch_no")
    with write_connection() as conn:
        _ensure_seed(conn)
        b = conn.execute("SELECT * FROM ext_qsfin_sc_purchases WHERE batch_no=?", (batch_no,)).fetchone()
        if not b:
            return _err(f"未找到批次：{batch_no}", "not_found")
        th = _yield_thresholds(conn)
        std, meat_cuts, cost_map = _yield_std(conn)
        cuts_out = {r["cut"]: float(r["kg"] or 0) for r in rows(conn, "SELECT cut, kg FROM ext_qsfin_sc_cut_output WHERE batch_no=?", (batch_no,))}
        row, cut_rows = _yield_batch_row(dict(b), cuts_out, meat_cuts, std, cost_map, th,
                                         _yield_heads_map(conn).get(batch_no, 1))
        po_map, sl_map, sup_map = _yield_attr_maps(conn)
        attr = _yield_attr(dict(b), po_map, sl_map, sup_map)
        row.update(attr)
        carcass = float(b["carcass_kg"] or 0)
        cow_w = float(std["cow_weight_kg"] or 65) or 65.0
        off_std = 4.2 * carcass / cow_w
        off_row = conn.execute("SELECT cow_kg FROM ext_qsfin_cuts WHERE name=?", (YIELD_OFFCUT,)).fetchone()
        if off_row:
            off_std = float(off_row[0] or 4.2) * carcass / cow_w
        off_act = float(b["offcut_kg"] or 0)
        byproduct = {"std_kg": round(off_std, 2), "actual_kg": round(off_act, 2), "var_kg": round(off_act - off_std, 2)}
        text = (
            f"{batch_no} · 理论 {row['theory_kg']}kg / 实际 {row['actual_kg']}kg · "
            f"差异 {row['var_kg']:+.2f}kg（{row['var_rate']:+.1%}）· {row['level_label']}"
        )
        return _ok(text, {"batch": row, "cuts": cut_rows, "byproduct": byproduct, "thresholds": th, "std": std, "attribution": attr})
