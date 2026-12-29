"""供应链 + 多门店 + 门店日报演示数据。

业务链路：统一采购整牛 → 屠宰场分割 → 按部位出肉、边角料制丸 → 每日早/午/晚三配 → 门店内部结算。
日维度：采购批次（含分割出成）、配送明细（按门店×时段×部位）、门店日报（营业额/客流）。
"""
from __future__ import annotations

import random
import sqlite3
from datetime import date, datetime, timedelta

# code, name, region, seats, open_date, status, manager, rent, labor, other_fixed,
# area_m2, address, decoration, deposit, tables, sort
STORES = [
    ("LA01", "泉市鲜活牛肉店·临安店", "临安", 80, "2025-05-01", "营业中", "陈店长", 45000, 90000, 25000,
     320, "杭州市临安区共富广场 2F-08", 580000, 90000, 17, 1),
    ("YQ01", "泉市鲜活牛肉店·余杭店", "余杭", 72, "2025-11-18", "营业中", "李店长", 38000, 82000, 22000,
     280, "杭州市余杭区文一西路万达广场 3F-12", 460000, 76000, 15, 2),
    ("XS01", "泉市鲜活牛肉店·萧山店", "萧山", 88, "2026-08-08", "营业中", "周店长", 52000, 96000, 26000,
     360, "杭州市萧山区万象汇 4F-05", 720000, 104000, 19, 3),
    ("BJ01", "泉市鲜活牛肉店·滨江店", "滨江", 60, "2026-11-20", "爬坡中", "王店长", 32000, 70000, 20000,
     240, "杭州市滨江区龙湖天街 5F-03", 430000, 64000, 12, 4),
]

STORE_SHARE = {"LA01": 0.34, "YQ01": 0.28, "XS01": 0.26, "BJ01": 0.12}
STORE_RAMP = {"LA01": 1.0, "YQ01": 1.0, "XS01": 1.0, "BJ01": 0.62}  # 爬坡中门店的营业系数
SLOTS = [("早", 0.40), ("午", 0.35), ("晚", 0.25)]
MEATBALL = "手打牛肉丸"
SLOT_NAMES = [s[0] for s in SLOTS]

TURNOVER = 2.5
AVG_TICKET = 105.0



# 供应商主数据（全部类型，供采购/主数据对接）：code, name, type, main_items, contact, phone, address,
# settlement, credit_days, invoice_type, tax_rate, tax_no, bank_account, contract_no, contract_start, contract_end,
# status, rating, owner, first_deal_date, note
SUPPLIERS = [
    ("S001", "临安屠宰场", "屠宰分割", "活牛代宰、胴体分割、检疫票与屠宰单、部位出成", "周师傅", "0571-6382 1101",
     "杭州市临安区锦城街道屠宰路 18 号", "月结", 15, "农产品收购发票", 0.0, "91330185MA2H0SLZ01", "临安农商行 2010 0088 5566",
     "HT-SLZ-2026-01", "2026-01-01", "2027-12-31", "合作中", "A", "采购-王经理", "2025-05-01", "整牛采购主供应商：含屠宰加工，按胴体重结算"),
    ("S002", "内蒙古草原牛业（杭州）批发行", "牛肉批发", "牛腩、牛肚、牛百叶、冻品牛副产品", "包经理", "138 5710 2200",
     "杭州市余杭区勾庄农副产品物流中心 B 区 12 档", "现结", 0, "增值税专用发票", 0.09, "91330110MA2B0CFY02", "工商银行 1202 0245 0990 0031",
     "HT-CF-2026-03", "2026-03-01", "2027-02-28", "合作中", "B", "采购-王经理", "2025-08-15", "临时补货/边角品补充渠道，价格随行就市"),
    ("S003", "临安山货蔬菜配送有限公司", "蔬菜配送", "生菜、娃娃菜、金针菇、玉米、白萝卜、香菜葱蒜", "钱大姐", "0571-6382 3300",
     "杭州市临安区玲珑街道农产品配送中心 3 号库", "周结", 7, "增值税普通发票", 0.09, "91330185MA2H0VEG03", "杭州银行 3300 0212 5588 0099",
     "HT-VEG-2026-02", "2026-02-01", "2026-12-31", "合作中", "A", "后厨-李主厨", "2025-05-01", "每日 06:00 前到货，按当日价目表结算"),
    ("S004", "杭州丸滑食品有限公司", "丸滑豆制品", "手打牛肉丸代工、豆皮、腐竹、冻品丸滑", "沈经理", "137 5712 4400",
     "杭州市萧山区新街街道食品工业园 4 栋", "月结", 30, "增值税专用发票", 0.13, "91330109MA2D0WHS04", "建设银行 3300 1688 2200 0411",
     "HT-WH-2026-04", "2026-04-01", "2027-03-31", "合作中", "B", "后厨-李主厨", "2025-06-01", "淡季代工，旺季由自有后厨自制"),
    ("S005", "临安众诚酒水饮料商贸", "酒水饮料", "啤酒、白酒、酸梅汤、矿泉水、饮料", "陈老板", "139 5811 5500",
     "杭州市临安区锦城街道商贸城 A 区 6 号", "月结", 30, "增值税专用发票", 0.13, "91330185MA2H0JIU05", "临安农商行 2010 0022 7700 0355",
     "HT-JS-2026-05", "2026-01-01", "2026-12-31", "合作中", "B", "店长-陈店长", "2025-05-01", "含酒水退瓶押金，过期可换不退"),
    ("S006", "杭州恒信包装制品厂", "包材耗材", "餐盒、打包袋、一次性餐具、封签、保鲜膜、手套", "吴经理", "135 6711 6600",
     "杭州市余杭区良渚街道包装工业园 9 号", "月结", 30, "增值税专用发票", 0.13, "91330110MA2B0BZP06", "农业银行 1900 0355 6600 0777",
     "HT-BC-2026-06", "2026-01-01", "2026-12-31", "合作中", "A", "店长-陈店长", "2025-05-01", "外卖包材主供应商，可代印 LOGO"),
    ("S007", "临安厨具设备维修部", "设备维修", "排烟系统、冷库、切肉机、灶具维保", "老张", "139 6801 7700",
     "杭州市临安区锦城街道五金机电城 B 区 3 号", "现结", 0, "增值税普通发票", 0.03, "92330185MA2X7WXQ07", "—",
     "", "", "", "合作中", "C", "后厨-李主厨", "2025-05-10", "按次上门，大修另议；无固定合同"),
    ("S008", "共富广场商业管理有限公司", "物业/租金", "租金、物业费、水电燃气代收", "张主管", "0571-6382 8800",
     "杭州市临安区共富广场 5F 商管办公室", "月结", 0, "增值税专用发票", 0.09, "91330185MA2H0WYG08", "工商银行 1202 0200 1100 0088",
     "HT-SY-2025-01", "2025-05-01", "2030-04-30", "合作中", "A", "老板-赵总", "2025-05-01", "固定费用主要来源：房租 45,000 / 月 + 物业"),
    ("S009", "杭州洁力消毒服务有限公司", "服务耗材", "餐具消毒、后厨消杀、四害防治", "方经理", "133 5710 9900",
     "杭州市滨江区浦沿街道环保产业园 2 栋", "月结", 30, "增值税普通发票", 0.03, "91330108MA2D0JLY09", "建设银行 3300 1622 9900 0955",
     "HT-XD-2026-07", "2026-06-01", "2027-05-31", "合作中", "B", "店长-陈店长", "2026-06-01", "每季消杀一次，餐具每周两次消毒"),
    ("S010", "临安味源调味品商行", "调味干货", "沙茶酱、花生碎、淀粉、香料、腐竹", "马老板", "138 6800 0400",
     "杭州市临安区锦城街道副食品市场 A-23", "月结", 15, "增值税普通发票", 0.03, "92330185MA2X8MYY10", "—",
     "", "", "", "合作中", "C", "后厨-李主厨", "2025-05-01", "零星采购，无固定合同，按周对对账单"),
    ("S011", "临安鲜洁布草洗涤中心", "布草洗涤", "工服、围裙、桌布、椅套洗涤", "孙师傅", "137 6812 0101",
     "杭州市临安区青山湖街道洗涤园 1 号", "月结", 15, "增值税普通发票", 0.03, "92330185MA2X9WWX11", "临安农商行 2010 0066 1100 0111",
     "", "", "", "首次合作", "C", "店长-陈店长", "2026-11-15", "新签供应商，按月送洗"),
    ("S012", "杭州数智餐饮科技有限公司", "系统服务", "收银 POS、扫码点单、会员 SaaS、日清对账接口", "刘顾问", "133 5711 1212",
     "杭州市西湖区文三路 100 号数字大厦 12 层", "季付", 0, "增值税专用发票", 0.06, "91330106MA2D0SZK12", "招商银行 5719 0200 8800 0122",
     "HT-SYS-2026-08", "2026-08-01", "2027-07-31", "合作中", "B", "财务-陈财务", "2026-08-01", "POS/会员数据接口，POS 导出为日清数据源"),
    ("S013", "衢州飞云屠宰场", "屠宰分割", "活牛代宰、胴体分割（备用供应通道）", "郑经理", "139 6701 3200",
     "衢州市衢江区经济开发区屠宰产业园 6 号", "月结", 30, "增值税专用发票", 0.09, "91330803MA2C0FYF13", "衢州农商行 3200 0099 1133 0131",
     "HT-BK-2026-09", "2026-09-01", "2027-08-31", "备选", "B", "采购-王经理", "2026-09-01", "备用屠宰场：现厂价差或停宰时切换"),
    ("S014", "临安顺达冷链物流有限公司", "冷链物流", "每日三配冷链车、冷藏车租用", "高队长", "136 5710 1414",
     "杭州市临安区锦城街道物流园区 5 号", "月结", 30, "增值税专用发票", 0.09, "91330185MA2H0LLD14", "杭州银行 3300 0222 7700 0202",
     "HT-CC-2026-10", "2026-03-01", "2027-02-28", "合作中", "B", "采购-王经理", "2025-05-01", "早/午/晚三配，单趟 120 元参考价"),
    ("S015", "临安牧歌生态养牛场", "活牛养殖", "活牛出栏、检疫票、过磅单", "牧歌场长", "137 5710 1515",
     "杭州市临安区於潜镇牧歌牧场", "现结", 7, "农产品收购发票", 0.0, "91330185MA2H0MGE15", "临安农商行 2010 0155 1515",
     "HT-LN-2026-11", "2026-01-01", "2027-12-31", "合作中", "A", "采购-王经理", "2026-01-01", "活牛主供应商：按活重或按头计价"),
    ("S016", "杭州牛源活牛批发行", "活牛批发", "活牛批发、临调补栏", "牛源经理", "138 5710 1616",
     "杭州市余杭区良渚活畜交易市场 8 档", "现结", 3, "农产品收购发票", 0.0, "91330110MA2B0NYF16", "杭州银行 3300 0166 1616",
     "HT-LN-2026-12", "2026-03-01", "2027-02-28", "合作中", "B", "采购-王经理", "2026-03-01", "活牛批发补栏渠道，价格随行就市"),
]
SUPPLIER_TYPE_ORDER = ["活牛养殖", "活牛批发", "屠宰分割", "牛肉批发", "蔬菜配送", "冻品/丸滑", "丸滑豆制品", "调味干货", "酒水饮料", "包材耗材", "冷链物流", "设备维修", "布草洗涤", "物业服务", "系统服务", "服务耗材", "其他"]



# 门店独立参数（演示）：每个门店一套完整的「门店层」参数，与集团参数分开管理。
# 集团参数只管 supply（供应链）/ wholecow（整牛）/ threshold（日清阈值与渠道基数）；
# 门店参数含 base / fixed / variable / cashflow 四组全量。下面的 DIFF 是各店相对模板的差异值。
STORE_DIFF = {
    "LA01": {"depreciation": (9667, "装修 58 万按 60 个月摊销"), "property_utilities": (12000, "老店能耗基数"),
             "turnover": (2.55, "临安店周末翻台较高"), "avg_ticket": (108, "客单略高"), "beef_food_rate": (0.330, "老店切配熟练"),
             "lease_installment": (6000, "冷柜/排烟分期"), "marketing_fixed": (8000, "总部固定管理费分摊")},
    "YQ01": {"depreciation": (7667, "装修 46 万按 60 个月摊销"), "property_utilities": (10500, "商场物业标准"),
             "turnover": (2.40, "余杭店客流略低"), "avg_ticket": (102, "客单略低"), "beef_food_rate": (0.335, "试营业期切配损耗略高"),
             "lease_installment": (4500, "设备分期"), "marketing_fixed": (8000, "总部固定管理费分摊")},
    "XS01": {"depreciation": (12000, "装修 72 万按 60 个月摊销"), "property_utilities": (13500, "新店能耗较高"),
             "turnover": (2.60, "萧山万象汇周末客流强"), "avg_ticket": (110, "客单较高"), "beef_food_rate": (0.325, "标准化切配执行好"),
             "lease_installment": (8000, "设备分期"), "marketing_fixed": (9000, "新店投放期"), "loan_repayment": (25000, "开店贷款本息")},
    "BJ01": {"depreciation": (7167, "装修 43 万按 60 个月摊销"), "property_utilities": (9000, "小型店能耗低"),
             "turnover": (2.10, "爬坡期，客流未达正常水平"), "avg_ticket": (98, "爬坡期团购占比高"),
             "beef_food_rate": (0.340, "爬坡期损耗偏高"), "lease_installment": (3500, "设备分期"),
             "marketing_fixed": (5000, "总部管理费减免"), "loan_repayment": (0, "暂无贷款")},
}
STORE_PARAM_GROUPS = ("base", "fixed", "variable", "cashflow")
STORE_TABLE_KEYS = ("rent", "labor", "other_fixed")


def seed_store_params(conn: sqlite3.Connection) -> int:
    """为每个门店生成一套独立的门店层参数（base/fixed/variable/cashflow 全量），
    rent/labor/other_fixed 取门店信息表，其余按 STORE_DIFF 差异覆盖模板值。"""
    conn.execute("DELETE FROM ext_qsfin_store_params")
    prows = conn.execute(
        "SELECT key, group_name, value FROM ext_qsfin_params WHERE group_name IN ('base','fixed','variable','cashflow')"
    ).fetchall()
    stores = {r["code"]: r for r in conn.execute("SELECT * FROM ext_qsfin_stores")}
    n = 0
    for code, diff in STORE_DIFF.items():
        st = stores.get(code)
        for r in prows:
            key, val = r["key"], float(r["value"])
            note = ""
            if st is not None and key in STORE_TABLE_KEYS:
                val = float(st[key])
            if key in diff:
                val, note = diff[key]
            conn.execute(
                "INSERT OR REPLACE INTO ext_qsfin_store_params(store_code,key,value,note) VALUES(?,?,?,?)",
                (code, key, float(val), note),
            )
            n += 1
    return n


def seed_suppliers(conn: sqlite3.Connection) -> int:
    """重灌供应商主数据（演示）。"""
    conn.execute("DELETE FROM ext_qsfin_suppliers")
    conn.executemany(
        "INSERT INTO ext_qsfin_suppliers(code,name,supplier_type,main_items,contact,phone,address,settlement,credit_days,"
        "invoice_type,tax_rate,tax_no,bank_account,contract_no,contract_start,contract_end,status,rating,owner,first_deal_date,note,sort) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [(*row, i + 1) for i, row in enumerate(SUPPLIERS)],
    )
    return len(SUPPLIERS)


def ensure_live_cattle_suppliers(conn: sqlite3.Connection) -> int:
    """旧库补 S015 / S016，已存在则跳过。"""
    n = 0
    for i, row in enumerate(SUPPLIERS):
        if row[0] not in ("S015", "S016"):
            continue
        cur = conn.execute(
            "INSERT OR IGNORE INTO ext_qsfin_suppliers(code,name,supplier_type,main_items,contact,phone,address,settlement,credit_days,"
            "invoice_type,tax_rate,tax_no,bank_account,contract_no,contract_start,contract_end,status,rating,owner,first_deal_date,note,sort) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (*row, i + 1),
        )
        n += cur.rowcount or 0
    return n


def seed_supply(conn: sqlite3.Connection, days: int = 75, start: date | None = None, cuts: list[dict] | None = None) -> dict:
    cur = conn.cursor()
    for t in ("ext_qsfin_stores", "ext_qsfin_sc_purchases", "ext_qsfin_sc_cut_output", "ext_qsfin_transfer",
              "ext_qsfin_deliveries", "ext_qsfin_store_daily", "ext_qsfin_store_params",
              "ext_qsfin_po", "ext_qsfin_po_receive", "ext_qsfin_slaughter_order", "ext_qsfin_payment",
              "ext_qsfin_payable_opening"):
        try:
            cur.execute(f"DELETE FROM {t}")
        except sqlite3.OperationalError:
            pass

    cur.executemany(
        "INSERT INTO ext_qsfin_stores(code,name,area,seats,open_date,status,manager,rent,labor,other_fixed,area_m2,address,decoration,deposit,tables,sort) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        STORES,
    )

    if not cuts:
        cuts = [dict(r) for r in conn.execute("SELECT * FROM ext_qsfin_cuts ORDER BY sort").fetchall()]
    by_name = {c["name"]: c for c in cuts}
    for c in cuts:
        cur.execute(
            "INSERT OR REPLACE INTO ext_qsfin_transfer(cut,price,note) VALUES(?,?,?)",
            (c["name"], round(float(c["price"]) * 1.10, 1), "内部结算价参考：参考进价 × (1+加价率)，【待实测校准】"),
        )
    cur.execute("INSERT OR REPLACE INTO ext_qsfin_transfer(cut,price,note) VALUES(?,?,?)", (MEATBALL, 30.0, "边角料制丸的参考结算价，【待实测校准】"))

    seed_suppliers(conn)
    seed_store_params(conn)

    rnd = random.Random(20261001)
    # 加工费默认取集团参数「屠宰分割加工费」（元/kg 胴体）
    _pr_row = conn.execute("SELECT value FROM ext_qsfin_params WHERE key='sc_processing_rate'").fetchone()
    proc_rate = float(_pr_row[0]) if _pr_row else 0.0
    start = start or date(2026, 10, 1)
    n_batch = 0
    n_deliv = 0
    n_daily = 0
    total_cows = 0

    for di in range(days):
        d = start + timedelta(days=di)
        ds = d.isoformat()
        weekend = d.weekday() >= 5

        # 门店日报（日维度）：营业额 / 客流
        for st in STORES:
            code, seats = st[0], st[3]
            ramp = STORE_RAMP.get(code, 1.0)
            base_rev = seats * TURNOVER * AVG_TICKET
            rev = base_rev * ramp * (1.30 if weekend else 1.0) * (1 + rnd.uniform(-0.05, 0.05))
            revenue = int(round(rev / 10.0) * 10)
            guests = int(round(revenue / (AVG_TICKET * (1 + rnd.uniform(-0.03, 0.03)))))
            cur.execute(
                "INSERT INTO ext_qsfin_store_daily(date,store_code,revenue,guests,note) VALUES(?,?,?,?,?)",
                (ds, code, revenue, guests, "演示数据"),
            )
            n_daily += 1

        # 每日采购 2 头（周末 3 头），单头胴体 65kg / 4680 元
        cows = 3 if weekend else 2
        total_cows += cows
        day_cut_kg: dict[str, float] = {}
        day_meatball = 0.0

        sh = "S013" if weekend else "S001"
        sh_name = "衢州飞云屠宰场" if sh == "S013" else "临安屠宰场"
        src_cycle = ("S015", "S016", "S002")
        src_names = {"S015": "临安牧歌生态养牛场", "S016": "杭州牛源活牛批发行", "S002": "内蒙古草原牛业（杭州）批发行"}
        for ci in range(1, cows + 1):
            batch = f"TZ-{d.strftime('%y%m%d')}-{ci}"
            carcass = round(65 * (1 + rnd.uniform(-0.03, 0.03)), 1)
            price = round(72 * (1 + rnd.uniform(-0.03, 0.03)), 1)
            mb = round(float(by_name["碎肉/边角料"]["cow_kg"]), 2)
            src = src_cycle[(d.toordinal() + ci) % 3]
            cur.execute(
                "INSERT INTO ext_qsfin_sc_purchases(batch_no,date,supplier,supplier_code,carcass_kg,unit_price,total_cost,processing_rate,processing_fee,offcut_kg,meatball_kg,note,source_code,source_name,slaughter_house_code) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (batch, ds, sh_name, sh, carcass, price, round(carcass * price, 2), proc_rate, round(carcass * proc_rate, 2), mb, mb, "整牛采购到屠宰场，按胴体重结算", src, src_names[src], sh),
            )
            n_batch += 1
            for name, c in by_name.items():
                if name == "碎肉/边角料":
                    continue
                kg = round(float(c["cow_kg"]) * (1 + rnd.uniform(-0.03, 0.03)), 2)
                cur.execute("INSERT INTO ext_qsfin_sc_cut_output(batch_no,cut,kg) VALUES(?,?,?)", (batch, name, kg))
                day_cut_kg[name] = day_cut_kg.get(name, 0.0) + kg
            day_meatball += mb

        day_cut_kg[MEATBALL] = day_meatball

        # 每日 3 次配送到 4 家门店：部位 × 门店份额 × 时段份额
        for name, day_kg in day_cut_kg.items():
            for store_code, s_share in STORE_SHARE.items():
                store_kg = day_kg * s_share
                a = round(store_kg * SLOTS[0][1], 2)
                b = round(store_kg * SLOTS[1][1], 2)
                c = round(store_kg - a - b, 2)
                for si, (slot, _ss) in enumerate(SLOTS):
                    kg = [a, b, c][si]
                    if kg <= 0:
                        continue
                    cur.execute(
                        "INSERT INTO ext_qsfin_deliveries(date,slot,store_code,cut,kg,status) VALUES(?,?,?,?,?,?)",
                        (ds, slot, store_code, name, kg, "已签收"),
                    )
                    n_deliv += 1

    inject_source_yield_gap(conn)
    inject_yield_variance(conn)
    proc = seed_procurement(conn)
    n_open = seed_payable_opening(conn)
    return {"stores": len(STORES), "batches": n_batch, "deliveries": n_deliv, "store_daily": n_daily, "cows": total_cows, "openings": n_open, **proc}


def seed_procurement(conn: sqlite3.Connection) -> dict:
    """最近约 10 天生成采购闭环演示单据。已有 PO 则跳过，可重复执行。"""
    try:
        existing = conn.execute("SELECT COUNT(*) FROM ext_qsfin_po").fetchone()[0]
    except sqlite3.OperationalError:
        return {"pos": 0, "receives": 0, "slaughters": 0, "payments": 0}
    if existing:
        return {"pos": int(existing), "receives": 0, "slaughters": 0, "payments": 0, "skipped": True}

    end_row = conn.execute("SELECT MAX(date) FROM ext_qsfin_sc_purchases").fetchone()
    if not end_row or not end_row[0]:
        return {"pos": 0, "receives": 0, "slaughters": 0, "payments": 0}
    end = date.fromisoformat(str(end_row[0]))

    def yymmdd(d: date) -> str:
        return d.strftime("%y%m%d")

    # 9 张 PO：5 张已分割、1 张在屠、1 张已验收待送宰、2 张已下单待验收；其中 1 张超期未付
    plan = [
        # offset, supplier, heads, stage, credit_days, pay_mode
        (9, "S015", 2, "CUT_DONE", 7, "partial"),
        (8, "S016", 3, "CUT_DONE", 7, "partial"),
        (7, "S015", 2, "CUT_DONE", 3, "unpaid"),   # 超期未付
        (6, "S002", 2, "CUT_DONE", 7, "deposit"),
        (5, "S016", 3, "CUT_DONE", 15, "partial"),
        (3, "S015", 2, "AT_SLAUGHTER", 7, "deposit"),
        (2, "S016", 2, "RECEIVED", 7, "deposit"),
        (1, "S015", 2, "ORDERED", 7, "none"),
        (0, "S016", 3, "ORDERED", 7, "none"),
    ]
    suppliers = {r["code"]: dict(r) for r in conn.execute("SELECT * FROM ext_qsfin_suppliers")}
    n_po = n_recv = n_sl = n_pay = 0
    live_price = 28.0
    kg_per_head = 100.0

    for i, (offset, scode, heads, stage, credit, pay_mode) in enumerate(plan, start=1):
        d = end - timedelta(days=offset)
        ds = d.isoformat()
        po_no = f"PO-{yymmdd(d)}-01"
        sup = suppliers.get(scode) or {}
        # 下单头数与当日实际屠宰批次数对齐（1 批 = 1 头），保证头数口径一致
        _bc = conn.execute("SELECT COUNT(*) FROM ext_qsfin_sc_purchases WHERE date=?", (ds,)).fetchone()[0]
        if _bc:
            heads = int(_bc)
        est_kg = round(heads * kg_per_head, 1)
        amount = round(est_kg * live_price, 2)
        house = "S001"
        conn.execute(
            "INSERT OR IGNORE INTO ext_qsfin_po(po_no,date,supplier_code,supplier,head_count,est_weight_kg,pricing_mode,price,amount,"
            "slaughter_house_code,agreed_proc_rate,freight_bearer,deposit_ratio,credit_days,status,operator,source_no,note) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (po_no, ds, scode, sup.get("name") or scode, heads, est_kg, "per_kg_live", live_price, amount,
             house, 2.5, "我方", 0.3, credit, "ORDERED", "演示", "", "演示采购订单"),
        )
        n_po += 1
        if stage == "ORDERED":
            continue

        live_kg = round(est_kg * 0.985, 1)
        recv_amt = round(live_kg * live_price, 2)
        diff = round((live_kg - est_kg) / est_kg, 4) if est_kg else 0
        recv_no = f"YS-{yymmdd(d)}-01"
        conn.execute(
            "INSERT OR IGNORE INTO ext_qsfin_po_receive(recv_no,po_no,date,head_count,live_weight_kg,price,amount,quarantine_no,weight_diff_rate,note) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (recv_no, po_no, ds, heads, live_kg, live_price, recv_amt, f"JY-{yymmdd(d)}", diff, "演示验收"),
        )
        conn.execute("UPDATE ext_qsfin_po SET amount=?, live_weight_kg=?, status=? WHERE po_no=?", (recv_amt, live_kg, "RECEIVED", po_no))
        n_recv += 1

        if pay_mode in ("deposit", "partial"):
            dep = round(recv_amt * 0.3, 2)
            pay_no = f"FK-{yymmdd(d)}-01"
            conn.execute(
                "INSERT OR IGNORE INTO ext_qsfin_payment(pay_no,date,payee_type,payee_code,payee_name,kind,doc_no,amount,method,bank_ref,status,operator,note) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pay_no, ds, "supplier", scode, sup.get("name") or scode, "DEPOSIT", po_no, dep, "银行转账", f"BR{yymmdd(d)}01", "已付", "演示", "定金 30%"),
            )
            n_pay += 1

        if stage == "RECEIVED":
            continue

        sl_no = f"SZ-{yymmdd(d)}-01"
        freight = 180.0 if heads <= 2 else 240.0
        conn.execute(
            "INSERT OR IGNORE INTO ext_qsfin_slaughter_order(slaughter_no,date,po_no,head_count,slaughter_house_code,carrier,freight,eta_time,status,note) "
            "VALUES(?,?,?,?,?,?,?,?,?,?)",
            (sl_no, ds, po_no, heads, house, "临安顺达冷链", freight, "06:30", "已送宰", "演示送宰"),
        )
        conn.execute("UPDATE ext_qsfin_po SET status=? WHERE po_no=?", ("AT_SLAUGHTER", po_no))
        n_sl += 1

        if pay_mode == "partial":
            pay_no = f"FK-{yymmdd(d)}-02"
            conn.execute(
                "INSERT OR IGNORE INTO ext_qsfin_payment(pay_no,date,payee_type,payee_code,payee_name,kind,doc_no,amount,method,bank_ref,status,operator,note) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (pay_no, ds, "logistics", "S014", "临安顺达冷链物流有限公司", "FREIGHT", po_no, freight, "银行转账", f"BR{yymmdd(d)}02", "已付", "演示", "运费"),
            )
            n_pay += 1

        if stage != "CUT_DONE":
            continue

        batches = conn.execute(
            "SELECT batch_no, carcass_kg, processing_fee FROM ext_qsfin_sc_purchases WHERE date=? ORDER BY batch_no",
            (ds,),
        ).fetchall()
        live_each = round(live_kg / max(len(batches), 1), 1) if batches else 0
        for b in batches:
            conn.execute(
                "UPDATE ext_qsfin_sc_purchases SET po_no=?, slaughter_no=?, live_weight_kg=? WHERE batch_no=?",
                (po_no, sl_no, live_each or round(float(b["carcass_kg"] or 0) / 0.64, 1), b["batch_no"]),
            )
        if batches:
            conn.execute("UPDATE ext_qsfin_po SET status=? WHERE po_no=?", ("CUT_DONE", po_no))
            if pay_mode == "partial":
                proc_fee = round(sum(float(b["processing_fee"] or 0) for b in batches), 2)
                if proc_fee > 0:
                    pay_no = f"FK-{yymmdd(d)}-03"
                    conn.execute(
                        "INSERT OR IGNORE INTO ext_qsfin_payment(pay_no,date,payee_type,payee_code,payee_name,kind,doc_no,amount,method,bank_ref,status,operator,note) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (pay_no, ds, "slaughter", house, "临安屠宰场", "PROC", po_no, proc_fee, "银行转账", f"BR{yymmdd(d)}03", "已付", "演示", "加工费"),
                    )
                    n_pay += 1

    # 最近 8 天：尚未挂钩的批次按日期匹配到当日 PO
    start8 = (end - timedelta(days=7)).isoformat()
    for r in conn.execute("SELECT DISTINCT date FROM ext_qsfin_sc_purchases WHERE date>=? AND date<=?", (start8, end.isoformat())):
        ds = r[0]
        po = conn.execute("SELECT po_no, status FROM ext_qsfin_po WHERE date=? ORDER BY po_no LIMIT 1", (ds,)).fetchone()
        if not po or str(po[1] or "") not in ("CUT_DONE", "FEE_CONFIRMED", "IN_STOCK", "SETTLED", "CLOSED"):
            continue
        sl = conn.execute("SELECT slaughter_no FROM ext_qsfin_slaughter_order WHERE po_no=? LIMIT 1", (po[0],)).fetchone()
        sl_no = sl[0] if sl else ""
        recv = conn.execute("SELECT COALESCE(SUM(live_weight_kg),0), COALESCE(SUM(head_count),0) FROM ext_qsfin_po_receive WHERE po_no=?", (po[0],)).fetchone()
        live_total = float(recv[0] or 0)
        heads = int(recv[1] or 0)
        batches = conn.execute("SELECT batch_no, carcass_kg FROM ext_qsfin_sc_purchases WHERE date=? AND (po_no='' OR po_no IS NULL)", (ds,)).fetchall()
        live_each = round(live_total / max(len(batches), 1), 1) if batches and live_total else 0
        for b in batches:
            conn.execute(
                "UPDATE ext_qsfin_sc_purchases SET po_no=?, slaughter_no=?, live_weight_kg=? WHERE batch_no=?",
                (po[0], sl_no, live_each or round(float(b["carcass_kg"] or 0) / 0.64, 1), b["batch_no"]),
            )

    seed_payable_opening(conn)
    return {"pos": n_po, "receives": n_recv, "slaughters": n_sl, "payments": n_pay}


def seed_payable_opening(conn: sqlite3.Connection) -> int:
    """演示应付期初：活牛供应商 + 屠宰场加工费期初。INSERT OR IGNORE，可重复执行。"""
    try:
        conn.execute("SELECT 1 FROM ext_qsfin_payable_opening LIMIT 1")
    except sqlite3.OperationalError:
        return 0
    rows = [
        ("S015", "临安牧歌生态养牛场", 8000.0, "2026-11-30", "演示期初应付"),
        ("S016", "杭州牛源活牛批发行", 5000.0, "2026-11-30", "演示期初应付"),
        ("S001", "临安屠宰场", 1200.0, "2026-11-30", "加工费期初"),
    ]
    n = 0
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for code, name, amt, od, note in rows:
        cur = conn.execute(
            "INSERT OR IGNORE INTO ext_qsfin_payable_opening(supplier_code,supplier_name,opening_amount,opening_date,note,updated_at) "
            "VALUES(?,?,?,?,?,?)",
            (code, name, amt, od, note, now),
        )
        n += cur.rowcount or 0
    return n


def inject_source_yield_gap(conn: sqlite3.Connection) -> int:
    """按屠宰场/牛源给吊龙+嫩肉注入稳定差异，并同步下调当日配送。"""
    batches = conn.execute(
        "SELECT batch_no, date, source_code, slaughter_house_code FROM ext_qsfin_sc_purchases"
    ).fetchall()
    n = 0
    day_delta: dict[tuple[str, str], float] = {}
    for row in batches:
        f = 1.0
        if (row[3] or "") == "S013":
            f -= 0.03    # 衢州飞云屠宰场：整体出肉偏低
        if (row[2] or "") == "S016":
            f -= 0.016   # 杭州牛源活牛批发行：活牛品质偏低
        if f >= 0.999:
            continue
        batch_no, ds = row[0], row[1]
        # 整批全部位等比缩放，保证汇总口径（按供应商/屠宰场）能看到稳定差异
        cut_rows = conn.execute(
            "SELECT cut, kg FROM ext_qsfin_sc_cut_output WHERE batch_no=?", (batch_no,)
        ).fetchall()
        for cr in cut_rows:
            cut = cr[0]
            old = float(cr[1] or 0)
            new = round(old * f, 2)
            conn.execute(
                "UPDATE ext_qsfin_sc_cut_output SET kg=? WHERE batch_no=? AND cut=?",
                (new, batch_no, cut),
            )
            n += 1
            if ds:
                day_delta[(ds, cut)] = day_delta.get((ds, cut), 0.0) + (old - new)
    for (ds, cut), delta in day_delta.items():
        left = delta
        drows = conn.execute(
            "SELECT id, kg FROM ext_qsfin_deliveries WHERE date=? AND cut=? ORDER BY id DESC",
            (ds, cut),
        ).fetchall()
        for dr in drows:
            if left <= 0.001:
                break
            kg = float(dr[1] or 0)
            take = min(kg, left)
            conn.execute("UPDATE ext_qsfin_deliveries SET kg=? WHERE id=?", (round(kg - take, 2), dr[0]))
            left -= take
    return n


def inject_yield_variance(conn: sqlite3.Connection) -> int:
    """最近 12 批按 2 红 / 3 橙 / 4 黄缩放吊龙+嫩肉出成，只改 sc_cut_output。"""
    batches = conn.execute(
        "SELECT batch_no FROM ext_qsfin_sc_purchases ORDER BY date DESC, batch_no DESC LIMIT 12"
    ).fetchall()
    scales = [0.80, 0.80, 0.93, 0.93, 0.93, 0.965, 0.965, 0.965, 0.965]
    n = 0
    day_delta: dict[tuple[str, str], float] = {}
    for i, row in enumerate(batches):
        if i >= len(scales):
            break
        batch_no = row[0]
        ds_row = conn.execute("SELECT date FROM ext_qsfin_sc_purchases WHERE batch_no=?", (batch_no,)).fetchone()
        ds = ds_row[0] if ds_row else ""
        for cut in ("吊龙", "嫩肉"):
            old_row = conn.execute(
                "SELECT kg FROM ext_qsfin_sc_cut_output WHERE batch_no=? AND cut=?", (batch_no, cut)
            ).fetchone()
            if not old_row:
                continue
            old = float(old_row[0] or 0)
            new = round(old * scales[i], 2)
            conn.execute(
                "UPDATE ext_qsfin_sc_cut_output SET kg=? WHERE batch_no=? AND cut=?",
                (new, batch_no, cut),
            )
            n += 1
            if ds:
                day_delta[(ds, cut)] = day_delta.get((ds, cut), 0.0) + (old - new)
    # 出成减少后同步下调当日该部位配送，避免派生结存为负（P2 口径：结存 = 出成 − 三配）
    for (ds, cut), delta in day_delta.items():
        left = delta
        drows = conn.execute(
            "SELECT id, kg FROM ext_qsfin_deliveries WHERE date=? AND cut=? ORDER BY id DESC",
            (ds, cut),
        ).fetchall()
        for dr in drows:
            if left <= 0.001:
                break
            kg = float(dr[1] or 0)
            take = min(kg, left)
            conn.execute("UPDATE ext_qsfin_deliveries SET kg=? WHERE id=?", (round(kg - take, 2), dr[0]))
            left -= take
    return n
