import pandas as pd
import re
from ._pdf import abrir_pdf
from ._tabla_chars import numerar_movimientos, unificar_por_movimiento, unificar_por_top

from ._normalizacion import normalizar_columnas_estandar, montos_cero

@montos_cero
def Scrap_Estado_Santander(ruta_archivo):
    estado = abrir_pdf(ruta_archivo)
    tabla = analizar_estados(estado)
    tabla2 = analisis_movimientos(tabla)
    tabla2["descripcion"] = tabla2["descripcion"].map(limpiar_descripcion)
    return tabla2

def limpiar_descripcion(texto):
    """Descripción final en una sola línea: las líneas del movimiento vienen
    unidas con '|' y el folio pegado a la descripción ('|0000000COMISION...');
    se separa el folio con un espacio, '|' pasa a espacio y se colapsan
    espacios repetidos."""
    texto = re.sub(r"^[\s|]*(\d{7})(?=[^\d\s|])", r"\1 ", str(texto))
    return " ".join(texto.replace("|", " ").split())

def analisis_movimientos(df):
    df = df.copy()
    df = analisis_tipo_movimiento(df)
    df = analisis_contraparte(df)
    df = analisis_institucion_contraparte(df)
    df = analisis_concepto(df)
    df = normalizar_tabla(df)
    return df

def normalizar_tabla(df):
    df = df.drop('Movimiento', axis=1)
    return normalizar_columnas_estandar(df)

def _concepto_movimiento(texto):
    if re.search("CONCEPTOADM", texto):
        return texto.split("CONCEPTOADM")[1]
    return "-"

def analisis_concepto(df):
    df["ConceptoMovimiento"] = [_concepto_movimiento(t) for t in df["Concepto"]]
    return df

def _institucion_contraparte(texto):
    banco = "-"
    if re.search("SPEI", texto):
        if "ENVIADOA" in texto:
            banco = texto.split("ENVIADOA")[1].split("|")[0]
        elif "RECIBIDODE" in texto:
            banco = texto.split("RECIBIDODE")[1].split("|")[0]
    return banco

def analisis_institucion_contraparte(df):
    df["InstitucionContraparte"] = [_institucion_contraparte(t) for t in df["Concepto"]]
    return df

def _contraparte(texto):
    if re.search("SPEI", texto) and "AL CLIENTE" in texto:
        return texto.split("AL CLIENTE")[1].split("(")[0]
    return "-"

def analisis_contraparte(df):
    df["Contraparte"] = [_contraparte(t) for t in df["Concepto"]]
    return df

def _tipo_movimiento(texto):
    concepto = texto.split("|")[1]
    if re.search("SPEI", concepto):
        return "SPEI"
    elif re.search("COM", concepto) and not re.search("IVA", concepto):
        return "COMISION"
    elif re.search("IVA", concepto):
        return "IVACOMISION"
    elif re.search("RFC", concepto):
        return "PAGO"
    return "OTRO"

def analisis_tipo_movimiento(df):
    df["TipoMovimiento"] = [_tipo_movimiento(t) for t in df["Concepto"]]
    return df

def analizar_estados(estado):
    df = pd.DataFrame()
    anios = []
    contador = 0
    for pagina in estado.pages:
        texto = pagina.extract_text()
        texto = texto.replace("\n", "")
        texto = texto.replace(" ", "")
        if re.search("FECHAFOLIODESCRIPCIONDEPOSITOS?RETIROS?SALDO", texto) :
                movimientos = extraer_movimientos_pagina(pagina,texto)
                df = pd.concat([df, pd.DataFrame(movimientos)])    
                contador += 1
    df = df.reset_index(drop=True)
    df = incluir_movimientos(df)
    df = unificar_tabla(df)
    return df

def extraer_movimientos_pagina(pagina,texto):
    caracteres = pagina.chars
    columnas = agrupar_columnas(caracteres)
    filas = unificar_columnas(columnas)
    filas = eliminar_movimientos_no_deseados(filas)
    return filas

def agrupar_columnas(caracteres):
    # Límites de columna (x1) calibrados contra estados reales: Fecha
    # "DD-MES-AAAA" siempre termina en x1<=78.5; Folio+Descripcion vienen
    # pegados sin espacio ("0000000COMISION...") así que se tratan como un
    # solo campo (columna 2); Deposito/Retiro/Saldo son columnas justificadas
    # a la derecha con ancho fijo (394-430 / 462-497 / 542-581 respectivamente
    # en los estados usados para calibrar), con margen de sobra entre cada una.
    columnas = []
    for caracter in caracteres:
        coordenada = (caracter["x1"])
        if coordenada <= 80 and coordenada >= 16:
            columnas.append({"Caracter": caracter["text"], "Top": caracter["top"],"X":caracter["x1"],"Columna": 0})
        elif coordenada <= 388  and coordenada > 80:
            columnas.append({"Caracter": caracter["text"], "Top": caracter["top"],"X":caracter["x1"],"Columna": 2})
        elif coordenada <= 440  and coordenada > 388:
            columnas.append({"Caracter": caracter["text"], "Top": caracter["top"],"X":caracter["x1"],"Columna": 3})
        elif coordenada <= 515  and coordenada > 440:
            columnas.append({"Caracter": caracter["text"], "Top": caracter["top"],"X":caracter["x1"],"Columna": 4})
        elif coordenada <= 590  and coordenada > 515:
            columnas.append({"Caracter": caracter["text"], "Top": caracter["top"],"X":caracter["x1"],"Columna": 5})
    columnas = pd.DataFrame(columnas)
    return columnas

def unificar_columna(top):
    top = top.sort_values(by=["X"])
    fecha = ""
    concepto = ""
    origen = ""
    deposito = ""
    retiro = ""
    saldo = ""
    for index, row in top.iterrows():
        if row["Columna"] == 0:
            fecha = fecha + row["Caracter"]
        elif row["Columna"] == 1:
            origen = origen + row["Caracter"]
        elif row["Columna"] == 2:
            concepto = concepto + row["Caracter"]
        elif row["Columna"] == 3:
            deposito = deposito + row["Caracter"]
        elif row["Columna"] == 4:
            retiro = retiro + row["Caracter"]
        elif row["Columna"] == 5:
            saldo = saldo + row["Caracter"]
    fila = {"Fecha": fecha, "Concepto": concepto, "Origen": origen, "Deposito": deposito, "Retiro": retiro, "Saldo": saldo, "Top": top["Top"].max()}
    return fila

def unificar_columnas(columnas):
    filas = []
    for top, (fecha, origen, concepto, deposito, retiro, saldo) in unificar_por_top(columnas, 6):
        filas.append({"Fecha": fecha, "Concepto": concepto, "Origen": origen, "Deposito": deposito, "Retiro": retiro, "Saldo": saldo, "Top": top})
    filas = pd.DataFrame(filas)
    
    filas = filas.sort_values(by=["Top"])
    return filas

def eliminar_movimientos_no_deseados(filas):
    filas = filas.reset_index(drop=True)
    filas = filas.copy()
    contador_repeticion = 0
    for index,row in filas.iterrows():
        if index > 0:
            if row["Fecha"] == "FECHA" and contador_repeticion == 0:
                filas = filas[filas["Top"] > row["Top"]]
                contador_repeticion += 1
            elif row["Fecha"] == "BANCOSANT" or row["Concepto"] == "OMUNIQUESUSOBJECIONESENUNPLAZODE90DIASDELOCONTR":
                filas = filas[filas["Top"] < row["Top"]]
            elif row["Concepto"] == "TOTAL":
                filas = filas[filas["Top"] < row["Top"]]
            elif "SALDOFINALDELPERIODO" in row["Concepto"] and "ANTERIOR" not in row["Concepto"]:
                # Cierra la tabla de esta página ("SALDO FINAL DEL PERIODO:",
                # el saldo de cierre, no el de apertura). Corta antes de esta
                # fila para no arrastrar el pie de página / firma digital del
                # CFDI hacia la descripción del último movimiento real.
                filas = filas[filas["Top"] < row["Top"]]
            elif len(row["Concepto"]) > 150 and row["Concepto"].count(" ") < 5:
                # Bloque de sello/cadena digital del CFDI: una sola cadena
                # larga sin espacios que no es texto de ningún movimiento (una
                # descripción larga pero con palabras sí se conserva).
                filas = filas[filas["Top"] < row["Top"]]

    for index,row in filas.iterrows():
        if index > 0:
            if "SALDOFINALDELPERIODOANTERIOR" in row["Concepto"]:
                # Saldo de apertura del periodo: no es un movimiento en sí,
                # solo se descarta esta fila (las siguientes sí son reales).
                filas = filas.drop(index)
    return filas


def incluir_movimientos(df):
    return numerar_movimientos(df, r"\d{2}-\w{3}-\d{4}")

def unificar_movimiento(df):
    df = df.copy()
    concepto = ""
    for index,fila in df.iterrows():
        concepto = concepto + "|" + fila["Concepto"]
    moviemiento = {"Fecha": df.iloc[0,0], "Concepto": concepto, "Origen": df.iloc[0,2], "Deposito": df.iloc[0,3], "Retiro": df.iloc[0,4], "Saldo": df.iloc[0,5],"Movimiento": df.iloc[0,6]}
    return moviemiento

def unificar_tabla(df):
    return unificar_por_movimiento(df)


import re
import logging
from dataclasses import dataclass, asdict
from typing import List, Dict, Optional
import pandas as pd

# Configuración de logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
logger = logging.getLogger(__name__)

# Constantes y regex compilados
# El render/OCR mete ruido entre fecha y folio ("|", "/", "(", "}") y a veces
# confunde 0 con O, por eso se toleran separadores (incluido '_', p. ej.
# "06-ENE-2025_9331569") y se normaliza después.
SEP = r"[\s|/\\(){}\[\]!,._':;-]*"
DATE_FOLIO_PATTERN = re.compile(
    rf"^\s*[(|/]?\s*(?P<fecha>[\dO]{{2}}-[A-Za-z0]{{3}}-\d{{4}}){SEP}(?P<folio>[\dO]{{7,9}})(?!\d)",
    flags=re.IGNORECASE,
)
# Respaldo cuando el render ensucia el folio ("2026,0000/14DEPOSITO", folio de 12 digitos):
# una linea que abre con fecha completa y mes valido sigue siendo un movimiento.
MESES_SANTANDER = ("ENE", "FEB", "MAR", "ABR", "MAY", "JUN", "JUL", "AGO", "SEP", "OCT", "NOV", "DIC")
DATE_ONLY_PATTERN = re.compile(
    rf"^\s*[(|/]?\s*(?P<fecha>[\dO]{{2}}-(?:{'|'.join(MESES_SANTANDER)})-\d{{4}})(?P<resto>.*)$",
    flags=re.IGNORECASE,
)
# Linea que es solo una referencia numerica (sin decimales) entre la descripcion y los montos
REFERENCIA_LINE_PATTERN = re.compile(r"^\W*\d{5,}\W*$")
# Sin dígitos pegados a los lados: en "MER1E-04.03.2026" no hay monto ("04.03"
# es parte de una fecha de la descripción).
MONEY_PATTERN = re.compile(r"(?<![\d.,])(?P<monto>\d{1,3}(?:[.,]\d{3})*[.,]\d{2})(?![.,]?\d)")
# Línea que es solo un monto (el render pone retiro/depósito y saldo en líneas aparte)
MONEY_LINE_PATTERN = re.compile(r"^\W*(?P<monto>\d{1,3}(?:[.,]\d{3})*[.,]\d{2})\W*$")
SALDO_ANTERIOR_PATTERN = re.compile(
    r"SALDO\s*FINAL\s*DEL\s*PERIODO\s*ANTERIOR\D{0,80}?(?P<saldo>\d{1,3}(?:[.,]\d{3})*[.,]\d{2})",
    flags=re.IGNORECASE,
)
ABONO_PATTERN = re.compile(r"\b(ABONO|DEPOSITO|DEPOSITOI|CASHBACK)", flags=re.IGNORECASE)
# Líneas que ya no son detalle del movimiento (pie de página, encabezado de la
# siguiente hoja, totales, sello digital): al encontrar una se corta el detalle.
FIN_DETALLE_PATTERN = re.compile(
    r"BANCO\s*SANTANDER|SALDO\s*FINAL|^\W*TOTAL\b|FECHA\W+FOLIO|ESTADO\s*DE\s*CUENTA|"
    r"CADENA\s*ORIGINAL|SELLO|FOLIO\s*FISCAL|CFDI|COMUNIQUE|P[AÁ]GINA|HOJA\s*\d|"
    r"CARGOS\s*OBJETADOS|\bRFC\s*:?\s*BSM",
    flags=re.IGNORECASE,
)

ENCABEZADO_MOVIMIENTOS_PATTERN = re.compile(r"FECHA\W*FOLIO", flags=re.IGNORECASE)
OTRA_TABLA_PATTERN = re.compile(
    r"COMISIONES\s*PENDIENTES\s*DE\s*PAGO|^\W*FECHA\W+DESCRIPCI[OÓ]N(?!.*FOLIO)",
    flags=re.IGNORECASE,
)

@dataclass
class Transaccion:
    fecha: str
    folio: str
    descripcion: str
    monto: float
    saldo: Optional[float]
    detalle: str = ""

class ParserTransacciones:
    """
    Parser para extraer transacciones de un texto crudo.
    """

    def __init__(self, texto: str, ocr: dict | None = None):
        self.texto = texto
        self.ocr = ocr
        self.flattened_ocr = self.flatten_doctr_ocr(ocr) if ocr else None

    def separar_grupos(self) -> List[str]:
        """Divide el texto en grupos iniciando en líneas fecha-folio."""
        grupos, actual = [], []
        en_otra_tabla = False
        for linea in self.texto.splitlines():
            # Otras tablas con fecha y sin folio ("Comisiones pendientes de pago":
            # "FECHA DESCRIPCION ENTRADAS") no son movimientos: se saltan hasta el
            # siguiente encabezado con FOLIO.
            if OTRA_TABLA_PATTERN.search(linea):
                en_otra_tabla = True
                if actual:
                    grupos.append("\n".join(actual))
                actual = []
                continue
            if en_otra_tabla:
                if ENCABEZADO_MOVIMIENTOS_PATTERN.search(linea):
                    en_otra_tabla = False
                continue
            if DATE_FOLIO_PATTERN.match(linea) or DATE_ONLY_PATTERN.match(linea):
                if actual:
                    grupos.append("\n".join(actual))
                actual = [linea]
            elif actual:
                actual.append(linea)
        if actual:
            grupos.append("\n".join(actual))
        logger.debug("Divididos en %d grupos", len(grupos))
        return grupos

    @staticmethod
    def _normalizar_monto(cadena: str) -> float:
        """Convierte '1.234.567,89' o '1,234,567.89' a float 1234567.89"""
        limpio = re.sub(r"[.,](?=\d{3})", "", cadena)
        if "," in limpio and "." not in limpio:
            limpio = limpio.replace(',', '.')
        return float(limpio)

    def saldo_anterior(self) -> Optional[float]:
        """Saldo de apertura impreso ('SALDO FINAL DEL PERIODO ANTERIOR: $1,037.11')."""
        m = SALDO_ANTERIOR_PATTERN.search(self.texto.replace('\n', ' '))
        return self._normalizar_monto(m.group('saldo')) if m else None

    def parsear_grupo(self, grupo: str, first_movement: bool) -> Optional[Transaccion]:
        """Extrae los campos de un grupo de texto.

        `monto` regresa positivo; el signo (depósito/retiro) lo resuelve
        to_dataframe contra el saldo corrido. `saldo` es None si el render
        dañó ese monto (se reconstruye después).
        """
        encabezado = grupo.replace('(', '').replace(')', '')
        coincidencia = DATE_FOLIO_PATTERN.search(encabezado)
        if coincidencia:
            fecha_txt, fin_encabezado = coincidencia.group('fecha'), coincidencia.end()
            folio = coincidencia.group('folio').upper().replace('O', '0')
        else:
            solo_fecha = DATE_ONLY_PATTERN.match(encabezado.splitlines()[0] if encabezado else "")
            if not solo_fecha:
                logger.error("No se encontró fecha/folio en grupo")
                return None
            # Folio ilegible en el render: el movimiento se conserva sin él.
            fecha_txt, fin_encabezado, folio = solo_fecha.group('fecha'), solo_fecha.start('resto'), ""

        dd, mes, anio = fecha_txt.upper().split('-')
        fecha = f"{dd.replace('O', '0')}/{mes.replace('0', 'O')}/{anio}"

        # Los montos van en la primera línea (texto de pdftotext) o en las líneas
        # siguientes que son solo un monto (render del GPU); las líneas de detalle
        # (cuenta, rastreo, pie de página) no deben aportar montos.
        lineas = encabezado.splitlines()
        primera = lineas[0][fin_encabezado:]
        # Monto y saldo cierran la línea; un número con decimales dentro de la
        # descripción ("PAGO FACT 12.50 ...") queda antes y no se toma.
        en_primera = list(MONEY_PATTERN.finditer(primera))[-2:]
        montos = [m.group('monto') for m in en_primera]
        fin_descripcion = en_primera[0].start() if en_primera else len(primera)
        inicio_detalle = 1
        referencias: List[str] = []
        for linea in lineas[1:]:
            if len(montos) >= 2:
                break
            m = MONEY_LINE_PATTERN.match(linea)
            if not m:
                # Una referencia numérica suelta ("9643067") puede ir antes de los montos
                # (ABONO NOMINA TEF); no corta la búsqueda de montos.
                if not montos and REFERENCIA_LINE_PATTERN.match(linea):
                    referencias.append(linea.strip())
                    inicio_detalle += 1
                    continue
                break
            montos.append(m.group('monto'))
            inicio_detalle += 1
        if not montos:
            logger.warning("Grupo sin montos omitido")
            return None

        monto_str = montos[0]
        monto = self._normalizar_monto(monto_str)
        saldo = self._normalizar_monto(montos[1]) if len(montos) > 1 else None

        # Descripción: texto entre folio y primer monto de la primera línea
        descripcion = primera[:fin_descripcion]
        descripcion = descripcion.strip(' |/}{!').replace('\n', ' ').strip()
        # Detalle de las líneas siguientes (cuenta, rastreo, concepto de pago...)
        # hasta el pie de página o la siguiente hoja; se omiten las líneas que
        # son solo un monto y las cadenas largas sin espacios (sello digital).
        detalle = list(referencias)
        for linea in lineas[inicio_detalle:]:
            if FIN_DETALLE_PATTERN.search(linea):
                break
            if MONEY_LINE_PATTERN.match(linea):
                continue
            linea = linea.replace('|', ' ').strip(' /}{!')
            if len(linea) > 100 and ' ' not in linea:
                break
            if linea:
                detalle.append(linea)
        return Transaccion(fecha=fecha, folio=folio, descripcion=descripcion, monto=monto, saldo=saldo,
                           detalle=' '.join(detalle))

    def to_dataframe(self) -> pd.DataFrame:
        """Devuelve un DataFrame con todas las transacciones parseadas."""
        grupos = self.separar_grupos()
        transacciones = [t for t in (self.parsear_grupo(g, i == 0) for i, g in enumerate(grupos)) if t]

        prev = self.saldo_anterior()
        registros = []
        for t in transacciones:
            signo = None
            if t.saldo is not None and prev is not None:
                if abs(prev + t.monto - t.saldo) < 0.005:
                    signo = 1
                elif abs(prev - t.monto - t.saldo) < 0.005:
                    signo = -1
            saldo = t.saldo
            if signo is None:
                # Sin saldo previo, saldo ilegible o que no cuadra: se decide por texto
                # y, si hay saldo previo, el saldo se reconstruye con la cadena.
                if prev is None and t.saldo is not None:
                    signo = 1 if ABONO_PATTERN.search(t.descripcion) else -1
                else:
                    signo = 1 if ABONO_PATTERN.search(t.descripcion) else -1
                    if prev is not None:
                        if saldo is not None:
                            logger.warning("Saldo no cuadra en %s %s (previo=%s, monto=%s, saldo=%s)",
                                           t.fecha, t.folio, prev, t.monto, t.saldo)
                        saldo = round(prev + signo * t.monto, 2)
                if saldo is None:
                    saldo = round((prev or 0.0) + signo * t.monto, 2)
            registros.append({
                'fecha': t.fecha,
                'descripcion': " ".join(f"{t.folio} {t.descripcion} {t.detalle}".replace('|', ' ').split()),
                'deposito': t.monto if signo > 0 else 0.0,
                'retiro': t.monto if signo < 0 else 0.0,
                'saldo': saldo,
            })
            prev = saldo
        return pd.DataFrame(registros, columns=['fecha', 'descripcion', 'deposito', 'retiro', 'saldo'])

    def flatten_doctr_ocr(self, doctr_ocr: dict) -> dict:
        words = []
        for page in doctr_ocr:
            for item in page['items']:
                for block in item['blocks']:
                    for line in block['lines']:
                        for word in line['words']:
                            words.append((word['value'], word['geometry']))
                            
        words = pd.DataFrame(words, columns=['word', 'geometry'])
        return words