import pandas as pd
import pytest

from Scraping_Bancos_MX import Funciones_Banorte as B

SPEI = "|HSBC1 SPEI RECIBIDO, BCO:0021 HSBC HR LIQ: 09:29:02 DEL CLIENTE JUAN|PEREZ DE LA CLABE 021 CON RFC X "


@pytest.mark.parametrize(
    "resto, esperado",
    [
        ("CONCEPTO: PAGO REFERENCIA: 1", " PAGO "),
        # La etiqueta al final del renglon pierde los dos puntos.
        ("CONCEPTO|PAGO FERRETERIA REFERENCIA: 1", "PAGO FERRETERIA "),
        ("REFERENCIA: 1", "-"),
    ],
)
def test_concepto_de_spei_recibido(resto, esperado):
    assert B._concepto_movimiento(SPEI + resto) == esperado


def test_contraparte_sin_cliente_no_falla():
    assert B._contraparte("|HSBC1 SPEI RECIBIDO, BCO:0021 HSBC") == "-"


def _filas(*filas):
    return pd.DataFrame(filas, columns=["Fecha", "Concepto"])


def test_el_pie_de_pagina_no_se_pega_al_ultimo_movimiento():
    filas = _filas(
        ("", "continuacion de la pagina anterior"),
        ("01-JUL-26", "COMPRA"),
        ("", "RFC: X"),
        ("Línea Direct", "a para su empresa:"),
        ("", "otro renglon del pie"),
    )
    assert B.eliminar_texto_ajeno(filas)["Concepto"].tolist() == [
        "continuacion de la pagina anterior", "COMPRA", "RFC: X",
    ]


def test_despues_de_texto_ajeno_se_conserva_la_siguiente_fecha():
    filas = _filas(("01-JUL-26", "A"), ("Aviso", "x"), ("", "y"), ("02-JUL-26", "B"), ("", "b2"))
    assert B.eliminar_texto_ajeno(filas)["Concepto"].tolist() == ["A", "B", "b2"]


def test_tabla_sin_movimientos_queda_vacia():
    filas = _filas(("", "SIN MOVIMIENTOS"), ("", "OTROS"))
    assert B.eliminar_texto_ajeno(filas).empty
