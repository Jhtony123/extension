-- 泉市财务管理插件 · 本地 SQLite 表结构（仅本插件库）
CREATE TABLE IF NOT EXISTS ext_qsfin_meta (
  key TEXT PRIMARY KEY,
  value TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ext_qsfin_params (
  key TEXT PRIMARY KEY,
  group_name TEXT NOT NULL,
  label TEXT NOT NULL,
  value REAL NOT NULL DEFAULT 0,
  unit TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '【待实测校准】',
  note TEXT NOT NULL DEFAULT '',
  sort INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ext_qsfin_cuts (
  name TEXT PRIMARY KEY,
  price REAL NOT NULL DEFAULT 0,
  net_rate REAL NOT NULL DEFAULT 1,
  plate_g REAL NOT NULL DEFAULT 120,
  tolerance_g REAL NOT NULL DEFAULT 4,
  price_menu REAL NOT NULL DEFAULT 0,
  exp_coef REAL NOT NULL DEFAULT 1,
  cow_kg REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT '【调研推算·待实测】',
  sort INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ext_qsfin_bom (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  cut TEXT NOT NULL,
  plate_g REAL NOT NULL DEFAULT 120,
  sell_price REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT '【待实测校准】',
  sort INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ext_qsfin_recipe (
  code TEXT NOT NULL,
  ingredient TEXT NOT NULL,
  name TEXT NOT NULL,
  grams REAL NOT NULL DEFAULT 0,
  price_per_kg REAL NOT NULL DEFAULT 0,
  sort INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (code, ingredient)
);

CREATE TABLE IF NOT EXISTS ext_qsfin_offcuts (
  item TEXT PRIMARY KEY,
  kg REAL NOT NULL DEFAULT 0,
  destination TEXT NOT NULL DEFAULT '',
  price REAL NOT NULL DEFAULT 0,
  doc TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  sort INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ext_qsfin_channels (
  name TEXT PRIMARY KEY,
  share REAL NOT NULL DEFAULT 0,
  discount REAL NOT NULL DEFAULT 0,
  commission REAL NOT NULL DEFAULT 0,
  traffic REAL NOT NULL DEFAULT 0,
  food_rate REAL NOT NULL DEFAULT 0.41,
  packaging REAL NOT NULL DEFAULT 0,
  tax REAL NOT NULL DEFAULT 0.01,
  sort INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS ext_qsfin_cash_daily (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  shift TEXT NOT NULL DEFAULT '晚班',
  channel TEXT NOT NULL,
  receivable REAL NOT NULL DEFAULT 0,
  received REAL NOT NULL DEFAULT 0,
  diff REAL NOT NULL DEFAULT 0,
  diff_rate REAL NOT NULL DEFAULT 0,
  light TEXT NOT NULL DEFAULT '绿',
  cashier TEXT NOT NULL DEFAULT '',
  reviewer TEXT NOT NULL DEFAULT '',
  reason TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '已核对',
  memo TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_cash_date ON ext_qsfin_cash_daily(date);

CREATE TABLE IF NOT EXISTS ext_qsfin_beef_daily (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  cut TEXT NOT NULL,
  open_kg REAL NOT NULL DEFAULT 0,
  in_kg REAL NOT NULL DEFAULT 0,
  doc_no TEXT NOT NULL DEFAULT '',
  std_rate REAL NOT NULL DEFAULT 0,
  std_net_kg REAL NOT NULL DEFAULT 0,
  actual_kg REAL NOT NULL DEFAULT 0,
  yield_rate REAL NOT NULL DEFAULT 0,
  yield_dev REAL NOT NULL DEFAULT 0,
  theory_kg REAL NOT NULL DEFAULT 0,
  close_kg REAL NOT NULL DEFAULT 0,
  loss_kg REAL NOT NULL DEFAULT 0,
  loss_rate REAL NOT NULL DEFAULT 0,
  light TEXT NOT NULL DEFAULT '绿',
  note TEXT NOT NULL DEFAULT '',
  reviewer TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_beef_date ON ext_qsfin_beef_daily(date);

CREATE TABLE IF NOT EXISTS ext_qsfin_vouchers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  platform TEXT NOT NULL,
  coupon TEXT NOT NULL,
  face REAL NOT NULL DEFAULT 0,
  paid REAL NOT NULL DEFAULT 0,
  discount REAL NOT NULL DEFAULT 0,
  qty INTEGER NOT NULL DEFAULT 0,
  face_amount REAL NOT NULL DEFAULT 0,
  paid_amount REAL NOT NULL DEFAULT 0,
  service_rate REAL NOT NULL DEFAULT 0,
  service_fee REAL NOT NULL DEFAULT 0,
  talent_rate REAL NOT NULL DEFAULT 0,
  talent_fee REAL NOT NULL DEFAULT 0,
  net REAL NOT NULL DEFAULT 0,
  bank_received REAL NOT NULL DEFAULT 0,
  bank_diff REAL NOT NULL DEFAULT 0,
  light TEXT NOT NULL DEFAULT '绿'
);

CREATE TABLE IF NOT EXISTS ext_qsfin_dd (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  seq INTEGER NOT NULL DEFAULT 0,
  dimension TEXT NOT NULL DEFAULT '',
  item TEXT NOT NULL DEFAULT '',
  risk TEXT NOT NULL DEFAULT '',
  docs TEXT NOT NULL DEFAULT '',
  period TEXT NOT NULL DEFAULT '',
  interviewee TEXT NOT NULL DEFAULT '',
  priority TEXT NOT NULL DEFAULT 'P1',
  status TEXT NOT NULL DEFAULT '待填',
  source TEXT NOT NULL DEFAULT '核心17项',
  finding TEXT NOT NULL DEFAULT '',
  risk_level TEXT NOT NULL DEFAULT '待评',
  action TEXT NOT NULL DEFAULT '',
  owner TEXT NOT NULL DEFAULT '',
  due_date TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ext_qsfin_sources (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'csv',
  target TEXT NOT NULL DEFAULT '',
  dataset TEXT NOT NULL DEFAULT '',
  last_import TEXT NOT NULL DEFAULT '',
  rows INTEGER NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT '示例/待接入',
  note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ext_qsfin_import_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  dataset TEXT NOT NULL,
  rows INTEGER NOT NULL DEFAULT 0,
  mode TEXT NOT NULL DEFAULT 'replace',
  note TEXT NOT NULL DEFAULT ''
);

-- ================= 供应链 + 多门店（v0.2 业务模式） =================
CREATE TABLE IF NOT EXISTS ext_qsfin_stores (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  area TEXT NOT NULL DEFAULT '',
  seats INTEGER NOT NULL DEFAULT 80,
  open_date TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '营业中',
  manager TEXT NOT NULL DEFAULT '',
  rent REAL NOT NULL DEFAULT 0,
  labor REAL NOT NULL DEFAULT 0,
  other_fixed REAL NOT NULL DEFAULT 0,
  area_m2 REAL NOT NULL DEFAULT 0,
  address TEXT NOT NULL DEFAULT '',
  decoration REAL NOT NULL DEFAULT 0,
  deposit REAL NOT NULL DEFAULT 0,
  tables INTEGER NOT NULL DEFAULT 0,
  sort INTEGER NOT NULL DEFAULT 0
);

-- 门店日报（日维度录入：营业额 / 客流）
CREATE TABLE IF NOT EXISTS ext_qsfin_store_daily (
  date TEXT NOT NULL,
  store_code TEXT NOT NULL,
  revenue REAL NOT NULL DEFAULT 0,
  guests INTEGER NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (date, store_code)
);
CREATE INDEX IF NOT EXISTS idx_qsfin_sd_date ON ext_qsfin_store_daily(date);

CREATE TABLE IF NOT EXISTS ext_qsfin_sc_purchases (
  batch_no TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  supplier TEXT NOT NULL DEFAULT '',
  carcass_kg REAL NOT NULL DEFAULT 0,
  unit_price REAL NOT NULL DEFAULT 0,
  total_cost REAL NOT NULL DEFAULT 0,
  processing_rate REAL NOT NULL DEFAULT 0,
  processing_fee REAL NOT NULL DEFAULT 0,
  offcut_kg REAL NOT NULL DEFAULT 0,
  meatball_kg REAL NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  source_code TEXT NOT NULL DEFAULT '',
  source_name TEXT NOT NULL DEFAULT '',
  slaughter_house_code TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_sc_date ON ext_qsfin_sc_purchases(date);

CREATE TABLE IF NOT EXISTS ext_qsfin_sc_cut_output (
  batch_no TEXT NOT NULL,
  cut TEXT NOT NULL,
  kg REAL NOT NULL DEFAULT 0,
  PRIMARY KEY (batch_no, cut)
);

CREATE TABLE IF NOT EXISTS ext_qsfin_transfer (
  cut TEXT PRIMARY KEY,
  price REAL NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ext_qsfin_deliveries (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  slot TEXT NOT NULL,
  store_code TEXT NOT NULL,
  cut TEXT NOT NULL,
  kg REAL NOT NULL DEFAULT 0,
  price REAL NOT NULL DEFAULT 0,
  amount REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT '已签收'
);
CREATE INDEX IF NOT EXISTS idx_qsfin_deliv_date ON ext_qsfin_deliveries(date, store_code);


-- 非销售耗用（福利/招待/报损）调拨登记：从异常损耗中剥离，避免把管理性耗用算成「黑洞」
CREATE TABLE IF NOT EXISTS ext_qsfin_non_sales (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL,
  cut TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT '报损',
  kg REAL NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_ns_date ON ext_qsfin_non_sales(date);


-- 供应商主数据（屠宰场 / 牛肉批发 / 蔬菜 / 冻品 / 酒水 / 包材 / 设备 / 物业 等全部类型）
CREATE TABLE IF NOT EXISTS ext_qsfin_suppliers (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  supplier_type TEXT NOT NULL DEFAULT '其他',
  main_items TEXT NOT NULL DEFAULT '',
  contact TEXT NOT NULL DEFAULT '',
  phone TEXT NOT NULL DEFAULT '',
  address TEXT NOT NULL DEFAULT '',
  settlement TEXT NOT NULL DEFAULT '月结',
  credit_days INTEGER NOT NULL DEFAULT 0,
  invoice_type TEXT NOT NULL DEFAULT '',
  tax_rate REAL NOT NULL DEFAULT 0,
  tax_no TEXT NOT NULL DEFAULT '',
  bank_account TEXT NOT NULL DEFAULT '',
  contract_no TEXT NOT NULL DEFAULT '',
  contract_start TEXT NOT NULL DEFAULT '',
  contract_end TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '合作中',
  rating TEXT NOT NULL DEFAULT 'B',
  owner TEXT NOT NULL DEFAULT '',
  first_deal_date TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  sort INTEGER NOT NULL DEFAULT 0
);


-- 门店级经营参数覆盖（每个门店成本/客单/翻台不同）：存在则覆盖集团统一参数，删除即继承
CREATE TABLE IF NOT EXISTS ext_qsfin_store_params (
  store_code TEXT NOT NULL,
  key TEXT NOT NULL,
  value REAL NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (store_code, key)
);

-- ================= 采购闭环（P1） =================
CREATE TABLE IF NOT EXISTS ext_qsfin_po (
  po_no TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  supplier_code TEXT NOT NULL DEFAULT '',
  supplier TEXT NOT NULL DEFAULT '',
  head_count INTEGER NOT NULL DEFAULT 0,
  est_weight_kg REAL NOT NULL DEFAULT 0,
  pricing_mode TEXT NOT NULL DEFAULT 'per_kg_live',   -- per_kg_live | per_head
  price REAL NOT NULL DEFAULT 0,                       -- 元/kg 活重 或 元/头
  amount REAL NOT NULL DEFAULT 0,                      -- 应付金额（验收后回写实收）
  live_weight_kg REAL NOT NULL DEFAULT 0,             -- 累计验收活重（验收后回写）
  slaughter_house_code TEXT NOT NULL DEFAULT '',
  agreed_proc_rate REAL NOT NULL DEFAULT 0,           -- 约定加工费 元/kg 胴体
  freight_bearer TEXT NOT NULL DEFAULT '我方',         -- 我方 | 供方 | 各半
  deposit_ratio REAL NOT NULL DEFAULT 0.3,            -- 定金比例
  credit_days INTEGER NOT NULL DEFAULT 7,
  status TEXT NOT NULL DEFAULT 'ORDERED',             -- 推导值，见实施方案 2.3
  operator TEXT NOT NULL DEFAULT '',
  source_no TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  po_type TEXT NOT NULL DEFAULT 'LIVE'                                 -- LIVE 活牛 | MATERIAL 物料（配菜/酱料/包材…）
);
-- 注：po_type 索引在 seed_mock._migrate 里补列后再建（旧库此时还没这一列，放这里会报 no such column）

-- 物料采购订单明细（po_type=MATERIAL 时使用；活牛单不用此表）
CREATE TABLE IF NOT EXISTS ext_qsfin_po_item (
  po_no TEXT NOT NULL,
  line_no INTEGER NOT NULL DEFAULT 1,
  item TEXT NOT NULL DEFAULT '',          -- 物料名称，如 牛骨清汤底料 / 沙茶酱 / 打包盒
  spec TEXT NOT NULL DEFAULT '',          -- 规格，如 5kg/桶
  unit TEXT NOT NULL DEFAULT 'kg',
  qty REAL NOT NULL DEFAULT 0,
  unit_price REAL NOT NULL DEFAULT 0,
  amount REAL NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT '',
  PRIMARY KEY (po_no, line_no)
);
CREATE INDEX IF NOT EXISTS idx_qsfin_po_date ON ext_qsfin_po(date);

-- 牛只台账（逐头）：活牛阶段唯一身份（耳标号，未填则自动占位号 PO-261214-01-01）→ 送宰 → 分割批次
CREATE TABLE IF NOT EXISTS ext_qsfin_animal (
  animal_no TEXT PRIMARY KEY,                 -- 唯一编号：自动占位号（PO 号-序号），耳标另记 ear_tag
  po_no TEXT NOT NULL DEFAULT '',
  seq INTEGER NOT NULL DEFAULT 0,             -- 该 PO 内第几头
  ear_tag TEXT NOT NULL DEFAULT '',           -- 耳标号（国家耳标 / 牧场耳号）
  recv_no TEXT NOT NULL DEFAULT '',           -- 验收单（空=在途）
  live_weight_kg REAL NOT NULL DEFAULT 0,     -- 逐头活重
  slaughter_no TEXT NOT NULL DEFAULT '',      -- 送宰单（空=待宰）
  batch_no TEXT NOT NULL DEFAULT '',          -- 分割批次（空=在屠）
  carcass_kg REAL NOT NULL DEFAULT 0,         -- 逐头胴体重
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_animal_po ON ext_qsfin_animal(po_no);
CREATE INDEX IF NOT EXISTS idx_qsfin_animal_batch ON ext_qsfin_animal(batch_no);

CREATE TABLE IF NOT EXISTS ext_qsfin_po_receive (
  recv_no TEXT PRIMARY KEY,
  po_no TEXT NOT NULL,
  date TEXT NOT NULL,
  head_count INTEGER NOT NULL DEFAULT 0,
  live_weight_kg REAL NOT NULL DEFAULT 0,
  price REAL NOT NULL DEFAULT 0,
  amount REAL NOT NULL DEFAULT 0,
  quarantine_no TEXT NOT NULL DEFAULT '',
  weight_diff_rate REAL NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_recv_po ON ext_qsfin_po_receive(po_no);

CREATE TABLE IF NOT EXISTS ext_qsfin_slaughter_order (
  slaughter_no TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  po_no TEXT NOT NULL DEFAULT '',
  head_count INTEGER NOT NULL DEFAULT 0,
  slaughter_house_code TEXT NOT NULL DEFAULT '',
  carrier TEXT NOT NULL DEFAULT '',
  freight REAL NOT NULL DEFAULT 0,
  eta_time TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '已送宰',
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_sl_order_po ON ext_qsfin_slaughter_order(po_no);

CREATE TABLE IF NOT EXISTS ext_qsfin_payment (
  pay_no TEXT PRIMARY KEY,
  date TEXT NOT NULL,
  payee_type TEXT NOT NULL DEFAULT 'supplier',         -- supplier | slaughter | logistics
  payee_code TEXT NOT NULL DEFAULT '',
  payee_name TEXT NOT NULL DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'DEPOSIT',                -- DEPOSIT | BALANCE | PROC | FREIGHT | OTHER
  doc_no TEXT NOT NULL DEFAULT '',                     -- PO 号 / 送宰单号 / 加工费结算单号
  amount REAL NOT NULL DEFAULT 0,
  method TEXT NOT NULL DEFAULT '银行转账',
  bank_ref TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '已付',                 -- 已付 | 已冲销
  operator TEXT NOT NULL DEFAULT '',                   -- 登记人
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_pay_doc ON ext_qsfin_payment(doc_no);
CREATE INDEX IF NOT EXISTS idx_qsfin_pay_date ON ext_qsfin_payment(date);

-- P2/P3 空表（只建表，P1 不写数据）
CREATE TABLE IF NOT EXISTS ext_qsfin_proc_fee (
  fee_no TEXT PRIMARY KEY,
  date TEXT NOT NULL DEFAULT '',
  slaughter_no TEXT NOT NULL DEFAULT '',
  batch_no TEXT NOT NULL DEFAULT '',
  slaughter_house_code TEXT NOT NULL DEFAULT '',
  carcass_kg REAL NOT NULL DEFAULT 0,
  rate_per_kg REAL NOT NULL DEFAULT 0,
  per_head_fee REAL NOT NULL DEFAULT 0,
  extras REAL NOT NULL DEFAULT 0,
  amount REAL NOT NULL DEFAULT 0,
  tax REAL NOT NULL DEFAULT 0,
  deviation_rate REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ext_qsfin_inventory_move (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT NOT NULL DEFAULT '',
  doc_type TEXT NOT NULL DEFAULT '',
  doc_no TEXT NOT NULL DEFAULT '',
  warehouse TEXT NOT NULL DEFAULT '总仓',
  store_code TEXT NOT NULL DEFAULT '',
  batch_no TEXT NOT NULL DEFAULT '',
  item_type TEXT NOT NULL DEFAULT '',
  item TEXT NOT NULL DEFAULT '',
  qty_kg REAL NOT NULL DEFAULT 0,
  direction INTEGER NOT NULL DEFAULT 1,
  unit_cost REAL NOT NULL DEFAULT 0,
  amount REAL NOT NULL DEFAULT 0,
  note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_qsfin_inv_batch ON ext_qsfin_inventory_move(batch_no);
CREATE INDEX IF NOT EXISTS idx_qsfin_inv_date ON ext_qsfin_inventory_move(date);

CREATE TABLE IF NOT EXISTS ext_qsfin_inventory_count (
  count_no TEXT PRIMARY KEY,
  date TEXT NOT NULL DEFAULT '',
  warehouse TEXT NOT NULL DEFAULT '',
  store_code TEXT NOT NULL DEFAULT '',
  item TEXT NOT NULL DEFAULT '',
  book_kg REAL NOT NULL DEFAULT 0,
  actual_kg REAL NOT NULL DEFAULT 0,
  diff_kg REAL NOT NULL DEFAULT 0,
  diff_amount REAL NOT NULL DEFAULT 0,
  status TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS ext_qsfin_recon (
  recon_no TEXT PRIMARY KEY,
  period TEXT NOT NULL DEFAULT '',
  party_type TEXT NOT NULL DEFAULT '',
  party_code TEXT NOT NULL DEFAULT '',
  our_amount REAL NOT NULL DEFAULT 0,
  party_amount REAL NOT NULL DEFAULT 0,
  diff REAL NOT NULL DEFAULT 0,
  diff_reason TEXT NOT NULL DEFAULT '',
  status TEXT NOT NULL DEFAULT '待核'
);

-- P2 供应商应付期初（可维护）
CREATE TABLE IF NOT EXISTS ext_qsfin_payable_opening (
  supplier_code TEXT PRIMARY KEY,
  supplier_name TEXT NOT NULL DEFAULT '',
  opening_amount REAL NOT NULL DEFAULT 0,
  opening_date TEXT NOT NULL DEFAULT '',
  note TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL DEFAULT ''
);
