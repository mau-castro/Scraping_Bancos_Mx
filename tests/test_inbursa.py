import pymupdf
import pytest

from Scraping_Bancos_MX.Funciones_Inbursa import InbursaExtractor

from conftest import reconcilia

CARATULA = "ESTADO DE CUENTA\nPERIODO Del 01 Ago. 2026 al 31 Ago. 2026 FECHA DE CORTE 31 Ago. 2026\n"
ENCABEZADO = "FECHA REFERENCIA CONCEPTO CARGOS ABONOS SALDO\n"
CID = "(cid:128)(cid:41)(cid:77)(cid:18)(cid:113)(cid:39)"


def _extraer(monkeypatch, *paginas):
    monkeypatch.setattr(InbursaExtractor, "_read_pdf_text", lambda self, ruta: list(paginas))
    return InbursaExtractor().extract("no-se-usa.pdf")


def test_dia_impreso_debajo_del_mes(monkeypatch):
    # La celda FECHA se parte en dos renglones: "AGO." arriba y el día abajo,
    # a veces con una línea de glifos (cid:N) en medio.
    pagina = (
        CARATULA + ENCABEZADO
        + "AGO. BALANCE INICIAL 1,000.00\n01\n"
        + "AGO. 1111111111 DEPOSITO SPEI 500.00 1,500.00\n"
        + "01 EMPRESA EJEMPLO SA DE CV\nBANCO EJEMPLO 000000000000000000\n"
        + "AGO. 2222222222 TRANSFERENCIA SPEI 200.00 1,300.00\n"
        + CID + "\n"
        + "02 PERSONA EJEMPLO " + CID + "\n"
        + "AGO. 03 3333333333 CHEQUE INBURSA 100.00 1,200.00\n"
        + "Cheque: 1 RFC: XAXX010101000\n"
    )
    df = _extraer(monkeypatch, pagina)
    assert df["fecha"].tolist() == ["01/AGO/2026", "02/AGO/2026", "03/AGO/2026"]
    assert df["deposito"].tolist() == [500.0, 0.0, 0.0]
    assert df["retiro"].tolist() == [0.0, 200.0, 100.0]
    assert df["descripcion"][0] == "1111111111 DEPOSITO SPEI EMPRESA EJEMPLO SA DE CV BANCO EJEMPLO 000000000000000000"
    assert df["descripcion"][1] == "2222222222 TRANSFERENCIA SPEI PERSONA EJEMPLO"
    assert not df["descripcion"].str.contains("cid:").any()
    assert reconcilia(df).empty


def test_compra_en_moneda_extranjera(monkeypatch):
    # El concepto trae el importe en la otra moneda; el saldo es el último de la línea.
    pagina = (
        CARATULA + ENCABEZADO
        + "AGO. 01 BALANCE INICIAL 10,000.00\n"
        + "AGO. 13 4444444444 HOTEL EJEMPLO GT 1520.49 GTQ /TC 3,490.50 6,509.50\n2.30\n"
        + "AGO. 14 5555555555 TIENDA EJEMPLO MX 92.00 6,417.50\n"
    )
    df = _extraer(monkeypatch, pagina)
    assert df["retiro"].tolist() == [3490.50, 92.00]
    assert df["saldo"].tolist() == [6509.50, 6417.50]
    assert reconcilia(df).empty


def test_dia_y_referencia_separados_por_poco_espacio(tmp_path):
    # "12" termina a 3 pt de la referencia: con la tolerancia por omisión de
    # pdfplumber (3 pt) quedaban pegados en "129876543210".
    ruta = tmp_path / "edc.pdf"
    doc = pymupdf.open()
    pagina = doc.new_page()
    pagina.insert_text((14, 60), "FECHA DE CORTE 31 Ago. 2026", fontsize=11)
    pagina.insert_text((14, 90), ENCABEZADO.strip(), fontsize=11)
    y = 120
    for texto, x in (("AGO.", 14), ("BALANCE INICIAL", 100), ("1,000.00", 520)):
        pagina.insert_text((x, y), texto, fontsize=11)
    x_dia = 14 + pymupdf.get_text_length("AGO. ", fontsize=11)
    fin_dia = x_dia + pymupdf.get_text_length("12", fontsize=11)
    y = 140
    for texto, x in (("AGO.", 14), ("12", x_dia), ("9876543210", fin_dia + 3.0),
                     ("DEPOSITO SPEI", 130), ("500.00", 470), ("1,500.00", 520)):
        pagina.insert_text((x, y), texto, fontsize=11)
    doc.save(ruta)

    df = InbursaExtractor().extract(str(ruta))
    assert df["fecha"].tolist() == ["12/AGO/2026"]
    assert df["descripcion"][0].startswith("9876543210 DEPOSITO SPEI")
    assert df["deposito"].tolist() == [500.0]
