import re
from typing import List, Tuple, Optional

import pymupdf
import pandas as pd
import time
from ._normalizacion import montos_cero

_FECHA = r"\d{2}-\w{3}-\d{2}"
# Borde derecho (x1) de la columna de descripcion. El encabezado "MONTO DEL DEPOSITO"
# empieza en x~353 y los montos van alineados a la derecha (~417), asi que ningun
# digito de un deposito termina antes de ~380. Las descripciones largas llegan a
# x1~351.4: con el borde en 351 su ultimo caracter caia en la columna del deposito
# y se pegaba al monto ("FACTURA 1002" + "12,345.67" -> 212,345.67).
_FIN_DESCRIPCION = 365


@montos_cero
def Scrap_Estado_Banorte(ruta_archivo):
    with pymupdf.open(ruta_archivo) as estado:
        tabla = analizar_estados(estado)
    tabla2 = analisis_movimientos(tabla)
    tabla2.columns = [col.lower() for col in tabla2.columns]
    tabla2['descripcion'] = [
        construir_descripcion(concepto, origen, concepto_mov)
        for concepto, origen, concepto_mov in zip(tabla2['concepto'], tabla2['origen'], tabla2['conceptomovimiento'])
    ]
    tabla2 = tabla2[['fecha', 'descripcion', 'deposito', 'retiro', 'saldo']]
    for col in ('deposito', 'retiro', 'saldo'):
        try:
            tabla2[col] = tabla2[col].apply(_importe_con_signo)
        except Exception as e:
            print(f"Error al convertir {col}: {e}")
    return tabla2

            


def _importe_con_signo(texto):
    """Convierte un importe del estado ('1,234.56', '156.12-') a float.
    Banorte marca los importes negativos con un '-' al final (o al inicio)."""
    texto = str(texto)
    negativo = '-' in texto
    limpio = re.sub(r'[^0-9.]', '', texto)
    try:
        valor = float(limpio)
    except ValueError:
        return float('nan')
    return -valor if negativo else valor


def construir_descripcion(concepto, origen, concepto_mov):
    """Concepto + origen + concepto del movimiento, separados por un espacio.
    El concepto del movimiento ('-' si no aplica) se omite cuando ya esta
    contenido en el concepto (ignorando espacios, pipes y digitos)."""
    def limpiar(texto):
        return re.sub(r'\s+', ' ', str(texto).replace('|', ' ').replace('\t', ' ')).strip()

    def clave(texto):
        return re.sub(r'[\s\d]+', '', texto)

    concepto, origen, concepto_mov = limpiar(concepto), limpiar(origen), limpiar(concepto_mov)
    partes = [concepto]
    if origen and origen != '-' and clave(origen) not in clave(concepto):
        partes.append(origen)
    if concepto_mov and concepto_mov != '-' and clave(concepto_mov) not in clave(' '.join(partes)):
        partes.append(concepto_mov)
    return re.sub(r'\s+', ' ', ' '.join(partes)).strip(' |')

def analisis_movimientos(df):
    df = df.copy()
    df = analisis_tipo_movimiento(df)
    df = analisis_contraparte(df)
    df = analisis_institucion_contraparte(df)
    df = analisis_concepto(df)
    df = normalizar_tabla(df)
    return df

def normalizar_tabla(df):
    if 'Movimiento' in df.columns:
        df = df.drop('Movimiento', axis=1)
    return df


def _despues_de(etiqueta, texto):
    """Lo que sigue a la primera `etiqueta` en el texto, o "" si no aparece.
    Los dos puntos son opcionales: cuando la etiqueta cae al final de un renglon
    Banorte los omite ('CONCEPTO|PAGO FERRETERIA')."""
    partes = re.split(rf"{etiqueta}:|{etiqueta}(?=\|)", texto, maxsplit=1)
    return partes[1] if len(partes) > 1 else ""


def _concepto_movimiento(texto):
    concepto = "-"
    if re.search("SPEI RECIBIDO", texto):
        concepto = _despues_de("CONCEPTO", texto).split("REFERENCIA")[0] or "-"
    elif re.search("PAGO SPEI", texto) and not re.search("COMISION", texto) and not re.search("I.V.A", texto):
        concepto = ''.join([i for i in texto if not i.isdigit()])
    return concepto.replace("|", "")


def analisis_concepto(df):
    df["ConceptoMovimiento"] = [_concepto_movimiento(t) for t in df["Concepto"]]
    return df

def _institucion_contraparte(texto):
    if re.search("SPEI RECIBIDO", texto):
        if re.search(r"BCO:\d{4}", texto):
            conceptos = texto.split("BCO:")[1]
            conceptos = conceptos[4:]
            return conceptos.split("HR")[0]
        return ""
    elif re.search("PAGO SPEI", texto) and not re.search("COMISION", texto) and not re.search("I.V.A", texto):
        concepto = ''.join([i for i in texto if not i.isdigit()])
        return concepto.replace("|", "").replace(".", "")
    return "Sin contraparte"


def analisis_institucion_contraparte(df):
    df["InstitucionContraparte"] = [_institucion_contraparte(t) for t in df["Concepto"]]
    return df


def _contraparte(texto):
    if re.search("RFC", texto) and not re.search("SPEI RECIBIDO", texto) and not re.search("PAGO SPEI", texto):
        conceptos = texto.split("RFC")[0]
        return conceptos.split("|")[1]
    elif re.search("SPEI RECIBIDO", texto):
        conceptos = texto.partition("CLIENTE")[2]
        return conceptos.split("DE LA CLABE")[0].replace("|", "") or "-"
    elif re.search("PAGO SPEI", texto) and not re.search("COMISION", texto) and not re.search("I.V.A", texto):
        return texto
    return "-"


def analisis_contraparte(df):
    df["Contraparte"] = [_contraparte(t) for t in df["Concepto"]]
    return df

def _tipo_movimiento(texto):
    concepto = texto.split("|")[1]
    if re.search("SPEI", concepto) and not re.search("I.V.A", concepto):
        return "SPEI"
    elif re.search("COMISION", concepto) and not re.search("I.V.A", concepto):
        return "COMISION"
    elif re.search("I.V.A", concepto):
        return "IVACOMISION"
    elif re.search("RFC", concepto):
        return "COMPRA"
    return "OTRO"


def analisis_tipo_movimiento(df):
    df["TipoMovimiento"] = [_tipo_movimiento(t) for t in df["Concepto"]]
    return df

def _caracteres_pagina(pagina):
    """Caracteres de la página como dicts {text, x1, top} (equivalente a pdfplumber.chars)."""
    caracteres = []
    flags = pymupdf.TEXT_PRESERVE_WHITESPACE | pymupdf.TEXT_PRESERVE_LIGATURES
    for bloque in pagina.get_text("rawdict", flags=flags)["blocks"]:
        for linea in bloque.get("lines", []):
            for span in linea["spans"]:
                for c in span["chars"]:
                    x0, y0, x1, y1 = c["bbox"]
                    caracteres.append({"text": c["c"], "x1": x1, "top": y0})
    return caracteres


def analizar_estados(estado):
    marcador = "FECHADESCRIPCIÓN/ESTABLECIMIENTO"
    partes = []
    cuentas = 0
    for pagina in estado:
        texto = re.sub(r"\s", "", pagina.get_text())
        if marcador in texto:
            movimientos, cuentas = extraer_movimientos_pagina(pagina, texto, cuentas)
            partes.append(pd.DataFrame(movimientos))
            if cuentas > 1:
                break
    df = pd.concat(partes) if partes else pd.DataFrame()
    df = df.reset_index(drop=True)
    df = incluir_movimientos(df)
    df = unificar_tabla(df)

    return df


def extraer_movimientos_pagina(pagina, texto, cuentas=0):
    """Movimientos de la cuenta principal en la pagina y cuantas cuentas se han
    abierto hasta aqui (`cuentas`: las abiertas en las paginas anteriores)."""
    caracteres = _caracteres_pagina(pagina)
    columnas = agrupar_columnas(caracteres)
    filas = unificar_columnas(columnas)
    filas, cuentas = cortar_otras_cuentas(filas, cuentas)
    filas = eliminar_movimientos_no_deseados(filas)
    return eliminar_texto_ajeno(filas), cuentas


def cortar_otras_cuentas(filas, cuentas=0):
    """Descarta las filas desde que empieza la segunda cuenta del estado.

    La tabla de cada cuenta abre con una fila fechada "SALDO ANTERIOR". Despues de la
    cuenta principal puede venir la de inversion ("INVERSION ENLACE NEGOCIOS"), incluso
    en la misma pagina; sus movimientos no son de la cuenta principal."""
    aperturas = filas.index[
        filas["Fecha"].str.strip().str.match(_FECHA)
        & filas["Concepto"].str.strip().str.startswith("SALDO ANTERIOR")
    ]
    sobrantes = aperturas[max(0, 1 - cuentas):]
    if len(sobrantes):
        filas = filas[filas["Top"] < filas.loc[sobrantes[0], "Top"]]
    return filas, cuentas + len(aperturas)

def agrupar_columnas(caracteres):
    columnas = []
    for caracter in caracteres:
        coordenada = (caracter["x1"])
        if coordenada <= 85 and coordenada >= 50:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],5),"X":caracter["x1"],"Columna": 0})
        elif coordenada <= _FIN_DESCRIPCION and coordenada > 85:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],5),"X":caracter["x1"],"Columna": 1})
        elif coordenada <= 420  and coordenada > _FIN_DESCRIPCION:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],5),"X":caracter["x1"],"Columna": 2})
        elif coordenada <= 490  and coordenada > 420:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],5),"X":caracter["x1"],"Columna": 3})
        elif coordenada <= 560  and coordenada > 490:
            columnas.append({"Caracter": caracter["text"], "Top": round(caracter["top"],5),"X":caracter["x1"],"Columna": 4})
    columnas = pd.DataFrame(columnas)
    return columnas

def unificar_columnas(columnas):
    if columnas.empty:
        return pd.DataFrame(columns=["Fecha","Concepto","Origen","Deposito","Retiro","Saldo","Top"])

    columnas = columnas.sort_values(["Top", "Columna", "X"], kind="mergesort")

    wide = (columnas
            .groupby(["Top", "Columna"], sort=False)["Caracter"]
            .agg(''.join)
            .unstack("Columna", fill_value=''))

    for c in range(5):
        if c not in wide.columns:
            wide[c] = ""

    wide = wide.rename(columns={
        0: "Fecha",
        1: "Concepto",
        2: "Deposito",
        3: "Retiro",
        4: "Saldo"
    })

    wide["Origen"] = ""  # Columna vacía (placeholder)

    # Orden y salida final
    result = (wide
              .reset_index()
              .loc[:, ["Fecha","Concepto","Origen","Deposito","Retiro","Saldo","Top"]]
              .sort_values("Top")
              .reset_index(drop=True))
    return result

def eliminar_movimientos_no_deseados(filas):
    filas = filas.reset_index(drop=True)
    posiciones = filas.index > 0
    top = filas["Top"]
    mantener = pd.Series(True, index=filas.index)
    # Primer encabezado "FECHA" (excluyendo la fila 0): descarta lo anterior.
    encabezados = filas.index[posiciones & (filas["Fecha"] == "FECHA")]
    if len(encabezados):
        mantener &= top > top[encabezados[0]]
    # Filas "Directa": descarta desde la primera en adelante.
    directas = posiciones & filas["Fecha"].str.contains("Directa", regex=False)
    if directas.any():
        mantener &= top < top[directas].min()
    filas = filas[mantener]
    saldo_anterior = (filas.index > 0) & filas["Concepto"].str.contains("SALDO ANTERIOR", regex=False)
    return filas[~saldo_anterior]


def eliminar_texto_ajeno(filas):
    """Quita de la pagina lo que no es de la tabla (pie 'Linea Directa...', avisos
    legales, secciones siguientes), que si no se pega a la descripcion del ultimo
    movimiento.

    Los renglones de continuacion de un movimiento no tienen nada en la columna de la
    fecha: uno que trae texto que no es una fecha ya no es de la tabla, y tampoco lo que
    le sigue hasta la siguiente fecha. Se aplica por pagina, para no perder la
    continuacion de un movimiento partido entre dos paginas."""
    if filas.empty:
        return filas
    fecha = filas["Fecha"].str.strip()
    es_fecha = fecha.str.match(_FECHA)
    ajena = ((fecha != "") & ~es_fecha) | filas["Concepto"].str.strip().str.startswith("SIN MOVIMIENTOS")
    return filas[~ajena.groupby(es_fecha.cumsum()).cummax()]


def incluir_movimientos(df):
    df = df.reset_index(drop=True)
    if df.empty:
        df["Movimiento"] = 0
        return df
    df["Movimiento"] = df["Fecha"].str.match(_FECHA).cumsum()
    return df

def unificar_movimiento(df):
    df = df.copy()
    concepto = ""
    for concepto_fila in df["Concepto"]:
        concepto = concepto + "|" + concepto_fila
    moviemiento = {"Fecha": df.iloc[0,0], "Concepto": concepto, "Origen": df.iloc[0,2], "Deposito": df.iloc[0,3], "Retiro": df.iloc[0,4], "Saldo": df.iloc[0,5],"Movimiento": df.iloc[0,6]}
    return moviemiento

def unificar_tabla(df):
    if df.empty:
        return pd.DataFrame([unificar_movimiento(df[df["Movimiento"] == m]) for m in df["Movimiento"].unique()])
    primeras = df.drop_duplicates("Movimiento", keep="first").reset_index(drop=True)
    conceptos = ("|" + df["Concepto"]).groupby(df["Movimiento"], sort=False).agg("".join)
    return pd.DataFrame({
        "Fecha": primeras["Fecha"],
        "Concepto": conceptos.loc[primeras["Movimiento"]].to_numpy(),
        "Origen": primeras["Origen"],
        "Deposito": primeras["Deposito"],
        "Retiro": primeras["Retiro"],
        "Saldo": primeras["Saldo"],
        # El código original toma iloc[0,6] (la columna Top), no Movimiento.
        "Movimiento": primeras["Top"],
    })

class BanorteStatementParser:
    """
    Parser de estados Banorte (o similares) que separa transacciones por bloques
    delimitados por líneas con fecha (p.ej. '09-JUN-25'), detecta montos y saldo,
    normaliza importes y construye un DataFrame con:
      - fecha
      - descripcion
      - monto (interno)
      - deposito
      - retiro
      - saldo
    """
    # Por defecto: 2 dígitos día, 3 letras mes en mayúsculas, 2 dígitos año
    DATE_PATTERN = r'\d{2}-[A-Z]{3}-\d{2}'
    # Cantidades como '1,234.56' o '1.234,56' o '1234.56' o '1234,56'
    AMOUNT_PATTERN = r'(\d{1,3}(?:[.,]\d{3})*[.,]\d{2})'

    def __init__(self, text: str, date_pattern: Optional[str] = None):
        self.text = text.replace("0CT", "OCT")  # Fix for OCT without dot
        self.date_pattern = date_pattern or self.DATE_PATTERN
        self._df: Optional[pd.DataFrame] = None

    # ------------ API pública ------------ #
    def parse(self) -> pd.DataFrame:
        """Ejecuta el pipeline completo y devuelve el DataFrame final."""
        dates_positions = self._find_dates_positions()
        transactions = self._extract_transactions(dates_positions)
        df = pd.DataFrame(transactions)

        if df.empty:
            self._df = df
            return df

        # Normaliza saldo/monto y asigna signo del monto según cambio en saldo
        df['saldo'] = df['saldo'].apply(self._to_float_safe)
        df = self._apply_sign_by_balance_delta(df)

        # Deriva columnas deposito / retiro
        df['retiro'] = df['monto'].apply(
            lambda x: -x if isinstance(x, (int, float)) and x < 0 else None
        )
        df['deposito'] = df['monto'].apply(
            lambda x: x if isinstance(x, (int, float)) and x > 0 else None
        )

        # Orden de columnas de salida
        self._df = df[['fecha', 'descripcion', 'deposito', 'retiro', 'saldo']]
        
        # Columnas en Title format
        self._df.columns = [col.capitalize() for col in self._df.columns]
        return self._df

    @property
    def dataframe(self) -> Optional[pd.DataFrame]:
        """Devuelve el último DataFrame parseado (si ya corriste parse())."""
        return self._df

    # ------------ Implementación interna ------------ #
    def _find_dates_positions(self) -> List[Tuple[int, str, str]]:
        """
        Devuelve lista de tuplas: (índice_de_línea, línea_completa, fecha_encontrada)
        """
        positions: List[Tuple[int, str, str]] = []
        lines = self.text.split('\n')
        for i, line in enumerate(lines):
            matches = re.findall(self.date_pattern, line)
            if matches:
                # Si hay varias fechas en la misma línea, tomamos la primera
                positions.append((i, line, matches[0]))
        return positions

    def _extract_transactions(self, dates_positions: List[Tuple[int, str, str]]) -> List[dict]:
        """
        Construye una lista de transacciones a partir de los bloques entre fechas.
        Cada bloque va desde una línea con fecha hasta la línea anterior a la siguiente fecha.
        """
        if not dates_positions:
            return []

        lines = self.text.split('\n')
        transactions = []

        for i in range(len(dates_positions)):
            current_pos, current_line, current_date = dates_positions[i]
            next_pos = dates_positions[i + 1][0] if i < len(dates_positions) - 1 else len(lines)

            block_lines = lines[current_pos:next_pos]
            block_text = '\n'.join(block_lines)

            # La descripción: tomamos la primera línea del bloque sin la fecha
            descripcion = block_lines[0].replace(current_date, '').strip()
            # Lineas de continuacion del bloque (hasta el pie de pagina, si lo hay)
            for linea in block_lines[1:]:
                linea = linea.strip()
                if re.match(r'(Directa|P[áa]gina|SALDO|TOTAL)', linea, re.IGNORECASE):
                    break
                if linea:
                    descripcion += ' ' + linea
            descripcion = re.sub(r'\s+', ' ', descripcion.replace('|', ' ')).strip()

            # Tomamos cantidades del inicio del bloque (recorte evita agarrar de más)
            amounts = re.findall(self.AMOUNT_PATTERN, block_text[:250])

            saldo = amounts[-1] if amounts else None
            monto = amounts[-2] if len(amounts) > 1 else None

            transactions.append({
                'fecha': current_date,
                'descripcion': descripcion,
                'monto': self._to_float_safe(monto),
                'saldo': self._to_float_safe(saldo),
            })

        return transactions

    @staticmethod
    def _to_float_safe(value: Optional[str]):
        """
        Convierte strings de cantidad a float, robusto a formatos:
          - '1,234.56'  -> 1234.56
          - '1.234,56'  -> 1234.56
          - '1234.56'   -> 1234.56
          - '1234,56'   -> 1234.56
        Ignora símbolos $, espacios y saltos de línea.
        """
        if value is None or not isinstance(value, str) or value.strip() == '':
            return value
        v = value.strip().replace(' ', '').replace('\n', '')
        v = v.replace('$', '').replace('MXN', '').replace('-', '')
        # Localiza el último separador como separador decimal
        last_dot = v.rfind('.')
        last_com = v.rfind(',')
        dec_idx = max(last_dot, last_com)
        if dec_idx == -1:
            # No hay parte decimal clara; intenta float directo
            try:
                return float(v)
            except ValueError:
                return value
        integer_part = v[:dec_idx]
        decimal_part = v[dec_idx+1:]
        # Elimina todos los separadores de miles de la parte entera
        integer_part = integer_part.replace('.', '').replace(',', '')
        normalized = f"{integer_part}.{decimal_part}"
        try:
            return float(normalized)
        except ValueError:
            return value

    def _apply_sign_by_balance_delta(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Asigna signo a 'monto' comparando el delta de 'saldo' entre filas consecutivas.
        Si saldo sube -> monto positivo; si baja -> monto negativo.
        Mantiene el saldo de la primera fila como referencia.
        """
        saldo_prev = None
        rows = []
        for i, row in df.iterrows():
            monto = row['monto']
            saldo = row['saldo']
            if i == 0:
                # Sin delta; asumir 'monto' ya normalizado si existe
                rows.append({'fecha': row['fecha'],
                             'descripcion': row['descripcion'],
                             'monto': monto,
                             'saldo': saldo})
                saldo_prev = saldo if isinstance(saldo, (int, float)) else saldo_prev
                continue

            if isinstance(saldo, (int, float)) and isinstance(saldo_prev, (int, float)) and isinstance(monto, (int, float)):
                delta = saldo - saldo_prev
                if delta < 0 and monto > 0:
                    monto = -monto
                elif delta > 0 and monto < 0:
                    monto = -monto
            rows.append({'fecha': row['fecha'],
                         'descripcion': row['descripcion'],
                         'monto': monto,
                         'saldo': saldo})
            saldo_prev = saldo if isinstance(saldo, (int, float)) else saldo_prev
        
        return pd.DataFrame(rows)
