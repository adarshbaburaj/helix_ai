-- Product registry (System 0). Every row carries src_doc (doc_id) + src_page so every value is citable.
CREATE TABLE IF NOT EXISTS doc (
  doc_id TEXT PRIMARY KEY, doc_title TEXT, doc_type TEXT, lang TEXT, version TEXT, date TEXT, rel_path TEXT, n_pages INT
);
CREATE TABLE IF NOT EXISTS product (
  code TEXT PRIMARY KEY,          -- canonical: 'BS-6,1', 'FI-R-20n', 'TIA-T25-6,3'
  family TEXT,                    -- fastener | sleeve | stress_plate | system | tool
  private_label TEXT,             -- 'Sika' for Sarnafast/Sarnabar sheets
  material TEXT, coating TEXT, description TEXT,
  src_doc TEXT, src_page INT
);
CREATE TABLE IF NOT EXISTS alias (alias_key TEXT PRIMARY KEY, target TEXT, kind TEXT);  -- kind: code | item
CREATE TABLE IF NOT EXISTS variant (
  item TEXT PRIMARY KEY, code TEXT,
  length_mm REAL, tl_mm REAL, cl_min_mm REAL, cl_max_mm REAL, sleeve_length_mm REAL, fastener_length_mm REAL,
  colour TEXT, description TEXT, mat_no TEXT, packing_unit INT, discontinued INT DEFAULT 0, table_title TEXT,
  row_text TEXT, src_doc TEXT, src_page INT
);
CREATE INDEX IF NOT EXISTS variant_code ON variant(code);
CREATE INDEX IF NOT EXISTS variant_matno ON variant(mat_no);
CREATE TABLE IF NOT EXISTS substrate_support (
  code TEXT, substrate TEXT, status TEXT, note TEXT, source TEXT, src_doc TEXT, src_page INT
);
CREATE TABLE IF NOT EXISTS install_param (
  code TEXT, substrate TEXT, param TEXT, value TEXT, unit TEXT, raw TEXT, src_doc TEXT, src_page INT
);
CREATE TABLE IF NOT EXISTS combo (            -- sleeve + fastener + clamping range (combination tables)
  fastener_item TEXT, sleeve_type TEXT, sleeve_length_mm REAL, clamp_min_mm REAL, clamp_max_mm REAL,
  row_text TEXT, src_doc TEXT, src_page INT
);
CREATE TABLE IF NOT EXISTS system_matrix (    -- System and Product Overview: recommended combinations
  fastener TEXT, substrate TEXT, fastener_material TEXT, component TEXT, component_codes TEXT,
  system TEXT, system_type TEXT, subsystem TEXT, component_type TEXT, purpose TEXT, src_doc TEXT, src_page INT
);
CREATE TABLE IF NOT EXISTS combine_with (
  code TEXT, other TEXT, description TEXT, section TEXT, src_doc TEXT, src_page INT
);
CREATE TABLE IF NOT EXISTS pullthrough (
  system TEXT, membrane_type TEXT, membrane_product TEXT, oem TEXT, thickness_mm REAL,
  char_value_n REAL, design_value_n REAL, limited_value_n REAL, comment TEXT,
  src_doc TEXT, src_sheet TEXT, src_cell TEXT
);
CREATE TABLE IF NOT EXISTS predrill (         -- hardboard pre-drilling recommendations (registry/predrill.py)
  board TEXT, system TEXT, system_type TEXT, membrane TEXT, fastener_material TEXT,
  cover_board TEXT, roof_board TEXT, value TEXT, note TEXT, src_doc TEXT, src_page INT
);
CREATE TABLE IF NOT EXISTS matno (            -- every number a user may quote, with its type and source
  number TEXT, kind TEXT,                     -- kind: sheet_matno (product sheet Mat.-Nr.) | catalogue_artno (catalogue Art.-Nr.)
  item TEXT, code TEXT, length_mm REAL, packing_unit INT, catalogue TEXT, lang TEXT, row_text TEXT, src_doc TEXT, src_page INT
);
CREATE INDEX IF NOT EXISTS matno_number ON matno(number);
CREATE INDEX IF NOT EXISTS matno_item ON matno(item);
