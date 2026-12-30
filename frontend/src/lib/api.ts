/**
 * API-клиент для нового бэкенда СметаЭксперт v2.0.
 *
 * Все маршруты бэкенда живут под /api/checks и проксируются на FastAPI
 * через next.config.ts rewrites, поэтому используем относительные пути.
 */

// ---- Типы ответов бэкенда (соответствуют app/validators/engine.py) ----

const API_BASE = process.env.NEXT_PUBLIC_API_URL || "";


export interface AuditRule {
  code: string;
  name: string;
  stage: string;
  group: string;
}

export interface AuditIssue {
  rule_code: string;
  stage: string;
  group: string;
  filename: string;
  doc_type: string; // ЛСР | ОСР | ССРСС | КА | ВОР | ""
  smeta_num: string;
  position: string;
  check_name: string;
  description: string;
  expected: string;
  actual: string;
  severity: "Ошибка" | "Замечание" | "Уведомление";
}

export interface DocCosts {
  total?: number;
  building?: number;
  mounting?: number;
  equipment?: number;
  other?: number;
  idle_total?: number;
  has_idle?: boolean;
  /* ЛСР БИМ: стоимость в рублях + элементы затрат. */
  total_rub?: number; total_base_rub?: number;
  building_rub?: number; building_base_rub?: number;
  mounting_rub?: number; mounting_base_rub?: number;
  equipment_rub?: number; equipment_base_rub?: number;
  other_rub?: number; other_base_rub?: number;
  direct_rub?: number; direct_base_rub?: number;
  ot_rub?: number; ot_base_rub?: number;
  otm_rub?: number; otm_base_rub?: number;
  fot_rub?: number; fot_base_rub?: number;
  nr_rub?: number; nr_base_rub?: number;
  sp_rub?: number; sp_base_rub?: number;
  mach_rub?: number; mat_rub?: number;
  zt_total?: number; ztm_total?: number;
  mach_index?: number; mat_index?: number; equip_index?: number;
}

export interface DocItem {
  num?: string;
  code?: string;
  name?: string;
  unit?: string;
  qty?: number;
  total_base?: number;
  total_cur?: number;
  total?: number;
  is_work?: boolean;
  is_sub_resource?: boolean;
  vor_links?: { file: string; pos: string }[];
  has_unlinked_refined?: boolean;
  reason?: string;
  short_num?: string;
  est_type?: string;
  link_file?: string;
  type?: string;
  res_type?: string;
  offers_count?: number;
  has_client_letter?: boolean;
  /** КАЦ: раздел, к которому относится позиция */
  section_num?: string;
  section_name?: string;
  is_fsbc?: boolean;
  /** КАЦ: коммерческие предложения позиции */
  offers?: KacOffer[];
  winner_offer?: KacOffer | null;
}

/* ===== КАЦ: выходная форма по шаблону MarketAnalysis-4_02 ===== */

/** Коммерческое предложение позиции КАЦ. */
export interface KacOffer {
  offer_num?: string;
  offer_code?: string;
  offer_name?: string;
  offer_unit?: string;
  offer_date?: string;
  offer_date_quarter?: string;
  company_name?: string;
  inn?: string;
  kpp?: string;
  status?: string;
  store_place?: string;
  company_region?: string;
  offer_with_vat?: number;
  percent_vat?: number;
  offer_without_vat?: number;
  offer_unit_without_vat?: number;
  estimate_without_vat?: number;
  deflation_coefficient?: number;
  offer_unit_formula?: string;
  delivery_terms_code?: string;
  transportation?: { percent?: number; price?: number };
  storage?: { percent?: number; price?: number };
  expenses?: { num?: string; type?: string; price?: number; percent?: number }[];
  expenses_total?: number;
  link_files?: string[];
  link_details?: { file: string; page: string }[];
  is_winner?: boolean;
}

/** Регион объекта строительства из КАЦ. */
export interface KacRegion {
  state?: string;
  region_code?: string;
  region_name?: string;
  sub_region_code?: string;
  sub_region_name?: string;
}

/** Раздел КАЦ. */
export interface KacSection {
  num?: string;
  name?: string;
  items_count?: number;
}

/* ===== ОСР: выходная форма по шаблону ObjectEstimate-3_01 ===== */

/** Составляющие стоимости (графы 4–8 ОСР). */
export interface OsrPriceEl {
  building?: number;
  mounting?: number;
  equipment?: number;
  other?: number;
  total?: number;
}

/** Строка ОСР: позиция (ЛСР/ОСР) или дополнение. */
export interface OsrPosition extends OsrPriceEl {
  row_type?: string;
  num?: string;
  name?: string;
  reason?: string;
  link?: string;
}

/** Выходная форма ОСР. */
export interface OsrData {
  num?: string;
  name?: string;
  region?: string;
  sub_region?: string;
  reason?: string;
  quantity?: number;
  price_per_unit?: number;
  quantity_unit?: string;
  created?: string;
  approved?: string;
  price_level?: { year?: string; quarter?: string; basic_price?: boolean } | null;
  summary?: OsrPriceEl | null;
  positions: OsrPosition[];
  subtotals: {
    sub_summary_1?: OsrPriceEl | null;
    temp_buildings?: OsrPosition[];
    sub_summary_2?: OsrPriceEl | null;
    additions?: OsrPosition[];
    sub_summary_3?: OsrPriceEl | null;
    extra?: OsrPosition[];
    sub_summary_4?: OsrPriceEl | null;
    quantity?: number;
    price_per_unit?: number;
  };
  signatures?: { role: string; name?: string; position?: string; department?: string }[];
}

/* ===== ВОР: выходная форма по шаблону QuantityTakeoff-3_01 ===== */

/** Ссылка позиции ВОР на обосновывающий документ. */
export interface VorLink {
  file?: string;
  page?: string;
  page_desc?: string;
}

/** Строка ВОР: работа / оборудование / ресурс. */
export interface VorItem {
  num?: string;
  type?: string;
  name?: string;
  unit?: string;
  qty?: number;
  formula?: string;
  /** Ссылки на обоснование: файл, страницы, описание. */
  raw_links?: VorLink[];
  linked_files?: { file?: string; page?: string; page_desc?: string }[];
  comment?: string;
  is_sub_resource?: boolean;
}

/** Раздел ВОР. */
export interface VorSection {
  num?: string;
  name?: string;
  items: VorItem[];
}

/** Выходная форма ВОР. */
export interface VorData {
  full_num?: string;
  reason?: string;
  construction_name?: string;
  object_name?: string;
  date?: string;
  signatures: { role: string; name?: string; position?: string }[];
  files: { id?: string; filename?: string }[];
  sections: VorSection[];
}

/* ===== ЛСР БИМ: выходная форма по шаблону LocalEstimateBaseIndexMethod-3_01 ===== */

/** Раздел ЛСР БИМ: итоги (SectionPrice) лежат на разделе плоскими полями. */
export interface BimSection {
  num: string;
  name?: string;
  items?: BimItem[];
  total_base?: number; total_cur?: number;
  direct_base?: number; direct_cur?: number;
  ot_base?: number; ot_cur?: number;
  otm_base?: number; otm_cur?: number;
  fot_base?: number; fot_cur?: number;
  nr_base?: number; nr_cur?: number;
  sp_base?: number; sp_cur?: number;
  mach_base?: number; mach_cur?: number;
  mat_base?: number; mat_cur?: number;
  equip_base?: number; equip_cur?: number;
  other_base?: number; other_cur?: number;
  zt?: number; ztm?: number;
  blocks?: Record<string, BimPriceBlock>;
}

/** Элемент затрат / ресурс внутри позиции БИМ. */
export interface BimResource {
  res_type?: string; num?: string; code?: string; name?: string; unit?: string;
  qty?: number; qty_per_unit?: number; qty_formula?: string;
  price_base_unit?: number; price_cur_unit?: number;
  total_base?: number; total_cur?: number; index?: number;
  is_unaccounted?: boolean; transport_cur?: number;
}

/** Позиция ЛСР БИМ: расценка (Cost) или отдельный ресурс (Material/Equipment/...). */
export interface BimItem {
  item_kind?: string; is_work?: boolean; res_type?: string;
  num?: string; prefix?: string; raw_code?: string; code?: string; name?: string; unit?: string;
  section_num?: string; section_name?: string;
  qty?: number; qty_unit?: number; qty_formula?: string;
  work_type?: string; summary_type?: string;
  unit_pz?: number; unit_ot?: number; unit_otm?: number; unit_em?: number; unit_mat?: number;
  unit_zt?: number; unit_ztm?: number; zt?: number; ztm?: number;
  direct_base?: number; direct_cur?: number;
  ot_base?: number; ot_cur?: number;
  otm_base?: number; otm_cur?: number;
  em_base?: number; em_cur?: number;
  mat_base?: number; mat_cur?: number;
  fot_base?: number; fot_cur?: number;
  nr_base?: number; nr_cur?: number;
  sp_base?: number; sp_cur?: number;
  total_base?: number; total_cur?: number;
  item_total_base?: number; item_total_cur?: number;
  qty_per_unit?: number; price_base_unit?: number; price_cur_unit?: number;
  index?: number; index_val?: number;
  indices_map?: Record<string, number>;
  indices?: { type?: string; value?: number }[];
  final_coefs?: Record<string, number>;
  nr?: BimNrSp | null;
  sp?: BimNrSp | null;
  resources?: BimResource[];
  idle_percent?: number; load_percent?: number;
}

/** НР или СП позиции БИМ. */
export interface BimNrSp {
  code?: string; name?: string; target?: string;
  rate?: number; base_rate?: number;
  value_base?: number; value_cur?: number;
  coeff_reasons?: string;
}

/** Блок итогов БИМ (Total/Price/Direct/WorkersSalary/.../Overhead/Profit). */
export interface BimPriceBlock {
  total_base?: number; total_cur?: number;
  price_base?: number; price_cur?: number;
  direct_base?: number; direct_cur?: number;
  ot_base?: number; ot_cur?: number;
  otm_base?: number; otm_cur?: number;
  fot_base?: number; fot_cur?: number;
  nr_base?: number; nr_cur?: number;
  sp_base?: number; sp_cur?: number;
  mach_base?: number; mach_cur?: number;
  mat_base?: number; mat_cur?: number;
  equip_base?: number; equip_cur?: number;
  other_base?: number; other_cur?: number;
  idle_base?: number; idle_cur?: number;
  load_base?: number; load_cur?: number;
  zt?: number; ztm?: number;
}

/** EstimatePrice целиком: сводка + разбивка по видам работ. */
export interface BimPriceContainer extends BimPriceBlock {
  blocks?: Record<string, BimPriceBlock>;
  building_base?: number; building_cur?: number;
  mounting_base?: number; mounting_cur?: number;
  equip_base?: number; equip_cur?: number;
}

export interface PackageDocument {
  doc_type: "ЛСР" | "ОСР" | "ССРСС" | "ВОР" | "КА" | "ПЗ сметная" | "ПЗ проектная" | string;
  method?: string; // для ЛСР: БИМ | РИМ
  filename: string;
  short_num?: string;
  full_num?: string;
  name?: string;
  construction_name?: string;
  object_name?: string;
  reason?: string;
  price_level?: string;
  current_price_level?: string;
  costs?: DocCosts;
  items?: DocItem[];
  pz?: PzData;
  pzp?: PzpData;
  ssr?: SsrData;
  rim?: RimData | null;
  sections?: RimSection[];
  project_documents?: PzProjectDocument[];
  /** КАЦ (MarketAnalysis-4_02): уровень цен, нормативная база, регион, разделы */
  price_date?: string;
  ka_price_level?: { year?: string; month?: string; day?: string; quarter?: string; note?: string } | null;
  ka_legal?: { name?: string; type?: string; num?: string; orders?: string; date?: string } | null;
  ka_region?: KacRegion | null;
  kac_sections?: KacSection[];
  export_datetime?: string;
  signatories?: { role?: string; fio?: string; position?: string; department?: string }[];
  /** ОСР (ObjectEstimate-3_01): шапка, позиции, итоги, подписи. */
  osr?: OsrData | null;
  /** ВОР (QuantityTakeoff-3_01): шапка, разделы, позиции. */
  vor?: VorData | null;
  /** ЛСР БИМ: итоги сметы (EstimatePrice) и реквизиты шапки выходной формы. */
  estimate_price?: BimPriceContainer;
  soft?: string;
  legal_main?: RimLegalPart | null;
  legal_metodology?: RimLegalPart | null;
  legal_overheads?: RimLegalPart | null;
  legal_profits?: RimLegalPart | null;
  legal_indexes?: RimLegalPart | null;
  salary?: string;
  region?: string;
  subregion?: string;
  price_zone?: string;
  compose_fio?: string;
  verify_fio?: string;
  base_price_date?: string;
}

/* ===== ЛСР РИМ: выходная форма по шаблону LocalEstimateResourceIndexMethod-3_01 ===== */

/** Раздел ЛСР РИМ для выходной формы. */
export interface RimSection {
  num: string;
  name?: string;
  rim_price?: RimPriceBlock;
  items: RimItem[];
}

/** Коэффициент НР / СП: обоснование, норма %, итоговая стоимость. */
export interface RimNrSp {
  code?: string;
  name?: string;
  rate?: number; // ValueTotal, %
  base_rate?: number; // Value, %
  final_coef?: number;
  value_cur?: number; // PriceCur
  coeff_reasons?: string;
}

/** Ресурс позиции ЛСР РИМ (рабочий / машина / материал / оборудование). */
export interface RimResource {
  res_type: string; // Worker | Machine | Material | Equipment | Transport
  num?: string;
  code?: string;
  name?: string;
  unit?: string;
  qty_per_unit?: number;
  qty?: number;
  price_base_unit?: number;
  price_cur_unit?: number;
  coeff_qty?: number;
  coeff_price?: number;
  total_cur?: number;
  index?: number;
  is_unaccounted?: boolean;
  is_refined_override?: boolean;
  machinist?: {
    code?: string;
    grade?: string;
    qty_per_unit?: number;
    qty?: number;
    unit?: string;
    price_base_unit?: number;
    price_cur_unit?: number;
    total_cur?: number;
    coeff_qty?: number;
    coeff_price?: number;
  } | null;
}

/** Позиция ЛСР РИМ для выходной формы. */
export interface RimItem {
  num?: string;
  code?: string;
  name?: string;
  unit?: string;
  qty?: number;
  qty_unit?: number;
  qty_formula?: string;
  fot_cur?: number;
  zt?: number;
  ztm?: number;
  unit_zt?: number;
  unit_ztm?: number;
  coef_rows?: { reason?: string; name?: string; values: { target: string; value: number }[] }[];
  final_coef_formulas?: string[];
  ot_cur?: number;
  em_cur?: number;
  otm_cur?: number;
  mat_cur?: number;
  direct_cur?: number;
  total_cur?: number;
  qty_per_unit?: number;
  price_base_unit?: number;
  price_cur_unit?: number;
  coeff_qty?: number;
  coeff_price?: number;
  index?: number;
  transport_cur?: number;
  is_work?: boolean;
  res_type?: string;
  nr?: RimNrSp | null;
  sp?: RimNrSp | null;
  resources?: RimResource[];
  vor_links?: { file: string; pos: string }[];
}

/** Итоги блока EstimatePrice / SectionPrice ЛСР РИМ (руб.). */
export interface RimPriceBlock {
  total?: number;
  price?: number;
  external?: number;
  direct?: number;
  ot?: number;
  em?: number;
  otm?: number;
  fot?: number;
  nr?: number;
  sp?: number;
  transport?: number;
  mat?: number;
  mat_price?: number;
  mat_transport?: number;
  mat_external?: number;
  equip_total?: number;
  equip_price?: number;
  equip_transport?: number;
  equip_external?: number;
  building_total?: number;
  mounting_total?: number;
  building?: RimPriceBlock;
  mounting?: RimPriceBlock;
  summary?: RimPriceBlock;
  equipment?: RimPriceBlock;
  other?: number;
  other_total?: number;
  other_works?: RimPriceBlock;
  zt?: number;
  ztm?: number;
}

/** Часть блока Legal шапки формы ЛСР РИМ. */
export interface RimLegalPart {
  name?: string;
  orders?: string;
  reg_num?: string;
  reg_date?: string;
}

/** Шапка и итоги выходной формы ЛСР РИМ. */
export interface RimData {
  soft?: string;
  export_datetime?: string;
  legal_main?: RimLegalPart;
  legal_metodology?: RimLegalPart;
  legal_overheads?: RimLegalPart;
  legal_profits?: RimLegalPart;
  legal_indexes?: RimLegalPart;
  salary?: string;
  region?: string;
  subregion?: string;
  price_level_cur?: string;
  price_level_base?: string;
  estimate_num?: string;
  estimate_name?: string;
  reason?: string;
  price?: RimPriceBlock;
  commissioning?: {
    idle?: { total: number; items: { code: string; name: string; unit: string; qty: number; price: number }[] };
    underload?: { total: number; items: { code: string; name: string; unit: string; qty: number; price: number }[] };
  };
  compose_fio?: string;
  verify_fio?: string;
}

/** Стоимости строки / итога ССРСС (графы 4–8 формы сводного сметного расчета). */
export interface SsrTotals {
  building: number;
  mounting: number;
  equipment: number;
  other: number;
  total: number;
}

/** Строка главы ССРСС (ЛСР / ОСР / СР / ДЗ). */
export interface SsrRow extends SsrTotals {
  kind: string;
  num?: string;
  reason?: string;
  name?: string;
  link?: string;
  short_num?: string;
}

/** Глава ССРСС (1–14) со строками и итогами. */
export interface SsrChapter {
  num: number;
  name?: string;
  custom_name?: string;
  rows: SsrRow[];
  summary: SsrTotals;
  sub_summary: SsrTotals | null;
}

/** Выходная форма сводного сметного расчета стоимости строительства (ССРСС). */
export interface SsrData {
  customer?: string;
  price_year?: string;
  price_quarter?: string;
  basic_price?: boolean;
  created?: string;
  approved?: string;
  chapters: SsrChapter[];
  grand_total: SsrTotals;
  signatures?: { role: string; name?: string; position?: string; department?: string }[];
}

/** Проектный документ в составе ПЗ (ProjectDocumentationContent/ProjectDocument). */
export interface PzProjectDocument {
  guid?: string;
  doc_type?: string;
  doc_code?: string;
  doc_name?: string;
  filename?: string;
  total_cost?: number;
}

/** Структурированные данные Пояснительной записки к сметной документации. */
export interface PzData {
  object?: {
    kind?: string;
    name?: string;
    construction_type?: string;
    address?: Record<string, string>;
    functions_note?: string;
    functions_class?: string;
    tei?: { name: string; measure: string; value: string; old_value?: string; unit_cost?: number; main: boolean }[];
    resources?: { name: string; measure: string; value: string }[];
  };
  finance_sources?: { kind: string; level: string; ratio?: number }[];
  legal?: { group: string; name: string; norm_type?: string; num?: string; date?: string; orders?: string; rate?: string; item_number?: string }[];
  coefficients?: { name: string; reason?: string; values: Record<string, string> }[];
  basic_price_level?: string;
  current_price_level?: string;
  calculation_method?: string;
  cost_summary?: Record<string, number>;
  signatures?: { compose?: { name?: string; position?: string }; verify?: { name?: string; position?: string } };
  is_correction?: boolean;
  designer_note?: string[];
  project_documents?: PzProjectDocument[];
}

/** Раздел проектной документации в ПЗ проектной (SectionN). */
export interface PzpSectionData {
  num: string;
  name: string;
  not_developed: boolean;
  groups: { label: string; docs: PzpDocument[] }[];
}

/** Документ в составе раздела ПЗ проектной (tProjectDocument). */
export interface PzpDocument {
  name?: string;
  code?: string;
  files?: string[];
  sign_files?: string[];
  participants?: string[];
}

/** Документ-основание / исходно-разрешительный / изыскания (tDocument). */
export interface PzpRefDocument {
  type?: string;
  name?: string;
  num?: string;
  date?: string;
  author?: string;
  files?: string[];
}

/** Организация / ИП / физлицо в шапке ПЗ проектной. */
export interface PzpParticipant {
  kind?: string;
  name?: string;
  abbreviated?: string;
  ogrn?: string;
  inn?: string;
  kpp?: string;
  email?: string;
  role?: string;
}

/** Структурированные данные ПЗ проектной документации (ExplanatoryNote 01.07). */
export interface PzpData {
  schema_version?: string;
  note_num?: string;
  note_year?: string;
  issue_author?: PzpParticipant;
  participants?: PzpParticipant[];
  signers?: { role: string; fio: string; nopriz?: string; email?: string }[];
  object?: {
    kind?: string;
    name?: string;
    construction_type?: string;
    address?: { region?: string; oktmo_code?: string; oktmo_name?: string; note?: string };
    functions_note?: string;
    functions_class?: string;
    fire_danger?: string;
    responsibility_level?: string;
    people_note?: string;
    renewable_note?: string;
    tei?: { name: string; measure: string; value: string }[];
    resources?: { name: string; measure: string; value: string }[];
  };
  used_norms?: string[];
  decision_docs?: PzpRefDocument[];
  initial_docs?: PzpRefDocument[];
  survey_docs?: PzpRefDocument[];
  sections?: PzpSectionData[];
  designer_notes?: string[];
  assurance?: string;
}

export interface AuditSummary {
  total: number;
  errors: number;
  remarks: number;
  notices: number;
}

export interface AuditAggregateDoc {
  filename: string;
  total: number;
  errors: number;
  remarks: number;
  notices: number;
}

export interface AuditAggregateRule {
  rule_code: string;
  check_name: string;
  total: number;
}

export interface AuditAggregates {
  by_document: AuditAggregateDoc[];
  by_rule: AuditAggregateRule[];
}

export interface FindingsPage {
  total: number;
  offset: number;
  limit: number;
  items: AuditIssue[];
}

export interface AuditRunInfo {
  id: number;
  started_at: string;
  finished_at?: string | null;
  status: string;
  total?: number | null;
  errors?: number | null;
  remarks?: number | null;
  notices?: number | null;
  files_count?: number | null;
  has_protocol: boolean;
}

export interface AuditResponse {
  /** Статус прогона: 'running' | 'done' | 'error' (есть не во всех ответах). */
  status?: string;
  documents: PackageDocument[];
  protocol_all: AuditIssue[];
  protocol_by_document: Record<string, AuditIssue[]>;
  summary: AuditSummary;
  run_id?: number;
  full_count?: number;
  returned?: number;
  truncated?: boolean;
  aggregates?: AuditAggregates;
}

// ---- Проекты ----

export interface Project {
  id: number;
  name: string;
  code?: string | null;
  obj_date?: string | null;
  price_zone?: string | null;
  address?: string | null;
  created_at: string;
  files_count: number;
  /** Определённая по сметам редакция ФСНБ, напр. «ФСНБ-2022, ред. 19». */
  fsnb_label?: string | null;
}

export interface ProjectCreate {
  name?: string;
  code?: string;
  obj_date?: string;
  price_zone?: string;
  address?: string;
}

export interface ProjectFile {
  id: number;
  filename: string;
  size: number;
  uploaded_at: string;
}

export interface ProjectDetails {
  id: number;
  name: string;
  code?: string | null;
  obj_date?: string | null;
  price_zone?: string | null;
  address?: string | null;
  created_at: string;
  /** Определённая по сметам редакция ФСНБ, напр. «ФСНБ-2022, ред. 19». */
  fsnb_label?: string | null;
  files: ProjectFile[];
}

export interface UploadResult {
  saved: number;
  skipped: string[];
  files: ProjectFile[];
}

// ---- Авторизация и админ-панель ----

export interface TariffInfo {
  id: number | null;
  name: string | null;
  max_projects: number | null;
  max_checks_per_day: number | null;
  max_checks_per_month: number | null;
  max_file_mb: number | null;
  expires_at: string | null;
  expired: boolean;
}

export interface AuthUser {
  id: number;
  email: string;
  name: string;
  role: "admin" | "user" | "guest";
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
  tariff: TariffInfo | null;
  usage: { day: number; month: number };
  /** Гостевой режим: срок хранения проектов гостя (часов). */
  guest_ttl_hours?: number;
}

export interface AdminUserRow {
  id: number;
  email: string;
  name: string;
  role: "admin" | "user" | "guest";
  is_active: boolean;
  tariff: { id: number; name: string; max_projects: number | null } | null;
  tariff_expires_at: string | null;
  created_at: string;
  last_login_at: string | null;
  projects_count: number;
  checks: { day: number; month: number };
}

export interface AdminTariff {
  id: number;
  name: string;
  description: string | null;
  max_projects: number | null;
  max_checks_per_day: number | null;
  max_checks_per_month: number | null;
  max_file_mb: number | null;
  price: number;
  currency: string;
  duration_days: number | null;
  is_active: number | boolean;
  created_at: string;
  users_count?: number;
}

export interface AdminProjectRow {
  id: number;
  name: string;
  code: string | null;
  obj_date?: string | null;
  price_zone?: string | null;
  address?: string | null;
  created_at: string;
  fsnb_label?: string | null;
  files_count: number;
  runs_count: number;
  owner_email: string | null;
}

export interface AdminStats {
  users: { total: number; active: number };
  guests: { active: number; projects: number; ttl_hours: number };
  projects: { total: number; files: number; storage_mb: number };
  checks: { total: number; today: number; month: number };
}

export interface AdminUserCreate {
  email: string;
  password: string;
  name?: string;
  role?: "admin" | "user";
  tariff_id?: number | null;
  tariff_days?: number | null;
}

export interface AdminUserPatch {
  name?: string;
  password?: string;
  role?: "admin" | "user";
  is_active?: boolean;
  tariff_id?: number | null;
  tariff_days?: number | null;
}

export interface AdminTariffPayload {
  name?: string;
  description?: string;
  max_projects?: number | null;
  max_checks_per_day?: number | null;
  max_checks_per_month?: number | null;
  max_file_mb?: number | null;
  price?: number;
  currency?: string;
  duration_days?: number | null;
  is_active?: boolean;
}

// ---- Методы ----

async function getJson<T>(url: string, init?: RequestInit): Promise<T> {
  const fullUrl = url.startsWith("http") ? url : `${API_BASE}${url}`;
  const r = await fetch(fullUrl, { credentials: "include", ...init });
  if (!r.ok) {
    const err = await r.json().catch(() => ({ detail: r.statusText }));
    throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
  }
  return r.json();
}


export const api = {

  // ---- Авторизация ----
  /** POST /api/auth/login — вход, ставит httpOnly-cookie. */
  login: (email: string, password: string) =>
    getJson<AuthUser>("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    }),

  /** POST /api/auth/logout — выход, очистка cookie. */
  logout: () => getJson<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),

  /** GET /api/auth/me — текущий пользователь: профиль, тариф, счётчики. */
  me: () => getJson<AuthUser>("/api/auth/me"),

  /** POST /api/auth/guest — гостевая сессия: временная учётная запись без пароля. */
  guest: () => getJson<AuthUser>("/api/auth/guest", { method: "POST" }),

  // ---- Админ-панель ----
  adminListUsers: (includeGuests: boolean = false) =>
    getJson<{ users: AdminUserRow[] }>(
      `/api/admin/users?include_guests=${includeGuests ? 1 : 0}`
    ),

  adminCreateUser: (body: AdminUserCreate) =>
    getJson<AdminUserRow>("/api/admin/users", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  adminPatchUser: (id: number, body: AdminUserPatch) =>
    getJson<AdminUserRow>(`/api/admin/users/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  adminDeleteUser: (id: number, deleteProjects: boolean) =>
    getJson<{ ok: boolean; deleted_projects: number }>(
      `/api/admin/users/${id}?delete_projects=${deleteProjects}`,
      { method: "DELETE" }
    ),

  adminListTariffs: () => getJson<{ tariffs: AdminTariff[] }>("/api/admin/tariffs"),

  adminCreateTariff: (body: AdminTariffPayload) =>
    getJson<AdminTariff>("/api/admin/tariffs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  adminPatchTariff: (id: number, body: AdminTariffPayload) =>
    getJson<AdminTariff>(`/api/admin/tariffs/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }),

  adminDeleteTariff: (id: number) =>
    getJson<{ ok: boolean }>(`/api/admin/tariffs/${id}`, { method: "DELETE" }),

  adminListProjects: () =>
    getJson<{ projects: AdminProjectRow[] }>("/api/admin/projects"),

  adminDeleteProject: (id: number) =>
    getJson<{ ok: boolean }>(`/api/admin/projects/${id}`, { method: "DELETE" }),

  adminStats: () => getJson<AdminStats>("/api/admin/stats"),

  /** GET /api/checks/rules — список доступных правил. */
  listRules: () => getJson<{ rules: AuditRule[] }>("/api/checks/rules"),

  /** Параметры проверки (rules + is_reexamination) в query string. */
  _auditParams: (rules: string[] | null, isReexamination: boolean) => {
    const params = new URLSearchParams();
    params.set("is_reexamination", String(isReexamination));
    if (rules !== null) {
      if (rules.length === 0) {
        params.append("rules", "__none__");
      } else {
        for (const r of rules) params.append("rules", r);
      }
    }
    return params.toString();
  },

  /** POST /api/checks/audit — пакетная проверка, возвращает JSON с протоколом и документами. */
  runAudit: (files: File[], rules: string[] | null, isReexamination: boolean) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    const params = new URLSearchParams();
    params.set("is_reexamination", String(isReexamination));
    if (rules && rules.length > 0) for (const r of rules) params.append("rules", r);
    return getJson<AuditResponse>(`/api/checks/audit?${params.toString()}`, {
      method: "POST",
      body: form,
    });
  },

  /** POST /api/checks/audit-excel — скачивает Protocol_Audit.xlsx с теми же параметрами. */
  downloadExcel: async (files: File[], rules: string[] | null, isReexamination: boolean) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    const params = new URLSearchParams();
    params.set("is_reexamination", String(isReexamination));
    if (rules && rules.length > 0) for (const r of rules) params.append("rules", r);

    const r = await fetch(`${API_BASE}/api/checks/audit-excel?${params.toString()}`, {
      method: "POST",
      body: form,
    });
    if (!r.ok) {
      const err = await r.text().catch(() => r.statusText);
      throw new Error(err || `Ошибка запроса: ${r.status}`);
    }
    const blob = await r.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Protocol_Audit.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  // ---- Проекты ----

  /** GET /api/projects — список проектов. */
  listProjects: () => getJson<{ projects: Project[] }>("/api/projects"),

  /** POST /api/projects — создать проект с реквизитами (все необязательные). */
  createProject: (data: ProjectCreate) =>
    getJson<Project>("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    }),

  /** DELETE /api/projects/{id} — удалить проект вместе с файлами. */
  deleteProject: async (id: number) => {
    const r = await fetch(`${API_BASE}/api/projects/${id}`, { method: "DELETE" });
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
  },

  /** GET /api/projects/{id} — проект с перечнем файлов. */
  getProject: (id: number | string) => getJson<ProjectDetails>(`/api/projects/${id}`),

  /** POST /api/projects/{id}/files — загрузить файлы группой или папкой. */
  uploadFiles: (id: number | string, files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    return getJson<UploadResult>(`/api/projects/${id}/files`, {
      method: "POST",
      body: form,
    });
  },

  /** DELETE /api/projects/{id}/files/{fileId} — удалить файл из проекта. */
  deleteFile: async (projectId: number | string, fileId: number) => {
    const r = await fetch(`${API_BASE}/api/projects/${projectId}/files/${fileId}`, { method: "DELETE" });
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
  },

  /** GET /api/projects/{id}/documents — разбор сохранённых файлов (структура документов, без проверок). */
  getProjectDocuments: (id: number | string) =>
    getJson<{
      documents: PackageDocument[];
      missing_split_forms?: {
        region_code: string;
        region_name: string;
        period: string;
        lsr_count: number;
      }[];
    }>(`/api/projects/${id}/documents`),

  /**
   * POST /api/projects/{id}/audit — запуск проверки сохранённых файлов проекта.
   * Бэкенд выполняет проверку ФОНОВО и сразу возвращает {run_id, status:"running"}.
   * Метод поллит GET /api/projects/{id}/audit-runs/{run_id} до статуса done/error
   * и возвращает полный результат проверки. Совместимо со старым синхронным
   * бэкендом: если в ответе сразу есть summary, возвращаем его как есть.
   * onPoll вызывается раз в 2 секунды с прошедшим временем (для индикации в UI).
   */
  runProjectAudit: async (
    id: number | string,
    rules: string[] | null,
    isReexamination: boolean,
    onPoll?: (elapsedSec: number) => void,
  ): Promise<AuditResponse> => {
    const started = await getJson<AuditResponse>(
      `/api/projects/${id}/audit?${api._auditParams(rules, isReexamination)}`,
      { method: "POST" },
    );
    // Старый синхронный бэкенд отвечает полным результатом сразу.
    if (started.summary) return started;
    const runId = started.run_id;
    if (typeof runId !== "number") {
      throw new Error("Сервер не вернул идентификатор запуска проверки (run_id)");
    }
    const POLL_MS = 2000;
    const MAX_WAIT_MS = 30 * 60_000; // 30 минут — после этого считаем запуск зависшим
    const startedAt = Date.now();
    let networkErrors = 0;
    for (;;) {
      await new Promise((r) => setTimeout(r, POLL_MS));
      const elapsedMs = Date.now() - startedAt;
      if (elapsedMs > MAX_WAIT_MS) {
        throw new Error(
          "Проверка выполняется дольше 30 минут. Она продолжается на сервере — откройте проект позже, результат появится в истории проверок.",
        );
      }
      let run: AuditResponse;
      try {
        run = await api.getAuditRun(id, runId);
        networkErrors = 0;
      } catch {
        // разовые сетевые сбои при поллинге не прерывают ожидание
        if (++networkErrors >= 5) {
          throw new Error("Связь с сервером потеряна во время ожидания проверки");
        }
        continue;
      }
      if (run.status === "done") return run;
      if (run.status === "error") {
        throw new Error("Проверка завершилась с ошибкой на сервере (см. журнал бэкенда)");
      }
      onPoll?.(Math.floor(elapsedMs / 1000));
    }
  },

  /** POST /api/projects/{id}/audit-excel — проверка проекта + скачивание протокола. */
  downloadProjectExcel: async (id: number | string, rules: string[] | null, isReexamination: boolean) => {
    const r = await fetch(`${API_BASE}/api/projects/${id}/audit-excel?${api._auditParams(rules, isReexamination)}`, {
      method: "POST",
    });
    if (!r.ok) {
      const err = await r.text().catch(() => r.statusText);
      throw new Error(err || `Ошибка запроса: ${r.status}`);
    }
    const blob = await r.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Protocol_Audit.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  /**
   * GET /api/projects/{id}/audit-runs/{runId}/protocol-excel — скачать ПОЛНЫЙ
   * Protocol_Audit.xlsx из протокола, сохранённого на сервере при проверке.
   * Не требует передавать протокол из браузера — работает даже когда
   * протокол обрезан в ответе audit (этап 0).
   */
  downloadRunProtocolExcel: async (
    id: number | string,
    runId: number,
    filters?: { severity?: string; ruleCode?: string; filename?: string },
  ) => {
    const qs = new URLSearchParams();
    if (filters?.severity) qs.set("severity", filters.severity);
    if (filters?.ruleCode) qs.set("rule_code", filters.ruleCode);
    if (filters?.filename) qs.set("filename", filters.filename);
    const query = qs.toString();
    const r = await fetch(
      `${API_BASE}/api/projects/${id}/audit-runs/${runId}/protocol-excel${query ? `?${query}` : ""}`,
    );
    if (!r.ok) {
      const err = await r.text().catch(() => r.statusText);
      throw new Error(err || `Ошибка запроса: ${r.status}`);
    }
    const blob = await r.blob();
    const url = window.URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "Protocol_Audit.xlsx";
    document.body.appendChild(a);
    a.click();
    a.remove();
    window.URL.revokeObjectURL(url);
  },

  /**
   * GET /api/projects/{id}/audit-runs — история проверок проекта.
   */
  listAuditRuns: async (id: number | string): Promise<{ runs: AuditRunInfo[] }> => {
    const r = await fetch(`${API_BASE}/api/projects/${id}/audit-runs`);
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
    return r.json();
  },

    /**
   * GET /api/projects/{id}/audit-runs/{runId} — загрузить сохранённый
   * результат проверки (превью + агрегаты) без повторного запуска.
   */
  getAuditRun: async (id: number | string, runId: number): Promise<AuditResponse> => {
    const r = await fetch(`${API_BASE}/api/projects/${id}/audit-runs/${runId}`);
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
    return r.json();
  },


  /**
   * GET /api/projects/{id}/audit-runs/{runId}/findings — страница полного
   * протокола с фильтрами (severity / rule_code / filename).
   */
  fetchFindings: async (
    id: number | string,
    runId: number,
    params: { offset?: number; limit?: number; severity?: string; ruleCode?: string; filename?: string },
  ): Promise<FindingsPage> => {
    const q = new URLSearchParams();
    if (params.offset != null) q.set("offset", String(params.offset));
    if (params.limit != null) q.set("limit", String(params.limit));
    if (params.severity) q.set("severity", params.severity);
    if (params.ruleCode) q.set("rule_code", params.ruleCode);
    if (params.filename) q.set("filename", params.filename);
    const r = await fetch(
      `${API_BASE}/api/projects/${id}/audit-runs/${runId}/findings?${q.toString()}`,
    );
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
    return r.json();
  },

  // ---- Справочники ----

  /** GET /api/dictionaries/fsnb/lookup — поиск кода расценки/ресурса в ФСНБ-2022/2020. */
  lookupFsnb: (code: string, baseYear: string, prefix?: string, supplement?: string) => {
    const params = new URLSearchParams({
      code,
      base_year: baseYear,
    });
    if (prefix) params.set("prefix", prefix);
    if (supplement) params.set("supplement", supplement);
    return getJson<FsnbLookupResponse>(`/api/dictionaries/fsnb/lookup?${params.toString()}`);
  },

  /** GET /api/dictionaries/price-zones/all — все ценовые зоны плоским списком. */
  listPriceZones: () =>
    getJson<{ total: number; zones: PriceZoneOption[] }>(
      "/api/dictionaries/price-zones/all",
    ),

  /** GET /api/dictionaries/fsnb/2022/supplements/{supplement}/prefixes */
  listFsnbPrefixes: (supplement: string) =>
    getJson<{ supplement: string; prefixes: { code_prefix: string; norms_count: number }[] }>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/prefixes`,
    ),

  /** GET /api/dictionaries/fsnb/2022/supplements/{supplement}/chapters?prefix= */
  listFsnbChapters: (supplement: string, prefix: string) => {
    const params = new URLSearchParams({ prefix });
    return getJson<{
      supplement: string;
      code_prefix: string;
      chapters: { chapter_path: string; norms_count: number }[];
    }>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/chapters?${params.toString()}`,
    );
  },

  /** GET /api/dictionaries/fsnb/2022/supplements/{supplement}/norms */
  listFsnbNorms: (
    supplement: string,
    params: { chapter?: string; chapter_prefix?: string; prefix?: string; page?: number; page_size?: number; search?: string },
  ) => {
    const q = new URLSearchParams();
    if (params.chapter) q.set("chapter", params.chapter);
    if (params.chapter_prefix) q.set("chapter_prefix", params.chapter_prefix);
    if (params.prefix) q.set("prefix", params.prefix);
    if (params.page) q.set("page", String(params.page));
    if (params.page_size) q.set("page_size", String(params.page_size));
    if (params.search) q.set("search", params.search);
    return getJson<FsnbNormsPage>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/norms?${q.toString()}`,
    );
  },

  /** POST /api/dictionaries/fsnb/2022/supplements/{supplement}/upload */
  uploadFsnbXml: async (supplement: string, files: File[]) => {
    const form = new FormData();
    for (const f of files) form.append("files", f, f.name);
    const r = await fetch(
      `${API_BASE}/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/upload`,
      { method: "POST", body: form },
    );
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
    return r.json() as Promise<{ supplement: string; saved: string[]; skipped: string[] }>;
  },

  /** POST /api/dictionaries/fsnb/2022/supplements/{supplement}/index?force= */
  indexFsnbSupplement: (supplement: string, force: boolean = false) => {
    const q = new URLSearchParams({ force: String(force) });
    return getJson<{
      status: string;
      supplement: string;
      stats: Record<string, number>;
    }>(
      `/api/dictionaries/fsnb/2022/supplements/${encodeURIComponent(supplement)}/index?${q.toString()}`,
      { method: "POST" },
    );
  },
  
  /** GET /api/dictionaries/indices/status — статус индексов и сплит-форм ФГИС ЦС. */
  getIndicesStatus: () =>
    getJson<IndicesStatus>("/api/dictionaries/indices/status"),

  /** POST /api/dictionaries/split-forms/upload — загрузка .xlsx/.csv сплит-форм. */
  uploadSplitForms: async (files: File[]) => {
    const saved: { filename: string; records_count: number }[] = [];
    const skipped: string[] = [];
    for (const f of files) {
      const form = new FormData();
      form.append("file", f, f.name);
      const r = await fetch(`${API_BASE}/api/dictionaries/split-forms/upload`, {
        method: "POST",
        body: form,
      });
      if (!r.ok) {
        const err = await r.json().catch(() => ({ detail: r.statusText }));
        skipped.push(err.detail || `${f.name}: ошибка ${r.status}`);
      } else {
        const res = await r.json();
        if (Array.isArray(res.saved)) saved.push(...res.saved);
        if (Array.isArray(res.skipped)) skipped.push(...res.skipped);
      }
    }
    return { saved, skipped };
  },


  /** POST /api/dictionaries/split-forms/index — переиндексировать папку split-forms. */
  indexSplitForms: (force: boolean = true) => {
    const q = new URLSearchParams({ force: String(force) });
    return getJson<{ status: string; folder: string; files: Record<string, number> }>(
      `/api/dictionaries/split-forms/index?${q.toString()}`,
      { method: "POST" },
    );
  },

  /** DELETE /api/dictionaries/split-forms/{id} */
  deleteSplitForm: async (sourceId: number) => {
    const r = await fetch(`${API_BASE}/api/dictionaries/split-forms/${sourceId}`, {
      method: "DELETE",
    });
    if (!r.ok) {
      const err = await r.json().catch(() => ({ detail: r.statusText }));
      throw new Error(err.detail || `Ошибка запроса: ${r.status}`);
    }
  },

  /** GET /api/dictionaries/indices/lookup — поиск цены/индекса в сплит-форме. */
  lookupSplitCode: (region: string, period: string, code: string) => {
    const q = new URLSearchParams({ region, code });
    if (period) q.set("period", period);
    return getJson<{
      found: boolean;
      type?: string;
      item?: SplitResourceItem;
    }>(`/api/dictionaries/indices/lookup?${q.toString()}`);
  },
  

  /** GET /api/dictionaries/fsnb/status — статус баз ФСНБ. */
  getFsnbStatus: () =>
    getJson<FsnbStatus>("/api/dictionaries/fsnb/status"),
};

// ---- Справочники: ФСНБ ----

export interface FsnbResource {
  res_code?: string;
  res_name?: string;
  res_type?: string;
  unit?: string;
  quantity?: string | number;
  is_abstract?: number | boolean;
}

export interface FsnbNormItem {
  id?: number;
  source_id?: number;
  supplement?: string | number;
  code_prefix?: string;
  prefix?: string;
  code?: string;
  name?: string;
  unit?: string;
  nr_code?: string;
  sp_code?: string;
  chapter_path?: string;
  base_year?: string | number;
  cost?: number;
  salary?: number;
  machines?: number;
  salary_mach?: number;
  materials?: number;
  resources?: FsnbResource[];
}

export interface FsnbResourcePrice {
  id?: number;
  source_id?: number;
  supplement?: string | number;
  category?: string;
  prefix?: string;
  code?: string;
  name?: string;
  unit?: string;
  price_base?: number;
  opt_cost?: number;
  salary_mach?: number;
  cost?: number;
  base_year?: string | number;
}

export interface FsnbLookupResponse {
  found: boolean;
  type?: string;
  item?: FsnbNormItem | FsnbResourcePrice;
  code?: string;
  base_year?: string;
}

export interface FsnbNormsPage {
  items: FsnbNormItem[];
  total: number;
  page: number;
  page_size: number;
}

export interface FsnbStatus {
  fsnb_dir: string;
  available_folders: string[];
  indexed: {
    supplement: string;
    code_prefix: string;
    collection: string;
    decree_name: string;
    filename: string;
    records_count: number;
    loaded_at: string;
  }[];
  fsnb_2020: {
    dir: string;
    db_path: string;
    available_files: string[];
    indexed: {
      prefix: string;
      decree: string;
      filename: string;
      records_count: number;
      loaded_at: string;
    }[];
  };
}

export interface PriceZoneOption {
  subject_code: string;
  subject_name: string;
  price_zone_code: string;
  price_zone_name: string;
  center_name: string;
  label: string;
}

export interface SplitSourceRow {
  id: number;
  source_type: string;
  folder: string;
  region_code: string;
  period: string;
  filename: string;
  records_count: number;
  loaded_at: string;
}

export interface IndicesStatus {
  db_path: string;
  indices: {
    dir: string;
    available_files: string[];
    indexed: SplitSourceRow[];
  };
  split_forms: {
    dir: string;
    available_files: string[];
    indexed: SplitSourceRow[];
  };
}

export interface SplitResourceItem {
  code?: string;
  gosr_code?: string;
  name?: string;
  unit?: string;
  region_code?: string;
  period?: string;
  price_base?: number;
  price_cur?: number;
  index_val?: number;
}

