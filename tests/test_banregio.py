"""Pruebas de Funciones_BanRegio con hojas sinteticas (chars con coordenadas).

Columnas del estado (x1 de cada caracter): DIA 34-50, CONCEPTO 50-341,
CARGOS 341-420, ABONOS 420-500, SALDO 500-577.
"""

from Scraping_Bancos_MX import Funciones_BanRegio as B

ANCHO = 4.0


def _texto(x0, top, texto):
    chars = []
    for i, c in enumerate(texto):
        if c != " ":
            x = x0 + i * ANCHO
            chars.append({"text": c, "top": top, "x0": x, "x1": x + ANCHO})
    return chars


def _derecha(x1, top, texto):
    """Texto alineado a la derecha que termina en x1 (montos)."""
    return _texto(x1 - len(texto) * ANCHO, top, texto)


def _movimiento(top, dia, concepto, cargo="", abono="", saldo=""):
    chars = _texto(36, top, dia) + _texto(60, top, concepto)
    if cargo:
        chars += _derecha(415, top, cargo)
    if abono:
        chars += _derecha(495, top, abono)
    return chars + _derecha(570, top, saldo)


class _Pagina:
    def __init__(self, chars):
        self.chars = chars

    def extract_text_simple(self):
        return "".join(c["text"] for c in self.chars)


class _Estado:
    def __init__(self, paginas):
        self.pages = [_Pagina(p) for p in paginas]


def _encabezado(producto=None):
    chars = _texto(60, 20, "del 01 al 30 de JUNIO 2026")
    if producto:
        chars += _texto(60, 40, producto + " CLABE 012345678901234567")
    return chars + _texto(36, 60, "DIA") + _texto(100, 60, "CONCEPTO") + _texto(380, 60, "CARGOS") + \
        _texto(460, 60, "ABONOS") + _texto(540, 60, "SALDO")


def _conceptos(df):
    return [c.replace("|", "").replace(" ", "") for c in df["Concepto"]]


def test_ultima_hoja_con_grafico_conserva_sus_movimientos():
    hoja1 = _encabezado("CUENTA EJEMPLO 001-00001-001-1 (CUENTA EJEMPLO )") + _movimiento(
        80, "02", "DEPOSITO UNO", abono="1,000.00", saldo="1,000.00")
    hoja2 = (
        _encabezado()
        + _movimiento(80, "30", "PAGO DOS", cargo="200.00", saldo="800.00")
        + _texto(250, 100, "Total") + _derecha(415, 100, "200.00") + _derecha(495, 100, "1,000.00")
        + _derecha(570, 100, "800.00")
        + _texto(200, 120, "Gráfico Transaccional")
        + _texto(36, 140, "$1000") + _texto(450, 140, "Saldo Inicial") + _derecha(570, 140, "$0.00")
    )
    df = B.analizar_estados(_Estado([hoja1, hoja2]))
    assert df["Fecha"].tolist() == ["02/JUN/2026", "30/JUN/2026"]
    assert _conceptos(df) == ["DEPOSITOUNO", "PAGODOS"]
    assert df["Retiro"].tolist() == ["", "200.00"]
    assert df["Saldo"].tolist() == ["1,000.00", "800.00"]


def _estado_con_regiocredito():
    cuenta = _encabezado("CUENTA EJEMPLO 001-00001-001-1 (CUENTA EJEMPLO )") + _movimiento(
        80, "03", "RECEPCION DE CUENTA", abono="500.00", saldo="500.00")
    credito = (
        _encabezado("REGIOCREDITO 001-00001-002-1 (Credito Revolvente )")
        + _movimiento(80, "03", "Disposicion del Credito en efectivo", abono="500.00", saldo="500.00")
        + _movimiento(100, "03", "TRASPASO A CUENTA", cargo="500.00", saldo="0.00")
    )
    return _Estado([cuenta, credito])


def test_regiocredito_no_se_incluye_por_defecto():
    df = B.analizar_estados(_estado_con_regiocredito())
    assert _conceptos(df) == ["RECEPCIONDECUENTA"]


def test_regiocredito_se_incluye_si_se_pide():
    df = B.analizar_estados(_estado_con_regiocredito(), incluir_regiocredito=True)
    assert _conceptos(df) == ["RECEPCIONDECUENTA", "DisposiciondelCreditoenefectivo", "TRASPASOACUENTA"]
