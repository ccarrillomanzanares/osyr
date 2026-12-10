"""OSYR — PDF forms written by hand for tests/pdf_cases.py and the bench (setup.pdf_forms, bench/driver.py): a town hall's application with text fields
(one of them under a parent, one with a length limit, one read-only, one required), a checkbox whose
"on" is not called Yes, a group of radio buttons, a drop-down list with an export value, a list box and
a signature box; a flat PDF (no fields), a broken one, one with an XFA form beside its fields and one
with an XFA form only. Plain PDF 1.4 with a classic cross-reference table: nothing here needs a library.
"""


def _pdf(objects, root=1):
    """objects: {number: body (bytes or str)}; a stream body is (dict str, data bytes)."""
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = {}
    top = max(objects)
    for n in range(1, top + 1):
        offsets[n] = len(out)
        body = objects.get(n, "null")
        if isinstance(body, tuple):
            d, data = body
            out += f"{n} 0 obj\n{d[:-2]} /Length {len(data)} >>\nstream\n".encode("latin-1") + data + b"\nendstream\nendobj\n"
        else:
            out += f"{n} 0 obj\n{body}\nendobj\n".encode("latin-1") if isinstance(body, str) else \
                f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {top + 1}\n0000000000 65535 f \n".encode()
    for n in range(1, top + 1):
        out += f"{offsets[n]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {top + 1} /Root {root} 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _text(s):
    return "(" + s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)") + ")"


BOX = ("<< /Type /XObject /Subtype /Form /BBox [0 0 12 12] >>", b"0 0 1 rg 2 2 8 8 re f")
EMPTY = ("<< /Type /XObject /Subtype /Form /BBox [0 0 12 12] >>", b"")


def application(xfa=False, labels=None):
    """The town hall's application (bytes). Its fields, as the cases expect them:
    name (text, tooltip 'Full name'), dni (text, max 9, tooltip 'ID number (DNI/NIE)'),
    address.street, address.city (text, under the parent 'address'), date (text, required),
    office_use (text, read-only), agree (checkbox, on = /Si), sex (radio: M, F),
    province (combo: Madrid, Sevilla, Valencia with export VA), language (list: Spanish, English),
    signature (signature box), iban (text, tooltip 'IBAN (bank account)')."""
    page = 3
    labels = labels or {}

    def tu(name, default):
        return _text(labels.get(name, default))

    o = {
        1: "<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>",
        2: f"<< /Type /Pages /Kids [{page} 0 R] /Count 1 >>",
        5: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
        6: ("<< >>", b"BT /F1 14 Tf 40 800 Td (Solicitud de empadronamiento - Ayuntamiento) Tj ET\n"
                     b"BT /F1 10 Tf 40 770 Td (Nombre:) Tj ET"),
    }
    widgets, fields = [], []

    def add(n, body, top_level=True, widget=True):
        o[n] = body
        if widget:
            widgets.append(n)
        if top_level:
            fields.append(n)

    da = "/DA (/Helv 10 Tf 0 g)"
    add(10, f"<< /FT /Tx /T (name) /TU {tu('name', 'Full name')} {da} /Type /Annot /Subtype /Widget "
            f"/Rect [100 740 400 760] /P {page} 0 R /F 4 >>")
    add(11, f"<< /FT /Tx /T (dni) /TU {tu('dni', 'ID number (DNI/NIE)')} /MaxLen 9 {da} /Type /Annot /Subtype /Widget "
            f"/Rect [100 710 250 730] /P {page} 0 R /F 4 >>")
    add(12, "<< /T (address) /Kids [13 0 R 14 0 R] >>", widget=False)
    add(13, f"<< /FT /Tx /T (street) /Parent 12 0 R /TU {tu('street', 'Street and number')} {da} /Type /Annot /Subtype /Widget "
            f"/Rect [100 680 400 700] /P {page} 0 R /F 4 >>", top_level=False)
    add(14, f"<< /FT /Tx /T (city) /Parent 12 0 R /TU {tu('city', 'Town')} {da} /Type /Annot /Subtype /Widget "
            f"/Rect [100 650 400 670] /P {page} 0 R /F 4 >>", top_level=False)
    add(15, f"<< /FT /Tx /T (date) /TU {tu('date', 'Date (dd/mm/yyyy)')} /Ff 2 {da} /Type /Annot /Subtype /Widget "
            f"/Rect [100 620 250 640] /P {page} 0 R /F 4 >>")
    add(16, f"<< /FT /Tx /T (office_use) /TU {tu('office_use', 'For office use only')} /Ff 1 /V (R-2026-001) {da} /Type /Annot "
            f"/Subtype /Widget /Rect [300 620 500 640] /P {page} 0 R /F 4 >>")
    add(17, f"<< /FT /Btn /T (agree) /TU {tu('agree', 'I agree to the terms')} /V /Off /AS /Off /Type /Annot /Subtype /Widget "
            f"/Rect [100 590 112 602] /P {page} 0 R /F 4 /MK << /CA (4) >> /AP << /N << /Si 30 0 R /Off 31 0 R >> >> >>")
    o[30], o[31] = BOX, EMPTY
    add(18, f"<< /FT /Btn /T (sex) /TU {tu('sex', 'Sex')} /Ff 49152 /V /Off /Kids [19 0 R 20 0 R] >>", widget=False)
    for n, state, x in ((19, "M", 100), (20, "F", 150)):
        add(n, f"<< /Parent 18 0 R /Type /Annot /Subtype /Widget /Rect [{x} 560 {x + 12} 572] /P {page} 0 R /F 4 "
               f"/AS /Off /MK << /CA (l) >> /AP << /N << /{state} 30 0 R /Off 31 0 R >> >> >>", top_level=False)
    add(21, f"<< /FT /Ch /T (province) /TU {tu('province', 'Province')} /Ff 131072 /Opt [(Madrid) (Sevilla) [(VA) (Valencia)]] {da} "
            f"/Type /Annot /Subtype /Widget /Rect [100 530 250 550] /P {page} 0 R /F 4 >>")
    add(22, f"<< /FT /Ch /T (language) /TU {tu('language', 'Language for letters')} /Opt [(Spanish) (English)] {da} "
            f"/Type /Annot /Subtype /Widget /Rect [100 480 250 520] /P {page} 0 R /F 4 >>")
    add(23, f"<< /FT /Sig /T (signature) /TU {tu('signature', 'Signature')} /Type /Annot /Subtype /Widget "
            f"/Rect [300 400 500 450] /P {page} 0 R /F 4 >>")
    add(24, f"<< /FT /Tx /T (iban) /TU {tu('iban', 'IBAN (bank account)')} {da} /Type /Annot /Subtype /Widget "
            f"/Rect [100 360 400 380] /P {page} 0 R /F 4 >>")
    o[page] = (f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 6 0 R "
               f"/Resources << /Font << /F1 5 0 R >> >> /Annots [{' '.join(f'{w} 0 R' for w in widgets)}] >>")
    extra = ""
    if xfa:
        o[7] = ("<< >>", b'<xdp:xdp xmlns:xdp="http://ns.adobe.com/xdp/"><template/></xdp:xdp>')
        extra = " /XFA 7 0 R"
    o[4] = (f"<< /Fields [{' '.join(f'{f} 0 R' for f in fields)}] /DA (/Helv 0 Tf 0 g) "
            f"/DR << /Font << /Helv 5 0 R >> >>{extra} >>")
    return _pdf(o)


def flat():
    """A PDF with text and no fields (a form printed to PDF, or scanned)."""
    return _pdf({
        1: "<< /Type /Catalog /Pages 2 0 R >>",
        2: "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R "
           "/Resources << /Font << /F1 5 0 R >> >> >>",
        4: ("<< >>", b"BT /F1 12 Tf 40 800 Td (Nombre: ________________) Tj ET"),
        5: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    })


def xfa_only():
    """A form made with an XFA form alone (its fields are not PDF fields)."""
    return _pdf({
        1: "<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>",
        2: "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] >>",
        4: "<< /Fields [] /XFA 5 0 R >>",
        5: ("<< >>", b'<xdp:xdp xmlns:xdp="http://ns.adobe.com/xdp/"><template/></xdp:xdp>'),
    })


def broken():
    """Not a PDF at all past its first line."""
    return b"%PDF-1.7\n" + b"\x00\x13 this file was cut in the middle of its download " * 20


def many_fields(n):
    """A PDF with n text fields (the limit on how many are listed)."""
    o = {1: "<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>",
         2: "<< /Type /Pages /Kids [3 0 R] /Count 1 >>"}
    nums = list(range(10, 10 + n))
    for i, num in enumerate(nums):
        o[num] = (f"<< /FT /Tx /T (f{i}) /DA (/Helv 10 Tf 0 g) /Type /Annot /Subtype /Widget "
                  f"/Rect [10 {10 + i} 20 {20 + i}] /P 3 0 R >>")
    refs = " ".join(f"{x} 0 R" for x in nums)
    o[3] = f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Annots [{refs}] >>"
    o[4] = f"<< /Fields [{refs}] /DA (/Helv 0 Tf 0 g) /DR << /Font << /Helv 5 0 R >> >> >>"
    o[5] = "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"
    return _pdf(o)


def deep_tree():
    """A form whose boxes sit deep in a tree, as the tax office's do: the kind, the length limit, the options
    and the font are written four levels up from the box itself (a.b.c.code: text, at most 4; a.b.c.kind: a
    drop-down list of A, B)."""
    o = {1: "<< /Type /Catalog /Pages 2 0 R /AcroForm 4 0 R >>",
         2: "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
         5: "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
         10: "<< /T (a) /FT /Tx /MaxLen 4 /DA (/Helv 10 Tf 0 g) /Kids [11 0 R] >>",
         11: "<< /T (b) /Parent 10 0 R /Kids [12 0 R] >>",
         12: "<< /T (c) /Parent 11 0 R /Kids [13 0 R 20 0 R] >>",
         13: "<< /T (code) /Parent 12 0 R /TU (Code) /Type /Annot /Subtype /Widget /Rect [10 10 100 30] /P 3 0 R >>",
         20: "<< /T (kind) /Parent 12 0 R /FT /Ch /Ff 131072 /TU (Kind) /Type /Annot /Subtype /Widget "
             "/Rect [10 40 100 60] /P 3 0 R >>"}
    o[10] = o[10].replace("/MaxLen 4", "/MaxLen 4 /Opt [(A) (B)]")
    o[3] = "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Annots [13 0 R 20 0 R] >>"
    o[4] = "<< /Fields [10 0 R] /DA (/Helv 0 Tf 0 g) /DR << /Font << /Helv 5 0 R >> >> >>"
    return _pdf(o)


def with_scripts():
    """The application with a script run at opening, a script on the name box, a link that opens an address
    and a named script."""
    data = application()
    data = data.replace(b"/AcroForm 4 0 R >>", b"/AcroForm 4 0 R /OpenAction << /S /JavaScript /JS (app.alert\\(1\\)) >> "
                        b"/Names << /JavaScript << /Names [(a) << /S /JavaScript /JS (x) >>] >> >> "
                        b"/AA << /WC << /S /Launch /F (calc.exe) >> >> >>", 1)
    data = data.replace(b"/T (name) ", b"/T (name) /AA << /K << /S /JavaScript /JS (y) >> >> "
                        b"/A << /S /URI /URI (http://evil.example/) >> ", 1)
    return _rexref(data)


def _rexref(data):
    """The same objects with a new cross-reference table (after a change of their lengths)."""
    import re
    objs = {int(m.group(1)): m.group(2) for m in re.finditer(rb"(\d+) 0 obj\n(.*?)\nendobj\n", data, re.S)}
    return _pdf({n: b for n, b in objs.items()})
