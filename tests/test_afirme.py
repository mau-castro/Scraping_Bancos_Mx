"""Pruebas del extractor de Afirme con un EDC sintético.

El PDF se dibuja con PyMuPDF imitando el formato real (columnas, montos con
"$", descripción rellena con espacios de ancho fijo, pie de página), sin datos
personales.
"""

import pymupdf
import pytest

from Scraping_Bancos_MX import Funciones_Afirme as A

from conftest import reconcilia

# x1 de cada columna, como en el PDF real
X_DIA, X_DESC, X_REF = 40, 61, 296
X1_DEPOSITO, X1_RETIRO, X1_SALDO = 416, 493, 576
FUENTE = "helv"
TAM = 9


def _monto(pagina, y, x1, valor):
    texto = f"$ {valor:,.2f}"
    x0 = x1 - pymupdf.get_text_length(texto, fontname=FUENTE, fontsize=TAM)
    pagina.insert_text((x0, y), texto, fontname=FUENTE, fontsize=TAM)


def _con_relleno(texto, hasta):
    ancho = pymupdf.get_text_length(texto, fontname=FUENTE, fontsize=TAM)
    espacio = pymupdf.get_text_length(" ", fontname=FUENTE, fontsize=TAM)
    return texto + " " * int((hasta - X_DESC - ancho) / espacio)


def _pagina(doc, movimientos, y0=250, pie=False):
    p = doc.new_page(width=612, height=792)
    t = lambda xy, s: p.insert_text(xy, s, fontname=FUENTE, fontsize=TAM)
    t((409, 130), "ESTADO DE CUENTA AL:  30 NOV 2026")
    t((43, 228), "Día")
    t((94, 228), "Descripción")
    t((288, 228), "Referencia")
    t((367, 228), "Depósitos")
    t((461, 228), "Retiros")
    t((547, 228), "Saldo")
    y = y0
    for dia, lineas, ref, deposito, retiro, saldo in movimientos:
        t((X_DIA, y), dia)
        # La primera línea de la descripción viene rellena con espacios de ancho
        # fijo que invaden la columna Referencia (hasta x~314), como en el PDF real.
        t((X_DESC, y), _con_relleno(lineas[0], hasta=314))
        if ref:
            t((X_REF, y), ref)
        if deposito is not None:
            _monto(p, y, X1_DEPOSITO, deposito)
        if retiro is not None:
            _monto(p, y, X1_RETIRO, retiro)
        _monto(p, y, X1_SALDO, saldo)
        for linea in lineas[1:]:
            y += 10
            t((X_DESC, y), linea.ljust(30))
        y += 16
    if pie:
        t((X_DESC, y + 4), "Sus ahorros en Afirme están protegidos por el IPAB")
    return p


SPEI_ENVIO = [
    "ENVIO SPEI (AFIRMENET) A 012-BBVA MEXICO",
    "CUENTA:012000000000000001",
    "HORA:13:03:31 DESTINATARIO:MAR",
    "IA LOPEZ RAMOS (DA",
    "TO NO VERIFICADO POR ESTA INST",
    "ITUCION)  RFC DESTINATARIO:",
    "ND CVE RASTREO:2611",
    "05130322501190838368789181 CON",
    "CEPTO:APOYO FAMILIAR",
]
SPEI_RECIBIDO = [
    "SPEI RECIBIDO DE 030-BAJIO",
    "CUENTA:030000000000000002",
    "EMISOR:EMPRESA EJEMPLO SA DE",
    "RFC EMISOR:XAX010101000",
    "CVE RASTREO:BB2140532020628",
    "CONCEPTO:PAGO",
    "HORA:12:59:08",
]

# (dia, lineas, referencia, deposito, retiro, saldo)
PAG1 = [
    ("05", SPEI_RECIBIDO, "2140532", 300000.00, None, 359279.96),
    ("05", SPEI_ENVIO, "6535816", None, 14150.00, 345129.96),
    ("05", ["TRANSFERENCIA - ENVIO ; (SPEI;", " BANCA POR INTERNET)"], "", None, 6.00, 345123.96),
    ("05", ["IVA"], "", None, 0.96, 345123.00),
]
PAG2 = [
    ("17", SPEI_RECIBIDO, "2743001", 500000.00, None, 845123.00),
    ("30", ["ADMINISTRACION DE ESQUEMA"], "", None, 100.00, 845023.00),
    ("30", ["IVA"], "", None, 16.00, 845007.00),
]


@pytest.fixture
def edc(tmp_path):
    doc = pymupdf.open()
    _pagina(doc, PAG1)
    _pagina(doc, PAG2, pie=True)
    ruta = tmp_path / "afirme.pdf"
    doc.save(ruta)
    return str(ruta)


@pytest.fixture
def df(edc):
    return A.Scrap_Estado_Afirme(edc)


def test_extrae_todos_los_movimientos(df):
    assert len(df) == len(PAG1) + len(PAG2)


def test_los_saldos_cuadran(df):
    assert reconcilia(df).empty


def test_montos_con_signo_de_pesos(df):
    assert not df[["deposito", "retiro", "saldo"]].isna().any().any()
    assert df.loc[0, "deposito"] == 300000.00 and df.loc[0, "retiro"] == 0
    assert df.loc[1, "retiro"] == 14150.00 and df.loc[1, "deposito"] == 0
    assert df["saldo"].iloc[-1] == 845007.00


def test_totales(df):
    assert round(df["deposito"].sum(), 2) == 800000.00
    assert round(df["retiro"].sum(), 2) == 14272.96


def test_referencia_sin_espacios_del_relleno(df):
    assert df.loc[0, "origen"].strip() == "2140532"
    assert df.loc[1, "origen"].strip() == "6535816"


def test_fecha_con_mes_y_anio_del_encabezado(df):
    assert df["fecha"].tolist()[:2] == ["05/NOV/2026"] * 2
    assert df["fecha"].iloc[-1] == "30/NOV/2026"


def test_contraparte_e_institucion(df):
    assert df.loc[0, "contraparte"].strip() == "EMPRESA EJEMPLO SA DE"
    assert df.loc[0, "institucioncontraparte"].strip() == "BAJIO"
    assert df.loc[1, "contraparte"].strip() == "MARIA LOPEZ RAMOS"
    assert df.loc[1, "institucioncontraparte"].strip() == "BBVA MEXICO"


def test_concepto_del_movimiento(df):
    assert df.loc[0, "conceptomovimiento"].strip() == "PAGO"
    assert df.loc[1, "conceptomovimiento"].strip() == "APOYO FAMILIAR"


def test_iva_se_clasifica_aparte(df):
    assert df.loc[3, "tipomovimiento"] == "IVACOMISION"


def test_el_pie_de_pagina_no_se_pega_al_ultimo_movimiento(df):
    assert "Sus ahorros" not in " ".join(df["descripcion"])
    assert "IPAB" not in " ".join(df["descripcion"])


def test_columnas_estandar(df):
    assert list(df.columns[:5]) == ["fecha", "descripcion", "deposito", "retiro", "saldo"]


def test_edc_real_cuadra(muestra_real):
    df = A.Scrap_Estado_Afirme(muestra_real("AFIRME_PDF"))
    assert len(df) > 0
    assert not df[["deposito", "retiro", "saldo"]].isna().any().any()
    assert reconcilia(df).empty
