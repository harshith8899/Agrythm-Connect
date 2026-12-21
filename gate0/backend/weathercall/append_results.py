"""Append plain worksheet parts without rewriting source cells or formula caches."""
import io
import re
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED


def append_results(raw, report):
    out = io.BytesIO()
    wb, rel, ct = "xl/workbook.xml","xl/_rels/workbook.xml.rels","[Content_Types].xml"
    with ZipFile(io.BytesIO(raw)) as src, ZipFile(io.BytesIO(report)) as extra, \
            ZipFile(out,"w",ZIP_DEFLATED) as dst:
        parts = {p:src.read(p).decode("utf-8") for p in (wb,rel,ct)}
        sheets = ET.fromstring(parts[wb]).findall(".//{*}sheet")
        number = max(int(s.get("sheetId")) for s in sheets)
        ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        for j,title in enumerate(("Agrythm progress","Agrythm responses"),1):
            if any(s.get("name").lower()==title.lower() for s in sheets):
                raise ValueError("Use the original input, not a previous report")
            rid = f"agrResult{j}"
            path = f"worksheets/agrResult{j}.xml"
            if rid in parts[rel] or "xl/"+path in src.namelist():
                raise ValueError("Report already exists")
            for part,tag,node in (
                (wb,"sheets",f'<sheet xmlns:r="{ns}" name="{title}" sheetId="{number+j}" r:id="{rid}"/>'),
                (rel,"Relationships",f'<Relationship Id="{rid}" Type="{ns}/worksheet" Target="{path}"/>'),
                (ct,"Types",f'<Override PartName="/xl/{path}" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')):
                end = f"</{tag}>"
                if end not in parts[part]:
                    raise ValueError("Unsupported XLSX package")
                parts[part] = parts[part].replace(end,node+end)
            xml = extra.read(f"xl/worksheets/sheet{j}.xml")
            dst.writestr("xl/"+path,re.sub(rb' s="[0-9]+"',b'',xml))
        for name in src.namelist():
            dst.writestr(name,parts[name].encode() if name in parts else src.read(name))
    return out.getvalue()
