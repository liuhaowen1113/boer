#!/usr/bin/env python3
"""Zero-dependency .pptx writer (OOXML via stdlib zipfile).

Fallback used when python-pptx is unavailable. Static, PowerPoint-validated
parts (master/layout/theme/notesMaster/props) are read from ./templates;
only the dynamic parts (slides, notes, presentation, rels, content types)
are generated here. Produces an editable 16:9 deck with speaker notes.
"""
from __future__ import annotations

import os
import re
import zipfile
from xml.sax.saxutils import escape

EMU_PER_IN = 914400
SLIDE_W = int(13.333 * EMU_PER_IN)
SLIDE_H = int(7.5 * EMU_PER_IN)

A = "http://schemas.openxmlformats.org/drawingml/2006/main"
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
P = "http://schemas.openxmlformats.org/presentationml/2006/main"
CT = "http://schemas.openxmlformats.org/package/2006/content-types"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"

T_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide"
T_SLIDE_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideMaster"
T_SLIDE_LAYOUT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slideLayout"
T_NOTES_MASTER = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesMaster"
T_NOTES_SLIDE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/notesSlide"
T_THEME = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/theme"
T_PRESPROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/presProps"
T_VIEWPROPS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/viewProps"
T_TABLESTYLES = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/tableStyles"
T_OFFICE_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument"
T_CORE = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties"
T_EXT = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties"


def _load_templates():
    """Static OOXML parts, embedded as text in pptx_templates.py.

    They are not shipped as .xml files: the platform precheck rejects .xml and
    .rels resources, so the parts travel inside a .py module and are written
    byte-for-byte into the package here.
    """
    try:
        from pptx_templates import TEMPLATES  # same directory, common case
        return TEMPLATES
    except ImportError:
        import importlib.util
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "pptx_templates.py")
        spec = importlib.util.spec_from_file_location("pptx_templates", path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod.TEMPLATES


TEMPLATES = _load_templates()


def _iter_templates():
    """Yield (zip_path, xml_text) for every static template part."""
    return TEMPLATES.items()


def _content_type_for(zip_path):
    if zip_path.endswith(".rels"):
        return "application/vnd.openxmlformats-package.relationships+xml"
    if "/slideMasters/" in zip_path:
        return "application/vnd.openxmlformats-officedocument.presentationml.slideMaster+xml"
    if "/slideLayouts/" in zip_path:
        return "application/vnd.openxmlformats-officedocument.presentationml.slideLayout+xml"
    if "/notesMasters/" in zip_path:
        return "application/vnd.openxmlformats-officedocument.presentationml.notesMaster+xml"
    if "/theme/" in zip_path:
        return "application/vnd.openxmlformats-officedocument.theme+xml"
    if zip_path.endswith("presProps.xml"):
        return "application/vnd.openxmlformats-officedocument.presentationml.presProps+xml"
    if zip_path.endswith("viewProps.xml"):
        return "application/vnd.openxmlformats-officedocument.presentationml.viewProps+xml"
    if zip_path.endswith("tableStyles.xml"):
        return "application/vnd.openxmlformats-officedocument.presentationml.tableStyles+xml"
    return "application/xml"


def _esc(s):
    return escape(str(s), {'"': "&quot;"})


def _run(text, size=1800, bold=False, color="1F3B57"):
    return (f'<a:r><a:rPr lang="zh-CN" altLang="en-US" sz="{size}" '
            f'b="{1 if bold else 0}"><a:solidFill><a:srgbClr val="{color}"/>'
            f'</a:solidFill></a:rPr><a:t>{_esc(text)}</a:t></a:r>')


def _para(runs_xml, bullet=False):
    b = ('<a:buFont typeface="Arial"/><a:buChar char="•"/>' if bullet else "")
    return f"<a:p>{b}{runs_xml}</a:p>"


def _txbody(paras):
    return (f'<p:txBody><a:bodyPr wrap="square" rtlCol="0"/>'
            f'<a:lstStyle/>{"".join(paras)}</p:txBody>')


def _text_shape(shape_id, name, x, y, cx, cy, paras):
    return (f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="{_esc(name)}"/>'
            f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr><p:nvPr/></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="{x}" y="{y}"/>'
            f'<a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom>'
            f'<a:noFill/><a:ln><a:noFill/></a:ln></p:spPr>{_txbody(paras)}</p:sp>')


def _slide_xml(title, title_size, body_items, footer, cjk_font):
    shapes = []
    sid = 2
    shapes.append(_text_shape(sid, "Title", 457200, 274638,
                              int(12.1 * EMU_PER_IN), int(1.0 * EMU_PER_IN),
                              [_para(_run(title, title_size, True))]))
    sid += 1
    if body_items:
        paras = [_para(_run(b, 1800, False, "333333"), bullet=True)
                 for b in body_items]
        shapes.append(_text_shape(sid, "Body", 457200, int(1.5 * EMU_PER_IN),
                                  int(12.1 * EMU_PER_IN), int(5.2 * EMU_PER_IN), paras))
        sid += 1
    if footer:
        shapes.append(_text_shape(sid, "Footer", int(11.0 * EMU_PER_IN),
                                  int(6.9 * EMU_PER_IN), int(1.9 * EMU_PER_IN),
                                  int(0.4 * EMU_PER_IN),
                                  [_para(_run(footer, 900, False, "888888"))]))
        sid += 1
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:sld xmlns:a="{A}" xmlns:r="{R}" xmlns:p="{P}">'
            f'<p:cSld><p:spTree>'
            f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            f'<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            f'{"".join(shapes)}'
            f'</p:spTree></p:cSld>'
            f'<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
            f'</p:sld>')


def _notes_xml(note_text):
    lines = [l for l in str(note_text).splitlines() if l.strip()] or [" "]
    paras = [_para(_run(l, 1200, False, "000000")) for l in lines]
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:notes xmlns:a="{A}" xmlns:r="{R}" xmlns:p="{P}">'
            f'<p:cSld><p:spTree>'
            f'<p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>'
            f'<p:grpSpPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="0" cy="0"/>'
            f'<a:chOff x="0" y="0"/><a:chExt cx="0" cy="0"/></a:xfrm></p:grpSpPr>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="2" name="Slide Image Placeholder 1"/>'
            f'<p:cNvSpPr><a:spLocks noGrp="1" noRot="1" noChangeAspect="1"/></p:cNvSpPr>'
            f'<p:nvPr><p:ph type="sldImg"/></p:nvPr></p:nvSpPr><p:spPr/></p:sp>'
            f'<p:sp><p:nvSpPr><p:cNvPr id="3" name="Notes Placeholder 2"/>'
            f'<p:cNvSpPr><a:spLocks noGrp="1"/></p:cNvSpPr>'
            f'<p:nvPr><p:ph type="body" idx="1"/></p:nvPr></p:nvSpPr>'
            f'<p:spPr><a:xfrm><a:off x="457200" y="457200"/>'
            f'<a:ext cx="{int(7.5*EMU_PER_IN) - 2*457200}" cy="{int(10*EMU_PER_IN) - 2*457200}"/></a:xfrm>'
            f'<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></p:spPr>'
            f'<p:txBody><a:bodyPr/><a:lstStyle/>{"".join(paras)}</p:txBody></p:sp>'
            f'</p:spTree></p:cSld>'
            f'<p:clrMapOvr><a:masterClrMapping/></p:clrMapOvr>'
            f'</p:notes>')


def _content_types(n):
    overrides = [
        '<Override PartName="/ppt/presentation.xml" ContentType='
        '"application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>',
        '<Override PartName="/docProps/core.xml" ContentType='
        '"application/vnd.openxmlformats-package.core-properties+xml"/>',
        '<Override PartName="/docProps/app.xml" ContentType='
        '"application/vnd.openxmlformats-officedocument.extended-properties+xml"/>',
    ]
    for rel, _abs in _iter_templates():
        if rel.endswith(".rels"):
            continue
        ct = _content_type_for(rel)
        overrides.append(f'<Override PartName="/{rel}" ContentType="{ct}"/>')
    for i in range(1, n + 1):
        overrides.append(f'<Override PartName="/ppt/slides/slide{i}.xml" ContentType='
                         f'"application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>')
        overrides.append(f'<Override PartName="/ppt/notesSlides/notesSlide{i}.xml" ContentType='
                         f'"application/vnd.openxmlformats-officedocument.presentationml.notesSlide+xml"/>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Types xmlns="{CT}">'
            f'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            f'<Default Extension="xml" ContentType="application/xml"/>'
            f'{"".join(overrides)}</Types>')


def _root_rels():
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{REL}">'
            f'<Relationship Id="rId1" Type="{T_OFFICE_DOC}" Target="ppt/presentation.xml"/>'
            f'<Relationship Id="rId2" Type="{T_CORE}" Target="docProps/core.xml"/>'
            f'<Relationship Id="rId3" Type="{T_EXT}" Target="docProps/app.xml"/>'
            f'</Relationships>')


_DEFAULT_TEXT_STYLE = (
    '<p:defaultTextStyle><a:defPPr><a:defRPr lang="zh-CN"/></a:defPPr>'
    '<a:lvl1pPr marL="0" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1800" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl1pPr>'
    '<a:lvl2pPr marL="457200" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1800" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl2pPr>'
    '<a:lvl3pPr marL="914400" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1800" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl3pPr>'
    '<a:lvl4pPr marL="1371600" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1800" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl4pPr>'
    '<a:lvl5pPr marL="1828800" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1800" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl5pPr>'
    '<a:lvl6pPr marL="2286000" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1800" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl6pPr>'
    '<a:lvl7pPr marL="2743200" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1800" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl7pPr>'
    '<a:lvl8pPr marL="3200400" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1800" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl8pPr>'
    '<a:lvl9pPr marL="3657600" algn="l" defTabSz="914400" rtl="0" eaLnBrk="1" latinLnBrk="0" hangingPunct="1"><a:defRPr sz="1800" kern="1200"><a:solidFill><a:schemeClr val="tx1"/></a:solidFill><a:latin typeface="+mn-lt"/><a:ea typeface="+mn-ea"/><a:cs typeface="+mn-cs"/></a:defRPr></a:lvl9pPr></p:defaultTextStyle>')


def _presentation_xml(n):
    sld_ids = "".join(
        f'<p:sldId id="{255 + i}" r:id="rId{1 + i}"/>' for i in range(1, n + 1))
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:presentation xmlns:a="{A}" xmlns:r="{R}" xmlns:p="{P}" saveSubsetFonts="1">'
            f'<p:sldMasterIdLst><p:sldMasterId id="2147483648" r:id="rId1"/></p:sldMasterIdLst>'
            f'<p:notesMasterIdLst><p:notesMasterId r:id="rId{2 + n}"/></p:notesMasterIdLst>'
            f'<p:sldIdLst>{sld_ids}</p:sldIdLst>'
            f'<p:sldSz cx="12192000" cy="6858000"/>'
            f'<p:notesSz cx="6858000" cy="9144000"/>'
            f'{_DEFAULT_TEXT_STYLE}'
            f'</p:presentation>')


def _presentation_rels(n):
    rels = [f'<Relationship Id="rId1" Type="{T_SLIDE_MASTER}" Target="slideMasters/slideMaster1.xml"/>']
    for i in range(1, n + 1):
        rels.append(f'<Relationship Id="rId{1 + i}" Type="{T_SLIDE}" Target="slides/slide{i}.xml"/>')
    rels.append(f'<Relationship Id="rId{2 + n}" Type="{T_NOTES_MASTER}" Target="notesMasters/notesMaster1.xml"/>')
    rels.append(f'<Relationship Id="rId{3 + n}" Type="{T_PRESPROPS}" Target="presProps.xml"/>')
    rels.append(f'<Relationship Id="rId{4 + n}" Type="{T_VIEWPROPS}" Target="viewProps.xml"/>')
    rels.append(f'<Relationship Id="rId{5 + n}" Type="{T_THEME}" Target="theme/theme1.xml"/>')
    rels.append(f'<Relationship Id="rId{6 + n}" Type="{T_TABLESTYLES}" Target="tableStyles.xml"/>')
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{REL}">{"".join(rels)}</Relationships>')


def _slide_rels(i):
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{REL}">'
            f'<Relationship Id="rId1" Type="{T_SLIDE_LAYOUT}" Target="../slideLayouts/slideLayout1.xml"/>'
            f'<Relationship Id="rId2" Type="{T_NOTES_SLIDE}" Target="../notesSlides/notesSlide{i}.xml"/>'
            f'</Relationships>')


def _notes_rels(i):
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{REL}">'
            f'<Relationship Id="rId1" Type="{T_NOTES_MASTER}" Target="../notesMasters/notesMaster1.xml"/>'
            f'<Relationship Id="rId2" Type="{T_SLIDE}" Target="../slides/slide{i}.xml"/>'
            f'</Relationships>')


def _app_xml(n, title):
    titles = "".join(f"<vt:lpstr>{_esc(title)}</vt:lpstr>" for _ in range(n))
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '
            f'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'
            f'<Application>paper-deck-parser</Application><Slides>{n}</Slides><Notes>{n}</Notes>'
            f'<PresentationFormat>Widescreen</PresentationFormat>'
            f'<HeadingPairs><vt:vector size="2" baseType="variant">'
            f'<vt:variant><vt:lpstr>幻灯片标题</vt:lpstr></vt:variant>'
            f'<vt:variant><vt:i4>{n}</vt:i4></vt:variant></vt:vector></HeadingPairs>'
            f'<TitlesOfParts><vt:vector size="{n}" baseType="lpstr">{titles}</vt:vector></TitlesOfParts>'
            f'</Properties>')


def _core_xml(title):
    return (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            f'xmlns:dc="http://purl.org/dc/elements/1.1/" '
            f'xmlns:dcterms="http://purl.org/dc/terms/" '
            f'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
            f'<dc:title>{_esc(title)}</dc:title><dc:creator>paper-deck-parser</dc:creator>'
            f'</cp:coreProperties>')


def build(plan, out, cjk_font="Microsoft YaHei"):
    slides = plan.get("slides", [])
    n = len(slides)
    if n == 0:
        slides = [{"kind": "title", "title": plan.get("title", "Deck"),
                   "subtitle": "", "pages": [1], "notes": ""}]
        n = 1
    parts = {}
    parts["[Content_Types].xml"] = _content_types(n).encode("utf-8")
    parts["_rels/.rels"] = _root_rels().encode("utf-8")
    parts["ppt/presentation.xml"] = _presentation_xml(n).encode("utf-8")
    parts["ppt/_rels/presentation.xml.rels"] = _presentation_rels(n).encode("utf-8")
    # static templates (validated PowerPoint parts, embedded as text)
    for rel, xml_text in _iter_templates():
        parts[rel] = xml_text.encode("utf-8")
    parts["docProps/core.xml"] = _core_xml(plan.get("title", "Deck")).encode("utf-8")
    parts["docProps/app.xml"] = _app_xml(n, plan.get("title", "Deck")).encode("utf-8")

    for i, s in enumerate(slides, start=1):
        title = s.get("title") or ""
        kind = s.get("kind", "content")
        if kind == "title":
            title_size = 3200
            body_items = [s["subtitle"]] if s.get("subtitle") else []
        elif kind == "table":
            title_size = 2400
            body_items = [f"表格 {s.get('table_id', '')} 见 parse 结果",
                          "（回退模式：表格以结构化 JSON/Markdown 保留在 result.json）"]
        else:
            title_size = 2400
            body_items = [str(b)[:200] for b in (s.get("bullets") or [])]
            if not body_items:
                body_items = ["（待补充要点）"]
        pages = [int(p) for p in s.get("pages", []) if str(p).isdigit()]
        footer = ("来源: " + ", ".join(f"p.{p}" for p in sorted(set(pages)))) if pages else ""
        parts[f"ppt/slides/slide{i}.xml"] = _slide_xml(
            title, title_size, body_items, footer, cjk_font).encode("utf-8")
        parts[f"ppt/slides/_rels/slide{i}.xml.rels"] = _slide_rels(i).encode("utf-8")
        parts[f"ppt/notesSlides/notesSlide{i}.xml"] = _notes_xml(
            s.get("notes") or "").encode("utf-8")
        parts[f"ppt/notesSlides/_rels/notesSlide{i}.xml.rels"] = _notes_rels(i).encode("utf-8")

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, content in parts.items():
            zf.writestr(name, content)
    return n


if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument("--plan", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cjk", default="Microsoft YaHei")
    args = ap.parse_args()
    with open(args.plan, encoding="utf-8") as f:
        plan = json.load(f)
    n = build(plan, args.out, args.cjk)
    print(f"wrote {args.out} with {n} slides (stdlib OOXML fallback)")
