from Scraping_Bancos_MX.Funciones_Santander import ParserTransacciones

from conftest import reconcilia

ENCABEZADO = "SALDO FINAL DEL PERIODO ANTERIOR: 10,000.00\nFECHA FOLIO DESCRIPCION DEPOSITO RETIRO SALDO\n"


def _movimientos(texto):
    return ParserTransacciones(texto).to_dataframe()


def test_fecha_en_la_descripcion_no_es_el_monto():
    df = _movimientos(
        ENCABEZADO
        + "11-MAR-20261000001ABONO POR TRANSFERENCIA PROVEEDOR ABC-04.03.2026 5,000.00 15,000.00\n"
        + "11-MAR-20261000002PAGO TRANSFERENCIA SPEI 1,500.00 13,500.00\n"
    )
    assert df["deposito"].tolist() == [5000.0, 0.0]
    assert df["retiro"].tolist() == [0.0, 1500.0]
    assert df["saldo"].tolist() == [15000.0, 13500.0]
    assert "ABC-04.03.2026" in df.loc[0, "descripcion"]
    assert reconcilia(df).empty


def test_numero_con_decimales_en_la_descripcion_no_es_el_monto():
    df = _movimientos(
        "SALDO FINAL DEL PERIODO ANTERIOR: 20,000.00\n"
        "10-AGO-20261000003ABONO POR PAGO DE FACTURAS RFC XAXX010101000 IVA 0.00 2,000.00 22,000.00\n"
    )
    assert df["deposito"].tolist() == [2000.0]
    assert df["saldo"].tolist() == [22000.0]


def test_comisiones_pendientes_de_pago_no_son_movimientos():
    df = _movimientos(
        ENCABEZADO
        + "31-AGO-20261000004ABONO POR TRANSFERENCIA 100.00 10,100.00\n"
        + "SALDO FINAL DEL PERIODO: 10,100.00\n"
        + "Comisiones pendientes de pago.\n"
        + "CUENTA SANTANDER PYME 00-00000000-0\n"
        + "FECHA DESCRIPCION ENTRADAS\n"
        + "31-AGO-2026 ADMINISTRACION RENTA 50.00\n"
        + "SALDO TOTAL ACUMULADO: 50.00\n"
        + "Detalles de movimientos Dinero Creciente Santander.\n"
        + "FECHA FOLIO DESCRIPCION DEPOSITO RETIRO SALDO\n"
        + "TOTAL 0.00 0.00\n"
    )
    assert len(df) == 1
    assert df.loc[0, "deposito"] == 100.0
