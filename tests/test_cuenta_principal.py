"""Estados con varias cuentas: solo se devuelven los movimientos de la principal.

Todos los datos son inventados."""

import pandas as pd

from Scraping_Bancos_MX import Funciones_BanBajio as BJ
from Scraping_Bancos_MX import Funciones_BanRegio as BR
from Scraping_Bancos_MX import Funciones_Banorte as BN
from Scraping_Bancos_MX import Funciones_Inbursa as IN


# --- BanBajio ---------------------------------------------------------------

def test_banbajio_corta_en_el_saldo_inicial_de_la_segunda_cuenta():
    movimientos = BJ.scrap_movimientos([
        "SALDO INICIAL $ 100.00",
        "1 ENE DEPOSITO $ 50.00 $ 150.00",
        "detalle",
        "SALDO INICIAL $ 0.00",
        "2 ENE DISPOSICION CREDITO $ 900.00 $ 900.00-",
    ])
    assert movimientos["movimiento"].tolist() == ["1 ENE DEPOSITO $ 50.00 $ 150.00", "detalle"]


def test_banbajio_primera_cuenta_sin_movimientos_usa_la_siguiente():
    movimientos = BJ.scrap_movimientos([
        "SALDO INICIAL $ 0.00",
        "SALDO INICIAL $ 10.00",
        "2 ENE DEPOSITO $ 5.00 $ 15.00",
    ])
    assert movimientos["saldo_inicial"].tolist() == ["10.00"]


# --- Banregio ---------------------------------------------------------------

def test_banregio_inicio_de_producto():
    assert BR.es_inicio_producto("CLABE000000000000000000SaldoInicialDIACONCEPTOCARGOSABONOSSALDO01TRA")
    # CLABE citada en un movimiento de una hoja de continuacion
    assert not BR.es_inicio_producto("DIACONCEPTOCARGOSABONOSSALDO01TRACLABE000000000000000000")
    # hoja sin tabla (glosario)
    assert not BR.es_inicio_producto("CLABEclavebancaria")


class _Pagina:
    def __init__(self, texto):
        self.chars = [{"text": c, "top": 1.0, "x0": float(i), "x1": i + 1.0} for i, c in enumerate(texto)]

    def extract_text_simple(self):
        return ""


class _Estado:
    def __init__(self, *textos):
        self.pages = [_Pagina(t) for t in textos]


def _hojas_leidas(monkeypatch, *textos, **kwargs):
    leidas = []

    def extraer(_caracteres, texto):
        leidas.append(texto[-1])
        return pd.DataFrame(columns=["Fecha", "Concepto", "Origen", "Deposito", "Retiro", "Saldo", "Top"])

    monkeypatch.setattr(BR, "extraer_movimientos_pagina", extraer)
    BR.analizar_estados(_Estado(*textos), **kwargs)
    return "".join(leidas)


TABLA = "DIACONCEPTOCARGOSABONOSSALDO"
CUENTA = "CLABE000000000000000000" + TABLA
CREDITO = "REGIOCREDITO000-00000-002-1(CreditoRevolvente)" + CUENTA


def test_banregio_solo_lee_las_hojas_de_la_primera_cuenta(monkeypatch):
    assert _hojas_leidas(monkeypatch, CUENTA + "a", TABLA + "b", CUENTA + "c", TABLA + "d") == "ab"


def test_banregio_regiocredito_no_cuenta_como_cuenta(monkeypatch):
    hojas = (CREDITO + "r", CUENTA + "a", TABLA + "b", CUENTA + "c")
    assert _hojas_leidas(monkeypatch, *hojas) == "ab"
    assert _hojas_leidas(monkeypatch, *hojas, incluir_regiocredito=True) == "rab"


# --- Inbursa ----------------------------------------------------------------

RESUMEN = "RESUMEN DE SALDOS\nCUENTA 000\nSALDO ANTERIOR {}\n"
ENCABEZADO = "FECHA REFERENCIA CONCEPTO CARGOS ABONOS SALDO\n"


def test_inbursa_paginas_de_la_cuenta_principal():
    cuenta = RESUMEN.format("1.00")
    assert IN.paginas_cuenta_principal([cuenta, "x", "y", cuenta, "z"]) == 3
    assert IN.paginas_cuenta_principal([cuenta, "x"]) == 2
    assert IN.paginas_cuenta_principal(["x", "y"]) == 2


def test_inbursa_extractor_descarta_la_subcuenta(monkeypatch):
    paginas = [
        "FECHA DE CORTE 30 Jun 2026\n" + RESUMEN.format("100.00") + ENCABEZADO
        + "JUN. 01 BALANCE INICIAL 100.00\nJUN. 02 1111111111 DEPOSITO 50.00 150.00\n",
        RESUMEN.format("900.00") + ENCABEZADO
        + "JUN. 01 BALANCE INICIAL 900.00\nJUN. 30 2222222222 INTERESES GANADOS 5.00 905.00\n",
    ]
    extractor = IN.InbursaExtractor()
    monkeypatch.setattr(extractor, "_read_pdf_text", lambda _ruta: paginas)
    df = extractor.extract("x.pdf")
    assert df["deposito"].tolist() == [50.0]
    assert df["saldo"].tolist() == [150.0]


# --- Banorte ----------------------------------------------------------------

def _filas_banorte(*filas):
    return pd.DataFrame(
        [(f, c, float(i)) for i, (f, c) in enumerate(filas)], columns=["Fecha", "Concepto", "Top"]
    )


def test_banorte_corta_la_inversion_en_la_misma_pagina():
    filas, cuentas = BN.cortar_otras_cuentas(_filas_banorte(
        ("FECHA", "DESCRIPCION"),
        ("30-JUN-26", "SALDO ANTERIOR"),
        ("01-JUL-26", "COMPRA SALDO ANTERIOR"),
        ("30-JUN-26", "SALDO ANTERIOR"),
        ("02-JUL-26", "INVERSION"),
    ))
    assert cuentas == 2
    assert filas["Concepto"].tolist() == ["DESCRIPCION", "SALDO ANTERIOR", "COMPRA SALDO ANTERIOR"]


def test_banorte_corta_la_inversion_en_una_pagina_posterior():
    pagina = _filas_banorte(("01-JUL-26", "COMPRA"), ("30-JUN-26", "SALDO ANTERIOR"), ("02-JUL-26", "INVERSION"))
    filas, cuentas = BN.cortar_otras_cuentas(pagina, cuentas=1)
    assert cuentas == 2
    assert filas["Concepto"].tolist() == ["COMPRA"]
