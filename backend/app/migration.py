"""Client Onboarding & Bulk Data Migration Engine (Phase 4).

Provides zero-external-dependency CSV and XLSX (.xlsx OpenXML via stdlib
zipfile + xml.etree.ElementTree, with optional openpyxl fast-path) template
generation, parsing, interactive field mapping, deterministic PAN/GSTIN
(mod-36 checksum via app.gst.validate_gstin)/TAN/CIN/LLPIN validation, and
strict non-overwriting duplicate detection.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
import zipfile
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape as xml_escape

from app.gst import validate_gstin
from app.practice import CIN_REGEX, ENTITY_TYPES, PAN_REGEX, TAN_REGEX

# ---------------------------------------------------------------------------
# Constants & Canonical Template Schema
# ---------------------------------------------------------------------------

CANONICAL_HEADERS: List[str] = [
    "name",
    "client_code",
    "entity_type",
    "pan",
    "gstin",
    "tan",
    "cin_llpin",
    "email",
    "phone",
    "state",
    "services",
    "advance_tax_applicable",
    "roc_applicable",
]

SAMPLE_TEMPLATE_ROWS: List[Dict[str, str]] = [
    {
        "name": "Apex Precision Engineering Pvt Ltd",
        "client_code": "CLT-APEX01",
        "entity_type": "pvt_ltd",
        "pan": "AABCU9603R",
        "gstin": "27AABCU9603R1ZN",
        "tan": "MUMA12345B",
        "cin_llpin": "U29100MH2020PTC123456",
        "email": "accounts@apexprecision.in",
        "phone": "9820012345",
        "state": "Maharashtra",
        "services": "ACC-01,GST-01,ITR-03,AUD-01,MCA-01",
        "advance_tax_applicable": "true",
        "roc_applicable": "true",
    },
    {
        "name": "Mehta Traders & Co",
        "client_code": "CLT-MEHTA2",
        "entity_type": "partnership",
        "pan": "AAAFM1234K",
        "gstin": "29AAAFM1234K1ZD",
        "tan": "BLRM54321C",
        "cin_llpin": "",
        "email": "finance@mehtatraders.in",
        "phone": "9845098765",
        "state": "Karnataka",
        "services": "ACC-01,GST-01,ITR-02",
        "advance_tax_applicable": "true",
        "roc_applicable": "false",
    },
]

LLPIN_REGEX = re.compile(r"^[A-Z]{3}-?[0-9]{4}$")
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

MAX_MIGRATION_FILE_BYTES = 10 * 1024 * 1024  # 10 MB

# Common header aliases for automatic field mapping suggestion
HEADER_ALIASES: Dict[str, str] = {
    "name": "name",
    "client_name": "name",
    "legal_name": "name",
    "entity_name": "name",
    "business_name": "name",
    "client_code": "client_code",
    "code": "client_code",
    "entity_type": "entity_type",
    "constitution": "entity_type",
    "type": "entity_type",
    "pan": "pan",
    "pan_no": "pan",
    "pan_number": "pan",
    "gstin": "gstin",
    "gst": "gstin",
    "gst_no": "gstin",
    "gst_number": "gstin",
    "tan": "tan",
    "tan_no": "tan",
    "tan_number": "tan",
    "cin_llpin": "cin_llpin",
    "cin": "cin_llpin",
    "llpin": "cin_llpin",
    "email": "email",
    "email_id": "email",
    "phone": "phone",
    "mobile": "phone",
    "contact": "phone",
    "state": "state",
    "services": "services",
    "service_codes": "services",
    "advance_tax_applicable": "advance_tax_applicable",
    "advance_tax": "advance_tax_applicable",
    "roc_applicable": "roc_applicable",
    "roc": "roc_applicable",
    "mca_applicable": "roc_applicable",
}

ENTITY_TYPE_ALIASES: Dict[str, str] = {
    "private limited": "pvt_ltd",
    "private limited company": "pvt_ltd",
    "pvt ltd": "pvt_ltd",
    "pvt. ltd.": "pvt_ltd",
    "public limited": "pub_ltd",
    "public limited company": "pub_ltd",
    "pub ltd": "pub_ltd",
    "llp": "llp",
    "limited liability partnership": "llp",
    "partnership": "partnership",
    "partnership firm": "partnership",
    "proprietorship": "proprietorship",
    "sole proprietorship": "proprietorship",
    "individual": "individual",
    "salaried": "individual",
    "trust": "trust",
    "ngo": "trust",
    "section 8": "trust",
    "huf": "huf",
    "aop": "aop_boi",
    "boi": "aop_boi",
    "aop/boi": "aop_boi",
}


# ---------------------------------------------------------------------------
# Pure-Python CSV & XLSX Template Writers / Readers
# ---------------------------------------------------------------------------

def generate_csv_template(include_sample: bool = True) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CANONICAL_HEADERS)
    if include_sample:
        for row in SAMPLE_TEMPLATE_ROWS:
            writer.writerow([row.get(h, "") for h in CANONICAL_HEADERS])
    return buf.getvalue().encode("utf-8")


def _col_index_to_letters(idx: int) -> str:
    """Convert 0-based column index to Excel column letters (0 -> A, 25 -> Z, 26 -> AA)."""
    letters = []
    n = idx + 1
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters.append(chr(65 + rem))
    return "".join(reversed(letters))


def _col_letters_to_index(letters: str) -> int:
    idx = 0
    for ch in letters.upper():
        if "A" <= ch <= "Z":
            idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def generate_xlsx_template(include_sample: bool = True) -> bytes:
    """Generate a standards-compliant .xlsx workbook using pure stdlib (no openpyxl required)."""
    rows: List[List[str]] = [list(CANONICAL_HEADERS)]
    if include_sample:
        for row in SAMPLE_TEMPLATE_ROWS:
            rows.append([str(row.get(h, "")) for h in CANONICAL_HEADERS])

    return build_xlsx_bytes(rows, sheet_name="Clients")


def build_xlsx_bytes(rows: List[List[Any]], sheet_name: str = "Clients") -> bytes:
    """Pure-Python OpenXML .xlsx generator (sharedStrings + sheet1)."""
    strings: List[str] = []
    string_idx: Dict[str, int] = {}

    def intern(val: str) -> int:
        if val not in string_idx:
            string_idx[val] = len(strings)
            strings.append(val)
        return string_idx[val]

    sheet_rows_xml: List[str] = []
    for r_idx, row in enumerate(rows, start=1):
        cells_xml: List[str] = []
        for c_idx, raw_val in enumerate(row):
            val = "" if raw_val is None else str(raw_val)
            ref = f"{_col_index_to_letters(c_idx)}{r_idx}"
            if val == "":
                continue
            s_idx = intern(val)
            cells_xml.append(f'<c r="{ref}" t="s"><v>{s_idx}</v></c>')
        sheet_rows_xml.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

    shared_si_xml = "".join(
        f'<si><t xml:space="preserve">{xml_escape(s)}</t></si>' for s in strings
    )
    shared_strings_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        f'count="{len(strings)}" uniqueCount="{len(strings)}">'
        f"{shared_si_xml}</sst>"
    )

    safe_sheet = xml_escape(sheet_name[:31] or "Sheet1")
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheetData>{"".join(sheet_rows_xml)}</sheetData>'
        "</worksheet>"
    )

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{safe_sheet}" sheetId="1" r:id="rId1"/></sheets>'
        "</workbook>"
    )

    workbook_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings" '
        'Target="sharedStrings.xml"/>'
        '<Relationship Id="rId3" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" '
        'Target="styles.xml"/>'
        "</Relationships>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
        '<fills count="1"><fill><patternFill patternType="none"/></fill></fills>'
        '<borders count="1"><border/></borders>'
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/></cellXfs>'
        "</styleSheet>"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/sharedStrings.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/>'
        '<Override PartName="/xl/styles.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))
        zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", workbook_rels_xml.encode("utf-8"))
        zf.writestr("xl/sharedStrings.xml", shared_strings_xml.encode("utf-8"))
        zf.writestr("xl/styles.xml", styles_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml.encode("utf-8"))
    return buf.getvalue()


def _safe_xml_from_bytes(raw: bytes) -> ET.Element:
    """Parse XML bytes while rejecting XXE / DOCTYPE / ENTITY constructs."""
    if len(raw) > MAX_MIGRATION_FILE_BYTES:
        raise ValueError("XML payload inside archive exceeds safety size limit")
    head = raw[:8192].decode("utf-8", errors="ignore").upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in head:
        raise ValueError("Unsafe XML construct (DOCTYPE/ENTITY) rejected")
    return ET.fromstring(raw)


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def parse_xlsx_bytes(data: bytes) -> Tuple[List[str], List[Dict[str, Any]]]:
    """Parse .xlsx bytes into (headers, row_dicts).

    Uses openpyxl fast-path if installed; otherwise uses pure-Python stdlib
    zipfile + xml.etree.ElementTree handling sharedStrings.xml and worksheet XML.
    """
    if not data:
        raise ValueError("Empty XLSX file")
    if len(data) > MAX_MIGRATION_FILE_BYTES:
        raise ValueError("XLSX file exceeds 10 MB limit")

    # XXE pre-scan: reject any XLSX archive whose XML parts declare DOCTYPE/ENTITY
    # or external references, before any XML parser (openpyxl or stdlib) sees them.
    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as _zf:
            for _name in _zf.namelist():
                if _name.lower().endswith((".xml", ".rels")):
                    _head = _zf.read(_name)[:65536].decode("utf-8", errors="ignore").upper()
                    if "<!DOCTYPE" in _head or "<!ENTITY" in _head or "SYSTEM " in _head:
                        raise ValueError(f"Unsafe XML in XLSX archive part: {_name}")
    except ValueError:
        raise
    except zipfile.BadZipFile:
        raise ValueError("Invalid XLSX file: not a valid ZIP/OpenXML archive")

    # Optional openpyxl fast-path if installed in the environment
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        ws = wb.active
        raw_rows: List[List[str]] = []
        for row in ws.iter_rows(values_only=True):
            vals = ["" if v is None else str(v).strip() for v in row]
            if any(v != "" for v in vals):
                raw_rows.append(vals)
        wb.close()
        if not raw_rows:
            return [], []
        headers = [str(h or "").strip() for h in raw_rows[0]]
        records: List[Dict[str, Any]] = []
        for vals in raw_rows[1:]:
            rec: Dict[str, Any] = {}
            for idx, h in enumerate(headers):
                if h:
                    rec[h] = vals[idx] if idx < len(vals) else ""
            if any(str(v).strip() != "" for v in rec.values()):
                records.append(rec)
        return headers, records
    except ImportError:
        pass
    except Exception as exc:
        raise ValueError(f"Invalid XLSX workbook: {exc}") from exc

    # Pure-Python stdlib OpenXML parser
    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid XLSX file: not a valid ZIP/OpenXML archive") from exc

    with zf:
        names = set(zf.namelist())

        # 1. Shared strings
        shared_strings: List[str] = []
        if "xl/sharedStrings.xml" in names:
            sst_root = _safe_xml_from_bytes(zf.read("xl/sharedStrings.xml"))
            for si in sst_root:
                if _local_tag(si.tag) != "si":
                    continue
                parts: List[str] = []
                for elem in si.iter():
                    if _local_tag(elem.tag) == "t" and elem.text is not None:
                        parts.append(elem.text)
                shared_strings.append("".join(parts))

        # 2. Locate first worksheet path
        sheet_path = "xl/worksheets/sheet1.xml"
        if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
            try:
                wb_root = _safe_xml_from_bytes(zf.read("xl/workbook.xml"))
                rels_root = _safe_xml_from_bytes(zf.read("xl/_rels/workbook.xml.rels"))
                rel_map: Dict[str, str] = {}
                for rel in rels_root:
                    rid = rel.attrib.get("Id")
                    target = rel.attrib.get("Target", "")
                    if rid and target:
                        target_clean = target.lstrip("/")
                        if not target_clean.startswith("xl/"):
                            target_clean = f"xl/{target_clean}"
                        rel_map[rid] = target_clean
                for elem in wb_root.iter():
                    if _local_tag(elem.tag) == "sheet":
                        rid = None
                        for k, v in elem.attrib.items():
                            if k == "id" or k.endswith("}id"):
                                rid = v
                                break
                        if rid and rid in rel_map and rel_map[rid] in names:
                            sheet_path = rel_map[rid]
                            break
            except Exception:
                pass

        if sheet_path not in names:
            # Fallback to first worksheet file in archive
            candidates = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            if not candidates:
                raise ValueError("Invalid XLSX file: no worksheet XML found")
            sheet_path = candidates[0]

        ws_root = _safe_xml_from_bytes(zf.read(sheet_path))

    parsed_rows: List[Tuple[int, Dict[int, str]]] = []
    max_col = -1
    for row_el in ws_root.iter():
        if _local_tag(row_el.tag) != "row":
            continue
        row_num = int(row_el.attrib.get("r") or (len(parsed_rows) + 1))
        col_map: Dict[int, str] = {}
        seq_col = 0
        for cell in row_el:
            if _local_tag(cell.tag) != "c":
                continue
            ref = cell.attrib.get("r", "")
            m = re.match(r"^([A-Za-z]+)", ref)
            col_idx = _col_letters_to_index(m.group(1)) if m else seq_col
            seq_col = col_idx + 1
            ctype = cell.attrib.get("t", "")

            val = ""
            if ctype == "inlineStr":
                parts = [
                    el.text
                    for el in cell.iter()
                    if _local_tag(el.tag) == "t" and el.text is not None
                ]
                val = "".join(parts)
            else:
                v_el = None
                for child in cell:
                    if _local_tag(child.tag) == "v":
                        v_el = child
                        break
                raw_v = v_el.text if (v_el is not None and v_el.text is not None) else ""
                if ctype == "s":
                    try:
                        idx = int(raw_v)
                        val = shared_strings[idx] if 0 <= idx < len(shared_strings) else ""
                    except ValueError:
                        val = ""
                elif ctype == "b":
                    val = "true" if raw_v in ("1", "true", "TRUE") else "false"
                else:
                    val = raw_v

            val = val.strip()
            if val != "":
                col_map[col_idx] = val
                if col_idx > max_col:
                    max_col = col_idx
        if col_map:
            parsed_rows.append((row_num, col_map))

    if not parsed_rows:
        return [], []

    header_row_map = parsed_rows[0][1]
    headers: List[str] = [header_row_map.get(c, "").strip() for c in range(max_col + 1)]
    records: List[Dict[str, Any]] = []
    for _, col_map in parsed_rows[1:]:
        rec: Dict[str, Any] = {}
        for c_idx, h in enumerate(headers):
            if h:
                rec[h] = col_map.get(c_idx, "")
        if any(str(v).strip() != "" for v in rec.values()):
            records.append(rec)

    return headers, records


def parse_csv_bytes(data: bytes) -> Tuple[List[str], List[Dict[str, Any]]]:
    if not data:
        raise ValueError("Empty CSV file")
    if len(data) > MAX_MIGRATION_FILE_BYTES:
        raise ValueError("CSV file exceeds 10 MB limit")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("latin-1")

    reader = csv.reader(io.StringIO(text))
    rows = [r for r in reader if any(str(cell or "").strip() != "" for cell in r)]
    if not rows:
        return [], []
    headers = [str(h or "").strip() for h in rows[0]]
    records: List[Dict[str, Any]] = []
    for r in rows[1:]:
        rec: Dict[str, Any] = {}
        for idx, h in enumerate(headers):
            if h:
                rec[h] = str(r[idx]).strip() if idx < len(r) and r[idx] is not None else ""
        if any(str(v).strip() != "" for v in rec.values()):
            records.append(rec)
    return headers, records


# ---------------------------------------------------------------------------
# Field Mapping, Validation & Duplicate Detection
# ---------------------------------------------------------------------------

def suggest_field_mapping(headers: List[str], explicit_mapping: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Build {source_header: canonical_field} mapping from headers + explicit overrides."""
    mapping: Dict[str, str] = {}
    for h in headers:
        h_clean = str(h or "").strip()
        if not h_clean:
            continue
        norm = re.sub(r"[^a-z0-9]+", "_", h_clean.lower()).strip("_")
        if h_clean in CANONICAL_HEADERS:
            mapping[h_clean] = h_clean
        elif norm in HEADER_ALIASES:
            mapping[h_clean] = HEADER_ALIASES[norm]

    if explicit_mapping:
        for src, target in explicit_mapping.items():
            src_s = str(src or "").strip()
            tgt_s = str(target or "").strip()
            if not src_s:
                continue
            if tgt_s == "" or tgt_s.lower() == "__ignore__":
                mapping.pop(src_s, None)
            elif tgt_s in CANONICAL_HEADERS:
                mapping[src_s] = tgt_s
    return mapping


def _parse_bool(val: Any, default: bool = False) -> Tuple[bool, Optional[str]]:
    if val is None or str(val).strip() == "":
        return default, None
    if isinstance(val, bool):
        return val, None
    s = str(val).strip().lower()
    if s in ("true", "1", "yes", "y"):
        return True, None
    if s in ("false", "0", "no", "n"):
        return False, None
    return default, f"Invalid boolean value '{val}' (expected true/false/yes/no/1/0)"


def _parse_services(val: Any) -> List[str]:
    if val is None:
        return []
    if isinstance(val, list):
        items = [str(x).strip().upper() for x in val if str(x).strip()]
    else:
        items = [p.strip().upper() for p in re.split(r"[,;|]", str(val)) if p.strip()]
    seen = set()
    out: List[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _normalize_name_key(name: str) -> str:
    return re.sub(r"\s+", " ", (name or "").strip().lower())


def _apply_row_mapping(
    raw_row: Dict[str, Any],
    effective_mapping: Dict[str, str],
    explicit_mapping: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    mapped: Dict[str, Any] = {}
    # First apply inferred/explicit header mapping from raw_row keys
    for src_key, val in raw_row.items():
        if src_key in effective_mapping:
            target = effective_mapping[src_key]
            if target not in mapped or str(mapped[target] or "").strip() == "":
                mapped[target] = val
    # Also support direct canonical keys if raw_row passed JSON rows without header alias
    if not explicit_mapping:
        for k in CANONICAL_HEADERS:
            if k in raw_row and k not in mapped:
                mapped[k] = raw_row[k]
    return mapped


def validate_and_preview_rows(
    raw_rows: List[Dict[str, Any]],
    *,
    headers: Optional[List[str]] = None,
    field_mapping: Optional[Dict[str, str]] = None,
    existing_clients: Optional[List[dict]] = None,
) -> Dict[str, Any]:
    """Validate rows, check PAN/GSTIN(mod-36)/TAN/CIN/LLPIN, and detect duplicates.

    Existing client records are NEVER modified or overwritten.
    """
    detected_headers = list(headers or [])
    if not detected_headers and raw_rows:
        seen_h: List[str] = []
        for r in raw_rows:
            for k in r.keys():
                if k not in seen_h:
                    seen_h.append(k)
        detected_headers = seen_h

    effective_mapping = suggest_field_mapping(detected_headers, explicit_mapping=field_mapping)

    # Build lookup indexes from existing organization clients (read-only)
    existing_by_pan: Dict[str, dict] = {}
    existing_by_gstin: Dict[str, dict] = {}
    existing_by_code: Dict[str, dict] = {}
    existing_by_name: Dict[str, dict] = {}

    for c in existing_clients or []:
        cid = str(c.get("_id") or c.get("id") or "")
        cname = str(c.get("name") or "")
        ref = {"id": cid, "name": cname}
        pan = str(c.get("pan") or "").strip().upper()
        gstin = str(c.get("gstin") or "").strip().upper()
        code = str(c.get("client_code") or "").strip().upper()
        nkey = _normalize_name_key(cname)
        if pan:
            existing_by_pan.setdefault(pan, ref)
        if gstin:
            existing_by_gstin.setdefault(gstin, ref)
        if code:
            existing_by_code.setdefault(code, ref)
        if nkey:
            existing_by_name.setdefault(nkey, ref)

    seen_pans: Dict[str, int] = {}
    seen_gstins: Dict[str, int] = {}
    seen_codes: Dict[str, int] = {}
    seen_names: Dict[str, int] = {}

    preview_rows: List[Dict[str, Any]] = []
    all_errors: List[Dict[str, Any]] = []
    valid_count = 0
    duplicate_count = 0
    error_count = 0
    now_iso = datetime.now(timezone.utc).isoformat()

    for idx, raw_row in enumerate(raw_rows, start=1):
        mapped = _apply_row_mapping(raw_row, effective_mapping, explicit_mapping=field_mapping)
        row_errors: List[Dict[str, str]] = []
        dup_reasons: List[str] = []

        name = str(mapped.get("name") or "").strip()
        if not name:
            row_errors.append({"field": "name", "code": "MISSING_NAME", "message": "Client name is required"})

        raw_etype = str(mapped.get("entity_type") or "").strip()
        if not raw_etype:
            entity_type = "proprietorship"
        else:
            et_norm = raw_etype.lower().replace("-", "_")
            entity_type = ENTITY_TYPE_ALIASES.get(raw_etype.lower(), et_norm)
            if entity_type not in ENTITY_TYPES:
                row_errors.append(
                    {
                        "field": "entity_type",
                        "code": "INVALID_ENTITY_TYPE",
                        "message": f"Unsupported entity_type '{raw_etype}'",
                    }
                )

        pan = str(mapped.get("pan") or "").strip().upper()
        if pan and not PAN_REGEX.match(pan):
            row_errors.append(
                {
                    "field": "pan",
                    "code": "INVALID_PAN",
                    "message": f"Invalid PAN format '{pan}' (expected 5 letters, 4 digits, 1 letter)",
                }
            )

        gstin = str(mapped.get("gstin") or "").strip().upper()
        if gstin:
            gst_res = validate_gstin(gstin)
            if not gst_res.get("valid"):
                row_errors.append(
                    {
                        "field": "gstin",
                        "code": "INVALID_GSTIN",
                        "message": f"Invalid GSTIN '{gstin}': {gst_res.get('reason', 'checksum/format error')}",
                    }
                )

        tan = str(mapped.get("tan") or "").strip().upper()
        if tan and not TAN_REGEX.match(tan):
            row_errors.append(
                {
                    "field": "tan",
                    "code": "INVALID_TAN",
                    "message": f"Invalid TAN format '{tan}' (expected 4 letters, 5 digits, 1 letter)",
                }
            )

        cin_llpin = str(mapped.get("cin_llpin") or "").strip().upper()
        if cin_llpin and not (CIN_REGEX.match(cin_llpin) or LLPIN_REGEX.match(cin_llpin)):
            row_errors.append(
                {
                    "field": "cin_llpin",
                    "code": "INVALID_CIN_LLPIN",
                    "message": f"Invalid CIN/LLPIN format '{cin_llpin}'",
                }
            )

        email = str(mapped.get("email") or "").strip().lower()
        if email and not EMAIL_REGEX.match(email):
            row_errors.append(
                {
                    "field": "email",
                    "code": "INVALID_EMAIL",
                    "message": f"Invalid email '{email}'",
                }
            )

        phone = str(mapped.get("phone") or "").strip()
        state = str(mapped.get("state") or "").strip()
        services = _parse_services(mapped.get("services"))

        adv_tax, adv_err = _parse_bool(mapped.get("advance_tax_applicable"), default=False)
        if adv_err:
            row_errors.append({"field": "advance_tax_applicable", "code": "INVALID_BOOLEAN", "message": adv_err})

        roc_app, roc_err = _parse_bool(
            mapped.get("roc_applicable"),
            default=(entity_type in ("pvt_ltd", "pub_ltd", "llp") and bool(cin_llpin)),
        )
        if roc_err:
            row_errors.append({"field": "roc_applicable", "code": "INVALID_BOOLEAN", "message": roc_err})

        explicit_code = str(mapped.get("client_code") or "").strip().upper()
        client_code = explicit_code or (
            f"CLT-{hashlib.sha256(name.encode()).hexdigest()[:6].upper()}" if name else ""
        )

        # Duplicate checks (existing org clients + intra-file)
        if pan:
            if pan in existing_by_pan:
                dup_reasons.append(f"PAN {pan} already exists ({existing_by_pan[pan]['name']})")
            elif pan in seen_pans:
                dup_reasons.append(f"Duplicate PAN {pan} in file (row {seen_pans[pan]})")

        if gstin:
            if gstin in existing_by_gstin:
                dup_reasons.append(f"GSTIN {gstin} already exists ({existing_by_gstin[gstin]['name']})")
            elif gstin in seen_gstins:
                dup_reasons.append(f"Duplicate GSTIN {gstin} in file (row {seen_gstins[gstin]})")

        if explicit_code:
            if explicit_code in existing_by_code:
                dup_reasons.append(f"Client code {explicit_code} already exists ({existing_by_code[explicit_code]['name']})")
            elif explicit_code in seen_codes:
                dup_reasons.append(f"Duplicate client_code {explicit_code} in file (row {seen_codes[explicit_code]})")

        nkey = _normalize_name_key(name)
        if nkey:
            if nkey in existing_by_name:
                dup_reasons.append(f"Client name '{name}' already exists ({existing_by_name[nkey]['name']})")
            elif nkey in seen_names:
                dup_reasons.append(f"Duplicate client name '{name}' in file (row {seen_names[nkey]})")

        # Register seen keys for intra-file duplicate detection
        if pan and pan not in seen_pans:
            seen_pans[pan] = idx
        if gstin and gstin not in seen_gstins:
            seen_gstins[gstin] = idx
        if explicit_code and explicit_code not in seen_codes:
            seen_codes[explicit_code] = idx
        if nkey and nkey not in seen_names:
            seen_names[nkey] = idx

        is_duplicate = len(dup_reasons) > 0
        has_errors = len(row_errors) > 0

        if has_errors:
            status = "ERROR"
            error_count += 1
            for err in row_errors:
                all_errors.append({"row": idx, "name": name, **err})
        elif is_duplicate:
            status = "DUPLICATE"
            duplicate_count += 1
        else:
            status = "VALID"
            valid_count += 1

        normalized_client = {
            "name": name,
            "client_code": client_code,
            "entity_type": entity_type if entity_type in ENTITY_TYPES else "proprietorship",
            "pan": pan,
            "gstin": gstin,
            "tan": tan,
            "cin_llpin": cin_llpin,
            "email": email,
            "phone": phone,
            "state": state,
            "services": services,
            "advance_tax_applicable": adv_tax,
            "roc_applicable": roc_app,
            "gst_frequency": "monthly" if gstin else "none",
            "tds_applicable": bool(tan),
            "tax_audit_applicable": "AUD-01" in services,
            "business_activity": "Services",
            "financial_year": "2025-26",
            "tags": ["Active", "Bulk Imported"],
            "status": "active",
            "created_at": now_iso,
        }

        preview_rows.append(
            {
                "row": idx,
                "status": status,
                "is_valid": status == "VALID",
                "is_duplicate": is_duplicate,
                "duplicate_reasons": dup_reasons,
                "errors": row_errors,
                "client": normalized_client,
            }
        )

    return {
        "canonical_headers": list(CANONICAL_HEADERS),
        "detected_headers": detected_headers,
        "field_mapping": effective_mapping,
        "total_rows": len(raw_rows),
        "valid_rows": valid_count,
        "duplicate_rows": duplicate_count,
        "error_rows": error_count,
        "errors": all_errors,
        "rows": preview_rows,
    }
