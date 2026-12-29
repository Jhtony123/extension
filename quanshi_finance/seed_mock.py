"""泉市财务管理插件 — 演示数据（mock）与基线参数初始化。

数据与维度来自《泉市鲜活牛肉店·财务1号位资料包 v0.2》：
- 参数：06_store_bep_model「参数输入」
- 部位/菜品：02_bom_cost_card「参数_净料率」「BOM标准成本卡」「配方BOM_多料」
- 日清：03_daily_reconciliation 的字段与红黄绿灯口径
- 尽调：inputs/due_diligence_fill.csv（20 项）
所有数值均带数据状态标签（【行业假设】/【调研推算·待实测】/【待实测校准】/【模拟】），
可在插件内逐项替换为真实账套 / 过磅 / POS 数据。
"""
from __future__ import annotations

import random
import sqlite3
from datetime import date, timedelta

VERSION = "v0.2 调研校准 · 演示数据（mock）"

PARAMS = [
    # key, group, label, value, unit, status, note, sort
    ("days", "base", "月营业天数", 30, "天", "【行业假设】", "当月实际营业天数，停业/店休需扣除", 1),
    ("seats", "base", "餐位数", 80, "个", "【调研推算】", "参考临安共富广场店 17 张桌（约 68–85 座），以本店实际为准", 2),
    ("turnover", "base", "日均翻台率", 2.5, "次/日", "【待实测校准】", "行业 2–3 次/日为健康，以 POS 人次反算", 3),
    ("avg_ticket", "base", "客单价（含税）", 105, "元/人次", "【调研参考】", "2026 聚合页人均 105–113；2025 临安店 92–99", 4),
    ("rent", "fixed", "房租", 45000, "元/月", "【待实测校准】", "商场店租金占营收 10%–18%", 1),
    ("property_utilities", "fixed", "物业/水电燃气（固定部分）", 12000, "元/月", "【待实测校准】", "厨房基础用能归固定，与营业额相关的归变动", 2),
    ("labor", "fixed", "人工（工资+社保+食宿）", 90000, "元/月", "【待实测校准】", "行业人工成本率 18%–25%", 3),
    ("marketing_fixed", "fixed", "固定营销/品牌管理费", 8000, "元/月", "【待实测校准】", "总部管理费、固定投放", 4),
    ("depreciation", "fixed", "折旧与摊销", 15000, "元/月", "【待实测校准】", "装修+设备按剩余租期与可使用年限孰短", 5),
    ("other_fixed", "fixed", "其他固定费用", 5000, "元/月", "【待实测校准】", "保险/软件/维修/办公", 6),
    ("beef_food_rate", "variable", "牛肉食材成本率", 0.33, "占营收", "【待实测校准】", "鲜切部位+丸滑+牛腩等牛肉类，行业食材成本率 35%–43%", 1),
    ("other_food_rate", "variable", "其他食材成本率", 0.12, "占营收", "【待实测校准】", "配菜/锅底/小料/酒水/主食", 2),
    ("packaging_rate", "variable", "包材及一次性用品率", 0.02, "占营收", "【待实测校准】", "外卖餐盒/袋/餐具/封签", 3),
    ("platform_commission_rate", "variable", "平台佣金及团购服务费率（加权）", 0.03, "占营收", "【待实测校准】", "抖音 4.8%–6%、美团到店 5%–10%、外卖 6%–8%", 4),
    ("traffic_rate", "variable", "投流/达人分佣率", 0.03, "占营收", "【待实测校准】", "抖音/点评投流、达人探店，不含代金券折扣", 5),
    ("tax_rate", "variable", "税金及附加率", 0.01, "占营收", "【待实测校准】", "增值税+附加综合负担", 6),
    ("loan_repayment", "cashflow", "到期贷款本息", 18000, "元/月", "【待实测校准】", "若利息已费用化，此处只计本金", 1),
    ("lease_installment", "cashflow", "融资租赁/设备分期", 6000, "元/月", "【待实测校准】", "冰箱、排烟、展柜等分期款", 2),
    ("arrears_monthly", "cashflow", "历史欠税/社保补缴月度分摊", 5000, "元/月", "【待实测校准】", "补缴计划月均额，无则填 0", 3),
    ("shareholder_loan", "cashflow", "股东借款/往来归还", 0, "元/月", "【待实测校准】", "老板借款挂账的还款计划（尽调必查）", 4),
    ("capex", "cashflow", "必要资本性支出", 3000, "元/月", "【待实测校准】", "设备更新、维修的月度预提", 5),
    ("cow_total_cost", "wholecow", "整牛胴体采购总成本", 4680, "元/头", "【待实测校准】", "按屠宰单/采购票据入账价（含运费）", 1),
    ("cow_weight_kg", "wholecow", "胴体总重", 65, "kg/头", "【待实测校准】", "屠宰单过磅后去皮/去内脏的胴体重", 2),
    ("cost_alloc_method", "wholecow", "部位成本分摊方法", 1, "1系数 2售价 3均摊", "【待实测校准】", "1=系数法（部位经验系数 exp_coef 分摊，默认）2=售价法（按 price_menu）3=均摊法（按出成 kg 平均）", 3),
    ("cash_green_max", "threshold", "资金差异_绿灯上限", 0, "元", "【建议缺口对齐】", "ABS(实收-应收) ≤ 该值判绿", 1),
    ("cash_yellow_max", "threshold", "资金差异_黄灯上限", 50, "元", "【待实测校准】", "差异绝对额 ≤ 该值判黄，超过即红", 2),
    ("cash_yellow_rate", "threshold", "资金差异_黄灯率上限", 0.003, "差异率", "【待实测校准】", "差异率 ≤ 该值判黄", 3),
    ("beef_loss_green", "threshold", "牛肉损耗率_绿灯上限", 0.015, "损耗率", "【待实测校准】", "损耗率 ≤ 该值判绿", 4),
    ("beef_loss_yellow", "threshold", "牛肉损耗率_黄灯上限", 0.03, "损耗率", "【待实测校准】", "超过即红", 5),
    ("yield_dev_green", "threshold", "出成偏差_绿灯上限", 0.02, "百分点", "【待实测校准】", "ABS(实际出成率-标准净料率) ≤ 该值判绿", 6),
    ("yield_dev_yellow", "threshold", "出成偏差_黄灯上限", 0.05, "百分点", "【待实测校准】", "超过即红", 7),
    ("channel_base_food_rate", "threshold", "标价食材成本率（渠道穿透基数）", 0.41, "占标价", "【待实测校准】", "用于渠道穿透：折算食材率 = 标价食材率 ÷ (1−折扣率)", 8),
    ("yield_var_green", "threshold", "出肉差异_绿灯上限", 0.015, "差异率", "【待实测校准】", "|差异率| ≤ 该值 → 绿灯 正常", 9),
    ("yield_var_yellow", "threshold", "出肉差异_黄灯上限", 0.03, "差异率", "【待实测校准】", "|差异率| ≤ 该值 → 黄灯 关注", 10),
    ("yield_var_red", "threshold", "出肉差异_红灯下限", 0.05, "差异率", "【待实测校准】", "|差异率| ≤ 该值 → 橙灯 预警；超过即红灯 异常", 11),
    ("yield_var_min_kg", "threshold", "出肉差异_最小计量", 0.5, "kg", "【待实测校准】", "|差异 kg| < 该值不看差异率，直接判绿", 12),
    ("sc_processing_rate", "supply", "屠宰分割加工费", 2.5, "元/kg 胴体", "【待实测校准】", "屠宰场加工费，按胴体重计", 1),
    ("sc_logistics_trip", "supply", "冷链配送单趟成本", 120, "元/趟", "【待实测校准】", "每日 3 次配送，每次每店算 1 趟", 2),
    ("sc_markup", "supply", "内部结算加价率", 0.10, "占参考进价", "【待实测校准】", "内部结算价 = 部位参考进价 × (1 + 加价率)", 3),
    ("cow_std_unit_price", "supply", "标准胴体采购单价（预算）", 72, "元/kg 胴体", "【待实测校准】", "用于供应链价差：价差 =（实际胴体均价 − 标准价）× 胴体 kg", 4),
]

# 部位：name, price(元/kg), net_rate, plate_g, tolerance_g, price_menu, exp_coef, cow_kg(每头出成), status
CUTS = [
    ("吊龙", 95, 0.88, 120, 4, 35, 1.80, 5.5, "【调研推算·待实测】"),
    ("匙仁/匙柄", 90, 0.88, 120, 4, 35, 1.75, 4.5, "【调研推算·待实测】"),
    ("五花趾", 100, 0.85, 120, 4, 39, 1.60, 3.0, "【调研推算·待实测】"),
    ("肥胸", 88, 0.85, 120, 4, 32, 1.65, 4.0, "【调研推算·待实测】"),
    ("嫩肉", 80, 0.92, 120, 4, 28, 1.45, 6.5, "【调研推算·待实测】"),
    ("胸口油", 86, 0.90, 120, 4, 35, 1.40, 1.8, "【调研推算·待实测】"),
    ("牛舌", 82, 0.65, 120, 4, 38, 1.35, 2.2, "【调研推算·待实测】"),
    ("牛百叶", 64, 0.55, 130, 5, 35, 1.15, 3.0, "【调研推算·待实测】"),
    ("毛肚", 68, 0.55, 130, 5, 38, 1.20, 2.8, "【调研推算·待实测】"),
    ("牛腩", 74, 0.85, 150, 5, 42, 1.35, 5.0, "【调研推算·待实测】"),
    ("碎肉/边角料", 45, 1.00, 100, 4, 20, 0.35, 4.2, "【调研推算·待实测】"),
]

BOM = [
    ("XQ-01", "鲜切吊龙", "吊龙", 120, 35),
    ("XQ-02", "鲜切匙仁", "匙仁/匙柄", 120, 35),
    ("XQ-03", "鲜切五花趾", "五花趾", 120, 39),
    ("XQ-04", "鲜切肥胸", "肥胸", 120, 32),
    ("XQ-05", "鲜切嫩肉", "嫩肉", 120, 28),
    ("XQ-06", "胸口油", "胸口油", 120, 35),
    ("XQ-07", "鲜切牛舌", "牛舌", 120, 38),
    ("XQ-08", "白灼牛百叶", "牛百叶", 130, 35),
    ("XQ-09", "鲜切毛肚", "毛肚", 130, 38),
    ("XQ-10", "鲜切牛腩", "牛腩", 150, 42),
    ("XQ-11", "手打牛肉丸", "碎肉/边角料", 100, 20),
]

RECIPE = [
    ("G01", "牛骨清汤锅底", "牛骨", 400, 6),
    ("G01", "牛骨清汤锅底", "白萝卜", 300, 2.2),
    ("G01", "牛骨清汤锅底", "甜玉米", 150, 3.5),
    ("G01", "牛骨清汤锅底", "姜葱", 30, 8),
    ("G02", "沙茶酱小料(位)", "沙茶酱", 25, 28),
    ("G02", "沙茶酱小料(位)", "花生碎", 5, 18),
    ("G02", "沙茶酱小料(位)", "香菜葱花", 8, 6),
    ("G02", "沙茶酱小料(位)", "蒜蓉", 10, 10),
    ("G03", "手打牛肉丸(6粒)", "碎肉", 70, 30),
    ("G03", "手打牛肉丸(6粒)", "牛油", 10, 18),
    ("G03", "手打牛肉丸(6粒)", "淀粉", 8, 6),
    ("G03", "手打牛肉丸(6粒)", "调味料", 3, 20),
    ("G04", "绿叶菜拼盘", "生菜", 120, 6),
    ("G04", "绿叶菜拼盘", "娃娃菜", 100, 4),
    ("G04", "绿叶菜拼盘", "金针菇", 80, 5),
    ("G04", "绿叶菜拼盘", "木耳", 30, 12),
    ("G05", "炸腐竹/豆制品", "腐竹", 60, 16),
    ("G05", "炸腐竹/豆制品", "豆皮", 50, 10),
]
RECIPE_PRICES = {"G01": 22, "G02": 6, "G03": 22, "G04": 12, "G05": 12}

OFFCUTS = [
    ("修割碎肉", 4.2, "员工餐/手打丸/牛肉炒饭", 26, "调拨单", "按净料计价，异常偏高时能完全追溯"),
    ("牛油/牛膘边", 2.4, "熬汤/牛油", 18, "调拨单", "熬汤用量需与汤底配方对应"),
    ("牛骨", 4.0, "牛骨清汤锅底", 6, "过磅单", "按副产品低价计价，避免高估"),
    ("筋腱边角", 1.6, "熬汤/员工餐", 20, "调拨单", "需与出成率联合复核"),
]

CHANNELS = [
    ("堂食", 0.50, 0.00, 0.00, 0.03, 0.41, 0.01, 0.01),
    ("团购代金券核销", 0.18, 0.21, 0.05, 0.03, 0.41, 0.01, 0.01),
    ("团购套餐核销", 0.12, 0.307, 0.05, 0.05, 0.41, 0.01, 0.01),
    ("外卖", 0.12, 0.15, 0.08, 0.02, 0.41, 0.05, 0.01),
    ("储值卡核销", 0.08, 0.08, 0.00, 0.00, 0.41, 0.01, 0.01),
]

# 日清通道日均可收到（元）→ 合计 21,000 元/日（= 月营收 630,000 ÷ 30）
CHANNEL_DAILY = [
    ("现金", 800),
    ("微信支付", 4900),
    ("支付宝", 3800),
    ("银行卡/扫码盒子", 3200),
    ("抖音团购核销", 2400),
    ("美团团购核销", 1300),
    ("外卖平台(美团/饿了么)", 2400),
    ("储值卡消费", 1700),
    ("企业团餐/挂账", 500),
]

# 部位日均可入库 kg（元/日牛肉食材 6,930 元 → 约 91 kg/日）
CUT_DAILY_IN = {
    "吊龙": 10.0, "匙仁/匙柄": 9.0, "五花趾": 6.0, "肥胸": 7.0, "嫩肉": 12.0,
    "胸口油": 5.0, "牛舌": 5.0, "牛百叶": 6.0, "毛肚": 6.0, "牛腩": 10.0,
    "碎肉/边角料": 6.0,
}

VOUCHER_TYPES = [
    ("抖音", "79抵100代金券", 100, 79, 0.048, 0.03, 12, 22),
    ("美团", "88抵100代金券", 100, 88, 0.06, 0.02, 4, 9),
    ("美团", "2人餐 158（原价228）", 228, 158, 0.06, 0.05, 3, 6),
]

DD_ITEMS = [
    (1, "资金与账户", "收款通道与账户清单（微信/支付宝/银行/团购/外卖/储值）", "通道归属个人或他人主体、通道费率不透明", "通道清单、商户号主体截图、平台合同、银行开户资料", "近12个月", "老板/店长/收银", "P0", "核心17项"),
    (2, "资金与账户", "私户/个人收款码收款与资金归集", "私户收款不入公账、资金体外循环、税务与职务侵占风险", "个人收款码流水、微信/支付宝个人账单、归集记录、门店收款码照片", "近12个月", "老板/收银/财务", "P0", "核心17项"),
    (3, "资金与账户", "银行流水 vs POS/平台流水/日报三方一致性", "收入完整性无法验证，差异无解释", "银行对账单、POS日结单、平台账单、门店交接班表/日报", "近6-12个月", "财务/出纳", "P0", "核心17项"),
    (4, "资金与账户", "大额支出审批与双签执行情况", "老板一言堂、无审批、采购/装修资金流失", "付款审批单、合同、报销单、U盾/网银权限清单", "近12个月", "老板/财务/采购", "P1", "核心17项"),
    (5, "税务与合规", "纳税主体身份、税种核定与申报记录", "小规模/一般纳税人身份不明、零申报/少申报、账实不符", "营业执照、税务登记/核定通知、近12个月申报表与完税凭证", "近12个月", "财务/代账", "P0", "核心17项"),
    (6, "税务与合规", "农副产品进项/索票（牛肉、蔬菜等）", "无票采购、白条入账、进项抵扣不合规、虚开风险", "屠宰单/检疫票、供应商发票或收购发票、采购台账、进项抵扣明细", "近6-12个月", "财务/采购/供应商", "P0", "核心17项"),
    (7, "税务与合规", "发票开具与未开票收入（团购券、外卖、储值）", "团购/外卖/储值核销时点开票与收入确认错配、漏报收入", "开票明细、平台结算单、团购核销明细、储值消费明细", "近6-12个月", "财务/店长", "P1", "核心17项"),
    (8, "税务与合规", "历史欠税、滞纳金、罚款与稽查风险", "历史欠税/社保补缴导致接手后的现金流出", "税务自查表、欠税查询、处罚决定书、税务局沟通记录", "历史全量", "老板/代账", "P0", "核心17项"),
    (9, "供应链与成本", "屠宰/供应商合同、账期与结算方式", "口头协议、现结/预付、供应商集中度过高", "采购/屠宰合同、对账单、付款记录、供应商名单", "近12个月", "采购/老板", "P1", "核心17项"),
    (10, "供应链与成本", "采购价格公允性与回扣/关联交易", "采购吃回扣、关联供应商高价、比价缺失", "比价单、询价记录、关联方清单、供应商股权信息", "近6-12个月", "财务/老板", "P1", "核心17项"),
    (11, "供应链与成本", "分割出成率、净料率与损耗（按部位）", "出成率说不清、损耗黑洞、边角料去向不明", "屠宰单、过磅记录、分割单、每日盘点表、损耗记录", "近3个月逐日", "后厨/店长", "P0", "核心17项"),
    (12, "供应链与成本", "冷库/冻品库存与盘点", "账实不符、积压临期、以存代耗", "库存台账、月度盘点表、临期报废记录", "近6个月", "库管/店长", "P1", "核心17项"),
    (13, "用工与薪酬", "员工名册、劳动合同与用工形式", "无合同、非全日制误用、兼职/小时工管理混乱", "花名册、劳动合同、考勤表、排班表", "当前全量", "店长/人事", "P1", "核心17项"),
    (14, "用工与薪酬", "社保/公积金缴纳与切肉工伤敞口", "未缴社保、切肉岗位工伤无保险、赔付自担", "社保缴费明细、参保名单、商业保险（雇主责任险/意外险）保单", "近12个月", "老板/人事", "P0", "核心17项"),
    (15, "用工与薪酬", "薪酬结构与现金/私户发薪", "工资拆分、现金发薪、个税代扣不实", "工资表、个税申报明细、银行代发记录", "近12个月", "财务/店长", "P1", "核心17项"),
    (16, "主体与历史遗留", "主体股权、证照（食品经营许可/消防/环保）与租约", "证照不全/过期、租约条款（转让费、押金、提前解约）、股权代持", "营业执照、食品经营许可证、消防/环保文件、租赁合同、押金凭证", "当前全量", "老板/房东", "P0", "核心17项"),
    (17, "主体与历史遗留", "老板借款挂账、股东往来与历史遗留负债", "老板个人借款长期挂账、抽逃出资、隐性担保/民间借贷", "其他应收/应付款明细、借款协议、银行流水、担保清单", "历史全量", "老板/财务", "P0", "核心17项"),
    (18, "补充项", "储值卡/会员余额与预收款负债", "储值余额规模不清、关店兑付风险", "储值系统余额导出、充值消费明细、会员卡规则", "当前全量", "店长/收银", "P1", "补充"),
    (19, "补充项", "食品安全责任险/雇主责任险/财产险", "无保险，切肉工伤与食品安全事故自担", "保单清单及保额", "当前有效", "老板", "P1", "补充"),
    (20, "补充项", "多店往来/加盟/管理费与关联交易", "多店资金互调、管理费分摊无依据", "多店往来明细、管理费协议、内部调拨单", "近12个月", "财务/老板", "P2", "补充"),
]

SOURCES = [
    ("POS/收银系统日结单", "csv", "资金日清 · 渠道结构", "cash_daily", "按日导出的收款通道汇总，替换「资金日清」表", "示例/待接入"),
    ("银行流水与平台结算单", "csv", "资金日清 · 代金券到账", "cash_daily", "T+1 重核实收；团购/外卖到账差异", "示例/待接入"),
    ("屠宰单与分割过磅记录", "csv", "牛肉食材日清", "beef_daily", "当日入库、实际出成、送货单号", "示例/待接入"),
    ("冷库/在制盘点表", "csv", "牛肉食材日清", "beef_daily", "期末盘点 kg（冷库+分割间+在制）", "示例/待接入"),
    ("抖音/美团团购核销明细", "csv", "代金券核销台账", "vouchers", "券面额、售价、核销张数、服务费、达人佣金", "示例/待接入"),
    ("账套 / 利润表 / 科目余额", "manual", "经营参数 · BEP 模型", "params", "月度固定费用、变动成本率、渠道结构", "示例/待接入"),
    ("薪酬表与社保缴纳明细", "manual", "经营参数 · BEP 模型", "params", "人工、社保、食宿（固定人工）", "示例/待接入"),
    ("租约 / 贷款合同 / 补缴计划", "manual", "现金流调整项", "params", "房租、本息、分期、历史补缴", "示例/待接入"),
]


def _weekend_factor(d: date) -> float:
    return 1.30 if d.weekday() >= 5 else 1.0


def _light_beef(loss_rate: float, yield_dev: float, p: dict) -> str:
    if loss_rate > p.get("beef_loss_yellow", 0.03) or abs(yield_dev) > p.get("yield_dev_yellow", 0.05):
        return "红"
    if loss_rate > p.get("beef_loss_green", 0.015) or abs(yield_dev) > p.get("yield_dev_green", 0.02):
        return "黄"
    return "绿"


def _light_cash(diff: float, recv: float, p: dict) -> str:
    if abs(diff) <= p.get("cash_green_max", 0) and diff == 0:
        return "绿"
    rate = diff / recv if recv else 0
    if abs(diff) <= p.get("cash_yellow_max", 50) or abs(rate) <= p.get("cash_yellow_rate", 0.003):
        return "黄"
    return "红"


def _migrate(conn: sqlite3.Connection) -> None:
    """旧库升级：门店表补基础信息字段。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(ext_qsfin_stores)")}
    for col, ddl in (
        ("area_m2", "REAL NOT NULL DEFAULT 0"),
        ("address", "TEXT NOT NULL DEFAULT ''"),
        ("decoration", "REAL NOT NULL DEFAULT 0"),
        ("deposit", "REAL NOT NULL DEFAULT 0"),
        ("tables", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if cols and col not in cols:
            conn.execute(f"ALTER TABLE ext_qsfin_stores ADD COLUMN {col} {ddl}")

    # 参数表增量补齐：新版本新增的参数键（不覆盖已有值）
    for row in PARAMS:
        conn.execute("INSERT OR IGNORE INTO ext_qsfin_params(key,group_name,label,value,unit,status,note,sort) VALUES(?,?,?,?,?,?,?,?)", row)

    # 供应链采购批次：补 supplier_code 列并按简称回填
    scols = {r[1] for r in conn.execute("PRAGMA table_info(ext_qsfin_sc_purchases)")}
    if scols and "supplier_code" not in scols:
        conn.execute("ALTER TABLE ext_qsfin_sc_purchases ADD COLUMN supplier_code TEXT NOT NULL DEFAULT ''")
    # 批次加工费（元/kg × 胴体重）：旧库补列并按集团默认加工费回填，保持供应链毛利口径不变
    if scols and "processing_rate" not in scols:
        conn.execute("ALTER TABLE ext_qsfin_sc_purchases ADD COLUMN processing_rate REAL NOT NULL DEFAULT 0")
    if scols and "processing_fee" not in scols:
        conn.execute("ALTER TABLE ext_qsfin_sc_purchases ADD COLUMN processing_fee REAL NOT NULL DEFAULT 0")
        try:
            row = conn.execute("SELECT value FROM ext_qsfin_params WHERE key='sc_processing_rate'").fetchone()
            rate = float(row[0]) if row else 0.0
            conn.execute("UPDATE ext_qsfin_sc_purchases SET processing_rate=?, processing_fee=ROUND(carcass_kg*?, 2)", (rate, rate))
        except Exception:
            pass
    try:
        conn.execute("UPDATE ext_qsfin_sc_purchases SET supplier_code='S001' WHERE supplier_code='' AND supplier LIKE '%屠宰%'")
    except Exception:
        pass
    # P1 采购闭环：sc_purchases 挂 PO / 送宰单 / 验收活重
    scols = {r[1] for r in conn.execute("PRAGMA table_info(ext_qsfin_sc_purchases)")}
    for col, ddl in (("po_no", "TEXT NOT NULL DEFAULT ''"),
                     ("slaughter_no", "TEXT NOT NULL DEFAULT ''"),
                     ("live_weight_kg", "REAL NOT NULL DEFAULT 0"),
                     ("source_code", "TEXT NOT NULL DEFAULT ''"),
                     ("source_name", "TEXT NOT NULL DEFAULT ''"),
                     ("slaughter_house_code", "TEXT NOT NULL DEFAULT ''")):
        if scols and col not in scols:
            conn.execute(f"ALTER TABLE ext_qsfin_sc_purchases ADD COLUMN {col} {ddl}")
    try:
        conn.execute(
            "UPDATE ext_qsfin_sc_purchases SET slaughter_house_code=("
            "SELECT o.slaughter_house_code FROM ext_qsfin_slaughter_order o "
            "WHERE o.slaughter_no=ext_qsfin_sc_purchases.slaughter_no) "
            "WHERE (slaughter_house_code='' OR slaughter_house_code IS NULL) AND slaughter_no<>''"
        )
        conn.execute(
            "UPDATE ext_qsfin_sc_purchases SET slaughter_house_code=supplier_code "
            "WHERE (slaughter_house_code='' OR slaughter_house_code IS NULL) AND supplier_code IN "
            "(SELECT code FROM ext_qsfin_suppliers WHERE supplier_type='屠宰分割')"
        )
        conn.execute(
            "UPDATE ext_qsfin_sc_purchases SET source_code=("
            "SELECT p.supplier_code FROM ext_qsfin_po p WHERE p.po_no=ext_qsfin_sc_purchases.po_no), "
            "source_name=(SELECT p.supplier FROM ext_qsfin_po p WHERE p.po_no=ext_qsfin_sc_purchases.po_no) "
            "WHERE (source_code='' OR source_code IS NULL) AND po_no<>''"
        )
    except Exception:
        pass
    pcols = {r[1] for r in conn.execute("PRAGMA table_info(ext_qsfin_po)")}
    if pcols and "live_weight_kg" not in pcols:
        conn.execute("ALTER TABLE ext_qsfin_po ADD COLUMN live_weight_kg REAL NOT NULL DEFAULT 0")
    # P17 采购订单类型：旧库补 po_type（历史订单全是活牛单 → 默认 LIVE）
    if pcols and "po_type" not in pcols:
        conn.execute("ALTER TABLE ext_qsfin_po ADD COLUMN po_type TEXT NOT NULL DEFAULT 'LIVE'")
    if pcols:
        conn.execute("CREATE INDEX IF NOT EXISTS idx_qsfin_po_type ON ext_qsfin_po(po_type)")
    # 供应商主数据：旧库为空时灌入演示清单
    try:
        if not conn.execute("SELECT COUNT(*) FROM ext_qsfin_suppliers").fetchone()[0]:
            import supply_seed  # noqa: E402
            supply_seed.seed_suppliers(conn)
    except Exception:
        pass
    # 旧库补两家活牛供应商（INSERT OR IGNORE，不覆盖已有主数据）
    try:
        import supply_seed  # noqa: E402
        supply_seed.ensure_live_cattle_suppliers(conn)
    except Exception:
        pass
    # 旧库若尚无采购订单，补灌 P1 演示单据（幂等）
    try:
        n_po = conn.execute("SELECT COUNT(*) FROM ext_qsfin_po").fetchone()[0]
        n_sc = conn.execute("SELECT COUNT(*) FROM ext_qsfin_sc_purchases").fetchone()[0]
        if not n_po and n_sc:
            import supply_seed  # noqa: E402
            supply_seed.seed_procurement(conn)
    except Exception:
        pass
    try:
        import supply_seed  # noqa: E402
        supply_seed.seed_payable_opening(conn)
    except Exception:
        pass
    try:
        nsp = conn.execute("SELECT COUNT(*) FROM ext_qsfin_store_params").fetchone()[0]
        nst = conn.execute("SELECT COUNT(*) FROM ext_qsfin_stores").fetchone()[0]
        nkeys = conn.execute("SELECT COUNT(*) FROM ext_qsfin_params WHERE group_name IN ('base','fixed','variable','cashflow')").fetchone()[0]
        if nst and nsp < nst * nkeys:
            import supply_seed  # noqa: E402
            supply_seed.seed_store_params(conn)
    except Exception:
        pass


def seed_all(conn: sqlite3.Connection, reset: bool = False, days: int = 75, start: date | None = None) -> dict:
    """写入基线参数 + 生成 mock 日清/券台账/供应链/门店日报。reset=True 时清空业务表后重灌。"""
    _migrate(conn)
    cur = conn.cursor()
    if reset:
        for t in ("ext_qsfin_params", "ext_qsfin_cuts", "ext_qsfin_bom", "ext_qsfin_recipe", "ext_qsfin_offcuts",
                  "ext_qsfin_channels", "ext_qsfin_cash_daily", "ext_qsfin_beef_daily", "ext_qsfin_vouchers",
                  "ext_qsfin_dd", "ext_qsfin_import_log", "ext_qsfin_stores", "ext_qsfin_sc_purchases",
                  "ext_qsfin_sc_cut_output", "ext_qsfin_transfer", "ext_qsfin_deliveries", "ext_qsfin_store_daily",
                  "ext_qsfin_store_params", "ext_qsfin_suppliers",
                  "ext_qsfin_po", "ext_qsfin_po_receive", "ext_qsfin_slaughter_order", "ext_qsfin_payment",
                  "ext_qsfin_proc_fee", "ext_qsfin_inventory_move", "ext_qsfin_inventory_count", "ext_qsfin_recon",
                  "ext_qsfin_payable_opening", "ext_qsfin_po_item", "ext_qsfin_animal"):
            cur.execute(f"DELETE FROM {t}")

    existing = cur.execute("SELECT COUNT(*) FROM ext_qsfin_params").fetchone()[0]
    if existing and not reset:
        return {"seeded": False, "params": existing}

    pm = {k: v for k, _g, _l, v, _u, _s, _n, _o in PARAMS}

    cur.execute("INSERT OR REPLACE INTO ext_qsfin_meta(key,value) VALUES(?,?)", ("store_name", "泉市鲜活牛肉店·临安示范店（示例）"))
    cur.execute("INSERT OR REPLACE INTO ext_qsfin_meta(key,value) VALUES(?,?)", ("period", "2026-12"))
    cur.execute("INSERT OR REPLACE INTO ext_qsfin_meta(key,value) VALUES(?,?)", ("version", VERSION))

    cur.executemany(
        "INSERT OR REPLACE INTO ext_qsfin_params(key,group_name,label,value,unit,status,note,sort) VALUES(?,?,?,?,?,?,?,?)",
        PARAMS,
    )
    cur.executemany(
        "INSERT OR REPLACE INTO ext_qsfin_cuts(name,price,net_rate,plate_g,tolerance_g,price_menu,exp_coef,cow_kg,status,sort) VALUES(?,?,?,?,?,?,?,?,?,?)",
        [(c[0], c[1], c[2], c[3], c[4], c[5], c[6], c[7], c[8], i + 1) for i, c in enumerate(CUTS)],
    )
    cur.executemany(
        "INSERT OR REPLACE INTO ext_qsfin_bom(code,name,cut,plate_g,sell_price,status,sort) VALUES(?,?,?,?,?,?,?)",
        [(b[0], b[1], b[2], b[3], b[4], "【调研参考价·待POS校准】", i + 1) for i, b in enumerate(BOM)],
    )
    cur.executemany(
        "INSERT OR REPLACE INTO ext_qsfin_recipe(code,ingredient,name,grams,price_per_kg,sort) VALUES(?,?,?,?,?,?)",
        [(r[0], r[2], r[1], r[3], r[4], i + 1) for i, r in enumerate(RECIPE)],
    )
    cur.executemany(
        "INSERT OR REPLACE INTO ext_qsfin_offcuts(item,kg,destination,price,doc,note,sort) VALUES(?,?,?,?,?,?,?)",
        [(o[0], o[1], o[2], o[3], o[4], o[5], i + 1) for i, o in enumerate(OFFCUTS)],
    )
    cur.executemany(
        "INSERT OR REPLACE INTO ext_qsfin_channels(name,share,discount,commission,traffic,food_rate,packaging,tax,sort) VALUES(?,?,?,?,?,?,?,?,?)",
        [(c[0], c[1], c[2], c[3], c[4], c[5], c[6], c[7], i + 1) for i, c in enumerate(CHANNELS)],
    )
    cur.execute("DELETE FROM ext_qsfin_sources")
    cur.executemany(
        "INSERT INTO ext_qsfin_sources(name,kind,target,dataset,note,status) VALUES(?,?,?,?,?,?)",
        SOURCES,
    )
    cur.execute("DELETE FROM ext_qsfin_dd")
    cur.executemany(
        "INSERT INTO ext_qsfin_dd(seq,dimension,item,risk,docs,period,interviewee,priority,status,source) VALUES(?,?,?,?,?,?,?,?,?,?)",
        [(d[0], d[1], d[2], d[3], d[4], d[5], d[6], d[7], "待填", d[8]) for d in DD_ITEMS],
    )

    # ---------------- mock 日清数据 ----------------
    cur.execute("DELETE FROM ext_qsfin_cash_daily")
    cur.execute("DELETE FROM ext_qsfin_beef_daily")
    cur.execute("DELETE FROM ext_qsfin_vouchers")

    rnd = random.Random(20261201)
    start = start or date(2026, 10, 1)
    cashiers = ["张三", "李四", "王五"]
    reviewers = ["陈财务", "周出纳"]

    totals = {"cash": 0, "beef": 0, "voucher": 0}
    for di in range(days):
        d = start + timedelta(days=di)
        ds = d.isoformat()
        wf = _weekend_factor(d)
        cashier = cashiers[di % len(cashiers)]
        reviewer = reviewers[di % len(reviewers)]

        # 资金日清：9 个通道
        for ci, (ch, base) in enumerate(CHANNEL_DAILY):
            recv = round(base * wf * (1 + rnd.uniform(-0.06, 0.06)))
            diff = 0.0
            reason = ""
            status = "已核对"
            memo = ""
            if ch == "现金" and rnd.random() < 0.35:
                diff = round(rnd.choice([-4, 2, -3, 5, -6]) * 1.0, 2)
                reason = "找零误差待查"
                status = "待处理"
            if ch == "抖音团购核销" and rnd.random() < 0.30:
                diff = -round(rnd.uniform(80, 190), 2)
                reason = "T+1 在途未到账"
                memo = "在途（T+1 到账）"
                status = "待处理"
            if ch == "外卖平台(美团/饿了么)" and rnd.random() < 0.25:
                diff = -round(rnd.uniform(5, 28), 2)
                reason = "平台佣金/补贴差额"
            if ch == "美团团购核销" and rnd.random() < 0.20:
                diff = -round(rnd.uniform(3, 18), 2)
                reason = "平台服务费差异"
            # 故意埋两条红灯（短款）
            if di == 4 and ch == "现金":
                diff = -86.4
                reason = "点钞短款，待查交接班"
                status = "待定性"
            if di == 9 and ch == "抖音团购核销":
                diff = -260.0
                reason = "核销流水与后台差额，超 7 天未到账"
                status = "待追偿"
            light = _light_cash(diff, recv, pm)
            cur.execute(
                "INSERT INTO ext_qsfin_cash_daily(date,shift,channel,receivable,received,diff,diff_rate,light,cashier,reviewer,reason,status,memo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ds, "晚班", ch, recv, round(recv + diff, 2), diff, round(diff / recv, 5) if recv else 0, light, cashier, reviewer, reason, status, memo),
            )
            totals["cash"] += 1
        # 私户收款：固定一条红灯重大风险
        if di == 2:
            cur.execute(
                "INSERT INTO ext_qsfin_cash_daily(date,shift,channel,receivable,received,diff,diff_rate,light,cashier,reviewer,reason,status,memo) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ds, "晚班", "个人收款码（私户）", 0, 480, 480, 0, "红", "王五", reviewer, "私户收款——重大风险事项，单独登记", "待定性", "未入公账，需报老板与财务负责人"),
            )
            totals["cash"] += 1

        # 牛肉食材日清：11 个部位
        for cut, base_in in CUT_DAILY_IN.items():
            crow = cur.execute("SELECT net_rate, price FROM ext_qsfin_cuts WHERE name=?", (cut,)).fetchone()
            std_rate = float(crow["net_rate"]) if crow else 1.0
            in_kg = round(base_in * wf * (1 + rnd.uniform(-0.10, 0.10)), 1)
            std_net = round(in_kg * std_rate, 2)
            dev = rnd.gauss(0, 0.010)
            # 埋 2 个出成红灯、若干黄灯
            k = (di * 7 + list(CUT_DAILY_IN).index(cut) * 3) % 23
            if k == 5:
                dev = -0.062
            elif k in (8, 15):
                dev = -0.024
            actual = round(std_net * (1 + dev), 2)
            yield_rate = round(actual / in_kg, 4) if in_kg else 0
            yield_dev = round(yield_rate - std_rate, 4)
            theory = round(std_net * (0.86 + rnd.uniform(-0.04, 0.04)), 2)
            loss_target = rnd.gauss(0.009, 0.0045)
            if (di + list(CUT_DAILY_IN).index(cut)) % 19 == 6:
                loss_target = 0.036
            loss_target = max(0.0, min(loss_target, 0.05))
            loss_kg = round(std_net * loss_target, 2)
            prev = cur.execute("SELECT close_kg FROM ext_qsfin_beef_daily WHERE cut=? ORDER BY date DESC LIMIT 1", (cut,)).fetchone()
            open_kg = round(float(prev["close_kg"]), 2) if prev else round(base_in * 0.25, 1)
            # 保证闭环：期末 = 期初 + 标准净料 − 理论销量 − 损耗
            close_kg = round(open_kg + std_net - theory - loss_kg, 2)
            if close_kg < 0:
                close_kg = 0.0
                loss_kg = round(open_kg + std_net - theory - close_kg, 2)
            loss_rate = round(loss_kg / std_net, 4) if std_net else 0
            light = _light_beef(loss_rate, yield_dev, pm)
            note = ""
            if light == "黄":
                note = rnd.choice(["修割偏厚，待复称", "理论销量口径待核", "盘点含在制未扣重", "供应商到货等级偏低"])
            elif light == "红":
                note = rnd.choice(["出成率异常，疑筋脂修过头/到货降级", "损耗超 3%，需查边角料去向", "盘点漏盘或 POS 克重与 BOM 不一致"])
            cur.execute(
                "INSERT INTO ext_qsfin_beef_daily(date,cut,open_kg,in_kg,doc_no,std_rate,std_net_kg,actual_kg,yield_rate,yield_dev,theory_kg,close_kg,loss_kg,loss_rate,light,note,reviewer) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ds, cut, open_kg, in_kg, f"TS-{d.strftime('%m%d')}", std_rate, std_net, actual, yield_rate, yield_dev, theory, close_kg, loss_kg, loss_rate, light, note, reviewer),
            )
            totals["beef"] += 1

        # 代金券核销
        for platform, coupon, face, paid, srate, trate, qlo, qhi in VOUCHER_TYPES:
            qty = rnd.randint(qlo, qhi)
            if wf > 1:
                qty = int(round(qty * 1.25))
            face_amount = face * qty
            paid_amount = paid * qty
            service_fee = round(paid_amount * srate, 2)
            talent_fee = round(paid_amount * trate * (1.0 if platform == "抖音" else 0.6), 2)
            net = round(paid_amount - service_fee - talent_fee, 2)
            diff = 0.0
            if rnd.random() < 0.12:
                diff = round(-rnd.uniform(1, 9), 2)
            bank = round(net + diff, 2)
            light = "绿" if abs(diff) <= 1 else ("黄" if abs(diff) <= 10 else "红")
            cur.execute(
                "INSERT INTO ext_qsfin_vouchers(date,platform,coupon,face,paid,discount,qty,face_amount,paid_amount,service_rate,service_fee,talent_rate,talent_fee,net,bank_received,bank_diff,light) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (ds, platform, coupon, face, paid, round(1 - paid / face, 4), qty, face_amount, paid_amount, srate, service_fee, trate, talent_fee, net, bank, diff, light),
            )
            totals["voucher"] += 1

    # ---------------- 供应链 + 多门店 mock ----------------
    import supply_seed  # noqa: E402

    sc = supply_seed.seed_supply(conn, days=days, start=start)
    return {"seeded": True, "days": days, **totals, **sc}
