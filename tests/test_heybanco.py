"""Pruebas del extractor de Hey Banco con un EDC sintético.

El "Estado de cuenta único" de Hey Banco puede traer varias subcuentas (otra
cuenta de cheques, la cuenta operativa del crédito revolvente, RegioCrédito),
cada una con su recuadro CUENTA / GAT NOMINAL y su propia tabla de
movimientos. El PDF se dibuja con PyMuPDF imitando ese formato, sin datos
personales.
"""

import pymupdf

from Scraping_Bancos_MX import Funciones_HeyBanco as H

from conftest import reconcilia

FUENTE = "helv"
TAM = 8
# x1 de cada columna, como en el PDF real
X_DIA = 46
X_CONCEPTO = 60
X1_CARGO, X1_ABONO, X1_SALDO = 410, 490, 570


def _derecha(pagina, y, x1, texto):
    x0 = x1 - pymupdf.get_text_length(texto, fontname=FUENTE, fontsize=TAM)
    pagina.insert_text((x0, y), texto, fontname=FUENTE, fontsize=TAM)


def _pagina_cuenta(doc, nombre, movimientos):
    p = doc.new_page(width=612, height=792)
    t = lambda xy, s: p.insert_text(xy, s, fontname=FUENTE, fontsize=TAM)
    t((40, 40), "ESTADO DE CUENTA UNICO")
    t((40, 52), "del 01 al 31 de JULIO 2026")
    t((40, 100), "CUENTA")
    t((200, 100), "GAT NOMINAL")
    t((300, 100), "TASA")
    t((400, 100), "COMISION")
    t((40, 112), f"{nombre} 000-00000-001-0 (CHEQUES )")
    y = 160
    t((36, y), "DIA")
    t((150, y), "CONCEPTO")
    _derecha(p, y, X1_CARGO, "CARGOS")
    _derecha(p, y, X1_ABONO, "ABONOS")
    _derecha(p, y, X1_SALDO, "SALDO")
    for dia, concepto, cargo, abono, saldo in movimientos:
        y += 14
        _derecha(p, y, X_DIA, dia)
        t((X_CONCEPTO, y), concepto)
        if cargo:
            _derecha(p, y, X1_CARGO, f"{cargo:,.2f}")
        if abono:
            _derecha(p, y, X1_ABONO, f"{abono:,.2f}")
        _derecha(p, y, X1_SALDO, f"{saldo:,.2f}")
    t((X_CONCEPTO, y + 20), "Total")
    return p


def _estado(tmp_path, cuentas):
    doc = pymupdf.open()
    portada = doc.new_page(width=612, height=792)
    portada.insert_text((40, 40), "ESTADO DE CUENTA UNICO", fontname=FUENTE, fontsize=TAM)
    for nombre, movimientos in cuentas:
        _pagina_cuenta(doc, nombre, movimientos)
    ruta = tmp_path / "hey.pdf"
    doc.save(ruta)
    return str(ruta)


PRINCIPAL = [
    ("01", "INT SPEI-A1 SPEI, BANCO EJEMPLO, 000000000000000000, EMPRESA EJEMPLO", None, 1000.00, 3000.00),
    ("05", "TRA 000000000000-PAGO A PROVEEDOR", 500.00, None, 2500.00),
]
SUBCUENTA = [
    ("10", "TRA 000000000000001-Disposicion del Credito en efectivo", None, 90000.00, 90000.00),
    ("10", "TRA 000000000000-(BE) Traspaso a cuenta", 90000.00, None, 0.00),
]


def test_solo_toma_la_cuenta_principal(tmp_path):
    ruta = _estado(tmp_path, [("CUENTA HEY NEGOCIOS B", PRINCIPAL), ("CUENTA OPERATIVA HEY CREDITO R", SUBCUENTA)])
    df = H.Scrap_Estado_HeyBanco(ruta)
    df.columns = [c.lower() for c in df.columns]

    assert len(df) == 2
    assert df["deposito"].sum() == 1000.00
    assert df["retiro"].sum() == 500.00
    assert not df["descripcion"].str.contains("Disposicion").any()
    assert reconcilia(df).empty


def test_estado_con_una_sola_cuenta(tmp_path):
    ruta = _estado(tmp_path, [("CUENTA HEY NEGOCIOS B", PRINCIPAL)])
    df = H.Scrap_Estado_HeyBanco(ruta)
    df.columns = [c.lower() for c in df.columns]

    assert len(df) == 2
    assert list(df["saldo"]) == [3000.00, 2500.00]


def test_devolucion_spei_sin_banco_ni_contraparte():
    # Las devoluciones de SPEI no traen los campos separados por comas
    devolucion = "|INT SPEI-Devolucion   SPEI: I000000"
    assert H._contraparte(devolucion) == "-"
    assert H._institucion_contraparte(devolucion) == "Sin Contraparte"

    abono = "|INT SPEI-Abono por devolucion:  Comision Transferencia - envio ; (SPEI; |banca por internet)"
    assert H._contraparte(abono) == "-"
    assert H._institucion_contraparte(abono) == "Sin Contraparte"


def test_spei_completo_conserva_banco_y_contraparte():
    spei = "|INT SPEI-A1 SPEI, BANCO EJEMPLO, 000000000000000000, EMPRESA EJEMPLO, |concepto"
    assert H._institucion_contraparte(spei) == " BANCO EJEMPLO"
    assert H._contraparte(spei) == " EMPRESA EJEMPLO"
